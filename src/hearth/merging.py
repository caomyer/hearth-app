"""Merging one category into another, in the books (``docs/categories.md``, "Merging").

A merge is a books fact laid at each recompute, never written to any ledger: once the rulings,
the amendments and the entries made by hand are laid, each posting on the category merged is
posted to the one it was merged into instead, carrying ``merged-from`` as posting metadata so
the books file traces it, and before the balance checks run. The base, every ledger file and
every ruling stay as they are; taking the merge back gives back the books exactly.

Whether a merge stands is decided by the categories' own directives, never by any row
(`standing`): both categories under one root, the one it goes into opened by the books, and no
balance checked on either or on any account above either short of the branch they share.

Each posting is decided on its own (`Reach`): it moves to the category merged into exactly when
that one could take it by its own directives, open on the posting's day and taking its
currency; a posting it could not take stays where it is, untouched. Merges chain: A into B,
then B into C, moves a posting of A's to B if B takes it, and on to C if C takes it too,
stopping at the last that can. So nothing is refused or set aside for a day or a currency, no
row arriving later can set a merge aside, and what each member is told rests only on the
directives and their own rows.

The suggestions, what the import books and what the books lay all read one set, `standing`'s,
through one function, `Reach`.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from beancount.core.data import Balance, Close, Directive, Open, Pad, Transaction

from hearth.categories import root
from hearth.names import is_category

MERGED_FROM = "merged-from"
"""The posting metadata that names the category a posting was merged from."""

type Opens = Mapping[str, tuple[date, date | None, frozenset[str] | None]]
"""Each account's opening day, closing day if any, and the currencies it takes if it names
any (``review.entries.opens_of``)."""


class Why(StrEnum):
    """Why a merge on record changes nothing."""

    SAME = "same"
    """It merges a category into itself, or into one that resolves to it: a loop."""
    ROOTS = "roots"
    """The two are under different roots, spending into income or the reverse."""
    NOT_CATEGORY = "not_category"
    """One of the two is no category."""
    NOT_HELD = "not_held"
    """The books open no category it merges into."""
    CHECKED = "checked"
    """The household's ledger checks a balance the move would change."""


@dataclass(frozen=True, slots=True)
class Merged:
    """What the merges on record do to the books."""

    steps: Mapping[str, str] = field(default_factory=dict)
    """Each category merged that stands, with the one it was merged into."""
    aside: Mapping[str, Why] = field(default_factory=dict)
    """Each merge on record that changes nothing, by the category it would merge, with why."""

    @property
    def into(self) -> dict[str, str]:
        """Each category merged that stands, with the last category its chain goes to."""
        ends = _Ends(dict(self.steps))
        return {name: ends.end(name) for name in self.steps}


NOTHING = Merged()


def resolve(merges: Sequence[tuple[str, str]]) -> Merged:
    """The merges of `merges`, in the log's order, that can stand whatever any directive
    says: each of a category into another under its root, never into itself or into anything
    that resolves to it. In one pass, each chain followed with its steps shortened (`_Ends`)."""
    ends = _Ends({})
    steps: dict[str, str] = {}
    aside: dict[str, Why] = {}
    for name, target in merges:
        if not (is_category(name) and is_category(target)):
            aside[name] = Why.NOT_CATEGORY
        elif root(name) != root(target):
            aside[name] = Why.ROOTS
        elif name == target or ends.end(target) == name:
            aside[name] = Why.SAME
        else:
            ends.parent[name] = target
            steps[name] = target
    return Merged(steps, aside)


class _Ends:
    """Where each chain of merges ends, each step shortened as it is walked, so every question
    of it costs nearly nothing however long a chain grows."""

    def __init__(self, parent: dict[str, str]) -> None:
        self.parent = parent

    def end(self, name: str) -> str:
        walked = []
        while name in self.parent:
            walked.append(name)
            name = self.parent[name]
        for step in walked:
            self.parent[step] = name
        return name


def opens_of(
    entries: Iterable[Directive],
) -> dict[str, tuple[date, date | None, frozenset[str] | None]]:
    """Each account `entries` open, with its day, its closing day and its currencies."""
    opened: dict[str, Open] = {}
    closes: dict[str, date] = {}
    for entry in entries:
        if isinstance(entry, Open):
            opened[entry.account] = entry
        elif isinstance(entry, Close):
            closes[entry.account] = entry.date
    return {
        account: (
            entry.date,
            closes.get(account),
            frozenset(entry.currencies) if entry.currencies else None,
        )
        for account, entry in opened.items()
    }


def takes(opens: Opens, account: str, day: date, currency: str) -> bool:
    """Whether `account` could take a posting of `currency` on `day`, by its own directives:
    open by then, not closed yet, and taking that currency; one no directive here opens, as a
    category hearth opens with the first day of the household's books, takes any."""
    found = opens.get(account)
    if found is None:
        return True
    opened, closed, currencies = found
    return (
        opened <= day
        and (closed is None or day <= closed)
        and (currencies is None or currency in currencies)
    )


