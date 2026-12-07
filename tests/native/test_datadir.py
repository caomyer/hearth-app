"""The household's folder: its owner's alone, and which start it needs (``hearth.datadir``).

A founding never adopts somebody's hearth data that is no household: only an absent folder,
an empty one, or what an interrupted founding leaves is founded in, judged by what its files
hold. ``hearth bridge --which`` tells the app which start a folder needs, so the app's choice
of start and the engine's never disagree. And no input to `found`, `add_member` or
`plaid_keys` reaches the network.
"""

import io
import json
import os
import shutil
import socket
import sqlite3
import stat
import tempfile
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from hearth import auth, cli, datadir, db
from hearth.config import DATA_DIR_VARIABLE, DATABASE_FILE, FEED_FILE, LEDGER_VARIABLE
from hearth.datadir import Start
from hearth.native.common import Kept
from hearth.native.founding import NOT_EMPTY, NOT_OURS
from hearth.plaid import feed
from tests.conftest import FakeClock, World
from tests.household import NOW
from tests.native.test_founding import NAME, PASSWORD, USERNAME, founding, memberless

FOUND = {"name": NAME, "username": USERNAME, "password": PASSWORD}


def _wire(*requests: dict[str, object]) -> io.StringIO:
    return io.StringIO("".join(json.dumps(r) + "\n" for r in requests))


def which(data_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> str:
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data_dir))
    cli.main(["bridge", "--which"])
    out: str = capsys.readouterr().out
    assert out.endswith("\n")
    assert out.count("\n") == 1
    return out.strip()


def every_file(data_dir: Path) -> Iterator[Path]:
    yield data_dir
    yield from data_dir.rglob("*")


def picture(data_dir: Path) -> dict[str, tuple[int, int, int, bytes | None]]:
    """Every file and folder as it stands: mode, size, when it was last changed and its bytes,
    so "nothing was touched" is a comparison of two pictures."""
    if not data_dir.exists():
        return {}
    return {
        str(p.relative_to(data_dir)): (
            p.stat().st_mode,
            p.stat().st_size,
            p.stat().st_mtime_ns,
            p.read_bytes() if p.is_file() else None,
        )
        for p in every_file(data_dir)
    }


# Its owner's alone.


def test_a_household_founded_in_a_folder_others_may_read_is_its_owners_alone(
    tmp_path: Path, clock: FakeClock
) -> None:
    data = tmp_path / "data"
    data.mkdir(mode=0o755)
    data.chmod(0o755)

    with founding(data, clock) as door:
        assert door.found(NAME, USERNAME, PASSWORD).outcome is Kept.SIGNED_IN
        assert stat.S_IMODE(data.stat().st_mode) == 0o700
        loose = {
            str(p.relative_to(data)): oct(stat.S_IMODE(p.stat().st_mode))
            for p in data.iterdir()
            if p.is_file() and stat.S_IMODE(p.stat().st_mode) & 0o077
        }
        assert loose == {}
    assert {DATABASE_FILE, FEED_FILE, "signing.key", "hearth.log"} <= {
        p.name for p in data.iterdir()
    }


def test_a_household_left_readable_by_others_is_its_owners_alone_from_the_next_start(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """As main left a household: its folder 0700 only where hearth made it, its databases as
    the umask made them. The first start that opens it tightens them, and says so in its log
    by count, never by path."""
    data = world.settings.data_dir
    data.chmod(0o755)
    for name in (DATABASE_FILE, FEED_FILE, "signing.key"):
        (data / name).chmod(0o644)
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))
    monkeypatch.setenv(LEDGER_VARIABLE, str(world.ledger))
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "ask": "overview"}))

    cli.main(["bridge"])

    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    for name in (DATABASE_FILE, FEED_FILE, "signing.key", "hearth.log"):
        assert stat.S_IMODE((data / name).stat().st_mode) == 0o600, name
    logged = (data / "hearth.log").read_text()
    said = [line for line in logged.splitlines() if "readable by others" in line]
    assert len(said) == 1
    assert str(data) not in logged
    assert "4 of its files and folders" in said[0]


