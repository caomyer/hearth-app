# Spending

The Mac app's Spending screen, and Home's row of three, are one answer of the doorway: `spending` (`hearth.native.spending`, over `Disclosure.spending`, `hearth.disclosure.spending`).
It says what a month cost, by category, against the usual month, beside twelve months of spending and income and the money out that is not spending.
This document states what each of its figures is.

## What it reads

It reads exactly what the viewer's statements read (`docs/reports.md`, "Statements"; `docs/privacy-boundary.md`, "Statements").
That is the parts of the household the viewer may see in full: their own accounts, joint accounts with their co-owners, and another member's only when that member shares every facet.
The scope is decided once, before any figure, and every figure of every month is of that scope alone.
A part left out is named in `scope.without`, never added in at a coarser grain, so nothing in the answer, no figure, count, category or row, says anything of it.
`tests/native/test_spending.py` proves it on a pair of households, one where Blake spends and one where Blake does not: whatever Blake shares short of everything, every month Avery can ask for is the same in both.

## The month

`spending` takes one thing, `month`, written `YYYY-MM`.
Without it the month is the books' own: the month of the day the latest recompute took as today, the local calendar day of its clock (`books.compute`), which every answer says as `as_of`.
The screen never names a month the books do not reach yet, so in the minutes after midnight before the morning's recompute it is still the month the books are of.
A month asked before the year the viewer's statements begin in, or after the books' own day, is missing, as a statement's period is (`statements.period_of`).

The month is its days so far while it is not over (`so_far`), through the books' own day, and its whole days once it is.
It is over only once its last day has passed for the books' own day: on that day, at noon, it is still so far, its every day already among its days, and it is set against the usual month by that day.
`through` is the day of the month it has reached while it is not over, and null once it is.

## Spending, and each category

Spending is what the statements call spending: expenses of kind spending (`Books.spends`, `Flows.spending`), never tax and never money kept rather than spent (`docs/reports.md`, "Spending is what was spent").
Each category is one spending account of the books, with its money over the month, a leaf written once to the cent (`amounts.leaf`), and spending is the sum of those leaves as written, so the list foots to the total exactly.
The list is flat, in the books' own order of names, so each category comes beneath its branch; `parent` names the branch it is beneath and `depth` how far down, so the app can indent it.
It holds every spending category any of the twelve months books to, whatever it comes to, so a category spent last month and not yet this one is listed at nothing beside its usual month, and so is one refunded to nothing, with its rows, as the statements keep a category booked to (`Ledger.books_to`).
`share` is its money over spending, a ratio, and null while spending is not more than nothing.
`rows` counts the rows that book to it, each once however it is split, as the journal narrowed to it lists them (`Ledger.rows`).
`months` is its money in each of the twelve months, the last being the month asked.

## The usual month

The usual month is the mean of the months before the one asked, among the eleven before it, that the books hold in full for every part of the scope that can move spending (`statements.covered`, `figures.flows_cover`).
Which months those are is one definition, `statements.usual_months`, and each account's usual month one leaf, `statements.usual_leaf`, which the income statement's usual month column shares (`docs/native.md`, "Statements").
Fewer than three such months is too thin an average to set a month against, so then it is not known: `usual.month`, `usual.by_day` and every category's `usual` and `usual_by_day` are null, and `usual.months` is 0.
Otherwise `usual.months` says how many months it is the mean of, and each of the twelve months says whether it is one (`usual`) and whether the books hold it in full (`covered`).

Eleven, not twelve, so that every month the usual is made of is one of the twelve the screen draws, and every usual figure leads to bars on the same screen.
A month the books do not hold in full is left out rather than counted as little, so a new household's usual starts from its third full month, never from a stub of one.
A category's `usual` is the mean of its own money over those months, each month's figure as written, written to the cent once: it is the leaf (`amounts.leaf`).
`usual.month` is the sum of the categories' usual months as written (`amounts.written_sum`), never the mean of the months' totals written again, so it is the sum of the figures listed beneath it, and the Categories screen's usual months agree with it (`docs/categories.md`).

`usual.by_day` is the usual month by this day: through the same day of the month as the month asked has reached, or through a shorter month's last day (by the 30th, February is its 28 days).
It is made as `usual.month` is: each category's `usual_by_day` is the mean of its money through that day over the same months, written once to the cent, the leaf, and `usual.by_day` is the sum of those leaves as written.
Each of the twelve months tells what each spending category came to through the day (`by_day_categories`, in the order of `categories`), so every leaf leads to the bars it is the mean of.
So the usual month by this day is never more than the usual month while no category came to more through the day than in its whole month, as a refund after the day would make it, and on the month's last day, every usual month's rows having fallen by it, the two are one figure.
It is told only while the month asked is not over; a whole month is set against whole months, by `usual.month`.

