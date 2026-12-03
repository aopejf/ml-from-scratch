"""
Checks for the revenue protection SQL (14_revenue_protection_sql).

    python -m pytest tests/test_revenue_protection.py

The data generator plants six leaks and writes down who and what it planted. These tests mark the SQL against
that answer key, run it again on data with nothing planted (it must accuse nobody), and check the trickier
queries on tiny hand-made tables where the right answer is obvious.
"""

import sqlite3

import pandas as pd
import pytest

from conftest import ROOT, load

make_data = load("14_revenue_protection_sql", "make_data")
run_queries = load("14_revenue_protection_sql", "run_queries")
FOLDER = ROOT / "14_revenue_protection_sql"
SMALL = dict(days=120, cars_per_day=90, members_per_site=300)  # the full shape, a quarter of the volume


@pytest.fixture(scope="module")
def planted(tmp_path_factory):
    path = tmp_path_factory.mktemp("planted") / "pos.db"
    key = make_data.build(path, **SMALL)
    db = sqlite3.connect(path)
    yield db, key
    db.close()


@pytest.fixture(scope="module")
def honest(tmp_path_factory):
    path = tmp_path_factory.mktemp("honest") / "pos.db"
    make_data.build(path, plant=False, **SMALL)
    db = sqlite3.connect(path)
    yield db
    db.close()


def empty_database():
    """The tables and the checks with no rows, for hand-made cases."""
    db = sqlite3.connect(":memory:")
    db.executescript((FOLDER / "schema.sql").read_text(encoding="utf-8"))
    db.executescript((FOLDER / "checks.sql").read_text(encoding="utf-8"))
    return db


def sale(db, txn_id, ts, employee=101, tender="cash", price=20.0, member=None, code=None, discount=0.0):
    db.execute("INSERT INTO transactions VALUES (?, 1, ?, ?, 'sale', 'Ultimate', ?, ?, ?, ?, ?, ?, NULL)",
               (txn_id, employee, ts, price, code, discount, price - discount, tender, member))


def refund(db, txn_id, ts, of, amount=20.0, employee=101):
    db.execute("INSERT INTO transactions VALUES (?, 1, ?, ?, 'refund', NULL, 0, NULL, 0, ?, 'cash', NULL, ?)",
               (txn_id, employee, ts, -amount, of))


# --- Marked against the answer key ---------------------------------------------------


def test_free_wash_check_flags_the_planted_employee_and_nobody_else(planted):
    db, key = planted
    flagged = db.execute("SELECT employee_id, times_peers FROM free_wash_check WHERE flagged").fetchall()
    assert [row[0] for row in flagged] == [key["free_washes"]["employee_id"]]
    assert flagged[0][1] > 4  # several times the colleagues' rate, not a near miss


def test_refund_check_finds_every_planted_refund_to_the_cent(planted):
    db, key = planted
    rows = db.execute("SELECT employee_id, COUNT(*), SUM(amount), COUNT(DISTINCT reason) "
                      "FROM refund_check WHERE flagged GROUP BY employee_id").fetchall()
    assert rows == [(key["refunds"]["employee_id"], key["refunds"]["refunds"], key["refunds"]["amount"], 3)]


def test_off_shift_check_finds_every_planted_sale_to_the_cent(planted):
    db, key = planted
    rows = db.execute("SELECT employee_id, COUNT(*), SUM(discount) FROM off_shift_check GROUP BY employee_id").fetchall()
    assert rows == [(key["off_shift"]["employee_id"], key["off_shift"]["sales"], key["off_shift"]["discount"])]


def test_unpaid_member_check_flags_exactly_the_planted_members(planted):
    db, key = planted
    rows = db.execute("SELECT member_id, dues_unpaid, washes_since FROM unpaid_member_check WHERE flagged ORDER BY member_id").fetchall()
    assert [row[0] for row in rows] == key["unpaid"]["member_ids"]
    assert sum(row[1] for row in rows) == key["unpaid"]["dues"]
    assert sum(row[2] for row in rows) > 0  # they kept washing, which is the point


