"""
Break OpenGate on purpose, one change at a time, and see whether the tests notice.

    python break_it.py

Each break is made in a temporary copy of the project, never in this folder. The test that compares the saved
rehearsal with a fresh run is left out, so every break has to be caught by a test of behaviour. A break that
makes the tests hang counts as caught after 150 seconds. Takes about ten minutes.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = Path(__file__).parent.parent
WORK = Path(tempfile.mkdtemp(prefix="opengate_breaks_"))
for name in ["16_opengate", "14_revenue_protection_sql", "tests"]:
    shutil.copytree(SOURCE / name, WORK / name, ignore=shutil.ignore_patterns("__pycache__", "data", ".pytest_cache"))
for extra in ["pytest.ini", "pyproject.toml", "conftest.py"]:
    if (SOURCE / extra).exists():
        shutil.copy(SOURCE / extra, WORK / extra)

BREAKS = [
    ("receiver takes a batch that skips ahead", "store.py", 'if event["seq"] != held + 1:', 'if False:'),
    ("receiver applies a repeated event again", "store.py", 'if event["seq"] <= held:', 'if False:'),
    ("checkpoint never moves", "store.py", "DO UPDATE SET seq = excluded.seq", "DO UPDATE SET seq = seq"),
    ("a gap is never written down", "store.py", "if oldest is not None and oldest > held + 1:", "if False:"),
    ("site forgets acknowledged events whatever it is told to keep", "outbox.py", "(self.acknowledged - self.keep,)", "(self.acknowledged,)"),
    ("site ignores a lower answer from the cloud", "outbox.py", "'acknowledged'\", (held,))", "'acknowledged'\", (max(held, before),))"),
    ("site resends the last acknowledged event every time", "outbox.py", "WHERE seq > ? ORDER BY seq", "WHERE seq >= ? ORDER BY seq"),
    ("gate lets a member through until three months unpaid", "gate.py", "if unpaid >= 2:", "if unpaid >= 3:"),
    ("gate opens for a cancelled member", "gate.py", "if cancelled is not None:", "if False:"),
    ("a declined retry hides an approved charge", "gate.py", "MAX(status = 'approved')", "MIN(status = 'approved')"),
    ("regional manager sees every site", "gate.py", 'db.execute("SELECT site_id FROM sites WHERE region = ?", (who.get("region"),))', 'db.execute("SELECT site_id FROM sites")'),
    ("asking for another site is not refused", "gate.py", "if site_id not in allowed:", "if False:"),
    ("an expired token is accepted", "gate.py", 'if who.pop("exp", 0) <= now:', 'if who.pop("exp", 1) <= 0:'),
    ("a token's signature is not checked", "gate.py", "if not hmac.compare_digest(signature, expected):", "if False:"),
    ("an alert is raised again on every pass", "stream_checks.py", "INSERT OR IGNORE INTO alerts", "INSERT OR REPLACE INTO alerts"),
    ("a silent device is never noticed", "stream_checks.py", "* 86400 > ?", "* 86400 < ?"),
    ("one check is dropped from the stream", "stream_checks.py", '    "cash_check": ["site_id", "day"],\n', ""),
    ("the dead region's last copies still arrive", "failover.py", "            copying.clear()\n", ""),
    ("the new region takes writes before it is promoted", "failover.py", 'if now < state["writable_at"]:', "if False:"),
    ("the outage is noticed on the first failed probe", "failover.py", 'if state["failed_probes"] >= unhealthy_after:', 'if state["failed_probes"] >= 1:'),
    ("the cloud's capacity is never used up", "failover.py", 'state["room"] -= sum(before < event["seq"] <= held for event in events)', "pass"),
    ("a quiet site never asks what the cloud holds", "outbox.py", "if not events and asked:", "if not events:"),
    ("a queue that began numbering again carries on", "outbox.py", 'if held > self._state("last"):', "if False:"),
    ("a role nobody defined sees every site", "gate.py", "        return {who[\"site_id\"]}\n    return set()", "        return {who[\"site_id\"]}\n    return {site for (site,) in db.execute(\"SELECT site_id FROM sites\")}"),
    ("card charges never reach the stream", "replay.py", '        events.append((body["charge_date"] + " 06:00:00", HEAD_OFFICE, "charge", body))\n', ""),
]

missed = []
for index, (what, file, old, new) in enumerate(BREAKS, 1):
    path = WORK / "16_opengate" / file
    original = path.read_text(encoding="utf-8")
    assert original.count(old) == 1, (what, original.count(old))
    path.write_text(original.replace(old, new), encoding="utf-8")
    try:
        run = subprocess.run([sys.executable, "-m", "pytest", "tests/test_opengate.py", "-q", "-x", "-p", "no:cacheprovider",
                              "--deselect", "tests/test_opengate.py::test_the_saved_rehearsal_is_what_the_code_gives_today"],
                             cwd=WORK, capture_output=True, text=True, timeout=150)
    except subprocess.TimeoutExpired:
        run = None
    finally:
        path.write_text(original, encoding="utf-8")
    if run is None:
        print(f"{index:2d}. CAUGHT (tests hung) | {what}")
        continue
    failed = re.findall(r"FAILED tests/test_opengate.py::(\S+)", run.stdout)
    errored = re.findall(r"ERROR tests/test_opengate.py::(\S+)", run.stdout)
    if run.returncode == 0:
        missed.append(what)
        print(f"{index:2d}. MISSED | {what}")
    else:
        print(f"{index:2d}. caught | {what} | {(failed + errored)[:1]}")
print(f"\n{len(BREAKS) - len(missed)} of {len(BREAKS)} caught. Missed: {missed}")
shutil.rmtree(WORK, ignore_errors=True)
