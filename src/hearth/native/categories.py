"""The categories screen: how its view is written for the app (``docs/categories.md``).

It is written from ``Disclosure.categories`` and nothing else, which reads only what the
viewer's statements read, as the spending screen does (``hearth.disclosure.spending``), and is
asked as it is, with a month. Every figure leads to what makes it up (``hearth.native.leads``):
a category's money, its rows and each of its months to the journal of its rows, within the
statement; a group's and a section's to the categories they add up, their usual months too; a
category's usual month to the months it is the mean of; and what moved between accounts to
the journal of those moves.

Read only: nothing here changes a category, and nothing it tells is stored anywhere.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from hearth import merging
from hearth.categories import KINDS, Kind, root
from hearth.db import storable
from hearth.disclosure import Disclosure
from hearth.disclosure.categories import (
    CHOSEN,
    EXISTS,
    IN_USE,
    KEEPS_LEDGER,
    LONGEST_LABEL,
    MERGE_NOT_HELD,
    MERGE_NOTICE,
    MERGE_ROOTS,
    MERGE_SAME,
    MOST_ORDERED,
    NAME_REFUSALS,
    NO_LEDGER,
    NOT_A_CATEGORY,
    NOT_A_KIND,
    NOT_MADE,
    OTHER_SECTION,
    SECTION,
    SECTION_OF,
    SECTION_ROOT,
    SOURCES,
    Act,
    Action,
    Categories,
    Category,
    CategoryDesk,
    Forgotten,
    Group,
    NotSaved,
    Refused,
    Section,
    Sections,
    Starters,
    Subject,
    Told,
    rule_name,
)
from hearth.disclosure.gate import Concealed
from hearth.disclosure.journal import Show
from hearth.disclosure.spending import Spending
from hearth.months import Month
from hearth.names import SAID, labelled
from hearth.native import leads
from hearth.native.common import (
    LONGEST_TEXT,
    Acted,
    Answer,
    Around,
    Decided,
    Done,
    Given,
    Malformed,
    Numbered,
    Viewer,
    moment,
    money,
    only,
    resolve,
    row_amount,
    text_in,
    token_in,
)
from hearth.native.common import told as tell
from hearth.native.spending import NOT_COUNTED
from hearth.native.statements import period_answer, scope_answer
from hearth.proposals import Rule, Source
from hearth.starters import LEDGER_LABEL, LEDGER_SUMMARY, SETS, Start
from hearth.told import resolve_name, told_name

__all__ = ["categories_screen", "says", "starters_screen"]


def categories_screen(view: Disclosure, asked: object, around: Around) -> Answer:
    assert asked is None or isinstance(asked, Month)  # noqa: S101 - read by `read_month`
    return _categories(view.categories(asked, around.conn), around.teller)


def _usual(found: Spending) -> Answer:
    """A category's usual month: the mean of its months over the usual months."""
    return leads.of(*(leads.relative(0, "months", i) for i in found.usual), by="mean")


class _Asks:
    def __init__(self, teller: Viewer) -> None:
        self.asks = leads.Asks()
        self.teller = teller

    def of(self, names: Sequence[str], days: leads.Days, *, income: bool) -> Answer:
        """The rows of `names` within the statement, money out turned to read as spent."""
        if not names:
            return leads.of()
        asked = {"within": leads.STATEMENTS, "categories": list(names)}
        return self.asks.rows(asked, days=days, negated=not income)


