# The experience: better than Fava

Status: approved on 2026-11-28.
The seven technical decisions and product decisions 5 to 10 are decided as recommended; product questions 1 to 4 are with the owner, and are built as recommended until answered, each behind one decision point that names itself (see "Decisions").
Plan items 1 (the audit's flaws, and the snapshot tooling it was found with) and 2 (the Go menu, its keys, and Back and Forward) are built; the rest is not.

The owner has used Fava, beancount's web pages, for years.
His verdict on the Mac app's demo is that it must be a better experience than Fava for him, not merely enough.
This document is the design that gets it there: an honest audit of every screen as it stands, two rules that make the app feel like Fava where Fava is good (every figure leads to its entries, and one filter works everywhere), the power-user depth worth having, and a plan of pull requests.

Everything below holds to `AGENTS.md`.
The app computes nothing: every figure and every list of entries is the engine's, asked through the doorway (`docs/native.md`), and every new ask is crawled for leaks as the existing ones are.
Editing is designed in `docs/editing.md` and is being built now; this document does not design it, and says only where the two meet.
Brokerage trades and dividends are a later milestone, and are left out here for the same reason.

## How the app was looked at

The Debug app was built from `cfc7ce1` and run on the invented sample household, signed in as Avery, pinned to one day with `-sampleAsOf 2026-11-20` so every state below can be reproduced.
Another copy of the app was open showing the owner a demo, so this copy was never driven by clicks.
Each state was reached with the debug launch arguments (`apple/README.md`), at 1200 by 760 and 1000 by 640, light and dark, and drawn to an image from inside a throwaway copy of the app (`NSView.cacheDisplay`), never committed.
The few states no launch argument reaches (Review one by one, a statement for 2025, at cost or by quarter) were set by the same throwaway copy; each says "then" and the click a person makes.
That way of drawing has two blind spots: it draws the window as inactive, so a selected row is grey rather than the accent blue, and it leaves the sidebar's glass empty.
Both were judged from the code and from one screenshot of the live demo window instead.

Every reproduction below starts from:

```sh
APP=~/Library/Developer/Xcode/DerivedData/<yours>/Build/Products/Debug/Hearth.app/Contents/MacOS/Hearth
"$APP" -openBooks sample -askAboutLedger NO -sampleAsOf 2026-11-20 -windowSize 1200x760 -appearance light ...
```

and names only the arguments it adds, such as `-startScreen transactions`.

## The audit

Each screen below says what a Fava user can do in Fava's nearest view that they cannot do here, what is better here, and every flaw seen, each with the state it shows in and the launch arguments that reach it.
The flaws are then ranked across every screen in "Every flaw, ranked".

### Across every screen

What Fava does that the app does not, anywhere:

- One filter bar (time, account, tag, payee, free text) that every page obeys, kept in the address as the person moves; here, Transactions has its own period, account and words, Statements its own period, Review its own account, category and words, and the rest none.
- Back and forward through everything clicked, and an address to come back to; here, nothing goes back, and a click from Statements into Transactions leaves the statement behind for good.
- Keyboard: `g` and a letter to every page, `f` and a letter to each filter, `?` for the list of keys; here, only Review's keys, Command-Z and the search field.
- Every number a link; here, many figures are plain text (each screen below).
- A total under every filtered journal; here, the journal says how many entries a filter leaves and never what they add up to.

What is better here, everywhere: every absence is said in words, never as a zero; whom each figure is without is said by name; review is part of the books rather than an import step; and nothing has to be read in beancount to be seen.

Flaws on every screen:

- A selected row's secondary text is unreadable on the accent blue when the window is active.
  Every text in a row sets its own colour (`Palette.ink2`, `ink3`, `warning`, `favourable`) rather than a hierarchical style, so none of it turns white on selection as the payee does.
  It is on Transactions (the account, "suggested", the category link, the sides when opened, a green amount), on an account's page and in Review's lists.
  Reproduce: `-startScreen "transaction:Greenleaf Market"`, then click the window to make it key.
- The sync control moves from screen to screen: at the right edge on Overview, Holdings, Statements and Accounts, pushed left by the period and account menus and the search field on Transactions, and by the search field on Review and an account's page.
  Reproduce: `-startScreen overview`, then `-startScreen transactions`.
- The toolbar is a different set of controls on each screen (none, a search field, a period menu, a period and an account menu), so nothing lives in one place.
- The window's title says "Hearth" on every screen, never where the person is.
- Charts whose span crosses a year label no year: Overview's starts in November 2025 and labels Feb, May, Aug, Nov; the price chart beside a holding labels Dec 1 to Sep 1 over fourteen months.
- The app's accent (`#2851C4`) and the system's selection blue differ, so a selected sidebar item, a selected row and a primary button are three blues.
- Dark: panels filled with `Palette.background` (`#121211`) sit darker than the surface (`#1C1C1A`) they are on, so Overview's review banner and Review's category panel read as holes rather than raised.
  Reproduce: `-startScreen overview -appearance dark`.

### Overview

Fava has no overview, so the comparison is with its income statement and balance sheet charts: there, every bar and point is a link that narrows the period, and hovering one says its value.

Cannot do here:

- Click the hero, either change, the chart or any line of the review banner: only the Review button goes anywhere.
- Hover a point of the chart to read its month and value.
- See where this month's money went: the approved mock's "Where November went", with its categories against typical, is not built, so Overview holds one figure and a line.

Better here: one hero, the review banner's honest account of what rests on unreviewed rows, and the freshness line.

Flaws:

- Overview's net worth, $594,645, and Statements' on the same day, $336,555, are both called "Net worth"; Statements says whom it is without, but Overview does not say that it holds Blake's and Casey's shared totals, so side by side they look like a bug.
  Reproduce: `-startScreen overview`, then `-startScreen statements:summary`.
- The review banner also says "$1,700 of tax is not counted as spending.", which has nothing to do with reviewing and reads as if tax waited for review.
  Reproduce: `-startScreen overview`.
- The banner's "$20 of November's spending is not reviewed yet" and the income statement's "2 transactions not reviewed yet, $78 of spending" disagree to the eye; one is the viewer's own month, the other the statement's year with the joint accounts, and neither said which; each now says its scope ("in the accounts you alone own", "in these accounts").
- The chart's first point is not labelled and its last reads "Nov" with no year, so it is not plain that the line covers twelve months.

### Review

Fava has no review; the nearest is editing the ledger by hand after an import.
This screen is the app's strongest, and beats anything Fava offers.

Cannot do here, against what a ledger person expects:

- See a merchant's earlier rows: "Earlier from" lists only rows still on the review desk (`native.review.row_screen` reads `desk.items()`), so a merchant booked many times before shows nothing.
  Reproduce: `-startScreen "review:row:Greenleaf Market"`; three earlier Greenleaf Market rows are in the journal and none is shown.
- Narrow the queue by period.

Flaws:

- The group "Unsure · 1" holds Greenleaf Market, whose row then says "Confident"; one by one, the row says "Confident · Unsure", two contradictory words side by side.
  Reproduce: `-startScreen review`, then One by one.
- A row with nothing suggested shows "None" in the category column, which reads as a category called None.
  Reproduce: `-firstReview YES -startScreen review`.
- One by one, a row repeats its payee in its second line ("Nov 19 · Fairly confident · Kibble Co").
- "Least sure: Fairly confident." for a group of one row reads as a riddle.
- "Put first: Group size" is offered one by one, where it changes nothing visible, and the heading "One by one, group size first" repeats the picker above it.
- The group row's "Accept 1" and the detail's "Accept 1 as Pets" are the same act twice on one screen.
- "Where did it go?" cannot be reached on the sample of an ordinary day: `-startScreen review:where` opens the queue, as nothing waits there; it needs `-firstReview YES`.
- Dark: the progress bar's empty track (`#33332F` on `#1C1C1A`) is all but invisible.
  Reproduce: `-startScreen review -appearance dark`.
- The selected chip's outline in the category chooser is cut at its left and right edges, as on Transactions' chips; worth checking in the live window, as the snapshot may draw it so.
  Reproduce: `-startScreen "review:row:Kibble Co"`.

### Transactions

Fava's journal shows one entry a line with its date, flag, payee and narration, its postings when opened, and a link to each entry's context; its filters narrow it, entry types toggle, and a filtered total is one query away.

Cannot do here:

- See what the shown entries add up to: "66 entries" and never the sum.
  Reproduce: `-startScreen transactions:find:market`.
- Narrow to a payee exactly, to several accounts, or to a category from the toolbar (only by clicking a category in a row).
- Click a payee to see everything from it.
- Open a reviewed entry's detail: only an unreviewed row of the viewer's own opens anything beside the list.
- See an entry's source in the books, its metadata, or when and by whom it was decided.
- Read many entries at once: every day is a header and every entry a tall block, so a 760-point window shows six or seven entries where Fava shows twenty-five.

Better here: a card payment is one transfer, never spending and income; unreviewed rows are marked and say why they are suggested; balance checks sit in line, in words.

Flaws:

- Each day is a section with its own header, so a day with one entry costs three rows of height; the date belongs in a column.
  Reproduce: `-startScreen transactions`.
- Opened, a split payroll reads "Taxes +1,700.00" and "Salary: Avery -7,200.00": beancount's signs, which say tax paid was money in and pay was money out.
  Reproduce: `-startScreen "transaction:Example Employer"`.
- "Split, 2" on a row of three sides counts categories, not parts, and is the one category cell that cannot be clicked.
- With the inspector open, the account goes under the payee and is said again as the first side ("Joint checking" twice).
  Reproduce: `-startScreen "transaction:Greenleaf Market"`.
- Searched words appear twice, in the search field and as a token, each with its own clear button.
- "Balance checks 0" is offered as a chip that leaves nothing.

### Holdings

Fava's holdings list each position with units, cost, price, market value and gain, grouped by account or by commodity, and its commodities page charts and tables every price.

Cannot do here:

- See cost and value side by side: at market value the Cost column is gone, and at cost the Value column is.
  Reproduce: `-startScreen holdings`, then add `-holdings.atCost YES`.
- See one security across accounts: Total Market Index is two rows in two accounts, never one.
- See what bought a position: no lot, no entry, no realised gain.
- Read a close off the price chart by hovering it.

Better here: every price says its source and day, and a stale one says so in its row and in every total it is in.

Flaws:

- "Nov 13 close, 7 days old" wraps to an orphaned "days old" at 1200 points wide.
  Reproduce: `-startScreen holdings`.
- The stale-price notice wraps to an orphaned "as current." on its own line.
- At cost, the hero still says "Prices as of Thu, Nov 19 close, except where marked.", which nothing at cost uses.
- Beside a holding, "Price of INTX, each close Hearth holds" wraps to an orphaned "Hearth holds", and "Invented for the sample" breaks after "for".
  Reproduce: `-startScreen holding:INTX`.
- The Units column folds under the name as soon as the price panel opens, even at 1200 points.

### Statements

Fava's income statement and balance sheet are account trees with an interval selector, a chart above each, every cell a link, and a conversion choice (at cost, at market value, units) in the filter bar.

Cannot do here:

- Click the balance sheet's figures, Year by year's cells, the Summary's net worth, savings rate and market tiles, or any line of "Why net worth changed": only income lines and account names lead anywhere.
- See the income statement's later months and its total at 1200 points: the columns run off the right edge (January to September showing), with no frozen account column.
  Reproduce: `-startScreen statements:income`.
- Choose a quarter or a custom range as the period: the picker offers this year so far and whole years, while Transactions offers any range.
- Chart anything.

Better here: the Summary; why net worth changed, adding up to the balance sheet with any difference shown; tax apart from spending; and "without Blake and Casey" on every tab.

Flaws:

- The header's controls move between tabs: the period picker sits in a different place on each, and Year by year has none.
  Reproduce: `-startScreen statements:summary`, then `statements:balance`, then `statements:years`.
- While a tab is being worked out, its period picker and tax switch are not drawn, so the header jumps when the figures arrive.
  Reproduce: `-startScreen statements:income`, then choose Quarter, and watch the header.
- The Summary's net worth tile is taller than the other three when it has a change, so the row of tiles is ragged.
  Reproduce: `-startScreen statements:summary`.
- Turning "Include tax in spending" on moves the compact income statement's columns and "Why net worth changed" six points left.
  Reproduce: add `-spending.includesTax YES` and compare.
- With no year before to compare, the prior-year and Change columns are a column of dashes under a sentence that already says so.
- In a year that lost money, the tile reads "Market took away $5,844" over "Gain not yet realised".
  Reproduce: the Summary, with 2025 chosen.
- The income statement writes empty cells as "0.00" where Fava leaves them blank, which hides the table's shape.
- The income statement's and balance sheet's "Account" heading sits 17 points left of the page's own margin.
- The balance sheet's alternating stripes carry on below its last row as empty rows to the bottom of the window.
  Reproduce: `-startScreen statements:balance`.
- "As of Nov 20, against the start of Jan 1" has no year and an odd "the start of".
- At cost, the balance sheet still shows "Gain not yet realised", a market figure, beside cost figures.
- Year by year gives its Year column half the table.
  Reproduce: `-startScreen statements:years`.
- The balance sheet's footer "Prices from Thu, Nov 19. One price is older." breaks after its first sentence.

### Accounts and an account's page

Fava's account page is its most used view after the journal: the account's journal with a running balance, a balance chart over time, and tables of changes and balances by month, every cell a link.

Cannot do here:

- See a running balance, or how a balance came to be.
- See a balance over time: the page has no chart and no table by month.
- See a brokerage's holdings on its own page: it shows "0 entries" and nothing else.
- See a total for each group on Accounts (Cash, Credit, Investments).
  Done: each group, and each parent of the tree, says what everything beneath it holds where the viewer is told every balance beneath it (below).

The sidebar lists the six places and nothing else.
With a hundred accounts and more, a list of them in the sidebar was a wall that said again what Accounts says, so every account is on Accounts alone, and the sidebar's Accounts shows a mark when one of them needs its owner; the account's row says which, and what to do.
The sidebar opens 200 points wide and may be dragged from 180 to 240, the width every screen's narrowest fit at the smallest window was measured against.

Accounts is the one full list, judged against Fava's account tree:

- It is an outline, the Mac's own (a table of disclosure rows, NSOutlineView beneath), so its selection, its keys, its colours active and inactive, and what VoiceOver and the UI tests read of it are the system's, never drawn by hand.
- Its accounts are grouped by the app's kinds (Cash, Credit, Investments, those Hearth does not see, then others' by whose), and within each kind nested as the ledger nests them, the kind's own part of a path (`Assets`, `Liabilities`) being no level of its own.
- Each kind is a row at the top that opens and closes like any parent, with what its accounts add up to; a parent opens and closes, and says what everything beneath it adds up to, its own account's balance included; the engine sums it (`disclosure.balances.tree`), and gives none where any balance beneath it is not the viewer's to be told, or not known, rather than a sum of less than all of it.
- An account goes by the household's own name for it where it has one, else by the last part of where the ledger keeps it; its full ledger path is its line's help, and is under its name on its own page, selectable, to its owners alone.
- A chain of places each holding one place, none of them an account, is one row ("Avery : Banks : Alder"), as a file tree folds a chain of folders; an account at the end of such a chain stands at the chain's top by its own name.
- Colour and words are for exceptions: an account no bank reports, kept in a ledger or by hand, says the day of its last entry in the plain secondary colour and nothing in the Check column; "Data ends" in amber is only for an account a bank reports that has stopped arriving (`behind`, which the engine now says only of such an account), and the Check column speaks only of a balance a bank, a brokerage or a count checks, one that differs, or one that waits to be confirmed.
- The Check column, headed so because it holds words, never a figure ("Matches bank", "Does not match", "To confirm", "As reported", "Checked", "Not known yet"), is drawn only when some account has something to say in it, and the line under the title promises only what is drawn: with none, as in the sample, whose accounts no bank checks, Balance is the last column, on the right edge.
- While the filter is on, parents' totals, which are of everything beneath them, are drawn in the secondary colour, and the page says once that they are.
- Closed accounts and accounts holding exactly nothing are left out until "Show N closed and empty" is ticked; one whose balance is not told, or not known, is never left out, as nothing says it holds nothing.
- The filter narrows the tree as it is typed, by name or ledger path, with every place on the way to what matches open; a parent that matches shows everything beneath it.
- Which kinds and places are closed is remembered for each data directory, the sample's apart.
- The page's head and filter stay above the outline, and its column heads are the table's own; each line is one line high, whatever it holds, and what does not fit beside the name, or a balance's full standing, is in the line's help.
- Back to Accounts, the row it was left on is chosen again and brought into view.
- Reproduce: `-startScreen accounts -sampleMany YES` (`hearth demo --many-accounts`: 112 accounts more, five levels deep, 8 closed, 30 empty), with `-accountsCollapsed YES`, `-accountsFilter Birch` or `-accountsShowQuiet YES`.

