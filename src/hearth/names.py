"""How a ledger account's name reads to someone who has never seen a ledger."""

import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def readable(component: str) -> str:
    """One part of a ledger account's name as words: "GasAndElectricity" reads as "Gas and
    electricity", "Groceries" as itself, and an abbreviation such as "ATM" keeps its capitals.

    Hearth files a category Plaid names under a name joined up the way beancount requires, so
    without this a member would read the joined-up word.
    """
    words = _WORDS.findall(component)
    if not words or "".join(words) != component.replace("-", ""):
        return component
    first, *rest = words
    return " ".join([first, *(w if w.isupper() and len(w) > 1 else w.lower() for w in rest)])


def category_label(name: str) -> str:
    """A category as the app names it, by its ledger name.

    Spending reads as its most specific part, in words ("Expenses:Food:Dining" reads
    "Dining"). Income reads as all of its parts, as its most specific part is often whose it
    is ("Income:Salary:Avery" reads "Salary: Avery")."""
    root, _, rest = name.partition(":")
    if root == "Income" and rest:
        return ": ".join(readable(part) for part in rest.split(":"))
    return readable(name.rsplit(":", 1)[-1])


_LABELS: ContextVar[Mapping[str, str]] = ContextVar("labels", default=MappingProxyType({}))
"""The labels members gave the household's categories (``hearth.catalogue``), for the one ask
being answered: set by the doorway alone, from what disclosure read once for it
(`labels_told`); empty everywhere else, so a page reads every category as its name says."""


def labelled(name: str, guess: Callable[[str], str] = category_label) -> str:
    """How category `name` reads to a person: the label a member gave it, where the ask being
    answered was told one, else as `guess` reads its name. The one function every category
    told by the doorway is read through; its ledger name is always sent beside it, and stays
    the key everywhere it is stored."""
    return told_label(name) or guess(name)


def told_label(name: str) -> str | None:
    """The label a member gave category `name`, where the ask being answered was told one."""
    return _LABELS.get().get(name)


def last_part(name: str) -> str:
    """A category by its most specific part, in words, as Review names a suggestion."""
    return readable(name.rsplit(":", 1)[-1])


@contextmanager
def labels_told(found: Mapping[str, str]) -> Iterator[None]:
    """Read every category `labelled` reads inside this as `found` says."""
    token = _LABELS.set(MappingProxyType(dict(found)))
    try:
        yield
    finally:
        _LABELS.reset(token)


def household_name(account: str) -> str:
    """The name the household sees one of the ledger's accounts by, once it is owned: its name
    in the ledger without its kind, each part a word, so `Assets:Harbor:Joint-Checking` is
    `Harbor Joint Checking`. The command line takes the name a person gives."""
    parts = account.split(":")[1:] or [account]
    return " ".join(part.replace("-", " ").replace("_", " ") for part in parts)
