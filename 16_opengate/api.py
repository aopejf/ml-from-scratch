"""
The web service a region runs: it takes each site's events, answers the gates, and shows alerts.

    uvicorn --factory api:from_environment

    GET  /livez                    is this copy of the service running (it asks the database nothing)
    GET  /healthz                  is this region alive, and can it take writes
    POST /sites/{site_id}/events   a batch from a site's queue; answers with the last event number held
    GET  /gate/{plate}             open, pay or attendant
    GET  /alerts                   the alerts the caller's role may see

The rules live in store.py, pg_store.py and gate.py. This file is the door in front of them: who is asking,
is the request a sane size, and what to say when the database cannot take a write. A site's queue treats
any 5xx as "try again later", so a region that is still a replica answers 503 and loses nothing.

The database is PostgreSQL when OPENGATE_DATABASE_HOST is set, and SQLite otherwise. The alerts are only on
SQLite, because the six checks have not been moved to PostgreSQL. SQLite is for the tests and for running from
a copy of this repository: the container holds no SQLite tables, so it needs OPENGATE_DATABASE_HOST.
"""

import contextlib
import hmac
import os
import queue
import re
import threading
import time
from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

import gate
import store

try:
    import pg_store
except ImportError:  # no PostgreSQL driver installed: the service still runs on SQLite
    pg_store = None

MOST_EVENTS_IN_A_BATCH = 1000
MOST_BYTES_IN_A_REQUEST = 1_000_000
PLATE = r"^[A-Z0-9]{1,10}$"
LARGEST_NUMBER = 2**63 - 1  # the largest event number PostgreSQL's bigint holds


