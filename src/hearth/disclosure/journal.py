"""The journal: every entry the viewer may see, newest first, each with both its sides.

An entry is in the viewer's journal when it moves money in an account whose transactions they
may see. What they are shown of it is what the pages show of its lines (``figures.lines``),
put back together into the one entry they came from:

- Its sides on accounts the viewer may see the transactions of are named, with its categories.
  A transfer between two of them is one entry, shown once, never as money out and money in.
- Its sides on any other account are one side, "another account", whose amount is what the
  named sides already add up to, so it tells nothing they do not.
- A side on an account hearth does not see (`books.unseen`) says only which way money moved,
  as its line does, unless the viewer owns every other side of the entry
  (``access.may_name_other_side``): one member's word for where their money went, and the
  bank's words for it, are their own account's transaction detail.

An opening balance is what an account held before its history, never something that
happened, so it is never an entry (``hearth.plaid.opening``). A balance check is, on the day
it covers, for whoever may see both the account's balance and its transactions: a balance on a
past day is the one less what moved since. Every check the books hold passed, as books that
fail one are not books (``books.compute``).
"""

import heapq
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from beancount.core.data import Balance, Posting, Transaction
from beancount.core.position import Cost

from hearth.accounts import Account
from hearth.books import (
    PADDED,
    REVIEW_EQUITY,
    Books,
    indexed,
    kept_in,
    states_a_balance,
    uncategorised,
)
from hearth.connections import PLAID
from hearth.disclosure.common import Household
from hearth.figures import MOVED_IN, MOVED_OUT
from hearth.merchants import merchant
from hearth.plaid.opening import anchors, held, reconciling
from hearth.reports.common import is_balance_sheet, root, units
from hearth.reports.entries import opens
from hearth.reports.statements import a_row, money_of, unconverted
from hearth.review import hand
from hearth.review.entries import ENTRY_ID
from hearth.review.overlay import WAS_NARRATION, WAS_PAYEE
from hearth.review.pile import LEDGER_BANK, TRANSFER_PENDING, UNRESOLVED, WAITING
from hearth.sharing import Facet

CATEGORY_ROOTS = ("Expenses", "Income")


class Origin(StrEnum):
    ROW = "row"
    """A row hearth booked from a bank, or a ledger set aside, with a review id."""
    BANK = "bank"
    """An entry hearth booked from its banks with no review of its own, a card payment."""
    HAND = "hand"
    """An entry a member made by hand (``hearth.review.hand``)."""
    LEDGER = "ledger"
    """An entry of the household's own ledger."""


def merchant_of(entry: Transaction) -> str | None:
    """The merchant an entry is from, by ``hearth.merchants`` alone, from the words its bank or
    ledger gave it, never a member's own words for it (``review.overlay``)."""
    meta = entry.meta or {}
    payee = meta.get(WAS_PAYEE, entry.payee)
    narration = meta.get(WAS_NARRATION, entry.narration)
    return merchant(
        payee if isinstance(payee, str) else None,
        narration if isinstance(narration, str) else None,
    )


def origin_of(entry: Transaction) -> Origin:
    meta = entry.meta or {}
    source = meta.get("source")
    if isinstance(meta.get("review-id"), str):
        return Origin.ROW
    if isinstance(source, str) and source.startswith(hand.SOURCE):
        return Origin.HAND
    if isinstance(source, str) and source.startswith(f"{PLAID}:"):
        return Origin.BANK
    return Origin.LEDGER


class Kind(StrEnum):
    TRANSACTION = "transaction"
    TRANSFER = "transfer"
    """Money moved between accounts and nowhere else: no category, nothing spent or earned."""
    BALANCE = "balance"
    """A balance check, on the last day it covers."""


class Show(StrEnum):
    """Which entries the journal is narrowed to, beside its other filters: the first four are
    the chips the journal counts (`Counts`); the rest are what a figure leads to."""

    EVERYTHING = "everything"
    UNREVIEWED = "unreviewed"
    TRANSFERS = "transfers"
    CHECKS = "balance_checks"
    REVIEW = "review"
    """The rows waiting on the viewer's own review, the ones Review lists (`Entry.review`)."""
    UNPLACED = "unplaced"
    """The rows nothing has placed yet: waiting against Review's accounts (`pile.WAITING`), a
    category or a transfer's other side, as a statement counts them; each by that part."""
    UNPLACED_OUT = "unplaced_out"
    """Of `UNPLACED`, the money that left the viewer's accounts, each row by that part."""
    UNPLACED_IN = "unplaced_in"
    """Of `UNPLACED`, the money that came in, each row by that part."""
    UNPLACED_SPENDING = "unplaced_spending"
    """The unreviewed rows nothing has said what they were yet (``books.uncategorised``), which
    took money out: in no spending total until placed, as a member's month counts them."""
    UNPLACED_INCOME = "unplaced_income"
    """The same, of rows that brought money in: in no income total until placed."""
    ADJUSTMENTS = "adjustments"
    """The rows against equity outside Review's waiting accounts: a pad or an adjustment after
    an account's rows, what a balance and the books disagree by; each by that part, as why
    net worth changed counts it beside the openings, which no row is (`Other.OPENING`)."""
    MOVED = "moved"
    """The moves between the viewer's own accounts (`TRANSFERS`), each by what moved
    (`Entry.amount`, whichever way): a transfer nets to nothing in `Journal.sum`, so the money
    moved between them is these rows' parts added up."""


UNPLACED = frozenset(
    {
        Show.UNPLACED,
        Show.UNPLACED_OUT,
        Show.UNPLACED_IN,
        Show.UNPLACED_SPENDING,
        Show.UNPLACED_INCOME,
    }
)
"""The shows whose every entry says, and whose sum adds up, only the part of it not placed."""


class Within(StrEnum):
    """Which accounts' rows alone a journal is narrowed to: entries every account of which is
    among them, so no move to an account outside them, and no balance check."""

    STATEMENTS = "statements"
    """The accounts the viewer's statements read (``hearth.disclosure.statements``)."""
    YOURS = "yours"
    """The viewer's own accounts, of which they are the one owner: the rows their own month
    counts (``figures.month_flows``, by who paid)."""
    ACROSS = "across"
    """Not the rows of the viewer's statements' accounts but the moves across their edge:
    entries that move an account the statements read and one they do not, each by what it
    moved the accounts they read (`Entry.part`), as why net worth changed counts them
    (`Other.OUTSIDE`)."""


class Waiting(StrEnum):
    """What an unreviewed entry that has no category yet is waiting to be told."""

    CATEGORY = "category"
    """Where the money went: nothing could be proposed for it."""
    TRANSFER = "transfer"
    """The other side of a card payment, which has not been found yet."""
    DIFFERENCE = "difference"
    """What a balance and the books disagree by, which its member confirms in Review: a
    carried account's difference with its bank as of its cut-over (``books.reconciling``), or a
    count's (``review.hand``). Its side against equity waits too."""


