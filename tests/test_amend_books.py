"""Changing a row reaches the books at the next recompute, through the member's own desk, as
a page or the app would make it (docs/editing.md)."""

import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from beancount.core.data import Transaction

from hearth.disclosure import Concealed, Disclosure
from hearth.members import find
from hearth.review.desk import ReviewDesk
from hearth.review.overlay import AMENDED, NOTE, WAS_PAYEE
from hearth.review.rulings import Part, RulingStore
from tests import household
from tests.books_file import holds_the_books
from tests.conftest import FakeClock, World

ROW = "casey-row-1"
"""Casey's row nothing was suggested for, -23.45 on Casey's checking."""


def desk_of(world: World, username: str) -> tuple[ReviewDesk, sqlite3.Connection]:
    conn = world.connect()
    viewer = find(conn, username)
    assert viewer is not None
    desk = Disclosure.load(conn, viewer, world.bookkeeper.status).review_desk(
        RulingStore(conn), world.clock
    )
    return desk, conn


def row_in_books(world: World) -> Transaction:
    found = world.bookkeeper.status.books
    assert found is not None
    (entry,) = [
        e for e in found.entries if isinstance(e, Transaction) and e.meta.get("review-id") == ROW
    ]
    return entry


def test_a_split_and_its_words_are_in_the_books_and_put_back_leaves_them(world: World) -> None:
    desk, conn = desk_of(world, "casey")
    try:
        desk.amend(
            ROW,
            version=desk.version(ROW),
            says=desk.item(ROW).item.says,
            parts=[
                Part("Expenses:Tapestries", Decimal("-20.00"), "USD"),
                Part("Liabilities:Zq:CaseyLoan", None, "USD"),
            ],
            words={"payee": "Payee Tidied Tayra", "note": "Two things at once"},
        )
    finally:
        conn.close()
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure

    entry = row_in_books(world)
    assert entry.flag == "*"
    assert [(p.account, p.units and p.units.number) for p in entry.postings] == [
        ("Assets:Zq:CaseyChecking", Decimal("-23.45")),
        ("Expenses:Tapestries", Decimal("20.00")),
        ("Liabilities:Zq:CaseyLoan", Decimal("3.45")),
    ]
    assert entry.payee == "Payee Tidied Tayra"
    assert entry.meta[WAS_PAYEE] == household.PILE[0][1]
    assert entry.meta[NOTE] == "Two things at once"
    assert AMENDED in entry.meta
    found = world.bookkeeper.status.books
    assert found is not None
    holds_the_books(world.settings.books_file, found)

    desk, conn = desk_of(world, "casey")
    try:
        desk.put_back(ROW, version=desk.version(ROW), says=desk.item(ROW).item.says)
    finally:
        conn.close()
    world.recompute()

    entry = row_in_books(world)
    assert entry.flag == "!"
    assert [p.account for p in entry.postings] == [
        "Assets:Zq:CaseyChecking",
        household.UNRESOLVED,
    ]
    assert entry.payee == household.PILE[0][1]
    assert NOTE not in entry.meta
    assert AMENDED not in entry.meta


@pytest.mark.parametrize("username", ["avery", "blake"])
def test_nobody_else_changes_a_members_row_whatever_is_shared(world: World, username: str) -> None:
    from hearth.sharing import Facet

    world.choose("casey", frozenset(Facet))
    desk, conn = desk_of(world, username)
    try:
        before = RulingStore(conn).newest()
        with pytest.raises(Concealed):
            desk.amend(ROW, version=0, says="x", words={"note": "not mine"})
        with pytest.raises(Concealed):
            desk.put_back(ROW, version=0, says="x")
        assert RulingStore(conn).newest() == before
    finally:
        conn.close()


CROSS_LEDGER = """option "operating_currency" "USD"
2026-01-01 open Assets:Zq:AverySolo USD
2026-01-01 open Assets:Zq:BlakeSolo USD
2026-01-01 open Expenses:Zq:Fun USD
2026-01-01 open Equity:Zq:Opening USD
2026-01-02 * "Opening"
  Assets:Zq:AverySolo  1000.00 USD
  Assets:Zq:BlakeSolo  1000.00 USD
  Equity:Zq:Opening
2026-02-01 ! "Avery to Blake" "a transfer the ledger set aside"
  review-id: "cross-1"
  review-group: "Transfers"
  Assets:Zq:AverySolo  -50.00 USD
  Assets:Zq:BlakeSolo
"""
"""A household ledger holding a row it set aside from Avery's account to Blake's."""


