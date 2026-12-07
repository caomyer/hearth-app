"""How a ledger account's name reads to someone who has never seen a ledger."""

import re
import unicodedata
from bisect import bisect_right
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from types import MappingProxyType

from beancount.core.data import Open
from beancount.parser.parser import parse_string

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


ROOTS = frozenset({"Assets", "Liabilities", "Equity", "Income", "Expenses"})
"""The five kinds of account the books keep, each the first part of an account's name."""


def is_account(name: str) -> bool:
    """Whether `name` is an account's name: one beancount's own parser, the one every ledger
    hearth reads goes through, reads as a single account under one of the five `ROOTS`, the
    very string given and nothing else (no normalising: an NFC and an NFD "Café" are two names,
    as they are to beancount). A name the books already hold is an account's, whatever it
    looks like, so this is the one test of a name that refers to an account or a category; a
    name a member newly types passes `is_typed_account` as well. Nothing tests a name by a
    pattern of its own: the parser decides, its lexer and its check of the root and first part
    alike, so whatever passes is written into a ledger and read back as exactly itself."""
    return isinstance(name, str) and name.split(":", 1)[0] in ROOTS and _parses_as_one(name)


@lru_cache(maxsize=1 << 14)
def _parses_as_one(name: str) -> bool:
    """Whether beancount's parser reads `name`, opened on a line of its own, as one account of
    exactly that name, with no error and nothing else: a name holding a line's end, a space, a
    comment or a directive reads as something more or something less, and is refused."""
    entries, errors, _ = parse_string(f"2000-01-01 open {name}\n")
    return (
        not errors
        and len(entries) == 1
        and isinstance(entries[0], Open)
        and entries[0].account == name
    )


UNSEEN = frozenset({"Cc", "Cf", "Cn", "Co", "Cs", "Zl", "Zp", "Zs"})
"""Unicode's kinds of character that show nothing, or show as nothing: controls, format
characters (zero-width joiners and spaces, the marks that turn a line's direction),
unassigned and private ones, and every kind of space."""

IGNORABLE: tuple[tuple[int, int], ...] = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)
"""Unicode's Default_Ignorable_Code_Point, every range of it, inclusive: the characters a
renderer shows nothing for unless it can do something with them, such as the combining
grapheme joiner, the variation selectors and the Hangul fillers, whatever their category.
Taken from DerivedCoreProperties.txt of Unicode 16.0.0, the version Python 3.14's
`unicodedata` ships (``unicodedata.unidata_version``); a test checks it against what
`unicodedata` itself can say of each."""


def unseen(char: str) -> bool:
    """Whether `char` shows nothing, or shows as nothing: of one of the `UNSEEN` categories,
    or default ignorable (`IGNORABLE`)."""
    if unicodedata.category(char) in UNSEEN:
        return True
    code = ord(char)
    found = bisect_right(IGNORABLE, (code, 0x10FFFF)) - 1
    return found >= 0 and IGNORABLE[found][0] <= code <= IGNORABLE[found][1]


def is_typed_account(name: str) -> bool:
    """Whether a member may newly type `name` into hearth as an account's: an account's name
    (`is_account`), holding no character that shows nothing or turns a line's direction
    (`unseen`), no part of which mixes scripts that pass for one another's (`mixes_scripts`).
    The second test is for what a member types alone, never for a name the books already
    hold, which `is_account` decides by itself; `check_named` decides which applies, and adds
    that a new name must not read as one the member is told of."""
    try:
        check_named(name, ())
    except ValueError:
        return False
    return True


class Unlike(StrEnum):
    """Why a name a member newly types is not one hearth takes, though beancount would."""

    UNSEEN = "unseen"
    """It holds a character that shows nothing or turns a line's direction (`unseen`)."""
    MIXED = "mixed"
    """A part mixes letters of scripts that pass for one another's (`mixes_scripts`)."""
    TAKEN = "taken"
    """It reads the same as an account the member is told of (`reads_as`)."""


SAID: Mapping[Unlike, str] = MappingProxyType(
    {
        Unlike.UNSEEN: (
            "That name has a character in it that shows nothing, such as a zero-width space"
            " or a mark that turns the text's direction. Type the name again without it."
        ),
        Unlike.MIXED: (
            "Part of that name mixes letters of alphabets that look alike, such as a"
            " Cyrillic letter among Latin ones, so it would read as another name. Type it in"
            " one alphabet."
        ),
        Unlike.TAKEN: (
            "That name reads the same as one you already have, differing only in capitals,"
            " width, accents written another way or characters that show nothing. Choose"
            " that one, or a name that reads differently."
        ),
    }
)
"""What each refusal of a newly typed name says, in words a person can act on."""


class NewName(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """A name the books do not hold, so newly typed, that hearth does not take (`Unlike`)."""

    def __init__(self, why: Unlike) -> None:
        super().__init__(SAID[why])
        self.why = why


def reads_as(name: str) -> str:
    """How `name` reads to a person, as labels are compared (``catalogue.tidy``): in
    Unicode's compatible form, so width and how an accent is written do not count, without
    the characters that show nothing (`unseen`), and with case folded."""
    shown = unicodedata.normalize("NFKC", name)
    return "".join(c for c in shown if not unseen(c)).casefold()


def check_named(name: str, told: Collection[str]) -> None:
    """The one test of an account's or a category's name a member gives hearth, on every
    path that takes one (a review booking, a move, a split, an entry's change, an entry made
    by hand, a count, an account named): `told` is every account the member is told of.

    The tier is decided by whether the name is held, never by the act: a name exactly one of
    `told` is an account's by `is_account` alone, whatever it looks like. Any other is newly
    typed: it must pass `is_typed_account`, and must not read the same as any of `told`
    (`reads_as`). An account the member is not told of counts for neither, so a refusal
    never says that another member's private account exists: a name is answered as it would
    be if that account did not. Raises `ValueError` for no account's name at all, and
    `NewName`, saying why, for a new one hearth does not take."""
    if not is_account(name):
        raise ValueError(f"{name!r} is not a beancount account name")
    if name in told:
        return
    if any(map(unseen, name)):
        raise NewName(Unlike.UNSEEN)
    if any(map(mixes_scripts, name.split(":")[1:])):
        raise NewName(Unlike.MIXED)
    key = reads_as(name)
    if any(reads_as(other) == key for other in told):
        raise NewName(Unlike.TAKEN)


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
