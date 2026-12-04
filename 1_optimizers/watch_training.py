"""
Watch three optimizers learn, live.

Three copies of the tumour classifier from project 0 start out identical,
knowing nothing. Each one is trained by a different optimizer from optim.py,
all with the same step size. The window updates after every training step.

    python watch_training.py          opens a live window
    python watch_training.py --save   writes training.gif instead

What you see:
  Left   The loss for each optimizer, falling as it learns.
  Right  One row per optimizer. Every dot is a patient the model never
         trained on, placed at the model's "chance of cancer" for them.
         Everyone starts at 50%. Learning pulls the red dots (cancer)
         right and the green dots (no cancer) left.
"""

import sys
from pathlib import Path

import matplotlib

SAVE = "--save" in sys.argv
if SAVE:
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
import numpy as np
from matplotlib.animation import FuncAnimation, PillowWriter
from sklearn.datasets import load_breast_cancer

from optim import Adam, GradientDescent, Momentum

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "_look"))
import look  # the colours and type every chart in this repository shares; used for the still picture at the end

STEPS = 150
LEARNING_RATE = 0.05  # the same for all three, so the comparison is fair


# ---------------------------------------------------------------------------
# Data: the same patients, split and scaling as project 0.
# ---------------------------------------------------------------------------
rng = np.random.default_rng(0)
data = load_breast_cancer()
inputs, is_cancer = data.data, (data.target == 0).astype(float)
order = rng.permutation(len(inputs))
inputs, is_cancer = inputs[order], is_cancer[order]
n_train = int(0.8 * len(inputs))
train_x, test_x = inputs[:n_train], inputs[n_train:]
train_y, test_y = is_cancer[:n_train], is_cancer[n_train:]
mean, spread = train_x.mean(axis=0), train_x.std(axis=0)
train_x, test_x = (train_x - mean) / spread, (test_x - mean) / spread
PENALTY = 1.0 / n_train


def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-z))


# ---------------------------------------------------------------------------
# One learner = one model + the optimizer training it.
# ---------------------------------------------------------------------------
class Learner:
    def __init__(self, name, optimizer, color):
        self.name, self.optimizer, self.color = name, optimizer, color
        self.weights = np.zeros(train_x.shape[1])
        self.bias = np.zeros(1)
        self.losses = []
        self.record()

    def record(self):
        p = sigmoid(train_x @ self.weights + self.bias)
        wrongness = -np.mean(train_y * np.log(p + 1e-12) + (1 - train_y) * np.log(1 - p + 1e-12))
        self.losses.append(wrongness + 0.5 * PENALTY * np.sum(self.weights**2))

    def train_one_step(self):
        p = sigmoid(train_x @ self.weights + self.bias)  # guess
        error = p - train_y  # prediction minus truth
        grads = [train_x.T @ error / n_train + PENALTY * self.weights, np.array([error.mean()])]
        self.optimizer.step([self.weights, self.bias], grads)  # nudge
        self.record()  # score

    def test_probabilities(self):
        return sigmoid(test_x @ self.weights + self.bias)


learners = [
    Learner("Gradient descent", GradientDescent(LEARNING_RATE), "#c62828"),
    Learner("Momentum", Momentum(LEARNING_RATE), "#2a6fdb"),
    Learner("Adam", Adam(LEARNING_RATE), "#1a7f37"),
]


# ---------------------------------------------------------------------------
# The picture.
# ---------------------------------------------------------------------------
fig = plt.figure(figsize=(13, 6.5))
grid = fig.add_gridspec(3, 2, width_ratios=[1, 1.15], hspace=0.75, wspace=0.18)

loss_ax = fig.add_subplot(grid[:, 0])
loss_ax.set_xlim(0, STEPS)
loss_ax.set_ylim(0.05, 0.8)
loss_ax.set_yscale("log")
loss_ax.set_yticks([0.05, 0.1, 0.2, 0.4, 0.7], ["0.05", "0.1", "0.2", "0.4", "0.7"])
loss_ax.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
loss_ax.set_xlabel("training step")
loss_ax.set_ylabel("loss (how wrong), lower is better")
loss_lines = {L.name: loss_ax.plot([], [], color=L.color, linewidth=2.5, label=L.name)[0] for L in learners}
loss_ax.legend(loc="upper right")

