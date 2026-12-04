"""
Project 0, real-data version: is this tumour cancerous?

Same model as logistic_regression.py. Only the data is different.

The data is the Breast Cancer Wisconsin (Diagnostic) dataset: 569 real
tumour samples. For each one, 30 measurements were taken from a microscope
image of its cells (size, texture, smoothness and so on), and a doctor
recorded whether it was malignant (cancer) or benign (not cancer).

scikit-learn is used for two things only: loading the dataset, and
checking our answer at the end. The model and the training are still ours.
"""

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.datasets import load_breast_cancer
from sklearn.linear_model import LogisticRegression

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "_look"))
import look  # the colours and type every chart in this repository shares

rng = np.random.default_rng(0)


# ---------------------------------------------------------------------------
# 1. Load the real data.
# ---------------------------------------------------------------------------
data = load_breast_cancer()
inputs = data.data  # 569 rows, 30 measurements each
is_cancer = (data.target == 0).astype(float)  # 1.0 = malignant, 0.0 = benign
measurement_names = data.feature_names

# Shuffle, then hold back 20% of patients the model never trains on.
order = rng.permutation(len(inputs))
inputs, is_cancer = inputs[order], is_cancer[order]
n_train = int(0.8 * len(inputs))
train_x, test_x = inputs[:n_train], inputs[n_train:]
train_y, test_y = is_cancer[:n_train], is_cancer[n_train:]

# Put all 30 measurements on the same scale (measured on training data only).
mean, spread = train_x.mean(axis=0), train_x.std(axis=0)
train_x = (train_x - mean) / spread
test_x = (test_x - mean) / spread

print(f"Patients: {len(train_y)} to train on, {len(test_y)} held back for testing")
print(f"Share with cancer: {is_cancer.mean():.0%}")


# ---------------------------------------------------------------------------
# 2. The model. Identical to the pretend-student version, with one addition.
# ---------------------------------------------------------------------------
def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-z))


def predict_probability(x, weights, bias):
    return sigmoid(x @ weights + bias)


# The addition: a small penalty for large weights.
# With 30 measurements the model can become wildly overconfident by pushing
# its weights to huge values. This penalty keeps them modest.
# (Its technical name is L2 regularization.)
PENALTY = 1.0 / len(train_y)


def cross_entropy(probability, truth, weights):
    eps = 1e-12
    wrongness = -np.mean(truth * np.log(probability + eps) + (1 - truth) * np.log(1 - probability + eps))
    return wrongness + 0.5 * PENALTY * np.sum(weights**2)


def gradients(x, probability, truth, weights):
    error = probability - truth  # still just prediction minus truth
    return x.T @ error / len(truth) + PENALTY * weights, error.mean()


# ---------------------------------------------------------------------------
# 3. Train: guess, score, nudge, repeat.
# ---------------------------------------------------------------------------
def train(x, y, steps=20000, learning_rate=0.5, verbose=False):
    """Start from zero weights and learn from the patients in x, y."""
    weights = np.zeros(x.shape[1])  # 30 weights now, one per measurement
    bias = 0.0
    history = []
    for step in range(steps + 1):
        probability = predict_probability(x, weights, bias)
        loss = cross_entropy(probability, y, weights)
        history.append(loss)
        grad_w, grad_b = gradients(x, probability, y, weights)
        weights -= learning_rate * grad_w
        bias -= learning_rate * grad_b
        if verbose and step in (0, 10, 100, 1000, steps):
            print(f"  step {step:5d}   loss {loss:.4f}")
    return weights, bias, history


print("\nTraining")
weights, bias, loss_history = train(train_x, train_y, verbose=True)


# ---------------------------------------------------------------------------
# 4. Choose the cut-off.
#    So far: above 50% we say "cancer". That treats a missed cancer and a
#    false alarm as equally bad, and they are not. A lower cut-off flags more
#    patients: more cancers caught, more false alarms.
#
#    The cut-off must be chosen WITHOUT looking at the test patients,
#    otherwise the final score is rigged. So we rehearse on training patients:
#    split them into 5 groups, and for each group train a model on the other
#    four and score the group it did not see. Every training patient ends up
#    with a prediction from a model that never saw them.
#    (This is called cross-validation.)
# ---------------------------------------------------------------------------
TARGET_CATCH_RATE = 0.99  # we want to catch at least 99% of cancers in rehearsal

rehearsal_prob = np.zeros(len(train_y))
for group in np.array_split(np.arange(len(train_y)), 5):
    others = np.setdiff1d(np.arange(len(train_y)), group)
    w, b, _ = train(train_x[others], train_y[others])
    rehearsal_prob[group] = predict_probability(train_x[group], w, b)