Flaws:

- A brokerage's page is a dead end that says "Nothing matches. Remove a filter to see more." when no filter is set: the empty state assumes a filter.
  Reproduce: `-startScreen "account:Individual brokerage"`.
- Every account in the sample reads "Not checked against a bank", so the sample never shows the tick the mock promises.
  Reproduce: `-startScreen accounts`.
- The "Last updated" column holds "Updated Nov 20", its own word again, beside "Data ends Nov 8" in amber.
- "Sign in to its bank again in Hearth in the browser" wraps over two lines as one run-on phrase.
- Rows differ in height: Everyday checking and Individual brokerage have no second line where the others say whose they are.
- Rows open an account on click, but nothing says so: no chevron, no hover.
- On an account's page the payee and the category sit 800 points apart, as the hidden accounts column's width is not given back.
  Reproduce: `-startScreen "account:Everyday checking"`.
- The page's period menu sits in the toolbar while its chips sit under the balance, so one list's filters live in two places.

Known gap, after the trial:

- An account that held a security tells no running balance, as a running balance of its money alone would be false on the days it held one; the fuller answer is a running balance per commodity, as Fava shows, and it is not built yet.
- An account kept in another currency reads in that currency on its own page and in its own journal, but its row in Accounts' tree is still converted into the books' currency, or "unpriced" where nothing prices it, as the list carries one `currency` for every row.
  An account's row is its own figure, so it should read in its own currency, with only the tree's totals over it converted and saying what they leave out: that needs a `currency` on each account row of `accounts` (`disclosure.balances.tree`) and the Swift change to format each row by it (`AccountWords`, `AccountsView`).
