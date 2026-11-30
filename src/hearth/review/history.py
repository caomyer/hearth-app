"""What one change recorded on a row or an entry was, for its history, as both desks tell it."""

from dataclasses import dataclass
from datetime import datetime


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
    "date", "amount", "account", "left out", "excluded", "put back" or "taken back"; or
    "moved away" alone, for a change that took it out of the member's accounts, and "brought
    back" alone, for one that brought it back into them."""
    standing: bool
    """Whether it still stands as the books hold it: not taken back, nor set aside."""


MOVED_AWAY = "moved away"
"""What a change that took an entry or a row out of a member's accounts is told to them as:
that it left, by whom and when, never what else it set, which is no longer theirs to see."""

BROUGHT_BACK = "brought back"
"""What a change that brought an entry or a row back into a member's accounts is told to them
as: that it returned, by whom and when, never what else it set, which was set while it was not
theirs; what it is now, they see."""
