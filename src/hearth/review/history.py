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
    "brought back" alone, for a change that brought it back into the member's accounts."""
    standing: bool
    """Whether it still stands as the books hold it: not taken back, nor set aside."""


BROUGHT_BACK = "brought back"
"""What a change that brought an entry or a row back into a member's accounts is told to them
as: that it returned, by whom and when, never what else it set, which was set while it was not
theirs; what it is now, they see."""