- An account named by hand is moves-only, so even its owners read each of its rows in the journal as "Transfer to another account" rather than its payee and category, though the row opens, with its history, in the editor.

### Settings

Fava has no settings page; its options live in the ledger.
Settings holds what may be asked of the banks and the household's ledger, and does both well.
Its one flaw is what it lacks: the valuation (chosen apart on Holdings and on Statements) and "Include tax in spending" (on Statements, and applying to Overview too) are display preferences scattered over screens rather than in one place.
The Settings window was not drawn by the snapshot method, so it is judged from the code.

### At 1000 by 640

Every state above was drawn again at 1000 by 640 (`-windowSize 1000x640`), light.
Nothing is cut off where the README promises it fits, and each list folds its columns under its names as designed; what gets worse is how little fits.

- Transactions shows three entries with an inspector open and four without; "Balance checks 0" wraps onto a line of its own.
  Reproduce: `-windowSize 1000x640 -startScreen "transaction:Greenleaf Market"`.
- The income statement shows January to June, and July's figures are cut through the middle at the right edge rather than scrolled to.
  Reproduce: `-windowSize 1000x640 -startScreen statements:income`.
- Beside a holding, the price chart's four month labels touch, and its caption runs below the window.
  Reproduce: `-windowSize 1000x640 -startScreen holding:INTX`.
- Holdings' one-line description wraps to an orphaned "comes from.".
- The search field folds to a magnifier on Transactions, which hides the words the journal is narrowed to (the token below still says them).

### Every flaw, ranked

