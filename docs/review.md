# Review

Every imported transaction is in the books from the moment it arrives.
Review is a correction pass, not a gate: nothing waits outside the ledger for someone to look at it.
What keeps that honest is the flag.
A row nobody has checked is `!`, beancount's own marker for incomplete, and every figure that rests on such rows says so.
A figure built partly from unreviewed guesses is never presented as though a person checked it.

`hearth.review` holds the engine; the page is `hearth.web.routes.review`, and the Mac app's way in is `hearth.native.review` (below).

## The rows

An import writes each row it is not sure of as a `!` entry with two postings: the bank's, and one balancing it against the proposed account, or against `Equity:Review:Unresolved` when nothing could be proposed.
One side of a card payment whose other side is not in the books balances against `Equity:Review:TransferPending` instead (`docs/pairing.md`).
Neither is a proposal: accepting such a row settles nothing, and no ruling may book a row against either.
Metadata carries the row's `review-id`, `review-group`, `model-confidence` and `source`, as beancount_nextgen writes them.
`pile.read_pile` reads them; a row without a review id or a group is refused, because a ruling on it could not be kept.
In the household's own books a row Review cannot hold never stops a recompute.
Which rows Review holds is one definition, `pile.asked_pile`, which the books, the carrying of an account (`books.begun_in`) and the matching (`matching._moved_onto`) all read the pile by:

- a `!` entry with a review id but no group, one of more or fewer than two postings, and one whose bank's posting has no amount, are not held, as no decision on them could be kept;
- two entries that share a review id are both held where nobody reviews both, as each is on its own reviewers' desk alone and a ruling counts only while its author may review the row; where somebody reviews both, the one more people review is held, then the earlier, so no member's entry can take a row off another member's desk;
- a row that moves no money a row can say, as a security moved in kind at its cost, which no screen shows as a row (`statements.a_row`), is not held while nobody has ruled on it, as Review must not ask about a row no screen shows; one a ruling or words on record stand on is held, its decision laid over as before, as nothing a member decided may stop applying.

A decision lays over the one entry Review holds by its review id and its bank's account, never another entry that shares the id (`books._keyed`).
An entry Review does not hold stays in the books as it is written, a row nobody has checked where it is one, which the journal and the statements count alike, in no queue.
Its reviewers, the members who may review its first posting's account, are told it beside their queue, on the page and in the Mac app (`Disclosure.unheld`, `not_held`): by its day, its words, its amount, its account and its ledger file's name, never its line, which moves with entries above it they may not see; and why, in words.
Of a review id another entry has too, the cause is said only where the viewer may see that entry, and otherwise only that its review-id cannot be used.
Where a decision on record named it before, they are told that decision is no longer applied, and why.

A row hearth books from a connection (`hearth.plaid.booking`) is named by Plaid's transaction id (`ids.plaid_review_id`), which Plaid keeps when it revises the row.
It is grouped by the category it suggests, so every row in a group suggests the same one, and a row with nothing suggested by Plaid's category, said to be suggesting nothing.
It carries no `model-confidence`: it says instead why it is suggested as it is, in words (`review-why` and `review-reason`, "Suggestions, and why" below).

### Where the imported ledger and the bank disagree

An account carried on from an imported base whose bank's balance does not agree with the base and the rows booked since has one reconciling entry, dated its cut-over, against `Equity:Ledger-Bank-Difference` (`docs/books.md`, "Carried on from the base").
It is in Review as its own kind of row, in the group "Where the imported ledger and the bank disagree", saying so: "The imported ledger and <bank> disagree by this much as of <day>", for the difference.
Its owner confirms it, which books it `*` where it is, or puts its cause right, such as a row the bank counts arriving, and it shrinks or goes at the next recompute.
It is confirmed one at a time, never with a group (`desk.one_decision`), and never excluded, as its account's balance is its bank's.
A confirmation is bound to the difference it saw, as every ruling is bound to what its row said, so a different difference asks again.
Until it is confirmed, the account is not shown as matching its bank.
Its review id is made of the account and its cut-over (`ids.reconciling_review_id`), so the entry derived afresh on every recompute is always the same row.

A row booked on an account hearth kept itself that was then moved onto the base's account it is (`docs/real-ledger.md`) keeps its rulings: a ruling is bound to the row as it was booked there (`RulingStore.formerly`).

## Suggestions, and why

What a row hearth books is suggested as comes from `hearth.proposals`, afresh on every recompute, and is the first of these that gives one:

1. **What the row's owners decided before for the same merchant**: their latest decisions on rows of the merchant, up to the newest 5, when every one of them booked the same category.
   It reads "Dining twice before", counting every decision for the merchant that booked that category.
2. **How the imported ledger books the same merchant**, for a household with one: the ledger's latest entries for it, up to the newest 5, on accounts with exactly the row's owners, when every one books the same one category.
   It reads "As your ledger books it".
3. **The bank's category, as the ledger names it**, for a household with an imported ledger: the rows of the bank's that the ledger holds, on accounts with exactly the row's owners, each give the bank's category beside the ledger's own.
   A bank category is mapped to a ledger category when the ledger holds at least 3 rows of it and strictly more than half of them book that one category; a held row the ledger books as no one category, such as a split, counts against every category.
   It reads "Bank says Restaurant", the bank's category by its most specific words.
4. **The bank's category, as hearth names it** (`booking.proposal`: `FOOD_AND_DRINK_COFFEE` is `Expenses:FoodAndDrink:Coffee`); for a household with an imported ledger only when the ledger already books that category on an account with exactly the row's owners, so hearth never invents a category beside a ledger that has its own.
   It reads "Bank says Coffee".

With none, nothing is suggested and the row is asked plainly: it reads "New merchant" when nothing was decided or booked for its merchant before, "Booked more than one way before" when the latest decisions or entries disagree, and "Not booked to a category before" when every one of them booked it to no category, moved onto an account or ruled not a transaction.
A row with no merchant at all reads "Nothing suggested".
A transfer or a loan payment is never suggested a category: it is asked where its money went ("Where did it go?", below).
A suggested account must be a category the books can post the row to: open on its day in a ledger hearth reads, if that ledger opens it, and taking its currency; otherwise the next step is tried, so no suggestion can make a recompute fail.
No reason is ever a percentage.

A merge of one category into another (`docs/categories.md`, "Merging") is a fact of the books, not something learned: once the merge declares both names, every member's suggestions read the category merged as the one it went into, a decision that booked it agreeing with one that booked the other.
What is learned from decisions and the ledger is still only what `access.may_learn` allows; a merge set aside steers no suggestion.

The household's map of the bank's categories, written when it starts from a set (`docs/categories.md`, "Starting from a set"), is laid as merges of the same kind: each line merges hearth's own name for a Plaid category into the set's category while that category stands made.
So it steers step 4 alone, which reads `FOOD_AND_DRINK_RESTAURANT` as the set's Dining rather than `Expenses:FoodAndDrink:Restaurant`, and a decision that booked either name agrees with one that booked the other.
Steps 1 to 3, their order and every threshold are as they were, so what was learned always comes first and the map never overrides it; the map is a fact of the household's, never learned from anyone's rulings, so it routes no member's rows by what another decided.
An accepted row stays accepted, and moves only as a merge moves it, back with Undo of the set.