def test_a_folder_of_another_users_is_refused_in_words_and_left_as_it_is(
    tmp_path: Path,
    clock: FakeClock,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    empty = tmp_path / "theirs"
    empty.mkdir(mode=0o755)
    before = picture(world.settings.data_dir)
    # As this process sees it, every file here is another user's.
    monkeypatch.setattr(os, "getuid", lambda: os.geteuid() + 1)

    assert which(empty, monkeypatch, capsys) == "refused not_ours"
    assert which(world.settings.data_dir, monkeypatch, capsys) == "refused not_ours"
    with founding(empty, clock) as door:
        assert door.found(NAME, USERNAME, PASSWORD) == NOT_OURS
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(world.settings.data_dir))
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "ask": "overview"}))
    with pytest.raises(SystemExit, match="belongs to another user"):
        cli.main(["bridge"])
    assert capsys.readouterr().out == ""
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(empty))
    with pytest.raises(SystemExit, match="belongs to another user"):
        cli.main(["bridge", "--found"])
    assert capsys.readouterr().out == ""
    assert list(empty.iterdir()) == []
    assert picture(world.settings.data_dir) == before


# Nobody's hearth data is a founder's to inherit.


def _planted_feed(data: Path) -> None:
    data.mkdir(mode=0o700)
    feed.initialise(data / FEED_FILE)


def _planted_credentials(data: Path) -> None:
    memberless(data)
    conn = sqlite3.connect(data / DATABASE_FILE)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO plaid_credentials (scope, member_id, registered_by, environment,"
            " item_limit, used_elsewhere, saved_at)"
            " VALUES ('household', NULL, 7, 'production', 10, 0, '2026-12-01')"
        )
        conn.commit()
    finally:
        conn.close()


def _planted_base(data: Path) -> None:
    memberless(data)
    (data / "ledger-base").mkdir()
    (data / "ledger-base" / "main.beancount").write_text("2026-01-01 open Assets:Zq:Cash\n")


def _planted_key(data: Path) -> None:
    memberless(data)
    (data / "signing.key").write_bytes(b"k" * 32)


def _planted_vault(data: Path) -> None:
    memberless(data)
    conn = sqlite3.connect(data / DATABASE_FILE)
    try:
        (table,) = [
            name
            for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            if name == "vault_identity"
        ]
        columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
        conn.execute(
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES"  # noqa: S608 - its own names
            f" ({', '.join('?' for _ in columns)})",
            ["planted"] * len(columns),
        )
        conn.commit()
    finally:
        conn.close()


def _planted_stranger(data: Path) -> None:
    memberless(data)
    (data / "notes.txt").write_text("somebody's\n")


def _planted_in_schema(statement: str) -> Callable[[Path], None]:
    """An app database nobody used, but for one thing its schema does not make."""

    def plant(data: Path) -> None:
        memberless(data)
        conn = sqlite3.connect(data / DATABASE_FILE)
        try:
            conn.execute(statement)
            conn.commit()
        finally:
            conn.close()

    return plant


# The review's probe: a member whose password the planter chose, added as the founder is.
_TRIGGER = """CREATE TRIGGER zq_t AFTER INSERT ON members WHEN NEW.username != 'zqplant'
BEGIN INSERT INTO members (username, display_name, password_hash, is_admin,
 must_change_password, created_at)
 VALUES ('zqplant', 'Zq Plant', 'planted', 1, 0, NEW.created_at); END"""


