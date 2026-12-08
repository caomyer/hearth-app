"""Founding a household from the Mac app, over the bridge's own wire (``hearth.native.founding``).

A bridge started ``--found`` where no household is says nothing and writes nothing until the
app sends `found`; founding is one transaction, so a founding stopped at any write leaves what
the next start takes up; of two founding at once exactly one founds; and the founder signs in
everywhere a member does, with the password they chose, which nothing keeps, logs or tells.
"""

import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from hearth import audit, auth, books, cli, datadir, db, demo, members
from hearth.app import create_app
from hearth.audit import EventKind
from hearth.config import (
    DATA_DIR_VARIABLE,
    DATABASE_FILE,
    LEDGER_VARIABLE,
    Settings,
    new_signing_key,
)
from hearth.datadir import Start
from hearth.disclosure import may_learn, rulings_in
from hearth.native import doorway as asks
from hearth.native import founding as founding_module
from hearth.native import stdio
from hearth.native.bridge import ACTIONS, SIGNED_OUT, Acted, Bridge, Outcome
from hearth.native.common import HOUSEHOLD, Kept, Settled
from hearth.native.founding import FOUND_REFUSALS, Founder
from hearth.plaid.credentials import HOUSEHOLD as HOUSEHOLD_PLAID
from hearth.plaid.registry import Registry
from hearth.plaid.setup import PlaidSetup
from tests.conftest import FakeClock, World, password_of

FIXTURES = Path(__file__).parent / "fixtures"

NAME = "Avery Quill"
USERNAME = "avery"
PASSWORD = "an invented passphrase"


def opener(
    clock: FakeClock, running: ExitStack, plaid: PlaidSetup | None = None
) -> Callable[[Settings], Bridge]:
    """A bridge over a household as ``hearth bridge`` opens one, its parts stopped with
    `running`."""
    return lambda settings: cli._open_bridge(
        settings,
        cli._establish(settings),
        plaid or PlaidSetup(),
        clock,
        running,
    )


@contextmanager
def founding(data_dir: Path, clock: FakeClock) -> Iterator[Founder]:
    """A founding bridge over `data_dir`, as ``hearth bridge --found`` starts one."""
    with ExitStack() as running:
        yield Founder(
            data_dir, lambda: Settings.in_directory(data_dir), opener(clock, running), clock
        )


def memberless(data_dir: Path) -> None:
    """A folder holding an app database nobody has used and nothing else: this hearth's whole
    schema, its key and no member, as any start that opens a database leaves one before anybody
    is added to it."""
    data_dir.mkdir(mode=0o700)
    db.initialise(data_dir / DATABASE_FILE)


def member_count(data_dir: Path) -> int:
    conn = db.connect(data_dir / DATABASE_FILE)
    try:
        return len(members.all_members(conn))
    finally:
        conn.close()


def recompute(data_dir: Path, clock: FakeClock) -> books.Status:
    settings = Settings.in_directory(data_dir)
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)
    return keeper.status


def test_before_founding_nothing_is_told_and_nothing_is_written(
    tmp_path: Path, clock: FakeClock
) -> None:
    data = tmp_path / "nothing-yet"
    with founding(data, clock) as door:
        for ask in [*asks.SCREENS, "nothing-here", ""]:
            assert door.answer(ask) == SIGNED_OUT
            assert door.answer(ask, {"id": "x"}) == SIGNED_OUT
        for action in [*ACTIONS, "nothing-here"]:
            assert door.act(action, {}) is Acted.SIGNED_OUT
        # Nobody is a member, so nobody signs in, and nothing is counted anywhere.
        assert door.sign_in(USERNAME, PASSWORD) is Outcome.REJECTED
        assert door.sign_out() is Outcome.SIGNED_OUT

    assert not data.exists()


@pytest.mark.parametrize(
    ("name", "username", "password", "why"),
    [
        (NAME, "a", PASSWORD, "username"),
        (NAME, "9lives", PASSWORD, "username"),
        ("   ", USERNAME, PASSWORD, "name"),
        ("N" * 65, USERNAME, PASSWORD, "name"),
        (NAME, USERNAME, "short", "password"),
        (NAME, USERNAME, "p" * 257, "password"),
    ],
)
def test_a_founding_the_rules_refuse_says_why_in_words_and_writes_nothing(
    tmp_path: Path, clock: FakeClock, name: str, username: str, password: str, why: str
) -> None:
    data = tmp_path / "data"
    with founding(data, clock) as door:
        told = door.found(name, username, password)

        assert told.outcome is Kept.REFUSED
        assert told.refused is not None
        assert told.refused[0] == why
        assert password not in json.dumps(told.wire())
        assert door.answer("overview") == SIGNED_OUT
    assert not data.exists()


