"""
Run the whole finance pack on the made-up chain.

    python analysis.py

Prints the findings, and saves:
    results.json     every number, for the dashboard, the Excel model and the memo
    data.js          the same numbers in the form the dashboard page loads
    result.png       four charts for the README, and result_dark.png for a dark page
It also copies the dashboard into ../docs/finance, the folder the website is served from.
"""

import json
import shutil
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import finance as f

here = Path(__file__).parent
sys.path.insert(0, str(here.parent / "_look"))
import look

YEAR = 2025
data = f.load()
m = data["monthly"]

# ---------------------------------------------------------------------------
# Run everything
# ---------------------------------------------------------------------------
card, card_info = f.scorecard(data, YEAR)
members = f.membership(data, YEAR)
var = f.variance(data, YEAR)
var_by_site = {int(s): f.variance(data, YEAR, site_id=s) for s in data["sites"].site_id}
fc = f.forecast(data)
test = f.backtest(data)
s24 = f.site28(data)

by_year = m.groupby("year").agg(revenue=("revenue", "sum"), profit=("profit", "sum"), cars=("cars", "sum"))
overhead = data["corporate"].assign(year=data["corporate"].month.str[:4].astype(int)).groupby("year").overhead.sum()
by_month = m.groupby("month").agg(revenue=("revenue", "sum"), profit=("profit", "sum"), cars=("cars", "sum"), members=("members_end", "sum"))
fc_month = fc.groupby("month").agg(revenue=("revenue", "sum"), cars=("cars", "sum"), members=("members_end", "sum"))
fc_site = fc.groupby("site_id").agg(revenue=("revenue", "sum"), cars=("cars", "sum"))

chain_labour_share = (m.groupby("month").labour.sum() / m.groupby("month").revenue.sum())
site_monthly = {}
for sid, g in m.groupby("site_id"):
    site_monthly[int(sid)] = dict(
        months=g.month.tolist(), revenue=g.revenue.round().tolist(), profit=g.profit.round().tolist(),
        cars=g.cars.round().tolist(), members=g.members_end.tolist(),
        labour_share=(g.labour / g.revenue).round(4).tolist(),
        chemicals_per_car=(g.chemicals / g.cars).round(4).tolist(),
        churn=(g.cancels / g.members_start.replace(0, np.nan)).round(4).fillna(0).tolist(),
    )

results = dict(
    note="All data is made up. No real company, site or customer.",
    year=YEAR,
    chain=dict(
        by_year={int(y): dict(revenue=float(r.revenue), site_profit=float(r.profit), cars=float(r.cars),
                              head_office=float(overhead[y]), profit_after_head_office=float(r.profit - overhead[y]))
                 for y, r in by_year.iterrows()},
        months=by_month.index.tolist(), revenue=by_month.revenue.round().tolist(), profit=by_month.profit.round().tolist(),
        cars=by_month.cars.round().tolist(), members=by_month.members.tolist(),
        labour_share=chain_labour_share.round(4).tolist(),
    ),
    scorecard=json.loads(card.round(4).to_json(orient="records")),
    scorecard_info=card_info,
    site_monthly=site_monthly,
    membership=members,
    variance=var,
    variance_by_site=var_by_site,
    forecast=dict(months=fc_month.index.tolist(), revenue=fc_month.revenue.round().tolist(), cars=fc_month.cars.round().tolist(),
                  members=fc_month.members.round().tolist(),
                  by_site={int(k): dict(revenue=float(v.revenue), cars=float(v.cars)) for k, v in fc_site.iterrows()},
                  backtest=test),
    site28=s24,
)
text = json.dumps(results, indent=1, default=float)
(here / "results.json").write_text(text, encoding="utf-8")
(here / "data.js").write_text("window.DATA = " + json.dumps(results, default=float) + ";\n", encoding="utf-8")

# ---------------------------------------------------------------------------
# Print the findings
# ---------------------------------------------------------------------------
y = results["chain"]["by_year"][YEAR]
print(f"{YEAR}: revenue ${y['revenue'] / 1e6:.1f}m, site profit ${y['site_profit'] / 1e6:.1f}m ({y['site_profit'] / y['revenue']:.0%}), "
      f"after head office ${y['profit_after_head_office'] / 1e6:.1f}m ({y['profit_after_head_office'] / y['revenue']:.0%}).\n")

