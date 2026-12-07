"""How the household's categories read: the one writer and reader of `category_acts`
(``docs/categories.md``, "Labels, groups, order and hiding").

A category is a ledger account under `Income` or `Expenses`, and its ledger name never
changes here. What a member may change is how it reads, which is display alone and never a
figure, an entry or a suggestion:

- its label, in place of the one guessed from its name;
- its group: one a member made, or none, in place of the one guessed from the ledger's tree;
- its place in its group, and each group's place in its section;
- whether it is hidden when unused;
- a group's label, and, for a group a member made, the section it belongs to.

Every change is an act appended to `category_acts`, never an update: what stands is each
category's or group's latest act of each kind that no undo took back. An act that changes
several things at once is one batch, the first act of it its head, so one Undo takes it whole.
An undo is an act of its own, withdrawing one batch's head, once, by the member who made it.

Nothing here is part of ``books.standing``, so an act starts no recompute and no recompute
reads one. What stands is decided by the log's own order, never an act's moment, which is
only shown. A row not shaped as an act this module could have written, by its name, value,
moment, batch or undo, decides nothing (`Catalogue.read`); whether its member was told of
what it names was asked once, at the desk, and is never asked again, so an act that stands
stands from then on.
"""

import re
import secrets
import sqlite3
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from hearth.categories import KINDS, root
from hearth.db import transaction
from hearth.members import MemberId
from hearth.names import is_category as _is_category
from hearth.names import mixes_scripts

LONGEST_LABEL = 60
"""The most characters a label may have once tidied: room for any category's name in words."""

MOST_ORDERED = 1000
"""The most categories or groups one order may name."""

GROUP_ID = re.compile(r"[0-9a-f]{10}")
"""A group a member made is named by ten random hex characters, never a number in sequence."""


SECTIONS = frozenset({"spending", "income", "not_spending"})
"""The sections a group a member made belongs to (``disclosure.categories.Sections``)."""

FAR = 1_000_000
"""The furthest place an order may put anything."""


class Subject(StrEnum):
    CATEGORY = "category"
    GROUP = "group"
    RULE = "rule"
    """What a set of owners taught hearth of a merchant (``proposals.Rule``), named by its
    source, its owners and its merchant (`rule_name`)."""
    BANK = "bank"
    """One of Plaid's own detailed categories, by its name, `FOOD_AND_DRINK_GROCERIES`: a line
    of the household's map of the bank's categories (`Action.MAP`). No category of anyone's,
    so an act on one declares nothing."""
    HOUSEHOLD = "household"
    """The household itself: how it started its categories (`Action.START`)."""


class Action(StrEnum):
    DECLARE = "declare"
    """A group made: its label is the act's value."""
    LABEL = "label"
    """A label set, or with no value, the guessed one again."""
    GROUP = "group"
    """A category's group: a made group's id, or "" for none; no value, its guess again."""
    POSITION = "position"
    HIDE = "hide"
    SECTION = "section"
    """The section a made group belongs to."""
    UNDO = "undo"
    KIND = "kind"
    """A category's kind (``hearth.categories``), or with no value, its guess again."""
    FORGET = "forget"
    """A rule forgotten: the newest ruling then, every decision up to which teaches the rule's
    owners nothing more of its merchant; or, for what the ledger taught, "0"; with no value,
    remembered again."""
    MERGE = "merge"
    """A category merged into another, its value: every posting on it is laid on that one at
    each recompute (``hearth.merging``); with no value, merged into none again."""
    MAKE = "make"
    """A category made, with the value "1", before any row books to it: the books open it at
    each recompute, so a ruling may book to it and a merge may go into it; with no value,
    removed again (`Catalogue.unmade`)."""
    MAP = "map"
    """A Plaid category's rows go to a category, its value: hearth's own name for the bank's
    category (``booking.proposal``) is merged into it at each recompute while it stands made
    (`Catalogue.laid`); with no value, as hearth names it again."""
    START = "start"
    """How the household started its categories, its value one of `STARTS`, on the household
    named `SPENDING`: a set chosen, or its own ledger."""


