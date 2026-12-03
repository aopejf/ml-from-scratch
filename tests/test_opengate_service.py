"""
Checks for OpenGate's web service, its PostgreSQL receiver and its container files (16_opengate).

    python -m pytest tests/test_opengate_service.py

test_opengate.py checks the rule itself. These check that the rule survives being put behind a web
service and moved to PostgreSQL: the same events over HTTP, the same answers from both databases, and the
right refusal for each wrong caller.

The service tests need fastapi and httpx. The PostgreSQL tests need pg8000 and a running Docker with the
postgres:17 image, and start a throwaway database in it. Whatever is missing is skipped and said so. The
repository's CI installs none of these, so it runs only the tests of the saved files at the bottom.
"""

import http.server
import importlib.util
import json
import os
import pathlib
import random
import re
import secrets
import shutil
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import ROOT, load

# The test client warns that passing a timeout does nothing. The sender passes one because a real network needs it.
pytestmark = pytest.mark.filterwarnings("ignore:.*timeout.*TestClient", "ignore:Using `httpx` with")

FOLDER = ROOT / "16_opengate"
HAVE_WEB = all(importlib.util.find_spec(name) for name in ("fastapi", "httpx"))
web = pytest.mark.skipif(not HAVE_WEB, reason="needs fastapi and httpx: pip install fastapi httpx")
SECRET = b"a made-up signing key for the tests, long enough"
NOW = 1_000_000


def modules():
    """The service's files. api.py is loaded first so that its own gate, store and pg_store are the ones used."""
    api = load("16_opengate", "api")
    return SimpleNamespace(api=api, gate=api.gate, store=api.store, pg=api.pg_store, chain=load("16_opengate", "chain"),
                           outbox=load("16_opengate", "outbox"), sender=load("16_opengate", "sender"))


def token(gate, who, secret=SECRET, expires=NOW + 60):
    return {"Authorization": "Bearer " + gate.sign(who, secret, expires)}


def site(gate, site_id):
    return token(gate, {"role": "site", "site_id": site_id})


def readings(first, last):
    return [{"seq": n, "kind": "reading", "ts": f"2026-06-06 12:00:{n % 60:02d}", "body": {"device_id": 1 + n % 5, "value": 50.0}}
            for n in range(first, last + 1)]


def gate_events(first, last):
    return [{"seq": n, "kind": "gate", "ts": f"2026-06-06 12:00:{n % 60:02d}", "body": {"plate": f"ABC{n:04d}", "answer": "open"}}
            for n in range(first, last + 1)]


@pytest.fixture
def region():
    """One region on SQLite with a small made-up chain, and a client that talks to its service."""
    from fastapi.testclient import TestClient
    m = modules()
    db = m.store.open_store(check_same_thread=False)
    plates = m.chain.build(db, members=400, sites=6)
    app = m.api.create_app(m.api.SqliteBackend(db), SECRET, clock=lambda: NOW)
    return SimpleNamespace(**vars(m), db=db, plates=plates, client=TestClient(app), app=app)


# --- The service on SQLite ------------------------------------------------------------------------------------

@web
def test_a_healthy_region_says_it_is_up_and_can_take_writes(region):
    reply = region.client.get("/healthz")
    assert reply.status_code == 200 and reply.json() == {"database": "up", "writable": True}


@web
def test_a_caller_with_no_token_or_a_bad_one_is_turned_away(region):
    batch = {"events": gate_events(1, 2), "oldest": 1}
    good = site(region.gate, 1)
    assert region.client.post("/sites/1/events", json=batch, headers=good).status_code == 200
    bad = {
        "no token": {},
        "not a bearer token": {"Authorization": good["Authorization"].removeprefix("Bearer ")},
        "nonsense": {"Authorization": "Bearer nonsense"},
        "signed with another key": token(region.gate, {"role": "site", "site_id": 1}, secret=b"x" * 40),
        "out of date": token(region.gate, {"role": "site", "site_id": 1}, expires=NOW),
    }
    for why, headers in bad.items():
        for method, path in [("post", "/sites/1/events"), ("get", "/gate/ABC1234"), ("get", "/alerts")]:
            reply = region.client.request(method, path, headers=headers, json=batch if method == "post" else None)
            assert reply.status_code == 401, (why, path)
    assert region.store.checkpoint(region.db, 1) == 2  # none of the refused posts moved anything


@web
def test_a_site_can_send_only_its_own_events(region):
    batch = {"events": gate_events(1, 3), "oldest": 1}
    assert region.client.post("/sites/1/events", json=batch, headers=site(region.gate, 2)).status_code == 403
    manager = token(region.gate, {"role": "site_manager", "site_id": 1})
    assert region.client.post("/sites/1/events", json=batch, headers=manager).status_code == 403
    assert region.client.post("/sites/1/events", json=batch, headers=token(region.gate, {"role": "site"})).status_code == 403
    assert region.store.checkpoint(region.db, 1) == 0
    assert region.client.post("/sites/1/events", json=batch, headers=site(region.gate, 1)).json() == {"held": 3}


@web
def test_a_batch_sent_again_over_http_is_applied_once(region):
    post = lambda events, oldest=1: region.client.post("/sites/3/events", json={"events": events, "oldest": oldest},
                                                       headers=site(region.gate, 3)).json()["held"]
    assert post(gate_events(1, 5)) == 5
    assert post(gate_events(1, 5)) == 5      # the same batch again
    assert post(gate_events(4, 8)) == 8      # half old, half new
    assert post(gate_events(10, 12)) == 8    # skips 9, so none of it is taken
    assert post([]) == 8                     # a quiet site asking what is held
    rows = [seq for (seq,) in region.db.execute("SELECT seq FROM gate_log WHERE site_id = 3 ORDER BY rowid")]
    assert rows == list(range(1, 9))


@web
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_real_queue_over_a_bad_network_loses_and_doubles_nothing(region, seed):
    """The site's own queue, sending over HTTP through a network that drops requests and loses replies."""
    rng = random.Random(seed)
    box = region.outbox.Outbox(4, keep=50)
    real = region.sender.over_http(region.client, "", site(region.gate, 4)["Authorization"].removeprefix("Bearer "))

    def flaky(site_id, events, oldest):
        chance = rng.random()
        if chance < 0.25:
            raise ConnectionError("the request never arrived")
        held = real(site_id, events, oldest)
        if chance < 0.45:
            raise ConnectionError("the request arrived and the reply was lost")
        return held

    sent = 0
    for _ in range(120):
        for _ in range(rng.randint(0, 6)):
            sent = box.add("gate", "2026-06-06 12:00:00", {"plate": f"ABC{sent:04d}", "answer": "open"})
        box.flush(flaky, size=rng.choice([1, 3, 50]))
    assert box.flush(real) and box.waiting() == 0
    rows = [seq for (seq,) in region.db.execute("SELECT seq FROM gate_log WHERE site_id = 4 ORDER BY rowid")]
    assert rows == list(range(1, sent + 1)) and sent > 100
    assert region.store.events_lost(region.db) == 0


