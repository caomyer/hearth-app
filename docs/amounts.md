# Amounts of money

`hearth.amounts` is the one rule for how an amount of money is written, whether it leaves the engine or enters the books.

## What a member may type

What a member types may be no finer than its currency's standard places (`amounts.typed`).
That covers an entry's amount, a count, a split's share and a changed fact.
The desk refuses a finer amount as `NotAnAmount`, the same refusal on every surface, in words from the currency's places: whole yen, dollars to at most two places, a Bahraini dinar to three (`native.editing.not_an_amount`).
This rests on the currency alone, never on anything another member did.

The rule is for new typing only.
What is already on record, a split's share or an entry's amount given before this rule, is laid as it was given, to the hundred-millionth the app database keeps (`amounts.kept`), as a bank's finer amount is.
It adds up exactly and is shown exactly, so no household loses a decision to an upgrade.

The places come from ISO 4217's minor units (`amounts.PLACES`).
JPY and KRW take none, BHD and KWD take three, and every other currency takes two, including a commodity a ledger uses as money that ISO does not name.
Its value decides, not how it is written: 1.500 dollars is 1.50.

What a bank or a ledger states more finely is kept exactly.
The app database keeps an amount to a hundred-millionth (`amounts.FINEST`).

## Rows, and sums of rows a person can see listed

A row's own amount is written as it is, whether a bank, a ledger or a member wrote it, and so is a share of it (`amounts.written`).
It is padded to at least its currency's places and never cut.
A bank's 2000, which Plaid sends as a JSON number, is booked as 2000.00, and a bank's 1.005 stays 1.005.

Figures that are sums of rows a person can see listed are written the same way: exact and padded, never rounded.
These are:
- an account's running balance, and its journal's `sum`;
- its balance on its page and in the Accounts list, and the points of its balance over time;
- what rests on review, and in Review a group's total, what its rows move, and what the queue's rows move;
- an opening, a carried account's difference with its bank, and a count's difference;
- what a failed balance check asserted and what the books worked out instead.

Where a figure leads to what makes it up (`hearth.native.leads`), a household figure is what its rows or parts add up to, rounded, and any other figure is exactly what they add up to: rows adding up to 2491.995 make 2492.00 on a statement and 2491.995 on the account's own page (`tests/native/test_click_through.py`).
So every step of a running balance is its row's amount to the last digit, the rows add up to `sum`, and the check against a bank's balance holds exactly whatever the rows carry.
An account valued at prices is the exception: its value is a price times units, and it is written as a total.

## Household figures

A household figure is made of leaves, each rounded once to its currency's places, half to even, never written as -0 (`amounts.leaf`), and summed as written, never rounded again (`amounts.written_sum`).
A leaf is one account's holding of one commodity on one day, valued, or one account's money under one line over one period.
That covers net worth, what the Overview says, statements, Holdings' totals and the Accounts tree's totals, so everything written under a total adds up to it.
It is the only rounding of money anywhere.
The same period told at two grains may differ by half a cent for each leaf (`docs/reports.md`, "Rounding").
A merge of one category into another changes what a leaf is: the two categories' money under a line over a period, two leaves each rounded before it, is one leaf after it, so a household total can move by a cent for each pair of merged leaves in a period, and every screen stays consistent with every other (`docs/categories.md`, "Merging").

A security's units, a price and a ratio such as a savings rate are not money, and are neither padded nor rounded.

The web pages write a row as the doorway does, exactly and padded, so one row reads the same on both.

## What does not change

Nothing that identifies or binds depends on how an amount is written:
- review ids, entry ids and `source`;
- what a row says (`ids.says`, which normalises the number);
- succession and pairing, which compare the feed's own values;
- the export (`buzz.plaid.v4`), which reads the feed as the bank sent it.

`tests/test_upgrade_amounts.py` covers this. It recomputes households made by the code from before this rule, with rulings of every kind, and checks that every id and decision is unchanged and that the books differ only in how their amounts are written.