## Twelve months

`columns` are the eleven calendar months before the one asked and the month asked, oldest first, the last being the month asked, its days so far while it is not over (`partial`).
Each says its `spending`, its `income` and, while the month asked is not over, its `by_day` and each spending category's share of it (`by_day_categories`), which the categories' `usual_by_day` are the means of.
Each, and the month itself, says `later`: how many amounts were booked before anything priced what they are in, converted on their own day at the first price there was, as a statement says it (`Flows.later`).
Income is every income account under `Income`, as the income statement's income row adds it up, so a month here is that month there to the cent, and so is its spending, the income statement's spending total (`IncomeStatement.totals`).
Each also says what of it rests on rows nobody has checked yet, as an income statement's column does.

## Home's three

Home's row of three is in the same answer, for the same month: `spending`, `income` and `saved`.
Saved is the statements' saved from work, pay less tax and spending (`Flows.saved`), never a second definition, so the answer says `pay` and `tax` beside it, and `pay_label`, what the statements call pay (`statements.pay_label`).
Saved from work counts pay alone, so where income holds investment income or other income, income less tax and spending is not saved; the app says pay, not income, is what saved is of.

## Not counted as spending

`not_counted` lists the money out of the month that is not spending, each with its money and its rows, in this order:

- `tax`, expenses of kind tax, as the statements' tax line, each row once however many tax categories it books to;
- `not_spending`, "Saving and investing", expenses of kind not spending, such as a retirement contribution, as the statements' "Not counted as spending" line;
- `moved`, "Between your accounts", what moved between accounts the statement reads, each move by what moved (`journal.Show.MOVED`): a move nets to nothing, so it is no line of any statement, and it is the journal's own sum of those rows, read for the month on the ask as a summary's adjustments are.
  It is a sum of rows the viewer sees listed, so it is exact, never cut to the cent (`amounts.written`), and `left_out` says how many moves in a currency nothing converts it leaves out, by currency, as the journal says it;
- `unplaced`, "No category yet", money out that nobody has said what it was yet, waiting against Review's accounts, in no total at all (`Unreviewed.unplaced_out`, `unplaced_rows_out`).

A move that crosses the statement's edge, to another member's account or one hearth does not see, is none of these: it moved money out of what the statement reads, and the statements say it on their own line.
A row that books to any category is that category's row and no move: a security bought with a fee is its fee, spending, and what it paid for the security is in no line here, as it is what the brokerage holds, on the balance sheet; bought with no fee, it is a move, by what left the account it was paid from.

## Rows nobody has checked yet

What of each figure rests on rows nobody has reviewed is said beside it, at their suggested category (`docs/review.md`, "Totals that lean on unreviewed rows").
The month's `unreviewed` is the statements' own: how many rows, and what of income, spending, tax and money not spending rests on them, and what nothing has placed yet.
Each category's `unreviewed` says what of its money, and how many of its rows, wait so; each of the twelve months says the same of itself.
What rests on one category is a leaf, written once, and every figure of what rests on unchecked rows is the sum of its leaves as written, so it is never more than the spending it is part of, and a row split across currencies rests on each of its categories, counted once.
The scope holds only parts the viewer may see in full, every row of which already shows its flag to them, so none of this tells anyone of another member's queue.

## What each figure leads to

Every figure leads to what makes it up (`docs/native.md`, "What each figure leads to"), and `tests/native/test_click_through.py` follows every one.
A category's money, its rows and each of its months lead to the journal narrowed to that category and those days, within the statement; spending, each month's spending and its `by_day`, to the journal of every spending category over those days; income to the journal narrowed to `Income`.
The usual month and its `by_day` lead to the categories' usual months, and usual months by this day, they add up; a category's usual and usual by this day lead to the months they are the mean of, by `mean`, and what each category came to through the day to the journal narrowed to it over those days; a share to the two figures it divides; saved to pay less tax and spending.
Each line of `not_counted` leads to the journal of its rows: its categories, `show: "moved"`, or `show: "unplaced_out"`.

## What it costs

Every figure is read from the statements' ledger the recompute read once (`Books.ledger`): the month and each of the twelve, and each of their first days, is a few lookups, never a pass over the history.
Only the money moved between accounts reads the journal, over the month asked alone.

## Not answered here

A target for a category is another design's to store, and the engine sends none.
The categories are also told by the household's groups, in its order (`groups`, `docs/categories.md`, "Where a label is read"): each group's money, months and usual month are its categories' as written, added up, and lead to them.
Counting tax as spending, as the statements' switch does, is not sent here: tax is its own line under money not counted as spending.
