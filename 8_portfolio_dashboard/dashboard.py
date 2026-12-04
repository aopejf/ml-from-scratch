"""
A one-page dashboard for a handful of stocks.

    python dashboard.py                      the default six
    python dashboard.py NVDA KO WMT TSLA     your own choice

It downloads real daily prices from Yahoo Finance and answers, on one page:
  - How much did each one grow?                (returns)
  - How bumpy was the ride?                    (volatility)
  - How bad did it get at its worst?           (drawdown)
  - Do they move together?                     (correlation)
  - Was the bumpiness worth it?                (risk versus return)

It also builds an "equal mix": the same amount of money in each stock,
topped back up to equal every day, to show what spreading money out does.

This describes the past. It is not a forecast and not investment advice.

It saves dashboard.png and prints the summary table.
"""

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from metrics import MIX, compute, load_prices

here = Path(__file__).parent
TICKERS = [t.upper() for t in sys.argv[1:]] or ["AAPL", "MSFT", "JPM", "XOM", "JNJ", "SPY"]
START, END = "2021-11-22", "2026-11-21"  # fixed dates, so the numbers can be reproduced

# ---------------------------------------------------------------------------
# 1. Prices and numbers. The calculations are in metrics.py.
# ---------------------------------------------------------------------------
prices = load_prices(TICKERS, START, END)
print(f"Prices: {len(prices):,} trading days, {prices.index[0].date()} to {prices.index[-1].date()}, for {', '.join(TICKERS)}\n")
numbers = compute(prices)
daily, growth, yearly_return, volatility = numbers["daily"], numbers["growth"], numbers["yearly_return"], numbers["volatility"]
drawdown, correlation, rolling_volatility, summary = numbers["drawdown"], numbers["correlation"], numbers["rolling_volatility"], numbers["summary"]

as_text = summary.copy()
as_text["$1 became"] = summary["$1 became"].map("${:.2f}".format)
as_text["Return / volatility"] = summary["Return / volatility"].map("{:.2f}".format)
for column in ["Return per year", "Volatility", "Worst drop", "Worst day", "Best day"]:
    as_text[column] = summary[column].map("{:+.1%}".format if column != "Volatility" else "{:.1%}".format)
print(as_text.to_string())

average_volatility = volatility[TICKERS].mean()
print(f"\nSpreading out: the stocks' average volatility is {average_volatility:.1%}; the equal mix's is {volatility[MIX]:.1%}.")
print(f"Average correlation between pairs: {correlation.values[np.triu_indices(len(TICKERS), 1)].mean():.2f}")

# ---------------------------------------------------------------------------
# 3. The dashboard, drawn twice: dashboard.png for a light page, dashboard_dark.png for a dark one.
#    The look (colours, type) lives in ../_look/look.py and is shared by every project.
# ---------------------------------------------------------------------------
sys.path.insert(0, str(here.parent / "_look"))
import look
from matplotlib.colors import LinearSegmentedColormap, to_rgb
from matplotlib.ticker import MultipleLocator

n = len(TICKERS)
calmer_than = int((volatility[TICKERS] > volatility[MIX]).sum())  # stocks bumpier than the mix
grew_less = int((growth[TICKERS].iloc[-1] < growth[MIX].iloc[-1]).sum())  # stocks that ended below the mix
smaller_drop_than = int((drawdown[TICKERS].min() < drawdown[MIX].min()).sum())  # stocks whose worst drop was deeper
calmest_days = (rolling_volatility[MIX] < rolling_volatility[TICKERS].min(axis=1))[rolling_volatility[MIX].notna()].mean()
pairs = correlation.values[np.triu_indices(n, 1)]
deepest = drawdown[TICKERS].min().idxmin()  # the stock with the worst drop, and the day it hit bottom
deepest_day = drawdown[deepest].idxmin()
first_day, last_day = prices.index[0], prices.index[-1]
span = last_day - first_day
years = pd.date_range(first_day, last_day, freq="YS")  # a tick at the start of each year
how_many = lambda count: "every stock in it" if count == n else f"{count} of its {n} stocks"


def spread(values, gap):
    """Move label heights apart until no two are closer than gap. The order is kept."""
    order = np.argsort(values)
    y = np.array(values, dtype=float)[order]
    for _ in range(300):
        for i in range(1, len(y)):
            short = gap - (y[i] - y[i - 1])
            if short > 0:
                y[i - 1] -= short / 2
                y[i] += short / 2
    out = np.empty_like(y)
    out[order] = y
    return out