def _categories(found: Categories, teller: Viewer) -> Answer:
    spending = found.spending
    asks = _Asks(teller)
    columns = [
        {
            "month": str(column.month),
            **period_answer(column.period),
            "partial": column.partial,
            "covered": column.covered,
            "usual": i in spending.usual,
        }
        for i, column in enumerate(spending.columns)
    ]
    return {
        "month": str(spending.month),
        "period": period_answer(spending.period),
        "so_far": spending.so_far,
        "through": spending.through,
        "covered": spending.covered,
        "scope": scope_answer(spending.scope, spending.taxed),
        # How many months the usual month is the mean of: none while fewer than three are
        # held in full, when no usual month is known.
        "usual": {"months": len(spending.usual)},
        "columns": columns,
        "sections": [_section(found, section, asks) for section in found.sections],
        # The kinds a category of each root may be, which `set_kind` sets.
        "kinds": {
            root_name: [{"kind": k.value, "label": k.label} for k in kinds]
            for root_name, kinds in KINDS.items()
        },
        # What the app tells a member before a merge, as before a first rename: that both
        # categories, their names, labels, how each counts and their whole history, become
        # the household's, and any member may then change them.
        "merge_notice": MERGE_NOTICE,
        # Each rule of the viewer's own owner sets forgotten, which Undo by its maker remembers.
        "forgotten": [_forgotten(found, f, teller) for f in found.forgotten],
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.asks.found,
    }


def _section(found: Categories, section: Section, asks: _Asks) -> Answer:
    spending = found.spending
    groups = [_group(found, group, asks) for group in section.groups]
    months = _months(spending, section.categories)
    amount = sum((c.booked.amount for c in section.categories), Decimal(0))
    usual = spending.usual_sum(c.booked for c in section.categories)
    count = range(len(groups))
    figures: Answer = {
        "amount": leads.of(*(leads.relative(0, "groups", i, "amount") for i in count)),
        "months": leads.of(*(leads.relative(0, "groups", i, "months") for i in count)),
    }
    if usual is not None:
        figures["usual"] = leads.of(*(leads.relative(0, "groups", i, "usual") for i in count))
    return {
        **leads.told(figures),
        "key": section.key.value,
        "label": section.key.label,
        # The root every category of the section is under, which a name made in it starts
        # with: the app leads its name field with it, so a member types only the rest.
        "root": SECTION_ROOT[section.key],
        "amount": money(amount),
        "usual": money(usual),
        "months": [money(n) for n in months],
        "groups": groups,
        # What moved between the statement's own accounts: a line beside what is not counted
        # as spending, no category, as a move nets to nothing.
        "moved": _moved(spending, asks) if section.key is Sections.NOT_SPENDING else None,
    }


def _group(found: Categories, group: Group, asks: _Asks) -> Answer:
    spending = found.spending
    listed = [_category(found, category, asks) for category in group.categories]
    months = _months(spending, group.categories)
    amount = sum((c.booked.amount for c in group.categories), Decimal(0))
    usual = spending.usual_sum(c.booked for c in group.categories)
    count = range(len(listed))
    figures: Answer = {
        "amount": leads.of(*(leads.relative(0, "categories", i, "amount") for i in count)),
        "months": leads.of(*(leads.relative(0, "categories", i, "months") for i in count)),
    }
    if usual is not None:
        figures["usual"] = leads.of(*(leads.relative(0, "categories", i, "usual") for i in count))
    return {
        **leads.told(figures),
        "name": group.name,
        "label": group.label,
        # Whether a member made it: the household's own, which may be empty, and is named
        # by an id; otherwise a branch of the ledger's tree, or, with no name, no group.
        "made": group.made,
        "amount": money(amount),
        "usual": money(usual),
        "months": [money(n) for n in months],
        "categories": listed,
    }


def _months(spending: Spending, among: Sequence[Category]) -> list[Decimal]:
    """What `among` come to in each of the twelve months: the sum of their leaves as written."""
    return [
        sum((c.booked.months[i] for c in among), Decimal(0)) for i in range(len(spending.columns))
    ]


