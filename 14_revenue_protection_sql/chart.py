"""
Draw result.png and result_dark.png from the SQL views: what the six checks found.

    python chart.py

Run make_data.py first. Every number drawn here comes out of a view in checks.sql; nothing is recomputed in Python.
The look (colours, type, the light and dark versions) lives in ../_look/look.py and is shared by every project.
"""

import sqlite3
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "_look"))
import look

database = HERE / "data" / "pos.db"
if not database.exists():
    raise SystemExit("data/pos.db is missing. Run: python make_data.py")
db = sqlite3.connect(database)

# Everything the pictures need, read once from the views.
staff = pd.read_sql("SELECT employee_id, site_id, free_pct, peers_free_pct, flagged FROM free_wash_check ORDER BY employee_id", db)
times = db.execute("SELECT MAX(times_peers) FROM free_wash_check WHERE flagged").fetchone()[0]
closer = pd.read_sql("SELECT closed_by, site_id FROM cash_check WHERE flagged GROUP BY closed_by ORDER BY SUM(difference) LIMIT 1", db).iloc[0]
nights = pd.read_sql("SELECT day, difference, closed_by FROM cash_check WHERE site_id = ? ORDER BY day", db, params=(int(closer.site_id),))
months = pd.read_sql("SELECT month, SUM(first_try_failed AND paid) AS won_back, SUM(NOT paid) AS never_paid FROM billing_months GROUP BY month ORDER BY month", db)
unpaid = pd.read_sql("SELECT COUNT(*) AS members, SUM(washes_since) AS washes FROM unpaid_member_check WHERE flagged", db).iloc[0]
worth = {
    "Extra washes on shared memberships": "SELECT SUM(extra_value) FROM shared_membership_check WHERE flagged",
    "Free washes above the colleagues' rate": "SELECT SUM(value_above_peers) FROM free_wash_check WHERE flagged",
    "Dues owed by unpaid members never cancelled": "SELECT SUM(dues_unpaid) FROM unpaid_member_check WHERE flagged",
    "Cash missing from deposits": "SELECT -SUM(difference) FROM cash_check WHERE flagged",
    "Refunds that do not hold up": "SELECT SUM(amount) FROM refund_check WHERE flagged",
    "Discounts on sales rung up off shift": "SELECT SUM(discount) FROM off_shift_check",
}
worth = pd.Series({name: db.execute(sql).fetchone()[0] for name, sql in worth.items()}).sort_values()
size = {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("transactions", "members", "sites")}
days = db.execute("SELECT COUNT(DISTINCT date(ts)) FROM transactions").fetchone()[0]
db.close()