def test_cash_check_puts_every_short_night_on_the_planted_closer(planted):
    db, key = planted
    rows = db.execute("SELECT closed_by, COUNT(*), -SUM(difference) FROM cash_check WHERE flagged GROUP BY closed_by").fetchall()
    assert rows == [(key["cash"]["employee_id"], key["cash"]["days_short"], key["cash"]["short"])]


def test_shared_membership_check_flags_exactly_the_planted_members(planted):
    db, key = planted
    rows = db.execute("SELECT member_id FROM shared_membership_check WHERE flagged ORDER BY member_id").fetchall()
    assert [row[0] for row in rows] == key["sharing"]["member_ids"]


@pytest.mark.parametrize("seed", [1, 2])
def test_other_culprits_at_other_sites_are_found_just_the_same(tmp_path, seed):
    key = make_data.build(tmp_path / "pos.db", seed=seed, **SMALL)
    db = sqlite3.connect(tmp_path / "pos.db")
    found = {
        "free_washes": db.execute("SELECT employee_id FROM free_wash_check WHERE flagged").fetchall(),
        "refunds": db.execute("SELECT DISTINCT employee_id FROM refund_check WHERE flagged").fetchall(),
        "off_shift": db.execute("SELECT DISTINCT employee_id FROM off_shift_check").fetchall(),
        "cash": db.execute("SELECT DISTINCT closed_by FROM cash_check WHERE flagged").fetchall(),
    }
    db.close()
    assert found == {name: [(key[name]["employee_id"],)] for name in found}


# --- No false alarms --------------------------------------------------------------------


def test_with_nothing_planted_no_check_accuses_anyone(honest):
    for view in ("free_wash_check", "refund_check", "off_shift_check", "unpaid_member_check", "cash_check",
                 "shared_membership_check"):
        rows, flagged = honest.execute(f"SELECT COUNT(*), COALESCE(SUM(flagged), 0) FROM {view}").fetchone()
        assert flagged == 0, view
        assert rows > 0 or view == "off_shift_check"  # the check looked at something; off shift lists only offenders
    # Honest refunds and honest failed payments do exist in that data, so the checks had something to wrongly flag.
    assert honest.execute("SELECT COUNT(*) FROM refund_check").fetchone()[0] > 20
    assert honest.execute("SELECT COUNT(*) FROM unpaid_streaks").fetchone()[0] > 20


# --- The same answers a second way --------------------------------------------------------


def test_free_wash_rates_match_pandas(planted):
    db, _ = planted
    sales = pd.read_sql("SELECT employee_id, site_id, tender FROM transactions WHERE kind = 'sale'", db)
    sales["free"] = sales.tender == "comp"
    mine = sales.groupby(["site_id", "employee_id"]).free.agg(["sum", "count"]).reset_index()
    site = mine.groupby("site_id")[["sum", "count"]].transform("sum")
    mine["peers"] = (site["sum"] - mine["sum"]) / (site["count"] - mine["count"])
    mine["times"] = mine["sum"] / mine["count"] / mine["peers"]
    theirs = pd.read_sql("SELECT employee_id, free_washes, cars, times_peers FROM free_wash_check", db)
    both = mine.merge(theirs, on="employee_id")
    assert len(both) == len(theirs) == 60
    assert (both["sum"] == both.free_washes).all() and (both["count"] == both.cars).all()
    assert (both.times.round(1) - both.times_peers).abs().max() < 0.051