ACTIONS: Mapping[Subject, frozenset[Action]] = {
    Subject.CATEGORY: frozenset(
        {
            Action.LABEL,
            Action.GROUP,
            Action.POSITION,
            Action.HIDE,
            Action.KIND,
            Action.MERGE,
            Action.MAKE,
        }
    ),
    Subject.GROUP: frozenset({Action.DECLARE, Action.LABEL, Action.POSITION, Action.SECTION}),
    Subject.RULE: frozenset({Action.FORGET}),
    Subject.BANK: frozenset({Action.MAP}),
    Subject.HOUSEHOLD: frozenset({Action.START}),
}
"""What may be done to each subject."""

BOOKS = frozenset({Action.KIND, Action.FORGET, Action.MERGE, Action.MAKE, Action.MAP})
"""The acts that change the books, which every recompute reads (`BOOKS_STANDING`): every other
act is display alone, read by no recompute and part of no ``books.standing``."""

BOOKS_STANDING = (
    "SELECT max(id), count(*) FROM category_acts"
    " WHERE action IN ('kind', 'forget', 'merge', 'make', 'map')"
    " OR withdraws IN (SELECT coalesce(batch, id) FROM category_acts"
    " WHERE action IN ('kind', 'forget', 'merge', 'make', 'map'))"
)
"""Where the acts that change the books stand, for ``books.standing``: every one, and every
undo of a batch that holds one, whatever act heads it, by the log's own order, so an act made
in another process, as by ``hearth categories``, starts a serving hearth's recompute, and a
display act never does."""

SPENDING = "spending"
"""The one name `Subject.HOUSEHOLD` takes: how the household thinks about its spending."""

STARTS = frozenset({"simple", "detailed", "ledger"})
"""How a household may start its categories (``hearth.starters.Start``)."""

PLAID_CATEGORY = re.compile(r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)+")
"""How one of Plaid's detailed categories is written: `FOOD_AND_DRINK_GROCERIES`."""


def bank_root(category: str) -> str:
    """The root hearth names a Plaid category under (``booking.proposal``): income's is
    `Income`, every other's `Expenses`."""
    return "Income" if category.startswith("INCOME_") else "Expenses"


SOURCES = frozenset({"decisions", "ledger"})
"""What a rule may be forgotten of: its owners' decisions, or how the ledger books it."""

_OWNERS = re.compile(r"[1-9]\d{0,9}(,[1-9]\d{0,9})*")
_UPTO = re.compile(r"0|[1-9]\d{0,18}")


def rule_name(source: str, owners: Iterable[int], merchant: str) -> str:
    """A rule's name in the log: its source, its owners by member and its merchant, apart.
    Kept in the log alone, never told: a member is told a rule by a token (``hearth.told``)."""
    return f"{source};{','.join(str(o) for o in sorted(set(owners)))};{merchant}"


def read_rule(name: str) -> tuple[str, frozenset[int], str] | None:
    """A rule's source, owners and merchant from its name, or None where it reads as none."""
    source, _, rest = name.partition(";")
    owners, _, merchant = rest.partition(";")
    if source not in SOURCES or _OWNERS.fullmatch(owners) is None:
        return None
    found = [int(o) for o in owners.split(",")]
    if found != sorted(set(found)) or not merchant or len(merchant) > 400:
        return None
    if any(unicodedata.category(c)[0] == "C" for c in merchant):
        return None
    return source, frozenset(found), merchant


class Refused(StrEnum):
    """Why a label was not saved, in the engine's words."""

    EMPTY = "empty"
    LONG = "long"
    UNREADABLE = "unreadable"
    """It holds a character no label is written with: a control, a format character such as a
    zero-width space, or one of no script at all."""
    MIXED = "mixed"
    """It mixes letters of scripts that look alike: a Latin letter beside a Cyrillic one."""
    TAKEN = "taken"
    """Another category, or group, the member is told of reads the same."""


def tidy(text: str) -> str:
    """A label as it is kept and shown: in Unicode's compatible form, its spaces one apiece."""
    return " ".join(unicodedata.normalize("NFKC", text).split())


def skeleton(text: str) -> str:
    """What two labels that read the same have in common: tidied and without case."""
    return tidy(text).casefold()


