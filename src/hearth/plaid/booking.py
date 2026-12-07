"""The import: every posted row Plaid sent, as an entry in hearth's own books.

What Plaid sent lives in the feed store; this turns it into entries on every recompute, in
memory, as the review overlay lays rulings over them. Nothing is stored twice, so re-running
it books exactly what the feed holds: a row Plaid revised is booked as it now stands, under
the id it always had, and a row Plaid withdrew is no longer booked at all.

Each transaction is taken once before anything is paired (``docs/pairing.md``). An account
reached through two connections sends its rows twice, under two account ids, and nothing in
the rows can tell them from two real payments. So where `Registry.connected_twice` reports
one, each newer connection's rows stand for it from the day its history starts, and two
working connections are refused until one is removed (`_gives_way`). A pending row is never
booked: it may still change or vanish, and its posted version would compete with it.

Then, row by row:

- the two rows of a card payment `pairing` pairs are one transfer between the two accounts,
  booked once, as both banks' records of it agree;
- one side of a card payment nothing pairs with is booked flagged in `pairing.GROUP`,
  against ``hearth.review.pile.TRANSFER_PENDING``, never as spending or income;
- every other row is booked flagged against the category ``hearth.proposals`` suggests for
  it, from what its owners decided before for its merchant, how the imported ledger books it,
  or the bank's category, with the reason in words; or against
  ``hearth.review.pile.UNRESOLVED`` when nothing is suggested: a transfer, a loan payment, or
  a row nothing teaches anything about.

A flagged row carries what the review desk keys a ruling to: its review id, derived from the
Plaid transaction id so it survives Plaid revising the row, and its group: the suggested
category, so every row in a group suggests the same one and accepting a group is one decision,
or, for a row with nothing suggested, Plaid's category. Every entry carries its
`connections.plaid_source`, which coverage parses to tell which connection vouches for it.

An account the household's own ledger opens is that ledger's (``docs/real-ledger.md``):
hearth leaves its transactions there and books none from a connection, which would count every
one the ledger already holds a second time. The one exception is an account of an imported
base that a connection is matched to and that hearth carries on (``hearth.carrying``): its rows
from the cut-over on that the base does not hold are booked as any other, and every other row
of it is the base's (`book`).
"""

import re
import sqlite3
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from beancount.core.amount import Amount
from beancount.core.data import EMPTY_SET, Posting, new_metadata
from beancount.core.data import Transaction as Entry

from hearth import carrying
from hearth.accounts import all_accounts
from hearth.amounts import written
from hearth.carrying import Carry, Held, Status
from hearth.connections import plaid_source
from hearth.members import MemberId
from hearth.merchants import merchant
from hearth.merging import NOTHING, Merged
from hearth.plaid import pairing
from hearth.plaid.client import PRIMARIES, Transaction
from hearth.plaid.feed import Feed
from hearth.plaid.mapping import component
from hearth.plaid.registry import Item, LinkedAccount, Registry
from hearth.proposals import (
    Forgets,
    Ledger,
    MayLearn,
    Opens,
    Proposal,
    Proposer,
    Rule,
    Ruled,
    Target,
    learn_nothing,
)
from hearth.proposals import group_of as proposal_group
from hearth.review import reasons
from hearth.review.entries import ENTRY_FORMERLY, ENTRY_ID, ENTRY_KIND, Kind
from hearth.review.ids import pair_entry_id, plaid_review_id
from hearth.review.pile import (
    ALIKE,
    BANK,
    FORMERLY,
    INTERCHANGEABLE,
    PLAIN,
    TRANSFER_PENDING,
    UNRESOLVED,
    Moved,
)
from hearth.review.reasons import Reason
from hearth.review.rulings import Covered, RulingStore

ORIGIN = "<plaid>"
"""Where an entry booked here says it is from, until ``hearth.ownbooks`` files it among the
entries hearth derives."""

FLAGGED = "!"
PAIRED = "*"
"""A paired card payment is booked as checked: it is the two banks' own records of one
transfer, and nothing in it is a guess for a member to correct."""

UNCATEGORISED = "Uncategorized"
"""The group of a row Plaid names no merchant and no category for."""

UNPROPOSED = frozenset(
    {"TRANSFER_IN", "TRANSFER_OUT", "LOAN_PAYMENTS", "LOAN_DISBURSEMENTS", "OTHER"}
)
"""Primaries that say where money went without saying what it was for. A transfer's other
account, or a loan payment's split between principal and interest, is not in the row, so
nothing is proposed for them: a member says."""


class Refused(Exception):  # noqa: N818 - it names a refusal, as `Concealed` does
    """The feed cannot be booked as it stands; the message says why, naming no account."""


TWICE = (
    "A bank account is reached through two working connections, so its transactions would be"
    " counted twice. Hearth brings in no new transactions until one of them is removed: its"
    " holder removes the one they no longer need in Settings, Connections, and what it brought"
    " in stays."
)


