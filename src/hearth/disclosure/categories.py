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

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from typing import Concatenate

from beancount.core.data import Open, Transaction

from hearth import merging
from hearth.accounts import Account
from hearth.books import bank_named
from hearth.catalogue import (
    GROUP_ID,
    LONGEST_LABEL,
    MOST_ORDERED,
    SOURCES,
    SPENDING,
    Act,
    Action,
    Catalogue,
    CatalogueStore,
    Change,
    Refused,
    Stale,
    Subject,
    TakenBack,
    is_category,
    label_problem,
    new_group_id,
    read_rule,
    rule_name,
    skeleton,
    tidy,
)
from hearth.categories import Kind, check, guess, root
from hearth.clock import Clock
from hearth.disclosure.common import Household, MemberRef
from hearth.disclosure.gate import Concealed
from hearth.disclosure.grouping import (
    SECTION_OF,
    Sections,
    group_label,
    group_of,
    placed,
)
from hearth.disclosure.spending import USUAL_MONTHS, Spending, first_day
from hearth.disclosure.spending import Category as Booked
from hearth.disclosure.statements import ledger, scope
from hearth.members import MemberId
from hearth.merging import MERGED_FROM
from hearth.months import Month
from hearth.names import NewName, Unlike, category_label, check_named
from hearth.ownbooks import ORIGIN
from hearth.plaid.booking import group as bank_words
from hearth.proposals import Owners, Rule, Source
from hearth.reports.common import is_balance_sheet
from hearth.reports.statements import Period
from hearth.starters import SETS, Start, StarterSet

__all__ = [
    "LONGEST_LABEL",
    "MOST_ORDERED",
    "NOT_A_KIND",
    "OTHER_SECTION",
    "SECTION_OF",
    "SECTION_ROOT",
    "SOURCES",
    "Act",
    "Action",
    "Categories",
    "Category",
    "CategoryDesk",
    "Forgotten",
    "Group",
    "NotSaved",
    "Refused",
    "Section",
    "Sections",
    "Starters",
    "Subject",
    "Told",
    "categories",
    "rule_name",
]


SECTION_KIND = {
    Sections.SPENDING: Kind.SPENDING,
    Sections.INCOME: Kind.OTHER_INCOME,
    Sections.NOT_SPENDING: Kind.TAX,
}
"""A kind of each section, for placing categories already known to be in it."""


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
    merged_from: tuple[str, ...] = ()
    """Each category merged into it that holds and that the viewer is told of
    (`merged_told`): its rows are this one's now, all those it can take."""
    merged_into: str | None = None
    """The category it was merged into, where it stands."""
    stays: merging.Stays = field(default_factory=merging.Stays)
    """What of its rows stay on it, as the one it was merged into cannot take them, from that
    one's directives alone (``merging.stays``)."""
    made: bool = False
    """Whether a member made it, and it stands made: the books open it, it is listed for
    every member whatever books to it, and it may be removed while nothing of the viewer's
    books to it."""
    banks: tuple[tuple[str, str], ...] = ()
    """Each of Plaid's categories the household's map sends to it, while it stands made, with
    it in words: the bank's rows of each are merged into it (``catalogue.Catalogue.laid``)."""
    aside: tuple[str, merging.Why] | None = None
    """Its own merge on record that the books set aside at the recompute, changing nothing:
    the category it would go into, and why (``merging.standing``)."""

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
    forgotten: tuple[Forgotten, ...] = ()
    """Every rule the viewer's owner sets forgot that stands, newest first."""
    named: frozenset[str] = frozenset()
    """Every category the viewer is told of, those merged away among them (`merged_told`),
    which a history may name; any other is said as a category, never by its name."""

    def group_label(self, key: str) -> str:
        """How group `key` reads: as a member labelled it, or as the ledger names it."""
        return group_label(key, self.catalogue) or key


def own(h: Household) -> frozenset[str]:
    """Every category the parts the viewer's statements read book to, at any time."""
    return frozenset(name for name in ledger(h).books_to(scope(h).ledger) if is_category(name))