A member who owns a rule may forget it (`docs/categories.md`, "Acts that change the books").
Its owners' decisions on its merchant up to the newest ruling then count for nothing in step 1, neither among the newest 5 nor in how many times a category was booked, and the ones made since count as they always do, so the rule is learned again from them; a forget of how the ledger books the merchant leaves step 2 nothing for those owners.
Steps 3 and 4, the order and every threshold are as they were, and a forget never accepts, changes or unbooks a decided row.

### The same merchant

`hearth.merchants.merchant` is the one rule for which merchant a row is from, for Plaid's rows and the ledger's entries alike:

1. A name is used where there is one: Plaid's merchant name, or a ledger entry's payee.
   Only without one is a description read: Plaid's name for the row, then the bank's original description, or a ledger entry's narration.
2. Letters of every script are kept, accents and all, in Unicode's compatible form, and case is ignored: "CAFÉ" is "café", "寿司 BAR" and "拉麺 BAR" are two merchants.
3. A payment processor's prefix before an asterisk is dropped: `SQ *`, `TST*`, `PAYPAL *`, `SP *`, `IN *`, `DD *` and the like, generic services, never a merchant.
4. After the first remaining asterisk, a first word that reads as a word is the same company's service and is kept, as a member books "UBER *EATS" and "UBER *TRIP" apart; anything else there is the network's reference for one payment and is dropped ("AMZN Mktp US*2K4AB1" and "AMZN Mktp US*RTQPL" are "amzn mktp us").
   A word reads as one when it is letters alone with a vowel (a, e, i, o, u or y), never four consonants running, no "q" but before "u", and no two of "j", "k", "q", "v", "w", "x" and "z" side by side; a word in a script other than Latin always does.
   About 97 English words in 100 read so, and about 4 in 10 references of five random letters, 2 in 10 of eight: such a reference is its own merchant and learns nothing, which is the safe side to err on, as the other side would book one company's two services as one.
5. In a description only, the words the bank starts with to say how the money moved are dropped from the front, with the date or number after them: any run of the words banks use so (`LEAD_IN_WORDS`: "card", "purchase", "debit", "bill", "payment", "pin", "with", "preauthorized" and the like), in any order, followed by a date or number.
   So "PURCHASE AUTHORIZED ON 09/12 STARBUCKS" is "starbucks", "ACH DEBIT 0012 GEICO" is "geico", "CARD PURCHASE WITH PIN 09/12 SAFEWAY" is "safeway", "PREAUTHORIZED DEBIT 0912 COMCAST" and "BILL PAYMENT 0912 COMCAST" are "comcast", and a phrase no bank was seen to use yet is read the same way, as long as its words are among them.
   A run with any other word in it is no lead-in, so a merchant whose name merely starts with one of those words is never cut: "ELECTRONIC ARTS 123", "CREDIT ONE BANK PAYMENT", "ON THE BORDER 123", "CARD SERVICES 123", "SALE AT TARGET"; and a name, never a description, is never read so at all ("Card Factory").
   A lead-in with nothing after its date or number, "CARD PURCHASE 09/12", is no merchant.
6. Everything from the first word holding a digit or starting with "#" is dropped, with "store", "str", "no" or "location" just before it, so "STARBUCKS #1234 SEATTLE WA" and "Starbucks Store 01234" are "starbucks"; but never while the words kept so far are only generic ones or a kind of place ("bar", "cafe", "club", "deli" and the like), so "The 1849 Club" and "The 9 Muses" stay two merchants, "BAR 22 NYC" is not every bar, "A 1 AUTO" stays itself, and "7-Eleven" too.
7. Punctuation is a space, but for "&" and "'" within a word.

What is left is the merchant, unless every word of it is generic ("the", "check", "payment", "debit" and the like) or a number: that is no merchant, which is never the same merchant as anything, so "CHECK 1001" teaches nothing to "CHECK 1002".
Plaid's merchant name and the bank's description can still differ ("Blue Bottle Coffee" and "blue bottle"), and are then two merchants: the rule never guesses that two names are one.
`tests/test_proposals.py` holds it to a table of real-shaped bank text, to keeping apart every pair of merchants in it that are different and together every pair that are one, and to a corpus of invented merchants written in several banks' styles, none of which may share a key with another or take more than one.

### Whose decisions teach whose rows

A suggestion for a row learns only from rows on accounts with exactly the row's owners, and from rulings made by one of its owners (`access.may_learn`), for its owners' decisions, the ledger's entries, the bank's categories as the ledger maps them and which categories the ledger has alike.
A suggested category is shown as the row's category to everyone the row's transactions are shared with, so it may come only from accounts shared on exactly the same terms.
So one member's categories never reach another member's rows; a member's own rows never learn from a joint account, whose detail one owner cannot share without the other; and a joint account's rows learn from either owner's decisions on it, never from one owner's own account.
Sharing grants nothing here, and neither does being an admin.
The reason is told only to whoever reviews the row, on the Review page and through the native doorway, never to someone the row's transactions are shared with: "twice before" is about the owners' other rows.
`tests/test_privacy_boundary.py` and `tests/native/test_doorway.py` crawl a household set up for every way a suggestion could carry one account's categories to another's rows, a third member who owns nothing among them, under every way of sharing it (`tests/learned.py`).

### A suggestion is never a decision

A remembered merchant only sets the suggestion.
The row still arrives flagged `!` and waits for a member, however often its merchant was decided before; nothing is accepted on anyone's behalf, after a delay or otherwise.

### Why an accepted row never comes back

A ruling makes its row immune to what hearth learns.
An accept keeps booking the row to the account it recorded, and stays valid, for as long as the bank's own inputs to the row are what they were: what the row says (`ids.says`), which binds every ruling, and the bank's own category, recorded with the accept (rule 4 below).
What hearth learns, from the household's decisions, its imported ledger, the bank's categories as the ledger maps them, who owns which account, what is matched or connected, may change what a row nobody has ruled on suggests, and never anything about a row somebody has.
So claiming, matching or connecting an account, replacing another connection, setting a category's kind, adding a member, another member's rulings, and deciding other rows of the same merchant again all leave an accepted row booked where it was accepted; `tests/test_accept_holds.py` holds every one of them, and that the bank changing a row's amount, day or category still brings it back.

The one other thing that can bring an accepted row back is the books being unable to hold it: a ledger imported since that closes the account it was booked to, or opens it for another currency (`decision.postable`).
Laying it there would fail the recompute, so it is asked again instead.
A row is never booked to such a category in the first place: the desk refuses a category the books hold that is not open on the row's day, or not in its currency (`desk.NotOpen`), and the page says so.

What a row nobody has ruled on suggests is also kept from shifting under a member while they work: a ruling teaches a row only if it was made before the row first arrived, the start of the sync that first stored it (`Feed.arrived`).
So a whole merchant accepted at once teaches the rows that arrive after it, not the rows beside it in the queue the member is looking at.

A ruling on record that would move a row onto a carried account, or leave out one of its bank's rows, decides nothing (`decision.guarded`): the row waits again at its proposal, and Review says which it was, "Moved onto an account that now takes only its bank's transactions" or "Excluded, but its bank now counts it in the balance it reports", and counts such rows apart from those whose suggestion or bank changed.

