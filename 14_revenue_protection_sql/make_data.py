"""
Invent four months of point-of-sale data for a made-up six-site car wash chain, and plant six leaks in it.

    python make_data.py

Writes data/pos.db (SQLite) and data/answer_key.json. The answer key says who and what was planted, so the
SQL in checks.sql can be marked: did it find every leak, and did it accuse anyone honest?

All of it is made up. No real company, site, employee or customer is involved.

The six leaks:
  1. Free washes     One attendant gives away far more free washes than anyone else at the site.
  2. Refunds         One attendant refunds old cash sales, some of them twice, and a few sales that never happened.
  3. Off shift       One login keeps ringing up staff-discount sales at hours its owner is not on the schedule.
  4. Unpaid members  Some members' cards have failed for months, nobody cancelled them, and they still wash.
  5. Cash            One site's bank deposit comes up short on the days one person closes.
  6. Shared plans    Some memberships are washing several cars a day.
"""

import json
import random
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
START = date(2025, 6, 1)
SITES = 6
PACKAGES = {"Basic": 10.0, "Deluxe": 15.0, "Ultimate": 20.0}  # price of one wash
PLANS = {"Basic": 22.0, "Deluxe": 30.0, "Ultimate": 38.0}  # monthly price of the unlimited plan for that wash
EARLY, LATE = (7, 14), (14, 21)  # the two shifts: 07:00 to 14:00 and 14:00 to 21:00
HOURS = list(range(7, 21))
BUSY = [2, 4, 6, 8, 9, 10, 10, 9, 8, 8, 9, 8, 5, 3]  # how busy each hour is, 07:00 first
WEEKDAY = [0.85, 0.85, 0.9, 0.95, 1.1, 1.3, 1.15]  # Monday first


