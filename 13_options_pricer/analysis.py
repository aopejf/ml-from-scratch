"""
Options pricer: the full run.

    python analysis.py

1. The Greeks from the hand-built autograd engine, checked against the textbook formulas.
2. Three ways to price the same option (formula, tree, imagined futures) and whether they agree.
3. Real option prices: the volatility each one implies, and the "smile" that Black-Scholes cannot explain.
4. Futures imagined by the diffusion model: do they behave like real markets where a bell curve does not?
5. Options priced on those futures: how much of the smile do they explain?

Writes results.json, data.js, result.png and result_dark.png, and copies the web page to docs/options.
"""

import json
import math
import shutil
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import options
import scenarios

here = Path(__file__).parent
market = json.loads((here / "data" / "market.json").read_text())
chain = pd.read_csv(here / "data" / "chain.csv")

spot, rate = market["fund_price"], market["rate"]
years = market["days_to_expiry"] / 365
discount = math.exp(-rate * years)

# ---------------------------------------------------------------------------
# 0. What the market is assuming about dividends, from the prices themselves
# ---------------------------------------------------------------------------
# A call minus a put at the same strike is worth the share (less dividends) minus the strike in today's money.
# That rule (put-call parity) holds whatever you believe about volatility, so it reveals the dividend rate.
chain["mid"] = (chain.bid + chain.ask) / 2
quoted = chain[(chain.bid > 0) & (chain.ask > chain.bid)]
pairs = quoted[quoted.kind == "call"].merge(quoted[quoted.kind == "put"], on="strike", suffixes=("_call", "_put"))
near = pairs[(pairs.strike / spot - 1).abs() < 0.05]
dividend = float(np.median(-np.log((near.mid_call - near.mid_put + near.strike * discount) / spot) / years))
forward = spot * math.exp((rate - dividend) * years)

# ---------------------------------------------------------------------------
# 1. The Greeks: engine against textbook
# ---------------------------------------------------------------------------
at_the_money = float(pairs.strike.iloc[(pairs.strike - spot).abs().argmin()])
example = dict(price=spot, strike=at_the_money, years=years, rate=rate, volatility=0.16, dividend=dividend)
greek_table, worst_gap = {}, 0.0
for kind in ("call", "put"):
    engine, book = options.greeks(**example, kind=kind), options.textbook_greeks(**example, kind=kind)
    greek_table[kind] = dict(value=engine["value"], **{g: dict(engine=engine[g], textbook=book[g]) for g in book})
rng = np.random.default_rng(0)
for _ in range(500):  # 500 random options, to be sure the example is not a lucky one
    case = dict(price=100.0, strike=float(rng.uniform(60, 150)), years=float(rng.uniform(0.02, 3)), rate=float(rng.uniform(0, 0.08)),
                volatility=float(rng.uniform(0.05, 0.8)), dividend=float(rng.uniform(0, 0.05)))
    for kind in ("call", "put"):
        engine, book = options.greeks(**case, kind=kind), options.textbook_greeks(**case, kind=kind)
        worst_gap = max(worst_gap, max(abs(engine[g] - book[g]) for g in book))

# Forty of them are kept, with a small tree each, so tests/check_options.js can hold the web page's sums to the same answers.
spot_checks = []
for _ in range(40):
    case = dict(price=float(rng.uniform(50, 900)), years=float(rng.uniform(0.02, 2)), rate=float(rng.uniform(0, 0.08)),
                volatility=float(rng.uniform(0.08, 0.7)), dividend=float(rng.uniform(0, 0.04)), kind="call" if rng.uniform() < 0.5 else "put")
    case["strike"] = case["price"] * float(rng.uniform(0.7, 1.3))
    spot_checks.append(dict(case=case, engine=options.greeks(**case), tree=options.tree(**case, steps=200),
                            american=options.tree(**case, steps=200, american=True)))

