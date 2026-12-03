"""
Checks for the SBA loan underwriting memo (15_sba_underwriting).

    python -m pytest tests/test_sba_underwriting.py

The SBA files are 575 MB and are not in the repository, so these tests build small loan tables of their own:
a few loans whose answers can be worked out on paper, and a few thousand random ones that pandas marks a second
way. The loan sums are checked against known answers, and every figure the memo quotes is looked up in results.json.
"""

import copy
import json
import re
import sqlite3

import numpy as np
import pandas as pd
import pytest

from conftest import ROOT, load

FOLDER = ROOT / "15_sba_underwriting"
u = load("15_sba_underwriting", "underwriting")
analysis = load("15_sba_underwriting", "analysis")
load_data = load("15_sba_underwriting", "load_data")
RESULTS = json.loads((FOLDER / "results.json").read_text(encoding="utf-8"))
QUERIES = dict((question.split(".")[0], sql) for question, sql in analysis.questions())


def empty_database():
    """The tables and the views with no loans in them."""
    db = sqlite3.connect(":memory:")
    db.executescript((FOLDER / "schema.sql").read_text(encoding="utf-8"))
    db.executescript((FOLDER / "views.sql").read_text(encoding="utf-8"))
    return db


def lend(db, loan_id, fy=2004, amount=1_000_000, status="PIF", lost=0, naics=811192, revolver=0,
         approved="2003-10-01", charged=None, term=300):
    """Add one loan. Unless told otherwise it is a paid-off $1,000,000 car wash term loan from fiscal 2004."""
    db.execute("INSERT INTO loans VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (loan_id, fy, approved, amount, 0.75 * amount, term, naics, revolver, status, charged, lost))


def random_loans(count=4000, seed=7):
    """Loans of every kind, with enough car washes of the right size and age to fill all three cases."""
    rng = np.random.default_rng(seed)
    status = rng.choice(["PIF", "CHGOFF", "EXEMPT", "CANCLD", "COMMIT"], count, p=[0.55, 0.25, 0.08, 0.11, 0.01])
    amount = rng.choice([40_000, 250_000, 500_000, 900_000, 2_000_000, 3_500_000], count).astype(float)
    return pd.DataFrame({
        "loan_id": range(count),
        "approval_fy": rng.integers(2000, 2020, count),
        "approval_date": "2003-10-01",
        "gross_approval": amount,
        "sba_guaranteed": amount * rng.choice([0.5, 0.75, 0.85], count),
        "term_months": 300,
        "naics_code": rng.choice([811192, 722511, 447110], count, p=[0.6, 0.2, 0.2]),
        "revolver": rng.choice([0, 1], count, p=[0.85, 0.15]),
        "status": status,
        "charge_off_date": np.where(status == "CHGOFF", "2011-10-01", None),
        "charge_off_amount": np.where(status == "CHGOFF", amount * rng.uniform(0.05, 1.1, count), 0.0),
    })


@pytest.fixture(scope="module")
def random_database():
    db = empty_database()
    loans = random_loans()
    loans.to_sql("loans", db, if_exists="append", index=False)
    db.executemany("INSERT INTO industries VALUES (?, ?)", [(811192, "Car Washes"), (722511, "Restaurants"), (447110, "Gas Stations")])
    yield db, loans
    db.close()


# --- The loan history: cases small enough to check by hand ----------------------------


def test_loans_that_never_paid_out_are_not_counted():
    db = empty_database()
    for loan_id, status in enumerate(["PIF", "EXEMPT", "CHGOFF", "CANCLD", "COMMIT"]):
        lend(db, loan_id, status=status, lost=400_000 if status == "CHGOFF" else 0)
    assert db.execute("SELECT COUNT(*), SUM(charged_off) FROM disbursed").fetchone() == (3, 1)
    assert db.execute("SELECT charge_off_rate FROM loss_rates WHERE case_name = 'base'").fetchone()[0] == pytest.approx(1 / 3)


def test_comparable_means_a_seasoned_car_wash_term_loan_of_similar_size():
    db = empty_database()
    lend(db, 1)                                # in
    lend(db, 2, amount=500_000)                # in: the bottom of the band
    lend(db, 3, amount=2_000_000)              # in: the top of the band
    lend(db, 4, fy=2012)                       # in: the last seasoned year
    lend(db, 5, amount=499_999)                # a dollar too small
    lend(db, 6, amount=2_000_001)              # a dollar too big
    lend(db, 7, fy=2013)                       # too young
    lend(db, 8, revolver=1)                    # a line of credit
    lend(db, 9, naics=722511)                  # a restaurant
    lend(db, 10, naics=None)                   # industry not recorded
    lend(db, 11, status="CANCLD")              # never paid out
    assert [row[0] for row in db.execute("SELECT loan_id FROM comparable ORDER BY loan_id")] == [1, 2, 3, 4]


def test_loss_rates_on_four_loans_worked_out_by_hand():
    db = empty_database()
    lend(db, 1, fy=2004)                                              # paid off
    lend(db, 2, fy=2006, status="CHGOFF", lost=600_000)               # lost 60%
    lend(db, 3, fy=2007, amount=500_000, status="CHGOFF", lost=100_000)  # lost 20%
    lend(db, 4, fy=2010, amount=2_000_000, status="EXEMPT")           # still open
    rates = {row["case_name"]: row for row in analysis.rows(db, "SELECT * FROM loss_rates")}
    base, stress, calm = rates["base"], rates["stress"], rates["calm"]
    assert (base["loans"], base["charged_off"]) == (4, 2)
    assert base["charge_off_rate"] == pytest.approx(0.5)
    assert base["loss_when_charged_off"] == pytest.approx(0.4)        # the average of 60% and 20%
    assert base["expected_loss_rate"] == pytest.approx(0.2)           # (0.6 + 0.2 + 0 + 0) / 4
    assert base["dollar_loss_rate"] == pytest.approx(700_000 / 4_500_000)
    assert base["guaranteed_share"] == pytest.approx(0.75)
    assert (stress["loans"], stress["charge_off_rate"], stress["loss_when_charged_off"]) == (2, 1.0, pytest.approx(0.4))
    assert (calm["loans"], calm["charged_off"], calm["expected_loss_rate"]) == (2, 0, 0)
    assert calm["loss_when_charged_off"] is None                      # nothing was charged off, so there is no average


def test_years_to_charge_off_and_the_running_share():
    db = empty_database()
    lend(db, 1, status="CHGOFF", lost=1, approved="2005-01-01", charged="2007-07-01")   # 2.5 years: year 3
    lend(db, 2, status="CHGOFF", lost=1, approved="2005-01-01", charged="2007-12-31")   # a day short of 3: year 3
    lend(db, 3, status="CHGOFF", lost=1, approved="2005-01-01", charged="2013-01-01")   # 8 years to the day: year 9
    lend(db, 4, approved="2005-01-01")                                                  # paid off: no row
    years = [row[0] for row in db.execute("SELECT years_to_charge_off FROM comparable ORDER BY loan_id")]
    assert years[:3] == [pytest.approx(2.5, abs=0.01), pytest.approx(3.0, abs=0.01), pytest.approx(8.0, abs=0.001)]
    assert years[3] is None
    assert db.execute(QUERIES["7"]).fetchall() == [(3, 2, 66.7), (9, 1, 100.0)]


def test_industry_ranking_needs_a_thousand_loans_and_puts_the_worst_first():
    db = empty_database()
    loans = []
    for naics, count, share_lost in [(1, 1000, 0.30), (811192, 1000, 0.10), (2, 1000, 0.0), (3, 999, 1.0)]:
        for _ in range(count):
            loans.append((len(loans), naics, "CHGOFF" if share_lost else "PIF", 100_000 * share_lost))
    db.executemany("INSERT INTO loans VALUES (?, 2004, '2003-10-01', 100000, 75000, 120, ?, 0, ?, NULL, ?)", loans)
    db.executemany("INSERT INTO industries VALUES (?, ?)", [(1, "Worst"), (811192, "Car Washes"), (2, "Best"), (3, "Too few loans")])
    ranking = db.execute(QUERIES["3"]).fetchall()
    assert [(row[0], row[1], row[2], row[4]) for row in ranking] == [(1, 3, "Worst", 30.0), (2, 3, "Car Washes", 10.0), (3, 3, "Best", 0.0)]


def test_the_term_on_file_queries_count_what_they_say():
    db = empty_database()
    for loan_id, (term, status) in enumerate([(300, "PIF"), (300, "PIF"), (300, "CHGOFF"), (299, "CHGOFF"), (288, "PIF"),
                                              (287, "CHGOFF"), (240, "EXEMPT"), (212, "CHGOFF")]):
        lend(db, loan_id, term=term, status=status, lost=1 if status == "CHGOFF" else 0)
    lend(db, 20, term=300, status="CHGOFF", lost=1, fy=2015)      # too young: in neither answer
    lend(db, 21, term=300, revolver=1)                            # a credit line: in neither answer
    lend(db, 22, term=300, status="CANCLD")                       # never paid out
    assert db.execute(QUERIES["9"]).fetchall() == [("Exactly 300 months", 3, 1, 33.3), ("288 to 299 months", 2, 1, 50.0)]
    assert db.execute(QUERIES["10"]).fetchall() == [("Paid in full or still open", 4, 3, 75.0, 100.0), ("Charged off", 4, 1, 25.0, 75.0)]
    terms = analysis.history_of_terms(db)
    assert terms["exactly_300_months"] == {"loans": 3, "charged_off": 1, "charge_off_rate": pytest.approx(1 / 3)}
    assert terms["from_288_to_299_months"] == {"loans": 2, "charged_off": 1, "charge_off_rate": 0.5}
    assert (terms["comparable_paid_or_open"]["round_term"], terms["comparable_charged_off"]["round_term"]) == (3, 1)
    assert terms["comparable_charged_off"]["share_20_years_or_more"] == 0.75


def test_the_median_is_the_middle_value():
    assert analysis.median([9, 1, 5]) == 5
    assert analysis.median([4, 1, 3, 2]) == 2.5


# --- The loan history: pandas must agree with the SQL ---------------------------------


def comparable_in_pandas(loans):
    paid_out = loans[loans.status.isin(["PIF", "CHGOFF", "EXEMPT"])]
    return paid_out[(paid_out.naics_code == 811192) & (paid_out.revolver == 0) & (paid_out.approval_fy <= 2012)
                    & paid_out.gross_approval.between(500_000, 2_000_000)]


def test_pandas_gets_the_same_loss_rates(random_database):
    db, loans = random_database
    comparable = comparable_in_pandas(loans)
    crisis = comparable.approval_fy.between(2005, 2008)
    for name, group in [("base", comparable), ("stress", comparable[crisis]), ("calm", comparable[~crisis])]:
        sql = analysis.rows(db, f"SELECT * FROM loss_rates WHERE case_name = '{name}'")[0]
        bad = group[group.status == "CHGOFF"]
        assert len(bad) > 20  # a case with nothing in it would pass anything
        assert (sql["loans"], sql["charged_off"]) == (len(group), len(bad))
        assert sql["charge_off_rate"] == pytest.approx(len(bad) / len(group))
        assert sql["loss_when_charged_off"] == pytest.approx((bad.charge_off_amount / bad.gross_approval).mean())
        assert sql["expected_loss_rate"] == pytest.approx((group.charge_off_amount / group.gross_approval).mean())
        assert sql["expected_loss_rate"] == pytest.approx(sql["charge_off_rate"] * sql["loss_when_charged_off"])
        assert sql["dollar_loss_rate"] == pytest.approx(group.charge_off_amount.sum() / group.gross_approval.sum())
        assert sql["guaranteed_share"] == pytest.approx(group.sba_guaranteed.sum() / group.gross_approval.sum())


def test_pandas_gets_the_same_car_wash_comparison_and_yearly_table(random_database):
    db, loans = random_database
    paid_out = loans[loans.status.isin(["PIF", "CHGOFF", "EXEMPT"])]
    old = paid_out[paid_out.approval_fy <= 2012]
    for borrower, loans_paid_out, charged_off, pct, lost_per_100 in db.execute(QUERIES["2"]):
        group = old[(old.naics_code == 811192) == (borrower == "Car washes")]
        assert (loans_paid_out, charged_off) == (len(group), (group.status == "CHGOFF").sum())
        assert pct == pytest.approx(100 * (group.status == "CHGOFF").mean(), abs=0.05)
        assert lost_per_100 == pytest.approx(100 * group.charge_off_amount.sum() / group.gross_approval.sum(), abs=0.05)
    washes = paid_out[paid_out.naics_code == 811192]
    by_year = db.execute(QUERIES["4"]).fetchall()
    assert [row[:3] for row in by_year] == [(year, len(group), (group.status == "CHGOFF").sum()) for year, group in washes.groupby("approval_fy")]
    assert [row[6] for row in by_year] == ["yes"] * 13 + ["too young"] * 7


def test_the_dollar_query_matches_the_python_sum(random_database):
    db, _ = random_database
    rates = {row["years"]: row for row in analysis.rows(db, "SELECT * FROM loss_rates")}
    for years, expected, sba, lender in db.execute(QUERIES["8"]):
        loss = u.expected_loss(1_000_000, rates[years])
        assert (expected, sba, lender) == (round(loss["total"]), round(loss["sba"]), round(loss["lender"]))
        assert loss["sba"] + loss["lender"] == pytest.approx(loss["total"])


def test_every_query_answers_and_the_statuses_add_up(random_database):
    db, loans = random_database
    for number, sql in QUERIES.items():
        assert db.execute(sql).fetchall(), f"query {number} came back empty"
    endings = db.execute(QUERIES["1"]).fetchall()
    assert sum(row[1] for row in endings) == len(loans)
    assert sum(row[2] for row in endings) == pytest.approx(100, abs=0.2)
    sizes = db.execute(QUERIES["5"]).fetchall()
    assert sum(row[1] for row in sizes) == db.execute("SELECT COUNT(*) FROM car_washes WHERE seasoned").fetchone()[0]


def test_the_history_is_worked_out_the_same_way_without_the_sba_files(random_database):
    db, loans = random_database
    past = analysis.history(db)
    comparable = comparable_in_pandas(loans)
    bad = comparable[comparable.status == "CHGOFF"]
    rate = len(bad) / len(comparable)
    assert past["base_charge_off_rate_margin"] == pytest.approx(1.96 * (rate * (1 - rate) / len(comparable)) ** 0.5)
    assert 0.01 < past["base_charge_off_rate_margin"] < 0.06
    assert past["timing"]["charged_off"] == len(bad)
    assert past["timing"]["median_years"] == past["timing"]["median_years_calm"] == pytest.approx(8.0, abs=0.01)  # every date is the same
    assert past["comparable_still_open"] == (comparable.status == "EXEMPT").sum()
    assert past["comparable_lost_more_than_approved"] == (comparable.charge_off_amount > comparable.gross_approval).sum() > 0
    assert past["car_wash_place"] == {"place": 1, "industries": 1}  # the only industry with a thousand loans
    assert past["loss_rates"].keys() == {"base", "stress", "calm"}


# --- Loading the SBA's file -----------------------------------------------------------


def test_the_loader_cleans_the_file_and_leaves_the_names_behind(tmp_path):
    header = ("BorrName,BorrStreet,BankName,GrossApproval,SBAGuaranteedApproval,ApprovalDate,ApprovalFY,TermInMonths,"
              "NaicsCode,NaicsDescription,LoanStatus,ChargeOffDate,GrossChargeOffAmount,RevolverStatus\n")
    (tmp_path / "one.csv").write_text(header +
        'A WASH LLC,1 Main St,A Bank,900000,675000,2004-03-01,2004,300,811192,Car Washes,P I F,,0,N\n'
        'B DINER INC,2 Main St,A Bank,50000,25000,2006-05-01,2006,84,722511,"""Full-Service Restaurants""",CHGOFF,2010-02-01,31000,Y\n', encoding="latin-1")
    (tmp_path / "two.csv").write_text(header +
        'C SHOP,3 Main St,B Bank,120000,90000,2011-01-15,2011,120,,,CANCLD,,0,N\n'
        'D WASH,4 Main St,B Bank,700000,525000,2012-08-01,2012,300,811192,Car Washes,EXEMPT,,0,N\n', encoding="latin-1")
    assert load_data.build([tmp_path / "one.csv", tmp_path / "two.csv"], tmp_path / "sba.db") == 4
    db = sqlite3.connect(tmp_path / "sba.db")
    assert [row[1] for row in db.execute("PRAGMA table_info(loans)")] == [
        "loan_id", "approval_fy", "approval_date", "gross_approval", "sba_guaranteed", "term_months", "naics_code",
        "revolver", "status", "charge_off_date", "charge_off_amount"]
    assert db.execute("SELECT status, revolver, naics_code, charge_off_amount FROM loans ORDER BY loan_id").fetchall() == [
        ("PIF", 0, 811192, 0), ("CHGOFF", 1, 722511, 31000), ("CANCLD", 0, None, 0), ("EXEMPT", 0, 811192, 0)]
    assert db.execute("SELECT * FROM industries ORDER BY naics_code").fetchall() == [(722511, "Full-Service Restaurants"), (811192, "Car Washes")]
    assert db.execute("SELECT COUNT(*) FROM comparable").fetchone()[0] == 2  # the views came with it
    db.close()
    assert b"WASH" not in (tmp_path / "sba.db").read_bytes().replace(b"Car Washes", b"")


# --- The loan sums --------------------------------------------------------------------


def test_payment_matches_the_textbook():
    assert u.payment(100_000, 0.06, 360) == pytest.approx(599.55, abs=0.005)


def test_the_payments_repay_the_loan_and_no_more():
    loan, rate, months = 1_000_000, 0.105, 300
    owed, monthly = loan, u.payment(loan, rate, months)
    for _ in range(months):
        owed = owed * (1 + rate / 12) - monthly
    assert owed == pytest.approx(0, abs=0.01)


def test_loan_for_payment_is_payment_turned_round():
    assert u.loan_for_payment(u.payment(640_000, 0.0925, 240), 0.0925, 240) == pytest.approx(640_000)


def test_cash_flow_by_hand():
    year = {"revenue": 1000, "washing_costs": 200, "labour": 300, "repairs": 50, "insurance_and_property_tax": 60, "marketing": 40, "admin": 50}
    assert u.cash_flow(year) == 300                           # 1000 - 200 - 500
    assert u.cash_flow(year, -0.10) == pytest.approx(220)     # 900 - 180 - 500: only the washing costs fell


def small_borrower():
    """A loan of exactly $1,000 a month, so every ratio can be worked out on paper."""
    year = {"year": 2025, "revenue": 40_000, "washing_costs": 10_000, "labour": 6_000, "repairs": 0,
            "insurance_and_property_tax": 0, "marketing": 0, "admin": 0}
    return {"request": {"loan": u.loan_for_payment(1000, 0.12, 120), "annual_rate": 0.12, "term_months": 120},
            "uses": {"purchase_price": 100_000, "closing_costs_and_working_capital": 5_000},
            "history": [year],
            "household": {"owner_salary_from_the_wash": 5_000, "other_income": 10_000, "living_costs": 9_000, "personal_debt_payments": 3_000},
            "collateral": [{"asset": "Land", "appraised": 80_000, "counted_at": 0.5}, {"asset": "Kit", "appraised": 20_000, "counted_at": 0.25}],
            "policy": {"min_dscr": 1.25, "min_dscr_under_stress": 1.0, "stress_revenue_change": -0.2, "stress_rate_rise": 0.02, "round_offer_down_to": 5_000}}


def test_the_spread_by_hand():
    borrower = small_borrower()
    loan = borrower["request"]["loan"]
    spread = u.spread(borrower)
    assert spread["annual_payments"] == pytest.approx(12_000)
    assert spread["cash_by_year"]["2025"] == 24_000                               # 40,000 - 10,000 - 6,000
    assert spread["cash_under_stress"] == pytest.approx(18_000)                   # 30,000 x 0.8 - 6,000
    assert spread["dscr"]["as_it_trades"] == pytest.approx(2.0)
    assert spread["dscr"]["revenue_down"] == pytest.approx(1.5)
    assert spread["dscr"]["rate_up"] == pytest.approx(24_000 / (12 * u.payment(loan, 0.14, 120)))
    assert spread["dscr"]["both"] == pytest.approx(0.75 * spread["dscr"]["rate_up"])
    assert spread["dscr"]["rate_up"] < spread["dscr"]["as_it_trades"]
    assert spread["global_dscr"] == pytest.approx((24_000 + 5_000 + 10_000 - 9_000) / (12_000 + 3_000))
    assert spread["collateral_counted"] == 45_000
    assert spread["collateral_cover"] == pytest.approx(45_000 / loan)
    assert spread["buyer_cash_needed"] == pytest.approx(105_000 - loan)
    assert u.spread(borrower, loan / 2)["dscr"]["as_it_trades"] == pytest.approx(4.0)


def test_the_largest_loan_sits_exactly_on_a_floor():
    for borrower in [u.load_borrower(), small_borrower()]:
        policy = borrower["policy"]
        limit = u.largest_loan(borrower)
        at_limit = u.spread(borrower, limit)["dscr"]
        room = [at_limit["as_it_trades"] / policy["min_dscr"], at_limit["both"] / policy["min_dscr_under_stress"]]
        assert min(room) == pytest.approx(1)
        over = u.spread(borrower, limit + 1)["dscr"]
        assert over["as_it_trades"] < policy["min_dscr"] or over["both"] < policy["min_dscr_under_stress"]


def test_each_floor_can_be_the_one_that_binds():
    borrower = small_borrower()
    stressed_limit = u.largest_loan(borrower)
    assert u.spread(borrower, stressed_limit)["dscr"]["both"] == pytest.approx(1.0)
    borrower["policy"]["stress_revenue_change"] = 0.0
    borrower["policy"]["stress_rate_rise"] = 0.0
    assert u.spread(borrower, u.largest_loan(borrower))["dscr"]["as_it_trades"] == pytest.approx(1.25)
    assert u.largest_loan(borrower) > stressed_limit


def test_the_decision_rule():
    borrower = u.load_borrower()
    step = borrower["policy"]["round_offer_down_to"]
    offer = u.decide(borrower)
    assert offer["decision"] == "counteroffer"
    assert offer["loan"] % step == 0 and offer["loan"] <= offer["largest_loan"] < offer["loan"] + step
    assert min(u.spread(borrower, offer["loan"])["dscr"]["both"], 9) >= borrower["policy"]["min_dscr_under_stress"]

    modest = copy.deepcopy(borrower)
    modest["request"]["loan"] = 600_000
    assert u.decide(modest)["decision"] == "approve" and u.decide(modest)["loan"] == 600_000

    weak = copy.deepcopy(borrower)
    weak["history"][-1]["revenue"] /= 2
    weak["history"][-1]["washing_costs"] /= 2
    assert u.decide(weak) == {"decision": "decline", "loan": 0, "largest_loan": u.largest_loan(weak)}


def test_an_offer_under_half_the_request_is_a_decline():
    borrower = u.load_borrower()
    offer = u.decide(borrower)["loan"]                 # what the wash can carry does not depend on what was asked for
    for asked, decision, loan in [(2 * offer, "counteroffer", offer),       # exactly half: still an offer
                                  (2 * offer + 1, "decline", 0),            # a dollar under half
                                  (3 * offer, "decline", 0)]:               # a third: between a quarter and a half
        borrower["request"]["loan"] = asked
        verdict = u.decide(borrower)
        assert (verdict["decision"], verdict["loan"]) == (decision, loan)


def test_expected_loss_by_hand():
    loss = u.expected_loss(1_000_000, {"charge_off_rate": 0.2, "loss_when_charged_off": 0.5, "guaranteed_share": 0.75})
    assert loss == {"total": pytest.approx(100_000), "sba": pytest.approx(75_000), "lender": pytest.approx(25_000)}


# --- The write-up ---------------------------------------------------------------------


def same(a, b):
    """Two nested answers agree, allowing for rounding in the last places of a float."""
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[key], b[key]) for key in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == pytest.approx(b)