for t in look.modes():
    fig = plt.figure(figsize=(13, 12.4))
    first = look.header(fig, "14  Revenue protection in SQL", f"${worth.sum():,.0f}",
                        ["lost in four months at six car washes,", "found by six SQL checks on the tills"],
                        [f"{size['transactions']:,} transactions", f"{size['members']:,} members",
                         f"{size['sites']} sites, {days} days", "made-up data, 6 planted leaks", "all 6 found, to the cent"], t)
    top = fig.add_gridspec(1, 2, width_ratios=[5, 7], left=0.05, right=0.975, top=first, bottom=0.47, wspace=0.2)
    low = fig.add_gridspec(1, 2, width_ratios=[7, 5], left=0.05, right=0.975, top=0.322, bottom=0.08, wspace=0.2)

    # What each leak is worth: the name sits above its bar, so no room is lost to labels down the side.
    ax = fig.add_subplot(top[0])
    ax.barh(range(len(worth)), worth.values, color=t.ink, height=0.2)
    for i, (name, value) in enumerate(worth.items()):
        ax.text(0, i + 0.2, name, va="bottom", fontsize=10, color=t.ink)
        ax.text(value + worth.max() * 0.02, i, f"${int(value + 0.5):,}", va="center", fontsize=10.5, fontfamily=look.FIGURES, color=t.ink)
    ax.set_xlim(0, worth.max() * 1.2)
    ax.set_ylim(-0.45, len(worth) - 0.3)
    ax.set_yticks([])
    ax.grid(False)
    ax.grid(axis="x", color=t.rule, lw=0.8)
    ax.xaxis.set_major_formatter(lambda v, _: f"${v:,.0f}")
    look.figures(ax)
    look.title(ax, "Fig 1  What each leak is worth", "Six leaks. Shared memberships are\nthe largest, and the softest number", t)

    # Cash: deposit against tills, night by night, at the site that is short.
    ax = fig.add_subplot(top[1])
    theirs = nights.closed_by == closer.closed_by
    ax.bar(nights.index[~theirs], nights.difference[~theirs], width=0.72, color=t.mid)
    ax.bar(nights.index[theirs], nights.difference[theirs], width=0.72, color=t.accent)
    ax.axhline(0, color=t.quiet, lw=0.8)
    firsts = [i for i, day in enumerate(nights.day) if day.endswith("-01")]
    ax.set_xticks(firsts, [pd.Timestamp(nights.day[i]).strftime("%b %Y") for i in firsts])
    ax.yaxis.set_major_formatter(lambda v, _: f"-${-v:.0f}" if v < 0 else f"${v:.0f}")
    ax.set_ylabel("Bank deposit minus cash in the tills")
    short = nights[theirs & (nights.difference <= -10)]
    ax.set_ylim(nights.difference.min() * 1.28, None)  # room under the bars for the note
    ax.text(0.995, 0.04, f"short on {len(short)} of the {theirs.sum()} nights employee {closer.closed_by} closed, ${-short.difference.sum():,.0f} in all\n"
            f"never out by more than ${nights.difference[~theirs].abs().max():,.0f} on the {(~theirs).sum()} nights anyone else closed",
            transform=ax.transAxes, fontsize=9.5, color=t.quiet, ha="right", va="bottom", linespacing=1.5,
            bbox=dict(fc=t.surface, ec="none", pad=4))
    look.figures(ax)
    look.title(ax, "Fig 2  Cash, night by night", f"Site {int(closer.site_id):02d}'s deposit is short only on\nthe nights one person closes", t,
               key=[(t.accent, f"employee {closer.closed_by} closed"), (t.mid, "someone else closed")])

    # Free washes: every employee, site by site.
    ax = fig.add_subplot(low[0])
    spread = (staff.groupby("site_id").cumcount() - 4.5) * 0.06  # nudge the dots apart so none hides another
    rest, found = staff[staff.flagged == 0], staff[staff.flagged == 1]
    ax.scatter(rest.site_id + spread[rest.index], rest.free_pct, s=46, color=t.mid, edgecolor=t.surface, linewidth=1.2, zorder=3)
    ax.scatter(found.site_id + spread[found.index], found.free_pct, s=120, color=t.accent, edgecolor=t.surface, linewidth=1.5, zorder=4)
    for row in found.itertuples():
        x = row.site_id + spread[row.Index]
        ax.annotate(f"employee {row.employee_id}", (x, row.free_pct), textcoords="offset points", xytext=(42, 0), va="center",
                    fontsize=11, color=t.ink, arrowprops=dict(arrowstyle="-", color=t.quiet, lw=0.8, shrinkA=2, shrinkB=7))
        ax.annotate(f"{row.free_pct:.1f}% of cars free\ncolleagues {row.peers_free_pct:.1f}%", (x, row.free_pct), textcoords="offset points",
                    xytext=(42, -10), va="top", fontsize=9.5, fontfamily=look.FIGURES, color=t.quiet, linespacing=1.4)
    ax.set_xticks(range(1, 7), [f"Site {s:02d}" for s in range(1, 7)])
    ax.set_ylim(0, 10.8)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_ylabel("Share of each employee's cars given free")
    look.figures(ax)
    look.title(ax, "Fig 3  Free washes, one dot per employee", f"One attendant gives away {times:.0f} times as many\nfree washes as the people beside them", t,
               key=[(t.accent, "flagged"), (t.mid, "everyone else")])

    # Failed payments: what the retries win back and what is lost.
    ax = fig.add_subplot(low[1])
    ax.bar(months.index, months.won_back, width=0.5, color=t.pale, edgecolor=t.surface, linewidth=2)
    ax.bar(months.index, months.never_paid, bottom=months.won_back, width=0.5, color=t.ink, edgecolor=t.surface, linewidth=2)
    for i, row in months.iterrows():
        ax.text(i, row.won_back / 2, f"{row.won_back:.0f}", ha="center", va="center", fontsize=10, fontfamily=look.FIGURES, color=t.on_pale)
        ax.text(i, row.won_back + row.never_paid / 2, f"{row.never_paid:.0f}", ha="center", va="center", fontsize=10, fontfamily=look.FIGURES, color=t.on_ink)
    ax.set_xticks(months.index, [pd.Timestamp(m + "-01").strftime("%b") for m in months.month])
    ax.set_ylabel("Members whose first charge failed")
    share = months.won_back.sum() / (months.won_back.sum() + months.never_paid.sum())
    look.figures(ax)
    look.title(ax, "Fig 4  Failed payments by month", f"Retries win back {share:.0%}. {unpaid.members:.0f} who never paid\nkept their plan and washed {unpaid.washes:.0f} times", t,
               key=[(t.ink, "never paid"), (t.pale, "won back on a retry")])

    look.footer(fig, "Source: the views in checks.sql over data/pos.db. Data invented by make_data.py, which also plants the six problems.", t)
    look.save(fig, HERE / "result", t)
