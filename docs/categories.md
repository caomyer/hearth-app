# Categories

The Mac app's Categories screen is one answer of the doorway: `categories` (`hearth.native.categories`, over `Disclosure.categories`, `hearth.disclosure.categories`).
It is read only for now: it tells what the household's categories are, what each came to this month and in a usual month, how many rows book to each, and what hearth has learned to suggest as each.
Nothing on it changes a category, and it adds nothing to the app database.
This document states what a category is, what the screen tells whom, and what later steps will add.

## What a category is

A category is an income or expense account of the books, under `Income` or `Expenses`, nothing more.
Hearth keeps no list of categories: the books open every category an entry names, every one a ruling names, and every one the household's own ledger opens.
For a household with no ledger, the names come from the bank's own category by a fixed rule (`booking.proposal`: `FOOD_AND_DRINK_COFFEE` is `Expenses:FoodAndDrink:Coffee`).
The one thing stored about a category is its kind, and only when a person sets it (`hearth.categories`); otherwise its kind is guessed from its name.
Its ledger name is its identity everywhere: in rulings, splits, the books file, statements and the journal.

## Which categories a viewer is told of

The screen reads exactly what the viewer's statements read (`docs/reports.md`, "Statements"; `docs/privacy-boundary.md`, "Statements"), as the Spending screen does (`docs/spending.md`).
That is the parts of the household the viewer may see in full: their own accounts, joint accounts with their co-owners, and another member's only when that member shares every facet.
It lists every category those parts book to, at any time, whatever it comes to, and no other (`Ledger.books_to`).
So a category that only another member's rows name, or only rows of a part shared short of everything, is never named, counted or given a figure, and that part is named in `scope.without`.
`tests/native/test_categories.py` proves it on a pair of households, one where Blake spends and is paid from an account of Blake's own and one where Blake does not: whatever Blake shares short of everything, every field of every month Avery can ask for is the same in both, and Blake's own category is never in it.
A category booked only before the twelve months is still listed, at nothing in each of them.

## Sections and groups

Every category is in one of three sections, decided by its root and kind and never stored:

- `spending`, "Spending": expenses of kind spending;
- `income`, "Income": income of every kind, pay, investment income and other income;
- `not_spending`, "Not counted as spending": expenses of kind tax and of kind not spending, each saying its kind, so tax is its own kind beside money kept rather than spent.

Within a section, categories are in groups guessed from the ledger's tree (`categories.group_of`): a category is in the branch of the first part of its name below its root, "Expenses:Food:Dining" in "Expenses:Food", which reads "Food".
A category at the top, such as "Expenses:Groceries", is in no group, unless another listed category is beneath it, when it is in its own branch.
All the categories in no group are one group whose `name` and `label` are null.
Groups are a guess for now and stored nowhere; a group of a person's own is a later step.

A category's `label` is how the app names it today (`names.category_label`): spending by its most specific part in words, income by all its parts.

## Figures

Every figure is the Spending screen's own (`docs/spending.md`), never a second definition:

- `amount` is the category's money over the month asked, a leaf written once to the cent (`amounts.leaf`);
- `months` is its money in each of the twelve months the Spending screen draws, the last being the month asked;
- `usual` is the usual month: the mean of its months among the eleven before the month asked that the books hold in full, written once to the cent, the leaf every usual month above it adds up; null while fewer than three are (`usual.months` says how many);
- `rows` counts the rows that book to it in the month asked, each once however it is split.

Income is money in, read as the statements read it, positive when earned; every expense is money out, positive when paid.
A group's and a section's money, months and usual month are the sums of their categories' leaves as written (`amounts.written_sum`), so every total foots.
A usual month above a category's is never the mean of the months' totals written again: the spending section's is the Spending screen's `usual.month`, which is the same sum.
The not counted section's money is the Spending screen's tax and money not spending together.

Every figure leads to what makes it up (`docs/native.md`, "What each figure leads to"), and `tests/native/test_click_through.py` follows every one: a category's money, rows and months to the journal narrowed to it within the statement, a group's and a section's money, months and usual month to the categories' they add up, and a category's usual month to the months it is the mean of.

## Between your accounts

What moved between the accounts the statement reads is no category: a move nets to nothing, and booked to an expense it would lower net worth by money the household still holds.
So the not counted section carries it as a line of its own, `moved`, "Between your accounts", the Spending screen's own (`docs/spending.md`, "Not counted as spending"): the journal's sum of those rows, exact, with how many moves it leaves out in a currency nothing converts.
It leads to the journal of those moves, and nothing can be done to it.
The other two sections' `moved` is null.

## What hearth has learned

Each category says what hearth has learned to suggest as it (`rules`), as `hearth.proposals` derives it, afresh on every recompute (`Books.learned`, `Proposer.rules`).
A rule is what a row arriving now, on the books' own day, would be suggested by the first three steps of "Suggestions, and why" (`docs/review.md`).
It is read in a currency its owners' rows come in: one their accounts are opened in, or their banks sent, or the books' own where nothing says; so a category the ledger opens for euros alone has rules for owners whose rows are in euros.
The three steps are:

- `decisions`: the merchant, when the latest decisions of its owners agree;
- `ledger`: the merchant, when decisions teach nothing and the latest entries of the household's own ledger agree;
- `bank`: the bank's category, when the ledger's rows of it mostly book this category.

A merchant whose latest decisions, or entries, disagree is a rule that suggests nothing, listed under each category they name, saying it was booked more than one way.
A category the books could not post such a row to today, being closed or not yet open, is no rule.
The step that suggests by hearth's own name for the bank's category learns nothing, and is no rule.

A rule is told only to the members who review the rows it would be suggested for (`access.may_review`): the owners of the accounts it learned on, together and alone, which it names (`on`).
It is told to nobody else, whatever anyone shares, as a suggestion's reason is told only to a row's reviewers.
So Blake's rules never reach Avery, and a joint account's rules reach both its owners and no one else.
A rule says, in words and in counts, no more than is true: a suggestion, never a booking, and how many of the latest decisions or entries agree (`latest`, `agree`) and how many in all booked the category (`in_all`).
"Zq Grocer is usually Groceries: hearth suggests it, as the last 5 decisions agree, 19 in all."
Nothing here changes what is learned or how; it is listed as it is.

`tests/native/test_categories.py` builds the household of `tests/learned.py` twice, alike but that in one Blake decides a row of Blake's own more, and requires every field of Avery's and Casey's answers the same under every sharing short of everything.

## Not answered yet

Later steps add, each on its own:

- a log of acts on categories, where a member declares, labels, groups, orders, hides or sets the kind of a category, and Undo takes each back;
- forgetting what was learned of a merchant, so decisions from then on teach again;
- a monthly target, each member's own;
- merging one category into another, in the books;
- the household's own map of the bank's categories, and starter sets at first run;
- choosing from the household's own ledger at first run which of its categories to share.

Any member may then merge categories and change kinds, not only an admin.
Until then, a kind is set only with `hearth categories`.
