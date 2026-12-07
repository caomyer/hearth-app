"""How a member is told the number of something hearth keeps in a household-wide sequence.

A ruling, a leave, the newest ruling on a row or an entry (its `version`), and an act on how
a category reads (``hearth.catalogue``) are each numbered in one sequence for the whole
household. Told as they are, a member who makes a decision and reads
its number could count how many decisions everyone else made in between, on accounts they
cannot see included. So no such number is ever told: a member is told `told(kind, number,
viewer)`, a token made from the number with a key of the household's own, which reads
differently to each member and for each kind and says nothing of order or count.

A token is never decoded. What a member sends back is resolved against only the numbers the
act could name, each told again and compared (`resolve`): the member's own rulings for an
undo, the row's current version for a save. A token that matches none, stale since a database
was restored from a backup, or forged, names nothing: a save made from it is `changed`, a
sitting begun from it is empty, an undo of it is missing.

The key is 32 random bytes made once for the household by the migration that adds it
(``hearth.db``), kept in the one row of `household_key`, and read only here. It never leaves
the engine: no answer, page, log, export or `books.beancount` holds it.
"""

import base64
import hashlib
import hmac
import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from hearth import db
from hearth.members import MemberId

LENGTH = 16
"""How many characters a token has: 80 bits of the MAC, in base32."""

SHAPE = re.compile(rf"[A-Z2-7]{{{LENGTH}}}")
"""What a token looks like: anything else is no token at all."""


class Numbered(StrEnum):
    """What a number counts. The same number told as two kinds reads as two tokens, so a
    version cannot be matched with the ruling it is."""

    RULING = "ruling"
    LEAVE = "leave"
    VERSION = "version"
    ACT = "act"
    """An act on how the household's categories read (``hearth.catalogue``)."""


@dataclass(frozen=True, slots=True)
class Viewer:
    """Who is told: a member, and the household's key, which is never shown, not even in a
    `repr`."""

    member_id: MemberId
    key: bytes = field(repr=False)

    @classmethod
    def of(cls, conn: sqlite3.Connection, member_id: MemberId) -> Viewer:
        return cls(member_id, key(conn))


def key(conn: sqlite3.Connection) -> bytes:
    """The household's key (``db``'s `household_key`); `db.KeyMissing` when it is not there,
    which is never made again here."""
    row = conn.execute("SELECT key FROM household_key").fetchone()
    if row is None:
        raise db.KeyMissing
    (found,) = row
    assert isinstance(found, bytes)  # noqa: S101 - the table checks it is 32 bytes
    return found


def told(kind: Numbered, number: int, viewer: Viewer, at: datetime | None = None) -> str:
    """The token `viewer` is told for `number` of `kind`, recorded at `at` (None for none on
    record): the first `LENGTH` characters of base32(HMAC-SHA256(key, kind | member | number |
    at)). The moment is bound in because a database restored from an older backup keeps its
    key and numbers what it makes next with the numbers it lost: a token held for a lost ruling
    must never name the new one that took its number."""
    moment = at.isoformat() if at is not None else ""
    message = f"{kind.value}|{int(viewer.member_id)}|{number}|{moment}".encode()
    mac = hmac.new(viewer.key, message, hashlib.sha256).digest()
    return base64.b32encode(mac).decode("ascii")[:LENGTH]


def told_name(kind: str, name: str, viewer: Viewer) -> str:
    """The token `viewer` is told for a thing kept by a name that must not be told, such as a
    rule's, which holds its owners by member: as `told`, its name in place of a number."""
    message = f"name|{kind}|{int(viewer.member_id)}|{name}".encode()
    mac = hmac.new(viewer.key, message, hashlib.sha256).digest()
    return base64.b32encode(mac).decode("ascii")[:LENGTH]


def resolve_name(token: str, kind: str, names: Iterable[str], viewer: Viewer) -> str | None:
    """The one of `names` that `token` tells `viewer`, or None, each compared in constant
    time, as `resolve` does."""
    found: str | None = None
    for name in names:
        expected = told_name(kind, name, viewer).encode("ascii")
        if hmac.compare_digest(token.encode("ascii", "replace"), expected) and found is None:
            found = name
    return found


def is_token(value: object) -> bool:
    """Whether `value` is shaped like a token, which a request must send where it names one."""
    return isinstance(value, str) and SHAPE.fullmatch(value) is not None


def matches(
    token: str, kind: Numbered, number: int, viewer: Viewer, at: datetime | None = None
) -> bool:
    """Whether `token` is what `viewer` is told for `number` recorded at `at`, compared in
    constant time."""
    expected = told(kind, number, viewer, at).encode("ascii")
    return hmac.compare_digest(token.encode("ascii", "replace"), expected)


type Candidate = tuple[int, datetime | None]
"""A number an act could name, with the moment it was recorded."""


def resolve(
    token: str, kind: Numbered, candidates: Iterable[Candidate], viewer: Viewer
) -> int | None:
    """The one of `candidates` that `token` tells `viewer`, or None. Every candidate is
    compared, in constant time, so how long it takes says nothing of which matched."""
    found: int | None = None
    for number, at in candidates:
        if matches(token, kind, number, viewer, at) and found is None:
            found = number
    return found
