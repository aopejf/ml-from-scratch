"""
Draw result.png from the SQL views: four pictures of what the checks found.

    python chart.py

Run make_data.py first. Every number drawn here comes out of a view in checks.sql; nothing is recomputed in Python.
"""

import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

HERE = Path(__file__).parent
database = HERE / "data" / "pos.db"
if not database.exists():
    raise SystemExit("data/pos.db is missing. Run: python make_data.py")
db = sqlite3.connect(database)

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


fig, axes = plt.subplots(2, 2, figsize=(13, 10.4))

# 1. Free washes: every employee, site by site.
ax = axes[0, 0]
staff = pd.read_sql("SELECT employee_id, site_id, free_pct, peers_free_pct, flagged FROM free_wash_check ORDER BY employee_id", db)
spread = (staff.groupby("site_id").cumcount() - 4.5) * 0.06  # nudge the dots apart so none hides another
rest, found = staff[staff.flagged == 0], staff[staff.flagged == 1]
ax.scatter(rest.site_id + spread[rest.index], rest.free_pct, s=42, color=PALE, edgecolor="white", linewidth=1, zorder=3)
ax.scatter(found.site_id + spread[found.index], found.free_pct, s=70, color=RED, edgecolor="white", linewidth=1, zorder=4)
for row in found.itertuples():
    ax.annotate(f"Employee {row.employee_id}: {row.free_pct:.1f}% of cars free\ncolleagues at the site: {row.peers_free_pct:.1f}%",
                (row.site_id + spread[row.Index], row.free_pct), textcoords="offset points", xytext=(12, -4), va="top", fontsize=9, color=INK)
ax.set_xticks(range(1, 7), [f"Site {s:02d}" for s in range(1, 7)])
ax.set_ylim(0, None)
ax.set_ylabel("Free washes as a share of the cars each employee rang up (%)")
times = db.execute("SELECT MAX(times_peers) FROM free_wash_check WHERE flagged").fetchone()[0]
heading(ax, f"1. One attendant gives away {times:.0f} times as many free washes as colleagues")

# 2. Cash: deposit against tills, night by night, at the site that is short.
ax = axes[0, 1]
closer = pd.read_sql("SELECT closed_by, site_id FROM cash_check WHERE flagged GROUP BY closed_by ORDER BY SUM(difference) LIMIT 1", db).iloc[0]
nights = pd.read_sql("SELECT day, difference, closed_by FROM cash_check WHERE site_id = ? ORDER BY day", db, params=(int(closer.site_id),))
theirs = nights.closed_by == closer.closed_by
ax.bar(nights.index[~theirs], nights.difference[~theirs], width=0.8, color=GREY)
ax.bar(nights.index[theirs], nights.difference[theirs], width=0.8, color=RED)
ax.axhline(0, color=INK, lw=0.8)
months = [i for i, day in enumerate(nights.day) if day.endswith("-01")]
ax.set_xticks(months, [pd.Timestamp(nights.day[i]).strftime("%b %Y") for i in months])
ax.set_ylabel("Bank deposit minus cash in the tills ($)")
short = nights[theirs & (nights.difference <= -10)]
ax.text(0, -0.1, f"Red: the {theirs.sum()} nights employee {closer.closed_by} closed. Short on {len(short)} of them, ${-short.difference.sum():,.0f} in all.\n"
        f"Grey: the {(~theirs).sum()} nights anyone else closed. Never out by more than ${nights.difference[~theirs].abs().max():,.0f}.", transform=ax.transAxes, fontsize=9, color=INK, va="top")
heading(ax, f"2. Site {int(closer.site_id):02d}'s deposit is only short on the nights one person closes")

# 3. Failed payments: what the retries win back and what is lost.
ax = axes[1, 0]
months = pd.read_sql("SELECT month, SUM(first_try_failed AND paid) AS won_back, SUM(NOT paid) AS never_paid FROM billing_months GROUP BY month ORDER BY month", db)
ax.bar(months.index, months.won_back, width=0.5, color=PALE, edgecolor="white", linewidth=2)
ax.bar(months.index, months.never_paid, bottom=months.won_back, width=0.5, color=INK, edgecolor="white", linewidth=2)
for i, row in months.iterrows():
    ax.text(i, row.won_back / 2, f"{row.won_back:.0f}", ha="center", va="center", fontsize=9, color=INK)
    ax.text(i, row.won_back + row.never_paid / 2, f"{row.never_paid:.0f}", ha="center", va="center", fontsize=9, color="white")
last = months.iloc[-1]
ax.text(len(months) - 0.7, last.won_back / 2, "won back\non a retry", va="center", fontsize=9, color=QUIET)
ax.text(len(months) - 0.7, last.won_back + last.never_paid / 2, "never paid", va="center", fontsize=9, color=QUIET)
ax.set_xlim(-0.6, len(months) + 0.1)
ax.set_xticks(months.index, [pd.Timestamp(m + "-01").strftime("%b %Y") for m in months.month])
ax.set_ylabel("Members whose first charge of the month failed")
unpaid = pd.read_sql("SELECT COUNT(*) AS members, SUM(washes_since) AS washes FROM unpaid_member_check WHERE flagged", db).iloc[0]
share = months.won_back.sum() / (months.won_back.sum() + months.never_paid.sum())
heading(ax, f"3. Retries win back {share:.0%} of failed payments; {unpaid.members:.0f} members who\n"
            f"never paid were not cancelled and washed {unpaid.washes:.0f} more times")

# 4. What each leak is worth.
ax = axes[1, 1]
worth = {
    "Extra washes on\nshared memberships": "SELECT SUM(extra_value) FROM shared_membership_check WHERE flagged",
    "Free washes above\nthe peer rate": "SELECT SUM(value_above_peers) FROM free_wash_check WHERE flagged",
    "Dues owed by unpaid\nmembers never cancelled": "SELECT SUM(dues_unpaid) FROM unpaid_member_check WHERE flagged",
    "Cash missing\nfrom deposits": "SELECT -SUM(difference) FROM cash_check WHERE flagged",
    "Refunds that\ndo not hold up": "SELECT SUM(amount) FROM refund_check WHERE flagged",
    "Discounts on sales\nrung up off shift": "SELECT SUM(discount) FROM off_shift_check",
}
worth = pd.Series({name: db.execute(sql).fetchone()[0] for name, sql in worth.items()}).sort_values()
ax.barh(worth.index, worth.values, color=INK, height=0.55)
for i, value in enumerate(worth.values):
    ax.text(value + worth.max() * 0.015, i, f"${int(value + 0.5):,}", va="center", fontsize=9.5, color=INK)
ax.set_xlim(0, worth.max() * 1.14)
ax.grid(False)
ax.grid(axis="x", color=RULE, lw=0.8)
ax.xaxis.set_major_formatter(lambda v, _: f"${v:,.0f}")
ax.tick_params(axis="y", labelsize=9, labelcolor=INK)
heading(ax, f"4. Six leaks, ${worth.sum():,.0f} in four months across six sites")

db.close()
fig.tight_layout(h_pad=3, w_pad=3)
fig.savefig(HERE / "result.png", dpi=130, facecolor="white")
print("Saved result.png")
