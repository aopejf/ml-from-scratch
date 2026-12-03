"""
The receiver's rule and the gate's question on PostgreSQL, the database the Azure design uses.

store.py is the same rule on SQLite, with project 14's tables and six checks behind it. This file holds only
what a region needs to take events and answer a gate: the events, the checkpoints, the gaps, and the member
tables the gate reads. The six checks have not been moved to PostgreSQL.

Two things are different from SQLite, and both matter:

- Several copies of the service can talk to one database, so the receiver locks the site's checkpoint row
  before it reads it. Without the lock, two copies given the same batch would both apply it.
- A replica that has not been promoted refuses writes. That is raised as ReadOnly, and the service turns it
  into "try again later", which the site's queue already understands.
"""

import json
import os
import ssl
import urllib.parse
import urllib.request

import pg8000.native
from pg8000.exceptions import DatabaseError

import gate

SCHEMA = """
CREATE TABLE sites (site_id integer PRIMARY KEY, name text NOT NULL, region text NOT NULL);

CREATE TABLE members (
    member_id     integer PRIMARY KEY,
    site_id       integer NOT NULL REFERENCES sites,
    plan          text NOT NULL,
    monthly_price numeric(8, 2) NOT NULL,
    joined        date NOT NULL,
    cancelled     date
);

CREATE TABLE plates (plate text PRIMARY KEY, member_id integer NOT NULL REFERENCES members);

CREATE TABLE membership_charges (
    charge_id   integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    member_id   integer NOT NULL REFERENCES members,
    charge_date date NOT NULL,
    amount      numeric(8, 2) NOT NULL,
    attempt     integer NOT NULL,
    status      text NOT NULL CHECK (status IN ('approved', 'declined'))
);
CREATE INDEX charges_member ON membership_charges (member_id, charge_date);

-- Every event a site sent, as it arrived. There is no unique key on (site_id, seq) on purpose: the checkpoint
-- is what keeps an event from landing twice, and if that rule broke, the copy would show up here to be counted.
CREATE TABLE events (
    site_id integer NOT NULL,
    seq     bigint NOT NULL,
    kind    text NOT NULL,
    ts      timestamp NOT NULL,
    body    jsonb NOT NULL
);
CREATE INDEX events_site_seq ON events (site_id, seq);

-- The last event number held from each site. It moves in the same transaction as the events it counts.
CREATE TABLE checkpoints (site_id integer PRIMARY KEY, seq bigint NOT NULL);

-- Events a site could no longer resend. Anything in here is data lost, written down so it is never silent.
CREATE TABLE gaps (site_id integer NOT NULL, first_seq bigint NOT NULL, last_seq bigint NOT NULL);
"""

FIND_MEMBER = "SELECT m.member_id, m.cancelled FROM plates p JOIN members m USING (member_id) WHERE p.plate = :plate"
PAID_BY_MONTH = """SELECT bool_or(status = 'approved') FROM membership_charges WHERE member_id = :member
                   GROUP BY date_trunc('month', charge_date) ORDER BY date_trunc('month', charge_date) DESC"""
READ_ONLY = "25006"  # PostgreSQL's code for a write sent to a database that is still a replica
BAD_DATA = ("22", "23")  # the first two characters of its codes for data it will not store and rules the data breaks


class ReadOnly(Exception):
    """This database is a replica that has not been promoted, so it cannot take the events yet."""


class Rejected(Exception):
    """The database refused the data itself: a date that does not exist, a number too large. It was rolled
    back, the connection is fine, and sending the same batch again would be refused again."""


def connect(host, port=5432, user="postgres", password=None, database="opengate", secure=False, timeout=5):
    """Open a connection. `secure` turns on TLS with certificate checks, which Azure requires."""
    return pg8000.native.Connection(user, host=host, port=port, database=database, password=password, timeout=timeout,
                                    ssl_context=ssl.create_default_context() if secure else None)


def create(con):
    """Make the tables in a new, empty database."""
    for statement in SCHEMA.split(";\n"):
        if statement.strip():
            con.run(statement)


def in_recovery(con):
    """True while this database is a replica. A promoted replica, like a primary, answers False."""
    return con.run("SELECT pg_is_in_recovery()")[0][0]


def checkpoint(con, site_id):
    rows = con.run("SELECT seq FROM checkpoints WHERE site_id = :site", site=site_id)
    return rows[0][0] if rows else 0


def receive(con, site_id, events, oldest=None):
    """Apply a batch from one site and return the last event number now held. The rule is store.receive's:
    skip what is already held, stop at the first number that skips ahead, write down a gap the site can no
    longer fill, and move the checkpoint in the same transaction as the events."""
    if events and oldest is not None and oldest > events[0]["seq"]:
        raise Rejected("oldest is later than the first event in the batch")
    con.run("BEGIN")
    try:
        con.run("INSERT INTO checkpoints VALUES (:site, 0) ON CONFLICT (site_id) DO NOTHING", site=site_id)
        # FOR UPDATE: a second copy of the service handling the same site waits here until this batch is saved.
        held = con.run("SELECT seq FROM checkpoints WHERE site_id = :site FOR UPDATE", site=site_id)[0][0]
        if oldest is not None and oldest > held + 1:
            con.run("INSERT INTO gaps VALUES (:site, :first, :last)", site=site_id, first=held + 1, last=oldest - 1)
            held = oldest - 1
        fresh = []
        for event in events:
            if event["seq"] <= held:
                continue
            if event["seq"] != held + 1:
                break
            fresh.append(event)
            held = event["seq"]
        if fresh:
            con.run("""INSERT INTO events (site_id, seq, kind, ts, body)
                       SELECT :site, CAST(e->>'seq' AS bigint), e->>'kind', CAST(e->>'ts' AS timestamp), e->'body'
                       FROM jsonb_array_elements(CAST(:batch AS jsonb)) AS e ORDER BY 2""", site=site_id, batch=json.dumps(fresh))
        con.run("UPDATE checkpoints SET seq = :held WHERE site_id = :site", held=held, site=site_id)
        con.run("COMMIT")
    except BaseException as problem:
        try:
            con.run("ROLLBACK")
        except Exception:
            pass  # the connection itself is gone, and the database rolls back on its own
        code = problem.args[0].get("C", "") if isinstance(problem, DatabaseError) and isinstance(problem.args[0], dict) else ""
        if code == READ_ONLY:
            raise ReadOnly("this region is a replica and is not taking writes yet") from problem
        if code[:2] in BAD_DATA:
            raise Rejected(problem.args[0].get("M", "the database refused this batch")) from problem
        raise
    return held


