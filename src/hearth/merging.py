"""Merging one category into another, in the books (``docs/categories.md``, "Merging").

A merge is a books fact laid at each recompute, never written to any ledger: once the rulings,
the amendments and the entries made by hand are laid, every posting on the category merged is
posted to the one it was merged into instead, carrying ``merged-from`` as posting metadata so
the books file traces it, and before the balance checks run. The base, every ledger file and
every ruling stay as they are; taking the merge back gives back the books exactly.

Merges resolve in the log's own order (`resolve`): A into B, then B into C, lays A's and B's
postings on C; a merge into a category already merged goes on to where that one went; a
merge that would close a loop, of a category into itself, between roots, or of anything but a
category, is set aside with its reason. Laid over the books (`lay`), a merge whose category or
target the books cannot post its postings to is set aside too: the target not open on the day
of every posting moved onto it or not taking its currency, or a balance checked on either of
them or on any account above either short of the branch they share. A merge set aside changes
nothing, says why, and never fails a recompute.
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
    """The books hold no category it merges into."""
    NOT_OPEN = "not_open"
    """What it merges into is not open on the day of a posting it would take."""
    CURRENCY = "currency"
    """What it merges into does not take the currency of a posting it would take."""
    CHECKED = "checked"
    """The household's ledger checks a balance the move would change."""


@dataclass(frozen=True, slots=True)
class Merged:
    """What the merges on record did to the books."""

    into: Mapping[str, str] = field(default_factory=dict)
    """Each category merged that holds, with where its postings now are."""
    aside: Mapping[str, Why] = field(default_factory=dict)
    """Each merge on record that changes nothing, by the category it would merge, with why."""

    def target(self, name: str) -> str:
        """Where `name`'s postings are: its own name, unless a merge that holds moved them."""
        return self.into.get(name, name)


NOTHING = Merged()


def resolve(merges: Sequence[tuple[str, str]]) -> Merged:
    """The merges of `merges`, in the log's order, that can hold whatever the books say: each
    of a category into another under its root, resolving through those before it, never into
    itself. What it says of the books alone is decided at `lay`."""
    into: dict[str, str] = {}
    aside: dict[str, Why] = {}
    for name, target in merges:
        if not (is_category(name) and is_category(target)):
            aside[name] = Why.NOT_CATEGORY
            continue
        if root(name) != root(target):
            aside[name] = Why.ROOTS
            continue
        final = into.get(target, target)
        if final == name:
            aside[name] = Why.SAME
            continue
        into[name] = final
        aside.pop(name, None)
        # What went into this one goes on with it.
        for merged, went in list(into.items()):
            if went == name:
                into[merged] = final
    return Merged(into, aside)


def lay(
    entries: Sequence[Directive], merges: Sequence[tuple[str, str]]
) -> tuple[tuple[Directive, ...], Merged]:
    """`entries` with every merge on record that holds laid over them, and what each did.

    The merges resolve as `resolve` says; then each is asked of the books whether they can
    take it. One they cannot is set aside, and the rest resolve again without it, so a chain
    through a merge set aside stops where that one would have gone from: until none is set
    aside, at most once per merge."""
    opens = {e.account: e for e in entries if isinstance(e, Open)}
    closes = {e.account: e.date for e in entries if isinstance(e, Close)}
    checked = {e.account for e in entries if isinstance(e, Balance | Pad)}
    checked |= {e.source_account for e in entries if isinstance(e, Pad)}
    moved: dict[str, list[tuple[date, str]]] = {}
    for entry in entries:
        if isinstance(entry, Transaction):
            for posting in entry.postings:
                if posting.units is not None:
                    moved.setdefault(posting.account, []).append(
                        (entry.date, str(posting.units.currency))
                    )
    held: dict[str, Why] = {}
    while True:
        resolved = resolve([m for m in merges if m[0] not in held])
        found = {
            name: why
            for name, target in resolved.into.items()
            if (why := _why(name, target, opens, closes, checked, moved.get(name, ()))) is not None
        }
        if not found:
            break
        held |= found
    merged = Merged(resolved.into, {**resolved.aside, **held})
    if not merged.into:
        return tuple(entries), merged
    return tuple(_moved(entry, merged.into) for entry in entries), merged


def _why(
    name: str,
    target: str,
    opens: Mapping[str, Open],
    closes: Mapping[str, date],
    checked: Iterable[str],
    moved: Iterable[tuple[date, str]],
) -> Why | None:
    opened = opens.get(target)
    if opened is None:
        return Why.NOT_HELD
    if _checked_between(name, target, set(checked)):
        return Why.CHECKED
    closed = closes.get(target)
    for day, currency in moved:
        if day < opened.date or (closed is not None and day > closed):
            return Why.NOT_OPEN
        if opened.currencies and currency not in opened.currencies:
            return Why.CURRENCY
    return None


def _checked_between(name: str, target: str, checked: set[str]) -> bool:
    """Whether a balance is checked on either category or any account above either short of
    the branch the two share: the move would change it."""
    a, b = name.split(":"), target.split(":")
    shared = 0
    while shared < min(len(a), len(b)) and a[shared] == b[shared]:
        shared += 1
    above = {":".join(parts[:n]) for parts in (a, b) for n in range(shared + 1, len(parts) + 1)}
    return bool(above & checked)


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
