# Hearth for Mac

A native Mac app over hearth's engine.
The app is SwiftUI; the engine is hearth's own Python, with beancount beneath it, carried inside the app and run as a process of its own.
Nothing is computed twice: every figure on screen is one hearth worked out.

The plan and the screens it is building towards are in `.lavish/hearth-apple.html`; the approved redesign every screen is moving to is `.lavish/hearth-whole.html`.
For now the app opens a household's existing hearth data on this Mac in place, for a member who signs in, or the invented sample household.
It shows Home, the journal (Transactions), Investments, Reports, the accounts and each account's own page, lets a member review what their banks sent, and brings the household's connections up to date when the person allows it.

## Opening books

- Unless the sample was chosen last time, the app asks the engine which start the household's folder (`~/.local/share/hearth`) needs before it starts one: `hearth bridge --which` prints `found`, `sign-in` or `refused` with why, and writes nothing (`docs/native.md`, `HearthKit.StartFor`).
  It asks again before every start of a household's engine, so the app's choice and the engine's never disagree; the file's presence decides nothing.
- `sign-in`: the household's books, as chosen last time, or a choice of "Use this setup" and the sample.
- `found`: the first run (`FirstRunView`, `HearthKit.FirstRun`), the mock's six steps in one sheet.
  The welcome offers starting with banks, bringing a ledger, or the sample; the household step founds the household over `hearth bridge --found` with the founder's name, username and a password of their choosing, and adds a partner by name and username if asked, who cannot sign in yet; the banks step seals a Plaid account's keys (`plaid_keys`), or is skipped, lists the banks connected through it and connects another ("Connecting a bank", below); once one is connected it offers Settings' own "Ask your banks for new transactions", the one stored setting, whose turning on starts the engine again approved for it and takes the first run up on the same step, so Whose lists the new bank's accounts.
  Whose says, of each connected account not said yet, whose it is among the choices the engine offers, what the household calls it and its ledger name, as `whose` proposes them until typed, all in one `claim_accounts`, all or none; the categories step is `StarterChooser`, its pick started with `start_categories`; the closing step says what the books hold in the engine's words (`ready`) and opens them on Home, or on Review where anything waits.
  Each refusal is the engine's own sentence, beside the field it is about, an account's name or ledger name under each of the `accounts` the refusal names, so two given one ledger name both say so; a password or a secret is held only until it is handed to the engine, and is never an argument, a variable of the environment, logged or kept, but for the founder's sign-in, kept in the Keychain as any sign-in is once it gets in.
  A folder whose founding was cut off early holds `hearth.sqlite3` and no household: `--which` says `found` for it, and a plain `hearth bridge` refuses it.
  What the app keeps of a first run is how it was begun and whether it was finished (`FirstRunRecord`); quit halfway, it is taken up at the step the household's `setup` names next once the founder is signed in, and past every step the engine has, at the categories (`FirstRunStep.resuming`).
- `refused`: why, in the engine's words, and what to do; nothing is opened or changed.
- The choice is remembered per data directory, and File > Open Your Books and Open the Sample switch between them.
- A household's books run the bundled engine's `hearth bridge` against that data directory, with only `HOME`, `TMPDIR`, `LC_ALL` and `HEARTH_DATA_DIR` in its environment.
  The engine answers nothing until a member signs in; it, not the app, checks the password (`docs/native.md`).
- The app asks for a username and password once, keeps them in the login keychain (service `Hearth`, the data directory as the account), and hands them to the engine on every launch.
  File > Sign Out forgets them.
  A one-time password is changed in hearth's web pages first.
- `HEARTH_DATA_DIR` in the app's own environment points it at another data directory, as the end-to-end test does with a household `tests/native/on_disk.py` invents.
  Nothing else the app remembers is shared between data directories.

## Asking the banks

- The app asks no bank for anything until the person allows it in Settings, Banks: one switch for new transactions (`read`), and one each for what brokerages hold (`holdings`) and their trades and dividends (`activity`), which say the Plaid charge they start before they are turned on.
  Above them, each of the viewer's own connections: the accounts it feeds, when it was last updated or that it needs its member, and whether hearth asks it for transactions, holdings and trades, as the engine was started approved (`Banks.asking`); a bank that feeds no investment account is not offered holdings or trades.
  Under them, the Plaid account the member's next connection goes through, and the way to enter or replace its keys ("Connecting a bank", below).
  A bank that needs its member to sign in again is signed in to from its row ("Signing in to a bank again", below); removing a connection stays with `hearth plaid remove` in Terminal.
- The switches are kept per set of books and per data directory (`HearthKit.Consent`), so the sample's never turn anything on for a household's own banks.
- The engine is started with `--approve-plaid` for exactly the switches that are on, and started again, signed in again, when one changes; it enforces the approval itself (`docs/native.md`).
- The toolbar's one Banks item, on every screen, says when the viewer's own banks were last updated, or in amber that a bank needs them, and shows a sync running; it opens how each bank stands, what needs the person first, and Update now; with asking off it says so, plainly, as the person's own choice, and leads to Settings.
  When the person asked, it then says what arrived from each of their banks, or what went wrong (`HearthKit.SyncModel`).
  Only what needs the person is a warning, and the control then says it in place of the time: a bank to sign in to again, or an update that went wrong.
- The sample's banks are invented; its bank that wants a sign-in needs the person as one of their own would, in amber on the Banks item and in Home's Needs you, and asks nothing of anyone.
- The Banks item's panel opens under the toolbar, its trailing edge inward from the window's, and closes with Escape, a click elsewhere or going elsewhere.
- While the app is open with asking allowed, the engine syncs at start-up and every morning, as `hearth serve` does.

## Connecting a bank

