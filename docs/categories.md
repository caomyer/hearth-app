# Categories

The Mac app's Categories screen is one answer of the doorway: `categories` (`hearth.native.categories`, over `Disclosure.categories`, `hearth.disclosure.categories`).
It tells what the household's categories are, what each came to this month and in a usual month, how many rows book to each, and what hearth has learned to suggest as each.
A member may change how a category reads: its label, its group, its place in the list, and whether it hides when unused ("Labels, groups, order and hiding").
None of that changes a figure, an entry or a suggestion, and none of it starts a recompute.
This document states what a category is, what the screen tells whom, and what later steps will add.

## What a category is

A category is an income or expense account of the books, under `Income` or `Expenses`, nothing more.
Hearth keeps no list of categories: the books open every category an entry names, every one a ruling names, every one a member made ("Making a category"), and every one the household's own ledger opens.
For a household with no ledger, the names come from the bank's own category by a fixed rule (`booking.proposal`: `FOOD_AND_DRINK_COFFEE` is `Expenses:FoodAndDrink:Coffee`), unless the household's map of the bank's categories sends it to one of its own ("Starting from a set").
What a person may set about a category is in one log of acts (`hearth.catalogue`): how it reads, and its kind, which is guessed from its name unless a person set one (`hearth.categories`).
Its ledger name is its identity everywhere: in rulings, splits, the books file, statements and the journal.
A name is an account's, or a category's, by two rules and no others, each a function of `hearth.names`.

1. **A name the books already hold is an account's, whatever it looks like** (`names.is_account`, and `names.is_category` for one under Income or Expenses).
   It is exactly a name beancount's own parser, which every ledger hearth reads goes through, reads as one account under one of the five roots: the name is opened on a line of its own and parsed, and must give no error and that one account back, the very string given (cached; nothing re-implements the lexer).
   No name is normalised: an NFC and an NFD "Café" are two names, as they are to beancount.
   So `Expenses:Zq:Café`, `Expenses:Zq:食費`, `Expenses:Zq:กินข้าว`, `Expenses:Zq:खाना-पीना`, `Expenses:Zq:ǅemal`, `Expenses:Zq:Ⅳ-Fonds` and a name holding a zero-width or right-to-left mark are categories as `Expenses:Groceries` is.
   `Expenses:Zq:my_fund`, `Expenses:Zq:cafe` and `Expenses:食費` are none: beancount's parser refuses each, the last as its first part under the root must begin with an upper-case letter or a digit, though a later part need not.
   A name holding a line's end, a comment or anything more reads as more than one account, so is refused, and no accepted name can carry a directive into the books file.
   Everything that refers to an account or a category asks this rule: a kind, a label and every display act, a ruling, a split, the journal's narrowing, the review filter, what may be learned or suggested, the migration and the check of hearth's own books.