def hidden(h: Household, catalogue: Catalogue) -> frozenset[str]:
    """Every category hidden from the viewer's pickers and lists: one a member said to hide
    when unused that none of the viewer's own twelve months books to, the months the
    Categories screen draws, judged over what the viewer may see alone. Never a row's own:
    whatever books to a category shows it, hidden or not."""
    hides = {name for name in catalogue.declared if catalogue.hides(name)}
    if not hides:
        return frozenset()
    today = h.books.as_of
    start = Month.of(today)
    for _ in range(USUAL_MONTHS):
        start = start.previous()
    span = Period(first_day(start), today)
    return frozenset(hides - set(ledger(h).rows(span, scope(h).ledger)))


def shown_branches(h: Household, catalogue: Catalogue) -> frozenset[str]:
    """Every branch of the ledger's tree the viewer is shown as a group: each one a category
    they are told of is guessed into, among the others of its section."""
    told = told_of(h, catalogue)
    by_section: dict[Sections, list[str]] = {}
    for name in told:
        by_section.setdefault(SECTION_OF[h.books.kind(name)], []).append(name)
    return frozenset(
        branch
        for among in by_section.values()
        for name in among
        if (branch := group_of(name, among)) is not None
    )


def told_of(h: Household, catalogue: Catalogue) -> frozenset[str]:
    """Every category the viewer is told of: each the parts their statements read book to, at
    any time (`own`), and each any member acted on, which the act made the household's.
    Nothing else, so no category only another member's private rows name is ever among them.
    The desk acts on exactly these; the screen lists them but a category merged away whose
    rows the viewer's statements no longer read (`listed`)."""
    return own(h) | catalogue.declared


def listed(h: Household, catalogue: Catalogue) -> frozenset[str]:
    """Every category the screen lists: each the viewer is told of (`told_of`), but one merged
    into another that none of the rows their statements read stay on, which they are told of
    through the one it went into (`merged_from`) and may still act on; and but one made once
    and removed or taken back since that none of those rows book to, as a category nobody
    made is listed only by what books to it."""
    found = own(h)
    gone = h.books.merged.steps.keys() | catalogue.unmade
    return frozenset(n for n in told_of(h, catalogue) if n not in gone or n in found)


def merged_told(h: Household, catalogue: Catalogue) -> frozenset[str]:
    """Every category merged away that holds and the viewer is told of: one a member declared,
    or one a posting the viewer's statements read in full was merged from (``merging``),
    exactly as `own` tells a category by the rows that book to it. Never one only another
    member's private rows were merged from."""
    into = h.books.merged.into
    if not into:
        return frozenset()
    inside = set(scope(h).ledger)
    found = {name for name in into if name in catalogue.declared}
    for entry in h.books.entries:
        if not isinstance(entry, Transaction):
            continue
        merged = {
            str(p.meta[MERGED_FROM]) for p in entry.postings if p.meta and MERGED_FROM in p.meta
        }
        if not merged or merged <= found:
            continue
        held = {p.account for p in entry.postings if is_balance_sheet(p.account)}
        if held and held <= inside:
            found |= merged & into.keys()
    return frozenset(found)