- "Connect a bank" on Accounts, in Settings' Banks and on the first run's Banks step is one flow (`HearthKit.ConnectFlow`), drawn in one sheet over the window (`ConnectSheet`).
  A click is the approval for that one connection, for that one bank, and nothing more (`docs/native.md`, "Connecting a bank from the app").
- Each click starts one `hearth link --approve-plaid link --approve-plaid read` over the household's data directory, signs it in with the member's sign-in from the Keychain, as the bridge's, over its pipe and never as an argument, and sends its one `connect` (`HearthKit.LinkWire`, the one place the wire's shape is known, and `LinkProcess`).
  The bridge, always running, is untouched and still cannot link.
- The first click on a household says, in a native confirmation, what it spends, from the `plaid` screen: "Connecting a bank uses one of your Plaid account's connections (6 of 10 left)."; after that, remembered per household on this Mac, the button is plain.
- Plaid's Hosted Link opens in the person's default browser, never in a web view; the sheet waits calmly ("Finish in your browser"), opens the page again, or cancels.
  Each end is one plain sentence with its next step: connected (its history comes once hearth may ask the banks, with Settings a click away), closed, left and failed with Plaid's own code, expired, no connection left, and no Plaid account (each household brings its own).
- Cancel, closing the window and quitting each end the process; one never outlives the app.
  What Link holds that hearth has not heard stays sealed, `setup` says `link_waiting`, and the button reads "Finish connecting", which finishes that session rather than begin another, so no connection is spent twice.
- After a bank is connected the bridge takes it up, and syncs it where it may read; the screens ask again until it is listed with its accounts.
- A bank's accounts are in the books only once whose they are is said (`claim_accounts`), as on the first run's Whose step, by the same pieces and rules (`HearthKit.Claiming`, `WhoseTable`): after the first run, once a bank connected while hearth may ask has its accounts in, the same sheet asks whose each is, what the household calls it and its ledger name, all at once or none, each refusal under the account it is about.
  Left for later, or brought in since, as by a sync once asking is allowed, Accounts says in one quiet line how many of the member's connected accounts are nobody's yet and at which banks (`ClaimWords`), with the button that asks; never a sheet of its own on opening.
  The engine's `whose` lists the member's own connections alone, and any member says whose their own accounts are, an admin or not; the ledger's accounts nobody owns are an admin's, in Settings, Data.
- With no Plaid account to connect through, the sheet leads to Settings, Banks, where a Plaid account's keys are entered, or replaced, by the first run's own act (`plaid_keys`, `HearthKit.KeyEntry`), under what the engine's `plaid` screen says of each account: its environment, the connections it has left and who entered it.
  The secret is typed into a secure field and held only until it is handed to the engine, then cleared whatever it says, and the client ID once they are saved; neither is ever logged, an argument or told back.
- The seeded sample's banks are invented, so no bank can be connected to it, which the sheet says; the first run's throwaway household is founded in a folder of its own (`hearth demo --bridge --from-zero --dir`), so `hearth demo --link --dir` connects one of the stand-in's invented banks to it, chosen in the sheet, opening no browser: that is how every UI test and picture of it runs.

## Signing in to a bank again

- A bank of the member's own that needs them to sign in again offers "Sign In Again…" wherever the app says so: its row in Settings, Banks, its line in Home's Needs you, its line in the Banks item's panel, and the page of an account it feeds.
  Accounts' own list keeps its quiet "Sign in again" in place of the account's last update, which opens the account's page.
  It is the same flow and the same sheet as connecting (`ConnectFlow`, with the act `LinkAct.signInAgain`), and a click is the approval for that one Plaid call, for that one bank, and nothing more (`docs/native.md`, "Signing in to a bank again from the app").
- Each click starts one `hearth link`, as connecting does, and sends its one `sign_in_again` naming the bank by the token the `banks` screen told the member for it (`Bank.token`), never anything else; a bank the engine told no token for offers nothing.
- The first click on a household says, in a native confirmation naming the bank, what it asks: Plaid opens that bank's own sign-in in the person's browser, once, using none of the Plaid account's connections; it is remembered per household on this Mac apart from connecting's, and after that the button is plain.
- Each end is one plain sentence with its next step: working again (and whether its new transactions are asked for now, or once asking is on in Settings), closed, left and failed with Plaid's own code, expired, another session still open (`busy`, naming it where the screens say which), not needed, not found, and a Plaid account no longer the member's.
- Cancel, closing the window and quitting end the process, and what Link holds stays sealed: the `banks` screen says `sign_in_waiting` of the bank, and its button reads "Finish Signing In", which finishes that session rather than begin another.
- After it works again the bridge takes it up, syncing it where it may read, and the screens ask again, as after a connection.
- The seeded sample's banks are invented, and none can be signed in to again, which the sheet says; on the first run's throwaway household with `--needs-sign-in` (`-needsSignIn YES`) its last invented bank wants a sign-in, and `hearth demo --link --dir` signs it in again through the stand-in, opening no browser.

## Review

- The sidebar's Review says how many of the member's own transactions wait, as the pages count them, and Home says so too in its Needs you list, with how much of this month's own spending is not reviewed yet in its footnote.
- Review is one flow, keyboard first: one row in front, large, with what it waits as, the bank's own words for it under its name, its suggestion, the reason for it as one plain sentence from what the engine tells (how its merchant was booked before, else the engine's own reason, which stays the line's help), and how its merchant was booked before, from the books, with who decided each; beside it, the queue as an ordering ("Up next"), every row in the order `hearth.review.queue` offers, by group and largest first unless the person chose another order, which is remembered.
  Rows "Where did it go?" asks are in the same flow, asked in place, answered 1, 2 or 3; a difference with a bank, or with a count, is only confirmed, or for a count placed under a category; a row with nothing suggested says "No suggestion yet", its merchant's earlier ways offered as 1 and 2, and Return opens the search rather than accept a guess.