def test_results_json_is_what_the_code_gives_today():
    borrower = u.load_borrower()
    assert same(RESULTS["request"], u.spread(borrower))
    assert same(RESULTS["decision"], u.decide(borrower))
    assert same(RESULTS["offer"], u.spread(borrower, RESULTS["decision"]["loan"]))
    assert same(RESULTS["assumptions"], {**borrower["request"], **borrower["policy"]})
    for name, rate in RESULTS["history"]["loss_rates"].items():
        assert RESULTS["expected_loss"][name]["on_request"] == pytest.approx(u.expected_loss(borrower["request"]["loan"], rate))
        assert RESULTS["expected_loss"][name]["on_decision"] == pytest.approx(u.expected_loss(RESULTS["decision"]["loan"], rate))
        assert rate["expected_loss_rate"] == pytest.approx(rate["charge_off_rate"] * rate["loss_when_charged_off"])


def test_results_json_matches_the_sba_database_when_it_is_here():
    database = FOLDER / "data" / "sba.db"
    if not database.exists():
        pytest.skip("the SBA files are not downloaded")
    db = sqlite3.connect(database)
    assert same(analysis.history(db), RESULTS["history"])
    db.close()


def quoted_figures():
    """Every figure the memo and the README may quote, written the way they write it."""
    past, ask, offer = RESULTS["history"], RESULTS["request"], RESULTS["offer"]
    washes, others = past["seasoned"]["car_washes"], past["seasoned"]["other_industries"]
    borrower = u.load_borrower()
    figures = {f"{past[key]:,}" for key in ["loans", "loans_paid_out", "car_wash_loans_paid_out"]}
    figures |= {f"{washes['loans']:,}", f"{washes['charge_off_rate']:.1%}", f"{others['charge_off_rate']:.1%}",
                f"${100 * washes['dollar_loss_rate']:.1f}0", f"${100 * others['dollar_loss_rate']:.1f}0",
                f"{past['timing']['median_years']:.1f} years", f"{past['timing']['share_by_end_of_year_7']:.0%}",
                f"{past['timing']['share_by_end_of_year_14']:.0%}"}
    for rate in past["loss_rates"].values():
        figures |= {f"{rate['loans']:,}", f"{rate['charge_off_rate']:.0%}", f"{rate['loss_when_charged_off']:.0%}",
                    f"{100 * rate['expected_loss_rate']:.1f} cents", f"{rate['guaranteed_share']:.0%}"}
    for year in past["car_washes_by_year"]:
        figures.add(f"{year['charge_off_rate']:.0%}")
    for loan in [ask, offer]:
        figures |= {f"${loan['loan']:,}", f"${loan['annual_payments']:,.0f}", f"{loan['global_dscr']:.2f}",
                    f"{loan['collateral_cover']:.0%}", f"${loan['buyer_cash_needed']:,}", f"${loan['collateral_counted']:,.0f}",
                    f"${loan['cash_under_stress']:,.0f}"}
        figures |= {f"{value:.2f}" for value in [*loan["dscr"].values(), *loan["dscr_by_year"].values()]}
        figures |= {f"${value:,.0f}" for value in loan["cash_by_year"].values()}
    for case in RESULTS["expected_loss"].values():   # quoted to the nearest $1,000
        figures |= {f"${round(part, -3):,.0f}" for loan in case.values() for part in loan.values()}
    figures |= {f"{past['term_on_file'][term]['charge_off_rate']:.1%}" for term in ["exactly_300_months", "from_288_to_299_months"]}
    figures |= {f"{past['term_on_file']['comparable_paid_or_open']['share_20_years_or_more']:.0%}",
                f"{past['timing']['median_years_calm']:.1f} years",
                f"${borrower['uses']['purchase_price'] - sum(item['appraised'] for item in borrower['collateral']):,}"}
    for year in borrower["history"]:
        figures |= {f"${year['revenue']:,}", f"${year['washing_costs']:,}", f"${year['revenue'] - u.cash_flow(year):,.0f}",
                    f"${sum(year[cost] for cost in u.FIXED_COSTS):,}"}
    figures |= {f"${value:,}" for value in [*borrower["uses"].values(), *borrower["household"].values()]}
    figures |= {f"${item['appraised']:,}" for item in borrower["collateral"]} | {f"{item['counted_at']:.0%}" for item in borrower["collateral"]}
    figures |= {f"${offer['buyer_cash_needed'] - ask['buyer_cash_needed']:,}", f"${borrower['policy']['round_offer_down_to']:,}",
                f"{borrower['policy']['min_dscr']:.2f}", f"{borrower['policy']['min_dscr_under_stress']:.2f}",
                f"{-borrower['policy']['stress_revenue_change']:.0%}", f"{borrower['request']['annual_rate']:.1%}",
                f"{1 - ask['cash_under_stress'] / ask['cash_by_year']['2025']:.0%}",
                "$100", "$1,000", "$1,000,000", "$500,000", "$2,000,000", "$100,000", "$599.55"}
    return figures


