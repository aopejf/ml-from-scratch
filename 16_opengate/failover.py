"""
A rehearsal of losing a region at Saturday peak, on one computer, with a simulated clock.

    python failover.py

Two region databases. Region A takes every write and copies it to region B a few seconds later, the way a
database replica lags its primary. At a chosen second region A stops answering. A health probe has to
notice, region B has to be promoted before it may take writes, and every site has to send again whatever
B never received.

This is a rehearsal of the design, not the Azure drill. The delays (replica lag, probe timing, promotion
time) are inputs here. On Azure they are what the drill measures. Writes failover_results.json.
"""

import json
import random
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

import chain
import gate
from outbox import Outbox
from store import apply, checkpoint, events_held, events_lost, open_store, receive

HERE = Path(__file__).parent
SATURDAY_NOON = datetime(2026, 6, 6, 12, 0, 0)


def run(seconds=900, fail_at=300, lag=5, probe_every=10, unhealthy_after=3, promote_seconds=60, keep=5000,
        capacity=1000, sites=chain.SITES, members=2000, signups_per_hour=120, seed=1):
    """Play `seconds` of Saturday peak and switch region A off at `fail_at`. Returns the measurements and a
    second-by-second timeline. `keep` is how many acknowledged events each site holds on to: 0 is a site that
    forgets an event as soon as the cloud says it has it. `capacity` is the most events the cloud takes in one
    second, which is what sets how long the queues take to drain."""
    rng = random.Random(seed)
    regions = {"A": open_store(), "B": open_store()}
    for db in regions.values():
        plates = chain.build(db, members=members, sites=sites)
    boxes = {site: Outbox(site, keep=keep) for site in range(1, sites + 1)}
    copying = deque()  # what region A has taken and not yet copied to B: (second it arrives, what, payload)
    state = {"active": "A", "a_up": True, "failed_probes": 0, "detected_at": None, "writable_at": None, "now": 0, "room": 0}
    count = {"lookups": 0, "lookups_failed": 0, "signups": 0, "signups_refused": 0, "never_copied": 0}
    wash_chance = chain.washes_in_the_peak_hour(sites) / sites / 3600
    next_member = members + 1
    timeline = []

    def take(db, site_id, events, oldest):
        before = checkpoint(db, site_id)
        held = receive(db, site_id, events, oldest)
        state["room"] -= sum(before < event["seq"] <= held for event in events)  # only saved events use up capacity
        return held

    def send(site_id, events, oldest):
        now = state["now"]
        if state["room"] <= 0:
            raise ConnectionError("the cloud is taking no more this second")
        events = events[:state["room"]]
        if state["active"] == "A":
            if not state["a_up"]:
                raise ConnectionError("region A is down")
            held = take(regions["A"], site_id, events, oldest)
            copying.append((now + lag, "events", (site_id, events, oldest)))
            return held
        if now < state["writable_at"]:
            raise ConnectionError("region B is still being promoted")
        return take(regions["B"], site_id, events, oldest)

    for now in range(seconds):
        state.update(now=now, room=capacity)
        stamp = (SATURDAY_NOON + timedelta(seconds=now)).isoformat(sep=" ")

        # Region A copies to B, `lag` seconds behind. Whatever has not left when A dies never arrives.
        if now == fail_at:
            state["a_up"] = False
            count["never_copied"] = sum(len(payload[1]) for _, what, payload in copying if what == "events")
            copying.clear()
        while copying and copying[0][0] <= now:
            _, what, payload = copying.popleft()
            if what == "events":
                receive(regions["B"], *payload)
            else:
                with regions["B"]:
                    apply(regions["B"], None, payload)

        # The health probe. After enough failures in a row, traffic moves to B and its promotion starts.
        if now % probe_every == 0 and state["active"] == "A":
            state["failed_probes"] = 0 if state["a_up"] else state["failed_probes"] + 1
            if state["failed_probes"] >= unhealthy_after:
                state.update(active="B", detected_at=now, writable_at=now + promote_seconds)
        reads_work = state["active"] == "B" or state["a_up"]  # B answers lookups from its copy before it is promoted

        for site, box in boxes.items():
            for device in range(1, chain.DEVICES_PER_SITE + 1):
                if (device + now) % chain.SECONDS_BETWEEN_READINGS == 0:
                    box.add("reading", stamp, {"device_id": device, "value": round(rng.gauss(50, 5), 1)})
            if rng.random() < wash_chance:
                count["lookups"] += 1
                car = rng.choice(plates)
                if reads_work:
                    answer = gate.decide(regions[state["active"]], car)["answer"]
                else:
                    answer = "no answer"
                    count["lookups_failed"] += 1
                box.add("gate", stamp, {"plate": car, "answer": answer})
            box.flush(send)

        # New members join through head office, which writes straight to the database with no queue behind it.
        if rng.random() < signups_per_hour / 3600:
            signup = {"kind": "signup", "seq": None, "ts": stamp,
                      "body": {"member_id": next_member, "site_id": rng.randint(1, sites), "plan": "Basic",
                               "monthly_price": chain.PLANS["Basic"], "joined": stamp[:10]}}
            next_member += 1
            if state["active"] == "A" and state["a_up"]:
                with regions["A"]:
                    apply(regions["A"], None, signup)
                copying.append((now + lag, "signup", signup))
                count["signups"] += 1
            elif state["active"] == "B" and now >= state["writable_at"]:
                with regions["B"]:
                    apply(regions["B"], None, signup)
                count["signups"] += 1
            else:
                count["signups_refused"] += 1

        timeline.append({"second": now, "waiting": sum(box.waiting() for box in boxes.values()),
                         "held": events_held(regions[state["active"]])})

    survivor = regions[state["active"]]
    sent = sum(box._state("last") for box in boxes.values())
    waiting = timeline[-1]["waiting"]
    rows = (survivor.execute("SELECT COALESCE(SUM(readings), 0) FROM devices").fetchone()[0]
            + survivor.execute("SELECT COUNT(*) FROM gate_log").fetchone()[0])
    caught_up = next((moment["second"] for moment in timeline
                      if state["writable_at"] is not None and moment["second"] >= state["writable_at"] and moment["waiting"] == 0), None)
    after = (lambda second: None if second is None else second - fail_at)
    results = {
        "settings": {"seconds": seconds, "region_fails_at": fail_at, "replica_lag_seconds": lag, "probe_every_seconds": probe_every,
                     "failed_probes_before_switching": unhealthy_after, "promotion_seconds": promote_seconds,
                     "acknowledged_events_each_site_keeps": keep, "events_the_cloud_takes_per_second": capacity,
                     "signups_per_hour": signups_per_hour, "sites": sites},
        "events_per_second": round(sent / seconds, 1),
        "events_sent": sent,
        "events_held_at_the_end": events_held(survivor),
        "events_lost": events_lost(survivor),
        "events_still_waiting_at_the_end": waiting,
        "events_applied_twice": rows - events_held(survivor),
        "events_sent_again_after_the_switch": sum(box.resent for box in boxes.values()),
        "events_region_a_never_copied": count["never_copied"],
        "seconds_until_the_outage_was_noticed": after(state["detected_at"]),
        "seconds_until_writes_were_accepted_again": after(state["writable_at"]),
        "seconds_until_every_site_had_caught_up": after(caught_up),
        "most_events_waiting_at_once": max(moment["waiting"] for moment in timeline),
        "gate_lookups": count["lookups"],
        "gate_lookups_with_no_answer": count["lookups_failed"],
        "signups_accepted": count["signups"],
        "signups_refused_during_the_outage": count["signups_refused"],
        "signups_lost": count["signups"] - (survivor.execute("SELECT COUNT(*) FROM members").fetchone()[0] - members),
        "signups_lost_in_an_average_outage": round(lag * signups_per_hour / 3600, 2),
    }
    return results, timeline


