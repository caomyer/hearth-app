# Amounts of money

`hearth.amounts` is the one rule for how an amount of money is written, whether it leaves the engine or enters the books.

## Two kinds of amount

A row's own amount is written as it is.
This covers a bank's amount, a member's amount, and a share of either.
It is padded to at least its currency's standard places and never cut (`amounts.written`).
A bank's 2000, which Plaid sends as a JSON number, is booked as 2000.00.
A bank's 1.005 stays 1.005, and so does a member's 12.345.

Anything derived exactly from rows and proved against a check is treated the same way.
That means an opening (the bank's balance less the posted rows), a carried account's difference with its bank, and a count's difference.
Each is padded and never rounded, so the check against the bank's balance holds exactly whatever the rows carry, and a recompute never fails because of half a cent of remainders.

A figure a person reads as a total or a balance is rounded (`amounts.money`).
It goes to its currency's standard places, half to even, and is never written as -0.
This is the only rounding of money anywhere: on the doorway's screens, on the web pages and in the statements.

A security's units, a price and a ratio, such as a savings rate, are not money and are neither padded nor rounded.

## A currency's places

The places come from ISO 4217's minor units (`amounts.PLACES`).
JPY and KRW take none, BHD and KWD take three, and every other currency takes two.
That includes a commodity a ledger uses as money that ISO does not name.

A member may give an amount as finely as the app database keeps one, a hundred-millionth (`amounts.FINEST`).
Neither the currency nor the household's other entries limit this further.
So nothing a member may enter, and nothing they are told, depends on another member's entries.
Before this rule, the finest amount any entry in the books held set how every member's amounts were written.

## What does not change

Nothing that identifies or binds depends on how an amount is written:
- review ids, entry ids and `source`;
- what a row says (`ids.says`, which normalises the number);
- succession and pairing, which compare the feed's own values;
- the export (`buzz.plaid.v4`), which reads the feed as the bank sent it.

`tests/test_upgrade_amounts.py` covers this. It recomputes households made by the code from before this rule, with rulings of every kind, and checks that every id and decision is unchanged and that the books differ only in how their amounts are written.
