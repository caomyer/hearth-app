"""What a member is told of a number from a household-wide sequence: a token of their own.

Every ruling, leave and version is numbered in one sequence for the whole household, so a
member who could read those numbers could count what everyone else decided in between. These
tests hold `hearth.told` to what it promises: a token says nothing of order, count, kind or
member; it is resolved, never decoded, against the viewer's own alone; one held from before a
database was restored from an older backup names nothing, even when a new ruling has taken
its number; and the household's key never leaves the engine.
"""

import base64
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from hearth import db, told
from hearth.members import MemberId
from hearth.native.bridge import Acted, Bridge
from hearth.native.common import Decided
from hearth.plaid.export import export
from hearth.plaid.feed import Feed
from hearth.told import Numbered, Viewer, is_token, matches, resolve
from tests import household
from tests.conftest import World, password_of
from tests.test_migrations import COMMANDS
from tests.test_review_web import KITES, add_rows

AT = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
KEY = bytes(range(32))


def viewer(member: int = 1, key: bytes = KEY) -> Viewer:
    return Viewer(MemberId(member), key)


def bridge(world: World, username: str) -> Bridge:
    door = Bridge(world.settings, world.bookkeeper, world.clock)
    door.sign_in(username, password_of(username))
    return door


def decided(done: object) -> Decided:
    assert isinstance(done, Decided), done
    return done


# A token, on its own


def test_a_token_is_sixteen_characters_of_base32() -> None:
    token = told.told(Numbered.RULING, 41, viewer(), AT)
    assert is_token(token)
    assert len(token) == told.LENGTH == 16
    assert not is_token("41")
    assert not is_token(41)
    assert not is_token(token.lower())
    assert not is_token(token + "A")


def test_the_same_number_reads_differently_to_each_member_for_each_kind_and_moment() -> None:
    tokens = {
        told.told(kind, 41, viewer(member), at)
        for kind in Numbered
        for member in (1, 2, 3)
        for at in (AT, AT + timedelta(microseconds=1), None)
    }
    assert len(tokens) == len(Numbered) * 3 * 3


def test_consecutive_numbers_share_nothing_a_member_could_count_by() -> None:
    tokens = [told.told(Numbered.RULING, n, viewer(), AT) for n in range(1, 200)]
    assert len(set(tokens)) == len(tokens)
    assert tokens != sorted(tokens)
    # Nothing of the number shows through: no shared prefix runs along consecutive numbers.
    assert len({t[:2] for t in tokens}) > 100


def test_another_household_reads_every_number_differently() -> None:
    other = bytes(reversed(range(32)))
    assert told.told(Numbered.RULING, 41, viewer(), AT) != told.told(
        Numbered.RULING, 41, viewer(key=other), AT
    )


def test_a_token_is_resolved_against_the_candidates_alone_and_never_decoded() -> None:
    mine = [(n, AT + timedelta(seconds=n)) for n in (3, 7, 41)]
    token = told.told(Numbered.RULING, 7, viewer(), AT + timedelta(seconds=7))
    assert resolve(token, Numbered.RULING, mine, viewer()) == 7
    # Not among them, another member's, another kind, or another moment: nothing.
    assert resolve(token, Numbered.RULING, [(3, AT), (41, AT)], viewer()) is None
    assert resolve(token, Numbered.RULING, mine, viewer(2)) is None
    assert resolve(token, Numbered.LEAVE, mine, viewer()) is None
    assert resolve(token, Numbered.RULING, [(7, AT)], viewer()) is None
    assert not matches("AAAAAAAAAAAAAAAA", Numbered.RULING, 7, viewer(), AT)


def test_the_key_is_never_in_a_viewers_repr() -> None:
    assert KEY.hex() not in repr(viewer())
    assert repr(KEY) not in repr(viewer())


# The household's key


def test_every_household_is_given_a_key_of_its_own_once(tmp_path: Path) -> None:
    keys = []
    for name in ("one", "two"):
        path = tmp_path / f"{name}.sqlite3"
        db.initialise(path)
        db.initialise(path)
        conn = db.connect(path)
        try:
            (count,) = conn.execute("SELECT count(*) FROM household_key").fetchone()
            assert count == 1
            keys.append(told.key(conn))
        finally:
            conn.close()
    assert all(len(k) == 32 for k in keys)
    assert keys[0] != keys[1]


