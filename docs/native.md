# The native app's doorway

The Mac app (`apple/`) shows hearth's figures in native screens.
It computes nothing itself: it starts hearth as a process of its own and asks it for each screen.
`hearth.native` is that doorway, and this document records how it works and what it must never become.

## The wire

`hearth bridge` answers over its standard input and output, one JSON object a line (`hearth.native.stdio`).
Every request carries a number and exactly one of `sign_in`, `sign_out`, `ask`, `act` or `found`; its reply carries the same number.

```
-> {"id": 1, "ask": "overview"}
<- {"id": 1, "answer": {"state": "signed_out"}}
-> {"id": 2, "sign_in": {"username": "avery", "password": "..."}}
<- {"id": 2, "outcome": "signed_in"}
-> {"id": 3, "ask": "overview"}
<- {"id": 3, "answer": {"state": "ready", "net_worth": {"value": "162711.83", ...}, ...}}
-> {"id": 4, "ask": "transactions", "with": {"account": "h1LQ...", "limit": 50}}
<- {"id": 4, "answer": {"state": "ready", "total": 412, "entries": [...], ...}}
-> {"id": 5, "act": "sync"}
<- {"id": 5, "outcome": "started"}
-> {"id": 6, "ask": "banks"}
<- {"id": 6, "answer": {"state": "ready", "asking": ["read"], "running": true, ...}}
-> {"id": 7, "act": "accept_group", "with": {"group": "Food and drink: groceries", "rows": {"7a1c9e04b2": "Expenses:FoodAndDrink:Groceries"}}}
<- {"id": 7, "outcome": "accepted", "ruling": "K4WZQ7HD2MXVNA3B", "rows": 1, "changed": 0}
-> {"id": 8, "sign_out": true}
<- {"id": 8, "outcome": "signed_out"}
```

- An ask may carry `with`, a JSON object of what narrows it, and an act a `with` of what it is done to; nothing else may.
  A `with` that is not an object, or one beside `sign_in` or `sign_out`, makes the line a bad request.
- An `ask` shows something; an `act` asks hearth to do something (see "Asking hearth to do something").

- There is no socket and no port.
  The only thing that can ask is the process that started the bridge, and the bridge ends when that process closes its end, which the system does for it if it dies.
- A line that is not a request is answered `{"id": null, "error": "bad request"}` and the bridge carries on.
  The refusal never repeats the line, which may hold a password.
  An object anywhere in a line that names a key twice makes it not a request, rather than one whose last word wins unseen.
- A request that stops on an error hearth did not expect is answered as failed, an ask `{"state": "failed", "summary": ...}` in words of hearth's own and anything else `"outcome": "failed"`, and the bridge carries on; the error is noted in `hearth.log` by its kind and what was asked, never its words (`hearth.native.stdio`).
- Nothing but replies is written to standard output; anything said for a person goes to standard error.
- `hearth bridge` reads the household in the data directory (`HEARTH_DATA_DIR`, or `~/.local/share/hearth`), and refuses to start where there is none rather than make an empty one.
  A data directory holds a household when its app database holds a member (`db.holds_household`): no database, an empty one, or one nobody was ever added to is none, as nobody could sign in to it.
  It recomputes as `hearth serve` does: at start-up, every morning, and whenever another process changes what the books are computed from.
- `hearth bridge --found` is the opposite: it starts only where no household is and nothing is in the way of founding one, and founds one over the wire (see "Founding a household").
  So at most one of the two starts on any data directory, and the other exits with a sentence on standard error and nothing on standard output.
- `hearth bridge --which` starts neither and says, on one line of standard output with exit 0, which the data directory needs: `found`, `sign-in`, or `refused` and why, `not_ours` (another user owns it), `not_empty` (it holds hearth data but no household), `newer`, `not_household` or `no_key` (`hearth.datadir.start_for`).
  It reads nothing of a household but whether it has a member and its key; the app asks it before every start, and starts what it says (`apple/README.md`).
  It writes nothing at all, not a byte and not a file: SQLite opening the database, even read only, may make its shared-memory file, write its log back and delete it, or roll back a transaction a crash left undone.
  So it reads the database file as it stands, `immutable` (`db.as_it_stands`), which ignores the write-ahead log, and goes by it wherever a member is in that file.
  Only a folder whose file holds no member, one nobody has used or one founded a moment ago, is read from a copy, which it recovers as the next start would recover the database (`db.snapshot`), made again until no file changed while it was copied, so a founder writing its log back meanwhile is never read half before and half after: the copy is in a folder its owner alone may open, 0700, removed on every way out, an error included, and a household's finances are never copied.
  What it says is a forecast, and the start it names is the authority: that start decides again from the database it opens itself, log and all.
  A forecast the log has made stale, or a folder another process changed meanwhile, fails closed, in words, never founding over a household and never losing one: founding asks in its own transaction that nobody is a member (`auth.found_household`), and answers as over a household another founded; a bridge over a household it finds with no member exits with "there is no household", and one with no key answers `no_key` (`tests/native/test_datadir.py`).
- Every start that opens a household keeps its folder its owner's alone: the folder 0700, and the app database, the feed, their log files, the signing key, the books file and the log 0600 (`hearth.datadir.keep_private`, from `hearth.runlog.configure`).
  A database is made 0600 from the start, and SQLite makes its files beside it alike.
  Any that are looser, as a household before this kept them, where only the folder kept others out, are tightened at the next start, and `hearth.log` says how many, never where; a folder or a file another user owns is refused in words and left as it is.
- `hearth demo --bridge` is the same bridge over the invented household, already signed in as its first member with that member's password. The app's sample runs it.
  Every connection of that household is to hearth's stand-in for Plaid (`hearth.plaid.fake`), so nothing it syncs reaches Plaid or a bank.
- `hearth demo --bridge --from-zero` is a founding bridge over a throwaway directory where no household is yet, with the stand-in's invented banks to connect and its own `demo` environment for a Plaid account: the app's whole first run, founding included, against invented data.
  With `--connected`, once the household is founded and before its bridge opens, the founder's invented banks are connected through the stand-in as a member connects one (`demo.connect_founder`): their own Plaid account's keys sealed, then Link for each bank (`Connector.finish_link`), whose first sync brings its history in, whose each account is left unsaid; so the steps after the banks can be tried without connecting one.
  With `--dir DIR`, an empty directory, the household is founded there rather than in one of the demo's own, so `hearth demo --link --dir DIR` can connect an invented bank to it as `hearth link` does for a real household (see "Connecting a bank from the app").
- Both write what they ask of Plaid to `hearth.log` in their data directory, as `hearth serve` does (`docs/connections.md`).

## Signing in

A bridge starts signed out, and hearth, not the app, decides who is asking (`hearth.native.bridge`).

- Until a member signs in, every ask is answered `{"state": "signed_out"}`, whatever it names, so an app that has not said who is asking learns nothing about the household, not even which screens there are.
- `sign_in` goes through `hearth.auth.sign_in`, the pages' own sign-in, with its throttling; the app's failures are counted as coming from one client, `native app`.
  Its `outcome` is one of:

  | Outcome | Meaning |
  |---|---|
  | `signed_in` | The member is signed in; asks are answered with their view. |
  | `rejected` | The username or the password is wrong. Which of the two is never said. |
  | `throttled` | Too many recent failures for this username, or from the app. |
  | `must_change_password` | The password is a one-time password. It is changed in hearth's web pages first; the bridge stays signed out. |

- Any `sign_in` signs out whoever was signed in first, whatever its outcome.
- A signed-in bridge holds a session as a page does (`hearth.sessions`) and checks it on every ask.
  A password reset or change that signs the member out everywhere, or a session that has run its course, signs the app out too: its asks are answered `signed_out` again.
- The session is revoked when the app sends `sign_out` or closes its end.
- The password is used once, to sign in, and is never kept, logged or written by the bridge.

The app keeps a member's username and password in the login keychain, one generic password item per household under the service `Hearth` with the data directory as its account (`HearthKit.Keychain`), and hands them to a new engine on every launch, so the engine checks them every time.
If the engine refuses them they are forgotten and the member is asked again; "Sign Out" forgets them too.

## Founding a household

A new person has no household and no terminal, so the app founds one through the engine, never by writing anything itself (`hearth.native.founding`).

- The app starts `hearth bridge --found`, approved as any bridge is by `--approve-plaid`, only where `--which` says `found`: the folder is absent, empty, or holds no more than an interrupted founding leaves; anywhere else it refuses to start.
  What an interrupted founding leaves is exactly: the folder, and in it at most the app database with SQLite's own `-wal`, `-shm` and `-journal` beside it, holding nothing at all, or exactly this hearth's schema with no row but the household's key, as any start that opens a database leaves one before anybody is added (`hearth.datadir.foundable`, `db.unused`).
  It is judged by what the files hold, not their names alone, and the database by its whole schema, every table, column, index, view and trigger compared with the one this hearth's migrations make afresh in memory (`db.schema`), its version, and SQLite's own checks of its pages and references.
  Anything else is somebody's hearth data, which a founder must never inherit: a feed, a signing key, a ledger base, any file hearth does not know, a row in any other table (credentials, a vault's identity, anything), an older schema, or anything a schema could carry that this one does not make, such as a trigger that adds a member of its writer's choosing as the founder is added.
  It is refused, "This folder already holds hearth data but no household. Choose an empty folder.", and nothing is touched; an older database is never brought up to date to found in.
- Until it founds, it answers exactly as a bridge nobody has signed in to: every ask `{"state": "signed_out"}`, every act `signed_out`, and a `sign_in` `rejected`, as nobody is a member to sign in as.
  It writes nothing at all meanwhile, not even the data directory: a founding bridge closed before it founds leaves the Mac as it was.
- It takes one request more than a bridge, `found`, with exactly three texts:

  ```
  -> {"id": 1, "found": {"name": "Avery Quill", "username": "avery", "password": "..."}}
  <- {"id": 1, "outcome": "signed_in"}
  ```

  Founding is `auth.found_household`, which writes the founder as the household's first member and an admin with the password they chose, not a one-time one, through the very function `hearth add-member` and `/admin/members` write a member and its audit record with; then `auth.sign_in` signs them in exactly as `sign_in` does, its session a page's.
  From then on the bridge is a bridge over the household, as if started without `--found`.
- The rules are every way in's: a username of 2 to 32 characters, lower-case letters, digits, `-` and `_`, starting with a letter, taken less spaces at either end and in lower case (`members.check_username`); a name of 1 to 64 characters (`members.check_display_name`); and a password of 12 to 256 characters (`passwords.check_acceptable`), the rule every password is held to, the pages' change of password included; `hearth add-member` gives a one-time password, which meets it, instead of taking one.
  A password is taken as it is sent, never Unicode-normalised, as everywhere in hearth: one typed with a composed é and one with e and a combining accent are different passwords, and its length is counted in code points.
- What it is told:

  | Outcome | Meaning |
  |---|---|
  | `signed_in` | The household is founded and the founder signed in. |
  | `throttled` | The household is founded, but the throttle kept the founder from signing in: they sign in, as to any household. |
  | `refused` | Nothing was written, for the reason in `refused`: `{"why", "said"}`, the engine's word and a sentence in the app's words. `why` is `household` (one is there already, whoever founded it), `username`, `name` or `password`, with the rule broken; `not_empty`, the folder came to hold hearth data that is no household since the bridge started; or `not_ours`, it belongs to another user of the Mac. |

  Every other bridge, signed in or not, tells `found` `refused` with `household`, and writes nothing: a bridge is only ever over a household.
- Founding is whole or nothing.
  The one write that makes a data directory a household's is one transaction (`auth.found_household`) that asks that no member exists, that the database is one nobody has used and that nothing is beside it, then lays the whole schema, gives the household a key of its own in place of any there, and adds the founder with the audit record of it.
  The key is new whatever was there, so nobody who could write in the folder before it was founded knows the key every token is told through (`hearth.told`).
  Everything written before it, the data directory (0700) and the app database (0600) with no more than its header, leaves a directory with no member, which holds no household, so the next `--found` takes it up; everything after it is the household's own: its signing key, made new whatever is there and written whole beside its place, then its feed and its log, which any start writes, so a bridge signs the founder in with the password they chose.
  So a crash at any write leaves either no household or a whole one, and never anything a recompute fails on (`tests/native/test_founding.py` copies the directory before every statement founding sends and starts each copy again).
- Of two bridges founding one directory at once, SQLite's own lock on that transaction lets exactly one add its founder; the other is told `refused`, `household`, and is from then on a bridge over that household, which its person signs in to.
  It is told `household` whenever it looks, never `not_empty`: the other's log and shared memory, which come and go as it opens and closes its database, are nothing in the way when gone (`datadir.alone`, `datadir.keep_private`), and the copy it reads is of one moment, never half from before the other wrote its log back and half after (`db.snapshot`).
- The password is used once to make the founder and once to sign them in, and is never kept, logged, written to an argument or a variable of the environment, or told back; a line holding one that is no request is refused without repeating it, and an error nobody expected while founding is answered `failed` and logged by its kind alone, as every request's is.
- Before founding nothing about any household is told, as there is none to tell of; after it, the founder is answered as any member signed in.

## Asking hearth to do something

An `act` names an action, and may carry `with`, what it is done to.
Its reply carries one `outcome` (`hearth.native.common.Acted`).
A review decision's reply also carries `ruling`, the decision an Undo would take back (null when nothing was recorded), `rows`, how many rows it decided or took back, and `changed`, how many of the rows it was shown it left waiting because they changed since.
Every outcome is in `tests/native/fixtures/acted.json`, and a decision's reply in `decided.json`, which both sides' tests read.

### Numbers the app is never told

Rulings, leaves and the newest ruling on a row or an entry (its `version`) are numbered in one sequence for the whole household.
Told as they are, a member who makes a decision and reads its number could count how many decisions everyone else made in between, on accounts they cannot see included.
So every such number, wherever the doorway or a page tells it, is told as a token (`hearth.told`): `ruling` in a reply and in a history, `leave`, a sitting's `starts` and its steps, and `version`.
A token is the first 16 characters of base32(HMAC-SHA256(key, kind | member | number | moment)), the moment being when the ruling or leave was recorded.
It reads differently to each member and for each kind, and says nothing of order or count.
The key is 32 random bytes made once for the household by the migration that adds `household_key`, read only by `hearth.told`, and never in any answer, page, log, export or `books.beancount`.
That migration is one a hearth from before it does not know, so such a hearth refuses the household (`db.Newer`).

What the app sends back is never decoded.
The engine resolves a token against only what the act could name, telling each candidate again and comparing in constant time: for `undo` and `undo_leave`, the viewer's own rulings or leaves; for `version`, the entry's version now, so a stale or forged one is `changed`; for a sitting, the viewer's own newest of each, a token that names none of them beginning an empty sitting.
The moment is bound in because a household restored from an older backup keeps its key and gives what it records next the numbers it lost: a token held from before names nothing then, even once a new ruling has taken its number.
A version is told only to a viewer who may change the row or entry now: one a joint owner moved wholly onto an account of their own is told none, as what that owner does to it then moves its version and the viewer's history rightly tells them nothing of it (`ReviewDesk.may_change`); the desk keeps such a viewer's version at the newest change their history tells them.
The app holds every token as an opaque string, and sorts nothing by one: the engine sends lists in their order.
A household whose key is missing is refused whole, never given a new one, which would read every token anyone holds as nothing: every command says so (`db.KeyMissing`), the bridge answers every request `no_key` with what to do, and a page says it in words.

These two outcomes are any action's:

| Outcome | Meaning |
|---|---|
| `missing` | There is no such action, it was given something it does not take, or what it names is not on the viewer's desk. The three are one answer. |
| `signed_out` | Nobody is signed in; nothing is done, and nothing is said of what could be. |

### Syncing

`sync` brings the household's connections up to date now, and takes nothing.

| Outcome | Meaning |
|---|---|
| `started` | A sync started, in the background; the `banks` screen follows it. |
| `running` | A sync was already running, and what it brings is what was asked for; none was started. |
| `not_allowed` | The bridge was started approved for nothing a sync asks of Plaid. |

- A sync is the one every sync is: `hearth.refresh.sync_then_recompute`, run by the bridge's `Refresher`, one at a time, so the books always take in what it fetched.
- The bridge syncs on its own too, exactly as `hearth serve` does: at start-up and every morning, when it was started approved for something a sync asks.
- What it may ask of Plaid is decided when it starts, never on the wire: `hearth bridge --approve-plaid OPERATION`, once for each of `read`, `holdings` and `activity` (`hearth.plaid.approval`), and the same for `hearth demo --bridge`.
  `link` and `remove` cannot be approved for a bridge at all: a bank is connected by `hearth link`, a process of its own for one click (see "Connecting a bank from the app").
- The bridge also takes up, through the same `Refresher`, a connection another process recorded without syncing it, as `hearth link` does (`Refresher.take_up`), when it is approved to read.
  The Plaid client enforces the approval itself, as it does for every run of hearth.
- The app starts the bridge approved for exactly the switches the person turned on in its Settings, and starts it again when one changes (`HearthKit.Consent`, `apple/README.md`).

### The household itself

Three actions act on the household itself, beside founding it (`hearth.native.household`), each through the call the web pages make for it, so the two ways in are one.
None asks anything of Plaid, so none needs the bridge approved for anything; `claim_accounts` alone changes what the books are computed from, so it alone recomputes them, behind the app.