def decide(con, plate):
    """What the gate should do for this plate. The rule is gate.verdict; only the two queries are PostgreSQL's."""
    rows = con.run(FIND_MEMBER, plate=plate)
    return gate.verdict(tuple(rows[0]) if rows else None,
                        lambda member: gate.unpaid_run(paid for (paid,) in con.run(PAID_BY_MONTH, member=member)))


def copy_chain(con, sqlite_db, chunk=5000):
    """Fill the member tables from a SQLite store built by chain.build, so both databases hold the same made-up chain."""
    tables = {
        "sites": ("site_id integer, name text, region text", "SELECT site_id, name, region FROM sites"),
        "members": ("member_id integer, site_id integer, plan text, monthly_price numeric, joined date, cancelled date",
                    "SELECT member_id, site_id, plan, monthly_price, joined, cancelled FROM members"),
        "plates": ("plate text, member_id integer", "SELECT plate, member_id FROM plates"),
        "membership_charges": ("member_id integer, charge_date date, amount numeric, attempt integer, status text",
                               "SELECT member_id, charge_date, amount, attempt, status FROM membership_charges ORDER BY charge_id"),
    }
    for table, (columns, query) in tables.items():
        names = [column.split()[0] for column in columns.split(", ")]
        rows = [dict(zip(names, row)) for row in sqlite_db.execute(query)]
        for start in range(0, len(rows), chunk):
            con.run(f"""INSERT INTO {table} ({', '.join(names)})
                        SELECT {', '.join(names)} FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS r ({columns})""",
                    rows=json.dumps(rows[start:start + chunk]))


def tally(con):
    """What this database holds, counted from the rows themselves and not from the checkpoints."""
    rows, distinct = con.run("SELECT COUNT(*), COUNT(DISTINCT (site_id, seq)) FROM events")[0]
    return {
        "event_rows": rows,
        "events_applied_twice": rows - distinct,
        "events_lost": int(con.run("SELECT COALESCE(SUM(last_seq - first_seq + 1), 0) FROM gaps")[0][0]),  # SUM gives a Decimal
        # A site's rows should be every number from 1 to its checkpoint, less its gaps. Anything else is a hole.
        "events_missing_without_a_gap_recorded": int(con.run("""
            SELECT COALESCE(SUM(c.seq - COALESCE(e.held, 0) - COALESCE(g.lost, 0)), 0) FROM checkpoints c
            LEFT JOIN (SELECT site_id, COUNT(DISTINCT seq) AS held FROM events GROUP BY site_id) e USING (site_id)
            LEFT JOIN (SELECT site_id, SUM(last_seq - first_seq + 1) AS lost FROM gaps GROUP BY site_id) g USING (site_id)""")[0][0]),
        "checkpoints": {site: seq for site, seq in con.run("SELECT site_id, seq FROM checkpoints ORDER BY site_id")},
    }


# --- Signing in on Azure --------------------------------------------------------------------------------------

DATABASE_RESOURCE = "https://ossrdbms-aad.database.windows.net"  # the name Entra ID knows Azure's PostgreSQL by


def managed_identity_token(environ=os.environ, timeout=5):
    """Ask Azure for a short-lived token that stands in for a database password.

    A container app with a managed identity is given IDENTITY_ENDPOINT and IDENTITY_HEADER. This follows
    Microsoft's documented request. It has been tested against a stand-in for that endpoint and has never
    run on Azure."""
    query = {"resource": DATABASE_RESOURCE, "api-version": "2019-08-01"}
    if environ.get("AZURE_CLIENT_ID"):
        query["client_id"] = environ["AZURE_CLIENT_ID"]  # which identity, when the app has more than one
    request = urllib.request.Request(environ["IDENTITY_ENDPOINT"] + "?" + urllib.parse.urlencode(query),
                                     headers={"X-IDENTITY-HEADER": environ["IDENTITY_HEADER"]})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return json.load(reply)["access_token"]


def connect_from_environment(environ=os.environ):
    """The connection the service uses. With OPENGATE_DATABASE_PASSWORD it signs in with that password, which is
    how the local drill runs. Without one it asks for a managed identity token and requires TLS, as on Azure."""
    password = environ.get("OPENGATE_DATABASE_PASSWORD")
    return connect(environ["OPENGATE_DATABASE_HOST"], int(environ.get("OPENGATE_DATABASE_PORT", "5432")),
                   environ.get("OPENGATE_DATABASE_USER", "postgres"), password or managed_identity_token(environ),
                   environ.get("OPENGATE_DATABASE_NAME", "opengate"), secure=password is None)
