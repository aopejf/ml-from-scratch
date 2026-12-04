"""
Project 1: three optimizers from scratch.

An optimizer is the rule for "walking downhill" on the loss.
Here the loss is a simple landscape with two adjustable numbers (x and y):
a long, narrow valley. It is steep across the valley and nearly flat along it,
which is exactly the shape that makes plain gradient descent struggle.

All three walkers start at the same spot and get the same number of steps.
The lowest point of the valley is at (0, 0).
"""

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "_look"))
import look  # the colours and type every chart in this repository shares

STEEPNESS = 100.0  # how much steeper the valley walls are than the valley floor


def loss(p):
    """Height of the landscape at position p = (x, y)."""
    x, y = p
    return 0.5 * (x**2 + STEEPNESS * y**2)


def gradient(p):
    """The uphill direction at p. Walking against it goes downhill."""
    x, y = p
    return np.array([x, STEEPNESS * y])


# ---------------------------------------------------------------------------
# The three optimizers. Each takes a start point and returns every
# position it visited.
# ---------------------------------------------------------------------------
def gradient_descent(start, learning_rate, steps):
    """Plain version: take a small step straight downhill. Repeat."""
    p = np.array(start, dtype=float)
    path = [p.copy()]
    for _ in range(steps):
        p -= learning_rate * gradient(p)
        path.append(p.copy())
    return np.array(path)


def momentum(start, learning_rate, steps, memory=0.9):
    """
    Remembers where it was already heading, like a ball rolling.
    Side-to-side wobbles cancel out; steady progress along the valley builds up.
    """
    p = np.array(start, dtype=float)
    velocity = np.zeros(2)
    path = [p.copy()]
    for _ in range(steps):
        velocity = memory * velocity - learning_rate * gradient(p)
        p += velocity
        path.append(p.copy())
    return np.array(path)


def adam(start, learning_rate, steps, beta1=0.9, beta2=0.999, eps=1e-8):
    """
    Keeps two running averages: of the gradient (which way, on average)
    and of its square (how big it usually is). Dividing one by the other
    gives every direction its own step size: careful on the steep walls,
    bold along the flat floor.
    """
    p = np.array(start, dtype=float)
    avg_grad = np.zeros(2)
    avg_sq_grad = np.zeros(2)
    path = [p.copy()]
    for t in range(1, steps + 1):
        g = gradient(p)
        avg_grad = beta1 * avg_grad + (1 - beta1) * g
        avg_sq_grad = beta2 * avg_sq_grad + (1 - beta2) * g**2
        # The averages start at zero, so early on they read too small. Correct for that.
        corrected_grad = avg_grad / (1 - beta1**t)
        corrected_sq = avg_sq_grad / (1 - beta2**t)
        p -= learning_rate * corrected_grad / (np.sqrt(corrected_sq) + eps)
        path.append(p.copy())
    return np.array(path)


# ---------------------------------------------------------------------------
# Race them.
# ---------------------------------------------------------------------------
START = (-9.0, 2.0)
STEPS = 60

runs = {
    "Gradient descent": gradient_descent(START, 0.018, STEPS),
    "Momentum": momentum(START, 0.03, STEPS, memory=0.8),
    "Adam": adam(START, 0.8, STEPS),
}

print(f"All start at {START}, loss {loss(START):.2f}. Lowest possible loss is 0.\n")
print(f"{'optimizer':<18}{'loss after 20':>15}{'loss after 60':>15}")
for name, path in runs.items():
    print(f"{name:<18}{loss(path[20]):>15.4f}{loss(path[-1]):>15.6f}")

# What "training explodes" means: same plain gradient descent, step size too big.
exploded = gradient_descent(START, 0.021, 12)
print("\nGradient descent with the step size too big (0.021 instead of 0.018):")
print("  loss every 3 steps:", "  ".join(f"{loss(p):.0f}" for p in exploded[::3]))


# ---------------------------------------------------------------------------
# Draw the picture, once for a light page and once for a dark one.
# ---------------------------------------------------------------------------
gx, gy = np.meshgrid(np.linspace(-10, 3, 300), np.linspace(-4.5, 4.5, 300))
heights = loss((gx, gy))
losses = {name: [loss(p) for p in path] for name, path in runs.items()}
ends = {name: values[-1] for name, values in losses.items()}
away = {name: float(np.hypot(*path[-1])) for name, path in runs.items()}  # how far from the lowest point each walk ends