def test_no_member_changes_a_row_whose_other_side_is_another_members(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery may not book Blake's side of Avery's transfer elsewhere, nor give it words: the
    desk refuses, and a ruling recorded anyway decides nothing at the recompute, so Blake's
    account keeps its posting and none of Avery's words."""
    from beancount.core.data import Transaction as Entry

    from hearth import accounts, auth, books, db
    from hearth.config import Settings
    from hearth.disclosure import may_learn, rulings_in
    from hearth.review.desk import NotTheirs
    from hearth.review.rulings import Action, Scope
    from tests.conftest import password_of

    clock.now = household.noon(date(2026, 3, 1))
    (tmp_path / "led").mkdir()
    ledger = tmp_path / "led" / "main.beancount"
    ledger.write_text(CROSS_LEDGER)
    settings = Settings.in_directory(tmp_path / "data", ledger=ledger)
    db.initialise(settings.database)
    conn = db.connect(settings.database)
    ids = {}
    try:
        for username in ("avery", "blake"):
            member, _ = auth.create_member(
                conn,
                actor=None,
                username=username,
                display_name=username.title(),
                is_admin=username == "avery",
                password=password_of(username),
                now=clock(),
            )
            ids[username] = member.id
        for name, owner in (("AverySolo", "avery"), ("BlakeSolo", "blake")):
            accounts.claim(
                conn,
                ledger_account=f"Assets:Zq:{name}",
                name=name,
                owners=[ids[owner]],
                now=clock(),
            )
    finally:
        conn.close()
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)

    conn = db.connect(settings.database)
    try:
        viewer = find(conn, "avery")
        assert viewer is not None
        desk = Disclosure.load(conn, viewer, keeper.status).review_desk(RulingStore(conn), clock)
        item = desk.item("cross-1").item
        with pytest.raises(NotTheirs):
            desk.amend(
                "cross-1",
                version=desk.version("cross-1"),
                says=item.says,
                category="Expenses:Zq:Fun",
                words={"payee": "Renamed by Avery", "note": "note by Avery"},
            )
        RulingStore(conn).record(
            member_id=ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.ACCOUNT,
            account="Expenses:Zq:Fun",
            note=None,
            rows={"cross-1": None},
            says={"cross-1": item.says},
            at=clock(),
            words={"payee": "Renamed by Avery"},
        )
    finally:
        conn.close()
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure

    found = keeper.status.books
    assert found is not None
    (entry,) = [
        e for e in found.entries if isinstance(e, Entry) and e.meta.get("review-id") == "cross-1"
    ]
    assert [p.account for p in entry.postings] == ["Assets:Zq:AverySolo", "Assets:Zq:BlakeSolo"]
    assert entry.payee == "Avery to Blake"
    assert entry.flag == "!"


