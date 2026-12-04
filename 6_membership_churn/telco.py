"""
The same question as churn.py, on real data.

    python telco.py

The made-up car wash list proved the method. This runs it on a real, public
dataset: 7,043 customers of a phone and internet company, published by IBM,
with whether each one left.

Same business question: you can contact 10% of customers. Which 10%?

Every customer is scored by a model that never saw them during training
(5-fold cross-validation), so all 7,043 count as test customers.

Saves result_telco.png.
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

here = Path(__file__).parent
CAN_CONTACT = 0.10

# ---------------------------------------------------------------------------
# 1. Load and tidy. Real data is messier than made-up data.
# ---------------------------------------------------------------------------
customers = pd.read_csv(here / "data" / "telco.csv").drop(columns="customerID")
left = (customers.pop("Churn") == "Yes").astype(int)
# Total charges is blank for 11 brand-new customers who have not been billed yet.
customers["TotalCharges"] = pd.to_numeric(customers["TotalCharges"], errors="coerce").fillna(0)
numbers = ["tenure", "MonthlyCharges", "TotalCharges", "SeniorCitizen"]
words = [c for c in customers.columns if c not in numbers]
table = pd.get_dummies(customers, columns=words, drop_first=True, dtype=int)
print(f"Customers: {len(table):,} real ones, {left.mean():.1%} left. {len(customers.columns)} facts about each.\n")

# ---------------------------------------------------------------------------
# 2. Score every customer with a model that did not train on them.
# ---------------------------------------------------------------------------
folds = StratifiedKFold(5, shuffle=True, random_state=0)
logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=5000))
trees = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.05, max_depth=3, random_state=0)
rng = np.random.default_rng(0)
monthly = (customers["Contract"] == "Month-to-month").to_numpy()
risk = {
    "At random": rng.random(len(table)),
    "Simple rule: no contract, newest first": monthly * 1000.0 - customers["tenure"].to_numpy(),
    "Logistic regression": cross_val_predict(logistic, table, left, cv=folds, method="predict_proba")[:, 1],
    "Boosted trees": cross_val_predict(trees, table, left, cv=folds, method="predict_proba")[:, 1],
}

# ---------------------------------------------------------------------------
# 3. Score the four methods.
# ---------------------------------------------------------------------------
truth = left.to_numpy()
n_contact = int(len(truth) * CAN_CONTACT)
print(f"If you contact the riskiest {CAN_CONTACT:.0%} ({n_contact} of {len(truth):,} customers):\n")
print(f"{'Method':40s} {'Leavers reached':>17s} {'Hit rate':>9s} {'Ranking score':>14s}")
for name, scores in risk.items():
    reached = truth[np.argsort(-scores)[:n_contact]].sum()
    print(f"{name:40s} {reached:>8d} of {truth.sum():<5d} {reached / n_contact:>8.0%} {roc_auc_score(truth, scores):>14.3f}")
print("\n'Hit rate': of the customers you contacted, the share who really were about to leave.")
print("'Ranking score' is ROC AUC: 0.5 is a coin flip, 1.0 is perfect.")

# ---------------------------------------------------------------------------
# 4. What does the model lean on? Scramble one original fact at a time.
# ---------------------------------------------------------------------------
half = np.arange(len(table)) % 4 == 0  # hold a quarter back for this check
fitted = trees.fit(table[~half], left[~half])
base = roc_auc_score(left[half], fitted.predict_proba(table[half])[:, 1])
importance = {}
for fact in customers.columns:
    columns = [c for c in table.columns if c == fact or c.startswith(fact + "_")]
    drops = []
    for seed in range(5):
        shuffled = table[half].copy()
        shuffled[columns] = shuffled[columns].sample(frac=1, random_state=seed).to_numpy()
        drops.append(base - roc_auc_score(left[half], fitted.predict_proba(shuffled)[:, 1]))
    importance[fact] = np.mean(drops)
importance = pd.Series(importance).sort_values()
print("\nWhat the boosted trees rely on most:")
for fact, drop in importance[::-1][:6].items():
    print(f"  {fact:18s} {drop:+.3f}")

# ---------------------------------------------------------------------------
# 5. Pictures: result_telco.png for a light page, result_telco_dark.png for a dark one.
#    The look (colours, type) lives in ../_look/look.py and is shared by every project.
# ---------------------------------------------------------------------------
import re
import sys

sys.path.insert(0, str(here.parent / "_look"))
import look

MODEL, RANDOM, RULE, LOGISTIC = "Boosted trees", "At random", "Simple rule: no contract, newest first", "Logistic regression"
SHOWN = 0.40  # the curves are drawn up to this share of customers contacted
share = np.arange(1, len(truth) + 1) / len(truth)
found = {name: np.cumsum(truth[np.argsort(-scores)]) / truth.sum() for name, scores in risk.items()}
reached = {name: int(truth[np.argsort(-scores)[:n_contact]].sum()) for name, scores in risk.items()}
upto = share <= SHOWN
models_apart = np.abs(found[MODEL][upto] - found[LOGISTIC][upto]).max()

predicted = risk[MODEL]
group = np.clip(np.digitize(predicted, np.quantile(predicted, np.linspace(0, 1, 11))[1:-1]), 0, 9)
said = [predicted[group == g].mean() for g in range(10)]
happened = [truth[group == g].mean() for g in range(10)]
furthest_off = max(abs(s - h) for s, h in zip(said, happened))


def plain(fact):
    """The dataset's column names in plain words: MonthlyCharges becomes Monthly charges."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", {"tenure": "Months as a customer"}.get(fact, fact)).split()
    words = " ".join(word if word.isupper() else word.lower() for word in words)
    return words[0].upper() + words[1:]