def categories(
    h: Household,
    found: Spending,
    catalogue: Catalogue | None = None,
    *,
    used: frozenset[str] | None = None,
) -> Categories:
    """Every category the viewer is told of (`told_of`), in its section and its group, as a
    member placed it or as guessed, labelled and ordered as members said, with `found`'s
    figures of it, and what the viewer has taught hearth of it. `found` may be narrowed to one
    part (``docs/native.md``, "Whose money"); the list, and `used`, the categories the whole of
    the viewer's statements book to, by which one is hidden when unused, are of `h`, whole."""
    catalogue = catalogue or Catalogue()
    s = scope(h)
    # One definition of what the viewer is told of, the desk's (`told_of`): the screen lists
    # exactly those, with the figures `found` holds of each, and nothing else.
    listing = listed(h, catalogue)
    every = {c.name: c for c in found.every if c.name in listing}
    zero = Decimal(0)
    for name in listing - every.keys():
        # Booked to only before the twelve months, or by no row the viewer may see: nothing
        # of it in any of them.
        months = tuple(zero for _ in found.columns)
        parent = name.rsplit(":", 1)[0]
        every[name] = Booked(name, category_label(name), parent, zero, 0, zero, 0, months)
    rules = _rules(h, every)
    used = used if used is not None else frozenset(c.name for c in found.every)
    merged = merged_told(h, catalogue)
    opens = merging.opens_of(h.books.entries)
    ends = h.books.merged.into
    banks: dict[str, list[str]] = {}
    for bank, into in catalogue.mapped.items():
        banks.setdefault(into, []).append(bank)
    # Each merge on record by the category it merges, the last of each standing.
    merges = dict(catalogue.merges)
    aside = h.books.merged.aside
    by_section: dict[Sections, list[Category]] = {key: [] for key in Sections}
    for name in sorted(every):
        kind = h.books.kind(name)
        booked = every[name]
        guessed = category_label(name)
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
                tuple(sorted(a for a in merged if ends[a] == name)),
                h.books.merged.steps.get(name),
                merging.stays(h.books.merged, opens, name),
                name in catalogue.made,
                tuple((b, bank_words(b)) for b in sorted(banks.get(name, ())))
                if name in catalogue.made
                else (),
                (merges[name], aside[name]) if name in aside and name in merges else None,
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
    forgotten = _forgotten(h, catalogue)
    on |= {
        f.owners: tuple(a for a in s.accounts if a.owners == f.owners)
        for f in forgotten
        if f.owners not in on
    }
    return Categories(found, sections, on, catalogue, forgotten, frozenset({*every, *merged}))


@dataclass(frozen=True, slots=True)
class Forgotten:
    """A rule forgotten that stands: what it was of, and the act that forgot it."""

    source: str
    owners: frozenset[MemberId]
    merchant: str
    act: Act
    by: MemberRef | None
    yours: bool
    """Whether the viewer made it, so may take it back."""


def _forgotten(h: Household, catalogue: Catalogue) -> tuple[Forgotten, ...]:
    """Every forget that stands of a rule of owners the viewer is one of (``access.may_review``),
    newest first: only its owners are told a rule, and so a rule forgotten."""
    found: list[Forgotten] = []
    for act in reversed(catalogue.acts):
        if act.subject is not Subject.RULE or act.action is not Action.FORGET:
            continue
        rule = read_rule(act.name)
        if rule is None or act.batch in catalogue.withdrawn:
            continue
        source, owners, merchant = rule
        if (source, owners, merchant) not in catalogue.forgets or any(
            f.source == source and f.owners == owners and f.merchant == merchant for f in found
        ):
            continue
        members = frozenset(MemberId(o) for o in owners)
        if not h.gate.may_review(members):
            continue
        mine = act.member_id == h.viewer.id
        found.append(Forgotten(source, members, merchant, act, h.ref_for(act.member_id), mine))
    return tuple(found)


def _groups(
    section: Sections, found: Sequence[Category], catalogue: Catalogue
) -> tuple[Group, ...]:
    by_name = {c.name: c for c in found}
    return tuple(
        Group(group.key, tuple(by_name[n] for n in group.names), group.label, group.made)
        for group in placed(by_name, lambda name: SECTION_KIND[section], catalogue, (section,))
    )


