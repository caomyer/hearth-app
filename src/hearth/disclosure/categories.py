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
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from hearth.accounts import Account
from hearth.catalogue import (
    FAR,
    GROUP_ID,
    LONGEST_LABEL,
    MOST_ORDERED,
    Act,
    Action,
    Anchored,
    Catalogue,
    CatalogueStore,
    Change,
    Refused,
    Subject,
    TakenBack,
    is_category,
    label_problem,
    new_group_id,
    skeleton,
    tidy,
)
from hearth.categories import Kind
from hearth.clock import Clock
from hearth.disclosure.common import Household, MemberRef
from hearth.disclosure.gate import Concealed
from hearth.disclosure.spending import Category as Booked
from hearth.disclosure.spending import Spending
from hearth.disclosure.statements import ledger, scope
from hearth.members import MemberId
from hearth.names import category_label, readable
from hearth.proposals import Owners, Rule, Source

__all__ = [
    "LONGEST_LABEL",
    "MOST_ORDERED",
    "OTHER_SECTION",
    "Act",
    "Action",
    "Categories",
    "Category",
    "CategoryDesk",
    "Group",
    "NotSaved",
    "Refused",
    "Section",
    "Sections",
    "Subject",
    "Told",
    "categories",
]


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
class Told:
    """One act on a category, as its history tells it: who, when, what, and whether the
    viewer may take it back."""

    act: Act
    """The act, or the first of the batch it was recorded in, or an undo."""
    batch: tuple[Act, ...]
    """Everything the act's batch did, an undo's being the batch it took back."""
    by: MemberRef | None
    undone: bool
    """Whether an undo took it back since."""
    yours: bool
    """Whether it is the viewer's own, standing, so theirs to take back."""


@dataclass(frozen=True, slots=True)
class Category:
    """One category the viewer may know of, with the spending screen's figures of it."""

    booked: Booked
    kind: Kind
    rules: tuple[Rule, ...]
    """What hearth has learned to suggest as it, or that the latest decisions or entries of a
    merchant disagree on it among others, of the rule's owners, the viewer among them."""
    guessed: str = ""
    """The label its ledger name reads as (``names.category_label``)."""
    hides: bool = False
    """Whether a member said to hide it when unused."""
    hidden: bool = False
    """Whether it is hidden: it hides when unused, and the viewer's twelve months book nothing
    to it, judged over what the viewer may see alone."""
    history: tuple[Told, ...] = ()

    @property
    def name(self) -> str:
        return self.booked.name

    @property
    def label(self) -> str:
        return self.booked.label


@dataclass(frozen=True, slots=True)
class Group:
    """Categories in one group: one a member made, a branch of the ledger's tree a member put
    them in or that they are guessed to be in (`group_of`), or, with no name, none."""

    name: str | None
    """A made group's id, the ledger branch, `Expenses:Food`, or None for no group."""
    categories: tuple[Category, ...]
    label: str | None = None
    made: bool = False
    """Whether a member made it, so it is the household's own, and may be empty."""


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
    catalogue: Catalogue = field(default_factory=Catalogue)
    """The acts every label, group and place was read from, for saying what each did."""

    def group_label(self, key: str) -> str:
        """How group `key` reads: as a member labelled it, or as the ledger names it."""
        return group_label(key, self.catalogue) or key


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


def own(h: Household) -> frozenset[str]:
    """Every category the parts the viewer's statements read book to, at any time."""
    return frozenset(name for name in ledger(h).books_to(scope(h).ledger) if is_category(name))


def told_of(h: Household, catalogue: Catalogue) -> frozenset[str]:
    """Every category the viewer is told of: each the parts their statements read book to, at
    any time (`own`), and each any member acted on, which the act made the household's.
    Nothing else, so no category only another member's private rows name is ever among them."""
    return own(h) | catalogue.declared


def categories(h: Household, found: Spending, catalogue: Catalogue | None = None) -> Categories:
    """Every category the viewer is told of (`told_of`), in its section and its group, as a
    member placed it or as guessed, labelled and ordered as members said, with `found`'s
    figures of it, and what the viewer has taught hearth of it."""
    catalogue = catalogue or Catalogue()
    s = found.scope
    every = {c.name: c for c in found.every}
    zero = Decimal(0)
    for name in told_of(h, catalogue) - every.keys():
        # Booked to only before the twelve months, or by no row the viewer may see: nothing
        # of it in any of them.
        months = tuple(zero for _ in found.columns)
        parent = name.rsplit(":", 1)[0]
        every[name] = Booked(name, category_label(name), parent, zero, 0, zero, 0, months)
    rules = _rules(h, every)
    used = {c.name for c in found.every}
    by_section: dict[Sections, list[Category]] = {key: [] for key in Sections}
    for name in sorted(every):
        kind = h.books.kind(name)
        booked = every[name]
        guessed = booked.label
        booked = replace(booked, label=catalogue.label(name) or guessed)
        hides = catalogue.hides(name)
        by_section[SECTION_OF[kind]].append(
            Category(
                booked,
                kind,
                rules.get(name, ()),
                guessed,
                hides,
                hides and name not in used,
                _history(h, catalogue, name),
            )
        )
    sections = tuple(
        Section(key, _groups(key, found_in, catalogue)) for key, found_in in by_section.items()
    )
    told = {rule.owners for c in every for rule in rules.get(c, ())}
    on = {
        owners: tuple(a for a in s.accounts if a.owners == owners)
        for owners in sorted(told, key=sorted)
    }
    return Categories(found, sections, on, catalogue)


