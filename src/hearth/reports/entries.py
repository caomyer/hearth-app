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

from hearth.plaid.opening import reconciling


@dataclass(frozen=True, slots=True)
class Account:
    """One account's own entries, by their place in the books, and what it held after each."""

    places: tuple[int, ...]
    days: tuple[date, ...]
    """Each entry's day, as the books date it: a balance check's is the day it checks the
    start of."""
    held: tuple[Decimal, ...]
    """What the account held after each entry, in the books' currency: every posting on it in
    that currency added up in the books' order, which puts a day's balance check before the
    day's transactions, so a check's is the balance it checks."""
    starts: int = 0
    """The first of `places` a running balance is told from: the one after the account's last
    difference with its bank (`opening.reconciling`), which no journal shows."""


@dataclass(frozen=True, slots=True)
class EntryIndex:
    """`Books.entries` by day and by account (the module's docstring)."""

    days: tuple[date, ...] = ()
    """Each entry's day, in the books' order."""
    accounts: Mapping[str, Account] = field(default_factory=dict)
    opened: frozenset[str] = frozenset()
    """Every account the books open."""

    @classmethod
    def of(cls, entries: Sequence[Directive], currency: str) -> EntryIndex:
        places: dict[str, list[int]] = {}
        held: dict[str, list[Decimal]] = {}
        totals: dict[str, Decimal] = {}
        starts: dict[str, int] = {}
        opened: set[str] = set()
        for place, entry in enumerate(entries):
            if isinstance(entry, Open):
                opened.add(entry.account)
            elif isinstance(entry, Transaction):
                named: dict[str, None] = {}
                for posting in entry.postings:
                    named[posting.account] = None
                    units = posting.units
                    if units is None or units.currency != currency or units.number is None:
                        continue
                    totals[posting.account] = totals.get(posting.account, Decimal(0)) + units.number
                difference = reconciling(entry)
                for account in named:
                    places.setdefault(account, []).append(place)
                    held.setdefault(account, []).append(totals.get(account, Decimal(0)))
                    if difference:
                        starts[account] = len(places[account])
            elif isinstance(entry, Balance):
                places.setdefault(entry.account, []).append(place)
                held.setdefault(entry.account, []).append(totals.get(entry.account, Decimal(0)))
        days = tuple(entry.date for entry in entries)
        return cls(
            days=days,
            accounts={
                account: Account(
                    places=tuple(found),
                    days=tuple(days[p] for p in found),
                    held=tuple(held[account]),
                    starts=starts.get(account, 0),
                )
                for account, found in places.items()
            },
            opened=frozenset(opened),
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