| Action | Takes | Does |
|---|---|---|
| `add_member` | `name`, `username` | Adds a member by name, for an admin alone, as `/admin/members` adds one (`Disclosure.add_member`, `auth.create_member`), so that an account may be theirs and the viewer's, Joint. |
| `plaid_keys` | `client_id`, `secret`, `environment`, and optionally `scope`, `allowance`, `used_elsewhere` | Seals a Plaid account's client id and secret in the vault, as `/connect/credentials` does, through the same `Connector.save_credentials`: the viewer's own account, or with `scope` `household` the household's, for an admin alone. |
| `claim_accounts` | `accounts`: each `{"id", "owners", "name"}`, and `ledger` if the member gives one | Says whose each of the viewer's own connected accounts named is, and what the household calls it, all at once or none, as `/connect/map` does, through the same `Connector.confirm`: each becomes a new account of the household's, claimed through `accounts.claim_all`, owned by the viewer and whoever else the choice names, and every Plaid account filed into it, in one transaction. |

- A member added is given a one-time password that is let go at once: it is in no reply, no screen, no log and no file in the clear, so nobody, the admin who added them included, can sign in as them.
  A bridge never signs in with a one-time password anyway (`must_change_password`).
  Until the second-member work gives them a way in, they are a member to own accounts with, alone or jointly, named on Joint accounts and offered as an owner wherever owners are chosen, and nothing else: they review nothing, connect nothing and see nothing, as they cannot sign in.
  The one way a password reaches them is an admin's reset in the web pages (`/admin/members`, `auth.reset_password`), which tells it to that admin once, is audited, and is what the second-member work will offer in the app.
- `scope` is `own` unless said; `allowance`, the connections the Plaid account allows, is 10 unless said, and `used_elsewhere`, those it spends outside hearth, 0, each a whole number; `environment` is one of those the `plaid` screen offers.
  Keys are read straight into `Secret`, stripped as the web form strips them, and checked in shape alone: each 1 to 128 printable ASCII characters with no space (`Refusal.KEYS_MALFORMED`).
  Whether Plaid knows them is learned only at the first call made with them, which needs that call approved; saving them makes none.
  They are never told back, logged or put in an error: the vault seals them under the Keychain's master key, bound to their set (`docs/vault.md`).
- `claim_accounts` names each account by the `id` the `whose` screen gives it, its `owners` by the `key` of one of the choices `whose` offered it, and its `name` as the household will call it, empty for the one proposed, and, if the member gives one, its `ledger` name, where the books keep it, else the one `whose` proposed.
  A choice's key is a token of the viewer's own (`hearth.told`), never a member's number: a key told to another member, or one from before a member was added, names nobody and is refused `changed`.
  Where the books keep the account is held to the mapping page's one rule, no second one (`Connector.confirm`, `mapping.check_new`, `names.check_named`): a ledger name the books cannot keep is refused for that account in the page's words, and nothing is written for any.
  A name in use is refused `in_use`, one answer whether the account in the way is at the name, under it or above it, and whoever owns it: the residue `docs/privacy-boundary.md` accepts for the page, and no more.
  The proposal itself tells nothing, as it is made from the accounts the viewer may see alone, so it can meet one they cannot and be refused like any typed name; the member then gives another.
  Owners said once are never said again; there is no way to change them here, as there is none anywhere.
  The claim and every account's filing are one transaction, so a failure of any of them, a crash or a database busy included, leaves nothing, never an account owned that nothing feeds, and the next try lands on the same names.
  Filing a connection's account is not in the audit log, here or on `/connect/map`: an admin reads the whole log, and a line there would tell one who shares nothing with its owners that the account exists (`docs/privacy-boundary.md`).