def test_the_key_cannot_be_a_second_one_or_another_length(tmp_path: Path) -> None:
    path = tmp_path / "one.sqlite3"
    db.initialise(path)
    conn = db.connect(path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO household_key (one, key) VALUES (2, randomblob(32))")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE household_key SET key = randomblob(16)")
    finally:
        conn.close()


def test_a_hearth_from_before_the_key_refuses_a_household_that_has_one(tmp_path: Path) -> None:
    """The migration that makes the key is a migration an older hearth does not know, so it
    refuses the household whole (``db.Newer``), never reads it as its own."""
    path = tmp_path / "household.sqlite3"
    db.initialise(path)
    (keyed,) = [n for n, m in enumerate(db.MIGRATIONS) if "CREATE TABLE household_key" in m]
    before = db.MIGRATIONS[:keyed]
    with pytest.raises(db.Newer):
        db.refuse_newer(path, before)
    conn = db.connect(path)
    try:
        with pytest.raises(db.Newer):
            db.migrate(conn, before)
    finally:
        conn.close()


def key_texts(world: World) -> list[str]:
    conn = world.connect()
    try:
        key = told.key(conn)
    finally:
        conn.close()
    return [
        key.hex(),
        key.hex().upper(),
        base64.b32encode(key).decode(),
        base64.b64encode(key).decode(),
        base64.urlsafe_b64encode(key).decode(),
    ]


def test_the_key_reaches_no_answer_page_log_export_or_books(world: World) -> None:
    add_rows(world, ("casey-kite-1", "Kites", "-10.00", KITES))
    casey = bridge(world, "casey")
    done = decided(casey.act("accept", {"row": "casey-kite-1", "shown": KITES}))
    world.recompute()
    told_out = [json.dumps(done.wire())]
    told_out += [json.dumps(casey.answer(ask)) for ask in ("overview", "review", "transactions")]
    told_out += [json.dumps(casey.answer("review_row", {"id": "casey-kite-1"}))]
    client = world.signed_in("casey")
    told_out += [client.get(page).text for page in ("/", "/review", "/review/where")]
    told_out += [world.settings.books_file.read_text()]
    log = world.settings.data_dir / "hearth.log"
    told_out += [log.read_text()] if log.exists() else []
    conn = world.connect()
    try:
        with Feed.open(world.settings.feed_database) as feed:
            for username in household.USERNAMES:
                document = export(conn, feed, world.member_ids[username], now=world.clock())
                told_out.append(json.dumps(document))
    finally:
        conn.close()
    text = "\n".join(told_out)
    assert [k for k in key_texts(world) if k in text] == []


# A database restored from an older backup


def copy_of(path: Path, to: Path) -> None:
    """`path`'s database copied whole to `to`, as a backup is made, or restored."""
    source = sqlite3.connect(path)
    target = sqlite3.connect(to)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def test_a_token_held_from_before_a_restore_names_nothing_though_its_number_is_reused(
    world: World, tmp_path: Path
) -> None:
    """Casey decides a row; the household is then restored from a copy made before it, which
    keeps the key and numbers the next ruling with the number lost; Casey decides the row
    again, which takes it. The token Casey held for the lost ruling answers as missing and
    takes back nothing; the row's version held from then answers as changed and saves nothing;
    a sitting begun then begins an empty one."""
    add_rows(world, ("casey-kite-1", "Kites", "-10.00", KITES))
    backup = tmp_path / "backup.sqlite3"
    copy_of(world.settings.database, backup)
    casey = bridge(world, "casey")
    lost = decided(casey.act("accept", {"row": "casey-kite-1", "shown": KITES}))
    assert lost.ruling is not None
    # A sitting begun now begins at the lost ruling.
    starts: dict[str, object] = casey.answer("review_sitting")["starts"]  # type: ignore[assignment]
    held: dict[str, object] = casey.answer("entry", {"id": "casey-kite-1"})["entry"]  # type: ignore[assignment]
    lost_number = newest(world)

    copy_of(backup, world.settings.database)
    world.clock.advance(timedelta(minutes=5))
    casey = bridge(world, "casey")
    taken = decided(casey.act("accept", {"row": "casey-kite-1", "shown": KITES}))
    assert newest(world) == lost_number, "the restored copy numbers the new ruling as the lost"
    assert taken.ruling != lost.ruling

    assert casey.act("undo", {"ruling": lost.ruling}) is Acted.MISSING
    assert casey.answer("review_row", {"id": "casey-kite-1"})["decision"] == "reviewed"
    stale = casey.act(
        "amend",
        {
            "entry": "casey-kite-1",
            "version": held["version"],
            "says": held["says"],
            "set": {"note": "Zq held from before"},
        },
    )
    assert isinstance(stale, Decided)
    assert stale.outcome is Acted.CHANGED
    assert newest(world) == lost_number, "nothing was recorded"
    sitting = casey.answer("review_sitting", starts)
    assert (sitting["state"], sitting["steps"]) == ("ready", [])
    # What is held now still works: the new ruling is taken back by its own token.
    assert decided(casey.act("undo", {"ruling": taken.ruling})).outcome is Acted.UNDONE