print("1. SITE SCORECARD (best margin first)")
print(f"{'Site':9s}{'Revenue':>11s}{'Margin':>8s}{'Labour':>8s}{'Chem/car':>10s}{'Churn':>7s}  Flag")
for r in card.itertuples():
    worth = f" (fixing it is worth about ${r.fix_worth_per_year:,.0f} a year)" if r.fix_worth_per_year else ""
    print(f"{r.name:9s}{r.revenue:>11,.0f}{r.margin:>8.0%}{r.labour_share:>8.0%}{r.chemicals_recent:>10.2f}{r.churn:>7.1%}  {r.flags}{worth}")

print(f"\n2. MEMBERSHIP\n   {members['members']:,} members ({members['members'] - members['members_a_year_ago']:+,} in the year), "
      f"paying ${members['fee']:.2f} a month: ${members['monthly_recurring_revenue'] / 1e6:.2f}m a month of recurring revenue.")
print(f"   {members['churn']:.1%} cancel each month. Of new members, {members['retention'][12]:.0%} are still members a year later.")
print(f"   A new member is worth ${members['ltv']:,.0f} (LTV) and costs ${members['cac']:,.0f} in marketing to win (CAC): "
      f"{members['ltv_to_cac']:.0f} to 1, paid back in {members['payback_months']:.1f} months.")

print(f"\n3. BUDGET AGAINST ACTUAL\n   Profit was ${var['actual_profit'] / 1e6:.2f}m against a budget of ${var['budget_profit'] / 1e6:.2f}m: "
      f"${(var['actual_profit'] - var['budget_profit']) / 1e3:+,.0f}k.")
for name, value in var["effects"].items():
    print(f"   {name:24s}{value / 1e3:>+9,.0f}k")

print(f"\n4. FORECAST\n   Tested on 2025 using only 2023-24, on {test['sites_tested']} established sites: monthly cars were off by "
      f"{test['monthly_miss_model']:.1%} on average.\n   The simple rule 'same as this month last year' was off by {test['monthly_miss_same_month_last_year']:.1%}.")
print(f"   2026 forecast: revenue ${fc.revenue.sum() / 1e6:.1f}m ({fc.revenue.sum() / y['revenue'] - 1:+.1%}), {fc.cars.sum() / 1e6:.2f}m cars.")

print(f"\n5. SITE 28\n   Volume model from {s24['model']['sites_used']} established sites: each extra 1,000 cars of daily traffic adds "
      f"{s24['model']['per_1000_traffic']:,.0f} washes a year,\n   each nearby competitor takes away {-s24['model']['per_competitor']:,.0f}.")
print(f"   {'Candidate':20s}{'Cars/yr':>9s}{'NPV low':>11s}{'NPV expected':>14s}{'NPV high':>11s}{'IRR':>7s}{'Payback':>9s}")
for c in s24["candidates"]:
    e = c["cases"]["Expected"]
    payback = f"{e['payback_years']:.1f} yrs" if e["payback_years"] else "never"
    print(f"   {c['candidate']:20s}{c['cars_expected']:>9,.0f}{c['cases']['Low']['npv'] / 1e6:>10.2f}m{e['npv'] / 1e6:>13.2f}m"
          f"{c['cases']['High']['npv'] / 1e6:>10.2f}m{e['irr']:>7.1%}{payback:>9s}")

# ---------------------------------------------------------------------------
# Charts for the README
# The look (colours, type, the light and dark versions) lives in ../_look/look.py and is shared by every project.
# ---------------------------------------------------------------------------
def money(value, places=1):
    """A signed amount in $ millions: +$1.6m, -$0.7m."""
    return f"{'-' if value < 0 else '+'}${abs(value) / 1e6:.{places}f}m"


def thousands(value):
    return f"{'-' if value < 0 else '+'}${abs(value) / 1e3:,.0f}k"