@dataclass(frozen=True, slots=True)
class Booked:
    """What the import booked: its entries, and the accounts they post to besides the ones
    each connected account feeds, which the books must open.

    `fed` is each ledger account the import feeds, with every connected account feeding it,
    and `taken` the rows it booked for each, as the bank sent them: what an opening balance is
    derived from (``hearth.plaid.opening``), apart from how the entries were made of them."""

    entries: tuple[Entry, ...]
    accounts: frozenset[str]
    fed: Mapping[str, tuple[LinkedAccount, ...]] = field(default_factory=dict)
    taken: Mapping[str, tuple[Transaction, ...]] = field(default_factory=dict)
    carried: Mapping[str, Carried] = field(default_factory=dict)
    """Each account of the base hearth carries on, apart from `fed`: it has no opening of its
    own, as its history before its cut-over is the base's (``hearth.plaid.opening``)."""
    postponed: Mapping[str, date] = field(default_factory=dict)
    """Each account of the base hearth would carry on but for a cut-over after today, with
    it (``carrying.postponed``)."""
    succession: Succession = field(default_factory=lambda: Succession())
    """Which of the rows a bank connected again sent are the rows an older connection of it
    sent before, whose decisions they keep (`succession`)."""
    stray: Mapping[str, tuple[Transaction, ...]] = field(default_factory=dict)
    """Each ledger account a bank sent rows for that the books cannot book on it (`strays`):
    in no currency, or in another than the account's. Counted, never booked: the account's
    balance is then not known (``opening.Unknown.UNBOOKED``), never a failed recompute."""
    learned: tuple[Rule, ...] = ()
    """What every set of owners has taught the suggestions, as a row arriving now would be
    suggested (``Proposer.rules``): told only to those owners (``hearth.disclosure``)."""


@dataclass(frozen=True, slots=True)
class Succession:
    """The rows of a bank connected again that are the same transactions an older connection
    of it sent, by their review ids (``docs/review.md``, "A bank connected again").

    `formerly` is each row's review id with the review ids it was sent under before, oldest
    first, so the decisions on those decide it, bound to what it says now, as any decision
    is. `alike` is each row of a recognised account that could be one of the rows sent before
    but is not certainly it, with those rows: it keeps none of their decisions, and is asked
    afresh. `interchangeable` is each row held as one of several rows sent before that nothing
    tells apart, the same day, amount, currency and description, with all of them: it keeps
    what was decided only where those rows were all decided alike (``review.desk.resolve``)."""

    formerly: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    alike: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    interchangeable: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


ONE_ROW_APART = timedelta(days=7)
"""How far apart a bank may date the one transaction when it sends it again: as carrying reads
one row two books date apart (``carrying.APART``)."""

RECOGNISED = Decimal("0.5")
"""The share of an older connection's rows a newer one must send again, more than which
recognises it as the same bank account: a strict majority, so an account only a mask and an
institution say is the same, or one whose history disagrees, is never taken for it."""


def succession(
    registry: Registry,
    feed: Feed,
    feeds: Mapping[str, tuple[LinkedAccount, str]],
    gives_way: Mapping[str, date],
) -> Succession:
    """Which rows of each bank connected again are the rows its older connection sent before.

    Each older connected account that gives way to a newer one (`_gives_way`) is succeeded by
    the newer connected account of the same group (`Registry.connected_twice`, the same last
    digits at the same institution) only where all of this holds, else by none:

    - the two connections are the same member's, and the member filed both into the same
      ledger account (`feeds`), so recognition never crosses members or ledger accounts;
    - the newer is the one connection linked next after the older among such;
    - of the older's rows from the day it gives way, the rows the newer one sends again, the
      same amount in the same currency at most `ONE_ROW_APART` apart, are a strict majority
      (`RECOGNISED`): the history itself agrees, never the mask or the name alone.

    Then each of those rows `_one_to_one` holds is the newer row's former self, a row held
    as one of several told apart by nothing is `interchangeable` with them, and a row that
    could be one sent before but is not certainly it is `alike`, and inherits nothing."""
    found: dict[str, list[str]] = {}
    alike: dict[str, tuple[str, ...]] = {}
    interchangeable: dict[str, tuple[str, ...]] = {}
    for group in registry.connected_twice():
        items = {a.item_id: registry.item(a.item_id) for a in group}
        for older in group:
            since = gives_way.get(older.account_id)
            item = items.get(older.item_id)
            if since is None or item is None or older.account_id not in feeds:
                continue
            newer = _next(older, group, items, feeds)
            if newer is None:
                continue
            gone = [
                r for r in feed.transactions(older.account_id) if not r.pending and r.day >= since
            ]
            sent = [r for r in feed.transactions(newer.account_id) if not r.pending]
            held, unsure, groups = _one_to_one(gone, sent)
            # The history agrees where a row sent before is sent again, whether or not it can
            # be told from another just like it: only the rows told apart inherit.
            agreeing = len(held) + len({b.transaction_id for c in unsure.values() for b in c})
            if not gone or Decimal(agreeing) <= RECOGNISED * len(gone):
                continue
            for was, is_now in held:
                found.setdefault(plaid_review_id(is_now.transaction_id), []).append(
                    plaid_review_id(was.transaction_id)
                )
            for row, could in unsure.items():
                alike[plaid_review_id(row.transaction_id)] = tuple(
                    plaid_review_id(b.transaction_id) for b in could
                )
            for row, rivals in groups.items():
                interchangeable[plaid_review_id(row.transaction_id)] = tuple(
                    plaid_review_id(b.transaction_id) for b in rivals
                )
    # A bank connected again more than once: a row's former self may have had one before it.
    formerly: dict[str, tuple[str, ...]] = {}
    for now in found:
        chain: list[str] = []
        waiting = list(found[now])
        while waiting:
            before = waiting.pop()
            if before in chain or before == now:
                continue
            chain.append(before)
            waiting += found.get(before, [])
        formerly[now] = tuple(sorted(chain))
    return Succession(formerly, alike, interchangeable)


