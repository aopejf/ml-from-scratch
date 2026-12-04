"""
Draw result.png and result_dark.png from failover_results.json: the rehearsal's outage, second by second.

    python chart.py

Run failover.py first. Every number drawn here is read from its results file; nothing is recomputed.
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

saved = HERE / "failover_results.json"
if not saved.exists():
    raise SystemExit("failover_results.json is missing. Run: python failover.py")
results = json.loads(saved.read_text(encoding="utf-8"))
kept, forgetful = results["sites_keep_acknowledged_events"], results["sites_forget_acknowledged_events"]
settings = kept["settings"]

fails = settings["region_fails_at"]
shown = [(moment["second"] - fails, moment["waiting"]) for moment in results["timeline"] if -30 <= moment["second"] - fails <= 150]
seconds, waiting = [s for s, _ in shown], [w for _, w in shown]
most = kept["most_events_waiting_at_once"]
noticed, writable, caught = (kept["seconds_until_the_outage_was_noticed"], kept["seconds_until_writes_were_accepted_again"],
                             kept["seconds_until_every_site_had_caught_up"])

for t in look.modes():
    fig = plt.figure(figsize=(13, 8.2))
    first = look.header(fig, "16  OpenGate: a region fails at Saturday peak", f"{kept['events_lost']:,}",
                        ["till events lost when a whole cloud region stops,", "in a rehearsal on one computer, not yet on Azure"],
                        [f"{kept['events_sent']:,} made-up events", f"{settings['sites']} sites, {kept['events_per_second']:.0f} events a second",
                         f"replica lag {settings['replica_lag_seconds']} s", f"promotion {settings['promotion_seconds']} s",
                         "simulated clock"], t)
    grid = fig.add_gridspec(1, 2, width_ratios=[3.2, 1], left=0.065, right=0.975, top=first, bottom=0.15, wspace=0.14)

    # Events waiting in the sites' queues, counted from the second region A stops.
    ax = fig.add_subplot(grid[0])
    ax.fill_between(seconds, waiting, color=t.pale, alpha=0.55, linewidth=0)
    ax.plot(seconds, waiting, color=t.ink, linewidth=1.8)
    high = most * 1.5  # headroom, so the markers' labels sit clear of the peak
    ax.plot([0, writable], [high * 0.93, high * 0.93], color=t.accent, linewidth=5, solid_capstyle="butt")
    ax.text(writable / 2, high * 0.955, f"{writable} s with nowhere to write", ha="center", va="bottom", fontsize=10, color=t.ink)
    marks = [(0, "T+0", "region A stops", "left"), (noticed, f"T+{noticed}", "noticed, traffic\nmoves to region B", "left"),
             (writable, f"T+{writable}", "B takes writes", "right"), (caught, f"T+{caught}", "every site\nhas caught up", "left")]
    for at, when, words, side in marks:
        ax.axvline(at, color=t.quiet, linewidth=0.8, linestyle=(0, (2, 3)), zorder=1)
        shift = 2 if side == "left" else -2
        ax.text(at + shift, high * 0.86, when, ha=side, va="top", fontsize=9.5, fontfamily=look.FIGURES, color=t.ink)
        ax.text(at + shift, high * 0.80, words, ha=side, va="top", fontsize=9.5, color=t.quiet, linespacing=1.35)
    ax.set_xlim(-30, 150)
    ax.set_ylim(0, high)
    ax.set_xlabel("Seconds since region A stopped")
    ax.set_ylabel("Events held at the sites, waiting to be sent")
    ax.yaxis.set_major_formatter(lambda value, _: f"{value:,.0f}")
    look.figures(ax)
    look.title(ax, "Fig 1  The sites' queues through the outage",
               f"The sites hold {most:,} events while the cloud is away,\nthen send them all in {caught - writable} seconds", t)

    # What the surviving region is missing at the end, with and without the sites keeping what was acknowledged.
    ax = fig.add_subplot(grid[1])
    lost = [forgetful["events_lost"], kept["events_lost"]]
    bars = ax.bar([0, 1], lost, width=0.5, color=[t.accent, t.ink])
    for bar, value in zip(bars, lost):
        ax.text(bar.get_x() + bar.get_width() / 2, value + max(lost) * 0.025, f"{value:,}", ha="center", va="bottom", fontsize=12,
                fontfamily=look.FIGURES, color=t.ink)
    ax.set_xticks([0, 1], ["sites forget\nan event once\nacknowledged", f"sites keep\nthe last {settings['acknowledged_events_each_site_keeps']:,}\nacknowledged"])
    ax.set_ylim(0, max(lost) * 1.2)
    ax.set_xlim(-0.6, 1.6)
    ax.set_ylabel("Events missing from region B at the end")
    ax.yaxis.set_major_formatter(lambda value, _: f"{value:,.0f}")
    look.figures(ax)
    for label in ax.get_xticklabels():
        label.set_fontfamily(look.WORDS)
    look.title(ax, "Fig 2  Events lost for good", "Keeping what was\nacknowledged saves them", t)

    look.footer(fig, "Source: failover_results.json, written by failover.py. Probe timing, replica lag and promotion time are inputs, not measurements.", t)
    look.save(fig, HERE / "result", t)