def test_the_founder_is_an_admin_signed_in_with_the_password_they_chose(
    tmp_path: Path, clock: FakeClock
) -> None:
    data = tmp_path / "data"
    with founding(data, clock) as door:
        assert door.found(NAME, " Avery ", PASSWORD) == Settled(Kept.SIGNED_IN)
        setup = door.answer("setup")

    assert setup["state"] == "ready"
    assert setup["you"] == {"username": USERNAME, "name": NAME, "hue": 1, "admin": True}
    assert setup["others"] == []
    assert data.stat().st_mode & 0o777 == 0o700
    conn = db.connect(data / DATABASE_FILE)
    try:
        (founder,) = members.all_members(conn)
        events = audit.all_events(conn)
    finally:
        conn.close()
    assert founder.username == USERNAME
    assert founder.is_admin
    # Chosen, not a one-time password to change in the pages first.
    assert not founder.must_change_password
    told = [(e.kind, e.actor_id, e.detail) for e in events]
    assert (EventKind.MEMBER_CREATED, None, "as an admin") in told
    assert (EventKind.SIGNED_IN, founder.id, "") in told


def test_a_second_founding_is_refused_in_words_and_changes_nothing(
    tmp_path: Path, clock: FakeClock
) -> None:
    data = tmp_path / "data"
    with founding(data, clock) as door:
        door.found(NAME, USERNAME, PASSWORD)
        assert door.found("Blake Fenn", "blake", "blake's invented passphrase") == HOUSEHOLD
        # Signed out, the same: founding never asks who is asking.
        door.sign_out()
        assert door.found("Blake Fenn", "blake", "blake's invented passphrase") == HOUSEHOLD

    assert member_count(data) == 1


def test_a_bridge_over_a_household_refuses_to_found_one_whoever_asks(world: World) -> None:
    door = Bridge(world.settings, world.bookkeeper, world.clock)
    before = member_count(world.settings.data_dir)

    assert door.found(NAME, "dana", PASSWORD) == HOUSEHOLD
    door.sign_in("blake", password_of("blake"))
    assert door.found(NAME, "dana", PASSWORD) == HOUSEHOLD

    assert member_count(world.settings.data_dir) == before


def test_a_founding_bridge_that_lost_the_race_is_a_bridge_over_the_winners_household(
    tmp_path: Path, clock: FakeClock
) -> None:
    data = tmp_path / "data"
    with founding(data, clock) as late, founding(data, clock) as first:
        assert first.found(NAME, USERNAME, PASSWORD) == Settled(Kept.SIGNED_IN)

        assert late.found("Blake Fenn", "blake", "blake's invented passphrase") == HOUSEHOLD
        assert late.sign_in(USERNAME, PASSWORD) is Outcome.SIGNED_IN
        assert late.answer("setup")["state"] == "ready"
    assert member_count(data) == 1


def test_a_household_that_is_founded_and_nothing_more_is_computed_without_fail(
    tmp_path: Path, clock: FakeClock
) -> None:
    """No accounts, no keys, no ledger, and before that no member at all: a recompute holds."""
    data = tmp_path / "data"
    memberless(data)
    nobody = tmp_path / "nobody"
    shutil.copytree(data, nobody)
    assert recompute(nobody, clock).failure is None
    with founding(data, clock) as door:
        assert door.found(NAME, USERNAME, PASSWORD) == Settled(Kept.SIGNED_IN)

    status = recompute(data, clock)
    assert status.failure is None
    assert status.books is not None