@web
@pytest.mark.parametrize("keep, lost", [(100, 0), (0, 12)])
def test_a_region_switch_over_http_loses_only_what_the_site_forgot(keep, lost):
    """Region A acknowledges 40 events and has copied 28 of them to B when it stops. The site is pointed at B."""
    from fastapi.testclient import TestClient
    m = modules()
    regions = {}
    for name in "AB":
        db = m.store.open_store(check_same_thread=False)
        m.chain.build(db, members=50, sites=2)
        regions[name] = SimpleNamespace(db=db, client=TestClient(m.api.create_app(m.api.SqliteBackend(db), SECRET, clock=lambda: NOW)))
    bearer = site(m.gate, 1)["Authorization"].removeprefix("Bearer ")
    box = m.outbox.Outbox(1, keep=keep)
    for event in gate_events(1, 40):
        box.add(event["kind"], event["ts"], event["body"])
    assert box.flush(m.sender.over_http(regions["A"].client, "", bearer))
    m.store.receive(regions["B"].db, 1, gate_events(1, 28), 1)  # what A had copied before it stopped
    assert m.store.checkpoint(regions["B"].db, 1) == 28
    for event in gate_events(41, 45):
        box.add(event["kind"], event["ts"], event["body"])
    assert box.flush(m.sender.over_http(regions["B"].client, "", bearer))
    assert m.store.checkpoint(regions["B"].db, 1) == 45
    assert m.store.events_lost(regions["B"].db) == lost
    assert regions["B"].db.execute("SELECT COUNT(*), COUNT(DISTINCT seq) FROM gate_log WHERE site_id = 1").fetchone() == (45 - lost,) * 2
    assert box.resent == (12 if keep else 0)  # only a site that kept the 12 can send them again
    assert m.store.checkpoint(regions["A"].db, 1) == 40


@web
def test_a_region_that_cannot_take_writes_yet_says_try_later_and_the_queue_waits():
    from fastapi.testclient import TestClient
    m = modules()
    db = m.store.open_store(check_same_thread=False)
    m.chain.build(db, members=50, sites=2)

    class Replica(m.api.SqliteBackend):
        promoted = False

        def health(self):
            return {"database": "up", "writable": self.promoted}

        def receive(self, site_id, events, oldest):
            if not self.promoted:
                raise m.api.Unavailable("this region is a replica and is not taking writes yet")
            return super().receive(site_id, events, oldest)

    backend = Replica(db)
    client = TestClient(m.api.create_app(backend, SECRET, clock=lambda: NOW))
    reply = client.post("/sites/1/events", json={"events": gate_events(1, 2), "oldest": 1}, headers=site(m.gate, 1))
    assert reply.status_code == 503 and reply.headers["retry-after"] == "5"
    assert client.get("/healthz").json() == {"database": "up", "writable": False}
    assert client.get(f"/gate/ABC1234", headers=site(m.gate, 1)).status_code == 200  # a replica still answers the gates

    box = m.outbox.Outbox(1)
    for n in range(6):
        box.add("gate", "2026-06-06 12:00:00", {"plate": f"ABC{n:04d}", "answer": "open"})
    send = m.sender.over_http(client, "", site(m.gate, 1)["Authorization"].removeprefix("Bearer "))
    assert box.flush(send) is False and box.waiting() == 6 and m.store.checkpoint(db, 1) == 0
    backend.promoted = True
    assert box.flush(send) is True and box.waiting() == 0 and m.store.checkpoint(db, 1) == 6


@web
def test_a_refused_site_hears_about_it_and_keeps_its_events(region):
    """A 4xx is a mistake that waiting will not fix, so the sender raises it instead of going quiet."""
    import httpx
    box = region.outbox.Outbox(1)
    box.add("gate", "2026-06-06 12:00:00", {"plate": "ABC0001", "answer": "open"})
    wrong_site = site(region.gate, 2)["Authorization"].removeprefix("Bearer ")
    with pytest.raises(httpx.HTTPStatusError):
        box.flush(region.sender.over_http(region.client, "", wrong_site))
    assert box.waiting() == 1


@web
def test_the_gate_over_http_gives_the_answer_the_rule_gives(region):
    rng = random.Random(4)
    asked = rng.sample(region.plates, 150) + [region.chain.plate(rng) for _ in range(20)]
    answers = set()
    for plate in asked:
        reply = region.client.get(f"/gate/{plate}", headers=site(region.gate, 1))
        assert reply.status_code == 200 and reply.json() == region.gate.decide(region.db, plate)
        answers.add(reply.json()["answer"])
    assert answers == {"open", "pay", "attendant"}  # the sample reaches every answer
    for odd in ["abc1234", "ABC 123", "ABCDEFGHIJK", "ABC-123", "'; DROP TABLE members; --"]:
        assert region.client.get(f"/gate/{odd}", headers=site(region.gate, 1)).status_code in (404, 422), odd
    manager = token(region.gate, {"role": "site_manager", "site_id": 1})
    assert region.client.get(f"/gate/{asked[0]}", headers=manager).status_code == 403
    assert region.db.execute("SELECT COUNT(*) FROM members").fetchone()[0] == 400


@web
def test_alerts_over_http_follow_the_role_rule(region):
    with region.db:
        region.db.executemany("INSERT INTO alerts VALUES ('cash_check', ?, ?, '2026-06-06 10:00:00', '{}')",
                              [(f"{site_id}|2026-06-0{day}", site_id) for site_id in range(1, 7) for day in (1, 2)])
    see = lambda who, query="": region.client.get(f"/alerts{query}", headers=token(region.gate, who))
    sites_seen = lambda reply: sorted({row["site_id"] for row in reply.json()})
    assert sites_seen(see({"role": "head_office"})) == [1, 2, 3, 4, 5, 6]
    assert sites_seen(see({"role": "regional", "region": "North"})) == [1, 2]
    assert sites_seen(see({"role": "site_manager", "site_id": 3})) == [3]
    assert sites_seen(see({"role": "site_manager", "site_id": 3}, "?site_id=3")) == [3]
    assert see({"role": "site_manager", "site_id": 3}, "?site_id=4").status_code == 403
    assert see({"role": "regional", "region": "North"}, "?site_id=5").status_code == 403
    assert see({"role": "site", "site_id": 3}).json() == []            # the equipment's own token sees no alerts
    assert see({"role": "site", "site_id": 3}, "?site_id=3").status_code == 403
    assert see({"role": "somebody"}).json() == [] and see({}).json() == []