Ranked by what each costs the owner in a day of use, worst first.
Plan item 1 fixes every one of them but three, each said where it stands: 25, the sample's accounts not checked against a bank, is the invented household's books, which inherit a ledger whose accounts no bank anchors (`docs/books.md`), and is left to a change of the sample of its own, as the suite pins its figures; 32 was not a flaw, as the snapshots magnified a continuous capsule's ends; and 35's units, which fold under a holding's name while its price is open beside the list, fold as the design has a narrow list do.
36 is the sample's day, not the app: on an ordinary day nothing waits to be told where it went, a debug build says so when asked for it, and the snapshots draw it on the first import.

1. Transactions, an account's page and Review's lists: a selected row's secondary text (account, "suggested", category, sides, green amounts) is unreadable on the active accent blue.
2. An account's page for a brokerage: a dead end, "0 entries" and "Nothing matches. Remove a filter to see more." with no filter set, and none of its holdings.
3. Statements, Income statement: at 1200 points the latest months and the total run off the right edge, with no frozen account column.
4. Transactions: a header for every day and a tall block for every entry, so a window holds six or seven entries.
5. Transactions: a filtered journal says how many entries and never their sum.
6. Every screen: the sync control and the toolbar's controls move from screen to screen.
7. Overview and Statements: two different figures both called "Net worth", with nothing on Overview saying what it holds that Statements does not.
8. Transactions: an opened split shows beancount's signs, so tax withheld reads as money in.
9. Review: the "Unsure" group holds a row that says "Confident", and one by one the row says "Confident · Unsure".
10. Review: "Earlier from" ignores everything already booked, so a merchant seen many times shows nothing.
11. Holdings: cost and value are never side by side; each valuation hides the other's column.
12. Statements: the header's controls move between tabs, vanish while a tab is worked out, and Year by year has no period.
13. Statements, Summary: the tiles are ragged in height, and the tax switch shifts two tables six points.
14. Holdings: orphaned words, "days old", "as current.", "Hearth holds", "the sample".
15. Overview and a holding's price chart: no year on axes that cross a year.
16. Statements, Summary: "Market took away" over "Gain not yet realised".
17. Statements, Balance sheet at cost: a market gain column beside cost figures.
18. Statements, Income statement: empty cells written "0.00".
19. Statements, Summary: a whole prior-year column of dashes when there is no year before.
20. Statements, Balance sheet: stripes carry on below the last row.
21. Statements tables: the "Account" heading 17 points off the page's margin.
22. An account's page: payee and category 800 points apart.
23. Overview: the review banner's tax line, which has nothing to do with review.
24. Accounts: "Updated" repeated in its own column, a run-on sign-in line, rows of uneven height, no sign that a row opens.
25. The sample: every account "Not checked against a bank", so the app's best proof never shows in a demo.
26. Review: "None" as a category, the payee repeated, "Least sure: Fairly confident.", "Put first" one by one, and Accept offered twice for one group.
27. Transactions: searched words shown twice with two clear buttons; a "Balance checks 0" chip.
28. Statements, Balance sheet: "As of Nov 20, against the start of Jan 1".
29. Dark: inset panels read as holes, and Review's progress track is invisible.
30. Every screen: three different blues for selection, the sidebar and buttons.
31. Every screen: the window's title is always "Hearth".
32. Transactions and Review: chip outlines look cut at their sides (to confirm in the live window).
33. Transactions: "Split, 2" counts categories and is not a link; with the inspector open the account is said twice.
34. Statements: the balance sheet's footer breaks after its first sentence; Year by year's Year column takes half the table.
35. Holdings: at cost, a sentence about prices nothing uses; Units folds under the name whenever the price panel opens.
36. Review: "Where did it go?" unreachable on the sample of an ordinary day.
37. Overview: the chart's first point unlabelled.

At 1000 by 640, the three that matter most move up: Transactions' density (4) becomes the worst after selection (1), as three entries fit; the income statement cut through a column (3) is worse than cut at one; and Holdings gains an orphaned "comes from." (14).

## Click-through, as a rule

### The rule

Every figure the app shows leads somewhere, in one click, and where it leads is exactly what makes it up.
For a figure that adds up entries, it leads to those entries and no others, and the count and sum the destination states equal the figure, to the cent.
For a figure that is a balance, it leads to the parts it adds up, each of which is a balance that leads to its own entries in turn, from the first day the books hold to the figure's day.
For a figure that is neither, such as a rate or what the market did, it leads to the figures it is made of, never to a list that only looks related.

A figure that cannot lead anywhere honest is not drawn as a link, and says why in its help text, in words: "Prices, not transactions, make this up."
There is no figure that is a link on one screen and plain on another.

### What each kind of figure leads to

| Figure | Leads to | The destination says |
|---|---|---|
| A category total, on Overview, Summary or a statement line | The journal, narrowed to exactly the categories the figure adds up, over its days, within the accounts it reads | "Dining, Nov 1 to Nov 20, 2026: 9 transactions, -$590.00" |
| An income statement cell | The same, for that row's categories and that column's days | "Groceries, March 2026: 14 transactions, -$557.57" |
| An income statement row's total, or Net income | The same, over the whole period; Net income opens every income and expense row the statement read | "Net income, 2026 so far: 312 transactions, +$15,474.79" |
| A balance sheet line, start or end | The account's page, its journal ending on that day, with its running balance | "Everyday checking on Nov 20, 2026: $37,005.12, from 214 transactions since its money stood at $1,200.00 on Mar 3, 2025" |
| A balance sheet change | The account's journal over the period | "Everyday checking, Jan 1 to Nov 20, 2026: 180 transactions, +$9,412.30" |
| A net worth, anywhere | The balance sheet on that day, whose lines lead on as above | "Net worth on Nov 20, 2026, at market value: the accounts below" |
| A net worth point or a month on a chart | The Summary of that month, whose figures lead on | "November 2026" as the period, with "Why net worth changed" first |
| Why net worth changed: saved from work, investment income, opening balances, money not placed, moves across the edge | The journal of exactly the entries in that line, each by the part of it the line counts | "Moved to or from accounts outside the statement, 2026 so far: 6 transactions, +$17,600.00" |
| Why net worth changed: market movement, gains already counted, holdings with no price | Holdings over the same days, at market value, with the change for each holding | "What prices did to what was held, Jan 1 to Nov 20, 2026" |
| A savings rate | The three lines it divides, on the Summary | (no list of entries) |
| A holding's units | The journal of that account, narrowed to entries that moved that security | "INTX in Individual brokerage: 12 entries, 640.000 units" |
| A holding's value | Its price beside the list, as today, with units times price stated in words | "640.000 units at $64.76, the Nov 13 close" |
| A holding's cost and gain | The lots that make up its cost, from the entries that bought them | "Cost from 4 lots, $32,704.00" |
| A position a brokerage reported, with no entries | Its report, said plainly | "As Northwind reported on Nov 19; Hearth holds none of its trades yet" |
| An account's balance, in the sidebar, Accounts or its page | Its page, with its running balance | as for a balance sheet line |
| A review count, anywhere | Review, narrowed as the figure is | "2 waiting, -$78.29" |
| "Not reviewed yet" money, on Overview or a statement | The journal of exactly those rows, `show: unreviewed`, within the figure's categories and days | "Not reviewed yet in November's spending: 1 transaction, -$19.91" |
| A count on a chip | That chip | as today |

