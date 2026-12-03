-- Six checks a revenue-protection analyst runs over a car wash chain's point-of-sale data.
-- Each check is a view: one row per employee, refund, sale, member or day, with a `flagged` column.
-- queries.sql reads these views to write the report. SQLite. All data is made up.


-- CHECK 1. Free washes. Is anyone giving away far more free washes than the people they work beside?
-- An employee is compared with everyone else at the same site, so a busy site is not held against them.
CREATE VIEW free_wash_check AS
WITH per_employee AS (
    SELECT employee_id,
           site_id,
           COUNT(*)                                                    AS cars,
           SUM(tender = 'comp')                                        AS free_washes,
           SUM(CASE WHEN tender = 'comp' THEN list_price ELSE 0 END)   AS free_value
    FROM transactions
    WHERE kind = 'sale'
    GROUP BY employee_id, site_id
),
with_peers AS (
    SELECT *,
           -- the site's totals minus this person's own: what their colleagues did
           1.0 * (SUM(free_washes) OVER site - free_washes) / (SUM(cars) OVER site - cars) AS peer_rate
    FROM per_employee
    WINDOW site AS (PARTITION BY site_id)
)
SELECT employee_id,
       site_id,
       cars,
       free_washes,
       ROUND(100.0 * free_washes / cars, 2)                            AS free_pct,
       ROUND(100.0 * peer_rate, 2)                                     AS peers_free_pct,
       ROUND(1.0 * free_washes / cars / peer_rate, 1)                  AS times_peers,
       -- the free washes beyond what a colleague would have given on the same number of cars, at list price
       ROUND(MAX(0, free_washes - peer_rate * cars) * free_value / NULLIF(free_washes, 0), 2) AS value_above_peers,
       (free_washes >= 20 AND free_washes >= 3 * peer_rate * cars)     AS flagged
FROM with_peers;


-- CHECK 2. Refunds. Does every refund reverse a real sale, once, on the day it was sold?
-- An honest refund happens minutes after the sale. Three things should never happen:
-- a refund with no sale behind it, a second refund of the same sale, or a refund days later.
CREATE VIEW refund_check AS
WITH matched AS (
    SELECT r.txn_id,
           r.site_id,
           r.employee_id,
           r.ts                                                               AS refunded_at,
           r.tender,
           -r.paid                                                            AS amount,
           s.txn_id                                                           AS sale_id,
           s.employee_id                                                      AS sold_by,
           CAST(julianday(date(r.ts)) - julianday(date(s.ts)) AS INTEGER)     AS days_after_sale,
           ROW_NUMBER() OVER (PARTITION BY r.refund_of ORDER BY r.ts, r.txn_id) AS refund_number
    FROM transactions r
    LEFT JOIN transactions s ON s.txn_id = r.refund_of AND s.kind = 'sale'
    WHERE r.kind = 'refund'
)
SELECT txn_id, site_id, employee_id, refunded_at, tender, amount, sale_id, sold_by, days_after_sale,
       CASE WHEN sale_id IS NULL      THEN 'no sale behind it'
            WHEN refund_number > 1    THEN 'sale already refunded'
            WHEN days_after_sale >= 1 THEN 'refunded days after the sale'
       END                                                                    AS reason,
       (sale_id IS NULL OR refund_number > 1 OR days_after_sale >= 1)         AS flagged
FROM matched;


-- CHECK 3. Off shift. Was the owner of the login on the schedule when the sale was rung up?
-- An anti-join: keep the sales that find no shift covering their site, employee, day and hour.
CREATE VIEW off_shift_check AS
SELECT t.txn_id,
       t.site_id,
       t.employee_id,
       t.ts,
       t.discount_code,
       t.list_price,
       t.discount,
       t.paid,
       1 AS flagged
FROM transactions t
LEFT JOIN shifts s
       ON s.employee_id = t.employee_id
      AND s.day = date(t.ts)
      AND CAST(strftime('%H', t.ts) AS INTEGER) >= s.start_hour
      AND CAST(strftime('%H', t.ts) AS INTEGER) <  s.end_hour
WHERE s.shift_id IS NULL;


-- CHECK 4. Failed payments.
-- Step one: fold the charge attempts into one row per member per month. Paid if any attempt went through.
CREATE VIEW billing_months AS
SELECT member_id,
       strftime('%Y-%m', charge_date)                                         AS month,
       MAX(amount)                                                            AS amount,
       COUNT(*)                                                               AS attempts,
       MAX(CASE WHEN attempt = 1 AND status = 'declined' THEN 1 ELSE 0 END)   AS first_try_failed,
       MAX(status = 'approved')                                               AS paid