## Rulings, and how they reach the books

A member can:

- **accept** one row, or a group, as suggested;
- **book** one row against another account: any spending or income category, or one of their own accounts the books hold open on the row's day, or that they named (`docs/books.md`, "Accounts hearth does not see"), never anyone else's, an account nobody claimed, or equity, which are all refused alike so a refusal names nobody;
  never, either, one of their own accounts whose balance its bank reports, or will once a sync clears what keeps it unknown, which takes only its bank's rows, refused with a sentence saying so (`docs/books.md`);
- **move a group** of rows whose other side hearth does not see onto one such account or category, in one decision ("Where did it go?", below);
- **exclude** one row: it is not a transaction, and books nothing; never a row on an account whose balance its bank reports, or will once a sync clears what keeps it unknown, as the bank counts it.

Rulings live in the app database (`review_rulings`, `review_ruling_rows`), append-only and keyed by review id, never by position in a file.
They store who ruled, when, and why (an optional note).
A bank's amounts are only ever the feed's; the one amount a ruling stores is a split's share of a row, and the shares always add up to the row's own amount exactly (below).

### Changing a row

A member changes a row on their desk with one ruling, which one Undo takes back whole (`ReviewDesk.amend`, `docs/editing.md`):

- **booking** it against a category, or one of their own accounts a row may be moved to, as `set_account` books it, whether it was reviewed before or not;
- **splitting** it across two to twenty parts, each a category or such an account and its share in the row's own sign, one part taking whatever the others leave (`decision.split`), every share of the row's sign and none of nothing; a split reviews the row, and lays its parts in place of the proposal;
- **its words**: a payee, a description and a note, each a whole snapshot of that word, none being the bank's or the ledger's own; the books keep the bank's words beside them (`was-payee`, `was-narration`), the note as `note`, and the ruling that gave them as `amended`, which names no member.
  Words alone review nothing, except that saving them on a row waiting at a suggestion accepts it as shown, while `desk.SAVING_REVIEWS` says so: that is the owner's open question, decided as its recommendation until answered.

Every change is bound to what the row said when it was shown and to the newest ruling on it then (`ReviewDesk.version`), so a save made from a row the other owner of a joint account changed since is refused, `Changed`, and nothing of it is kept.
A bank revising the row unbinds a split and words as it unbinds any ruling.
A split's part onto an account carried on from the imported ledger, or one the books do not hold open on the row's day, is set aside at the recompute as a single account would be (`decision.guarded`, `postable`); the row's words still stand.
Putting a row back (`ReviewDesk.put_back`) is one ruling that leaves it unreviewed at its suggestion with its own words, and Undo takes that back too.
A carried account's difference with its bank is never changed, only confirmed.
Only an owner of the row's account has it on their desk; anyone else is told the row is not there.
Of those, a member may book a row otherwise than as it is proposed, split it, give it words, rule it not a transaction or put it back only if they own every balance-sheet account the row touches as imported, its bank's side and a proposal on such an account, and every one the change would post to (`desk.may_change`, `access.may_amend`).
So a row the household's ledger set aside from Avery's account to Blake's, or to an account nobody has claimed, is accepted as proposed by Avery alone, as accepting leaves it posted exactly as its own proposal and moves nothing off anyone's account (`desk.may_accept`), and changed otherwise by nobody but a member who owns both; a change that would is refused as an account not one's own is, naming nobody (`NotTheirs`).
The recompute holds every ruling on record to the same rule, so one that breaks it decides nothing and its row waits as imported, whichever way it was recorded.
Nor may a member replace how a row is booked now without owning every balance-sheet account its standing decision books it to (`desk.posted`): once Avery's split has put part of a joint row on Avery's own account, Blake may not book the row elsewhere, split it again, exclude it or put it back, and is refused as `NotTheirs`, as for any account not Blake's.
Blake may still give the row words, which move nothing: they are the entry's words, so Avery sees them on that entry beside her part, on her own account's page too, as any owner of the row does; a note stays with the row's owners, and is shown to nobody else. Avery, who owns every account it touches, may always change or take back the split, after which Blake may book the row again; an admin has no say in it, as in anything to do with someone's money, so no household is ever left with a row nobody can change.
The recompute reads each row's rulings in the order they were made and decides the row from those that stand before each one, so a later ruling that would replace a decision booking part of the row onto an account its author does not own decides nothing, and the earlier one stands, the same way every time; an undo takes back only its author's own ruling, so it is never held to this.
What Blake is shown of such a row is what any joint owner is shown of a row that moves money to an account not theirs: the row, its day and amount, its sides on accounts Blake may see, and one side saying the rest went to another account, never which, whose amount is what the other sides leave (`docs/native.md`, "The journal"); Review says it is split, and never names the part's account.
This is a change: before it, the owner of a row's bank side could book, exclude or move a row whose other side was another member's, moving that member's posting; such a ruling on record stops deciding at the first recompute after the upgrade, and the other member's account regains the posting the row was imported with.
Its row waits, saying to whoever reviews it "A decision on it was set aside: it moves money on an account that is not yours", never that nobody has ruled on it (`decision.SET_ASIDE`).
In the invented households the suites run, no ruling on record breaks the rule, so none of their figures changes.
A save is bound to the newest ruling on its row when it was shown, and that is checked again inside the transaction that records it, so of two saves from one showing at the same moment one is kept and the other is told the row changed since (`RulingStore.record`, `Stale`).
Whatever the app database holds of a split, a number that is no number, an account that is no account's name, another currency, a share written to more places than its row's amount, its parts no longer adding up or onto another member's account, it decides nothing and its row waits as imported: nothing in the app database can fail a recompute (`rulings._part`, `decision.split`).
Text no file can hold, a lone surrogate a JSON request may spell, is refused wherever a member writes text, as any malformed request is (`db.storable`).
A split teaches nothing, and counts as booking its merchant to no one category, as a ledger's split entry does; words teach nothing, and the merchant is always the bank's.

The ledger file stays as the import wrote it.
Each recompute of the books (`hearth.books`) lays the rulings over it (`review.overlay`): a reviewed row becomes `*` against the account it was reviewed as, an excluded row is dropped, and an unreviewed row stays exactly as imported.
Balance checks run on the result, so a ruling that would break one is reported like any other disagreement.
Every ruling starts a recompute in the background; one asked for while another runs is run straight after it, never dropped.

Which ruling decides a row (`review.decision`):

1. A ruling on the row itself wins over a ruling on its group.
   A row ruling that leaves the row unreviewed, a reopen or an accept whose proposal has since changed, wins only over earlier group rulings, so a later group accept still decides the row.
2. Among rulings of the same kind, the later one wins, so a ruling is taken back by making another.
3. Every ruling is bound to what its row said when it was made: which account, which day, how much (`ids.says`).
   A bank revises transactions it sent, and a decision about a row as it was is not a decision about it as it is: a charge booked as groceries says nothing about the same charge at three times the amount.
   Keeping the ruling would mark the revised row checked when nobody checked it, and dropping it would lose the decision without a word, so neither happens: the row is unreviewed again, at its proposal, and the queue says the bank changed it after it was reviewed.
   The ruling stays on record.
   A revision that only tidies the description or refines the category changes none of this; a changed category changes the proposal, which the next rule covers.
