"""
Project 0: logistic regression from zero.

The job: predict whether a student passes (1) or fails (0) an exam
from two numbers: hours studied and hours slept.

No machine-learning library is used. Only NumPy (for arithmetic on lists
of numbers) and Matplotlib (for the picture at the end).
"""

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # draw to a file instead of opening a window
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "_look"))
import look  # the colours and type every chart in this repository shares

rng = np.random.default_rng(0)  # fixed seed, so every run gives the same result


# ---------------------------------------------------------------------------
# 1. Make some data.
#    400 pretend students. Students who study and sleep more tend to pass,
#    with some randomness so the two groups overlap a little, like real life.
# ---------------------------------------------------------------------------
n_students = 400
hours_studied = rng.uniform(0, 10, n_students)
hours_slept = rng.uniform(3, 10, n_students)

hidden_score = 1.2 * hours_studied + 0.8 * hours_slept - 11 + rng.normal(0, 1.5, n_students)
passed = (hidden_score > 0).astype(float)  # 1.0 = pass, 0.0 = fail

inputs = np.column_stack([hours_studied, hours_slept])  # one row per student

# Hold back 100 students the model never trains on, to test it honestly.
train_x, test_x = inputs[:300], inputs[300:]
train_y, test_y = passed[:300], passed[300:]

# Put both inputs on the same scale (centred on 0, similar spread).
# This makes learning smoother. The scale is measured on training data only.
mean, spread = train_x.mean(axis=0), train_x.std(axis=0)
train_x = (train_x - mean) / spread
test_x = (test_x - mean) / spread


# ---------------------------------------------------------------------------
# 2. The model.
# ---------------------------------------------------------------------------
def sigmoid(z):
    """Squash any number into the range 0 to 1, so it can be read as a probability."""
    return 1.0 / (1.0 + np.exp(-z))


def predict_probability(x, weights, bias):
    """Weighted sum of the inputs, then squash. Returns 'chance of passing'."""
    return sigmoid(x @ weights + bias)


def cross_entropy(probability, truth):
    """
    How wrong are we? This is the loss.
    Being confidently wrong (saying 99% pass for a student who failed)
    is punished far more than being unsure.
    """
    eps = 1e-12  # avoids log(0)
    return -np.mean(truth * np.log(probability + eps) + (1 - truth) * np.log(1 - probability + eps))


def gradients(x, probability, truth):
    """
    Which way should each weight move to reduce the loss?
    After all the calculus, the answer is just (prediction - truth),
    multiplied by the input and averaged over the students.
    """
    error = probability - truth
    return x.T @ error / len(truth), error.mean()


# ---------------------------------------------------------------------------
# 3. Check the famous shortcut.
#    Compare the "prediction minus truth" formula against a brute-force
#    measurement: nudge a weight a tiny bit and see how much the loss moves.
# ---------------------------------------------------------------------------
check_w, check_b = rng.normal(size=2), 0.3
formula_grad, _ = gradients(train_x, predict_probability(train_x, check_w, check_b), train_y)

measured_grad = np.zeros(2)
tiny = 1e-6
for i in range(2):
    up, down = check_w.copy(), check_w.copy()
    up[i] += tiny
    down[i] -= tiny
    loss_up = cross_entropy(predict_probability(train_x, up, check_b), train_y)
    loss_down = cross_entropy(predict_probability(train_x, down, check_b), train_y)
    measured_grad[i] = (loss_up - loss_down) / (2 * tiny)

print("Gradient check")
print("  formula (prediction - truth):", np.round(formula_grad, 6))
print("  measured by nudging:         ", np.round(measured_grad, 6))
print("  biggest difference:          ", f"{np.abs(formula_grad - measured_grad).max():.2e}")


# ---------------------------------------------------------------------------
# 4. Train: guess, score, nudge, repeat.
# ---------------------------------------------------------------------------
weights = np.zeros(2)  # start knowing nothing
bias = 0.0
learning_rate = 0.5  # how big each nudge is
steps = 500
loss_history = []

print("\nTraining")
for step in range(steps + 1):
    probability = predict_probability(train_x, weights, bias)  # guess
    loss = cross_entropy(probability, train_y)  # score
    loss_history.append(loss)
    grad_w, grad_b = gradients(train_x, probability, train_y)  # which way is downhill
    weights -= learning_rate * grad_w  # nudge
    bias -= learning_rate * grad_b
    if step % 100 == 0:
        print(f"  step {step:3d}   loss {loss:.4f}")


# ---------------------------------------------------------------------------
# 5. Test on the 100 students the model has never seen.
#    Above 0.5 we say "pass", below we say "fail".
# ---------------------------------------------------------------------------
def accuracy(x, y):
    return np.mean((predict_probability(x, weights, bias) > 0.5) == y)


