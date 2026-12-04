"""
Run the loan history and the borrower's numbers and save everything the memo quotes.

    python analysis.py

Run load_data.py first. Writes queries_output.md (the ten SQL answers) and results.json.
"""

import json
import sqlite3
from pathlib import Path

import underwriting as u

HERE = Path(__file__).parent


def questions(path=HERE / "queries.sql"):
    """The file split into (question, sql) pairs. Each query starts with a line '-- QUERY: the question'."""
    blocks = Path(path).read_text(encoding="utf-8").split("-- QUERY: ")[1:]
    return [tuple(part.strip() for part in block.split("\n", 1)) for block in blocks]


def rows(db, sql):
    """A query's answer as a list of dicts, one per row."""
    cursor = db.execute(sql)
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def show(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}".rstrip("0")
    return str(value)


def write_answers(db, path=HERE / "queries_output.md"):
    lines = ["# SQL answers", "", "Written by `analysis.py` from `queries.sql`. The loans are the SBA's public 7(a) records.", ""]
    for question, sql in questions():
        answer = rows(db, sql)
        names = list(answer[0])
        lines += [f"## {question}", "", "| " + " | ".join(names) + " |", "|" + "---|" * len(names)]
        lines += ["| " + " | ".join(show(v) for v in row.values()) + " |" for row in answer]
        lines.append("")
        print(f"{question}: {len(answer)} rows")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def median(values):
    """The middle value, or the average of the middle two."""
    ordered = sorted(values)
    return (ordered[(len(ordered) - 1) // 2] + ordered[len(ordered) // 2]) / 2


def history_of_terms(db):
    """Why the term on file cannot pick out the 25-year loans: it depends on how the loan ended (queries 9 and 10)."""
    terms = rows(db, """SELECT CASE WHEN term_months = 300 THEN 'exactly_300_months' ELSE 'from_288_to_299_months' END AS term,
                               COUNT(*) AS loans, SUM(charged_off) AS charged_off, AVG(charged_off) AS charge_off_rate
                        FROM disbursed WHERE seasoned AND revolver = 0 AND term_months BETWEEN 288 AND 300 GROUP BY term""")
    endings = rows(db, """SELECT CASE WHEN charged_off THEN 'comparable_charged_off' ELSE 'comparable_paid_or_open' END AS ending,
                                 COUNT(*) AS loans, SUM(term_months IN (120, 180, 240, 300)) AS round_term,
                                 AVG(term_months IN (120, 180, 240, 300)) AS share_round_term,
                                 AVG(term_months >= 240) AS share_20_years_or_more
                          FROM comparable GROUP BY ending""")
    return {**{row.pop("term"): row for row in terms}, **{row.pop("ending"): row for row in endings}}


def history(db):
    """What the loan records say, read from the views."""
    groups = rows(db, """SELECT CASE WHEN naics_code = 811192 THEN 'car_washes' ELSE 'other_industries' END AS borrower,
                                COUNT(*) AS loans, SUM(charged_off) AS charged_off, AVG(charged_off) AS charge_off_rate,
                                SUM(charge_off_amount) / SUM(gross_approval) AS dollar_loss_rate
                         FROM disbursed WHERE seasoned GROUP BY borrower""")
    timing = rows(db, """SELECT COUNT(*) AS charged_off, AVG(years_to_charge_off <= 7) AS share_by_end_of_year_7,
                                AVG(years_to_charge_off <= 14) AS share_by_end_of_year_14
                         FROM comparable WHERE years_to_charge_off IS NOT NULL""")[0]
    for name, case in [("median_years", "base"), ("median_years_calm", "calm"), ("median_years_stress", "stress")]:
        timing[name] = median(row["years_to_charge_off"] for row in rows(
            db, f"SELECT years_to_charge_off FROM cases WHERE case_name = '{case}' AND years_to_charge_off IS NOT NULL"))
    ranking = rows(db, next(sql for question, sql in questions() if question.startswith("3.")))
    place = next(row for row in ranking if row["industry"] == "Car Washes")
    base = rows(db, "SELECT loans, charge_off_rate FROM loss_rates WHERE case_name = 'base'")[0]
    return {
        "term_on_file": history_of_terms(db),
        # How far chance alone could move the base charge-off rate: the usual 95% margin for a share of this many loans.
        "base_charge_off_rate_margin": 1.96 * (base["charge_off_rate"] * (1 - base["charge_off_rate"]) / base["loans"]) ** 0.5,
        "car_wash_place": {"place": place["place"], "industries": place["industries"]},
        "loans": db.execute("SELECT COUNT(*) FROM loans").fetchone()[0],
        "loans_paid_out": db.execute("SELECT COUNT(*) FROM disbursed").fetchone()[0],
        "car_wash_loans_paid_out": db.execute("SELECT COUNT(*) FROM car_washes").fetchone()[0],
        "seasoned": {row.pop("borrower"): row for row in groups},
        "car_washes_by_year": rows(db, """SELECT approval_fy, COUNT(*) AS loans, AVG(charged_off) AS charge_off_rate, seasoned
                                          FROM car_washes GROUP BY approval_fy ORDER BY approval_fy"""),
        "all_loans_by_year": rows(db, """SELECT approval_fy, COUNT(*) AS loans, AVG(charged_off) AS charge_off_rate
                                         FROM disbursed GROUP BY approval_fy ORDER BY approval_fy"""),
        "loss_rates": {row.pop("case_name"): row for row in rows(db, "SELECT * FROM loss_rates")},
        "comparable_still_open": db.execute("SELECT COUNT(*) FROM comparable WHERE status = 'EXEMPT'").fetchone()[0],
        "comparable_lost_more_than_approved": db.execute("SELECT COUNT(*) FROM comparable WHERE loss_per_dollar > 1").fetchone()[0],
        "timing": timing,
        "charge_offs_by_year_of_loan": rows(db, """SELECT CAST(years_to_charge_off AS INTEGER) + 1 AS year_of_loan, COUNT(*) AS charged_off
                                                   FROM comparable WHERE years_to_charge_off IS NOT NULL
                                                   GROUP BY year_of_loan ORDER BY year_of_loan"""),
    }


def run(db, borrower):
    past = history(db)
    verdict = u.decide(borrower)
    asked = borrower["request"]["loan"]
    return {
        "source": "SBA 7(a) loan records for fiscal 2000 to 2019, as of 30 September 2026. The borrower is made up.",
        "assumptions": {**borrower["request"], **borrower["policy"]},
        "history": past,
        "request": u.spread(borrower),
        "decision": verdict,
        "offer": u.spread(borrower, verdict["loan"]) if verdict["decision"] == "counteroffer" else None,
        "expected_loss": {name: {"on_request": u.expected_loss(asked, rate), "on_decision": u.expected_loss(verdict["loan"], rate)}
                          for name, rate in past["loss_rates"].items()},
    }


if __name__ == "__main__":
    database = HERE / "data" / "sba.db"
    if not database.exists():
        raise SystemExit("data/sba.db is missing. Run: python get_data.py, then python load_data.py")
    db = sqlite3.connect(database)
    write_answers(db)
    results = run(db, u.load_borrower())
    db.close()
    (HERE / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("Saved queries_output.md and results.json")
    print(f"Decision: {results['decision']['decision']} at ${results['decision']['loan']:,}")