def _next(
    older: LinkedAccount,
    group: Collection[LinkedAccount],
    items: Mapping[str, Item | None],
    feeds: Mapping[str, tuple[LinkedAccount, str]],
) -> LinkedAccount | None:
    """The account of the connection linked next after `older`'s, among those of its group
    the same member holds and filed into the same ledger account; None when there is none,
    or two are linked at the same moment, which nothing could choose between."""
    mine = items[older.item_id]
    assert mine is not None  # noqa: S101 - asked only of an account whose connection is known
    later = [
        a
        for a in group
        if a.account_id in feeds
        and feeds[a.account_id][1] == feeds[older.account_id][1]
        and (theirs := items.get(a.item_id)) is not None
        and theirs.member == mine.member
        and theirs.linked_at > mine.linked_at
    ]
    if not later:
        return None
    first = min(_linked(items[a.item_id]) for a in later)
    nearest = [a for a in later if _linked(items[a.item_id]) == first]
    return nearest[0] if len(nearest) == 1 else None


def _one_to_one(
    gone: Collection[Transaction], sent: Collection[Transaction]
) -> tuple[
    list[tuple[Transaction, Transaction]],
    dict[Transaction, list[Transaction]],
    dict[Transaction, list[Transaction]],
]:
    """The rows of `sent` that are rows of `gone` sent again, those that could be but are not
    certainly, and those held as one of several rows nothing tells apart.

    A row of `sent` is a row of `gone` only when they are dated the same day, for the same
    amount in the same currency, and the bank describes them alike (`_described`). Rows of one
    such day, amount, currency and description are interchangeable: where `gone` and `sent`
    hold as many of them, each is held as one of the other side's in order of their ids, and
    returned with all of them, as which is which is nothing anyone could tell, and they keep
    what was decided only where all of them were decided alike; where the two sides hold
    different numbers of them, none is held. A row of the same amount on another day, or
    described otherwise, is another transaction, and no rival.

    A row of `sent` that is held by none, but has a row of `gone` described alike of its
    amount and currency at most `ONE_ROW_APART` from it, as a charge the bank now dates a day
    later, is returned apart with those rows, to be asked afresh. Rows are found by their
    description, amount, currency and day, so this takes time in proportion to the rows."""
    by_key: dict[tuple[object, ...], list[Transaction]] = defaultdict(list)
    for row in gone:
        by_key[_key(row)].append(row)
    sent_by_key: dict[tuple[object, ...], list[Transaction]] = defaultdict(list)
    for row in sent:
        sent_by_key[_key(row)].append(row)
    by_kind: dict[tuple[object, ...], list[Transaction]] = defaultdict(list)
    for row in gone:
        by_kind[_key(row)[:3]].append(row)
    for rows in (*by_key.values(), *sent_by_key.values(), *by_kind.values()):
        rows.sort(key=lambda r: (r.day, r.transaction_id))
    kind_days = {kind: [r.day for r in rows] for kind, rows in by_kind.items()}

    held: list[tuple[Transaction, Transaction]] = []
    unsure: dict[Transaction, list[Transaction]] = {}
    groups: dict[Transaction, list[Transaction]] = {}
    for key, now_rows in sent_by_key.items():
        was_rows = by_key.get(key, [])
        if was_rows and len(was_rows) == len(now_rows):
            held += zip(was_rows, now_rows, strict=True)
            if len(was_rows) > 1:
                groups.update(dict.fromkeys(now_rows, was_rows))
            continue
        if was_rows:
            unsure.update(dict.fromkeys(now_rows, was_rows))
            continue
        kind, days = key[:3], kind_days.get(key[:3], [])
        for now in now_rows:
            low = bisect_left(days, now.day - ONE_ROW_APART)
            high = bisect_right(days, now.day + ONE_ROW_APART)
            if low < high:
                unsure[now] = by_kind[kind][low:high]
    held.sort(key=lambda pair: (pair[1].day, pair[1].transaction_id))
    return held, unsure, groups


def _key(row: Transaction) -> tuple[object, ...]:
    """What tells a row from another: its description (`_described`), currency and amount,
    and its day, in that order, so that a row's first three are what any day's rows of its
    kind share."""
    return (_described(row), row.currency, row.amount, row.day)


def _described(row: Transaction) -> str:
    """How the bank describes a row, as rows sent twice are told by: every word it gives
    for it, tidied (`_words_of`), whole. Never the merchant ``hearth.merchants`` finds in
    them, which is the same for two stores of one chain, two payments through one app or two
    machines of one bank, so two transactions it names alike are never taken for one."""
    return _words_of(row)


def _words_of(row: Transaction) -> str:
    """The bank's words for a row, tidied: each it gives, casefolded, spaces run together."""
    said = [t for t in (row.merchant_name, row.name, row.original_description) if t]
    return " ".join(" ".join(said).casefold().split())


@dataclass(frozen=True, slots=True)
class Carried:
    """An account of the base hearth carries on: every connected account feeding it, what
    carrying makes of the bank's rows on it (``hearth.carrying``), and the rows booked on it."""

    fed: tuple[LinkedAccount, ...]
    carry: Carry
    taken: tuple[Transaction, ...]
    kept_in: frozenset[str] = frozenset()
    """The currencies the base keeps it in (``carrying.kept_in``), which never move: a balance
    its bank reports in another leaves its balance not known (``opening.Unknown.CURRENCY``)."""


