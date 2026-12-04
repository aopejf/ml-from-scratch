"""
The sums an underwriter does on one loan request: the payment, the cash the business has to make it,
what happens if sales fall or the rate rises, and the largest loan that would still pass.

The borrower in borrower.json is made up. The interest rate, the coverage floors and the stress case are
assumptions set in that file. They are not SBA rules and not a quote of today's rates.
"""

import json
from pathlib import Path

HERE = Path(__file__).parent
FIXED_COSTS = ["labour", "repairs", "insurance_and_property_tax", "marketing", "admin"]


def load_borrower(path=HERE / "borrower.json"):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def payment(loan, annual_rate, months):
    """The level monthly payment that repays a loan."""
    rate = annual_rate / 12
    return loan * rate / (1 - (1 + rate) ** -months)


def loan_for_payment(monthly_payment, annual_rate, months):
    """The loan a monthly payment can repay: payment() turned round."""
    rate = annual_rate / 12
    return monthly_payment * (1 - (1 + rate) ** -months) / rate


def cash_flow(year, revenue_change=0.0):
    """Cash a year's trading leaves to pay the loan, before interest, tax and depreciation.
    Washing costs (chemicals, water, power, card fees) move with revenue. The other costs stay where they are."""
    moves_with_sales = (year["revenue"] - year["washing_costs"]) * (1 + revenue_change)
    return moves_with_sales - sum(year[cost] for cost in FIXED_COSTS)


def coverage(cash, loan, annual_rate, months):
    """Debt service coverage: cash available divided by a year of loan payments."""
    return cash / (12 * payment(loan, annual_rate, months))


def spread(borrower, loan=None):
    """Every figure the memo quotes about the borrower, for the loan asked for or for another amount."""
    request, policy, home = borrower["request"], borrower["policy"], borrower["household"]
    loan = request["loan"] if loan is None else loan
    rate, months = request["annual_rate"], request["term_months"]
    latest = borrower["history"][-1]
    cash = cash_flow(latest)
    stressed_cash = cash_flow(latest, policy["stress_revenue_change"])
    stressed_rate = rate + policy["stress_rate_rise"]
    payments = 12 * payment(loan, rate, months)
    household_cash = cash + home["owner_salary_from_the_wash"] + home["other_income"] - home["living_costs"]
    counted = sum(item["appraised"] * item["counted_at"] for item in borrower["collateral"])
    return {
        "loan": loan,
        "monthly_payment": payment(loan, rate, months),
        "annual_payments": payments,
        "cash_by_year": {str(year["year"]): cash_flow(year) for year in borrower["history"]},
        "cash_under_stress": stressed_cash,
        "dscr_by_year": {str(year["year"]): cash_flow(year) / payments for year in borrower["history"]},
        "dscr": {
            "as_it_trades": coverage(cash, loan, rate, months),
            "revenue_down": coverage(stressed_cash, loan, rate, months),
            "rate_up": coverage(cash, loan, stressed_rate, months),
            "both": coverage(stressed_cash, loan, stressed_rate, months),
        },
        "global_dscr": household_cash / (payments + home["personal_debt_payments"]),
        "collateral_counted": counted,
        "collateral_cover": counted / loan,
        "buyer_cash_needed": sum(borrower["uses"].values()) - loan,
    }


def largest_loan(borrower):
    """The largest loan that clears both tests: the coverage floor as the wash trades today,
    and the lower floor with revenue down and the rate up together."""
    request, policy = borrower["request"], borrower["policy"]
    latest = borrower["history"][-1]
    today = loan_for_payment(cash_flow(latest) / policy["min_dscr"] / 12, request["annual_rate"], request["term_months"])
    stressed = loan_for_payment(cash_flow(latest, policy["stress_revenue_change"]) / policy["min_dscr_under_stress"] / 12,
                                request["annual_rate"] + policy["stress_rate_rise"], request["term_months"])
    return min(today, stressed)


def decide(borrower):
    """Approve the request if it passes both tests. Otherwise offer the largest loan that does, rounded down.
    Decline if that is under half of what was asked for, because that is a different deal."""
    asked = borrower["request"]["loan"]
    step = borrower["policy"]["round_offer_down_to"]
    limit = largest_loan(borrower)
    if limit >= asked:
        return {"decision": "approve", "loan": asked, "largest_loan": limit}
    offer = int(limit // step) * step
    if offer < asked / 2:
        return {"decision": "decline", "loan": 0, "largest_loan": limit}
    return {"decision": "counteroffer", "loan": offer, "largest_loan": limit}


def expected_loss(loan, loss_rate):
    """Expected loss over the life of the loan from one row of the loss_rates view,
    split between the SBA and the lender in proportion to the guarantee."""
    total = loan * loss_rate["charge_off_rate"] * loss_rate["loss_when_charged_off"]
    return {"total": total, "sba": total * loss_rate["guaranteed_share"], "lender": total * (1 - loss_rate["guaranteed_share"])}