def _category(found: Categories, category: Category, asks: _Asks) -> Answer:
    spending = found.spending
    booked = category.booked
    income = root(booked.name) == "Income"
    own = [booked.name]
    usual = spending.category_usual(booked)
    period = asks.of(own, leads.PERIOD, income=income)
    figures: Answer = {
        "amount": period,
        "rows": period,
        "months": asks.of(own, leads.COLUMN, income=income),
    }
    if usual is not None:
        figures["usual"] = _usual(spending)
    return {
        **leads.told(figures),
        "name": booked.name,
        "label": booked.label,
        # How its ledger name reads, which `label` is unless a member labelled it.
        "guessed_label": category.guessed,
        # Whether a member said to hide it when unused, and whether it is hidden now: it books
        # nothing in the twelve months, judged over what the viewer may see alone.
        "hides": category.hides,
        "hidden": category.hidden,
        "kind": category.kind.value,
        # Whether a person set its kind, rather than its name suggesting it.
        "kind_set": found.catalogue.kinds.get(booked.name) is not None,
        "kind_label": category.kind.label,
        "amount": money(booked.amount),
        "usual": money(usual),
        "months": [money(n) for n in booked.months],
        "rows": booked.rows,
        "rules": [_rule(found, rule, asks.teller) for rule in category.rules],
        "history": [_told(found, told, asks.teller) for told in category.history],
        # Whether it is the household's already, by an act on it: if not, an act that would
        # make it so, a first label or a merge, says first that everyone will see its name.
        "declared": booked.name in found.catalogue.declared,
        # Where it was merged, if it was, and what of its rows stay on it, as the category it
        # went into cannot take them, by that one's own directives alone: rows before the day
        # it opens, after the day it closes, in a currency it does not take. The app draws
        # "merged into B; these stay" from it.
        "merged_into": (
            {"name": category.merged_into, "label": labelled(category.merged_into)}
            if category.merged_into is not None
            else None
        ),
        "stays": {
            "before": category.stays.before.isoformat() if category.stays.before else None,
            "after": category.stays.after.isoformat() if category.stays.after else None,
            "only_in": sorted(category.stays.only) if category.stays.only is not None else None,
        },
        # Each category merged into it that the viewer is told of: its rows are this one's.
        "merged_from": [{"name": n, "label": labelled(n)} for n in category.merged_from],
        # Whether a member made it, so it is listed for everyone whatever books to it, and
        # `remove_category` removes it while nothing of the viewer's books to it.
        "made": category.made,
        # Each of the bank's own categories the household's map sends here, in words.
        "bank": [{"category": b, "says": words} for b, words in category.banks],
        # Its own merge on record that the books set aside, changing nothing: where it would
        # have gone, and why, in words.
        "merge_aside": _aside(found, category),
    }


MERGE_ASIDE: Mapping[merging.Why, str] = {
    # Each of these rests only on what every member told of the merge is told: the two names
    # and the merges on record, all declared. So each may say its own cause.
    merging.Why.SAME: (
        "The merge into {into} is set aside, as it would merge this category into itself;"
        " nothing of it moved."
    ),
    merging.Why.ROOTS: (
        "The merge into {into} is set aside, as the two are not the same kind of money;"
        " nothing of it moved."
    ),
    merging.Why.NOT_CATEGORY: (
        "The merge into {into} is set aside, as the two are not both categories;"
        " nothing of it moved."
    ),
}
"""Why a merge on record is set aside, where the cause rests only on what the viewer is told."""

MERGE_CANNOT_HOLD = (
    "The books cannot hold the merge into {into} now, so this category and {into} stay as they"
    " were before it; it holds again by itself once the books can."
)
"""A merge set aside for a cause that may rest on rows the viewer is not told of: whether the
books open the category it goes into, which another member's private rows alone may do, and,
told alike so that neither is told apart from the other, a balance the household's ledger
checks. Every clause is true of both."""


def _aside(found: Categories, category: Category) -> Answer | None:
    if category.aside is None:
        return None
    into, why = category.aside
    # Named only to whoever is told of it, as a history names a merge.
    label = labelled(into) if into in found.named else "another category"
    return {
        "into": {"name": into, "label": label} if into in found.named else None,
        "says": MERGE_ASIDE.get(why, MERGE_CANNOT_HOLD).format(into=label),
    }