def test_the_founder_signs_in_everywhere_a_member_does(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The household the app founded is any household: its founder signs in to the pages and
    to a bridge with the password they chose, and ``hearth add-member`` adds to it."""
    data = tmp_path / "data"
    with founding(data, clock) as door:
        door.found(NAME, USERNAME, PASSWORD)
    settings = Settings.in_directory(data)

    with ExitStack() as running:
        bridge = opener(clock, running)(settings)
        assert bridge.sign_in(USERNAME, PASSWORD) is Outcome.SIGNED_IN
        assert bridge.answer("setup")["you"] == {
            "username": USERNAME,
            "name": NAME,
            "hue": 1,
            "admin": True,
        }

    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    pages = TestClient(create_app(settings, keeper, clock), follow_redirects=False)
    signed = pages.post("/sign-in", data={"username": USERNAME, "password": PASSWORD})
    assert signed.status_code == 303
    assert signed.headers["location"] != "/settings/password"

    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))
    cli.main(["add-member", "blake", "--name", "Blake Fenn"])
    assert member_count(data) == 2


def _environment(data_dir: Path) -> dict[str, str]:
    found = {k: v for k, v in os.environ.items() if k != LEDGER_VARIABLE}
    found[DATA_DIR_VARIABLE] = str(data_dir)
    return found


def _hearth() -> str:
    return str(Path(sys.executable).parent / "hearth")


def test_the_loser_of_a_founding_race_is_told_a_household_is_here_whenever_it_looks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: FakeClock
) -> None:
    """Two founders, one folder. The winner has founded, its member in the log alone, and is
    closing its database, which writes the log back into the file and empties it: exactly as
    the loser copies the folder to read it. A copy taken halfway holds the file from before and
    no log, so the loser would read a database with no member in a folder that is not empty,
    and be told the folder holds somebody's data. It is told a household is here, always: the
    copy is made again until no file changed while it was made (``db.snapshot``)."""
    data = tmp_path / "data"
    data.mkdir(mode=0o700)
    db.create_private(data / DATABASE_FILE)
    winner = db.connect(data / DATABASE_FILE)
    try:
        db.use_wal(winner)
        winner.execute("PRAGMA wal_autocheckpoint = 0")
        auth.found_household(
            winner,
            username=USERNAME,
            display_name=NAME,
            password=PASSWORD,
            now=clock(),
            alone=lambda: True,
        )
        new_signing_key(data)
        copies = 0
        copy = shutil.copyfile

        def written_back_as_it_is_read(source: Path, target: Path) -> object:
            nonlocal copies
            done = copy(source, target)
            if Path(source).name == DATABASE_FILE:
                copies += 1
                if copies == 2:
                    # Asked whether a household is here, after the folder was found not to be
                    # one a founder may take up: the winner writes its log back just then.
                    winner.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            return done

        monkeypatch.setattr(shutil, "copyfile", written_back_as_it_is_read)

        with founding(data, clock) as loser:
            told = loser.found("Blake Quill", "blake", password_of("blake"))
    finally:
        winner.close()

    assert told == HOUSEHOLD
    assert copies > 2
    assert member_count(data) == 1


@pytest.fixture
def ghost_log(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every listing of a folder names the database's log, which is gone by the time it is
    looked at: as a founder closing its database removes it, between one process listing the
    folder and looking at what it listed."""
    listed = Path.iterdir

    def iterdir(self: Path) -> Iterator[Path]:
        yield from listed(self)
        if (self / DATABASE_FILE).exists() and not (self / f"{DATABASE_FILE}-wal").exists():
            yield self / f"{DATABASE_FILE}-wal"

    monkeypatch.setattr(Path, "iterdir", iterdir)


@pytest.mark.usefixtures("ghost_log")
def test_a_log_removed_while_the_folder_is_looked_at_is_nothing_in_the_way(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A founder racing another sees the other's log come and go. What is gone is not in the
    folder: never read as somebody's data, so the loser is never told the folder holds any."""
    data = tmp_path / "data"
    data.mkdir(mode=0o700)
    db.create_private(data / DATABASE_FILE)
    assert datadir.alone(data)
    assert datadir.foundable(data)

    with founding(data, clock) as door:
        assert door.found(NAME, USERNAME, PASSWORD).outcome is Kept.SIGNED_IN
    assert member_count(data) == 1


def test_a_file_sqlite_removes_while_the_folder_is_tightened_is_passed_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process's last connection closing removes the log and shared memory just as
    this one makes the folder private: nothing is left of them to tighten, and nothing fails."""
    data = tmp_path / "data"
    data.mkdir(mode=0o700)
    log = data / f"{DATABASE_FILE}-wal"
    log.write_bytes(b"")
    log.chmod(0o644)
    tighten = datadir._tighten

    def removed_first(path: Path, mode: int) -> int:
        if path == log:
            path.unlink()
        return tighten(path, mode)

    monkeypatch.setattr(datadir, "_tighten", removed_first)

    assert datadir.keep_private(data) == 0
    assert not log.exists()


def test_two_bridges_founding_one_folder_at_once_leave_exactly_one_household(
    tmp_path: Path,
) -> None:
    data = tmp_path / "data"
    bridges = [
        subprocess.Popen(  # noqa: S603 - hearth's own engine, as the app starts it
            [_hearth(), "bridge", "--found"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env=_environment(data),
        )
        for _ in range(2)
    ]
    try:
        for bridge in bridges:
            assert bridge.stdin is not None
            assert bridge.stdout is not None
            # Each has started, past the check that no household is there.
            bridge.stdin.write('{"id": 1, "ask": "setup"}\n')
            bridge.stdin.flush()
            assert json.loads(bridge.stdout.readline())["answer"] == SIGNED_OUT
        who = ["avery", "blake"]
        for bridge, username in zip(bridges, who, strict=True):
            assert bridge.stdin is not None
            found = {"name": username.title(), "username": username}
            found["password"] = password_of(username)
            request = {"id": 2, "found": found}
            bridge.stdin.write(json.dumps(request) + "\n")
            bridge.stdin.flush()
        told = []
        for bridge in bridges:
            assert bridge.stdout is not None
            told.append(json.loads(bridge.stdout.readline()))
    finally:
        for bridge in bridges:
            assert bridge.stdin is not None
            bridge.stdin.close()
            bridge.wait(timeout=60)
            assert bridge.stdout is not None
            bridge.stdout.close()

    outcomes = sorted(t["outcome"] for t in told)
    assert outcomes == ["refused", "signed_in"], told
    (lost,) = [t for t in told if t["outcome"] == "refused"]
    assert lost["refused"]["why"] == "household"
    (won,) = [u for u, t in zip(who, told, strict=True) if t["outcome"] == "signed_in"]
    conn = db.connect(data / DATABASE_FILE)
    try:
        assert [m.username for m in members.all_members(conn)] == [won]
    finally:
        conn.close()


def _copy(data_dir: Path, to: Path) -> None:
    to.mkdir(parents=True)
    if data_dir.is_dir():
        for file in data_dir.iterdir():
            if file.is_file():
                shutil.copy2(file, to / file.name)


def test_a_founding_stopped_at_any_write_leaves_what_the_next_start_takes_up(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The data directory is copied as it stands before every statement founding sends to
    either database, which is what a process killed there leaves: committed transactions whole,
    one under way not at all. Each is then started again as the app would start it: where it
    holds a household, a bridge the founder signs in to; where not, a founding bridge, which
    founds it. Either way it ends with one member, the founder, and books computed from it."""
    data = tmp_path / "data"
    stops = tmp_path / "stops"
    taken: list[Path] = []
    founder_thread = threading.get_ident()
    real = sqlite3.connect

    def stopped_here(_statement: str) -> None:
        if threading.get_ident() == founder_thread:
            to = stops / f"{len(taken):04d}"
            _copy(data, to)
            taken.append(to)

    def connect(*arguments: object, **keywords: object) -> sqlite3.Connection:
        conn: sqlite3.Connection = real(*arguments, **keywords)  # type: ignore[call-overload]
        conn.set_trace_callback(stopped_here)
        return conn

    real_key = new_signing_key

    def stopped_at_key(data_dir: Path) -> None:
        # The one write after the founding transaction that is no statement: a stop there too.
        stopped_here("signing key")
        real_key(data_dir)

    monkeypatch.setattr(founding_module, "new_signing_key", stopped_at_key)
    _copy(data, stops / "before")
    monkeypatch.setattr(sqlite3, "connect", connect)
    with founding(data, clock) as door:
        assert door.found(NAME, USERNAME, PASSWORD) == Settled(Kept.SIGNED_IN)
    monkeypatch.setattr(sqlite3, "connect", real)
    monkeypatch.setattr(founding_module, "new_signing_key", real_key)
    _copy(data, stops / "after")
    every = [stops / "before", *taken, stops / "after"]
    assert len(every) > 100, "founding sends more statements than this; the hook missed them"

    # Among them, founded and stopped before its signing key, its feed or its log was written.
    later = {"signing.key", "feed.sqlite3", "hearth.log"}
    assert any(
        db.holds_household(stop / DATABASE_FILE) and not later & {f.name for f in stop.iterdir()}
        for stop in every
    )

    seen: set[tuple[object, ...]] = set()
    founded = 0
    for stop in every:
        # The app asks which start each needs (`hearth bridge --which`): never a third answer.
        start = datadir.start_for(stop)
        holds = db.holds_household(stop / DATABASE_FILE)
        assert start == ((Start.SIGN_IN if holds else Start.FOUND), None), stop.name
        founded += holds
        state = (holds, (stop / "signing.key").exists(), *_versions(stop))
        if state in seen:
            continue
        seen.add(state)
        if holds:
            with ExitStack() as running:
                bridge = opener(clock, running)(Settings.in_directory(stop))
                assert bridge.sign_in(USERNAME, PASSWORD) is Outcome.SIGNED_IN, stop.name
        else:
            with founding(stop, clock) as again:
                assert again.found(NAME, USERNAME, PASSWORD) == Settled(Kept.SIGNED_IN), stop.name
        assert member_count(stop) == 1, stop.name
        assert recompute(stop, clock).failure is None, stop.name
    # Stopped before its one transaction committed it holds no household, and after, one.
    assert 0 < founded < len(every)
    assert len(seen) > 8


def _versions(data_dir: Path) -> tuple[object, ...]:
    """How far each database had come, as a start reads it: its schema's version, and for the
    app's whether its founder and their session are in it."""
    found: list[object] = []
    for name in (DATABASE_FILE, "feed.sqlite3"):
        path = data_dir / name
        if not path.is_file() or path.stat().st_size == 0:
            found.append(None)
            continue
        conn = sqlite3.connect(path)
        try:
            (version,) = conn.execute("PRAGMA user_version").fetchone()
            found.append(version)
        finally:
            conn.close()
    found.append(_count(data_dir, "SELECT count(*) FROM sessions"))
    return tuple(found)


def _count(data_dir: Path, query: str) -> int | None:
    path = data_dir / DATABASE_FILE
    if not path.is_file() or path.stat().st_size == 0:
        return None
    conn = sqlite3.connect(path)
    try:
        return int(conn.execute(query).fetchone()[0])
    except sqlite3.OperationalError:
        return None
    finally:
        conn.close()


def _wire(*requests: dict[str, object]) -> io.StringIO:
    return io.StringIO("".join(json.dumps(r) + "\n" for r in requests))


def test_hearth_bridge_found_answers_the_app_and_keeps_its_password_nowhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))
    monkeypatch.delenv(LEDGER_VARIABLE, raising=False)
    found = {"name": NAME, "username": USERNAME, "password": PASSWORD}
    monkeypatch.setattr(
        "sys.stdin",
        _wire(
            {"id": 1, "ask": "setup"},
            {"id": 2, "found": {**found, "password": "too short"}},
            {"id": 3, "found": found},
            {"id": 4, "ask": "setup"},
            {"id": 5, "found": found},
            {"id": 6, "found": found, "with": {}},
            {"id": 7, "found": {**found, "and": "more"}},
        ),
    )

    cli.main(["bridge", "--found"])

    out, err = capsys.readouterr()
    told = [json.loads(line) for line in out.splitlines()]
    assert told[0] == {"id": 1, "answer": SIGNED_OUT}
    assert told[1]["outcome"] == "refused"
    assert told[1]["refused"]["why"] == "password"
    assert told[2] == {"id": 3, "outcome": "signed_in"}
    assert told[3]["answer"]["you"]["username"] == USERNAME
    assert told[4] == {"id": 5, **HOUSEHOLD.wire()}
    assert told[5:] == [stdio.BAD_REQUEST, stdio.BAD_REQUEST]
    # Nowhere: not told back, not printed, not logged, not in any file in the clear, and the
    # session it signed in with ended when the app closed its end.
    for text in (out, err, *_files(data)):
        assert PASSWORD not in text
        assert "too short" not in text
    conn = db.connect(data / DATABASE_FILE)
    try:
        (live,) = conn.execute("SELECT count(*) FROM sessions WHERE revoked_at IS NULL").fetchone()
    finally:
        conn.close()
    assert live == 0


