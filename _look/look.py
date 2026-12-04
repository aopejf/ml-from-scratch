"""
One look for every chart in this repository, drawn twice: for a light page and for a dark one.

    import look

    for t in look.modes():                  # light first, then dark
        fig = plt.figure(figsize=(13, 12))
        ...                                 # draw with t.ink, t.accent, t.mid and the helpers below
        look.save(fig, HERE / "result", t)  # result.png and result_dark.png

The README shows whichever matches the reader's GitHub theme. The backgrounds are GitHub's own page colours, so a
chart sits on the page with no box around it.

The rules, so the charts read as one set:
- Black, white and greys carry the data. Orange (`accent`) marks the finding and nothing else.
- When a chart needs to tell series apart, it takes `series` in order: orange, blue, green. Never a fourth.
- Words are set in Bahnschrift (a DIN face). Figures on the axes and the small labels are set in Consolas.
- The colours pass a colour-blind separation check in both versions (see tests/test_look.py).
"""

from types import SimpleNamespace

import matplotlib
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.transforms import offset_copy

WORDS = ["Bahnschrift", "DejaVu Sans"]
FIGURES = ["Consolas", "DejaVu Sans Mono"]

LIGHT = SimpleNamespace(
    name="light", suffix="", surface="#ffffff", ink="#0a0a0a", quiet="#6a6a6a", rule="#e3e3e3",
    accent="#ff4f00", mid="#9a9a9a", pale="#d6d6d6", series=["#ff4f00", "#1f4fe0", "#00a58f"], on_ink="#ffffff", on_pale="#0a0a0a")
DARK = SimpleNamespace(
    name="dark", suffix="_dark", surface="#0d1117", ink="#f0f3f6", quiet="#8b949e", rule="#262c36",
    accent="#f55d1e", mid="#6e7681", pale="#3a424d", series=["#f55d1e", "#3f6ae8", "#1cb693"], on_ink="#0d1117", on_pale="#f0f3f6")


def modes():
    """Yield the light look, then the dark one, with matplotlib set up for each."""
    for t in (LIGHT, DARK):
        plt.rcParams.update(matplotlib.rcParamsDefault)
        plt.rcParams.update({
            "font.family": WORDS, "font.size": 10.5, "text.color": t.ink,
            "figure.facecolor": t.surface, "axes.facecolor": t.surface, "savefig.facecolor": t.surface,
            "axes.edgecolor": t.quiet, "axes.linewidth": 0.8, "axes.labelcolor": t.quiet, "axes.labelsize": 10,
            "xtick.color": t.quiet, "ytick.color": t.quiet, "xtick.labelsize": 9, "ytick.labelsize": 9,
            "xtick.major.size": 4, "xtick.major.width": 0.8, "ytick.major.size": 0,
            "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
            "axes.grid": True, "axes.grid.axis": "y", "grid.color": t.rule, "grid.linewidth": 0.8,
            "axes.axisbelow": True, "legend.frameon": False, "lines.solid_capstyle": "butt"})
        yield t


def figures(ax):
    """Set the numbers along both axes in the fixed-width face, so they line up like a table."""
    for label in ax.get_xticklabels() + ax.get_yticklabels():
        label.set_fontfamily(FIGURES)


def title(ax, tag, words, t, key=None):
    """A hairline, a small label, the finding in words, and under it an optional key: [(colour, words), ...]"""
    base = 33  # room for the key line whether or not there is one, so neighbouring charts line up
    ax.set_title(words, loc="left", pad=base, fontsize=13.5, color=t.ink, linespacing=1.25)
    top = base + 18 * 2  # two lines of words
    ax.annotate(tag.upper(), (0, 1), xycoords="axes fraction", xytext=(0, top + 6), textcoords="offset points",
                fontfamily=FIGURES, fontsize=8.5, color=t.quiet, ha="left", va="bottom")
    lifted = offset_copy(ax.transAxes, fig=ax.figure, y=top + 22, units="points")
    ax.add_line(Line2D([0, 1], [1, 1], transform=lifted, color=t.ink, linewidth=0.8, clip_on=False))
    x = 0.0  # the key runs left to right on its own line, between the words and the plot
    for colour, label in key or []:
        ax.annotate("■", (x, 1), xycoords="axes fraction", xytext=(0, 10), textcoords="offset points",
                    fontsize=9, color=colour, ha="left", va="bottom", fontfamily="DejaVu Sans")
        text = ax.annotate(label, (x, 1), xycoords="axes fraction", xytext=(13, 11), textcoords="offset points",
                           fontsize=9.5, color=t.quiet, ha="left", va="bottom")
        ax.figure.canvas.draw()
        x = text.get_window_extent().transformed(ax.transAxes.inverted()).x1 + 0.035


HEAD = 1.3  # inches a chart's own heading takes above its plot: the rule, the label, two lines of words, the key


def header(fig, tag, number, statement, facts, t, left=0.05, right=0.975):
    """The top band: what the project is, its one number, what the number means, and the size of the data.

    Measured in inches from the top so it is the same size on a figure of any height. Returns how high the first
    row of plots may reach (as a share of the figure) and still leave room for their headings.
    """
    high = fig.get_figheight()

    def down(inches):
        return 1 - inches / high

    fig.text(left, down(0.40), "■", fontsize=9, color=t.accent, va="center", fontfamily="DejaVu Sans")
    fig.text(left + 0.016, down(0.40), tag.upper(), fontfamily=FIGURES, fontsize=9.5, color=t.quiet, va="center")
    figure = fig.text(left, down(0.68), number, fontsize=60, color=t.ink, va="top")
    fig.canvas.draw()
    edge = figure.get_window_extent().transformed(fig.transFigure.inverted()).x1 + 0.03
    for i, line in enumerate(statement):
        fig.text(edge, down(0.84 + i * 0.41), line, fontsize=17.5, color=t.ink, va="top")
    for i, line in enumerate(facts):
        fig.text(right, down(0.82 + i * 0.18), line, fontfamily=FIGURES, fontsize=9, color=t.quiet, va="top", ha="right")
    fig.add_artist(Line2D([left, right], [down(1.88), down(1.88)], color=t.rule, linewidth=0.8))
    return down(1.88 + 0.3 + HEAD)


def footer(fig, words, t, left=0.05):
    fig.text(left, 0.22 / fig.get_figheight(), words, fontfamily=FIGURES, fontsize=8.5, color=t.quiet, va="bottom")


def save(fig, stem, t, dpi=200):
    """Write stem.png for the light look and stem_dark.png for the dark one."""
    path = stem.with_name(stem.name + t.suffix + ".png")
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    print("Saved", path.name)