def _history(h: Household, catalogue: Catalogue, name: str) -> tuple[Told, ...]:
    """Every act on `name`, oldest first, by whom: an act on the household's categories is
    nobody's money, so whoever is told of the category is told who did what to it, and when.

    But a kind, which declares nothing (``catalogue.Catalogue.declared``), is the household's
    by nature: whoever books to the category sees how it counts, never who said so or when.
    A kind act recorded while no act had declared the category, and its undo, is told as an
    act only to its author, forever, whatever declares the category later
    (``catalogue.Catalogue.unattributed``); to anyone else the category merely counts as it
    does, as it would had nobody named set it from the command line. One recorded once the
    category was the household's is told to whoever is told of it."""
    found = []
    for act in catalogue.of(name):
        if act.action is Action.UNDO:
            batch = catalogue.batch(act.withdraws or 0)
        elif act.id != act.batch:
            # Told once, with the batch it was recorded in.
            continue
        else:
            batch = catalogue.batch(act.id)
        author = batch[0].member_id if batch else act.member_id
        private = bool(batch) and batch[0].id in catalogue.unattributed
        if private and (author is None or author != h.viewer.id):
            continue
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


NOT_A_KIND = "kind"
"""A kind no category of its root may be: spending, tax or not spending for an expense; pay,
investment income or other income for income."""

MERGE_NOTICE = (
    "Merging makes both categories the household's from now on: everyone will see their"
    " names, their labels, how each counts and their whole history, and any member may then"
    " change them. Each transaction moves where the other category can take it; any it cannot"
    " stays where it is."
)
"""What a member is told before a merge, as before a first rename: what it declares."""

MERGE_SAME = "merge_same"
"""A category merged into itself, or into one that is merged into it: a loop."""

MERGE_ROOTS = "merge_roots"
"""A spending category merged into an income one, or the reverse."""

MERGE_NOT_HELD = "merge_not_held"
"""The books cannot hold the merge now: the books open no category it goes into, or the
household's ledger checks a balance it would change. One refusal for both, never told apart:
whether the books open a category may rest on another member's private rows alone."""

MERGE_REFUSALS: Mapping[merging.Why, str] = {
    merging.Why.SAME: MERGE_SAME,
    merging.Why.ROOTS: MERGE_ROOTS,
    merging.Why.NOT_CATEGORY: MERGE_ROOTS,
    merging.Why.NOT_HELD: MERGE_NOT_HELD,
    merging.Why.CHECKED: MERGE_NOT_HELD,
}
"""Each reason a merge could not hold, as the desk refuses it."""

OTHER_SECTION = "other_section"
"""A category goes into a group of its own section only: moving it out of its section is
changing its kind, which this desk does not do."""

NOT_A_CATEGORY = "not_a_category"
"""A name made a category that is no category's name: not one beancount reads as a single
account under Income or Expenses (``names.is_category``)."""

SECTION = "section"
"""A category made under a root its section is not of: spending and not counted as spending
are under Expenses, income under Income."""

EXISTS = "exists"
"""A category made that the member is shown already."""

IN_USE = "in_use"
"""A made category removed while rows the member's statements read book to it."""

NOT_MADE = "not_made"
"""A category removed that no member made, or that stands removed already: its rows name it,
so it is merged into another instead."""

CHOSEN = "chosen"
"""A set chosen, or the household's ledger, when the household started its categories
already: Undo by whoever chose takes it back first."""

KEEPS_LEDGER = "ledger"
"""A set chosen by a household that keeps its own ledger, whose categories it already names."""

NO_LEDGER = "no_ledger"
"""The household's ledger chosen by a household that keeps none."""

NAME_REFUSALS: Mapping[Unlike, str] = {
    Unlike.UNSEEN: "name_unseen",
    Unlike.MIXED: "name_mixed",
    Unlike.TAKEN: "name_taken",
}
"""Why a newly typed name is not taken (``names.check_named``), as the desk refuses it."""

SECTION_KINDS: Mapping[Sections, tuple[Kind, ...]] = {
    Sections.SPENDING: (Kind.SPENDING,),
    Sections.INCOME: (Kind.OTHER_INCOME, Kind.PAY, Kind.INVESTMENT_INCOME),
    Sections.NOT_SPENDING: (Kind.NOT_SPENDING, Kind.TAX),
}
"""The kinds a category of each section may be, the one a new category of it is unless its
name says another of them first."""

