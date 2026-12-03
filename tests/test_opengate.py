"""
Checks for OpenGate (16_opengate).

    python -m pytest tests/test_opengate.py

The rule the whole design rests on is that every event a site records reaches the cloud once: not lost, not
doubled, in order, whatever fails in between. These tests work that rule by hand on a few events, then throw
random failures at it, then switch a region off. The six till checks are marked against project 14's own
answers, and the gate's decision against project 14's unpaid member check.
"""

import base64
import hashlib
import hmac
import base64
import hashlib
import hmac
import json
import random
import re
import sqlite3

import pytest

from conftest import ROOT, load

store = load("16_opengate", "store")
outbox = load("16_opengate", "outbox")
stream_checks = load("16_opengate", "stream_checks")
gate = load("16_opengate", "gate")
chain = load("16_opengate", "chain")
replay = load("16_opengate", "replay")
failover = load("16_opengate", "failover")
FOLDER = ROOT / "16_opengate"
SMALL = dict(days=75, cars_per_day=40, members_per_site=150)  # long enough for a card to fail two months running
SMALL_RUN = dict(sites=4, seconds=200, fail_at=60, members=200)


def gate_events(first, last):
    return [{"seq": n, "kind": "gate", "ts": f"2026-06-06 12:00:{n % 60:02d}", "body": {"plate": f"ABC{n:04d}", "answer": "open"}}
            for n in range(first, last + 1)]


def numbers_held(db, site_id=1):
    return [seq for (seq,) in db.execute("SELECT seq FROM gate_log WHERE site_id = ? ORDER BY rowid", (site_id,))]


# --- The receiver -------------------------------------------------------------------

def test_an_event_sent_twice_is_applied_once():
    db = store.open_store()
    assert store.receive(db, 1, gate_events(1, 3)) == 3
    assert store.receive(db, 1, gate_events(2, 4)) == 4  # 2 and 3 again, then 4
    assert numbers_held(db) == [1, 2, 3, 4]


def test_a_batch_that_skips_ahead_is_refused():
    db = store.open_store()
    store.receive(db, 1, gate_events(1, 1))
    assert store.receive(db, 1, gate_events(3, 5)) == 1  # 2 is missing, so 3 to 5 must wait
    assert numbers_held(db) == [1]
    assert store.receive(db, 1, gate_events(2, 5)) == 5
    assert numbers_held(db) == [1, 2, 3, 4, 5]


def test_each_site_is_counted_on_its_own():
    db = store.open_store()
    store.receive(db, 1, gate_events(1, 3))
    assert store.receive(db, 2, gate_events(1, 2)) == 2
    assert numbers_held(db, 1) == [1, 2, 3] and numbers_held(db, 2) == [1, 2]


def test_a_batch_that_fails_half_way_leaves_nothing_behind():
    db = store.open_store()
    store.receive(db, 1, gate_events(1, 2))
    bad = gate_events(3, 5)
    bad[2] = {"seq": 5, "kind": "till", "ts": "2026-06-06 12:00:05", "body": {"txn_id": 1}}  # a till row with no site: refused
    with pytest.raises(sqlite3.IntegrityError):
        store.receive(db, 1, bad)
    assert numbers_held(db) == [1, 2] and store.checkpoint(db, 1) == 2  # 3 and 4 went back out with 5


def test_events_a_site_can_no_longer_send_are_written_down_as_lost():
    db = store.open_store()
    store.receive(db, 1, gate_events(1, 2))
    assert store.receive(db, 1, gate_events(6, 7), oldest=6) == 7  # the site has nothing older than 6 left
    assert db.execute("SELECT * FROM gaps").fetchall() == [(1, 3, 5)]
    assert store.events_lost(db) == 3 and store.events_held(db) == 4


# --- The site's queue ---------------------------------------------------------------

def to(db, log=None):
    def send(site_id, events, oldest):
        if log is not None:
            log.append([event["seq"] for event in events])
        return store.receive(db, site_id, events, oldest)
    return send