@web
def test_requests_of_the_wrong_shape_or_size_are_refused_before_they_reach_the_rule(region):
    post = lambda body: region.client.post("/sites/1/events", json=body, headers=site(region.gate, 1))
    good = gate_events(1, 1)[0]
    assert post({"events": gate_events(1, region.api.MOST_EVENTS_IN_A_BATCH + 1), "oldest": 1}).status_code == 422
    for change in [{"seq": 0}, {"seq": "one"}, {"kind": "anything"}, {"ts": "yesterday"}, {"ts": "2026-06-06T12:00:00"}, {"body": "text"}]:
        assert post({"events": [{**good, **change}], "oldest": 1}).status_code == 422, change
    assert post({"events": [good], "oldest": 0}).status_code == 422
    assert post({"oldest": 1}).status_code == 422
    too_big = region.client.post("/sites/1/events", content=b"x" * (region.api.MOST_BYTES_IN_A_REQUEST + 1),
                                 headers={**site(region.gate, 1), "content-type": "application/json"})
    assert too_big.status_code == 413
    assert region.client.post("/sites/0/events", json={"events": [], "oldest": 1}, headers=site(region.gate, 1)).status_code == 422
    assert region.store.checkpoint(region.db, 1) == 0
    for path in ["/docs", "/redoc", "/openapi.json"]:  # the service does not publish a map of itself
        assert region.client.get(path).status_code == 404


@web
def test_a_request_that_will_not_say_how_long_it_is_is_refused(region):
    """A body sent in pieces carries no length, so the size limit could not be applied to it."""
    headers = {**site(region.gate, 1), "content-type": "application/json"}
    whole = json.dumps({"events": gate_events(1, 2), "oldest": 1}).encode()
    in_pieces = region.client.post("/sites/1/events", content=iter([whole[:20], whole[20:]]), headers=headers)
    assert in_pieces.status_code == 411
    huge_in_pieces = region.client.post("/sites/1/events", content=(b"x" * 100_000 for _ in range(15)), headers=headers)
    assert huge_in_pieces.status_code == 411  # 1.5 MB, over the limit, and refused without being read
    assert region.client.post("/sites/1/events", content=whole, headers={**headers, "content-length": "abc"}).status_code == 411
    assert region.store.checkpoint(region.db, 1) == 0
    assert region.client.post("/sites/1/events", content=whole, headers=headers).json() == {"held": 2}  # the same bytes with a length
    assert region.client.get("/gate/ABC1234", headers=site(region.gate, 1)).status_code == 200  # a question has no body to measure


@web
def test_an_event_the_database_could_never_store_is_refused_for_good_not_told_to_try_again(region):
    """A 503 means try again. A site would send the same bad event again for ever, with every later event behind it."""
    post = lambda events, oldest=1: region.client.post("/sites/1/events", json={"events": events, "oldest": oldest}, headers=site(region.gate, 1))
    good = gate_events(1, 1)[0]
    never = [{"ts": "2026-13-01 12:00:00"}, {"ts": "2026-02-30 12:00:00"}, {"ts": "2026-06-06 25:00:00"}, {"ts": "2026-06-06 12:61:00"},
             {"seq": 2**63}, {"seq": 2**70}, {"body": {"plate": "ABC\x000001"}}, {"body": {"nested": ["fine", {"deep": "\x00"}]}}]
    for change in never:
        assert post([{**good, **change}]).status_code == 422, change
    assert post([good], oldest=2**63).status_code == 422
    assert region.store.checkpoint(region.db, 1) == 0
    assert post([{**good, "seq": 2**63 - 1}], oldest=2**63 - 1).status_code == 200  # the largest number that fits is taken
    assert post([{**good, "ts": "2028-02-29 23:59:59", "body": {"plate": "ABC0001", "note": "a backslash \\u0000 written out is only text"}}]).status_code == 200


@web
def test_a_batch_that_says_its_own_first_event_is_already_forgotten_is_refused(region):
    """`oldest` later than an event in the same batch would write that event down as lost and then skip it."""
    post = lambda events, oldest: region.client.post("/sites/2/events", json={"events": events, "oldest": oldest}, headers=site(region.gate, 2))
    assert post(gate_events(1, 3), 1).json() == {"held": 3}
    assert post(gate_events(4, 6), 5).status_code == 422
    assert post(gate_events(4, 6), 7).status_code == 422
    assert region.store.checkpoint(region.db, 2) == 3 and region.store.events_lost(region.db) == 0
    assert post(gate_events(4, 6), 4).json() == {"held": 6}
    assert post([], 9).json() == {"held": 8}  # a quiet site that has forgotten 7 and 8: a true gap is still written down
    assert region.store.events_lost(region.db) == 2
    with pytest.raises(ValueError):  # the rule refuses it too, whoever calls it
        region.store.receive(region.db, 2, gate_events(9, 10), 10)
    assert region.store.checkpoint(region.db, 2) == 8


@web
@pytest.mark.parametrize("status", [408, 425, 429, 500, 502, 503, 504])
def test_an_answer_that_means_wait_keeps_the_events_in_the_queue(region, status):
    """Front Door's rate limit answers 429. The site must wait and send again, not treat it as a refusal."""
    import httpx
    from fastapi.testclient import TestClient
    busy = {"now": True}

    async def sometimes_busy(scope, receive, send):
        if busy["now"]:
            await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"not now"})
        else:
            await region.app(scope, receive, send)

    box = region.outbox.Outbox(1)
    for n in range(4):
        box.add("gate", "2026-06-06 12:00:00", {"plate": f"ABC{n:04d}", "answer": "open"})
    send = region.sender.over_http(TestClient(sometimes_busy), "", site(region.gate, 1)["Authorization"].removeprefix("Bearer "))
    assert box.flush(send) is False and box.waiting() == 4
    busy["now"] = False
    assert box.flush(send) is True and box.waiting() == 0 and region.store.checkpoint(region.db, 1) == 4
    assert isinstance(region.sender.TRY_AGAIN, tuple) and httpx.codes.TOO_MANY_REQUESTS in region.sender.TRY_AGAIN