def test_cash_differences_match_pandas(planted):
    db, _ = planted
    cash = pd.read_sql("SELECT site_id, substr(ts, 1, 10) AS day, paid FROM transactions WHERE tender = 'cash'", db)
    tills = cash.groupby(["site_id", "day"]).paid.sum().rename("expected").reset_index()
    bank = pd.read_sql("SELECT site_id, day, cash_deposited FROM deposits", db).merge(tills, how="left").fillna({"expected": 0})
    bank["difference"] = (bank.cash_deposited - bank.expected).round(2)
    view = pd.read_sql("SELECT site_id, day, difference FROM cash_check", db)
    both = bank.merge(view, on=["site_id", "day"], suffixes=("_pandas", "_sql"))
    assert len(both) == len(bank) == len(view) == 6 * SMALL["days"]  # one row per site per day: the joins did not multiply rows
    assert (both.difference_pandas == both.difference_sql).all()


def test_failed_payment_months_add_up_and_match_pandas(planted):
    db, _ = planted
    names, rows = run_queries.answer(db, dict(run_queries.questions())[
        "4. Month by month, how many member payments failed, and how many did the retries win back?"])
    table = pd.DataFrame(rows, columns=names)
    assert (table.won_back_on_retry + table.never_paid == table.first_try_failed).all()
    charges = pd.read_sql("SELECT member_id, substr(charge_date, 1, 7) AS month, amount, status FROM membership_charges", db)
    cycles = charges.groupby(["member_id", "month"]).agg(paid=("status", lambda s: (s == "approved").any()), amount=("amount", "max"))
    lost = cycles[~cycles.paid].groupby("month").amount.sum()
    assert list(table.dues_lost) == list(lost.reindex(table.month, fill_value=0))


def test_every_report_query_runs_and_the_summary_adds_up(planted):
    db, key = planted
    answers = {question: run_queries.answer(db, sql) for question, sql in run_queries.questions()}
    assert len(answers) == 9
    assert all(rows for _, rows in answers.values())
    _, summary = answers["9. What is each leak worth, and what share of the total is it?"]
    leaks, total = summary[:-1], summary[-1]
    assert total[0] == "Total" and len(leaks) == 6
    assert sum(row[2] for row in leaks) == pytest.approx(total[2], abs=0.005)
    assert sum(row[3] for row in leaks) == pytest.approx(100, abs=0.3)
    worth = {row[0]: row[2] for row in leaks}
    assert worth["Refunds that do not hold up"] == key["refunds"]["amount"]
    assert worth["Discounts on sales rung up off shift"] == key["off_shift"]["discount"]
    assert worth["Dues owed by unpaid members never cancelled"] == key["unpaid"]["dues"]
    assert worth["Cash missing from deposits"] == key["cash"]["short"]


# --- Hand-made cases with obvious answers --------------------------------------------------


def test_unpaid_streaks_split_where_a_paid_month_breaks_the_run():
    db = empty_database()
    history = {"2024-11": "paid", "2024-12": "unpaid", "2025-01": "unpaid", "2025-02": "unpaid",
               "2025-03": "paid", "2025-04": "unpaid"}
    for month, outcome in history.items():
        if outcome == "paid":  # fails once, then the retry goes through: still a paid month
            db.execute("INSERT INTO membership_charges (member_id, charge_date, amount, attempt, status) VALUES (7, ?, 30, 1, 'declined')", (month + "-01",))
            db.execute("INSERT INTO membership_charges (member_id, charge_date, amount, attempt, status) VALUES (7, ?, 30, 2, 'approved')", (month + "-04",))
        else:
            for attempt, day in ((1, "-01"), (2, "-04"), (3, "-08")):
                db.execute("INSERT INTO membership_charges (member_id, charge_date, amount, attempt, status) VALUES (7, ?, 30, ?, 'declined')", (month + day, attempt))
    streaks = db.execute("SELECT first_unpaid_month, last_unpaid_month, months_unpaid, dues_unpaid FROM unpaid_streaks ORDER BY 1").fetchall()
    assert streaks == [("2024-12", "2025-02", 3, 90.0),  # runs straight through the new year
                       ("2025-04", "2025-04", 1, 30.0)]


