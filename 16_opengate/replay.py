"""
Play project 14's four months of till data as a live stream, and see when each planted leak is caught.

    python replay.py

Project 14 found the six leaks by reading the whole four months at the end. Here the same rows arrive in
time order through each site's store-and-forward queue, the checks run at the end of every day, and the
question is how many days pass before each leak raises its first alert.

Writes replay_results.json. All data is made up.
"""

import importlib.util
import json
import random
import sqlite3
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import stream_checks
from outbox import Outbox
from store import TABLES, TILLS, open_store, receive

HERE = Path(__file__).parent
HEAD_OFFICE = 0  # card charges and bank deposits come from head office systems, sent as site 0


def make_data():
    """Project 14's data generator, loaded from its own folder by path."""
    spec = importlib.util.spec_from_file_location("revenue_protection_make_data", TILLS / "make_data.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copy_reference(source, db):
    """What the cloud already knows before the day starts: sites, staff, the schedule and the member list."""
    for table in ["sites", "employees", "shifts", "members"]:
        rows = source.execute(f"SELECT * FROM {table}").fetchall()
        db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)
    db.commit()


def stream(source):
    """Every till row, card charge and bank deposit as (time, site, kind, body), in the order they happened.
    A card is charged at 06:00, and the bank reports a day's deposit at 10:00 the next morning."""
    events = []
    names = TABLES["till"][1]
    for row in source.execute(f"SELECT {', '.join(names)} FROM transactions"):
        body = dict(zip(names, row))
        events.append((body["ts"], body["site_id"], "till", body))
    names = TABLES["charge"][1]
    for row in source.execute(f"SELECT {', '.join(names)} FROM membership_charges ORDER BY charge_id"):
        body = dict(zip(names, row))
        events.append((body["charge_date"] + " 06:00:00", HEAD_OFFICE, "charge", body))
    for site, day, cash in source.execute("SELECT site_id, day, cash_deposited FROM deposits"):
        reported = (date.fromisoformat(day) + timedelta(days=1)).isoformat() + " 10:00:00"
        events.append((reported, HEAD_OFFICE, "deposit", {"site_id": site, "day": day, "cash_deposited": cash}))
    events.sort(key=lambda event: event[0])  # a stable sort: rows with the same time keep their order
    return events


def replay(source, check_every_days=1, outage=None, repeat_chance=0.0, seed=1):
    """Send the whole history through the queues into a new store, running the checks as the days end.

    `outage` is a (from, to) pair of timestamps when the cloud cannot be reached. `repeat_chance` is how often
    a batch is delivered a second time, as happens when a reply is lost and the site sends again.
    Returns the store and every alert in the order raised."""
    rng = random.Random(seed)
    db = open_store()
    copy_reference(source, db)
    boxes = {}
    alerts = []
    now = [""]

    def send(site_id, events, oldest):
        if outage and outage[0] <= now[0] < outage[1]:
            raise ConnectionError("cloud unreachable")
        held = receive(db, site_id, events, oldest)
        if rng.random() < repeat_chance:
            receive(db, site_id, events, oldest)
        return held

    def end_of_hour(stamp):
        now[0] = stamp
        for box in boxes.values():
            box.flush(send)

    history = stream(source)
    first_day = date.fromisoformat(history[0][0][:10])
    hour, days_done = history[0][0][:13], 0
    for ts, site_id, kind, body in history:
        if ts[:13] != hour:
            end_of_hour(hour + ":59:59")
            day_number = (date.fromisoformat(ts[:10]) - first_day).days
            if day_number // check_every_days > days_done // check_every_days:
                alerts += stream_checks.raise_alerts(db, hour[:10] + " 23:59:59")
            hour, days_done = ts[:13], day_number
        boxes.setdefault(site_id, Outbox(site_id)).add(kind, ts, body)
    end_of_hour("9999-12-31 23:59:59")  # a last flush, after any outage is over
    alerts += stream_checks.raise_alerts(db, hour[:10] + " 23:59:59")
    return db, alerts


def day_caught(alerts, first_day, wanted):
    """The day of the data (1 is the first) on which the first alert matching `wanted` was raised."""
    days = [(date.fromisoformat(alert["raised_at"][:10]) - first_day).days + 1 for alert in alerts if wanted(alert)]
    return min(days) if days else None


def summary(db, alerts, key):
    """When each planted leak was first caught, and how many alerts were raised for rows that later stopped being flagged."""
    first_day = date.fromisoformat(db.execute("SELECT MIN(ts) FROM transactions").fetchone()[0][:10])
    details = {(check, alert_key): json.loads(text) for check, alert_key, text in db.execute("SELECT check_name, key, details FROM alerts")}

    def about(check, column, values):
        return lambda alert: alert["check"] == check and details[alert["check"], alert["key"]][column] in values

    caught = {
        "free_washes": day_caught(alerts, first_day, about("free_wash_check", "employee_id", {key["free_washes"]["employee_id"]})),
        "refunds": day_caught(alerts, first_day, about("refund_check", "employee_id", {key["refunds"]["employee_id"]})),
        "off_shift": day_caught(alerts, first_day, about("off_shift_check", "employee_id", {key["off_shift"]["employee_id"]})),
        "unpaid_members": day_caught(alerts, first_day, about("unpaid_member_check", "member_id", set(key["unpaid"]["member_ids"]))),
        "cash": day_caught(alerts, first_day, about("cash_check", "closed_by", {key["cash"]["employee_id"]})),
        "shared_plans": day_caught(alerts, first_day, about("shared_membership_check", "member_id", set(key["sharing"]["member_ids"]))),
    }
    still_flagged = {(check, "/".join(str(part) for part in row)) for check in stream_checks.CHECKS for row in stream_checks.flagged_keys(db, check)}
    return {
        "days_of_data": key["days"],
        "events": db.execute("SELECT SUM(seq) FROM checkpoints").fetchone()[0],
        "alerts": len(alerts),
        "alerts_no_longer_flagged_at_the_end": sum((alert["check"], alert["key"]) not in still_flagged for alert in alerts),
        "day_first_caught": caught,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "pos.db"
        key = make_data().build(path)
        source = sqlite3.connect(path)
        started = datetime.now()
        db, alerts = replay(source)
        source.close()
    results = summary(db, alerts, key)
    (HERE / "replay_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
    print(f"Replayed in {(datetime.now() - started).total_seconds():.0f} seconds")