# ---------------------------------------------------------------------------
# 2. Three methods, one option
# ---------------------------------------------------------------------------
formula = {kind: options.value(**example, kind=kind) for kind in ("call", "put")}
tree_steps = [10, 25, 50, 100, 250, 500, 1000, 2000]
tree_curve = [dict(steps=n, value=options.tree(**example, kind="put", steps=n)) for n in tree_steps]
endings = options.bell_curve_endings(200_000, years, example["volatility"])
paths_value, paths_error = options.from_paths(endings, spot, at_the_money, years, rate, dividend, "put")
parity_gap = formula["call"] - formula["put"] - (spot * math.exp(-dividend * years) - at_the_money * discount)
american = {kind: options.tree(**example, kind=kind, steps=1000, american=True) for kind in ("call", "put")}
methods = dict(example=dict(example, kind="put"), formula=formula["put"], tree=tree_curve[-1]["value"], paths=paths_value, paths_error=paths_error,
               paths_used=len(endings), tree_curve=tree_curve, parity_gap=parity_gap, call=formula["call"],
               american_put=american["put"], american_call=american["call"], early_use_worth=american["put"] - formula["put"])

# ---------------------------------------------------------------------------
# 3. Real prices: the volatility each one implies
# ---------------------------------------------------------------------------
solved, how = [], {"newton": 0, "adam": 0, "no answer": 0}
for q in quoted.itertuples():
    vol, method = options.implied_volatility(q.mid, spot, q.strike, years, rate, dividend, q.kind)
    how[method] += 1
    solved.append(dict(kind=q.kind, strike=q.strike, mid=q.mid, bid=q.bid, ask=q.ask, volatility=vol, method=method))
solved = pd.DataFrame(solved)
# The smile uses the option on the cheaper side of each strike (puts below, calls above): those are traded most and priced tightest.
side = np.where(solved.strike < forward, "put", "call")
smile = solved[(solved.kind == side) & solved.volatility.notna() & ((solved.ask - solved.bid) / solved.mid < 0.5)
               & (solved.strike / spot).between(0.75, 1.15)].sort_values("strike").reset_index(drop=True)
market_atm = float(np.interp(forward, smile.strike, smile.volatility))
down_10 = float(np.interp(0.9 * spot, smile.strike, smile.volatility))
up_5 = float(np.interp(1.05 * spot, smile.strike, smile.volatility))

# Today's quotes are well behaved. To test the fallback, make 1,000 awkward options with a known volatility
# (far from the strike, a few days to many years, very calm to very wild), price them, and ask for the volatility back.
hard, hard_how, hard_worst = np.random.default_rng(1), {"newton": 0, "adam": 0, "no answer": 0}, 0.0
for _ in range(1000):
    true_vol, strike, time = float(hard.uniform(0.05, 1.5)), float(100 * math.exp(hard.uniform(-0.7, 0.7))), float(math.exp(hard.uniform(math.log(0.01), math.log(5))))
    kind = "call" if hard.uniform() < 0.5 else "put"
    target = options.value(100.0, strike, time, 0.03, true_vol, 0.01, kind)
    found, method = options.implied_volatility(target, 100.0, strike, time, 0.03, 0.01, kind)
    hard_how[method] += 1
    if method != "no answer":  # "no answer" = the price is all built-in value, so no volatility can be read from it
        hard_worst = max(hard_worst, abs(options.value(100.0, strike, time, 0.03, found, 0.01, kind) - target))

# What Black-Scholes would charge with one volatility for every strike, against what the market charges.
crash_strike = float(smile.strike.iloc[(smile.strike - 0.9 * spot).abs().argmin()])
crash_row = smile[smile.strike == crash_strike].iloc[0]
crash_flat = options.value(spot, crash_strike, years, rate, market_atm, dividend, "put")

