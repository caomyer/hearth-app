"""Households whose rulings were made before amounts were written by their currency's own
places (``hearth.amounts``) still bind to their rows after: every id, and every decision, as it
was.

Each folder of `HOUSEHOLDS` under `FIXTURES` holds a household with rulings of every kind, its
databases and any ledger it inherits as the code before left them, and `capture.json`, what
every row, entry and ruling of it was bound to then and what its books said, amounts written as
their values: all made by this module run on that code (``python -m tests.test_upgrade_amounts
<fixtures folder>`` with that code first on the path). The test recomputes each household on
the code as it is and asks the same: nothing that identifies or binds may differ, and the books
only by how their amounts are written.
"""

import json
import re
import shutil
import sqlite3
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from beancount.core.data import Transaction

from hearth import db
from hearth.books import Bookkeeper, Books, Status, from_household
from hearth.config import Settings
from hearth.disclosure import Disclosure, may_learn, rulings_in
from hearth.members import all_members, find
from hearth.plaid.export import export
from hearth.plaid.feed import Feed
from hearth.review.desk import BanksRow
from hearth.review.rulings import Part, RulingStore
from tests import household
from tests.conftest import FakeClock, build_world
from tests.native import on_disk
from tests.native.test_doorway import by_hand

FIXTURES = Path(__file__).parent / "fixtures"
LEDGER = "household.beancount"
DATABASES = ("hearth.sqlite3", "feed.sqlite3")


def rule(settings: Settings, status: Status, clock: FakeClock, username: str) -> None:
    """On the member's own rows, in turn: a split with a note, a booking, an exclusion, an
    accept, and words."""
    conn = db.connect(settings.database)
    try:
        member = find(conn, username)
        assert member is not None
        desk = Disclosure.load(conn, member, status).review_desk(RulingStore(conn), clock)
        for n, view in enumerate(sorted(desk.items(), key=lambda v: v.item.review_id)):
            item = view.item
            says, review_id = item.says, item.review_id
            match n % 5:
                case 0:
                    desk.amend(
                        review_id,
                        version=desk.version(review_id),
                        says=says,
                        parts=[
                            Part("Expenses:Zq:Upgraded", Decimal("-1.5"), item.currency),
                            Part("Expenses:Zq:Rest", None, item.currency),
                        ]
                        if item.amount < -2
                        else None,
                        words={"note": f"Zq note {n}"},
                    )
                case 1:
                    desk.book_shown(review_id, says, "Expenses:Zq:Booked")
                case 2:
                    try:
                        desk.reject_shown(review_id, says)
                    except BanksRow:
                        # A bank's own row is no row to exclude: booked instead.
                        desk.book_shown(review_id, says, "Expenses:Zq:Other")
                case 3:
                    if item.proposed is not None:
                        desk.accept(review_id, item.proposed)
                case _:
                    desk.amend(
                        review_id,
                        version=desk.version(review_id),
                        says=says,
                        words={"payee": f"Zq payee {n}"},
                    )
    finally:
        conn.close()


def keeper_of(settings: Settings, clock: FakeClock) -> Bookkeeper:
    keeper = Bookkeeper(from_household(settings, rulings=rulings_in, learns=may_learn), clock)
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure
    return keeper


def build_household(folder: Path, clock: FakeClock) -> tuple[Settings, Bookkeeper]:
    """The invented household of ``tests.household``, its ledger inherited, with entries and a
    count made by hand, and every member's rows ruled on."""
    world = build_world(folder, clock)
    by_hand(world)
    for username in household.USERNAMES:
        rule(world.settings, world.bookkeeper.status, clock, username)
        world.recompute()
    return world.settings, world.bookkeeper


def build_bank(folder: Path, clock: FakeClock) -> tuple[Settings, Bookkeeper]:
    """The household of ``tests.native.on_disk``, whose bank sent every row as Plaid sends
    amounts (18400.0 for 18400.00), every member's rows ruled on."""
    settings = on_disk.build(folder / "data", "fixture-passphrase", now=clock())
    keeper = keeper_of(settings, clock)
    for username in on_disk.USERNAMES:
        rule(settings, keeper.status, clock, username)
        keeper.recompute(wait=True)
    return settings, keeper


HOUSEHOLDS: dict[str, Callable[[Path, FakeClock], tuple[Settings, Bookkeeper]]] = {
    "upgrade_household": build_household,
    "upgrade_bank": build_bank,
}


NUMBER = re.compile(r"(?<![\w.:-])-?\d+\.\d+(?![\w.])")
UNSAID = re.compile(r"^; (hearth wrote everything above|Inherited: ).*$", re.MULTILINE)
"""The books file's signature, and where the ledger it inherits is, which is the test's own
directory: neither is what the books say."""