def book(
    conn: sqlite3.Connection,
    feed: Feed,
    *,
    opened: Collection[str] = (),
    base: Held | None = None,
    today: date = date.max,
    learns: MayLearn = learn_nothing,
    opens: Opens | None = None,
    currency: str,
    forgets: Forgets | None = None,
    merges: Merged | None = None,
) -> Booked:
    """Every posted row on an account a member has mapped into the books, as an entry.

    Accounts in `opened`, which an inherited ledger opens, are left to it, except those of
    `base`, the imported base as carrying reads it, that hearth carries on (`carried_plans`):
    of each, only the rows the base does not hold from its cut-over on are booked
    (``hearth.carrying``). Raises `Refused` while any account is connected twice.

    Pairing runs over every row of the accounts hearth books, whatever day each is dated and
    whether the base holds it or not, exactly as it does without a base; each pair is then
    booked by what carrying makes of its two rows (`_legs`, ``docs/pairing.md``).

    Each other row is suggested a category by ``hearth.proposals``, learning only what
    `learns`, the access policy, lets its owners learn, from the rulings and from `base`.
    `opens` are the
    days each account of the ledger hearth reads opens and closes, and the currencies it takes,
    which a suggestion must keep to. What each set of owners has taught is read as a row of
    theirs dated `today` would be suggested, in a currency their accounts are opened in or
    their banks sent, or `currency`, the books' own, where nothing says (`Booked.learned`).
    """
    carried = _carried(conn, feed, opened, base, today)
    feeds, taken_rows = taken_once(conn, feed, opened=set(opened) - carried)
    rows, unbooked = strays(feeds, taken_rows, base)
    registry = Registry(conn)
    succeeded = succession(registry, feed, feeds, _gives_way(registry, feed))
    plans = _plans(Registry(conn), base, carried, feeds, rows)
    paired = pairing.staged(conn, rows)
    propose, learned = _proposer(
        conn,
        feed,
        feeds,
        rows,
        base,
        plans,
        learns,
        opens or {},
        succeeded.formerly,
        today,
        currency,
        forgets or {},
        merges or NOTHING,
    )

    def status(row: Transaction) -> Status:
        plan = plans.get(feeds[row.account_id][1])
        return plan.status(row) if plan is not None else Status.NEW

    entries: list[Entry] = []
    booked: list[Transaction] = []
    for row in sorted(rows, key=lambda r: (r.day, r.transaction_id)):
        if status(row) is not Status.NEW:
            continue
        linked, ledger_account = feeds[row.account_id]
        found = paired.of(row.transaction_id)
        if isinstance(found, pairing.Pair):
            mine = found.bank.transaction_id == row.transaction_id
            other = found.card if mine else found.bank
            legs = _legs(
                status(other), ledger_account in plans, feeds[other.account_id][1] in plans
            )
            if legs is _Legs.HELD:
                continue
            if legs is _Legs.TRANSFER:
                if mine:
                    card, card_account = feeds[found.card.account_id]
                    entries.append(
                        _transfer(
                            found,
                            (linked.item_id, ledger_account),
                            (card.item_id, card_account),
                            _paired_before(found, succeeded),
                        )
                    )
                booked.append(row)
                continue
            entries.append(
                _flagged(row, linked.item_id, ledger_account, TRANSFER_PENDING, pairing.GROUP)
            )
        elif isinstance(found, pairing.Leg):
            entries.append(
                _flagged(row, linked.item_id, ledger_account, TRANSFER_PENDING, pairing.GROUP)
            )
        else:
            suggested = propose(row, ledger_account)
            entries.append(
                _flagged(
                    row,
                    linked.item_id,
                    ledger_account,
                    suggested.account or UNRESOLVED,
                    _group_of(row, suggested),
                    suggested.reason,
                )
            )
        booked.append(row)
    accounts = {p.account for e in entries for p in e.postings} - {a for _, a in feeds.values()}
    fed: dict[str, tuple[LinkedAccount, ...]] = {}
    for linked, ledger_account in feeds.values():
        fed[ledger_account] = (*fed.get(ledger_account, ()), linked)
    taken: dict[str, tuple[Transaction, ...]] = dict.fromkeys(fed, ())
    for row in booked:
        ledger_account = feeds[row.account_id][1]
        taken[ledger_account] = (*taken[ledger_account], row)
    kept = {
        account: Carried(
            fed.pop(account),
            plan,
            taken.pop(account),
            carrying.kept_in(base, account) if base is not None else frozenset(),
        )
        for account, plan in plans.items()
    }
    later = carrying.postponed(base, feeding(conn, opened), today) if base is not None else {}
    stray: dict[str, tuple[Transaction, ...]] = {feeds[r.account_id][1]: () for r in unbooked}
    for row in unbooked:
        ledger_account = feeds[row.account_id][1]
        stray[ledger_account] = (*stray[ledger_account], row)
    entries = [_succeeding(entry, succeeded) for entry in entries]
    return Booked(
        tuple(entries), frozenset(accounts), fed, taken, kept, later, succeeded, stray, learned
    )