def gate_speed(members=chain.MEMBERS, lookups=20_000, seed=5):
    """How long the gate's question takes against the full member list. A database lookup on this computer:
    no network, no sign-in check, no web server."""
    db = open_store()
    plates = chain.build(db, members=members)
    rng = random.Random(seed)
    asked = [rng.choice(plates) if rng.random() < 0.8 else chain.plate(rng) for _ in range(lookups)]
    answers, took = {}, []
    for car in asked:
        start = time.perf_counter()
        answer = gate.decide(db, car)["answer"]
        took.append((time.perf_counter() - start) * 1000)
        answers[answer] = answers.get(answer, 0) + 1
    took.sort()
    return {"members": members, "lookups": lookups, "answers": answers,
            "median_ms": round(took[len(took) // 2], 3), "p95_ms": round(took[int(len(took) * 0.95)], 3),
            "p99_ms": round(took[int(len(took) * 0.99)], 3)}


if __name__ == "__main__":
    kept, timeline = run()
    forgetful, _ = run(keep=0)
    results = {
        "what_this_is": "A rehearsal on one computer with a simulated clock. Not a drill on Azure.",
        "chain": {"sites": chain.SITES, "members": chain.MEMBERS,
                  "equipment_readings_per_second": chain.readings_per_second(),
                  "equipment_readings_per_day": chain.readings_per_second() * 86400,
                  "washes_on_a_saturday": chain.SITES * chain.WASHES_ON_A_SATURDAY,
                  "washes_in_the_peak_hour": round(chain.washes_in_the_peak_hour())},
        "sites_keep_acknowledged_events": kept,
        "sites_forget_acknowledged_events": forgetful,
        "gate_speed_on_this_computer": gate_speed(),
        "timeline": [moment for moment in timeline if 240 <= moment["second"] <= 480],
    }
    (HERE / "failover_results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    for name in ["sites_keep_acknowledged_events", "sites_forget_acknowledged_events", "gate_speed_on_this_computer"]:
        print(name, json.dumps({k: v for k, v in results[name].items() if k != "settings"}, indent=1))
