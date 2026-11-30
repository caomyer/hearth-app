"""The books' entries indexed by day and by account, built once a recompute, so a journal is
read in time that grows with the entries it shows, never with the whole of the books' history.

`Books.entries` are in beancount's order, which is by day. The index holds each entry's day,
for finding a span of days by bisection; each balance-sheet account's own entries, those that
post to it or check its balance; and what each account held after each of them in the books'
currency, so an account's running balance on any entry is one lookup, never a walk from the
first entry (``hearth.disclosure.journal``).
"""

from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from beancount.core.data import Balance, Directive, Open, Transaction

from hearth.plaid.opening import anchors, reconciling
from hearth.reports.common import root
from hearth.review import hand

REVIEW_EQUITY = "Equity:Review:"
"""Where a row waits for review (``hearth.review.pile.WAITING``): never what an account held."""


def opens(entry: Transaction) -> bool:
    """An opening balance: hearth's, or any entry that balances an account against equity
    outside review, as `books.unanchored` reads one. Never what a count and the books disagree
    by, which is a row of its account's journal, waiting in Review: every step of the running
    balance has a row (``review.hand``)."""
    if (entry.meta or {}).get(hand.BASIS) == hand.COUNT_DIFFERENCE:
        return False
    return anchors(entry) or any(
        root(p.account) == "Equity" and not p.account.startswith(REVIEW_EQUITY)
        for p in entry.postings
    )


@dataclass(frozen=True, slots=True)
class Account:
    """One account's own entries, by their place in the books, and what it held after each."""

    places: tuple[int, ...]
    days: tuple[date, ...]
    """Each entry's day, as the books date it: a balance check's is the day it checks the
    start of."""
    held: tuple[Decimal, ...]
    """What the account held after each entry, in its own currency (the books', or the one it
    is kept in, ``books.kept_in``): every posting on it in that currency added up in the
    books' order, which puts a day's balance check before the day's transactions, so a check's
    is the balance it checks. On the day of its `restart`,
    as if the restart came first that day, as it says what the account held at the day's end
    whatever order the day's entries are in."""
    starts: int = 0
    """The first of `places` a running balance is told from: the first on the day of the
    account's `restart`, which no journal shows."""
    restart: int | None = None
    """Of `places`, the account's last entry a running balance starts again from: its last
    difference with its bank (`opening.reconciling`), or the opening a first count gives an
    account a member named (``review.hand``), before which its rows from nothing say nothing
    of what it held. None when its running balance runs from its first entry."""
    before: Decimal = Decimal(0)
    """What it held before `places[starts]`, the restart counted in: what its running balance
    starts from."""
    other: tuple[bool, ...] = ()
    """After each entry, whether the account held anything but its own currency, a security
    or money in another: then what it held was no sum of its rows in its currency."""

    @property
    def held_other(self) -> bool:
        """Whether it held anything but its own currency on any day its running balance would
        tell: from what it held as that balance starts, through its newest entry."""
        return any(self.other[max(self.starts - 1, 0) :])


def _same_day(earlier: Directive, entry: Transaction) -> bool:
    """Whether `earlier` is a transaction on `entry`'s day."""
    return isinstance(earlier, Transaction) and earlier.date == entry.date