has_cancer = test_y == 1
jitter = rng.uniform(-0.35, 0.35, len(test_y))  # spreads dots vertically so they don't overlap
dot_colors = np.where(has_cancer, "#c62828", "#1a7f37")
strips = {}
for row, L in enumerate(learners):
    ax = fig.add_subplot(grid[row, 1])
    ax.set_xlim(-0.03, 1.03)
    ax.set_ylim(-0.6, 0.6)
    ax.set_yticks([])
    ax.axvline(0.5, color="black", linestyle="--", linewidth=1)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1], ["0%", "25%", "50%", "75%", "100%"])
    dots = ax.scatter(np.full(len(test_y), 0.5), jitter, c=dot_colors, s=22, alpha=0.75, edgecolor="white", linewidth=0.4)
    strips[L.name] = (ax, dots)
strips[learners[-1].name][0].set_xlabel("model's chance of cancer for each unseen patient   (red = really cancer, green = not)")


def draw(frame):
    step = min(frame, STEPS)
    for L in learners:
        while len(L.losses) <= step:  # train live, one step per frame
            L.train_one_step()
        loss_lines[L.name].set_data(range(len(L.losses)), L.losses)

        prob = L.test_probabilities()
        ax, dots = strips[L.name]
        dots.set_offsets(np.column_stack([prob, jitter]))
        missed = int(np.sum((prob <= 0.5) & has_cancer))
        false_alarms = int(np.sum((prob > 0.5) & ~has_cancer))
        ax.set_title(
            f"{L.name}:  loss {L.losses[-1]:.3f}   cancers missed {missed}   false alarms {false_alarms}",
            color=L.color,
            fontsize=11,
            loc="left",
        )
    loss_ax.set_title(f"Step {step} of {STEPS}   (same step size for all three)")


HOLD = 25  # extra frames at the end so the final state stays on screen
animation = FuncAnimation(fig, draw, frames=STEPS + 1 + HOLD, interval=70, repeat=False)