- A row of a group that is one decision offers the group; A shows every row it would settle, and Return accepts exactly those, as one decision one Undo takes back.
- C opens the search under the decision: typing narrows the categories by short name or ledger path, the most used first, one the books close on the row's day shown but not offered; the row's suggestion leads it and is chosen, and on a row with none nothing is chosen until the person types or moves; Return books what is chosen, reviews the row and moves on, in one key, and with nothing chosen does nothing.
  T does the same for the member's own accounts, Shift-S splits the row in place (through the editor of `docs/editing.md`), N adds a note, E opens the editor for its words, X excludes it where its bank allows, S skips it for later, F leaves a joint row for its other owners, M narrows the queue to its merchant, B shows the entry as the books hold it, L widens the queue into a list, backslash hides the queue, H shows what this sitting decided and ? every key.
- Under the queue, quietly, each row of the member's own ledger marked for review that Review cannot hold (`not_held`): its day, words, amount and account, the engine's reason, and Show in Transactions where it moves money; with nothing else waiting, the end says "Nothing Review can ask about", never that all is done, and lists them itself where the queue is not beside it.
- Every decision is the engine's, made through the member's own review desk (`docs/native.md`, "Reviewing"), bound to the rows the screen showed.
  A refusal is said in place, on the row, which stays in front; a row a joint owner decided since it was shown stays in front as it is now, saying who decided it, until the person goes on; anything else moves on to the next row of the queue as it was, with a quiet notice over the legend.
- U and Command-Z step back through this sitting's own decisions, newest first, each taking back exactly one, a skip or a leave among them (`review_sitting`); a sitting ends when the app quits.
- Every key is a command in the Review menu, which acts only while the row or the queue has the keyboard, never while a field does; the legend at the window's foot names the keys that matter most, ? names them all over the row, and Help > Keyboard Shortcuts lists them with every other key.
- Below 1100 points of window the queue folds away by itself, and the row shows its merchant's two latest rows; the end says what this sitting settled and what is left on purpose, rows skipped for later and rows left for the other owner.
- An unreviewed row of the member's own opens its editor beside Transactions under a "Not reviewed yet" card, which decides it as Review does and leads to it in Review.
- No ledger account name is shown in Review: a category's is in its help and its "Copy Its Ledger Name" menu.
- Transactions keeps its search, its account and its chips ("Not reviewed", "Transfers") on the scope bar's row beside the period, as many as fit beside an inspector, the search always; its rows are the one row style, each category a chip that narrows the journal to it.
  Any other row opens the editor in the one inspector's shape: "Yours to change" (its words, where its money went, and its day, amount and account where they are its owner's), then what its bank, a trade or a count set, locked under its bank's name where the engine tells it ("Set by Northfield Bank", else "Set by your bank"), with one line why and the words as the bank sent them, then its history.
- There is no auto-accept: a suggestion, and a remembered merchant, only ever suggest.

## Bringing in a ledger

- After signing in, an admin of a household that holds no ledger yet is asked once, on this Mac, "Do you keep a beancount ledger?" (`HearthKit.LedgerFlow`).
  Settings, Data, says where the household's ledger stands and offers Bring In a Ledger while one may be brought in, Match Accounts once one is, and to an admin, while any of the ledger's accounts is nobody's, Say Whose They Are.
- The file is chosen in an open panel; the engine reads it where it is and writes nothing (`ledger_check`), and the sheet says what it holds: its entries, accounts and months, its balance checks and net worth at its own prices, and the lines Hearth keeps but does not use; or why it cannot be brought in, in the engine's words.
- A confirmation says plainly that it happens once and that Hearth's books are the truth afterwards; then the engine brings it in (`bring_in_ledger`), while the sheet says so.
- Then "Whose accounts are these?": each of the ledger's accounts nobody owns yet, grouped as the ledger names them, each starting as the admin's own, changed to another member's, joint, or left for later, a whole group at once if need be; one confirm says all of them (`ledger_owners`, `assign_owners`).
  A household of one is told in a sentence that the accounts become theirs, and confirms once.
  "Not Now" leaves them all nobody's, to be said later from Settings.
- Then each of the member's own connected accounts is offered the ledger's account the ledger itself proposes, the others they may choose, and what matching it there meets: the day Hearth adds the bank's transactions from, and how many the ledger holds already (`matching`, `match_account`).
  "Not Now" leaves every account as it is.
- Last, what is matched, and Open My Books, which lands on Home.
- Who may do what, and every refusal, is the engine's (`docs/native.md`, "The household's ledger"); a non-admin is never asked, and the sample never is.

## Spending

- Spending says what a month cost, by category, against the usual month: the headline and its pace against the usual by this day, each category's money, share and usual month as a bar and a tick, under the household's groups in the household's order, each group's money as the engine sends it, twelve months of spending and income, and the money out that is not spending (`docs/spending.md`).
- The month is chosen in the scope bar, among the twelve the answer draws; where the books hold fewer than three full months, every usual figure says there is not enough history yet, never nothing.
- A category opens beside the list with the rows it is made of, and Show in Transactions opens the journal narrowed to exactly them, and Edit Category opens it on Categories; a line of money not counted as spending opens its rows.
- Home's row of three, spent so far with its pace, income and saved (pay less tax and spending), and its top categories are the same answer for the books' own month, each leading to Spending.
  What of the month rests on rows nobody has reviewed is said once, from that answer's own `unreviewed`, in the same words on Home and on Spending.
- Every figure is the engine's; the app compares two to say less or more than usual, and draws lengths, and works no figure out.

## Categories

- Categories lists every category the member's statements book to, in its three sections, Spending, Income and Not counted as spending, each under its group, in the order the engine sends them: its label, its month, its usual month and how many rows book to it (`docs/categories.md`).
  Between your accounts is the line the answer sends under Not counted as spending, opening its rows; it is no category, and nothing is offered to change it.