SECTION_ROOT: Mapping[Sections, str] = {
    Sections.SPENDING: "Expenses",
    Sections.INCOME: "Income",
    Sections.NOT_SPENDING: "Expenses",
}


def keeps_ledger(h: Household) -> bool:
    """Whether the household keeps its own ledger: one the books open an account of that
    hearth did not derive, an imported base or one inherited where it is."""
    return any(
        isinstance(e, Open) and isinstance(e.meta, dict) and e.meta.get("filename") != ORIGIN
        for e in h.books.entries
    )


def section_kind(name: str, section: Sections, kind: str | None) -> Kind:
    """The kind a category made in `section` is: `kind` where given, one the section takes;
    else its guess, where the section takes it; else the section's first."""
    kinds = SECTION_KINDS[section]
    if kind is not None:
        try:
            found = Kind(kind)
        except ValueError:
            raise NotSaved(NOT_A_KIND) from None
        if found not in kinds:
            raise NotSaved(NOT_A_KIND)
        return found
    guessed = guess(name)
    return guessed if guessed in kinds else kinds[0]


@dataclass(frozen=True, slots=True)
class Fold:
    """A category the viewer is shown that a set's map would merge into one of the set's."""

    name: str
    into: str


@dataclass(frozen=True, slots=True)
class Starters:
    """How the household started its categories, and what each way to start would make."""

    chosen: str | None
    """`Start`'s value that stands, or None while the household has chosen none."""
    ledger: bool
    """Whether the household keeps its own ledger, which "From my ledger" needs and a set
    may not be chosen beside."""
    sets: tuple[StarterSet, ...]
    folds: Mapping[Start, tuple[Fold, ...]]
    """Of each set, the categories the viewer is shown that its map would merge into its
    own: what "37 categories become 13" counts, over the viewer's own scope alone."""


def starters(h: Household, catalogue: Catalogue) -> Starters:
    """The sets a household may start from, and how it started (`Starters`)."""
    shown = listed(h, catalogue)
    folds = {
        found.key: tuple(
            Fold(name, into)
            for bank, into in sorted(found.bank.items())
            if (name := bank_named(bank)) is not None and name in shown and name != into
        )
        for found in SETS.values()
    }
    return Starters(catalogue.start, keeps_ledger(h), tuple(SETS.values()), folds)


ATTEMPTS = 100
"""How many times an act is decided again on the log as it then stands before the desk gives
up: each time means another member's act was written first."""


def _afresh[**P, R](
    act: Callable[Concatenate[CategoryDesk, P], R],
) -> Callable[Concatenate[CategoryDesk, P], R]:
    """Make `act` decided on the log as it stands when it is written: its check of what is
    on record and its write are one transaction (``CatalogueStore.record``), and where the
    log moved on since the desk read it, the act is decided again from a fresh read, so two
    members acting at once each have their act decided on the other's."""

    def run(desk: CategoryDesk, /, *args: P.args, **kwargs: P.kwargs) -> R:
        for _ in range(ATTEMPTS - 1):
            try:
                return act(desk, *args, **kwargs)
            except Stale:
                desk._renew()
            except Concealed, NotSaved:
                # Refused on what was read: decided again where the log has moved on since,
                # as what was missing or refused then may stand now.
                if not desk._moved():
                    raise
                desk._renew()
        return act(desk, *args, **kwargs)

    run.__name__, run.__doc__ = act.__name__, act.__doc__
    return run


