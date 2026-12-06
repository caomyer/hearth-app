"""Households whose rulings were made before amounts were written by their currency's own
places (``hearth.amounts``) still bind to their rows after: every id, and every decision, as it
was.

Each folder of `HOUSEHOLDS` under `FIXTURES` holds a household with rulings of every kind, its
databases and any ledger it inherits as the code before left them, and `capture.json`, what
every row, entry and ruling of it was bound to then and what its books said, amounts written as
their values: all made by this module run on that code (``python -m tests.test_upgrade_amounts
<fixtures folder>`` with that code first on the path, in the zone `MADE_IN`). The test
recomputes each household on the code as it is, in that zone and at the moment it was made, so
its day is the one its stored moments were taken on, and asks the same: nothing that identifies
or binds may differ, and the books only by how their amounts are written.
"""

import json
import os
import re
import shutil
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date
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
from hearth.plaid.fake import FakeTransaction
from hearth.plaid.feed import Feed
from hearth.review.desk import BanksRow
from hearth.review.pile import LEDGER_BANK
from hearth.review.rulings import Part, RulingStore
from tests import household
from tests.conftest import FakeClock, build_world
from tests.native import on_disk
from tests.native.test_doorway import by_hand

FIXTURES = Path(__file__).parent / "fixtures"
LEDGER = "household.beancount"
DATA = "data"
"""The household's data directory as the code before left it, its base among it."""
LEFT = ("books.beancount", "hearth.log", "signing.key", ".*.lock")
"""What a recompute writes and never reads, a session's signing key and a lock: not kept."""
REWORDED = (
    (
        re.compile(
            r'("The imported ledger and [^"\n]* disagree by this much as of [^"\n]*?)(?<!\.)"'
        ),
        r'\1."',
    ),
)
"""Words the books have said differently since a household was made, each as a pattern of what
the code before wrote and what the code now writes in its place: a reconciling entry's sentence
gained its full stop. Words bind nothing, so the books may differ by them alone."""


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


def _finer_than_a_cent(number: Decimal) -> bool:
    """Whether `number` is written finer than the cent, worked out here, as this module also
    runs on the code before, which has no ``hearth.amounts``."""
    exponent = number.normalize().as_tuple().exponent
    return isinstance(exponent, int) and exponent < -2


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


FINER_SPLIT = "a split given finer than its currency's places"
"""What only the carried household's 1.005 interest is ruled as: shares of 0.505 and the rest,
which the code before took, as it took a share as finely as its row was written; the code after
takes no new share finer than the cent at the desk, and lays this one on record as given."""


def _desks(settings: Settings, status: Status, clock: FakeClock, username: str) -> Any:
    conn = db.connect(settings.database)
    member = find(conn, username)
    assert member is not None
    view = Disclosure.load(conn, member, status)
    return (
        conn,
        view.review_desk(RulingStore(conn), clock),
        view.entry_desk(RulingStore(conn), clock),
    )


