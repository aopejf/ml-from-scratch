"""
Who is about to cancel their membership?

    python make_data.py     (once, to create members.csv)
    python churn.py

The business question: you can afford to contact 10% of your members this
month with a "please stay" offer. Which 10%?

Three ways of choosing are compared on members the models never saw:
  1. At random                       (no model)
  2. A simple rule                   (lowest usage first, what most people would do)
  3. Logistic regression             (project 0's model)
  4. Gradient-boosted decision trees (the usual winner on table data like this)

It saves result.png and prints a money estimate.
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

here = Path(__file__).parent
CAN_CONTACT = 0.10  # share of members you can reach each month
OFFER_COST = 5.00  # cost of the "please stay" offer, per member contacted
OFFER_WORKS = 0.30  # share of would-be cancellers the offer saves (an assumption)
MONTHS_KEPT = 6  # extra months a saved member stays (an assumption)

# ---------------------------------------------------------------------------
# 1. Load the members and hold some back for testing.
# ---------------------------------------------------------------------------
members = pd.read_csv(here / "members.csv")
answers = members.pop("cancelled")
table = pd.get_dummies(members, columns=["plan", "joined_through"], dtype=int)
train_x, test_x, train_y, test_y = train_test_split(table, answers, test_size=0.25, random_state=0, stratify=answers)
print(f"Members: {len(train_x):,} to learn from, {len(test_x):,} held back")
print(f"Cancelled this month: {answers.mean():.1%}\n")

# ---------------------------------------------------------------------------
# 2. Four ways to score "how likely is this member to cancel?"
# ---------------------------------------------------------------------------
rng = np.random.default_rng(0)
logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000)).fit(train_x, train_y)
trees = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_depth=4, random_state=0).fit(train_x, train_y)

risk = {
    "At random": rng.random(len(test_x)),
    "Simple rule: fewest washes": -test_x["washes_last_month"].to_numpy() + rng.random(len(test_x)) * 0.01,
    "Logistic regression": logistic.predict_proba(test_x)[:, 1],
    "Boosted trees": trees.predict_proba(test_x)[:, 1],
}

# ---------------------------------------------------------------------------
# 3. Score them the way the business would.
# ---------------------------------------------------------------------------
n_contact = int(len(test_x) * CAN_CONTACT)
truth = test_y.to_numpy()
prices = members.loc[test_x.index, "monthly_price"].to_numpy()
print(f"If you contact the riskiest {CAN_CONTACT:.0%} ({n_contact} of {len(test_x):,} members):\n")
print(f"{'Method':30s} {'Cancellers reached':>19s} {'Share of all':>13s} {'Ranking score':>14s} {'Est. profit':>12s}")
results = {}
for name, scores in risk.items():
    chosen = np.argsort(-scores)[:n_contact]
    reached = truth[chosen].sum()
    # Money: each saved member keeps paying for MONTHS_KEPT months; everyone contacted costs an offer.
    saved_income = (truth[chosen] * prices[chosen]).sum() * OFFER_WORKS * MONTHS_KEPT
    profit = saved_income - n_contact * OFFER_COST
    results[name] = (reached, reached / truth.sum(), roc_auc_score(truth, scores), profit)
    print(f"{name:30s} {reached:>10d} of {truth.sum():<5d} {reached / truth.sum():>12.0%} {results[name][2]:>14.3f} {profit:>11,.0f}$")
print("\n'Ranking score' is ROC AUC: 0.5 is a coin flip, 1.0 is perfect.")

# ---------------------------------------------------------------------------
# 4. Which facts does the best model lean on?
# ---------------------------------------------------------------------------
importance = permutation_importance(trees, test_x, test_y, scoring="roc_auc", n_repeats=5, random_state=0)
order = np.argsort(importance.importances_mean)
print("\nWhat the boosted trees rely on (how much the ranking score drops if that column is scrambled):")
for i in order[::-1]:
    print(f"  {table.columns[i]:28s} {importance.importances_mean[i]:+.3f}")

# ---------------------------------------------------------------------------
# 5. Are its percentages honest? (When it says 30%, do about 30% cancel?)
# ---------------------------------------------------------------------------
predicted = risk["Boosted trees"]
bins = np.quantile(predicted, np.linspace(0, 1, 11))
group = np.clip(np.digitize(predicted, bins[1:-1]), 0, 9)
said = [predicted[group == g].mean() for g in range(10)]
happened = [truth[group == g].mean() for g in range(10)]

# ---------------------------------------------------------------------------
# 6. Pictures: result.png for a light page, result_dark.png for a dark one.
#    The look (colours, type) lives in ../_look/look.py and is shared by every project.
# ---------------------------------------------------------------------------
import sys

sys.path.insert(0, str(here.parent / "_look"))
import look

MODEL, RANDOM = "Boosted trees", "At random"
SHOWN = 0.40  # the curves are drawn up to this share of members contacted
share = np.arange(1, len(truth) + 1) / len(truth)
found = {name: np.cumsum(truth[np.argsort(-scores)]) / truth.sum() for name, scores in risk.items()}
facts = [table.columns[i].replace("_", " ") for i in order]
drops = importance.importances_mean[order]
trap = drops[facts.index("rainy days last month")]  # the column make_data.py put in with no effect on cancelling
furthest_off = max(abs(s - h) for s, h in zip(said, happened))
money = lambda amount: f"{'-' if amount < 0 else ''}${abs(amount):,.0f}"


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
    fig = plt.figure(figsize=(13, 12.4))
    first = look.header(fig, "06  Membership churn", f"{results[MODEL][0] / results[RANDOM][0]:.1f}x",
                        ["as many cancellers reached as contacting at random,", f"when a model picks which {CAN_CONTACT:.0%} of members get the offer"],
                        [f"{len(members):,} made-up members", f"{len(test_x):,} held back for the test", f"{truth.sum()} of those cancelled",
                         f"{n_contact} can be contacted", "profit rests on 3 assumptions"], t)
    top = fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.05, right=0.975, top=first, bottom=0.47, wspace=0.2)
    low = fig.add_gridspec(1, 2, width_ratios=[7, 5], left=0.05, right=0.975, top=0.322, bottom=0.08, wspace=0.2)
    shade = dict(zip(risk, [t.pale, t.mid, t.ink, t.accent]))

    # Cancellers reached by each way of choosing: the name sits above its bar.
    ax = fig.add_subplot(top[0])
    reached = [results[name][0] for name in results]
    ax.barh(range(len(results)), reached, color=[t.accent if name == MODEL else t.ink for name in results], height=0.2)
    for i, name in enumerate(results):
        ax.text(0, i + 0.2, name, va="bottom", fontsize=10, color=t.ink)
        ax.annotate(f"{reached[i]}", (reached[i], i), xytext=(6, 0), textcoords="offset points", va="center", fontsize=10.5, fontfamily=look.FIGURES, color=t.ink, bbox=dict(fc=t.surface, ec="none", pad=1.5))
        ax.annotate(f"est. profit {money(results[name][3])}", (reached[i], i), xytext=(14 + 5.8 * len(str(reached[i])), 0), textcoords="offset points", va="center",
                    fontsize=9, fontfamily=look.FIGURES, color=t.quiet, bbox=dict(fc=t.surface, ec="none", pad=1.5))
    ax.set_xlim(0, max(reached) * 1.75)
    ax.set_ylim(-0.45, len(results) - 0.3)
    ax.set_yticks([])
    ax.grid(False)
    ax.grid(axis="x", color=t.rule, lw=0.8)
    ax.set_xlabel(f"Cancellers among the {n_contact} members contacted")
    look.figures(ax)
    look.title(ax, "Fig 1  Cancellers reached, by who chose the list", f"The model reaches {results[MODEL][0]} of the {truth.sum()} cancellers,\na list picked at random {results[RANDOM][0]}, and it loses money", t)

    # The same comparison at every budget, not only 10%.
    ax = fig.add_subplot(top[1])
    upto = share <= SHOWN
    ax.axvline(CAN_CONTACT * 100, color=t.quiet, lw=0.8, ls=(0, (2, 3)), zorder=1)
    for name in risk:
        ax.plot(share[upto] * 100, found[name][upto] * 100, color=shade[name], lw=2 if name == MODEL else 1.5)
        ax.scatter([CAN_CONTACT * 100], [results[name][1] * 100], s=34, color=shade[name], edgecolor=t.surface, linewidth=1, zorder=4)
    ends = [found[name][upto][-1] * 100 for name in risk]
    ceiling = max(ends) * 1.14
    for name, end, height in zip(risk, ends, spread(ends, ceiling / 13)):
        ax.plot([SHOWN * 100.8, SHOWN * 103.5], [end, height], color=t.quiet, lw=0.6)
        ax.text(SHOWN * 104.5, height, name.split(":")[0], va="center", fontsize=9.5, color=t.ink if name == MODEL else t.quiet,
                bbox=dict(fc=t.surface, ec="none", pad=1.5))
    ax.text(CAN_CONTACT * 100 + 0.7, ceiling * 0.975, f"the {CAN_CONTACT:.0%} you can contact", va="top", fontsize=9.5, color=t.quiet)
    ax.set_xlim(0, SHOWN * 128)
    ax.set_ylim(0, ceiling)
    ax.set_xticks(np.arange(0, SHOWN * 100 + 1, 10))
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_xlabel("Members contacted, riskiest first")
    ax.set_ylabel("Share of all cancellers reached")
    look.figures(ax)
    look.title(ax, "Fig 2  Cancellers reached at every budget", f"The first {CAN_CONTACT:.0%} of the model's list holds {results[MODEL][1]:.0%} of all\ncancellers. The same share picked at random holds {results[RANDOM][1]:.0%}", t)

    # What the model relies on. The names sit inside the plot, left of where the bars start.
    ax = fig.add_subplot(low[0])
    ax.barh(range(len(drops)), drops, color=t.ink, height=0.3)
    for i, (fact, drop) in enumerate(zip(facts, drops)):
        ax.text(-drops.max() * 0.02, i, fact, ha="right", va="center", fontsize=9.5, color=t.ink)
        ax.text(max(drop, 0) + drops.max() * 0.012, i, f"{round(drop, 3) + 0:.3f}", va="center", fontsize=9, fontfamily=look.FIGURES, color=t.ink if round(drop, 3) else t.quiet)
    ax.set_xlim(-drops.max() * 0.4, drops.max() * 1.12)
    ax.set_ylim(-0.7, len(drops) - 0.3)
    ax.set_yticks([])
    ax.set_xticks([tick for tick in ax.get_xticks() if 0 <= tick <= drops.max() * 1.12])
    ax.grid(False)
    ax.grid(axis="x", color=t.rule, lw=0.8)
    ax.set_xlabel("Drop in ranking score when that fact is scrambled")
    look.figures(ax)
    look.title(ax, "Fig 3  What the model relies on", f"{facts[-1].capitalize()} and {facts[-2]} lead.\nRainy days, put in as a trap with no effect, scores {round(trap, 3) + 0:.3f}", t)

    # Are its percentages honest?
    ax = fig.add_subplot(low[1])
    edge = max(max(said), max(happened)) * 1.1
    ax.plot([0, edge], [0, edge], color=t.quiet, lw=0.8, ls=(0, (2, 3)))
    ax.plot(said, happened, color=t.accent, lw=1.5, marker="o", markersize=6.5, markeredgecolor=t.surface, markeredgewidth=1)
    ax.set_xlim(0, edge)
    ax.set_ylim(0, edge)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_xlabel("Chance of cancelling the model gave")
    ax.set_ylabel("Share who really cancelled")
    look.figures(ax)
    look.title(ax, "Fig 4  Are its percentages honest?", f"The share who cancel is never more than\n{furthest_off * 100:.1f} points from the chance it gave", t,
               key=[(t.accent, "members in ten equal groups"), (t.quiet, "perfectly honest")])

    look.footer(fig, f"Source: churn.py on members.csv, invented by make_data.py. Profit assumes a ${OFFER_COST:.0f} offer that keeps {OFFER_WORKS:.0%} of cancellers for {MONTHS_KEPT} more months.", t)
    look.save(fig, here / "result", t)