ADJUSTED = "Balance adjustment"
"""What an entry a `pad` made is called in the journal, whose own words are beancount's."""

CONFIRMED = frozenset({LEDGER_BANK, hand.DIFFERENCE})
"""What a balance and the books disagree by is booked against, a carried account's with its
bank and a count's, each a row waiting in Review to be confirmed (`Waiting.DIFFERENCE`)."""

DIFFERENCE = "Difference with the bank"
"""What a carried account's difference with its bank is called in the journal."""


class Checked(StrEnum):
    BANK = "bank"
    """The balance its bank reported, which hearth checks the books against."""
    BROKERAGE = "brokerage"
    """What its brokerage reported the account holds."""
    BOOKS = "books"
    """A check the books hold, such as a statement's closing balance."""
    COUNT = "count"
    """What a member counted the account kept by hand held: their word, never a bank's."""


@dataclass(frozen=True, slots=True)
class AccountRef:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class Side:
    """One side of an entry: an account the viewer may see, a category, money still waiting
    to be told where it went, or another account."""

    amount: Decimal
    account: AccountRef | None = None
    category: str | None = None
    waiting: bool = False
    elsewhere: bool = False
    currency: str | None = None
    """The currency of its amount where nothing converts it into the journal's: a part of a
    row on a category its journal is narrowed to, told as it is and in no sum
    (`_Reader.unconverted_on`); None for every side in the journal's own."""


@dataclass(frozen=True, slots=True)
class Entry:
    kind: Kind
    date: date
    payee: str
    narration: str
    accounts: tuple[AccountRef, ...]
    """The viewer's accounts it moved, money out first: a transfer's from and to."""
    category: str | None
    """Its one category, when it has exactly one."""
    unreviewed: bool
    amount: Decimal
    """What it did to the accounts it names: for a transfer between two of them, what moved."""
    sides: tuple[Side, ...]
    waiting: Waiting | None = None
    checked: Checked | None = None
    review: str | None = None
    """The review id of an unreviewed row the viewer may review, which decides it from here;
    None for anyone else, and for every row nobody is waiting on."""
    entry: str | None = None
    """The id of an entry on the viewer's own desk of entries to change, which changes it
    from here; None for anyone else, who may not change it (``review.entrydesk``)."""
    reconciling: bool = False
    """A check of its bank's balance that the books meet only by an entry reconciling the
    imported ledger with the bank, which nobody has confirmed yet (``books.reconciling``): it
    is not shown as matching its bank."""
    part: Decimal | None = None
    """For a journal narrowed to `Filter.categories` or a `Filter.category`, the part of
    `amount` booked to them, in its sign: of an entry split across categories, only what a
    statement's line or row adds up."""
    balance: Decimal | None = None
    """For a journal narrowed to one account whose running balance may be told (`running`),
    what the account held once this entry was booked; for a balance check, what it held as
    the check's day began, which the check says too. None anywhere else."""
    merchant: str | None = None
    """The merchant it is from (`merchant_of`), never told: what `Filter.merchant` keeps."""
    origin: Origin | None = None
    """Where it came from, never told on its own: a review row, a bank's pair, an entry made
    by hand, or the household's ledger."""
    waits: tuple[Decimal, Decimal] | None = None
    """What of it waits against Review's accounts (`pile.WAITING`), money out and money in,
    each as an amount of money; None where nothing does."""
    unresolved: Decimal | None = None
    """Of an unreviewed row nothing has said what it was yet (``books.uncategorised``), what
    waits against `pile.UNRESOLVED`, positive for money out; None for every other entry."""
    adjusts: Decimal | None = None
    """What it booked against equity outside Review's waiting accounts (`Show.ADJUSTMENTS`),
    in the ledger's signs; None where it booked nothing there."""
    currency: str | None = None
    """What its amounts are in, where that is not the journal's (`Journal.currency`): money in
    a currency nothing converts into the journal's, told as it is, and in no `Journal.sum`."""

    @property
    def suggested(self) -> bool:
        """Whether its category is one hearth suggested, which nobody has checked yet."""
        return self.unreviewed and self.category is not None

    def categories(self) -> tuple[str, ...]:
        return tuple(s.category for s in self.sides if s.category is not None)

    @property
    def left(self) -> frozenset[str]:
        """Each currency nothing converts that one of its sides is told in."""
        return frozenset(s.currency for s in self.sides if s.currency is not None)


@dataclass(frozen=True, slots=True)
class Filter:
    start: date | None = None
    """The first day; None for the first of the books' year."""
    end: date | None = None
    """The last day; None for the books' own day."""
    account: str | None = None
    """An account's id; one the viewer may not see the transactions of is not there."""
    category: str | None = None
    """A category's ledger name, which takes in the categories beneath it: an income statement's
    row, whose entries each say the part of them booked to it or beneath it."""
    text: str | None = None
    """Words to find in a payee or a description, in any case."""
    show: Show = Show.EVERYTHING
    categories: tuple[str, ...] = ()
    """Categories by their ledger names, each exactly: an entry booked to any of them is kept,
    as a statement's line adds up the rows of every category in it."""
    within: Within | None = None
    """Only the rows of those accounts (`Within`): entries every account of which is among
    them, so a figure opens onto exactly the rows it adds up."""
    market: bool = True
    """Of the moves across a statement's edge (`Within.ACROSS`), whether each row's part is
    what it moved at market value, as the statement asked so says, or at cost: a security
    moved in kind is valued as the statement's own ledger values it (``Ledger.moved``)."""
    merchant: str | None = None
    """Only the entries of one merchant, as ``hearth.merchants`` names it from the bank's own
    words, or the ledger's."""
    among: tuple[str, ...] = ()
    """Only the entries moving one of these accounts, by id: a merchant's rows on the accounts
    a row's suggestions learn from (``native.review``)."""
    security: str | None = None
    """Of a journal narrowed to an `account`, a commodity it holds: only the entries that moved
    it on the account, each by the units of it they moved there (`Entry.part`), which `sum`
    adds up, so a holding opens onto exactly the rows its units are made of (`held_by_rows`).
    No balance check, which moves nothing."""
    cost: bool = False
    """Of a journal narrowed to an `account`, each entry by what it moved there at cost, money
    at itself and a lot at what it cost, of the `security` alone where it names one: the rows
    an account's or a holding's cost is made of, from the entries that bought its lots."""


@dataclass(frozen=True, slots=True)
class Counts:
    """How many entries each of `Show` would leave, under the journal's other filters."""

    everything: int
    unreviewed: int
    transfers: int
    balance_checks: int