def _told(found: Categories, told: Told, teller: Viewer) -> Answer:
    act = told.act
    return {
        "by": told.by.display_name if told.by is not None else None,
        "at": moment(act.at),
        "says": did(found, told),
        "undone": told.undone,
        # What Undo takes back: the viewer's own act alone, told as theirs (``hearth.told``).
        "act": tell(Numbered.ACT, act.id, teller, act.at) if told.yours else None,
    }


def did(found: Categories, told: Told) -> str:
    """What an act did, in words, as a category's history says it."""
    started = next((a.value for a in told.batch if a.action is Action.START), None)
    if started is not None:
        said = f"Came with the {SETS[Start(started)].label} set" if Start(started) in SETS else ""
        if told.act.action is Action.UNDO:
            return f"Took back: {said[:1].lower()}{said[1:]}"
        return said
    words = [_did(found, act) for act in told.batch if act.subject is Subject.CATEGORY]
    said = "; ".join(dict.fromkeys(w for w in words if w)) or "Changed how it reads"
    if told.act.action is Action.UNDO:
        return f"Took back: {said[:1].lower()}{said[1:]}"
    return said


def _did(found: Categories, act: Act) -> str:
    value = act.value
    match act.action:
        case Action.LABEL:
            return f"Renamed it {value}" if value else "Named it as the books do again"
        case Action.GROUP:
            if value == "":
                return "Took it out of its group"
            if value is None:
                return "Put it back in the group its name suggests"
            return f"Moved it to {found.group_label(value)}"
        case Action.POSITION:
            return "Moved it in the list"
        case Action.HIDE:
            return "Hid it when unused" if value == "1" else "Showed it when unused"
        case Action.KIND:
            if value is None:
                return "Counted it as its name suggests again"
            return f"Counted it as {Kind(value).label}"
        case Action.MAKE:
            return "Made it" if value else "Removed it"
        case Action.MERGE:
            # A category is named only to whoever is told of it, merged away or not.
            merged = labelled(act.name) if act.name in found.named else "a category"
            if value is None:
                return f"Stopped merging {merged}"
            return f"Merged {merged} into {labelled(value)}"
        case _:
            return ""


def _moved(spending: Spending, asks: _Asks) -> Answer:
    lead = asks.asks.rows({"within": leads.STATEMENTS, "show": Show.MOVED.value}, days=leads.PERIOD)
    return {
        "leads": {"amount": lead, "rows": lead},
        "label": NOT_COUNTED["moved"],
        # A sum of rows the viewer sees listed: exact, never cut (``amounts.written``).
        "amount": row_amount(spending.moved),
        "rows": spending.moves,
        # How many of its rows it leaves out, by the currency each is in, which nothing
        # converts: said beside it, never left out silently.
        "left_out": [{"currency": c, "rows": n} for c, n in spending.moved_left_out],
    }


def _rule(found: Categories, rule: Rule, teller: Viewer) -> Answer:
    return {
        "source": rule.source.value,
        "merchant": rule.named,
        "suggested": rule.account is not None,
        "among": [{"name": name, "label": labelled(name)} for name in rule.among],
        "latest": rule.latest,
        "agree": rule.agree,
        "in_all": rule.in_all,
        # The accounts it learned on: those its owners own together and alone.
        "on": [{"id": a.id, "name": a.name} for a in found.on.get(rule.owners, ())],
        "says": says(rule),
        # What `forget_rule` forgets it by: its owners' token for it (``hearth.told``).
        "forget": (
            told_name("rule", rule_name(rule.source.value, rule.owners, rule.key), teller)
            if rule.source.value in SOURCES
            else None
        ),
    }


def _forgotten(found: Categories, forgotten: Forgotten, teller: Viewer) -> Answer:
    act = forgotten.act
    return {
        "source": forgotten.source,
        "merchant": forgotten.merchant,
        "on": [{"id": a.id, "name": a.name} for a in found.on.get(forgotten.owners, ())],
        "by": forgotten.by.display_name if forgotten.by is not None else None,
        "at": moment(act.at),
        "act": tell(Numbered.ACT, act.id, teller, act.at) if forgotten.yours else None,
    }