def nobody_home(site_id, events, oldest):
    raise ConnectionError("cloud unreachable")


def test_the_queue_survives_the_site_computer_restarting(tmp_path):
    box = outbox.Outbox(1, tmp_path / "site.db")
    for event in gate_events(1, 3):
        box.add(event["kind"], event["ts"], event["body"])
    box.db.close()
    box = outbox.Outbox(1, tmp_path / "site.db")
    assert box.waiting() == 3
    assert box.add("gate", "2026-06-06 12:01:00", {"plate": "XYZ0001", "answer": "pay"}) == 4  # numbering carries on
    db = store.open_store()
    assert box.flush(to(db)) and numbers_held(db) == [1, 2, 3, 4]


def test_events_wait_while_the_cloud_is_down_and_arrive_in_order_after():
    db, box = store.open_store(), outbox.Outbox(1)
    for event in gate_events(1, 7):
        box.add(event["kind"], event["ts"], event["body"])
    assert box.flush(nobody_home) is False and box.waiting() == 7
    sent = []
    assert box.flush(to(db, sent), size=3) is True and box.waiting() == 0
    assert sent == [[1, 2, 3], [4, 5, 6], [7]] and numbers_held(db) == [1, 2, 3, 4, 5, 6, 7]


def test_a_lost_reply_does_not_double_anything():
    db, box = store.open_store(), outbox.Outbox(1)
    for event in gate_events(1, 4):
        box.add(event["kind"], event["ts"], event["body"])

    def reply_lost(site_id, events, oldest):
        store.receive(db, site_id, events, oldest)  # the cloud saved them
        raise ConnectionError("and the reply never came back")

    assert box.flush(reply_lost) is False and box.waiting() == 4  # the site thinks nothing arrived
    assert box.flush(to(db)) is True
    assert numbers_held(db) == [1, 2, 3, 4]


def test_the_queue_keeps_what_it_is_told_to_keep_and_no_more():
    db, box = store.open_store(), outbox.Outbox(1, keep=10)
    for event in gate_events(1, 25):
        box.add(event["kind"], event["ts"], event["body"])
    box.flush(to(db))
    assert box.oldest() == 16 and box.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 10


def test_a_new_region_that_holds_less_is_sent_the_difference():
    old_region, new_region, box = store.open_store(), store.open_store(), outbox.Outbox(1, keep=100)
    for event in gate_events(1, 10):
        box.add(event["kind"], event["ts"], event["body"])
    box.flush(to(old_region))
    store.receive(new_region, 1, gate_events(1, 6))  # the copy was four events behind when the old region died
    box.add("gate", "2026-06-06 12:05:00", {"plate": "NEW0001", "answer": "open"})
    assert box.flush(to(new_region)) is True
    assert numbers_held(new_region) == list(range(1, 12)) and box.resent == 4
    assert store.events_lost(new_region) == 0


def test_a_site_that_keeps_nothing_loses_exactly_what_was_never_copied():
    old_region, new_region, box = store.open_store(), store.open_store(), outbox.Outbox(1, keep=0)
    for event in gate_events(1, 10):
        box.add(event["kind"], event["ts"], event["body"])
    box.flush(to(old_region))
    store.receive(new_region, 1, gate_events(1, 6))
    box.add("gate", "2026-06-06 12:05:00", {"plate": "NEW0001", "answer": "open"})
    assert box.flush(to(new_region)) is True
    assert numbers_held(new_region) == [1, 2, 3, 4, 5, 6, 11]
    assert new_region.execute("SELECT * FROM gaps").fetchall() == [(1, 7, 10)] and store.events_lost(new_region) == 4