class Event(BaseModel):
    """One event as a site sends it. Anything the database would refuse has to be refused here with a 422. A
    database error becomes "try again later", and a site would send the same bad event again for ever, with
    every later event stuck behind it."""
    seq: int = Field(ge=1, le=LARGEST_NUMBER)
    kind: Literal["reading", "gate", "till", "charge", "deposit", "signup"]
    ts: str = Field(pattern=r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
    body: dict

    @field_validator("ts")
    @classmethod
    def a_real_moment(cls, ts):
        datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")  # the pattern alone lets month 13 and hour 99 through
        return ts

    @field_validator("body")
    @classmethod
    def storable(cls, body):
        if holds_a_zero_character(body):
            raise ValueError("the body holds a zero character, which PostgreSQL cannot store")
        return body


def holds_a_zero_character(value):
    """True if any text in a JSON value, however deep, holds the character numbered zero."""
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(holds_a_zero_character(key) or holds_a_zero_character(inner) for key, inner in value.items())
    if isinstance(value, list):
        return any(holds_a_zero_character(inner) for inner in value)
    return False


class Batch(BaseModel):
    events: list[Event] = Field(max_length=MOST_EVENTS_IN_A_BATCH)
    oldest: int | None = Field(default=None, ge=1, le=LARGEST_NUMBER)


class Unavailable(Exception):
    """The database cannot do this right now. The caller should try again later."""


class Refused(Exception):
    """This batch will never be taken as it is, so sending it again would not help. Either it contradicts
    itself (its `oldest` is later than its own first event) or the database would not store what it holds."""


class SqliteBackend:
    """One SQLite store behind a lock. Used by the tests and for running the service with no database server."""

    def __init__(self, db):
        self.db, self.lock = db, threading.Lock()

    def health(self):
        with self.lock:
            self.db.execute("SELECT 1")
        return {"database": "up", "writable": True}

    def receive(self, site_id, events, oldest):
        with self.lock:
            try:
                return store.receive(self.db, site_id, events, oldest)
            except ValueError as problem:
                raise Refused(str(problem)) from problem

    def decide(self, plate):
        with self.lock:
            return gate.decide(self.db, plate)

    def alerts(self, who, site_id):
        with self.lock:
            return gate.alerts_for(self.db, who, site_id)


class PostgresBackend:
    """PostgreSQL through a few connections kept open. A connection that fails is thrown away, not reused.
    The web server answers at most a few dozen requests at once, so that is the most connections there can be."""

    def __init__(self, connect):
        if pg_store is None:
            raise SystemExit("the PostgreSQL driver is not installed: pip install pg8000")
        self.pg, self.connect, self.idle = pg_store, connect, queue.LifoQueue()

    @contextlib.contextmanager
    def connection(self):
        try:
            con = self.idle.get_nowait()
        except queue.Empty:
            try:
                con = self.connect()
            except Exception as problem:
                raise Unavailable("the database cannot be reached") from problem
        try:
            yield con
        except self.pg.ReadOnly as problem:
            self.idle.put(con)  # the connection is fine: the database is a replica
            raise Unavailable(str(problem)) from problem
        except self.pg.Rejected as problem:
            self.idle.put(con)  # the connection is fine: the data was wrong, and it was rolled back
            raise Refused(str(problem)) from problem
        except Exception as problem:
            with contextlib.suppress(Exception):
                con.close()
            raise Unavailable("the database stopped answering") from problem
        else:
            self.idle.put(con)

    def health(self):
        with self.connection() as con:
            return {"database": "up", "writable": not self.pg.in_recovery(con)}

    def receive(self, site_id, events, oldest):
        with self.connection() as con:
            return self.pg.receive(con, site_id, events, oldest)

    def decide(self, plate):
        with self.connection() as con:
            return self.pg.decide(con, plate)

    def alerts(self, who, site_id):
        raise NotImplementedError("the six checks have not been moved to PostgreSQL")


def create_app(backend, secret, front_door_id=None, region=None, clock=time.time):
    """Build the service. `secret` signs the local stand-in tokens (see gate.py). `front_door_id`, when set, is
    the only Front Door the service will answer: the containers have a public address on the Front Door Standard
    tier, so they check the header Front Door adds to every request it passes on. `region`, when set, is named
    in the health answer, so a drill watching the front door can see which region is answering."""
    app = FastAPI(title="OpenGate", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        came_through = hmac.compare_digest(request.headers.get("x-azure-fdid", "").encode(), (front_door_id or "").encode())
        if front_door_id and request.url.path not in ("/healthz", "/livez") and not came_through:
            return JSONResponse({"detail": "requests must come through the front door"}, status_code=403)
        length = request.headers.get("content-length")
        if request.method not in ("GET", "HEAD", "OPTIONS") and (
                length is None or not length.isdigit() or "transfer-encoding" in request.headers):
            # A body sent in pieces has no stated length, so the limit below could not be applied to it.
            return JSONResponse({"detail": "say how long the request is"}, status_code=411)
        if int(length or 0) > MOST_BYTES_IN_A_REQUEST:
            return JSONResponse({"detail": "request is too large"}, status_code=413)
        return await call_next(request)

    @app.exception_handler(Unavailable)
    async def try_later(request: Request, problem: Unavailable):
        return JSONResponse({"detail": str(problem)}, status_code=503, headers={"Retry-After": "5"})

    @app.exception_handler(Refused)
    async def never(request: Request, problem: Refused):
        return JSONResponse({"detail": str(problem)}, status_code=422)

    def caller(authorization: Annotated[str | None, Header()] = None):
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "a token is required")
        try:
            return gate.verify(authorization.removeprefix("Bearer "), secret, clock())
        except PermissionError as problem:
            raise HTTPException(401, str(problem)) from problem

    def a_site(who: Annotated[dict, Depends(caller)]):
        if who.get("role") != "site" or not isinstance(who.get("site_id"), int):
            raise HTTPException(403, "only a site's own equipment may do this")
        return who

    @app.get("/livez")
    def livez():
        """For the platform's "should I restart this copy" check. It must not depend on the database: a
        database outage would otherwise restart every copy over and over."""
        return {"alive": True}

    @app.get("/healthz")
    def healthz():
        return {**backend.health(), **({"region": region} if region else {})}

    @app.post("/sites/{site_id}/events")
    def take_events(site_id: Annotated[int, Path(ge=1)], batch: Batch, who: Annotated[dict, Depends(a_site)]):
        if who["site_id"] != site_id:
            raise HTTPException(403, f"site {who['site_id']} may not send events for site {site_id}")
        return {"held": backend.receive(site_id, [event.model_dump() for event in batch.events], batch.oldest)}

    @app.get("/gate/{plate}")
    def ask_gate(plate: Annotated[str, Path(pattern=PLATE)], who: Annotated[dict, Depends(a_site)]):
        return backend.decide(plate)

    @app.get("/alerts")
    def alerts(who: Annotated[dict, Depends(caller)], site_id: int | None = None):
        try:
            return backend.alerts(who, site_id)
        except PermissionError as problem:
            raise HTTPException(403, str(problem)) from problem
        except NotImplementedError as problem:
            raise HTTPException(501, str(problem)) from problem

    return app


def from_environment(environ=os.environ):
    """The service as a container starts it. It refuses to start without a signing key of a sensible length."""
    secret = environ.get("OPENGATE_SECRET", "").encode()
    if len(secret) < 32:
        raise SystemExit("OPENGATE_SECRET must be set to at least 32 characters")
    if environ.get("OPENGATE_DATABASE_HOST"):
        backend = PostgresBackend(lambda: pg_store.connect_from_environment(environ))
    else:
        backend = SqliteBackend(store.open_store(environ.get("OPENGATE_SQLITE", ":memory:"), check_same_thread=False))
    return create_app(backend, secret, front_door_id=environ.get("OPENGATE_FRONT_DOOR_ID") or None,
                      region=environ.get("OPENGATE_REGION") or None)


assert re.compile(PLATE).match("ABC1234")  # the shape chain.plate makes
