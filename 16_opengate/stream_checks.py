"""
Project 14's six till checks, run while the events are still arriving.

Project 14 runs the checks once, over four months of history. Here the same SQL views are read after each
batch of events lands, and anything newly flagged is raised as an alert, once. The SQL is not copied:
store.py loads checks.sql from project 14, so there is one definition of each check.
"""

import json

# What makes a flagged row one thing to alert on. A row flagged again on the next pass is the same alert.
CHECKS = {
    "free_wash_check": ["employee_id"],
    "refund_check": ["txn_id"],
    "off_shift_check": ["txn_id"],
    "unpaid_member_check": ["member_id", "first_unpaid_month"],
    "cash_check": ["site_id", "day"],
    "shared_membership_check": ["member_id"],
}


def flagged(db, check):
    """The rows a check flags right now, as dicts."""
    cursor = db.execute(f"SELECT * FROM {check} WHERE flagged")
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def flagged_keys(db, check):
    return {tuple(row[column] for column in CHECKS[check]) for row in flagged(db, check)}


def raise_alerts(db, now):
    """Read every check and save an alert for each flagged row that has not been alerted before.
    Returns the new alerts. `now` is the time to stamp them with."""
    new = []
    with db:
        for check, key_columns in CHECKS.items():
            for row in flagged(db, check):
                key = "/".join(str(row[column]) for column in key_columns)
                saved = db.execute("INSERT OR IGNORE INTO alerts VALUES (?, ?, ?, ?, ?)",
                                   (check, key, row["site_id"], now, json.dumps(row))).rowcount
                if saved:
                    new.append({"check": check, "key": key, "site_id": row["site_id"], "raised_at": now})
    return new


def silent_devices(db, now, seconds=30):
    """Devices that have sent nothing for `seconds`. A whole site in this list is a site that has gone dark."""
    rows = db.execute("""SELECT site_id, device_id, last_seen FROM devices
                         WHERE (julianday(?) - julianday(last_seen)) * 86400 > ? ORDER BY site_id, device_id""", (now, seconds))
    return [{"site_id": site, "device_id": device, "last_seen": seen} for site, device, seen in rows]
