"""
Break OpenGate on purpose, one change at a time, and see whether the tests notice.

    python break_it.py

Each break is made in a temporary copy of the project, never in this folder. The test that compares the saved
rehearsal with a fresh run is left out, so every break has to be caught by a test of behaviour. A break that
makes the tests hang counts as caught after 150 seconds. Takes about 13 minutes.

The first 25 breaks are in the rule and are run against tests/test_opengate.py. The other 37 are in the web
service, the PostgreSQL receiver, the container file, the Terraform and the workflow drafts, and are run
against tests/test_opengate_service.py. Terraform itself is not run on the copies: its own tests are in
infra/tests. Those 37 need fastapi, httpx, pg8000, pyyaml and Docker with the postgres:17 image: a skipped
test catches nothing, so a run with skipped tests is counted as a miss. `python break_it.py rule` or
`python break_it.py service` runs one set.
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
    shutil.copytree(SOURCE / name, WORK / name, ignore=shutil.ignore_patterns("__pycache__", "data", ".pytest_cache", ".terraform"))
for extra in ["pytest.ini", "pyproject.toml", "conftest.py"]:
    if (SOURCE / extra).exists():
        shutil.copy(SOURCE / extra, WORK / extra)

RULE, SERVICE = "tests/test_opengate.py", "tests/test_opengate_service.py"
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
    # The web service, the PostgreSQL receiver and the container file.
    ("PostgreSQL receiver takes a batch that skips ahead", "pg_store.py", 'if event["seq"] != held + 1:', "if False:", SERVICE),
    ("PostgreSQL receiver applies a repeated event again", "pg_store.py", 'if event["seq"] <= held:', "if False:", SERVICE),
    ("PostgreSQL receiver reads the checkpoint without locking it", "pg_store.py", ' FOR UPDATE", site=site_id)', '", site=site_id)', SERVICE),
    ("PostgreSQL receiver never writes a gap down", "pg_store.py", "if oldest is not None and oldest > held + 1:", "if False:", SERVICE),
    ("PostgreSQL checkpoint never moves", "pg_store.py",
     'con.run("UPDATE checkpoints SET seq = :held WHERE site_id = :site", held=held, site=site_id)', "pass", SERVICE),
    ("a gap is saved apart from the events it came with", "pg_store.py", "            held = oldest - 1\n        fresh = []",
     '            held = oldest - 1\n            con.run("COMMIT")\n            con.run("BEGIN")\n        fresh = []', SERVICE),
    ("a replica's refusal is not recognised", "pg_store.py", 'READ_ONLY = "25006"', 'READ_ONLY = "00000"', SERVICE),
    ("on PostgreSQL a declined retry hides an approved charge", "pg_store.py", "bool_or(status = 'approved')", "bool_and(status = 'approved')", SERVICE),
    ("one site may send another site's events", "api.py", 'if who["site_id"] != site_id:', "if False:", SERVICE),
    ("any signed-in person may act as a site's equipment", "api.py",
     'if who.get("role") != "site" or not isinstance(who.get("site_id"), int):', "if False:", SERVICE),
    ("an out-of-date token is accepted by the service", "api.py", "secret, clock())", "secret, 0)", SERVICE),
    ("a region that cannot take writes answers as if it had", "api.py",
     'status_code=503, headers={"Retry-After": "5"}', 'status_code=200, headers={"Retry-After": "5"}', SERVICE),
    ("requests that skipped the front door are answered", "api.py", "and not came_through:", "and False:", SERVICE),
    ("a request of any size is read", "api.py", "> MOST_BYTES_IN_A_REQUEST", "> 10 * MOST_BYTES_IN_A_REQUEST", SERVICE),
    ("a batch of any length is taken", "api.py", "max_length=MOST_EVENTS_IN_A_BATCH", "max_length=10 * MOST_EVENTS_IN_A_BATCH", SERVICE),
    ("the service starts with a short signing key", "api.py", "if len(secret) < 32:", "if len(secret) < 1:", SERVICE),
    ("a dead database connection is used again", "api.py", "                con.close()", "                self.idle.put(con)", SERVICE),
    ("a site takes a 503 for an answer", "sender.py", "if reply.status_code >= 500 or", "if", SERVICE),
    ("a refused site goes quiet instead of saying so", "sender.py", "reply.raise_for_status()",
     'if reply.status_code >= 400: raise ConnectionError("refused")', SERVICE),
    ("the container runs as root", "Dockerfile", "USER 10001\n", "", SERVICE),
    ("the health answer no longer says which region it is", "api.py", '**({"region": region} if region else {})', "**{}", SERVICE),
    ("Azure gives the container a setting the service never reads", "infra/modules/region/main.tf",
     'name  = "OPENGATE_REGION"', 'name  = "OPENGATE_AREA"', SERVICE),
    ("the nightly teardown deletes the identity it signs in as", "workflows/teardown.yml",
     "-target=azurerm_private_endpoint.storage", "-target=azurerm_user_assigned_identity.github", SERVICE),
    ("a workflow signs in with a stored client secret", "workflows/plan.yml",
     'ARM_USE_OIDC: "true"', "ARM_CLIENT_SECRET: ${{ secrets.AZURE_CLIENT_SECRET }}", SERVICE),
    # What an outside review found missing, each fixed and then broken again here.
    ("a request that hides its length is read anyway", "api.py",
     'length is None or not length.isdigit() or "transfer-encoding" in request.headers', "False", SERVICE),
    ("a date that does not exist reaches the database", "api.py", 'datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")', "pass", SERVICE),
    ("an event number too large for the database is taken", "api.py", "seq: int = Field(ge=1, le=LARGEST_NUMBER)", "seq: int = Field(ge=1)", SERVICE),
    ("a zero character reaches the database", "api.py", 'return "\\x00" in value', "return False", SERVICE),
    ("the rule takes a batch that calls its own first event forgotten", "store.py",
     'if events and oldest is not None and oldest > events[0]["seq"]:', "if False:", SERVICE),
    ("PostgreSQL takes a batch that calls its own first event forgotten", "pg_store.py",
     'if events and oldest is not None and oldest > events[0]["seq"]:', "if False:", SERVICE),
    ("data PostgreSQL refuses is told to try again for ever", "pg_store.py", 'BAD_DATA = ("22", "23")', "BAD_DATA = ()", SERVICE),
    ("a refusal for bad data throws the connection away", "api.py",
     "            self.idle.put(con)  # the connection is fine: the data was wrong", "            con.close()  #", SERVICE),
    ("a rate-limit answer is taken for a refusal", "sender.py", " or reply.status_code in TRY_AGAIN:", ":", SERVICE),
    ("the restart check asks the database", "api.py", 'return {"alive": True}', "return backend.health()", SERVICE),
    ("the restart check is hidden behind the front door", "api.py", '("/healthz", "/livez")', '("/healthz",)', SERVICE),
    ("Azure restarts every copy while the database is away", "infra/modules/region/main.tf",
     'path      = "/livez"', 'path      = "/healthz"', SERVICE),
    ("a deploy that cannot read the vault makes a new signing key", "workflows/deploy.yml",
     'if [ "$found" = "0" ]; then', 'if [ "$found" != "1" ]; then', SERVICE),
]
chosen = {"rule": RULE, "service": SERVICE}.get(sys.argv[1]) if len(sys.argv) > 1 else None

missed, tried = [], 0
for index, (what, file, old, new, *tests) in enumerate(BREAKS, 1):
    tests = tests[0] if tests else RULE
    if chosen and tests != chosen:
        continue
    tried += 1
    path = WORK / "16_opengate" / file
    original = path.read_text(encoding="utf-8")
    assert original.count(old) == 1, (what, original.count(old))
    path.write_text(original.replace(old, new), encoding="utf-8")
    try:
        run = subprocess.run([sys.executable, "-m", "pytest", tests, "-q", "-x", "-p", "no:cacheprovider",
                              "--deselect", "tests/test_opengate.py::test_the_saved_rehearsal_is_what_the_code_gives_today",
                              "--deselect", "tests/test_opengate_service.py::test_the_terraform_is_formatted_valid_and_passes_its_own_tests"],
                             cwd=WORK, capture_output=True, text=True, timeout=150)
    except subprocess.TimeoutExpired:
        run = None
    finally:
        path.write_text(original, encoding="utf-8")
    if run is None:
        print(f"{index:2d}. CAUGHT (tests hung) | {what}")
        continue
    failed = re.findall(r"FAILED tests/\w+\.py::(\S+)", run.stdout)
    errored = re.findall(r"ERROR tests/\w+\.py::(\S+)", run.stdout)
    skipped = " skipped" in run.stdout.splitlines()[-1]
    if run.returncode == 0 or skipped:
        missed.append(what + (" (tests were skipped: is Docker running?)" if skipped else ""))
        print(f"{index:2d}. MISSED | {missed[-1]}")
    else:
        print(f"{index:2d}. caught | {what} | {(failed + errored)[:1]}", flush=True)
print(f"\n{tried - len(missed)} of {tried} caught. Missed: {missed}")
shutil.rmtree(WORK, ignore_errors=True)
