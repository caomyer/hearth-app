"""What the books file must be, for the tests: the books hearth computed, as beancount itself
reads them back, and nothing it had to work out again."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from beancount import loader
from beancount.core.data import Directive, Open, Transaction
from beancount.core.inventory import Inventory

from hearth.books import Books


def read_back(path: Path) -> list[Directive]:
    """The file as beancount loads it, uncached, so nothing is written beside it, refusing one
    beancount reports any error in."""
    entries, errors, _ = loader._load([(str(path), True)], None, None, None)
    assert [error.message for error in errors] == []
    return list(entries)


def balances(entries: Iterable[Directive]) -> dict[str, str]:
    """What every account holds after every entry, lots and their cost included."""
    held: defaultdict[str, Inventory] = defaultdict(Inventory)
    for entry in entries:
        if isinstance(entry, Transaction):
            for posting in entry.postings:
                held[posting.account].add_position(posting)
    return {account: str(inventory) for account, inventory in sorted(held.items())}


def kinds(entries: Iterable[Directive]) -> Counter[str]:
    return Counter(type(entry).__name__ for entry in entries)


def bare(entry: Directive) -> Directive:
    """`entry` without where it was read from, and without what beancount notes for itself as
    it books an entry, as `__tolerances__` and `__automatic__`, which no file holds."""

    def strip(meta: dict[str, Any] | None) -> dict[str, Any]:
        return {
            k: v
            for k, v in (meta or {}).items()
            if k not in ("filename", "lineno") and not k.startswith("__")
        }

    if isinstance(entry, Transaction):
        entry = entry._replace(postings=[p._replace(meta=strip(p.meta)) for p in entry.postings])
    if isinstance(entry, Open):
        # No currencies is written as none, whether hearth held them as None or [].
        entry = entry._replace(currencies=entry.currencies or [])
    return entry._replace(meta=strip(entry.meta))


def same_entries(found: Iterable[Directive], books: Iterable[Directive]) -> bool:
    """Whether `found` are exactly the entries `books` holds, field by field, whatever order
    beancount puts a day's entries in."""

    def key(entry: Directive) -> tuple[str, str]:
        return type(entry).__name__, repr(entry)

    return sorted(map(bare, found), key=key) == sorted(map(bare, books), key=key)


def holds_the_books(path: Path, found: Books) -> list[Directive]:
    """Hold the file at `path` to the books `found`: it loads with no error, every account
    holds exactly what the books say, it has the same entries of each kind, so no plugin made
    or dropped any as it was read, and every entry reads back exactly as the books hold it,
    every string of it included. Returns what it read."""
    entries = read_back(path)
    assert balances(entries) == balances(found.entries)
    assert kinds(entries) == kinds(found.entries)
    assert same_entries(entries, found.entries)
    return entries
