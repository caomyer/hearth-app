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
import socket
import sqlite3
import stat
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from hearth import cli, datadir, db
from hearth.config import DATA_DIR_VARIABLE, DATABASE_FILE, FEED_FILE, LEDGER_VARIABLE
from hearth.datadir import Start
from hearth.native.common import Kept
from hearth.native.founding import NOT_EMPTY, NOT_OURS
from hearth.plaid import feed
from tests.conftest import FakeClock, World
from tests.native.test_founding import NAME, PASSWORD, USERNAME, founding, interrupted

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


def picture(data_dir: Path) -> dict[str, tuple[int, int, bytes | None]]:
    """Every file and folder as it stands: mode, size and bytes, so "nothing was touched" is
    a comparison of two pictures."""
    return {
        str(p.relative_to(data_dir)): (
            p.stat().st_mode,
            p.stat().st_size,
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
    interrupted(data)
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
    interrupted(data)
    (data / "ledger-base").mkdir()
    (data / "ledger-base" / "main.beancount").write_text("2026-01-01 open Assets:Zq:Cash\n")


def _planted_key(data: Path) -> None:
    interrupted(data)
    (data / "signing.key").write_bytes(b"k" * 32)


def _planted_vault(data: Path) -> None:
    interrupted(data)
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
    interrupted(data)
    (data / "notes.txt").write_text("somebody's\n")


PLANTED = {
    "a feed": _planted_feed,
    "credential rows, foreign keys off": _planted_credentials,
    "a ledger base": _planted_base,
    "a signing key from elsewhere": _planted_key,
    "a vault's identity": _planted_vault,
    "a file hearth does not know": _planted_stranger,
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


def test_what_an_interrupted_founding_leaves_is_founded_in(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    made_by: list[tuple[str, Callable[[Path], object]]] = [
        ("absent", lambda d: None),
        ("empty", lambda d: d.mkdir()),
        ("an empty database file", _empty_database),
        ("a whole schema", interrupted),
        ("half a schema", _half_a_schema),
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


def _half_a_schema(data: Path) -> None:
    data.mkdir()
    conn = db.connect(data / DATABASE_FILE)
    try:
        db.migrate(conn, db.MIGRATIONS[: len(db.MIGRATIONS) // 2])
    finally:
        conn.close()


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
