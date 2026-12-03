"""
The cloud side of one region: its database, and the receiver that puts each site's events into it once.

The till tables and the six checks are project 14's own files, read from 14_revenue_protection_sql.
Here that database is SQLite. On Azure it is PostgreSQL, and the receiver's rule stays the same.
"""

import json
import sqlite3
from pathlib import Path

HERE = Path(__file__).parent
TILLS = HERE.parent / "14_revenue_protection_sql"

EXTRA = """
CREATE TABLE plates (plate TEXT PRIMARY KEY, member_id INTEGER NOT NULL REFERENCES members);

-- The last event number held from each site. It moves in the same transaction as the events it counts.
CREATE TABLE checkpoints (site_id INTEGER PRIMARY KEY, seq INTEGER NOT NULL);

-- Events a site could no longer resend. Anything in here is data lost, written down so it is never silent.
CREATE TABLE gaps (site_id INTEGER NOT NULL, first_seq INTEGER NOT NULL, last_seq INTEGER NOT NULL);

CREATE TABLE devices (
    site_id   INTEGER NOT NULL,
    device_id INTEGER NOT NULL,
    last_seen TEXT NOT NULL,
    readings  INTEGER NOT NULL,
    PRIMARY KEY (site_id, device_id)
);

CREATE TABLE gate_log (
    site_id INTEGER NOT NULL,
    seq     INTEGER NOT NULL,
    ts      TEXT NOT NULL,
    plate   TEXT NOT NULL,
    answer  TEXT NOT NULL,
    PRIMARY KEY (site_id, seq)
);

CREATE TABLE alerts (
    check_name TEXT NOT NULL,
    key        TEXT NOT NULL,
    site_id    INTEGER,
    raised_at  TEXT NOT NULL,
    details    TEXT NOT NULL,
    PRIMARY KEY (check_name, key)
);
"""

# Which table each kind of event lands in, and the columns it carries.
TABLES = {
    "till": ("transactions", ["txn_id", "site_id", "employee_id", "ts", "kind", "package", "list_price", "discount_code",
                              "discount", "paid", "tender", "member_id", "refund_of"]),
    "charge": ("membership_charges", ["member_id", "charge_date", "amount", "attempt", "status"]),
    "deposit": ("deposits", ["site_id", "day", "cash_deposited"]),
    "signup": ("members", ["member_id", "site_id", "plan", "monthly_price", "joined", "cancelled", "sold_by"]),
}


def open_store(path=":memory:", **options):
    """A new, empty region database: project 14's tables and checks plus the tables above.
    `options` go to sqlite3.connect: the web service passes check_same_thread=False and guards the database with a lock."""
    db = sqlite3.connect(path, **options)
    db.executescript((TILLS / "schema.sql").read_text(encoding="utf-8"))
    db.executescript(EXTRA)
    db.executescript((TILLS / "checks.sql").read_text(encoding="utf-8"))
    return db


def checkpoint(db, site_id):
    row = db.execute("SELECT seq FROM checkpoints WHERE site_id = ?", (site_id,)).fetchone()
    return row[0] if row else 0


def apply(db, site_id, event):
    """Write one event into its table."""
    body = event["body"]
    if event["kind"] == "reading":
        db.execute("""INSERT INTO devices VALUES (?, ?, ?, 1)
                      ON CONFLICT (site_id, device_id) DO UPDATE SET last_seen = excluded.last_seen, readings = readings + 1""",
                   (site_id, body["device_id"], event["ts"]))
    elif event["kind"] == "gate":
        db.execute("INSERT INTO gate_log VALUES (?, ?, ?, ?, ?)", (site_id, event["seq"], event["ts"], body["plate"], body["answer"]))
    else:
        table, columns = TABLES[event["kind"]]
        db.execute(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                   [body.get(column) for column in columns])


def receive(db, site_id, events, oldest=None):
    """Apply a batch from one site and return the last event number now held.

    Each site numbers its events 1, 2, 3 and so on. An event numbered at or below the checkpoint is one we
    already hold, so it is skipped. An event that skips ahead stops the batch, and the site sends again from
    the number returned. So whatever a site resends, each event is applied once and in order.

    `oldest` is the lowest number the site can still send. If that is past the next one we need, the events
    between are gone for good: they are written to `gaps` and the checkpoint moves on. A batch whose own first
    event is older than `oldest` contradicts itself and is refused: taking it would write that event down as lost."""
    if events and oldest is not None and oldest > events[0]["seq"]:
        raise ValueError("oldest is later than the first event in the batch")
    held = checkpoint(db, site_id)
    with db:  # one transaction: the events and the checkpoint land together or not at all
        if oldest is not None and oldest > held + 1:
            db.execute("INSERT INTO gaps VALUES (?, ?, ?)", (site_id, held + 1, oldest - 1))
            held = oldest - 1
        for event in events:
            if event["seq"] <= held:
                continue
            if event["seq"] != held + 1:
                break
            apply(db, site_id, event)
            held = event["seq"]
        db.execute("INSERT INTO checkpoints VALUES (?, ?) ON CONFLICT (site_id) DO UPDATE SET seq = excluded.seq", (site_id, held))
    return held


def events_lost(db):
    """How many events the gaps table says never arrived."""
    return db.execute("SELECT COALESCE(SUM(last_seq - first_seq + 1), 0) FROM gaps").fetchone()[0]


def events_held(db):
    """How many events this region holds, counted from the checkpoints less the gaps."""
    return db.execute("SELECT COALESCE(SUM(seq), 0) FROM checkpoints").fetchone()[0] - events_lost(db)


def dump(event):
    return json.dumps(event, separators=(",", ":"))
