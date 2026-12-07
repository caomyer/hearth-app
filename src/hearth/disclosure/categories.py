"""The household's categories, as one viewer may know of them (``docs/categories.md``).

A category is an income or expense account of the books, nothing more. This view tells a
viewer of every category the parts they may see in full book to, at any time, and of no other:
exactly what their statements read (``hearth.disclosure.statements``), decided once, before
anything is named. So a category only another member's rows name, or rows of a part shared
short of everything, is never named here, and nothing a member does on accounts the viewer
may not see in full changes a byte of what the viewer is told.

Every figure is the spending screen's own (``hearth.disclosure.spending``): this month and the
usual month of each category are its money over the month asked and the mean of the months
the books hold in full, each a leaf written once, and every total the sum of its leaves as
written. Nothing is worked out again here but which section and group each falls in, which
are guessed from its kind and its name, and stored nowhere.

What hearth has learned to suggest (``hearth.proposals``, ``Books.learned``) is told only to
the members who review the rows it would be suggested for (``access.may_review``): the owners
of the accounts it learned on, and no one else, whatever anyone shares.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from hearth.accounts import Account
from hearth.categories import Kind
from hearth.disclosure.common import Household
from hearth.disclosure.spending import Category as Booked
from hearth.disclosure.spending import Spending
from hearth.disclosure.statements import ledger
from hearth.names import category_label, readable
from hearth.proposals import Owners, Rule, Source

__all__ = ["Categories", "Category", "Group", "Section", "Sections", "categories"]


class Sections(StrEnum):
    """The three fixed sections every category is in, by its root and kind, never stored."""

    SPENDING = "spending"
    INCOME = "income"
    NOT_SPENDING = "not_spending"
    """Expenses of kind tax and of kind not spending: money out that is not spending."""

    @property
    def label(self) -> str:
        return LABELS[self]


LABELS = {
    Sections.SPENDING: "Spending",
    Sections.INCOME: "Income",
    Sections.NOT_SPENDING: "Not counted as spending",
}

SECTION_OF = {
    Kind.SPENDING: Sections.SPENDING,
    Kind.PAY: Sections.INCOME,
    Kind.INVESTMENT_INCOME: Sections.INCOME,
    Kind.OTHER_INCOME: Sections.INCOME,
    Kind.TAX: Sections.NOT_SPENDING,
    Kind.NOT_SPENDING: Sections.NOT_SPENDING,
}


@dataclass(frozen=True, slots=True)
class Category:
    """One category the viewer may know of, with the spending screen's figures of it."""

    booked: Booked
    kind: Kind
    rules: tuple[Rule, ...]
    """What hearth has learned to suggest as it, or that the latest decisions or entries of a
    merchant disagree on it among others, of the rule's owners, the viewer among them."""

    @property
    def name(self) -> str:
        return self.booked.name


@dataclass(frozen=True, slots=True)
class Group:
    """Categories guessed to belong together from the ledger's tree: the first part of their
    name below the root (`group_of`). None for those in no group."""

    name: str | None
    """The ledger branch, `Expenses:Food`; None for the categories in no group."""
    categories: tuple[Category, ...]

    @property
    def label(self) -> str | None:
        return None if self.name is None else readable(self.name.split(":", 1)[1])


@dataclass(frozen=True, slots=True)
class Section:
    key: Sections
    groups: tuple[Group, ...]

    @property
    def categories(self) -> tuple[Category, ...]:
        return tuple(c for g in self.groups for c in g.categories)


@dataclass(frozen=True, slots=True)
class Categories:
    spending: Spending
    """The month asked, as the spending screen reads it, its moves between accounts among it."""
    sections: tuple[Section, ...]
    """Spending, income, and what is not counted as spending, in that order."""
    on: Mapping[Owners, tuple[Account, ...]]
    """The accounts each set of owners a rule is told of owns together and alone: the
    accounts it learned on."""


def group_of(name: str, among: Iterable[str]) -> str | None:
    """The group `name` is guessed to be in: the first part of its name below its root, its
    branch, where the name goes deeper than that or another of `among` is beneath it;
    otherwise none. "Expenses:Food:Dining" is in "Expenses:Food", and so is "Expenses:Food"
    when "Expenses:Food:Dining" is among them; "Expenses:Groceries" alone is in none."""
    parts = name.split(":")
    if len(parts) > 2:
        return ":".join(parts[:2])
    if len(parts) == 2 and any(other.startswith(f"{name}:") for other in among):
        return name
    return None


def categories(h: Household, found: Spending) -> Categories:
    """Every category the parts of `found`'s scope book to, at any time, in its section and
    guessed group, with `found`'s figures of it, and what the viewer has taught hearth of it."""
    s = found.scope
    every = {c.name: c for c in found.every}
    zero = Decimal(0)
    for name in ledger(h).books_to(s.ledger) - every.keys():
        # Booked to only before the twelve months: nothing of it in any of them.
        months = tuple(zero for _ in found.columns)
        parent = name.rsplit(":", 1)[0]
        every[name] = Booked(name, category_label(name), parent, zero, 0, zero, 0, months)
    rules = _rules(h, every)
    by_section: dict[Sections, list[Category]] = {key: [] for key in Sections}
    for name in sorted(every):
        kind = h.books.kind(name)
        by_section[SECTION_OF[kind]].append(Category(every[name], kind, rules.get(name, ())))
    sections = tuple(Section(key, _groups(found_in)) for key, found_in in by_section.items())
    told = {rule.owners for c in every for rule in rules.get(c, ())}
    on = {
        owners: tuple(a for a in s.accounts if a.owners == owners)
        for owners in sorted(told, key=sorted)
    }
    return Categories(found, sections, on)


def _groups(found: Sequence[Category]) -> tuple[Group, ...]:
    names = [c.name for c in found]
    grouped: dict[str | None, list[Category]] = {}
    for category in found:
        grouped.setdefault(group_of(category.name, names), []).append(category)
    return tuple(Group(name, tuple(members)) for name, members in grouped.items())


def _rules(h: Household, listed: Mapping[str, object]) -> dict[str, tuple[Rule, ...]]:
    """Each listed category with what has been learned of it, by owners the viewer is one of.

    A rule names categories only of rows of accounts its owners own, so every one it names is
    the viewer's to know of; one that is not listed all the same is left out, never added."""
    found: dict[str, list[Rule]] = {}
    for rule in h.books.learned:
        if not h.gate.may_review(rule.owners):
            continue
        for name in rule.among:
            if name in listed:
                found.setdefault(name, []).append(rule)
    return {
        name: tuple(
            sorted(
                rules,
                key=lambda r: (
                    r.account is None,
                    r.source is Source.BANK,
                    -r.in_all,
                    r.named,
                    r.key,
                ),
            )
        )
        for name, rules in found.items()
    }