def build_carried(folder: Path, clock: FakeClock) -> tuple[Settings, Bookkeeper]:
    """``tests.test_carrying``'s household, its base imported and Avery's checking and card
    carried on, the bank sending besides interest to a tenth of a cent, a row of nothing
    written -0.0, and a whole 2000: the difference with its bank confirmed, a card payment's
    and a base entry's words changed, a row moved onto an account, a ruling undone and one put
    back, and the interest split finer than its currency's places (`FINER_SPLIT`)."""
    from tests import test_carrying as carrying

    checking, card, brokerage = carrying.BANK.accounts
    more = (
        FakeTransaction("Zq Interest Puffin", Decimal("-1.005"), date(2026, 9, 25)),
        FakeTransaction("Zq Nothing Razorbill", Decimal("-0.0"), date(2026, 9, 26)),
        FakeTransaction("Zq Rent Skua", Decimal("2000"), date(2026, 9, 27)),
    )
    bank = replace(
        carrying.BANK,
        accounts=(
            replace(checking, transactions=(*(checking.transactions or ()), *more)),
            card,
            brokerage,
        ),
    )
    household_ = carrying.build(folder, clock, institution=bank)
    keeper = household_.fresh.bookkeeper
    keeper.recompute(wait=True)
    settings = household_.settings
    conn, desk, entries = _desks(settings, keeper.status, clock, "avery")
    try:
        items = {v.item.payee: v.item for v in desk.items()}
        reconciling = next(i for i in items.values() if i.reconciling)
        assert reconciling.proposed == LEDGER_BANK
        desk.accept(reconciling.review_id, LEDGER_BANK)
        interest = items["Zq Interest Puffin"]
        desk.amend(
            interest.review_id,
            version=desk.version(interest.review_id),
            says=interest.says,
            parts=[
                Part("Income:Zq:Interest", Decimal("0.505"), "USD"),
                Part("Income:Zq:Bonus", None, "USD"),
            ],
        )
        rent = items["Zq Rent Skua"]
        desk.set_account(rent.review_id, "Expenses:Zq:Rent")
        moved = sorted(
            (
                i
                for p, i in items.items()
                if i.review_id not in {interest.review_id, rent.review_id} and not i.reconciling
            ),
            key=lambda i: i.review_id,
        )
        if moved:
            try:
                desk.set_account(moved[0].review_id, BROKERAGE_OF_CARRIED)
            except Exception:
                desk.set_account(moved[0].review_id, "Expenses:Zq:Moved")
        undone = desk.set_account(rent.review_id, "Expenses:Zq:Lodging")
        if undone is not None:
            desk.undo(undone.id)
        changed = {}
        for view in entries.entries():
            kind = view.editable.kind.value
            if kind in changed:
                continue
            found = view.editable
            changed[kind] = entries.amend(
                found.entry_id,
                version=entries.version(found.entry_id),
                says=found.says,
                words={"note": f"Zq {kind} note"},
            )
        for kind, ruling in changed.items():
            if kind == "base" and ruling is not None:
                view = next(v for v in entries.entries() if v.editable.kind.value == kind)
                entries.put_back(
                    view.editable.entry_id,
                    version=entries.version(view.editable.entry_id),
                    says=view.editable.says,
                )
                break
    finally:
        conn.close()
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure
    return settings, keeper


BROKERAGE_OF_CARRIED = "Assets:Zq:Brokerage"


def build_reconnect(folder: Path, clock: FakeClock) -> tuple[Settings, Bookkeeper]:
    """``tests.test_reconnect``'s household: Avery's decisions on a bank's rows, then the bank
    removed and connected again, its rows sent anew under other ids and decided by
    succession."""
    from tests import test_reconnect as reconnect
    from tests.firstday import first_day

    fresh = first_day(folder, clock, institutions=(reconnect.BANK,))
    reconnect.connect(fresh, clock)
    reconnect.decide_before(fresh)
    reconnect.remove_and_connect_again(fresh, clock)
    return fresh.settings, fresh.bookkeeper


HOUSEHOLDS: dict[str, Callable[[Path, FakeClock], tuple[Settings, Bookkeeper]]] = {
    "upgrade_household": build_household,
    "upgrade_bank": build_bank,
    "upgrade_carried": build_carried,
    "upgrade_reconnect": build_reconnect,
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


def _undated(exported: dict[str, Any]) -> dict[str, Any]:
    """Each member's export without when it was made, which is the clock's, the household's
    noon wherever the suite runs, and binds nothing."""
    return {
        member: {k: v for k, v in made.items() if k != "generated_at"}
        for member, made in exported.items()
    }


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
        "export": _undated(json.loads(json.dumps(exported, default=str))),
        "books": _values(settings.books_file.read_text()),
    }


MADE_IN = "America/Los_Angeles"
"""Where the households were made: their stored moments are that zone's noon of the
household's day, which is another day at UTC+14, where CI also runs the suite."""