| Outcome | Meaning |
|---|---|
| `added` | The member is added; nobody can sign in as them yet, which `said` tells the admin in the app's words, with the one way a password reaches them. |
| `saved` | The keys are sealed; the `plaid` screen says what may be shown of the account. |
| `claimed` | Whose each account named is, and what it is called, is said; the books are recomputed behind the app. |
| `refused` | Nothing was written, for the reason in `refused`, `{"why", "said"}`. For `add_member`, `why` is `username`, `name` or `taken`; for `plaid_keys`, `incomplete` (a key of blanks), `malformed`, `not_understood` (an environment not offered, or an allowance outside 1 to 1,000) or `in_use` (the account has connections, so its client id and environment stay as they are); for `claim_accounts`, `not_ready` (the books are still being worked out), `set` (an account's owners were said already), `changed` (a choice names nobody, or what was offered changed since) or `name` (a name too long, or one the books cannot hold); or, for the ledger name of one account, the mapping page's own word for what is wrong with it, `in_use`, `malformed`, `under_assets`, `under_liabilities`, `missing`, `twice`, `unseen`, `mixed` or `reads_like`, in the page's words (`household.LEDGER_REFUSALS`). A refusal about some accounts of several, `name` or a ledger name's, says which, `accounts`, every one given that it is true of, by the `id` `whose` gave it, so two given one ledger name are both named. |
| `missing` | Given something the act does not take, or, for `add_member` and the household's keys, asked by anyone but an admin; for `claim_accounts`, an account that is not one of the viewer's own connected accounts. |

These outcomes, and every `why`, are listed in `tests/native/fixtures/first_run.json` with example replies, apart from `acted.json`, which lists what the app already decodes.

### Reviewing

Every other action is one of the signed-in member's review decisions (`hearth.native.review.DECISIONS`), made through their own desk (`Disclosure.review_desk`) with the calls the review pages make (`docs/review.md`).
Each is bound to what the app showed, as a page's form is: an accept to the account each row proposed then, every other decision to what each row said then (`says`, from the review screens).
A decision that recorded or took back a ruling starts a recompute in the background, as a page's does.

| Action | Takes | Does |
|---|---|---|
| `accept` | `row`, `shown` | Accepts one row as suggested, while it still proposes `shown` (`ReviewDesk.accept`). |
| `accept_group` | `group`, `rows`, `whose` | Accepts the rows shown of a group that is one decision, each as the account it was shown with (`ReviewDesk.accept_group`), on the desk of the choice of whose money the queue was shown under (`whose`, "Whose money"). |
| `book` | `row`, `says`, and `category` or `account` | Books one row against a category or another account by its full name, or one of the viewer's own accounts by its id (`ReviewDesk.book_shown`). |
| `exclude` | `row`, `says` | Rules one row not a transaction (`ReviewDesk.reject_shown`). |
| `move_group` | `title`, `rows`, and `category` or `account` | Answers one group of "Where did it go?": every row shown onto one of the viewer's own accounts hearth does not see, or a category (`ReviewDesk.move_group`). |
| `move_row` | `row`, `says`, and `category` or `account` | Answers one such row on its own (`ReviewDesk.answer_shown`). |
| `undo` | `ruling` | Takes back one of the viewer's own decisions, withdrawing exactly it (`ReviewDesk.undo`), named by the token the viewer was told of it. |
| `leave` | `row`, `says`, and optionally `note` | Leaves one joint row for its other owners, with a note of the leave's own, deciding nothing (`ReviewDesk.leave`, `docs/review.md`, "Leaving a row for the other owner"); nothing is recomputed. |
| `undo_leave` | `leave` | Takes back one of the viewer's own leaves (`ReviewDesk.undo_leave`), named by the token the viewer was told of it. |

`rows` is an object of review ids to what each showed, `ruling` a whole number, and everything else text.
What a decision says:

| Outcome | Meaning |
|---|---|
| `accepted` | Every row shown was accepted as suggested. |
| `booked` | Saved under the category chosen. |
| `moved` | Moved to the account of the viewer's own they chose. |
| `excluded` | Not a transaction: it books nothing. |
| `undone` | Taken back; its rows are as they were before it, waiting again unless an earlier decision still holds. |
| `changed` | Some of what was shown changed since, and was left waiting; the rest, if any, was decided. |
| `not_one_decision` | The group is not one kind of transaction, so it is not accepted all at once. |
| `unanswered` | A row of the group has nothing suggested, or waits to be told where its money went, so an accept would apply no answer: nothing is saved (`desk.Unanswered`). Such a group is answered once, its answer given (`move_group`), never accepted. |
| `not_an_account` | The name given is not a full account name. |
| `not_yours` | A row goes only to a category or one of the viewer's own accounts; which rule an account broke is never said. |
| `banks_account` | That account's balance is its bank's, so only the bank's rows go in it. |
| `banks_row` | Its bank counts the row in the balance it reports, so it cannot be excluded. |
| `not_open` | The books hold that category, but close it before a row's day or keep it for another currency, so no row may be booked there (`desk.NotOpen`); told for `book`, `move_row` and `move_group`. |
| `left` | The row is left for its other owners, waiting for them all; `leave` is the leave, which `undo_leave` takes back. |
| `not_shared` | Nobody else reviews the row, so there is nobody to leave it for (`desk.NotShared`). |

Every answer also says how many rows the decision decided (`rows`) and how many of those shown it left waiting (`changed`); for a decision of several, `checked` counts, of those left waiting, the ones a balance check of the household's ledger held back, told only when there are any, so every row shown is answered or counted as left, with why, never silently.
The app reads an outcome it does not know as `unknown`, says it cannot tell what became of the decision, and asks for Review afresh.

A row, group or ruling that is not on the viewer's desk is `missing`, exactly like one that does not exist, and changes nothing.
There is no auto-accept, and no action accepts more than one group.

### Changing entries

Five actions change the entries of the household's own ledger, the card payments hearth booked and the entries members made by hand, make an entry or a count on an account kept by hand, and name an account hearth does not see (`hearth.native.editing`, `docs/editing.md`).
Each is one of the viewer's own entry desk's calls (`Disclosure.entry_desk`), or the naming page's (`Disclosure.namer`), with the viewer as the one who makes it; then the books are recomputed in the background.

| Action | Takes | Does |
|---|---|---|
| `amend` | `entry`, `version`, `says`, `set` | Changes one entry as it was shown: `set` holds any of `category` or `parts`, `payee`, `narration`, `note`, and where its facts are free, `date`, `amount`, `account` (one of the viewer's own, by id) or `removed` (`EntryDesk.amend`). A word set to null goes back to the original's. |
| `enter` | `account`, `date`, `amount`, `category` or `parts`, and optionally `payee`, `narration`, `note` | Makes an entry by hand on one of the viewer's accounts kept by hand, in the currency it is kept in (`EntryDesk.enter`). |
| `put_back` | `entry`, `version`, `says` | Puts one entry back as the ledger had it, or a card payment as hearth booked it; an entry made by hand, which has no original, is taken away (`EntryDesk.put_back`). |
| `count` | `account`, `date`, `balance` | Says what one of the viewer's accounts kept by hand holds at the end of a day (`EntryDesk.count`). |
| `name_account` | `kind`, `name`, `owners`, and optionally `where`, `mask`, `ledger_account` | Names an account hearth does not see, owned by the viewer alone or with those `owners` names, one of the keys the `kept` screen offers (`Namer.name`). |
| `undo` | `ruling` | Takes back one of the viewer's own changes to an entry, as it takes back a review decision. |

`parts` is 2 to 20 parts, each a `category` or an `account` id, each with an `amount` but exactly one, which is `rest`: what the others leave, worked out by the engine.
Amounts are decimal strings, in the entry's own sign, and days ISO dates.

| Outcome | Meaning |
|---|---|
| `amended` | Saved as asked; `entry` is its id. |
| `entered` | Made; `entry` is its id. |
| `put_back` | Back as the ledger or the bank had it, or taken away. |
| `counted` | The count is saved; where it and the books disagree waits in Review. |
| `named` | Named; `account` is its id. |
| `changed` | The entry changed since it was shown, here or by its other owner, so nothing was saved. |
| `refused` | Not saved, for the reason in `refused`: `{"why", "said"}`, the engine's word and a sentence in the app's words (`editing.REFUSALS`). |
| `missing` | No such entry or account on the viewer's desk, or not theirs. |

`refused.why` is one of `not_yet` (a day after today), `bank_fact`, `security`, `checked`, `count_checked` (what a count and the books disagree by would move a check), `not_yours`, `not_open` (a day the account is not open, or a category kept for another currency), `not_an_account`, `other_currency`, `not_an_amount`, `too_large`, `too_much`, `too_many_parts`, `unbookable`, `banks_account`, `not_kept` (one of the viewer's own accounts that is not kept by hand), `not_ready`, and for naming `name`, `name-too-long`, `where-too-long`, `mask` and `ledger_name`.

An entry or an account that is not on the viewer's desk is `missing`, exactly like one that does not exist, before anything else is said of it; every refusal is of the viewer's own.
An act the desk refuses records nothing.

### How categories read

Fourteen actions act on the household's categories (`hearth.native.categories`, `docs/categories.md`): eight change how they read, display alone, and never start a recompute ("Labels, groups, order and hiding"); `set_kind`, `forget_rule`, `merge_category`, `new_category`, `remove_category` and a set chosen with `start_categories` change the books, and the doorway recomputes them behind the app, as it does for an Undo of one ("Acts that change the books", "Merging", "Making a category", "Starting from a set").
Each is one of the viewer's own desk of categories' calls (`Disclosure.category_desk`).

| Action | Takes | Does |
|---|---|---|
| `label_category` | `category`, `label` | Labels a category; a null `label` reads it as its name says again. |
| `group_category` | `category`, `group` | Puts it in a group made in its section, `""` for none, or null for its guess; never in a branch. |
| `hide_category` | `category`, `hide` | Hides it when unused, or not. |
| `order_categories` | `categories` | Puts those categories in that order. |
| `new_group` | `section`, `label` | Makes a group of that section; the reply's `group` is its id. |
| `label_group` | `group`, `label` | Labels a made group, or a branch the viewer's own categories are guessed into; null reads a branch as the ledger names it again. |
| `order_groups` | `groups` | Puts those groups in that order. |
| `set_kind` | `category`, `kind` | Says what kind of money a category is, one its root takes; null, as its name says again. |
| `forget_rule` | `rule` | Forgets a rule of the viewer's own owner sets, named by the token its `forget` gave. |
| `merge_category` | `category`, `into` | Merges one category into another of the same root, both ones the viewer is told of. |
| `new_category` | `category`, `section`, and optionally `kind`, `group`, `label` | Makes a category no row need book to yet, in that section, of a kind it takes, in a group made there, labelled so: `{"category": "Expenses:Zq:Pets", "section": "spending", "group": "a73df1f988"}`. |
| `remove_category` | `category` | Removes a category a member made, while none of the viewer's own rows book to it. |
| `start_categories` | `start` | Starts the household's categories: `simple` or `detailed`, a set, or `ledger`, from the household's own ledger, which makes nothing. |
| `undo_category` | `act` | Takes back one of the viewer's own acts, whole, named by the token the viewer was told of it. |

Each saved act is `amended`, with `act`, the token `undo_category` takes; an Undo is `undone`.
A label no label may be is `refused`, `refused.why` one of `empty`, `long`, `unreadable`, `mixed`, `taken`, for a group of another section `other_section`, and for a kind its root does not take `kind` (`categories.REFUSALS`).
A merge that cannot stand is `refused` with `merge_same` (into itself, or a loop), `merge_roots`, or `merge_not_held`, one refusal for a category the books do not open and a balance the ledger checks, never told apart, as whether the books open a category may rest on another member's private rows alone.
A merge on record that the books set aside is told on its category as `merge_aside`, `{into, says}`, in the same way (`docs/categories.md`, "Merging").
A category made is `refused` with `not_a_category` for a name beancount does not read as one category, `section` for one under the other root, `exists` for one the viewer is shown already, and, for a name newly typed, `name_unseen`, `name_mixed` or `name_taken`, in `names.SAID`'s words; removing one is `refused` with `not_made` where nobody made it and `in_use` while the viewer's rows book to it; starting is `refused` with `chosen` once the household has started, `ledger` for a set beside the household's own ledger, and `no_ledger` for the ledger without one, and a set any of whose names is newly typed and refused is refused whole, by that name's reason.
Every refusal carries `said`, the sentence the app shows; the fixtures `tests/native/fixtures/category_acts.json` and `starters.json` are the replies and the screen as the app decodes them.
A category, group or act the viewer is not told of, or not theirs to take back, is `missing`, exactly like one that does not exist, and nothing is saved.

### The household's ledger

Three actions bring a household's own beancount ledger into hearth, say whose its accounts are, and match them to the viewer's connected ones, each doing exactly what `hearth import-ledger`, `hearth add-account` and `hearth match-accounts` do, through the same function (`docs/real-ledger.md`, "From the Mac app").
Each is written from the viewer's own view of the ledger (`Disclosure.ledger_desk`, `hearth.disclosure.ledger`), and neither asks anything of Plaid, so neither needs the bridge approved for anything.

| Action | Takes | Does |
|---|---|---|
| `bring_in_ledger` | `path` | Brings the ledger opened from the file at `path` in as the household's base, in the background, then recomputes the books (`hearth.native.importer`); the `ledger` screen follows it. |
| `match_accounts` | `matches` | Matches the viewer's connected accounts, each by its Plaid id to one of the ledger's accounts the `matching` screen offered it, all at once: every one is checked before any is written (`matching.confirm`); then recomputes the books in the background. |
| `assign_owners` | `owners` | Says whose each of the ledger's accounts nobody owns is, each by its name in the ledger to the usernames of its owners, all at once (`accounts.claim_all`), for an admin alone; then recomputes the books in the background. |

| Outcome | Meaning |
|---|---|
| `started` | The import started, in the background. |
| `running` | An import was already running; none was started. |
| `matched` | The account is matched as asked. |
| `refused` | The matches were refused by the same check that offered them, as something changed since they were shown, and none was written; ask `matching` again. Or an account said to be someone's was claimed since it was shown, and nothing was written; ask `ledger_owners` again. |
| `assigned` | Each account is now owned as said. |
| `failed` | It stopped on an error hearth did not expect, which is not said (`hearth.native.stdio`). |

- `path` is an absolute path, text of 1 to 1,024 characters with no NUL, as the Mac's open panel gives one; a relative one, which would be read against wherever the engine started, is `missing`.
- Bringing a ledger in, and asking what a file holds, are an admin's (`access.may_bring_in_ledger`): the base becomes every member's books, so it is a household act, as entering the household's Plaid account is.
  Anyone else is told `missing`, for the screen and the action alike.
- The app brings a ledger in once: a household that holds a base already is refused, in a sentence saying so, as is one whose bridge inherits a ledger at `HEARTH_LEDGER`.
  Every import, the app's and the command line's alike, holds the base's lock (`base.locked`, `flock`) from asking whether the household may import through naming the new base, so two at once take turns and the second is refused as it would have been later.
  `running` is told when this bridge is already bringing one in, for this member or another; whose is never said.
  Only the command line replaces a base, and only until a member rules on anything since.
- A member matches their own connections alone (`access.may_use_connection`), onto accounts they own (`access.may_feed`), with every guard the command line has.
  Each account must be one `matching` offered, or the whole act is `missing`, as a page refuses a target it did not offer.
  The one account nobody has claimed that a member may take is one the ledger itself records is that bank account (`matching.recorded`: at least as many of the connection's Plaid ids as content alone needs, five, agreeing on it, reaching the base's last month there), for an account hearth keeps for them; its claim moves onto it, a joint account's to all its owners (`access.may_carry_on`, `matching.Moving`).

## What an answer is

Every answer has a `state` (`hearth.native.doorway`):

| State | Meaning |
|---|---|
| `ready` | The screen's figures follow. |
| `loading` | The books have not been computed yet, or a slow screen is being worked out: ask again. |
| `failed` | The last recompute failed and there are no earlier books; `summary` is the one sentence anyone may read. |
| `missing` | There is no such screen, or none this viewer may see. The two are one answer. |
| `signed_out` | Nobody is signed in to the bridge (`hearth.native.bridge`). |
| `newer` | A newer hearth last opened this household, so this one opens nothing of it; `summary` says what to do, "This household was last opened by a newer Hearth. Update this copy to open it." Every act, sign-in and sign-out is told the outcome `newer` with the same `summary` (`stdio.serve_refused`, `db.Newer`). |
| `not_household` | The data folder's database is no database at all; `summary` says so, "This is not a Hearth household. Choose the folder a household is kept in.", and every act is told the outcome `not_household` (`db.NotHousehold`). |

A household either of whose databases, the app's or the feed's, a newer hearth wrote, each judged by its own migrations, is refused whole by this one, every command in words before it writes anything (`db.refuse_newer`), and the bridge tells the app so on every request rather than stop.
A file where the database should be that is no SQLite database is refused as not a household; a damaged one, whose header gives no version, is left to SQLite to refuse in its own words, never called a newer hearth's.

Money is a decimal string, never a JSON number, so nothing passes through a binary float on its way to the screen.
Days are ISO dates; moments are UTC to the second, always in the shape `2026-10-15T12:00:00Z`.
Every ready answer says what its books are: `computed_at`, `as_of`, `currency` and `recomputing`.

### What each figure leads to

Every figure on Overview, an account's page, Holdings, the four statements and Spending says what it is made of, so the app can open exactly that in one ask (`hearth.native.leads`, `docs/experience.md`, "Click-through, as a rule").
An object holding figures has `leads`, keyed by each figure's own key, written only where it has any; a lead is one of:

- `rows`: the journal rows that make the figure up.
  It names an entry of the answer's `asks`, which holds everything a `transactions` ask takes but its days, and says its days in `days`: the answer's `period` when it says none, its `against`, the `column` the figure is in (cell `i` of a row of cells is column `i`), the `usual` month item `i` of a row of them is of (the answer's `usual.months`), or days of its own.
  Asked with those days, the journal's `sum` is the figure, or the figure with its sign turned where `negated` is true (money spent, which the journal says as money out), to its currency's places where the figure is a household's (``hearth.amounts``), and its `total` is a figure that counts rows.
  An answer names each ask once, however many figures lead to it.
- `parts`: a balance, the `accounts` it adds up `on` a day, each account's `opening` and its rows from then through that day, and, for one account, `exchanged` where it is anything: what changing other money for its own gained or lost it, which no row holds (`journal.exchanged`).
- `sheet`: a net worth, the balance sheet asked with `sheet`, at its `start`, its `end` or its `change`; with `without`, the ids of accounts that sheet shows with no start, its start is what its rows of every other account held, as why net worth changed starts without an account first valued inside the period; with `group`, not its net worth but the group of its accounts by that label (`Cash`, `Investments`, `Credit`, ...), at its `start` or `end`.
- `of`: the figures in the same answer it is made of, by JSON pointer (one starting with a number counts objects up from the one the lead is in, so a repeated part leads the same wherever it is), and how: their sum, unless `by` says the `difference` of the first and the rest, a `ratio`, or their `mean`, written to its currency's places (`amounts.money`), as the usual month is of its months (`docs/spending.md`).
- `why`: none of these, and why, the one reason that is true of the figure, which its own answer already shows: `prices`, a value prices make; `shared_total`, a total another part of the household shares without its transactions; `not_known`; `opening`, what an account, a holding or a line of why net worth changed opened with, which no row is; `rounding`, what entries leave over within the tolerance beancount balances them to, and what writing a change to the cent leaves; `exchanged`, an account's balance on a day of money alone after it held money its journal could not weigh, which no row and no part makes up; `ledger`, a carried account's balance before its cut-over, its imported ledger's own figure; `difference`, what a carried account's imported ledger and its bank disagree by at its cut-over; `first_valued`, what an account first valued inside a period held at the end of that day, and what its rows before then moved in the lines, which that holds; or `failed_check`, what a balance check asserted and what the recompute it failed worked out, neither of which is in the books shown.

A lead carries nothing its answer does not already say: its days, its categories, ids of accounts the viewer may see.
Whether a figure leads to rows or to a shared total follows from what its own page already tells, so a lead never says that a part of the household exists, or has rows, where the page keeps that back (`tests/native/test_click_through.py`).
Narrowed to a `category`, the journal says each entry's `part` booked to it or beneath it and sums those, as an income statement's row adds them up.

`account` also says its `opening`: what it held before the first entry its running balance runs through, and the day it came to hold it, so its balance at the end of any day since is that and its rows from then; null wherever the running balance is not told.
It is the account's money alone, in its own currency: an account that opened holding shares opened with no money, and says 0.00 however much its shares were worth, as its days holding them lead to what prices make of them, never to it; the app says what its money stood at, never what it opened with.
Its `since` says what the running balance starts again from, where it does not run from the account's first entry: `difference`, a carried account's imported ledger at its last difference with its bank, that `difference` in it, or `count`, an account a member named at its first count; either is what the account held at the start of that day, the day's rows after it.
A carried account's difference with its bank is a row of the journal of every account but its own, under `show: "unreviewed"` with its review id, waiting as `difference`, called "Difference with the bank", so everything Review waits on is a row the journal shows; on its own page it is in the opening instead, its running balance starting from it.
What a later count and the books disagree by is one of its account's rows, and so is a pad or any entry against equity after an account's rows ("Balance adjustment" for a pad), so an account's balance always leads to its parts.
The `entry` and `kept` screens add nothing up: an entry's amounts are the entry itself, and they carry no leads.

## The screens

| Ask | Takes | Answers |
|---|---|---|
| `overview` | nothing | The household's net worth and its history (`Disclosure.household`), with whose parts it adds up (`parts`: each `name`, `yours` and `joint`), so it says when it holds another member's shared total; what it is made of, each stale price by name, the newest rows and the viewer's own name (see "Home"). |
| `accounts` | nothing | Every account the viewer may see, in groups: theirs by kind (Cash, Credit, Investments), then those hearth does not see, then others' they may see into, by whose (`Disclosure.accounts`); what their balances in the books' currency add up to (`total`), each a leaf written to the cent, and what that changed by since the month began, the sum of each account's own change, null where any is not told; and each part none of whose accounts the viewer may see (`withheld`), by name, and whether its total is in net worth, as Holdings names them. |
| `account` | `id`, `from` | One of those accounts, and the days its history covers (`Disclosure.standing`); `changes`, what its balance changed by since the end of the month before (`since_month_start`) and, asked with `from`, since the day before it (`since_from`), each its balance less its balance listed that day, leading to the two, null where its page lists no balance on that day. |
| `transactions` | `from`, `to`, `account`, `category`, `categories`, `text`, `show`, `within`, `offset`, `limit`, `merchant_of` | A window onto the journal (`Disclosure.journal`); `merchant_of`, a row on the viewer's review desk, narrows it to that row's merchant on the accounts its suggestions learn from, as its merchant's history counts them. |
| `banks` | nothing | How fresh the viewer's own connections are, the accounts each feeds, and where the bridge's syncs stand (`Disclosure.banks`). |
| `review` | `order`, `account`, `category`, `group`, `text`, `elsewhere`, `merchant_of` | The viewer's own review queue (and `not_held`, each row of their own ledger marked for review that Review does not hold, by its `date`, `payee`, `amount`, `account` and `file`, never its line, and `why`, see `docs/review.md`), counted as the desk counts it, in the order asked (`hearth.review.queue`); with `elsewhere`, the rows "Where did it go?" asks are in it, each group of them with what may answer it, and its `progress` counts them; `merchant_of` scopes it to one row's merchant. Each row says the leave it stands under, told to its reviewers alone, and what the desk would do with it (`may.leave`, `may.scope`); a row left for the viewer comes first, one they left last, and `left` counts both in words. |
| `review_row` | `id` | One row on the viewer's desk: where it stands, what it may be booked against (each category with how often the viewer booked it and whether it is open on the row's day), the rows from the same merchant before it, by `hearth.merchants`, its merchant's history from the books (`before`, with `all`, the `transactions` ask that lists every row it counts), the entry as a person reads it in a ledger (`entry`: its flag, day, payee, description and postings, and of its metadata only its `note` and `review-reason`, each line exactly as the books file writes it, by the same printer; hearth's own ids, its `source`, the ruling it was `amended` by and the `was-` words are left out, a ruling's id being one the viewer's history may rightly not tell; null where it touches an account not the viewer's), its history and the leave it stands under. |
| `review_sitting` | `since` and `since_leave`, or neither | What the viewer decided in Review since a sitting began, newest first, in words, with whether Undo still takes each back (`ReviewDesk.sitting`), and where a sitting beginning now begins (`starts`). A sitting ends when the app quits. |
| `where` | nothing | The viewer's rows whose other side hearth does not see, grouped so that one answer settles each (`hearth.review.where`). |
| `statement_summary` | `from`, `to`, `valuation` | This period against the same days a year before: headline figures, the compact income statement and why net worth changed (`Disclosure.statement_summary`). |
| `income_statement` | `from`, `to`, `columns` | The income and expense account tree, a cell per month, quarter or year, and its categories by the household's groups (`groups`) (`Disclosure.income_statement`). |
| `balance_sheet` | `from`, `to`, `valuation` | Every account at the start of the period beside its end (`Disclosure.balance_sheet`). |
| `year_by_year` | `valuation` | Every year the books hold (`Disclosure.years`). |
| `spending` | `month` | A month of spending over what the viewer's statements read, the books' own month unless told: by category, against the usual month, beside twelve months of spending and income and the money out that is not spending, with Home's spent, income and saved (`Disclosure.spending`, `docs/spending.md`). |
| `categories` | `month` | Every category the viewer's statements book to, at any time, in its section and group, with the Spending screen's figures of it over the month asked, the books' own unless told, what moved between the statement's own accounts beside them, and what hearth has learned to suggest as each, told only to the rule's owners; each section with the `root` its every category is under, which a name made there starts with; labelled, grouped, ordered and hidden as members said, with each category's history, whether a member made it (`made`) and the bank's categories the household's map sends to it (`bank`) (`Disclosure.categories`, `docs/categories.md`). |
| `starters` | nothing | How the household started its categories (`chosen`: `simple`, `detailed`, `ledger`, or null while nobody has chosen), whether it keeps its own ledger (`ledger`), and each way to start (`ways`): its `key`, `label` and `summary`, whether it is `offered` and, where it is not, why (`why_not`, the very sentence choosing it is refused with; null where it is offered), what a set makes, by `sections` and their groups, each category with its name, label and kind, and `folds`, the categories the viewer is shown that the set's map folds into its own; what the first run's "How you think about spending" and Categories' "Start from a set" draw (`Disclosure.starters`, `docs/categories.md`, "Starting from a set"). |
| `holdings` | nothing | What the investment accounts the viewer may see hold, each holding with its price, value, cost and gain, and whose positions are withheld (`Disclosure.holdings`); `allocation`, what they are worth by class of asset at market value (see "Holdings"). |
| `price_history` | `symbol` | Where one security's price comes from, and every price hearth holds of it (`Disclosure.price_history`); `lots`, each account the viewer may see a holding of it in, lot by lot: the day each was bought, its units, what one unit cost and all of it, or `known: false` where any of it was booked with no lot, as a brokerage reports it. |
| `ledger` | nothing | Where the household's own ledger stands, and the import this bridge last ran for the viewer. |
| `ledger_check` | `path` | What a ledger file holds, read where it is and written nowhere, and why it would not be brought in, if it would not. |
| `matching` | nothing | Each of the viewer's own connected accounts, and which of the imported ledger's accounts it is (`hearth.matching`). |
| `ledger_owners` | nothing | To an admin alone, each of the imported ledger's accounts nobody owns yet, by name, and every member, to say whose each is. |
| `setup` | nothing | What the household holds that the first run goes by, for the viewer alone (see "The first run"). |
| `plaid` | nothing | The Plaid accounts the viewer may connect through, as `/connect` shows them: never a key (see "The first run"). |
| `whose` | nothing | Each of the viewer's own connected accounts, whose it is if that is said, and whom it may be if not (see "The first run"). |
| `ready` | nothing | What the books hold for the viewer once they are set up: how many of the rows on their own desk have a suggestion and how many none, all waiting for them (see "The first run"). |
| `entry` | `id`, or `account` | One entry on the viewer's own desk of entries to change, as the books hold it now and as it came, what of it may change, where its parts may go, and its history; or, asked with one of the viewer's accounts kept by hand, what a new entry on it may say (`Disclosure.entry_desk`). |
| `kept` | nothing | The viewer's own accounts kept by hand, each with the currency it is kept in, who else owns it, the day it was last counted and what that count and the books disagree by while it waits in Review; the entries made by hand and counts of theirs the books set aside, with why; and how they may name an account hearth does not see. |

What an ask takes is read strictly in `hearth.native.doorway`, and anything else is answered `missing`, as a screen that is not there is:

- a key the ask does not take, or any key for an ask that takes nothing;
- `id`, `account` and `symbol` that are not text of 1 to 64 characters;
- `from` and `to` that are not real days written `YYYY-MM-DD`, or a `from` after its `to`;
- `category` that is not `Expenses` or `Income`, alone or with parts beneath it;
- `text` that is not text of 1 to 200 characters;
- `show` that is not one of the journal's (`journal.Show`);
- `offset` that is not a whole number from 0 to 1,000,000, and `limit` that is not one from 1 to 200;
- `order` that is not one of `review.queue`'s orders, and a review `category` that is not an account name or `-`, for nothing suggested;
- `categories` that is not a list of 1 to 500 names each as `category` takes them, and `within` that is not `statements` or `yours`;
- `valuation` that is not `market` or `cost`, and `columns` that is not `month`, `quarter` or `year`;
- `path` that is not an absolute path of 1 to 1,024 characters with no NUL;
- `month` that is not a real month written `YYYY-MM`.
- `whose` that is not a token, one that names none of the viewer's choices, or any `whose` given a screen that does not take it (see "Whose money").

Whether the viewer may see what an ask names is for `hearth.disclosure` to decide, never the doorway.
An account they may not see, or for `transactions` one whose transactions they may not see, is answered `missing`, exactly like an id that names nothing.
A category or words that find nothing the viewer may see find nothing, whoever else's books hold them.
No answer repeats the words or the category it was asked for, so an answer never carries what the app sent it.

### Home

The overview answers Home and the app's frame as well as Overview:

- `you` is what the viewer is called, as every page names them.
- `net_worth.made_of` is what net worth is made of, null while it is not known: `groups`, the accounts of the parts the viewer's statements read in full, grouped as their balance sheet of the day groups them, each leading to that group of the balance sheet (`sheet` with `group`); `shared`, each other part whose net worth its owners share with the viewer, one figure of no parts by its name, leading to why (`shared_total`); and `total`, what they add up to, which is net worth exactly, every figure a sum of leaves as written.
  It tells nothing Overview and Accounts do not: the groups are of accounts the viewer reads in full, and each shared total is the figure the sharing contract shows on the household page.
- `stale` names each holding behind net worth valued at a stale price, of the accounts whose holdings the viewer may see: its account, its symbol, ticker and name, its price's day and how many days old it is (`age`); exactly what `net_worth.stale_prices` counts.
- `latest` is the newest five rows of the viewer's journal, balance checks aside, each told exactly as the journal tells it (`Disclosure.latest`, on the journal's own terms, so never a row the viewer may not see), and each opens at its `position` of the journal of its own day, `date` to `date`.
  Finding them reads only the entries of accounts whose rows the viewer may see, newest first from each one's own index, merged, so it costs what the viewer's own newest rows do, never what anyone else's private rows grow to; every journal not narrowed to one account reads the same way.

### Entries

- `entry.from` is `bank`, `ledger`, `card` or `hand`; `fixed` says why its facts stay as they are, `bank` or `security`, or is null; `set_by` names the bank that set a bank's row's day, amount and words, as Accounts names the row's account's, which only the row's reviewers are asked of; null on every other entry.
- A bank's row is an entry like any other, by its review id, to whoever reviews it, reviewed or not: its day, amount and account are its bank's (`fixed: "bank"`), and `amend` and `put_back` change its booking and its words through the viewer's review desk (`ReviewDesk.amend`, `ReviewDesk.put_back`), so the app opens one editor for any row with an `entry` id and never tells the kinds apart.
- `reviewed` says whether the row is reviewed: saving a booking on one that is not reviews it.
- Every account an entry names is the viewer's own, as only an owner of every account an entry posts to may change it, and says who else owns it (`shared_with`).
- `choices.accounts` are exactly the viewer's accounts `amend` would move the entry onto (`set.account`), and `choices.parts` exactly those its booking or a part may go to besides a category, each from the desk's own check (`EntryDesk.moves`, `EntryDesk.new_parts`, `ReviewDesk.targets`), each with `shared_with`.
  So the app can say, before an entry with a `note` is moved onto an account others own, that they will see the note, and offers nothing the act would refuse.
  `shared_with` names only other owners of an account of the viewer's own, whom the viewer already knows: it is how the accounts list names a joint account's owners.
- What a count and the books disagree by is a row of its account's journal (`from: "count"`, `fixed: "count"`), unreviewed while it waits as `waiting: "difference"`, called "Difference with your count", opening in Review and in the editor by its review id; a count's own check is a balance check row, `checked: "count"`, apart from a check the books hold, `checked: "books"`, as it is a member's word, never a bank's or a statement's.
  Who counted is told only in the difference's history, to whoever may see how the account's balance came to be. So every step of an account's running balance is a row.
- `history` names who made each change, "you" for the viewer, as an entry's owners own it together; `undoable` is the viewer's own that still stands.
  `values` says what a change told whole set, each `field` (`category`, `payee`, `description`, `note`, `date`, `account`, `amount`, `excluded` or `balance`) with what it `was` and what it is `now`, null for none: a place is `{"category": …}`, `{"account": …}` for one of the viewer's own accounts today, or `{"elsewhere": true}` for any other, never named; a split is `{"parts": [...]}`, each place with its `amount` in the row's own sign, as the editor takes it; an amount is the row's own, exact in its own currency (`amounts.written`); a day is a day.
  A leave is a step too (`set: ["left"]` or `["leave taken back"]`, its `ruling` a `leave` token), with `left_for` and its note as `said`, as Review tells a leave; a count is `set: ["counted"]` with the balance it said, before and after.
  A bank's row has one too, from the rulings on record (`ReviewDesk.history`), and `review_row` gives it as well, by the rule an entry's is told by (`docs/review.md`, "A row's history").
  `standing` is what the books hold: a change taken back, or one the books set aside, stands no more.
- `transactions` gives each entry on the viewer's desk its `entry` id, and each bank's row on their review desk its review id there too, reviewed or not, beside `review`; null to everyone else.
- `account` gives `kept`, for one of the viewer's accounts kept by hand, its currency, the day it was last counted, and `waiting`, the latest difference between a count and the books that still waits in Review, as Review holds it (so an earlier one is told once a later one is placed or confirmed), its `date` and the `amount` it moved the account by, below zero where the count found less (`EntryDesk.waiting_difference`), its `amount` leading to the one row of the journal that is that difference; or null.

### Accounts

Each account says what its balance rests on, its `standing`, and every absence is its own:

| Standing | Meaning |
|---|---|
| `matches` | It agrees with the balance its bank last reported (`hearth.plaid.opening`). |
| `holdings` | It is what its brokerage last reported the account holds. |
| `checked` | It agrees with the books' own latest balance check, such as a statement's. |
| `unchecked` | It is what the books hold; nothing in them checks it against a bank. |
| `not_known` | Not known yet (`books.unanchored`); `why` is said to its owners alone. |
| `arriving` | Hearth is bringing the account in now. |
| `unseen` | Hearth does not see it (`books.unseen`), and its balance is never written. |
| `failed` | The latest recompute found it disagrees with its bank; `failed` says by how much to those `FailureNotice` tells. |
| `withheld` | Its balance is not shared with the viewer. |

The balance, its kind and its standing go with the account balances facet.
The day its data is known through (`updated`), whether that is long ago for an account a bank reports, which alone can stop arriving (`behind`, `Books.reported`), and the day its bank's balance covers (`checked`) are when its money last moved, so they go with the transactions facet.
Its bank's name is given only to the member whose connection feeds it, as is `attention`, which says that connection must be signed in to again; for an account hearth does not see, where its owner said it is.
`reconciling` says an `unchecked` account's bank's balance meets the books only by a difference nobody has confirmed yet in Review, and goes with its balance.
Each account says where the ledger keeps it (`ledger`), to its owners alone, as every ledger name is, and null to anyone else; and whether the books close it (`closed`), which goes with its balance, since a close says it holds nothing, and to anyone else it is never closed.

Each group of `accounts` also has its `tree`: its accounts as the ledger nests them, the kind's own first part of a path (`Assets`, `Liabilities`) no level of its own (`disclosure.balances.tree`).
Each place has its `name` (the household's own name for the account kept there, else the last part of its `path`), its `path` (null for an account whose ledger name the viewer is not told, which stands at the top of its group by its name), the `account` kept there by its id or null for a parent only, its `children`, and, for a parent, its `total`: what every account beneath it adds up to, its own included, with `is_floor`.
The group's own `total` is the same sum over all of it.
A total is null wherever any account beneath it has a balance the viewer is not told, or one not known, so no sum is ever of less than all it stands for; made from the group's own accounts alone, the tree names no place but where an account the viewer is listed is kept.
An `account` also says, with its transactions, the days of a carried account's history that neither its imported ledger nor its bank holds (`unseen`, `from` and `to`, `books.unseen_between`), and for a matched account its ledger holds back, the last day its data is known through (`held_back.through`) and the day its bank's transactions are brought in from (`held_back.from`, `books.held_back`).

An `account` also says what it held over time, what it holds, and what of its balance rests on review (`hearth.disclosure.balances.history`), each null for a viewer who may not be told it:

- `balances`, with its balance, is what it held at the end of each of the last twelve months the books know it on, and then on the day its data is known through, each a `day`, a `value` at market value, and `is_floor` where a holding with no price is left out.
  The last is the balance the page shows, so the line ends where the page does, dated the day the books know it through: today, unless its data ends earlier, so a stale figure is never drawn as today's.
  The month ends before it are how the balance came to be, each step what the account moved, so they go only to its owners and to whoever may also see its transactions (`access.may_see_balance_history`); a viewer shown its balances alone is told the last point and nothing more, with no `day`, as the day its data is known through goes with its transactions, as the page's `updated` does.
  Each point is valued at the prices of its own day, the last at today's as the page's balance is, whatever day it is dated, and says the newest price day behind it (`priced`, as the page's `priced` does), null for an account holding nothing priced.
  A carried account's points before its cut-over are the imported ledger's own (`ledger`), and those from it on are `reconciling` while its difference with its bank waits in Review, as its standing says.
  It is empty for an account hearth does not see, holds no balance for yet (`books.unseen`, `books.unanchored`, `books.awaiting`), and it never has a point before the account opened or its brokerage first said what it held (`books.positioned`), inside the days nobody holds (`books.unseen_between`), or after the day its data is known through (`figures.last_day`) or its ledger holds it back to (`books.held_back`).
- `held`, with its balance, is a brokerage's or any account's holdings exactly as `holdings` lists it, so its `totals` add up to its balance; null for an account `holdings` does not list.

An account kept in another currency than the books' tells its own figures in that currency (`books.kept_in`): the one it is kept in (`review.hand.Keeping`: its open's one currency, else the one money it holds), never for a security held at cost, a brokerage, an account a bank reports, or one kept in more than one currency, which stay in the books' currency.
Its page's `currency` says which: its `balance`, `balances`, `opening` and `on_review` are in it, exact and never converted, so a wallet kept in euros reads in euros whether or not anything prices euros, and its own journal is in it too.
It is cash, never an investment: its `kind` is `Cash`, `held` is null, and `holdings` does not list it.
Every household figure, the accounts list, Overview and the statements among them, still converts it into the books' currency as a statement converts money (`reports.statements.converted`), or leaves it out and says so where nothing prices it.
- `on_review`, to whoever may see how its balance came to be, says how many of the rows its running balance runs through nobody has reviewed yet (`rows`) and what they moved it by (`moved`, to the cent); null wherever the running balance is, as where its balance is not known. A difference with its bank waiting in Review is said by `reconciling`, never here.
- `runs_from`, with the running balance, is the day of a carried account's last difference with its bank, which its running balance starts after, from the imported ledger's balance then, so its first balance is never a number from nowhere; null when it runs from the account's first entry.

### Holdings

`allocation` says what the holdings listed are worth by class of asset at market value: each class the holdings' values as written added up, leading to them, its `share` of the total and how many `holdings`, largest first; the classes add up to the holdings' total value exactly.
A holding's class is cash, or what the household's own ledger says in its commodity directive's `asset-class` metadata (`worth.security_classes`), and nothing else: a brokerage's feed keeps no class of a holding (Plaid's security type is kept for its activity alone, and says a fund is a fund, never what it holds), so a holding nothing says the class of is "Unclassified", never a guess.
A holding with no value is in no class, and counted apart (`unpriced`).

`holdings` is the net worth page's positions (`hearth.disclosure.holdings`): an account's go with its balances, so a part of the household whose balances the viewer may not see is never listed.
It is named under `withheld` instead, with `in_total`, whether its value is inside the household's net worth, which it is only where that part shares its total, exactly as the net worth page says it.

An account is listed when it is a brokerage's (`books.invested`) or holds anything but cash, with `totals` and `held`, its holdings: securities by what they are called, then its cash, with `is_cash`.
Each holding says what the books hold it as (`symbol`), its `ticker` and `name` where it has them, its `units`, and its `freshness`, `current`, `stale` or `unpriced` (`hearth.valuation.networth`).
Every absence is its own, and none is ever written as zero:

- `price` is the price it is valued at, with its `day`, its `source`, when it was fetched (`fetched_at`), and its `age` in days; null for cash and for a holding with no price.
  Its source is `ledger` for a price the household's own ledger states, whose `fetched_at` is the moment the books were computed, when it was read (`docs/valuation.md`, "The ledger's own prices").
- `priced_in` is the currency its only price is in, when it is unpriced because hearth does not convert that currency into the books' own; null otherwise, and for a holding nothing prices at all.
- `value` is null for a holding with no price, which every total then leaves out and counts in `unpriced`, so it is a floor.
- `cost` is what its lots cost in the books (`valuation.holdings.Holding.cost`); cash costs itself.
  It is null where the books hold no cost, as for anything a brokerage reported in hearth's own books, and `gain` is then null too: never a gain against zero.
- `opened` and `moved` tell its `units` and its `cost` apart, to whoever may see the account's transactions: what the account opened with, in entries no journal shows, such as an opening position or what a brokerage reported (`why: "opening"`), and what the journal's rows of it moved, which lead to the account's journal narrowed to the `security`, by units or at `cost`, from the entries that bought its lots; null to anyone else, whose `units` and `cost` are a total shared without its rows (`journal.held_by_rows`).
- `known` is false for an account whose holdings the books do not know yet, which shows no holdings and is in no total (`waiting`); `why` says why to its owners alone (`investment`: its brokerage has not said what it holds, which a bridge not approved for `holdings` never asks).

`totals`, for each account and for all of them, are `value` and `cost` with how many holdings each leaves out (`unpriced`, `uncosted`), `gain` with how many holdings that are not cash it leaves out (`ungained`), and how many accounts are not known yet (`waiting`).
Each of `value`, `cost` and `gain` leads to the figures it adds up (`of`): an account's holdings', or every account's totals.

`price_history` answers a security the viewer may see a holding of, and nothing else: one held only in an account whose balances they may not see is `missing`, exactly like one nobody holds, as is cash.
It says where today's price came from (`price`), and `closes`, oldest first, one a day up to the books' own: the price a valuation of that day takes from the prices the books were valued at (`books.prices`, the household's ledger's among them), with its source.
A price the ledger states of a private holding is the household's word, not the market's, so it is told by the same rule as the holding: only to a viewer who may see a holding of it.

### Review

The review screens are written from the viewer's own desk (`Disclosure.review_desk`) and nothing else: a member is shown only rows they may rule on, and never another member's queue, not even a count, whatever is shared.
The `overview` says how many of the viewer's rows wait (`review.waiting`, those waiting to be told where their money went among them, as the pages count them) and how much of their own spending this month rests on such rows, at their suggested category (`review.spending`).
It also says, as the viewer's own page does, the rows this month nobody has said what they were yet, such as a new merchant's, which are in no total until placed (`review.unplaced_spending` and `review.unplaced_income`, each `rows` and the money they `moved` that way), and what was booked to expense categories that are not spending, such as a retirement contribution, which no spending figure counts (`review.not_spending`).
Tax is never spending: `review.spending` is without it and `review.spending_with_tax` with what of the month's tax rests on unreviewed rows, both worked out by the engine; `review.tax` is the month's own tax, which no spending figure counts, and `review.tax_unreviewed` how much of it is unreviewed.
`taxed` says whether the viewer's statements hold any tax (`statements.taxed`, judged on what their statements read and nothing else), so the app's switch to count tax as spending applies to the Overview too.
Each is null when there is none, or when the viewer's own totals are not complete enough to show (`docs/review.md`, "Totals that lean on unreviewed rows").
Each leads to its rows in the overview's `asks`: `waiting` to the rows of `show: "review"` since the oldest of them, and every other figure to this month's rows `within: "yours"`, by the categories of its kind the viewer's own month books to, `show: "unreviewed"` where it is what rests on review, and the money not placed to `show: "unplaced_spending"` or `"unplaced_income"`.
A `transactions` entry names the review it waits on (`review`) only to whoever may make it.

- `review` answers how much waits and what it moves (`remaining`), what the filter leaves (`shown`), how many are reviewed of the `total`, rows that came back (`changed`, `revised`, and `kept`, those whose decision the books do not apply, as `review.decision.guarded` keeps them unreviewed), rows waiting to be told where their money went, counted apart (`elsewhere`), the values it may be narrowed to (`accounts`, `categories`), its `groups` in order, each with its rows by id and whether it is one decision (`one_decision`), and every row the filter leaves (`rows`), in the queue's order.
  Every sum of rows in it, what the queue, the filter's rows and each group move and a group's `total`, as in `where`, is in the books' currency, exact: a row in another currency at that currency's rate on its day, as the journal converts it (`ItemView.worth`).
  A row nothing converts is in no sum: beside each, `left_out` counts such rows by the currency each is in (`currency`, `rows`), as the journal's `left_out` does, of the viewer's own desk alone, so the app says so in words beside the sum ("not counting 2 in EUR").
- A row says why it is suggested in words (`reason`, `review.queue.explain`, the very words the review page gives it): "Dining twice before", "As your ledger books it", "Bank says Restaurant", "New merchant", "Not booked to a category before", or a band an importer's score falls in, never a percentage; whether it may be excluded (`excludable`, false when its bank counts it); and what it says (`says`), which binds a decision to it.
- A row's `amount` is in its own `currency`, its bank's or its ledger's, exact and never converted, as is each of the rows from the same merchant before it (`earlier`); the app writes the currency beside the amount where it is not the books'.
  A row of its merchant's history (`before`) is as the viewer's journal tells it: in the books' currency, or, where nothing converts its money, in its own `currency`, null on every other row.
  A row that came back says why in `reason`: its suggestion changed since it was accepted, the bank changed it since it was reviewed or changed how it describes it since it was accepted, or its decision is one the books keep unreviewed, moved onto an account whose balance its bank decides now, or excluded although its bank counts it.
- A group is named for the category its rows suggest, or for the bank's category said to be suggesting nothing (`docs/review.md`, "The queue at a thousand rows"); `least_sure` says, in the same words as a row's `reason`, why the least sure of its rows is suggested as it is.
  `title` is how a group reads to a person, and a row's `group_title` its group's: its `name`, but for a group an import made of what it could not place (`desk.UNCERTAIN_GROUPS`, "Unsure", "Other"), which reads "Set aside by the import", as "Unsure" would contradict a row in it whose suggestion is confident; `name` is still what a group's accept is asked by.
- A row's `kind` is `transaction`, or `reconciling` for a carried account's difference with its bank (`docs/review.md`, "Where the imported ledger and the bank disagree"): its `narration` says by how much they disagree as of which day, its `reason` what to do about it, and it is confirmed with an `accept` of what it proposes, never accepted with its group (its group is never `one_decision`) nor excluded.
  The app reads a `kind` it does not know as a `transaction`, whose decisions the desk still decides.
- The whole queue is answered at once, as the review page shows it, since a group's accept is bound to every row it shows.

### The ledger

`ledger`, `ledger_check` and `matching` are not of the books, so each is answered before the first recompute ends.
`ledger_check` and `matching` can take seconds on a real household's books, so they are worked out off the wire (`hearth.native.worker`): the first ask starts the work and is answered `loading`, other asks keep being answered meanwhile, and the answer, once there, is handed out once, so the next ask works it out afresh.
An answer is the same one only for the same viewer, whether they are an admin, the same day and where what it is worked out from stands, so one worked out before that changed, or before the viewer was made or unmade an admin, is never handed out.
For `matching` that is everything a recompute reads (`books.standing`); for `ledger_check`, which reads nothing of the books, it is whether the household inherits a ledger and the base it holds (`native.ledger.check_stands`), so a sync that changes the books while the app asks again and again for a check never starts it over.
A new piece of work for a viewer's screen supersedes the one before it, which is asked to stop and must end before the new one starts, so one viewer never has two checks running at once; and any act of the viewer's lets go of every answer being worked out for them, asking each to stop.
A ledger file is read in a process of its own (`hearth.ledger_child`): beancount's parser holds Python's interpreter lock while it parses, so a thread would still stop every other ask.
The child is killed, with every process of its session, once it has read for two minutes, and the check refused, `too_slow`; or as soon as the check is no longer wanted.
The bridge's import runs there too, the base's lock waited on by the bridge before the child starts and handed to it, so an import waiting on another is refused `busy`, never `too_slow`.
The child never outlives the bridge: a guard it forks before reading watches a pipe only the bridge holds the other end of, and when the bridge ends, however it ends, kills the child and takes away the copy it was loading.
Every check's copy is kept in a folder of the data directory held by the system's lock for as long as any process of the check lives, and the next check, import or start takes away every one nobody holds (`base.checking`, `base.sweep_checks`).
What `matching` weighs is kept while everything a recompute reads stands where it stood (`books.standing`), so asking again is cheap and never stale.

`ledger_owners`, to an admin alone (`access.may_assign_owners`), and missing to anyone else whatever the books are doing, the gate asked before them, says whose the imported ledger's accounts may be said to be: `imported`, whether a base is in; `you`, the viewer's username; `members`, every member, the viewer first, each `username`, `name` and `hue`; `choices`, each set of usernames an account may be said to be, each member alone and then every two or more together for a joint account; and `accounts`, each of the base's Assets and Liabilities accounts nobody has claimed, by `account`, its name in the ledger, with its `kind`, the days the ledger `opened` and `closed` it, and the `name` the household will see it by.
That is all the ledger's check told an admin before it was brought in, and they hold its file: never a balance or an entry. Income, Expenses and Equity accounts are never anyone's, a row of them seen by whoever owns its other side.
`assign_owners` takes `owners`, an object of those accounts to the usernames of their owners, and says whose each is, all at once through the path `hearth add-account` claims one by (`accounts.claim_all`), then recomputes: `assigned`; `refused` when one was claimed since it was offered, so nothing was written; `missing` for an account not offered, a member who is not there, or anyone but an admin.

`ledger` says `imported`: the day the household's ledger was brought in (`on`), how many files its base holds, and, to whoever may bring a ledger in, how many of the books' Assets and Liabilities accounts nobody has claimed yet, so nobody sees (`unclaimed`).
It says `inherited`, whether `HEARTH_LEDGER` names a ledger, which the app's engine is never given; `importing`, whether this engine is bringing a ledger in now, whoever started it, told only to someone who may bring one in, so they wait on it without learning whose it is; `may_bring_in`, whether the viewer may bring one in now; and `why_not`, why not, to someone who may ask but for where the household stands.
And `bringing_in`, the import this bridge last ran, to the member who started it alone: `running`, `outcome` (`imported`, `unchanged`, `refused` or `failed`), `refused`, `finished_at`, and `books_failed`, whether the recompute after it failed, so the books do not hold it.
A refusal, here and in `ledger_check`, is the engine's word for it, `why`, and `said`, a sentence in the app's words that names no path, no command and no setting (`ledger_import.Refusal`); the command line says the same in its own words.

`ledger_check` reads the file it is asked for as `hearth import-ledger` reads one (`ledger_import.check_ledger`), and writes nothing anywhere, so asking again reads it again.
It says `refused`, why the app's import would refuse it, or null, and `found`, what the file holds, or null where it does not load or the household may not bring a ledger in at all:

- `files`, `entries` (as hearth uses them), `first` and `last`;
- `accounts`, each with its `name`, `kind` (its root), `opened` and `closed`, and `kinds`, how many of each, as a balance sheet orders them;
- `assertions`, how many balance assertions it holds (`count`) and how many fail (`failing`), a failing one refusing it, said by file and line, never by amount;
- `currencies`, the operating currencies, and `commodities`, everything else it holds or prices;
- `worth`, net worth today at the ledger's own prices, a floor (`is_floor`) without what it has no price for (`unpriced`);
- `runs`, beancount's own plugins it runs, and `unused`, every line kept but not used, each `file`, `line` and `what`, with `unused_kinds` counting `plugins`, `custom` and `documents`.

Each file is read once, opened without waiting and judged by what was opened (`ledger_import._gathered`), and beancount loads a private copy of those bytes, gone when the check ends, never the files where they are: so a file swapped for a pipe after it was read is never opened again.
What is read is held to what a base may hold, before any include is followed: regular files, never a folder, a pipe or a device; one iCloud has downloaded; at most 1,000 files and 64 MB in all, and no line longer than 64 KB, counted before a file is parsed; no include by an absolute path, nor one starting with `~`, which beancount reads as a folder named `~` beside the file; no include that matches nothing, nor one whose pattern climbs above the folder that holds every file the ledger reads, even on its way back into it, or has a `..` after a wildcard; and nothing hearth keeps in its data directory, its books and the base it froze among it, whatever path, link or hard link leads to it.
What the copy is then loaded from is checked again before beancount reads it: every include of every copied file finds files of the copy and nothing else (`ledger_import._staged_holds`).
So a copy, kept in the data directory while it is loaded, can never read what lies beside it, hearth's own books among it.
A household that holds a base or inherits a ledger is told why and nothing of the file, as its ledger read again would tell whoever asked every member's accounts.
Beancount's messages are never passed on, only where the first error is, so a file that is not a ledger is never echoed; no answer repeats the path it was asked with, a file being named only by its path within the ledger's own folder, or its name alone; and nothing about the path or the file is logged.

`matching` says `imported`, whether there is a base to match to; `unsure`, the sentence saying hearth cannot tell whether carrying has begun anywhere, while it cannot; `accounts`; and `totals`: how many are `matched` `of` them, how many of their banks' rows the ledger holds already (`in_ledger`), and how many hearth books from their cut-overs on (`booked`), each summed by the engine.
Each of `accounts` is one of the viewer's own connected accounts, never another member's:

- `id` (its Plaid id), `institution`, `name`, `mask`, `kind`, and `state`: `matched`, `kept` (filed as an account hearth keeps itself) or `unmatched`;
- `matched`, the ledger's account it is matched to and the day it was confirmed (`on`), and `fixed`, whether carrying it on has begun, so the match can no longer change (`books.begun`); `kept`, the account hearth keeps it as;
- `proposed`, what the ledger's evidence says it is: `account`, `how` (`id` or `content`), `agreeing`, `elsewhere` and `of`; and `why_not`, why nothing is proposed, or why what is proposed cannot be had: `nothing_sent`, `ids_disagree`, `unplaced`, `no_side`, `unclear`, `wrong_side` or `taken`;
- `choices`, each of the ledger's accounts the viewer may match it to, the proposed one first: its `account`, whether it is `proposed`, what carrying it on there would meet (`facing`), and why matching it there would be refused (`refused`, with its `why` and the `count` and `day` it needs), worked out by the very check `match_accounts` makes (`matching.refusal`);
- `facing`, what carrying it on meets where it is matched now: `cut_over`, `carried`, `postponed`, the bank's `rows`, those the ledger holds already (`in_ledger`: its `count`, `by_id` and `by_content`), those before the cut-over it does not, never brought in (`before`), and those hearth books (`booked`), each a `count` with its first and last day, and the ledger's last entry, balance assertion and pad on the account;
- `reconciling`, whether its bank's balance meets the books only by a difference that waits in Review.

What is said comes from accounts the viewer may name alone: their own, and one nobody has claimed only where it is offered them to move onto.
Evidence that points at any other account, someone else's or one nobody has claimed, reads exactly as no evidence at all, `unclear`, with nothing proposed and no ids counted `elsewhere`; so does a disagreement or a wrong side that involves one; so a member learns neither such an account's name nor, when somebody claims it, that they did.

### The first run

`setup` and `plaid` are not of the books, so each is answered before the first recompute ends, and both are written from the viewer's own view and their own connector (`Disclosure.connector`).

`setup` says only what the household already holds, and which of the first run's steps that makes done: so quitting halfway, or a step that failed, resumes where the household stands, and the one thing the app keeps of the first run is whether it was finished and which way it was begun.

- `you`: the viewer's `username`, `name`, `hue` and whether they are an `admin`;
- `others`: each other member's `name` and `hue`, which every page already names to every member, and nothing more: never their username, whether they are an admin or can sign in yet, or anything of their connections or keys;
- `keys`: whether the viewer's next connection has a Plaid account to go through, their own or the household's once chosen;
- `connections`: how many working connections of the viewer's own hearth holds, `accounts`, how many accounts those reach, and `confirmed`, how many of those feed an account in the books;
- `named`: how many accounts the viewer owns that a member named, which hearth does not see (`accounts.name_account`);
- `ledger`: whether the household's ledger is `imported`, whether one is `inherited` at `HEARTH_LEDGER`, and, to an admin, how many of its accounts nobody owns yet, `unclaimed` (null to anyone else);
- `steps`: each of the first run's steps, `household`, `banks` and `whose`, in order, and whether it is `done`: the household is founded; some account is in it, connected, named by hand or the ledger's; and every account the viewer's connections reach, and, for an admin, every account of the ledger, has its owners;
- `next`: the first step not done, or `ready` once every one is, and what it is in the app's words, `said`.

A step is done only by what it writes, never by being shown.
Signed in as the founder of a household founded a moment ago, every count is 0, `keys` false, and `next` is `banks`.
Categories are not a step yet: they come from the bank until the household's own are chosen.

`whose` lists each of the viewer's own connected accounts: its `id`, `institution`, the bank's `name` for it, its `mask` and `kind`, and whether whose it is is `set`.
One that is set says what the household `called` it and its `owners`, in words ("Joint with Blake"); one that is not says the name proposed for it, `called`, where the books would keep it, `ledger`, as `/connect/map` proposes it, and its `choices`, each a `key` and a `label`: the viewer alone, or joint with any of the other members, as `/connect/map` offers them.
`waiting` counts those not set.
Nothing of another member's connections is in it, and no member is named by a number.

`ready` says, of the rows on the viewer's own desk, how many have a suggestion, `suggested`, how many none, `unsuggested`, and how many wait to be told where their money went, `where`, all of them waiting for the viewer, as nothing is accepted until a person accepts it; how many are `reviewed`, and the `total`; how many of the viewer's own `connections` there are and whether their history is still `arriving`; and all of it in the app's words, `said`, which never says anything is decided.
Nothing of another member's queue or connections is in it.

`plaid` says `own` and `household`, each the Plaid account the viewer may connect through or null: its `environment`, `allowance`, connections `used_elsewhere` and held `in_hearth`, how many are `remaining`, who it was `registered_by`, by name, and when it was `saved_at`; `chose_household`, whether the viewer chose the household's; `using`, `own`, `household` or null, which one their next connection would use; `may_set_household`, whether they may enter the household's (an admin); and `environments`, those a Plaid account may be in on this engine, `production` and `sandbox`, and the stand-in's `demo` first in the sample.
A member's own Plaid account is told to them alone; the household's to every member, who may choose it, with how many of its connections are left, never whose connections use the rest.

### Banks

`banks` is not of the books, so it is answered before the first recompute ends, and says nothing of which books are shown.
It says what the bridge may ask (`asking`, of `read`, `holdings` and `activity`), whether it is asking now (`running`), when its last sync ended (`finished_at`), and what stopped that sync before it asked every connection (`stopped`).
Then `banks`, the viewer's own connections and nobody else's (`access.may_use_connection`), each with its `id`, a token of the viewer's own for it (`common.bank`, below), its institution, when it last synced to the end (`synced_at`), whether its bank wants its member to sign in again (`needs_sign_in`), whether a sign-in started from the app for it waits to be finished (`sign_in_waiting`), the accounts it feeds that the viewer may see, by `id` and `name`, as Accounts lists them (`accounts`), how many new transactions the bridge's last sync brought from it (`added`, null when the bridge has not asked it), and what went wrong (`trouble`):

| Trouble | Meaning |
|---|---|
| `sign_in` | The bank wants its member to sign in again, which `hearth link`'s `sign_in_again` does ("Signing in to a bank again from the app"), as the pages do. |
| `unreachable` | Plaid could not be reached. |
| `keys` | Its access token or its Plaid account's keys could not be opened from the Keychain. |
| `refused` | Plaid answered with an error of its own. |
| `failed` | Anything else; `hearth.log` says what. |

What another member's connection answered is never in it, nor whether it had any trouble: the sync that brought it is the household's, the outcome of each connection is its member's.

### The journal

`transactions` answers newest first, `limit` entries from `offset` (100 unless asked for fewer), with `total`, how many the whole filter leaves, `sum`, what every one of them moved in and out of the viewer's accounts, net (of the one account it is narrowed to, or, narrowed to `categories`, what their `part`s add up to; a balance check moves nothing, and a move between two of the viewer's accounts nets to nothing), and `counts`, how many each `show` would leave under the other filters.
The engine never sends the whole journal: the app asks for the next window as the person scrolls to it, and starts again from the first when `computed_at` changes.
It reads only the entries of the days asked, and narrowed to an account only that account's, found in the index each recompute builds of the books' entries by day and by account (`hearth.reports.entries`): an ask costs what its days hold, not what the rest of the books' history does, and one over the whole history still reads every entry in it, for its counts and its sum.
Without `from` and `to` the journal is this year so far, and the answer says which days it covered.

An entry is one of `transaction`, `transfer` or `balance` (`hearth.disclosure.journal`):

- It is in the viewer's journal when it moves money in an account whose transactions they may see.
  Its `sides` are its postings: the viewer's accounts by name, its categories, money still waiting to be told where it went, and one `elsewhere` side for every other account, whose amount the named sides already add up to.
  Each side's `amount` is in the ledger's signs; `way`, `from` or `to`, and `moved`, how much, say it as a person reads it ("From Salary 7,200.00"), so the app never works a sign out itself (`docs/experience.md`, "Decisions").
- Every amount is in the answer's `currency`: the books', or, for one account's own journal, the currency the account is kept in (`books.kept_in`), its rows, running balance and `sum` exact in it and never converted.
  In the books' currency, money in another currency, a posting held at no cost, is converted exactly as a statement converts it (`reports.statements.converted`): by what it weighs, its units or the price it was booked at (`@` or `@@`), at that currency's latest rate on or before the entry's own day, or at its first rate where it was booked before anything priced it, and written exactly, never rounded (`amounts.written`).
  So a statement's line of spending in euros leads to rows that add up to it in dollars: a meal booked at the price the card charged at that price, one booked at none at its own day's rate, never today's.
  An entry whose money is all in one other currency that nothing converts is told as it is, its own `currency` beside it (null on every other entry), and is in no `sum`: `left_out` says how many entries the sum leaves out in each currency (`currency`, `rows`), so the app says so beside the sum rather than leave them out silently.
  A row of a journal narrowed to categories (`category`, `categories`) follows one rule, kept where the journal is built (`_Reader.unconverted_on`), with or without merges.
  It is listed exactly when one of its postings is on one of them, and never without a side that shows it.
  Every posting the viewer may see on them is told as a side of the row: one in a currency nothing converts in that currency, the side's own `currency` beside it (absent on every side in the journal's own), with the legs that paid it in that currency, each on an account the viewer sees as that account and every other as one side elsewhere, as a side in the journal's currency is.
  Where such a row is split in that currency between one of them and other categories, those other categories are sides too, in that currency, after the ones asked for, so the row's sides in each currency add up to nothing; they count toward neither `part` nor `left_out`, which read only the categories asked for ("Zq Both", 12 euros to Toys and 8 to Gifts, narrowed to Gifts, tells both categories and the 20 euros that paid them).
  `part` is what converts; `left_out` counts the row once for each currency it is wholly in or has such a side in, so `sum`, `left_out` and `total` together account for every row listed: "Zq Mixed gift", 10 dollars and 5 euros to Gifts, and "Zq Euro only", 7 euros to Gifts, are two rows in euros left out of the Gifts journal's sum of the dollars.
  Every other journal, the whole journal and an account's own, reads each row exactly as before, with no side in another currency (pinned by `tests/native/test_narrowed_journal.py`; the click-through crawl checks every narrowed journal it follows by the same rule).
  Both are told only of entries the viewer is told anyway.
  A lot held at its cost moves no money a row can say, and is in no side.
  So a security moved in kind between two of the viewer's own accounts, at its cost, moves no money and is no row of the journal, nor of either account's, nor of money moved between accounts (`show: "moved"`): it is a row of each account's journal narrowed to the security (`security`), by the units it moved there, where the account's holding of it opens (pinned by `tests/native/test_home.py`).
  This is a limit, kept on purpose for now: a row of no money would read as nothing moved, and telling what it moved at cost or at market value is a figure no journal row is yet.
  Whether an entry is a row is one rule (`statements.a_row`), which the journal keeps rows by and the statements' ledger counts them by, so a count of rows, nobody's checked or not placed, is always what its journal lists: such a move flagged `!` is in no count.
  Flagged so, as only an imported ledger could write it, it waits in no Review either: with no review id the pile never takes it, and with one Review does not hold it, as no screen shows it (`pile.held_pile`), and tells its reviewers so by its file and line beside their queue (`not_held`, `docs/review.md`).
  In an account's own journal in its own currency, what balances an entry in other currencies is one `elsewhere` side, worth what the account's side moved, so no rate is made up.
- A move between two of the viewer's accounts is one `transfer`, never money out and money in.
- A side on an account hearth does not see says only which way money moved, unless the viewer owns every other side of the entry (`access.may_name_other_side`).
- An opening balance is never an entry, nor is a carried account's difference with its bank, which is told only in its member's Review (`docs/review.md`).
  An opening is any entry with an equity posting outside Review (`reports.entries.opens`), so a security moved in kind with one, as a basis stepped up on arrival, is an opening, told as one on both sides, its figures adding up, never a row.
- A `balance` is a check the books hold, on the last day it covers, for whoever may see both the account's balance and its transactions; every check in the books passed.
- `unreviewed` marks a row nobody has checked; `suggested` says its category is hearth's suggestion, and `waiting` what one with no category waits to be told.
- `reason` says, in words, why an unreviewed row is suggested as it is, or why nothing is: "Dining twice before", "As your ledger books it", "Bank says Restaurant", "New merchant" (`docs/review.md`, "Suggestions, and why").
  It is the row's `reason` in `review`, from the viewer's own desk, so the journal and Review never say two things of one row.
  It is told only on a row that names its `review`, one the viewer reviews, and is null on everything else, as it says what the row's owners decided before; an app that does not know it ignores it, and one that does reads it as none when an older engine leaves it out.
- `position` is where it stands in what the filter leaves, which is how the app tells entries apart; it says nothing of the household's ledger.

`categories` keeps the entries booked to any of the categories it names, each exactly, as a statement's line adds up the rows of every category in it.
`within: "statements"` keeps only the rows the viewer's statements read: entries every account of which is in them, so no move to an account outside them, and no balance check.
`within: "yours"` keeps only the rows of the accounts the viewer is the one owner of, on the same terms: the rows their own month counts, by who paid (`figures.month_flows`).
`within: "across"` keeps instead the entries that move an account the viewer's statements read and one they do not, each with its `part`, what it moved the accounts the statements read, as the statements' own ledger weighs it (`Ledger.moved`): at market value unless `valuation` is `cost`, as the statement it leads from asks.
At cost a holding is what its units cost, a lot at its own and one with no lot at the average its account gave up; at market value, its units at the day's price, and at cost where nothing prices it.
So a security moved in kind across the edge is a row of what moved, never an opening: one with no side in money is told as the viewer's own account alone, its own words its only ones, and nothing of the other side's, its other holdings, its cost or its name, rides along.
`valuation` is of `within: "across"` alone; any other journal asked with it, or any other word, is missing.
An across ask saved before `valuation` was, as a lead an older answer gave the app, carries none and is answered at market value, as a statement is unless told: under a statement valued at cost, such an ask can add up to other than its line until the app asks again.
A statement's figure opens onto exactly its rows by asking for both, with its period.
Narrowed to `categories`, each entry also says its `part`: the part of its `amount` that is booked to them, in its sign, so the entries of a split row add up to the line that opened them; it is null on any other journal.

Beside the four chips `counts` counts, `show` takes what a figure leads to:
- `review`, the rows waiting on the viewer's own review, the ones Review lists;
- `unplaced`, the rows nothing has placed yet, waiting against Review's accounts for a category or a transfer's other side, as a statement counts them, and `unplaced_out` and `unplaced_in`, of those, the money out and the money in;
- `unplaced_spending` and `unplaced_income`, the unreviewed rows nobody has said what they were yet that took money out or brought it in, as a member's own month counts them (`books.uncategorised`), never a transfer waiting to be told its other account.
- `adjustments`, the rows against equity outside Review's waiting accounts: a pad or an adjustment after an account's rows, what a balance and the books disagree by;
- `moved`, the moves between the viewer's own accounts, the transfers, each by what moved: a transfer nets to nothing in `sum`, so this is what the money moved between them adds up from.
Under each of the last seven, each entry says its `part`, the part of it not placed, or booked against equity, in its sign, and `sum` adds those up.

Narrowed to one `account`, `security` keeps only the entries that moved that commodity on it, each with its `part`, the units of it they moved there, which `sum` adds up; `cost: true` says each entry's `part` at cost instead, money at itself and a lot at what it cost, of the security alone or, without one, of everything the account holds.
Neither takes `within`, and a journal not narrowed to an account is malformed with either.

Narrowed to one `account`, with no `within`, each entry also says its `balance`: what the account held after it, a balance check's being the balance it checks, so the newest is the account's balance today and each steps from the one before by exactly what the entry moved it.
Narrowed further, by words, a category or a chip, it is still the account's balance after that entry, never a sum of what the filter leaves.
It is told only to whoever may see how the account's balance came to be (`access.may_see_balance_history`), only of an account whose balance is money the books hold whole (`journal.runs`), never a brokerage's, whose balance is what it holds and not a sum of rows, and it is null on a day neither the account's imported ledger nor its bank holds (`books.unseen_between`).
It starts after a carried account's difference with its bank (`journal.runs_from`): that is no entry of the journal, so a running balance across it would step by what no entry shows, and before it the history is the imported ledger's, which its bank does not meet.
It is never told of an account that held anything but its own currency, a security or money in another, on any day it would cover, however it holds only money now (`EntryIndex.Account.held_other`): a balance of its money alone on such a day would be false.
So each day's balance of an account is led to by what it held that day, whatever it holds today: on a day it held a security, or money in another currency, what prices make of it (`why: "prices"`, `securities: true` on the point and on today's `balance`); on a day it held nothing but money, its `opening` and its rows (`parts`), which then make it up.
An account holding a security today still has its `opening`, so its days of money alone before it bought are its rows too; only a brokerage, whose balance is what it last reported holding, has none.
Its journal tells money in another currency held at no cost, and a holding with no lot, by what each weighed, the price it was booked in or out at: twenty euros in at 1.10 and back at 1.20 are rows of 22.00 and 0.00, while its dollars grew by 2.00 more.
So a day of money alone after such a holding adds that to its opening and rows as a part of its own, `exchanged`, the sum of those postings' weights with the sign turned, worked out from the entries alone; a lot held at its cost comes in and goes out at its cost and is in neither.
Where the journal could not weigh one of them, as money nothing converts, nothing adds up to such a day exactly, and it leads to `why: "exchanged"`, never to rows that would not make it up.
A day before its `opening` leads to nothing (`of: []`) where nothing opened it yet, and to `why: "opening"` where only earlier openings did, as no row comes before them.

### Statements

The four statement screens read the parts of the household the viewer may see in full, and nothing else (`docs/privacy-boundary.md`, "Statements"): their own accounts, joint accounts with their co-owners, and another member's only when that member shares every facet.
Every answer says so in `scope`: whose accounts it reads (`parts`), whose it leaves out (`without`), what it is without of accounts hearth does not see (`leaves_out`, in the words a total uses), how many of its balances are not known yet (`awaiting`), while which nothing that adds up balances is a figure, and whether its books hold any tax at all (`taxed`, `statements.taxed`), over all their history, judged on its own accounts alone.
Without `from` and `to`, a statement is this year so far; a `to` past the books' own day ends on it, and a `from` after it, or before the year the viewer's statements begin in (or 1900), is missing.
`valuation` is `market` unless asked for `cost`, and `columns` is `month` unless asked otherwise; an income statement of more than 36 columns is missing (`statements.MOST_COLUMNS`).
How every figure is defined, and how the change in net worth adds up, is in `docs/reports.md`, "Statements".

- A line (`net_worth`, `savings_rate`, `spending`, `saved`, saved from work, and each of `lines`) has `now`, `before`, `change` and `share`, a `tone` of `favourable`, `unfavourable` or `quiet`, the `categories` whose rows it adds up, for the journal, and whether it is a `total`, at a `depth`.
  `before` is the same days a year before, or for `net_worth` the start of the period, and is null where the books do not hold that period in full (`covered`, `against_covered`).
  A savings rate is a ratio, written as a decimal string like money.
- Spending is without tax, which is its own line (`docs/reports.md`, "Tax is its own figure").
  The summary's `with_tax` holds the same `spending`, `savings_rate` and `lines` with tax counted as spending, each worked out by the engine, or is null when `scope.taxed` is false, as they would be the same.
  The app shows one or the other whole, by its switch, and adds nothing up: saved from work is the same either way, and a savings rate, being a ratio, could not be had by adding.
  Pay is labelled by the engine (`statements.pay_label`): "Pay before tax" where every pay posting is booked beside its tax, "Take-home pay" where none is, and "Pay" where the books do some of each; Year by year sends its column's heading as `pay_label`.
  Tax is signed: a period with more refunded than paid has a negative tax, labelled "Tax, less refunds", and `review.tax` is negative.
- `why` is null while a balance is not known; otherwise `start`, `first_valued`, `saved`, `investment_income`, `market` (null at cost), `other` and each of `others` by `key` and `label`, `end`, and `difference`, which is shown, never hidden.
  Each line leads to the journal of exactly its rows within the statement, each by the part of it the line counts: saved from work, investment income, other income and what was not counted as spending by the categories of the summary's lines, and what was not placed by `show: "unplaced"`.
  The openings' line and the moves across the statement's edge are each told apart, as what openings brought in, which no row is (`opened`), and what the journal's rows moved (`moved`): the adjustments (`show: "adjustments"`), and the moves across it (`within: "across"`), each by what it moved the statement's accounts.
  What prices made (`taken`, `unpriced`, `realised`) and the rounding the books allow lead to why they are no rows; `other` is its `others`, and `difference` the end less the start and every line above it.
- `is_floor` says net worth leaves out holdings with no price, so is at least what it says; `late` names the accounts whose holdings the books know only from inside the period, which net worth's start, and why it changed, are without.
- `valuing` says the day of the newest price (`priced_on`), the holdings with no price, not valued at market value (`unpriced`), those with neither a price nor a cost, left out (`unvalued`), how many positions are at a stale price (`stale`), and how many amounts, booked before anything priced them, were converted at the first price there was (`later`); the income statement says `later` of its whole period too.
- `unreviewed` says how many rows nobody has checked yet (`rows`), what of income and expenses rests on them, and how many nothing has placed yet (`unplaced`), with the money they moved each way, and how many of those it leaves out of both amounts, being in a currency nothing converts, by currency (`unplaced_left_out`), as the journal of them says it.
  Of the expenses, it says what is `spending`, `tax`, `spending_with_tax` and `not_spending`, each worked out by the engine, so the app says spending and tax apart, or together when tax is counted as spending.
  The rows not placed lead to the journal's `show: "unplaced"`, and the money each way to `"unplaced_out"` and `"unplaced_in"`, each row by the part of it not placed.
- The income statement's `income` and `expenses` are trees of `name` (the ledger name, which narrows the journal to it and everything beneath it), `label`, `kind`, `cells`, `total` and `children`, largest first; `columns` says each column's days, whether the period cuts it short (`partial`) and its `unreviewed`; `net` is income less expenses.
  Each row also says its usual month by the spending screen's one definition (`statements.usual_months`, `docs/spending.md`), of the month the period ends in: `own_usual`, its own account's mean over `usual.months`, written once, from `own_months`, its money in each; and `usual`, its own and its children's added up; null while there is no usual month, and of the accounts the period books to alone.
- The summary's `shared` names each part its statement is without whose total its owners share with the viewer, and what that total changed by over the period (`change`), one figure of no parts leading to why (`shared_total`), as Overview adds it into net worth: known over a period that ends on the books' own day and starts the day after a month end, null otherwise.
  `totals` are figures by kind rather than by the tree, each with `key`, `label`, a cell per column, `total` and the `categories` whose rows it adds up: `spending` (without tax), `tax`, and `spending_with_tax`, each column worked out by the engine.
- The balance sheet's `assets`, `liabilities` and `net_worth` are rows of `label`, `account` (its id and name, which opens its page, for an account), `since` (the day an account's history begins, when that is inside the period), `start` and `end` (each `value`, `cost` and `gain` as Holdings gives them, null where nothing says what it cost, whether it holds `securities`, and whether `value` `is_floor`; for an account holding securities, its cost told apart, what it `opened` with, which no row is, and what its rows `moved` at cost, exactly, which leads to its journal at `cost` through that day; null while not known), `change`, and `children`.
- `year_by_year` has a row a year: `year`, whether it is in progress (`partial`) or `sparse`, `net_worth`, `pay`, `spending` (without tax), `tax`, `spending_with_tax`, `saved`, `savings_rate` (over pay after tax) and `savings_rate_with_tax` (over pay, tax counted as spending).
  Its pay, spending, tax and saved from work each lead to the year's rows within the statement of the categories of their kinds that year books to, as a summary's lines do, saved from work to those of all three.