@pytest.mark.parametrize("trial", range(5))
def test_two_saves_from_one_showing_at_the_same_moment_keep_one(world: World, trial: int) -> None:
    """Two windows save the row from the one version, released together by a barrier: the
    version is checked again inside the transaction that records a save, so one is kept and
    the other is told the row changed since."""
    import threading

    from hearth.review.desk import Changed

    desks = [desk_of(world, "casey") for _ in range(2)]
    version = desks[0][0].version(ROW)
    says = desks[0][0].item(ROW).item.says
    before = RulingStore(desks[0][1]).newest()
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def save(desk: ReviewDesk, category: str) -> None:
        barrier.wait()
        try:
            desk.amend(ROW, version=version, says=says, category=category)
            outcomes.append("saved")
        except Changed:
            outcomes.append("changed")

    threads = [
        threading.Thread(target=save, args=(desk, category))
        for (desk, _), category in zip(
            desks, ("Expenses:Tapestries", "Expenses:Kites"), strict=True
        )
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(outcomes) == ["changed", "saved"]
    assert RulingStore(desks[0][1]).newest() == before + 1
    for _, conn in desks:
        conn.close()


def test_a_save_whose_showing_moved_on_while_it_was_asked_is_refused_inside_the_transaction(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The moment between the desk asking which ruling is newest and recording the save: a
    save another window recorded in it is found by the transaction itself."""
    from hearth.review.desk import Changed

    (first, one), (second, two) = desk_of(world, "casey"), desk_of(world, "casey")
    version = first.version(ROW)
    says = first.item(ROW).item.says
    first.amend(ROW, version=version, says=says, category="Expenses:Tapestries")
    monkeypatch.setattr(second, "version", lambda _review_id: version)

    with pytest.raises(Changed):
        second.amend(ROW, version=version, says=says, category="Expenses:Kites")
    with pytest.raises(Changed):
        second.put_back(ROW, version=version, says=says)
    one.close()
    two.close()


JOINT_LEDGER = """option "operating_currency" "USD"
2026-01-01 open Assets:Zq:AverySolo USD
2026-01-01 open Assets:Zq:Joint USD
2026-01-01 open Expenses:Zq:Food USD
2026-01-01 open Equity:Zq:Opening USD
2026-01-01 open Equity:Review:Unresolved USD
2026-01-02 * "Opening"
  Assets:Zq:AverySolo  1000.00 USD
  Assets:Zq:Joint      1000.00 USD
  Equity:Zq:Opening
2026-02-02 ! "Joint grocer" ""
  review-id: "joint-1"
  review-group: "Groceries"
  Assets:Zq:Joint  -30.00 USD
  Equity:Review:Unresolved
"""
"""A household ledger holding a row of the joint account it set aside."""


@pytest.mark.parametrize("blake_first", [False, True], ids=["avery first", "blake first"])
def test_a_part_on_one_owners_own_account_stays_and_the_other_owner_sees_only_where_it_is_not(
    tmp_path: Path, clock: FakeClock, blake_first: bool
) -> None:
    """Avery splits the joint row, part of it onto Avery's own account, before or after
    Blake booked it. Blake cannot book it away, at the desk or by a ruling recorded anyway;
    the books keep Avery's part; and Blake's journal shows the row, Blake's own sides of it,
    and that the rest went to another account, never which."""
    from beancount.core.data import Transaction as Entry

    from hearth import accounts, auth, books, db
    from hearth.config import Settings
    from hearth.disclosure import may_learn, rulings_in
    from hearth.disclosure.journal import Filter
    from hearth.review.desk import NotTheirs
    from hearth.review.rulings import Action, Scope
    from tests.conftest import password_of

    clock.now = household.noon(date(2026, 3, 1))
    (tmp_path / "led").mkdir()
    ledger = tmp_path / "led" / "main.beancount"
    ledger.write_text(JOINT_LEDGER)
    settings = Settings.in_directory(tmp_path / "data", ledger=ledger)
    db.initialise(settings.database)
    conn = db.connect(settings.database)
    ids = {}
    try:
        for username in ("avery", "blake"):
            member, _ = auth.create_member(
                conn,
                actor=None,
                username=username,
                display_name=username.title(),
                is_admin=username == "avery",
                password=password_of(username),
                now=clock(),
            )
            ids[username] = member.id
        accounts.claim(
            conn,
            ledger_account="Assets:Zq:AverySolo",
            name="Avery Tarsier Own",
            owners=[ids["avery"]],
            now=clock(),
        )
        accounts.claim(
            conn,
            ledger_account="Assets:Zq:Joint",
            name="Shared Joint",
            owners=[ids["avery"], ids["blake"]],
            now=clock(),
        )
    finally:
        conn.close()
    establish = books.from_household(settings, rulings=rulings_in, learns=may_learn)
    keeper = books.Bookkeeper(establish, clock)
    keeper.recompute(wait=True)

    def desk(username: str) -> tuple[ReviewDesk, sqlite3.Connection]:
        conn = db.connect(settings.database)
        viewer = find(conn, username)
        assert viewer is not None
        return Disclosure.load(conn, viewer, keeper.status).review_desk(
            RulingStore(conn), clock
        ), conn

    def book_as_blake() -> None:
        blakes, conn = desk("blake")
        try:
            blakes.set_account("joint-1", "Expenses:Zq:Food")
        finally:
            conn.close()
        keeper.recompute(wait=True)

    if blake_first:
        book_as_blake()
    averys, conn = desk("avery")
    try:
        averys.amend(
            "joint-1",
            version=averys.version("joint-1"),
            says=averys.item("joint-1").item.says,
            parts=[
                Part("Expenses:Zq:Food", Decimal("-20.00"), "USD"),
                Part("Assets:Zq:AverySolo", None, "USD"),
            ],
        )
    finally:
        conn.close()
    keeper.recompute(wait=True)

    blakes, conn = desk("blake")
    try:
        with pytest.raises(NotTheirs):
            blakes.set_account("joint-1", "Expenses:Zq:Food")
        item = blakes.item("joint-1").item
        RulingStore(conn).record(
            member_id=ids["blake"],
            scope=Scope.ROW,
            group=None,
            action=Action.ACCOUNT,
            account="Expenses:Zq:Food",
            note=None,
            rows={"joint-1": None},
            says={"joint-1": item.says},
            at=clock(),
        )
    finally:
        conn.close()
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure

    found = keeper.status.books
    assert found is not None
    (entry,) = [
        e for e in found.entries if isinstance(e, Entry) and e.meta.get("review-id") == "joint-1"
    ]
    assert [p.account for p in entry.postings] == [
        "Assets:Zq:Joint",
        "Expenses:Zq:Food",
        "Assets:Zq:AverySolo",
    ]
    conn = db.connect(settings.database)
    try:
        blake = find(conn, "blake")
        assert blake is not None
        journal = Disclosure.load(conn, blake, keeper.status).journal(Filter(), offset=0, limit=100)
    finally:
        conn.close()
    (shown,) = [e for e in journal.window if e.amount == Decimal("-30.00")]
    named = {side.account.name for side in shown.sides if side.account is not None}
    assert named == {"Shared Joint"}
    assert [side.elsewhere for side in shown.sides if side.elsewhere] == [True]
    assert "Avery Tarsier Own" not in repr(journal)
    assert "AverySolo" not in repr(journal)


@pytest.mark.parametrize("claimed", [True, False], ids=["another member's", "nobody's"])
def test_a_row_onto_an_account_not_ones_own_is_reviewed_by_accepting_it_as_proposed(
    tmp_path: Path, clock: FakeClock, claimed: bool
) -> None:
    """The household's ledger set aside a row from Avery's account to Blake's, or to one
    nobody has claimed. Avery accepts it as proposed, which moves nothing off the other
    account: the books hold it reviewed, posted exactly as proposed."""
    from beancount.core.data import Transaction as Entry

    from hearth import accounts, auth, books, db
    from hearth.config import Settings
    from hearth.disclosure import may_learn, rulings_in
    from tests.conftest import password_of

    clock.now = household.noon(date(2026, 3, 1))
    (tmp_path / "led").mkdir()
    ledger = tmp_path / "led" / "main.beancount"
    ledger.write_text(CROSS_LEDGER)
    settings = Settings.in_directory(tmp_path / "data", ledger=ledger)
    db.initialise(settings.database)
    conn = db.connect(settings.database)
    ids = {}
    try:
        for username in ("avery", "blake"):
            member, _ = auth.create_member(
                conn,
                actor=None,
                username=username,
                display_name=username.title(),
                is_admin=username == "avery",
                password=password_of(username),
                now=clock(),
            )
            ids[username] = member.id
        accounts.claim(
            conn, ledger_account="Assets:Zq:AverySolo", name="A", owners=[ids["avery"]], now=clock()
        )
        if claimed:
            accounts.claim(
                conn,
                ledger_account="Assets:Zq:BlakeSolo",
                name="B",
                owners=[ids["blake"]],
                now=clock(),
            )
    finally:
        conn.close()
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)

    conn = db.connect(settings.database)
    try:
        viewer = find(conn, "avery")
        assert viewer is not None
        desk = Disclosure.load(conn, viewer, keeper.status).review_desk(RulingStore(conn), clock)
        accepted = desk.accept("cross-1", "Assets:Zq:BlakeSolo")
        assert accepted.ruling is not None
    finally:
        conn.close()
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure

    found = keeper.status.books
    assert found is not None
    (entry,) = [
        e for e in found.entries if isinstance(e, Entry) and e.meta.get("review-id") == "cross-1"
    ]
    assert entry.flag == "*"
    assert [p.account for p in entry.postings] == ["Assets:Zq:AverySolo", "Assets:Zq:BlakeSolo"]