The words in the last column are examples, in the sample's shape; the figures in them are invented.

A balance leads to entries only through its account's page because a balance is not a sum of entries alone: a connected account opens at its bank's balance less its rows (`hearth.plaid.opening`), and an opening is never an entry (`docs/native.md`, "The journal").
So the account's page shows that opening as its first line, in words, and the running balance from it, and the equality the page proves is the opening plus its entries.

### Where the viewer may see a total but not its entries

A household figure can hold a part whose total is shared and whose entries are not, such as Blake's share of net worth (`docs/privacy-boundary.md`).
That part's figure is a link to nothing, and the destination never pretends otherwise:

- The destination lists only entries the viewer may see, and its first line says what it is of, in full: "Your 6 transactions and the joint accounts', -$400.00. Blake's part of this figure, -$190.00, is a total Blake shares without its transactions."
- The remainder is named only when that part's own figure is already on screen for the viewer, so naming it discloses nothing new; otherwise it reads "Blake's part is a total Blake shares without its transactions", with no amount.
- A part that is not known, or is withheld, is said the same way it is in the figure itself, "+ Sam, not shared".
- A list is never shown with a count and sum that look like the figure's when they are not: the count and sum on screen are always of what is listed, and the figure beside them is labelled as the figure.

Statements already read only parts the viewer may see in full (`access.may_read_statements`), so every statement figure leads to a complete list; the rule above is for Overview, Accounts and Holdings, which show household figures.

### How the engine proves the equality

The app adds nothing up, so the equality is the engine's to prove, and the place to prove it is the doorway, over every figure on every screen.

1. Every figure the doorway sends that adds up entries carries `rows`: the journal ask that makes it up, a `with` object exactly as `transactions` takes it.
   The app sends it back verbatim, never builds it, so the link and the figure cannot disagree by an app bug.
2. A figure that is a balance carries `parts` (account ids, or a balance sheet day) instead, and one that leads to other figures carries `of` (their keys).
3. A figure with neither carries `leads: null` and `why`, one of `prices`, `ratio`, `shared_total` or `not_known`.
4. `transactions` gains `sum`: the sum of `amount` (or of `part`, when narrowed to categories) over everything the filter leaves, not only the window, and `account` gains `opening` and each journal entry on an account's own page gains `balance`, the running balance after it.