# Highest cut-off that still catches the target share of rehearsal cancers.
cancer_scores = np.sort(rehearsal_prob[train_y == 1])
allowed_misses = int(np.floor((1 - TARGET_CATCH_RATE) * len(cancer_scores)))
cutoff = float(cancer_scores[allowed_misses]) - 1e-9

rehearsal_caught = np.mean(rehearsal_prob[train_y == 1] > cutoff)
rehearsal_alarms = np.mean(rehearsal_prob[train_y == 0] > cutoff)
print("\nChoosing the cut-off on training patients only")
print(f"  chosen cut-off:              {cutoff:.3f}  (was 0.500)")
print(f"  rehearsal cancers caught:    {rehearsal_caught:.1%}")
print(f"  rehearsal false-alarm rate:  {rehearsal_alarms:.1%}")


# ---------------------------------------------------------------------------
# 5. Test on patients the model has never seen, with both cut-offs.
# ---------------------------------------------------------------------------
test_prob = predict_probability(test_x, weights, bias)
has_cancer = test_y == 1


def count_outcomes(threshold):
    said = test_prob > threshold
    return {
        "caught": int(np.sum(said & has_cancer)),
        "missed": int(np.sum(~said & has_cancer)),
        "false_alarm": int(np.sum(said & ~has_cancer)),
        "cleared": int(np.sum(~said & ~has_cancer)),
    }


before, after = count_outcomes(0.5), count_outcomes(cutoff)
n_cancer, n_healthy = int(has_cancer.sum()), int((~has_cancer).sum())

print(f"\nResults on {len(test_y)} unseen patients ({n_cancer} with cancer, {n_healthy} without)")
print(f"  {'':<18}{'cut-off 0.500':>15}{f'cut-off {cutoff:.3f}':>15}")
print(f"  {'cancers caught':<18}{before['caught']:>15}{after['caught']:>15}")
print(f"  {'cancers missed':<18}{before['missed']:>15}{after['missed']:>15}")
print(f"  {'false alarms':<18}{before['false_alarm']:>15}{after['false_alarm']:>15}")
acc_before = (before["caught"] + before["cleared"]) / len(test_y)
acc_after = (after["caught"] + after["cleared"]) / len(test_y)
print(f"  {'accuracy':<18}{acc_before:>15.1%}{acc_after:>15.1%}")

missed_scores = np.sort(test_prob[has_cancer & (test_prob <= 0.5)])
print("  model's cancer probability for the cancers missed at 0.5:", np.round(missed_scores, 3))

said_cancer = test_prob > 0.5  # used for the library comparison below
caught, missed = after["caught"], after["missed"]
false_alarm, correctly_cleared = after["false_alarm"], after["cleared"]
test_acc = acc_after


# ---------------------------------------------------------------------------
# 6. Check our work against scikit-learn, a library used in industry.
#    Same data, same penalty. If our from-scratch code is right, both should
#    arrive at nearly the same weights.
# ---------------------------------------------------------------------------
library_model = LogisticRegression(C=1.0, tol=1e-10, max_iter=100000).fit(train_x, train_y)
library_acc = library_model.score(test_x, test_y)
biggest_gap = np.abs(weights - library_model.coef_[0]).max()
agree = np.mean(library_model.predict(test_x) == said_cancer)

print("\nCheck against scikit-learn")
print(f"  its accuracy on unseen patients:  {library_acc:.1%}")
print(f"  patients where both models agree: {agree:.1%}")
print(f"  biggest difference in any weight: {biggest_gap:.5f}")


# ---------------------------------------------------------------------------
# 7. Draw the picture, once for a light page and once for a dark one.
# ---------------------------------------------------------------------------
settled = next(i for i, value in enumerate(loss_history) if value <= loss_history[-1] * 1.01)  # first step within 1% of the end
top = np.argsort(np.abs(weights))[-10:]  # the ten largest weights, largest last
toward = int(np.sum(weights[top] > 0))
reach = np.abs(weights[top]).max()
mistakes = [(f"cancers missed\nof {n_cancer}", before["missed"], after["missed"]),
            (f"false alarms\namong {n_healthy} healthy", before["false_alarm"], after["false_alarm"])]
most = max(max(was, now) for _, was, now in mistakes)