Every figure with tax counted in it is sent beside the one without, never worked out by the app.
That costs a few more figures on the wire and leaves no arithmetic to the app: no sum to round or to get wrong, no rate to divide, and nothing to keep in step when what spending means changes.

### Whose money

The scope bar's second control says whose money a screen shows.
The app draws it and sends what was chosen; the engine decides what each choice is and works out every figure under it.

#### The choices

A viewer is offered one choice for the whole of what they may see, and one for each part of the household their statements read in full (`statements.scope`, decided by `access.may_read_statements` through the gate), each part that has accounts (`hearth.disclosure.whose`), in this order, each kind in household order:

| Kind | Label | Which part |
|---|---|---|
| `all` | "Everything I can see" | No narrowing: every answer exactly as it is today, byte for byte. |
| `yours` | "Mine" | The viewer's own part, the accounts they alone own. |
| `joint` | "Joint", or "Joint with Blake" where the viewer is in more than one joint set | One joint set the viewer is in. |
| `member` | "Blake’s" | Another member's own part, offered only where that member shares every facet, so the viewer already reads it in full. |
| `joint` | "Blake and Casey, joint" | A joint set the viewer is not in, offered only where every owner shares every facet. |

A part the viewer sees only in total, or only some facets of, is never a choice: a narrowing to a figure with nothing behind it would be a screen of one number, the locked line Home already shows.
Under every choice but `all` such a part is in no figure and is not named, as the screen is no longer of the household.
So the choices are made only from what the viewer's statements already tell them, and whether another member has private accounts, rows or connections changes none of them.