def _succeeding(entry: Entry, succeeded: Succession) -> Entry:
    """`entry`, saying which rows sent before it is, or could be, where it is either."""
    review_id = (entry.meta or {}).get("review-id")
    if not isinstance(review_id, str):
        return entry
    meta = dict(entry.meta)
    if review_id in succeeded.formerly:
        meta[FORMERLY] = " ".join(succeeded.formerly[review_id])
    if review_id in succeeded.alike:
        meta[ALIKE] = " ".join(succeeded.alike[review_id])
    if review_id in succeeded.interchangeable:
        meta[INTERCHANGEABLE] = " ".join(succeeded.interchangeable[review_id])
    return entry._replace(meta=meta) if meta != entry.meta else entry


def _proposer(
    conn: sqlite3.Connection,
    feed: Feed,
    feeds: Mapping[str, tuple[LinkedAccount, str]],
    rows: Collection[Transaction],
    base: Held | None,
    plans: Mapping[str, Carry],
    learns: MayLearn,
    opens: Opens,
    formerly: Mapping[str, tuple[str, ...]],
    today: date,
    currency: str,
    forgets: Forgets,
    merges: Merged,
) -> tuple[Callable[[Transaction, str], Proposal], tuple[Rule, ...]]:
    """How each row on a ledger account is suggested a category (``hearth.proposals``): from
    the rulings on every row hearth books and every row the base set aside for review, and
    from the base's own entries and the bank's rows it holds; and what every set of owners has
    taught it, as a row of theirs dated `today` would be suggested, in a currency their accounts
    are kept in, or `currency`, the books' own, where nothing says."""
    owned = {account.ledger_account: account.owners for account in all_accounts(conn)}

    def owners(ledger_account: str) -> frozenset[MemberId]:
        return frozenset(owned.get(ledger_account, frozenset()))

    def all_own(accounts: frozenset[str]) -> frozenset[MemberId]:
        found = [owners(a) for a in accounts]
        return frozenset.intersection(*found) if found else frozenset()

    sources: dict[str, tuple[str | None, date, frozenset[MemberId], str | None]] = {}
    for row in rows:
        sources[plaid_review_id(row.transaction_id)] = (
            _merchant(row),
            row.day,
            owners(feeds[row.account_id][1]),
            (row.merchant_name or "").strip() or row.name,
        )
    if base is not None:
        for entry in base.entries:
            if entry.review_id is not None and entry.review_id not in sources:
                sources[entry.review_id] = (
                    merchant(entry.payee, entry.narration),
                    entry.day,
                    all_own(entry.accounts),
                    (entry.payee or "").strip() or entry.narration,
                )
    covering: dict[str, list[Covered]] = {}
    for covered in RulingStore(conn).covering(sources, formerly):
        covering.setdefault(covered.review_id, []).append(covered)
    ruled = [
        Ruled(review_id, name, day, held, tuple(covering[review_id]), said)
        for review_id, (name, day, held, said) in sources.items()
        if review_id in covering
    ]
    ledger = None
    if base is not None:
        by_id = {row.transaction_id: row for row in rows}
        named: dict[int, set[str]] = {}
        for entry in base.entries:
            if (own := merchant(entry.payee, entry.narration)) is not None:
                named.setdefault(entry.entry, set()).add(own)
        held: list[tuple[str, int]] = []
        for plan in plans.values():
            for transaction_id, number in plan.held_by.items():
                found = by_id.get(transaction_id)
                if found is None:
                    continue
                if (theirs := _merchant(found)) is not None:
                    named.setdefault(number, set()).add(theirs)
                if found.category:
                    held.append((found.category, number))
        ledger = Ledger(base.entries, {n: frozenset(m) for n, m in named.items()}, held, owners)
    proposer = Proposer(learns, ruled, ledger, opens, forgets, merges)
    held_in: dict[frozenset[MemberId], set[str]] = {}
    for ledger_account, holders in owned.items():
        taken = (opens.get(ledger_account) or (None, None, None))[2]
        held_in.setdefault(frozenset(holders), set()).update(taken or ())
    for row in rows:
        if row.currency:
            held_in.setdefault(owners(feeds[row.account_id][1]), set()).add(row.currency)

    def currencies(of: frozenset[MemberId]) -> frozenset[str]:
        """The currencies rows of accounts `of` own come in: those their accounts are opened
        in, and those their banks sent; the books' own where nothing says."""
        return frozenset(held_in.get(of) or {currency})

    learned = proposer.rules(set(held_in), today, currencies, says=bank_says)
    arrived: dict[str, datetime] = {}
    for account_id in sorted({row.account_id for row in rows}):
        arrived |= feed.arrived(account_id)

    def propose(row: Transaction, ledger_account: str) -> Proposal:
        split = _split(row.category)
        if split is not None and split[0] in MOVES:
            return Proposal(None, None)
        review_id = plaid_review_id(row.transaction_id)
        default = proposal(row.category)
        return proposer.propose(
            Target(
                review_id=review_id,
                merchant=_merchant(row),
                day=row.day,
                currency=row.currency or "",
                owners=owners(ledger_account),
                category=row.category,
                default=None if default == UNRESOLVED else default,
                bank_says=bank_says(row.category),
                arrived=arrived.get(row.transaction_id),
            )
        )

    return propose, learned


UNSUGGESTED = "{}, nothing suggested"
"""The review group of a row nothing suggests a category for, by Plaid's category in words:
never the name of a group of rows that suggest one (``proposals.group_of``), so a group's name
never names a category half its rows do not suggest."""


