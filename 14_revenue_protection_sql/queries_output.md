# SQL answers

Written by `run_queries.py` from `queries.sql`. All data is made up.

## 1. Who gives away far more free washes than the people they work beside?

| employee_id | role | site | cars | free_washes | free_pct | peers_free_pct | times_peers | value_above_peers |
|---|---|---|---|---|---|---|---|---|
| 303 | attendant | Site 03 | 3303 | 314 | 9.51 | 1.34 | 7.10 | 3,679.91 |

## 2. Whose refunds do not hold up, and why?

| employee_id | role | site | suspect_refunds | amount | days_after_the_sale | sale_already_refunded | no_sale_behind_it | paid_out_in_cash |
|---|---|---|---|---|---|---|---|---|
| 204 | attendant | Site 02 | 74 | 1,065 | 43 | 22 | 9 | 74 |

## 3. Which logins rang up sales while their owner was off the schedule?

| employee_id | role | site | sales_off_shift | on_days | with_staff_discount | discount_given | first_seen | last_seen |
|---|---|---|---|---|---|---|---|---|
| 402 | assistant manager | Site 04 | 61 | 42 | 61 | 552.50 | 2025-06-06 | 2025-09-27 |

## 4. Month by month, how many member payments failed, and how many did the retries win back?

| month | members_billed | first_try_failed | won_back_on_retry | never_paid | won_back_pct | dues_lost |
|---|---|---|---|---|---|---|
| 2025-06 | 6400 | 331 | 200 | 131 | 60.40 | 3,770 |
| 2025-07 | 6377 | 344 | 216 | 128 | 62.80 | 3,712 |
| 2025-08 | 6388 | 408 | 240 | 168 | 58.80 | 4,920 |
| 2025-09 | 6360 | 409 | 252 | 157 | 61.60 | 4,486 |

## 5. Which members owe two or more months, were never cancelled, and are still washing? By site.

| site | members | months_unpaid | dues_unpaid | washes_since | wash_value_since |
|---|---|---|---|---|---|
| Site 01 | 6 | 13 | 390 | 48 | 730 |
| Site 02 | 6 | 16 | 432 | 69 | 890 |
| Site 03 | 6 | 15 | 490 | 72 | 1,180 |
| Site 04 | 6 | 17 | 558 | 86 | 1,475 |
| Site 05 | 6 | 15 | 450 | 54 | 815 |
| Site 06 | 6 | 15 | 466 | 85 | 1,340 |

## 6. When the bank deposit comes up short, who closed that night?

| employee_id | role | site | nights_closed | nights_short | short_pct | cash_short |
|---|---|---|---|---|---|---|
| 604 | attendant | Site 06 | 64 | 41 | 64 | 2,020 |

## 7. How did the cash shortage build up, week by week, at the site that is short?

| week_starting | nights_short | cash_short | running_total |
|---|---|---|---|
| 2025-06-01 | 0 | 0 | 0 |
| 2025-06-02 | 3 | 85 | 85 |
| 2025-06-09 | 3 | 160 | 245 |
| 2025-06-16 | 2 | 55 | 300 |
| 2025-06-23 | 2 | 65 | 365 |
| 2025-06-30 | 6 | 360 | 725 |
| 2025-07-07 | 2 | 120 | 845 |
| 2025-07-14 | 2 | 160 | 1,005 |
| 2025-07-21 | 2 | 90 | 1,095 |
| 2025-07-28 | 0 | 0 | 1,095 |
| 2025-08-04 | 4 | 240 | 1,335 |
| 2025-08-11 | 3 | 165 | 1,500 |
| 2025-08-18 | 4 | 170 | 1,670 |
| 2025-08-25 | 0 | 0 | 1,670 |
| 2025-09-01 | 3 | 145 | 1,815 |
| 2025-09-08 | 3 | 140 | 1,955 |
| 2025-09-15 | 1 | 25 | 1,980 |
| 2025-09-22 | 1 | 40 | 2,020 |

## 8. Which memberships are washing more than one car? The ten with the most extra washes.

| member_id | site | plan | days_washed | washes | days_with_repeat_washes | most_in_one_day | extra_washes | extra_value |
|---|---|---|---|---|---|---|---|---|
| 2247 | Site 02 | Ultimate | 42 | 87 | 27 | 4 | 45 | 900 |
| 3588 | Site 03 | Basic | 40 | 83 | 28 | 4 | 43 | 430 |
| 1999 | Site 01 | Deluxe | 33 | 69 | 23 | 4 | 36 | 540 |
| 5158 | Site 04 | Basic | 32 | 66 | 19 | 4 | 34 | 340 |
| 3113 | Site 02 | Deluxe | 36 | 69 | 18 | 4 | 33 | 495 |
| 4515 | Site 03 | Deluxe | 34 | 67 | 21 | 4 | 33 | 495 |
| 7886 | Site 06 | Deluxe | 40 | 73 | 17 | 4 | 33 | 495 |
| 1834 | Site 01 | Basic | 32 | 64 | 18 | 4 | 32 | 320 |
| 3238 | Site 02 | Deluxe | 36 | 68 | 17 | 4 | 32 | 480 |
| 1671 | Site 01 | Ultimate | 26 | 56 | 16 | 4 | 30 | 600 |

## 9. What is each leak worth, and what share of the total is it?

| leak | cases | amount | share_pct |
|---|---|---|---|
| Extra washes on shared memberships | 18 | 8,005 | 44.20 |
| Free washes above the peer rate | 1 | 3,679.91 | 20.30 |
| Dues owed by unpaid members never cancelled | 36 | 2,786 | 15.40 |
| Cash missing from deposits | 41 | 2,020 | 11.20 |
| Refunds that do not hold up | 74 | 1,065 | 5.90 |
| Discounts on sales rung up off shift | 61 | 552.50 | 3.10 |
| Total |  | 18,108.41 | 100 |
