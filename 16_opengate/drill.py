"""
A region failure on real parts, on one computer.

    python drill.py

failover.py rehearses the design with a simulated clock and delays I typed in. This runs the same story on
the real pieces, in Docker: two PostgreSQL 17 servers, the second a streaming replica of the first, and the
service's container in front of each (compose.yaml). The 27 site queues are SQLite files on this disk. Each
site runs on its own thread and sends over HTTP, on a real clock.

At a set second region A's database and service are killed. A probe notices, the drill promotes region B's
replica, and each site sends again whatever B never received. Then the rows in B are counted.

What is real here: HTTP, the containers, PostgreSQL's own replication and promotion, the queue files, the
clock, and so every time measured. What is not: one laptop is not two regions. The replica is milliseconds
behind, where a replica in another region is further. So two of the three runs stop the replica receiving
5 seconds before the failure, to stand in for that distance. The probe is this script and not Front Door, and
promotion is one SQL call where Azure's is a management operation. Writes drill_results.json.

Two clocks are in the results. The seconds until the outage was noticed and until writes were accepted are
counted from the moment `docker compose kill` returned, which is a little after region A really stopped.
The seconds until every site had caught up are counted from the second the failure was scheduled for. The
events lost are the `gaps` table's own total, and each run checks that against the rows: events sent must
equal rows held, less any applied twice, plus events lost, plus events still waiting.
"""

import json
import os
import random
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx

import chain
import gate
import pg_store
from outbox import Outbox, QueueReset
from sender import over_http
from store import open_store

HERE = Path(__file__).parent
URLS = {"A": "http://127.0.0.1:8001", "B": "http://127.0.0.1:8002"}
DATABASE_PORTS = {"A": 54321, "B": 54322}
SATURDAY_NOON = datetime(2026, 6, 6, 12, 0, 0)


def compose(env, *args):
    done = subprocess.run(["docker", "compose", *args], cwd=HERE, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"docker compose {' '.join(args)} failed:\n{done.stderr[-2000:]}")
    return done.stdout


