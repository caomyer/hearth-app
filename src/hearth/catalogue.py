"""How the household's categories read: the one writer and reader of `category_acts`
(``docs/categories.md``, "Labels, groups, order and hiding").

A category is a ledger account under `Income` or `Expenses`, and its ledger name never
changes here. What a member may change is how it reads, which is display alone and never a
figure, an entry or a suggestion:

- its label, in place of the one guessed from its name;
- its group: one a member made, a branch of the ledger's tree, or none, in place of the guess;
- its place in its group, and each group's place in its section;
- whether it is hidden when unused;
- a group's label, and, for a group a member made, the section it belongs to.

Every change is an act appended to `category_acts`, never an update: what stands is each
category's or group's latest act of each kind that no undo took back. An act that changes
several things at once is one batch, the first act of it its head, so one Undo takes it whole.
An undo is an act of its own, withdrawing one batch's head, once, by the member who made it.

Nothing here is part of ``books.standing``, so an act starts no recompute and no recompute
reads one. The log is read as untrusted: a row that is not an act this module could have
written, one whose name, value, batch or undo does not read as such, decides nothing
(`Catalogue.read`), so no change made to the database by hand can make a page or the app show
anything but what an act could have said.
"""

import re
import secrets
import sqlite3
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from hearth.categories import root
from hearth.db import transaction
from hearth.members import MemberId
from hearth.review.rulings import ACCOUNT

LONGEST_LABEL = 60
"""The most characters a label may have once tidied: room for any category's name in words."""

MOST_ORDERED = 1000
"""The most categories or groups one order may name."""

GROUP_ID = re.compile(r"[0-9a-f]{10}")
"""A group a member made is named by ten random hex characters, never a number in sequence."""

BRANCH = re.compile(r"(Income|Expenses):[^:]+")
"""A branch of the ledger's tree a group may be: a root and one part beneath it."""

SECTIONS = frozenset({"spending", "income", "not_spending"})
"""The sections a group a member made belongs to (``disclosure.categories.Sections``)."""

FAR = 1_000_000
"""The furthest place an order may put anything."""


class Subject(StrEnum):
    CATEGORY = "category"
    GROUP = "group"


class Action(StrEnum):
    DECLARE = "declare"
    """A group made: its label is the act's value."""
    LABEL = "label"
    """A label set, or with no value, the guessed one again."""
    GROUP = "group"
    """A category's group: a made group's id, a branch, or "" for none; no value, the guess."""
    POSITION = "position"
    HIDE = "hide"
    SECTION = "section"
    """The section a made group belongs to."""
    UNDO = "undo"


ACTIONS: Mapping[Subject, frozenset[Action]] = {
    Subject.CATEGORY: frozenset({Action.LABEL, Action.GROUP, Action.POSITION, Action.HIDE}),
    Subject.GROUP: frozenset({Action.DECLARE, Action.LABEL, Action.POSITION, Action.SECTION}),
}
"""What may be done to each subject."""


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


_LOOKALIKE = frozenset({"LATIN", "CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE", "COPTIC"})
"""Scripts whose letters pass for one another's: a label may use letters of one of them."""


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
    scripts: set[str] = set()
    for char in found:
        kind = unicodedata.category(char)
        if kind[0] == "C" or kind in ("Zl", "Zp"):
            return Refused.UNREADABLE
        if kind[0] == "L":
            script = unicodedata.name(char, "").split(" ", 1)[0]
            if script in _LOOKALIKE:
                scripts.add(script)
    if len(scripts) > 1:
        return Refused.MIXED
    return None


def is_category(name: str) -> bool:
    return ACCOUNT.fullmatch(name) is not None and root(name) is not None


def is_group(name: str) -> bool:
    """Whether `name` names a group: one a member made, or a branch of the ledger's tree."""
    return GROUP_ID.fullmatch(name) is not None or (
        BRANCH.fullmatch(name) is not None and ACCOUNT.fullmatch(name) is not None
    )


def new_group_id() -> str:
    return secrets.token_hex(5)