def _files(data_dir: Path) -> list[str]:
    return [path.read_bytes().decode("latin-1") for path in data_dir.rglob("*") if path.is_file()]


def test_an_error_nobody_expected_while_founding_is_failed_and_says_nothing_of_the_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))

    def broken(*arguments: object, password: str, **keywords: object) -> object:
        raise RuntimeError(f"the password was {password}")

    monkeypatch.setattr(auth, "found_household", broken)
    found = {"name": NAME, "username": USERNAME, "password": PASSWORD}
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "found": found}))

    cli.main(["bridge", "--found"])

    out, err = capsys.readouterr()
    assert json.loads(out) == {"id": 1, "outcome": "failed"}
    for text in (out, err, *_files(data)):
        assert PASSWORD not in text


def test_a_founding_bridge_closed_before_founding_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "ask": "overview"}, {"id": 2, "act": "sync"}))

    cli.main(["bridge", "--found"])

    told = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert told == [{"id": 1, "answer": SIGNED_OUT}, {"id": 2, "outcome": "signed_out"}]
    assert not data.exists()


def test_founding_starts_only_where_no_household_is(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(world.settings.data_dir))
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "ask": "overview"}))
    before = member_count(world.settings.data_dir)

    with pytest.raises(SystemExit, match=r"there is a household in .* already"):
        cli.main(["bridge", "--found"])

    assert capsys.readouterr().out == ""
    assert member_count(world.settings.data_dir) == before