def label_problem(text: str) -> Refused | None:
    """Why `text` is no label, or None: a character no label is written with anywhere in it,
    a line break or a tab among them, as sent; or, tidied, nothing at all, too much, or
    letters of scripts that pass for one another's."""
    for char in text:
        kind = unicodedata.category(char)
        if (kind[0] == "C" or kind in ("Zl", "Zp")) and char != " ":
            return Refused.UNREADABLE
    found = tidy(text)
    if not found:
        return Refused.EMPTY
    if len(found) > LONGEST_LABEL:
        return Refused.LONG
    if any(
        unicodedata.category(c)[0] == "C" or unicodedata.category(c) in ("Zl", "Zp") for c in found
    ):
        return Refused.UNREADABLE
    if mixes_scripts(found):
        return Refused.MIXED
    return None


def is_category(name: str) -> bool:
    return _is_category(name)


def is_group(name: str) -> bool:
    """Whether `name` names a group: one a member made, or a branch of the ledger's tree."""
    return GROUP_ID.fullmatch(name) is not None or (name.count(":") == 1 and _is_category(name))


def new_group_id() -> str:
    return secrets.token_hex(5)


@dataclass(frozen=True, slots=True)
class Act:
    id: int
    member_id: MemberId | None
    """Who made it: a member, or None for the command line's, which only ever sets a kind."""
    at: datetime
    subject: Subject
    name: str
    action: Action
    value: str | None
    batch: int
    """The head of the batch it was recorded in: its own id when it is the head."""
    withdraws: int | None = None