def test_unpaid_member_check_leaves_cancelled_members_and_single_months_alone():
    db = empty_database()
    for member, cancelled in ((1, None), (2, "2025-07-08"), (3, None)):
        db.execute("INSERT INTO members VALUES (?, 1, 'Deluxe', 30, '2024-01-01', ?, 101)", (member, cancelled))
    unpaid = {1: ["2025-06", "2025-07"], 2: ["2025-06", "2025-07"], 3: ["2025-07"]}
    for member, months in unpaid.items():
        for month in months:
            db.execute("INSERT INTO membership_charges (member_id, charge_date, amount, attempt, status) VALUES (?, ?, 30, 1, 'declined')", (member, month + "-01"))
    sale(db, 1, "2025-05-20 10:00:00", tender="member", member=1)  # before the first unpaid month: does not count
    sale(db, 2, "2025-06-20 10:00:00", tender="member", member=1)
    sale(db, 3, "2025-07-20 10:00:00", tender="member", member=1)
    rows = db.execute("SELECT member_id, months_unpaid, washes_since, flagged FROM unpaid_member_check ORDER BY member_id").fetchall()
    assert rows == [(1, 2, 2, 1), (2, 2, 0, 0), (3, 1, 0, 0)]


def test_refund_check_gives_each_bad_refund_its_reason():
    db = empty_database()
    sale(db, 1, "2025-06-01 09:00:00")
    sale(db, 2, "2025-06-01 09:05:00")
    refund(db, 10, "2025-06-01 09:20:00", of=1)  # minutes after the sale: fine
    refund(db, 11, "2025-06-01 15:00:00", of=1)  # the same sale again
    refund(db, 12, "2025-06-04 10:00:00", of=2)  # three days later
    refund(db, 13, "2025-06-04 10:05:00", of=None)  # no sale at all
    refund(db, 14, "2025-06-04 10:06:00", of=None)
    rows = db.execute("SELECT txn_id, reason, flagged FROM refund_check ORDER BY txn_id").fetchall()
    assert rows == [(10, None, 0), (11, "sale already refunded", 1), (12, "refunded days after the sale", 1),
                    (13, "no sale behind it", 1), (14, "no sale behind it", 1)]


def test_off_shift_check_treats_the_end_of_a_shift_as_off():
    db = empty_database()
    db.execute("INSERT INTO shifts (employee_id, site_id, day, start_hour, end_hour) VALUES (101, 1, '2025-06-01', 7, 14)")
    sale(db, 1, "2025-06-01 07:00:00")  # first minute of the shift
    sale(db, 2, "2025-06-01 13:59:59")  # last second of the shift
    sale(db, 3, "2025-06-01 14:00:00")  # the shift has ended
    sale(db, 4, "2025-06-02 09:00:00")  # right hours, wrong day
    sale(db, 5, "2025-06-01 09:00:00", employee=102)  # someone with no shift at all
    assert db.execute("SELECT txn_id FROM off_shift_check ORDER BY txn_id").fetchall() == [(3,), (4,), (5,)]


def test_shared_membership_check_counts_only_washes_after_the_first_each_day():
    db = empty_database()
    db.execute("INSERT INTO members VALUES (1, 1, 'Ultimate', 38, '2024-01-01', NULL, 101)")
    txn = 0
    for day in range(1, 7):  # six days; three washes on each of the first five, one on the sixth
        for hour in (9, 12, 15)[: 3 if day <= 5 else 1]:
            txn += 1
            sale(db, txn, f"2025-06-{day:02d} {hour:02d}:00:00", tender="member", member=1)
    row = db.execute("SELECT days_washed, washes, days_with_repeat_washes, most_in_one_day, extra_washes, extra_value, flagged "
                     "FROM shared_membership_check").fetchone()
    assert row == (6, 16, 5, 3, 10, 200.0, 1)