@dataclass(frozen=True, slots=True)
class Act:
    id: int
    member_id: MemberId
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
    """What stands of every act on record, read as `read` says."""

    acts: tuple[Act, ...] = ()
    """Every act that reads as one, oldest first, undos and acts taken back among them."""
    withdrawn: frozenset[int] = frozenset()
    """The heads of every batch an undo took back."""
    standing: Mapping[tuple[Subject, str, Action], str | None] = field(default_factory=dict)
    """Each subject's latest standing act of each kind, by its value."""

    @classmethod
    def read(cls, rows: Iterable[sqlite3.Row], members: Iterable[MemberId]) -> Catalogue:
        """The acts of `rows`, oldest first, keeping only what an act could have been:
        a known member's, of a known subject, action and value; in a batch headed by an act
        of the same member at the same moment recorded before it; an undo withdrawing the
        head of a batch of its own author's that is no undo, once."""
        known = frozenset(members)
        acts: dict[int, Act] = {}
        withdrawn: set[int] = set()
        for row in rows:
            act = _act(row, known)
            if act is None:
                continue
            if act.batch != act.id:
                head = acts.get(act.batch)
                if head is None or head.member_id != act.member_id or head.at != act.at:
                    continue
                if head.action is Action.UNDO or act.action is Action.UNDO:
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
        for act in acts.values():
            if act.action is not Action.UNDO and act.batch not in withdrawn:
                standing[act.subject, act.name, act.action] = act.value
        return cls(tuple(acts.values()), frozenset(withdrawn), standing)

    def value(self, subject: Subject, name: str, action: Action) -> str | None:
        return self.standing.get((subject, name, action))

    def says(self, subject: Subject, name: str, action: Action) -> bool:
        """Whether a standing act of `action` on `name` says anything: one that set a value,
        never one that went back to the guess."""
        return self.value(subject, name, action) is not None

    @property
    def declared(self) -> frozenset[str]:
        """Every category any act was ever recorded on, standing or not: each is the
        household's, its name told to every member from then on, as the act said it would."""
        return frozenset(
            a.name
            for a in self.acts
            if a.subject is Subject.CATEGORY and a.action is not Action.UNDO
        )

    @property
    def made_groups(self) -> tuple[str, ...]:
        """Every group a member made that stands, oldest first."""
        return tuple(
            dict.fromkeys(
                a.name
                for a in self.acts
                if a.subject is Subject.GROUP
                and a.action is Action.DECLARE
                and self.says(Subject.GROUP, a.name, Action.DECLARE)
            )
        )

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
        """Every act on category `name`, oldest first, and every undo of one."""
        heads = {a.batch for a in self.acts if a.subject is Subject.CATEGORY and a.name == name}
        return tuple(
            a
            for a in self.acts
            if (a.subject is Subject.CATEGORY and a.name == name)
            or (a.action is Action.UNDO and a.withdraws in heads)
        )

    def batch(self, head: int) -> tuple[Act, ...]:
        return tuple(a for a in self.acts if a.batch == head and a.action is not Action.UNDO)

    def undoable(self, member: MemberId) -> list[tuple[int, datetime]]:
        """The heads of the batches `member` recorded that no undo took back, newest first:
        the only acts a token they send may name (``hearth.told``)."""
        return [
            (a.id, a.at)
            for a in reversed(self.acts)
            if a.member_id == member
            and a.id == a.batch
            and a.action is not Action.UNDO
            and a.id not in self.withdrawn
        ]


def _act(row: sqlite3.Row, members: frozenset[MemberId]) -> Act | None:
    """One row as the act it records, or None where it reads as none."""
    try:
        subject, action = Subject(row["subject"]), Action(row["action"])
        at = datetime.fromisoformat(row["at"])
    except ValueError, TypeError:
        return None
    member, name, value = row["member_id"], row["name"], row["said"]
    if member not in members or at.tzinfo is None or not isinstance(name, str):
        return None
    if value is not None and not isinstance(value, str):
        return None
    batch = row["batch"] if row["batch"] is not None else row["id"]
    if not isinstance(batch, int) or batch > row["id"]:
        return None
    withdraws = row["withdraws"]
    if action is Action.UNDO:
        if not isinstance(withdraws, int) or row["batch"] is not None:
            return None
        return Act(row["id"], MemberId(member), at, subject, name, action, None, batch, withdraws)
    if withdraws is not None or action not in ACTIONS[subject] or not _named(subject, name):
        return None
    if not _readable(action, value):
        return None
    return Act(row["id"], MemberId(member), at, subject, name, action, value, batch)


def _named(subject: Subject, name: str) -> bool:
    return is_category(name) if subject is Subject.CATEGORY else is_group(name)


def _readable(action: Action, value: str | None) -> bool:
    match action:
        case Action.DECLARE:
            return value is not None and label_problem(value) is None and value == tidy(value)
        case Action.LABEL:
            return value is None or (label_problem(value) is None and value == tidy(value))
        case Action.GROUP:
            return value is None or value == "" or is_group(value)
        case Action.POSITION:
            return value is None or (
                re.fullmatch(r"0|[1-9]\d{0,6}", value) is not None and int(value) <= FAR
            )
        case Action.HIDE:
            return value in ("0", "1")
        case Action.SECTION:
            return value in SECTIONS
        case Action.UNDO:
            return False


class TakenBack(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """Another undo of the same act was recorded first."""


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
        members = [MemberId(r[0]) for r in self._db.execute("SELECT id FROM members")]
        rows = self._db.execute("SELECT * FROM category_acts ORDER BY id")
        return Catalogue.read(rows, members)

    def record(self, member: MemberId, changes: Sequence[Change], *, at: datetime) -> Act:
        """Append `changes` as one batch by `member` at `at`, each checked as `read` would
        read it; the head of the batch, which an undo takes back whole."""
        if not changes:
            raise ValueError("an act changes something")
        for change in changes:
            if (
                change.action not in ACTIONS[change.subject]
                or not _named(change.subject, change.name)
                or not _readable(change.action, change.value)
            ):
                raise ValueError(f"no act reads so: {change}")
        moment = at.isoformat()
        with transaction(self._db):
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

    def undo(self, member: MemberId, act: Act, *, at: datetime) -> None:
        """Take back the batch `act` heads, which `member` recorded: once, `TakenBack` if
        another undo of it was recorded first."""
        try:
            with transaction(self._db):
                self._db.execute(
                    "INSERT INTO category_acts (member_id, at, subject, name, action, withdraws)"
                    " VALUES (?, ?, ?, ?, 'undo', ?)",
                    (member, at.isoformat(), act.subject.value, act.name, act.id),
                )
        except sqlite3.IntegrityError:
            raise TakenBack from None