def says(rule: Rule) -> str:
    """A rule in words, saying no more than is true: a suggestion, never a booking, and how
    many of the latest decisions or entries it rests on."""
    named = rule.named
    if rule.account is None:
        among = " and ".join(labelled(name) for name in rule.among) or "nothing"
        of = "decisions" if rule.source is Source.DECISIONS else "entries in your ledger"
        return (
            f"{named} was booked more than one way in the last {rule.latest} {of} ({among}),"
            " so hearth suggests nothing for it from them."
        )
    label = labelled(rule.account)
    if rule.source is Source.BANK:
        return (
            f"What the bank calls {named} is usually {label}: hearth suggests it when nothing"
            f" decided for the merchant says otherwise, as {rule.agree} of the {rule.latest}"
            " rows of it your ledger holds are booked so."
        )
    if rule.source is Source.DECISIONS:
        one, many = "the one decision so far says so", f"the last {rule.latest} decisions agree"
    else:
        one = "the one entry of it in your ledger says so"
        many = f"the last {rule.latest} entries of it in your ledger agree"
    more = f", {rule.in_all} in all" if rule.in_all > rule.latest else ""
    rests = one if rule.latest == 1 else many
    return f"{named} is usually {label}: hearth suggests it, as {rests}{more}."


# Acts: how the household's categories read, display alone. None starts a recompute.

REFUSALS: Mapping[str, str] = {
    Refused.EMPTY.value: "A name needs at least one letter or number.",
    Refused.LONG.value: f"A name is at most {LONGEST_LABEL} characters.",
    Refused.UNREADABLE.value: "That name has a character names are not written with.",
    Refused.MIXED.value: "That name mixes letters of alphabets that look alike.",
    Refused.TAKEN.value: "Another category, or group, already reads that way.",
    OTHER_SECTION: (
        "A category goes in a group of its own section; what counts as spending is its kind."
    ),
    NOT_A_KIND: "That is no kind a category of its kind of money may be.",
    MERGE_SAME: "A category cannot be merged into itself, or into one merged into it.",
    MERGE_ROOTS: "Spending merges only into spending, and income only into income.",
    MERGE_NOT_HELD: "The books cannot hold this merge now, so nothing was changed.",
    NOT_A_CATEGORY: (
        "A category's name is its section's root, then its parts, each starting with a"
        " capital letter or a number, as in Expenses:Groceries."
    ),
    SECTION: (
        "Spending and what is not counted as spending are under Expenses, income under Income."
    ),
    EXISTS: "That category is there already.",
    IN_USE: ("Transactions are booked to it, so it stays; merge it into another category instead."),
    NOT_MADE: (
        "Only a category made in hearth can be removed; merge this one into another instead."
    ),
    CHOSEN: (
        "Your household has chosen how to start its categories already; change them in Categories."
    ),
    KEEPS_LEDGER: "Your household keeps its own ledger, so its categories come from it.",
    NO_LEDGER: "Your household keeps no ledger of its own to start from.",
    **{why: SAID[unlike] for unlike, why in NAME_REFUSALS.items()},
}
"""Why an act on a category was not saved, by the engine's word, in the app's words."""


def _refused(why: str) -> Decided:
    return Decided(Acted.REFUSED, refused=(why, REFUSALS[why]))


def _label_in(given: Given, key: str) -> str | None:
    """A label as sent: text, empty included, which the desk refuses in words; or null. One
    longer than `LONGEST_TEXT` is no label anyone typed, and is malformed."""
    if key not in given:
        raise Malformed
    value = given[key]
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > LONGEST_TEXT or not storable(value):
        raise Malformed
    return value


def _name_in(given: Given, key: str) -> str:
    value = text_in(given, key, LONGEST_TEXT)
    if value is None or not storable(value):
        raise Malformed
    return value


def _names_in(given: Given, key: str) -> list[str]:
    value = given.get(key)
    if not isinstance(value, list) or not 0 < len(value) <= MOST_ORDERED:
        raise Malformed
    if not all(isinstance(v, str) and 0 < len(v) <= LONGEST_TEXT and storable(v) for v in value):
        raise Malformed
    return [str(v) for v in value]