Each choice is told as a token of the viewer's own, `told.told_name("whose", key, viewer)`, where `key` is `all` or the part's owners, never a member's number and never a household-wide count.
The app sends it back as `whose` in an ask's `with`, and in an `accept_group` it offers from a narrowed queue (`review.NARROWING`); one without `whose` is `all`.
The engine resolves it against the viewer's choices now (`told.resolve_name`), never decoding it: a forged token, another member's, or one for a part no longer offered (its sharing withdrawn, its last account gone) names nothing, and the ask is `missing`, exactly like a screen that is not there.
A token stays the same while the part is offered, so the app may keep the choice across launches.
The day it no longer resolves, its sharing changed or its accounts closed, the ask is `missing` and nothing in the answer says why; the app then asks again without `whose`, which is `all`, and shows that.

Every answer that takes `whose` says it, `whose`: `chosen`, the token of the choice it was answered under, `all`'s when asked without one, and `choices`, each `key`, `label` and `kind`, in order.
The app draws the menu from it and sorts nothing.

#### One definition

A narrowing is one part, and is made in one place: `Disclosure.narrowed(choice)` returns the viewer's view with its household's parts cut to the chosen one before any figure is worked out, and refuses a choice not among `Disclosure.choices()`.
Its accounts are the chosen part's: the journal reads them alone, the review desk holds their rows alone, and every household figure adds up that part alone; every member and account stays known to it for naming, exactly as the whole view holds it.
The viewer's own page (`Disclosure.you`, `own_month`) and the categories a viewer is told of are of the whole view whatever the narrowing, as each is the viewer's own.
The parts offered are `statements.scope(h).parts`, so the narrowed set is always one of the parts the gate already let into the viewer's statements, and nothing is let in that was not.
The doorway (`hearth.native.narrowing`) only resolves the token, hands the choice to `hearth.disclosure` and writes `whose`; it decides nothing, and `tests/test_architecture.py` holds every other module of `hearth.native` to never narrowing a view itself.
A screen takes `whose` where `doorway.SCREENS` says it `narrows`.
A narrowed answer is the whole answer's figures over fewer accounts: it tells no word and no row the whole view does not, and the crawl holds every narrowed answer to that.
Its totals are new sums, one part's alone, which the whole view may never write as one figure, so each is held instead to what the viewer may see, as every figure is.