2. **A name a member gives hearth is checked by one function, `names.check_named`**, on every path that takes one: a review booking, a move to a category, a split, a change to an entry, an entry made by hand, naming an account, and any later way of making a category.
   Which rule applies is decided by the name, never by the act: a name exactly one of the accounts and categories the member is told of (`Disclosure.told_accounts`: the categories their statements or any member's act tell them of, and their own accounts) needs the first rule alone, whatever it looks like.
   Any other name is newly typed, and must also hold no character that shows nothing or turns a line's direction (`names.unseen`: Unicode's control, format, private, unassigned and separator characters, a no-break space among them, and every default ignorable code point, such as a combining grapheme joiner, a variation selector or a Hangul filler, from one fixed table of Unicode 16.0.0's ranges, `names.IGNORABLE`), mix no scripts whose letters pass for one another's within a part (`names.mixes_scripts`), and not read the same as any account the member is told of (`names.reads_as`: in Unicode's compatible form, so width and how an accent is written do not count, with those characters removed and case folded, as labels are compared).
   So `Expenses:Zq:Home` cannot be opened again with a zero-width space, a direction mark, a line separator, a no-break space, a Cyrillic "о", in capitals or in full width; where the books already hold one of those very names, it is booked to as it is.
   A refusal says which of the three it is, in words a person can act on (`names.SAID`).
   An account the member is not told of counts for neither rule, so a refusal never says that another member's private category exists: a name is answered exactly as it would be if that category did not.
   So a member may open a category that reads as one only another member is told of, and the two stand side by side, each read by its own members; a member who types the very name of one they are not told of books to it, as hearth always has, the ledger's names being one namespace.
   Naming an account still refuses a name the books already use, or one inside or above it, whoever owns it (`mapping.Problem.IN_USE`), as before.

What this guards against, and what it does not, is a stated limit.
Hearth refuses a new name holding a character that shows nothing, a part mixing letters of scripts that look alike, and a name that reads the same as one the member is told of once case, width and characters that show nothing are set aside.
It does not refuse a name written entirely in another script whose letters look alike, such as "Тах" in Cyrillic beside the household's "Tax": hearth keeps no table of letters that look alike across scripts, as it keeps none for labels.
The only people who can type a name are the household's own members, so such a name is a member's own choice, made where everyone told of the category sees it, not a way in from outside.

## Which categories a viewer is told of

The screen reads exactly what the viewer's statements read (`docs/reports.md`, "Statements"; `docs/privacy-boundary.md`, "Statements"), as the Spending screen does (`docs/spending.md`).
That is the parts of the household the viewer may see in full: their own accounts, joint accounts with their co-owners, and another member's only when that member shares every facet.
It lists every category those parts book to, at any time, whatever it comes to, one booked only in a currency nothing converts among them (`Ledger.books_to`), and every category any member has acted on, which the act made the household's ("Labels, groups, order and hiding"), and no other (`categories.told_of`).
The desk acts on exactly `told_of`, and the screen lists exactly `told_of` but a category merged away, or made once and removed since, that none of the viewer's rows stay on (`listed`, below, "Merging", "Making a category"): one definition, so a category a member is shown is one every act reaches.
So a category that only another member's rows name, or only rows of a part shared short of everything, is never named, counted or given a figure, and that part is named in `scope.without`.
`tests/native/test_categories.py` proves it on a pair of households, one where Blake spends and is paid from an account of Blake's own and one where Blake does not: whatever Blake shares short of everything, every field of every month Avery can ask for is the same in both, and Blake's own category is never in it.
A category booked only before the twelve months is still listed, at nothing in each of them.

## Sections and groups

Every category is in one of three sections, decided by its root and kind and never stored:

- `spending`, "Spending": expenses of kind spending;
- `income`, "Income": income of every kind, pay, investment income and other income;
- `not_spending`, "Not counted as spending": expenses of kind tax and of kind not spending, each saying its kind, so tax is its own kind beside money kept rather than spent.

Within a section, a category is in the group a member made and put it in, in no group where a member said so, or else in a group guessed from the ledger's tree (`categories.group_of`): the branch of the first part of its name below its root, "Expenses:Food:Dining" in "Expenses:Food", which reads "Food".
A category at the top, such as "Expenses:Groceries", is guessed to be in no group, unless another listed category is beneath it, when it is in its own branch.
All the categories in no group are one group whose `name` and `label` are null.
A group a member made (`made`) is named by an id of ten random hex characters and belongs to one section; it is listed there even while empty.
A branch is named by its ledger name, and reads as a member labelled it or as the ledger names it.
A branch is only ever a guess: no member puts a category in one, so a viewer is shown a branch, its label and its place only where their own categories are guessed into it, and never one only another member's private categories are in.
Groups are in the order members put them in, then in the order of their first category; categories within a group are in the order members put them in, then by ledger name.

A category's `label` is what a member labelled it, or else how the app names it today, its `guessed_label` (`names.category_label`): spending by its most specific part in words, income by all its parts.
`hides` says a member said to hide it when unused, and `hidden` that it is hidden: it hides when unused and none of the viewer's twelve months books to it.
Whether it is used is judged over what the viewer may see alone, never the household's, so whether a category shows for Avery never tells Avery whether Blake's private rows used it.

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

## Labels, groups, order and hiding

A member changes how the household's categories read through the doorway's acts on them (`hearth.native.categories.ACTS`), each made through the member's own desk of categories (`Disclosure.category_desk`):

- `label_category`, with `category` and `label`: the label it reads as, or, with a null label, the one its name gives again;
- `group_category`, with `category` and `group`: a group made in its section, `""` for no group, or null for its guess again, never a branch;
- `hide_category`, with `category` and `hide`, true or false;
- `order_categories`, with `categories`: those categories, in that order;
- `new_group`, with `section` and `label`: a group of that section, whose id the reply says (`group`);
- `label_group`, with `group` and `label`: a made group's label, or the label of a branch the member's own categories are guessed into, or, with null, the branch's name again;
- `order_groups`, with `groups`: those groups, in that order;
- `undo_category`, with `act`: takes back an act, whole.

Each reply is `amended` with `act`, the token Undo takes back (`hearth.told`), `refused` with why in a word and a sentence, `undone`, or `missing`.

Each is display alone, so none is part of `books.standing`, none starts a recompute, and no recompute reads any: nothing a member does here can make one fail.
Each is appended to `category_acts`, never written over, by `hearth.catalogue`, its one writer and reader, which only `hearth.disclosure` imports (`tests/test_architecture.py`).
What stands is each category's or group's latest act of each kind that no undo took back; an act that changes several things at once, such as an order, is one batch, which one Undo takes back whole.
What stands is decided by the log's own order, the place of each act in it, which is never told: an act's moment is only shown, so a clock that ran fast or slow when an act was made changes nothing of what stands, of which acts a batch holds, or of what an Undo takes back.
The log's reader rejects a row by its shape alone (`Catalogue.read`): one of a subject, action, name or value no act takes, of no moment with a zone, batched under anything but the head of a batch of its own member's at its own moment, or an undo of anything but such a head of its own member's, or of one taken back already; such a row decides nothing, and every moment is written within the calendar, so no stored row stops a screen (`native.common.moment`).
That is all the reader can know: whether a member was told of what they acted on is asked once, at the desk, when the act is made, and never again, so an act that stands in the log stands from then on, whatever anyone's books say later, and "told to every member from then on" holds as written.
So the reader cannot tell a row someone wrote into the database by hand from an act, and trusts it if it is shaped as one: such a row could make a category the household's that its writer was never told of; whoever can write the database can do worse (`tests/native/test_category_acts.py` states the limit).
No member is ever removed: the database keeps every member an act names. Were one gone, their acts would stand, as their rulings would, by nobody named, and nobody could take them back.
The log is read once for each ask and indexed by category, by batch and by group, so what an ask reads of it grows as the acts do.

Who may act, and on what:

- Any member may, on any category they are told of, on any made group, and on any branch their own categories are guessed into (`access.may_shape_categories`).
- Anything else, a category only another member's private rows name, one nobody has, a branch none of the member's categories is guessed into, or putting a category in a branch, is answered `missing`, exactly as something that is not there, and nothing is saved.
- Every act on a category makes it the household's: its name, label and history are told to every member from then on, and listed for each at what their own scope books to it, nothing where it books nothing; the app says so before the first.
- An act is taken back only by the member who made it, once, as a ruling is; anyone else changes it by acting again. An Undo is never itself taken back.
- Two members acting at once each have their act decided on the other's: an act is decided on the log as the desk read it, and the check that the log has not moved since and the write are one transaction (`CatalogueStore.record`); where it moved, nothing is written and the act is decided again on the log as it then stands (`categories._afresh`). So of two sets chosen at once one stands and the other is refused `chosen`, of one name made at once the second is refused `exists`, and an act refused or missing on what was read is decided again where the log has moved on; what stands of two acts that both may be is the one saved last, and two Undos of one act take it back once.

A label is tidied, in Unicode's compatible form with its spaces one apiece, and refused, in words, when:

- it is empty;
- it is longer than 60 characters, counted as code points, so a family emoji joined by zero-width joiners counts each of its parts;
- it holds a character no label is written with, a control, a line break or any format character, a zero-width space, a zero-width joiner and a right-to-left mark among them, so such an emoji, or a mark that turns the direction of text, is no label;
- it mixes letters of scripts that pass for one another's, Latin, Cyrillic, Greek, Armenian, Cherokee and Coptic;
- or it is the same as how another category or group the member is told of in the same section reads, once both are tidied, their case folded and their widths made one.

That last is all "the same" means: a label written wholly in letters of another script that only look like another's, a Cyrillic "HOME" beside the Latin, is not the same, and is saved.
A label in another section is no other's: a tax category may read as a group of spending does.
A category's history says, for each act on it, who did it, when, and what, and whether it was taken back; only the member's own standing acts carry the token Undo takes.
No number of the log's sequence is ever told: acts are told as tokens, and groups by random ids (`tests/sequences.py`).

## Where a label is read

A category's label is what a person reads of it on every screen the doorway answers, read through one function, `names.labelled`, from the household's acts read once for each ask (`Disclosure.catalogue`, `Disclosure.labels`); its ledger name is always sent beside it, as the key.
That is Review's cards, groups and reasons, the chooser's list and the queue's search, a row's history and the editor, the journal and its rows' reasons, Spending, Categories, the income statement and the summary's lines, Home's categories, and the rules' words.
A label never reaches what the books are made of: `books.beancount`, `hearth export`, Review's group keys, every id bound to a name and everything in `books.standing` keep the ledger name, no label starts a recompute, and no accepted row depends on one.
A reason the books wrote ("Pantry once before") is read with the label of the category it names ("Larder once before"); a group of rows suggested as one category is titled by its label, while its key stays the books' own.
A row's history says what was true, by ledger name, as it always has, and reads each name with today's label, as it reads every account by who owns it today.

A category's label names that category's own money alone.
A line that adds up a branch of the ledger's tree, such as the summary's spending line of `Expenses:Food` or the income statement's line of a branch with lines beneath it, reads as the branch: the label a member gave it as a group, where the viewer is shown that branch, else its own name in words; never a category's label, even of a category of the same ledger name (`names.branch_labelled`, apart from `names.labelled`).

A label is told to every viewer alike: a category is labelled only by an act on it, every act makes it the household's, and every category the household's is told to every member (`categories.told_of`), so no viewer is told the label of a category they are not told of.
`tests/native/test_labels.py` holds every screen that tells a category, over the viewer's own scope, the same for two households alike but for another member's private activity, under every sharing short of everything.

A category hidden when unused, by the viewer's own twelve months, is left out of the chooser of a row in Review, unless that row is booked or suggested there: a row that uses a category always shows it (`categories.hidden`).
The queue's search finds a row by the label of the category it is suggested as, as well as by its own words; the chooser lists the most used first, then by label, then by ledger name.

Spending and the income statement also tell their categories by the household's groups, in the household's order (`groups`, `disclosure.grouping`), the same groups Categories shows: each group's figures are its categories' leaves as written, added up, leading to them, so every group foots and every lead is as it was.
With no act on any category, every answer is what it was before labels were read, but for those added `groups` and the journal asks their leads name.

The web pages read no label: they say every category as its name does, as before.

## Acts that change the books

A kind is the household's by nature: a category counts one way for everyone, so a member who books to a category sees how it counts, whoever said so.
Who set a kind, and when, is told by when the act was made: a kind act made while no act had declared its category is told only to its author, forever and everywhere, in the category's history and on every screen, even once a later label, merge, making or set declares the category (`catalogue.Catalogue.unattributed`); to anyone else the category simply counts as it does, exactly as it would had nobody named set its kind from the command line (`disclosure.categories._history`).
A kind act made once the category is declared is told to whoever is told of the category.
This replaces the earlier rule, under which declaring a category told every member of the kind acts made on it before: declaring a name never tells anyone what another member did to it while it was theirs alone.
A forget is told, with who and when, only to the owners of the rule it forgot (`forgotten`).

These acts change the books, `set_kind` and `forget_rule` below, `merge_category` ("Merging"), `new_category` and `remove_category` ("Making a category"), and a set chosen with `start_categories` ("Starting from a set"); every other act on a category is display alone:

- `set_kind`, with `category` and `kind`: the kind of money it is, one its root takes (spending, tax or not spending for an expense; pay, investment income or other income for income), or with a null kind, as its name says again;
- `forget_rule`, with `rule`, the token a rule's `forget` gives: hearth forgets what it learned of a merchant for the rule's owners.

Each replies as every act does, `amended` with the `act` Undo takes, and is offered to any member: a kind on any category they are told of, a forget only of a rule they are told, which is one of their own owner sets' (`access.may_review`).
Anything else is `missing`, as something that is not there; a kind no category of its root may be is `refused`, with why `kind`.

They are in the same log as the display acts, and the log is split by its acts, never by a second table: `catalogue.BOOKS` names them, and `catalogue.BOOKS_STANDING`, part of `books.standing`, reads where those acts and every Undo of a batch holding one stand, by the log's own order.
So a kind, a forget or an Undo of one starts a recompute, the doorway's at once and a serving hearth's when `books.standing` changes, as when `hearth categories` sets a kind in another process; a display act leaves `books.standing` as it was and starts none.
Each recompute reads the kinds and the forgets that stand once (`Catalogue.kinds`, `Catalogue.forgets`), and lays them as it lays rulings.

A kind is the household's, as before, and there is one source of it: the log.
The migration that made room for kinds in the log moved every kind kept before into it, losing none; a kind on record of a name beancount's parser itself would not read as an account, such as `Expenses:Zq:my_fund`, is kept as it was, decides nothing, and `hearth categories` says so beside the kinds it lists, never dropping it silently; every other stands.
`hearth categories --kind` refuses in words a name it cannot keep a kind for, as it refuses one the books do not name.
`hearth categories --kind` writes the very act a member makes in the app, by nobody named, and the kinds a person set before the log were moved into it so, by the migration that made room for them.
The books, and so every page and every answer, read the kinds that stand; a kind act moves a category's money between spending, tax and not spending, and every total, foot and lead is the books' own, as for any kind.
A kind act does not make its category the household's, as a display act does: whoever is told of the category is told of its kind, in its figures and its history, and nobody else.
Undo by its maker gives back the books exactly, `books.beancount` byte for byte.

A forget is kept by the rule's source, owners and merchant, with the newest ruling of the household when it was made, and none of those is ever told: a member is told a rule, and a forget, only by tokens of their own (`hearth.told`).
While it stands, its owners' decisions on the merchant up to that ruling teach nothing, and later ones teach again; a forget of what the household's ledger taught makes its entries for the merchant teach those owners nothing (`docs/review.md`, "Suggestions, and why").
It never changes a ruling, so an accepted row books what it was accepted as (`review.decision`); it changes only what an unruled row suggests, at the next recompute.
Each forget that stands of a rule of the viewer's owners is listed in `forgotten`, with the token Undo takes where the viewer made it.

No act can make a recompute fail: a kind its root does not take, a forget of no rule, or of the ledger up to a ruling, is shaped as no act and read as nothing; a kind of a category the books no longer hold, or a forget of a merchant nobody books any more, changes nothing; a merge that cannot hold is set aside (below, "Merging"); a category made is opened only by a name beancount reads as one, and a line of the bank map, laid as a merge, steers nothing unless its category stands made.

## Merging

A member merges one category into another (`merge_category`, A into B), both ones they are told of and under the same root; any member may, as for every act on the household's categories.
A merge changes the books (`catalogue.BOOKS`, part of `books.standing`), laid at every recompute by `hearth.merging` in `books.compute`, after the rulings, the amendments, the entries made by hand and the counts, and before the balance checks run.
The base, every ledger file and every ruling stay exactly as they are; Undo by its maker gives back the books exactly, `books.beancount` byte for byte and every answer but each category's history, which tells the merge and its Undo.

A ledger has one namespace, so a merge reaches every member's rows on A, those there now and those that arrive later, Blake's private rows as well as Avery's.
That is why a merge declares both A and B, exactly as a display act declares its category: both names are the household's from then on, told to every member with their labels and history, the merge among it, by its author and when, and the act says so before it is made (each category's `declared` says whether it is the household's already, so the app shows the notice it shows before a first rename).
Figures stay each viewer's own scope: Avery is told that Blake merged two of his categories, and her figures hold none of his rows.
Before a merge the member is told so plainly (`merge_notice` in the Categories answer): both names, their labels, how each counts and their whole history, earlier kind acts with their authors and times among it, become the household's from then on, and any member may then change them; Undo of the merge leaves both declared, as Undo of a rename does.

**Each posting is decided on its own** (`merging.Reach`, the one function the suggestions, the import and the books all read): a posting on A moves to B exactly when B could take it by B's own directives, open on the posting's day (opened by then, not yet closed) and taking its currency.
It then carries `merged-from: "A"`, so `books.beancount` traces it; a posting B cannot take stays on A, untouched, with no `merged-from`.
So folding the bank's own category, which hearth opens taking every currency, into the household's ledger category kept in dollars moves every row in dollars and leaves a row in euros where it was.

**A merge stands** whenever both are categories under the same root, the books open B, it closes no loop, and no balance is checked on A, on B, or on any account above either short of the branch they share; otherwise it is refused at the desk, and one on record that stops standing is set aside at the recompute with its reason, never failing it (`merging.standing`, `Books.merged.aside`).
A's own entry then says so, in words, to every member told of A (`merge_aside`: where it would have gone, and a sentence), so the app shows a merge that changes nothing as set aside rather than as merged.
The sentence names a cause only where the cause rests on what every member told of the merge is told: a loop, two roots, or a name that is no category, each read from the names and the merges on record.
Whether the books open B can rest on another member's private rows alone, so a merge set aside for that, or for a balance the ledger checks, is told in one sentence that names neither: the books cannot hold it now, both categories stay as they were, and it holds again by itself once the books can (`native.categories.MERGE_CANNOT_HOLD`).
The desk refuses the two alike for the same reason: one refusal, `merge_not_held`, said as "The books cannot hold this merge now, so nothing was changed."; a loop and two roots keep refusals of their own.
A balance check on an income or expense account can only be in the household's own ledger, which no member's private part is: hearth's own counts are only on accounts kept by hand, never a category, so the check reveals nobody's rows.
Nothing is refused or set aside for a day or a currency, and no row arriving later can set a merge aside: a row B cannot take simply stays on A.
So each member's result rests only on the directives and their own rows: Blake's private rows on A or B change nothing Avery is told and nothing about whether her merge stands.

What it means for everything else:

- **Figures**: what moved is B's, so every screen reads it as B's: Spending, Categories, the statements and Home, B's twelve months, usual month and row count among them, and every figure leads to rows that foot, the journal narrowed to B holding the rows that moved.
  The journal narrowed to A holds what stayed on it.
- **A itself**: it stays a category for whatever remains on it, and every act on it works as on any declared category.
  For each viewer it is listed exactly when the rows their own statements read still have something on it (`categories.listed`); B's `merged_from` names it either way.
  Its own entry says where it was merged (`merged_into`) and what stays, from B's directives alone, never anyone's rows (`stays`: rows `before` the day B opens, `after` the day B closes, and, where B takes only some currencies, rows in any currency but those `only_in` it); the app draws from these "merged into Groceries; rows in EUR stay here, as Groceries is kept in USD".
  Its label, group, place and hiding stay its own; its kind decides how what stays on it counts, and B's kind how what moved does.
- **A split across A and B**, once merged, shows two sides on B, one for each posting, the one moved saying `merged-from`: they are two postings, and the row's history says so, so they stay two rather than read as one side made up for the screen.
- **Rulings**: unchanged, each still deciding exactly the rows it decided (`review.decision` runs first); a row booked to A, before the merge or after it, keeps a ruling that says A and lands on B if B can take it, visibly, by `merged-from`, else stays on A.
  An accepted row changes category only by the merge, and back with its Undo.
- **Suggestions**: every category a decision or an entry names is read through the merges for the row being suggested (`Proposer.merges`, by `merging.Reach`), so decisions that booked A agree with those that booked B, a suggestion of A reads as B where B could take the row, and a rule learned of A is B's (`docs/review.md`).
  This changes only what an unruled row suggests; a merge set aside steers nothing anywhere.
- **A kind changed after a merge**: B's kind, set afterwards, decides how the rows that moved count; A's decides how what stays on A counts.
- **A forget after a merge**: a row waiting in Review suggested as A by its owners' decisions is suggested as B once A is merged, and the rule reads as B's.
  Forgotten, the row is suggested neither; Undo of the merge leaves it so, as the forget stands; Undo of the forget suggests A again, or B while the merge stands.
- **Chains**: A into B, then B into C, takes each hop by the same test: a posting of A's moves to B if B takes it, and on to C if C takes it too, stopping at the last category that can; a merge into a category already merged goes on from there; a merge of A again replaces its first.
  A merge into itself, or into anything that resolves to it, would close a loop and is refused.
- **Who may**: a category the actor is not told of answers as missing, either side of a merge, so nobody merges into or out of a category they cannot see.
- **Cents**: a merge changes what a leaf is (`docs/amounts.md`): A's and B's money under a line over a period were two leaves, each rounded, and merged are one, so a household total can move by a cent for each pair of merged leaves in a period, and the screens stay consistent with each other.
- **Elsewhere**: the web pages read the same books, so their figures follow the merge; `hearth export` holds the bank's rows and no category, so a merge changes nothing in it.

## Making a category

A member makes a category before any row books to it (`new_category`), with `category`, its ledger name, and `section`, and optionally `kind`, `group` and `label`:

```json
{"category": "Expenses:Zq:Pets", "section": "spending", "group": "a73df1f988", "label": "Pets"}
```

- The name is checked as every name a member gives is (`names.check_named`, against `Disclosure.told_accounts`), so a newly typed name is refused `name_unseen`, `name_mixed` or `name_taken` in `names.SAID`'s words; it must then be a category (`names.is_category`), else `not_a_category`, under its section's root, else `section`.
- A name the member is shown already is refused `exists`.
  A name only another member's private rows book to is made exactly as one nobody has, as the ledger's names are one namespace: the act and its answer say nothing of that member's rows, and those rows stay where their rulings put them.
- Its kind is `kind`, one the section takes, else `kind`; without one, the kind its name says where the section takes that, else the section's first: spending, other income, or not spending.
  The kind is always written with the making, whatever stands of it, so what the act writes never depends on an act the maker was not told of, such as another member's kind on a name only their rows book: from then on the kind is the maker's, told as theirs.
- `group` is a group made in that section (`other_section` for one of another; anything else is `missing`), and `label` is held to every rule a label is.
- It is one batch, the making with its kind, group and label, which one Undo by its maker takes back whole.

Making is a change of the books (`catalogue.BOOKS`): each recompute reads the categories that stand made (`Catalogue.made`) and opens each on the first day of the household's books (`ownbooks.derive`), so `books.beancount` opens it, a ruling may book a row to it and a merge may go into it, and Review's chooser offers it to every member.
Nothing is ever written to a ledger: the open is the books' own, an output, and the household's ledger and the base stay as they are.
Like every act, it makes the category the household's, told to every member with its label and history, and listed for each at what their own scope books to it, nothing where it books nothing; its entry says `made`.

A made category is not a made group, and not a hidden one.
A group is display alone, named by a random id, no account of the books, and no row can book to it; a made category is an account the books open and rows book to.
Hiding a category only says how it reads, and it is still there; removing one takes back its making.

A member removes a made category (`remove_category`, with `category`) while none of the rows their statements read book to it; else it is refused `in_use`, and it is merged into another instead.
A category nobody made, or one removed already, is refused `not_made`.
From then the books stop opening it for its making, though a ruling that ever named it, or an entry booking to it, still opens it, as for any category (`RulingStore.accounts`), so another member's private rows on it stay exactly where they are, and Avery's removal tells her nothing of them.
It is listed for nobody but whoever's own rows book to it, and a line of the bank map into it steers nothing ("Starting from a set").
Undo of the removal makes it again; Undo of the making, by its maker, takes it back as if never made, `books.beancount` byte for byte.

## Starting from a set

How the household thinks about its spending is asked once, at the first run ("How you think about spending") and in Categories ("Start from a set"), as the `starters` screen answers it (`Disclosure.starters`): `chosen`, null until someone chooses, whether the household keeps its own ledger, and each way to start, with what it makes and, for the viewer, which of the categories they are shown its map folds into its own.

`start_categories`, with `start`, is one of three:

- `simple`, "Simple": eight categories of spending in no group, Housing, Groceries, Bills, Transport, Eating out, Shopping, Health and Everything else, with Pay and Other income, Tax, and Saving and investing, not counted as spending;
- `detailed`, "Detailed": Housing, Groceries, Utilities and Transport in Essentials, and Dining, Shopping, Fitness, Pets and Gifts in Lifestyle, with Pay, Interest (investment income), Tax, and Saving and investing;
- `ledger`, "From my ledger": the household's own ledger's categories.

The sets are data (`hearth.starters`), never derived from any household, each with its map of Plaid's detailed categories onto its own; "Between my accounts" is in neither, as money between the household's own accounts is a move, no category ("Between your accounts").

**A set is one batch**, recorded by `CategoryDesk.start`, which one Undo by whoever chose it takes back whole, `books.beancount` byte for byte: it says the household started from it, makes its groups (reusing a made group of spending that already reads the same), makes each category with its kind, always written as `new_category` writes it, its group and its place, places the groups, and writes one line of the map for each Plaid category the set maps.
From then the household's own copy in the log is what counts: a later hearth whose sets differ never shifts a household that chose one.

**A set is chosen once.** While one stands, or the ledger, a choice is refused `chosen`, for every member; the household changes its categories one act at a time from there, or Undo by whoever chose takes the choice back first.
Two sets laid over each other would leave which one a category's kind and group came from to the order of two Undos, which no person reads off the screen.

**A set over names the household has** adopts a category of the very same name, its rows staying where they are, now made, with the set's kind, group and place; a set any of whose names reads the same as one the member is told of, differing only in capitals, width or characters that show nothing, is refused whole, by that name's reason, as a name typed would be, so a set never stands beside a look-alike of the household's own.
A name only another member's private rows book to is made as one nobody has, as for `new_category`.
A stated limit: a set holding a name that only reads the same as one another member alone is told of, such as their private `Expenses:PETS` beside the set's `Expenses:Pets`, is not refused, as refusing it would tell the chooser that such a name exists; the two stand side by side, each read by its own members, as for any name typed ("What a category is").

**Beside a ledger of the household's own**, a set is refused `ledger`: the ledger names its categories already, and hearth never invents one beside it (`docs/review.md`, step 4).
"From my ledger" is refused `no_ledger` without one; with one it records only that the household started from its ledger, and makes nothing household-wide, as the ledger's categories may be one member's private ones: every member is told what they were told before, and `chosen` says the household has started.
Which of the ledger's categories to share is a later step.

**The bank map** is a change of the books (`catalogue.BOOKS`), and is laid as merges: each line whose category stands made merges hearth's own name for that Plaid category (`booking.proposal`: `FOOD_AND_DRINK_RESTAURANT` is `Expenses:FoodAndDrink:Restaurant`) into the set's, by the one rule of every merge ("Merging", `Catalogue.laid`), each posting moving exactly when the set's category could take it.
So, on a household that has rows:

- every row booked to the bank's name, accepted or not, lands on the set's category, visibly, by `merged-from`, and back with Undo; its ruling is unchanged, and an accepted row stays accepted (`review.decision`; `tests/test_accept_holds.py`);
- an unruled row hearth would suggest as the bank's name is suggested as the set's category, as any merge reads; what the household learned, from decisions and from its ledger, comes first and is never overridden, and a decision that booked the bank's name agrees with one that booked the set's (`docs/review.md`, "Suggestions, and why");
- the bank's name is listed only for a viewer whose own rows stay on it, its rows being the set's category's (`merged_from`), and a member who merges it elsewhere afterwards replaces the map's line, the later of the two standing;
- the map declares nothing: Plaid's names are made the household's by no line, and a line whose category was removed steers nothing, whatever books to it, so where a member's rows go never rests on anyone's rulings.

A Plaid category a set does not map (a transfer, a loan payment, one Plaid adds later, and in Detailed the medical, travel, entertainment, personal care, services, government and bank fee categories, among others) is booked as hearth names it, as before any set.
The map reaches every member's rows, Blake's private ones too, as a merge does; figures stay each viewer's own scope, so Avery is told the set's names and nothing of Blake's rows, under every sharing short of everything (`tests/native/test_starters.py`).
A ledger brought in after a set leaves the set standing, its categories made; from then step 4 suggests only categories the ledger books, as for every household with one.

## Not answered yet

Later steps add, each on its own:

- a monthly target, each member's own;
- renaming a category in the books too, rather than only how it reads;
- choosing from the household's own ledger at first run which of its categories to share.

Any member may merge categories and change kinds, not only an admin.
The web pages read no label yet.
A kind is set in the app or with `hearth categories`, the same act.