print("\nResults")
print(f"  accuracy on training students: {accuracy(train_x, train_y):.1%}")
print(f"  accuracy on unseen students:   {accuracy(test_x, test_y):.1%}")


# ---------------------------------------------------------------------------
# 6. Draw the picture, once for a light page and once for a dark one.
# ---------------------------------------------------------------------------
# The model's predicted chance of passing, over every mix of study and sleep.
grid_s, grid_z = np.meshgrid(np.linspace(-0.2, 10.2, 200), np.linspace(2.8, 10.2, 200))  # a little past the data, so no dot is cut
grid = (np.column_stack([grid_s.ravel(), grid_z.ravel()]) - mean) / spread
grid_prob = predict_probability(grid, weights, bias).reshape(grid_s.shape)
raw_test = inputs[300:]

wrong = int(np.sum((predict_probability(test_x, weights, bias) > 0.5) != test_y))
fall = loss_history[0] - loss_history[-1]
mostly_done = next(i for i, value in enumerate(loss_history) if value <= loss_history[-1] + 0.1 * fall)

for t in look.modes():
    fig = plt.figure(figsize=(13, 8.2))
    first = look.header(fig, "00  Logistic regression from scratch", f"{accuracy(test_x, test_y):.0%}",
                        ["of students the model never saw are called right,", "pass or fail, from hours studied and hours slept"],
                        [f"{n_students} made-up students", f"{len(train_y)} to train on, {len(test_y)} held back",
                         "2 inputs, 3 numbers learned", f"{steps} steps of gradient descent", "NumPy only, no ML library"], t)
    panels = fig.add_gridspec(1, 2, width_ratios=[1, 1.45], left=0.065, right=0.975, top=first, bottom=0.15, wspace=0.17)

    # The loss, step by step.
    ax = fig.add_subplot(panels[0])
    ax.plot(loss_history, color=t.ink, linewidth=1.8)
    ax.scatter([mostly_done], [loss_history[mostly_done]], s=70, color=t.accent, edgecolor=t.surface, linewidth=1.5, zorder=4)
    ax.annotate(f"step {mostly_done}", (mostly_done, loss_history[mostly_done]), textcoords="offset points", xytext=(42, 34), va="center",
                fontsize=11, fontfamily=look.FIGURES, color=t.ink,
                arrowprops=dict(arrowstyle="-", color=t.quiet, lw=0.8, shrinkA=2, shrinkB=6))
    ax.annotate("nine tenths of\nthe fall is done", (mostly_done, loss_history[mostly_done]), textcoords="offset points", xytext=(42, 24),
                va="top", fontsize=9.5, color=t.quiet, linespacing=1.4)
    ax.set_xlim(-8, steps)
    ax.set_ylim(0, loss_history[0] * 1.08)
    ax.set_xlabel("Training step")
    ax.set_ylabel("Loss (how wrong the guesses are)")
    look.figures(ax)
    look.title(ax, f"Fig 1  The loss over {steps} training steps",
               f"The loss falls from {loss_history[0]:.2f} to {loss_history[-1]:.2f},\nmost of it in the first {mostly_done} steps", t)

    # The students held back, on the model's map of who passes.
    ax = fig.add_subplot(panels[1])
    ramp = LinearSegmentedColormap.from_list("ramp", [t.surface, t.pale])
    ax.contourf(grid_s, grid_z, grid_prob, levels=np.linspace(0, 1, 11), cmap=ramp, antialiased=False, zorder=0)
    ax.contour(grid_s, grid_z, grid_prob, levels=[0.5], colors=[t.ink], linewidths=1.6)
    ax.scatter(*raw_test[test_y == 1].T, s=44, color=t.ink, edgecolor=t.surface, linewidth=1, zorder=3)
    ax.scatter(*raw_test[test_y == 0].T, s=44, color=t.accent, edgecolor=t.surface, linewidth=1, zorder=3)
    ax.grid(False)
    ax.set_xlim(-0.2, 10.2)
    ax.set_ylim(2.8, 10.2)
    ax.set_xlabel("Hours studied")
    ax.set_ylabel("Hours slept")
    look.figures(ax)
    look.title(ax, f"Fig 2  The {len(test_y)} students held back",
               f"One straight line splits pass from fail,\nand puts {wrong} of the {len(test_y)} unseen students on the wrong side", t,
               key=[(t.ink, "passed"), (t.accent, "failed"), (t.pale, "shaded where the model says pass, line at 50/50")])

    look.footer(fig, "Source: logistic_regression.py. The students are invented by a formula with noise, so the two groups overlap.", t)
    look.save(fig, HERE / "result", t)