for t in look.modes():
    fig = plt.figure(figsize=(13, 8.2))
    first = look.header(fig, "00  Logistic regression from scratch", f"{after['caught']} of {n_cancer}",
                        [f"cancers caught among {len(test_y)} unseen patients,", f"at the price of {after['false_alarm']} false alarms"],
                        [f"{len(inputs)} real tumour samples", f"{inputs.shape[1]} measurements of each",
                         f"{len(train_y)} to train on, {len(test_y)} held back", f"cut-off {cutoff:.3f}, set on training data",
                         f"scikit-learn agrees on {agree:.0%} of patients"], t)
    panels = fig.add_gridspec(1, 3, width_ratios=[1.05, 0.9, 1.1], left=0.065, right=0.975, top=first, bottom=0.15, wspace=0.3)

    # The loss, step by step. The steps are squeezed so the fast start and the long flat end both show.
    ax = fig.add_subplot(panels[0])
    ax.plot(loss_history, color=t.ink, linewidth=1.8)
    ax.scatter([settled], [loss_history[settled]], s=70, color=t.accent, edgecolor=t.surface, linewidth=1.5, zorder=4)
    ax.annotate("", (settled, loss_history[settled]), textcoords="offset points", xytext=(0, 30),
                arrowprops=dict(arrowstyle="-", color=t.quiet, lw=0.8, shrinkA=0, shrinkB=7))
    ax.annotate("within 1% of\nwhere it ends", (settled, loss_history[settled]), textcoords="offset points", xytext=(0, 35),
                va="bottom", ha="center", fontsize=9.5, color=t.quiet, linespacing=1.4)
    ax.annotate(f"step {settled:,}", (settled, loss_history[settled]), textcoords="offset points", xytext=(0, 68), va="bottom", ha="center",
                fontsize=11, fontfamily=look.FIGURES, color=t.ink)
    ax.set_xscale("symlog", linthresh=1)
    ax.set_xlim(0, len(loss_history) - 1)
    ax.set_ylim(0, loss_history[0] * 1.08)
    ax.xaxis.set_major_formatter(lambda value, _: f"{value:,.0f}")
    ax.set_xlabel("Training step (each mark is ten times the last)")
    ax.set_ylabel("Loss (how wrong the guesses are)")
    look.figures(ax)
    look.title(ax, f"Fig 1  The loss over {len(loss_history) - 1:,} training steps",
               f"The loss falls from {loss_history[0]:.2f} to {loss_history[-1]:.2f},\nand has settled by step {settled:,}", t)

    # The two kinds of mistake on the unseen patients, at the default cut-off and at the chosen one.
    ax = fig.add_subplot(panels[1])
    for i, (_, was, now) in enumerate(mistakes):
        for x, value, colour in ((i - 0.17, was, t.mid), (i + 0.17, now, t.accent)):
            ax.bar(x, value, width=0.3, color=colour)
            ax.text(x, value + most * 0.025, f"{value}", ha="center", va="bottom", fontsize=12, fontfamily=look.FIGURES, color=t.ink)
    ax.set_xticks(range(len(mistakes)), [name for name, _, _ in mistakes])
    ax.set_xlim(-0.6, len(mistakes) - 0.4)
    ax.set_ylim(0, most * 1.2)
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
    ax.set_ylabel(f"Patients, of the {len(test_y)} held back")
    look.figures(ax)
    for label in ax.get_xticklabels():
        label.set_fontfamily(look.WORDS)
    look.title(ax, "Fig 2  What the lower cut-off trades",
               f"Missed cancers go from {before['missed']} to {after['missed']},\nfalse alarms from {before['false_alarm']} to {after['false_alarm']}", t,
               key=[(t.mid, "cut-off 0.500  "), (t.accent, f"cut-off {cutoff:.3f}")])

    # The ten measurements with the largest weights: the name sits above its bar.
    ax = fig.add_subplot(panels[2])
    ax.barh(range(len(top)), weights[top], color=[t.ink if weight > 0 else t.mid for weight in weights[top]], height=0.2)
    for i, index in enumerate(top):
        ax.text(0, i + 0.2, str(measurement_names[index]).capitalize(), va="bottom", fontsize=9.5, color=t.ink)
        side = 1 if weights[index] > 0 else -1
        ax.text(weights[index] + side * reach * 0.025, i, f"{weights[index]:.2f}", va="center", ha="left" if side > 0 else "right",
                fontsize=9.5, fontfamily=look.FIGURES, color=t.ink)
    ax.set_xlim(min(0, weights[top].min() * 1.2), reach * 1.18)
    ax.set_ylim(-0.45, len(top) - 0.2)
    ax.set_yticks([])
    ax.grid(False)
    ax.grid(axis="x", color=t.rule, lw=0.8)
    ax.set_xlabel("Weight (above zero points toward cancer)")
    look.figures(ax)
    look.title(ax, "Fig 3  The ten largest weights",
               f"{'All ten' if toward == len(top) else f'{toward} of the ten'} point toward cancer,\n"
               f"{str(measurement_names[top[-1]])} weighs most", t)

    look.footer(fig, "Source: real_data.py. Breast Cancer Wisconsin (Diagnostic) data, UCI Machine Learning Repository, loaded through scikit-learn.", t)
    look.save(fig, HERE / "result_real_data", t)
