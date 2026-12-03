"""
Draw result.png: four pictures of the loan history and the decision.

    python chart.py

Run analysis.py first. Every number drawn here is read from results.json; nothing is worked out again.
"""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).parent
results = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
past = results["history"]

INK, QUIET, RULE = "#111111", "#5c5c5c", "#e4e4e4"
RED, GREY, PALE = "#c00000", "#8c8c8c", "#b9b9b9"
plt.rcParams.update({"font.family": ["Segoe UI", "DejaVu Sans"], "font.size": 10, "text.color": INK,
                     "axes.edgecolor": INK, "axes.linewidth": 0.8, "axes.labelcolor": QUIET, "axes.labelsize": 9.5,
                     "xtick.color": QUIET, "ytick.color": QUIET, "xtick.labelsize": 9, "ytick.labelsize": 9,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
                     "ytick.left": False, "axes.grid": True, "axes.grid.axis": "y", "grid.color": RULE, "grid.linewidth": 0.8,
                     "axes.axisbelow": True, "legend.frameon": False, "legend.fontsize": 9, "legend.labelcolor": QUIET})


def heading(ax, words):
    """A chart title set like a line of the write-up: serif, plain weight, flush left."""
    ax.set_title(words, loc="left", pad=12, fontfamily=["Georgia", "DejaVu Serif"], fontsize=12.5, fontweight="normal", color=INK)


fig, axes = plt.subplots(2, 2, figsize=(13, 10.4))

# 1. Share charged off by the year the loan was approved.
ax = axes[0, 0]
washes, everyone = past["car_washes_by_year"], past["all_loans_by_year"]
years = [row["approval_fy"] for row in washes]
first_young = min(row["approval_fy"] for row in washes if not row["seasoned"])
ax.axvspan(first_young - 0.5, years[-1] + 0.5, color="#f3f3f3", lw=0)
ax.plot(years, [100 * row["charge_off_rate"] for row in everyone], color=GREY, lw=2)
ax.plot(years, [100 * row["charge_off_rate"] for row in washes], color=RED, lw=2, marker="o", ms=4.5)
worst = max(washes, key=lambda row: row["charge_off_rate"])
ax.annotate(f"Car washes approved in {worst['approval_fy']}:\n{worst['charge_off_rate']:.0%} charged off", (worst["approval_fy"], 100 * worst["charge_off_rate"]),
            textcoords="offset points", xytext=(-10, 2), va="center", ha="right", fontsize=9, color=INK)
ax.text(years[0], 100 * everyone[0]["charge_off_rate"] + 2.5, "All 7(a) loans", fontsize=9, color=QUIET)
ax.text(years[0] + 0.1, 100 * washes[0]["charge_off_rate"] - 5, "Car washes", fontsize=9, color=RED)
ax.text((first_young + years[-1]) / 2, 23, "Too young to judge:\nmost charge-offs\ncome after year 8", ha="center", fontsize=9, color=QUIET)
ax.set_xticks(range(years[0], years[-1] + 1, 2))
ax.set_xlim(years[0] - 0.5, years[-1] + 0.5)
ax.set_ylim(0, None)
ax.set_xlabel("Fiscal year the loan was approved")
ax.set_ylabel("Loans charged off so far (% of loans paid out)")
heading(ax, "1. The year a car wash borrowed mattered more than being a car wash")

# 2. How long after approval the comparable loans were charged off.
ax = axes[0, 1]
timing = past["charge_offs_by_year_of_loan"]
total = sum(row["charged_off"] for row in timing)
ax.bar([row["year_of_loan"] for row in timing], [row["charged_off"] for row in timing], width=0.75,
       color=[PALE if row["year_of_loan"] <= 7 else INK for row in timing])
ax.set_xticks(range(1, 22, 2))
ax.set_xlabel("Year of the loan's life in which it was charged off")
ax.set_ylabel("Comparable car wash loans charged off")
ax.text(0.5, 0.93, f"Only {past['timing']['share_by_end_of_year_7']:.0%} of the {total} charge-offs\ncame in the first seven years.",
        transform=ax.transAxes, fontsize=9, color=INK, va="top")