@dataclass(frozen=True, slots=True)
class Catalogue:
    """What stands of every act on record, read as `read` says, and indexed once, so every
    question of it is a lookup."""

    acts: tuple[Act, ...] = ()
    """Every act that reads as one, oldest first, undos and acts taken back among them."""
    withdrawn: frozenset[int] = frozenset()
    """The heads of every batch an undo took back."""
    standing: Mapping[tuple[Subject, str, Action], str | None] = field(default_factory=dict)
    """Each subject's latest standing act of each kind, by its value."""
    on: Mapping[str, tuple[Act, ...]] = field(default_factory=dict)
    """Each category's acts, oldest first."""
    batches: Mapping[int, tuple[Act, ...]] = field(default_factory=dict)
    """Each batch's acts, by its head, oldest first; no undo among them."""
    undos: Mapping[int, Act] = field(default_factory=dict)
    """The undo of each batch taken back, by its head."""
    declared: frozenset[str] = frozenset()
    """Every category any act is on record on, taken back or not: each is the household's, its
    name told to every member from then on, as the act said it would."""
    made_groups: tuple[str, ...] = ()
    """Every group a member made that stands, oldest first."""
    kinds: Mapping[str, str] = field(default_factory=dict)
    """Each category whose kind a person set and that stands, with it."""
    forgets: Mapping[tuple[str, frozenset[int], str], int] = field(default_factory=dict)
    """Each rule forgotten that stands, by source, owners and merchant, with the newest
    ruling then (0 for the ledger's)."""
    merges: tuple[tuple[str, str], ...] = ()
    """Each merge that stands, as the category merged and the one it was merged into, in the
    log's own order, which decides how a chain resolves (``hearth.merging``)."""
    made: frozenset[str] = frozenset()
    """Every category made that stands (`Action.MAKE`): the books open each, and it is listed
    for every member, whatever books to it."""
    unmade: frozenset[str] = frozenset()
    """Every category made once that no longer stands made, removed or taken back: listed
    only where the viewer's own rows still book to it (``disclosure.categories.listed``)."""
    start: str | None = None
    """How the household started its categories, where that stands (`STARTS`)."""
    mapped: Mapping[str, str] = field(default_factory=dict)
    """Each of Plaid's categories the household's map sends to a category, standing, with it."""
    lines: tuple[tuple[int, str, str, bool], ...] = ()
    """Each standing merge and line of the map, the latest of each name, in the log's order:
    its act, what it names, its value, and whether it is a line of the map (`laid`)."""
    unattributed: frozenset[int] = frozenset()
    """The heads of the batches of kinds alone recorded while their category was declared by
    no act before them: told as an act only to their author, forever, whatever declares the
    category later, so declaring a name never tells anyone what another member did to it
    while it was theirs alone."""
    last: int = 0
    """The id of the log's last row read, act or not: where it stood, which a write made on
    what was read checks has not moved (`CatalogueStore.record`, `Stale`)."""

    def laid(self, proposal: Callable[[str], str | None]) -> tuple[tuple[str, str], ...]:
        """Every merge the books lay, in the log's order (``hearth.merging``): each standing
        merge of a category, and each line of the household's bank map whose category stands
        made, as a merge of the name hearth gives that Plaid category (`proposal`) into it;
        of the two for one name, the later. A line whose category was removed steers nothing,
        whatever books to it, so where a member's rows go never rests on anyone else's
        rulings."""
        latest: dict[str, tuple[int, str]] = {}
        for at, name, value, bank in self.lines:
            if bank:
                if value not in self.made:
                    continue
                found = proposal(name)
                if found is None:
                    continue
                name = found
            latest[name] = (at, value)
        return tuple((name, value) for name, (_, value) in sorted(latest.items(), key=_first))

    @classmethod
    def read(cls, rows: Iterable[sqlite3.Row]) -> Catalogue:
        """The acts of `rows`, in the log's own order, keeping only rows shaped as an act:

        - a member's, of a known subject, action, name and value, at a readable moment with a
          zone, which is only shown and decides nothing;
        - in a batch headed by an act of the same member at the same moment recorded before
          it, which heads its own batch;
        - an undo withdrawing the head of a batch of its own author's that is no undo, once.

        Which act is latest is the log's own order, never its moment, so a clock that ran
        fast or slow when an act was made changes nothing of what stands. Whether the member
        was told of what they acted on was asked once, at the desk, when the act was made: an
        act that stands in the log stands from then on, whatever anyone's books say later.
        Each in one pass, and every index of them in one more."""
        acts: dict[int, Act] = {}
        withdrawn: set[int] = set()
        last = 0
        for row in rows:
            if isinstance(row["id"], int):
                last = max(last, row["id"])
            act = _act(row)
            if act is None:
                continue
            if act.batch != act.id:
                head = acts.get(act.batch)
                if (
                    head is None
                    or head.batch != head.id
                    or head.member_id != act.member_id
                    or head.at != act.at
                    or head.action is Action.UNDO
                    or act.action is Action.UNDO
                ):
                    continue
            if act.action is Action.UNDO:
                target = acts.get(act.withdraws or 0)
                if (
                    target is None
                    or target.id != target.batch
                    or target.action is Action.UNDO
                    or target.member_id != act.member_id
                    or target.id in withdrawn
                ):
                    continue
                withdrawn.add(target.id)
            acts[act.id] = act
        standing: dict[tuple[Subject, str, Action], str | None] = {}
        declared: dict[str, int] = {}
        on: dict[str, list[Act]] = {}
        batches: dict[int, list[Act]] = {}
        undos: dict[int, Act] = {}
        for act in acts.values():
            if act.action is Action.UNDO:
                undos[act.withdraws or 0] = act
                continue
            batches.setdefault(act.batch, []).append(act)
            if act.subject is Subject.CATEGORY:
                on.setdefault(act.name, []).append(act)
                if act.action is Action.MERGE and act.value is not None:
                    # A merge is told in the history of the category it went into too.
                    on.setdefault(act.value, []).append(act)
                if act.member_id is not None and (
                    act.action not in BOOKS or act.action is Action.MAKE
                ):
                    # How it reads, or its making, makes it the household's; its kind, which
                    # changes figures its members are told already, does not.
                    declared.setdefault(act.name, act.id)
                if act.action is Action.MERGE and act.value is not None:
                    # A merge reaches every member's rows on it, now and later: it makes both
                    # names the household's, as a display act makes one.
                    declared.setdefault(act.name, act.id)
                    declared.setdefault(act.value, act.id)
            if act.batch not in withdrawn:
                standing[act.subject, act.name, act.action] = act.value
        ever_made = {a.name for a in acts.values() if a.action is Action.MAKE}
        made_now = {
            name
            for (subject, name, action), value in standing.items()
            if subject is Subject.CATEGORY and action is Action.MAKE and value is not None
        }
        made = tuple(
            dict.fromkeys(
                a.name
                for a in acts.values()
                if a.subject is Subject.GROUP
                and a.action is Action.DECLARE
                and (Subject.GROUP, a.name, Action.DECLARE) in standing
            )
        )
        return cls(
            tuple(acts.values()),
            frozenset(withdrawn),
            standing,
            {name: tuple(found) for name, found in on.items()},
            {head: tuple(found) for head, found in batches.items()},
            undos,
            frozenset(declared),
            made,
            {
                name: value
                for (subject, name, action), value in standing.items()
                if subject is Subject.CATEGORY and action is Action.KIND and value is not None
            },
            {
                rule: int(value)
                for (subject, name, action), value in standing.items()
                if subject is Subject.RULE
                and action is Action.FORGET
                and value is not None
                and (rule := read_rule(name)) is not None
            },
            _merges(acts.values(), withdrawn),
            frozenset(made_now),
            frozenset(ever_made - made_now),
            standing.get((Subject.HOUSEHOLD, SPENDING, Action.START)),
            {
                name: value
                for (subject, name, action), value in standing.items()
                if subject is Subject.BANK and action is Action.MAP and value is not None
            },
            _lines(acts.values(), withdrawn),
            frozenset(
                head
                for head, batch in batches.items()
                if batch[0].subject is Subject.CATEGORY
                and all(a.action is Action.KIND for a in batch)
                and declared.get(batch[0].name, head + 1) > head
            ),
            last,
        )

    def value(self, subject: Subject, name: str, action: Action) -> str | None:
        return self.standing.get((subject, name, action))

    def says(self, subject: Subject, name: str, action: Action) -> bool:
        """Whether a standing act of `action` on `name` says anything: one that set a value,
        never one that went back to the guess."""
        return self.value(subject, name, action) is not None

    def label(self, name: str) -> str | None:
        return self.value(Subject.CATEGORY, name, Action.LABEL)

    def group(self, name: str) -> str | None:
        """The group a member put `name` in, "" for none; None where nobody did."""
        return self.value(Subject.CATEGORY, name, Action.GROUP)

    def position(self, subject: Subject, name: str) -> int | None:
        found = self.value(subject, name, Action.POSITION)
        return int(found) if found is not None else None

    def hides(self, name: str) -> bool:
        return self.value(Subject.CATEGORY, name, Action.HIDE) == "1"

    def group_label(self, group: str) -> str | None:
        if GROUP_ID.fullmatch(group):
            return self.value(Subject.GROUP, group, Action.LABEL) or self.value(
                Subject.GROUP, group, Action.DECLARE
            )
        return self.value(Subject.GROUP, group, Action.LABEL)

    def section(self, group: str) -> str | None:
        return self.value(Subject.GROUP, group, Action.SECTION)

    def of(self, name: str) -> tuple[Act, ...]:
        """Every act on category `name`, oldest first, each batch's undo after its head; and
        the head of a batch the household's own act heads, as a set chosen is, in place of
        its first act on `name`, so that batch is told once, by its head."""
        found: list[Act] = []
        heads: set[int] = set()
        for act in self.on.get(name, ()):
            batch = self.batches.get(act.batch, ())
            if act.id != act.batch and batch and batch[0].subject is Subject.HOUSEHOLD:
                if act.batch in heads:
                    continue
                heads.add(act.batch)
                act = batch[0]
            found.append(act)
            undo = self.undos.get(act.id)
            if undo is not None:
                found.append(undo)
        return tuple(sorted(found, key=lambda a: a.id))

    def batch(self, head: int) -> tuple[Act, ...]:
        return self.batches.get(head, ())

    def undoable(self, member: MemberId) -> list[tuple[int, datetime]]:
        """The heads of the batches `member` recorded that no undo took back, newest first:
        the only acts a token they send may name (``hearth.told``)."""
        return [
            (head, found[0].at)
            for head, found in sorted(self.batches.items(), reverse=True)
            if found[0].member_id == member and head not in self.withdrawn
        ]