@web
def test_the_restart_check_answers_without_the_database_and_the_health_check_does_not():
    """The platform restarts a copy whose liveness check fails. A database outage must not restart every copy."""
    from fastapi.testclient import TestClient
    m = modules()

    class Down:
        def health(self):
            raise m.api.Unavailable("the database cannot be reached")

    client = TestClient(m.api.create_app(Down(), SECRET, front_door_id="the-right-front-door", clock=lambda: NOW))
    assert client.get("/livez").status_code == 200 and client.get("/livez").json() == {"alive": True}
    assert client.get("/healthz").status_code == 503  # so Front Door and the readiness check send traffic elsewhere
    region_tf = (FOLDER / "infra" / "modules" / "region" / "main.tf").read_text(encoding="utf-8")
    probes = dict(re.findall(r"(liveness|readiness)_probe \{.*?path\s+= \"(/\w+)\"", region_tf, re.S))
    assert probes == {"liveness": "/livez", "readiness": "/healthz"}


@web
def test_only_requests_that_came_through_its_own_front_door_are_answered():
    from fastapi.testclient import TestClient
    m = modules()
    db = m.store.open_store(check_same_thread=False)
    m.chain.build(db, members=50, sites=2)
    client = TestClient(m.api.create_app(m.api.SqliteBackend(db), SECRET, front_door_id="the-right-front-door", clock=lambda: NOW))
    ask = lambda **headers: client.get("/gate/ABC1234", headers={**site(m.gate, 1), **headers}).status_code
    assert ask() == 403
    assert ask(**{"X-Azure-FDID": "another-front-door"}) == 403
    assert ask(**{"X-Azure-FDID": "the-right-front-door"}) == 200
    assert client.get("/healthz").status_code == 200  # the platform's own health probe does not come through Front Door
    assert client.get("/livez").status_code == 200
    assert client.get("/alerts", headers=token(m.gate, {"role": "head_office"})).status_code == 403  # every other path is behind it
    named = TestClient(m.api.create_app(m.api.SqliteBackend(db), SECRET, region="B", clock=lambda: NOW))
    assert named.get("/healthz").json() == {"database": "up", "writable": True, "region": "B"}  # a drill can see who answered


@web
def test_the_service_will_not_start_without_a_proper_signing_key(tmp_path):
    from fastapi.testclient import TestClient
    m = modules()
    for environ in [{}, {"OPENGATE_SECRET": ""}, {"OPENGATE_SECRET": "too short"}]:
        with pytest.raises(SystemExit):
            m.api.from_environment(environ)
    app = m.api.from_environment({"OPENGATE_SECRET": SECRET.decode(), "OPENGATE_SQLITE": str(tmp_path / "region.db")})
    assert TestClient(app).get("/healthz").json() == {"database": "up", "writable": True}
    app = m.api.from_environment({"OPENGATE_SECRET": SECRET.decode(), "OPENGATE_REGION": "A", "OPENGATE_FRONT_DOOR_ID": "fd"})
    assert TestClient(app).get("/healthz").json()["region"] == "A"
    assert TestClient(app).get("/alerts").status_code == 403  # the front door setting was read too


# --- The receiver on PostgreSQL -------------------------------------------------------------------------------

@pytest.fixture(scope="session")
def postgres_server():
    """A throwaway PostgreSQL 17 in Docker, removed when the tests end. Nothing is downloaded: if the image is
    not already on this computer the tests are skipped."""
    if not HAVE_WEB or importlib.util.find_spec("pg8000") is None:
        pytest.skip("needs fastapi, httpx and pg8000")
    if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        pytest.skip("needs Docker running")
    name, password = f"opengate-test-{secrets.token_hex(4)}", secrets.token_urlsafe(16)
    started = subprocess.run(["docker", "run", "-d", "--rm", "--pull=never", "--name", name, "-e", f"POSTGRES_PASSWORD={password}",
                              "-p", "127.0.0.1::5432", "postgres:17"], capture_output=True, text=True)
    if started.returncode != 0:
        pytest.skip("the postgres:17 image is not on this computer: docker pull postgres:17")
    try:
        port = int(subprocess.run(["docker", "port", name, "5432/tcp"], capture_output=True, text=True, check=True).stdout.strip().rsplit(":", 1)[1])
        pg = modules().pg
        admin = None
        for _ in range(120):
            try:
                admin = pg.connect("127.0.0.1", port, password=password, database="postgres", timeout=3)
                break
            except Exception:
                time.sleep(0.5)
        assert admin is not None, "PostgreSQL did not start"
        yield SimpleNamespace(port=port, password=password, admin=admin)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


@pytest.fixture
def pg(postgres_server):
    """A new, empty OpenGate database on that server, and a way to open more connections to it."""
    m = modules()
    name = f"t_{secrets.token_hex(6)}"
    postgres_server.admin.run(f"CREATE DATABASE {name}")
    opened = []

    def connect():
        opened.append(m.pg.connect("127.0.0.1", postgres_server.port, password=postgres_server.password, database=name))
        return opened[-1]

    con = connect()
    m.pg.create(con)
    yield SimpleNamespace(**vars(m), con=con, connect=connect, name=name, server=postgres_server)
    for each in opened:
        try:
            each.close()
        except Exception:
            pass
    postgres_server.admin.run(f"DROP DATABASE {name} WITH (FORCE)")


def held_in_postgres(con, site_id):
    return [seq for (seq,) in con.run("SELECT seq FROM events WHERE site_id = :site ORDER BY ctid", site=site_id)]


def test_postgresql_and_sqlite_give_the_same_answer_to_every_batch(pg):
    """The same messy stream of batches goes to both receivers: repeats, overlaps, skips ahead and forgotten events."""
    rng = random.Random(7)
    lite = pg.store.open_store()
    last = {1: 0, 2: 0}
    for step in range(150):
        site_id = rng.choice([1, 2])
        first = max(1, last[site_id] + rng.choice([-6, -2, 0, 1, 1, 1, 2, 3]))
        events = gate_events(first, first + rng.randint(0, 7))
        oldest = rng.choice([None, 1, first, first]) if step % 9 else first  # now and then the site has forgotten the start
        a = pg.store.receive(lite, site_id, events, oldest)
        b = pg.pg.receive(pg.con, site_id, events, oldest)
        assert a == b == pg.pg.checkpoint(pg.con, site_id), step
        last[site_id] = a
    for site_id in (1, 2):
        in_sqlite = [seq for (seq,) in lite.execute("SELECT seq FROM gate_log WHERE site_id = ? ORDER BY rowid", (site_id,))]
        assert held_in_postgres(pg.con, site_id) == in_sqlite and len(in_sqlite) > 50
    tally = pg.pg.tally(pg.con)
    assert tally["events_applied_twice"] == 0 and tally["events_missing_without_a_gap_recorded"] == 0
    assert tally["events_lost"] == pg.store.events_lost(lite) > 0
    assert tally["event_rows"] == pg.store.events_held(lite)
    assert pg.con.run("SELECT site_id, first_seq, last_seq FROM gaps ORDER BY 1, 2") == [list(row) for row in lite.execute("SELECT * FROM gaps ORDER BY 1, 2")]