def placed_in(
    name: str, section: Sections, among: Iterable[str], catalogue: Catalogue
) -> str | None:
    """The group `name` is in: the made group of its section a member put it in; none where
    a member said none; and otherwise its guess (`group_of`). A branch of the ledger's tree is
    only ever a guess, so a group a viewer is shown is one their own categories are in."""
    chosen = catalogue.group(name)
    if chosen == "":
        return None
    if chosen in catalogue.made_groups and catalogue.section(chosen) == section.value:
        return chosen
    return group_of(name, among)


def _groups(
    section: Sections, found: Sequence[Category], catalogue: Catalogue
) -> tuple[Group, ...]:
    names = [c.name for c in found]
    grouped: dict[str | None, list[Category]] = {}
    for category in found:
        grouped.setdefault(placed_in(category.name, section, names, catalogue), []).append(category)
    for made in catalogue.made_groups:
        if catalogue.section(made) == section.value:
            grouped.setdefault(made, [])
    first = {key: i for i, key in enumerate(grouped)}

    def order(key: str | None) -> tuple[int, int, str]:
        at = catalogue.position(Subject.GROUP, key) if key is not None else None
        return (FAR + 1 if at is None else at, first[key], key or "")

    def inside(category: Category) -> tuple[int, str]:
        at = catalogue.position(Subject.CATEGORY, category.name)
        return (FAR + 1 if at is None else at, category.name)

    return tuple(
        Group(
            key,
            tuple(sorted(grouped[key], key=inside)),
            group_label(key, catalogue),
            key is not None and GROUP_ID.fullmatch(key) is not None,
        )
        for key in sorted(grouped, key=order)
    )


def group_label(key: str | None, catalogue: Catalogue) -> str | None:
    if key is None:
        return None
    return catalogue.group_label(key) or readable(key.split(":", 1)[-1])


def _history(h: Household, catalogue: Catalogue, name: str) -> tuple[Told, ...]:
    """Every act on `name`, oldest first, by whom: an act on the household's categories is
    nobody's money, so whoever is told of the category is told who did what to it, and when."""
    found = []
    for act in catalogue.of(name):
        if act.action is Action.UNDO:
            batch = catalogue.batch(act.withdraws or 0)
        elif act.id != act.batch:
            # Told once, with the batch it was recorded in.
            continue
        else:
            batch = catalogue.batch(act.id)
        undone = act.id in catalogue.withdrawn
        yours = act.member_id == h.viewer.id and act.action is not Action.UNDO and not undone
        found.append(Told(act, batch, h.ref_for(act.member_id), undone, yours))
    return tuple(found)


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