def test_a_quiet_site_still_hears_that_a_new_region_holds_less():
    """Nothing new to send, and the region behind the address has changed. The site must find out anyway."""
    for keep, held_after, gaps in [(5000, list(range(1, 11)), []), (0, [1, 2, 3, 4, 5, 6], [(1, 7, 10)])]:
        old_region, new_region, box = store.open_store(), store.open_store(), outbox.Outbox(1, keep=keep)
        for event in gate_events(1, 10):
            box.add(event["kind"], event["ts"], event["body"])
        assert box.flush(to(old_region)) is True
        store.receive(new_region, 1, gate_events(1, 6))
        assert box.flush(to(new_region)) is True  # no event was added in between
        assert numbers_held(new_region) == held_after
        assert new_region.execute("SELECT * FROM gaps").fetchall() == gaps
        assert box.flush(to(new_region)) is True and new_region.execute("SELECT COUNT(*) FROM gaps").fetchone()[0] == len(gaps)


def test_a_queue_that_starts_numbering_again_is_stopped_before_it_loses_anything():
    """The site computer was replaced and the new queue starts at 1. The cloud would take its events for old ones
    and skip them, so the queue has to refuse to carry on."""
    cloud = store.open_store()
    store.receive(cloud, 1, gate_events(1, 10))
    fresh = outbox.Outbox(1)
    for event in gate_events(1, 3):
        fresh.add(event["kind"], event["ts"], event["body"])
    with pytest.raises(outbox.QueueReset):
        fresh.flush(to(cloud))
    assert fresh.waiting() == 3 and fresh.acknowledged == 0  # nothing was marked as safely sent
    assert numbers_held(cloud) == list(range(1, 11)) and store.events_lost(cloud) == 0


def test_a_cloud_that_takes_nothing_leaves_the_events_waiting():
    box = outbox.Outbox(1)
    for event in gate_events(1, 3):
        box.add(event["kind"], event["ts"], event["body"])
    assert box.flush(lambda site_id, events, oldest: 0) is False and box.waiting() == 3
    answers = iter([2, 2])
    assert box.flush(lambda site_id, events, oldest: next(answers)) is False and box.waiting() == 1  # took two, then stalled


@pytest.mark.parametrize("seed", range(4))
def test_random_failures_around_a_region_switch_lose_nothing(seed):
    """Three sites and a cloud that drops connections, takes part of a batch and loses replies, while the region
    is swapped at a random moment for one that is several batches behind."""
    rng = random.Random(100 + seed)
    regions = {"old": store.open_store(), "new": store.open_store()}
    boxes = {site: outbox.Outbox(site, keep=1000) for site in (1, 2, 3)}
    behind, active = [], ["old"]  # `behind` is what the old region has taken and not yet copied to the new one

    def flaky(site_id, events, oldest):
        roll = rng.random()
        if roll < 0.3:
            raise ConnectionError("down")
        if roll < 0.5:
            events = events[:rng.randint(0, len(events))]
        held = store.receive(regions[active[0]], site_id, events, oldest)
        if active[0] == "old":
            behind.append((site_id, events, oldest))
        if roll > 0.85:
            raise ConnectionError("reply lost")
        return held

    switch_at = rng.randint(200, 400)
    for n in range(1, 601):
        if n == switch_at:
            behind.clear()  # whatever had not been copied is gone with the old region
            active[0] = "new"
        while len(behind) > 6:
            store.receive(regions["new"], *behind.pop(0))
        for site, box in boxes.items():
            box.add("gate", f"2026-06-06 12:{n // 60:02d}:{n % 60:02d}", {"plate": f"S{site}N{n:04d}", "answer": "open"})
            if rng.random() < 0.3:
                box.flush(flaky, size=rng.randint(1, 40))
    for box in boxes.values():
        while not box.flush(flaky):
            pass
    for site in boxes:
        assert numbers_held(regions["new"], site) == list(range(1, 601))
    assert store.events_lost(regions["new"]) == 0 and sum(box.resent for box in boxes.values()) > 0


