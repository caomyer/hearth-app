# A ten-minute demo on the sample household

A walk through Hearth for Mac on the invented sample, in the order a first-time viewer follows it.
Every name and figure on screen is invented, and the yellow line under the toolbar says so on every screen.
Nothing reaches a bank: the sample's banks are hearth's stand-in for Plaid (`hearth.plaid.fake`).

## Before the audience arrives

The sample the start screen's "Open the Sample" button opens sets aside only its last week for review, two rows, which is too little to show Review.
So start a Debug build's own executable with three weeks set aside, 24 rows waiting for Avery:

```sh
<DerivedData>/Build/Products/Debug/Hearth.app/Contents/MacOS/Hearth \
    -openBooks sample -sampleSetAside 21 -sampleAsOf 2026-11-20 -askAboutLedger NO
```

`-sampleSetAside 21` is `hearth demo --set-aside 21` underneath; `-sampleAsOf 2026-11-20` keeps the walk below the same whichever day it is given.
In Xcode, the same three arguments go under the Hearth scheme's Run, Arguments.
A Release build reads none of them.
Each launch makes the sample afresh, so a rehearsal leaves nothing behind for the real run.
Open the window at about 1200 by 760 points or larger, so Review shows its queue beside the row ("Up next").

## 1. Overview (1 minute)

Click: nothing; the app opens on the Overview.
The viewer sees the household's net worth, $594,264, "with Blake's and Casey's shared totals", what it gained since Nov 1 and in twelve months, and a line of net worth at the end of each month.
Below it, "24 transactions to review" and "$564 of November's spending in the accounts you alone own is not reviewed yet."
It shows that Hearth answers the first question, "where do we stand", on one screen, and is plain about what rests on rows nobody has looked at.
Point at the footnote: when the figures were computed and how old the prices are, one of them older.

## 2. Into a figure (1 minute)

Click: Statements in the sidebar, then the Net worth card on its Summary.
The viewer lands on the Balance sheet: every account at Jan 1 beside Nov 20, with the change, the cost of the investments and their gain not yet realised.
Then click an account's name, Everyday checking, to land on its own page.
It shows that every figure is something you can open, down to the rows that make it, never a number you have to trust.
Press Command-[ to go back, as in a browser.

## 3. Review (3 minutes)

Click: Review in the sidebar, or the Overview's Review button.
The viewer sees one row in front, large, the queue beside it ("Up next"), and "0 of 24 reviewed" above them, which counts up as the walk goes.

Accept a row by its history:
the first row is Greenleaf Market on Joint checking, "Asked plainly", "Nothing suggested", with the line "Booked before as" and beside it a chip, its key 1 and "Groceries", and its last four rows below.
Press 1.
It is booked as Groceries and the next row comes in front.
Say: Hearth suggests from what this household decided before, shows the reason, and never accepts anything by itself.

Accept a row as suggested:
on City Transit, suggested Transport, press Return.

Accept a group:
click the first row of the group "Greenleaf Market 2" in the queue; the band under the row in front offers to accept both at once, as Groceries.
Press A, look over the rows it names, press Return.
The notice says "Accepted 2 as Groceries." with Undo beside it, and the progress moves to the rows decided.

Choose a category:
on Paws Clinic, press C, type "gif", and press Return to book it as Gifts.
Typing narrows the categories by name or ledger path; Return books the row and moves on in one key.
Opened on a row with a suggestion, the chooser's first, chosen line is that suggestion, so Return alone books what the card proposed; on a row with none, nothing is chosen until you type or press an arrow.

Leave a row for the other owner:
move to Valley Mortgage Co, on Joint checking, owned with Blake.
Press F, type a note such as "Is this the new rate?", press Return.
The notice says "Left Valley Mortgage Co for Blake. Either of you can still decide it."
It shows that joint rows are shared work: Blake sees it first, and either of them may still decide it.

Undo:
press U.
The leave is taken back and the row is in front again, as it was.
Press U again to take back the category, and again for the group, newest first, one decision each.
Press H to show what this sitting decided.

## 4. An account's page: by hand (2 minutes)

Click: Accounts, then Joint checking.
Joint checking is an account no bank reports, kept by hand: it says "Not counted yet" under its balance, $13,684.15, and offers Add Transaction and Count Balance.

Add a transaction:
click Add Transaction, keep the day and Out, type 24.50, a payee ("Farmers market"), choose Groceries under Category, and click Add Transaction.
It is in the account's journal at once, and its running balance steps by it.

Count a balance:
click Count Balance ("What does it hold?"), keep the day, Nov 20, 2026, type a balance a little off the books, 13,650.00, then Count.
The journal shows a "Counted" row, its figure in the Balance column, and the difference with the books waits in Review as "Your count of Joint checking".
It shows that an account Hearth cannot see is still kept honestly: a count is a fact, and a disagreement is never quietly absorbed.

## 5. Transactions (1 minute)

Click: Transactions.
The viewer sees every row of the accounts Avery may see, this year, newest first, with its account and its category, rows waiting for review marked.
Type "greenleaf" into "Payee or description", then click the Unreviewed chip to show only what still waits.
Click a row to open it beside the list, its sides, and its review in place.

Then show what Review did to a row:
clear the search and the chip, click Paws Clinic on Nov 7, the row booked as Gifts in step 3, and press Return.
Its editor opens beside the list: "Nov 7 · Everyday checking", −$32.24, and a lock saying "The date, amount and account are as the bank sent them, so they stay as they are."
Its Category is Gifts.
Its History says "You changed the category · Nov 20", and under it "Category: Pets → Gifts", the old value and the new.
It shows that every decision is kept with who made it and what it changed, and "Put Back as It Came" at the foot takes the row back to what the bank sent.
Click Cancel to close the editor without changing anything.

To draw this picture without clicking, for a rehearsal: launch as above with `-startScreen "review:row:Paws Clinic" -reviewState "refusal:Gifts,transactions:Paws Clinic"`, which books the row as Gifts in Review and then opens it in Transactions.

## 6. Holdings (1 minute)

Click: Holdings.
The viewer sees $284,790 of positions with their gain, and a warning that International Index has had no price since Fri, Nov 13, so its value "may be off".
Click International Index to show beside the list where its price came from and every close Hearth holds of it.
At the foot, Blake's and Casey's positions are private to them; their value is inside the household's net worth.
It shows that an old price is said, never passed off as current.

## 7. Statements: a cell opens its rows (1 minute)

Click: Statements, then Income statement.
The viewer sees income and expenses a column a month; at a narrow window the oldest months are left out whole and said so under the table.
Click a figure, Groceries in a month.
Transactions opens narrowed to exactly the rows that add up to it, with "Groceries, in Statements" as a token and their total, which matches the cell.

## 8. Accounts tree (30 seconds)

Click: Accounts.
The viewer sees every account Avery may see, grouped as Cash, Credit and Investments, each with its bank or its owners in grey, when it was last updated and its balance.
Rewards card says "Sign in again": the sample's card shows what a bank that wants a sign-in looks like, and asks nothing of anyone.
Click Everyday checking to end on its page.

## What the sample does not show

There is no Undo of a count or of a transaction added by hand from Review; they are changed from the account's page.
A brokerage's trades and dividends are not in the sample.
The "Where did it go?" question, and a carried ledger's difference with its bank, are on other invented households (`tests/native/on_disk.py`, `tests/native/unusual.py`), not on the sample.