@dataclass(frozen=True, slots=True)
class Journal:
    start: date
    end: date
    currency: str
    """What every amount of it is in: the books' currency, or, for one account's own journal,
    the account's (``books.kept_in``)."""
    counts: Counts
    total: int
    """How many entries the whole filter leaves; `window` is the part of them asked for."""
    offset: int
    window: tuple[Entry, ...]
    sum: Decimal = Decimal(0)
    """What every entry the filter leaves moved in and out of the viewer's accounts, net, or of
    the one account it is narrowed to; narrowed to categories, what their parts add up to. A
    balance check moves nothing, and a move between two of the viewer's accounts nets to
    nothing unless the journal is narrowed to one of them. Never an entry in another currency
    (`Entry.currency`), which `left_out` counts."""
    left_out: tuple[tuple[str, int], ...] = ()
    """How many of the entries the filter leaves `sum` leaves out, by the currency each is in:
    money nothing converts into the journal's currency, so never a silent omission."""


def journal(
    h: Household,
    accounts: Sequence[Account],
    narrowed: Filter,
    *,
    offset: int,
    limit: int,
    account: Account | None,
    within: frozenset[str] | None = None,
    changes: Collection[str] = (),
) -> Journal:
    """The entries `narrowed` leaves, newest first, `limit` of them from `offset`. `account`
    is the one `narrowed` names, which the caller has made sure the viewer may see into;
    `within`, for a journal narrowed to some accounts' rows (`Filter.within`), those accounts;
    `changes`, the id of every entry on the viewer's own desk, the only ids it is told."""
    books = h.books
    start = narrowed.start or date(books.as_of.year, 1, 1)
    end = narrowed.end or books.as_of
    one = account is not None and within is None
    # One account's own journal is in its own currency; any other, the books'.
    shown_in = kept_in(books, account.ledger_account) if one and account else books.currency
    reader = _Reader(h, accounts, changes, None if shown_in == books.currency else shown_in)
    reader.narrowed = narrowed
    found: list[tuple[tuple[date, int, int], Entry]] = []
    last = end + timedelta(days=1)
    places = _places(books, account, start, last) if one else _seen(books, reader.sees, start, last)
    for index in places:
        entry = books.entries[index]
        if (
            isinstance(entry, Transaction)
            and start <= entry.date <= end
            and _told(books, index, one)
        ):
            if within is not None and narrowed.within is Within.ACROSS:
                if _crosses(entry, within):
                    across = reader.across(entry, within, index, market=narrowed.market)
                    found.extend(((entry.date, 0, index), e) for e in across)
                continue
            if within is not None and not _read_by(entry, within):
                continue
            if narrowed.merchant is not None and merchant_of(entry) != narrowed.merchant:
                continue
            if _held(narrowed) and account is not None:
                moved = reader.moved_on(entry, account, narrowed.security, cost=narrowed.cost)
                found.extend(((entry.date, 0, index), e) for e in moved)
                continue
            found.extend(((entry.date, 0, index), e) for e in reader.entries(entry))
        elif isinstance(entry, Balance) and within is None and not _held(narrowed):
            check = reader.check(entry)
            if check is not None and start <= check.date <= end:
                found.append(((check.date, 1, index), check))
    found.sort(key=lambda pair: pair[0], reverse=True)
    kept = [(key, _part(e, narrowed)) for key, e in found if _keeps(e, narrowed, account)]
    counts = Counts(
        everything=len(kept),
        unreviewed=sum(1 for _, e in kept if e.unreviewed),
        transfers=sum(1 for _, e in kept if e.kind is Kind.TRANSFER),
        balance_checks=sum(1 for _, e in kept if e.kind is Kind.BALANCE),
    )
    shown = [(key, e) for key, e in kept if _shows(e, narrowed.show)]
    window = shown[offset : offset + limit]
    # Only the entries the window holds are told their running balance: one lookup each.
    balance = running(h, account) if account is not None and one else None
    return Journal(
        start=start,
        end=end,
        currency=shown_in,
        counts=counts,
        total=len(shown),
        offset=offset,
        window=tuple(
            e if balance is None else _ran(e, balance(key[0], key[2])) for key, e in window
        ),
        sum=sum((_moved_by(e, narrowed) for _, e in shown), Decimal(0)),
        # Every listed row whose money is wholly in a currency nothing converts, and every
        # one with a side told in such a currency, once for each currency: with `sum` and
        # `total`, accounting for every row listed.
        left_out=tuple(
            sorted(
                Counter(
                    c for _, e in shown for c in ({e.currency} if e.currency else set()) | e.left
                ).items()
            )
        ),
    )


def _told(books: Books, place: int, one: bool) -> bool:
    """Whether the journal shows the transaction at `place`: never an opening balance, but an
    adjustment after an account's rows (`EntryIndex.adjusts`), and a carried account's
    difference with its bank wherever it is not that account's own running journal, which
    starts from it (`opening`), so everything that waits in Review is a row of it."""
    entry = books.entries[place]
    assert isinstance(entry, Transaction)  # noqa: S101 - asked only of transactions
    if not _opening(entry) or place in indexed(books).adjusts:
        return True
    return not one and reconciling(entry)


def _seen(books: Books, sees: Collection[str], start: date, end: date) -> list[int]:
    """The places in the books of the entries dated `start` through `end` that move an account
    in `sees`, in the books' order: from each account's own index, never another member's
    entries, which no journal of the viewer's could show, so what a journal reads grows with
    what the viewer may see alone."""
    index = indexed(books)
    return sorted({place for account in sees for place in index.on(account, start, end)})


def _newest_seen(books: Books, sees: Collection[str], start: date, end: date) -> Iterator[int]:
    """The same places, newest first, read lazily: each account's own, merged from its newest."""
    index = indexed(books)
    last = None
    for place in heapq.merge(
        *(reversed(index.on(account, start, end)) for account in sorted(sees)), reverse=True
    ):
        if place != last:
            last = place
            yield place


def _places(books: Books, account: Account | None, start: date, end: date) -> Sequence[int]:
    """The places in the books of the entries dated `start` through `end`: only the account's
    own when it is given, found by day in the index, never by reading the whole history."""
    index = indexed(books)
    if account is None:
        return index.between(start, end)
    return index.on(account.ledger_account, start, end)


def _moved_by(entry: Entry, narrowed: Filter) -> Decimal:
    """What `entry` moved in and out of the viewer's accounts, as `Journal.sum` adds it up."""
    if entry.kind is Kind.BALANCE or entry.currency is not None:
        return Decimal(0)
    if _by_part(narrowed):
        return entry.part or Decimal(0)
    return sum(
        (
            side.amount
            for side in entry.sides
            if side.account is not None
            and (narrowed.account is None or side.account.id == narrowed.account)
        ),
        Decimal(0),
    )