def build(path, days=120, cars_per_day=320, members_per_site=1200, seed=7, plant=True):
    """Write the database to `path` and return the answer key. With plant=False every leak is left out."""
    rng = random.Random(seed)
    all_days = [START + timedelta(days=i) for i in range(days)]
    end = all_days[-1]

    sites = [(s, f"Site {s:02d}", "North" if s <= SITES // 2 else "South") for s in range(1, SITES + 1)]
    employees = []
    for s, _, _ in sites:
        for k in range(1, 11):
            role = "manager" if k == 1 else "assistant manager" if k == 2 else "attendant"
            employees.append((s * 100 + k, s, role))
    staff = {s: [e for e, site, _ in employees if site == s] for s, _, _ in sites}

    # Who does what. Four different sites, so each leak has to be found on its own.
    where = rng.sample(range(1, SITES + 1), 4)
    who = {
        "free_washes": where[0] * 100 + rng.randint(3, 10),
        "refunds": where[1] * 100 + rng.randint(3, 10),
        "off_shift": where[2] * 100 + 2,
        "cash": where[3] * 100 + rng.randint(3, 10),
    }
    if not plant:
        who = dict.fromkeys(who)

    # Honest staff give away a free wash now and then (a rewash, a goodwill gesture). The share differs by person.
    free_rate = {e: rng.uniform(0.015, 0.04) for e, _, _ in employees}
    if plant:
        free_rate[who["free_washes"]] = 0.18

    # --- The schedule ------------------------------------------------------------
    shifts, on = [], {}
    for d in all_days:
        for s, _, _ in sites:
            working = rng.sample(staff[s], 6)
            if who["cash"] in working:  # this person always takes the late shift and closes
                working.remove(who["cash"])
                working.append(who["cash"])
            early, late = working[:3], working[3:]
            on[s, d] = (early, late)
            for e in early:
                shifts.append((e, s, d.isoformat(), *EARLY, 0))
            for e in late:
                shifts.append((e, s, d.isoformat(), *LATE, int(e == late[-1])))

    def working_at(s, d, hour):
        early, late = on[s, d]
        return early if hour < LATE[0] else late

    # --- Members and their monthly charges ----------------------------------------
    members, member_id = [], 1000
    for s, _, _ in sites:
        for _ in range(members_per_site):
            member_id += 1
            if rng.random() < 0.15:
                joined = START + timedelta(days=rng.randrange(1, days))
            else:
                joined = START - timedelta(days=rng.randrange(30, 720))
            cancelled = None
            if rng.random() < 0.10:  # some people simply cancel
                cancelled = max(joined, START) + timedelta(days=rng.randrange(5, days))
                if cancelled > end:
                    cancelled = None
            plan = rng.choices(list(PLANS), [0.4, 0.35, 0.25])[0]
            members.append({"id": member_id, "site": s, "plan": plan, "price": PLANS[plan], "joined": joined,
                            "cancelled": cancelled, "sold_by": rng.choice(staff[s])})
    by_site = {s: [m for m in members if m["site"] == s] for s, _, _ in sites}

    # Only bill on the 1st of a month if both retries fit inside the data.
    billing_days = [d for d in all_days if d.day == 1 and d + timedelta(days=7) <= end]

    unpaid_from, sharers, one_rewash = {}, set(), {}
    for s, _, _ in sites:
        steady = [m for m in by_site[s] if m["joined"] < START and m["cancelled"] is None]
        rng.shuffle(steady)
        if plant and len(billing_days) >= 3:
            for m in steady[:6]:  # the card fails from this month on, and nobody cancels the membership
                unpaid_from[m["id"]] = rng.choice(billing_days[1:-1])
        if plant:
            sharers.update(m["id"] for m in steady[6:9])
        for m in steady[9:14]:  # honest members who come back once for a rewash
            one_rewash[m["id"]] = rng.choice(all_days)

    charges = []
    for m in members:
        if m["joined"] >= START:  # the first month is paid at the till when they join
            charges.append((m["id"], m["joined"].isoformat(), m["price"], 1, "approved"))
        for day in billing_days:
            if m["joined"] >= day:
                continue
            if m["cancelled"] and m["cancelled"] <= day:
                break
            never = m["id"] in unpaid_from and day >= unpaid_from[m["id"]]
            planted_member = m["id"] in unpaid_from or m["id"] in sharers  # these must not drop out by bad luck
            paid = False
            for attempt, wait, chance in ((1, 0, 0.94), (2, 3, 0.5), (3, 7, 0.3)):
                paid = not never and (planted_member or rng.random() < chance)
                charges.append((m["id"], (day + timedelta(days=wait)).isoformat(), m["price"], attempt,
                                "approved" if paid else "declined"))
                if paid:
                    break
            if not paid and not never:  # three failures: the membership is cancelled, as it should be
                gone = day + timedelta(days=7)
                m["cancelled"] = min(m["cancelled"], gone) if m["cancelled"] else gone
                break

    # --- Every car, day by day ------------------------------------------------------
    transactions, deposits = [], []
    old_cash_sales = {s: [] for s, _, _ in sites}  # what the refund culprit picks from
    refund_targets = []
    planted = {"refunds": [], "off_shift": [], "cash": []}
    next_id = 1

    def stamp(d, hour):
        return datetime(d.year, d.month, d.day, hour, rng.randrange(60), rng.randrange(60))

    def member_wash(m, s, d, hour):
        return {"site": s, "emp": rng.choice(working_at(s, d, hour)), "ts": stamp(d, hour), "kind": "sale",
                "package": m["plan"], "list": PACKAGES[m["plan"]], "code": None, "discount": PACKAGES[m["plan"]],
                "paid": 0.0, "tender": "member", "member": m["id"], "of": None}

    for index, d in enumerate(all_days):
        for s, _, _ in sites:
            rows = []
            cars = int(cars_per_day * WEEKDAY[d.weekday()] * rng.uniform(0.85, 1.15))
            live = [m for m in by_site[s] if m["joined"] <= d and (m["cancelled"] is None or d < m["cancelled"])]
            visiting = rng.sample(live, min(len(live), int(cars * 0.45)))

            for i in range(cars):
                hour = rng.choices(HOURS, BUSY)[0]
                if i < len(visiting):
                    rows.append(member_wash(visiting[i], s, d, hour))
                    continue
                emp = rng.choice(working_at(s, d, hour))
                package = rng.choices(list(PACKAGES), [0.45, 0.35, 0.20])[0]
                price = PACKAGES[package]
                row = {"site": s, "emp": emp, "ts": stamp(d, hour), "kind": "sale", "package": package, "list": price,
                       "code": None, "discount": 0.0, "paid": price, "tender": "card", "member": None, "of": None}
                if rng.random() < free_rate[emp]:
                    reasons = ["GOODWILL"] * 6 + ["REWASH"] if emp == who["free_washes"] else ["REWASH", "GOODWILL", "MANAGER"]
                    row.update(code=rng.choice(reasons), discount=price, paid=0.0, tender="comp")
                else:
                    if rng.random() < 0.27:
                        row["tender"] = "cash"
                    chance = rng.random()
                    if chance < 0.006:
                        row.update(code="STAFF", discount=price / 2, paid=price / 2)
                    elif chance < 0.07:
                        row.update(code="COUPON5", discount=5.0, paid=price - 5.0)
                rows.append(row)
                if row["paid"] > 0 and rng.random() < 0.004:  # an honest refund: same day, minutes after the sale
                    when = min(row["ts"] + timedelta(minutes=rng.randint(5, 30)), datetime(d.year, d.month, d.day, 20, 59, 59))
                    rows.append({"site": s, "emp": rng.choice(working_at(s, d, when.hour)), "ts": when, "kind": "refund",
                                 "package": package, "list": 0.0, "code": None, "discount": 0.0, "paid": -row["paid"],
                                 "tender": row["tender"], "member": None, "of": row})

            for m in live:
                if m["id"] in sharers and rng.random() < 0.15:  # leak 6: one membership, several cars
                    rows += [member_wash(m, s, d, rng.choice(HOURS)) for _ in range(rng.randint(2, 3))]
                if one_rewash.get(m["id"]) == d:
                    rows += [member_wash(m, s, d, 10), member_wash(m, s, d, 11)]

            early, late = on[s, d]
            thief = who["refunds"]
            if thief and thief // 100 == s and thief in early + late and index >= 10 and rng.random() < 0.8:
                # Leak 2: refund an old cash sale and keep the money.
                for _ in range(rng.randint(1, 2)):
                    hour = rng.randrange(*(EARLY if thief in early else LATE))
                    count = len(planted["refunds"])
                    if count % 8 == 3:
                        target, amount = None, rng.choice([15.0, 20.0])  # a refund for a sale that never happened
                    elif count % 3 == 1 and refund_targets:
                        target = rng.choice(refund_targets)  # a sale this person has already refunded once
                        amount = target[1]
                    else:
                        target = rng.choice([c for c in old_cash_sales[s] if c[2] <= d - timedelta(days=2)])
                        amount = target[1]
                        refund_targets.append(target)
                    row = {"site": s, "emp": thief, "ts": stamp(d, hour), "kind": "refund", "package": None, "list": 0.0,
                           "code": None, "discount": 0.0, "paid": -amount, "tender": "cash", "member": None,
                           "of": target[0] if target else None}
                    rows.append(row)
                    planted["refunds"].append(row)

            login = who["off_shift"]
            if login and login // 100 == s and rng.random() < 0.4:
                # Leak 3: staff-discount sales under a login whose owner is not on shift at that hour.
                away = [h for h in HOURS if login not in working_at(s, d, h)]
                for _ in range(rng.randint(1, 2)):
                    package = rng.choice(["Deluxe", "Ultimate"])
                    price = PACKAGES[package]
                    row = {"site": s, "emp": login, "ts": stamp(d, rng.choice(away)), "kind": "sale", "package": package,
                           "list": price, "code": "STAFF", "discount": price / 2, "paid": price / 2,
                           "tender": rng.choice(["card", "cash"]), "member": None, "of": None}
                    rows.append(row)
                    planted["off_shift"].append(row)

            rows.sort(key=lambda r: r["ts"])
            for row in rows:
                row["id"], next_id = next_id, next_id + 1
            cash = 0.0
            for r in rows:
                of = r["of"]["id"] if isinstance(r["of"], dict) else r["of"]
                transactions.append((r["id"], s, r["emp"], r["ts"].isoformat(sep=" "), r["kind"], r["package"], r["list"],
                                     r["code"], r["discount"], r["paid"], r["tender"], r["member"], of))
                if r["tender"] == "cash":
                    cash += r["paid"]
                    if r["kind"] == "sale" and r["paid"] >= 10:
                        old_cash_sales[s].append((r["id"], r["paid"], d))

            # The drawer is counted and banked by whoever closes.
            banked = cash
            if rng.random() < 0.04:
                banked += rng.choice([-5, -3, -2, -1, 1, 2, 3, 5])  # an honest miscount
            if late[-1] == who["cash"] and rng.random() < 0.7:
                short = min(float(rng.choice(range(20, 85, 5))), cash)  # leak 5
                banked = cash - short
                planted["cash"].append({"day": d.isoformat(), "short": short})
            deposits.append((s, d.isoformat(), round(banked, 2)))

    # --- Write the database ---------------------------------------------------------
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
    db.executemany("INSERT INTO sites VALUES (?, ?, ?)", sites)
    db.executemany("INSERT INTO employees VALUES (?, ?, ?)", employees)
    db.executemany("INSERT INTO shifts (employee_id, site_id, day, start_hour, end_hour, closes) VALUES (?, ?, ?, ?, ?, ?)", shifts)
    db.executemany("INSERT INTO members VALUES (?, ?, ?, ?, ?, ?, ?)",
                   [(m["id"], m["site"], m["plan"], m["price"], m["joined"].isoformat(),
                     m["cancelled"].isoformat() if m["cancelled"] else None, m["sold_by"]) for m in members])
    db.executemany("INSERT INTO membership_charges (member_id, charge_date, amount, attempt, status) VALUES (?, ?, ?, ?, ?)", charges)
    db.executemany("INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", transactions)
    db.executemany("INSERT INTO deposits VALUES (?, ?, ?)", deposits)
    db.executescript((HERE / "checks.sql").read_text(encoding="utf-8"))
    db.commit()
    db.close()

    price_of = {m["id"]: m["price"] for m in members}
    unpaid_months = {m: sum(1 for day in billing_days if day >= first) for m, first in unpaid_from.items()}
    return {
        "days": days,
        "transactions": len(transactions),
        "free_washes": {"employee_id": who["free_washes"]},
        "refunds": {"employee_id": who["refunds"], "refunds": len(planted["refunds"]),
                    "amount": -sum(r["paid"] for r in planted["refunds"])},
        "off_shift": {"employee_id": who["off_shift"], "sales": len(planted["off_shift"]),
                      "discount": sum(r["discount"] for r in planted["off_shift"])},
        "unpaid": {"member_ids": sorted(unpaid_from), "dues": sum(price_of[m] * n for m, n in unpaid_months.items())},
        "cash": {"employee_id": who["cash"], "days_short": len(planted["cash"]), "short": sum(c["short"] for c in planted["cash"])},
        "sharing": {"member_ids": sorted(sharers)},
    }


if __name__ == "__main__":
    key = build(HERE / "data" / "pos.db")
    (HERE / "data" / "answer_key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    print(f"Wrote data/pos.db: {key['transactions']:,} transactions over {key['days']} days at {SITES} sites.")
    print("Wrote data/answer_key.json: what was planted. Now run: python run_queries.py")
