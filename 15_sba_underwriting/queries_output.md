# SQL answers

Written by `analysis.py` from `queries.sql`. The loans are the SBA's public 7(a) records.

## 1. How did the 1.2 million loans approved in fiscal 2000 to 2019 end?

| ending | loans | pct_of_loans | approved_bn |
|---|---|---|---|
| Paid in full | 858257 | 69.4 | 223.7 |
| Charged off | 178804 | 14.5 | 30.7 |
| Cancelled before any money went out | 149022 | 12.1 | 41.5 |
| Still open | 49959 | 4 | 33.4 |
| Approved, not drawn yet | 42 | 0 | 0 |

## 2. Among loans old enough to judge (approved by fiscal 2012), do car washes lose more than other borrowers?

| borrower | loans_paid_out | charged_off | pct_charged_off | lost_per_100_approved |
|---|---|---|---|---|
| Car washes | 3445 | 708 | 20.6 | 11.6 |
| Every other industry | 729042 | 152801 | 21 | 10.6 |

## 3. Where do car washes rank among industries with at least 1,000 seasoned loans, worst losses first?

| place | industries | industry | loans_paid_out | lost_per_100_approved |
|---|---|---|---|---|
| 1 | 158 | Pet and Pet Supplies Stores | 1432 | 27.5 |
| 2 | 158 | Residential Remodelers | 5594 | 25.3 |
| 3 | 158 | Mortgage and Nonmortgage Loan Brokers | 1769 | 24.7 |
| 91 | 158 | Car Washes | 3445 | 11.6 |
| 156 | 158 | Pharmacies and Drug Stores | 2520 | 3.8 |
| 157 | 158 | Broilers and Other Meat Type Chicken Production | 2477 | 3.8 |
| 158 | 158 | Funeral Homes and Funeral Services | 1439 | 2.8 |

## 4. How much does the year a car wash loan was approved matter?

| approval_fy | loans_paid_out | charged_off | pct_charged_off | lost_per_100_approved | still_open | old_enough_to_judge |
|---|---|---|---|---|---|---|
| 2000 | 257 | 37 | 14.4 | 8.2 | 0 | yes |
| 2001 | 214 | 27 | 12.6 | 6.5 | 2 | yes |
| 2002 | 327 | 39 | 11.9 | 6.3 | 2 | yes |
| 2003 | 311 | 45 | 14.5 | 9.3 | 1 | yes |
| 2004 | 417 | 79 | 18.9 | 11.9 | 4 | yes |
| 2005 | 363 | 97 | 26.7 | 19.6 | 3 | yes |
| 2006 | 338 | 107 | 31.7 | 18.4 | 8 | yes |
| 2007 | 307 | 129 | 42 | 27.1 | 6 | yes |
| 2008 | 246 | 80 | 32.5 | 23.5 | 5 | yes |
| 2009 | 166 | 25 | 15.1 | 8.7 | 6 | yes |
| 2010 | 164 | 19 | 11.6 | 6.3 | 7 | yes |
| 2011 | 171 | 12 | 7 | 4.1 | 7 | yes |
| 2012 | 164 | 12 | 7.3 | 1.2 | 12 | yes |
| 2013 | 173 | 6 | 3.5 | 2.7 | 12 | too young |
| 2014 | 212 | 9 | 4.2 | 1.9 | 29 | too young |
| 2015 | 240 | 15 | 6.3 | 1.5 | 26 | too young |
| 2016 | 270 | 13 | 4.8 | 0.5 | 37 | too young |
| 2017 | 283 | 11 | 3.9 | 0.1 | 48 | too young |
| 2018 | 262 | 9 | 3.4 | 0.4 | 60 | too young |
| 2019 | 256 | 5 | 2 | 0.3 | 78 | too young |

## 5. Does the size of a seasoned car wash loan matter?

| loan_size | loans_paid_out | pct_charged_off | pct_lost_when_charged_off | avg_lost_per_100_approved |
|---|---|---|---|---|
| 1. Under $150,000 | 1177 | 24.6 | 80 | 19.7 |
| 2. $150,000 to $499,999 | 836 | 14.4 | 61.8 | 8.9 |
| 3. $500,000 to $2,000,000 | 1390 | 21.3 | 59.6 | 12.7 |
| 4. Over $2,000,000 | 42 | 4.8 | 38.5 | 1.8 |

## 6. For loans like this one, how often were they charged off and how much was lost?

| years | loans | charged_off | pct_charged_off | pct_lost_when_charged_off | avg_lost_per_100_approved | lost_per_100_dollars_weighted | pct_sba_guaranteed |
|---|---|---|---|---|---|---|---|
| Approved FY2000 to FY2004 and FY2009 to FY2012 | 953 | 135 | 14.2 | 54.7 | 7.74 | 7.76 | 75.7 |
| Approved FY2000 to FY2012 | 1387 | 295 | 21.3 | 59.6 | 12.68 | 12.78 | 75.2 |
| Approved FY2005 to FY2008 | 434 | 160 | 36.9 | 63.8 | 23.52 | 22.45 | 74.2 |

## 7. How long after approval were comparable loans charged off?

| year_of_loan | charged_off | pct_of_all_so_far |
|---|---|---|
| 2 | 2 | 0.7 |
| 3 | 3 | 1.7 |
| 4 | 14 | 6.4 |
| 5 | 22 | 13.9 |
| 6 | 18 | 20 |
| 7 | 24 | 28.1 |
| 8 | 41 | 42 |
| 9 | 37 | 54.6 |
| 10 | 20 | 61.4 |
| 11 | 32 | 72.2 |
| 12 | 22 | 79.7 |
| 13 | 21 | 86.8 |
| 14 | 19 | 93.2 |
| 15 | 6 | 95.3 |
| 16 | 6 | 97.3 |
| 17 | 3 | 98.3 |
| 18 | 1 | 98.6 |
| 19 | 3 | 99.7 |
| 21 | 1 | 100 |

## 8. What is the expected loss on a $1,000,000 loan, and how much of it is the lender's?

| years | expected_loss | falls_on_the_sba | falls_on_the_lender |
|---|---|---|---|
| Approved FY2000 to FY2004 and FY2009 to FY2012 | 77,439 | 58,652 | 18,787 |
| Approved FY2000 to FY2012 | 126,795 | 95,356 | 31,439 |
| Approved FY2005 to FY2008 | 235,173 | 174,433 | 60,740 |

## 9. Can loans be matched on their length too? Seasoned term loans in every industry, by the term on file.

| term_on_file | loans_paid_out | charged_off | pct_charged_off |
|---|---|---|---|
| Exactly 300 months | 36842 | 35 | 0.1 |
| 288 to 299 months | 3721 | 190 | 5.1 |

## 10. How many comparable loans still show a term of exactly 10, 15, 20 or 25 years?

| ending | loans | term_in_whole_years | pct_of_loans | pct_showing_20_years_or_more |
|---|---|---|---|---|
| Paid in full or still open | 1092 | 622 | 57 | 74.8 |
| Charged off | 295 | 2 | 0.7 | 29.8 |