def test_a_batch_that_fails_part_way_leaves_nothing_behind_in_postgresql(pg):
    assert pg.pg.receive(pg.con, 1, gate_events(1, 4), 1) == 4
    bad = gate_events(8, 10)
    bad[1]["ts"] = "not a time"
    with pytest.raises(pg.pg.Rejected):
        pg.pg.receive(pg.con, 1, bad, 8)  # would record a gap of 5 to 7, then fail on the second event
    assert pg.pg.checkpoint(pg.con, 1) == 4
    assert held_in_postgres(pg.con, 1) == [1, 2, 3, 4]
    assert pg.con.run("SELECT COUNT(*) FROM gaps")[0][0] == 0  # the gap went with the events it came with
    assert pg.pg.receive(pg.con, 1, gate_events(5, 6), 1) == 6  # and the connection is still usable


def test_two_copies_of_the_service_cannot_apply_the_same_batch_twice(pg):
    """One copy is half way through a batch for site 1 when a second copy is handed the same batch."""
    first, second = pg.con, pg.connect()
    assert pg.pg.receive(first, 1, gate_events(1, 3), 1) == 3
    batch = gate_events(4, 9)
    first.run("BEGIN")
    assert first.run("SELECT seq FROM checkpoints WHERE site_id = 1 FOR UPDATE") == [[3]]  # the first copy has read the checkpoint
    answer = []
    other = threading.Thread(target=lambda: answer.append(pg.pg.receive(second, 1, batch, 1)))
    other.start()
    other.join(1.5)
    assert other.is_alive() and not answer, "the second copy did not wait for the first"
    first.run("""INSERT INTO events (site_id, seq, kind, ts, body)
                 SELECT 1, CAST(e->>'seq' AS bigint), 'gate', CAST(e->>'ts' AS timestamp), e->'body'
                 FROM jsonb_array_elements(CAST(:batch AS jsonb)) AS e""", batch=json.dumps(batch))
    first.run("UPDATE checkpoints SET seq = 9 WHERE site_id = 1")
    first.run("COMMIT")
    other.join(10)
    assert answer == [9]
    assert held_in_postgres(first, 1) == list(range(1, 10))
    assert pg.pg.tally(first)["events_applied_twice"] == 0


def test_many_senders_at_once_still_apply_each_event_once(pg):
    """Four connections race to deliver the same site's events in overlapping batches."""
    connections = [pg.connect() for _ in range(4)]
    failures = []

    def deliver(con, seed):
        rng = random.Random(seed)
        try:
            for _ in range(40):
                first = rng.randint(1, 180)
                pg.pg.receive(con, 5, gate_events(first, first + rng.randint(0, 25)), 1)
        except Exception as problem:  # a failure in a thread would otherwise pass in silence
            failures.append(problem)

    threads = [threading.Thread(target=deliver, args=(con, seed)) for seed, con in enumerate(connections)]
    [thread.start() for thread in threads]
    [thread.join(60) for thread in threads]
    assert not failures
    held = pg.pg.checkpoint(pg.con, 5)
    assert held > 20 and sorted(held_in_postgres(pg.con, 5)) == list(range(1, held + 1))


def test_a_database_that_refuses_writes_is_reported_as_read_only(pg):
    """A session set to read-only gives the same refusal a replica gives. The drill meets the real one."""
    con = pg.connect()
    con.run("SET default_transaction_read_only = on")
    with pytest.raises(pg.pg.ReadOnly):
        pg.pg.receive(con, 1, gate_events(1, 2), 1)
    con.run("SET default_transaction_read_only = off")
    assert pg.pg.receive(con, 1, gate_events(1, 2), 1) == 2
    assert pg.pg.in_recovery(con) is False


def test_the_gate_answers_the_same_from_postgresql_as_from_sqlite(pg):
    lite = pg.store.open_store()
    plates = pg.chain.build(lite, members=1500, sites=6)
    # Two members by hand. The made-up chain charges each member once a month, so it has no month with a declined
    # first try and an approved retry, and no test of the chain alone would notice the two being mixed up.
    lite.executemany("INSERT INTO members (member_id, site_id, plan, monthly_price, joined) VALUES (?, 1, 'basic', 20, '2026-01-01')", [(9001,), (9002,)])
    lite.executemany("INSERT INTO plates VALUES (?, ?)", [("RETRY01", 9001), ("LATE002", 9002)])
    lite.executemany("INSERT INTO membership_charges (member_id, charge_date, amount, attempt, status) VALUES (?, ?, 20, ?, ?)", [
        (9001, "2026-05-01", 1, "declined"), (9001, "2026-05-04", 2, "approved"),
        (9001, "2026-06-01", 1, "declined"), (9001, "2026-06-04", 2, "approved"),
        (9002, "2026-04-01", 1, "approved"), (9002, "2026-05-01", 1, "declined"), (9002, "2026-05-04", 2, "declined"),
        (9002, "2026-06-01", 1, "declined")])
    plates = plates + ["RETRY01", "LATE002"]
    pg.pg.copy_chain(pg.con, lite)
    assert pg.pg.decide(pg.con, "RETRY01")["answer"] == "open"  # each month was paid on the second try
    assert pg.pg.decide(pg.con, "LATE002")["answer"] == "attendant"  # two months in a row with no approved charge
    counts = lambda table: pg.con.run(f"SELECT COUNT(*) FROM {table}")[0][0]
    assert [counts(t) for t in ("sites", "members", "plates")] == [6, 1502, 1502]
    assert counts("membership_charges") == lite.execute("SELECT COUNT(*) FROM membership_charges").fetchone()[0]
    rng = random.Random(2)
    answers = {}
    for plate in plates + [pg.chain.plate(rng) for _ in range(50)]:
        expected = pg.gate.decide(lite, plate)
        assert pg.pg.decide(pg.con, plate) == expected, plate
        answers[expected["answer"]] = answers.get(expected["answer"], 0) + 1
    assert set(answers) == {"open", "pay", "attendant"} and answers["attendant"] >= 10
    pg.con.run("ANALYZE")
    plan = " ".join(row[0] for row in pg.con.run("EXPLAIN " + pg.pg.FIND_MEMBER.replace(":plate", "'ABC1234'")))
    assert "plates_pkey" in plan and "members_pkey" in plan  # found by key, not by reading the tables through


