-- Ten questions about how SBA 7(a) loans to car washes have ended. Query 1 reads the loans table and the rest
-- read the views in views.sql.
-- Run them all with:  python analysis.py   (answers land in queries_output.md)
-- The database is data/sba.db (SQLite), written by load_data.py from the SBA's public loan files.


-- QUERY: 1. How did the 1.2 million loans approved in fiscal 2000 to 2019 end?
SELECT CASE status
           WHEN 'PIF'    THEN 'Paid in full'
           WHEN 'CHGOFF' THEN 'Charged off'
           WHEN 'EXEMPT' THEN 'Still open'
           WHEN 'CANCLD' THEN 'Cancelled before any money went out'
           WHEN 'COMMIT' THEN 'Approved, not drawn yet'
       END                                              AS ending,
       COUNT(*)                                         AS loans,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct_of_loans,
       ROUND(SUM(gross_approval) / 1e9, 1)              AS approved_bn
FROM loans
GROUP BY status
ORDER BY loans DESC;


-- QUERY: 2. Among loans old enough to judge (approved by fiscal 2012), do car washes lose more than other borrowers?
SELECT CASE WHEN naics_code = 811192 THEN 'Car washes' ELSE 'Every other industry' END AS borrower,
       COUNT(*)                                                  AS loans_paid_out,
       SUM(charged_off)                                          AS charged_off,
       ROUND(100.0 * AVG(charged_off), 1)                        AS pct_charged_off,
       ROUND(100.0 * SUM(charge_off_amount) / SUM(gross_approval), 1) AS lost_per_100_approved
FROM disbursed
WHERE seasoned
GROUP BY borrower;


-- QUERY: 3. Where do car washes rank among industries with at least 1,000 seasoned loans, worst losses first?
WITH by_industry AS (
    SELECT naics_code,
           COUNT(*)                                     AS loans_paid_out,
           SUM(charge_off_amount) / SUM(gross_approval) AS dollar_loss_rate
    FROM disbursed
    WHERE seasoned
      AND naics_code IS NOT NULL
    GROUP BY naics_code
    HAVING COUNT(*) >= 1000
), ranked AS (
    SELECT *,
           RANK() OVER (ORDER BY dollar_loss_rate DESC) AS place,
           COUNT(*) OVER ()                             AS industries
    FROM by_industry
)
SELECT r.place,
       r.industries,
       i.industry,
       r.loans_paid_out,
       ROUND(100.0 * r.dollar_loss_rate, 1) AS lost_per_100_approved
FROM ranked r
JOIN industries i USING (naics_code)
WHERE r.place <= 3 OR r.place > r.industries - 3 OR r.naics_code = 811192
ORDER BY r.place;


-- QUERY: 4. How much does the year a car wash loan was approved matter?
SELECT approval_fy,
       COUNT(*)                                                       AS loans_paid_out,
       SUM(charged_off)                                               AS charged_off,
       ROUND(100.0 * AVG(charged_off), 1)                             AS pct_charged_off,
       ROUND(100.0 * SUM(charge_off_amount) / SUM(gross_approval), 1) AS lost_per_100_approved,
       SUM(status = 'EXEMPT')                                         AS still_open,
       CASE WHEN seasoned THEN 'yes' ELSE 'too young' END             AS old_enough_to_judge
FROM car_washes
GROUP BY approval_fy
ORDER BY approval_fy;


-- QUERY: 5. Does the size of a seasoned car wash loan matter?
SELECT CASE WHEN gross_approval <  150000 THEN '1. Under $150,000'
            WHEN gross_approval <  500000 THEN '2. $150,000 to $499,999'
            WHEN gross_approval <= 2000000 THEN '3. $500,000 to $2,000,000'
            ELSE                               '4. Over $2,000,000'
       END                                                            AS loan_size,
       COUNT(*)                                                       AS loans_paid_out,
       ROUND(100.0 * AVG(charged_off), 1)                             AS pct_charged_off,
       ROUND(100.0 * AVG(CASE WHEN charged_off THEN loss_per_dollar END), 1) AS pct_lost_when_charged_off,
       ROUND(100.0 * AVG(loss_per_dollar), 1)                         AS avg_lost_per_100_approved
FROM car_washes
WHERE seasoned
GROUP BY loan_size
ORDER BY loan_size;


-- QUERY: 6. For loans like this one, how often were they charged off and how much was lost?
SELECT years,
       loans,
       charged_off,
       ROUND(100.0 * charge_off_rate, 1)       AS pct_charged_off,
       ROUND(100.0 * loss_when_charged_off, 1) AS pct_lost_when_charged_off,
       ROUND(100.0 * expected_loss_rate, 2)    AS avg_lost_per_100_approved,
       ROUND(100.0 * dollar_loss_rate, 2)      AS lost_per_100_dollars_weighted,
       ROUND(100.0 * guaranteed_share, 1)      AS pct_sba_guaranteed
FROM loss_rates
ORDER BY expected_loss_rate;


-- QUERY: 7. How long after approval were comparable loans charged off?
WITH by_year AS (
    SELECT CAST(years_to_charge_off AS INTEGER) + 1 AS year_of_loan,
           COUNT(*)                                 AS charged_off
    FROM comparable
    WHERE years_to_charge_off IS NOT NULL
    GROUP BY year_of_loan
)
SELECT year_of_loan,
       charged_off,
       ROUND(100.0 * SUM(charged_off) OVER (ORDER BY year_of_loan) / SUM(charged_off) OVER (), 1) AS pct_of_all_so_far
FROM by_year
ORDER BY year_of_loan;


-- QUERY: 8. What is the expected loss on a $1,000,000 loan, and how much of it is the lender's?
SELECT years,
       ROUND(1000000 * expected_loss_rate)                          AS expected_loss,
       ROUND(1000000 * expected_loss_rate * guaranteed_share)       AS falls_on_the_sba,
       ROUND(1000000 * expected_loss_rate * (1 - guaranteed_share)) AS falls_on_the_lender
FROM loss_rates
ORDER BY expected_loss_rate;


-- QUERY: 9. Can loans be matched on their length too? Seasoned term loans in every industry, by the term on file.
-- A loan of exactly 300 months should not be fifty times safer than one of 299. The term on file depends on how
-- the loan ended, so it cannot be used to pick comparable loans.
SELECT CASE WHEN term_months = 300 THEN 'Exactly 300 months' ELSE '288 to 299 months' END AS term_on_file,
       COUNT(*)                           AS loans_paid_out,
       SUM(charged_off)                   AS charged_off,
       ROUND(100.0 * AVG(charged_off), 1) AS pct_charged_off
FROM disbursed
WHERE seasoned
  AND revolver = 0
  AND term_months BETWEEN 288 AND 300
GROUP BY term_on_file
ORDER BY term_on_file DESC;


-- QUERY: 10. How many comparable loans still show a term of exactly 10, 15, 20 or 25 years?
SELECT CASE WHEN charged_off THEN 'Charged off' ELSE 'Paid in full or still open' END AS ending,
       COUNT(*)                                                   AS loans,
       SUM(term_months IN (120, 180, 240, 300))                   AS term_in_whole_years,
       ROUND(100.0 * AVG(term_months IN (120, 180, 240, 300)), 1) AS pct_of_loans,
       ROUND(100.0 * AVG(term_months >= 240), 1)                  AS pct_showing_20_years_or_more
FROM comparable
GROUP BY ending
ORDER BY ending DESC;