def _values(text: str) -> str:
    """The books file with every amount written as its value, the spaces that line amounts up
    as one, and its signature and where its ledger is left out."""
    valued = NUMBER.sub(lambda m: format(Decimal(m.group()).normalize(), "f"), UNSAID.sub("", text))
    return re.sub(r" +", " ", valued)


def capture(settings: Settings, books: Books) -> dict[str, Any]:
    """What every row, entry and ruling is bound to, and what the books say."""
    conn = db.connect(settings.database)
    try:
        rulings = [
            list(row)
            for row in conn.execute(
                "SELECT id, member_id, scope, group_name, action, account FROM review_rulings"
                " ORDER BY id"
            )
        ]
        rows = [
            list(row)
            for row in conn.execute(
                "SELECT ruling_id, review_id, account FROM review_ruling_rows"
                " ORDER BY ruling_id, review_id"
            )
        ]
        # What a ledger kept outside hearth takes from it (`buzz.plaid.v4`), every member's.
        with Feed.open(settings.feed_database) as fed:
            exported = {
                str(member.id): export(conn, fed, member.id, now=household.NOW)
                for member in all_members(conn)
            }
    finally:
        conn.close()
    entries = [
        [
            entry.date.isoformat(),
            str((entry.meta or {}).get("review-id", "")),
            str((entry.meta or {}).get("source", "")),
            str((entry.meta or {}).get("entry-id", "")),
            entry.flag,
        ]
        for entry in books.entries
        if isinstance(entry, Transaction)
    ]
    return {
        "pile": sorted(
            [item.review_id, item.says, str(books.decisions[item.review_id].state)]
            if item.review_id in books.decisions
            else [item.review_id, item.says, "none"]
            for item in books.pile
        ),
        "amended": sorted([k, list(v.reasons)] for k, v in books.amended.items()),
        "by_hand": sorted([k, v] for k, v in books.by_hand.items()),
        "rulings": rulings,
        "rows": rows,
        "entries": sorted(entries),
        "export": json.loads(json.dumps(exported, default=str)),
        "books": _values(settings.books_file.read_text()),
    }


@pytest.mark.parametrize("name", HOUSEHOLDS)
def test_every_ruling_binds_after_the_upgrade_as_before(
    tmp_path: Path, clock: FakeClock, name: str
) -> None:
    """The household as the code before left it, recomputed on the code as it is."""
    kept = FIXTURES / name
    data = tmp_path / "data"
    data.mkdir()
    for file in DATABASES:
        shutil.copyfile(kept / file, data / file)
    ledger = None
    if (kept / LEDGER).exists():
        ledger = tmp_path / LEDGER
        shutil.copyfile(kept / LEDGER, ledger)
    settings = Settings.in_directory(data, ledger=ledger)
    books = keeper_of(settings, clock).status.books
    assert books is not None
    before = json.loads((kept / "capture.json").read_text())
    after = capture(settings, books)

    # Nothing that identifies or binds moved: every row, its says, its decision, every
    # ruling and the rows it names, every entry's ids and source, every reason a change does
    # or does not hold, and the export another program reads, value for value.
    for key in ("pile", "rulings", "rows", "entries", "amended", "by_hand", "export"):
        assert after[key] == before[key], key
    # The books say the same, amounts written as their values: only how they are written may
    # differ, padded to their currency's places.
    assert after["books"] == before["books"]
    decided = {state for *_, state in after["pile"]}
    actions = {row[4] for row in after["rulings"]}
    assert "reviewed" in decided
    assert {"account", "split"} <= actions
    if name == "upgrade_household":
        assert "rejected" in decided
        assert {"count", "enter", "reject"} <= actions
    else:
        assert any("plaid" in source for _, _, source, *_ in after["entries"])


def made(out: Path, name: str) -> None:
    """One household of `HOUSEHOLDS`, as the code on the path leaves it, kept in `out`."""
    import tempfile

    folder = out / name
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        settings, keeper = HOUSEHOLDS[name](Path(directory), FakeClock(household.NOW))
        for source, file in (
            (settings.database, DATABASES[0]),
            (settings.feed_database, DATABASES[1]),
        ):
            # Through sqlite's own backup, whatever its journal still holds.
            (folder / file).unlink(missing_ok=True)
            with sqlite3.connect(source) as found, sqlite3.connect(folder / file) as copy:
                found.backup(copy)
        if settings.ledger is not None:
            shutil.copyfile(settings.ledger, folder / LEDGER)
        books = keeper.status.books
        assert books is not None
        captured = capture(settings, books)
    (folder / "capture.json").write_text(json.dumps(captured, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    for each in HOUSEHOLDS:
        made(Path(sys.argv[1]), each)