@pytest.mark.parametrize("page", ["MEMO.md", "README.md"])
def test_every_dollar_figure_and_ratio_quoted_is_in_the_results(page):
    text = (FOLDER / page).read_text(encoding="utf-8")
    quoted = set(re.findall(r"\$\d+(?:,\d{3})*(?:\.\d+)?|\b\d\.\d\d\b|\b\d+(?:\.\d+)?%|\b\d+\.\d cents|\b\d\.\d years", text))
    assert len(quoted) > 25
    assert quoted - quoted_figures() == set()


@pytest.mark.parametrize("page", ["MEMO.md", "README.md"])
def test_the_headline_is_in_both_pages(page):
    text = (FOLDER / page).read_text(encoding="utf-8")
    loss = RESULTS["expected_loss"]["base"]["on_decision"]
    for figure in [f"${RESULTS['decision']['loan']:,}", f"${round(loss['total'], -3):,.0f}", f"${round(loss['lender'], -3):,.0f}",
                   f"{RESULTS['request']['dscr']['both']:.2f}", f"{RESULTS['history']['loss_rates']['base']['loans']:,}"]:
        assert figure in text
    assert RESULTS["decision"]["decision"] == "counteroffer" and "made up" in text


def test_the_counts_quoted_are_in_the_results():
    past = RESULTS["history"]
    base, place = past["loss_rates"]["base"], past["car_wash_place"]
    memo = " ".join((FOLDER / "MEMO.md").read_text(encoding="utf-8").split())      # a figure may sit across a line break
    readme = " ".join((FOLDER / "README.md").read_text(encoding="utf-8").split())
    terms = past["term_on_file"]
    whole, short = terms["exactly_300_months"], terms["from_288_to_299_months"]
    good, bad = terms["comparable_paid_or_open"], terms["comparable_charged_off"]
    assert f"Of {whole['loans']:,} older term loans in every industry with a term of exactly 300 months, {whole['charged_off']} were" in readme
    assert f"Of the {short['loans']:,} with 288 to 299 months, {short['charged_off']} were" in readme
    assert f"{past['timing']['median_years']:.1f} years after approval" in memo
    for text in [memo, readme]:
        assert f"{good['round_term']} of the {good['loans']:,}" in text and f"{bad['round_term']} of the {bad['loans']} charged-off ones do" in text
        assert f"about {100 * past['base_charge_off_rate_margin']:.0f} points either way" in text
        assert f"{base['charged_off']} were charged off" in text
        assert f"{place['industries']} industries" in text and f"come {place['place']}st" in text
        assert f"{past['loss_rates']['stress']['loans']} " in text
    assert f"{past['comparable_lost_more_than_approved']} of the {base['loans']:,} comparable loans show more charged off" in readme
    assert f"{past['comparable_still_open']} are still open" in readme
    young = [year["charge_off_rate"] for year in past["car_washes_by_year"] if not year["seasoned"]]
    assert f"{min(young):.0%} to {max(young):.0%}" in memo and f"{min(young):.0%} to {max(young):.0%}" in readme
    tests = len(re.findall(r"^def test_", (ROOT / "tests" / "test_sba_underwriting.py").read_text(encoding="utf-8"), re.M)) + 2
    assert f"has {tests} tests" in readme  # two of the tests run once for each page