4. An accept is bound to what its author was shown, and books the row to the account it recorded for it.
   For a row hearth booked from a bank, it holds while the bank's own inputs to the row are what they were: what the row says (rule 3), and the bank's category, recorded with each accept since hearth began learning suggestions.
   An accept recorded before then holds while the bank's category alone still names the account it accepted (`booking.proposal`), exactly as it always did.
   What hearth learns never undoes either ("Why an accepted row never comes back", above).
   For a row an imported ledger set aside, it holds while the ledger still proposes that account.
   When it stops holding, the row is unreviewed again, and the queue says why: that the bank changed how it describes the transaction since it was accepted, when the bank's category changed, or that its suggestion changed, for an accept recorded before then or a ledger's row.
5. An accept never covers a row the import proposed nothing for.
6. Undo withdraws exactly one decision (`Ruling.withdraws`): it decides nothing from then on, and nor does the withdrawal, so whatever decided the rows before it decides them again, and a row nothing decides any more is unreviewed, saying a decision on it was taken back.
   So undoing a second booking of a row restores the first, and undoing a row's own decision after its group was accepted leaves the group's accept deciding it.
   A decision is taken back once, and only by its author.
   This is a change: an undo used to record a reopen, which left every row it covered unreviewed whatever had decided it before; a reopen on record from then keeps that meaning.
   Taking a decision back is not reviewing, so it does not move when the member last reviewed, and a withdrawn decision teaches no suggestion.

Binding starts at the page.
Every form sends back the rows it showed with the account each proposed then, and the desk accepts a row only if it is still waiting and still proposes that account.
A row that changed between the page and the click is left waiting, and the member is told.
A group accept covers exactly the rows the page showed, so a row that arrives in the group later waits to be seen.

A group can be accepted in one go only when that is one decision about one kind of transaction (`desk.one_decision`): every row waiting in it has the same suggestion, and the group is not one an import made of what it could not place ("Unsure", "Unknown", "Other" and the like).
A group of guesses, of mixed suggestions, or with a row nothing was suggested for, is reviewed row by row.
The desk enforces this, so neither the keyboard nor a forged request can bulk-accept such a group; the page simply offers no button for it.

**Undo** takes back exactly the last decision, whether one row or a whole group, and the page says how many transactions it covers; they are then as they were before it.
It is offered right after the decision and until the next one; after that, any transaction can still be changed from the queue.
A member can only take back their own decisions.

There is deliberately no auto-accept, after a delay or otherwise: it would mark as checked transactions nobody looked at, which is exactly what the flag exists to prevent.

### Leaving a row for the other owner

A reviewer of a joint account's row may leave it for its other owners, with an optional note of its own (`ReviewDesk.leave`, the app's F).
A leave decides nothing: the row stays `!`, waiting for every owner, and any of them may still decide it.
It is kept apart from the rulings, in `review_leaves`, its note in `review_leave_notes`, and no recompute, proposal, export or books file reads either (`hearth.review.leaves`).
So a leave never changes a figure, never moves when its author last reviewed, never makes another owner's open edit refuse as changed since (`ReviewDesk.version` reads only rulings), and nothing it records can fail a recompute.
Its note is the leave's, never the row's note, which is a word of the entry the books hold (`docs/editing.md`).

A member may leave a row only while it waits and still says what it said when it was shown (`ids.says`), and only when someone else reviews it: another owner of its account who, like the member, owns every account the row is on as the books hold it now (`ReviewDesk.may_leave`, which the app is told on every row, and `NotShared` otherwise).
So a row of an account one member owns alone is never left, and neither is a joint row the household's ledger set aside onto one owner's own account.

A row stands under a leave while all of these hold (`ReviewDesk.left`):

- the leave is the newest on the row that nobody took back;
- the row still waits, and still says what it said when it was left;
- no ruling that says how the row is booked, and counts by the rule the books decide it by (`desk.applies`), was made after it: each leave records the newest ruling on record when it was made, so this is known exactly, never by comparing two moments;
- its author and the member told it both still review the row and own every account it is on as the books hold it now.

So a decision by any owner ends it, and taking that decision back brings it back, as an undo brings back whatever stood before; a later leave by either owner replaces it, so the other owner may leave it back.
A row moved onto one owner's own account takes the leave, note and all, from the other owner, and it comes back only if the row does.

Who is told: only its author and those it was left for, on their own desks: who left it, by name, when, for whom, and its note.
In every order of the queue, a row left for the member comes first and a row the member left comes last, and the queue says how many of each in words ("Blake left 2 transactions for you", "You left one transaction for Blake").
Nobody else is told anything of it, not that it exists: not a member the account's transactions are shared with, not an admin, not a third member, on no page and through no answer of the doorway; every figure and every page is the same, byte for byte, with leaves on record or without.
Only its author takes it back (`ReviewDesk.undo_leave`), once, and the step is in the sitting's list (below).

### A sitting

What a member decided in Review since a moment, the newest ruling and the newest leave on record when the app began the sitting, is listed newest first, each decision in words and whether Undo still takes it back (`ReviewDesk.sitting`): Command-Z steps back through them, each taking back exactly one decision.
A sitting ends when the app quits; earlier decisions are changed from a row's history or from Transactions.

### Changing an entry of the household's own ledger, or a card payment

An entry of the imported base, and a card payment hearth booked once from a bank's row and a card's (`hearth.plaid.pairing`), is changed at its own desk, `EntryDesk`, which `Disclosure.entry_desk` builds from the latest books (`hearth.review.entries`, `hearth.review.entrydesk`, `docs/editing.md`).
Each is named so a change to it holds on every recompute: a base entry by its place, a hash of the base's digest, its file's path within the base and its line (`ids.base_entry_id`), which lasts because the base can no longer change once anything rests on it; a card payment by both rows' review ids (`ids.pair_entry_id`), and by the pairs it was booked as before its bank or card was connected again (`entry-formerly`), so a word given before a reconnect still holds, except on a side held as one of several rows nothing tells apart.
A row the base set aside for review keeps its review id and is changed in Review, as above; an entry a plugin made, `pad`'s among them, two entries at one place, an entry that posts to equity, and every entry of a ledger inherited where it is (`HEARTH_LEDGER`), which may still be growing, have no lasting name and are changed by nobody.
What names an entry, and that it is a card payment, are keys hearth writes itself (`entry-id`, `entry-kind`, `entry-formerly`), and they are taken off every entry of every ledger as it is read (`books.HEARTHS_OWN`): a books file fed back as a ledger, or a ledger copied from one, names nothing a member may change by carrying them, and an entry carrying `source`, as a ledger kept from hearth's exports does, is still the ledger's own.
Every other key is read as before, the review keys a row set aside for review carries among them, so a base made from an earlier books file decides its rows exactly as it did.

What may change, in one ruling that one Undo takes back whole:

- **its categories**, booked again to one category or split across two to twenty, keeping their total exactly, for a base entry whose categories are plain amounts in one currency; never onto a balance-sheet account, and never for a card payment, which has nothing in it that is a guess (`Unbookable`);
- **its words**, a payee, a description and a note, as for a row; a card payment's payee only ever says it is one, so it takes a description and a note;
- **its facts**, its day, and the account and amount of its one balance-sheet posting, or that it is left out of the books, only for a base entry no bank reports any account of: not one on an account a confirmed connection feeds, carried on, matched, postponed or a brokerage's, nor one holding a security, all of which keep their facts (`Kept`), as the owner decided a bank's date or amount is never changed where the bank reports the balance.
  An amount and an account change only on an entry of one amount on one account against one category, which takes the new amount too; the account must be the member's own, under Assets or Liabilities, and open on the day.

Every change is proved before it is stored, over the latest books in memory, by the function the recompute lays it with (`hearth.review.proof`): with the entry as the change makes it in place of how the books hold it now, every balance check on every account either touches must still pass exactly, a category's as much as a bank account's, and every check on an account above them, which covers them.
So rebooking a category the ledger checks the total of, changing an amount, moving a day past a check, and any change inside a stretch a `pad` filled, which the base fixed when it was loaded, are refused, `Checked`.
The proof reads only what the change adds and takes away, posting by posting, against the checks on the accounts it touches: every check passes before anything a member decided is laid, and changes to different entries add up, so each is proved on its own, in time in proportion to the checks it meets, at the desk and at the recompute alike.
The recompute lays every change after the review rulings (`books.compute`, `entries.lay`): each entry's facts, then its categories on the entry as its facts made it, then its words.
The unit of proof is the act: everything one act recorded is one change, a decision on a group's rows, a split's parts, one change to one entry; a ruling recorded before acts were proved is an act of its own.
Acts are proved apart unless they meet a check on one account, or on one above both: they fall into groups by the checked accounts they touch, and each group is proved on its own (`proof.standing`).
In a group, every act stands when together they keep every check, as decisions that stood before they were proved and keep the checks only together do, so nothing decided then comes back to Review for it; otherwise each act stands that keeps every check with those kept before it, which always add up to nothing, so each that keeps them on its own, and one that does not stand gives up its booking first, then its facts, saying why.
So the invariant: adding, taking back or breaking any ruling that shares no checked account with a member's rulings never changes which of that member's rulings stand (`tests/review/test_proof.py`).
A check on an account above several, or on a category, joins every act that meets it, across members: their acts are proved as one group, so a member's act that keeps the checks only together with others in that group stands or waits with them; an act that keeps every check on its own always stands, whatever anyone else decides.
A row of an act whose bank revises it is no longer decided by that act, so what is left of the act is proved without it: where the rest keeps every check on its own it stands, and where it kept the checks only with the revised row, all of it waits, saying a decision on it was set aside.
A review ruling is proved the same way, at the desk and again before the recompute lays it (`ReviewDesk`, `books._proved`): booking a row in Review to a category the ledger checks, on a day before the check, would break it, so Review refuses it at once (`desk.Checked`, `checked` to the app), and one on record round the desk decides nothing, the row waiting as imported and saying why.
A decision on several rows is proved as one change at the desk too, as is a split, so rows that keep a check only together may be decided together; when together they do not, the rows that keep every check on their own are saved and the rest left waiting, and the page says how many were left because of a check (`Acceptance.checked`).
Known limit: a single act is proved against the books as they stand with it added, so the first of two rows that keep a check only together is refused when decided alone; deciding them together, on the page that shows them so, saves both.
A row is proved as the books hold it now, a split or another decision on record included, against the row as the ruling books it from what the import wrote (`ReviewDesk._imported`), so a row of three postings is never refused for having been split.
Whatever no longer holds decides nothing and says why (`Amended.reasons`): a change round the ownership rule, facts on an account a bank reports now, facts the app database cannot read as facts, a change that would break a check, and a split whose entry's amount changed since, as once the change of amount it leaned on is taken back; nothing the desk takes and nothing in the app database can fail a recompute.
An amount a member gives, an entry's or a split's share, is less than a trillion (`rulings.LARGEST`, refused at the desk as `TooLarge`), and it is written as a row's own amount is, padded to its currency's standard places where typed more coarsely and never cut, as -1.1 dollars is -1.10, `1E+1` is 10.00 and 12.345 stays 12.345, at the desk, in the books and in the books file (`amounts.written`); anything else the app database holds is read as no amount at all.
On a ledger of 20,000 entries checked every month, with 500 changes of day, a whole recompute takes about 2.0 s against 1.9 s with none, the one with a change that breaks a check included, where laying the books out again for each change took 41 s; the desk proves and records each change in well under a millisecond, where it took 73 ms.
Saving a change on an entry the ledger flagged `!` reviews it, as the owner decided.
The books keep the ledger's own beside every change (`was-date`, `was-account`, `was-amount`, `was-payee`, `was-narration`), and every ruling that changed the entry as `amended`.

An entry is on a member's desk only when they own every balance-sheet account it touches as the ledger has it (`access.may_amend`), so an entry from the joint account to Blake's own is Blake's alone to change, and one from Avery's account and Blake's together is nobody's; anyone else is told exactly what they would be told of an entry that does not exist (`Concealed`), for the entry, its history and every act.
Every other account the change posts to, and every one its standing facts post to, must be the member's too, at the desk and at the recompute, as for a row.
A member sees an entry as it stands only through accounts they may see now: once the owner of both moves a joint account's entry onto their own account, the joint account's other owner no longer has it on their desk, and every act on it answers as for an entry that does not exist.
They are told instead that it left the joint account (`EntryDesk.moved_away`): the day and amount it moved the joint account by, which they could see already, who moved it, by name, and when; never where it went, its amount there, its words or its note, which stay with its owners now.
When is the moment of the change that took it away, and no later change to it, on an account that is not theirs, ever moves it.
An amount a member gives an entry, a count, or a share of it, is no finer than its currency's own places (`amounts.typed`): two for dollars, none for yen, three for a Bahraini dinar; a finer one is refused at the desk as `NotAnAmount`, in words from the currency's places, while one already on record from before the rule is laid as it was given, so no decision is lost to an upgrade. What a bank or a ledger writes finer is kept exactly, and the share that takes the rest of such a row is what it leaves, exactly. Nothing a member may enter, and nothing they are told, depends on another member's entries (`docs/amounts.md`).
Only the owner of the account it went to may move it back.
Every act is bound to what the entry said when it was shown and to the newest ruling on it then, checked again inside the transaction that records it (`EntryDesk.version`, `Changed`).
An entry's history (`EntryDesk.history`) says who made each change, by name, when, and what it set; only whoever may change the entry is told it, and the other owners of a joint account are told each other's names there, as they own it together.
It tells a member only the changes made while they owned the entry, and the moves that took it off their accounts and brought it back, by whom and when: never what another owner did to it while it was on their own account alone.
An entry brought back onto a joint account is seen whole by both owners again, as it stands, a note written while it was away included.
Putting an entry back (`EntryDesk.put_back`) sets its categories, words and facts to the ledger's own in one ruling, which Undo takes back.

A base entry's categories as changed do not teach suggestions yet: what the ledger teaches is read from the base before any ruling is laid (`booking._proposer`), and teaching from a member's change is left for when suggestions are read from the books as laid over.

### Entries made by hand, and counts