@pytest.mark.parametrize("seed", range(8))
def test_random_failures_never_lose_double_or_reorder_an_event(seed):
    """Three sites, 600 events each, and a cloud that is down a third of the time, sometimes saves a batch and
    loses the reply, sometimes takes only part of a batch, and sometimes gets the same batch twice."""
    rng = random.Random(seed)
    db = store.open_store()
    boxes = {site: outbox.Outbox(site, keep=rng.choice([0, 5, 1000])) for site in (1, 2, 3)}

    def flaky(site_id, events, oldest):
        roll = rng.random()
        if roll < 0.33:
            raise ConnectionError("down")
        if roll < 0.45:
            store.receive(db, site_id, events, oldest)
            raise ConnectionError("reply lost")
        if roll < 0.60:
            events = events[:rng.randint(1, len(events))]
        if roll > 0.85:
            store.receive(db, site_id, events, oldest)
        return store.receive(db, site_id, events, oldest)

    for n in range(1, 601):
        for site, box in boxes.items():
            box.add("gate", f"2026-06-06 12:{n // 60:02d}:{n % 60:02d}", {"plate": f"S{site}N{n:04d}", "answer": "open"})
            if rng.random() < 0.3:
                box.flush(flaky, size=rng.randint(1, 40))
    for box in boxes.values():
        while not box.flush(flaky):
            pass
    for site in boxes:
        assert numbers_held(db, site) == list(range(1, 601))
    assert store.events_lost(db) == 0 and store.events_held(db) == 1800


# --- The six checks on a stream -----------------------------------------------------

@pytest.fixture(scope="module")
def history(tmp_path_factory):
    """Project 14's planted data, small, and the same data replayed through the queues with a three-day outage
    and one batch in four delivered twice."""
    path = tmp_path_factory.mktemp("tills") / "pos.db"
    key = replay.make_data().build(path, **SMALL)
    source = sqlite3.connect(path)
    db, alerts = replay.replay(source, check_every_days=5, outage=("2025-06-20 00", "2025-06-23 00"), repeat_chance=0.25)
    yield source, db, alerts, key
    source.close()


def test_the_stream_holds_every_row_once(history):
    source, db, _, _ = history
    for table in ["transactions", "membership_charges", "deposits"]:
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    assert db.execute("SELECT SUM(paid) FROM transactions").fetchone()[0] == pytest.approx(source.execute("SELECT SUM(paid) FROM transactions").fetchone()[0])
    assert store.events_lost(db) == 0


@pytest.mark.parametrize("check", list(stream_checks.CHECKS))
def test_the_stream_flags_what_project_14_flags(history, check):
    source, db, _, _ = history
    assert stream_checks.flagged_keys(db, check) == stream_checks.flagged_keys(source, check)
    assert stream_checks.flagged_keys(source, check)  # and the planted leak is in there to be found


def test_every_planted_leak_raises_an_alert_before_the_data_ends(history):
    _, db, alerts, key = history
    caught = replay.summary(db, alerts, key)["day_first_caught"]
    assert set(caught) == {"free_washes", "refunds", "off_shift", "unpaid_members", "cash", "shared_plans"}
    assert all(day is not None and 1 <= day <= key["days"] for day in caught.values())
    assert caught["unpaid_members"] > 31  # nobody can owe two months before the second month starts


def test_an_alert_is_raised_once(history):
    _, db, alerts, _ = history
    assert len({(alert["check"], alert["key"]) for alert in alerts}) == len(alerts)
    before = db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    assert stream_checks.raise_alerts(db, "2025-12-31 00:00:00") == [] and before == len(alerts)


def test_honest_tills_raise_no_alerts(tmp_path):
    replay.make_data().build(tmp_path / "pos.db", plant=False, **SMALL)
    source = sqlite3.connect(tmp_path / "pos.db")
    _, alerts = replay.replay(source, check_every_days=5)
    source.close()
    assert alerts == []