def newest(
    h: Household, accounts: Sequence[Account], narrowed: Filter, *, account: Account | None
) -> Iterator[Entry]:
    """The transactions and transfers `narrowed` leaves, newest first, read one at a time from
    the newest, so a caller that wants only the first few never reads the whole history. No
    balance check, and nothing narrowed to a statement's rows."""
    books = h.books
    start = narrowed.start or date(books.as_of.year, 1, 1)
    end = narrowed.end or books.as_of
    reader = _Reader(h, accounts)
    reader.narrowed = narrowed
    places = (
        reversed(_places(books, account, start, end))
        if account is not None
        else _newest_seen(books, reader.sees, start, end)
    )
    for index in places:
        entry = books.entries[index]
        if not isinstance(entry, Transaction) or not _told(books, index, account is not None):
            continue
        if narrowed.merchant is not None and merchant_of(entry) != narrowed.merchant:
            continue
        for found in reversed(reader.entries(entry)):
            if _keeps(found, narrowed, account) and _shows(found, narrowed.show):
                yield found


def runs(h: Household, account: Account) -> bool:
    """Whether the account's running balance may be told: to whoever may see how its balance
    came to be (`access.may_see_balance_history`), of an account whose balance is money the
    books hold whole. Never of one hearth does not see or whose balance is not known
    (`books.unseen`, `Household.balance_unknown`), nor of a brokerage, whose balance is what it
    holds, not a sum of rows. Its balance is in its own currency (``books.kept_in``). One that
    holds anything else today runs all the same: its running balance itself is never told
    (`running`), but its opening and its rows make up each day it held its own money alone,
    whatever it holds now."""
    books, ledger = h.books, account.ledger_account
    if not h.gate.may_see_balance_history(account.owners):
        return False
    return ledger not in books.unseen | h.balance_unknown | books.invested


def runs_from(h: Household, account: Account) -> date | None:
    """The day of the account's last difference with its bank (`opening.reconciling`), which
    its running balance starts after, or None when it runs from its first entry. The
    difference is no entry of the journal, as it is told only in its member's Review, so a
    running balance across it would step by what no entry shows; before it, the account's
    history is the imported ledger's, which its bank's balance does not meet."""
    own = indexed(h.books).accounts.get(account.ledger_account)
    if own is None or own.restart is None:
        return None
    if not reconciling(h.books.entries[own.places[own.restart]]):
        return None
    return own.days[own.restart]


class Since(StrEnum):
    """What an account's running balance starts again from, where it does not run from its
    first entry (`Opening.since`)."""

    DIFFERENCE = "difference"
    """What its imported ledger held at its last difference with its bank, that difference
    in it (`opening.reconciling`)."""
    COUNT = "count"
    """What a member counted it at, the first time, of an account a member named
    (``review.hand``): its rows before then add up from nothing, which says nothing."""


@dataclass(frozen=True, slots=True)
class Opening:
    """What an account held before the first entry its running balance runs through, and the
    day it came to hold it: its opening's, its difference with its bank's, its first count's,
    or its first entry's. Its balance at the end of any day from then on is this and what the
    journal's entries on the account from `day` through that day moved it by."""

    day: date
    value: Decimal
    since: Since | None = None
    """What it starts again from, where it does not run from its first entry."""
    difference: Decimal | None = None
    """For `Since.DIFFERENCE`, what the imported ledger and the bank disagree by: in `value`,
    and a row of the journal of every account, waiting in Review, never of this one's."""


def opening(h: Household, account: Account) -> Opening | None:
    """The account's `Opening`, when `runs` allows its running balance: an opening balance is
    never an entry (``_opening``), so it is what one leaves the account holding, or what it held
    at the start of the day its running balance starts again on, a first count or the imported
    ledger's last difference with its bank in it (`EntryIndex.restart`), or nothing at all.
    None where an opening comes after the first entry the journal shows, as rows alone would
    not then make the balance up."""
    if not runs(h, account):
        return None
    books = h.books
    own = indexed(books).accounts.get(account.ledger_account)
    if own is None:
        return Opening(books.as_of, Decimal(0))
    adjusts = indexed(books).adjusts
    held, since, after, difference = own.before, None, None, None
    if own.restart is not None:
        since = own.days[own.restart]
        restart = books.entries[own.places[own.restart]]
        after = Since.DIFFERENCE if reconciling(restart) else Since.COUNT
        if after is Since.DIFFERENCE and isinstance(restart, Transaction):
            difference = _moved_on(restart, account.ledger_account)
    shown = False
    for at in range(own.starts, len(own.places)):
        entry = books.entries[own.places[at]]
        if at == own.restart:
            continue
        if isinstance(entry, Transaction) and _opening(entry) and own.places[at] not in adjusts:
            if shown:
                return None
            held, since = own.held[at], own.days[at]
        elif not shown:
            shown = True
            since = since or own.days[at]
    return Opening(since or books.as_of, held, after, difference)


Exchanged = tuple[tuple[date, Decimal | None], ...]
"""What changing other money for the account's own moved it by that no row holds, from each
day on: None from the first day its rows hold money the journal cannot weigh."""


def exchanged(h: Household, account: Account) -> Exchanged:
    """What holding anything but its own currency at no cost, money in another currency or a
    holding with no lot, gained or lost the account that none of its rows holds, from its
    `opening` on, as it changed hands.

    Its journal tells each such posting by what it weighs, the price it was booked in or out
    at, converted at its day's rate (`_Reader._money`), while its balance is its own money
    alone: twenty euros in at 1.10 and out at 1.20 are rows of 22.00 and 0.00, while its money
    grew by 2.00. So on a day it holds nothing but its own money its balance is its `opening`,
    its rows and this, the sum of those postings' weights with the sign turned. A lot held at
    its cost is in neither, as its cost comes in and goes out alike. Empty for an account kept
    in another currency than the books', whose journal tells its own money alone, and where
    nothing is exchanged; each day this changes on, what it is from then, or None from a
    posting the journal cannot weigh, which no figure then makes up exactly."""
    books, ledger = h.books, account.ledger_account
    found = opening(h, account)
    if found is None or kept_in(books, ledger) != books.currency:
        return ()
    reader = _Reader(h, [account])
    total: Decimal | None = Decimal(0)
    steps: list[tuple[date, Decimal | None]] = []
    for place in indexed(books).on(ledger, found.day, books.as_of):
        entry = books.entries[place]
        if total is None or not isinstance(entry, Transaction) or not _told(books, place, True):
            continue
        money = reader._money(entry)
        before = total
        for p in entry.postings:
            held = units(p, entry)
            if p.account != ledger or held.number is None or held.currency == books.currency:
                continue
            if isinstance(p.cost, Cost):
                continue
            if id(p) not in money:
                total = None
                break
            total -= money[id(p)]
        if total != before:
            steps.append((entry.date, total))
    return tuple(steps)


