"""
Draw result.png and result_dark.png: four pictures of the loan history and the decision.

    python chart.py

Run analysis.py first. Every number drawn here is read from results.json; nothing is worked out again.
The look (colours, type, the light and dark versions) lives in ../_look/look.py and is shared by every project.
"""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "_look"))
import look

results = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
past = results["history"]
rules = results["assumptions"]
asked = results["request"]["loan"]
offer = results["offer"] or results["request"]
base = past["loss_rates"]["base"]

for t in look.modes():
    fig = plt.figure(figsize=(13, 12.4))
    first = look.header(fig, "15  Would you lend a car wash $1,000,000?", f"${offer['loan']:,}",
                        [f"offered against the ${asked:,} asked for,", "after reading how loans like it have ended"],
                        [f"{past['loans']:,} SBA 7(a) loans on file", f"{past['car_wash_loans_paid_out']:,} paid out to car washes",
                         f"{base['loans']:,} comparable, {base['charged_off']} charged off", "real loan records",
                         "made-up borrower"], t)
    top = fig.add_gridspec(1, 2, width_ratios=[7, 5], left=0.06, right=0.975, top=first, bottom=0.47, wspace=0.2)
    low = fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.06, right=0.975, top=0.322, bottom=0.08, wspace=0.2)

    # Share charged off by the year the loan was approved.
    ax = fig.add_subplot(top[0])
    washes, everyone = past["car_washes_by_year"], past["all_loans_by_year"]
    years = [row["approval_fy"] for row in washes]
    first_young = min(row["approval_fy"] for row in washes if not row["seasoned"])
    ax.axvspan(first_young - 0.5, years[-1] + 0.5, color=t.pale, alpha=0.3, lw=0)
    ax.plot(years, [100 * row["charge_off_rate"] for row in everyone], color=t.mid, lw=1.8)
    ax.plot(years, [100 * row["charge_off_rate"] for row in washes], color=t.accent, lw=2, marker="o", ms=4.5,
            markeredgecolor=t.surface, markeredgewidth=1)
    worst = max(washes, key=lambda row: row["charge_off_rate"])
    ax.annotate(f"approved in {worst['approval_fy']}", (worst["approval_fy"], 100 * worst["charge_off_rate"]), textcoords="offset points",
                xytext=(-44, 0), va="center", ha="right", fontsize=10.5, color=t.ink,
                arrowprops=dict(arrowstyle="-", color=t.quiet, lw=0.8, shrinkA=2, shrinkB=6))
    ax.annotate(f"{worst['charge_off_rate']:.0%} charged off", (worst["approval_fy"], 100 * worst["charge_off_rate"]), textcoords="offset points",
                xytext=(-44, -10), va="top", ha="right", fontsize=9.5, fontfamily=look.FIGURES, color=t.quiet)
    ax.text((first_young + years[-1]) / 2, 100 * worst["charge_off_rate"] * 0.6, "too young to judge:\nmost charge-offs\ncome after year 8",
            ha="center", va="center", fontsize=9.5, color=t.quiet, linespacing=1.4)
    ax.set_xticks(range(years[0], years[-1] + 1, 2))
    ax.set_xlim(years[0] - 0.5, years[-1] + 0.5)
    ax.set_ylim(0, None)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_xlabel("Fiscal year the loan was approved")
    ax.set_ylabel("Loans charged off so far")
    look.figures(ax)
    look.title(ax, "Fig 1  Charge-offs by year of approval", "The year a car wash borrowed mattered\nmore than being a car wash", t,
               key=[(t.accent, "car washes"), (t.mid, "all 7(a) loans")])

    # How long after approval the comparable loans were charged off.
    ax = fig.add_subplot(top[1])
    timing = past["charge_offs_by_year_of_loan"]
    total = sum(row["charged_off"] for row in timing)
    ax.bar([row["year_of_loan"] for row in timing], [row["charged_off"] for row in timing], width=0.72,
           color=[t.pale if row["year_of_loan"] <= 7 else t.ink for row in timing])
    ax.set_xticks(range(1, 22, 2))
    ax.set_xlabel("Year of the loan's life in which it was charged off")
    ax.set_ylabel("Comparable car wash loans charged off")
    look.figures(ax)
    look.title(ax, "Fig 2  When the charge-offs came",
               f"The middle charge-off came {past['timing']['median_years']:.1f} years in,\nso a young loan proves little", t,
               key=[(t.pale, f"first seven years: {past['timing']['share_by_end_of_year_7']:.0%} of {total}"), (t.ink, "later")])

    # Coverage for the loan asked for and the loan offered.
    ax = fig.add_subplot(low[0])
    cases = {"as_it_trades": "as it\ntrades", "revenue_down": f"revenue\ndown {-rules['stress_revenue_change']:.0%}",
             "rate_up": f"rate up\n{100 * rules['stress_rate_rise']:.0f} points", "both": "both\ntogether"}
    for i, case in enumerate(cases):
        for shift, loan, colour in [(-0.19, results["request"], t.pale), (0.19, offer, t.ink)]:
            ax.bar(i + shift, loan["dscr"][case], width=0.34, color=colour)
            ax.text(i + shift, loan["dscr"][case] + 0.03, f"{loan['dscr'][case]:.2f}", ha="center", fontsize=9.5, fontfamily=look.FIGURES, color=t.ink)
    for x, floor in [(0, rules["min_dscr"]), (3, rules["min_dscr_under_stress"])]:
        ax.plot([x - 0.5, x + 0.5], [floor, floor], color=t.accent, lw=1.8)
        side = -1 if x == 0 else 1  # the first label goes left of its line, clear of the next bars' figures
        ax.text(x + side * 0.56, floor, f"floor {floor:.2f}", va="center", ha="right" if side < 0 else "left", fontsize=9.5,
                fontfamily=look.FIGURES, color=t.ink)
    ax.set_xlim(-1.8, 4.4)
    ax.set_xticks(range(len(cases)), list(cases.values()))
    ax.set_ylim(0, 2.1)
    ax.set_ylabel("Cash available for each $1 of loan payments")
    look.figures(ax)
    for label in ax.get_xticklabels():
        label.set_fontfamily(look.WORDS)
    look.title(ax, "Fig 3  Can it make the payments?", f"${asked:,} fails when sales fall and\nthe rate rises together. ${offer['loan']:,} just holds", t,
               key=[(t.pale, f"${asked / 1e6:.1f}M asked"), (t.ink, f"${offer['loan'] / 1e3:,.0f}K offered"), (t.accent, "the bank's floor")])

    # Expected loss on the loan asked for, split between the SBA and the lender.
    ax = fig.add_subplot(low[1])
    names = {"calm": "Approved in calm years", "base": "Every year, FY2000 to FY2012", "stress": "Approved just before the 2008 recession"}
    widest = results["expected_loss"]["stress"]["on_request"]["total"]
    for i, (name, words) in enumerate(names.items()):
        loss = results["expected_loss"][name]["on_request"]
        ax.barh(i, loss["lender"], color=t.ink, height=0.24)
        ax.barh(i, loss["sba"], left=loss["lender"], color=t.pale, height=0.24, edgecolor=t.surface, linewidth=2)
        # To the nearest $1,000: a few hundred charge-offs do not support more than that.
        ax.text(0, i + 0.2, words, va="bottom", fontsize=10, color=t.ink)
        ax.text(loss["total"] + widest * 0.02, i, f"${round(loss['total'], -3):,.0f}", va="center", fontsize=10.5, fontfamily=look.FIGURES, color=t.ink)
        ax.text(loss["total"] + widest * 0.02, i - 0.26, f"lender ${round(loss['lender'], -3):,.0f}", va="center", fontsize=9, fontfamily=look.FIGURES, color=t.quiet)
    ax.set_yticks([])
    ax.set_ylim(-0.55, 2.6)
    ax.set_xlim(0, widest * 1.3)
    ax.set_xticks(range(0, 250_001, 50_000))
    ax.grid(False)
    ax.grid(axis="x", color=t.rule, lw=0.8)
    ax.xaxis.set_major_formatter(lambda v, _: f"${v:,.0f}")
    look.figures(ax)
    look.title(ax, "Fig 4  Expected loss on the $1,000,000 asked for",
               f"{base['charge_off_rate']:.0%} of loans like it were charged off and\nlost {base['loss_when_charged_off']:.0%} of the amount approved", t,
               key=[(t.ink, "the lender's share"), (t.pale, "the SBA's guaranteed part")])

    look.footer(fig, "Source: results.json, written by analysis.py from the SBA's public 7(a) loan files. The borrower is made up.", t)
    look.save(fig, HERE / "result", t)
