"""
The front page's index: every project's headline result in one picture, light and dark.

    python _look/cover.py        writes cover.png and cover_dark.png in the repository root

Each number is copied from the root README, which is where the result is stated and linked to its project.
tests/test_look.py checks that every one of them is still in the README, so the two cannot drift apart.
"""

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

import look

ROOT = Path(__file__).resolve().parent.parent

# (number, name, two lines on what the number is, one of the seven to start with, words the README must contain)
PROJECTS = [
    ("97.4%", "Logistic regression", ["of unseen patients called right,", "the same as scikit-learn"], False, "97.4% on unseen patients"),
    ("30 steps", "Optimizers", ["for momentum and Adam to beat", "plain descent's 150 steps"], False, "reach in 30 steps"),
    ("97%", "Autograd", ["for a small network where", "one neuron scores 89%"], False, "a small network scores 97% where one neuron scores 89%"),
    ("1.65", "Mini GPT", ["loss on unseen Shakespeare,", "down from 4.27"], False, "Loss 4.27 to 1.65"),
    ("100 of 100", "Diffusion", ["requested digits readable,", "none copied"], True, "100 of 100 requested digits readable, none copied"),
    ("1.95", "Story GPT", ["loss on unseen stories, from 8.49,", "after one night on a laptop"], True, "Loss 8.49 to 1.95"),
    ("75%", "Membership churn", ["of its picks really left,", "against 26% at random"], True, "75% of its picks really left, against 26% at random"),
    ("0.51%", "Wave equation", ["from the textbook frequencies", "of a drum skin, at most"], False, "within 0.51% of the textbook frequencies"),
    ("15.5%", "Portfolio dashboard", ["volatility for an equal mix,", "against a 23.9% average"], False, "15.5% volatility against a 23.9% average"),
    ("100%", "Neural net in NumPy", ["on new points, with every", "gradient written by hand"], False, "100% on new points"),
    ("4 of 4", "Car wash finance", ["planted problems found,", "with no false alarms"], True, "Found all four problems planted"),
    ("$293", "Company valuation", ["a share from forecast cash,", "against a price of $1,098"], True, "$293 a share against a price of $1,098"),
    ("0.768", "Loan default", ["AUC on my own engine, against", "0.772 for gradient boosting"], True, "AUC 0.768 against 0.772 for gradient boosting"),
    ("32%", "Options pricer", ["of the market's volatility smile", "explained by diffusion futures"], True, "diffusion futures explain 32% of the market's volatility smile"),
    ("$18,108", "Revenue protection SQL", ["of planted leaks found to the", "cent, nobody wrongly flagged"], False, "$18,108 in four months"),
    ("$825,000", "SBA underwriting", ["offered on a request", "for $1,000,000"], False, "Offers $825,000 instead"),
    ("0 of 25,977", "OpenGate", ["till events lost when the", "primary database was killed"], False, "0 of 25,977 events lost"),
]

ACROSS, CELL, GAP = 5, 1.42, 0.13  # cells in a row, a cell's height in inches, the gap between columns as a share of a cell


def draw(t):
    rows = -(-len(PROJECTS) // ACROSS)
    high = 1.88 + 0.45 + rows * CELL + 0.2
    fig = plt.figure(figsize=(13, high))
    left, right = 0.05, 0.975
    look.header(fig, "ML from scratch  Index of results", str(len(PROJECTS)),
                ["projects, from a single neuron to a language model", "you can type into, each with a measured result"],
                ["10 machine learning", "5 finance", "1 SQL", "1 cloud design", "trained on a laptop processor"], t, left, right)

    wide = (right - left) / (ACROSS + (ACROSS - 1) * GAP)

    def down(inches):
        return 1 - inches / high

    for i, (number, name, words, first, _) in enumerate(PROJECTS):
        x = left + (i % ACROSS) * wide * (1 + GAP)
        top = 1.88 + 0.45 + (i // ACROSS) * CELL
        fig.add_artist(Line2D([x, x + wide], [down(top), down(top)], color=t.ink, linewidth=0.8))
        fig.text(x, down(top + 0.2), "■", fontsize=7.5, color=t.accent if first else t.mid, va="center", fontfamily="DejaVu Sans")
        fig.text(x + 0.013, down(top + 0.2), f"{i:02d}  {name}".upper(), fontfamily=look.FIGURES, fontsize=8.5, color=t.quiet, va="center")
        fig.text(x, down(top + 0.4), number, fontsize=27, color=t.ink, va="top")
        for k, line in enumerate(words):
            fig.text(x, down(top + 0.92 + k * 0.19), line, fontsize=10, color=t.quiet, va="top")

    # The cells left over at the end of the last row hold the key.
    spare = len(PROJECTS) % ACROSS
    if spare:
        x = left + spare * wide * (1 + GAP)
        top = 1.88 + 0.45 + (rows - 1) * CELL
        fig.add_artist(Line2D([x, right], [down(top), down(top)], color=t.rule, linewidth=0.8))
        for k, (colour, line) in enumerate([(t.accent, "the seven to start with"), (t.mid, "the other ten")]):
            fig.text(x, down(top + 0.2 + k * 0.22), "■", fontsize=7.5, color=colour, va="center", fontfamily="DejaVu Sans")
            fig.text(x + 0.013, down(top + 0.2 + k * 0.22), line.upper(), fontfamily=look.FIGURES, fontsize=8.5, color=t.quiet, va="center")
        for k, line in enumerate(["Each number is measured by that project's own code", "and stated, with what the project cannot do, in its README."]):
            fig.text(x, down(top + 0.92 + k * 0.19), line, fontsize=10, color=t.quiet, va="top")
    return fig


if __name__ == "__main__":
    for t in look.modes():
        look.save(draw(t), ROOT / "cover", t)
