"""
The made-up chain OpenGate serves: 27 sites, their members and the plates on their cars.

Everything here is invented. Sites are "Site 01" to "Site 27", people are numbers, and plates are random
letters and digits that belong to nobody.
"""

import random
from datetime import date

SITES = 27
REGIONS = ["North", "Central", "South"]
MEMBERS = 60_000
DEVICES_PER_SITE = 40          # pumps, brushes, dryers, pay stations, the gate and its camera
SECONDS_BETWEEN_READINGS = 5
WASHES_ON_A_SATURDAY = 650     # per site
BUSY = [2, 4, 6, 8, 9, 10, 10, 9, 8, 8, 9, 8, 5, 3]  # how busy each hour is, 07:00 first: project 14's shape
PLANS = {"Basic": 22.0, "Deluxe": 30.0, "Ultimate": 38.0}
LETTERS = "ABCDEFGHJKLMNPRSTUVWXYZ"


def readings_per_second(sites=SITES):
    """Equipment readings the whole chain sends each second."""
    return sites * DEVICES_PER_SITE / SECONDS_BETWEEN_READINGS


def washes_in_the_peak_hour(sites=SITES):
    """Cars through the whole chain in its busiest hour on a Saturday."""
    return sites * WASHES_ON_A_SATURDAY * max(BUSY) / sum(BUSY)


def plate(rng):
    return "".join(rng.choice(LETTERS) for _ in range(3)) + f"{rng.randrange(10_000):04d}"


def build(db, members=MEMBERS, sites=SITES, seed=3, today=date(2026, 6, 6)):
    """Fill a store with the sites, one manager each, the members, their plates and three months of card charges.
    About 1 member in 50 has a card that has failed for the last two or three months and was never cancelled,
    and about 1 in 20 has cancelled. Returns the plates in member order."""
    rng = random.Random(seed)
    db.executemany("INSERT INTO sites VALUES (?, ?, ?)",
                   [(s, f"Site {s:02d}", REGIONS[(s - 1) * len(REGIONS) // sites]) for s in range(1, sites + 1)])
    db.executemany("INSERT INTO employees VALUES (?, ?, 'manager')", [(s * 100 + 1, s) for s in range(1, sites + 1)])
    months = [date(today.year, today.month - back, 1).isoformat() for back in (2, 1, 0)]
    plates, seen, people, charges = [], set(), [], []
    for member_id in range(1, members + 1):
        while (new := plate(rng)) in seen:
            pass
        seen.add(new)
        plates.append(new)
        plan = rng.choice(list(PLANS))
        cancelled = months[1] if rng.random() < 0.05 else None
        people.append((member_id, rng.randint(1, sites), plan, PLANS[plan], "2025-01-01", cancelled, None))
        failing = 0 if cancelled else rng.choice([2, 3]) if rng.random() < 0.02 else 0
        for index, month in enumerate(months):
            if cancelled and month >= cancelled:
                continue
            status = "declined" if index >= len(months) - failing else "approved"
            charges.append((member_id, month, PLANS[plan], 1, status))
    db.executemany("INSERT INTO members VALUES (?, ?, ?, ?, ?, ?, ?)", people)
    db.executemany("INSERT INTO plates VALUES (?, ?)", zip(plates, range(1, members + 1)))
    db.executemany("INSERT INTO membership_charges (member_id, charge_date, amount, attempt, status) VALUES (?, ?, ?, ?, ?)", charges)
    db.commit()
    return plates
