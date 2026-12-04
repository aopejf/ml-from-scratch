"""
Draw result.png and result_dark.png: the loss during training, from the saved history.

    python chart.py          the laptop model (history.json)
    python chart.py _big     the larger model (history_big.json)

train.py writes the history file when it finishes and then runs this. Nothing here needs the model or the stories.
The look (colours, type, the light and dark versions) lives in ../_look/look.py and is shared by every project.
"""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "_look"))
import look

TAG = sys.argv[1] if len(sys.argv) > 1 else ""
saved = HERE / f"history{TAG}.json"
if not saved.exists():
    raise SystemExit(f"{saved.name} is missing. train.py writes it when training finishes.")
history = json.loads(saved.read_text(encoding="utf-8"))
steps, trained_on, unseen = history["step"], history["train"], history["unseen"]
shape = history["config"]

for t in look.modes():
    fig = plt.figure(figsize=(13, 8.2))
    first = look.header(fig, "05  Story GPT: a language model built end to end", f"{unseen[-1]:.2f}",
                        [f"loss on stories the model never saw, down from {unseen[0]:.2f},", f"after {steps[-1]:,} training steps on a laptop processor"],
                        [f"{history['parameters']:,} adjustable numbers", f"{history['word_pieces']:,} word pieces",
                         f"{shape['n_layers']} layers, {shape['n_heads']} heads, width {shape['width']}", "real public story text",
                         "no graphics card"], t)
    grid = fig.add_gridspec(1, 2, width_ratios=[3.2, 1], left=0.065, right=0.975, top=first, bottom=0.15, wspace=0.14)

    # Loss through training, checked every 250 steps on both kinds of story.
    ax = fig.add_subplot(grid[0])
    ax.plot(steps, trained_on, color=t.mid, linewidth=1.8)
    ax.plot(steps, unseen, color=t.accent, linewidth=1.8)
    halfway = next(i for i, loss in enumerate(unseen) if loss - unseen[-1] <= (unseen[0] - unseen[-1]) * 0.1)
    ax.annotate(f"step {steps[halfway]:,}", (steps[halfway], unseen[halfway]), textcoords="offset points", xytext=(38, 34), va="center",
                fontsize=10.5, color=t.ink, arrowprops=dict(arrowstyle="-", color=t.quiet, lw=0.8, shrinkA=2, shrinkB=5))
    ax.annotate(f"nine tenths of the fall is done\nloss {unseen[halfway]:.2f}", (steps[halfway], unseen[halfway]), textcoords="offset points",
                xytext=(38, 24), va="top", fontsize=9.5, color=t.quiet, linespacing=1.4)
    ax.set_xlim(0, steps[-1] * 1.02)
    ax.set_ylim(0, unseen[0] * 1.05)
    ax.xaxis.set_major_formatter(lambda value, _: f"{value:,.0f}")
    ax.set_xlabel("Training step")
    ax.set_ylabel("Loss: how wrong the next-piece guess is")
    look.figures(ax)
    look.title(ax, "Fig 1  Loss during training", "Most of the learning happens early.\nThe rest of the night buys the last tenth", t,
               key=[(t.accent, "stories it never saw"), (t.mid, "stories it trained on")])

    # The two losses at the end: a small gap means it learned patterns and did not memorise.
    ax = fig.add_subplot(grid[1])
    last = [trained_on[-1], unseen[-1]]
    bars = ax.bar([0, 1], last, width=0.5, color=[t.mid, t.accent])
    for bar, value in zip(bars, last):
        ax.text(bar.get_x() + bar.get_width() / 2, value + max(last) * 0.025, f"{value:.2f}", ha="center", va="bottom", fontsize=12,
                fontfamily=look.FIGURES, color=t.ink)
    ax.set_xticks([0, 1], ["stories it\ntrained on", "stories it\nnever saw"])
    ax.set_ylim(0, max(last) * 1.2)
    ax.set_xlim(-0.6, 1.6)
    ax.set_ylabel("Loss at the end of training")
    look.figures(ax)
    for label in ax.get_xticklabels():
        label.set_fontfamily(look.WORDS)
    look.title(ax, "Fig 2  Memorised or learned?", f"A gap of {last[1] - last[0]:.2f}:\nit did not memorise", t)

    look.footer(fig, f"Source: {saved.name}, written by train.py. Loss is measured every 250 steps on 12 batches of each kind of story, and on 50 at the end.", t)
    look.save(fig, HERE / f"result{TAG}", t)