- A category opens beside the list: its month and usual month, twelve months of it, what hearth has learned to suggest as it in the engine's own words, and its history.
  There it may be renamed, put back to the name its ledger name gives, put in a group made in its section, in no group or back where its name places it, moved up or down within its group, and hidden when unused; a new group may be made from there or from the list's head.
  A group a member made, or a branch, opens beside the list too, to be renamed and moved.
- Each is one act of the engine's (`hearth.native.categories.ACTS`), display alone: no figure changes and no recompute starts, and every screen that reads a label asks again at once.
  A name the engine refuses is said in its sentence under the field, never in an alert; something no longer there says so.
  The member's own acts that stand carry Undo in the history, which takes the act back whole.
- Before the first act on a category nobody has acted on, it says that acting makes the category the household's.
- Hidden categories are left out until Show Hidden lists them, drawn quiet.
- Counts as sets what kind of money a category is, among the kinds its root takes as the answer lists them (`kinds`), or as its name says again; under it, quietly, whether a member set it.
  Hearth may forget a rule where the answer gives it a `forget`, said once on this Mac what that does before the first; what was forgotten is listed above the categories, with Undo on the member's own.
  Merge into picks another category under the same root, its own section first; before Merge, the editor shows the answer's `merge_notice`, with Keep Them Apart, and once merged opens the category it went into, which says "Includes" each `merged_from` and carries the merge's Undo in its history.
  A category merged away that still lists says where it went and, from `stays` alone, which rows stay; one whose merge the books set aside says so in the engine's words (`merge_aside`).
  All three change the books: after any, or an Undo of one, every screen on hand asks again while the engine works the books out, the list is drawn faded with "Working out the books with the latest change", and each footnote says its figures are from before the change, until the books are in.
  A category's history draws exactly the acts the engine sends of it, its kinds among them only where the engine tells them.
- New Category, beside New Group at the list's head, makes a category in a sheet: its section, its name, which the root the engine tells of that section leads as fixed text so a member types only the rest (`Garden`, or `Travel:Flights` for one under another), a group made there and a label, both optional (`new_category`); each refusal is the engine's sentence beside the field it is about (`CategoriesWords.field`), and once made the list asks again and opens it.
  A category the engine says was made (`made`) offers Remove (`remove_category`), refused in the engine's words while rows book to it; once removed it leaves the list, which says so over itself with Undo, giving it back.
  Where the household's map sends the bank's own categories to a category (`bank`), its editor says which, in the engine's words.
- While nobody has chosen how the household starts its categories and a way is offered, the list's head offers Start from a Set: a sheet of `StarterChooser`, which draws the `starters` answer alone (each way's label and summary, and under a way not offered the engine's sentence why, what it makes by section and group, and what of the member's own it folds in) and reports the pick, as the first run's "How you think about spending" will; Start sends `start_categories`, any refusal said in the engine's words, and the list says what started with Undo, as each category's history does, until Undo or the next act saved.

## Investments

- Investments heads what the member may see with its total, at market value or at cost as the scope bar says, and its gain not yet realised; then its allocation, the engine's classes of asset at market value as one stacked bar with each class's share and value, "Unclassified" hatched where the household's ledger names no class, and how many holdings no class holds; under it, the holdings by account in the one row style: each holding's units, the price it is valued at and the day that price is of, its value, and its gain, with each account's totals and the total of all of them (`InvestmentsWords`).
- Every absence is said: an old price is marked on its own row, its day in amber, or a clock beside the price where that column has given way, and said once in the footnote, its value "may be off"; a holding with no price is marked "None" and makes every total that includes it "at least"; a cost the books do not hold has no gain; a brokerage that has not said what it holds says so, and to its owner why; another member's positions are one locked line, inside the household's net worth only where they share their total (`docs/native.md`, "Holdings").
- Choosing a holding opens it in the one inspector: its value made up of its units and price, every close Hearth holds of it drawn as a line, where its price came from and when it was fetched, its lots in that account, or "Lots not known" where any of it was booked with no lot, and its gain as its value less its cost.
- An account's name opens it.
  Nothing here changes a price or a lot: a price is entered by hand in Hearth in the browser.
- The list fits the window it is given: narrower, the day a price is of goes first, then the units, which the inspector says; the price, the value and the gain always stay.

## Reports

- Reports reads the books the way a business reads its own, over the parts of the household the member may see in full: their own accounts, joint accounts with their co-owners, and another member's only when that member shares everything; each tab says whose accounts it reads and whom it is without (`docs/native.md`, "Statements").
- Summary sets this year so far against the same days a year before, or a whole year against the one before: four figures in one strip, net worth and its change, what was saved with its savings rate, spending and its change, and what the market added; then why net worth changed as a list that visibly adds up, each part with a bar from where the last ended, the change and the end, which says it matches the balance sheet or shows any difference, and under the end each part read only as a total its owner shares, locked and leading nowhere; then the income statement in a few lines. Whose accounts it reads, what it is set against and what the books do not hold are its footnote, as every tab's whose is.
- A change is coloured only when it is both over $1,000 and over 10%, and the colour says good or bad for the household, never up or down; every change has its arrow and its word as well.
- Income and spending is the income and expense account tree, a column a month, quarter or year, with each row's usual month beside its total where the books hold enough history for one, and net income and how many rows of each column nobody has reviewed yet; Balance sheet is every account at the start of the period beside its end, with cost and gain not yet realised for investments, at market value or at cost; Year by year is every year the books hold, a year with too little of it in the books marked sparse.
- The period and the valuation are chosen in the scope bar and apply to every tab; the valuation stands greyed on the income statement, which is never valued, and the period on Year by year.
- Spending is without tax, which is its own line.
  Where the books hold any tax, "Include tax in spending" beside the tabs counts it as spending instead, on Summary, Income and spending, Year by year and Home alike; it is off until turned on and remembered across launches, and tax stays its own line under spending.
  Every figure it changes is sent both ways by the engine, so the app adds nothing up.
  A figure that adds up rows opens Transactions narrowed to exactly those rows, and an account opens its page.