def _merges(acts: Iterable[Act], withdrawn: Collection[int]) -> tuple[tuple[str, str], ...]:
    """Each category's latest standing merge, in the log's order: a merge with no value, or
    one taken back, leaves the category merged as its latest before it said, or not at all."""
    latest: dict[str, Act] = {}
    for act in acts:
        if act.action is Action.MERGE and act.batch not in withdrawn:
            latest[act.name] = act
    return tuple(
        (act.name, act.value)
        for act in sorted(latest.values(), key=lambda a: a.id)
        if act.value is not None
    )


def _lines(
    acts: Iterable[Act], withdrawn: Collection[int]
) -> tuple[tuple[int, str, str, bool], ...]:
    """Each category's latest standing merge and each Plaid category's latest standing line
    of the map, in the log's order, those with a value: what `Catalogue.laid` reads."""
    latest: dict[tuple[bool, str], Act] = {}
    for act in acts:
        if act.action in (Action.MERGE, Action.MAP) and act.batch not in withdrawn:
            latest[act.action is Action.MAP, act.name] = act
    return tuple(
        (act.id, act.name, act.value, act.action is Action.MAP)
        for act in sorted(latest.values(), key=lambda a: a.id)
        if act.value is not None
    )


def _first(item: tuple[str, tuple[int, str]]) -> int:
    return item[1][0]


