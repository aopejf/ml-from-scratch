-- The tables a point-of-sale system keeps for a car wash chain. SQLite.
-- make_data.py runs this file, fills the tables with made-up data, then runs checks.sql.

CREATE TABLE sites (
    site_id   INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    region    TEXT NOT NULL
);

CREATE TABLE employees (
    employee_id INTEGER PRIMARY KEY,
    site_id     INTEGER NOT NULL REFERENCES sites,
    role        TEXT NOT NULL CHECK (role IN ('manager', 'assistant manager', 'attendant'))
);

-- The schedule: who was on, where, and between which hours. One person per day closes the site.
CREATE TABLE shifts (
    shift_id    INTEGER PRIMARY KEY,
    employee_id INTEGER NOT NULL REFERENCES employees,
    site_id     INTEGER NOT NULL REFERENCES sites,
    day         TEXT NOT NULL,                  -- 2025-06-01
    start_hour  INTEGER NOT NULL,               -- 7 means 07:00
    end_hour    INTEGER NOT NULL,               -- 14 means the shift ends at 14:00
    closes      INTEGER NOT NULL DEFAULT 0      -- 1 for the person who counts the cash and makes the deposit
);

CREATE TABLE members (
    member_id     INTEGER PRIMARY KEY,
    site_id       INTEGER NOT NULL REFERENCES sites,
    plan          TEXT NOT NULL,                -- which wash the unlimited plan covers
    monthly_price REAL NOT NULL,
    joined        TEXT NOT NULL,
    cancelled     TEXT,                         -- empty while the membership is live
    sold_by       INTEGER REFERENCES employees
);

-- Every car through the tunnel is a 'sale' row, including member washes and free washes (paid = 0).
-- A refund is its own row with a negative amount, pointing at the sale it reverses.
CREATE TABLE transactions (
    txn_id        INTEGER PRIMARY KEY,
    site_id       INTEGER NOT NULL REFERENCES sites,
    employee_id   INTEGER NOT NULL REFERENCES employees,   -- whose login rang it up
    ts            TEXT NOT NULL,                           -- 2025-06-01 09:41:07
    kind          TEXT NOT NULL CHECK (kind IN ('sale', 'refund')),
    package       TEXT,
    list_price    REAL NOT NULL,
    discount_code TEXT,                                    -- COUPON5, STAFF, or the reason for a free wash
    discount      REAL NOT NULL,
    paid          REAL NOT NULL,                           -- list_price - discount; negative on a refund
    tender        TEXT NOT NULL CHECK (tender IN ('card', 'cash', 'member', 'comp')),
    member_id     INTEGER REFERENCES members,
    refund_of     INTEGER REFERENCES transactions
);

-- One row per attempt to charge a member's card. A failed charge is retried twice.
CREATE TABLE membership_charges (
    charge_id   INTEGER PRIMARY KEY,
    member_id   INTEGER NOT NULL REFERENCES members,
    charge_date TEXT NOT NULL,
    amount      REAL NOT NULL,
    attempt     INTEGER NOT NULL,                          -- 1, then retries 2 and 3
    status      TEXT NOT NULL CHECK (status IN ('approved', 'declined'))
);

-- What the bank says arrived from each site's cash drawer each day.
CREATE TABLE deposits (
    site_id        INTEGER NOT NULL REFERENCES sites,
    day            TEXT NOT NULL,
    cash_deposited REAL NOT NULL,
    PRIMARY KEY (site_id, day)
);

CREATE INDEX transactions_employee ON transactions (employee_id);
CREATE INDEX transactions_member   ON transactions (member_id);
CREATE INDEX transactions_refund   ON transactions (refund_of);
CREATE INDEX shifts_employee_day   ON shifts (employee_id, day);
CREATE INDEX charges_member        ON membership_charges (member_id, charge_date);