def hang(ax, x, top, first, second, t, **second_style):
    """Two lines hanging to the right of the top of a pole, each on a patch of background so no grid line runs through it."""
    place = dict(xy=(x, top), textcoords="offset points", va="top")
    patch = dict(color=t.surface, bbox=dict(fc=t.surface, ec="none", pad=3))
    for ink, quiet in (patch, patch), (dict(color=t.ink), dict(color=t.quiet)):  # both patches first, then both lines on top
        ax.annotate(first, xytext=(5, 1), fontsize=10.5, **place, **ink)
        ax.annotate(second, xytext=(5, -13), fontsize=9.5, **place, **second_style, **quiet)


# 1. The scorecard: what each site's flag says, and which bars it belongs to (neighbours with the same flag share one label).
new_site = card["flags"].str.contains("filling").to_numpy()
has_flag = (card["flags"] != "").to_numpy() & ~new_site
notes = []
for i, (number, flag) in enumerate(zip(card.site_id, card["flags"])):
    if not flag:
        continue
    if notes and notes[-1]["flag"] == flag and notes[-1]["bars"][-1] == i - 1:
        notes[-1]["bars"].append(i)
        notes[-1]["sites"].append(number)
    else:
        notes.append(dict(flag=flag, bars=[i], sites=[number]))

# 2. The bridge: the four revenue pieces as they are, the cost lines added into one.
cost_lines = [c.replace("_", " ").capitalize() for c in f.COSTS]
short = {"Members: how many": "number of\nmembers", "Retail: how many cars": "number of\nretail cars",
         "Members: price": "members'\nprice", "Retail: price per car": "retail\nprice"}
pieces = [(short.get(name, name.replace(": ", "\n")), value) for name, value in var["effects"].items() if name not in cost_lines]
pieces.append((f"{len(cost_lines)} cost\nlines", sum(var["effects"][name] for name in cost_lines)))
pieces.sort(key=lambda piece: piece[1])
miss = var["actual_profit"] - var["budget_profit"]

# 3. Retention, and 4. the three locations.
curve = members["retention"]
places = s24["candidates"]
pick = max(places, key=lambda place: place["cases"]["Expected"]["npv"])
letter = pick["candidate"].split(":")[0]
safe = [place for place in places if place["cases"]["Low"]["npv"] > 0]
only_safe = len(safe) == 1 and safe[0] is pick
how_many = {2: "two", 3: "three", 4: "four"}.get(len(places), str(len(places)))
required = s24["assumptions"]["discount_rate"]

