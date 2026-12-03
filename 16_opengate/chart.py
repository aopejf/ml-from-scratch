"""
Draw result.png from failover_results.json: the rehearsal's outage, second by second.

    python chart.py

Run failover.py first. Every number drawn here is read from its results file; nothing is recomputed.
"""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).parent
saved = HERE / "failover_results.json"
if not saved.exists():
    raise SystemExit("failover_results.json is missing. Run: python failover.py")
results = json.loads(saved.read_text(encoding="utf-8"))
kept, forgetful = results["sites_keep_acknowledged_events"], results["sites_forget_acknowledged_events"]

INK, QUIET, RULE = "#111111", "#5c5c5c", "#e4e4e4"
RED, GREY, PALE = "#c00000", "#8c8c8c", "#b9b9b9"
plt.rcParams.update({"font.family": ["Segoe UI", "DejaVu Sans"], "font.size": 10, "text.color": INK,
                     "axes.edgecolor": INK, "axes.linewidth": 0.8, "axes.labelcolor": QUIET, "axes.labelsize": 9.5,
                     "xtick.color": QUIET, "ytick.color": QUIET, "xtick.labelsize": 9, "ytick.labelsize": 9,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
                     "ytick.left": False, "axes.grid": True, "axes.grid.axis": "y", "grid.color": RULE, "grid.linewidth": 0.8,
                     "axes.axisbelow": True, "legend.frameon": False, "legend.fontsize": 9, "legend.labelcolor": QUIET})


def heading(ax, words):
    """A chart title set like a line of the write-up: serif, plain weight, flush left."""
    ax.set_title(words, loc="left", pad=12, fontfamily=["Georgia", "DejaVu Serif"], fontsize=12.5, fontweight="normal", color=INK)


fig, (ax, side) = plt.subplots(1, 2, figsize=(13, 5.6), gridspec_kw={"width_ratios": [3.1, 1], "wspace": 0.16})

# 1. Events waiting in the sites' queues, counted from the second region A stops.
fails = kept["settings"]["region_fails_at"]
seconds = [moment["second"] - fails for moment in results["timeline"]]
waiting = [moment["waiting"] for moment in results["timeline"]]
shown = [(s, w) for s, w in zip(seconds, waiting) if -30 <= s <= 150]
ax.fill_between([s for s, _ in shown], [w for _, w in shown], color=RED, alpha=0.08, linewidth=0)
ax.plot([s for s, _ in shown], [w for _, w in shown], color=RED, linewidth=2)
top = kept["most_events_waiting_at_once"]
noticed, writable, caught = (kept["seconds_until_the_outage_was_noticed"], kept["seconds_until_writes_were_accepted_again"],
                             kept["seconds_until_every_site_had_caught_up"])
marks = [(0, "Region A stops", "left", 0.97),
         (noticed, f"Noticed after {noticed} s:\ntraffic moves to region B", "left", 0.80),
         (writable, f"B takes writes\nafter {writable} s", "right", 0.97),
         (caught, f"Every site caught\nup after {caught} s", "left", 0.50)]
for at, words, align, height in marks:
    ax.axvline(at, color=GREY, linewidth=0.9, linestyle=(0, (3, 3)), zorder=1)
    ax.text(at + (2 if align == "left" else -2), top * 1.12 * height, words, ha=align, va="top", fontsize=9, color=INK)
ax.set_xlim(-30, 150)
ax.set_ylim(0, top * 1.12)
ax.set_xlabel("Seconds since region A stopped")
ax.set_ylabel("Events held at the sites, waiting to be sent")
ax.yaxis.set_major_formatter(lambda value, _: f"{value:,.0f}")
heading(ax, f"The sites queue {top:,} events while the cloud is away, then drain them in {caught - writable} seconds")

# 2. What the surviving region is missing at the end, with and without the sites keeping what was acknowledged.
lost = [forgetful["events_lost"], kept["events_lost"]]
bars = side.bar([0, 1], lost, width=0.56, color=[GREY, RED])
for bar, value in zip(bars, lost):
    side.text(bar.get_x() + bar.get_width() / 2, value + max(lost) * 0.02, f"{value:,}", ha="center", va="bottom", fontsize=11, color=INK)
side.set_xticks([0, 1], ["Sites forget\nan event once it\nis acknowledged", f"Sites keep\nthe last {kept['settings']['acknowledged_events_each_site_keeps']:,}\nacknowledged"])
side.set_ylim(0, max(lost) * 1.18)
side.set_xlim(-0.6, 1.6)
side.set_ylabel("Events missing from region B at the end")
side.yaxis.set_major_formatter(lambda value, _: f"{value:,.0f}")
heading(side, "Events lost for good")

fig.text(0.008, 0.012, f"A rehearsal on one computer with a simulated clock, not a drill on Azure. {kept['events_sent']:,} made-up events from "
         f"{kept['settings']['sites']} sites at {kept['events_per_second']:.0f} a second. Replica lag {kept['settings']['replica_lag_seconds']} s, "
         f"probe timing and the {kept['settings']['promotion_seconds']} s promotion are inputs.", fontsize=8.5, color=QUIET)
fig.subplots_adjust(left=0.065, right=0.99, top=0.9, bottom=0.18)
fig.savefig(HERE / "result.png", dpi=130, facecolor="white")
print("Wrote result.png")