A lead, in plain words, is a note beside a figure saying where its rows are: which journal ask adds up to it, which accounts' balances make it, which balance sheet it is, which other figures on the same screen it is made of, or why it leads nowhere.
The app opens what the note says and adds nothing up itself; the engine writes the note from what the screen already shows, so it never tells the viewer more than the figure did.
The shapes are in `docs/native.md`, "What each figure leads to".
Where a figure holds what openings brought in, which no row is, beside rows (a holding's units and cost, a brokerage's cost on the balance sheet, why net worth changed by its openings and by its moves across the statement's edge), it is told apart into the two, each leading on its own: what was opened with says so, and what the rows moved leads to them.

`tests/native/test_click_through.py` is a new crawl beside `test_doorway.py`, over the same household and sharing scenarios.
For every member, every screen, every narrowing `NARROWED` names and every figure in every answer, found by walking the JSON rather than by a list kept by hand, it:

- asks `transactions` with the figure's `rows`, every window of it, and requires the count of entries and their summed amount or part to equal the figure exactly;
- for `parts`, requires the parts' balances to add up to the figure, and each account's opening plus its entries through the day to equal its balance;
- for `leads: null`, requires a `why`, and for `shared_total` requires that the figure includes a part whose transactions the viewer may not see (`access.may_see`), so no figure goes unlinked by mistake;
- for what why net worth changed says openings brought in (`opened`), which is the rest of its line beside its rows and so adds up whatever the line says, requires it to equal what crossed the statement's edges as no row of its journal, worked out from the books' entries alone (`crossed_unseen`): every opening balance and position dated inside the period, those no account's page tells as its opening included, at cost or at its day's price;
- fails if any figure carries none of the three, so a new figure is covered the moment it is sent.

The crawl also mutates the books under it (a split row, a pending row, a transfer, an opening, an unreviewed row, a row in another currency) because those are where a sum and its rows drift apart.

## One filter, everywhere

### What it narrows by

- **Period**: this year so far (the default), a year, a quarter, a month, or any range.
- **Accounts**: one or more of the viewer's accounts, or a whole group of them (Cash, Credit, Investments).
- **Categories**: one or more, each with everything beneath it, as `Expenses:Food` holds `Expenses:Food:Dining`.
- **Payee**: one merchant, exactly as the journal names it.
- **Words**: free text over payee, description and note, as the search field has it today.
- **Review state**: everything, unreviewed, or reviewed.

They combine, each kind with its values or-ed together and the kinds and-ed, as Fava's do.
Tags and links wait for `docs/editing.md`'s open question 5, and join here if it says yes.

### Where it lives

The filter is a bar directly under the toolbar, spanning the detail column, on every screen of the books but Settings.
It holds one token for each kind in use, in the order above, each with its own remove button, and "Add Filter" at its end, a menu of the kinds not yet used.
The period token is always there, as Fava's time filter always is, and reads "2026 so far" until changed.
With nothing but the default period, the bar is one quiet line, so it costs one row of height and nothing else.

The toolbar keeps the sync control, and gains back and forward at its leading edge.
The toolbar's period and account menus on Transactions, Statements' period picker and Review's account and category menus all go: each was a second filter that only one screen knew, and every one of them is now a token.
The search field stays in the toolbar, where a Mac person looks for it, and is the words token: typing in it sets the token, and removing the token clears it.
Holdings' and Statements' valuation (at market value, at cost) is not a filter but how figures are drawn, and becomes one choice in View, shared by both, as the tax switch already is.

### How it persists, and how a screen says what it shows

The filter belongs to the window, not to a screen: it stays as the person moves between screens, and every screen shows its figures under it.
It is not kept across launches; a filter that is wanted again is a saved view (below).
Clicking a figure does not replace the filter but adds to it, as Fava's click-through does: a category cell sets the categories and the period, keeping the accounts already chosen, and Back takes it off again.

Every screen says, in its first line under its title, what it is showing, in the words the tokens use: "Groceries in Joint checking, March 2026: 14 transactions, -$557.57".
Where a kind does not apply, the screen says so rather than ignore it in silence:

| Screen | Period | Accounts | Categories | Payee, words | Review state |
|---|---|---|---|---|---|
| Overview | Net worth on its last day; the month and the review banner over it | Net worth of those accounts | "Net worth is a balance, so categories do not narrow it"; the spending under it narrows | Spending narrows; net worth says it does not | The review banner and spending narrow |
| Transactions | yes | yes | yes | yes | yes |
| Review | rows of those days | yes | the suggested category | yes | always unreviewed; the token reads "Review shows what waits" |
| Holdings | holdings on its last day | yes | "Holdings are not of a category" | "Holdings are not of a payee" | not offered |
| Statements | yes | yes, the statement reads those accounts alone | income statement and summary lines narrow; the balance sheet says it does not | the flows narrow; balances say they do not | the flows narrow |
| Accounts, an account | balances on its last day; the journal over it | yes | the journal narrows | the journal narrows | the journal narrows |

### Clearing it

Each token's remove button takes it off; Escape in the bar takes off the last one added; "Clear Filter" in the bar's menu and in View (Command-Option-Delete) takes off everything but the period, which goes back to this year so far.
Back takes off what the last click added.

### Keyboard

- Command-F puts the cursor in the search field, as it does in every Mac app.
- Command-Shift-F opens "Add Filter" with the cursor in it; typing finds any account, category or payee the viewer has, and Return adds it as a token.
- Command-Option-Delete clears the filter.
- Command-Option-Left and Right move the period back and forth by its own length: a month to the month before, a year to the year before.

### What the doorway asks need

The app computes nothing, so every screen of the books is asked with the filter, and the engine applies it.
Kept minimal, the asks need one thing each:

| Ask | Today | Needs |
|---|---|---|
| `transactions` | `from`, `to`, `account`, `category`, `categories`, `text`, `show`, `within` | `accounts` (a list), `payee`, `reviewed`; the answer gains `sum` |
| `overview` | nothing | `filter` |
| `review` | `account`, `category`, `text` | `filter`, replacing the three |
| `holdings` | nothing | `filter` (its `to` and `accounts`) |
| `statement_summary`, `income_statement`, `balance_sheet` | `from`, `to` | `filter`; `from` and `to` move into it |
| `account` | `id` | `filter` for its journal's figures |
| `accounts` | nothing | `filter` (its `to`) |
| `filters` | none | new: the viewer's own accounts, categories and payees, for "Add Filter", from their own journal alone |

`filter` is one object read once, strictly, by one reader in `hearth.native.doorway`, with the same limits every narrowing has today (`docs/native.md`, "The screens"): ids of 1 to 64 characters, at most 500 categories, words of 1 to 200 characters, real days.
Nothing in any answer repeats what the filter said, so an answer never carries what the app sent.
`filters` answers only what the viewer's own journal holds, so "Add Filter" never offers a payee or category of anyone else's.

### Narrowing never lets a member infer what is private

A filter is dangerous only where it narrows a figure that holds a part at a coarser grain than the filter: Blake's shared spending total narrowed to a payee would tell Avery what Blake paid that payee, and narrowed to a day would tell Avery what Blake spent that day.
Differencing two filtered figures, or a filtered figure from an unfiltered one, recovers whatever the filter cut out of such a part.

So the rule is: under any filter other than a whole calendar month or more of time, a figure is computed only over parts whose entries the viewer may see (the transactions facet of every owner, `access.may_see`), and says "without" each other part by name, exactly as statements say whom they are without.
Under a period of whole months alone, a member-level total keeps its shared parts, since a monthly total is what that member chose to share; a range that cuts a month falls under the rule above.
That makes every filtered figure a function of entries the viewer may already list one by one, so no difference of two of them, or of one and an unfiltered figure, says anything a list did not.
The review figures keep their own rule (`access.may_see_review_state`), applied after the filter.

The proof is behavioural, as the boundary's always is:

- `tests/native/test_doorway.py` learns `filter`: every screen in `NARROWED`, asked under every combination of one value of each kind the crawl can name (every account by id, every member's and the one nobody owns, every category and payee in the household, invented ones, day ranges that cut months), fails on any datum the viewer may not see, as today.
- A new invariance test beside `tests/native/test_statements.py`: for each viewer, change every entry the viewer may not see at the transactions grain (another member's payees, days and categories, keeping that member's monthly totals) and require every filtered answer, every screen, to be the same byte for byte; and change the totals too and require every answer under a filter that is not whole months to stay the same.
- `tests/test_architecture.py` holds that only the doorway's one reader reads `filter`, and only `hearth.disclosure` applies it.

## Power-user depth

Ranked by value to the owner against what it costs, each with whether it is in.

| Rank | What | Value | Cost | In? |
|---|---|---|---|---|
| 1 | Keyboard navigation throughout | High: Fava's `g` and `f` keys are how the owner moves | Low, app only | In |
| 2 | Back and forward | High: click-through without a way back is a trap | Low, app only | In |
| 3 | Copy a figure or a table | High: a figure goes into a note, a table into a spreadsheet | Low, app only | In |
| 4 | Open an entry's source lines | High for a ledger person: what the books hold, in beancount | Medium, engine and app | In, after editing's `entry` screen |
| 5 | Export a view as CSV | Medium | Low, app only over asks that exist | In |
| 6 | Saved views | Medium once the filter exists | Low, app only | In, last |
| 7 | Export a view as beancount | Low: a part of the books does not balance alone | Medium, with privacy work | Out |
| 8 | A query box | Low against its risk | High | Out |

**Keyboard.**
Command-1 to Command-6 for Overview, Review, Transactions, Holdings, Statements and Accounts, in a new Go menu with Back and Forward; the arrows and Return in every list and table, Return opening what is selected (an entry's sides, an account, a cell's rows); Space showing an entry's detail; Command-Option-1 to 4 for Statements' tabs.
Review's keys stay as they are, and Help > Keyboard Shortcuts lists every key, as Fava's `?` does.

The row a person sees chosen in a screen's list is the row Return and Space act on, and where the keyboard is follows Mail, Finder and Notes:
- Up and Down in the sidebar move through the places, and the sidebar keeps the keyboard, so Down three times lands three places down; no screen passed through takes it.
- Right or Tab in the sidebar moves the keyboard into the screen's list, onto its first row when none is chosen.
- Tab in a list moves the keyboard on to what is beside it, as Review's item; Left or Shift-Tab in a list moves it back to the sidebar, except in a tree (Accounts, and the income statement's and the balance sheet's accounts), where Left first closes the chosen row, then goes up to the row it is beneath, and only from a closed row at the top goes back to the sidebar (`ScreenList.keepsLeft`, `OutlineKeys`).
- In a tree, Right opens the chosen row. In Accounts, Return opens the chosen account, or opens or closes a kind or a place; Command-F goes to its filter, and from the filter Down goes back into the outline, on its first account, and Escape clears it.
- Arriving any other way, by a click in the sidebar, the Go menu, Command and a number, Back or Forward, gives the screen's list the keyboard.
- A click anywhere in a list gives it the keyboard, a click on a row's own words as much as on its blank space.
- None of these keys is read in a field or a sheet, and a screen with no list (Overview, Holdings) leaves the keyboard where it is.

**Back and forward.**
The navigator keeps a history of where the window was: the screen, the journal's filter and the statement's tab.
Back (Command-[) and Forward (Command-]) move through it, from the toolbar's chevrons and the Go menu.
The selected row and a two-finger swipe are not in it yet: the row is the editing work's to keep, as it changes what selecting a row opens, and a swipe needs the trackpad's own gesture tracking, which no SwiftUI view offers.

**Copy.**
Command-C on a selected figure copies it as the books hold it, `-590.00`, unformatted; on a selected row of a list or table, the row as tab-separated text; Command-A then Command-C, the whole table, headers first, every window of the journal asked for.
A figure that is a floor or leaves a part out copies its words with it ("at least", "without Blake"), so nothing pasted reads as complete when it is not.

**Source lines.**
For an entry the viewer may amend, the engine renders that one entry as beancount text from the books in memory (`books.beancount` is an output and is never read back), with only the sides the viewer may see named and every other side "Another account", and for a base entry its file and line within the base.
It rides on editing's `entry` screen (`docs/editing.md`, "The doorway"), as a field of it, so it waits for that PR and adds nothing beside it.
"Open in Editor" opens the file only for a base entry and only for an admin, who holds the file already; nobody else is told a path.

**CSV.**
File > Export View as CSV… writes what the screen shows, under its filter: the journal with every window asked for, or a statement as its table, with the first line saying what it is of and whom it is without.
The app writes the file from the answers it already has; the engine is asked nothing new.

**Saved views.**
A saved view is a name, a screen and a filter, kept per data directory in the app's own defaults and listed in the sidebar under its own heading.
It holds no figure, so it cannot go stale or leak.

**Out: beancount export of a view.**
A filtered view is a part of the books, so it would not balance on its own (openings are not entries, `docs/native.md`), and every entry's other sides would need the privacy treatment source lines get.
The household's books as a whole already go out as `books.beancount`, an output an admin can open in Fava; that answers the need without a second path.

**Out: a query box.**
Beancount's query language runs over the raw entries, which no member may read whole (`docs/privacy-boundary.md`); held to the boundary it would be a second disclosure engine with its own leaks to crawl.
The filter, click-through and CSV cover what the owner uses queries for day to day; for anything else, `books.beancount` opens in Fava, for whoever may read it.

## A plan of pull requests

Each is small enough to review on its own, passes `uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest` and `swift test --package-path apple/HearthKit`, and is ordered so the owner sees the largest improvement first.
Engine before app wherever an ask is needed.

1. **The audit's flaws**, with the few engine words they need (built).
   Every flaw ranked above, each with a UI or unit test where one can hold it: the selected row's text legible in both appearances, no column cut at 1000 and 1200 points, no word orphaned in the named strings.
   Where a flaw is what a figure means (two figures called "Net worth", beancount's signs on a split's sides), the engine's views say it, never the app.
   The journal is one line an entry, with the date in a column.
   `-snapshot` and `apple/scripts/snapshots.sh` draw every state above for before and after.
   Touches `JournalView.swift`, which editing's app PR 8 changes too: it lands before PR 8 starts.
2. **App: Go menu, keyboard and back and forward** (built).
   `Navigator` (`BooksView.swift`) is the one place navigation lives, over `HearthKit.History`: the sidebar, a click through a figure, a statement's tab, the Go menu and the toolbar's chevrons all move the window through it, so editing's views build on it rather than beside it.
   Command-1 to 6 open the places, Command-Option-1 to 4 Statements' tabs, Command-[ and ] go back and forward, and Help > Keyboard Shortcuts lists every key; a UI test goes places by key, clicks through a category and retraces it, and `HistoryTests` holds the history.
3. **Engine: every figure leads, and the journal sums** (`rows`, `parts`, `leads`, `transactions.sum`, `account.opening` and running `balance`).
   In two parts: 3a (built) leads every statement figure, the balance sheet, year by year's net worth and rates, an account's page and Holdings' values, Overview's net worth and history, and every unreviewed figure the journal can already pick out; 3b (built) adds the journal narrowings the rest waited on: the viewer's own rows and desk, the rows not placed, a year's rows by kind, a holding's units and the lots of its cost, and why net worth changed by line, so every figure leads and the crawl names none that does not.
   A security moved in kind across a statement's edge is told in why net worth changed as `moved`, a row valued as the statement's own ledger values it, at cost or at market value, and never as `opened`: the crawl excuses no figure.
   Tests: `tests/native/test_click_through.py` as above, the fixtures in `tests/native/fixtures` gaining the fields, mutants that drop a split's part, count a pending row and leave out an opening.
   Touches `hearth.native.doorway`, which editing's PR 7 changes too: sequence it before or after PR 7, never alongside.
4. **App: click-through everywhere.**
   Every figure a link to its `rows`, `parts` or `of`, the destination's first line saying what it is of with its count and sum, the account page's running balance and opening line; UI tests click one of each kind of figure and read the destination's line.
   Touches the Transactions views: after editing's PR 8, or rebased onto it.
5. **Engine: the account's balance over time and its holdings** (built: `account` gains `balances`, a point a month, `held`, a brokerage's holdings, and `on_review`; the journal narrowed to an account gains its running `balance`, brought forward from PR 3).
   `tests/native/test_account_history.py` holds every new figure to what the page already shows, for every viewer and sharing: the last point and the newest running balance are the balance, a brokerage's holdings add up to it, each running balance steps by exactly what its entry moved and meets every balance check, and what rests on review is exactly the unreviewed rows the running balance runs through.
   `tests/native/test_carried.py` holds them to coverage: no point and no running balance on a day nobody holds, no month end after a ledger holds an account back, and a running balance that starts after a carried account's difference with its bank, which no entry shows, rather than step across it.
   Parallel with editing.
6. **App: the account page as Fava's** (built: its chart, its running balance column, a brokerage's holdings on it).
   The page's head says where a carried account's running balance starts, from the imported ledger's balance on its last difference with its bank, and how much of its balance rests on rows nobody has reviewed.
   On an account's own page a transfer between two of the viewer's accounts is signed as money out of it or into it, as its running balance steps.
   Return opens what a list or table has chosen (an account on Accounts, a statement's row), and Space or Return shows or hides a journal entry's sides; a table's chosen row is drawn on the accent's pale ground (`quietTableSelection`).
   `-sampleAs blake` opens the sample as another of its members (`hearth demo --as`), so a joint account is looked at as its other owner sees it.
7. **Engine: one filter on every screen, and `filters`**.
   Tests: the doorway crawl under every filter, the invariance test, the architecture rule, and mutants that let a filter narrow a shared total or offer another member's payee.
   Touches the doorway: after editing's PR 7.
8. **App: the filter bar.**
   The bar and its tokens, Add Filter, the toolbar's menus and Statements' and Review's pickers removed, every screen's first line; UI tests add and remove each kind and move between screens.
   Touches the Transactions views and Review: after editing's PR 8.
9. **App: copy and CSV.**
   Parallel with anything not in the same views.
10. **Engine and app: source lines.**
    A field of editing's `entry` screen; after editing's PR 7, by its author or with them.
11. **App: saved views.**
    Last, once the filter has settled.

PRs 1, 2, 5 and 6 can start today beside the editing work.
PRs 3 and 7 touch `hearth.native.doorway` and wait their turn with editing's PR 7; PRs 4 and 8 touch the Transactions views and Review and wait for editing's PR 8.

## Decisions

### For the owner (product)

Decided on 2026-11-28: 5 to 10, as recommended.
With the owner: 1 to 4, built as recommended until answered.
Each of 3 and 4 is one decision point, so an answer the other way is a change in one place:

- 3, the journal's density: `JournalLayout.chosen` in `apple/Hearth/Views/JournalView.swift`, `.lines` (one line an entry, the date in a column) or `.days` (a header a day).
- 4, how an opened entry's sides read: `SideWording.chosen` in `apple/HearthKit/Sources/HearthKit/Journal.swift`, `.direction` ("From Salary 7,200.00") or `.ledger` (beancount's signs); the engine sends both, each side's `way` and `moved` beside its signed `amount`.


