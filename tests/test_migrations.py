"""Both databases come up whole however many processes start on them at once."""

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from hearth import db
from hearth.plaid import feed

STARTING = 8
"""Processes starting on one new database at the same moment: the server and its first
recompute, and a command run beside them."""

ROUNDS = 5
"""New databases raced on per run, so a race that is lost only some of the time is caught."""


@pytest.mark.parametrize(
    ("initialise", "migrations"),
    [(db.initialise, db.MIGRATIONS), (feed.initialise, feed.MIGRATIONS)],
    ids=["app", "feed"],
)
def test_starting_at_once_migrates_a_new_database_exactly_once(
    tmp_path: Path, initialise: Callable[[Path], None], migrations: tuple[str, ...]
) -> None:
    for round_ in range(ROUNDS):
        path = tmp_path / f"new-{round_}.sqlite3"
        assert _started_at_once(initialise, path) == []
        conn = db.connect(path)
        try:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == len(migrations)
        finally:
            conn.close()


def _started_at_once(initialise: Callable[[Path], None], path: Path) -> list[BaseException]:
    ready = threading.Barrier(STARTING)
    failures: list[BaseException] = []

    def start() -> None:
        ready.wait()
        try:
            initialise(path)
        except BaseException as error:  # collected for the caller to assert on
            failures.append(error)

    threads = [threading.Thread(target=start) for _ in range(STARTING)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return failures


def test_each_migration_takes_a_database_from_the_one_before_it(tmp_path: Path) -> None:
    """A database migrated to any earlier number, as a hearth of that day left it, is brought
    up to date by the migrations after it alone: the same tables and columns as a new one.
    An edit to a migration already numbered would be missed by every database past it, which
    this finds, as each is compared with a database built from scratch."""
    whole = tmp_path / "whole.sqlite3"
    db.initialise(whole)
    expected = _schema(whole)
    for upto in range(1, len(db.MIGRATIONS)):
        path = tmp_path / f"at-{upto}.sqlite3"
        conn = db.connect(path)
        try:
            db.migrate(conn, db.MIGRATIONS[:upto])
            assert conn.execute("PRAGMA user_version").fetchone()[0] == upto
            db.migrate(conn)
        finally:
            conn.close()
        assert _schema(path) == expected, f"from migration {upto}"


@pytest.mark.parametrize("back", [1, 2])
def test_the_tests_rewind_takes_a_database_back_to_a_schema_it_comes_up_from(
    tmp_path: Path, back: int
) -> None:
    """``tests.firstday.rewound``, which the upgrade tests build an older household with,
    unmakes what the later migrations made, tables and the columns they add alike, so the
    household comes up to the very schema a new one has."""
    from tests import firstday

    whole = tmp_path / "whole.sqlite3"
    db.initialise(whole)
    expected = _schema(whole)
    path = tmp_path / "rewound.sqlite3"
    db.initialise(path)
    conn = db.connect(path)
    try:
        firstday.rewound(conn, len(db.MIGRATIONS) - back)
        db.migrate(conn)
    finally:
        conn.close()
    assert _schema(path) == expected


def test_rulings_keep_what_the_bank_said_in_a_database_one_migration_behind(
    tmp_path: Path,
) -> None:
    path = tmp_path / "behind.sqlite3"
    conn = db.connect(path)
    try:
        db.migrate(conn, db.MIGRATIONS[: _adding("ADD COLUMN bank")])
        columns = {row[1] for row in conn.execute("PRAGMA table_info(review_ruling_rows)")}
        assert "bank" not in columns
        db.migrate(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(review_ruling_rows)")}
    finally:
        conn.close()
    assert "bank" in columns


def test_a_database_one_migration_behind_learns_which_ruling_an_undo_withdraws(
    tmp_path: Path,
) -> None:
    path = tmp_path / "behind.sqlite3"
    conn = db.connect(path)
    try:
        db.migrate(conn, db.MIGRATIONS[: _adding("ADD COLUMN withdraws")])
        columns = {row[1] for row in conn.execute("PRAGMA table_info(review_rulings)")}
        assert "withdraws" not in columns
        db.migrate(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(review_rulings)")}
    finally:
        conn.close()
    assert "withdraws" in columns


def _adding(change: str) -> int:
    """How many migrations come before the one that makes `change`."""
    (index,) = [n for n, migration in enumerate(db.MIGRATIONS) if change in migration]
    return index


def _schema(path: Path) -> dict[str, list[tuple[object, ...]]]:
    """Every table's columns, as SQLite describes them."""
    conn = db.connect(path)
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
        return {
            table: sorted(tuple(row[1:]) for row in conn.execute(f"PRAGMA table_info({table})"))
            for table in tables
        }
    finally:
        conn.close()


def _rulings_of(
    conn: sqlite3.Connection, columns: dict[str, list[str]] | None = None
) -> tuple[dict[str, list[str]], list[list[tuple[object, ...]]]]:
    """Every ruling and every row each names, in the columns `columns` gives, by default every
    column the schema has: a later migration adds columns, and keeps every one there was."""
    tables = {"review_rulings": "id", "review_ruling_rows": "ruling_id, review_id"}
    columns = columns or {
        table: [row[1] for row in conn.execute(f"PRAGMA table_info({table})")] for table in tables
    }
    return columns, [
        [
            tuple(row)
            for row in conn.execute(
                f"SELECT {', '.join(columns[table])} FROM {table} ORDER BY {order}"  # noqa: S608 - this test's own names
            )
        ]
        for table, order in tables.items()
    ]


ACTIONS = ("accept", "account", "reject", "reopen", "split", "words", "facts", "enter", "count")


def test_leaves_come_in_with_every_ruling_on_record_kept_as_it_was(tmp_path: Path) -> None:
    """From every schema that keeps rulings, with rulings of every action it allows on record
    and a withdrawal among them, the migrations after it keep every ruling and every row it
    names, ids and withdrawals as they were, and add the leaves beside them."""
    first = next(n for n, m in enumerate(db.MIGRATIONS, start=1) if "review_rulings" in m)
    for upto in range(first, len(db.MIGRATIONS)):
        conn = db.connect(tmp_path / f"at-{upto}.sqlite3")
        try:
            db.migrate(conn, db.MIGRATIONS[:upto])
            conn.execute(
                "INSERT INTO members (id, username, display_name, password_hash, is_admin,"
                " must_change_password, created_at) VALUES (1, 'zq', 'Zq', 'x', 0, 0, 'x')"
            )
            columns = {row[1] for row in conn.execute("PRAGMA table_info(review_rulings)")}
            made = 0
            for action in ACTIONS:
                try:
                    conn.execute(
                        "INSERT INTO review_rulings (member_id, scope, group_name, action,"
                        " account, note, at) VALUES (1, 'row', NULL, ?, ?, NULL, '2026-01-01')",
                        (action, "Expenses:Zq" if action == "account" else None),
                    )
                except sqlite3.IntegrityError:
                    continue  # An action this schema does not know yet.
                made += 1
                conn.execute(
                    "INSERT INTO review_ruling_rows (ruling_id, review_id) VALUES"
                    " ((SELECT max(id) FROM review_rulings), ?)",
                    (f"zq-{action}",),
                )
            if "withdraws" in columns:
                conn.execute(
                    "INSERT INTO review_rulings (member_id, scope, group_name, action,"
                    " account, note, at, withdraws) VALUES (1, 'row', NULL, 'reopen', NULL,"
                    " NULL, '2026-01-02', 1)"
                )
            assert made >= 3
            had, kept = _rulings_of(conn)
            db.migrate(conn)
            assert _rulings_of(conn, had)[1] == kept, f"from migration {upto}"
            assert conn.execute("SELECT count(*) FROM review_leaves").fetchone()[0] == 0
        finally:
            conn.close()


def _newer(path: Path) -> bytes:
    """A database as a hearth newer than this one would leave it: a migration ahead."""
    db.initialise(path)
    conn = db.connect(path)
    try:
        conn.execute(f"PRAGMA user_version = {len(db.MIGRATIONS) + 1}")
    finally:
        conn.close()
    return path.read_bytes()


def test_data_a_newer_hearth_wrote_is_refused_in_words_and_left_as_it_is(tmp_path: Path) -> None:
    path = tmp_path / "newer.sqlite3"
    written = _newer(path)

    with pytest.raises(db.Newer, match="last opened by a newer hearth") as refused:
        db.initialise(path)
    assert "nothing was changed" in str(refused.value)
    assert path.read_bytes() == written


COMMANDS = [
    ["serve"],
    ["plaid", "items"],
    ["plaid", "sync", "--approved"],
    ["accounts"],
    ["export", "--member", "avery", "--out", "zq-export.json"],
    ["compare", "zq.beancount"],
    ["import-ledger", "zq.beancount"],
    ["match-accounts"],
    ["categories"],
    ["add-member", "zq", "--name", "Zq"],
]


def _files(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


@pytest.mark.parametrize("argv", COMMANDS, ids=lambda argv: " ".join(argv))
def test_every_command_refuses_a_household_a_newer_hearth_wrote_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    from hearth import cli
    from hearth.config import DATA_DIR_VARIABLE, DATABASE_FILE

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv(DATA_DIR_VARIABLE, str(data))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "zq.beancount").write_text('option "operating_currency" "USD"\n')
    _newer(data / DATABASE_FILE)
    before = _files(tmp_path)

    with pytest.raises(SystemExit) as stopped:
        cli.main(argv)

    assert "last opened by a newer hearth" in str(stopped.value.code)
    assert "Update this copy to open it" in str(stopped.value.code)
    assert _files(tmp_path) == before


def test_the_bridge_tells_the_app_a_newer_hearth_wrote_the_household_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io
    import json

    from hearth import cli
    from hearth.config import DATA_DIR_VARIABLE, DATABASE_FILE

    monkeypatch.setenv(DATA_DIR_VARIABLE, str(tmp_path))
    _newer(tmp_path / DATABASE_FILE)
    before = _files(tmp_path)
    asked = [
        {"id": 1, "sign_in": {"username": "avery", "password": "zq"}},
        {"id": 2, "ask": "overview"},
        {"id": 3, "act": "sync"},
    ]
    monkeypatch.setattr(
        "sys.stdin", io.StringIO("\n".join(json.dumps(a) for a in asked) + "\nzq\n")
    )

    cli.main(["bridge"])

    said = db.NEWER_SAID
    replies = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert replies == [
        {"id": 1, "outcome": "newer", "summary": said},
        {"id": 2, "answer": {"state": "newer", "summary": said}},
        {"id": 3, "outcome": "newer", "summary": said},
        {"id": None, "error": "bad request"},
    ]
    assert _files(tmp_path) == before


def test_a_file_that_is_no_database_is_said_to_be_no_household(tmp_path: Path) -> None:
    path = tmp_path / "hearth.sqlite3"
    path.write_bytes(b"not a database at all, just text, " * 3)
    with pytest.raises(db.NotHousehold, match="is not a Hearth household"):
        db.refuse_newer(path)


def test_a_damaged_header_is_never_called_a_newer_hearths(tmp_path: Path) -> None:
    """Its version cannot be read from it: SQLite refuses it in its own words when opened."""
    path = tmp_path / "hearth.sqlite3"
    path.write_bytes(b"SQLite format 3\x00" + b"\xff" * 84)
    db.refuse_newer(path)


def test_a_feed_a_newer_hearth_wrote_is_refused_by_its_own_migrations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hearth import cli
    from hearth.config import DATA_DIR_VARIABLE, DATABASE_FILE, FEED_FILE

    monkeypatch.setenv(DATA_DIR_VARIABLE, str(tmp_path))
    db.initialise(tmp_path / DATABASE_FILE)
    feed.initialise(tmp_path / FEED_FILE)
    conn = db.connect(tmp_path / FEED_FILE)
    try:
        conn.execute(f"PRAGMA user_version = {len(feed.MIGRATIONS) + 1}")
    finally:
        conn.close()
    before = _files(tmp_path)

    with pytest.raises(SystemExit) as stopped:
        cli.main(["accounts"])

    assert "last opened by a newer hearth" in str(stopped.value.code)
    assert _files(tmp_path) == before
    with pytest.raises(db.Newer):
        feed.initialise(tmp_path / FEED_FILE)


def test_the_bridge_tells_the_app_its_folder_holds_no_household(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io
    import json

    from hearth import cli
    from hearth.config import DATA_DIR_VARIABLE, DATABASE_FILE

    monkeypatch.setenv(DATA_DIR_VARIABLE, str(tmp_path))
    (tmp_path / DATABASE_FILE).write_text("Zq a note, not a household\n")
    before = _files(tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"id": 1, "ask": "overview"}) + "\n"))

    cli.main(["bridge"])

    (reply,) = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert reply == {
        "id": 1,
        "answer": {"state": "not_household", "summary": db.NOT_HOUSEHOLD_SAID},
    }
    assert _files(tmp_path) == before