def test_a_device_that_stops_reporting_is_noticed():
    db = store.open_store()
    readings = [{"seq": 1, "kind": "reading", "ts": "2026-06-06 12:00:00", "body": {"device_id": 1, "value": 50}},
                {"seq": 2, "kind": "reading", "ts": "2026-06-06 12:00:00", "body": {"device_id": 2, "value": 50}},
                {"seq": 3, "kind": "reading", "ts": "2026-06-06 12:00:40", "body": {"device_id": 2, "value": 50}}]
    store.receive(db, 1, readings)
    assert db.execute("SELECT device_id, readings FROM devices ORDER BY device_id").fetchall() == [(1, 1), (2, 2)]
    assert [d["device_id"] for d in stream_checks.silent_devices(db, "2026-06-06 12:00:45")] == [1]
    assert [d["device_id"] for d in stream_checks.silent_devices(db, "2026-06-06 12:02:00")] == [1, 2]
    assert stream_checks.silent_devices(db, "2026-06-06 12:00:20") == []


# --- The gate -----------------------------------------------------------------------

def tiny_club():
    """Site 1 and Site 2, and five members whose standing can be read off the page."""
    db = store.open_store()
    db.executemany("INSERT INTO sites VALUES (?, ?, ?)", [(1, "Site 01", "North"), (2, "Site 02", "North"), (3, "Site 03", "South")])
    db.executemany("INSERT INTO members VALUES (?, 1, 'Basic', 22.0, '2025-01-01', ?, NULL)",
                   [(1, None), (2, "2026-05-01"), (3, None), (4, None), (5, None)])
    db.executemany("INSERT INTO plates VALUES (?, ?)", [(f"CAR000{m}", m) for m in range(1, 6)])
    charge = "INSERT INTO membership_charges (member_id, charge_date, amount, attempt, status) VALUES (?, ?, 22.0, ?, ?)"
    db.executemany(charge, [
        (1, "2026-04-01", 1, "approved"), (1, "2026-05-01", 1, "approved"), (1, "2026-06-01", 1, "approved"),
        (3, "2026-04-01", 1, "approved"), (3, "2026-05-01", 1, "declined"), (3, "2026-05-04", 2, "declined"),
        (3, "2026-06-01", 1, "declined"),                                   # two months running: May and June
        (4, "2026-05-01", 1, "approved"), (4, "2026-06-01", 1, "declined"),  # one bad month
        (5, "2026-05-01", 1, "declined"), (5, "2026-05-04", 2, "approved"),  # failed, then the retry went through
        (5, "2026-06-01", 1, "declined"),
    ])
    return db


def test_the_gate_by_hand():
    db = tiny_club()
    assert gate.decide(db, "CAR0001")["answer"] == "open"
    assert gate.decide(db, "NOBODY1") == {"answer": "pay", "reason": "not a member", "member_id": None}
    assert gate.decide(db, "CAR0002")["answer"] == "pay"        # cancelled
    assert gate.decide(db, "CAR0003")["answer"] == "attendant"  # two months unpaid
    assert gate.decide(db, "CAR0004")["answer"] == "open"       # one month is a card that needs updating
    assert gate.decide(db, "CAR0005")["answer"] == "open"       # May was paid on the second try, so June is the first
    assert [gate.months_unpaid(db, m) for m in (1, 3, 4, 5)] == [0, 2, 1, 1]


def test_the_gate_counts_unpaid_months_the_way_project_14_does(history):
    source = history[0]
    latest = dict(source.execute("SELECT member_id, MAX(month) FROM billing_months GROUP BY member_id"))
    current = {member: months for member, last, months in source.execute("SELECT member_id, last_unpaid_month, months_unpaid FROM unpaid_streaks")
               if last == latest[member]}
    assert len(current) > 5
    for member in latest:
        assert gate.months_unpaid(source, member) == current.get(member, 0)


def test_the_gate_never_reads_a_whole_table():
    db = store.open_store()
    plans = [" ".join(row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, (1,))) for sql in [gate.FIND_MEMBER, gate.PAID_BY_MONTH]]
    assert all("SEARCH" in plan and "SCAN" not in plan for plan in plans), plans  # the two queries gate.py itself runs