# The step from which each of the other two stays lower than plain gradient descent ever gets.
plain = "Gradient descent"
as_low = {name: max(i for i, value in enumerate(values) if value >= ends[plain]) + 1 for name, values in losses.items() if name != plain}
quickest = min(as_low, key=as_low.get)
in_words = {name: name if name == "Adam" else name.lower() for name in runs}  # mid-sentence, only Adam keeps its capital

for t in look.modes():
    colours = dict(zip(runs, t.series))  # the same colour for each optimizer in every picture of this project
    fig = plt.figure(figsize=(13, 8.2))
    first = look.header(fig, "01  Optimizers from scratch", f"{as_low[quickest]}",
                        [f"steps until {in_words[quickest]} stays lower in the valley", f"than plain gradient descent gets in {STEPS}"],
                        ["a made-up valley, not real data", f"{STEEPNESS:.0f} times steeper across than along",
                         f"every walk starts at {START}", f"{STEPS} steps each", "each with its own step size"], t)
    panels = fig.add_gridspec(1, 2, width_ratios=[1.5, 1], left=0.065, right=0.975, top=first, bottom=0.15, wspace=0.2)

    # The three walks, seen from above. The greyer the ground, the higher it is.
    ax = fig.add_subplot(panels[0])
    ramp = LinearSegmentedColormap.from_list("ramp", [t.surface, t.pale])
    ax.contourf(gx, gy, heights, levels=14, cmap=ramp, antialiased=False, zorder=0)
    for name in reversed(runs):  # plain gradient descent last, so its short walk is not hidden
        path = runs[name]
        ax.plot(path[:, 0], path[:, 1], "-o", color=colours[name], markersize=2.6, linewidth=1.3)
    ax.scatter(*START, s=60, color=t.ink, edgecolor=t.surface, linewidth=1.2, zorder=5)
    ax.annotate("start", START, textcoords="offset points", xytext=(-9, 0), ha="right", va="center", fontsize=10, color=t.ink)
    ax.scatter(0, 0, s=70, marker="x", color=t.ink, linewidth=2, zorder=5)
    ax.annotate("lowest point", (0, 0), textcoords="offset points", xytext=(0, -78), ha="center", va="top", fontsize=10, color=t.ink,
                arrowprops=dict(arrowstyle="-", color=t.quiet, lw=0.8, shrinkA=2, shrinkB=8))
    ax.grid(False)
    ax.set_xlim(-10, 3)
    ax.set_ylim(-4.5, 4.5)
    ax.set_xlabel("x, along the valley")
    ax.set_ylabel("y, across the valley")
    look.figures(ax)
    look.title(ax, "Fig 1  Three walks down the same valley, seen from above",
               f"Gradient descent ends {away[plain]:.1f} short of the lowest point,\n"
               f"momentum and Adam end within {max(distance for name, distance in away.items() if name != plain):.1f} of it", t,
               key=[(colours[name], in_words[name]) for name in runs] + [(t.pale, "greyer ground is higher")])

    # The height of each walker, step by step.
    ax = fig.add_subplot(panels[1])
    for name, values in losses.items():
        ax.plot(values, color=colours[name], linewidth=1.8)
        ax.text(STEPS + 1.5, values[-1], f"{values[-1]:.2g}", va="center", fontsize=10, fontfamily=look.FIGURES, color=t.ink)
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(lambda value, _: f"{value:,g}")
    ax.minorticks_off()
    ax.set_xlim(0, STEPS + 12)
    ax.set_xticks(range(0, STEPS + 1, 10))
    ax.set_xlabel("Step")
    ax.set_ylabel("Loss (each line is ten times lower)")
    look.figures(ax)
    look.title(ax, "Fig 2  The loss at each step",
               f"After {STEPS} steps gradient descent is at {ends[plain]:.1f},\nmomentum at {ends['Momentum']:.4f} and Adam at {ends['Adam']:.2f}", t)

    look.footer(fig, f"Source: optimizers.py. The valley is the formula 0.5 * (x^2 + {STEEPNESS:.0f} * y^2). All three start at a loss of {loss(START):.1f}.", t)
    look.save(fig, HERE / "result", t)