## How it fits together

- `HearthKit/` is everything that is not a view: which books are open, who is signed in and what the engine may ask the banks (`Session`, `Setup`, `Consent`), starting the engine, signing in to it, asking it for a screen and asking it to sync (`Engine`), keeping a sign-in in the Keychain (`Keychain`, behind `CredentialStore`), what the answers hold (`Answer`, `Overview`, `Accounts`, `AccountPage`, `Journal`, `Banks`, `Review`, `Holdings`, `PriceHistory`, `Statements`, `Spending`, `Categories`, `Starters`, `Money`, `Quantity`, `Day`), each screen's state (`Desk`, `ScreenModel`, `SyncModel`, `JournalModel` with its `JournalFilter`, `ReviewModel` with its `ReviewQuery`, and `StatementsModel`), the review decisions and the one an Undo takes back (`Decisions`), how categories read (`CategoryDesk`), bringing in a ledger and matching accounts to it (`LedgerFlow`, with `Ledger` and `LedgerWords`), connecting a bank and signing in to one again (`ConnectFlow`, over `LinkWire` and `LinkProcess`, with `ConnectWords`), saying whose a bank's accounts are and entering a Plaid account's keys after the first run (`Claiming`, `KeyEntry`, with `ClaimWords` and `KeyWords`), and how figures, balances, holdings and decisions are written for a person (`Figures`, `AccountWords`, `HoldingsWords`, `StatementWords`, `SpendingWords`, `CategoriesWords`, `FrameWords`, `SyncWords`, `ReviewWords`).
  It is a Swift package, so it builds and tests without the app.