top_ten = importance[-10:]
facts = [plain(fact) for fact in top_ten.index]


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
    first = look.header(fig, "06  Membership churn, on real data", f"{reached[MODEL] / n_contact:.0%}",
                        ["of the customers the model picks really were about to leave,", f"against {reached[RANDOM] / n_contact:.0%} when the {CAN_CONTACT:.0%} to contact are picked at random"],
                        [f"{len(table):,} real telecom customers", f"{left.mean():.1%} of them left", f"{len(customers.columns)} facts about each",
                         "IBM's public Telco dataset", f"scored by {folds.n_splits}-fold cross-validation"], t)
    top = fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.05, right=0.975, top=first, bottom=0.47, wspace=0.2)
    low = fig.add_gridspec(1, 2, width_ratios=[7, 5], left=0.05, right=0.975, top=0.322, bottom=0.08, wspace=0.2)
    shade = dict(zip(risk, [t.pale, t.mid, t.ink, t.accent]))

    # Leavers reached by each way of choosing: the name sits above its bar.
    ax = fig.add_subplot(top[0])
    counts = list(reached.values())
    ax.barh(range(len(reached)), counts, color=[t.accent if name == MODEL else t.ink for name in reached], height=0.2)
    for i, name in enumerate(reached):
        ax.text(0, i + 0.2, name, va="bottom", fontsize=10, color=t.ink)
        ax.annotate(f"{counts[i]}", (counts[i], i), xytext=(6, 0), textcoords="offset points", va="center", fontsize=10.5, fontfamily=look.FIGURES, color=t.ink, bbox=dict(fc=t.surface, ec="none", pad=1.5))
        ax.annotate(f"{counts[i] / n_contact:.0%} of those called", (counts[i], i), xytext=(14 + 5.8 * len(str(counts[i])), 0), textcoords="offset points", va="center",
                    fontsize=9, fontfamily=look.FIGURES, color=t.quiet, bbox=dict(fc=t.surface, ec="none", pad=1.5))
    ax.set_xlim(0, max(counts) * 1.75)
    ax.set_ylim(-0.45, len(reached) - 0.3)
    ax.set_yticks([])
    ax.grid(False)
    ax.grid(axis="x", color=t.rule, lw=0.8)
    ax.set_xlabel(f"Leavers among the {n_contact} customers contacted")
    look.figures(ax)
    look.title(ax, "Fig 1  Leavers reached, by who chose the list", f"The model reaches {reached[MODEL]} leavers with {n_contact} calls,\nthe rule of thumb {reached[RULE]}, a random list {reached[RANDOM]}", t)

    # The same comparison at every budget, not only 10%.
    ax = fig.add_subplot(top[1])
    ax.axvline(CAN_CONTACT * 100, color=t.quiet, lw=0.8, ls=(0, (2, 3)), zorder=1)
    for name in risk:
        ax.plot(share[upto] * 100, found[name][upto] * 100, color=shade[name], lw=2 if name == MODEL else 1.5)
        ax.scatter([CAN_CONTACT * 100], [reached[name] / truth.sum() * 100], s=34, color=shade[name], edgecolor=t.surface, linewidth=1, zorder=4)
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
    ax.set_xlabel("Customers contacted, riskiest first")
    ax.set_ylabel("Share of all leavers reached")
    look.figures(ax)
    look.title(ax, "Fig 2  Leavers reached at every budget", f"Logistic regression stays within {models_apart * 100:.1f} points of the\nboosted trees, so the simpler model is enough", t)

    # What the model relies on. The names sit inside the plot, left of where the bars start.
    ax = fig.add_subplot(low[0])
    ax.barh(range(len(top_ten)), top_ten.values, color=t.ink, height=0.3)
    for i, (fact, drop) in enumerate(zip(facts, top_ten.values)):
        ax.text(-top_ten.max() * 0.02, i, fact, ha="right", va="center", fontsize=9.5, color=t.ink)
        ax.text(max(drop, 0) + top_ten.max() * 0.012, i, f"{round(drop, 3) + 0:.3f}", va="center", fontsize=9, fontfamily=look.FIGURES, color=t.ink if round(drop, 3) else t.quiet)
    ax.set_xlim(-top_ten.max() * 0.4, top_ten.max() * 1.12)
    ax.set_ylim(-0.7, len(top_ten) - 0.3)
    ax.set_yticks([])
    ax.set_xticks([tick for tick in ax.get_xticks() if 0 <= tick <= top_ten.max() * 1.12])
    ax.grid(False)
    ax.grid(axis="x", color=t.rule, lw=0.8)
    ax.set_xlabel("Drop in ranking score when that fact is scrambled")
    look.figures(ax)
    look.title(ax, f"Fig 3  What the model relies on, top {len(top_ten)} of {len(importance)} facts", f"{facts[-1]}, {facts[-2].lower()} and {facts[-3].lower()}\nmatter most to the model", t)

    # Are its percentages honest?
    ax = fig.add_subplot(low[1])
    edge = max(max(said), max(happened)) * 1.1
    ax.plot([0, edge], [0, edge], color=t.quiet, lw=0.8, ls=(0, (2, 3)))
    ax.plot(said, happened, color=t.accent, lw=1.5, marker="o", markersize=6.5, markeredgecolor=t.surface, markeredgewidth=1)
    ax.set_xlim(0, edge)
    ax.set_ylim(0, edge)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_xlabel("Chance of leaving the model gave")
    ax.set_ylabel("Share who really left")
    look.figures(ax)
    look.title(ax, "Fig 4  Are its percentages honest?", f"The share who leave is never more than\n{furthest_off * 100:.1f} points from the chance it gave", t,
               key=[(t.accent, "customers in ten equal groups"), (t.quiet, "perfectly honest")])

    look.footer(fig, "Source: telco.py on IBM's public Telco Customer Churn data. Every customer is scored by a model that never saw them in training.", t)
    look.save(fig, here / "result_telco", t)