def read_label_category(given: Given) -> object:
    only(given, frozenset({"category", "label"}))
    return _name_in(given, "category"), _label_in(given, "label")


def read_group_category(given: Given) -> object:
    only(given, frozenset({"category", "group"}))
    if "group" not in given:
        raise Malformed
    group = given["group"]
    if group is not None and not (
        isinstance(group, str) and len(group) <= LONGEST_TEXT and storable(group)
    ):
        raise Malformed
    return _name_in(given, "category"), group


def read_hide_category(given: Given) -> object:
    only(given, frozenset({"category", "hide"}))
    hides = given.get("hide")
    if not isinstance(hides, bool):
        raise Malformed
    return _name_in(given, "category"), hides


def read_order_categories(given: Given) -> object:
    only(given, frozenset({"categories"}))
    return _names_in(given, "categories")


def read_new_group(given: Given) -> object:
    only(given, frozenset({"section", "label"}))
    try:
        section = Sections(_name_in(given, "section"))
    except ValueError:
        raise Malformed from None
    label = _label_in(given, "label")
    if label is None:
        raise Malformed
    return section, label


def read_label_group(given: Given) -> object:
    only(given, frozenset({"group", "label"}))
    return _name_in(given, "group"), _label_in(given, "label")


def read_order_groups(given: Given) -> object:
    only(given, frozenset({"groups"}))
    return _names_in(given, "groups")


def read_set_kind(given: Given) -> object:
    only(given, frozenset({"category", "kind"}))
    if "kind" not in given:
        raise Malformed
    kind = given["kind"]
    if kind is not None and not (isinstance(kind, str) and 0 < len(kind) <= LONGEST_TEXT):
        raise Malformed
    return _name_in(given, "category"), kind


def _optional_text(given: Given, key: str) -> str | None:
    """Text a key may carry, or null, or nothing at all."""
    value = given.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not 0 < len(value) <= LONGEST_TEXT or not storable(value):
        raise Malformed
    return value


def read_new_category(given: Given) -> object:
    only(given, frozenset({"category", "section", "kind", "group", "label"}))
    try:
        section = Sections(_name_in(given, "section"))
    except ValueError:
        raise Malformed from None
    label = _label_in(given, "label") if "label" in given else None
    return (
        _name_in(given, "category"),
        section,
        _optional_text(given, "kind"),
        _optional_text(given, "group"),
        label,
    )


def read_remove_category(given: Given) -> object:
    only(given, frozenset({"category"}))
    return _name_in(given, "category")


def read_start_categories(given: Given) -> object:
    only(given, frozenset({"start"}))
    try:
        return Start(_name_in(given, "start"))
    except ValueError:
        raise Malformed from None


def read_merge_category(given: Given) -> object:
    only(given, frozenset({"category", "into"}))
    return _name_in(given, "category"), _name_in(given, "into")


def read_forget_rule(given: Given) -> object:
    only(given, frozenset({"rule"}))
    return token_in(given, "rule")


def read_undo(given: Given) -> object:
    only(given, frozenset({"act"}))
    return token_in(given, "act")


def _saved(act: Act, around: Around, group: str | None = None) -> Decided:
    token = tell(Numbered.ACT, act.id, around.teller, act.at)
    return Decided(Acted.AMENDED, act=token, group=group)


def _desk(view: Disclosure, around: Around) -> CategoryDesk:
    return view.category_desk(around.conn, around.clock)


def _pair(asked: object) -> tuple[Any, Any]:
    assert isinstance(asked, tuple)  # noqa: S101 - read as a pair by its reader
    first, second = asked
    return first, second


def label_category(view: Disclosure, asked: object, around: Around) -> Decided:
    name, label = _pair(asked)
    return _saved(_desk(view, around).label(name, label), around)


