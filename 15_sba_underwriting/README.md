# Would you lend a car wash $1,000,000? A credit memo built on 1.2 million SBA loans

A buyer asks a bank for an SBA 7(a) loan to buy a car wash. This project does the underwriter's job on that
request. It works out whether the wash can make the payments, looks up how loans like it have ended, and writes
the credit memo with a decision and an expected loss in dollars.

> **The loan history is real and the borrower is made up.** The history is the SBA's public record of every 7(a)
> loan approved in fiscal 2000 to 2019, as it stood on 30 September 2026
> ([data.sba.gov](https://data.sba.gov/dataset/7a-504-foia)). The borrower in `borrower.json` is invented: no real
> business, person or application is behind it. The interest rate, the coverage floors and the stress case are my
> assumptions. They are not SBA rules and not a quote of today's rates.

**[Read the credit memo](MEMO.md)** &nbsp;|&nbsp; **[Read the SQL](views.sql)** &nbsp;|&nbsp;
**[See the answers](queries_output.md)** &nbsp;|&nbsp; **[Download the Excel model](sba_underwriting.xlsx)**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="result_dark.png">
  <img src="result.png" alt="Charge-off rates by year of approval, when charge-offs happen, expected loss on $1,000,000 in three cases, and coverage for the loan asked for and the loan offered">
</picture>

## What it found

**The decision: do not lend $1,000,000, offer $825,000.** As the wash trades today it covers the payments on
$1,000,000 1.51 times. With revenue down 15% and the rate up two points together, that falls to 0.83. $825,000 is
the largest loan, in steps of $25,000, that still makes its payments in that case (1.00). Going by how comparable
loans have ended, the expected loss on $825,000 is about $105,000. About $26,000 of that falls on the lender and
the rest on the SBA's guarantee.

**What 1,236,084 loans say about car washes.** 1,087,020 of them were paid out, 5,141 to car washes.

| Question | Answer |
|---|---|
| Are car washes a bad risk? | About average. Of loans old enough to judge, 20.6% of car wash loans were charged off against 21.0% for every other industry. They lost a little more of the money lent: $11.60 of every $100 against $10.60. Among 158 industries with at least 1,000 such loans, car washes come 91st, counting from the worst |
| What moved the result most? | The year. 42% of car wash loans approved in fiscal 2007 were charged off, and 12% of those approved in 2002. Car washes rose and fell with every other 7(a) loan, as the first panel of the chart shows |
| How have loans like this one ended? | Of 1,387 car wash term loans of $500,000 to $2,000,000, 295 were charged off (21%). Those lost 60% of the amount approved on average. Together that is 12.7 cents lost for every dollar lent |
| What if the loan meets a recession? | Of the 434 approved in fiscal 2005 to 2008, 37% were charged off and lost 64%: 23.5 cents on the dollar |
| When do the losses show? | Late. The middle charge-off came 8.7 years after approval, and only 28% came in the first seven years |

Two things in the data changed the method.

**Young loans prove little.** Car wash loans approved since 2013 look safe: 2% to 6% charged off so far. But a
loan approved in 2019 is seven years old, and only 28% of the older loans' charge-offs had happened by that age.
By 14 years, 93% had. Loans approved in the calm years show the same timing as the rest (their middle charge-off
also came at 8.7 years), so the 2008 recession alone does not explain it. Every loss rate here is worked out on
loans approved by fiscal 2012, and the chart marks the newer ones as too young to judge.

**The file cannot tell a 25-year loan from a shorter one.** The buyer wants 25 years, and loans that long ought to
be compared with loans that long. The term on file rules that out. Of 36,842 older term loans in every industry
with a term of exactly 300 months, 35 were charged off (0.1%). Of the 3,721 with 288 to 299 months, 190 were
(5.1%). Among the comparable loans, 622 of the 1,092 that were paid off or are still open show a term of exactly
10, 15, 20 or 25 years. 2 of the 295 charged-off ones do. The term on file looks like the last term the loan had
after any workout, so picking loans by it would sort them by how they ended. The comparable loans are therefore
of every length, and Limits says what that costs.

## How it works

| Step | File | What it does |
|---|---|---|
| 1 | `get_data.py` | Downloads the SBA's two loan files and its data dictionary (about 575 MB) |
| 2 | `load_data.py` | Loads eleven columns into SQLite. Borrower and bank names and addresses are not loaded |
| 3 | [`views.sql`](views.sql) | Five views, each built on the one before: loans that were paid out, car washes, loans comparable to this request, the three cases, and one row of loss rates per case |
| 4 | [`queries.sql`](queries.sql) | Ten questions answered from the views. Uses window functions (share of total, `RANK`, a running total), common table expressions, `HAVING` and `CASE` |
| 5 | `underwriting.py` | The loan payment, cash available, coverage, the stress test, the largest loan that passes, and the expected loss |
| 6 | `analysis.py` | Runs it all and writes `queries_output.md` and `results.json` |
| 7 | `build_excel.py` | Writes the same sums as live Excel formulas, so a credit officer can change an assumption and watch the decision move |

**Expected loss** is three numbers multiplied: how often a comparable loan was charged off, the share of the
amount approved that was lost when it was, and the size of this loan. The lender's part is what the SBA guarantee
did not cover on comparable loans, about a quarter.

**The largest loan that passes** comes straight from the payment formula. A coverage floor fixes the biggest
payment the cash can carry, and the formula turned round gives the loan that payment repays. It is done twice,
once for the wash as it trades and once for the stress case, and the smaller answer wins.

## Checked

`tests/test_sba_underwriting.py` has 30 tests. They run without the SBA files, on small tables built
inside the tests.

- **Cases small enough to check by hand.** Four loans whose loss rates can be worked out on paper. Loans on each
  edge of the size band and a dollar outside it. A cancelled loan, which must not count. A charge-off dated eight
  years to the day after approval.
- **A second opinion.** pandas works out the loss rates for 4,000 random loans its own way. The SQL has to agree.
- **Known answers.** $100,000 at 6% over 30 years costs $599.55 a month. Paying a loan down month by month must
  leave nothing owed at the end.
- **The decision rule.** The largest loan sits exactly on a floor, and one dollar more fails. The offer is never
  above it. A wash with half the revenue is declined, and so is a request for a dollar more than twice the offer.
- **The write-up.** The tests pull every dollar figure, percentage and ratio out of the memo and this page and
  check that each is a figure in `results.json` or `borrower.json`. That catches a stale or mistyped number. It
  cannot catch a right number in the wrong sentence. `results.json` is also rebuilt and compared: the borrower's
  side on every run, the loan history only where the SBA files are, so GitHub's automatic run skips that part.
- **Excel against Python.** `check_excel.ps1` opens the workbook in Excel, reads 32 figures for the loan asked
  for and the loan offered, and compares each with Python's. All agree. This one needs Excel, so it is run by hand.

`break_it.py` breaks the code on purpose 21 times, one line at a time, and runs the tests after each. Eleven
breaks are in the SQL (counting cancelled loans, letting credit lines in, moving the cut-off a year later, running
the recession years to 2009). Eight are in the borrower's sums (the payment formula one month short, the offer
rounded up, the lender's and the SBA's parts swapped) and two are in the loader. The tests fail all 21 times, each
time on a test other than the comparison with `results.json`. The first run caught 20. Nothing noticed when I
loosened the decline rule from half the request to a quarter, so I added a test for it. The script takes about
three minutes and is not part of the automatic run.

An independent review then asked why the comparable loans were not matched on length. Checking that is how the
problem with the term on file came to light, and it is the reason for queries 9 and 10.

## Run it

```powershell
python get_data.py
```

```powershell
python load_data.py
```

```powershell
python analysis.py
```

```powershell
python build_excel.py
```

```powershell
python chart.py
```

The data lands in `data/`, which is not stored in the repository. `build_excel.py` needs `xlsxwriter` and
`chart.py` needs `matplotlib`, on top of the packages in the main README. To change the borrower or the bank's
policy, edit `borrower.json` and run `analysis.py` again. Open the workbook in Excel itself: a viewer that does
not calculate formulas shows zeros.

## Files

- `get_data.py`, `load_data.py`, `schema.sql`: fetch the SBA files and load them.
- `views.sql`, `queries.sql`, `queries_output.md`: the loan history and its answers.
- `borrower.json`: the made-up borrower and the assumed policy.
- `underwriting.py`, `analysis.py`, `results.json`: the borrower's sums and every figure quoted here.
- `build_excel.py`, `sba_underwriting.xlsx`, `check_excel.ps1`: the Excel model and its check.
- `chart.py`, `result.png`: the chart.
- `break_it.py`: the 21 deliberate breaks.
- `MEMO.md`: the credit memo.

## Limits

- The SBA's records hold no revenue, cash flow or credit score for any borrower. They give the odds for car wash
  loans of this size in general. They cannot say whether the loans that failed looked like this one when they
  were made, and that is the question an underwriter most wants answered.
- The comparable loans are of every length, because the term on file cannot be trusted for loans that went bad.
  Of those that were paid off or are still open, 75% show a term of 20 years or more, so long loans are most of
  the set. A set of 25-year loans alone might have lost more or less than 12.7 cents, and this file cannot say
  which.
- 295 charge-offs is a small number to build on. Chance alone could move the 21% by about 2 points either way.
  That is why the expected losses are rounded to the nearest $1,000, and they are still rough.
- The borrower is invented and I chose its numbers, so the decision shows the method and proves nothing about any
  real car wash. A wash with different costs would get a different answer from the same code.
- "Charged off" is the balance the lender wrote off. Money recovered afterwards is not in the file, so the 60% may
  overstate the final loss. The date is the date of the write-off, which comes after the workout. When borrowers
  stopped paying is not recorded.
- 9 of the 1,387 comparable loans show more charged off than was approved. I left them in as the SBA reports them.
- The base case leans toward the bad years, because lending peaked before the recession: 434 of the 1,387
  comparable loans were approved in fiscal 2005 to 2008. The next twenty years may look nothing like those.
- Cutting off at fiscal 2012 is a judgement. A later cut-off lets in loans that have not finished going bad, and an
  earlier one throws away good evidence. Even the loans kept are not all finished: 40 are still open, and a
  25-year loan approved in 2012 has 11 years left in which to fail.
- The comparison of car washes with other industries takes no account of loan size or year. It says car washes
  were about average and no more than that.
- Loan sizes are in the dollars of their day. $1,000,000 in 2003 bought more car wash than it does now.
- The lender's part assumes a loss is shared in proportion to the guarantee. Guarantee fees, workout costs and the
  sale of the guaranteed part are left out.
- The coverage floors, the 15% and the two points are my assumptions, and so is the 10.5% rate. Cash available is
  before tax, depreciation and replacing equipment.
- The memo does not test whether the interest rate pays for the expected loss. That needs the bank's cost of funds.
- Every figure is for the SBA's file as of 30 September 2026. The SBA replaces the file each quarter, so
  `get_data.py` will need the new date and the numbers will move a little.