def _group_of(row: Transaction, suggested: Proposal) -> str:
    """The row's review group: the category it suggests, in words; or, with none, Plaid's
    category, as is for a move to or from an account the row does not name (`moved` reads the
    group so), and otherwise said to be suggesting nothing (`UNSUGGESTED`)."""
    if suggested.account is not None:
        return proposal_group(suggested.account)
    named = group(row.category)
    return named if moved(named) is not None else UNSUGGESTED.format(named)


def _merchant(row: Transaction) -> str | None:
    return merchant(row.merchant_name, row.name, row.original_description)


class _Legs(StrEnum):
    TRANSFER = "transfer"
    """Both rows are new: the payment is booked once, as the transfer it is."""
    HELD = "held"
    """The base holds the payment already, both its sides: neither row is booked again."""
    ALONE = "alone"
    """Only this row is new: it is booked alone, against `TRANSFER_PENDING`."""


def _legs(other: Status, carried: bool, other_carried: bool) -> _Legs:
    """How a pair is booked, given what carrying makes of its other row, when this row is new
    (``docs/pairing.md``, "Across the cut-over").

    The base holding the other row says it holds the payment: between two carried accounts,
    its entry for it is the transfer, both its sides, however the two banks date them, so
    neither row is booked again. A row the base does not hold and never will, dated before its
    account's cut-over, leaves this one the only side the books will hold, as a leg nothing
    pairs with. An account hearth keeps itself is not in the base at all, so its row is always
    booked: when its partner is in the base, the base's entry balances that side against an
    account of the base's own, never this one, so this row is booked alone too.
    """
    if other is Status.NEW:
        return _Legs.TRANSFER
    if other is Status.HELD and carried and other_carried:
        return _Legs.HELD
    return _Legs.ALONE


def _carried(
    conn: sqlite3.Connection,
    feed: Feed,
    opened: Collection[str],
    base: Held | None,
    today: date,
) -> set[str]:
    """The accounts of `base` hearth carries on (``carrying.carried``): those a confirmed
    connected account feeds, all of kinds carried, that the base keeps in the currency their
    bank reports them in. None without a base: a ledger inherited at ``HEARTH_LEDGER`` may
    still be growing, so hearth leaves its accounts to it wholly."""
    if base is None:
        return set()
    return set(carrying.carried(base, feeding(conn, opened), today))


def strays(
    feeds: Mapping[str, tuple[LinkedAccount, str]],
    rows: Collection[Transaction],
    base: Held | None,
) -> tuple[list[Transaction], list[Transaction]]:
    """`rows` the books can book on their accounts, and those they cannot: a row in no
    currency, or, on an account of the base, in another than the base keeps it in, the ones its
    `open` names or else every one it holds (``carrying.kept_in``), which never moves. No row
    the books cannot hold is booked, so nothing a bank sends ever fails a recompute; any other
    row is booked whatever its currency, and one in another than its bank's balance leaves that
    balance not known (``opening.Unknown``)."""
    kept, strays = [], []
    for row in rows:
        ledger_account = feeds[row.account_id][1]
        allowed = (
            carrying.kept_in(base, ledger_account)
            if base is not None and ledger_account in base.opened
            else frozenset()
        )
        if not row.currency or (allowed and row.currency not in allowed):
            strays.append(row)
        else:
            kept.append(row)
    return kept, strays


def feeding(conn: sqlite3.Connection, opened: Collection[str]) -> dict[str, list[str]]:
    """Each account of `opened` a confirmed connected account feeds, with the Plaid type of
    every one that does."""
    named = {account.id: account.ledger_account for account in all_accounts(conn)}
    found: dict[str, list[str]] = {}
    for linked in Registry(conn).confirmed():
        ledger_account = named.get(linked.hearth_account or "")
        if ledger_account is not None and ledger_account in opened:
            found.setdefault(ledger_account, []).append(linked.type)
    return found


def _plans(
    registry: Registry,
    base: Held | None,
    carried: Collection[str],
    feeds: Mapping[str, tuple[LinkedAccount, str]],
    rows: Collection[Transaction],
) -> dict[str, Carry]:
    if base is None:
        return {}
    on: dict[str, list[Transaction]] = {account: [] for account in carried}
    for row in rows:
        ledger_account = feeds[row.account_id][1]
        if ledger_account in on:
            on[ledger_account].append(row)
    asked: dict[str, date] = {}
    for linked, ledger_account in feeds.values():
        item = registry.item(linked.item_id)
        if ledger_account in on and item is not None:
            day = item.requested_from
            asked[ledger_account] = min(day, asked.get(ledger_account, day))
    return {
        account: carrying.carry(base, account, found, asked.get(account))
        for account, found in on.items()
    }


def carried_plans(
    conn: sqlite3.Connection, feed: Feed, base: Held, today: date
) -> dict[str, Carry]:
    """What carrying makes of the bank's rows on each account of `base` hearth carries on,
    exactly as `book` books them. Raises `Refused` while any account is connected twice."""
    carried = _carried(conn, feed, base.opened, base, today)
    feeds, rows = taken_once(conn, feed, opened=set(base.opened) - carried)
    return _plans(Registry(conn), base, carried, feeds, strays(feeds, rows, base)[0])