def run(keep=5000, replica_behind=5, seconds=120, fail_at=40, probe_every=10, unhealthy_after=3, sites=chain.SITES,
        members=2000, seed=1, say=print):
    """Play `seconds` of Saturday peak on a real clock and kill region A at `fail_at`. `keep` is how many
    acknowledged events each site holds on to. `replica_behind` is how many seconds before the failure the
    replica stops receiving; 0 leaves PostgreSQL's replication alone. Returns the measurements and a timeline."""
    env = {**os.environ, "OPENGATE_LOCAL_PASSWORD": secrets.token_urlsafe(24), "OPENGATE_LOCAL_SECRET": secrets.token_urlsafe(48)}
    database = lambda region: pg_store.connect("127.0.0.1", DATABASE_PORTS[region], password=env["OPENGATE_LOCAL_PASSWORD"])
    queues = Path(tempfile.mkdtemp(prefix="opengate-sites-"))
    compose(env, "down", "-v", "--remove-orphans")
    say("starting two regions")
    compose(env, "up", "-d", "--build", "--wait")
    try:
        # The made-up chain goes into region A and reaches B the way everything else does: by replication.
        primary = database("A")
        pg_store.create(primary)
        plates = chain.build(local := open_store(), members=members, sites=sites)
        pg_store.copy_chain(primary, local)
        replica = database("B")
        while replica.run("SELECT COUNT(*) FROM pg_class WHERE relname = 'plates'")[0][0] == 0 or replica.run("SELECT COUNT(*) FROM plates")[0][0] < members:
            time.sleep(0.2)
        version = replica.run("SHOW server_version")[0][0]
        assert pg_store.in_recovery(replica) and not pg_store.in_recovery(primary)

        state = {"active": "A", "failed_at": None, "detected_at": None, "promoted_in": None, "writable_at": None,
                 "missing_at_takeover": None, "receiver_stopped": None}
        progress = {site: (0, 0) for site in range(1, sites + 1)}  # each site's (last event numbered, last acknowledged)
        finished, problems = {}, []
        count = {"lookups": 0, "lookups_failed": 0}
        counting = threading.Lock()
        wash_chance = chain.washes_in_the_peak_hour(sites) / sites / 3600
        begin = time.monotonic() + 2

        def site_thread(site_id):
            try:
                rng = random.Random(seed * 1000 + site_id)
                box = Outbox(site_id, path=str(queues / f"site_{site_id:02d}.db"), keep=keep)
                # Write-ahead logging, so 8 readings a second do not each wait for the disk. The queue file still
                # survives the program stopping. A power cut could cost the last moment of events never yet sent.
                box.db.execute("PRAGMA journal_mode = WAL")
                box.db.execute("PRAGMA synchronous = NORMAL")
                bearer = gate.sign({"role": "site", "site_id": site_id}, env["OPENGATE_LOCAL_SECRET"].encode(), time.time() + 3600)
                client = httpx.Client()
                send = over_http(client, lambda: URLS[state["active"]], bearer)
                for tick in range(seconds):
                    time.sleep(max(0.0, begin + tick - time.monotonic()))  # a site that fell behind does not wait
                    stamp = (SATURDAY_NOON + timedelta(seconds=tick)).isoformat(sep=" ")
                    for device in range(1, chain.DEVICES_PER_SITE + 1):
                        if (device + tick) % chain.SECONDS_BETWEEN_READINGS == 0:
                            box.add("reading", stamp, {"device_id": device, "value": round(rng.gauss(50, 5), 1)})
                    if rng.random() < wash_chance:
                        car = rng.choice(plates)
                        try:
                            reply = client.get(f"{URLS[state['active']]}/gate/{car}", headers={"Authorization": f"Bearer {bearer}"}, timeout=2.0)
                            answer = reply.json()["answer"] if reply.status_code == 200 else "no answer"
                        except httpx.HTTPError:
                            answer = "no answer"
                        with counting:
                            count["lookups"] += 1
                            count["lookups_failed"] += answer == "no answer"
                        box.add("gate", stamp, {"plate": car, "answer": answer})
                    box.flush(send)
                    progress[site_id] = (box._state("last"), box.acknowledged)
                for _ in range(20):  # the run is over: give what is still waiting a few more tries
                    if box.flush(send):
                        break
                    time.sleep(0.5)
                progress[site_id] = (box._state("last"), box.acknowledged)
                finished[site_id] = {"sent": box._state("last"), "waiting": box.waiting(), "resent": box.resent}
                box.db.close()
            except (QueueReset, Exception) as problem:  # a failure in a thread would otherwise pass in silence
                problems.append(f"site {site_id}: {problem!r}")

        def probe_thread():
            """The health probe, and the step that follows it: move traffic to B and promote its database."""
            failures, client = 0, httpx.Client()
            for tick in range(0, seconds, probe_every):
                time.sleep(max(0.0, begin + tick + 0.5 - time.monotonic()))
                try:
                    healthy = client.get(f"{URLS['A']}/healthz", timeout=2.0).status_code == 200
                except httpx.HTTPError:
                    healthy = False
                failures = 0 if healthy else failures + 1
                if failures >= unhealthy_after:
                    state["detected_at"] = time.monotonic()
                    held = {site: seq for site, seq in replica.run("SELECT site_id, seq FROM checkpoints")}
                    state["missing_at_takeover"] = sum(max(0, acknowledged - held.get(site, 0)) for site, (_, acknowledged) in progress.items())
                    state["active"] = "B"  # B answers the gates from its copy straight away; writes wait for the promotion
                    started = time.monotonic()
                    replica.run("SELECT pg_promote(true, 60)")
                    state["promoted_in"] = time.monotonic() - started
                    while True:
                        try:
                            if client.get(f"{URLS['B']}/healthz", timeout=2.0).json()["writable"]:
                                break
                        except httpx.HTTPError:
                            pass
                        time.sleep(0.05)
                    state["writable_at"] = time.monotonic()
                    return

        threads = [threading.Thread(target=site_thread, args=(site,)) for site in progress] + [threading.Thread(target=probe_thread)]
        say(f"running {seconds} seconds: {sites} sites, keep={keep}, replica stopped {replica_behind} s before the failure")
        [thread.start() for thread in threads]
        timeline = []
        for tick in range(seconds):
            time.sleep(max(0.0, begin + tick - time.monotonic()))
            if replica_behind and tick == fail_at - replica_behind:
                # Stand in for a replica in another region: from here on B receives nothing more from A.
                replica.run("ALTER SYSTEM SET primary_conninfo = ''")
                replica.run("SELECT pg_reload_conf()")
            if tick == fail_at:
                if replica_behind:
                    state["receiver_stopped"] = replica.run("SELECT COUNT(*) FROM pg_stat_wal_receiver")[0][0] == 0
                subprocess.run(["docker", "compose", "kill", "pg-a", "api-a"], cwd=HERE, env=env, capture_output=True, check=True)
                state["failed_at"] = time.monotonic()
                say("region A killed")
            timeline.append({"second": tick, "waiting": sum(last - acknowledged for last, acknowledged in progress.values())})
        [thread.join(120) for thread in threads]
        if problems or len(finished) != sites:
            raise SystemExit(f"the drill itself failed: {problems or 'a site did not finish'}")

        tally = pg_store.tally(replica)
        sent = sum(site["sent"] for site in finished.values())
        waiting = sum(site["waiting"] for site in finished.values())
        since_failure = lambda moment: None if moment is None else round(moment - state["failed_at"], 1)
        writable = None if state["writable_at"] is None else state["writable_at"] - begin
        caught_up = next((moment["second"] for moment in timeline if writable is not None and moment["second"] >= writable and moment["waiting"] == 0), None)
        results = {
            "settings": {"seconds": seconds, "region_fails_at": fail_at, "replica_stopped_seconds_before_the_failure": replica_behind,
                         "probe_every_seconds": probe_every, "failed_probes_before_switching": unhealthy_after,
                         "acknowledged_events_each_site_keeps": keep, "sites": sites, "members": members},
            "postgresql": version,
            "events_sent": sent,
            "events_per_second": round(sent / seconds, 1),
            "events_held_at_the_end": tally["event_rows"],
            "events_lost": tally["events_lost"],
            "events_still_waiting_at_the_end": waiting,
            "events_applied_twice": tally["events_applied_twice"],
            "events_missing_without_a_gap_recorded": tally["events_missing_without_a_gap_recorded"],
            "events_sent_again_after_the_switch": sum(site["resent"] for site in finished.values()),
            "events_region_b_was_missing_when_it_took_over": state["missing_at_takeover"],
            "the_replica_had_stopped_receiving": state["receiver_stopped"],
            "seconds_until_the_outage_was_noticed": since_failure(state["detected_at"]),
            "seconds_the_promotion_took": None if state["promoted_in"] is None else round(state["promoted_in"], 2),
            "seconds_until_writes_were_accepted_again": since_failure(state["writable_at"]),
            "seconds_until_every_site_had_caught_up": None if caught_up is None else caught_up - fail_at,
            "most_events_waiting_at_once": max(moment["waiting"] for moment in timeline),
            "gate_lookups": count["lookups"],
            "gate_lookups_with_no_answer": count["lookups_failed"],
        }
        # Every event a site numbered is in B, written off as lost, or still in a queue. Nothing else may happen to one.
        assert sent == tally["event_rows"] - tally["events_applied_twice"] + tally["events_lost"] + waiting, results
        return results, timeline
    finally:
        compose(env, "down", "-v", "--remove-orphans")
        shutil.rmtree(queues, ignore_errors=True)


if __name__ == "__main__":
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        raise SystemExit("Docker is not running. Start Docker Desktop and try again.")
    kept, timeline = run(keep=5000, replica_behind=5)
    forgetful, _ = run(keep=0, replica_behind=5)
    untouched, _ = run(keep=0, replica_behind=0)
    results = {
        "what_this_is": "Two PostgreSQL servers and two copies of the service in Docker on one computer. Not a drill on Azure.",
        "replica_5s_behind_sites_keep_acknowledged_events": kept,
        "replica_5s_behind_sites_forget_acknowledged_events": forgetful,
        "replication_left_alone_sites_forget_acknowledged_events": untouched,
        "timeline": [moment for moment in timeline if kept["settings"]["region_fails_at"] - 20 <= moment["second"]],
    }
    (HERE / "drill_results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    for name, result in results.items():
        if isinstance(result, dict):
            print(name, json.dumps({k: v for k, v in result.items() if k != "settings"}, indent=1))
