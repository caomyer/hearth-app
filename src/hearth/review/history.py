"""What one change recorded on a row or an entry was, for its history, as both desks tell it."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

type Parts = tuple[tuple[str, Decimal], ...]
"""A split, as a history tells it: each part's account and its amount, in the row's own sign."""

type Said = str | Decimal | date | bool | Parts | None
"""One field of a row or an entry, as it stood: what each field holds is said by its name
(`FIELDS`)."""

FIELDS = (
    "category",
    "payee",
    "description",
    "note",
    "date",
    "account",
    "amount",
    "excluded",
    "balance",
)
"""Every field a change's values may name, in the order a history tells them: "category" is
a ledger account's name, or a split's `Parts`; "payee", "description" and "note" are text or
None for none; "date" a day; "account" a balance-sheet account's name; "amount" and
"balance" a number in the change's currency; "excluded" whether it is left out of the
books."""


@dataclass(frozen=True, slots=True)
class Value:
    """One field a change set: what it was just before the change, and just after."""

    field: str
    was: Said
    now: Said


@dataclass(frozen=True, slots=True)
class Change:
    """One change recorded on an entry, for its history: who made it, by name, and when, and
    which of its layers it set; told only to whoever may change the entry."""

    ruling_id: int
    by: str
    mine: bool
    at: datetime
    sets: tuple[str, ...]
    """What it set, as "accepted", "category", "split", "payee", "description", "note",
    "date", "amount", "account", "left out", "excluded", "put back", "taken back", "added",
    "counted", "left" or "leave taken back"; or "moved away" alone, for a change that took it
    out of the member's accounts, and "brought back" alone, for one that brought it back into
    them."""
    standing: bool
    """Whether it still stands as the books hold it: not taken back, nor set aside."""
    values: tuple[Value, ...] = ()
    """Each field it changed, as it was before and after, for a change told whole; none for
    one told as "moved away" or "brought back", nor for a leave."""
    currency: str | None = None
    """The currency its amounts are in: the row's or the entry's own."""
    left_for: tuple[str, ...] = ()
    """For a leave, who it was left for, by name."""
    said: str | None = None
    """For a leave, the note left with it."""
    leave: bool = False
    """Whether it is a leave or its undo, numbered as leaves are, not as rulings."""


def changed(before: Mapping[str, Said], after: Mapping[str, Said]) -> tuple[Value, ...]:
    """Each field that differs between two states of a row or an entry, in `FIELDS` order."""
    return tuple(
        Value(field, before.get(field), after.get(field))
        for field in FIELDS
        if before.get(field) != after.get(field)
    )


MOVED_AWAY = "moved away"
"""What a change that took an entry or a row out of a member's accounts is told to them as:
that it left, by whom and when, never what else it set, which is no longer theirs to see."""

BROUGHT_BACK = "brought back"
"""What a change that brought an entry or a row back into a member's accounts is told to them
as: that it returned, by whom and when, never what else it set, which was set while it was not
theirs; what it is now, they see."""
