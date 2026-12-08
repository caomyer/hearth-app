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
from contextlib import suppress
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

KEPT_FOLDERS = ("ledger-base", "statements", "hosted-links")
"""The folders hearth keeps in it: the ledger it imported, statements members uploaded, and the
locks of Hosted Link claims (``hearth.plaid.connector.claim_lock``)."""

INTERRUPTED = frozenset(
    {DATABASE_FILE, f"{DATABASE_FILE}-wal", f"{DATABASE_FILE}-shm", f"{DATABASE_FILE}-journal"}
)
"""All an interrupted founding can leave: the app database, empty or with no more than its
header, and SQLite's own files beside it. Founding writes nothing else before the one
transaction that lays the schema and adds the founder (``auth.found_household``)."""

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
            # SQLite removes its log and shared memory as the last connection closes, perhaps
            # another process's: one gone meanwhile has nothing left to tighten.
            with suppress(FileNotFoundError):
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
    alone: SQLite's own files (`alone`), and an app database nobody has used (``db.unused``),
    read as the next process to open it will find it and changing nothing."""
    database = data_dir / DATABASE_FILE
    try:
        if db.member_as_it_stands(database):
            return False
        with db.snapshot(database) as conn:
            return (conn is None or db.unused(conn)) and _alone_or_absent(data_dir)
    except sqlite3.DatabaseError:
        return False


def alone(data_dir: Path) -> bool:
    """Whether the folder holds nothing but what founding writes before its one transaction:
    the app database and SQLite's files beside it (`INTERRUPTED`), each a file, not a link."""
    names = {entry.name for entry in data_dir.iterdir()}
    if not names <= INTERRUPTED:
        return False
    for name in names:
        try:
            found = (data_dir / name).lstat()
        except FileNotFoundError:
            # SQLite's own log or shared memory, gone since the folder was listed: a founder
            # closing its database removes them. What is not there is nothing in the way.
            continue
        if not stat.S_ISREG(found.st_mode):
            return False
    return True


def _alone_or_absent(data_dir: Path) -> bool:
    if not data_dir.exists():
        return True
    return data_dir.is_dir() and not data_dir.is_symlink() and alone(data_dir)


def start_for(data_dir: Path) -> tuple[Start, str | None]:
    """Which start `data_dir` needs, and, when it is none, why, in the engine's word:
    `not_ours`, `not_empty`, `newer`, `not_household` or `no_key`.

    Reads nothing of a household but whether it has a member and its key, and writes nothing
    at all. Where its file as it stands has a member (``db.as_it_stands``), that is what it
    goes by, without the write-ahead log, which an immutable read ignores: a household is never
    copied. Only otherwise does it read a copy whose log and any transaction a crash left undone
    are recovered as the next opening would (``db.snapshot``).

    So it is a forecast, not the authority: what a household's log holds since its file was
    last written to can make it wrong, and a moment later another process can change the
    folder. The start it names decides again from the database opened as it opens it, and a
    wrong forecast fails closed, in words: founding asks in its own transaction that nobody is
    a member (``auth.found_household``), so it never makes a second household or loses one,
    and a bridge refuses a household it finds with no member (``db.opened_with_member``) or no
    key (``db.initialise``)."""
    for path in (data_dir, *(data_dir / name for name in KEPT)):
        if path.exists() and path.stat().st_uid != os.getuid():
            return Start.REFUSED, "not_ours"
    from hearth.plaid import feed

    try:
        db.refuse_newer(data_dir / DATABASE_FILE)
        db.refuse_newer(data_dir / FEED_FILE, feed.MIGRATIONS)
        with db.as_it_stands(data_dir / DATABASE_FILE) as conn:
            if conn is not None and db.has_member(conn):
                db.require_key(conn)
                return Start.SIGN_IN, None
        with db.snapshot(data_dir / DATABASE_FILE) as conn:
            if conn is not None:
                db.require_key(conn)
            if conn is not None and db.has_member(conn):
                return Start.SIGN_IN, None
            if (conn is None or db.unused(conn)) and _alone_or_absent(data_dir):
                return Start.FOUND, None
    except db.Newer:
        return Start.REFUSED, "newer"
    except db.NotHousehold, sqlite3.DatabaseError:
        return Start.REFUSED, "not_household"
    except db.KeyMissing:
        return Start.REFUSED, "no_key"
    return Start.REFUSED, "not_empty"
