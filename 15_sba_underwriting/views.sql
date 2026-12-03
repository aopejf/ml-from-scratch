-- The loan history the memo rests on, as views over the loans table.
-- queries.sql and analysis.py only read these views. Written for SQLite.


-- Loans where money went out. A loan that was cancelled, or approved and never drawn, cannot be charged off,
-- so counting it would make every loss rate look better than it was.
CREATE VIEW disbursed AS
SELECT loan_id,
       approval_fy,
       gross_approval,
       sba_guaranteed,
       term_months,
       naics_code,
       revolver,
       status,
       approval_fy <= 2012               AS seasoned,           -- at least 14 years old when the file was cut
       status = 'CHGOFF'                 AS charged_off,
       charge_off_amount,
       charge_off_amount / gross_approval AS loss_per_dollar,   -- 0 for every loan that was not charged off
       CASE WHEN status = 'CHGOFF'
            THEN (julianday(charge_off_date) - julianday(approval_date)) / 365.25
       END                               AS years_to_charge_off
FROM loans
WHERE status IN ('PIF', 'CHGOFF', 'EXEMPT');


-- Car washes are NAICS industry 811192.
CREATE VIEW car_washes AS
SELECT *
FROM disbursed
WHERE naics_code = 811192;


-- Loans like the one being asked for: car wash term loans from half to double $1,000,000, old enough to judge.
-- Charge-offs come late (see query 7), so a loan approved after fiscal 2012 has not had time to show how it ends.
CREATE VIEW comparable AS
SELECT *
FROM car_washes
WHERE seasoned
  AND revolver = 0
  AND gross_approval BETWEEN 500000 AND 2000000;


-- The comparable loans cut three ways. "Base" is every seasoned year, good and bad together.
-- "Stress" is the loans approved in fiscal 2005 to 2008, which then met the 2008 recession. "Calm" is the rest.
CREATE VIEW cases AS
SELECT 'base' AS case_name, 'Approved FY2000 to FY2012' AS years, * FROM comparable
UNION ALL
SELECT 'stress', 'Approved FY2005 to FY2008', * FROM comparable WHERE approval_fy BETWEEN 2005 AND 2008
UNION ALL
SELECT 'calm', 'Approved FY2000 to FY2004 and FY2009 to FY2012', * FROM comparable WHERE approval_fy NOT BETWEEN 2005 AND 2008;


-- One row per case: how often a comparable loan was charged off, how much of it was lost when it was,
-- and the two multiplied, which is the average loss per dollar approved.
CREATE VIEW loss_rates AS
SELECT case_name,
       years,
       COUNT(*)                                                AS loans,
       SUM(charged_off)                                        AS charged_off,
       AVG(charged_off)                                        AS charge_off_rate,
       AVG(CASE WHEN charged_off THEN loss_per_dollar END)     AS loss_when_charged_off,
       AVG(loss_per_dollar)                                    AS expected_loss_rate,
       SUM(charge_off_amount) / SUM(gross_approval)            AS dollar_loss_rate,   -- big loans count for more
       SUM(sba_guaranteed) / SUM(gross_approval)               AS guaranteed_share
FROM cases
GROUP BY case_name, years;