FROM membership_charges
GROUP BY member_id, strftime('%Y-%m', charge_date);

-- Step two: runs of unpaid months in a row ("gaps and islands"). Number the months 1, 2, 3...; number each
-- member's unpaid months 1, 2, 3... in order; inside one unbroken run the two numbers move together, so
-- their difference is the same for every month in the run. That difference names the run.
CREATE VIEW unpaid_streaks AS
WITH unpaid AS (
    SELECT member_id, month, amount,
           CAST(substr(month, 1, 4) AS INTEGER) * 12 + CAST(substr(month, 6, 2) AS INTEGER) AS month_number
    FROM billing_months
    WHERE paid = 0
),
runs AS (
    SELECT *, month_number - ROW_NUMBER() OVER (PARTITION BY member_id ORDER BY month_number) AS run
    FROM unpaid
)
SELECT member_id,
       MIN(month)  AS first_unpaid_month,
       MAX(month)  AS last_unpaid_month,
       COUNT(*)    AS months_unpaid,
       SUM(amount) AS dues_unpaid
FROM runs
GROUP BY member_id, run;

-- Step three: members who owe two or more months in a row, were never cancelled, and what they washed meanwhile.
CREATE VIEW unpaid_member_check AS
SELECT u.member_id,
       m.site_id,
       m.plan,
       u.first_unpaid_month,
       u.months_unpaid,
       u.dues_unpaid,
       COUNT(t.txn_id)                AS washes_since,
       COALESCE(SUM(t.list_price), 0) AS wash_value_since,
       (u.months_unpaid >= 2 AND m.cancelled IS NULL) AS flagged
FROM unpaid_streaks u
JOIN members m USING (member_id)
LEFT JOIN transactions t
       ON t.member_id = u.member_id
      AND t.kind = 'sale'
      AND date(t.ts) >= u.first_unpaid_month || '-01'
GROUP BY u.member_id, m.site_id, m.plan, m.cancelled, u.first_unpaid_month, u.months_unpaid, u.dues_unpaid;


-- CHECK 5. Cash. Did the bank get what the tills say was taken in cash, and who closed on the days it did not?
CREATE VIEW cash_check AS
WITH tills AS (
    SELECT site_id, date(ts) AS day, SUM(paid) AS cash_expected   -- cash refunds are negative, so they net off
    FROM transactions
    WHERE tender = 'cash'
    GROUP BY site_id, date(ts)
)
SELECT d.site_id,
       d.day,
       COALESCE(t.cash_expected, 0)                             AS cash_expected,
       d.cash_deposited,
       ROUND(d.cash_deposited - COALESCE(t.cash_expected, 0), 2) AS difference,
       s.employee_id                                            AS closed_by,
       (d.cash_deposited - COALESCE(t.cash_expected, 0) <= -10) AS flagged   -- a few dollars either way is a miscount
FROM deposits d
LEFT JOIN tills t  ON t.site_id = d.site_id AND t.day = d.day
LEFT JOIN shifts s ON s.site_id = d.site_id AND s.day = d.day AND s.closes = 1;


-- CHECK 6. Shared memberships. A plan covers one car. Which memberships keep washing several cars a day?
CREATE VIEW shared_membership_check AS
WITH per_day AS (
    SELECT member_id,
           date(ts)                          AS day,
           COUNT(*)                          AS washes,
           SUM(list_price) - MAX(list_price) AS extra_value   -- every wash that day after the first
    FROM transactions
    WHERE tender = 'member' AND kind = 'sale'
    GROUP BY member_id, date(ts)
)
SELECT p.member_id,
       m.site_id,
       m.plan,
       COUNT(*)            AS days_washed,
       SUM(p.washes)       AS washes,
       SUM(p.washes > 1)   AS days_with_repeat_washes,
       MAX(p.washes)       AS most_in_one_day,
       SUM(p.washes - 1)   AS extra_washes,
       SUM(p.extra_value)  AS extra_value,
       (SUM(p.washes > 1) >= 5) AS flagged                    -- one rewash is normal; five repeat days is a pattern
FROM per_day p
JOIN members m USING (member_id)
GROUP BY p.member_id, m.site_id, m.plan;