def test_the_service_on_postgresql_takes_events_and_says_what_it_cannot_do(pg):
    from fastapi.testclient import TestClient
    lite = pg.store.open_store()
    plates = pg.chain.build(lite, members=100, sites=2)
    pg.pg.copy_chain(pg.con, lite)
    backend = pg.api.PostgresBackend(pg.connect)
    client = TestClient(pg.api.create_app(backend, SECRET, clock=lambda: NOW))
    assert client.get("/healthz").json() == {"database": "up", "writable": True}
    box = pg.outbox.Outbox(2)
    for n in range(30):
        box.add("reading", "2026-06-06 12:00:00", {"device_id": 1, "value": 50.0 + n})
    assert box.flush(pg.sender.over_http(client, "", site(pg.gate, 2)["Authorization"].removeprefix("Bearer ")), size=7)
    assert held_in_postgres(pg.con, 2) == list(range(1, 31))
    assert pg.con.run("SELECT body->>'value' FROM events WHERE site_id = 2 AND seq = 30") == [["79.0"]]
    assert client.get(f"/gate/{plates[0]}", headers=site(pg.gate, 2)).json() == pg.gate.decide(lite, plates[0])
    assert client.get("/alerts", headers=token(pg.gate, {"role": "head_office"})).status_code == 501
    assert backend.idle.qsize() == 1  # one connection, used again each time


def test_a_lost_database_connection_is_a_try_later_and_then_the_service_recovers(pg):
    from fastapi.testclient import TestClient
    backend = pg.api.PostgresBackend(pg.connect)
    client = TestClient(pg.api.create_app(backend, SECRET, clock=lambda: NOW))
    post = lambda first, last: client.post("/sites/1/events", json={"events": gate_events(first, last), "oldest": 1}, headers=site(pg.gate, 1))
    assert post(1, 3).json() == {"held": 3}
    pg.server.admin.run("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :name AND pid <> pg_backend_pid()", name=pg.name)
    assert post(4, 6).status_code == 503      # the kept connection is dead
    assert post(4, 6).json() == {"held": 6}   # it was thrown away, and a new one works
    unreachable = pg.api.PostgresBackend(lambda: pg.pg.connect("127.0.0.1", 9, password="x", timeout=1))
    down = TestClient(pg.api.create_app(unreachable, SECRET, clock=lambda: NOW))
    assert down.get("/healthz").status_code == 503
    assert down.post("/sites/1/events", json={"events": [], "oldest": 1}, headers=site(pg.gate, 1)).status_code == 503


def test_data_postgresql_refuses_is_a_refusal_for_good_and_costs_no_connection(pg):
    """The service checks events before the database sees them. This is for whatever gets past that check."""
    from fastapi.testclient import TestClient
    backend = pg.api.PostgresBackend(pg.connect)
    client = TestClient(pg.api.create_app(backend, SECRET, clock=lambda: NOW))
    post = lambda events, oldest=1: client.post("/sites/1/events", json={"events": events, "oldest": oldest}, headers=site(pg.gate, 1))
    assert post(gate_events(1, 3)).json() == {"held": 3}
    with pytest.raises(pg.pg.Rejected):
        pg.pg.receive(pg.con, 1, gate_events(4, 6), 5)  # the receiver's own check, with no service in front of it
    fourth = gate_events(4, 4)[0]
    for spoil in [{"ts": "2026-02-30 12:00:00"}, {"body": {"plate": "ABC\x000001"}}]:
        with pytest.raises(pg.pg.Rejected):
            pg.pg.receive(pg.con, 1, [{**fourth, **spoil}], 1)
    with pytest.raises(pg.pg.Rejected):
        pg.pg.receive(pg.con, 1, [], 2**63 + 1)  # a gap that ends past the largest number the database holds
    # Through the service, with a date spoiled after the service's own check, so that the database is the one to refuse.
    real = backend.receive
    backend.receive = lambda site_id, events, oldest: real(site_id, [{**event, "ts": "2026-02-30 12:00:00"} for event in events], oldest)
    for _ in range(3):
        assert post([fourth]).status_code == 422
    backend.receive = real
    assert backend.idle.qsize() == 1  # three refusals, and still the one connection
    assert held_in_postgres(pg.con, 1) == [1, 2, 3] and pg.con.run("SELECT COUNT(*) FROM gaps")[0][0] == 0
    assert post(gate_events(4, 5)).json() == {"held": 5}