An account is kept by hand when no bank reports its balance: an account a member named, which hearth does not see, or an account of the household's own ledger no connection feeds or is matched to, holding no security (`EntryDesk.kept_by_hand`, `hearth.review.hand`).
Its owners may make entries on it (`EntryDesk.enter`): a day, an amount in the account's own sign, where the money went, one category or parts across categories and other accounts of theirs kept by hand, and its words; one ruling (`Action.ENTER`), which Undo takes back, naming the entry by an id of its own.
Each recompute lays every entry made by hand that stands into the books with `source: "hand:<id>"`, which names no connection, and it is changed afterwards as any entry of the ledger is, putting it back taking it out, as it has no original.
One on an account the ledger checks must keep every check, as any change must; one on an account a bank reports, written round the desk, decides nothing and says why (`Books.by_hand`).

Its owners may also count it (`EntryDesk.count`): what it holds at the end of a day, one ruling per account and day, a later count of the same day replacing it.
On an account a member named, the first count anchors it, an opening against `Equity:Opening-Balances` worked out from the count less what the books hold on it by then, and the account is valued from then on, leaving `Books.unseen`, with no month before the count whole for it (`Books.positioned`, `Books.counted`).
Every later count, and every count on an account of the ledger, is asserted after a difference: one entry dated the count's day for what the count and the books disagree by, flagged against `Equity:Count-Difference` and in Review in a group of its own, "Where your count and the books disagree".
It is derived afresh on every recompute from the counts and the books with every other decision laid, so it shrinks or vanishes once the forgotten entry is made.
What a count derives, its opening or its difference, is proved against every check the books hold on each account it posts to and every account above them, the equity side's included, and a count that would break one decides nothing (`hand.COUNT_CHECKED`, refused at the desk as `entrydesk.CountChecked`); only the count's own check passes by construction.
A decision on a difference, placing it under a category or confirming it, is proved against the count's check too, so it can never be left out (`desk.Checked`).
Until it is placed or confirmed, the account is not shown as checked: `Books.count_waits` holds it, and its standing reads unchecked with `counting` beside it, told with its balance to whoever may see the balance, as a carried account's `reconciling` is (`disclosure.balances`).
Coverage does not wait on it: a count's own day is a balance its owner stated, so that day is known, and the difference itself is a `!` row, counted in what rests on unreviewed rows like any other.
A count's opening, differences and checks are balances, kept out of transaction lists, but they are the account's history: its months are known from its first count to its newest entry or latest count, each count's day among them whether or not it moved anything (`hand.count_days`).
A count's check is the member's own word, not a bank's, so rows may still be moved into a counted account in Review, and its next difference takes them in.
No connection is matched to an account with an entry made by hand or a count on it (`RulingStore.amended_facts`).

### A row's history

