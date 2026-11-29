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
    "date", "amount", "account", "left out", "excluded", "put back" or "taken back"."""
    standing: bool
    """Whether it still stands: not taken back."""