@pytest.fixture
def made_in(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeClock]:
    """The clock as it read when the households were made, in the zone they were made in."""
    monkeypatch.setenv("TZ", MADE_IN)
    time.tzset()
    yield FakeClock(household.noon(household.TODAY))
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize("name", HOUSEHOLDS)
def test_every_ruling_binds_after_the_upgrade_as_before(
    tmp_path: Path, made_in: FakeClock, name: str
) -> None:
    """The household as the code before left it, recomputed on the code as it is."""
    kept = FIXTURES / name
    data = tmp_path / DATA
    shutil.copytree(kept / DATA, data)
    ledger = None
    if (kept / LEDGER).exists():
        ledger = tmp_path / LEDGER
        shutil.copyfile(kept / LEDGER, ledger)
    settings = Settings.in_directory(data, ledger=ledger)
    books = keeper_of(settings, made_in).status.books
    assert books is not None
    before = json.loads((kept / "capture.json").read_text())
    before["export"] = _undated(before["export"])
    after = capture(settings, books)

    finer = list(before.get("finer", []))

    # Nothing that identifies or binds moved: every ruling and the rows it names, every
    # entry's ids, flag and source, every reason a change does or does not hold, every row's
    # words and decision, and the export another program reads, value for value. A split on
    # record with a share finer than its currency's places is among them: it stands as it was
    # given, as a bank's finer amount does; only new typing is held to the places.
    for key in ("rulings", "rows", "entries", "pile", "amended", "by_hand", "export"):
        assert after[key] == before[key], key
    for review_id in finer:
        decision = books.decisions[review_id]
        assert str(decision.state) == "reviewed"
        assert decision.reason is None
        assert decision.parts is not None
        assert Decimal("0.505") in {share for _, share in decision.parts}
    # The books say the same, amounts written as their values: only how they are written may
    # differ, padded to their currency's places, and words reworded since (`REWORDED`).
    for was, now in REWORDED:
        before["books"] = was.sub(now, before["books"])
    assert after["books"] == before["books"]
    actions = {row[4] for row in after["rulings"]}
    assert {"account", "split"} <= actions or name == "upgrade_reconnect"
    if name == "upgrade_household":
        assert {"count", "enter", "reject"} <= actions
    if name == "upgrade_carried":
        assert finer
        assert "reopen" in actions
        text = settings.books_file.read_text()
        assert "-1.005 USD" in text or "1.005 USD" in text
        assert "2000.00 USD" in text


def made(out: Path, name: str) -> None:
    """One household of `HOUSEHOLDS`, as the code on the path leaves it, kept in `out`."""
    import tempfile

    folder = out / name
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as directory:
        settings, keeper = HOUSEHOLDS[name](Path(directory), FakeClock(household.NOW))
        books = keeper.status.books
        assert books is not None
        captured = capture(settings, books)
        if name == "upgrade_carried":
            captured["finer"] = sorted(
                r
                for r, d in books.decisions.items()
                if d.parts and any(_finer_than_a_cent(share) for _, share in d.parts[:-1])
            )
        shutil.copytree(
            settings.data_dir,
            folder / DATA,
            ignore=shutil.ignore_patterns(*LEFT, "*.sqlite3-wal", "*.sqlite3-shm"),
        )
        for source in settings.data_dir.glob("*.sqlite3"):
            # Through sqlite's own backup, whatever its journal still holds.
            (folder / DATA / source.name).unlink()
            with (
                sqlite3.connect(source) as found,
                sqlite3.connect(folder / DATA / source.name) as copy,
            ):
                found.backup(copy)
        if settings.ledger is not None:
            shutil.copyfile(settings.ledger, folder / LEDGER)
        manifest = folder / DATA / "ledger-base" / "manifest.json"
        if manifest.exists():
            # Where the ledger was imported from, a directory of the machine that made it.
            kept = json.loads(manifest.read_text())
            kept["source"] = "/zq/kept-before/main.beancount"
            manifest.write_text(json.dumps(kept, indent=2) + "\n")
    (folder / "capture.json").write_text(json.dumps(captured, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    if os.environ.get("TZ") != MADE_IN:
        sys.exit(f"Make the households in the zone they are recomputed in: TZ={MADE_IN}.")
    for each in sys.argv[2:] or HOUSEHOLDS:
        made(Path(sys.argv[1]), each)