def _act(row: sqlite3.Row) -> Act | None:
    """One row as the act it records, or None where it reads as none."""
    try:
        subject, action = Subject(row["subject"]), Action(row["action"])
        at = datetime.fromisoformat(row["at"])
    except ValueError, TypeError:
        return None
    member, name, value = row["member_id"], row["name"], row["said"]
    if at.tzinfo is None or not isinstance(name, str):
        return None
    if not isinstance(member, int) and not (member is None and action is Action.KIND):
        return None
    if value is not None and not isinstance(value, str):
        return None
    batch = row["batch"] if row["batch"] is not None else row["id"]
    if not isinstance(batch, int) or batch > row["id"]:
        return None
    withdraws = row["withdraws"]
    if action is Action.UNDO:
        if not isinstance(withdraws, int) or row["batch"] is not None or member is None:
            return None
        return Act(row["id"], MemberId(member), at, subject, name, action, None, batch, withdraws)
    if withdraws is not None or action not in ACTIONS[subject] or not _named(subject, name):
        return None
    if not _readable(action, value, name):
        return None
    by = MemberId(member) if member is not None else None
    return Act(row["id"], by, at, subject, name, action, value, batch)


def _named(subject: Subject, name: str) -> bool:
    match subject:
        case Subject.CATEGORY:
            return is_category(name)
        case Subject.GROUP:
            return is_group(name)
        case Subject.RULE:
            return read_rule(name) is not None
        case Subject.BANK:
            return len(name) <= 100 and PLAID_CATEGORY.fullmatch(name) is not None
        case Subject.HOUSEHOLD:
            return name == SPENDING


def _readable(action: Action, value: str | None, name: str = "") -> bool:
    match action:
        case Action.KIND:
            found = root(name)
            return value is None or (found is not None and value in {k.value for k in KINDS[found]})
        case Action.FORGET:
            if value is None:
                return True
            source = read_rule(name)
            if source is None or _UPTO.fullmatch(value) is None:
                return False
            return source[0] == "decisions" or value == "0"
        case Action.DECLARE:
            return value is not None and label_problem(value) is None and value == tidy(value)
        case Action.LABEL:
            return value is None or (label_problem(value) is None and value == tidy(value))
        case Action.GROUP:
            # A made group or none: never a branch of the ledger's tree, which may be one
            # only another member's private categories are in.
            return value is None or value == "" or GROUP_ID.fullmatch(value) is not None
        case Action.POSITION:
            return value is None or (
                re.fullmatch(r"0|[1-9]\d{0,6}", value) is not None and int(value) <= FAR
            )
        case Action.HIDE:
            return value in ("0", "1")
        case Action.MERGE:
            return value is None or (
                is_category(value) and value != name and root(value) == root(name)
            )
        case Action.SECTION:
            return value in SECTIONS
        case Action.MAKE:
            return value is None or value == "1"
        case Action.MAP:
            return value is None or (is_category(value) and root(value) == bank_root(name))
        case Action.START:
            return value in STARTS
        case Action.UNDO:
            return False