def _moved_on(entry: Transaction, ledger_account: str) -> Decimal:
    """What `entry` moved `ledger_account` by."""
    return sum(
        (
            p.units.number
            for p in entry.postings
            if p.account == ledger_account and p.units is not None and p.units.number is not None
        ),
        Decimal(0),
    )


def _ran(entry: Entry, balance: Decimal | None) -> Entry:
    """The entry, with what its account held after it."""
    return entry if balance is None else replace(entry, balance=balance)


Running = Callable[[date, int], Decimal | None]
"""What an account held after the entry shown on a day at a place in the books, or None
where it is not told."""


def running(h: Household, account: Account) -> Running | None:
    """What the account held after each of its entries, when `runs` allows it: every posting
    on it in the books' currency, its opening among them, added up in the books' order, which
    puts a day's balance check before its transactions, so a check's is the balance it checks
    (`EntryIndex`). Told after `runs_from`, so never on a day neither its imported ledger nor
    its bank holds (`books.unseen_between`). Never of an account that held anything but its
    own currency, a security or money in another, on any day it would tell
    (`EntryIndex.Account.held_other`), however it holds only money now: a balance of its money
    alone on such a day would be false, so it tells none at all."""
    if not runs(h, account):
        return None
    ledger = account.ledger_account
    index = indexed(h.books)
    told = index.accounts.get(ledger)
    if told is not None and told.held_other:
        return None
    # No entry of the account is dated inside the days nobody holds but its difference with its
    # bank, on the first of them, which the running balance starts after (`runs_from`): those
    # days are the ones neither its imported ledger nor its bank has a row on
    # (`carrying.Carry.unseen`). So nothing there is told, with nothing more to ask.
    return lambda _day, place: index.held_after(ledger, place)


def _opening(entry: Transaction) -> bool:
    """An opening balance (`entries.opens`), which is never a row of the journal unless it
    adjusts an account after its rows (`EntryIndex.adjusts`)."""
    return opens(entry)


def _by_part(narrowed: Filter) -> bool:
    """Whether a journal is narrowed to categories, to rows nothing has placed, or to a
    security, so each entry says, and its sum adds up, only the part of it booked to them, not
    placed, or the units of it moved."""
    return (
        bool(narrowed.categories)
        or narrowed.category is not None
        or _unplaced(narrowed)
        or _held(narrowed)
        or narrowed.show in (Show.ADJUSTMENTS, Show.MOVED)
        or narrowed.within is Within.ACROSS
    )


def _held(narrowed: Filter) -> bool:
    """Whether a journal is of what an account holds: a security's units, or its cost."""
    return narrowed.security is not None or narrowed.cost


@dataclass(frozen=True, slots=True)
class ByRows:
    """What an account holds of a commodity, told apart as no journal and its rows tell it:
    what it opened with, in entries no journal shows (`_told`), such as an opening position or
    what a brokerage reported, and what the journal's rows on it moved, from `since`."""

    opened: Decimal
    moved: Decimal
    since: date
    """The day of the account's first entry, from which its rows are asked."""
    until: date
    """The day through which they are: the books' own, or the one asked."""
    opened_cost: Decimal = Decimal(0)
    """What it opened with, at cost: money at itself, a lot at what it cost."""
    moved_cost: Decimal = Decimal(0)
    """What its rows moved, at cost."""


def held_by_rows(
    h: Household, account: Account, commodity: str | None, through: date | None = None
) -> ByRows:
    """What `account` holds of `commodity`, or of everything at cost, through the end of
    `through` (the books' own day unless told), by the one rule the journal narrowed to it
    reads (`Filter.security`, `Filter.cost`): every posting of it on the account, in an entry
    the account's journal shows or in one it never does."""
    books = h.books
    until = through or books.as_of
    own = indexed(books).accounts.get(account.ledger_account)
    if own is None:
        return ByRows(Decimal(0), Decimal(0), until, until)
    found = {True: [Decimal(0), Decimal(0)], False: [Decimal(0), Decimal(0)]}
    for place in own.places:
        entry = books.entries[place]
        if not isinstance(entry, Transaction) or entry.date > until:
            continue
        told = found[_told(books, place, True)]
        if commodity is not None:
            told[0] += _moved_of(entry, account.ledger_account, commodity, None)
        told[1] += _moved_of(entry, account.ledger_account, commodity, books.currency)
    (moved, moved_cost), (opened, opened_cost) = found[True], found[False]
    return ByRows(opened, moved, min(own.days[0], until), until, opened_cost, moved_cost)


def _moved_of(
    entry: Transaction, ledger_account: str, commodity: str | None, at_cost: str | None
) -> Decimal:
    """What `entry` moved `ledger_account` by, of `commodity` or of everything: in units, or
    with `at_cost` the books' currency, at cost, money at itself and a lot at what it cost in
    that currency, as Holdings and the balance sheet say a cost (``valuation.holdings``)."""
    found = Decimal(0)
    for p in entry.postings:
        units = p.units
        if p.account != ledger_account or units is None or units.number is None:
            continue
        if commodity is not None and units.currency != commodity:
            continue
        if at_cost is None or units.currency == at_cost:
            found += units.number
        elif isinstance(p.cost, Cost) and p.cost.number is not None and p.cost.currency == at_cost:
            found += units.number * p.cost.number
    return found


def _unplaced(narrowed: Filter) -> bool:
    return narrowed.show in UNPLACED


def _number_of(posting: Posting) -> Decimal:
    """A posting's own units' number, or nothing where it has none."""
    found = posting.units.number if posting.units is not None else None
    return found if found is not None else Decimal(0)


def _wanted(category: str | None, narrowed: Filter) -> bool:
    """Whether a side booked to `category` is one `narrowed` asks for: one of its categories
    where it names some, and its category or one beneath it where it names one, both where it
    names both. The one rule for which entries are kept and which of their parts are summed."""
    if category is None or not (narrowed.categories or narrowed.category is not None):
        return False
    if narrowed.categories and category not in narrowed.categories:
        return False
    branch = narrowed.category
    return branch is None or category == branch or category.startswith(f"{branch}:")