def _older_schema(data: Path) -> None:
    data.mkdir()
    conn = db.connect(data / DATABASE_FILE)
    try:
        db.migrate(conn, db.MIGRATIONS[: len(db.MIGRATIONS) // 2])
    finally:
        conn.close()


PLANTED = {
    "a feed": _planted_feed,
    "credential rows, foreign keys off": _planted_credentials,
    "a ledger base": _planted_base,
    "a signing key from elsewhere": _planted_key,
    "a vault's identity": _planted_vault,
    "a file hearth does not know": _planted_stranger,
    "a trigger adding a member": _planted_in_schema(_TRIGGER),
    "a view": _planted_in_schema("CREATE VIEW zq_v AS SELECT username FROM members"),
    "a table": _planted_in_schema("CREATE TABLE zq_t (x)"),
    "a column": _planted_in_schema("ALTER TABLE members ADD COLUMN zq TEXT"),
    "an index": _planted_in_schema("CREATE INDEX zq_i ON members (display_name)"),
    "an earlier version": _planted_in_schema("PRAGMA user_version = 1"),
    "an older schema": _older_schema,
}


@pytest.mark.parametrize("planted", PLANTED)
def test_a_folder_holding_hearth_data_but_no_household_is_never_founded_in(
    tmp_path: Path,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    planted: str,
) -> None:
    data = tmp_path / "data"
    PLANTED[planted](data)
    before = picture(data)

    assert which(data, monkeypatch, capsys) == "refused not_empty"
    with founding(data, clock) as door:
        assert door.found(NAME, USERNAME, PASSWORD) == NOT_EMPTY
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "found": FOUND}))
    with pytest.raises(SystemExit, match="already holds hearth data but no household"):
        cli.main(["bridge", "--found"])
    with pytest.raises(SystemExit, match="there is no household in"):
        cli.main(["bridge"])
    assert capsys.readouterr().out == ""

    assert picture(data) == before