def newest(world: World) -> int:
    conn = world.connect()
    try:
        (found,) = conn.execute("SELECT coalesce(max(id), 0) FROM review_rulings").fetchone()
    finally:
        conn.close()
    return int(found)


# A household whose key is missing


def keyless(path: Path) -> None:
    """A household's database whose key was taken out of it."""
    db.initialise(path)
    conn = sqlite3.connect(path)
    try:
        conn.execute("DELETE FROM household_key")
        conn.commit()
    finally:
        conn.close()


def test_a_household_whose_key_is_missing_is_refused_in_words_and_given_no_new_one(
    tmp_path: Path,
) -> None:
    path = tmp_path / "household.sqlite3"
    keyless(path)

    with pytest.raises(db.KeyMissing, match="key is missing"):
        db.initialise(path)
    conn = db.connect(path)
    try:
        with pytest.raises(db.KeyMissing):
            told.key(conn)
        (count,) = conn.execute("SELECT count(*) FROM household_key").fetchone()
    finally:
        conn.close()
    assert count == 0, "a new key was made"


@pytest.mark.parametrize("argv", COMMANDS, ids=lambda argv: " ".join(argv))
def test_every_command_says_a_household_has_no_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    from hearth import cli
    from hearth.config import DATA_DIR_VARIABLE, DATABASE_FILE

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "zq.beancount").write_text('option "operating_currency" "USD"\n')
    keyless(data / DATABASE_FILE)

    with pytest.raises(SystemExit) as stopped:
        cli.main(argv)

    assert "key is missing" in str(stopped.value.code)
    assert "Restore the household from a backup" in str(stopped.value.code)


def test_the_bridge_tells_the_app_a_household_has_no_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    from hearth import cli
    from hearth.config import DATA_DIR_VARIABLE, DATABASE_FILE

    monkeypatch.setenv(DATA_DIR_VARIABLE, str(tmp_path))
    keyless(tmp_path / DATABASE_FILE)
    asked = [
        {"id": 1, "sign_in": {"username": "avery", "password": "zq"}},
        {"id": 2, "ask": "overview"},
        {"id": 3, "act": "sync"},
    ]
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(json.dumps(a) for a in asked) + "\n"))

    cli.main(["bridge"])

    said = db.NO_KEY_SAID
    replies = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert replies == [
        {"id": 1, "outcome": "no_key", "summary": said},
        {"id": 2, "answer": {"state": "no_key", "summary": said}},
        {"id": 3, "outcome": "no_key", "summary": said},
    ]


def test_a_key_gone_while_the_engine_runs_is_said_never_a_failure(world: World) -> None:
    add_rows(world, ("casey-kite-1", "Kites", "-10.00", KITES))
    casey = bridge(world, "casey")
    conn = world.connect()
    try:
        conn.execute("DELETE FROM household_key")
    finally:
        conn.close()
    from hearth.native import stdio

    asked = stdio.reply(casey, json.dumps({"id": 1, "ask": "review_sitting"}))
    acted = stdio.reply(
        casey,
        json.dumps({"id": 2, "act": "accept", "with": {"row": "casey-kite-1", "shown": KITES}}),
    )

    assert asked == {"id": 1, "answer": {"state": "no_key", "summary": db.NO_KEY_SAID}}
    assert acted == {"id": 2, "outcome": "no_key", "summary": db.NO_KEY_SAID}
    page = world.signed_in("casey").get("/review?outcome=accepted&undo=AAAAAAAAAAAAAAAA")
    assert page.status_code == 503
    assert "key is missing" in page.text