def taken_once(
    conn: sqlite3.Connection, feed: Feed, *, opened: Collection[str] = ()
) -> tuple[dict[str, tuple[LinkedAccount, str]], list[Transaction]]:
    """Each connected account a member mapped, with its ledger account, and every posted row
    on them, each transaction once. Raises `Refused` while any account is connected twice."""
    registry = Registry(conn)
    before = _gives_way(registry, feed)
    named = {account.id: account.ledger_account for account in all_accounts(conn)}
    feeds: dict[str, tuple[LinkedAccount, str]] = {}
    for linked in registry.confirmed():
        ledger_account = named.get(linked.hearth_account or "")
        if ledger_account is not None and ledger_account not in opened:
            feeds[linked.account_id] = (linked, ledger_account)
    rows = [
        row
        for account_id in sorted(feeds)
        for row in feed.transactions(account_id)
        if not row.pending and (account_id not in before or row.day < before[account_id])
    ]
    return feeds, rows


def _gives_way(registry: Registry, feed: Feed) -> dict[str, date]:
    """Each account reached again through a newer connection, with the day from which the
    newer one's rows stand for it instead (`Registry.connected_twice`).

    Removing a bank and connecting it again is an ordinary thing to do, and Plaid then sends
    the whole history again, under new ids. An older connection gives way to every newer
    one: its rows still count before the history of any connection linked after it starts,
    which nothing else holds, and not from that day on. The working connection is the newest;
    of removed ones, the one linked later is newer. Two working connections are two live feeds
    of one account, which nothing here can tell apart from two real payments, so they are
    refused (`TWICE`) until one is removed, after which this rule applies.
    """
    found: dict[str, date] = {}
    for group in registry.connected_twice():
        items = {a.item_id: registry.item(a.item_id) for a in group}
        if sum(1 for a in group if _active(items[a.item_id])) > 1:
            raise Refused(TWICE)
        by_item: dict[str, list[LinkedAccount]] = {}
        for account in group:
            by_item.setdefault(account.item_id, []).append(account)
        newest_first = sorted(
            by_item, key=lambda i: (_active(items[i]), _linked(items[i])), reverse=True
        )
        starts = date.max
        for item_id in newest_first:
            for account in by_item[item_id]:
                if starts < date.max:
                    found[account.account_id] = min(starts, found.get(account.account_id, date.max))
            starts = min(
                starts, *(feed.held(a.account_id).earliest or date.max for a in by_item[item_id])
            )
    return found


def _active(item: Item | None) -> bool:
    return item is not None and item.active


def _linked(item: Item | None) -> datetime:
    return item.linked_at if item is not None else datetime.min.replace(tzinfo=UTC)


def proposal(category: str | None) -> str:
    """The account Plaid's detailed category proposes, or `UNRESOLVED` when it proposes none.

    ``INCOME_WAGES`` is ``Income:Wages``, ``FOOD_AND_DRINK_COFFEE`` is
    ``Expenses:FoodAndDrink:Coffee``. A category hearth does not know proposes nothing rather
    than a guess.
    """
    split = _split(category)
    if split is None:
        return UNRESOLVED
    primary, detail = split
    if primary in UNPROPOSED:
        return UNRESOLVED
    if primary == "INCOME":
        return f"Income:{_name(detail)}"
    return f"Expenses:{_name(primary)}:{_name(detail)}"


def group(category: str | None) -> str:
    """The review group of a row that is not a card payment: Plaid's category, in words.

    Every row in it proposes the same account, so accepting the group is one decision, that
    Plaid's category is right for these rows. A category is coarser than a merchant: a group
    can hold a row Plaid filed wrongly, so the queue shows a group's rows before it is
    accepted, and a member books any one of them elsewhere on its own, which a later group
    accept does not undo (``hearth.review.decision``). ``FOOD_AND_DRINK_COFFEE`` is "Food and
    drink: coffee". Plaid rates its own category in words; the feed does not keep them yet, so
    no confidence is written rather than one made up.
    """
    split = _split(category)
    if split is None:
        return UNCATEGORISED
    primary, detail = (_words(part) for part in split)
    if detail.startswith(f"{primary} ") or detail == primary:
        detail = detail.removeprefix(primary).strip()
    named = f"{primary}: {detail}" if detail else primary
    return named[:1].upper() + named[1:]


def bank_says(category: str | None) -> str | None:
    """Plaid's category as a reason says it, its most specific part in words:
    ``FOOD_AND_DRINK_RESTAURANT`` is "Restaurant". None for one hearth does not know."""
    split = _split(category)
    if split is None:
        return None
    primary, detail = (_words(part) for part in split)
    if detail.startswith(f"{primary} "):
        detail = detail.removeprefix(primary).strip()
    detail = detail or primary
    return detail[:1].upper() + detail[1:]


MOVES = {
    "TRANSFER_IN": Moved.TRANSFER,
    "TRANSFER_OUT": Moved.TRANSFER,
    "LOAN_PAYMENTS": Moved.LOAN,
    "LOAN_DISBURSEMENTS": Moved.LOAN,
}
"""Primaries whose rows move money to or from another account the row does not name."""


def moved(group_name: str) -> Moved | None:
    """What kind of move a review group's rows are, if they move money to or from an account
    hearth does not see the side of: one side of a card payment nothing pairs with, or a row
    Plaid calls a transfer or a loan payment. None for every other group, which a category
    settles."""
    if group_name == pairing.GROUP:
        return Moved.CARD
    primary = group_name.split(":", 1)[0].strip().casefold()
    return next((kind for p, kind in MOVES.items() if _words(p) == primary), None)