for t in look.modes():
    fig = plt.figure(figsize=(13, 12.4))
    first = look.header(fig, "10  Car wash finance", f"${pick['cases']['Expected']['npv'] / 1e6:.1f}m",
                        [f"of value created by building Site 28 at location {letter},",
                         f"the only one of {how_many} that pays if volume is low" if only_safe else f"the best of the {how_many} locations compared"],
                        [f"{len(card)} sites, {m.month.nunique()} months of books", f"${y['revenue'] / 1e6:.1f}m revenue in {YEAR}",
                         f"{members['members']:,} members", f"{len(places)} locations tested for Site 28",
                         "made-up data, problems planted"], t)
    top = fig.add_gridspec(1, 2, width_ratios=[7, 5], left=0.06, right=0.975, top=first, bottom=0.47, wspace=0.2)
    low = fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.06, right=0.975, top=0.322, bottom=0.08, wspace=0.2)

    # Site scorecard: every site's margin, best first, with what is wrong written beside the bar.
    ax = fig.add_subplot(top[0])
    margin = card.margin.to_numpy() * 100
    ax.bar(range(len(card)), margin, width=0.6, color=[t.pale if n else t.accent if fl else t.ink for n, fl in zip(new_site, has_flag)])
    block, gap = 7.4, 1.6  # the height of a two-line note and the space between two of them, in points of margin
    height = 0
    for note in reversed(notes):  # from the right, each note a step higher than the one after it
        tallest = max(margin[i] for i in note["bars"])
        height = max(tallest + 2 + block, height + block + gap)
        x = sum(note["bars"]) / len(note["bars"])
        ax.plot([x, x], [max(tallest, 0) + 0.9, height], color=t.quiet, lw=0.8)
        sites = " and ".join(f"{s:02d}" for s in note["sites"])
        hang(ax, x, height, f"Site{'s' if len(note['sites']) > 1 else ''} {sites}", note["flag"].lower(), t)
    ax.set_xticks(range(len(card)), [f"{s:02d}" for s in card.site_id])
    ax.set_xlim(-0.8, len(card) + 5.6)  # room on the right for the notes
    ax.set_ylim(min(0, margin.min() * 1.2), max(margin.max() * 1.1, height + 2))
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_xlabel("Site number, best margin first")
    ax.set_ylabel(f"Site profit as a share of revenue, {YEAR}")
    ax.tick_params(axis="x", labelsize=8.5)
    look.figures(ax)
    look.title(ax, "Fig 1  Site scorecard", f"The scorecard flags {has_flag.sum()} of the {len(card)} sites, and sets\n"
               f"{new_site.sum()} new ones aside as still filling up", t,
               key=[(t.accent, "flagged"), (t.pale, "new, still filling up"), (t.ink, "no flag")])

    # Profit bridge: from the budget (zero) down to where the year ended.
    ax = fig.add_subplot(top[1])
    level, deepest = 0, 0
    for i, (name, value) in enumerate(pieces):
        ax.bar(i, value / 1e3, bottom=level / 1e3, width=0.6, color=t.ink if value < 0 else t.pale)
        ax.plot([i - 0.7, i - 0.3], [level / 1e3, level / 1e3], color=t.quiet, lw=0.8)
        end = level + value
        ax.annotate(thousands(value), (i, end / 1e3), textcoords="offset points", xytext=(0, -5 if value < 0 else 4), ha="center",
                    va="top" if value < 0 else "bottom", fontsize=10, fontfamily=look.FIGURES, color=t.ink, bbox=dict(fc=t.surface, ec="none", pad=1.5))
        level = end
        deepest = min(deepest, level)
    last = len(pieces)
    ax.plot([last - 0.7, last - 0.3], [level / 1e3, level / 1e3], color=t.quiet, lw=0.8)
    ax.bar(last, miss / 1e3, width=0.6, color=t.accent)
    ax.annotate(money(miss, 2), (last, miss / 1e3), textcoords="offset points", xytext=(0, -5), ha="center", va="top", fontsize=10,
                fontfamily=look.FIGURES, color=t.ink, bbox=dict(fc=t.surface, ec="none", pad=1.5))
    ax.axhline(0, color=t.quiet, lw=0.8)
    ax.text(0.008, 0.035, f"budget ${var['budget_profit'] / 1e6:.2f}m\nactual ${var['actual_profit'] / 1e6:.2f}m", transform=ax.transAxes,
            fontsize=9.5, fontfamily=look.FIGURES, color=t.quiet, va="bottom", linespacing=1.5, bbox=dict(fc=t.surface, ec="none", pad=3.5))
    ax.set_xticks(range(last + 1), [name for name, _ in pieces] + ["the\nmiss"])
    ax.set_xlim(-0.7, last + 0.6)
    ax.set_ylim(deepest / 1e3 * 1.16, -deepest / 1e3 * 0.04)
    ax.yaxis.set_major_formatter(lambda v, _: "$0" if abs(v) < 1e-9 else f"{'-' if v < 0 else ''}${abs(v):,.0f}k")
    ax.set_ylabel(f"Site profit against budget, {YEAR}")
    look.figures(ax)
    for label in ax.get_xticklabels():
        label.set_fontfamily(look.WORDS)
    look.title(ax, "Fig 2  From budget to actual", f"Profit missed the budget by ${-miss / 1e6:.2f}m. Fewer\n"
               f"members than planned cost ${-var['effects']['Members: how many'] / 1e3:,.0f}k of it", t,
               key=[(t.ink, "cut profit"), (t.pale, "added to it"), (t.accent, "the miss")])

    # Retention: of the people who join in a month, the share still paying each month after.
    ax = fig.add_subplot(low[0])
    ax.plot(list(curve), [100 * v for v in curve.values()], color=t.ink, lw=1.8)
    final = max(curve)
    for k in (1, 6, final):
        ax.plot(k, 100 * curve[k], "o", color=t.ink, ms=5.5, markeredgecolor=t.surface, markeredgewidth=1)
        ax.annotate(f"{curve[k]:.0%}", (k, 100 * curve[k]), textcoords="offset points", xytext=(0, 8) if k == final else (7, 5),
                    ha="center" if k == final else "left", fontsize=10, fontfamily=look.FIGURES, color=t.ink)
    ax.plot(12, 100 * curve[12], "o", color=t.accent, ms=9, markeredgecolor=t.surface, markeredgewidth=1.5, zorder=4)
    ax.plot([12, 12], [100 * curve[12] + 4, 100 * curve[12] + 19], color=t.quiet, lw=0.8)
    hang(ax, 12, 100 * curve[12] + 19, "one year in", f"{curve[12]:.0%} still paying", t, fontfamily=look.FIGURES)
    ax.set_xticks(range(0, final + 1, 6))
    ax.set_xlim(-0.8, final + 1.6)
    ax.set_ylim(0, 105)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_xlabel("Months since joining")
    ax.set_ylabel("New members still paying")
    look.figures(ax)
    look.title(ax, "Fig 3  How long new members stay", f"{curve[12]:.0%} of new members are still paying\n"
               f"a year later, and {curve[final]:.0%} after {final / 12:g} years", t)

    # Site 28: what each location is worth, from the low case to the high case.
    ax = fig.add_subplot(low[1])
    widest = max(place["cases"]["High"]["npv"] for place in places) / 1e6
    lowest = min(place["cases"]["Low"]["npv"] for place in places) / 1e6
    for i, place in enumerate(places):
        row = len(places) - 1 - i
        lo, mid, hi = (place["cases"][case]["npv"] / 1e6 for case in ("Low", "Expected", "High"))
        ax.plot([lo, hi], [row, row], color=t.pale, lw=5)
        ax.scatter(mid, row, s=120, color=t.accent if place is pick else t.ink, edgecolor=t.surface, linewidth=1.5, zorder=3)
        ax.text(lowest - 0.3, row + 0.2, place["candidate"], va="bottom", fontsize=10, color=t.ink)
        ax.text(lo, row - 0.24, f"low {money(lo * 1e6)}", va="center", fontsize=9, fontfamily=look.FIGURES, color=t.quiet)
        ax.text(hi + 0.07, row, money(mid * 1e6), va="center", fontsize=10.5, fontfamily=look.FIGURES, color=t.ink)
        ax.text(hi + 0.07, row - 0.24, f"{place['cases']['Expected']['irr']:.0%} a year", va="center", fontsize=9, fontfamily=look.FIGURES, color=t.quiet)
    ax.axvline(0, color=t.quiet, lw=0.8)
    ax.text(0.04, len(places) - 0.42, f"right of this line it earns more than the {required:.0%} a year required", va="center", fontsize=9.5, color=t.quiet)
    ax.set_yticks([])
    ax.set_ylim(-0.55, len(places) - 0.25)
    ax.set_xlim(lowest - 0.3, widest + 0.75)
    ax.grid(False)  # the labels sit where grid lines would run, and every value is written out
    ax.xaxis.set_major_formatter(lambda v, _: "$0" if abs(v) < 1e-9 else f"{'-' if v < 0 else ''}${abs(v):.1f}m")
    ax.set_xlabel(f"Value created over {s24['assumptions']['years']} years (NPV)")
    look.figures(ax)
    look.title(ax, f"Fig 4  Site 28, {how_many} locations", f"Location {letter} creates ${pick['cases']['Expected']['npv'] / 1e6:.1f}m and is the only one\n"
               "that still pays if volume comes in low" if only_safe else f"Location {letter} creates the most value,\n"
               f"${pick['cases']['Expected']['npv'] / 1e6:.1f}m over {s24['assumptions']['years']} years", t,
               key=[(t.accent, f"location {letter}, expected"), (t.ink, "the others, expected"), (t.pale, "low case to high case")])

    look.footer(fig, "Source: results.json, written by this script. Data invented by make_data.py, which also plants the problems the scorecard finds.", t)
    look.save(fig, here / "result", t)

# The copy the website serves at .../finance/
site = here.parent / "docs" / "finance"
site.mkdir(parents=True, exist_ok=True)
shutil.copy(here / "dashboard.html", site / "index.html")
for name in ("data.js", "site28.js"):
    shutil.copy(here / name, site / name)
print("\nSaved results.json, data.js and result.png, and copied the dashboard to docs/finance")
