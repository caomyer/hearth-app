"""The household's data directory: that it is its user's alone, and which start it needs.

A household's directory holds the founders' password hashes, the sealed Plaid keys, what the
banks sent and the books, so it is kept the owner's alone: the directory 0700 and every file
hearth keeps in it 0600 (`keep_private`). Hearth makes them so, tightens any that are looser
at every start that opens the household, and refuses, in words, a directory or a file that
another user owns, which it could neither tighten nor trust.

Which start a directory needs is decided here and nowhere else (`start_for`): a bridge over
the household where one is (a member, ``db.holds_household``), founding where the directory
is absent, empty or holds no more than an interrupted founding leaves (`foundable`), and
nothing anywhere else. ``hearth bridge --which`` says which, so the Mac app never guesses.
"""

import os
import sqlite3
import stat
from enum import StrEnum
from pathlib import Path

from hearth import db
from hearth.config import DATABASE_FILE, FEED_FILE

PRIVATE_DIRECTORY = 0o700
PRIVATE_FILE = 0o600

KEPT = (
    DATABASE_FILE,
    f"{DATABASE_FILE}-wal",
    f"{DATABASE_FILE}-shm",
    f"{DATABASE_FILE}-journal",
    FEED_FILE,
    f"{FEED_FILE}-wal",
    f"{FEED_FILE}-shm",
    f"{FEED_FILE}-journal",
    "signing.key",
    "books.beancount",
    "export.json",
)
"""The files hearth keeps at the top of a data directory, besides its log and the files a
rollover of it keeps (``hearth.log``, ``hearth.log.1``, ...)."""

KEPT_FOLDERS = ("ledger-base", "statements")
"""The folders hearth keeps in it: the ledger it imported, and statements members uploaded."""

INTERRUPTED = frozenset(
    {DATABASE_FILE, f"{DATABASE_FILE}-wal", f"{DATABASE_FILE}-shm", f"{DATABASE_FILE}-journal"}
)
"""All an interrupted founding can leave: the app database, as far as its schema had come,
and SQLite's own files beside it. Founding writes nothing else before the one transaction
that makes the household (``hearth.native.founding``)."""

FILLED_BY_SCHEMA = {db.KEY_TABLE: 1, "sqlite_sequence": 0}
"""The most rows each table a schema fills by itself may hold in an app database nobody used:
the household's key, made by the migration that adds its table. Every other table is filled
only by a household's use, so a row in any of them is something a founder must not inherit."""

NOT_OURS_SAID = (
    "This folder belongs to another user of this Mac, so Hearth cannot keep it private."
    " Choose a folder of your own."
)
NOT_EMPTY_SAID = "This folder already holds hearth data but no household. Choose an empty folder."


class NotOurs(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """The data directory, or a file hearth keeps in it, belongs to another user, so it can
    neither be made private nor trusted: refused in words, and left as it is."""

    def __init__(self, path: Path) -> None:
        super().__init__(f"hearth: {path} belongs to another user; nothing was changed.")


class Start(StrEnum):
    """Which start a data directory needs, as ``hearth bridge --which`` says it."""

    FOUND = "found"
    """No household yet, and nothing in the way of founding one: ``hearth bridge --found``."""
    SIGN_IN = "sign-in"
    """A household: ``hearth bridge``, then a member signs in."""
    REFUSED = "refused"
    """Neither: why follows it."""


def keep_private(data_dir: Path) -> int:
    """Make the data directory its owner's alone and every file hearth keeps in it 0600,
    tightening any looser one; how many were tightened. Raises `NotOurs` for a directory or a
    file another user owns. Nothing is made where nothing is."""
    if not data_dir.is_dir():
        return 0
    tightened = _tighten(data_dir, PRIVATE_DIRECTORY)
    for path in [*(data_dir / name for name in KEPT), *data_dir.glob("hearth.log*")]:
        if path.is_file() and not path.is_symlink():
            tightened += _tighten(path, PRIVATE_FILE)
    for name in KEPT_FOLDERS:
        path = data_dir / name
        if path.is_dir() and not path.is_symlink():
            tightened += _tighten(path, PRIVATE_DIRECTORY)
    return tightened


def _tighten(path: Path, mode: int) -> int:
    found = path.stat()
    if found.st_uid != os.getuid():
        raise NotOurs(path)
    if stat.S_IMODE(found.st_mode) & ~mode == 0:
        return 0
    path.chmod(stat.S_IMODE(found.st_mode) & mode)
    return 1


def foundable(data_dir: Path) -> bool:
    """Whether a household may be founded in `data_dir`: it is absent, or empty, or holds no
    more than an interrupted founding leaves, judged by what the files hold, not their names
    alone: an app database of this schema or an older one, no row in any table but those its
    schema fills by itself (`FILLED_BY_SCHEMA`), and SQLite's own files beside it."""
    if not data_dir.exists():
        return True
    if not data_dir.is_dir():
        return False
    names = {entry.name for entry in data_dir.iterdir()}
    if not names <= INTERRUPTED:
        return False
    if any(not (data_dir / n).is_file() or (data_dir / n).is_symlink() for n in names):
        return False
    database = data_dir / DATABASE_FILE
    if not database.exists():
        # SQLite's files with no database beside them hold nothing a founding needs.
        return True
    if database.stat().st_size == 0:
        return True
    return _unused(database)


def _unused(database: Path) -> bool:
    try:
        db.refuse_newer(database)
    except db.Newer, db.NotHousehold:
        return False
    conn = sqlite3.connect(database)
    try:
        tables = [
            name
            for (name,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        ]
        for name in tables:
            quoted = name.replace('"', '""')
            (rows,) = conn.execute(f'SELECT count(*) FROM "{quoted}"').fetchone()  # noqa: S608
            if rows > FILLED_BY_SCHEMA.get(name, 0):
                return False
    except sqlite3.DatabaseError:
        return False
    finally:
        conn.close()
    return True


def start_for(data_dir: Path) -> tuple[Start, str | None]:
    """Which start `data_dir` needs, and, when it is none, why, in the engine's word:
    `not_ours`, `not_empty`, `newer`, `not_household` or `no_key`. Reads nothing of a household
    but whether it has a member (``db.holds_household``)."""
    for path in (data_dir, *(data_dir / name for name in KEPT)):
        if path.exists() and path.stat().st_uid != os.getuid():
            return Start.REFUSED, "not_ours"
    from hearth.plaid import feed

    try:
        db.refuse_newer(data_dir / DATABASE_FILE)
        db.refuse_newer(data_dir / FEED_FILE, feed.MIGRATIONS)
        db.refuse_keyless(data_dir / DATABASE_FILE)
    except db.Newer:
        return Start.REFUSED, "newer"
    except db.NotHousehold:
        return Start.REFUSED, "not_household"
    except db.KeyMissing:
        return Start.REFUSED, "no_key"
    if db.holds_household(data_dir / DATABASE_FILE):
        return Start.SIGN_IN, None
    if foundable(data_dir):
        return Start.FOUND, None
    return Start.REFUSED, "not_empty"