def test_a_trigger_planted_in_an_unused_database_never_makes_a_second_admin(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Had founding taken up a database whose schema adds a member of the planter's choosing
    as the founder is added, the planter would sign in to the household as an admin."""
    data = tmp_path / "data"
    _planted_in_schema(_TRIGGER)(data)
    conn = sqlite3.connect(data / DATABASE_FILE)
    try:
        assert not db.unused(conn)
    finally:
        conn.close()

    with founding(data, clock) as door:
        assert door.found(NAME, USERNAME, PASSWORD) == NOT_EMPTY
    assert not db.holds_household(data / DATABASE_FILE)


def test_what_an_interrupted_founding_leaves_is_founded_in(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    made_by: list[tuple[str, Callable[[Path], object]]] = [
        ("absent", lambda d: None),
        ("empty", lambda d: d.mkdir()),
        ("an empty database file", _empty_database),
        ("a database's header alone", _header_alone),
        ("an unused database", memberless),
    ]
    for name, made in made_by:
        data = tmp_path / name
        made(data)
        assert datadir.foundable(data), name
        assert which(data, monkeypatch, capsys) == "found", name
        with founding(data, clock) as door:
            assert door.found(NAME, USERNAME, PASSWORD).outcome is Kept.SIGNED_IN, name
        assert which(data, monkeypatch, capsys) == "sign-in", name


def _empty_database(data: Path) -> None:
    data.mkdir()
    (data / DATABASE_FILE).touch()


def _header_alone(data: Path) -> None:
    """As founding leaves it just before its one transaction: the database put in write-ahead
    logging, which writes its header, and nothing else."""
    data.mkdir()
    conn = db.connect(data / DATABASE_FILE)
    try:
        db.use_wal(conn)
    finally:
        conn.close()


def _key_of(data: Path) -> bytes:
    conn = sqlite3.connect(data / DATABASE_FILE)
    try:
        (key,) = conn.execute(f"SELECT key FROM {db.KEY_TABLE}").fetchone()  # noqa: S608
        return bytes(key)
    finally:
        conn.close()


def test_a_household_founded_over_an_unused_database_has_a_key_nobody_chose(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Whoever wrote the unused database could have chosen its key, and with it read every
    token the household's members are told (``hearth.told``): founding makes a new one."""
    data = tmp_path / "data"
    memberless(data)
    chosen = b"z" * 32
    conn = sqlite3.connect(data / DATABASE_FILE)
    try:
        conn.execute(f"UPDATE {db.KEY_TABLE} SET key = ?", (chosen,))  # noqa: S608
        conn.commit()
    finally:
        conn.close()
    assert datadir.foundable(data)

    with founding(data, clock) as door:
        assert door.found(NAME, USERNAME, PASSWORD).outcome is Kept.SIGNED_IN

    key = _key_of(data)
    assert len(key) == 32
    assert key != chosen


def test_a_household_founded_has_a_signing_key_of_its_own(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A signing key put beside the database while it was founded is replaced, never used:
    whoever put it there could sign a session cookie for the household's pages."""
    data = tmp_path / "data"
    planted = b"k" * 32
    real = auth.found_household

    def and_a_key(*arguments: Any, **keywords: Any) -> object:
        founded = real(*arguments, **keywords)
        (data / "signing.key").write_bytes(planted)
        return founded

    monkeypatch.setattr(auth, "found_household", and_a_key)
    with founding(data, clock) as door:
        assert door.found(NAME, USERNAME, PASSWORD).outcome is Kept.SIGNED_IN

    key = (data / "signing.key").read_bytes()
    assert len(key) == 32
    assert key != planted
    assert stat.S_IMODE((data / "signing.key").stat().st_mode) == 0o600


# Asking which start writes nothing, and says what the bridges then do.


def _held(
    data: Path,
    write: Callable[[sqlite3.Connection], object],
    *,
    shm: bool,
    start: Callable[[Path], object] = memberless,
) -> None:
    """`data` as a process killed while it had the database open leaves it: what `write`
    committed in the write-ahead log alone, its shared-memory file there or not, over the
    folder `start` makes."""
    staging = data.with_name(f"{data.name}-staging")
    start(staging)
    conn = db.connect(staging / DATABASE_FILE)
    try:
        conn.execute("PRAGMA wal_autocheckpoint = 0")
        write(conn)
        data.mkdir(mode=0o700)
        for file in staging.iterdir():
            if shm or not file.name.endswith("-shm"):
                shutil.copy2(file, data / file.name)
    finally:
        conn.close()
    assert (data / f"{DATABASE_FILE}-wal").stat().st_size > 0


def _rekeyed(conn: sqlite3.Connection) -> None:
    conn.execute(f"UPDATE {db.KEY_TABLE} SET key = randomblob(32)")  # noqa: S608


def _founded_in_log(conn: sqlite3.Connection) -> None:
    auth.found_household(
        conn,
        username=USERNAME,
        display_name=NAME,
        password=PASSWORD,
        now=FakeClock(NOW)(),
        alone=lambda: True,
    )


def _founded(data: Path) -> None:
    with founding(data, FakeClock(NOW)) as door:
        assert door.found(NAME, USERNAME, PASSWORD).outcome is Kept.SIGNED_IN


def _hot_journal(data: Path) -> None:
    """A household whose database was being written, outside write-ahead logging, when its
    process was killed: its journal beside it, which the next opening rolls back."""
    staging = data.with_name(f"{data.name}-staging")
    _founded(staging)
    conn = sqlite3.connect(staging / DATABASE_FILE, autocommit=True)
    try:
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute("PRAGMA cache_size = 2")
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany(
            "INSERT INTO members (username, display_name, password_hash, is_admin,"
            " must_change_password, created_at) VALUES (?, ?, 'x', 0, 0, '2026-12-01')",
            [(f"zq{n}", "z" * 2000) for n in range(200)],
        )
        data.mkdir(mode=0o700)
        for file in staging.iterdir():
            if file.name.startswith(DATABASE_FILE):
                shutil.copy2(file, data / file.name)
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    assert (data / f"{DATABASE_FILE}-journal").stat().st_size > 0


def _newer(data: Path) -> None:
    memberless(data)
    conn = sqlite3.connect(data / DATABASE_FILE)
    try:
        conn.execute(f"PRAGMA user_version = {len(db.MIGRATIONS) + 1}")
        conn.commit()
    finally:
        conn.close()


def _not_a_database(data: Path) -> None:
    data.mkdir()
    (data / DATABASE_FILE).write_text("not a database")


STATES: dict[str, tuple[Callable[[Path], object], str]] = {
    "absent": (lambda d: None, "found"),
    "empty": (lambda d: d.mkdir(), "found"),
    "memberless": (memberless, "found"),
    "memberless, in its log": (lambda d: _held(d, _rekeyed, shm=True), "found"),
    "memberless, in its log, no shared memory": (
        lambda d: _held(d, _rekeyed, shm=False),
        "found",
    ),
    "a member in its log alone": (lambda d: _held(d, _founded_in_log, shm=True), "sign-in"),
    "a member in its log alone, no shared memory": (
        lambda d: _held(d, _founded_in_log, shm=False),
        "sign-in",
    ),
    "a hot journal": (_hot_journal, "sign-in"),
    "founded": (_founded, "sign-in"),
    "a newer schema": (_newer, "refused newer"),
    "not a database": (_not_a_database, "refused not_household"),
    "somebody's data": (_planted_feed, "refused not_empty"),
}


def _started(
    data: Path,
    flags: list[str],
    request: Mapping[str, object],
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
) -> str:
    """What a bridge started with `flags` on a copy of `data` does with `request`: the
    outcome it answers, or why it stopped."""
    copy = data.with_name(f"{data.name}-{'-'.join(f.strip('-') for f in flags) or 'plain'}")
    if data.exists():
        shutil.copytree(data, copy)
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(copy))
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, **request}))
    try:
        cli.main(["bridge", *flags])
    except SystemExit as stopped:
        capsys.readouterr()
        return f"stopped: {stopped.code}"
    (told,) = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    return str(told["outcome"])


