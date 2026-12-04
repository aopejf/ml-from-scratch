"""
A neural network in pure NumPy, and a map of the hill it rolls down.

    python neural_net.py

Part 1 builds a small network with no ML library: the forward pass, the
backward pass (backpropagation, worked out by hand with matrices) and
gradient descent are all written here.

Part 2 draws the loss landscape. The network has 337 adjustable numbers, so
its loss is a surface in 337 dimensions, which nobody can draw. The trick:
record every position training passed through, find the two directions it
moved along most (PCA), and slice the landscape along just those two. Then
the path gradient descent took can be drawn on top.

It saves:
    result.png      the task, the loss curve, the landscape with the path on it
    landscape.gif   the 3D landscape, turning, with the path
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation, PillowWriter

here = Path(__file__).parent
rng = np.random.default_rng(0)

# ---------------------------------------------------------------------------
# The task: two spirals wound around each other. No straight line separates them.
# ---------------------------------------------------------------------------
def make_spirals(n_each, noise=0.08):
    distance = np.sqrt(rng.random(n_each)) * 1.0 + 0.1
    angle = distance * 2.6 * np.pi
    arm = np.c_[distance * np.cos(angle), distance * np.sin(angle)]
    points = np.r_[arm, -arm] + rng.normal(0, noise * 0.5, (2 * n_each, 2))
    return points, np.r_[np.zeros(n_each), np.ones(n_each)]


train_x, train_y = make_spirals(200)
test_x, test_y = make_spirals(200)

# ---------------------------------------------------------------------------
# Part 1: the network.
# All its weights live in one long list of numbers, so "where the network is
# on the landscape" is simply that list.
# ---------------------------------------------------------------------------
SIZES = [2, 16, 16, 1]  # 2 inputs -> 16 neurons -> 16 neurons -> 1 answer
SHAPES = [(a, b) for a, b in zip(SIZES, SIZES[1:])]
N_WEIGHTS = sum(a * b + b for a, b in SHAPES)


def unpack(weights):
    """Cut the long list back into a weight matrix and a bias list per layer."""
    layers, i = [], 0
    for a, b in SHAPES:
        layers.append((weights[i : i + a * b].reshape(a, b), weights[i + a * b : i + a * b + b]))
        i += a * b + b
    return layers


def starting_weights():
    return np.concatenate([np.r_[rng.normal(0, np.sqrt(1 / a), a * b), np.zeros(b)] for a, b in SHAPES])


def forward(weights, x):
    """Guess. Returns the prediction and what each layer put out on the way (needed for backprop)."""
    outputs = [x]
    layers = unpack(weights)
    for W, b in layers[:-1]:
        outputs.append(np.tanh(outputs[-1] @ W + b))
    W, b = layers[-1]
    prediction = 1 / (1 + np.exp(-(outputs[-1] @ W + b)[:, 0]))  # sigmoid, as in project 0
    return prediction, outputs


def loss_of(weights, x, y):
    """Score. Cross-entropy, as in project 0."""
    p = np.clip(forward(weights, x)[0], 1e-12, 1 - 1e-12)
    return -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))


def gradient(weights, x, y):
    """
    Work out the nudge: backpropagation.
    Start from the error at the output and pass the blame backwards, layer by layer.
    """
    prediction, outputs = forward(weights, x)
    layers = unpack(weights)
    blame = ((prediction - y) / len(y))[:, None]  # project 0's "prediction - truth"
    pieces = []
    for (W, b), layer_input in zip(reversed(layers), reversed(outputs)):
        pieces.append(np.r_[(layer_input.T @ blame).ravel(), blame.sum(axis=0)])
        blame = (blame @ W.T) * (1 - layer_input**2)  # pass blame back through tanh
    return np.concatenate(pieces[::-1])


def accuracy(weights, x, y):
    return np.mean((forward(weights, x)[0] > 0.5) == y)


# ----- check the hand-written backprop against brute force ------------------
weights = starting_weights()
analytic = gradient(weights, train_x, train_y)
numeric = np.zeros(N_WEIGHTS)
for i in range(N_WEIGHTS):
    bump = np.zeros(N_WEIGHTS)
    bump[i] = 1e-6
    numeric[i] = (loss_of(weights + bump, train_x, train_y) - loss_of(weights - bump, train_x, train_y)) / 2e-6
print(f"Network: {N_WEIGHTS} adjustable numbers")
print(f"Backprop check: largest difference from the brute-force gradient is {np.abs(analytic - numeric).max():.1e}\n")

# ----- train with plain gradient descent -----------------------------------
LEARNING_RATE = 1.0
STEPS = 20000
path, losses = [weights.copy()], [loss_of(weights, train_x, train_y)]
for step in range(1, STEPS + 1):
    weights = weights - LEARNING_RATE * gradient(weights, train_x, train_y)  # nudge
    path.append(weights.copy())
    losses.append(loss_of(weights, train_x, train_y))
    if step % 2500 == 0:
        print(f"step {step:6d}   loss {losses[-1]:.4f}   right on training points {accuracy(weights, train_x, train_y):.1%}")
path = np.array(path)
print(f"\nFinal: {accuracy(weights, train_x, train_y):.1%} on training points, {accuracy(weights, test_x, test_y):.1%} on new points")

# ---------------------------------------------------------------------------
# Part 2: the loss landscape.
# ---------------------------------------------------------------------------
# The two directions training moved along most, measured from where it ended.
moves = path - path[-1]
_, strength, directions = np.linalg.svd(moves[::20], full_matrices=False)
direction_1, direction_2 = directions[0], directions[1]
captured = (strength[:2] ** 2).sum() / (strength**2).sum()
print(f"\nThe 2D slice captures {captured:.1%} of the path's movement")

path_1, path_2 = moves @ direction_1, moves @ direction_2  # the path, seen in that slice
pad_1, pad_2 = 0.25 * np.ptp(path_1), 0.25 * np.ptp(path_2)
grid_1 = np.linspace(path_1.min() - pad_1, path_1.max() + pad_1, 70)
grid_2 = np.linspace(path_2.min() - pad_2, path_2.max() + pad_2, 70)
landscape = np.array([[loss_of(path[-1] + a * direction_1 + b * direction_2, train_x, train_y) for a in grid_1] for b in grid_2])
A, B = np.meshgrid(grid_1, grid_2)
# The path's true loss is not exactly the slice's loss (the path wanders slightly out of the slice),
# so for drawing, the path is laid on the surface.
path_on_surface = np.array([loss_of(path[-1] + a * direction_1 + b * direction_2, train_x, train_y) for a, b in zip(path_1[::50], path_2[::50])])

# ---------------------------------------------------------------------------
# Pictures: result.png for a light page, result_dark.png for a dark one.
# The look (colours, type) lives in ../_look/look.py and is shared by every project.
# ---------------------------------------------------------------------------
import sys

sys.path.insert(0, str(here.parent / "_look"))
import look
from matplotlib.colors import LinearSegmentedColormap, LogNorm

span = np.linspace(-1.3, 1.3, 300)
GX, GY = np.meshgrid(span, span)
guess = forward(weights, np.c_[GX.ravel(), GY.ravel()])[0].reshape(GX.shape)  # what the network says at every spot
right = accuracy(weights, test_x, test_y)
backprop_gap = np.abs(analytic - numeric).max()
levels = np.geomspace(landscape.min(), landscape.max(), 30)

for t in look.modes():
    fig = plt.figure(figsize=(13, 8.2))
    first = look.header(fig, "09  Neural network in pure NumPy", f"{right:.0%}",
                        [f"of {len(test_x)} new points put in the right spiral by a", "network written by hand, with no machine learning library"],
                        [f"{N_WEIGHTS} weights, two layers of {SIZES[1]}", f"{len(train_x)} made-up training points", f"{STEPS:,} gradient descent steps",
                         f"backprop check off by {backprop_gap:.1e}", f"the map holds {captured:.1%} of the path"], t)
    grid = fig.add_gridspec(1, 3, width_ratios=[3.6, 2.6, 5], left=0.05, right=0.975, top=first, bottom=0.15, wspace=0.22)

    # What it learned: the side of the line each new point falls on.
    ax = fig.add_subplot(grid[0])
    ax.contourf(GX, GY, guess, levels=[0, 0.5], colors=[t.pale], alpha=0.6)
    ax.contour(GX, GY, guess, levels=[0.5], colors=[t.accent], linewidths=1.4)
    ax.scatter(*test_x[test_y == 0].T, s=17, color=t.ink, edgecolor=t.surface, linewidth=0.6, zorder=3)
    ax.scatter(*test_x[test_y == 1].T, s=17, color=t.mid, edgecolor=t.surface, linewidth=0.6, zorder=3)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.grid(False)
    ax.spines["bottom"].set_visible(False)
    look.title(ax, "Fig 1  What it learned", f"It tells the two spirals apart:\n{right:.0%} right on points it never saw", t,
               key=[(t.ink, "spiral one"), (t.mid, "spiral two"), (t.accent, "the line it drew")])

    # Loss during training.
    ax = fig.add_subplot(grid[1])
    ax.semilogy(losses, color=t.ink, lw=1.2)
    ax.minorticks_off()
    ax.set_xlim(0, STEPS * 1.04)
    ax.set_xticks([0, STEPS // 2, STEPS], [f"{step:,}" for step in [0, STEPS // 2, STEPS]])
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:g}")
    ax.scatter([STEPS], [losses[-1]], s=22, color=t.ink, zorder=4)
    ax.annotate(f"{losses[-1]:.4f}", (STEPS, losses[-1]), xytext=(0, 9), textcoords="offset points", ha="right", va="bottom", fontsize=9.5, fontfamily=look.FIGURES, color=t.ink)
    ax.set_xlabel("Gradient descent step")
    ax.set_ylabel("Loss, each line ten times lower")
    look.figures(ax)
    look.title(ax, "Fig 2  Loss during training", f"Loss falls {losses[0] / losses[-1]:,.0f}-fold\nin {STEPS:,} steps", t)

    # The loss landscape from above, with the path gradient descent took.
    ax = fig.add_subplot(grid[2])
    full = LinearSegmentedColormap.from_list("full", [t.surface, t.ink])
    ramp = LinearSegmentedColormap.from_list("ramp", [full(0.0), full(0.78)])  # one hue, stopping short of solid ink so the path stays clear
    ax.contourf(A, B, landscape, levels=levels, cmap=ramp, norm=LogNorm(landscape.min(), landscape.max()))
    ax.contour(A, B, landscape, levels=levels[::3], colors=[t.surface], linewidths=0.4, alpha=0.5)
    ax.plot(path_1, path_2, color=t.accent, lw=1.8)
    ax.scatter(path_1[0], path_2[0], s=60, color=t.surface, edgecolor=t.accent, linewidth=1.6, zorder=4)
    ax.scatter(path_1[-1], path_2[-1], s=70, color=t.accent, edgecolor=t.surface, linewidth=1.2, zorder=4)
    for words, x, y in [("start", path_1[0], path_2[0]), (f"end, step {STEPS:,}", path_1[-1], path_2[-1])]:
        ax.annotate(words, (x, y), xytext=(0, 13), textcoords="offset points", ha="center", va="bottom", fontsize=9.5, color=t.ink,
                    bbox=dict(boxstyle="square,pad=0.25", fc=t.surface, ec="none"))
    ax.set_xticks([])
    ax.set_yticks([])
    ax.grid(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_xlabel("The direction training moved along most")
    ax.set_ylabel("The second most")
    look.title(ax, "Fig 3  The loss landscape from above", "Training leaves a high plateau, drops into a valley\nand follows its floor in one long curve", t,
               key=[(t.accent, "the path gradient descent took"), (ramp(0.85), "stronger tone = higher loss")])

    look.footer(fig, f"Source: neural_net.py. The points are two made-up spirals. The map is a flat slice through the loss surface of all {N_WEIGHTS} weights.", t)
    look.save(fig, here / "result", t)

matplotlib.rc_file_defaults()  # the animation below keeps matplotlib's usual look


def draw_3d(ax, turn=0):
    ax.plot_surface(A, B, np.log10(landscape), cmap="viridis", alpha=0.85, linewidth=0, rcount=70, ccount=70)
    ax.plot(path_1[::50], path_2[::50], np.log10(path_on_surface) + 0.03, color="#ff5a36", lw=2.5, zorder=10)
    ax.set_zlabel("loss (powers of 10)")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.view_init(elev=38, azim=-55 + turn)
    ax.set_box_aspect(None, zoom=0.85)  # leaves room for the axis label


fig = plt.figure(figsize=(6.4, 5.6))
ax = fig.add_subplot(projection="3d")
fig.subplots_adjust(left=0, right=0.95, bottom=0, top=1)


def frame(i):
    ax.clear()
    draw_3d(ax, turn=i * 4)


FuncAnimation(fig, frame, frames=90).save(here / "landscape.gif", writer=PillowWriter(fps=15), dpi=70)
print("Saved: result.png, landscape.gif")