def test_the_made_up_chain_is_the_size_the_page_says():
    db = store.open_store()
    plates = chain.build(db, members=3000)
    assert len(set(plates)) == 3000 and db.execute("SELECT COUNT(*) FROM sites").fetchone()[0] == 27
    assert db.execute("SELECT COUNT(DISTINCT region), MIN(n), MAX(n) FROM (SELECT region, COUNT(*) n FROM sites GROUP BY region)").fetchone() == (3, 9, 9)
    answers = [gate.decide(db, car)["answer"] for car in plates]
    assert 0.90 < answers.count("open") / 3000 < 0.96 and 0.01 < answers.count("attendant") / 3000 < 0.03
    assert chain.readings_per_second() == 216 and round(chain.readings_per_second() * 86400) == 18_662_400
    assert chain.SITES * chain.WASHES_ON_A_SATURDAY == 17_550 and round(chain.washes_in_the_peak_hour()) == 1773


# --- Who may see what ---------------------------------------------------------------

def test_a_site_manager_sees_one_site_and_is_refused_any_other():
    db = tiny_club()
    for site in (1, 2, 3):
        db.execute("INSERT INTO alerts VALUES ('refund_check', ?, ?, '2026-06-06 12:00:00', '{}')", (str(site), site))
    manager = {"role": "site_manager", "site_id": 2}
    assert [alert["site_id"] for alert in gate.alerts_for(db, manager)] == [2]
    assert [alert["site_id"] for alert in gate.alerts_for(db, manager, site_id=2)] == [2]
    with pytest.raises(PermissionError):
        gate.alerts_for(db, manager, site_id=1)
    assert sorted(alert["site_id"] for alert in gate.alerts_for(db, {"role": "regional", "region": "North"})) == [1, 2]
    with pytest.raises(PermissionError):
        gate.alerts_for(db, {"role": "regional", "region": "North"}, site_id=3)
    assert sorted(alert["site_id"] for alert in gate.alerts_for(db, {"role": "head_office"})) == [1, 2, 3]
    assert gate.alerts_for(db, {"role": "attendant", "site_id": 2}) == []  # a role nobody has defined sees nothing
    for half_filled in [{}, {"role": "regional"}, {"role": "site_manager"}, {"site_id": 2}]:
        assert gate.alerts_for(db, half_filled) == []
        with pytest.raises(PermissionError):
            gate.alerts_for(db, half_filled, site_id=2)


