"""How a ledger account's name reads to someone who has never seen a ledger."""

import re
import unicodedata
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from types import MappingProxyType

from beancount.core.account import is_valid

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


ROOTS = frozenset({"Assets", "Liabilities", "Equity", "Income", "Expenses"})
"""The five kinds of account the books keep, each the first part of an account's name."""


def is_account(name: str) -> bool:
    """Whether `name` is an account's name: beancount's own rule (``account.is_valid``, the
    names the beancount hearth runs loads: each part a letter or digit of any script, an
    upper-case letter or a digit first, and hyphens), under one of the five `ROOTS`. The one
    rule hearth has for an account's name; nothing tests one by a pattern of its own."""
    return (
        isinstance(name, str) and name.split(":", 1)[0] in ROOTS and ":" in name and is_valid(name)
    )


LOOKALIKE = frozenset({"LATIN", "CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE", "COPTIC"})
"""Scripts whose letters pass for one another's."""


def mixes_scripts(text: str) -> bool:
    """Whether `text` holds letters of more than one of the scripts that pass for one
    another's, as a Latin "ard" after a Cyrillic letter that reads as C: no question of
    whether it is an account's name (`is_account`), which any script may be, but of whether
    it would read as another's."""
    scripts = {
        script
        for char in text
        if unicodedata.category(char)[0] == "L"
        and (script := unicodedata.name(char, "").split(" ", 1)[0]) in LOOKALIKE
    }
    return len(scripts) > 1


def is_category(name: str) -> bool:
    """Whether `name` is a category's: an account's name under Income or Expenses."""
    return is_account(name) and name.split(":", 1)[0] in ("Income", "Expenses")


def is_category_or_root(name: str) -> bool:
    """A category, or the whole of Income or of Expenses, as the journal is narrowed."""
    return name in ("Income", "Expenses") or is_category(name)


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


@dataclass(frozen=True, slots=True)
class Labels:
    """What members called the household's categories, and the branches of the ledger's tree
    a viewer is shown as groups (``hearth.catalogue``): two kinds of name, kept apart, as a
    category's label names its own money alone and never a branch that adds up others, even
    one of the same ledger name."""

    categories: Mapping[str, str] = field(default_factory=dict)
    branches: Mapping[str, str] = field(default_factory=dict)


NONE = Labels()
"""No label at all."""

_LABELS: ContextVar[Labels | None] = ContextVar("labels", default=None)
"""The labels for the one ask being answered: set by the doorway alone, from what disclosure
read once for it (`labels_told`); none everywhere else, so a page reads every category and
every branch as its name says."""


def labelled(category: str, guess: Callable[[str], str] = category_label) -> str:
    """How `category` reads to a person, as one category's own money: the label a member gave
    it, where the ask being answered was told one, else as `guess` reads its name. Never for a
    line that adds up a branch (`branch_labelled`). The one function every category told by
    the doorway is read through; its ledger name is always sent beside it, as the key."""
    return told_label(category) or guess(category)


def told_label(category: str) -> str | None:
    """The label a member gave `category`, where the ask being answered was told one."""
    return (_LABELS.get() or NONE).categories.get(category)


def branch_labelled(branch: str) -> str:
    """How a line that adds up a branch of the ledger's tree reads: the label a member gave
    that branch as a group, where the viewer is shown it, else its own last part in words;
    never a category's label, whatever category shares its ledger name."""
    return (_LABELS.get() or NONE).branches.get(branch) or last_part(branch)


def last_part(name: str) -> str:
    """A category by its most specific part, in words, as Review names a suggestion."""
    return readable(name.rsplit(":", 1)[-1])


@contextmanager
def labels_told(found: Labels) -> Iterator[None]:
    """Read every category and branch read inside this as `found` says."""
    token = _LABELS.set(
        Labels(MappingProxyType(dict(found.categories)), MappingProxyType(dict(found.branches)))
    )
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