for t in look.modes():
    HIGH = 17.3  # three rows: project 14's two rows plus one more of the same size
    fig = plt.figure(figsize=(13, HIGH))
    top_of_first = look.header(fig, "08  Stock portfolio dashboard", f"{volatility[MIX]:.1%}",
                               [f"yearly volatility of an equal mix of {n} stocks", f"that average {average_volatility:.1%} when held one at a time"],
                               [f"{len(prices):,} trading days", f"{first_day:%d %b %Y} to {last_day:%d %b %Y}", " ".join(TICKERS) if n <= 6 else f"{n} stocks",
                                "real prices, Yahoo Finance", "the past, not a forecast"], t)
    rows = [fig.add_gridspec(1, 2, width_ratios=[7, 5], left=0.065, right=0.975, top=top_of_first, bottom=10.73 / HIGH, wspace=0.2),
            fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.065, right=0.975, top=8.92 / HIGH, bottom=5.83 / HIGH, wspace=0.2),
            fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.065, right=0.975, top=3.99 / HIGH, bottom=0.99 / HIGH, wspace=0.2)]
    lines_key = [(t.accent, "equal mix"), (t.mid, "each stock on its own")]

    def over_time(ax, table):
        """Every stock as a thin grey line, the mix on top in orange."""
        for name in TICKERS:
            ax.plot(table[name], color=t.mid, lw=0.6)
        ax.plot(table[MIX], color=t.accent, lw=1.5)
        ax.set_xlim(first_day, last_day)
        ax.set_xticks(years, [f"{year:%Y}" for year in years])

    # Growth of $1, each line named at its right-hand end.
    ax = fig.add_subplot(rows[0][0])
    over_time(ax, growth)
    ax.set_yscale("log")
    low, high = growth.min().min() * 0.92, growth.max().max() * 1.08
    ax.set_ylim(low, high)
    ax.set_yticks([v for v in [0.5, 1, 2, 4] if low <= v <= high], [f"${v:.2f}" if v < 1 else f"${v:.0f}" for v in [0.5, 1, 2, 4] if low <= v <= high])
    ax.minorticks_off()
    ax.set_xlim(first_day, last_day + span * 0.245)  # room for the names
    ends = growth.iloc[-1]
    heights = 10 ** spread(np.log10(ends.values), np.log10(high / low) / 17)
    for name, end, height in zip(ends.index, ends.values, heights):
        ax.plot([last_day + span * 0.006, last_day + span * 0.028], [end, height], color=t.quiet, lw=0.6)
        ax.text(last_day + span * 0.034, height, name, va="center", fontsize=9.5, color=t.ink if name == MIX else t.quiet,
                bbox=dict(fc=t.surface, ec="none", pad=1.5))
        ax.text(last_day + span * 0.242, height, f"${end:.2f}", va="center", ha="right", fontsize=9.5, fontfamily=look.FIGURES, color=t.ink if name == MIX else t.quiet,
                bbox=dict(fc=t.surface, ec="none", pad=1.5))
    ax.set_ylabel("What $1 became, dividends included")
    look.figures(ax)
    look.title(ax, "Fig 1  Growth of $1", f"\\$1 in the equal mix became \\${ends[MIX]:.2f},\nmore than in {grew_less} of the {n} stocks on their own", t, key=lines_key)

    # Risk against return: one dot each.
    ax = fig.add_subplot(rows[0][1])
    ax.axvline(average_volatility, color=t.quiet, lw=0.8, ls=(0, (2, 3)), zorder=1)
    ax.scatter(volatility[TICKERS], yearly_return[TICKERS], s=46, color=t.ink, edgecolor=t.surface, linewidth=1.2, zorder=3)
    ax.scatter(volatility[MIX], yearly_return[MIX], s=120, color=t.accent, edgecolor=t.surface, linewidth=1.5, zorder=4)
    for name in summary.index:
        ax.annotate(name, (volatility[name], yearly_return[name]), xytext=(9, 0), textcoords="offset points", va="center", fontsize=10, color=t.ink)
    ax.axhline(0, color=t.quiet, lw=0.8)
    ax.margins(0.2, 0.22)
    ax.set_xlim(None, ax.get_xlim()[1] + 0.012)  # room for the names right of the dots
    ax.annotate(f"the stocks' average,\n{average_volatility:.1%}", (average_volatility, 1), xycoords=("data", "axes fraction"), xytext=(-6, -4), textcoords="offset points",
                ha="right", va="top", fontsize=9.5, color=t.quiet, linespacing=1.35)
    ax.xaxis.set_major_locator(MultipleLocator(0.05))
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_xlabel("Volatility a year (bumpier to the right)")
    ax.set_ylabel("Return a year")
    look.figures(ax)
    look.title(ax, "Fig 2  Risk against return", f"The mix was calmer than {how_many(calmer_than)},\nand still returned {yearly_return[MIX]:.1%} a year", t,
               key=[(t.accent, "equal mix"), (t.ink, "single stocks")])

    # Drawdown: how far below its own previous peak.
    ax = fig.add_subplot(rows[1][0])
    over_time(ax, drawdown)
    bottom = drawdown[deepest].min()
    ax.set_ylim(bottom * 1.3, 0)
    ax.scatter([deepest_day], [bottom], s=22, color=t.ink, zorder=4)
    ax.annotate(f"{deepest} {bottom:.1%}", (deepest_day, bottom), xytext=(0, -9), textcoords="offset points", ha="center", va="top", fontsize=9.5,
                fontfamily=look.FIGURES, color=t.ink)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_ylabel("Below its own previous peak")
    look.figures(ax)
    look.title(ax, "Fig 3  Drawdown", f"The mix's worst drop was {-drawdown[MIX].min():.1%},\nsmaller than that of {how_many(smaller_drop_than)}", t, key=lines_key)

    # Volatility over the previous three months.
    ax = fig.add_subplot(rows[1][1])
    over_time(ax, rolling_volatility)
    ax.set_ylim(0, None)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_ylabel("Volatility over the previous 3 months, as a yearly rate")
    look.figures(ax)
    look.title(ax, "Fig 4  When it was bumpy", f"On {calmest_days:.0%} of days the mix had been calmer\nover the last three months than every stock in it", t, key=lines_key)

    # Correlation: each pair once, a stronger tone the more the two move together.
    ax = fig.add_subplot(rows[2][0])
    below = correlation.where(np.tril(np.ones((n, n), dtype=bool), -1)).iloc[1:, :-1]  # each pair once, no stock against itself
    if pairs.min() < 0:  # some pairs move opposite ways: blue for opposite, orange for together
        ramp, lowest = LinearSegmentedColormap.from_list("ramp", [t.series[1], t.surface, t.accent]), -1
    else:
        ramp, lowest = LinearSegmentedColormap.from_list("ramp", [t.surface, t.ink]), 0
    ramp.set_bad(t.surface)
    ax.imshow(np.ma.masked_invalid(below.values), cmap=ramp, vmin=lowest, vmax=1, aspect="auto")
    brightness = lambda colour: np.dot(to_rgb(colour), [0.299, 0.587, 0.114])
    for i in range(n - 1):
        for j in range(i + 1):
            value = below.iloc[i, j]
            square = brightness(ramp((value - lowest) / (1 - lowest)))  # the figure goes in whichever of the two text colours stands out more
            ax.text(j, i, f"{value:.2f}", ha="center", va="center", fontsize=10, fontfamily=look.FIGURES,
                    color=max([t.ink, t.on_ink], key=lambda colour: abs(brightness(colour) - square)))
    ax.set_xticks(range(n - 1), below.columns)
    ax.set_yticks(range(n - 1), below.index)
    ax.set_xticks(np.arange(n) - 0.5, minor=True)
    ax.set_yticks(np.arange(n) - 0.5, minor=True)
    ax.grid(False)
    ax.grid(which="minor", color=t.surface, lw=2)  # a thin gap between the squares
    ax.tick_params(which="both", length=0)
    ax.spines["bottom"].set_visible(False)
    for label in ax.get_xticklabels() + ax.get_yticklabels():
        label.set_fontfamily(look.WORDS)
        label.set_fontsize(10)
    look.title(ax, "Fig 5  Do they move together?", f"Only loosely: the average pair of stocks\nhas a correlation of {pairs.mean():.2f}", t,
               key=[(ramp(1.0), "1 = always together"), (ramp(0.5 if lowest else 0.25), "nearer 0 = no link")])

    # The numbers, best return for its risk first.
    ax = fig.add_subplot(rows[2][1])
    ax.axis("off")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    step = 1 / (len(as_text) + 1.4)
    edges = np.linspace(0.2, 1, len(as_text.columns) + 1)[1:]  # each column of figures is set against its right edge
    for edge, column in zip(edges, as_text.columns):
        ax.text(edge, 1 - 0.55 * step, {"Return per year": "Return\na year", "Return / volatility": "Return /\nvolatility"}.get(column, column.replace(" ", "\n", 1) if " " in column else column),
                ha="right", va="center", fontsize=9, color=t.quiet, linespacing=1.2)
    ax.plot([0, 1], [1 - 1.25 * step] * 2, color=t.ink, lw=0.8)
    for i, (name, row) in enumerate(as_text.iterrows()):
        y = 1 - (i + 1.85) * step
        if name == MIX:
            ax.plot([0, 0], [y - 0.3 * step, y + 0.3 * step], color=t.accent, lw=4, solid_capstyle="butt")
        ax.text(0.018, y, name, va="center", fontsize=10.5, color=t.ink)
        for edge, value in zip(edges, row):
            ax.text(edge, y, value, ha="right", va="center", fontsize=10, fontfamily=look.FIGURES, color=t.ink)
        ax.plot([0, 1], [y - 0.5 * step] * 2, color=t.rule, lw=0.8)
    look.title(ax, "Fig 6  The numbers", f"{summary.index[0]} gave the most return for its bumps.\nSorted by return divided by volatility", t)

    look.footer(fig, "Source: daily prices from Yahoo Finance with dividends folded in, worked out in metrics.py. This describes the past. It is not a forecast or advice.", t)
    look.save(fig, here / "dashboard", t)