class CategoryDesk:
    """Where a member changes how the household's categories read (``hearth.catalogue``):
    only categories they are told of (`told_of`), and groups made or guessed among them, each
    anything else concealed exactly as something missing; any member may, as
    ``access.may_shape_categories`` says. Nothing here changes a figure or starts a recompute.
    """

    def __init__(
        self,
        h: Household,
        store: CatalogueStore,
        clock: Clock,
        told: Callable[[], frozenset[str]] | None = None,
    ) -> None:
        self._h = h
        self._store = store
        self._clock = clock
        self._catalogue = store.read()
        self._told = told_of(h, self._catalogue)
        self._accounts = told or (lambda: self._told)

    def _moved(self) -> bool:
        """Whether the log has a row the desk did not read."""
        return self._store.last() != self._catalogue.last

    def _renew(self) -> None:
        """Read the log again as it stands, for an act the log moved on under (`_afresh`)."""
        self._catalogue = self._store.current()
        self._told = told_of(self._h, self._catalogue)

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
        return self._store.record(
            self._member(), changes, at=self._clock(), since=self._catalogue.last
        )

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

    @_afresh
    def label(self, name: str, text: str | None) -> Act:
        """Label category `name` `text`, or, with None, read it as its name says again."""
        self._category(name)
        taken = self._read_in({self._section(name)}, name)
        value = None if text is None else self._label(text, taken)
        return self._record(Change(Subject.CATEGORY, name, Action.LABEL, value))

    @_afresh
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

    @_afresh
    def hide(self, name: str, hides: bool) -> Act:
        self._category(name)
        return self._record(Change(Subject.CATEGORY, name, Action.HIDE, "1" if hides else "0"))

    @_afresh
    def order(self, names: Sequence[str]) -> Act:
        """Put the categories `names` in that order, each one place after the one before."""
        if not names or len(set(names)) != len(names) or len(names) > MOST_ORDERED:
            raise Concealed
        for name in names:
            self._category(name)
        return self._record(
            *(Change(Subject.CATEGORY, n, Action.POSITION, str(i)) for i, n in enumerate(names))
        )

    @_afresh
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

    @_afresh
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

    @_afresh
    def order_groups(self, groups: Sequence[str]) -> Act:
        if not groups or len(set(groups)) != len(groups) or len(groups) > MOST_ORDERED:
            raise Concealed
        for group in groups:
            self._group(group)
        return self._record(
            *(Change(Subject.GROUP, g, Action.POSITION, str(i)) for i, g in enumerate(groups))
        )

    @_afresh
    def set_kind(self, name: str, kind: str | None) -> Act:
        """Say category `name` is of `kind`, one its root takes, or with None, as its name
        says again: a change of figures, which every recompute reads (``catalogue.BOOKS``)."""
        self._category(name)
        if kind is not None:
            try:
                check(name, Kind(kind))
            except ValueError:
                raise NotSaved(NOT_A_KIND) from None
        return self._record(Change(Subject.CATEGORY, name, Action.KIND, kind))

    @_afresh
    def merge(self, name: str, into: str) -> Act:
        """Merge category `name` into `into`, both ones the member is told of, under the same
        root (``hearth.merging``). It declares both: a merge reaches every member's rows on
        `name`, now and later, so both names, their labels, how each counts and their whole
        history are the household's from then on, as a display act makes one, and any member
        may then change them (`MERGE_NOTICE`). Each posting on `name` then moves to `into`
        exactly when `into` could take it by its own directives, open on its day and taking
        its currency; one it cannot take stays where it is, so no day or currency refuses a
        merge. Refused, in the engine's word, only where it could not stand by the two
        categories' directives alone, never any row (``merging.standing``): into itself or
        into what resolves to it, between roots, into a category the books do not open, or
        where the household's ledger checks a balance it would change."""
        self._category(name)
        self._category(into)
        if name == into:
            raise NotSaved(MERGE_SAME)
        if root(name) != root(into):
            raise NotSaved(MERGE_ROOTS)
        merges = (*self._catalogue.laid(bank_named), (name, into))
        why = merging.standing(self._h.books.entries, merges).aside.get(name)
        if why is not None:
            raise NotSaved(MERGE_REFUSALS.get(why, MERGE_SAME))
        return self._record(Change(Subject.CATEGORY, name, Action.MERGE, into))

    def _named(self, name: str, told: frozenset[str]) -> None:
        """Refuse `name` as a category a member makes unless it is one (``names.check_named``,
        against every account they are told of, `told`)."""
        try:
            check_named(name, told)
        except NewName as refused:
            raise NotSaved(NAME_REFUSALS[refused.why]) from None
        except ValueError:
            raise NotSaved(NOT_A_CATEGORY) from None
        if not is_category(name):
            raise NotSaved(NOT_A_CATEGORY)

    def _shown(self, name: str) -> bool:
        """Whether the member is shown `name` already, or told of it otherwise than as a
        category made once and removed or taken back since that none of their rows book to."""
        if name not in self._told:
            return False
        return name not in self._catalogue.unmade or name in own(self._h)

    @_afresh
    def make(
        self,
        name: str,
        section: Sections,
        kind: str | None = None,
        group: str | None = None,
        label: str | None = None,
    ) -> Act:
        """Make category `name`, which no row need book to yet, in `section`, of `kind`, one
        the section takes, or as its name says where the section takes that, in `group`, a
        made group of the section, labelled `label`: one batch, which Undo takes back whole.

        A change of the books (``catalogue.BOOKS``): the books open it at each recompute, so a
        ruling may book to it and a merge may go into it, and it is the household's, listed
        for every member at what their own scope books to it. A name is checked as every name
        a member gives is (``names.check_named``); one the member is shown already is
        refused, `EXISTS`, and any other they are not told of is made, so the act says
        nothing of another member's private category of that name: the ledger's names are one
        namespace, and the books simply open it, as they already do."""
        member = self._member()
        self._named(name, self._accounts() | self._told)
        if root(name) != SECTION_ROOT[section]:
            raise NotSaved(SECTION)
        if self._shown(name):
            raise NotSaved(EXISTS)
        wanted = section_kind(name, section, kind)
        # Its kind is written always, whatever stands of it: what is written never depends on
        # an act the member was not told of, such as another member's kind on a name only
        # their rows book, and the kind it has from then on is the maker's.
        changes = [
            Change(Subject.CATEGORY, name, Action.MAKE, "1"),
            Change(Subject.CATEGORY, name, Action.KIND, wanted.value),
        ]
        if group:
            if group not in self._catalogue.made_groups:
                raise Concealed
            if self._catalogue.section(group) != section.value:
                raise NotSaved(OTHER_SECTION)
            changes.append(Change(Subject.CATEGORY, name, Action.GROUP, group))
        if label is not None:
            text = self._label(label, self._read_in({section}, name))
            changes.append(Change(Subject.CATEGORY, name, Action.LABEL, text))
        return self._store.record(member, changes, at=self._clock(), since=self._catalogue.last)

    @_afresh
    def remove(self, name: str) -> Act:
        """Remove category `name`, which a member made, while nothing the member's statements
        read books to it: the books stop opening it for its making, though a ruling or an entry
        that books to it still opens it, and the bank's categories its map sent to it go back
        to the names hearth gives them. Refused `IN_USE` while the member's own rows book to it,
        when it is merged into another instead, and `NOT_MADE` where nobody made it."""
        self._category(name)
        if name not in self._catalogue.made:
            raise NotSaved(NOT_MADE)
        if name in own(self._h):
            raise NotSaved(IN_USE)
        return self._record(Change(Subject.CATEGORY, name, Action.MAKE, None))

    @_afresh
    def start(self, key: Start) -> Act:
        """Start the household's categories: from a set (``hearth.starters``), one batch that
        makes its categories and groups, places them, sets each kind its name does not say,
        and maps Plaid's categories onto them, which Undo by its maker takes back whole; or
        from the household's own ledger, which makes nothing household-wide, as a ledger's
        names may be private, and only says the household has started.

        Refused `CHOSEN` once the household has started; a set `KEEPS_LEDGER` beside a ledger
        of the household's own, whose categories it names already, and the ledger `NO_LEDGER`
        without one. A category of the set the member is told of by the very name is adopted
        as it is, its rows staying where they are; one that only reads the same as one they
        are told of refuses the whole set, as a name typed would be (``names.check_named``),
        so a set never stands beside a look-alike of the household's own."""
        member = self._member()
        if self._catalogue.start is not None:
            raise NotSaved(CHOSEN)
        ledger = keeps_ledger(self._h)
        head = Change(Subject.HOUSEHOLD, SPENDING, Action.START, key.value)
        if key is Start.LEDGER:
            if not ledger:
                raise NotSaved(NO_LEDGER)
            return self._store.record(member, [head], at=self._clock(), since=self._catalogue.last)
        if ledger:
            raise NotSaved(KEEPS_LEDGER)
        chosen = SETS[key]
        told = self._accounts() | self._told
        for starter in chosen.categories:
            self._named(starter.name, told)
        changes = [head]
        groups: dict[str, str] = {}
        for label in chosen.groups:
            same = next(
                (
                    g
                    for g in self._catalogue.made_groups
                    if self._catalogue.section(g) == Sections.SPENDING.value
                    and skeleton(self._catalogue.group_label(g) or "") == skeleton(label)
                ),
                None,
            )
            if same is None:
                same = new_group_id()
                changes.append(Change(Subject.GROUP, same, Action.DECLARE, label))
                changes.append(Change(Subject.GROUP, same, Action.SECTION, Sections.SPENDING.value))
            groups[label] = same
        for place, starter in enumerate(chosen.categories):
            name = starter.name
            changes.append(Change(Subject.CATEGORY, name, Action.MAKE, "1"))
            # Written always, as `make` writes it.
            changes.append(Change(Subject.CATEGORY, name, Action.KIND, starter.kind.value))
            if starter.group is not None:
                changes.append(Change(Subject.CATEGORY, name, Action.GROUP, groups[starter.group]))
            changes.append(Change(Subject.CATEGORY, name, Action.POSITION, str(place)))
        for place, label in enumerate(chosen.groups):
            changes.append(Change(Subject.GROUP, groups[label], Action.POSITION, str(place)))
        for bank, into in sorted(chosen.bank.items()):
            changes.append(Change(Subject.BANK, bank, Action.MAP, into))
        return self._store.record(member, changes, at=self._clock(), since=self._catalogue.last)

    def rules(self) -> dict[str, Rule]:
        """Every rule the member may forget, by its name in the log (`catalogue.rule_name`):
        what their own decisions, or how the ledger books a merchant, taught hearth for
        accounts they own, together or alone; never anyone else's (``access.may_review``)."""
        return {
            rule_name(rule.source.value, rule.owners, rule.key): rule
            for rule in self._h.books.learned
            if rule.source.value in SOURCES and self._h.gate.may_review(rule.owners)
        }

    @_afresh
    def forget(self, name: str, newest: int) -> Act:
        """Forget the rule `name`, one of the member's own (`rules`): its owners' decisions on
        its merchant up to the newest ruling now, `newest`, or the ledger's entries for it,
        teach nothing while the forget stands; later decisions teach again."""
        rule = self.rules().get(name)
        if rule is None:
            raise Concealed
        upto = str(newest) if rule.source.value == "decisions" else "0"
        return self._record(Change(Subject.RULE, name, Action.FORGET, upto))

    def own_acts(self) -> list[tuple[int, datetime]]:
        """Every act the member may take back, newest first: their own, standing, never
        anyone else's (``hearth.told``)."""
        return self._catalogue.undoable(self._member())

    @_afresh
    def undo(self, act_id: int) -> Act:
        """Take back the member's own act `act_id`, whole, once: as a ruling is, only by the
        member who made it; anyone else changes it by acting again. Another's, one taken back
        already, an undo, or none at all is concealed as something missing."""
        member = self._member()
        found = next((a for a in self._catalogue.acts if a.id == act_id), None)
        if found is None or (act_id, found.at) not in self.own_acts():
            raise Concealed
        try:
            self._store.undo(member, found, at=self._clock(), since=self._catalogue.last)
        except TakenBack:
            raise Concealed from None
        return found