1. **Does the filter follow you from screen to screen, as Fava's does, or does each screen keep its own?**
   Recommendation: it follows, one filter for the window, so Statements, Holdings and the journal always answer the same question; each screen says in its first line what that question is.
2. **Does clicking a figure add to the filter, or replace it?**
   Recommendation: add, as Fava does: from "Joint checking" a Dining cell shows Dining in Joint checking, and Back takes the click off again.
3. **The journal one line an entry, with the date in a column, instead of a header for every day?**
   Recommendation: yes; a header a day costs a third of the window on a quiet month and hides the dates of a busy one, and Fava's density is what the owner is used to.
4. **How should an opened entry's sides read: beancount's signs, or the money's direction?**
   Recommendation: the direction, "From Salary: Avery 7,200.00", "To Taxes 1,700.00", "To Everyday checking 5,500.00", with View > Show Postings as Beancount for whoever wants the ledger's signs.
5. **Should Overview's net worth say what it holds that Statements does not?**
   Recommendation: yes: "Net worth, with Blake's and Casey's shared totals", and Statements' "Net worth, Avery and the joint accounts", so the two figures never look like a disagreement.
6. **Should Overview gain "Where November went" from the approved mock as part of this work?**
   Recommendation: yes, right after click-through lands; it is where most category figures a person clicks would start, and it is already approved.