#### What each screen narrows to

| Screen | Under a narrowing |
|---|---|
| `overview` | Net worth, its history, `made_of` and `parts` are the chosen part's alone, with no `shared` totals; `stale` names only its holdings; `latest` is the narrowed journal's newest five; `review.waiting` counts the rows on the viewer's desk on its accounts. |
| `accounts` | Its accounts alone, in the same groups; `total` adds up those listed; `withheld` is empty. |
| `transactions` | Its accounts' rows (below); `within` reads within the narrowed set. |
| `holdings` | Its investment accounts alone, `allocation` of them; `withheld` is empty. |
| `statement_summary`, `income_statement`, `balance_sheet`, `year_by_year` | The statements over the chosen part alone (below). |
| `spending` | The month over the chosen part alone, usual month and twelve months included, as its statements read it. |
| `categories` | The same categories, labelled, grouped and ordered as for `all`, each with the Spending screen's figures under the narrowing, null where the chosen part books nothing to it. |
| `review` | The rows on the viewer's desk whose account is one of the chosen part's, grouped, counted and summed as the `account` filter already narrows them; a part the viewer does not review has an empty queue. A group's `one_decision` is of the part's rows alone: what is learned is learned per exact owners, so a group can hold one suggestion on Mine's rows and another on a joint row, and be one decision under each choice and not under `all`. So the app sends `accept_group` the `whose` it showed the group under, and the desk it is decided on holds the chosen part's rows alone, as the queue did: the group is accepted part by part, never all at once, a row named outside the part is left as it is and counted as changed, and asked without `whose`, an accept is decided over the whole group as it always was. |

