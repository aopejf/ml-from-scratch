"""
Run the whole valuation, print the findings, and save everything the other files use.

    python analysis.py

Writes:
    results.json   every number, for the Excel model, the web page and the tests
    data.js        the same numbers in a form the web page can load
    result.png     the four charts in the README, and result_dark.png, the same charts for a dark page
    and copies the web page to docs/valuation/ so GitHub Pages serves it
"""

import json
import shutil
import sys
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Rectangle

import valuation as v

here = Path(__file__).parent
sys.path.insert(0, str(here.parent / "_look"))
import look
r = v.run()
h, a, base, capital, market, start = r["history"], r["assumptions"], r["base"], r["capital"], r["market"], r["start"]
name = market["name"]

results = dict(
    note="Real published figures from SEC filings. A worked valuation method, not advice to buy or sell.",
    company=dict(name=name, ticker=market["ticker"], price=market["price"], price_date=market["price_date"],
                 shares_outstanding=market["shares_outstanding"], risk_free_date=market["risk_free_date"], sources=market["sources"]),
    history=json.loads(h.fillna(0).to_json(orient="records")),
    capital=capital, start=start, assumptions=a, base=base,
    sensitivity=r["sensitivity"], scenarios=r["scenarios"], implied=r["implied"], ratios=r["ratios"],
)
(here / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
(here / "data.js").write_text("window.DATA = " + json.dumps(results) + ";\n", encoding="utf-8")

# ---------------------------------------------------------------------------
# Print the findings
# ---------------------------------------------------------------------------
bn = lambda x: f"${x / 1e9:,.1f}bn"
last = h.iloc[-1]
print(f"{name} ({market['ticker']}), financial year {int(last.fiscal_year)}: sales {bn(last.revenue)}, operating profit {bn(last.operating_income)} "
      f"({last.margin:.1%} of sales), free cash flow {bn(last.free_cash_flow)}.")
print(f"\n1. THE RETURN INVESTORS REQUIRE\n   Government bonds pay {capital['risk_free_rate']:.2%}. The share moves {capital['beta']:.2f}% when the market moves 1% (beta).\n"
      f"   Shareholders need {capital['cost_of_equity']:.1%}, lenders {capital['cost_of_debt']:.1%}. Blended (WACC): {capital['wacc']:.1%}.")
print(f"\n2. THE FORECAST\n   Sales growth starts at {a['growth_start']:.1%} and fades to {a['terminal_growth']:.1%}. Operating margin {a['margin']:.1%}.")
print("   Year   Sales     Free cash   Worth today")
for row in base["rows"]:
    print(f"   {row['year']}  {bn(row['revenue']):>9}  {bn(row['free_cash_flow']):>9}  {bn(row['present_value']):>9}")
print(f"\n3. THE ANSWER\n   Ten years of cash: {bn(base['forecast_present'])}. Everything after: {bn(base['terminal_present'])} ({base['terminal_share']:.0%} of the total).\n"
      f"   Whole business {bn(base['enterprise_value'])}, less debt {bn(start['debt'])}, plus cash {bn(start['cash'])}: {bn(base['equity_value'])} for shareholders.\n"
      f"   Value per share ${base['value_per_share']:,.0f}. The share price is ${base['price']:,.2f} ({base['gap']:+.0%}).")
print("\n4. HOW SURE?\n   Value per share by discount rate (down) and for-ever growth (across):")
s = r["sensitivity"]
print("          " + "".join(f"{g:>8.1%}" for g in s["terminal_growths"]))
for w, line in zip(s["waccs"], s["value_per_share"]):
    print(f"   {w:>6.1%} " + "".join(f"{x:>8,.0f}" for x in line))
for case, c in r["scenarios"].items():
    print(f"   {case:<11} growth {c['growth_start']:.1%}, margin {c['margin']:.1%}: ${c['value_per_share']:,.0f} a share")
i = r["implied"]
fmt = lambda x: "no value in range" if x is None else f"{x:.1%}"
print(f"\n5. WHAT THE SHARE PRICE ASSUMES\n   To be worth ${base['price']:,.0f}, holding everything else at the base case, you need ONE of:\n"
      f"   sales growth starting at {fmt(i['growth_start'])} (base {a['growth_start']:.1%}), or an operating margin of {fmt(i['margin'])} (base {a['margin']:.1%}),\n"
      f"   or to accept a return of only {fmt(i['wacc'])} a year (base {a['wacc']:.1%}).\n"
      f"   Today the market pays {r['ratios']['price_to_earnings']:.0f} times last year's profit.")

# ---------------------------------------------------------------------------
# Charts for the README: result.png for a light page, result_dark.png for a dark one
# ---------------------------------------------------------------------------
# The look (colours, type, the light and dark versions) lives in ../_look/look.py and is shared by every project.
rows = base["rows"]
years = [int(y) for y in h.fiscal_year] + [row["year"] for row in rows]
sales = list(h.revenue / 1e9) + [row["revenue"] / 1e9 for row in rows]
fcf = h.dropna(subset=["free_cash_flow"])
ahead = [row["year"] for row in rows]
cash = [row["free_cash_flow"] / 1e9 for row in rows]
today = [row["present_value"] / 1e9 for row in rows]
grid = s["value_per_share"]
cells = [value for line in grid for value in line]
priced = date.fromisoformat(market["price_date"])
in_billions = lambda value, _: f"${value:,.0f}bn" if value else "$0"
plain = lambda words: words.replace("$", r"\$")  # two dollar signs on one line would otherwise be read as mathematics

for t in look.modes():
    fig = plt.figure(figsize=(13, 12.4))
    first = look.header(fig, "11  Company valuation", f"${base['value_per_share']:,.0f}",
                        [f"a share is what {name}'s forecast cash is worth,", f"against a share price of ${base['price']:,.0f}"],
                        [f"{name} ({market['ticker']})", f"{len(h)} years of real filed accounts",
                         f"financial years {years[0]} to {years[len(h) - 1]}", f"share price of {priced.day} {priced:%b %Y}",
                         "a worked method, not advice"], t)
    top = fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.06, right=0.975, top=first, bottom=0.47, wspace=0.2)
    low = fig.add_gridspec(1, 2, width_ratios=[7, 5], left=0.06, right=0.975, top=0.322, bottom=0.08, wspace=0.2)

    # Sales: the years the company has reported, then the forecast.
    ax = fig.add_subplot(top[0])
    ax.bar(years[:len(h)], sales[:len(h)], color=t.ink, width=0.62)
    ax.bar(years[len(h):], sales[len(h):], color=t.pale, width=0.62)
    for at in (len(h) - 1, len(years) - 1):  # the last year reported and the last year forecast, each above its own bar
        ax.annotate(f"${sales[at]:,.0f}bn", (years[at] + 0.31, sales[at]), textcoords="offset points", xytext=(0, 4), va="bottom", ha="right",
                    fontsize=10, fontfamily=look.FIGURES, color=t.ink)
    ax.set_xticks(years[1::3])
    ax.set_xlim(years[0] - 0.8, years[-1] + 0.8)
    ax.set_ylim(0, max(sales) * 1.1)
    ax.yaxis.set_major_formatter(in_billions)
    ax.set_ylabel("Sales in each financial year")
    look.figures(ax)
    look.title(ax, "Fig 1  Sales, reported and forecast",
               plain(f"Sales rose from ${sales[0]:,.0f}bn to ${sales[len(h) - 1]:,.0f}bn in {years[len(h) - 1] - years[0]} years.\n"
                     f"The forecast slows growth from {rows[0]['growth']:.1%} to {rows[-1]['growth']:.1%}"), t,
               key=[(t.ink, "reported"), (t.pale, "forecast")])

    # Free cash flow: reported, then forecast, and how much of each forecast year survives discounting.
    ax = fig.add_subplot(top[1])
    ax.bar(fcf.fiscal_year, fcf.free_cash_flow / 1e9, color=t.ink, width=0.62)
    ax.bar(ahead, cash, color=t.pale, width=0.62)
    ax.bar(ahead, today, color=t.accent, width=0.62)
    beside = ahead[-1] + 0.75
    for level, words in [(cash[-1], f"forecast for {ahead[-1]}"), (today[-1], "in today's money")]:  # the last year, labelled beside its bar
        ax.annotate(f"${level:.1f}bn", (beside, level), textcoords="offset points", xytext=(0, 0), va="center", fontsize=10.5,
                    fontfamily=look.FIGURES, color=t.ink, bbox=dict(fc=t.surface, ec="none", pad=3))  # a grid line may run behind it
        ax.annotate(words, (beside, level), textcoords="offset points", xytext=(0, -9), va="top", fontsize=9.5, color=t.quiet)
    ax.set_xticks(years[1::3])
    ax.set_xlim(years[1] - 0.8, ahead[-1] + 5.2)
    ax.yaxis.set_major_formatter(in_billions)
    ax.set_ylabel("Free cash flow in each financial year")
    look.figures(ax)
    look.title(ax, "Fig 2  Free cash flow, and what waiting costs",
               plain(f"Cash forecast for {ahead[-1]} is ${cash[-1]:.1f}bn. Discounted\nat {a['wacc']:.1%} a year, it is worth ${today[-1]:.1f}bn today"), t,
               key=[(t.ink, "reported"), (t.pale, "forecast"), (t.accent, "what the forecast is worth in today's money")])

    # Adding it up: the pieces, what they come to for shareholders, and what the market pays.
    ax = fig.add_subplot(low[0])
    parts = [("Ten years\nof cash", base["forecast_present"]), ("Everything\nafter", base["terminal_present"]), ("Less\ndebt", -start["debt"]),
             ("Plus\ncash", start["cash"]), ("Worth to\nshareholders", base["equity_value"]), ("What the\nmarket pays", r["ratios"]["market_value"])]
    level = 0
    for k, (label, value) in enumerate(parts):
        if k >= 4:
            ax.bar(k, value / 1e9, color=t.ink if k == 4 else t.accent, width=0.5)
            peak, words = value, bn(value)
        else:
            ax.bar(k, value / 1e9, bottom=level / 1e9, color=t.mid, width=0.5)
            level += value
            peak, words = max(level, level - value), bn(value) if k == 0 else ("+" if value > 0 else "-") + bn(abs(value))
            ax.plot([k + 0.25, k + 0.75], [level / 1e9, level / 1e9], color=t.quiet, lw=0.8)  # carries the running total to the next bar
        ax.annotate(words, (k, peak / 1e9), textcoords="offset points", xytext=(0, 5), ha="center", va="bottom", fontsize=10,
                    fontfamily=look.FIGURES, color=t.ink)
    ax.set_xticks(range(len(parts)), [label for label, _ in parts])
    ax.set_xlim(-0.6, len(parts) - 0.4)
    ax.set_ylim(0, r["ratios"]["market_value"] / 1e9 * 1.1)
    ax.yaxis.set_major_formatter(in_billions)
    ax.set_ylabel("Value in today's money")
    look.figures(ax)
    for label in ax.get_xticklabels():
        label.set_fontfamily(look.WORDS)
    look.title(ax, "Fig 3  Adding it up",
               plain(f"The model finds {bn(base['equity_value'])} for shareholders.\nThe market pays {r['ratios']['market_value'] / base['equity_value']:.1f} times as much"), t,
               key=[(t.mid, "the pieces"), (t.ink, "the model's answer"), (t.accent, "the market's")])

    # The same sum under other assumptions, as a grid of figures. The further a cell's grey is from the page, the higher its value.
    ax = fig.add_subplot(low[1])
    ramp = LinearSegmentedColormap.from_list("ramp", [t.surface, t.pale])
    for y, line in enumerate(grid):
        for x, value in enumerate(line):
            shade = 0.15 + 0.85 * (value - min(cells)) / (max(cells) - min(cells))
            ax.add_patch(Rectangle((x - 0.5, y - 0.5), 1, 1, facecolor=ramp(shade), edgecolor=t.surface, linewidth=2))
            ax.text(x, y, f"${value:,.0f}", ha="center", va="center", fontsize=10.5, fontfamily=look.FIGURES, color=t.ink)
    x = min(range(len(s["terminal_growths"])), key=lambda k: abs(s["terminal_growths"][k] - a["terminal_growth"]))
    y = min(range(len(s["waccs"])), key=lambda k: abs(s["waccs"][k] - a["wacc"]))
    ax.add_patch(Rectangle((x - 0.5, y - 0.5), 1, 1, facecolor="none", edgecolor=t.accent, linewidth=2, zorder=3))
    ax.set_xlim(-0.5, len(grid[0]) - 0.5)
    ax.set_ylim(len(grid) - 0.5, -0.5)
    ax.set_xticks(range(len(s["terminal_growths"])), [f"{g:.1%}" for g in s["terminal_growths"]])
    ax.set_yticks(range(len(s["waccs"])), [f"{w:.1%}" for w in s["waccs"]])
    ax.tick_params(length=0, pad=6)
    ax.grid(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_xlabel("Growth for ever after year ten")
    ax.set_ylabel("Return investors require (WACC)")
    look.figures(ax)
    look.title(ax, "Fig 4  Value per share under other assumptions",
               plain(f"Every case lands between ${min(cells):,.0f} and ${max(cells):,.0f}\na share. The share price is ${base['price']:,.0f}"), t,
               key=[(t.accent, "the base case"), (t.pale, "the highest values")])

    look.footer(fig, f"Source: results.json, written by analysis.py from {', '.join(market['sources'])}. The assumptions are the author's. Not advice.", t)
    look.save(fig, here / "result", t)

# The copy the website serves at .../valuation/
site = here.parent / "docs" / "valuation"
site.mkdir(parents=True, exist_ok=True)
if (here / "page.html").exists():
    shutil.copy(here / "page.html", site / "index.html")
    for file in ("data.js", "dcf.js"):
        shutil.copy(here / file, site / file)
print("\nSaved results.json, data.js and result.png, and copied the web page to docs/valuation")