class TakenBack(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """Another undo of the same act was recorded first."""


class Stale(Exception):  # noqa: N818 - it names an outcome, as `TakenBack` does
    """The log moved on since what an act was decided on was read: nothing was written, and
    the act is decided again on the log as it now stands."""


@dataclass(frozen=True, slots=True)
class Change:
    """One thing an act changes: what it is done to, and what it says."""

    subject: Subject
    name: str
    action: Action
    value: str | None


class CatalogueStore:
    """`category_acts`, written only here (``tests/test_architecture.py``)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._db = conn

    def read(self) -> Catalogue:
        """Every act on record, as `Catalogue.read` reads it."""
        return self.current()

    def current(self) -> Catalogue:
        """The log as it stands now, read afresh: what a desk decides an act on again when the
        log moved on under it (`Stale`)."""
        return Catalogue.read(self._db.execute("SELECT * FROM category_acts ORDER BY id"))

    def last(self) -> int:
        """The id of the log's last row, 0 for none (`Catalogue.last`)."""
        (found,) = self._db.execute("SELECT coalesce(max(id), 0) FROM category_acts").fetchone()
        return int(found)

    def _unmoved(self, since: int | None) -> None:
        """Inside a write transaction: refuse, `Stale`, where the log has a row after `since`,
        the last row of what the act was decided on; None checks nothing."""
        if since is None:
            return
        if self.last() != since:
            raise Stale

    def unread_kinds(self) -> list[tuple[str, str | None]]:
        """Every kind on record that is read as no act, with what it says: one whose name is
        no account beancount would load, kept as it was, never dropped, and said by
        ``hearth categories`` so a person knows it decides nothing."""
        rows = self._db.execute("SELECT * FROM category_acts WHERE action = 'kind' ORDER BY id")
        return [(str(row["name"]), row["said"]) for row in rows if _act(row) is None]

    def record(
        self,
        member: MemberId | None,
        changes: Sequence[Change],
        *,
        at: datetime,
        since: int | None = None,
    ) -> Act:
        """Append `changes` as one batch by `member` at `at`, each checked as `read` would
        read it; the head of the batch, which an undo takes back whole.

        With `since`, the last row of the log the act was decided on (`Catalogue.last`), the
        check that the log has not moved and the write are one transaction, so two members
        acting at once on what each read never both write what only one of them could: the
        later is `Stale`, writes nothing, and is decided again."""
        if not changes:
            raise ValueError("an act changes something")
        for change in changes:
            if (
                change.action not in ACTIONS[change.subject]
                or not _named(change.subject, change.name)
                or not _readable(change.action, change.value, change.name)
                or (member is None and change.action is not Action.KIND)
            ):
                raise ValueError(f"no act reads so: {change}")
        moment = at.isoformat()
        with transaction(self._db):
            self._unmoved(since)
            head: int | None = None
            for change in changes:
                cursor = self._db.execute(
                    "INSERT INTO category_acts (member_id, at, subject, name, action, said, batch)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        member,
                        moment,
                        change.subject.value,
                        change.name,
                        change.action.value,
                        change.value,
                        head,
                    ),
                )
                head = head or cursor.lastrowid
        assert head is not None  # noqa: S101 - at least one change was inserted
        first = changes[0]
        return Act(head, member, at, first.subject, first.name, first.action, first.value, head)

    def undo(self, member: MemberId, act: Act, *, at: datetime, since: int | None = None) -> None:
        """Take back the batch `act` heads, which `member` recorded: once, `TakenBack` if
        another undo of it was recorded first; `Stale`, as `record` is, with `since`."""
        try:
            with transaction(self._db):
                self._unmoved(since)
                self._db.execute(
                    "INSERT INTO category_acts (member_id, at, subject, name, action, withdraws)"
                    " VALUES (?, ?, ?, ?, 'undo', ?)",
                    (member, at.isoformat(), act.subject.value, act.name, act.id),
                )
        except sqlite3.IntegrityError:
            raise TakenBack from None