def _part(entry: Entry, narrowed: Filter) -> Entry:
    """The entry, with the part of it the categories asked for are, in the sign of what it did
    to the viewer's accounts."""
    if not _by_part(narrowed) or _held(narrowed) or narrowed.within is Within.ACROSS:
        # Narrowed to a security, or across the statements' edge, each entry was read with
        # its part (`_Reader.moved_on`, `_Reader.across`).
        return entry
    if _unplaced(narrowed):
        return replace(entry, part=_not_placed(entry, narrowed.show))
    if narrowed.show is Show.ADJUSTMENTS:
        return replace(entry, part=-(entry.adjusts or Decimal(0)))
    if narrowed.show is Show.MOVED:
        return replace(entry, part=abs(entry.amount))
    mine = sum(
        (s.amount for s in entry.sides if _wanted(s.category, narrowed) and s.currency is None),
        Decimal(0),
    )
    return replace(entry, part=-mine)


def _not_placed(entry: Entry, show: Show) -> Decimal:
    """The part of `entry` nothing has placed yet that `show` counts, in the sign of what it did
    to the viewer's accounts: money out is less held."""
    out, came = entry.waits or (Decimal(0), Decimal(0))
    match show:
        case Show.UNPLACED_OUT:
            return -out
        case Show.UNPLACED_IN:
            return came
        case Show.UNPLACED_SPENDING | Show.UNPLACED_INCOME:
            return -(entry.unresolved or Decimal(0))
    return came - out


def _crosses(entry: Transaction, within: frozenset[str]) -> bool:
    """Whether `entry` moves an account in `within` and one outside it."""
    legs = {p.account for p in entry.postings if is_balance_sheet(p.account)}
    return bool(legs & within) and not legs <= within


def _read_by(entry: Transaction, within: frozenset[str]) -> bool:
    """Whether a statement over `within` reads every side of `entry`: it moves an account in
    it, and none outside it."""
    legs = [p.account for p in entry.postings if is_balance_sheet(p.account)]
    return bool(legs) and all(leg in within for leg in legs)


def _keeps(entry: Entry, narrowed: Filter, account: Account | None) -> bool:
    if (
        account is not None
        and not _held(narrowed)
        and account.id not in {a.id for a in entry.accounts}
    ):
        # Narrowed to a security, each entry already moved it on the account.
        return False
    if narrowed.merchant is not None and entry.merchant != narrowed.merchant:
        return False
    if narrowed.among and not {a.id for a in entry.accounts} & set(narrowed.among):
        return False
    if (narrowed.categories or narrowed.category is not None) and not any(
        _wanted(c, narrowed) for c in entry.categories()
    ):
        return False
    if narrowed.text is not None:
        words = narrowed.text.casefold()
        if words not in entry.payee.casefold() and words not in entry.narration.casefold():
            return False
    return True


def _shows(entry: Entry, show: Show) -> bool:
    match show:
        case Show.EVERYTHING:
            return True
        case Show.UNREVIEWED:
            return entry.unreviewed
        case Show.TRANSFERS | Show.MOVED:
            return entry.kind is Kind.TRANSFER
        case Show.CHECKS:
            return entry.kind is Kind.BALANCE
        case Show.REVIEW:
            return entry.review is not None
        case Show.UNPLACED:
            return entry.waits is not None
        case Show.UNPLACED_OUT:
            return entry.waits is not None and entry.waits[0] != 0
        case Show.UNPLACED_IN:
            return entry.waits is not None and entry.waits[1] != 0
        case Show.UNPLACED_SPENDING:
            return entry.unresolved is not None and entry.unresolved > 0
        case Show.UNPLACED_INCOME:
            return entry.unresolved is not None and entry.unresolved < 0
        case Show.ADJUSTMENTS:
            return entry.adjusts is not None