`account`, `review_row`, `review_sitting`, `where`, `entry`, `kept`, `price_history`, `banks` and every first-run and ledger screen do not take `whose`: each is one thing already, or not of the books, and is `missing` when asked with it.

How a row reads under a narrowing is how it reads to a viewer who sees the chosen part's accounts alone:

- A row is in the journal when it moves money in one of the chosen part's accounts.
- A move between one of them and an account outside the part, the viewer's own or not, reads as the journal has always read a move to an account it does not read: a `transfer` whose outside side is one side `elsewhere`, by the amount the whole journal gave it, never named, so `sum` counts it as money in or out of the part.
- A move of an account hearth does not see (`seen: "moves-only"`) whose other side the narrowing leaves out is that account's move alone, told as it always is told on its own: "Transfer from another account" or "Transfer to another account", by the way it moved.
  It is the statements' existing rule, "moved to or from accounts outside the statement", applied to the chosen part: a narrowed figure never counts a move to a part beside it as spending or income, as spending counts only `Books.spends` over the part's own accounts.
- A move between two of the chosen part's accounts names both and nets to nothing.
- A row waiting to be told where its money went is on the desk of its own account's part, and "Where did it go?" groups the rows the narrowed queue holds, each answered as it is under `all`.
- A joint account is counted whole in the joint choice it belongs to, and in no other; nothing is apportioned to its owners, as nothing anywhere is.
- `within: "statements"` and `"across"` read the chosen part as the statement's edge, and `"yours"` the viewer's own accounts within it, so a figure's lead opens onto exactly its rows.
- An `account` outside the chosen part is `missing` under it, as it is not among the accounts the answer reads.

The caveats each read of the chosen part alone:

- `unreviewed`: how many of its rows nobody has checked, and what rests on them; the chosen part is always one whose review state the viewer may know, as they read it in full.
- `leaves_out`: its accounts hearth does not see, by count ("2 accounts hearth does not see", "1 of the joint accounts hearth does not see"); `awaiting`, its balances not known yet.
- `without`: empty, as nothing in a narrowed answer is held back from the viewer; what is not in it is out by their choice, which `whose.chosen` says.
- Stale prices: only its holdings', counted and named; where its data ends, only its accounts'.
- The overview's month figures that rest on review (`review.spending`, `review.unplaced_spending` and the rest) are of the viewer's own month, the accounts they alone own: told under `all` and `yours`, and null under any other choice, where the Spending screen's own `unreviewed` is the figure.
  `review.own_month` says whether they are told, and `review.own_month_said`, where they are not, says why in the engine's words, so the app draws a sentence where they would be, never an empty place.

Every figure that leads somewhere leads under the same narrowing: each entry of `asks` and each `sheet` lead carries the `whose` it was worked out under, so a figure opens onto exactly the rows and the sheet that make it up.

#### How the choices foot

Every household figure is a written sum of leaves (`hearth.amounts`): one account's holding of a commodity on a day, or its money under one line over one period, each rounded once.
A narrowed figure is the written sum of the same leaves over fewer accounts, so the choices other than `all`, which never share an account, add up exactly, leaf for leaf, to the figure over the parts the viewer reads in full:

- Net worth, each balance sheet line and group, each statement line, each category's month and twelve months of spending, the accounts list's total and each holdings total: the narrowed figures add up to `all`'s figure exactly where `all` adds up the parts read in full alone.
- A move between two chosen parts is a move across on each, one in and one out, which cancel in the sum of the choices, as it is no line of `all`.
- What cannot add up, and is said so here rather than made to: Overview's net worth and Accounts and Holdings under `all` also hold parts seen only in total or by balance, which no choice holds, so the choices add up to `all` less those parts; the journal under `all` also holds rows of a part whose transactions alone are shared; a usual month is a mean, written once over its own scope, and a savings rate, a share and a price are ratios, none of which adds up across choices.

#### Statements

`access.may_read_statements` decides the parts of a viewer's statements once, before any figure (`statements.scope`).
A narrowing is chosen from those parts and applied right after that decision, still before any figure: the scope it leaves is one part the gate let in, so no figure of it, and no difference of two choices, two periods or cost against market value, holds anything of a part left out.
The floor of a statement's days is of what it reads, so a narrowed statement may begin later than the whole one, and a period before it is `missing`, as it is for `all`.
`scope.parts` names the chosen part; `shared`, another part's shared net worth total, is `all`'s alone.

#### Proving it

- `tests/native/test_doorway.py` asks every screen that takes `whose` under every choice of every member, under every sharing scenario, plainly and narrowed every way the crawl narrows it, and holds each answer to every rule the whole answers are held to: no secret the viewer may not see, no number of a sequence, no word of the household the whole view does not tell, and no row of a narrowed journal that is no row of the whole one.
- `tests/test_architecture.py` holds `Disclosure.narrowed` to being the one place a view is narrowed: only `hearth.native.narrowing` calls it, and no page or other part of disclosure cuts a household's parts.
- `tests/native/test_click_through.py` follows every lead of every narrowed answer under every choice, for every member under the sharing that offers each a different set of choices, and in households with money in two currencies, one carried on from its own ledger, and the sample: each lead must ask the same `whose`, and what it opens must add up to the figure clicked, in every currency.
- `tests/native/test_whose.py` holds the choices and their labels; a pair of households alike but for other members' private accounts, rows, a joint set the viewer is not in and a connection, which must tell the viewer the same choices, by the same tokens, and the same narrowed answers, byte for byte; the choices adding up to `all`; a move between two choices, which is spending in neither; forged, stale and another member's tokens, `missing` on every screen; and what a narrowed answer costs, counted with `tests/work.py`, never timed: the journal under a narrowing grows with the chosen part's rows alone, and no narrowed answer costs much more than the whole one, Categories working out the whole month beside the narrowed one to keep its list.