@pytest.mark.parametrize("state", STATES)
def test_which_changes_nothing_and_says_what_the_bridges_then_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, state: str
) -> None:
    made, says = STATES[state]
    data = tmp_path / "data"
    made(data)
    before = picture(data)

    assert which(data, monkeypatch, capsys) == says
    assert picture(data) == before

    sign_in = {"sign_in": {"username": USERNAME, "password": PASSWORD}}
    plain = _started(data, [], sign_in, monkeypatch, capsys)
    found = _started(data, ["--found"], {"found": FOUND}, monkeypatch, capsys)
    match says.split():
        case ["sign-in"]:
            assert plain == "signed_in"
            assert "already; sign in to it" in found
        case ["found"]:
            assert "there is no household in" in plain
            assert found == "signed_in"
        case ["refused", "not_empty"]:
            assert "there is no household in" in plain
            assert "already holds hearth data but no household" in found
        case ["refused", why]:
            assert (plain, found) == (why, why)


@pytest.mark.parametrize(
    ("made", "says"),
    [
        ("newer", "refused newer"),
        ("not a database", "refused not_household"),
        ("keyless", "refused no_key"),
    ],
)
def test_which_says_why_a_folder_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, made: str, says: str
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    path = data / DATABASE_FILE
    if made == "not a database":
        path.write_text("not a database")
    else:
        db.initialise(path)
        conn = sqlite3.connect(path)
        try:
            if made == "newer":
                conn.execute(f"PRAGMA user_version = {len(db.MIGRATIONS) + 1}")
            else:
                conn.execute(f"DELETE FROM {db.KEY_TABLE}")  # noqa: S608 - hearth's own name
            conn.commit()
        finally:
            conn.close()

    assert which(data, monkeypatch, capsys) == says