# ---------------------------------------------------------------------------
# 4. Imagined futures: real, diffusion, bell curve
# ---------------------------------------------------------------------------
real = scenarios.windows(scenarios.daily_moves())
made, discarded = scenarios.generated_moves(with_count=True)  # broken futures are dropped and counted
typical = float(scenarios.daily_moves().std())
bell = scenarios.bell_curve_moves(len(made), typical, float(scenarios.daily_moves().mean()))  # same average and same swing as history
prints = dict(real=scenarios.fingerprint(real), diffusion=scenarios.fingerprint(made), bell_curve=scenarios.fingerprint(bell))
copied = scenarios.nearest_real(made, real)
_, saved = scenarios.load_model()

# ---------------------------------------------------------------------------
# 5. Options priced on the imagined futures
# ---------------------------------------------------------------------------
strikes = smile.strike[(smile.strike / spot).between(0.80, 1.10)].to_numpy()


def smile_from(moves):
    """Price each strike by averaging over the futures, then ask what volatility Black-Scholes would need to agree."""
    growth = np.exp(moves.sum(axis=1))
    rows = []
    for k in strikes:
        kind = "put" if k < forward else "call"
        value, error = options.from_paths(growth, spot, k, years, rate, dividend, kind)
        vol = [options.implied_volatility(v, spot, k, years, rate, dividend, kind)[0] for v in (value - error, value, value + error)]
        rows.append(dict(strike=float(k), kind=kind, value=value, error=error, low=vol[0], volatility=vol[1], high=vol[2]))
    return pd.DataFrame(rows)


raw = smile_from(made)
model_atm = float(np.interp(forward, raw.strike, raw.volatility))
# History's average volatility is not today's. Stretch every imagined move by one number so the middle of the
# smile sits where the market's does, then compare the shape.
stretch = market_atm / model_atm
for _ in range(3):
    matched = smile_from(made * stretch)
    stretch *= market_atm / float(np.interp(forward, matched.strike, matched.volatility))
matched = smile_from(made * stretch)
bell_smile = smile_from(bell * market_atm / (typical * math.sqrt(scenarios.TRADING_DAYS_A_YEAR)))


def tilt(table):
    """How much dearer the 10%-down strike is than the middle, in volatility points."""
    return float(np.interp(0.9 * spot, table.strike, table.volatility) - np.interp(forward, table.strike, table.volatility))


shape = dict(market=tilt(smile), diffusion=tilt(matched), bell_curve=tilt(bell_smile))
shape["share_explained"] = shape["diffusion"] / shape["market"]
crash_model = float(np.interp(crash_strike, matched.strike, matched.value))

# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------
results = dict(
    note="Real, public prices (S&P 500 since 1950, one day of SPY option quotes). A worked method, not advice to trade anything.",
    market=dict(market, dividend=dividend, forward=forward, years=years, quotes=int(len(chain)), usable=int(len(quoted)), smile_points=int(len(smile))),
    greeks=dict(example=example, table=greek_table, worst_gap=worst_gap, options_checked=1000),
    methods=methods,
    spot_checks=spot_checks,
    implied=dict(how=how, hard=dict(how=hard_how, worst_price_gap=hard_worst), atm=market_atm, down_10=down_10, up_5=up_5,
                 crash=dict(strike=crash_strike, market=float(crash_row.mid), flat=crash_flat, times=float(crash_row.mid / crash_flat))),
    scenarios=dict(days=scenarios.DAYS, history_windows=int(len(real)), made=int(len(made)), discarded=discarded, training_steps=int(saved["steps"]),
                   numbers=int(sum(p.numel() for p in scenarios.SequenceNoisePredictor().parameters())),
                   fingerprints=prints, copied=copied, loss_curve=saved["loss_curve"]),
    smile=dict(history_atm=model_atm, stretch=stretch, shape=shape, crash_model=crash_model),
)
(here / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")

pick = np.random.default_rng(3)


def lines(moves, n):
    rows = moves[pick.choice(len(moves), n, replace=False)]
    return np.round(100 * np.exp(np.cumsum(np.column_stack([np.zeros(n), rows]), axis=1)), 2).tolist()


def spread_of(moves, bins):
    return (np.histogram(100 * (np.exp(moves.sum(axis=1)) - 1), bins=bins)[0] / len(moves)).round(5).tolist()


bins = np.arange(-40, 41, 2.0)
page = dict(
    results,
    smile=dict(results["smile"],
               market=dict(strike=smile.strike.tolist(), volatility=smile.volatility.round(5).tolist(), kind=smile.kind.tolist(), mid=smile.mid.round(3).tolist()),
               diffusion={c: matched[c].round(5).tolist() for c in ("strike", "low", "volatility", "high")},
               diffusion_raw=dict(strike=raw.strike.tolist(), volatility=raw.volatility.round(5).tolist()),
               bell_curve=dict(strike=bell_smile.strike.tolist(), volatility=bell_smile.volatility.round(5).tolist())),
    paths=dict(real=lines(real, 30), diffusion=lines(made, 30), bell_curve=lines(bell, 30)),
    endings=dict(middle=((bins[:-1] + bins[1:]) / 2).tolist(), real=spread_of(real, bins), diffusion=spread_of(made, bins), bell_curve=spread_of(bell, bins)),
)
(here / "data.js").write_text("window.DATA = " + json.dumps(page) + ";\n", encoding="utf-8")

# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
f = prints
print(f"SPY at ${spot:.2f} on {market['price_date']}. Options ending {market['expiry']} ({market['days_to_expiry']} days). Safe rate {rate:.2%}, dividend rate from the prices {dividend:.2%}.")
print("\n1. THE GREEKS, FROM THE AUTOGRAD ENGINE")
for g in ("delta", "gamma", "vega", "theta", "rho"):
    row = greek_table["call"][g]
    print(f"   {g:6} engine {row['engine']:+.8f}   textbook {row['textbook']:+.8f}")
print(f"   Largest gap over 1,000 random options: {worst_gap:.1e}")
print("\n2. THREE WAYS TO PRICE ONE PUT")
print(f"   Formula ${methods['formula']:.4f}. Tree (2,000 steps) ${methods['tree']:.4f}. {len(endings):,} imagined futures ${paths_value:.4f} +/- {paths_error:.4f}.")
print(f"   Call minus put matches the no-arbitrage rule to {abs(parity_gap):.1e}. The right to use the put early is worth ${methods['early_use_worth']:.2f}.")
print("\n3. WHAT THE MARKET IMPLIES")
print(f"   {len(quoted)} quotes solved: {how['newton']} by Newton, {how['adam']} needed the Adam fallback, {how['no answer']} had no answer.")
print(f"   1,000 awkward made-up options: {hard_how['newton']} by Newton, {hard_how['adam']} by the Adam fallback, {hard_how['no answer']} with no volatility to find. Worst price gap {hard_worst:.1e}.")
print(f"   Implied volatility: {down_10:.1%} at 10% below today, {market_atm:.1%} at today's price, {up_5:.1%} at 5% above.")
print(f"   A put at ${crash_strike:.0f} costs ${crash_row.mid:.2f}. One flat volatility says ${crash_flat:.2f}: the market pays {crash_row.mid / crash_flat:.1f} times that.")
print("\n4. IMAGINED FUTURES: real history / diffusion model / bell curve")
for key, label, style in (("yearly_volatility", "Yearly volatility", ".1%"), ("fat_tails", "Fat tails (0 for a bell curve)", ".1f"),
                          ("days_beyond_3", "Days beyond 3 typical moves", ".2%"), ("echo_1_day", "Big days follow big days", ".3f"),
                          ("calm_to_wild", "Wildest stretches / calmest", ".1f"), ("three_month_fall_10", "Three-month falls over 10%", ".1%"), ("three_month_fall_20", "Three-month falls over 20%", ".2%"),
                          ("three_month_worst_1_in_100", "Worst 1-in-100 three months", ".1%"), ("three_month_lean", "Lean to the downside", ".2f")):
    print(f"   {label:32} {format(f['real'][key], style):>8} {format(f['diffusion'][key], style):>8} {format(f['bell_curve'][key], style):>8}")
print(f"   {len(made):,} futures kept, {discarded} thrown away for a day bigger than any in history.")
print(f"   Nearest real stretch to a generated one: {copied['generated_to_nearest_real']:.3f}. Real stretches to each other: {copied['real_to_nearest_real']:.3f}. (Not copies.)")
print("\n5. THE SMILE")
print(f"   Extra volatility at 10% down, over the middle: market {shape['market']:+.1%}, diffusion {shape['diffusion']:+.1%}, bell curve {shape['bell_curve']:+.1%}.")
print(f"   The diffusion model's futures explain {shape['share_explained']:.0%} of the market's tilt.")

# ---------------------------------------------------------------------------
# Chart
# ---------------------------------------------------------------------------
# The look (colours, type, the light and dark versions) lives in ../_look/look.py and is shared by every project.
sys.path.insert(0, str(here.parent / "_look"))
import look  # noqa: E402

days = market["days_to_expiry"]
d = greek_table["call"]["delta"]["engine"]
prices = np.linspace(0.8 * spot, 1.2 * spot, 81)
worth_today = [options.value(p, at_the_money, years, rate, 0.16, dividend, "call") for p in prices]
middle = (bins[:-1] + bins[1:]) / 2
cents_apart = math.ceil(100 * (max(methods["formula"], methods["tree"], paths_value) - min(methods["formula"], methods["tree"], paths_value)))
falls = {name: prints[name]["three_month_fall_20"] for name in ("real", "diffusion", "bell_curve")}
at_90 = {"market": down_10, "diffusion": float(np.interp(0.9 * spot, matched.strike, matched.volatility)),
         "bell_curve": float(np.interp(0.9 * spot, bell_smile.strike, bell_smile.volatility))}
bell_share = shape["bell_curve"] / shape["market"]

for t in look.modes():
    fig = plt.figure(figsize=(13, 12.4))
    first = look.header(fig, "13  What is an option worth?", f"{crash_row.mid / crash_flat:.1f}x",
                        ["the formula's price is what buyers really pay", f"for an option that pays out if shares fall {1 - crash_strike / spot:.0%}"],
                        [f"{len(quoted)} SPY option quotes, one day", "S&P 500 daily closes since 1950", f"{len(real):,} three-month stretches",
                         f"{len(made):,} futures from my model", "real, public prices"], t)
    clear = dict(fc=t.surface, ec="none", pad=2)  # behind a label, so no grid line runs through its words
    top = fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.06, right=0.975, top=first, bottom=0.47, wspace=0.2)
    low = fig.add_gridspec(1, 2, width_ratios=[7, 5], left=0.06, right=0.975, top=0.322, bottom=0.08, wspace=0.2)

    # The option's value: a call against the share price, today and on its last day, with the engine's slope.
    ax = fig.add_subplot(top[0])
    ax.plot(prices, np.maximum(prices - at_the_money, 0), color=t.mid, lw=1.8)
    ax.plot(prices, worth_today, color=t.ink, lw=2)
    ax.plot([spot - 45, spot + 45], [formula["call"] - 45 * d, formula["call"] + 45 * d], color=t.accent, lw=1.8)
    ax.scatter([spot], [formula["call"]], s=60, color=t.accent, edgecolor=t.surface, linewidth=1.4, zorder=4)
    ax.annotate(f"at \\${spot:.0f} today", (spot, formula["call"]), textcoords="offset points", xytext=(-46, 57), va="center", ha="right",
                fontsize=10.5, color=t.ink, arrowprops=dict(arrowstyle="-", color=t.quiet, lw=0.8, shrinkA=5, shrinkB=7, relpos=(1, 0.5)))
    ax.annotate(f"+\\${d:.2f} for each \\$1\nthe share rises", (spot, formula["call"]), textcoords="offset points", xytext=(-46, 47),
                va="top", ha="right", fontsize=9.5, fontfamily=look.FIGURES, color=t.quiet, linespacing=1.4)
    ax.xaxis.set_major_formatter(lambda v, _: f"${v:,.0f}")
    ax.yaxis.set_major_formatter(lambda v, _: f"${v:,.0f}")
    ax.set_xlabel("Share price")
    ax.set_ylabel("What the call is worth")
    look.figures(ax)
    look.title(ax, f"Fig 1  A call at ${at_the_money:.0f}, {days} days to run",
               f"Today the call gains \\${d:.2f} for each \\$1 the\nshare rises: the slope my engine worked out", t,
               key=[(t.ink, "worth today"), (t.mid, "worth on the last day"), (t.accent, "its slope today")])

    # Three pricing methods for one put: the formula, a tree with more and more steps, an average over futures.
    ax = fig.add_subplot(top[1])
    beside = tree_steps[-1] * 2.6  # the futures have no steps: their answer sits to the right of the tree's last point
    ax.axhline(methods["formula"], color=t.accent, lw=1.8, zorder=2)
    ax.plot([r["steps"] for r in tree_curve], [r["value"] for r in tree_curve], color=t.ink, lw=2, marker="o", ms=5.5,
            markeredgecolor=t.surface, markeredgewidth=1, zorder=3)
    ax.errorbar([beside], [paths_value], yerr=[2 * paths_error], color=t.mid, marker="o", ms=5.5, capsize=4, lw=1.8, ls="none", zorder=3)
    ax.annotate(f"{methods['paths_used']:,} imagined futures", (1, paths_value - 2 * paths_error), xycoords=ax.get_yaxis_transform(),
                textcoords="offset points", xytext=(0, -12), va="top", ha="right", fontsize=10.5, color=t.ink, bbox=clear)
    ax.annotate(f"\\${paths_value:.2f}, give or take \\${paths_error:.2f}\nthe bar is twice that", (1, paths_value - 2 * paths_error),
                xycoords=ax.get_yaxis_transform(), textcoords="offset points", xytext=(0, -29), va="top", ha="right", fontsize=9.5,
                fontfamily=look.FIGURES, color=t.quiet, linespacing=1.4, bbox=clear)
    ax.set_xscale("log")
    ax.set_xlim(tree_steps[0] * 0.8, beside * 1.35)
    ax.set_xticks(tree_steps)
    ax.minorticks_off()
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:,.0f}")
    ax.yaxis.set_major_formatter(lambda v, _: f"${v:.2f}")
    ax.set_xlabel("Steps in the tree")
    ax.set_ylabel("Price of the put")
    look.figures(ax)
    look.title(ax, "Fig 2  Three ways to price the same put",
               f"The formula, a tree and {methods['paths_used']:,} imagined futures\nland within {cents_apart} cents of each other, on \\${methods['formula']:.2f}", t,
               key=[(t.accent, "the formula"), (t.ink, "a tree, as it gets more steps"), (t.mid, "the average over imagined futures")])

    # Three-month outcomes: real history, the diffusion model's futures and the bell curve the formula assumes.
    ax = fig.add_subplot(low[0])
    ax.axvspan(bins[0], -20, color=t.pale, alpha=0.3, lw=0)
    for moves, colour, width in ((bell, t.mid, 1.8), (made, t.accent, 2), (real, t.ink, 2)):
        ax.plot(middle, np.maximum(np.histogram(100 * (np.exp(moves.sum(axis=1)) - 1), bins=bins)[0] / len(moves), 1e-5), color=colour, lw=width)
    ax.set_yscale("log")
    ax.set_ylim(1e-4, 0.3)
    ax.set_xlim(bins[0], bins[-1])
    ax.minorticks_off()
    ax.text(-39, 0.2, "falls of over 20%", va="top", fontsize=10.5, color=t.ink)
    ax.text(-39, 0.082, f"history     {falls['real']:.2%}\nmy model    {falls['diffusion']:.2%}\nbell curve  {falls['bell_curve']:.2%}", va="top",
            fontsize=9.5, fontfamily=look.FIGURES, color=t.quiet, linespacing=1.4)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:+.0f}%" if v else "0%")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}" if v >= 0.01 else f"{100 * v:g}%")
    ax.set_xlabel("Change over three months")
    ax.set_ylabel("Share of three-month stretches")
    look.figures(ax)
    look.title(ax, "Fig 3  Where three months can end up",
               f"A 20% fall came {falls['real'] / falls['bell_curve']:.0f} times as often in history as a bell\ncurve allows. My model's futures sit in between", t,
               key=[(t.ink, "real history since 1950"), (t.accent, "my diffusion model"), (t.mid, "a bell curve, which the formula assumes")])

    # The volatility smile: what real prices imply at each strike, against prices worked out on the two sets of futures.
    ax = fig.add_subplot(low[1])
    seen = smile[(smile.strike / spot * 100).between(79, 111)]
    ax.plot(bell_smile.strike / spot * 100, bell_smile.volatility * 100, color=t.mid, lw=1.8)
    ax.fill_between(matched.strike / spot * 100, matched.low * 100, matched.high * 100, color=t.accent, alpha=0.18, lw=0)
    ax.plot(matched.strike / spot * 100, matched.volatility * 100, color=t.accent, lw=2)
    ax.plot(seen.strike / spot * 100, seen.volatility * 100, color=t.ink, lw=2)
    ax.axvline(90, color=t.quiet, lw=0.8, ls=(0, (2, 3)), zorder=1)
    for name, colour, lift in (("market", t.ink, 9), ("diffusion", t.accent, 9), ("bell_curve", t.mid, -9)):
        ax.scatter([90], [100 * at_90[name]], s=42, color=colour, edgecolor=t.surface, linewidth=1.2, zorder=4)
        ax.annotate(f"{at_90[name]:.1%}", (90, 100 * at_90[name]), textcoords="offset points", xytext=(8, lift), va="center", ha="left",
                    fontsize=9.5, fontfamily=look.FIGURES, color=t.ink)
    ax.set_xlim(79, 111)
    ax.set_ylim(100 * seen.volatility.min() - 2.5, 100 * seen.volatility.max() + 1)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_xlabel("Strike, as a share of today's price")
    ax.set_ylabel("Volatility the price implies")
    look.figures(ax)
    look.title(ax, "Fig 4  The formula says this line should be flat",
               f"Futures from my diffusion model explain\n{shape['share_explained']:.0%} of the market's tilt. A bell curve, "
               + ("none" if round(100 * bell_share) == 0 else f"{bell_share:.0%}"), t,
               key=[(t.ink, "the market"), (t.accent, "my model's futures"), (t.mid, "bell-curve futures")])

    look.footer(fig, f"Source: analysis.py. S&P 500 closes since 1950 and SPY option quotes for {market['price_date']} from Yahoo Finance, "
                "interest rate from FRED. Real prices, not advice.", t)
    look.save(fig, here / "result", t)

site = here.parent / "docs" / "options"
site.mkdir(parents=True, exist_ok=True)
if (here / "page.html").exists():
    shutil.copy(here / "page.html", site / "index.html")
    shutil.copy(here / "data.js", site / "data.js")
    shutil.copy(here / "pricer.js", site / "pricer.js")
print("\nSaved results.json, data.js and result.png, and copied the web page to docs/options")