ABBREVIATIONS = frozenset({"ATM", "TV"})
"""Words in Plaid's categories that read as letters, which stay capitals in a group's name:
"Bank fees: ATM fees", not "atm fees"."""


def _words(part: str) -> str:
    return " ".join(w if w in ABBREVIATIONS else w.lower() for w in part.split("_"))


def _split(category: str | None) -> tuple[str, str] | None:
    if not category:
        return None
    primary = next((p for p in PRIMARIES if category.startswith(f"{p}_")), None)
    if primary is None:
        return None
    detail = category.removeprefix(f"{primary}_")
    return (primary, detail) if re.fullmatch(r"[A-Z0-9_]+", detail) else None


def _name(words: str) -> str:
    return component(_words(words))


def _flagged(
    row: Transaction,
    item_id: str,
    account: str,
    against: str,
    group: str,
    reason: Reason | None = None,
) -> Entry:
    """A row for a member to review: their account's side as the bank sent it, balanced
    against `against`, and why, when something says why."""
    meta = new_metadata(ORIGIN, 0)
    meta["review-id"] = plaid_review_id(row.transaction_id)
    meta["review-group"] = group
    meta["source"] = plaid_source(item_id, row.transaction_id)
    if reason is not None:
        meta[reasons.WHY] = reason.why.value
        meta[reasons.WORDS] = reason.words
    if against != TRANSFER_PENDING:
        # The bank's own inputs to the suggestion, which an accept is bound to: what hearth
        # learns may change the suggestion, never a decision (``review.decision``).
        plain = proposal(row.category)
        meta[BANK] = row.category or ""
        meta[PLAIN] = "" if plain == UNRESOLVED else plain
    units = _units(row)
    return Entry(
        meta,
        row.day,
        FLAGGED,
        _payee(row),
        _narration(row),
        EMPTY_SET,
        EMPTY_SET,
        [
            Posting(account, units, None, None, None, None),
            Posting(against, -units, None, None, None, None),
        ],
    )


CARD_PAYMENT = "Card payment"
"""What a paired payment says. The two accounts may be two members', and the entry is on both,
so it repeats neither bank's own words for it, which are that account's transaction detail."""


def _paired_before(found: pairing.Pair, succeeded: Succession) -> tuple[str, ...]:
    """The ids a card payment was booked under before, its bank or its card connected again
    since (``ids.pair_entry_id``): every pair of the ids each side was sent under, either
    side's own now included, but never a side held as one of several rows nothing tells
    apart, which keeps nothing of a pair it may not have been part of."""
    sides = []
    for row in (found.bank, found.card):
        now = plaid_review_id(row.transaction_id)
        before = () if now in succeeded.interchangeable else succeeded.formerly.get(now, ())
        sides.append((now, *before))
    banks, cards = sides
    now = pair_entry_id(banks[0], cards[0])
    return tuple(sorted({pair_entry_id(b, c) for b in banks for c in cards} - {now}))


def _transfer(
    found: pairing.Pair,
    bank: tuple[str, str],
    card: tuple[str, str],
    formerly: tuple[str, ...] = (),
) -> Entry:
    """A bank's payment to a card, booked once, on the day the card received it, as beancount
    _nextgen books it. Each side says which connection's row it is, so a card on a connection
    of its own is vouched for by its own connection's row, not the bank's.

    It is named by both rows (``ids.pair_entry_id``), so a member may give it words, and by
    the pairs it was booked as before (`formerly`), so words given then still hold."""
    (bank_item, bank_account), (card_item, card_account) = bank, card
    meta = new_metadata(ORIGIN, 0)
    meta["source"] = plaid_source(bank_item, found.bank.transaction_id)
    meta[ENTRY_ID] = pair_entry_id(
        plaid_review_id(found.bank.transaction_id), plaid_review_id(found.card.transaction_id)
    )
    meta[ENTRY_KIND] = Kind.PAIR.value
    if formerly:
        meta[ENTRY_FORMERLY] = " ".join(formerly)
    sides = (
        (bank_account, found.bank, bank_item),
        (card_account, found.card, card_item),
    )
    return Entry(
        meta,
        found.card.day,
        PAIRED,
        None,
        CARD_PAYMENT,
        EMPTY_SET,
        EMPTY_SET,
        [
            Posting(
                account,
                _units(row),
                None,
                None,
                None,
                {"source": plaid_source(item_id, row.transaction_id)},
            )
            for account, row, item_id in sides
        ],
    )


def _units(row: Transaction) -> Amount:
    """The row's amount on its own account. Plaid's sign is money leaving the account, so a
    purchase is a negative posting on a checking account and on a card alike."""
    if not isinstance(row.amount, Decimal):
        raise TypeError(f"row {row.transaction_id} has a {type(row.amount).__name__} amount")
    if not row.currency:
        raise Refused("A bank sent a transaction without a currency, so hearth cannot book it.")
    # Written as the bank sent it, padded to its currency's places and never cut.
    return Amount(written(-row.amount, row.currency), row.currency)


def _payee(row: Transaction) -> str | None:
    return " ".join(row.merchant_name.split()) if row.merchant_name else None


def _narration(row: Transaction) -> str:
    return " ".join((row.name or row.original_description or "").split())
