"""
Break the code on purpose, one line at a time, and see whether the tests notice.

    python break_it.py

Each break swaps one line for a wrong one, runs the tests, and puts the line back. A break counts as caught only
if a test other than the two comparisons with results.json fails: those two would notice any change at all, so
they say nothing about whether the sums are tested. Takes about three minutes. Not part of the automatic run.
"""

import re
import subprocess
import sys
from pathlib import Path

FOLDER = Path(__file__).parent
ROOT = FOLDER.parent
SNAPSHOTS = ("test_results_json_is_what_the_code_gives_today", "test_results_json_matches_the_sba_database_when_it_is_here")

# (what goes wrong, file, the right line, the wrong line)
BREAKS = [
    ("cancelled loans counted as paid out", "views.sql",
     "WHERE status IN ('PIF', 'CHGOFF', 'EXEMPT');", "WHERE status IN ('PIF', 'CHGOFF', 'EXEMPT', 'CANCLD');"),
    ("size band leaves out its two ends", "views.sql",
     "gross_approval BETWEEN 500000 AND 2000000", "gross_approval > 500000 AND gross_approval < 2000000"),
    ("cut-off moved a year later", "views.sql", "approval_fy <= 2012 ", "approval_fy <= 2013 "),
    ("loss when charged off averaged over every loan", "views.sql",
     "AVG(CASE WHEN charged_off THEN loss_per_dollar END)     AS loss_when_charged_off", "AVG(loss_per_dollar)     AS loss_when_charged_off"),
    ("stress years run to 2009", "views.sql", "BETWEEN 2005 AND 2008", "BETWEEN 2005 AND 2009"),
    ("revolving credit lines let in", "views.sql", "  AND revolver = 0\n", ""),
    ("loss per dollar divided by the guaranteed part", "views.sql",
     "charge_off_amount / gross_approval AS loss_per_dollar", "charge_off_amount / sba_guaranteed AS loss_per_dollar"),
    ("year of the loan counted from zero", "queries.sql",
     "CAST(years_to_charge_off AS INTEGER) + 1 AS year_of_loan", "CAST(years_to_charge_off AS INTEGER) AS year_of_loan"),
    ("industry needs more than 1,000 loans, not at least", "queries.sql", "HAVING COUNT(*) >= 1000", "HAVING COUNT(*) > 1000"),
    ("industries ranked best first", "queries.sql", "ORDER BY dollar_loss_rate DESC", "ORDER BY dollar_loss_rate ASC"),
    ("lender's and SBA's parts swapped in query 8", "queries.sql",
     "ROUND(1000000 * expected_loss_rate * (1 - guaranteed_share)) AS falls_on_the_lender",
     "ROUND(1000000 * expected_loss_rate * guaranteed_share) AS falls_on_the_lender"),
    ("payment formula one month short", "underwriting.py",
     "return loan * rate / (1 - (1 + rate) ** -months)", "return loan * rate / (1 - (1 + rate) ** -(months - 1))"),
    ("washing costs stay put when sales fall", "underwriting.py",
     '(year["revenue"] - year["washing_costs"]) * (1 + revenue_change)', 'year["revenue"] * (1 + revenue_change) - year["washing_costs"]'),
    ("largest loan takes the easier test", "underwriting.py", "return min(today, stressed)", "return max(today, stressed)"),
    ("offer rounded up", "underwriting.py", "offer = int(limit // step) * step", "offer = (int(limit // step) + 1) * step"),
    ("lender's and SBA's parts swapped", "underwriting.py",
     '"sba": total * loss_rate["guaranteed_share"], "lender": total * (1 - loss_rate["guaranteed_share"])',
     '"lender": total * loss_rate["guaranteed_share"], "sba": total * (1 - loss_rate["guaranteed_share"])'),
    ("household coverage forgets living costs", "underwriting.py", ' - home["living_costs"]', ""),
    ("decline only under a quarter of the request", "underwriting.py", "if offer < asked / 2:", "if offer < asked / 4:"),
    ("stress test forgets the rate rise", "underwriting.py",
     'request["annual_rate"] + policy["stress_rate_rise"], request["term_months"])', 'request["annual_rate"], request["term_months"])'),
    ("loader leaves 'P I F' as the file writes it", "load_data.py", '    loans["status"] = loans.status.str.replace(" ", "")\n', ""),
    ("loader reads N as a revolver", "load_data.py", '(loans.revolver == "Y")', '(loans.revolver == "N")'),
]


def failed_tests():
    run = subprocess.run([sys.executable, "-m", "pytest", "tests/test_sba_underwriting.py", "-q", "-p", "no:cacheprovider"],
                         cwd=ROOT, capture_output=True, text=True)
    return sorted(set(re.findall(r"^(?:FAILED|ERROR) \S+::(\w+)", run.stdout, re.M)))


assert failed_tests() == [], "tests must pass before anything is broken"
missed = []
for name, file, old, new in BREAKS:
    path = FOLDER / file
    original = path.read_bytes()
    text = original.decode("utf-8").replace("\r\n", "\n")
    assert old in text, f"cannot find the line for: {name}"
    try:
        path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")
        failed = failed_tests()
    finally:
        path.write_bytes(original)
    beyond = [test for test in failed if test not in SNAPSHOTS]
    print(f"{'CAUGHT' if beyond else 'SNAPSHOT ONLY' if failed else 'MISSED'} | {name} | {len(failed)} failed | {', '.join(beyond[:4])}")
    if not beyond:
        missed.append(name)
assert failed_tests() == [], "files were not restored"
print(f"{len(BREAKS)} breaks, {len(BREAKS) - len(missed)} caught by a test that is not a snapshot. Not caught: {missed}")
