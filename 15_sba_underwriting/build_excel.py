"""
Build the Excel workbook: sba_underwriting.xlsx

    python build_excel.py

Run analysis.py first. The workbook does the borrower's sums again with live Excel formulas, so anyone can
change a blue cell (the loan, the rate, a year's revenue, the stress) and watch the decision move.
check_excel.ps1 opens it in Excel and compares its answers with Python's.

Sheets:
    Underwriting    the request, three years of trading, the stress test, the largest loan, the expected loss
    Loan history    car wash loans by the year they were approved, from the SBA's records
"""

import json
from pathlib import Path

import xlsxwriter

import underwriting as u

here = Path(__file__).parent
results = json.loads((here / "results.json").read_text(encoding="utf-8"))
borrower = u.load_borrower()
request, policy, home = borrower["request"], borrower["policy"], borrower["household"]

book = xlsxwriter.Workbook(here / "sba_underwriting.xlsx")
title = book.add_format({"bold": True, "font_size": 14})
section = book.add_format({"bold": True, "bottom": 1})
head = book.add_format({"bold": True, "bottom": 1, "align": "right", "text_wrap": True, "valign": "bottom"})
note = book.add_format({"italic": True, "font_color": "#595959"})
money = book.add_format({"num_format": "#,##0;[Red]-#,##0"})
money_bold = book.add_format({"num_format": "#,##0;[Red]-#,##0", "bold": True, "top": 1})
times = book.add_format({"num_format": '0.00"x"'})
times_bold = book.add_format({"num_format": '0.00"x"', "bold": True})
pct = book.add_format({"num_format": "0.0%"})
right = book.add_format({"align": "right", "bold": True})
# Finance convention: blue for numbers you may change, black for formulas.
in_money = book.add_format({"num_format": "#,##0", "font_color": "#0000FF", "bg_color": "#FFF9E5"})
in_pct = book.add_format({"num_format": "0.0%", "font_color": "#0000FF", "bg_color": "#FFF9E5"})
in_times = book.add_format({"num_format": '0.00"x"', "font_color": "#0000FF", "bg_color": "#FFF9E5"})
in_num = book.add_format({"num_format": "0", "font_color": "#0000FF", "bg_color": "#FFF9E5"})

s = book.add_worksheet("Underwriting")
s.set_column("A:A", 46)
s.set_column("B:F", 16)
s.write("A1", "SBA 7(a) loan request: buying an express car wash", title)
s.write("A2", "The borrower is made up. Blue cells are assumptions: change one and everything below it moves.", note)

s.write("A4", "The request", section)
s.write("A5", "Loan amount")
s.write("B5", request["loan"], in_money)
s.write("A6", "Interest rate (an assumption, not a quote)")
s.write("B6", request["annual_rate"], in_pct)
s.write("A7", "Term in months")
s.write("B7", request["term_months"], in_num)
s.write("A8", "Monthly payment")
s.write_formula("B8", "=-PMT(B6/12,B7,B5)", money)
s.write("A9", "Payments in a year")
s.write_formula("B9", "=12*B8", money)

s.write("A11", "Three years of trading", section)
lines = [("revenue", "Revenue"), ("washing_costs", "Washing costs (chemicals, water, power, card fees)"), ("labour", "Labour"),
         ("repairs", "Repairs"), ("insurance_and_property_tax", "Insurance and property tax"), ("marketing", "Marketing"),
         ("admin", "Admin")]
for column, year in zip("BCD", borrower["history"]):
    s.write(f"{column}11", year["year"], head)
    for row, (key, _) in enumerate(lines, start=12):
        s.write(f"{column}{row}", year[key], in_money)
    s.write_formula(f"{column}19", f"={column}12-SUM({column}13:{column}18)", money_bold)
    s.write_formula(f"{column}20", f"={column}19/$B$9", times)
for row, (_, label) in enumerate(lines, start=12):
    s.write(f"A{row}", label)
s.write("A19", "Cash available to pay the loan")
s.write("A20", "Coverage: cash available over a year of payments (DSCR)")

s.write("A22", "The tests (the bank's policy, assumed)", section)
s.write("A23", "Stress: change in revenue")
s.write("B23", policy["stress_revenue_change"], in_pct)
s.write("A24", "Stress: rise in the interest rate")
s.write("B24", policy["stress_rate_rise"], in_pct)
s.write("A25", "Lowest coverage allowed as the wash trades today")
s.write("B25", policy["min_dscr"], in_times)
s.write("A26", "Lowest coverage allowed with both stresses together")
s.write("B26", policy["min_dscr_under_stress"], in_times)
s.write("A27", "Cash available after the change in revenue")
s.write_formula("B27", "=(D12-D13)*(1+B23)-SUM(D14:D18)", money)
s.write("A28", "Payments in a year at the higher rate")
s.write_formula("B28", "=-12*PMT((B6+B24)/12,B7,B5)", money)

for column, words in zip("ABCD", ["Coverage on the latest year", "DSCR", "Floor", "Passes?"]):
    s.write(f"{column}30", words, section if column == "A" else head)