if SAVE:
    out = Path(__file__).with_name("training.gif")
    animation.save(out, writer=PillowWriter(fps=15), dpi=80)
    print(f"Saved animation: {out.name}")
    print(f"\n{'after 150 steps':<18}{'loss':>8}")
    for L in learners:
        print(f"{L.name:<18}{L.losses[STEPS]:>8.4f}")

    # The state after the last step as a still picture, in the repository's shared look: light page, then dark.
    final = {L.name: L.losses[STEPS] for L in learners}
    plain, best = learners[0], min(learners, key=lambda L: L.losses[STEPS])
    there_by = {L.name: next(i for i, value in enumerate(L.losses) if value <= final[plain.name]) for L in learners[1:]}
    chances = {L.name: L.test_probabilities() for L in learners}
    missed = {name: int(np.sum((prob <= 0.5) & has_cancer)) for name, prob in chances.items()}
    alarms = {name: int(np.sum((prob > 0.5) & ~has_cancer)) for name, prob in chances.items()}
    in_words = {L.name: L.name if L.name == "Adam" else L.name.lower() for L in learners}  # mid-sentence, only Adam keeps its capital

    for t in look.modes():
        colours = {L.name: colour for L, colour in zip(learners, t.series)}  # the same colour for each optimizer as in result.png
        picture = plt.figure(figsize=(13, 8.2))
        first = look.header(picture, "01  Optimizers from scratch", f"{final[best.name]:.3f}",
                            [f"loss for {best.name} after {STEPS} steps on the tumour data,", f"against {final[plain.name]:.3f} for plain gradient descent"],
                            [f"{len(inputs)} real tumour samples", f"{n_train} to train on, {len(test_y)} held back",
                             "three identical models", f"same step size for all, {LEARNING_RATE}", f"{STEPS} steps each"], t)
        panels = picture.add_gridspec(1, 2, width_ratios=[1, 1.25], left=0.065, right=0.975, top=first, bottom=0.15, wspace=0.15)

        # The loss of each model, step by step.
        ax = picture.add_subplot(panels[0])
        for L in learners:
            ax.plot(L.losses[: STEPS + 1], color=colours[L.name], linewidth=1.8)
        ax.set_yscale("log")
        ax.set_yticks([0.05, 0.1, 0.2, 0.4, 0.7], ["0.05", "0.1", "0.2", "0.4", "0.7"])
        ax.minorticks_off()
        ax.set_xlim(0, STEPS)
        ax.set_ylim(0.05, 0.8)
        ax.set_xlabel("Training step")
        ax.set_ylabel("Loss (how wrong the guesses are)")
        look.figures(ax)
        look.title(ax, f"Fig 1  The loss over {STEPS} training steps",
                   f"Gradient descent ends at {final[plain.name]:.3f}. Momentum is\n"
                   f"there by step {there_by['Momentum']}, Adam by step {there_by['Adam']}", t,
                   key=[(colours[L.name], in_words[L.name]) for L in learners])

        # One row per optimizer. Every dot is a patient the model never trained on, placed at its chance of cancer for them.
        rows = panels[1].subgridspec(len(learners), 1, hspace=0.12)
        for row, L in enumerate(learners):
            ax = picture.add_subplot(rows[row])
            ax.plot([0.5, 0.5], [-0.5, 0.45], color=t.quiet, linewidth=0.8, linestyle=(0, (2, 3)), zorder=1)  # stops below the row's label
            for group, colour in ((~has_cancer, t.mid), (has_cancer, t.ink)):
                ax.scatter(chances[L.name][group], jitter[group], s=24, color=colour, edgecolor=t.surface, linewidth=0.5, zorder=3)
            ax.annotate("■", (0, 1), xycoords="axes fraction", xytext=(0, -3), textcoords="offset points", fontsize=9, color=colours[L.name],
                        ha="left", va="top", fontfamily="DejaVu Sans")
            ax.annotate(L.name, (0, 1), xycoords="axes fraction", xytext=(13, -2), textcoords="offset points", fontsize=10.5, color=t.ink,
                        ha="left", va="top")
            ax.annotate(f"loss {final[L.name]:.3f}, cancers missed {missed[L.name]}, false alarms {alarms[L.name]}", (1, 1),
                        xycoords="axes fraction", xytext=(0, -3), textcoords="offset points", fontsize=9.5, fontfamily=look.FIGURES,
                        color=t.quiet, ha="right", va="top")
            ax.set_xlim(-0.03, 1.03)
            ax.set_ylim(-0.5, 1.0)  # the dots sit in the lower part, the row's label above them
            ax.set_yticks([])
            ax.grid(False)
            ax.set_xticks([0, 0.25, 0.5, 0.75, 1], ["0%", "25%", "50%", "75%", "100%"])
            if row < len(learners) - 1:
                ax.tick_params(labelbottom=False)
            look.figures(ax)
            if row == 0:
                look.title(ax, f"Fig 2  The {len(test_y)} patients held back, after step {STEPS}",
                           f"Lower loss is not fewer mistakes. Gradient descent misses\n{missed[plain.name]} cancers at the 50% line, "
                           + " and ".join(f"{in_words[L.name]} {missed[L.name]}" for L in learners[1:]), t,
                           key=[(t.ink, "has cancer"), (t.mid, "does not")])
        ax.set_xlabel("The model's chance of cancer for each patient. Right of the dashed line it says cancer")

        look.footer(picture, "Source: watch_training.py, the last frame of training.gif. Breast Cancer Wisconsin (Diagnostic) data, loaded through scikit-learn.", t)
        look.save(picture, HERE / "training_final", t)
else:
    plt.show()