- `Hearth/` is the app: one window, with the start screen, signing in, and the books.
  The books follow one frame (`Views/Frame.swift`, from `.lavish/hearth-whole.html`): a sidebar in three quiet groups, Home and Review, then Spending, Transactions, Investments and Reports, then Accounts and Categories, with the member signed in and Settings at its foot; a toolbar of Back and Forward, the screen's name and the Banks item; on every screen one scope bar (the period, whose money, and Market value or Cost), a slot the screen cannot honour yet drawn greyed in its place, and one footnote of caveats, told from anywhere in the screen with `.footnote(_:)`.
  Whose money is one choice for every screen (`HearthKit.Whose`), kept from screen to screen and on Back and Forward, never across launches, as the period is: its menu is the choices the engine offers with every answer that takes `whose`, in its order and words, and every ask of such a screen, every figure's own rows and the accept of a group in Review carry the token chosen (`docs/native.md`, "Whose money").
  A token the engine no longer offers is answered `missing`; the screen asks once more without it and, where that answer no longer offers it, everything is shown again, silently.
  Home and Accounts under a choice are asked apart from the whole ones the sidebar, the owner pill's colours and Settings read; an account's own page is of one account, so it has no whose menu.
  Accounts heads with what the balances listed add up to and their change since the month began, marks when an account needs its owner, and ends with the same total to the cent and one locked line for each part of the household none of whose accounts the member may see; every account the member may see is on Accounts, an outline as the ledger nests them (`HearthKit.AccountTree`), a place every account beneath which is at one bank called by that bank's name, as the engine tells it to the member whose connection feeds them, and an account's page says its change since the month began.
  Settings is its own window of four panes: the household's members and what the member sees of each part, as the app is told them; the banks; the data, where the ledger is brought in and matched; and the theme and the keys that matter most, with every key a click away.
  An account's name anywhere opens the account; a category opens Transactions narrowed to it.
  `Navigator` is the one place the window moves: the sidebar, a click through, a statement's tab, the Go menu (Command-1 to 6 for Home, Review, Transactions, Investments, Reports and Accounts, as they always were; Command-Option-1 to 4 for Reports' tabs) and Back and Forward (Command-[ and ], and the toolbar's chevrons) all go through it and its `HearthKit.History`, which remembers the place, the journal's filter and the tab; Help > Keyboard Shortcuts lists every key.
- `engine/main.py` and `scripts/bundle-engine.sh` put a pinned Python, everything `uv.lock` names, and `src/hearth` into the app's resources, signed as the app is signed.
- On the Python side, `hearth.native` is the doorway: `hearth bridge` answers the app over standard input and output, one JSON object a line, with views from `hearth.disclosure` and nothing else (`docs/native.md`).

## Develop

`project.yml` is the source of truth; the Xcode project is generated and git-ignored.

```sh
brew install xcodegen
cp apple/Config/Local.example.xcconfig apple/Config/Local.xcconfig   # then set DEVELOPMENT_TEAM
xcodegen generate --spec apple/project.yml
open apple/Hearth.xcodeproj
```

The first build downloads the engine's Python and installs its dependencies into `~/Library/Caches/dev.hearth.engine`; later builds copy only what changed.
The app needs macOS 15 and Apple silicon.

Test the Swift core:

```sh
swift test --package-path apple/HearthKit
```

Check that a bundled engine stands on its own, with no uv, checkout or other Python:

```sh
apple/scripts/bundle-engine.sh /tmp/hearth-engine
/tmp/hearth-engine/python/bin/python3.14 -I apple/scripts/check-engine.py /tmp/hearth-engine
```

The real login keychain is tested only when asked, as it writes to the keychain of whoever runs it:

```sh
HEARTH_TEST_KEYCHAIN=1 swift test --package-path apple/HearthKit --filter Keychain
```

Run the whole chain, the app starting its engine and showing a net worth, for the sample and for an invented household on disk that a member signs in to and reviews:

```sh
export HEARTH_FIXTURE_PASSWORD=$(openssl rand -hex 16) HEARTH_FIXTURE_DATA_DIR=$(mktemp -d)/household
uv run python -m tests.native.on_disk "$HEARTH_FIXTURE_DATA_DIR"
TEST_RUNNER_HEARTH_FIXTURE_DATA_DIR=$HEARTH_FIXTURE_DATA_DIR TEST_RUNNER_HEARTH_FIXTURE_PASSWORD=$HEARTH_FIXTURE_PASSWORD \
  xcodebuild test -project apple/Hearth.xcodeproj -scheme HearthUI
```

Without the fixture variables the household's test is skipped.
The test that brings in a ledger needs a second household, with the ledger `on_disk` writes beside it from what its bank sent:

```sh
export HEARTH_FIXTURE_LEDGER_DATA_DIR=$(mktemp -d)/household
export HEARTH_FIXTURE_LEDGER=$(uv run python -m tests.native.on_disk "$HEARTH_FIXTURE_LEDGER_DATA_DIR" --ledger "$(mktemp -d)/kept")
```

and those two names given to the test runner with the `TEST_RUNNER_` prefix as well.

A debug build opens straight onto a screen and a state, so each can be looked at without a click, as when the Mac's screen is locked but can still be captured; a Release build reads none of these:

```sh
APP=~/Library/Developer/Xcode/DerivedData/<yours>/Build/Products/Debug/Hearth.app/Contents/MacOS/Hearth
"$APP" -openBooks sample -startScreen transactions
"$APP" -openBooks sample -firstReview YES -startScreen review -windowSize 1000x560
"$APP" -openBooks sample -startScreen "transaction:Greenleaf Market" -appearance dark
"$APP" -openBooks sample -startScreen settings
HEARTH_DATA_DIR=$HEARTH_FIXTURE_DATA_DIR HEARTH_SIGN_IN_PASSWORD=$HEARTH_FIXTURE_PASSWORD \
  "$APP" -openBooks own -signInAs avery -startScreen "account:Everyday checking"
HEARTH_DATA_DIR=$HEARTH_FIXTURE_DATA_DIR "$APP" -openBooks own -signInProblem throttled
```

- `-openBooks sample|own` opens those books at once.
- `-startScreen <screen>` opens the books on a screen, and on a state of it; whatever is named is found by its name once its screen is in:
  - `home` (and `home:networth`, what net worth is made of beside it), `review`, `spending` (and `spending:<category>`, that category open beside the list), `transactions`, `investments`, `reports`, `accounts` or `categories` (and `categories:<category>`, by its label); each screen's old name, `overview`, `holdings` and `statements`, still opens it, and so with every name below;
  - `review:where`, Review on the first row "Where did it go?" asks;
  - `review:row:<payee>`, Review on that row, the one of that payee's own group first, `review:choose:<payee>` with its search open, and `review:edit:<payee>` in its editor;
  - `transaction:<payee>`, Transactions with that entry open, beside its review when it waits for one;
  - `transactions:find:<words>`, Transactions narrowed to those words;
  - `investment:<symbol>` (or `holding:<symbol>`), Investments with that holding's price beside the list;
  - `reports` (or `statements`), and `reports:<tab>` on its `summary`, `income`, `balance` or `years` tab (any other tab opens the Summary and says so in the log);
  - `account:<name>`, that account's own page;
  - `settings`, Home with the Settings window open over it, and `settings:<pane>` on its `household`, `banks`, `data` (or, by its old name, `ledger`) or `appearance` pane.
- `-showSync YES` opens the Banks item's account of how the banks stand, as a click on it does.
- `-settingsScrolled YES` scrolls the Settings pane `-startScreen settings:<pane>` opens to its end, so what stops at the toolbar's foot can be looked at.
- `-whose <label>` opens the books under that choice of whose money, by the label the engine gives it (`Mine`, `Joint`), chosen once an answer has offered it, as a person would choose it from the scope bar.
- `-categoriesState group:<Group>:<Category>,<Category>` has Categories, as it opens, make a group of spending and put those categories, by label, in it, each by the act a person makes, so a group can be looked at on the sample, which has none; underscores are spaces.
- `-categoriesRename <Category>:<Name>[:undo]` has Categories, as it opens, rename that category, by label, and with `undo` take it back from its history.
- `-categoriesKind <Category>:<kind>` has Categories, as it opens, say that category counts as that kind, and the books are worked out again.
- `-categoriesMerge <Category>:<Into>[:ask]` has Categories, as it opens, merge that category into the other, both by label, and the books are worked out again; with `ask` it only opens the category's editor at what a merge does, before Merge.
- `-categoriesNew open` has Categories, as it opens, open New Category; `-categoriesNew <section>|<name>[|<label>]` fills it in so, the name being what follows the section's root, and makes it, any refusal said beside its field; underscores are spaces.
- `-categoriesRemove <Category>` presses Remove once that category, by label, opens beside the list, such as one `-categoriesNew` made.
- `-categoriesStart open` has Categories, as it opens, open Start from a Set, `-categoriesStart <way>:ask` on that way, and `-categoriesStart <way>` starts from it, whatever is offered, so a refusal can be looked at; with `-startScreen categories:<Category>` the category opens once the set makes it.
- `-connect <state>` presses connecting a bank to a state once the books' Accounts or the first run's Banks step is in (`ConnectLaunch`): through the stand-in, `confirm`, `banks`, `connected`, `closed`, `waiting` and `asking` (connected, then asking for new transactions turned on, as the first run's Banks step or Settings does), and on the seeded sample `sample`; drawn as they would be, starting nothing, `starting`, `browser`, `resumed`, `choosing`, `left`, `failed`, `claimLock`, `expired`, `noSlot`, `noKeys`, `signedOut`, `notSignedIn` and `stopped`.
- `-needsSignIn YES`, with a first run whose founder's banks are connected as it is founded, has the last of them want its member to sign in again (`hearth demo --bridge --from-zero --connected --needs-sign-in`); `-signInAgain <state>` then presses signing in to it again to a state once the books are in (`SignInLaunch`): through the stand-in, `confirm`, `banks`, `connected`, `closed` and `waiting` (Link left open and cancelled, so its button reads "Finish Signing In"), and on the seeded sample `sample`; drawn as they would be, starting nothing, `starting`, `browser`, `resumed`, `choosing`, `left`, `failed`, `claimLock`, `expired`, `busy`, `notNeeded`, `missing`, `noKeys`, `signedOut`, `notSignedIn` and `stopped`.
- `-claim <state>` presses saying whose a bank's accounts are to a state once the books' Accounts is in (`ClaimLaunch`), on the first run's throwaway household through the stand-in: `sheet` (asking allowed, a bank connected, and whose its accounts are asked next in the same sheet), `refused` (a ledger name the books cannot keep saved there), `banner` (left for later: Accounts' line), `found` (a bank connected while hearth may not ask, then asking allowed, so the books open again to find its accounts nobody's) and `claimed`; `-keys <state>` presses Settings' Plaid account to `form`, `refused` (keys the engine refuses) or `saved` (the stand-in's invented keys), as on `-firstRun books:unkeyed -startScreen settings:banks`.
- `-signInProblem rejected|throttled|mustChangePassword|savedSignInFailed` has the sign-in screen say that refusal, whatever the engine said.
- `-firstRun <step>` opens the first run at that step, pressed through as a person would with invented names and keys, on the sample's throwaway household (`hearth demo --bridge --from-zero`), never a folder of this Mac's, with what it remembers and the founder's sign-in kept for that run alone: `welcome`, `household`, `partner` (a partner added, seen from the household step again), `banks` or `saved` (keys saved); with the founder's invented banks connected as it is founded (`hearth demo --bridge --from-zero --connected`) and a partner added, `connected` (the banks step listing them), `whose`, `categories`, `ready` and `books` (through the closing step into the books, where `-startScreen` then applies); with its keys skipped, `books:unkeyed`; with none connected, `whose:none`, `categories:none` and `ready:none`; or a refusal of the engine's, `household:name`, `household:username`, `household:password`, `partner:taken`, `banks:malformed`, `whose:name` (a name too long), `whose:malformed` (a ledger name the books cannot keep) or `whose:twice` (two accounts kept at one ledger name).
- `-windowSize <width>x<height>` draws the window at that size, such as `1000x560` for the smallest the window allows, and holds it there, as a screen too small for it to grow would; the size is that run's alone and is not saved.
- `-firstReview YES` opens the sample as a first import leaves it: two years, over a thousand rows, none reviewed (`hearth demo --first-review`).
- `-sampleAsOf YYYY-MM-DD` opens the sample as it stood on that day (`hearth demo --as-of`).
- `-sampleAs <username>` opens the sample as another of its members (`hearth demo --as`), such as a joint account's other owner.
- `-askAboutLedger NO` leaves out the question an admin is asked once after signing in, as the UI tests about anything else do.
- `-ledgerFile <path>` is the ledger the open panel would ask for, so bringing one in can be looked at, and tested, without the panel.
- `-ledgerSheet <step>` opens the books with the ledger's sheet on that step, each reached through the engine with the file `-ledgerFile` names: `question`, `check` (what the file holds, or its refusal), `confirm`, `bringingIn` (the progress, drawn without starting an import), `waiting` (on a ledger someone else is bringing in, drawn without one), `refused` (an import's refusal), `booksFailed` (a ledger in whose books could not be worked out, drawn without one), `bringIn` and `assign` (checked, confirmed and brought in for real, then whose its accounts are), `matching` (brought in for real, every account said to be the importer's, then matching), and `done` (the same, every account matched as the ledger proposes, then what is matched).
  For example, `HEARTH_DATA_DIR=$HEARTH_FIXTURE_LEDGER_DATA_DIR HEARTH_SIGN_IN_PASSWORD=$HEARTH_FIXTURE_PASSWORD "$APP" -openBooks own -signInAs avery -ledgerSheet check -ledgerFile "$HEARTH_FIXTURE_LEDGER" -windowSize 1000x560`.
  The sample is drawn back from the day it is opened, so what waits in its Review changes from day to day; the UI tests that work Review pin it this way.
- `-signInAs <username>` hands the engine that member with the password in `HEARTH_SIGN_IN_PASSWORD`, in place of the Keychain, which it leaves alone.
- `-appearance light|dark` draws the app that way whatever the Mac is set to, to look at each screen both ways.
- `-reviewState <step>[,<step>...]` opens Review in a state, each step in turn, as a person would reach it: `search:<words>`, `accounts`, `sheet`, `split`, `note:<words>`, `entry`, `history`, `help`, `list`, `hidden` (the queue folded away), `rail` (the queue shown or hidden, as its key does), `find:<words>` (a merchant found, as Command-F and typing do), `changed:<payee>` (the row of that payee a joint owner decided, booked as they booked it from a screen shown before they did, which the engine answers as changed), `decide:<n>` (the rows in front accepted as suggested), `group` (the group in front accepted), `leave:<note>`, `skip`, `end` (every row skipped for later, so the end shows what is left), and `refusal:<category or words>` (chosen as a person would, the engine saying why not); `-reviewNotice <words>` says a notice as a decision would; `-reviewNotHeld YES` draws one invented row Review cannot hold beside what the engine says, as the sample's own ledger holds none.
- `-statementsPeriod <year>`, `-statementsValuation cost` and `-statementsColumns quarter|year` open Reports so chosen.
- `-clickThrough <figure>` clicks a figure once its screen is in, through the very call its click makes (`DebugClick`), so a snapshot shows where it leads: `netWorth` (Home's net worth, where it opens a balance sheet), `summaryNetWorth` (the Summary's), `cell:<row>:<column>` (an income statement cell, its column counted from 0) `balance:<account>` (an account's end figure on the balance sheet) or `editCategory:<category>` (Spending's Edit Category, by label, which opens it on Categories).
- `-snapshot <path>` draws the window to a PNG at `path` once nothing on it is still working out the books, and quits (`Snapshot`): the window of an app that is not active, which a snapshot's app never is (macOS gives the front only to an app a person or Launch Services brings forward, and a snapshot never takes it from whoever is at the Mac), except that every chosen row and every material is drawn as the front window draws it, since the grey a window behind another chooses a row with is composited by the window server and draws as solid black or white; what a row's own content says, such as its words' weight, is as the inactive window draws it; the sidebar, and a popover over the window where it stands; another window, such as Settings, is written beside it as `<path>-settings.png`.
  `-snapshotAfter <seconds>` is the longest it waits, 60 unless said.
  `-snapshotMenus YES` writes the menu bar beside it too, every item as titled, as `<path>-menus.txt`; what AppKit adds only as a menu opens, such as Enter Full Screen, is not in it.
  `apple/scripts/snapshots.sh <out-dir> <Hearth.app>` draws every state `docs/experience.md` audits, at 1200x760 and 1000x640, light and dark, each a launch of its own executable run directly (never `open`, which can start another copy known by the same bundle id), with the sidebar at its own width, so a copy of the app someone is using is never touched; it refuses to write into the repository.

A Mac must allow UI automation for that last one (`automationmodetool enable-automationmode-without-authentication`, which asks for an administrator's password); CI runs it on every push.
There the UI tests are dealt among four Macs side by side, each building the app itself (`apple-ui` in `.github/workflows/ci.yml`): every shard enumerates the same tests through `xcodebuild -enumerate-tests` and deals them by their usual seconds (`apple/scripts/ui-test-shards.py`, `ui-test-durations.txt`), and the `apple` job passes only when every shard did and each test enumerated ran on exactly one, printing a fresh table of seconds to refresh the durations from.
A test missing from the durations counts as the median, so adding one needs nothing more.
Each shard is watched (`apple/scripts/ui-tests.sh`): a stall of 20 seconds is sampled once, beside a probe of the window server that is not Hearth (`window-server-probe.swift`); three minutes without progress stops it, failing either as the runner's window server, which `rerun-environmental.yml` runs once more on a fresh runner, or as an app hang, never run again; and what the machine was doing is kept as the shard's `apple-evidence-<shard>-<attempt>` artifact (`hang-evidence.sh`).
What fetches over the network on CI is tried again, waiting longer each time (`apple/scripts/retry.sh`); a test never is.

If `xcodebuild` says it needs Xcode, point it at one: `export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer`.

## Sharp edges

- The engine's code is signed in the cache, not by Xcode: an app's signature seals its resources but does not sign code it finds there.
  A build signed for this Mac only ("-") leaves the hardened runtime off the engine, since that runtime refuses to load code signed by no team.
- Python runs with `-I` and `-B`: isolated from everything on the Mac it runs on, and writing no bytecode into a sealed bundle.
  Bytecode is compiled at build time with `unchecked-hash`, so Python never compares it with a source file's date.
- The Keychain item is the file-based login keychain's, which needs no provisioning; macOS asks the person before an app with another signature reads it, so a build signed for this Mac only ("-") may be asked about after every rebuild.
- The app's engine opens a household's databases in place and brings them up to the schema of the hearth it carries, as `hearth serve` of that version would.
  It reads no `HEARTH_LEDGER`: a household that inherits a ledger is shown from hearth's own books until the app learns to import one.
- The fixture household's bank keys were sealed under a vault key its builder kept in memory, so a sync of it in the end-to-end test finds no key in the Keychain and says so; that test is how the app's words for a Keychain that cannot give the keys are checked.
  The sample's sync, against the stand-in for Plaid, is how a sync that works is checked.
- A new screen is a new entry in `hearth.native.doorway.SCREENS`, a type in `HearthKit` that decodes it, and an example in `tests/native/fixtures` that both sides' tests read.
- What a screen is asked with, or a decision made on, travels as `Given`: text, whole numbers, and the rows a decision showed; the engine reads it strictly and answers anything it does not take as missing (`docs/native.md`).
- The start screen is the window's content, not a sheet: a modal sheet would keep the app from quitting until it was answered.
- Every screen, with whatever it opens beside it, fits the smallest window, 1000 by 560 points of content: the sidebar's narrowest, a list's narrowest fit (`Fit.narrowest` in Investments, `JournalFit.narrowest` in the journal) and an inspector's ideal width together must stay under it.
  An inspector opened wider than what is left takes the difference from the sidebar, which is then cut at its leading edge.
  Narrower than its widest, each list moves a column under its rows' names rather than cut anything.
  A list beside an inspector asks for no least width of its own: the inspector's split view adds the inspector's least width to the list's, and to the sidebar's width that the list runs under, and a window that cannot grow, on a small screen, then lays its content out wider than itself and centres it over both edges (Investments once asked for 1216 points).
  `-windowSize` holds the window at its size, as such a screen does, so this shows on any Mac.
- A background reaches into the safe area unless told not to, and on the Mac that runs under the sidebar's glass, which then takes its colour; the sample's banner keeps to its own bounds.
- A list is first drawn with at most a page of rows, and the rest follow on the next update (`FirstFill`).
  AppKit measures a table's rows 200 at a time, and a table filled with more than that on its first update re-enters its own measuring, which it logs as "a reentrant operation in its NSTableView delegate" and means to make an assert.
- Beancount is GPL-2.0-only, so the app is for private use and is shared together with its source.