@dataclass(frozen=True, slots=True)
class EntryIndex:
    """`Books.entries` by day and by account (the module's docstring)."""

    days: tuple[date, ...] = ()
    """Each entry's day, in the books' order."""
    accounts: Mapping[str, Account] = field(default_factory=dict)
    opened: frozenset[str] = frozenset()
    """Every account the books open."""
    adjusts: frozenset[int] = frozenset()
    """The places of entries against equity that come after a row on an account they post
    to, as a pad does: an adjustment, which is a row of the journal, never an opening, as rows
    alone would not otherwise make the balance up. Never hearth's own anchor, a bank's opening
    or what a brokerage reported, which says what was held, nor a restart."""

    @classmethod
    def of(
        cls,
        entries: Sequence[Directive],
        currency: str,
        kept_in: Mapping[str, str] | None = None,
    ) -> EntryIndex:
        """The index of `entries`, each account's running balance in `currency`, or in the one
        `kept_in` names for it, the currency its own figures are in (``books.kept_in``)."""
        own_currency = kept_in or {}
        places: dict[str, list[int]] = {}
        held: dict[str, list[Decimal]] = {}
        totals: dict[str, Decimal] = {}
        others: dict[str, dict[str, Decimal]] = {}
        other: dict[str, list[bool]] = {}
        restarts: dict[str, tuple[int, int, Decimal]] = {}
        opened: set[str] = set()
        moved: set[str] = set()
        adjusts: set[int] = set()
        for place, entry in enumerate(entries):
            if isinstance(entry, Open):
                opened.add(entry.account)
            elif isinstance(entry, Transaction):
                named: dict[str, Decimal] = {}
                for posting in entry.postings:
                    named.setdefault(posting.account, Decimal(0))
                    units = posting.units
                    wanted = own_currency.get(posting.account, currency)
                    if units is None or units.number is None:
                        continue
                    if units.currency != wanted:
                        held_of = others.setdefault(posting.account, {})
                        held_of[units.currency] = held_of.get(units.currency, Decimal(0)) + (
                            units.number
                        )
                        continue
                    named[posting.account] += units.number
                    totals[posting.account] = totals.get(posting.account, Decimal(0)) + units.number
                again = reconciling(entry) or hand.opens_count(entry)
                if not opens(entry):
                    moved.update(named)
                elif not again and not anchors(entry) and moved.intersection(named):
                    adjusts.add(place)
                for account, by in named.items():
                    own = places.setdefault(account, [])
                    kept = held.setdefault(account, [])
                    if again:
                        # As if first on its day: the day's transactions before it hold it
                        # too, never a check, which is of what it held as the day began.
                        first = len(own)
                        while first and _same_day(entries[own[first - 1]], entry):
                            first -= 1
                        for at in range(first, len(own)):
                            kept[at] += by
                        start = kept[first - 1] if first else Decimal(0)
                        restarts[account] = (first, len(own), start + by)
                    own.append(place)
                    kept.append(totals.get(account, Decimal(0)))
                    other.setdefault(account, []).append(
                        any(n != 0 for n in others.get(account, {}).values())
                    )
            elif isinstance(entry, Balance):
                places.setdefault(entry.account, []).append(place)
                held.setdefault(entry.account, []).append(totals.get(entry.account, Decimal(0)))
                other.setdefault(entry.account, []).append(
                    any(n != 0 for n in others.get(entry.account, {}).values())
                )
        days = tuple(entry.date for entry in entries)
        return cls(
            days=days,
            accounts={
                account: Account(
                    places=tuple(found),
                    days=tuple(days[p] for p in found),
                    held=tuple(held[account]),
                    starts=restarts[account][0] if account in restarts else 0,
                    restart=restarts[account][1] if account in restarts else None,
                    before=restarts[account][2] if account in restarts else Decimal(0),
                    other=tuple(other[account]),
                )
                for account, found in places.items()
            },
            opened=frozenset(opened),
            adjusts=frozenset(adjusts),
        )

    def between(self, start: date, end: date) -> range:
        """The places of every entry dated `start` through `end`."""
        return range(bisect_left(self.days, start), bisect_right(self.days, end))

    def on(self, account: str, start: date, end: date) -> Sequence[int]:
        """The places of the account's own entries dated `start` through `end`."""
        own = self.accounts.get(account)
        if own is None:
            return ()
        return own.places[bisect_left(own.days, start) : bisect_right(own.days, end)]

    def held_after(self, account: str, place: int) -> Decimal | None:
        """What the account held after the entry at `place`, when it is one of the account's
        own and its running balance is told there (`Account.starts`)."""
        own = self.accounts.get(account)
        if own is None:
            return None
        at = bisect_left(own.places, place)
        if at >= len(own.places) or own.places[at] != place or at < own.starts:
            return None
        return own.held[at]

    def told(self, account: str, *, everything: bool = False) -> Sequence[int]:
        """The places of the account's own entries its running balance is told on, or with
        `everything` all of them, in the books' order."""
        own = self.accounts.get(account)
        if own is None:
            return ()
        return own.places if everything else own.places[own.starts :]