def group_category(view: Disclosure, asked: object, around: Around) -> Decided:
    name, group = _pair(asked)
    return _saved(_desk(view, around).regroup(name, group), around)


def hide_category(view: Disclosure, asked: object, around: Around) -> Decided:
    name, hides = _pair(asked)
    return _saved(_desk(view, around).hide(name, hides), around)


def order_categories(view: Disclosure, asked: object, around: Around) -> Decided:
    assert isinstance(asked, list)  # noqa: S101 - read by `read_order_categories`
    return _saved(_desk(view, around).order(asked), around)


def new_group(view: Disclosure, asked: object, around: Around) -> Decided:
    section, label = _pair(asked)
    act, group = _desk(view, around).new_group(section, label)
    return _saved(act, around, group)


def label_group(view: Disclosure, asked: object, around: Around) -> Decided:
    group, label = _pair(asked)
    return _saved(_desk(view, around).label_group(group, label), around)


def order_groups(view: Disclosure, asked: object, around: Around) -> Decided:
    assert isinstance(asked, list)  # noqa: S101 - read by `read_order_groups`
    return _saved(_desk(view, around).order_groups(asked), around)


def set_kind(view: Disclosure, asked: object, around: Around) -> Decided:
    """Say what kind of money a category is: a change of the books, which the doorway then
    recomputes behind the app, as `books.standing` changed."""
    name, kind = _pair(asked)
    return _saved(_desk(view, around).set_kind(name, kind), around)


def merge_category(view: Disclosure, asked: object, around: Around) -> Decided:
    """Merge one category into another, both ones the viewer is told of: a change of the
    books, which the doorway then recomputes behind the app (``hearth.merging``)."""
    name, into = _pair(asked)
    return _saved(_desk(view, around).merge(name, into), around)


def new_category(view: Disclosure, asked: object, around: Around) -> Decided:
    """Make a category no row need book to yet: a change of the books, which open it, so the
    doorway recomputes them behind the app."""
    assert isinstance(asked, tuple)  # noqa: S101 - read by `read_new_category`
    name, section, kind, group, label = asked
    return _saved(_desk(view, around).make(name, section, kind, group, label), around)


def remove_category(view: Disclosure, asked: object, around: Around) -> Decided:
    """Remove a category a member made, while nothing of the viewer's books to it."""
    assert isinstance(asked, str)  # noqa: S101 - read by `read_remove_category`
    return _saved(_desk(view, around).remove(asked), around)


def start_categories(view: Disclosure, asked: object, around: Around) -> Decided:
    """Start the household's categories from a set, or from its own ledger: a set is one
    batch, which Undo by its maker takes back whole."""
    assert isinstance(asked, Start)  # noqa: S101 - read by `read_start_categories`
    return _saved(_desk(view, around).start(asked), around)


def forget_rule(view: Disclosure, asked: object, around: Around) -> Decided:
    """Forget one of the viewer's own rules, named by the token they were told of it, resolved
    against their own rules alone (``hearth.told``): anything else is missing."""
    assert isinstance(asked, str)  # noqa: S101 - read by `read_forget_rule`
    desk = _desk(view, around)
    name = resolve_name(asked, "rule", desk.rules(), around.teller)
    if name is None:
        raise Concealed
    return _saved(desk.forget(name, around.rulings.newest()), around)


def undo(view: Disclosure, asked: object, around: Around) -> Decided:
    """Take back one of the viewer's own acts, named by the token they were told of it,
    resolved against their own acts alone."""
    assert isinstance(asked, str)  # noqa: S101 - read by `read_undo`
    desk = _desk(view, around)
    found = resolve(asked, Numbered.ACT, desk.own_acts(), around.teller)
    if found is None:
        raise Concealed
    desk.undo(found)
    return Decided(Acted.UNDONE)


@dataclass(frozen=True, slots=True)
class Shape:
    """One act the app may make on how a category reads."""

    read: Callable[[Given], object]
    make: Callable[[Disclosure, object, Around], Decided]