def test_a_token_cannot_be_edited_borrowed_or_used_late():
    who = {"role": "site_manager", "site_id": 2}
    token = gate.sign(who, b"key one", expires=1000)
    assert gate.verify(token, b"key one", now=999) == who
    body, signature = token.split(".")
    promoted = gate.sign({"role": "head_office"}, b"some other key", expires=1000).split(".")[0]
    for bad, key, now in [(promoted + "." + signature, b"key one", 999),  # the body swapped for a better one
                          (token, b"key two", 999),                        # signed by somebody else
                          (token, b"key one", 1000),                       # out of date
                          ("not a token", b"key one", 999), (body, b"key one", 999)]:
        with pytest.raises(PermissionError):
            gate.verify(bad, key, now)
    no_date = base64.urlsafe_b64encode(json.dumps(who).encode()).rstrip(b"=").decode()
    no_date += "." + base64.urlsafe_b64encode(hmac.new(b"key one", no_date.encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    with pytest.raises(PermissionError):
        gate.verify(no_date, b"key one", now=999)  # properly signed, with no expiry date: refused


# --- Losing a region ----------------------------------------------------------------

@pytest.fixture(scope="module")
def small_run():
    return failover.run(**SMALL_RUN)[0]


def test_sites_that_keep_their_events_lose_nothing_when_a_region_dies(small_run):
    r = small_run
    assert r["events_lost"] == 0 and r["events_applied_twice"] == 0 and r["events_still_waiting_at_the_end"] == 0
    assert r["events_held_at_the_end"] == r["events_sent"] > 6000
    assert r["events_sent_again_after_the_switch"] == r["events_region_a_never_copied"] > 0


def test_sites_that_keep_nothing_lose_what_the_dead_region_never_copied():
    r = failover.run(keep=0, **SMALL_RUN)[0]
    assert r["events_lost"] == r["events_region_a_never_copied"] > 0
    assert r["events_held_at_the_end"] + r["events_lost"] == r["events_sent"] and r["events_applied_twice"] == 0


@pytest.mark.parametrize("fail_at, probe_every, unhealthy_after, promote, noticed", [
    (60, 10, 3, 60, 20),   # probes at 60, 70 and 80 fail
    (61, 10, 3, 60, 29),   # just missed a probe: 70, 80 and 90
    (60, 5, 2, 30, 5),     # 60 and 65
    (47, 15, 1, 0, 13),    # one failed probe is enough, at 60
])
def test_the_outage_is_noticed_when_the_probes_say_it_should_be(fail_at, probe_every, unhealthy_after, promote, noticed):
    r = failover.run(sites=2, seconds=fail_at + noticed + promote + 30, fail_at=fail_at, members=50, probe_every=probe_every,
                     unhealthy_after=unhealthy_after, promote_seconds=promote)[0]
    assert r["seconds_until_the_outage_was_noticed"] == noticed
    assert r["seconds_until_writes_were_accepted_again"] == noticed + promote
    assert r["seconds_until_every_site_had_caught_up"] >= noticed + promote and r["events_lost"] == 0


def test_with_no_outage_nothing_is_resent_refused_or_unanswered():
    r = failover.run(sites=3, seconds=120, fail_at=10_000, members=100)[0]
    assert r["seconds_until_the_outage_was_noticed"] is None and r["events_sent_again_after_the_switch"] == 0
    assert r["gate_lookups_with_no_answer"] == 0 and r["signups_refused_during_the_outage"] == 0
    assert r["events_held_at_the_end"] == r["events_sent"] and r["most_events_waiting_at_once"] == 0


def test_writes_with_no_queue_behind_them_are_lost_for_as_long_as_the_copy_lags():
    r = failover.run(lag=7, signups_per_hour=3600, **SMALL_RUN)[0]  # one sign-up every second
    assert r["signups_lost"] == 7 == r["signups_lost_in_an_average_outage"]
    assert r["signups_refused_during_the_outage"] == r["seconds_until_writes_were_accepted_again"] == 80
    assert r["events_lost"] == 0  # the queued events in the same seven seconds were sent again


def test_a_slower_cloud_takes_longer_to_drain_the_queues_and_still_loses_nothing():
    quick = failover.run(capacity=100_000, **SMALL_RUN)[0]
    slow = failover.run(capacity=150, **SMALL_RUN)[0]
    assert quick["seconds_until_every_site_had_caught_up"] == quick["seconds_until_writes_were_accepted_again"]
    backlog, arriving = slow["most_events_waiting_at_once"], slow["events_per_second"]
    expected = slow["seconds_until_writes_were_accepted_again"] + backlog / (150 - arriving)
    assert abs(slow["seconds_until_every_site_had_caught_up"] - expected) <= 2
    assert slow["events_lost"] == 0 and slow["events_applied_twice"] == 0


def test_gates_go_unanswered_only_until_the_outage_is_noticed():
    runs = [failover.run(sites=27, seconds=140, fail_at=60, members=300, promote_seconds=40, seed=seed) for seed in range(6)]
    unanswered = [r["gate_lookups_with_no_answer"] for r, _ in runs]
    assert all(0 < r["gate_lookups_with_no_answer"] < r["gate_lookups"] for r, _ in runs)
    # 27 sites for the 20 seconds before the probe gives up on region A, at the peak-hour rate of cars: about 10
    expected = chain.washes_in_the_peak_hour() / 3600 * 20
    assert 9.5 < expected < 10.5 and 0.6 * expected < sum(unanswered) / len(unanswered) < 1.4 * expected
    timeline = runs[0][1]
    assert [moment["waiting"] for moment in timeline[:60]] == [0] * 60  # nothing queues while region A is up
    assert timeline[119]["waiting"] > timeline[61]["waiting"] > 0 and timeline[-1]["waiting"] == 0


# --- The saved results and the page -------------------------------------------------

def same(a, b):
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == pytest.approx(b) if isinstance(a, float) else a == b


def test_the_saved_rehearsal_is_what_the_code_gives_today():
    saved = json.loads((FOLDER / "failover_results.json").read_text(encoding="utf-8"))
    kept, timeline = failover.run()
    assert same(saved["sites_keep_acknowledged_events"], kept)
    assert same(saved["timeline"], [moment for moment in timeline if 240 <= moment["second"] <= 480])
    assert saved["chain"]["equipment_readings_per_second"] == chain.readings_per_second()


def test_the_figures_on_the_page_are_the_saved_results():
    page = " ".join((FOLDER / "README.md").read_text(encoding="utf-8").split())  # a figure may sit across a line break
    saved = json.loads((FOLDER / "failover_results.json").read_text(encoding="utf-8"))
    kept, forgetful, speed = saved["sites_keep_acknowledged_events"], saved["sites_forget_acknowledged_events"], saved["gate_speed_on_this_computer"]
    assert f"| Events sent by the 27 sites | {kept['events_sent']:,} | {forgetful['events_sent']:,} |" in page
    assert f"never copied to B | {kept['events_region_a_never_copied']:,} | {forgetful['events_region_a_never_copied']:,} |" in page
    assert f"after the switch | {kept['events_sent_again_after_the_switch']:,} | {forgetful['events_sent_again_after_the_switch']} |" in page
    assert f"at the end | {kept['events_lost']} | {forgetful['events_lost']:,} |" in page
    assert f"| Events applied twice | {kept['events_applied_twice']} | {forgetful['events_applied_twice']} |" in page
    assert (f"noticed after {kept['seconds_until_the_outage_was_noticed']} seconds and region B took writes after "
            f"{kept['seconds_until_writes_were_accepted_again']}") in page
    assert f"holding {kept['most_events_waiting_at_once']:,} events" in page
    assert f"caught up {kept['seconds_until_every_site_had_caught_up']} seconds after" in page
    assert f"{kept['gate_lookups_with_no_answer']} of the {kept['gate_lookups']} cars" in page
    assert f"{kept['signups_refused_during_the_outage']} sign-ups were refused" in page and kept["signups_lost"] == 0
    assert f"that is {kept['signups_lost_in_an_average_outage']} of a sign-up per outage" in page
    answers = speed["answers"]
    assert f"opened for {answers['open']:,}, asked {answers['pay']:,} to pay and sent {answers['attendant']} to the attendant" in page
    assert speed["median_ms"] < 0.05  # "about a hundredth of a millisecond", with room for a slower computer

    replayed = json.loads((FOLDER / "replay_results.json").read_text(encoding="utf-8"))
    caught = replayed["day_first_caught"]
    assert f"the same {replayed['events']:,} rows" in page and f"raised {replayed['alerts']} alerts" in page
    assert replayed["alerts_no_longer_flagged_at_the_end"] == 0 and f"out of {replayed['days_of_data']} |" in page
    for words, leak in [("Cash missing from the nightly deposit", "cash"), ("Sales on a login that was not on shift", "off_shift"),
                        ("Free washes", "free_washes"), ("Refunds that do not hold up", "refunds"),
                        ("One membership washing several cars", "shared_plans"), ("Members whose card keeps failing", "unpaid_members")]:
        assert f"| {words} | {caught[leak]} |" in page
    tests = len(re.findall(r"^def test_", (ROOT / "tests" / "test_opengate.py").read_text(encoding="utf-8"), re.M)) + 18
    assert f"has {tests} tests" in page  # 18 more than the functions: four of them run several times over
    assert "made up" in page and "nothing here has run on Azure yet" in page