Every row on a member's desk has a history (`ReviewDesk.history`): each ruling recorded on it, oldest first, who made it, by name, and what it set (accepted, category, split, excluded, payee, description, note, put back, taken back, added, counted, left, leave taken back, moved away or brought back), as an entry of the household's own ledger has one (`EntryDesk.history`).
A joint account's owners own its rows together, so each is told the other's changes by name, as the owner decided.
A change is told if the member owned every account the row was on just before it or just after it: a move onto another member's own account is told, and the move back, and nothing done to the row while it was wholly on that account.
Each move is told as that alone, by whom and when, never what else it set: the move away as "moved away", so a note set as the row left is not the other owner's to learn, and the move back as "brought back", as a category chosen in the same act is the row's present category, which the member sees anyway.
Who owned the row when is never worked out by replaying what each change did: it is what the changes up to it decide, by the one rule the books decide every row by (`desk.applies`, `decision.decide`, and a carried account's guard), so the history and the books cannot disagree.
A change whose author was not entitled to make it decided nothing, and is told to nobody.
A change stands while the books hold it: one taken back, or one the books set aside (a check it would break, a carried account it would land on), does not.
An entry's history is told by the same rule (`EntryDesk.history`, over `entries.timeline`).

A change told whole says what it set, field by field, as it was just before and just after (`history.Value`): the category or split, as each part's category or account and its amount in the row's own currency and sign, exactly as the editor takes and shows it; the payee, description and note; and, for an entry, its day, account and amount, and whether it is left out.
A change told as "moved away" or "brought back" carries no value, and a member shown a row only by what its owner shares is told no history at all.
Each value is judged by what the member may see today, never by what they could when the change was made, so a later change in who owns what or what is shared never tells an older value: an account they do not own today is "another account", in the same words whoever's it is, a member's own, one named by hand, or one nobody claims (`native.editing.ELSEWHERE`).
An entry made by hand is told as added, with what it was made as.
What a count and the books disagree by tells each count of its account on its day, and each undo of one, as who counted and the balance counted before and after it, only to a member who may see how the account's balance came to be (`access.may_see_balance_history`); to anyone else no count is told at all, not even its day, which is itself what only the balance history tells.
A leave, and its undo, is told to whoever reviewed the row and owned every account it was on when it was left, with whom it was left for and its note, as Review tells a leave; a leave taken back tells only that it was left and taken back, by whom and when, and no note.

### A bank connected again

A bank removed and connected again sends its whole history again, under new transaction ids, so every row of it has a new review id; the books take each transaction once, from the working connection, as before (`booking._gives_way`, `Registry.connected_twice`).
What its member decided on those rows comes back, on the same member's same account, and only where the account and the row are recognised with confidence; anywhere else nothing is inherited, and the row is asked afresh (`booking.succession`).

The older connected account that gives way to a newer one is succeeded by it only when all of these hold:

- both connections are the same member's, and the member filed both accounts into the same ledger account: recognition never crosses members or ledger accounts;
- the newer is in the same group `Registry.connected_twice` makes, the same last digits at the same institution, and is the one connection of that member's linked next after the older, two linked at the same moment being none;
- of the older's rows from the day it gives way, a strict majority (`booking.RECOGNISED`, more than half) are sent again: the same amount in the same currency at most seven days apart (`booking.ONE_ROW_APART`).
  The history has to agree, so the last digits and the institution's name are never enough.

It declines, and nothing comes back, when the bank is connected again by another member, filed into another account, has no row in common with what was given way, or sends again half its old rows or fewer.

Within an account so recognised, rows are told apart by four things: their day, their amount, their currency and how the bank describes them, every word it gives once tidied, whole (`booking._one_to_one`, `booking._described`).
The merchant `hearth.merchants` finds in those words is never used to make two rows one: it is the same for two stores of one chain, two payments through one app and two machines of one bank, so two transactions it names alike would hand one's decision to the other.
Whatever order they are read in, the rule is:

- a row sent again is the row sent before when the two agree on all four, and each side holds as many rows that agree with it as the other;
- rows that agree on all four are interchangeable, as which is which is nothing anyone could tell: where each side holds two or more of them, each is held as one of the other side's (`review-interchangeable`), and keeps what was decided only where those rows were all decided alike, as two rides on one day both booked to transit are; where they were decided differently, none keeps any decision;
- where the two sides hold different numbers of rows that agree on all four, none is held;
- a row of the same amount on another day, or described otherwise, is another transaction, and no rival: a coffee of one amount four mornings a week is four rows, each its own, and a car wash and a lunch of one amount on one day are two.

Anything less inherits nothing, which is the side hearth errs on, and a row that could be one decided before waits in Review saying "Its bank was connected again, and this could not be told for sure from what was decided before, so it is asked afresh", told only to whoever reviews it, as every reason is, and only when one of those rows was decided.
A row sent again with no row sent before like it is a new row, asked as any is, as another company's charge of the same amount on the same day is.

A known limit: a row the bank sends again on another day, as a charge it now dates a day later, is not certainly the one decided before, so it inherits nothing and is asked afresh, with the row it could be.

Measured on an invented household's year, about 900 rows of recurring merchants, a coffee of one amount most weekdays, two transit fares of one amount most weekdays, groceries, subscriptions, rent, a utility and fortnightly pay, connected again to send back the same rows under new ids: every row is held, as it was when rows were told by their merchant, nearly half of them as one of rows nothing tells apart, and every decided row keeps its decision where each merchant's rows were decided alike; with one row in twenty decided otherwise at random, 96 rows in a hundred keep theirs.
An account carried on from the imported ledger is succeeded the same way once its new connection is matched to it again: the cut-over, the rows the base holds and the reconciling entry are all derived from the base and the bank's rows as before, so nothing is booked twice, and a ruling on a carried row's former self decides the row sent again and keeps the match fixed (`books.begun`).
Two connections linked at the same moment are never told apart as older and newer (`booking._next`), so neither succeeds the other.
Rows are found by their description, amount, currency and day, so telling them apart takes time in proportion to the rows: 20,000 a side in about 0.15 s, where holding every row against every other took 37 s.
The rulings on 20,000 rows read through their former ids take about 0.08 s, where looking each former id up in a list of them all took 2.6 s (`RulingStore.covering`).

A row sent again carries the review ids it was sent under before (`review-formerly`), those it is told apart from by nothing (`review-interchangeable`), or those it could be (`review-alike`), so every reader of the books' review rows, the desk and the recompute alike, reads its decisions through them (`RulingStore.covering`): rulings, splits and words, a group's rulings among them, through any number of reconnects.
Each is still bound to what the row says now (`ids.says`) and an accept to the bank's own category, so a decision about the row as it was sent before is no decision about it once the bank revises it, as for any revision.
An inherited decision is laid like any other, so it never lands a row on a carried account (`decision.guarded`), and Undo takes it back on the row sent again.
Nothing about this is stored: it is derived afresh on every recompute from what Plaid sent, as the books are.

## The queue at a thousand rows

A first import can be over a thousand rows in thirty-odd groups, most of them a few kinds of transaction.
`review.queue` makes that tractable:

- **Grouped by default**, largest group first, so payroll and peer-to-peer transfers are one decision each.
  A row hearth booked is grouped by the category it suggests, named for it ("Food and drink: coffee", "Dining", "Income: wages"), whichever step suggested it, so a group is one decision however many merchants and reasons are in it, and there are about as many groups as categories, never one a merchant.
  A row with nothing suggested is grouped by Plaid's category, said to be suggesting nothing ("Food and drink: fast food, nothing suggested"), so no group's name names a category some of its rows do not suggest; a transfer or a loan payment keeps Plaid's words alone, which "Where did it go?" reads.
  A group with one clear suggestion is one button, binding every row it shows; a group without one opens its first rows for a look and links to the rest.
- **One by one**, in pages of fifty, for working through rows individually.
- **Ordered by any dimension**: group size, lowest confidence, most sure, largest amount, newest, oldest, account or suggested category.
  Lowest confidence and largest amount find real errors fastest.
  Each row says why it is suggested as it is ("Dining twice before", "As your ledger books it", "Bank says Restaurant", "New merchant"); a row an importer scored says its band in words ("Low confidence", "Nothing suggested"), as the design asks, never as a percentage.
  Least sure first puts first what was reviewed once and has changed since, then what nothing suggests, then the lowest scores, then the bank's category, then the ledger's and a member's own decisions.
- **Filtered** by account, suggested category or group, and **searched** by merchant or description, in any case, to find one particular row; or **scoped** to one row's merchant, as `hearth.merchants` names it.
- **One queue** for the Mac app, asked with `elsewhere`: the rows "Where did it go?" asks are in it, each group of them answered as one, ordered with the rest and counted in what is left, so its progress ("499 of 508") is the whole of what waits.
- **A merchant's history**: how the books hold every row of a row's merchant on the accounts its suggestions learn from, those with exactly its owners (`access.may_learn`), read through the member's own journal, so it holds nothing their Transactions do not: the newest five, each with who decided it ("you", a joint owner by name, "your ledger"), how the decided ones were booked, counted over all of them and saying it counts only those ("Decided once, as Groceries", "Decided as Household 3 times, Gifts twice", nothing while none is decided), the categories they were booked to most that the desk would book the row to, and the journal ask that lists every one of them (`native.review.merchant_history`).
- **The entry as the books hold it**, as a person reads it in a ledger, each line exactly as the books file writes it, with only its note and its reason of the metadata, for reading only, and only where every account it touches is the member's own (`ReviewDesk.booked_text`, `TOLD_META`).
- **Honest progress**: how many rows remain and how much money they move, how many are reviewed of the total, and what the current filter leaves, all of it only what the member can act on.

The keyboard drives all of it (`static/review.js`), pressing the page's own controls so nothing depends on the script:
`j`/`k` move between items, `a` accepts, `s` skips, `c` changes the category, `x` excludes, `u` undoes, `]`/`[` jump between groups or pages.
On a group that is not one decision, `a` moves into its first row instead.
After each decision the page returns to the next row, focused and marked, clear of the sticky top bar; what the decision did, and its Undo, stay pinned in view at the foot of the window, since the next row can be a long way below the top of the page.

A row offers only what the desk would do.
A row with nothing proposed has nothing to accept, so its button saves the category typed.
A row its bank counts in the balance it reports offers no Exclude, which the desk would refuse; on a household whose every account is anchored to its bank, that is every row.
A row whose other side hearth does not see is not in the queue at all: it is counted apart, "N more need to know where the money went", whatever the filter, and answered on its own page (below).

### What the queue's sums count

Every sum of a member's rows, what the queue and each of its groups move, a group's total and what "Where did it go?" moves, is in the books' currency (`desk.summed`).
A row in another currency is in it at that currency's rate on the row's day, the one rate the journal and every statement convert by (`reports.statements.converted`), exactly, as a sum of rows the member sees listed is (`docs/amounts.md`).
A row nothing ever priced is in no sum, never added in as if it were the books' money: it is counted apart by its currency (`left_out`), and the sum says so beside it, "not counting 2 in EUR".
What a sum leaves out is counted only of rows on the member's own desk, so it tells nobody of a row they are not told.
"Largest first" orders by the same figures: a row by what it is worth in the books' currency, a group by what its rows move, so the order never contradicts the sums beside it.
A row nothing converts comes after every row something does in its group, and a group none of whose rows anything converts after every other group, each newest first among themselves.

## Where did it go?

Money moves between accounts, and hearth often sees one side only: a transfer to savings at a bank nobody connected, a car loan's payment, a card paid from a checking account hearth has never been shown, money from a person.
No category is right for such a row, so it is not asked "is this suggestion right?" but "where did it go?".
That is not a gap waiting to close: the other side may be a bank the member will connect next week, one they never will, one Plaid cannot reach, or a person.

A row is one-sided (`ItemView.one_sided`) when it is one side of a card payment hearth could not match (`docs/pairing.md`), or a row Plaid calls a transfer or a loan payment (`booking.moved`) with nothing proposed.
`review.where` groups a member's one-sided rows so that one answer settles each group: the account they are on, which way the money moved, and where the bank's own words say it went, which for a transfer is often the last digits of the account it went to ("Online transfer to SAV ...0417"); a bank's running number for each transfer is not part of the key.
The card payments hearth could not match on one account are one group a direction, as most come from one account; two cards are two questions, as they may have been paid from two different places.

Each group is answered once:

- **an account of mine that hearth does not see**, one the member names on the spot (`docs/books.md`, "Accounts hearth does not see") or named before: the rows are moves between their own accounts, neither spending nor income;
- **someone else**, a category: it was spending, or income;
- for a loan payment, **a loan of mine** or **a bill**.

The answer is a group ruling (`ReviewDesk.move_group`) bound row by row to what the page showed, as a group accept is: each row with what it said then (`ids.says`), so a row that changed between the page and the click is left waiting and the member is told.
A group whose rows are not all one answer is answered **one by one** (`/review/where/one`): each row with its own answer, one of the member's own accounts hearth does not see, a new one named for that row alone, or a category, saved as a row ruling (`ReviewDesk.set_account`) only while the row still says what the page showed; the rest of the group waits as it was.
Undo takes back exactly that answer: the whole group, or the one row answered alone.
Naming a new account and moving the group into it are one step: the account is open on every row's day from the moment it is named, before the books are next recomputed.

The next row like a group already answered onto a named account is proposed onto it (`ReviewDesk.learned`), "Like 22 past decisions", and waits for the member's yes: a proposal is never a decision, so the row stays `!` until it is accepted.
A proposal names only an account the member may move rows to, so a joint account's rows never propose one owner's private account to the other.

Not done here: pairing transfers between two connected accounts (shape 2 of `design/money-between-accounts.md`), choosing between two equally close sides of a card payment, money between members, and checking earlier answers against an account's own rows once it is connected.
Until a transfer between two connected accounts is paired, it waits here too, and its other account, which its bank reports, cannot be named as where it went.

Group names keep Plaid's abbreviations in capitals ("Bank fees: ATM fees"), and a category is named by its most specific part, so wages and interest read apart.

`hearth demo --first-review` serves an invented household with two years of history, none of it reviewed: one member has about 1,150 rows in 34 groups, the size of a real first import.
Exercising the queue at that size is what found that a one-key accept could settle an "Unsure" group of 212 guesses.

## In the Mac app

The Mac app is a second way in to the same desk (`docs/native.md`, "Reviewing"): its Review screen and its Transactions decide through `hearth.native.review`, which makes the calls these pages make, as the member signed in to the app, and nothing else.
Everything above holds there as it does here: binding, one decision per group, Undo of exactly the last decision, and nobody's queue but the member's own.

- Booking a row against another account and excluding one are bound to what the row said when the app showed it (`ReviewDesk.book_shown`, `reject_shown`), as answering a row alone under "Where did it go?" is here, so a row its bank changed in between is left waiting there too.
- The queue's keys are menu commands: the arrows move between items, Return settles the row as chosen or accepts a group that is one decision, C changes the category, X excludes where offered, S skips, and Command-Z is Edit > Undo.
- A difference between an imported ledger and a bank is its own kind of row there too, with its own words and one action, Confirm, which accepts what it proposes: the app offers it no other category, no Exclude and no accept with its group, and C does nothing on it.
- Each row says why it is suggested as it is in the very words the page gives it beside the row (`queue.explain`), and a group the same of its least sure row; the journal says the same of a row waiting on the member, and nothing of anyone else's.
- A category the books hold that is not open on a row's day, or not in its currency, is refused there too (`desk.NotOpen`), for booking a row, answering one alone and answering a group of "Where did it go?", in the page's words.
- The Overview's review banner says what the member's own page says of this month's totals: what rests on unreviewed rows, what nobody has placed yet, and what was booked as not spending.
- Naming an account hearth does not see stays on these pages; the app answers "Where did it go?" with an account already named, or a category.
- A group "Where did it go?" asks is answered all at once only with an answer given once: A on its row asks where all of it went, offering what rows like it went to first, then the member's other accounts hearth does not see, then the categories; the answer chosen opens the sheet of the rows it will answer, which says what each becomes ("Each becomes a transfer from Savings", "Each goes to Wages"), and only its confirm decides, as one ruling one Undo takes back.
  A group's accept asked of rows nothing suggests is refused as unanswered (`desk.Unanswered`), never recorded as an accept of nothing, and the app never asks one; what a group's answer could not stand for is counted and said, changed since it was shown or held back by a balance check, never silently.
- `hearth demo --first-review` is the app's sample too, with `-firstReview YES` in a debug build (`apple/README.md`).

## Totals that lean on unreviewed rows

Every spending and income total on the dashboards says how much of it rests on unreviewed rows, at their suggested category.
A row nothing is suggested for, such as a new merchant's, waits against `Equity:Review:Unresolved` and is in no total at all until a member places it, so every total also says how many such rows it leaves out and how much money they moved its way ("Leaves out 3 transactions of $41 nobody has said what they were yet").
A transfer or a loan payment waiting to be told where it went is not counted so: it is a move, not spending or income.
Both amounts are computed only over parts whose review state the viewer may know (`access.may_see_review_state`): their own, or a part whose transactions are shared with them, where every line already shows its flag.
For any other part in a total, the page says that member's share may include rows they have not checked, the same way whether it does or not.
So no member's pile can be counted by subtracting from a household figure: `tests/test_review_web.py` checks that another member's ruling changes not a byte of anyone else's pages.

Net worth does not lean on review: the bank's side of every row is the bank's own record, and only that side touches a balance.
The one exception is a row whose suggestion is itself a balance-sheet account, such as a transfer guessed to the wrong account, which moves value between parts until it is reviewed.

## Reminders

Hearth runs on the household's machine and sends no email, so a reminder is something a page shows.
Each member chooses how often to be reminded (never, daily, weekly or monthly, weekly by default) on the review page (`review.cadence`).
A review is due once that interval has passed since the member last reviewed (an undo does not count), and only if something is waiting; a member who has never reviewed is due as soon as something waits.
The household page says when it is due, and the You page says when the member last reviewed.

## Who reviews what

A member reviews only rows on accounts they own, and never sees anyone else's queue, not even a count.
A row or group on another member's account behaves exactly like one that does not exist: both raise `hearth.disclosure.Concealed`, and an account filter naming someone else's account matches nothing, as a missing one does.
On a joint account either owner may rule, and the later ruling holds for both.
A row on an account nobody owns is reviewed by nobody.

The desk does not decide any of this itself.
It is handed `hearth.access.may_review(member, owners)` and asks it about every row, for the member at the desk and for the author of each ruling, so a ruling stops counting once its author no longer owns the account.
Sharing grants nothing here, and neither does being an admin.

Pages reach the desk only through `hearth.disclosure`: `Disclosure.review_desk` builds the viewer's desk, and `disclosure.rulings_in` gives a recompute every row's decision.
`tests/review/test_policy.py` checks that sharing everything opens nobody else's queue and that being an admin opens none.