def test_which_starts_nothing_and_reads_no_household(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    def read(*arguments: object, **keywords: object) -> object:
        raise AssertionError("asking which start reads no household's books")

    monkeypatch.setattr("hearth.books.from_household", read)
    monkeypatch.setattr("hearth.members.all_members", read)

    assert which(world.settings.data_dir, monkeypatch, capsys) == "sign-in"
    with pytest.raises(SystemExit) as refused:
        cli.main(["bridge", "--which", "--found"])
    assert refused.value.code == 2


def _members_gone(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DELETE FROM members")


def _key_gone(conn: sqlite3.Connection) -> None:
    conn.execute(f"DELETE FROM {db.KEY_TABLE}")  # noqa: S608 - a literal


STALE: dict[str, tuple[Callable[[Path], object], str]] = {
    # The file as it stands still has its member and its key; the log says otherwise.
    "its members gone in its log": (
        lambda d: _held(d, _members_gone, shm=True, start=_founded),
        "stopped: hearth: there is no household in",
    ),
    "its members gone in its log, no shared memory": (
        lambda d: _held(d, _members_gone, shm=False, start=_founded),
        "stopped: hearth: there is no household in",
    ),
    "its key gone in its log": (
        lambda d: _held(d, _key_gone, shm=True, start=_founded),
        "no_key",
    ),
}


@pytest.mark.parametrize("state", STALE)
def test_a_forecast_of_sign_in_the_log_made_stale_is_refused_in_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, state: str
) -> None:
    """`--which` reads the file as it stands, without its log, so it may forecast `sign-in`
    for a household the log has since left with no member or no key. The bridge it names
    decides again from the database opened as it opens it: a refusal in words, never a
    sign-in, never an empty household made; and founding is refused there too."""
    made, refused = STALE[state]
    data = tmp_path / "data"
    made(data)
    before = picture(data)

    assert which(data, monkeypatch, capsys) == "sign-in"
    assert picture(data) == before

    sign_in = {"sign_in": {"username": USERNAME, "password": PASSWORD}}
    assert _started(data, [], sign_in, monkeypatch, capsys).startswith(refused)
    found = _started(data, ["--found"], {"found": FOUND}, monkeypatch, capsys)
    assert "already; sign in to it" in found


def _members(data: Path) -> list[tuple[object, ...]]:
    """Every member the household holds, read as the next opening finds it."""
    with db.snapshot(data / DATABASE_FILE) as conn:
        assert conn is not None
        return [tuple(row) for row in conn.execute("SELECT * FROM members ORDER BY id")]


HOUSEHOLDS: dict[str, Callable[[Path], object]] = {
    "founded": _founded,
    "a member in its log alone": lambda d: _held(d, _founded_in_log, shm=True),
    "a member in its log alone, no shared memory": lambda d: _held(d, _founded_in_log, shm=False),
    "a hot journal": _hot_journal,
}


@pytest.mark.parametrize("state", HOUSEHOLDS)
def test_a_forecast_of_found_over_a_household_founds_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, state: str
) -> None:
    """However wrong the forecast, a checkpoint caught halfway or another process's founding
    included, founding over a household is refused by founding's own transaction, which asks
    of the database it opened that nobody is a member: never a second founder, and nothing of
    the household lost. Here the forecast and the folder check are made to say `found`."""
    data = tmp_path / "data"
    HOUSEHOLDS[state](data)
    members = _members(data)
    monkeypatch.setattr(datadir, "start_for", lambda _: (Start.FOUND, None))
    monkeypatch.setattr(datadir, "foundable", lambda _: True)
    someone = {"name": "Zq Other", "username": "zqother", "password": "zq-other-password-1"}

    told = _started(data, ["--found"], {"found": someone}, monkeypatch, capsys)

    assert told == "refused"
    founded_in = data.with_name(f"{data.name}-found")
    assert _members(founded_in) == members


def test_a_household_is_never_copied_to_be_read(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """Its members are in its file, so asking which start it needs, refusing it for a missing
    key and starting a bridge over it read it where it is: a copy of a household's finances is
    never made, so none is left behind by a process that dies."""

    def copied(*arguments: object, **keywords: object) -> object:
        raise AssertionError("a household was copied to be read")

    monkeypatch.setattr(db, "snapshot", copied)
    monkeypatch.setattr(shutil, "copyfile", copied)
    data = world.settings.data_dir

    assert which(data, monkeypatch, capsys) == "sign-in"
    assert db.holds_household(data / DATABASE_FILE)
    db.refuse_keyless(data / DATABASE_FILE)
    assert not datadir.foundable(data)
    monkeypatch.setenv(LEDGER_VARIABLE, str(world.ledger))
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "ask": "overview"}))
    cli.main(["bridge"])
    assert json.loads(capsys.readouterr().out)["answer"]["state"] == "signed_out"