heading(ax, f"2. The middle charge-off came {past['timing']['median_years']:.1f} years after approval,\n"
            "so a young loan proves little")

# 3. Expected loss on the loan asked for, split between the SBA and the lender.
ax = axes[1, 0]
names = {"calm": "Calm years", "base": "Every year,\nFY2000 to FY2012", "stress": "Approved just before\nthe 2008 recession"}
asked = results["request"]["loan"]
for i, name in enumerate(names):
    loss = results["expected_loss"][name]["on_request"]
    ax.barh(i, loss["lender"], color=INK, height=0.5)
    ax.barh(i, loss["sba"], left=loss["lender"], color=PALE, height=0.5, edgecolor="white", linewidth=2)
    # To the nearest $1,000: a few hundred charge-offs do not support more than that.
    ax.text(loss["total"] + asked * 0.004, i, f"${round(loss['total'], -3):,.0f}", va="center", fontsize=9.5, color=INK)
    ax.text(loss["lender"] / 2, i + 0.34, f"lender ${round(loss['lender'], -3):,.0f}", ha="left", va="bottom", fontsize=9, color=INK)
ax.text(results["expected_loss"]["stress"]["on_request"]["lender"] + 90000, 2 + 0.34, "the SBA's guaranteed part", ha="center", va="bottom", fontsize=9, color=QUIET)
ax.set_yticks(range(len(names)), list(names.values()))
ax.set_ylim(-0.6, 2.75)
ax.set_xlim(0, results["expected_loss"]["stress"]["on_request"]["total"] * 1.16)
ax.grid(False)
ax.grid(axis="x", color=RULE, lw=0.8)
ax.xaxis.set_major_formatter(lambda v, _: f"${v:,.0f}")
ax.tick_params(axis="y", labelsize=9, labelcolor=INK)
base = past["loss_rates"]["base"]
heading(ax, f"3. On ${asked:,}: {base['charge_off_rate']:.0%} of loans like it were charged off and\n"
            f"lost {base['loss_when_charged_off']:.0%} of the amount approved when they were")

# 4. Coverage for the loan asked for and the loan offered.
ax = axes[1, 1]
rules = results["assumptions"]
cases = {"as_it_trades": "As it\ntrades", "revenue_down": f"Revenue\ndown {-rules['stress_revenue_change']:.0%}",
         "rate_up": f"Rate up\n{100 * rules['stress_rate_rise']:.0f} points", "both": "Both\ntogether"}
offer = results["offer"] or results["request"]
for i, case in enumerate(cases):
    for shift, loan, colour in [(-0.19, results["request"], PALE), (0.19, offer, INK)]:
        ax.bar(i + shift, loan["dscr"][case], width=0.34, color=colour)
        ax.text(i + shift, loan["dscr"][case] + 0.03, f"{loan['dscr'][case]:.2f}", ha="center", fontsize=9, color=INK)
for x, floor in [(0, rules["min_dscr"]), (3, rules["min_dscr_under_stress"])]:
    ax.plot([x - 0.5, x + 0.5], [floor, floor], color=RED, lw=1.5)
    ax.text(x + 0.55, floor, f"floor {floor:.2f}", va="center", fontsize=9, color=RED)
ax.set_xlim(-0.65, 4.2)
ax.text(-0.19, 0.06, f"${results['request']['loan'] / 1e6:.1f}M\nasked", ha="center", fontsize=8.5, color=INK)
ax.text(0.19, 0.06, f"${offer['loan'] / 1e3:,.0f}K\noffered", ha="center", fontsize=8.5, color="white")
ax.set_xticks(range(len(cases)), list(cases.values()))
ax.set_ylim(0, 2.1)
ax.set_ylabel("Cash available over a year of loan payments (DSCR)")
heading(ax, f"4. ${asked:,} fails when sales fall and the rate rises together.\n${offer['loan']:,} just holds")

fig.tight_layout(h_pad=3, w_pad=3)
fig.savefig(HERE / "result.png", dpi=130, facecolor="white")
print("Saved result.png")