ACTS: Mapping[str, Shape] = {
    "label_category": Shape(read_label_category, label_category),
    "group_category": Shape(read_group_category, group_category),
    "hide_category": Shape(read_hide_category, hide_category),
    "order_categories": Shape(read_order_categories, order_categories),
    "new_group": Shape(read_new_group, new_group),
    "label_group": Shape(read_label_group, label_group),
    "order_groups": Shape(read_order_groups, order_groups),
    "set_kind": Shape(read_set_kind, set_kind),
    "forget_rule": Shape(read_forget_rule, forget_rule),
    "merge_category": Shape(read_merge_category, merge_category),
    "new_category": Shape(read_new_category, new_category),
    "remove_category": Shape(read_remove_category, remove_category),
    "start_categories": Shape(read_start_categories, start_categories),
    "undo_category": Shape(read_undo, undo),
}
"""Every act the app may make on the household's categories, by the name it asks with. Only
`set_kind`, `forget_rule`, `merge_category`, `new_category`, `remove_category` and a set
chosen with `start_categories` change the books (``catalogue.BOOKS``), and so start a
recompute, as does an Undo of one; every other is display alone."""


def starters_screen(view: Disclosure, asked: object, around: Around) -> Answer:
    """How the household started its categories, and what each way to start makes: what the
    first run's "How you think about spending" draws, and Categories' "Start from a set"."""
    return _starters(view.starters(around.conn))


def _starters(found: Starters) -> Answer:
    free = found.chosen is None

    def why_not(ledger: bool) -> str | None:
        """Why a way is not offered, in the very sentence choosing it would be refused with;
        null where it is offered. `ledger` says whether it is the household's own ledger."""
        if not free:
            return REFUSALS[CHOSEN]
        if ledger and not found.ledger:
            return REFUSALS[NO_LEDGER]
        if not ledger and found.ledger:
            return REFUSALS[KEEPS_LEDGER]
        return None

    ways: list[Answer] = []
    for chosen in found.sets:
        sections: list[Answer] = []
        for section in Sections:
            among = [c for c in chosen.categories if SECTION_OF[c.kind] is section]
            labels = list(dict.fromkeys(c.group for c in among))
            sections.append(
                {
                    "key": section.value,
                    "label": section.label,
                    "groups": [
                        {
                            "label": group,
                            "categories": [
                                {
                                    "name": c.name,
                                    "label": labelled(c.name),
                                    "kind": c.kind.value,
                                    "kind_label": c.kind.label,
                                }
                                for c in among
                                if c.group == group
                            ],
                        }
                        for group in labels
                    ],
                }
            )
        ways.append(
            {
                "key": chosen.key.value,
                "label": chosen.label,
                "summary": chosen.summary,
                "offered": free and not found.ledger,
                "why_not": why_not(ledger=False),
                "sections": sections,
                # The categories the viewer is shown that the set's map folds into its own.
                "folds": [
                    {
                        "name": fold.name,
                        "label": labelled(fold.name),
                        "into": {"name": fold.into, "label": labelled(fold.into)},
                    }
                    for fold in found.folds.get(chosen.key, ())
                ],
            }
        )
    ways.append(
        {
            "key": Start.LEDGER.value,
            "label": LEDGER_LABEL,
            "summary": LEDGER_SUMMARY,
            "offered": free and found.ledger,
            "why_not": why_not(ledger=True),
            "sections": [],
            "folds": [],
        }
    )
    return {
        # How the household started its categories, null while nobody has chosen: what the
        # first run asks before it asks anything else of categories.
        "chosen": found.chosen,
        "ledger": found.ledger,
        "ways": ways,
    }


def shape(view: Disclosure, action: str, given: Given, around: Around) -> Done:
    """Make act `action` as the viewer: anything it names that they are not told of, or that
    is not there, is missing; a label no label may be is refused, in words."""
    act = ACTS[action]
    try:
        asked = act.read(given)
        return act.make(view, asked, around)
    except Malformed, Concealed:
        return Acted.MISSING
    except NotSaved as refused:
        return _refused(refused.why)