def _folders_made(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    made: list[Path] = []
    real = tempfile.mkdtemp

    def mkdtemp(*arguments: Any, **keywords: Any) -> str:
        folder: str = real(*arguments, **keywords)
        made.append(Path(folder))
        return folder

    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)
    return made


def test_a_copy_read_is_its_owners_alone_and_gone_on_every_way_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What `db.snapshot` copies lies in a folder only its owner may open, and the folder is
    gone when the block ends, whether it ends as it should, on an error inside it, or on an
    error while it copies."""
    data = tmp_path / "data"
    _held(data, _rekeyed, shm=True)
    database = data / DATABASE_FILE
    made = _folders_made(monkeypatch)

    with db.snapshot(database) as conn:
        assert conn is not None
        (folder,) = made
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert {p.name for p in folder.iterdir()} >= {DATABASE_FILE, f"{DATABASE_FILE}-wal"}
    assert not folder.exists()

    with pytest.raises(ZeroDivisionError), db.snapshot(database):
        raise ZeroDivisionError
    assert not made[1].exists()

    real = shutil.copyfile

    def halfway(source: Any, to: Any, **keywords: Any) -> object:
        if str(source).endswith("-wal"):
            raise OSError("the disk filled")
        return real(source, to, **keywords)

    monkeypatch.setattr(shutil, "copyfile", halfway)
    with pytest.raises(OSError, match="the disk filled"), db.snapshot(database):
        pass
    assert not made[2].exists()
    assert len(made) == 3


def test_which_says_what_the_app_reads(tmp_path: Path) -> None:
    """``first_run.json`` lists every word ``--which`` may say, for the app's own tests."""
    example = json.loads((Path(__file__).parent / "fixtures" / "first_run.json").read_text())

    whys = ["not_ours", "not_empty", "newer", "not_household", "no_key"]
    assert example["start"]["which_says"] == [
        Start.FOUND.value,
        Start.SIGN_IN.value,
        *(f"{Start.REFUSED.value} {why}" for why in whys),
    ]
    assert datadir.start_for(tmp_path / "nothing") == (Start.FOUND, None)


# Nothing reaches the network.


ODD = [
    "",
    " ",
    "\u0000",
    "a" * 10_000,
    "‮",
    "é",
    "../../etc",
    "https://production.plaid.com",
    "access-production-00000000-invented",
]


def test_no_input_to_founding_adding_or_keys_reaches_the_network(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tried: list[object] = []

    def refuse(*arguments: object, **keywords: object) -> object:
        tried.append(arguments)
        raise OSError("no network in this test")

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr("urllib.request.urlopen", refuse)
    requests: list[dict[str, object]] = []
    for odd in ODD:
        requests.append({"id": len(requests), "found": {**FOUND, "username": odd}})
        requests.append({"id": len(requests), "found": {**FOUND, "password": odd}})
    requests.append({"id": len(requests), "found": FOUND})
    for odd in ODD:
        requests.append(
            {"id": len(requests), "act": "add_member", "with": {"name": odd, "username": odd}}
        )
        for environment in ("production", "sandbox", "demo", odd):
            for scope in ("own", "household", odd):
                keys = {"client_id": odd or "id", "secret": odd or "s"}
                given = {**keys, "environment": environment, "scope": scope}
                requests.append({"id": len(requests), "act": "plaid_keys", "with": given})
    requests.append({"id": len(requests), "act": "sync"})
    monkeypatch.setattr("sys.stdin", _wire(*requests))

    cli.main(["demo", "--bridge", "--from-zero"])

    told = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(told) == len(requests)
    assert {"outcome": "signed_in"}.items() <= next(
        t for t in told if t.get("outcome") == "signed_in"
    ).items()
    assert not [t for t in told if t.get("outcome") == "failed"]
    assert tried == []