7. **A query box, beancount's query language over the books?**
   Recommendation: no, as above; the filter, click-through and CSV cover what the owner queries for day to day, and `books.beancount` opens in Fava for anything else.
8. **Export a filtered view as beancount?**
   Recommendation: no; CSV of any view, and the whole books as `books.beancount`, cover it without a second way out of the boundary.
9. **Saved views in the sidebar, under their own heading?**
   Recommendation: yes, last, once the filter has settled.
10. **Valuation and "Include tax in spending" as one choice each, in View, for every screen?**
    Recommendation: yes; today valuation is chosen apart on Holdings and on Statements, and the tax switch lives on Statements while changing Overview.

### For the lead (technical)

Decided on 2026-11-28: all seven, as recommended.

1. **A figure's `rows` as the journal's own `with` object, or as an id the engine resolves?**
   Recommendation: the `with` object; it is inspectable, the crawl can replay it without state, and it keeps the bridge stateless; an id would need the engine to remember what it last sent.
2. **The journal's cost once every screen asks it with a filter and a sum.**
   `disclosure.journal` walks every entry of the books on every ask, then sorts; with `sum` and filtered figures on every screen that is many walks a click.
   Recommendation: measure on the 20,006-transaction invented base `docs/editing.md` used; if an ask passes 10 ms, index the books' entries by day once a recompute, as `Books.ledger` is built once.
3. **One `filter` object read by one reader, or each ask's keys extended?**
   Recommendation: one object and one reader in the doorway, with `transactions`' existing keys kept as aliases until the app no longer sends them, then removed.
4. **Where the whole-month rule lives.**
   Recommendation: in `hearth.disclosure`, decided once before any figure from the filter alone (a predicate on the filter: whole months or not), as `statements` decides its scope once; never in the doorway.
5. **Sequencing with editing.**
   PRs 3 and 7 here and editing's PR 7 all change `hearth.native.doorway` and its fixtures, and PRs 4 and 8 here and editing's PR 8 all change the Transactions views.
   Recommendation: editing goes first in both pairs, as it is in flight and approved; these rebase onto it, and PR 1 here lands before editing's PR 8 starts.
6. **A snapshot launch argument in the Debug app.**
   This audit drew each state from inside the app because the demo already running could not be driven and a second copy could not be granted to the computer-use tools.
   Recommendation: add `-snapshot <path>` to `DebugLaunch`, writing the window as an image once the screen is in and quitting, so a design review or a UI test can look at every state beside a running demo; it is twenty lines and reads nothing in a Release build.
7. **The account page's running balance.**
   A window from an offset needs the balance before it, so the engine works it out from the account's opening over every entry before the window.
   Recommendation: do it in the same pass that finds the window, and crawl that the last entry's balance is the account's balance on its last day.

## Known risks

- **A SwiftUI Table logs a reentrancy warning when rows are added to it.**
  On macOS 27.2.1 (26B131) with Xcode 27.2 (27B52), opening a row of Accounts' outline, or of a statement's tree, makes AppKit log once: "Application performed a reentrant operation in its NSTableView delegate. This warning will become an assert in the future."
  It is SwiftUI's own Table: rows added once it is drawn are measured from within its own update (`AppKitOutlineTableCoordinator.update`, then `NSTableRowHeightData _cacheRowSpansInRange:heightProvider:`), flat or nested alike, and a ten-line app shows it (the comment at `AccountList.isOpen` in `apple/Hearth/Views/AccountsView.swift`).
  Nothing hearth writes out of turn starts it, so deferring hearth's own writes cannot avoid it: in that ten-line app, whose only write is one change of its rows from a timer, outside any update of the table, it still logs.
  Tried there, on that macOS and Xcode, each logging it once just the same: the change made from a later turn of the run loop, in the default mode only; made without animation (`disablesAnimations`, and the table's own transaction cleared); every cell a fixed height; a taller minimum row height; the bordered table style; and a `List` in place of the `Table`.
  Only a table built afresh for the new rows (`.id` changed with them) and a table whose rows never change were silent, and neither is a way out: the first loses the scroll position, selection, keyboard focus and the disclosure's motion, and the second cannot open or close anything.
  Check it again on each macOS and Xcode update: if it becomes an assert, every tree that opens a row will stop the app, and the trees need another way to add rows.