class NotSaved(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """An act that was not saved, and why, in the engine's word."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


OTHER_SECTION = "other_section"
"""A category goes into a group of its own section only: moving it out of its section is
changing its kind, which this desk does not do."""


class CategoryDesk:
    """Where a member changes how the household's categories read (``hearth.catalogue``):
    only categories they are told of (`told_of`), and groups made or guessed among them, each
    anything else concealed exactly as something missing; any member may, as
    ``access.may_shape_categories`` says. Nothing here changes a figure or starts a recompute.
    """

    def __init__(
        self, h: Household, store: CatalogueStore, clock: Clock, anchored: Anchored
    ) -> None:
        self._h = h
        self._store = store
        self._clock = clock
        self._catalogue = store.read(clock(), anchored)
        self._told = told_of(h, self._catalogue)

    @property
    def catalogue(self) -> Catalogue:
        return self._catalogue

    def _member(self) -> MemberId:
        if not self._h.gate.may_shape_categories():
            raise Concealed
        return self._h.viewer.id

    def _category(self, name: str) -> str:
        if name not in self._told:
            raise Concealed
        return name

    def _section(self, name: str) -> Sections:
        return SECTION_OF[self._h.books.kind(name)]

    def _guessed(self) -> dict[str, set[Sections]]:
        """Every branch of the ledger's tree a category the member is told of is guessed to
        be in, with the sections it is in them: the branches the member is shown, and so may
        label and order. Never one only another member's categories are in."""
        by_section: dict[Sections, list[str]] = {}
        for name in self._told:
            by_section.setdefault(self._section(name), []).append(name)
        found: dict[str, set[Sections]] = {}
        for section, among in by_section.items():
            for name in among:
                branch = group_of(name, among)
                if branch is not None:
                    found.setdefault(branch, set()).add(section)
        return found

    def _group(self, key: str) -> str:
        """A group the member may name: a made one standing, or a branch they are shown."""
        if key in self._catalogue.made_groups or key in self._guessed():
            return key
        raise Concealed

    def _record(self, *changes: Change) -> Act:
        return self._store.record(self._member(), changes, at=self._clock())

    def _label(self, text: str, taken: Iterable[str]) -> str:
        problem = label_problem(text)
        if problem is not None:
            raise NotSaved(problem.value)
        found = tidy(text)
        if skeleton(found) in {skeleton(t) for t in taken}:
            raise NotSaved(Refused.TAKEN.value)
        return found

    def _read_in(self, sections: set[Sections], but: str | None) -> list[str]:
        """How every category and group the member is told of in `sections` reads now, but
        `but`: what a new label may not read the same as."""
        found = [
            self._catalogue.label(name) or category_label(name)
            for name in self._told
            if name != but and self._section(name) in sections
        ]
        found += [
            group_label(g, self._catalogue) or ""
            for g in self._catalogue.made_groups
            if g != but and self._catalogue.section(g) in {s.value for s in sections}
        ]
        found += [
            group_label(b, self._catalogue) or ""
            for b, among in self._guessed().items()
            if b != but and among & sections
        ]
        return found

    def label(self, name: str, text: str | None) -> Act:
        """Label category `name` `text`, or, with None, read it as its name says again."""
        self._category(name)
        taken = self._read_in({self._section(name)}, name)
        value = None if text is None else self._label(text, taken)
        return self._record(Change(Subject.CATEGORY, name, Action.LABEL, value))

    def regroup(self, name: str, group: str | None) -> Act:
        """Put category `name` in `group`: a made group of its own section, "" for none, or
        None for its guess again. A branch of the ledger's tree is no group to put it in."""
        self._category(name)
        if group:
            if group not in self._catalogue.made_groups:
                raise Concealed
            if self._catalogue.section(group) != self._section(name).value:
                raise NotSaved(OTHER_SECTION)
        return self._record(Change(Subject.CATEGORY, name, Action.GROUP, group))

    def hide(self, name: str, hides: bool) -> Act:
        self._category(name)
        return self._record(Change(Subject.CATEGORY, name, Action.HIDE, "1" if hides else "0"))

    def order(self, names: Sequence[str]) -> Act:
        """Put the categories `names` in that order, each one place after the one before."""
        if not names or len(set(names)) != len(names) or len(names) > MOST_ORDERED:
            raise Concealed
        for name in names:
            self._category(name)
        return self._record(
            *(Change(Subject.CATEGORY, n, Action.POSITION, str(i)) for i, n in enumerate(names))
        )

    def new_group(self, section: Sections, text: str) -> tuple[Act, str]:
        """Make a group of `section` labelled `text`: its id, ten random characters."""
        self._member()
        label = self._label(text, self._read_in({section}, None))
        group = new_group_id()
        act = self._record(
            Change(Subject.GROUP, group, Action.DECLARE, label),
            Change(Subject.GROUP, group, Action.SECTION, section.value),
        )
        return act, group

    def label_group(self, group: str, text: str | None) -> Act:
        """Label `group` `text`; for a branch, with None, read it as the ledger names it
        again. A made group always has a label."""
        self._group(group)
        if text is None and GROUP_ID.fullmatch(group):
            raise NotSaved(Refused.EMPTY.value)
        made = self._catalogue.section(group)
        sections = {Sections(made)} if made else self._guessed().get(group, set())
        value = None if text is None else self._label(text, self._read_in(sections, group))
        return self._record(Change(Subject.GROUP, group, Action.LABEL, value))

    def order_groups(self, groups: Sequence[str]) -> Act:
        if not groups or len(set(groups)) != len(groups) or len(groups) > MOST_ORDERED:
            raise Concealed
        for group in groups:
            self._group(group)
        return self._record(
            *(Change(Subject.GROUP, g, Action.POSITION, str(i)) for i, g in enumerate(groups))
        )

    def own_acts(self) -> list[tuple[int, datetime]]:
        """Every act the member may take back, newest first: their own, standing, never
        anyone else's (``hearth.told``)."""
        return self._catalogue.undoable(self._member())

    def undo(self, act_id: int) -> Act:
        """Take back the member's own act `act_id`, whole, once: as a ruling is, only by the
        member who made it; anyone else changes it by acting again. Another's, one taken back
        already, an undo, or none at all is concealed as something missing."""
        member = self._member()
        found = next((a for a in self._catalogue.acts if a.id == act_id), None)
        if found is None or (act_id, found.at) not in self.own_acts():
            raise Concealed
        try:
            self._store.undo(member, found, at=self._clock())
        except TakenBack:
            raise Concealed from None
        return found