class Reach:
    """Where a posting on a category ends up under the merges that stand: each step of its
    chain taken while the next category could take it (`takes`), stopping at the last that
    can. The one function the suggestions, the import and the books all decide it by. Each
    answer is kept by the category, day and currency asked, so a chain is walked once for
    each of them however many postings ask."""

    def __init__(self, merged: Merged, opens: Opens) -> None:
        self._steps = merged.steps
        self._opens = opens
        self._known: dict[tuple[str, date, str], str] = {}

    def __call__(self, account: str, day: date, currency: str) -> str:
        if account not in self._steps:
            return account
        walked: list[str] = []
        at = account
        while True:
            known = self._known.get((at, day, currency))
            if known is not None:
                at = known
                break
            nxt = self._steps.get(at)
            if nxt is None or not takes(self._opens, nxt, day, currency):
                break
            walked.append(at)
            at = nxt
        for step in walked:
            self._known[step, day, currency] = at
        self._known[account, day, currency] = at
        return at


def standing(entries: Iterable[Directive], merges: Sequence[tuple[str, str]]) -> Merged:
    """The merges of `merges` that stand over the books whose directives `entries` hold, and
    each set aside with why: decided by the categories' own directives alone, never a row (the
    module's rules). A merge set aside is left out and the rest resolve again, so a chain
    through it stops where it would have gone from."""
    opened: set[str] = set()
    checked: set[str] = set()
    for entry in entries:
        if isinstance(entry, Open):
            opened.add(entry.account)
        elif isinstance(entry, Balance):
            checked.add(entry.account)
        elif isinstance(entry, Pad):
            checked.update((entry.account, entry.source_account))
    aside: dict[str, Why] = {}
    while True:
        resolved = resolve([m for m in merges if m[0] not in aside])
        failed: dict[str, Why] = {}
        for name, target in resolved.steps.items():
            if target not in opened:
                failed[name] = Why.NOT_HELD
            elif _checked_between(name, target, checked):
                failed[name] = Why.CHECKED
        if not failed:
            return Merged(resolved.steps, {**resolved.aside, **aside})
        aside |= failed


def _checked_between(name: str, target: str, checked: set[str]) -> bool:
    """Whether a balance is checked on either category or any account above either short of
    the branch the two share: the move would change it."""
    if not checked:
        return False
    a, b = name.split(":"), target.split(":")
    shared = 0
    while shared < min(len(a), len(b)) and a[shared] == b[shared]:
        shared += 1
    return any(
        ":".join(parts[:n]) in checked
        for parts in (a, b)
        for n in range(shared + 1, len(parts) + 1)
    )


def lay(entries: Sequence[Directive], merged: Merged) -> tuple[Directive, ...]:
    """`entries` with every merge of `merged` laid over them: each posting on a category
    merged moved as far along its chain as `Reach` says, saying where it was merged from, and
    each the next category could not take left as it is. Once over the postings."""
    if not merged.steps:
        return tuple(entries)
    reach = Reach(merged, opens_of(entries))
    return tuple(_moved(entry, reach) for entry in entries)


def _moved(entry: Directive, reach: Callable[[str, date, str], str]) -> Directive:
    if not isinstance(entry, Transaction):
        return entry
    moved = False
    postings = []
    for p in entry.postings:
        at = reach(p.account, entry.date, p.units.currency) if p.units is not None else p.account
        if at != p.account:
            moved = True
            meta = {**(p.meta or {}), MERGED_FROM: (p.meta or {}).get(MERGED_FROM, p.account)}
            p = p._replace(account=at, meta=meta)
        postings.append(p)
    return entry._replace(postings=postings) if moved else entry


@dataclass(frozen=True, slots=True)
class Stays:
    """What of a merged category's postings the one it was merged into could not take, by
    that one's own directives alone, never anyone's rows: each None where nothing stays."""

    before: date | None = None
    """Postings before the day it opens stay."""
    after: date | None = None
    """Postings after the day it closes stay."""
    only: frozenset[str] | None = None
    """It takes only these currencies: postings in any other stay."""


def stays(merged: Merged, opens: Opens, name: str) -> Stays:
    """What of `name`'s postings stay on it under its merge (`Stays`), from the directives of
    the category it was merged into and of `name` alone: each part `name`'s own directives
    allow and the other's do not."""
    target = merged.steps.get(name)
    if target is None or target not in opens:
        return Stays()
    opened, closed, currencies = opens[target]
    mine = opens.get(name)
    own_open, own_close, own_currencies = mine if mine is not None else (date.min, None, None)
    before = opened if own_open < opened else None
    later = own_close is None or (closed is not None and own_close > closed)
    after = closed if closed is not None and later else None
    narrower = own_currencies is None or not own_currencies <= (currencies or frozenset())
    only = currencies if currencies is not None and narrower else None
    return Stays(before, after, only)