class _Reader:
    """Reads the books' entries as the viewer may see them."""

    def __init__(
        self,
        h: Household,
        accounts: Sequence[Account],
        changes: Collection[str] = (),
        own: str | None = None,
    ) -> None:
        gate = h.gate
        self._changes = frozenset(changes)
        self._currency = h.books.currency
        self._own = own
        """For one account's own journal kept in another currency than the books', that
        currency (``books.kept_in``): every amount is in it, never converted."""
        self._prices = h.books.prices
        self._statements = h.books.ledger
        self._unseen = h.books.unseen
        self._reconciling = h.books.reconciling
        self._by_ledger: Mapping[str, Account] = {a.ledger_account: a for a in accounts}
        self._sees = {a.ledger_account for a in accounts if gate.may(Facet.TRANSACTIONS, a.owners)}
        self._balances = {
            a.ledger_account for a in accounts if gate.may(Facet.ACCOUNT_BALANCES, a.owners)
        }
        self._owns = {a.ledger_account for a in accounts if gate.may_name_other_side(a.owners)}
        self._reviews = {a.ledger_account for a in accounts if gate.may_review(a.owners)}
        # The rows Review holds: a `!` entry it cannot hold is in the books as written, and
        # no decision on it is asked from the journal (`pile.held_pile`).
        self._held = frozenset(item.review_id for item in h.books.pile)
        self._history = {
            a.ledger_account for a in accounts if gate.may_see_balance_history(a.owners)
        }

    @property
    def sees(self) -> frozenset[str]:
        """The ledger accounts whose rows the viewer may see: no other's entry is ever a row."""
        return frozenset(self._sees)

    def _ref(self, ledger_account: str) -> AccountRef:
        account = self._by_ledger[ledger_account]
        return AccountRef(account.id, account.name)

    def _money(self, entry: Transaction) -> dict[int, Decimal]:
        """What each posting of `entry` that is money moved, in the books' currency: one in it
        at its units; one in another currency, held at no cost, by what it weighs (its units, or
        the price it was booked at), converted at that currency's rate on the entry's day as a
        statement converts it (`statements.converted`), and kept exact, as a row finer than the
        cent is. Keyed by the posting's identity; a lot held at its cost, or money with no rate
        at all, is in no figure in money and not in it. In one account's own journal kept in
        another currency (`_own`), what each posting in that currency moved, and nothing else."""
        if self._own is None:
            return money_of(entry, self._prices, self._currency)
        # An account's own journal in its own currency: what is in it, at its units.
        found: dict[int, Decimal] = {}
        for p in entry.postings:
            held = units(p, entry)
            if held.number is not None and held.currency == self._own:
                found[id(p)] = held.number
        return found

    narrowed: Filter | None = None
    """What the journal asks for, where it narrows to categories: the parts of a row on them
    in a currency nothing converts are told too (`unconverted_on`)."""

    def unconverted_on(
        self, entry: Transaction, told: Entry, money: Mapping[int, Decimal]
    ) -> Entry:
        """`told`, the row of `entry` as the journal shows it, with every part of it on a
        category the journal is narrowed to that is in a currency nothing converts told as a
        side in its own currency, with the legs that paid it in that currency: each on an
        account the viewer sees as that account, and every other as one side elsewhere, as a
        side in the journal's currency is; and every other category's part of it in that
        currency, as a side in the journal's currency is told whatever category it is on, so
        the row's sides in each currency add up to nothing. Nothing of it is in `part` or any
        sum; the journal counts the row once for each currency a part on the categories asked
        is in (`Journal.left_out`). Only narrowed to categories, so every other journal reads
        each row as it always did."""
        narrowed = self.narrowed
        if narrowed is None or not (narrowed.categories or narrowed.category is not None):
            return told
        others = [
            p
            for p in entry.postings
            if id(p) not in money and p.units is not None and root(p.account) in CATEGORY_ROOTS
        ]
        parts = [p for p in others if _wanted(p.account, narrowed)]
        if not parts:
            return told
        added: list[Side] = []
        for currency in sorted({p.units.currency for p in parts if p.units is not None}):
            legs = [
                p
                for p in entry.postings
                if id(p) not in money
                and is_balance_sheet(p.account)
                and p.units is not None
                and p.units.currency == currency
            ]
            seen = [p for p in legs if p.account in self._sees and p.account not in self._unseen]
            added += [
                Side(_number_of(p), account=self._ref(p.account), currency=currency)
                for p in seen
                if p.units is not None
            ]
            rest = sum(
                (_number_of(p) for p in legs if p not in seen and p.units is not None),
                Decimal(0),
            )
            if rest:
                added.append(Side(rest, elsewhere=True, currency=currency))
            # Its parts on the categories asked first, then every other category's, which no
            # `part` counts: the row adds up in this currency as it does in the journal's.
            asked = {id(p) for p in parts}
            ordered = [*parts, *(p for p in others if id(p) not in asked)]
            added += [
                Side(_number_of(p), category=p.account, currency=currency)
                for p in ordered
                if p.units is not None and p.units.currency == currency
            ]
        return replace(told, sides=(*told.sides, *added))

    def _unconverted(self, entry: Transaction) -> tuple[str, dict[int, Decimal]] | None:
        """For an entry no balance-sheet posting of which is money the journal's currency
        holds, the one other currency its money is in (`statements.unconverted`)."""
        return unconverted(entry)

    def entries(self, entry: Transaction) -> list[Entry]:
        if self._own is None and not a_row(entry, self._prices, self._currency):
            # What no row of money says, a security moved in kind at its cost alone, is no row
            # of any journal but one narrowed to the security: the one rule the statements'
            # ledger counts rows by too (`statements.a_row`).
            return []
        money = self._money(entry)
        legs = [p for p in entry.postings if is_balance_sheet(p.account) and id(p) in money]
        currency = None
        if not legs and self._own is None:
            other = self._unconverted(entry)
            if other is not None:
                currency, money = other
                legs = [p for p in entry.postings if is_balance_sheet(p.account) and id(p) in money]
        mine = [p for p in legs if p.account in self._sees]
        if states_a_balance(entry):
            # What a balance and the books disagree by is a statement about the balance: told
            # only to whoever may see how the account's balance came to be.
            mine = [p for p in mine if p.account in self._history]
        if not mine:
            return []
        seen = [p for p in mine if p.account not in self._unseen]
        apart = [
            p
            for p in mine
            if p.account in self._unseen
            and not (seen and all(o.account in self._owns for o in legs if o is not p))
        ]
        named = [p for p in mine if not any(p is q for q in apart)]
        found = [self._entry(entry, legs, named, money, currency)] if named else []
        if found and currency is None and self.narrowed is not None:
            found[0] = self.unconverted_on(entry, found[0], money)
        if entry.flag == PADDED:
            found = [replace(e, payee=ADJUSTED, narration="", entry=None) for e in found]
        if reconciling(entry):
            # Its words name the bank, which is never said; it is confirmed in Review alone.
            found = [replace(e, payee=DIFFERENCE, narration="", entry=None) for e in found]
        moved = [replace(self._moved(entry, p, money[id(p)]), currency=currency) for p in apart]
        return found + moved

    def across(
        self, entry: Transaction, within: frozenset[str], place: int, *, market: bool
    ) -> list[Entry]:
        """The entry, as the journal shows it, by what it moved the accounts in `within`, as
        the statement over them weighs it, at market value or at cost (`Entry.part`,
        ``Ledger.moved``): one entry, its first, however many the viewer is shown of it. One
        that moved only a security in kind has no side in money, so it is the first of the
        viewer's accounts in `within` it moved, alone, its own words its only ones: nothing of
        the other side's, its holding, its cost or its name, rides along."""
        read = self.entries(entry)
        if not read:
            ledger = self._by_ledger
            mine = [
                ledger[p.account]
                for p in entry.postings
                if p.account in within and p.account in ledger
            ]
            alone = next(
                (found for a in mine if (found := self._security_alone(entry, a)) is not None),
                None,
            )
            if alone is None:
                return []
            read = [alone]
        statements = self._statements
        if statements is None:
            return []
        return [replace(read[0], part=statements.moved(place, within, market=market))]

    def moved_on(
        self, entry: Transaction, account: Account, commodity: str | None, *, cost: bool
    ) -> list[Entry]:
        """The entry, as the account's journal shows it, by what it moved on the account of
        `commodity`, or of everything, in units or at `cost` (`Entry.part`); nothing when it
        moved none. Moving only a security, it has no side in money for the journal to show,
        so it is the account's alone, its own words its only ones."""
        ledger = account.ledger_account
        if not any(
            p.account == ledger
            and p.units is not None
            and (commodity is None or p.units.currency == commodity)
            for p in entry.postings
        ):
            return []
        units = _moved_of(entry, ledger, commodity, self._currency if cost else None)
        read = self.entries(entry)
        # Its own side if it has one in money, as a sale's; else the entry its money moved in,
        # as a purchase paid from another account.
        shown = [e for e in read if account.id in {a.id for a in e.accounts}] or read[:1]
        if not shown:
            alone = self._security_alone(entry, account)
            if alone is None:
                return []
            shown = [alone]
        return [replace(shown[0], part=units)]

    def _security_alone(self, entry: Transaction, account: Account) -> Entry | None:
        """The entry as the account's journal tells it when it moved only a security on the
        account, which `entries` reads no side of: told by the same rules `entries` keeps,
        never more. Nothing when it moved money on the account too, which `entries` alone
        decides; when the viewer may not see the account's rows or it is one hearth does not
        see; or when it says what a balance and the books disagree by and they may not see how
        the balance came to be."""
        ledger = account.ledger_account
        if ledger not in self._sees or ledger in self._unseen:
            return None
        if states_a_balance(entry) and ledger not in self._history:
            return None
        money = self._money(entry)
        if any(p.account == ledger and id(p) in money for p in entry.postings):
            return None
        ref = AccountRef(account.id, account.name)
        return Entry(
            kind=Kind.TRANSFER,
            date=entry.date,
            payee=entry.payee or entry.narration or "",
            narration=(
                (entry.narration or "") if entry.payee and entry.narration != entry.payee else ""
            ),
            accounts=(ref,),
            category=None,
            unreviewed=entry.flag == "!",
            amount=Decimal(0),
            sides=(),
        )

    def _entry(
        self,
        entry: Transaction,
        legs: list[Posting],
        named: list[Posting],
        money: Mapping[int, Decimal],
        currency: str | None = None,
    ) -> Entry:
        rest = [p for p in entry.postings if not is_balance_sheet(p.account)]
        sides = [Side(money[id(p)], account=self._ref(p.account)) for p in named]
        for p in rest:
            if id(p) not in money:
                continue
            value = money[id(p)]
            if root(p.account) in CATEGORY_ROOTS:
                sides.append(Side(value, category=p.account))
            elif p.account.startswith(REVIEW_EQUITY) or p.account in CONFIRMED:
                sides.append(Side(value, waiting=True))
            else:
                # Equity outside review, as a pad's or an adjustment's: no row waits on it.
                sides.append(Side(value, elsewhere=True))
        others = [p for p in legs if not any(p is q for q in named)]
        if others:
            moved = sum((money[id(p)] for p in others), Decimal(0))
            sides.append(Side(moved, elsewhere=True))
        rest_of = sum((side.amount for side in sides), Decimal(0))
        if (self._own is not None or currency is not None) and rest_of != 0:
            # What balances it in other currencies, which this journal does not convert: one
            # side, worth what the account's side moved, so no rate is made up.
            sides.append(Side(-rest_of, elsewhere=True))
        categories = [p.account for p in rest if root(p.account) in CATEGORY_ROOTS]
        mine = sorted(named, key=lambda p: money[id(p)])
        transfer = not rest
        amount = sum((money[id(p)] for p in named), Decimal(0))
        if transfer and len(named) > 1:
            amount = sum((n for p in named if (n := money[id(p)]) > 0), Decimal(0))
        waits = [money[id(p)] for p in rest if p.account in WAITING and id(p) in money]
        adjusted = [
            money[id(p)]
            for p in rest
            if root(p.account) not in CATEGORY_ROOTS and p.account not in WAITING and id(p) in money
        ]
        unresolved = None
        if uncategorised(entry):
            unresolved = sum(
                (money[id(p)] for p in rest if p.account == UNRESOLVED and id(p) in money),
                Decimal(0),
            )
        waiting = None
        if any(p.account in CONFIRMED for p in rest):
            # What a balance and the books disagree by, which its member confirms in Review.
            waiting = Waiting.DIFFERENCE
        elif any(p.account.startswith(REVIEW_EQUITY) for p in rest):
            pending = any(p.account == TRANSFER_PENDING for p in rest)
            waiting = Waiting.TRANSFER if pending else Waiting.CATEGORY
        return Entry(
            kind=Kind.TRANSFER if transfer else Kind.TRANSACTION,
            date=entry.date,
            payee=entry.payee or entry.narration or "",
            # A bank that repeats its payee as the description says nothing more with it.
            narration=(
                (entry.narration or "") if entry.payee and entry.narration != entry.payee else ""
            ),
            accounts=tuple(self._ref(p.account) for p in mine),
            category=categories[0] if len(rest) == 1 and categories else None,
            unreviewed=entry.flag == "!",
            amount=amount,
            sides=tuple(sides),
            waiting=waiting,
            review=self._review(entry),
            entry=self._entry_id(entry),
            merchant=merchant_of(entry),
            origin=origin_of(entry),
            waits=(
                (
                    sum((n for n in waits if n > 0), Decimal(0)),
                    -sum((n for n in waits if n < 0), Decimal(0)),
                )
                if waits
                else None
            ),
            unresolved=unresolved,
            adjusts=sum(adjusted, Decimal(0)) if adjusted else None,
            currency=currency,
        )

    def _entry_id(self, entry: Transaction) -> str | None:
        """The entry's id, when it is on the viewer's own desk of entries to change, or a
        bank's row's review id, reviewed or not, when it is on their own review desk: what
        opens it in the one editor either way."""
        entry_id = (entry.meta or {}).get(ENTRY_ID)
        if isinstance(entry_id, str) and entry_id in self._changes:
            return entry_id
        review_id = (entry.meta or {}).get("review-id")
        if isinstance(review_id, str) and entry.postings and review_id in self._held:
            return review_id if entry.postings[0].account in self._reviews else None
        return None

    def _review(self, entry: Transaction) -> str | None:
        """The row's review id, when it waits on a review the viewer may make: one of their own
        accounts' rows, nobody else's."""
        review_id = (entry.meta or {}).get("review-id")
        if entry.flag != "!" or not isinstance(review_id, str) or not entry.postings:
            return None
        if review_id not in self._held:
            return None
        return review_id if entry.postings[0].account in self._reviews else None

    def _moved(self, entry: Transaction, posting: Posting, amount: Decimal) -> Entry:
        """A side on an account hearth does not see, on its own: which way money moved, and,
        to whoever may change it, its id, which opens it and its history (`_entry_id`)."""
        return Entry(
            kind=Kind.TRANSFER,
            date=entry.date,
            payee=MOVED_IN if amount > 0 else MOVED_OUT,
            narration="",
            accounts=(self._ref(posting.account),),
            category=None,
            unreviewed=entry.flag == "!",
            amount=amount,
            sides=(
                Side(amount, account=self._ref(posting.account)),
                Side(-amount, elsewhere=True),
            ),
            entry=self._entry_id(entry),
        )

    def check(self, entry: Balance) -> Entry | None:
        """A balance check, for whoever may see the account's balance and its transactions."""
        account = entry.account
        if account not in self._sees or account not in self._balances:
            return None
        if entry.amount.currency != (self._own or self._currency) or entry.amount.number is None:
            return None
        # A count's check is a member's word of what it held, never a bank's.
        checked = Checked.COUNT if hand.is_count(entry) else Checked.BOOKS
        if held(entry):
            checked = Checked.BROKERAGE
        elif anchors(entry) and not hand.is_count(entry) and account not in self._reconciling:
            checked = Checked.BANK
        return Entry(
            kind=Kind.BALANCE,
            date=entry.date - timedelta(days=1),
            payee="",
            narration="",
            accounts=(self._ref(account),),
            category=None,
            unreviewed=False,
            amount=entry.amount.number,
            sides=(),
            checked=checked,
            # Its bank's balance, met only by a difference nobody has confirmed yet.
            reconciling=anchors(entry) and account in self._reconciling,
        )