s.write("A31", "As it trades")
s.write_formula("B31", "=D19/B9", times_bold)
s.write_formula("C31", "=B25", times)
s.write_formula("D31", '=IF(B31>=C31,"yes","no")', right)
s.write("A32", "Revenue down")
s.write_formula("B32", "=B27/B9", times)
s.write("A33", "Rate up")
s.write_formula("B33", "=D19/B28", times)
s.write("A34", "Both together")
s.write_formula("B34", "=B27/B28", times_bold)
s.write_formula("C34", "=B26", times)
s.write_formula("D34", '=IF(B34>=C34,"yes","no")', right)

s.write("A36", "The largest loan that passes both tests", section)
s.write("A37", "Held to the floor as it trades")
s.write_formula("B37", "=PV(B6/12,B7,-D19/B25/12)", money)
s.write("A38", "Held to the floor with both stresses")
s.write_formula("B38", "=PV((B6+B24)/12,B7,-B27/B26/12)", money)
s.write("A39", "Largest loan")
s.write_formula("B39", "=MIN(B37,B38)", money_bold)
s.write("A40", "Round an offer down to the nearest")
s.write("B40", policy["round_offer_down_to"], in_money)
s.write("A41", "Decision on the loan amount above")
s.write_formula("B41", '=IF(B39>=B5,"approve",IF(FLOOR(B39,B40)<B5/2,"decline","counteroffer"))', right)
s.write("A42", "Loan to offer")
s.write_formula("B42", '=IF(B41="approve",B5,IF(B41="decline",0,FLOOR(B39,B40)))', money_bold)

s.write("A44", "The household (global cash flow)", section)
for row, (key, label) in enumerate([("owner_salary_from_the_wash", "Owner's salary from the wash (already inside labour)"),
                                    ("other_income", "Other household income"), ("living_costs", "Living costs"),
                                    ("personal_debt_payments", "Personal debt payments (mortgage, car)")], start=45):
    s.write(f"A{row}", label)
    s.write(f"B{row}", home[key], in_money)
s.write("A49", "Global coverage: all cash in over all debt payments")
s.write_formula("B49", "=(D19+B45+B46-B47)/(B9+B48)", times_bold)

for column, words in zip("ABCD", ["Collateral", "Appraised", "Counted at", "Counted"]):
    s.write(f"{column}51", words, section if column == "A" else head)
for row, item in enumerate(borrower["collateral"], start=52):
    s.write(f"A{row}", item["asset"])
    s.write(f"B{row}", item["appraised"], in_money)
    s.write(f"C{row}", item["counted_at"], in_pct)
    s.write_formula(f"D{row}", f"=B{row}*C{row}", money)
s.write("A54", "Collateral counted")
s.write_formula("D54", "=SUM(D52:D53)", money_bold)
s.write("A55", "Collateral counted over the loan")
s.write_formula("D55", "=D54/B5", pct)

s.write("A57", "What the buyer must put in", section)
s.write("A58", "Purchase price")
s.write("B58", borrower["uses"]["purchase_price"], in_money)
s.write("A59", "Closing costs and working capital")
s.write("B59", borrower["uses"]["closing_costs_and_working_capital"], in_money)
s.write("A60", "Buyer's own cash, or a seller note with no payments")
s.write_formula("B60", "=B58+B59-B5", money_bold)

for column, words in zip("ABCDEF", ["Expected loss, going by comparable loans", "Share charged off", "Lost when charged off",
                                    "SBA guaranteed", "Expected loss", "The lender's part"]):
    s.write(f"{column}62", words, section if column == "A" else head)
s.set_row(61, 30)
for row, name in enumerate(["calm", "base", "stress"], start=63):
    rate = results["history"]["loss_rates"][name]
    s.write(f"A{row}", f"{name.capitalize()}: comparable loans {rate['years'][0].lower()}{rate['years'][1:]}")
    s.write(f"B{row}", rate["charge_off_rate"], pct)
    s.write(f"C{row}", rate["loss_when_charged_off"], pct)
    s.write(f"D{row}", rate["guaranteed_share"], pct)
    s.write_formula(f"E{row}", f"=$B$5*B{row}*C{row}", money)
    s.write_formula(f"F{row}", f"=E{row}*(1-D{row})", money)
s.write("A66", "The three rates in columns B to D come from the SBA's loan records (see views.sql). They are values, not formulas.", note)

h = book.add_worksheet("Loan history")
h.set_column("A:D", 18)
h.write("A1", "SBA 7(a) loans to car washes, by the fiscal year they were approved", title)
h.write("A2", "Loans that were paid out. Years after 2012 are too young to judge: most charge-offs come after year 8.", note)
for column, words in zip("ABCD", ["Approved in fiscal", "Loans paid out", "Share charged off", "Old enough to judge"]):
    h.write(f"{column}4", words, head)
for row, year in enumerate(results["history"]["car_washes_by_year"], start=5):
    h.write(f"A{row}", year["approval_fy"])
    h.write(f"B{row}", year["loans"])
    h.write(f"C{row}", year["charge_off_rate"], pct)
    h.write(f"D{row}", "yes" if year["seasoned"] else "too young", right)

book.close()
print("Saved sba_underwriting.xlsx")
