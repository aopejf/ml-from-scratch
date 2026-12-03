-- The report: nine questions answered from the views in checks.sql.
-- Run them all with:  python run_queries.py   (answers land in queries_output.md)
-- The database is data/pos.db (SQLite), written by make_data.py. All data is made up.


-- QUERY: 1. Who gives away far more free washes than the people they work beside?
SELECT e.employee_id,
       e.role,
       s.name              AS site,
       c.cars,
       c.free_washes,
       c.free_pct,
       c.peers_free_pct,
       c.times_peers,
       c.value_above_peers
FROM free_wash_check c
JOIN employees e USING (employee_id)
JOIN sites s ON s.site_id = c.site_id
WHERE c.flagged
ORDER BY c.value_above_peers DESC;


-- QUERY: 2. Whose refunds do not hold up, and why?
SELECT e.employee_id,
       e.role,
       s.name                                         AS site,
       COUNT(*)                                       AS suspect_refunds,
       SUM(c.amount)                                  AS amount,
       SUM(c.reason = 'refunded days after the sale') AS days_after_the_sale,
       SUM(c.reason = 'sale already refunded')        AS sale_already_refunded,
       SUM(c.reason = 'no sale behind it')            AS no_sale_behind_it,
       SUM(c.tender = 'cash')                         AS paid_out_in_cash
FROM refund_check c
JOIN employees e USING (employee_id)
JOIN sites s ON s.site_id = c.site_id
WHERE c.flagged
GROUP BY e.employee_id, e.role, s.name
ORDER BY amount DESC;


-- QUERY: 3. Which logins rang up sales while their owner was off the schedule?
SELECT e.employee_id,
       e.role,
       s.name                            AS site,
       COUNT(*)                          AS sales_off_shift,
       COUNT(DISTINCT date(c.ts))        AS on_days,
       SUM(c.discount_code = 'STAFF')    AS with_staff_discount,
       SUM(c.discount)                   AS discount_given,
       MIN(date(c.ts))                   AS first_seen,
       MAX(date(c.ts))                   AS last_seen
FROM off_shift_check c
JOIN employees e USING (employee_id)
JOIN sites s ON s.site_id = c.site_id
GROUP BY e.employee_id, e.role, s.name
ORDER BY discount_given DESC;


-- QUERY: 4. Month by month, how many member payments failed, and how many did the retries win back?
SELECT month,
       COUNT(*)                                                               AS members_billed,
       SUM(first_try_failed)                                                  AS first_try_failed,
       SUM(first_try_failed AND paid)                                         AS won_back_on_retry,
       SUM(NOT paid)                                                          AS never_paid,
       ROUND(100.0 * SUM(first_try_failed AND paid) / SUM(first_try_failed), 1) AS won_back_pct,
       SUM(CASE WHEN NOT paid THEN amount ELSE 0 END)                         AS dues_lost
FROM billing_months
GROUP BY month
ORDER BY month;


-- QUERY: 5. Which members owe two or more months, were never cancelled, and are still washing? By site.
SELECT s.name                  AS site,
       COUNT(*)                AS members,
       SUM(c.months_unpaid)    AS months_unpaid,
       SUM(c.dues_unpaid)      AS dues_unpaid,
       SUM(c.washes_since)     AS washes_since,
       SUM(c.wash_value_since) AS wash_value_since
FROM unpaid_member_check c
JOIN sites s USING (site_id)
WHERE c.flagged
GROUP BY s.name
ORDER BY s.name;


-- QUERY: 6. When the bank deposit comes up short, who closed that night?
SELECT e.employee_id,
       e.role,
       s.name                                                      AS site,
       COUNT(*)                                                    AS nights_closed,
       SUM(c.flagged)                                              AS nights_short,
       ROUND(100.0 * SUM(c.flagged) / COUNT(*))                    AS short_pct,
       SUM(CASE WHEN c.flagged THEN -c.difference ELSE 0 END)      AS cash_short
FROM cash_check c
JOIN employees e ON e.employee_id = c.closed_by
JOIN sites s ON s.site_id = c.site_id
GROUP BY e.employee_id, e.role, s.name
HAVING SUM(c.flagged) > 0
ORDER BY cash_short DESC;


-- QUERY: 7. How did the cash shortage build up, week by week, at the site that is short?
WITH short_site AS (
    SELECT site_id
    FROM cash_check
    WHERE flagged
    GROUP BY site_id
    ORDER BY SUM(difference)
    LIMIT 1
),
weekly AS (
    SELECT MIN(day)                                               AS week_starting,
           SUM(flagged)                                           AS nights_short,
           SUM(CASE WHEN flagged THEN -difference ELSE 0 END)     AS cash_short
    FROM cash_check
    WHERE site_id = (SELECT site_id FROM short_site)
    GROUP BY strftime('%Y-%W', day)
)
SELECT week_starting,
       nights_short,
       cash_short,
       SUM(cash_short) OVER (ORDER BY week_starting) AS running_total
FROM weekly
ORDER BY week_starting;


-- QUERY: 8. Which memberships are washing more than one car? The ten with the most extra washes.
SELECT c.member_id,
       s.name    AS site,
       c.plan,
       c.days_washed,
       c.washes,
       c.days_with_repeat_washes,
       c.most_in_one_day,
       c.extra_washes,
       c.extra_value
FROM shared_membership_check c
JOIN sites s USING (site_id)
WHERE c.flagged
ORDER BY c.extra_washes DESC, c.member_id
LIMIT 10;


-- QUERY: 9. What is each leak worth, and what share of the total is it?
WITH leaks AS (
    SELECT 1 AS n, 'Free washes above the peer rate' AS leak, COUNT(*) AS cases, SUM(value_above_peers) AS amount
    FROM free_wash_check WHERE flagged
    UNION ALL
    SELECT 2, 'Refunds that do not hold up', COUNT(*), SUM(amount)
    FROM refund_check WHERE flagged
    UNION ALL
    SELECT 3, 'Discounts on sales rung up off shift', COUNT(*), SUM(discount)
    FROM off_shift_check
    UNION ALL
    SELECT 4, 'Dues owed by unpaid members never cancelled', COUNT(*), SUM(dues_unpaid)
    FROM unpaid_member_check WHERE flagged
    UNION ALL
    SELECT 5, 'Cash missing from deposits', COUNT(*), -SUM(difference)
    FROM cash_check WHERE flagged
    UNION ALL
    SELECT 6, 'Extra washes on shared memberships', COUNT(*), SUM(extra_value)
    FROM shared_membership_check WHERE flagged
),
report AS (
    SELECT n, leak, cases, ROUND(amount, 2) AS amount, ROUND(100.0 * amount / SUM(amount) OVER (), 1) AS share_pct
    FROM leaks
    UNION ALL
    SELECT 99, 'Total', NULL, ROUND(SUM(amount), 2), 100.0
    FROM leaks
)
SELECT leak, cases, amount, share_pct
FROM report
ORDER BY n = 99, amount DESC;