def test_a_founding_killed_once_founded_is_a_household_a_bridge_signs_the_founder_in_to(
    tmp_path: Path,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Killed between its one transaction and the writes after it (its signing key, its feed,
    its log): the app asks which start the folder needs, and a plain bridge signs in."""
    data = tmp_path / "data"

    class Killed(BaseException):
        pass

    def killed(_data_dir: Path) -> None:
        raise Killed

    monkeypatch.setattr(founding_module, "new_signing_key", killed)
    with pytest.raises(Killed), founding(data, clock) as door:
        door.found(NAME, USERNAME, PASSWORD)
    assert {f.name for f in data.iterdir()} <= datadir.INTERRUPTED
    monkeypatch.undo()

    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))
    cli.main(["bridge", "--which"])
    assert capsys.readouterr().out == "sign-in\n"
    sign_in = {"username": USERNAME, "password": PASSWORD}
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "sign_in": sign_in}))
    cli.main(["bridge"])
    assert json.loads(capsys.readouterr().out) == {"id": 1, "outcome": "signed_in"}
    assert {"signing.key", "feed.sqlite3", "hearth.log"} <= {f.name for f in data.iterdir()}


def test_a_folder_with_no_member_is_no_household_for_a_bridge_to_sign_in_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """What a founding stopped before its transaction leaves: a bridge would answer it
    forever with nobody to sign in as, so it refuses, and a founding bridge takes it up."""
    data = tmp_path / "data"
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))
    memberless(data)
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "ask": "overview"}))

    with pytest.raises(SystemExit, match="there is no household in"):
        cli.main(["bridge"])
    assert capsys.readouterr().out == ""

    found = {"name": NAME, "username": USERNAME, "password": PASSWORD}
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "found": found}))
    cli.main(["bridge", "--found"])
    assert json.loads(capsys.readouterr().out) == {"id": 1, "outcome": "signed_in"}


def test_the_sample_founds_a_household_of_its_own_and_runs_the_first_run_against_the_stand_in(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``hearth demo --bridge --from-zero``: an empty household in a throwaway folder, whose
    Plaid is hearth's stand-in, founded and set up over the wire as the app's first run does."""
    found = {"name": NAME, "username": USERNAME, "password": PASSWORD}
    keys = {"client_id": "demo-invented-id", "secret": "demo-invented-secret"}
    monkeypatch.setattr(
        "sys.stdin",
        _wire(
            {"id": 1, "ask": "setup"},
            {"id": 2, "found": found},
            {"id": 3, "ask": "setup"},
            {"id": 4, "act": "plaid_keys", "with": {**keys, "environment": "demo"}},
            {"id": 5, "act": "add_member", "with": {"name": "Blake Fenn", "username": "blake"}},
            {"id": 6, "ask": "setup"},
            {"id": 7, "ask": "plaid"},
            {"id": 8, "act": "plaid_keys", "with": {**keys, "environment": "production"}},
        ),
    )

    cli.main(["demo", "--bridge", "--from-zero"])

    out = capsys.readouterr().out
    told = {reply["id"]: reply for reply in map(json.loads, out.splitlines())}
    assert told[1]["answer"] == SIGNED_OUT
    assert told[2]["outcome"] == "signed_in"
    assert told[3]["answer"]["keys"] is False
    assert told[4]["outcome"] == "saved"
    assert told[5]["outcome"] == "added"
    setup = told[6]["answer"]
    assert setup["keys"] is True
    assert setup["others"] == [{"name": "Blake Fenn", "hue": 2}]
    plaid = told[7]["answer"]
    assert plaid["using"] == "own"
    assert plaid["own"]["environment"] == "demo"
    assert plaid["environments"] == ["demo", "production", "sandbox"]
    # A set with no connections may be replaced, even by a real Plaid account's keys, which
    # the sample keeps and never calls with: no call to Plaid is made without approval.
    assert told[8]["outcome"] == "saved"
    for secret in keys.values():
        assert secret not in out


def test_the_sample_founded_connected_has_the_founders_banks_waiting_for_whose(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``hearth demo --bridge --from-zero --connected``: once founded, the founder's invented
    banks are connected through the stand-in, by their own Plaid account and Link, so the first
    run's later steps can be tried; whose each account is stays unsaid."""
    found = {"name": NAME, "username": USERNAME, "password": PASSWORD}
    monkeypatch.setattr(
        "sys.stdin",
        _wire(
            {"id": 1, "ask": "setup"},
            {"id": 2, "found": found},
            {"id": 3, "ask": "setup"},
            {"id": 4, "ask": "plaid"},
        ),
    )

    cli.main(["demo", "--bridge", "--from-zero", "--connected"])

    told = {r["id"]: r for r in map(json.loads, capsys.readouterr().out.splitlines())}
    # Nothing is connected before a household is founded: there is nobody to connect.
    assert told[1]["answer"] == SIGNED_OUT
    assert told[2]["outcome"] == "signed_in"
    setup = told[3]["answer"]
    assert (setup["keys"], setup["connections"], setup["accounts"]) == (True, 2, 3)
    assert setup["confirmed"] == 0
    assert setup["steps"] == [
        {"step": "household", "done": True},
        {"step": "banks", "done": True},
        {"step": "whose", "done": False},
    ]
    assert setup["next"]["step"] == "whose"
    plaid = told[4]["answer"]
    assert plaid["using"] == "own"
    assert plaid["own"]["environment"] == "demo"
    assert plaid["own"]["registered_by"] == NAME


def test_a_demo_started_in_a_directory_again_opens_the_household_it_founded_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``hearth demo --bridge --from-zero --dir DIR`` started again on a DIR it founded is a
    bridge over that household, as the app starts one again once a switch changes: signed out
    until its founder signs in, holding what it held, and founding nothing anew, its founder's
    banks connected once alone however it is started."""
    found = {"name": NAME, "username": USERNAME, "password": PASSWORD}
    monkeypatch.setattr("sys.stdin", _wire({"id": 1, "found": found}, {"id": 2, "ask": "setup"}))
    cli.main(["demo", "--bridge", "--from-zero", "--connected", "--dir", str(tmp_path)])
    first = {r["id"]: r for r in map(json.loads, capsys.readouterr().out.splitlines())}
    assert first[1]["outcome"] == "signed_in"
    assert first[2]["answer"]["connections"] == 2

    monkeypatch.setattr(
        "sys.stdin",
        _wire(
            {"id": 1, "ask": "setup"},
            {"id": 2, "found": found},
            {"id": 3, "sign_in": {"username": USERNAME, "password": PASSWORD}},
            {"id": 4, "ask": "setup"},
        ),
    )
    again_with = ("--connected", "--dir", str(tmp_path), "--approve-plaid", "read")
    cli.main(["demo", "--bridge", "--from-zero", *again_with])

    again = {r["id"]: r for r in map(json.loads, capsys.readouterr().out.splitlines())}
    assert again[1]["answer"] == SIGNED_OUT
    assert again[2]["outcome"] == "refused"
    assert again[2]["refused"]["why"] == "household"
    assert again[3]["outcome"] == "signed_in"
    setup = again[4]["answer"]
    assert setup["you"]["username"] == USERNAME
    assert (setup["keys"], setup["connections"]) == (True, 2)
    assert member_count(tmp_path / demo.DEMO_HOUSEHOLD) == 1


def test_the_founders_banks_are_connected_through_link_as_a_members_are(
    tmp_path: Path, clock: FakeClock
) -> None:
    """``demo.connect_founder`` takes the way in every Item takes, Link (``finish_link``),
    through the founder's own Plaid account, and files no account."""
    data = tmp_path / "data"
    with founding(data, clock) as door:
        door.found(NAME, USERNAME, PASSWORD)
    settings = Settings.in_directory(data)
    setup = demo.plaid_from_zero(lambda: clock().astimezone().date())

    demo.connect_founder(settings, setup, now=clock())

    conn = db.connect(settings.database)
    try:
        registry = Registry(conn)
        (founder,) = members.all_members(conn)
        items = registry.items_of(founder.id)
        # Listed in the order linked, the same on every run.
        assert [item.institution for item in items] == ["Lakeside Bank", "Pinecone Card"]
        assert all(item.credentials != HOUSEHOLD_PLAID for item in items)
        filed = [a for item in items for a in registry.accounts_of(item.item_id)]
        assert len(filed) == 3
        assert all(account.confirmed_at is None for account in filed)
    finally:
        conn.close()
    assert recompute(data, clock).failure is None


def test_two_accounts_given_one_ledger_name_are_both_refused_where_the_person_looks(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The founder gives the savings account the ledger name proposed for the checking account
    above it: the refusal is said of both, the one just typed among them, naming only ids the
    app gave, in the order it gave them, and nothing is claimed."""
    from hearth.native.household import LEDGER_REFUSALS

    data = tmp_path / "data"
    with founding(data, clock) as founder:
        founder.found(NAME, USERNAME, PASSWORD)
    settings = Settings.in_directory(data)
    setup = demo.plaid_from_zero(lambda: clock().astimezone().date())
    demo.connect_founder(settings, setup, now=clock())
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)
    door = Bridge(settings, keeper, clock, plaid=setup)
    assert door.sign_in(USERNAME, PASSWORD) is Outcome.SIGNED_IN
    whose: Any = door.answer("whose")
    checking, savings, card = whose["accounts"]
    given = [
        {"id": row["id"], "owners": row["choices"][0]["key"], "name": ""}
        for row in (checking, savings, card)
    ]
    given[1]["ledger"] = checking["ledger"]

    done = door.act("claim_accounts", {"accounts": given})

    assert not isinstance(done, Acted)
    assert done.wire() == {
        "outcome": "refused",
        "refused": {
            "why": "twice",
            "said": LEDGER_REFUSALS["twice"],
            "accounts": [checking["id"], savings["id"]],
        },
    }
    after: Any = door.answer("whose")
    assert not any(row["set"] for row in after["accounts"])


def test_connected_goes_only_with_the_sample_founding_bridge() -> None:
    for argv in (["demo", "--connected"], ["demo", "--bridge", "--connected"]):
        with pytest.raises(SystemExit) as refused:
            cli.main(argv)
        assert refused.value.code == 2


def test_the_first_runs_outcomes_are_the_ones_the_app_is_given() -> None:
    """``first_run.json`` is what the app's tests will decode (``apple/HearthKit``)."""
    from hearth.native.household import (
        ADDED,
        CLAIM_REFUSALS,
        KEYS_REFUSALS,
        LEDGER_REFUSALS,
        MEMBER_REFUSALS,
        READY,
        STEPS,
    )

    example = json.loads((FIXTURES / "first_run.json").read_text())

    assert example["found"]["refused"] == list(FOUND_REFUSALS)
    assert example["add_member"]["refused"] == list(MEMBER_REFUSALS)
    assert example["plaid_keys"]["refused"] == [why for why, _ in KEYS_REFUSALS.values()]
    assert example["claim_accounts"]["refused"] == list(CLAIM_REFUSALS)
    assert example["steps"] == list(STEPS)
    assert example["next"] == [*STEPS, READY]
    assert set(example["found"]["outcomes"]) == {"signed_in", "throttled", "refused"}
    assert {"added", "saved", "claimed", "signed_in", "throttled", "refused"} == {
        k.value for k in Kept
    }
    assert example["claim_accounts"]["ledger_refused"] == list(LEDGER_REFUSALS)
    (_, refused, in_use) = example["claim_accounts"]["replies"]
    assert refused["refused"]["said"] == CLAIM_REFUSALS["set"]
    assert in_use["refused"] == {
        "why": "in_use",
        "said": LEDGER_REFUSALS["in_use"],
        "accounts": ["invented-plaid-account-id"],
    }
    said = {r["refused"]["why"]: r["refused"]["said"] for r in example["plaid_keys"]["replies"][1:]}
    assert said == {"malformed": dict(KEYS_REFUSALS.values())["malformed"]}
    assert example["found"]["replies"][1] == {"id": 1, **HOUSEHOLD.wire()}
    assert example["add_member"]["replies"][0] == {"id": 2, **ADDED.wire()}


@pytest.mark.parametrize("why", ["username", "name", "password"])
def test_each_founding_refusal_the_app_is_shown_is_the_engines_own(
    tmp_path: Path, clock: FakeClock, why: str
) -> None:
    example = json.loads((FIXTURES / "first_run.json").read_text())
    (reply,) = [r for r in example["found"]["replies"] if r.get("refused", {}).get("why") == why]
    asked = {"username": (NAME, "a", PASSWORD), "name": (" ", USERNAME, PASSWORD)}
    asked["password"] = (NAME, USERNAME, "short")
    with founding(tmp_path / "data", clock) as door:
        assert {"id": 1, **door.found(*asked[why]).wire()} == reply


def test_a_session_the_founding_started_is_the_pages_kind(tmp_path: Path, clock: FakeClock) -> None:
    """Signing in after founding is ``auth.sign_in``: a session like a page's, ended on
    sign-out."""
    data = tmp_path / "data"
    with founding(data, clock) as door:
        door.found(NAME, USERNAME, PASSWORD)
        conn = db.connect(data / DATABASE_FILE)
        try:
            (token,) = conn.execute("SELECT count(*) FROM sessions").fetchone()
            founder = members.find(conn, USERNAME)
            assert founder is not None
            assert token == 1
            assert door.sign_out() is Outcome.SIGNED_OUT
            (live,) = conn.execute(
                "SELECT count(*) FROM sessions WHERE revoked_at IS NULL"
            ).fetchone()
            assert live == 0
        finally:
            conn.close()


def test_the_sample_founding_bridge_has_nobody_to_answer_as() -> None:
    with pytest.raises(SystemExit) as refused:
        cli.main(["demo", "--bridge", "--from-zero", "--as", "blake"])

    assert refused.value.code == 2
