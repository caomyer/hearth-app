"""Merging one category into another, in the books (``docs/categories.md``, "Merging").

A merge is a books fact laid at each recompute, never written to any ledger: once the rulings,
the amendments and the entries made by hand are laid, every posting on the category merged is
posted to the one it was merged into instead, carrying ``merged-from`` as posting metadata so
the books file traces it, and before the balance checks run. The base, every ledger file and
every ruling stay as they are; taking the merge back gives back the books exactly.

Whether a merge stands is decided by the two categories' own directives alone (`standing`),
never by any row: every member is told of both once a merge declares them, so no refusal and
no set-aside can tell anyone of a row they may not see. A merge stands when the category it
goes into is open no later than the one merged, takes every currency it takes, closes no
earlier than it, is under the same root, and no balance is checked on either or on any account
above either short of the branch they share. Then every day the merged category can be posted
to, the other can, in every currency, so no row, whoever's and whenever it arrives, can ever
set a standing merge aside.

Merges resolve in the log's own order (`resolve`): A into B, then B into C, lays A's and B's
postings on C; a merge into a category already merged goes on to where that one went; one
that would close a loop is set aside. The recompute reads one resolved set, `standing`'s, for
suggestions, for what the import books and for what is laid: a merge set aside changes
nothing anywhere.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from beancount.core.data import Balance, Close, Directive, Open, Pad, Transaction

from hearth.categories import root
from hearth.names import is_category

MERGED_FROM = "merged-from"
"""The posting metadata that names the category a posting was merged from."""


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
    NOT_OPEN = "not_open"
    """What it merges into opens later than the category merged, or closes earlier."""
    CURRENCY = "currency"
    """What it merges into does not take every currency the category merged takes."""
    CHECKED = "checked"
    """The household's ledger checks a balance the move would change."""


@dataclass(frozen=True, slots=True)
class Merged:
    """What the merges on record do to the books."""

    into: Mapping[str, str] = field(default_factory=dict)
    """Each category merged that stands, with where its postings now are."""
    aside: Mapping[str, Why] = field(default_factory=dict)
    """Each merge on record that changes nothing, by the category it would merge, with why."""

    def target(self, name: str) -> str:
        """Where `name`'s postings are: its own name, unless a merge that stands moved them."""
        return self.into.get(name, name)


NOTHING = Merged()


def resolve(merges: Sequence[tuple[str, str]]) -> Merged:
    """The merges of `merges`, in the log's order, that can stand whatever any directive
    says: each of a category into another under its root, followed through those before it to
    where they end, never into itself. In one pass, each name followed once (`_Ends`)."""
    ends = _Ends()
    aside: dict[str, Why] = {}
    for name, target in merges:
        if not (is_category(name) and is_category(target)):
            aside[name] = Why.NOT_CATEGORY
        elif root(name) != root(target):
            aside[name] = Why.ROOTS
        elif ends.end(target) == name or name == target:
            aside[name] = Why.SAME
        else:
            ends.join(name, target)
    return Merged({name: ends.end(name) for name in ends.parent}, aside)


class _Ends:
    """Where each merged category's postings end up, followed with each step shortened as it
    is walked, so every question of it costs nearly nothing however long a chain grows."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def join(self, name: str, target: str) -> None:
        self.parent[name] = target

    def end(self, name: str) -> str:
        walked = []
        while name in self.parent:
            walked.append(name)
            name = self.parent[name]
        for step in walked:
            self.parent[step] = name
        return name


@dataclass(frozen=True, slots=True)
class _Directives:
    opens: Mapping[str, Open]
    closes: Mapping[str, date]
    checked: frozenset[str]


def _directives(entries: Iterable[Directive]) -> _Directives:
    opens: dict[str, Open] = {}
    closes: dict[str, date] = {}
    checked: set[str] = set()
    for entry in entries:
        if isinstance(entry, Open):
            opens[entry.account] = entry
        elif isinstance(entry, Close):
            closes[entry.account] = entry.date
        elif isinstance(entry, Balance):
            checked.add(entry.account)
        elif isinstance(entry, Pad):
            checked.update((entry.account, entry.source_account))
    return _Directives(opens, closes, frozenset(checked))


def standing(entries: Iterable[Directive], merges: Sequence[tuple[str, str]]) -> Merged:
    """The merges of `merges` that stand over the books whose directives `entries` hold, and
    each set aside with why: decided by the two categories' own opens, closes and the balance
    checks on them alone, never by a row (the module's rules). A merge set aside is left out
    and the rest resolve again, so a chain through it stops where it would have gone from."""
    found = _directives(entries)
    aside: dict[str, Why] = {}
    while True:
        resolved = resolve([m for m in merges if m[0] not in aside])
        failed = {
            name: why
            for name, target in resolved.into.items()
            if (why := _why(name, target, found)) is not None
        }
        if not failed:
            return Merged(resolved.into, {**resolved.aside, **aside})
        aside |= failed


def _why(name: str, target: str, found: _Directives) -> Why | None:
    into = found.opens.get(target)
    if into is None:
        return Why.NOT_HELD
    if _checked_between(name, target, found.checked):
        return Why.CHECKED
    merged = found.opens.get(name)
    if merged is None:
        # Opened nowhere, it holds no posting to move.
        return None
    if into.date > merged.date:
        return Why.NOT_OPEN
    closed = found.closes.get(target)
    if closed is not None and (found.closes.get(name) or date.max) > closed:
        return Why.NOT_OPEN
    if into.currencies and not (
        merged.currencies and set(merged.currencies) <= set(into.currencies)
    ):
        return Why.CURRENCY
    return None


def _checked_between(name: str, target: str, checked: frozenset[str]) -> bool:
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
    merged posted where its merge ends instead, saying where it was merged from. Once over the
    postings, whatever the number of merges."""
    if not merged.into:
        return tuple(entries)
    return tuple(_moved(entry, merged.into) for entry in entries)


def _moved(entry: Directive, into: Mapping[str, str]) -> Directive:
    if not isinstance(entry, Transaction) or not any(p.account in into for p in entry.postings):
        return entry
    postings = [
        p._replace(
            account=into[p.account],
            meta={**(p.meta or {}), MERGED_FROM: (p.meta or {}).get(MERGED_FROM, p.account)},
        )
        if p.account in into
        else p
        for p in entry.postings
    ]
    return entry._replace(postings=postings)
