# Where is the money leaking? Six SQL checks on a car wash chain's tills

A car wash loses money in quiet ways: free washes handed to friends, refunds of sales that never happened,
members whose card stopped working months ago and who still drive through. This project looks for six of them
in four months of point-of-sale data from six sites, using nothing but SQL.

> **All the data is made up.** `make_data.py` invents the chain. No real company, site, employee or customer is
> involved. Six problems are planted in the data on purpose, and the script writes down what it planted, so the
> SQL can be marked: did it find every one, and did it accuse anyone it should not have?

**[Read the checks](checks.sql)** &nbsp;|&nbsp; **[Read the report queries](queries.sql)** &nbsp;|&nbsp;
**[See the answers](queries_output.md)**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="result_dark.png">
  <img src="result.png" alt="Free washes by employee, deposits night by night, failed payments by month, and what each leak is worth">
</picture>

## What it found

235,767 transactions, 7,200 members and 27,811 card charges over 120 days (1 June to 28 September 2025). Every planted
problem was found, to the cent, and nobody else was flagged.

| # | Check | What turned up | Worth |
|---|---|---|---|
| 1 | Free washes | Employee 303 at Site 03 gave away 314 washes: 9.5% of the cars they rang up, against 1.3% for colleagues at the same site | $3,680 above the colleagues' rate |
| 2 | Refunds | Employee 204 at Site 02 paid out 74 cash refunds that do not hold up: 43 came days after the sale, 22 were for a sale already refunded, 9 had no sale behind them | $1,065 |
| 3 | Off-shift logins | The login of assistant manager 402 at Site 04 rang up 61 sales on 42 days when 402 was not on the schedule, every one with the staff discount | $553 of discount |
| 4 | Failed payments | 36 members owe two or more months in a row and were never cancelled. They have washed 414 times since they stopped paying | $2,786 of dues |
| 5 | Cash | Site 06's bank deposit was short on 41 nights. Employee 604 closed on all 41. On the 56 nights anyone else closed, it was never out by more than $5 | $2,020 |
| 6 | Shared memberships | 18 memberships, each good for one car, washed more than one car a day on five or more days: 547 extra washes | $8,005 at list price |

Together that is $18,108 in four months. The last query in the report puts the six side by side with each one's share.

Check 4 also answers a wider question: when a member's card is declined, the retries win the payment back 61% of
the time (908 of 1,492). The other 39% is where members should be cancelled or chased, and 36 were not.

## How each check works

Each check is a view in [`checks.sql`](checks.sql) with one row per employee, refund, sale, member or day, and a
`flagged` column. The report in [`queries.sql`](queries.sql) only reads those views.

| Check | The idea | The SQL it uses |
|---|---|---|
| 1. Free washes | Compare each employee with everyone else at their own site, leaving the employee out of the comparison, so a busy site is not held against them. Flag three times the colleagues' rate | A named window (`SUM(...) OVER site`) puts the site total next to each row, and subtracting the row's own number leaves the colleagues |
| 2. Refunds | Match every refund to the sale it reverses. An honest refund has a sale, is the first refund of that sale, and happens the same day | A self-join from refund to sale, `ROW_NUMBER()` to count refunds of the same sale, and a date difference |
| 3. Off shift | Keep the sales that find no shift covering that employee, day and hour | An anti-join: `LEFT JOIN shifts ... WHERE s.shift_id IS NULL`, joined on a range of hours |
| 4. Failed payments | Fold the charge attempts into one row per member per month, then find runs of unpaid months in a row | Conditional aggregation, then "gaps and islands": month number minus `ROW_NUMBER()` is the same for every month in one unbroken run |
| 5. Cash | Add up the cash the tills took each day, set it against the bank deposit, and look up who closed | A reconciliation: two sources joined on site and day, with the closer joined from the schedule |
| 6. Shared memberships | Count washes per membership per day, then count the days with more than one | Aggregation in two levels, per day and then per member |
| The report | Nine questions, ending with what each leak is worth | Common table expressions, `UNION ALL`, a running total (`SUM() OVER (ORDER BY ...)`) and share of total (`SUM() OVER ()`) |

## Checked

`tests/test_revenue_protection.py` has 18 tests. They run on a smaller copy of the chain so they finish in seconds.

- **Against the answer key.** `make_data.py` records who it made the culprit and how much it planted. Each check
  must name the same employee or the same members, with the same count and the same dollars to the cent.
- **No false alarms.** With nothing planted, none of the six checks flags anyone.
- **Other culprits.** With different random seeds the problems land on different people at different sites. They
  are found just the same.
- **A second opinion.** pandas works out the free-wash rates, the cash differences and the failed-payment months
  its own way. The SQL has to agree.
- **Cases small enough to check by hand.** A run of unpaid months that a paid month breaks in two, a run that
  crosses the new year, a sale in the hour a shift ends, one refund of each bad kind.

I also broke `checks.sql` on purpose six times to see whether the tests would notice: a wrong refund threshold, a
shift that includes its last hour, unpaid runs that never split, card sales counted as cash, colleagues taken from
the whole chain instead of the site, and a looser sharing rule. The tests failed all six times. That was done once
by hand and is not part of the automatic run.

## Run it

```powershell
python make_data.py
```

```powershell
python run_queries.py
```

```powershell
python chart.py
```

`make_data.py` writes `data/pos.db` (about 24 MB, so it is not stored in the repository) and `data/answer_key.json`.
SQLite comes with Python, so there is nothing extra to install beyond the packages in the main README. To try
queries of your own, open `data/pos.db` in any SQLite tool.

## Files

- `schema.sql`: the seven tables.
- `make_data.py`: invents the chain, plants the six problems and writes the answer key.
- `checks.sql`: the six checks, as views.
- `queries.sql`, `run_queries.py`, `queries_output.md`: the nine report questions and their answers.
- `chart.py`: draws `result.png` from the views.

## Limits

- The data is made up and I wrote the rules that planted the problems, so this shows that the SQL works, not that
  it would catch a real thief. Real leaks are smaller, slower and mixed in with honest mess: shift swaps nobody
  entered, rewashes, refunds a manager approved by phone.
- A flag is a reason to look, not proof. The cash check points at whoever closed, but anyone on the shift could have
  taken the money. An off-shift sale might be a covered shift. Several cars on one membership might be a family
  who were told that was fine.
- The cut-offs are mine: three times the colleagues' rate, $10 short, five repeat days, two unpaid months. On real
  data each one would need setting against how many false alarms the business can stand.
- The dollar figures are not all the same kind of money. Missing cash and bad refunds are cash that left. Free
  washes and shared memberships are priced at list price, and most of those cars would not have paid full price
  otherwise, so the biggest number in the chart is also the softest.
- With six sites and ten people at each, one person stands out easily. A site where several people do the same
  thing would raise the colleagues' rate and hide all of them from check 1.
- It is written for SQLite. The date functions (`strftime`, `julianday`) and summing a true-or-false test would
  need small changes for PostgreSQL or SQL Server. The window functions and the joins would not.
- Four months is too short to see anything seasonal, and there is no weather, no price change and no staff turnover.