The owner's calls, taken as recommended: another member's part is a choice only where they share everything, and a part shared in total alone is never one, leaving every narrowed screen without a word of it; under a choice other than everything or Mine, Home's figures of the viewer's own month are not told, and says why; and a joint choice names its other owners only where the viewer is in more than one joint set ("Joint" in the mock's household).

## Connecting a bank from the app

The owner decided on 2026-12-07 that a click on "Connect a bank" in the Mac app is the approval for that one Plaid link, for that one bank and nothing more.
Syncing still follows the Settings switches, and removing a bank stays terminal-only.
The engine's part is `hearth.native.linking`, `Connector.start_hosted` and `Connector.follow_hosted`; the app's is `HearthKit.ConnectFlow` over `HearthKit.LinkWire` (`apple/README.md`, "Connecting a bank").
The web pages still connect a bank as before, on `/connect/link`, under `hearth serve --approve-plaid link --approve-plaid read`.

### What it keeps

- The bridge opens no port, and is never approved for `link` or `remove`: approval is decided by how a process starts, never on the wire (`hearth.plaid.approval`).
- An Item enters hearth only through `Connector.finish_link` or `Connector.adopt`, sealed with `TokenVault.put` and registered with `Registry.add`.
- A token, a key or a password is never a command-line argument, and never logged.
- A bank's sign-in page never runs inside hearth's own process, so the mock's promise that hearth never sees a bank password stays true.
- Every sync goes through `hearth.refresh.sync_then_recompute` and says whether the books now hold it.

### Plaid's Hosted Link, in the person's own browser

The engine asks Plaid for a Link token with an empty `hosted_link` object, which comes back with a `hosted_link_url`, and the app opens that address in the person's default browser.
Plaid hosts Link there, OAuth banks included, on its own domain, so hearth sends no redirect URI, registers no address and serves no page.
Plaid's default lifetime for the address is kept, 30 minutes, which is the Link token's too.
The engine learns how the session ended by asking Plaid, `/link/token/get`, every three seconds (`HOSTED_POLL_SECONDS`) until the session ends or its address expires, and on success calls the very `finish_link` the web's `/connect/exchange` calls, with the public token Plaid returned in the session's `results.item_add_results`, or in the older `on_success` Plaid still sends some accounts.
So the public token goes from Plaid to the engine, server to server, and never through the app, the wire, a browser of hearth's or a port.
The address the app opens holds a single-use Link token that expires, which is no credential to anyone's money.
Its cost: Plaid says Hosted Link converts worse than its SDKs, which have no macOS build; a browser tab the person comes back from; and polling.

The fallback, if Hosted Link fails a live OAuth bank, is the existing `/connect/link` page served on this Mac for the length of one connection.
It reuses every page and the OAuth return already proven, but opens a port while it runs, the browser holds no session so the person signs in again there, and Plaid's production OAuth with a redirect needs HTTPS on `localhost`, which needs a certificate the Mac's browsers trust on every Mac.
An embedded web view was rejected: the bank's sign-in page would run inside hearth's own process, Plaid advises against its web SDK in a web view, and some banks refuse OAuth inside one.

### `hearth link`

The bridge stays unapprovable for `link`, word for word.
One short-lived process is: `hearth link --approve-plaid link --approve-plaid read`, started by the app once per click on "Connect a bank", with no other argument, so its argument list holds no token, key or password.
It refuses to start approved for anything else, or for less.
It opens the household in `HEARTH_DATA_DIR`, as `hearth bridge` does.

- The person's click is the approval for that one connection: the first time, the app shows a native confirmation that says what it spends, "Connecting a bank uses one of your Plaid account's connections (6 of 10 left)", from the `plaid` screen's `remaining`; after that the button is plain.
- It speaks the bridge's wire (`hearth.native.stdio`) on its own standard input and output, and builds no `Doorway`, answers no ask and tells nothing of the household: it can only connect a bank for the member signed in to it.
- Every check `start_link` makes is made first, before Plaid is asked anything: which Plaid account (`no_keys` while the member has saved none), a connection left (`no_slot`), and approval.
- It neither syncs nor recomputes.
  `finish_link` records the Item without starting its first sync, used only here; the serving bridge sees it through `books.standing`, which holds every connection, and syncs it through its own `Refresher`, and so through `sync_then_recompute`, if it is approved for `read`, the person's Settings switch: `Refresher.take_up` syncs a connection whose history is still arriving at once, then after each of the waits a page's follower keeps (`check_waits`), for six hours.
  If the bridge is not approved to read, Banks says the bank is connected and its history comes once the person allows Hearth to ask their banks.
- Quitting the app ends it by a signal, and its session is revoked all the same.

#### The wire

1. `{"id": 1, "sign_in": {"username": "avery", "password": "..."}}`, told `{"id": 1, "outcome": "signed_in"}`, or `rejected`, `throttled` or `must_change_password`, as a bridge's sign-in is (`hearth.native.signing`).
   It takes exactly one sign-in: any outcome but `signed_in` ends the process.
   Before it, an ask is told `{"state": "signed_out"}` and an act `signed_out`.
2. `{"id": 2, "act": "connect"}`, exactly once, taking nothing.
   It is told `{"id": 2, "outcome": "opening", "url": "https://hosted.plaid.com/...", "resumed": false}` once Hosted Link is ready at that address, and then, under the same number, one final outcome:
   - `{"id": 2, "outcome": "connected"}`: the bank is connected and recorded, every bank the address connected taken in.
   - `closed`: Link closed before the person signed in anywhere, so nothing was made and no connection used; or another `hearth link` of the member's finished the session meanwhile and recorded no bank of it.
   - `left`: Link closed after a bank's own sign-in opened, or at a later step, so Plaid may count a connection hearth never received; it carries `code` and `request`, Plaid's error code and request id, each null where Plaid gave none.
   - `failed`: Link, or Plaid when asked, stopped on an error, with `code` and `request` as `left` has them, for instance `{"id": 2, "outcome": "failed", "code": "INSTITUTION_DOWN", "request": "a1b2c3"}`.
     One code is hearth's own, `HEARTH_CLAIM_LOCK`, before Plaid is asked anything: something other than a plain file of this user's is where the member's claim lock is kept, `hosted-links/` in the data directory, which hearth keeps private as it does its other folders.
   - `expired`: the address expired before any session of it ended, or a bank it connected can no longer be taken in, its public token expired or Plaid failing to exchange it until it did.
   - Before anything is opened instead: `no_keys`, the member has no Plaid account to connect through, or `no_slot`, it has no connection left.
   Then the process revokes its session and exits.
3. While Link is open, another `connect` or a second `sign_in` is told `not_allowed`, an ask `{"state": "missing"}`, any other act `missing`, and a `sign_out` ends it, told `signed_out`.
   Plaid is asked every three seconds, and whether the member is still signed in checked as often, each to a deadline no line moves, so nothing the app sends asks Plaid more often or less, or puts off noticing a sign-out.
   While another `hearth link` of the same member's is asking Plaid for a session, `connect` is told nothing until that one is sealed, and then `opening` with its address and `"resumed": true`.
   If standard input closes, or the member is signed out everywhere meanwhile, it stops at once, revokes its session and exits, the session left sealed.

None of these answers carries a figure, a name or anything of the household.

#### Finishing a connection later

Quitting while Link is open is the one moment Plaid holds what hearth does not: once a person allows access at their bank, the Item may exist at Plaid, and may be counted against the Plaid account, before hearth exchanges its public token.
`/link/token/get` keeps a session's result for six hours after it ends, so `Connector.start_hosted` seals the Link token and the address in the vault, beside a row of `hosted_links` naming the Plaid account and when the address expires, before the address is handed out.

The row is claimed first, before Plaid is asked for a session: one row per member, taken by the table's own key while the claiming process holds the member's claim lock, an exclusive lock on a file in the data directory (`claim_lock`), from the claim until the session is sealed or given up, so two clicks at once make one session, never two.
A `hearth link` that finds the row claimed and not yet sealed tries the lock without waiting for it: held, the claiming process lives, so it waits however long Plaid takes, which Plaid's own call timeouts bound, then follows that session as a resumed one, and Plaid is asked for no second token; free, the claiming process has ended, however it ended, as the system lets a lock go with its process, so the claim is taken over at once.
No clock decides it, so neither a Mac asleep through a Plaid call nor a clock set back can make two sessions of one or keep a dead claim.
The lock is opened never through a link and never left open in a child process.
Forgetting a session takes away its seals before its row, and whoever holds the lock takes away any seal of the member's no row names, so a process killed while forgetting leaves nothing behind.
Each session's Link token and address are sealed under its own claim, and the address is handed out only once the row is sealed as that claim's; a process that finds its claim gone before sealing takes its seals away, never tells its address, and follows the session the row holds instead.

A session is forgotten no later than the moment it can no longer succeed:

- once it is known to have ended without a bank, or with every bank it connected taken in;
- once its address has expired with no session of it ended;
- once Plaid refuses every public token it holds as one it will never exchange, `INVALID_PUBLIC_TOKEN`, expired, unknown or already exchanged, told `connected` if hearth recorded a bank of it, by a `hearth link` killed before it could forget it, else `expired`;
- and whatever else, once its address and then a public token's thirty minutes have passed (`PUBLIC_TOKEN_LIFE`), as Plaid's last public token of it is made by the time its address expires.

Until then, a session Plaid could not be asked about, or whose exchange Plaid failed for a while, stays sealed to be asked again, told `failed` meanwhile.
A bank whose public token expired before hearth exchanged it is one hearth can never reach: if Plaid made and counts its Item, only Plaid's dashboard can remove it.
So is one Plaid exchanged for a `hearth link` killed before it recorded the Item: hearth holds no access token for it, and the session is told `expired`, the honest answer.
Whether a session connected a bank is read only from what it recorded itself, `hosted_link_items`, written in the very transaction that records each Item it took in, so a bank connected another way meanwhile never stands for one it lost.
Every session of the address is read, and every bank any of them connected is taken in, each through `finish_link`: the first whatever it costs, as its connection was checked when the address was made, and each after it only while a connection is left; one there is no connection left for is not exchanged, and the runtime log says so by its code alone, `NO_SLOT`.
The connections left are counted, not reserved, so a connection made meanwhile through a Plaid account the household shares may take the last one first; Plaid holds the real limit and refuses past it.
While one waits, the `setup` screen says `"link_waiting": true`, and "Finish connecting" starts `hearth link` again, which signs in and sends the same one `connect`.
`connect` finishes the waiting session rather than opening another (`Connector.start_hosted`), so a connection is never spent twice, whatever the app shows, and every process still takes exactly one act:

- a session that already connected a bank is told `connected` at once, without `opening`, and exchanged;
- one that ended without a bank is told how, and forgotten;
- one still open is told `opening` again with the same address and `"resumed": true`, and followed as before;
- one whose address expired is told `expired`, and forgotten.

A process that follows a session another finished meanwhile is told how it ended all the same: `connected` if a bank of it is recorded, else `closed`.
A member's waiting session is theirs alone: another member's `connect` starts their own, and nothing of another's is told.
This path is the one exception to "hearth keeps no Link token" (`docs/connections.md`).

#### The stand-in

With hearth's stand-in for Plaid, `hearth link` opens no browser: `opening` carries `"banks": [{"name": "Lakeside Bank", "id": "ins_lakeside"}, ...]`, the stand-in's invented banks as `/connect/link` offers them, in place of `url`.
The app says which the person chose with `{"id": 3, "choose": "ins_lakeside"}`, or `{"id": 3, "choose": null}` for closing Link, told `{"id": 3, "outcome": "chosen"}`, or `missing` for a bank not offered; a real Plaid account is never told a choice.
The stand-in then reports the session as Plaid would, and its end is learned through the same `follow_hosted`.

The demo founds its household in a directory the app names, so a second process can open it:

```sh
hearth demo --bridge --from-zero --dir DIR [--connected] [--approve-plaid read ...]   # DIR empty
hearth demo --link --dir DIR                                                             # per click
```

`--dir` keeps the demo's vault keys in `DIR/demo-keys.json`, which marks the directory as a demo's, and the household in `DIR/household`; whoever made `DIR` removes it.
Started again on a `DIR` it founded, the demo opens that household again rather than founding one, signed out until its founder signs in, and connects nothing for `--connected`, so the app can start its engine again approved for what the person allowed since, as it does a household's own.
`hearth demo --link --dir DIR` refuses a directory without that file, so it never opens a real household, and refuses every other option.
Its own stand-in makes the Item, and the bridge's stand-in takes it up when first asked with its access token, which says what it is (`FakePlaid._taken_up`).
Without `--dir`, the demo's bridge stays in a directory of its own, and nothing can connect a bank to it from another process.

### Proving it

- `tests/native/test_linking.py` speaks the wire line by line for every outcome, against the stand-in posing as Plaid's API and as itself: a bank connected, recorded and not synced; closed, left and failed by status, event and code; expired; `no_slot` and `no_keys` before Plaid is asked; unapproved linking refused before any call; one sign-in and one act, a second of either refused; the session revoked however the process ends, standard input closing mid-poll among them; a session finished by a second run after the first was killed; a session forgotten once it can no longer succeed, a public token expired, already exchanged, or failing until past its life; two runs at once on threads of their own sharing one session, a claim waited on while a real process holds its lock and taken over at once when that process is killed or holds none, whatever the clock reads, and a claim lost before sealing never handing out its address; a bank connected another way never standing for one a session lost; waits to a deadline whatever lines arrive; a session finished by another run meanwhile told how it ended; every bank of every session taken in while connections are left; a member connecting for themselves alone; the Link token in no answer but `opening`'s address, in no log line and nowhere plain in the database; and two households alike but for what other members hold told exactly the same.
- `tests/plaid/test_hosted.py` holds the client's reading of `/link/token/get`, the stand-in's Hosted Link, another stand-in taking up an Item, and the bridge's `Refresher.take_up`.
- `tests/test_architecture.py` holds that only `hearth.native.linking` and `hearth.web.routes.connect` call `start_link`, `start_hosted`, `follow_hosted` or `finish_link`, beside the connector's own `follow_hosted` and the demo's seeding through the stand-in, that only `hearth.native.linking` calls `start_hosted` and `follow_hosted`, and that only `hearth.cli` imports it.

### What needs the owner at a keyboard

Each step is a live call that needs its own approval, and each spends at most one connection.

1. Sandbox: sandbox keys, `hearth link` approved for `link` and `read`, Hosted Link in the default browser, one OAuth institution and one without OAuth.
2. Whether the household's Plaid plan allows Hosted Link at all, which may need a word with Plaid.
3. Production, one bank without OAuth: a connection spent, history arriving, the first sync through the bridge.
4. Production, one OAuth bank of the kind that takes over the page: whether Hosted Link needs no redirect address in a desktop browser; if it fails, the fallback above.
5. Production, closing Link after allowing access at the bank, then checking the Plaid dashboard: that the resume path exchanges the Item rather than leaking a connection.
6. Production, quitting the app while Link is open, opening it again within six hours, and "Finish connecting".
7. Production, connecting a bank, quitting before hearth exchanges it, and coming back after its public token expired: whether Plaid made and counts an Item hearth can never reach, and whether the dashboard removes it.
8. Sandbox: whether Plaid allows two sessions under one Hosted Link token, a bank connected in each of two tabs, and whether `/link/token/get` then lists both.

## Signing in to a bank again from the app

The owner decided on 2026-12-08 that a click on "Sign in again" for a bank in the Mac app is the approval for that one Plaid call, for that one bank and nothing more.
It is Link's update mode, which the web pages already use on `/connect/link` for a connection whose bank wants its member to sign in again (`Connector.start_reconnect`), approved there under `link` and `read`.
So it is no operation of its own: the app starts the same `hearth link --approve-plaid link --approve-plaid read`, which takes exactly one act, either `connect` or `sign_in_again`.
The engine's part is `hearth.native.linking`, `Connector.start_hosted(item_id=...)` and `Connector.follow_hosted`.
The app's is the connect flow itself, `HearthKit.ConnectFlow` with the act `LinkAct.signInAgain`, offered on the bank's row in Settings, Banks and wherever else the app says the bank needs its member (`apple/README.md`, "Signing in to a bank again").

### Naming the bank

The doorway names a connection to its own member alone, by a token of theirs: `common.bank`, `told.told_name("bank", item_id, viewer)`, the `id` of each bank on the `banks` screen.
The Plaid Item id is never told, and a token reads differently to each member.
`hearth link` resolves the token it is sent against the viewer's own connections hearth holds and nothing else (`Disclosure.connections` over `RegisteredConnections`, removed ones never among them), comparing each in constant time and never decoding it (`common.bank_of`).
Which act it is comes from the act alone, never from the shape of what it was given: a `sign_in_again` given null, nothing, or anything but `{"bank": token}` names nothing, and never opens a new connection.
Another member's connection, by the token told them or one made for the viewer, a removed connection, a forged token, a token of no shape and a request naming nothing are one answer, `missing`, before Plaid is asked anything, and the process ends as after any act.
`Connector.start_hosted` asks again of the Item it is given, and raises `Concealed` for one that is not the viewer's own (`_own_item`), which `hearth link` tells as `missing` too.
Only then, of the viewer's own connection, is it asked whether its bank wants a sign-in at all: one that does not is told `not_needed`, which says nothing of anyone else, with no Plaid call, no claim and nothing noted.

### The wire

1. One `sign_in`, as for `connect`.
2. `{"id": 2, "act": "sign_in_again", "with": {"bank": "K7QW2M4XRT5PZB3N"}}`, exactly once.
   It is told `{"id": 2, "outcome": "opening", "url": "https://hosted.plaid.com/...", "resumed": false}`, and then, under the same number, one final outcome:
   - `connected`: the person signed in at their bank, and the connection is working again.
   - `closed`, `left`, `failed` and `expired`, as for `connect`, the connection still wanting its member to sign in.
   - Before anything is opened instead: `missing` or `not_needed` (above), `no_keys`, the Plaid account the connection was made through is no longer the member's, `failed` for a Plaid refusal or a run not approved, or `busy` (below).
   It never says `no_slot`: signing in again uses no connection.
3. While Link is open, another `connect` or `sign_in_again` is told `not_allowed`, as a second `connect` is, and everything else is answered as it is while connecting.

On the stand-in, `opening` carries `"banks"` with the one bank, `{"name": "Pinecone Card", "id": "ins_pinecone"}`, and `choose` with that id signs in, `null` closes Link, and any other is `missing`.

### What it does

- The Link token is made with the connection's own access token, which goes from the vault to Plaid in the request and nowhere else: never on the wire, a command line, a log line or plain in the database.
- No products and no history are asked for again (`PlaidClient.create_hosted_link(access_token=...)`), nothing is exchanged and no Item is made, so no connection is used; the Link token is made through the Plaid account the connection was made with, as `start_reconnect` makes it.
- A session that finished holding a public token signed the person in: `Registry.signed_in_again` sets the connection working and notes when (`signed_in_at`).
  It does so only while the member's `hosted_links` row still holds the session's claim, forgetting the row and recording the claim in `hosted_link_items` in that one transaction.
  So a process that follows the session after another took its end, as Plaid tells a finished session for six hours and nothing is exchanged to refuse a second, changes nothing and is told how it ended (`_settled`), `connected`.
  Any public token of it is dropped unexchanged, as Plaid's update mode needs none exchanged.
- A session that finished holding neither a public token nor Link's exit says nothing of how it went, and the connection is never marked working on that alone.
  Plaid is asked how the Item itself stands, `/item/get` under the `read` the process holds (`Connector._settle_unsaid`), logged by its path, outcome and request id as every call is: working again only if the Item carries no error, `closed` while it still wants a sign-in, whether Plaid refuses the read for it or tells it as the Item's own `error`, and `failed`, with Plaid's code, for any other error or no answer at all, which changes nothing and keeps the session sealed to be asked again while it can succeed.
- It neither syncs nor recomputes.
  The change of state is part of `books.standing`, and `Refresher.take_up` in a bridge approved for `read` syncs a connection signed in again in the last six hours that no sync has finished for since, through `sync_then_recompute`, at once and then after each of `check_waits` until one does; `Registry.synced` clears `signed_in_at`, so whether one has is never a comparison of two processes' clocks.
  A bridge still cannot be approved for `link` or `remove`.

### One session at a time

The member's one `hosted_links` row holds either kind, `item_id` naming the connection a session signs in again and null for a new one, so one live session of either kind per member, under the same claim lock.
A waiting session is resumed only as the same kind for the same bank: `sign_in_again` for the bank it signs in finishes it as `connect` finishes a waiting connection, with `"resumed": true` and the same address.
A waiting session of the other kind, or signing in another bank, is never resumed as this one: the act is told `busy` and Plaid is asked nothing, while that session can still succeed.
One that can no longer succeed, past its address's expiry and a public token's life, its Plaid account no longer the member's, or the connection it signs in removed, is forgotten instead and the act carries on.
A sign-in waiting can succeed only while its connection still wants a sign-in: signed in another way meanwhile, it is forgotten like one that expired.
The `setup` screen's `link_waiting` is true only for a new connection waiting, and a sign-in waiting is told on its bank, `sign_in_waiting`, each only while its session can still succeed (`Connector._can_succeed`), so a dead session never shows as one to finish.

### The demo

```sh
hearth demo --bridge --from-zero --connected --needs-sign-in --dir DIR   # DIR empty
hearth demo --link --dir DIR                                              # per click
```

`--needs-sign-in` goes with `--connected`: the last of the founder's invented banks, Pinecone Card, then wants its member to sign in again, as a sync told `ITEM_LOGIN_REQUIRED` marks it.
Only hearth's record says so: nothing syncs a connection that wants a sign-in, and the `hearth link` that signs it in again has a stand-in of its own, which takes up the Item when asked with its access token, as the bridge's takes up one `hearth link` made.

### Proving it

- `tests/native/test_linking.py` speaks the wire for every outcome of `sign_in_again`: signed in, with and without a public token, and nothing made, exchanged or synced; a session that said nothing settled by the Item's own status, closed while it wants a sign-in, failed and kept when Plaid cannot say or the run may not read; `not_needed` for the viewer's own working bank and `missing` for another's; a second follower of a session another took the end of changing nothing; `sign_in_again` given null never connecting a bank; `Linker._named` resolving only over the viewer's own connections, and the connector's own checks, each on its own; a waiting session that can no longer succeed never shown waiting; closed, left and failed; expired; a refused call; unapproved, before any call; every name that is not the viewer's own told `missing` alike, asking Plaid nothing and changing nothing; a sign-in left open resumed for its own bank alone, `busy` for a new connection and another bank and the other way round; a session of the other kind forgotten once it can no longer succeed, or once its bank is removed; one finished by another process told `connected`; the access token in no answer, log line or plain in the database; the stand-in's one bank; the `banks` screen's tokens and `sign_in_waiting`; and the demo's two processes, the bridge syncing what `hearth link` signed in again.
- `tests/plaid/test_hosted.py` holds the client's update-mode Hosted Link token and its reading of a finished session's exit, the stand-in's update mode, another stand-in taking up an Item to sign in again, and `Refresher.take_up` syncing a connection signed in again once, for six hours and no longer, never one wanting a sign-in again, and a bounded number of times when every sync fails.
- `tests/native/test_doorway.py`'s crawl holds every answer to telling no other member's Item id and no token of any connection but the viewer's own for their own.

### What needs the owner at a keyboard

1. Sandbox: an Item put into `ITEM_LOGIN_REQUIRED` with `/sandbox/item/reset_login`, then "Sign in again": whether Plaid accepts `hosted_link` together with `access_token`, which its documentation does not say outright.
2. The same: what `/link/token/get` lists for a finished update-mode session, a public token in `results.item_add_results`, the older `on_success`, or neither.
   Hearth reads a public token in either as signed in; with neither, and no exit, it asks `/item/get`, so this check also says how often that extra call is made.
3. The same Item after `/sandbox/item/reset_login`, asked with `/item/get` before signing in again: that Plaid tells `ITEM_LOGIN_REQUIRED` in the Item's `error` with HTTP 200, as its documentation shows, which hearth reads, beside the refusal the stand-in gives.
4. Production, one bank of each kind, OAuth and not, once each.

## The boundary

The doorway is a page by another name, and is held to everything a page is.

- Every answer is built from a view of `hearth.disclosure`, for the one member signed in to the bridge.
  The doorway decides nothing about who may see what.
- Only `hearth.native.bridge` builds a `Doorway`, and only for the member of a live session; `tests/test_architecture.py` holds it to that.
- It imports no ledger reader and touches none of the books' raw data; `tests/test_architecture.py` holds `hearth.native` to the rules it holds `hearth.web` to.
- `tests/native/test_doorway.py` signs in to a bridge as every member under every sharing scenario the page crawl uses, asks every screen, and fails if an answer holds a datum its viewer may not see.
  A new screen is covered the moment it is added to `SCREENS`; one that takes something to narrow it must be named in the crawl's `NARROWED`, or its plain ask is missing and the crawl fails.
  Narrowed screens are asked for every account in the household by id, every member's and the one nobody owns, every category and payee in it, each chip, periods and windows, and every security in it, cash and one nobody holds for a price history, and a narrowed journal must hold nothing the whole of it did not.
  Beside the household's secrets, it looks for each position's units and price as the doorway writes them, which every close of its history is too.
  Every statement is asked for periods that cut months, a single day, a quarter and none, at market value and at cost, split every way, and so is the journal of a statement's rows, by every category; and again, statements alone, with every member sharing every facet but one, for each facet.
  It makes every review decision on every review row in the household and on rows in nobody's books, against every account, as the row said and as it did not, under forged groups, and takes back every ruling: one on anything not on the viewer's desk must answer `missing` and record nothing, and no review screen or decision may name a row on anyone else's desk.
  It asks what a ledger file nobody imported holds, a file that is not a ledger, the household's own ledger where it is inherited, a folder and nothing at all: what only that ledger says is told to an admin alone, and what the file that is not one says to nobody; and it tries to bring a ledger in and to match every account, neither of which may change anything there.
  `tests/native/test_ledger.py` asks the ledger's screens and actions of a household that imported its ledger and connected every member's banks, and fails if a member is told of another member's connections, or the name of an account the evidence points at that is not theirs.
- Anything private answers exactly like something missing.

This is the one place hearth hands figures out as data.
It is not an HTTP endpoint and must not become one: a bridge that listened on a port could be asked by anything on the machine, and the rule that hearth is server-rendered exists to prevent exactly that.

## One shape, checked from both sides

`tests/native/fixtures/overview.json`, `accounts.json`, `account.json`, `transactions.json`, `banks.json`, `review.json`, `review_row.json`, `review_sitting.json`, `where.json`, `holdings.json`, `price_history.json`, `statement_summary.json`, `income_statement.json`, `balance_sheet.json`, `year_by_year.json`, `spending.json`, `ledger.json`, `ledger_check.json`, `matching.json`, `setup.json`, `plaid.json`, `whose.json`, `ready.json` and `decided.json` are example replies, `tests/native/fixtures/outcomes.json` lists every outcome of signing in, `acted.json` every outcome of an action the app decodes, and `first_run.json` how a founding bridge is started and every outcome and refusal of `found`, `add_member`, `plaid_keys` and `claim_accounts`, with example replies, and the steps `setup` names.
The Python tests check that the bridge still answers in their shape; the Swift tests (`apple/HearthKit`) decode the same files.
A change of shape that only one side has been taught fails that side's tests.

## Adding an action

An action is the one kind of request that changes something, so it is added rarely and kept thin.

1. Add its name to `hearth.native.bridge.ACTIONS`, or a review decision to `hearth.native.review.DECISIONS`, and do it through the module that already does it for every other path, never a second way.
2. Anything it does in the background is followed through a screen, never through the action's reply.
3. Teach `apple/HearthKit` its outcomes, and `acted.json` any new one.

## Adding a screen

1. Write the function from `Disclosure` to a JSON object in `hearth.native.doorway` and add it to `SCREENS`, with the reader of what it takes; a view it needs is built in `hearth.disclosure`, never in the doorway.
2. Add an example to `tests/native/fixtures` and a shape test beside the overview's.
3. Add the type that decodes it to `apple/HearthKit`, with a test that reads the same example.