def test_the_request_for_a_database_token_is_the_one_azure_documents():
    """A stand-in for the address Azure gives a container app. This has never run against the real one."""
    if not HAVE_WEB or importlib.util.find_spec("pg8000") is None:
        pytest.skip("needs fastapi, httpx and pg8000")
    pg_store = modules().pg
    seen = {}

    class StandIn(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.update(path=self.path, header=self.headers.get("X-IDENTITY-HEADER"))
            body = json.dumps({"access_token": "a-made-up-token", "expires_on": "1"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), StandIn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        environ = {"IDENTITY_ENDPOINT": f"http://127.0.0.1:{server.server_port}/msi/token", "IDENTITY_HEADER": "made-up-header",
                   "AZURE_CLIENT_ID": "made-up-client"}
        assert pg_store.managed_identity_token(environ) == "a-made-up-token"
    finally:
        server.shutdown()
    assert seen["header"] == "made-up-header"
    assert seen["path"].startswith("/msi/token?")
    for part in ["resource=https%3A%2F%2Fossrdbms-aad.database.windows.net", "api-version=2019-08-01", "client_id=made-up-client"]:
        assert part in seen["path"]


# --- The container files --------------------------------------------------------------------------------------

def test_the_container_runs_as_an_ordinary_user_and_holds_only_what_it_needs():
    dockerfile = (FOLDER / "Dockerfile").read_text(encoding="utf-8")
    lines = [line.strip() for line in dockerfile.splitlines() if line.strip() and not line.startswith("#")]
    assert lines.index("USER 10001") < next(i for i, line in enumerate(lines) if line.startswith("CMD"))
    assert not any(line.startswith("USER root") or line == "USER 0" for line in lines[lines.index("USER 10001"):])
    assert "HEALTHCHECK" in dockerfile and "/healthz" in dockerfile
    copied = set(re.findall(r"[\w.]+\.(?:py|txt)", " ".join(line for line in lines if line.startswith("COPY"))))
    allowed = {line[1:] for line in (FOLDER / ".dockerignore").read_text(encoding="utf-8").split() if line.startswith("!")}
    assert copied == allowed == {"requirements.txt", "api.py", "gate.py", "store.py", "pg_store.py"}
    assert (FOLDER / ".dockerignore").read_text(encoding="utf-8").splitlines()[1] == "*"  # everything else stays out of the build


def test_every_package_in_the_container_is_pinned_to_one_version():
    wanted = [line for line in (FOLDER / "requirements.txt").read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
    assert len(wanted) == 3 and all(re.fullmatch(r"[a-z0-9]+==\d+(\.\d+)+", line) for line in wanted)


def test_the_local_compose_file_holds_no_password():
    text = (FOLDER / "compose.yaml").read_text(encoding="utf-8")
    values = re.findall(r"^\s+(?:POSTGRES_PASSWORD|PGPASSWORD|OPENGATE_SECRET|OPENGATE_DATABASE_PASSWORD):\s*(.+)$", text, re.M)
    assert len(values) == 6 and all(re.fullmatch(r"\$\{OPENGATE_LOCAL_(PASSWORD|SECRET):\?[^}]+\}", value) for value in values)
    assert all(port.startswith("127.0.0.1:") for port in re.findall(r'ports: \["([^"]+)"\]', text))  # nothing is offered to the network
    assert len(re.findall(r'ports: \["([^"]+)"\]', text)) == 4


# --- The Terraform ------------------------------------------------------------------------------------------------

INFRA = FOLDER / "infra"
TF_FILES = sorted(path for path in INFRA.rglob("*.tf") if ".terraform" not in path.parts)


def terraform():
    """Where Terraform is, or None. winget installs it outside PATH for shells that were already open."""
    found = shutil.which("terraform")
    packages = pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    return found or next((str(path) for path in packages.glob("Hashicorp.Terraform*/terraform.exe")), None)


def test_the_terraform_is_formatted_valid_and_passes_its_own_tests():
    """Plan-only tests against a made-up provider: they check the code's wiring and never sign in to Azure."""
    if not terraform() or not (INFRA / ".terraform").exists():
        pytest.skip("needs Terraform, and `terraform init -backend=false` run once in 16_opengate/infra")
    run = lambda *args: subprocess.run([terraform(), *args, "-no-color"], cwd=INFRA, capture_output=True, text=True, timeout=600)
    assert run("fmt", "-check", "-recursive").returncode == 0
    assert "The configuration is valid" in run("validate").stdout
    tests = run("test")
    assert tests.returncode == 0 and "Success! 18 passed, 0 failed." in tests.stdout, tests.stdout[-2000:]


def test_the_terraform_holds_no_names_keys_or_addresses_of_its_own():
    text = "\n".join(path.read_text(encoding="utf-8") for path in [*TF_FILES, INFRA / "example.tfvars"])
    assert text.isascii()
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", (INFRA / "example.tfvars").read_text(encoding="utf-8"))
    assert not re.search(r"(?i)(password|client_secret|access_key|sas_token)\s*=\s*\"", text)  # nothing that looks like a stored key
    assert set(re.findall(r"[\w.+-]+@[\w.-]+\.\w+", text)) == {"alerts@example.com"}
    for name in ["alert_email", "github_repository", "github_environment"]:  # whoever runs it has to say, so nobody inherits a default
        block = re.search(rf'variable "{name}" \{{.*?\n\}}', (INFRA / "variables.tf").read_text(encoding="utf-8"), re.S).group()
        assert "default" not in block
    ignored = (INFRA / ".gitignore").read_text(encoding="utf-8").split()
    assert {".terraform/", "*.tfstate", "*.tfvars", "!example.tfvars"} <= set(ignored)
    assert 'backend "azurerm" {}' in (INFRA / "versions.tf").read_text(encoding="utf-8")  # the state account is named at run time


def test_the_terraform_gives_the_service_the_settings_it_reads():
    """A setting the container is given and the code never reads, or the other way round, fails here."""
    given = set(re.findall(r'name\s+= "([A-Z_]+)"', (INFRA / "modules" / "region" / "main.tf").read_text(encoding="utf-8")))
    code = (FOLDER / "api.py").read_text(encoding="utf-8") + (FOLDER / "pg_store.py").read_text(encoding="utf-8")
    read = set(re.findall(r'environ(?:\.get\(|\[)"([A-Z_]+)"', code))
    assert given == {"OPENGATE_DATABASE_HOST", "OPENGATE_DATABASE_NAME", "OPENGATE_DATABASE_USER", "OPENGATE_FRONT_DOOR_ID",
                     "OPENGATE_REGION", "OPENGATE_SECRET", "AZURE_CLIENT_ID"}
    assert given <= read
    # What the code reads and Azure is not given: the local stand-ins, and the two values Azure itself puts in a container.
    assert read - given == {"OPENGATE_DATABASE_PASSWORD", "OPENGATE_DATABASE_PORT", "OPENGATE_SQLITE", "IDENTITY_ENDPOINT", "IDENTITY_HEADER"}
    assert "gate_port = 8000" in (INFRA / "modules" / "region" / "main.tf").read_text(encoding="utf-8")
    assert "EXPOSE 8000" in (FOLDER / "Dockerfile").read_text(encoding="utf-8")


# --- The workflow drafts ------------------------------------------------------------------------------------------

WORKFLOWS = sorted((FOLDER / "workflows").glob("*.yml"))


def test_the_workflow_drafts_are_where_github_will_not_run_them_and_say_so():
    assert [path.name for path in WORKFLOWS] == ["deploy.yml", "failover-drill.yml", "plan.yml", "teardown.yml"]
    assert not list(ROOT.glob(".github/workflows/*opengate*"))
    for path in WORKFLOWS:
        assert path.read_text(encoding="utf-8").startswith("# DRAFT. This workflow has never run.")


def test_the_workflow_drafts_parse_and_sign_in_without_a_stored_key():
    yaml = pytest.importorskip("yaml")
    for path in WORKFLOWS:
        text = path.read_text(encoding="utf-8")
        flow = yaml.safe_load(text)
        assert flow["permissions"] == {"contents": "read"}  # nothing more unless a job asks
        assert flow["concurrency"]["group"] == "opengate-terraform"  # one Terraform run at a time across all four
        for name, job in flow["jobs"].items():
            signs_in = "azure/login@v2" in str(job) or "ARM_USE_OIDC" in job.get("env", {})
            assert signs_in == (job.get("environment") == "test"), (path.name, name)  # a token only inside the environment
            assert signs_in == (job.get("permissions", {}).get("id-token") == "write"), (path.name, name)
        assert set(re.findall(r"secrets\.(\w+)", text)) <= {"ALERT_EMAIL"}  # no client secret, no password
        assert not re.search(r"(?i)client-secret|ARM_CLIENT_SECRET|creds:", text)
        assert not re.search(r"-var[ =]\S*(password|secret)", text)


def test_the_workflow_drafts_ask_terraform_only_for_things_it_has():
    outputs = set(re.findall(r'^output "(\w+)"', (INFRA / "outputs.tf").read_text(encoding="utf-8"), re.M))
    resources = set()
    for path in TF_FILES:
        prefix = "module.region_{}." if "modules" in path.parts else ""
        for kind, name in re.findall(r'^resource "(\w+)" "(\w+)"', path.read_text(encoding="utf-8"), re.M):
            resources |= {prefix.format(region) + f"{kind}.{name}" for region in "ab"}
    asked, aimed = set(), set()
    for path in WORKFLOWS:
        text = path.read_text(encoding="utf-8")
        asked |= set(re.findall(r"terraform output -raw (\w+)", text))
        aimed |= set(re.findall(r"-target=(\S+)", text))
    assert len(asked) >= 9 and asked <= outputs
    assert len(aimed) == 9 and aimed <= resources
    drill = (FOLDER / "workflows" / "failover-drill.yml").read_text(encoding="utf-8")
    assert "--promote-mode standalone --promote-option forced --yes" in drill  # Microsoft's syntax for an outage
    # The identity GitHub signs in as must outlive the teardown, or the next deploy has nobody to sign in as.
    teardown = (FOLDER / "workflows" / "teardown.yml").read_text(encoding="utf-8")
    assert "terraform destroy" in teardown and not any("identity" in target or "key_vault" in target for target in re.findall(r"-target=(\S+)", teardown))
    # A new signing key signs every site out, so one is made only when the vault answered and said it holds none.
    deploy = (FOLDER / "workflows" / "deploy.yml").read_text(encoding="utf-8").splitlines()
    makes_a_key = [n for n, line in enumerate(deploy) if "az keyvault secret set" in line]
    assert len(makes_a_key) == 1 and deploy[makes_a_key[0] - 1].strip() == 'if [ "$found" = "0" ]; then'
    assert not any("keyvault secret show" in line for line in deploy)  # a failed `show` looks the same as "no key"


# --- The saved drill ----------------------------------------------------------------------------------------------

def test_the_drill_figures_on_the_page_are_the_saved_results():
    page = " ".join((FOLDER / "README.md").read_text(encoding="utf-8").split())
    saved = json.loads((FOLDER / "drill_results.json").read_text(encoding="utf-8"))
    kept, forgetful, untouched = (saved[name] for name in ["replica_5s_behind_sites_keep_acknowledged_events",
                                                           "replica_5s_behind_sites_forget_acknowledged_events",
                                                           "replication_left_alone_sites_forget_acknowledged_events"])
    row = lambda words, key, show=lambda value: f"{value:,}": f"| {words} | " + " | ".join(show(run[key]) for run in (kept, forgetful, untouched)) + " |"
    for line in [row("Events sent by the 27 sites in the drill", "events_sent"),
                 row("Events region B was missing when it took over", "events_region_b_was_missing_when_it_took_over"),
                 row("Events the sites sent again", "events_sent_again_after_the_switch"),
                 row("Events missing from region B when the drill ended", "events_lost"),
                 row("Events applied twice in the drill", "events_applied_twice"),
                 row("Seconds until the probe gave up on region A", "seconds_until_the_outage_was_noticed", str),
                 row("Seconds PostgreSQL took to promote the replica", "seconds_the_promotion_took", str),
                 row("Seconds until region B took writes", "seconds_until_writes_were_accepted_again", str),
                 row(f"Gate lookups with no answer, out of {kept['gate_lookups']}", "gate_lookups_with_no_answer")]:
        assert line in page, line
    # The sentences under the table say the same things in words, so they are held to the same numbers.
    assert f"Region B came up {kept['events_region_b_was_missing_when_it_took_over']:,} events short, the sites sent those" in page
    assert f"{forgetful['events_lost']:,} events are gone" in page
    times = [run["seconds_the_promotion_took"] for run in (kept, forgetful, untouched)]
    assert f"took between {min(times)} and {max(times)} seconds" in page
    assert f"about {kept['events_per_second']:.0f} events a second" in page
    assert "PostgreSQL 17 servers" in page and all(run["postgresql"].startswith("17.") for run in (kept, forgetful, untouched))

    # What the drill is meant to show, read from the saved runs themselves.
    for run in (kept, forgetful, untouched):
        assert run["events_applied_twice"] == 0 and run["events_missing_without_a_gap_recorded"] == 0 and run["events_still_waiting_at_the_end"] == 0
        assert run["events_held_at_the_end"] + run["events_lost"] == run["events_sent"]
        assert run["settings"]["sites"] == 27 and run["gate_lookups"] == kept["gate_lookups"]
    assert kept["events_lost"] == 0 and kept["events_sent_again_after_the_switch"] == kept["events_region_b_was_missing_when_it_took_over"] > 0
    assert forgetful["events_lost"] == forgetful["events_region_b_was_missing_when_it_took_over"] > 0 and forgetful["events_sent_again_after_the_switch"] == 0
    assert kept["the_replica_had_stopped_receiving"] and forgetful["the_replica_had_stopped_receiving"]
    assert "Not a drill on Azure" in saved["what_this_is"] and "nothing here has run on Azure yet" in page
    tests = len(re.findall(r"^def test_", (ROOT / "tests" / "test_opengate_service.py").read_text(encoding="utf-8"), re.M)) + 9
    assert f"`tests/test_opengate_service.py` has {tests} more" in page  # 9 more than the functions: three of them run several times over
    breaks = (FOLDER / "break_it.py").read_text(encoding="utf-8")
    assert f"on purpose {breaks.count(', SERVICE),') + 25} times" in page and "The first 25 breaks" in breaks
