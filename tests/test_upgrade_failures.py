"""A recompute that cannot bring the app database up to date says why in a sentence a person
can act on, changes nothing, and keeps showing the last figures (``books.up_to_date``): a
database a newer hearth wrote, one that cannot be written, one held by another writer, and a
migration that fails. A recompute beside a reader holding its own snapshot, and on a database
already current, works as ever. Every name and figure is invented."""

import os
import sqlite3
import stat
from collections.abc import Callable, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from hearth import books, categories, db
from hearth.categories import Kind
from tests import firstday
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.native.test_spending import TODAY, household

GROCERIES = "Expenses:Zq:Food:Groceries"


@pytest.fixture
def fresh(tmp_path: Path) -> FirstDay:
    found = household(tmp_path, FakeClock(noon(TODAY)))
    found.bookkeeper.recompute(wait=True)
    assert found.bookkeeper.status.failure is None
    return found


def rewound(fresh: FirstDay) -> int:
    """Leave the household's database as the code before the log of acts on categories left
    it, a kind kept as it kept one; the version it is at."""
    (index,) = [n for n, m in enumerate(db.MIGRATIONS) if "category_acts_v2" in m]
    found = [m for m in db.MIGRATIONS[:index] if "CREATE TABLE category_kinds" in m]
    acts = [m for m in db.MIGRATIONS[:index] if "CREATE TABLE category_acts (" in m]
    conn = fresh.connect()
    try:
        conn.execute("DROP TABLE category_acts")
        conn.executescript("\n".join([*found, *acts]))
        conn.execute(
            "INSERT INTO category_kinds (account, kind, set_at)"
            " VALUES (?, 'tax', '2026-01-02T00:00:00+00:00')",
            (GROCERIES,),
        )
        firstday.rewound(conn, index)
    finally:
        conn.close()
    return index


def version(fresh: FirstDay) -> int:
    conn = sqlite3.connect(fresh.settings.database)
    try:
        found = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()
    assert isinstance(found, int)
    return found


def again(fresh: FirstDay) -> Any:
    """Recompute a while later; the books as they then stand, and the failure, if any."""
    fresh.clock.advance(timedelta(minutes=5))
    fresh.bookkeeper.recompute(wait=True)
    return fresh.bookkeeper.status


def test_a_database_a_newer_hearth_wrote_is_left_as_it_is_and_said_so(fresh: FirstDay) -> None:
    shown = fresh.bookkeeper.status.books
    conn = sqlite3.connect(fresh.settings.database)
    try:
        conn.execute(f"PRAGMA user_version = {len(db.MIGRATIONS) + 5}")
    finally:
        conn.close()
    written = fresh.settings.database.read_bytes()

    status = again(fresh)

    assert status.failure is not None
    assert status.failure.summary == books.NEWER
    assert status.books is shown
    assert fresh.settings.database.read_bytes() == written


def test_a_migration_that_fails_changes_nothing_and_the_last_figures_stay(
    fresh: FirstDay, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A serving hearth whose next migration fails: it rolls back whole, the person is told so
    in words, the last figures are still shown, and once it can be done it is."""
    shown = fresh.bookkeeper.status.books
    real: Callable[..., None] = db.migrate
    failing = (
        *db.MIGRATIONS,
        "CREATE TABLE zq_half (x INTEGER); INSERT INTO zq_nowhere VALUES (1);",
    )

    def migrate(conn: sqlite3.Connection, migrations: Sequence[str] = failing) -> None:
        real(conn, migrations)

    monkeypatch.setattr(db, "MIGRATIONS", failing)
    monkeypatch.setattr(db, "migrate", migrate)
    status = again(fresh)

    assert status.failure is not None
    assert status.failure.summary == books.NOT_UPGRADED
    assert "zq_" not in status.failure.summary
    assert status.books is shown
    assert version(fresh) == len(failing) - 1
    conn = fresh.connect()
    try:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'zq_half'").fetchone() is None
    finally:
        conn.close()
    monkeypatch.undo()
    assert again(fresh).failure is None


@pytest.mark.skipif(os.geteuid() == 0, reason="the superuser writes a read-only file")
def test_a_database_that_cannot_be_written_is_said_so_and_nothing_is_lost(
    fresh: FirstDay,
) -> None:
    shown = fresh.bookkeeper.status.books
    index = rewound(fresh)
    folder = fresh.settings.data_dir
    for path in folder.glob(f"{fresh.settings.database.name}*"):
        path.chmod(stat.S_IRUSR)
    try:
        status = again(fresh)
    finally:
        for path in folder.glob(f"{fresh.settings.database.name}*"):
            path.chmod(stat.S_IRUSR | stat.S_IWUSR)

    assert status.failure is not None
    assert status.failure.summary == books.UNWRITABLE
    assert status.books is shown
    assert version(fresh) == index
    assert again(fresh).failure is None
    assert version(fresh) == len(db.MIGRATIONS)


def test_a_database_another_writer_holds_is_waited_for_then_said_so(
    fresh: FirstDay, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another writer holds the database longer than hearth waits (`db.BUSY_FOR`): the
    recompute stops in words, having changed nothing, never hanging; once it lets go, the next
    recompute brings it up to date."""
    shown = fresh.bookkeeper.status.books
    index = rewound(fresh)
    monkeypatch.setattr(db, "BUSY_FOR", 0.2)
    holder = sqlite3.connect(fresh.settings.database, isolation_level=None)
    try:
        holder.execute("BEGIN IMMEDIATE")
        status = again(fresh)
        assert status.failure is not None
        assert status.failure.summary == books.UNWRITABLE
        assert status.books is shown
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert version(fresh) == index
    assert again(fresh).failure is None
    assert version(fresh) == len(db.MIGRATIONS)


def test_a_recompute_beside_a_reader_holding_its_snapshot_upgrades_and_the_reader_reads_on(
    fresh: FirstDay,
) -> None:
    """Another connection reads the old schema inside a transaction of its own while a
    recompute brings the database up to date: the recompute is not held back, the kind moves
    into the log and counts, and the reader goes on reading its snapshot, then the new."""
    rewound(fresh)
    reader = sqlite3.connect(fresh.settings.database, isolation_level=None)
    try:
        reader.execute("BEGIN")
        assert reader.execute("SELECT count(*) FROM category_kinds").fetchone() == (1,)
        status = again(fresh)
        assert status.failure is None, status.failure
        assert status.books is not None
        assert status.books.kind(GROCERIES) is Kind.TAX
        assert reader.execute("SELECT count(*) FROM category_kinds").fetchone() == (1,)
        reader.execute("COMMIT")
        assert (
            reader.execute("SELECT 1 FROM sqlite_master WHERE name = 'category_kinds'").fetchone()
            is None
        )
    finally:
        reader.close()
    conn = fresh.connect()
    try:
        assert categories.stored(conn) == {GROCERIES: Kind.TAX}
    finally:
        conn.close()


def test_a_current_database_is_only_read(fresh: FirstDay, monkeypatch: pytest.MonkeyPatch) -> None:
    """On a database already current, a recompute asks its version and runs no migration, so it
    takes no lock to learn so."""
    seen: list[int] = []
    real = db.migrate

    def counted(*given: Any, **named: Any) -> None:
        seen.append(1)
        real(*given, **named)

    monkeypatch.setattr(db, "migrate", counted)
    before = version(fresh)

    assert again(fresh).failure is None
    assert seen == []
    assert version(fresh) == before
