"""A sync, or a confirmed mapping, is for what it changes in the books: each ends with the books
holding what it brought, or with an honest account of why they do not.

`hearth plaid sync` run by hand recomputes as `hearth serve`'s morning sync does, through the
same path (``hearth.refresh``), and a serving hearth takes in what it brought without waiting
for the morning. A recompute that fails is said to have failed, by the command and by the
pages, and the previous books stay, labelled with their time. Everything here is invented.
"""

import sqlite3
import time
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from hearth import books, cli, db
from hearth.books import Books
from hearth.disclosure import may_learn, rulings_in
from hearth.native.doorway import Doorway
from hearth.native.worker import Worker
from hearth.plaid import cli as plaid_cli
from hearth.plaid import feed
from hearth.plaid.fake import FakeTransaction
from hearth.plaid.feed import Feed
from hearth.plaid.holdings import price_holdings
from hearth.plaid.registry import Registry
from hearth.review.ids import plaid_review_id
from hearth.review.rulings import Action, RulingStore, Scope
from tests.conftest import FakeClock
from tests.firstday import PATHS, WILLOWMERE, FirstDay, first_day, shown, until_booked
from tests.test_positions import BROKERAGE, CHECKING, FERNHILL

PAYEE = "Thistlewood Grocer"
"""An invented shop the bank posts a new row from, after the accounts were mapped."""


@pytest.fixture
def mapped(tmp_path: Path, clock: FakeClock) -> FirstDay:
    """A household that connected its bank and confirmed where each account goes, whose books
    hold it, a while before the bank posts anything new."""
    fresh = first_day(tmp_path, clock)
    fresh.link("avery", WILLOWMERE.id)
    fresh.map(fresh.signed_in("avery"), PATHS)
    until_booked(fresh, PATHS["6616"])
    fresh.bookkeeper.recompute(wait=True)
    clock.advance(timedelta(minutes=15))
    return fresh


@pytest.fixture
def watching(mapped: FirstDay) -> Iterator[FirstDay]:
    """The household's `hearth serve`, watching for a change made by another process."""
    stop = mapped.bookkeeper.recompute_on_change(every=0.01)
    try:
        yield mapped
    finally:
        stop.set()


def post(fresh: FirstDay, payee: str = PAYEE, amount: str = "18.40") -> None:
    """The bank posts a new row on checking, and reports the balance it leaves."""
    (item_id,) = fresh.plaid.items()
    fresh.plaid.change(
        item_id,
        "added",
        FakeTransaction(payee, Decimal(amount), fresh.clock().astimezone().date()),
        "chk",
    )
    fresh.plaid.report(item_id, "chk", Decimal("4130") - Decimal(amount))


def sync_by_hand(fresh: FirstDay) -> int:
    """`hearth plaid sync --approved`, as a member runs it beside the serving hearth: a process
    of its own, with books of its own, over the same two databases."""
    return plaid_cli.sync(
        fresh.settings,
        fresh.setup,
        fresh.clock,
        books.from_household(fresh.settings, rulings=rulings_in, learns=may_learn),
    )


def holding(found: Books | None, payee: str = PAYEE) -> bool:
    return found is not None and any(getattr(e, "payee", None) == payee for e in found.entries)


def until_holding(fresh: FirstDay, payee: str = PAYEE) -> Books:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        found = fresh.bookkeeper.status.books
        if holding(found, payee) and not fresh.bookkeeper.status.recomputing:
            assert found is not None
            return found
        time.sleep(0.01)
    raise AssertionError(f"{payee} never reached the serving hearth's books")


def test_a_sync_by_hand_leaves_the_books_holding_what_it_fetched(
    mapped: FirstDay, capsys: pytest.CaptureFixture[str]
) -> None:
    before = mapped.settings.books_file.read_text()
    post(mapped)

    assert sync_by_hand(mapped) == 0

    written = mapped.settings.books_file.read_text()
    assert written != before
    assert PAYEE in written
    said = capsys.readouterr().out
    assert ": complete, 1 page(s), +1 ~0 -0" in said
    at = mapped.clock().astimezone()
    assert f"The books hold what was fetched now: recomputed {at:%Y-%m-%d %H:%M}" in said
    assert str(mapped.settings.books_file) in said


def test_a_connection_whose_token_cannot_be_opened_is_said_not_to_have_synced(
    mapped: FirstDay, capsys: pytest.CaptureFixture[str]
) -> None:
    (item_id,) = mapped.plaid.items()
    conn = mapped.connect()
    try:
        conn.execute(
            "UPDATE vault_token SET ciphertext = zeroblob(64) WHERE item_id = ?", (item_id,)
        )
    finally:
        conn.close()
    post(mapped)

    assert sync_by_hand(mapped) == plaid_cli.FAILED

    said = capsys.readouterr().out
    assert f"{item_id}: could not be synced; hearth.log says why" in said
    assert "No working connection" not in said
    assert "The books hold what was fetched" not in said
    assert "Nothing was fetched, so the books hold nothing new: recomputed" in said
    assert PAYEE not in said
    assert PAYEE not in mapped.settings.books_file.read_text()


def test_the_books_are_said_to_hold_only_what_the_connections_that_synced_fetched(
    tmp_path: Path, clock: FakeClock, capsys: pytest.CaptureFixture[str]
) -> None:
    fresh = first_day(tmp_path, clock, institutions=(WILLOWMERE, FERNHILL))
    unopenable = fresh.link("avery", FERNHILL.id)
    fresh.link("avery", WILLOWMERE.id)
    fresh.map(fresh.signed_in("avery"), {**PATHS, "3131": CHECKING, "4242": BROKERAGE})
    until_booked(fresh, PATHS["6616"])
    clock.advance(timedelta(minutes=15))
    conn = fresh.connect()
    try:
        conn.execute(
            "UPDATE vault_token SET ciphertext = zeroblob(64) WHERE item_id = ?", (unopenable,)
        )
    finally:
        conn.close()
    (synced,) = [item for item in fresh.plaid.items() if item != unopenable]
    fresh.plaid.change(
        synced,
        "added",
        FakeTransaction(PAYEE, Decimal("18.40"), clock().astimezone().date()),
        "chk",
    )
    fresh.plaid.report(synced, "chk", Decimal("4111.60"))

    assert sync_by_hand(fresh) == plaid_cli.FAILED

    said = capsys.readouterr().out
    assert f"{unopenable}: could not be synced; hearth.log says why" in said
    assert f"{synced}: complete, 1 page(s), +1 ~0 -0" in said
    assert "The books hold what was fetched from the connections that synced now" in said
    assert PAYEE in fresh.settings.books_file.read_text()


def test_the_serving_hearth_shows_what_a_sync_by_hand_fetched(watching: FirstDay) -> None:
    post(watching)
    assert not holding(watching.bookkeeper.status.books)

    sync_by_hand(watching)

    until_holding(watching)
    assert PAYEE in shown(watching.signed_in("avery").get("/you").text)


def counting(fresh: FirstDay) -> tuple[books.Bookkeeper, list[datetime]]:
    """A serving hearth's bookkeeper over `fresh`, with every recompute it makes, once it has
    made its first."""
    established: list[datetime] = []
    establish = books.from_household(fresh.settings, rulings=rulings_in, learns=may_learn)

    def counted(now: datetime) -> Books:
        established.append(now)
        return establish(now)

    keeper = books.Bookkeeper(
        counted,
        fresh.clock,
        standing=lambda: books.standing(fresh.settings),
        syncing=lambda now: books.syncing(fresh.settings, now),
    )
    keeper.recompute(wait=True)
    return keeper, established


def looks(keeper: books.Bookkeeper, times: int = 3) -> None:
    """The serving hearth's watcher looking `times` times in a row, as it does every few
    seconds (``Bookkeeper.recompute_on_change``), each recompute it starts in place before the
    next look: as many looks as it takes to see anything settled twice, and one more."""
    seen = keeper.look(wait=True)
    for _ in range(times - 1):
        seen = keeper.look(seen, wait=True)


def test_a_change_the_serving_hearth_made_and_recomputed_is_not_recomputed_again(
    mapped: FirstDay,
) -> None:
    keeper, established = counting(mapped)
    looks(keeper)
    assert len(established) == 1

    post(mapped)
    sync_by_hand(mapped)
    looks(keeper)

    assert holding(keeper.status.books)
    assert len(established) == 2
    looks(keeper)
    assert len(established) == 2


@pytest.mark.parametrize(
    "step",
    ["record_accounts", "record_balances", "finish", "synced"],
)
def test_a_sync_looked_at_halfway_is_never_taken_up_half_written(
    mapped: FirstDay, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """However far apart a sync's steps are, as a real bank's pages are over the network, the
    watcher looking twice and more between two of them sees nothing settled, so the books are
    recomputed once, when the sync has ended, never on half of it."""
    keeper, established = counting(mapped)
    halfway: list[int] = []
    owner = Registry if step in ("record_accounts", "synced") else Feed
    original = getattr(owner, step)

    def looked_at_first(self: object, *given: object, **named: object) -> object:
        looks(keeper)
        halfway.append(len(established))
        return original(self, *given, **named)

    monkeypatch.setattr(owner, step, looked_at_first)
    post(mapped)
    sync_by_hand(mapped)
    looks(keeper)

    assert halfway
    assert set(halfway) == {1}
    assert holding(keeper.status.books)
    assert len(established) == 2


def test_a_sync_whose_process_has_gone_holds_nothing_back(mapped: FirstDay) -> None:
    """A run left running by a process that died is under way no more: nothing will finish
    it, so what changes beside it is taken up as ever."""
    keeper, established = counting(mapped)
    # A run only a crash leaves, which nothing in hearth writes, of an Item no sync of this
    # test touches, so nothing closes it as interrupted.
    conn = feed.connect(mapped.settings.feed_database)
    try:
        conn.execute(
            "INSERT INTO feed_run (item_id, started_at, outcome, from_start, heartbeat_at, owner)"
            " VALUES ('item-zq-gone', ?, 'running', 0, ?, '999999999@gone')",
            (mapped.clock().isoformat(), mapped.clock().isoformat()),
        )
    finally:
        conn.close()
    post(mapped)
    sync_by_hand(mapped)
    looks(keeper)

    assert holding(keeper.status.books)
    assert len(established) == 2


def test_a_run_whose_lease_has_lapsed_holds_nothing_back(mapped: FirstDay) -> None:
    """A run this live process started two days ago and never finished, its thread hung: the
    feed reads it as interrupted and lets the next sync take its Item (`Feed.start_run`), and
    nothing else waits on it either."""
    keeper, established = counting(mapped)
    with Feed.open(mapped.settings.feed_database) as found:
        # Of an Item no sync of this test touches, so nothing closes it as interrupted.
        hung = found.start_run("item-zq-hung", now=mapped.clock() - timedelta(days=2))
    assert hung is not None
    assert not books.syncing(mapped.settings, mapped.clock())

    post(mapped)
    sync_by_hand(mapped)
    looks(keeper)

    assert holding(keeper.status.books)
    assert len(established) == 2


def test_a_sync_that_could_not_record_its_end_holds_nothing_back(
    mapped: FirstDay, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sync whose Item's last sync could not be written, the database busy say, is stopped
    and its run closed as interrupted, so nothing waits on it; what it wrote before is taken up
    as any change is."""
    keeper, established = counting(mapped)

    def busy(self: Registry, item_id: str, *, at: datetime, history: str | None) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(Registry, "synced", busy)
    post(mapped)
    assert sync_by_hand(mapped) != 0
    monkeypatch.undo()

    (item_id,) = mapped.plaid.items()
    with Feed.open(mapped.settings.feed_database) as found:
        newest = found.runs(item_id, now=mapped.clock())[0]
    assert newest.outcome is feed.Outcome.INTERRUPTED

    assert not books.syncing(mapped.settings, mapped.clock())
    assert books.standing(mapped.settings) == books.standing(mapped.settings)
    looks(keeper)
    assert len(established) == 2


def test_a_removed_connections_run_holds_nothing_back(mapped: FirstDay) -> None:
    """A run of a connection that has been removed, still holding its Item, says nothing of
    the household's books."""
    (item_id,) = mapped.plaid.items()
    with Feed.open(mapped.settings.feed_database) as found:
        assert found.start_run(item_id, now=mapped.clock()) is not None
    assert books.syncing(mapped.settings, mapped.clock())
    conn = mapped.connect()
    try:
        conn.execute("UPDATE plaid_items SET state = 'removed' WHERE item_id = ?", (item_id,))
    finally:
        conn.close()

    assert not books.syncing(mapped.settings, mapped.clock())


def test_where_things_stand_is_the_same_while_a_sync_writes(mapped: FirstDay) -> None:
    """While a sync holds its Item, where things stand is still a plain value, the same each
    time it is asked while nothing is written, as the doorway's slow screens and matching key
    their work on it; only the watcher asks whether a sync is writing."""
    (item_id,) = mapped.plaid.items()
    with Feed.open(mapped.settings.feed_database) as found:
        assert found.start_run(item_id, now=mapped.clock()) is not None

    assert books.syncing(mapped.settings, mapped.clock())
    assert books.standing(mapped.settings) == books.standing(mapped.settings)


@pytest.fixture
def demo_household() -> Iterator[cli._DemoHousehold]:
    with cli._demo_household(first_review=False, as_of=date(2026, 10, 15)) as found:
        yield found


def test_the_demo_settles(demo_household: cli._DemoHousehold) -> None:
    """`hearth demo` keeps its ledger in its data folder, beside its databases, whose
    connections come and go each moment: where things stand is the same while nothing that
    a recompute reads changes, and no sync is writing."""
    settings = demo_household.settings
    books.from_household(settings, rulings=rulings_in, learns=may_learn)(demo_household.clock())
    first = books.standing(settings)
    # A connection as hearth opens one, in write-ahead logging, held open: SQLite keeps its log
    # and shared memory beside the database, in the ledger's folder, until it closes.
    conn = db.connect(settings.database)
    try:
        conn.execute("SELECT count(*) FROM members").fetchone()
        beside = {found.name for found in settings.data_dir.iterdir()}
        assert f"{settings.database.name}-wal" in beside
        during = books.standing(settings)
    finally:
        conn.close()

    assert during == first
    assert books.standing(settings) == first
    assert not books.syncing(settings, demo_household.clock())


def test_a_ledgers_own_file_named_as_a_databases_companion_is_watched(
    demo_household: cli._DemoHousehold,
) -> None:
    """Only what SQLite keeps beside a database there is passed over: a file of the ledger's
    folder named so, with no database of its name beside it, is one an include may find."""
    settings = demo_household.settings
    first = books.standing(settings)
    (settings.data_dir / "notes-journal").write_text('2026-10-01 note Assets:Zq "Zq"\n')

    assert books.standing(settings) != first


def answered(door: Doorway, screen: str) -> dict[str, object]:
    """A slow screen's answer once its worker has it, asked again as the app asks."""
    for _ in range(3000):
        answer = door.answer(screen, {})
        if answer.get("state") != "loading":
            return answer
        time.sleep(0.01)
    raise AssertionError(f"{screen} was never worked out")


def test_the_matching_screen_answers_while_a_sync_writes_and_after(
    demo_household: cli._DemoHousehold,
) -> None:
    """The matching screen is worked out off the wire and keyed on where things stand: it
    answers while a sync holds an Item, and again once the sync has ended."""
    settings = demo_household.settings
    clock = FakeClock(demo_household.clock())
    keeper = books.Bookkeeper(demo_household.establish, clock)
    keeper.recompute(wait=True)
    door = Doorway(settings, keeper, "avery", worker=Worker(), clock=clock)
    conn = db.connect(settings.database)
    try:
        (item_id, *_) = [item.item_id for item in Registry(conn).all_items()]
    finally:
        conn.close()
    with Feed.open(settings.feed_database) as found:
        run = found.start_run(item_id, now=clock())
        assert run is not None

        during = answered(door, "matching")
        found.finish(run, feed.Outcome.COMPLETE, now=clock())
    after = answered(door, "matching")

    assert during.get("state") == "ready"
    assert after.get("state") == "ready"


def test_holdings_looked_at_halfway_are_never_taken_up_half_written(
    brokerage: FirstDay, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asking for holdings writes each brokerage's report, then their prices, outside any
    sync's run: the watcher looking between them sees a write under way and takes up nothing,
    until all of it is written."""
    keeper, established = counting(brokerage)
    halfway: list[tuple[int, bool]] = []
    original = Feed.record_holdings

    def looked_at_after(self: Feed, *given: object, **named: object) -> None:
        original(self, *given, **named)  # type: ignore[arg-type]
        looks(keeper)
        halfway.append((len(established), books.syncing(brokerage.settings, brokerage.clock())))

    monkeypatch.setattr(Feed, "record_holdings", looked_at_after)
    conn = brokerage.connect()
    try:
        price_holdings(conn, brokerage.settings.feed_database, brokerage.setup, brokerage.clock)
    finally:
        conn.close()

    assert halfway
    assert set(halfway) == {(1, True)}
    assert not books.syncing(brokerage.settings, brokerage.clock())
    looks(keeper)
    assert len(established) == 2


@pytest.fixture
def brokerage(tmp_path: Path, clock: FakeClock) -> FirstDay:
    """A household with a bank account and a brokerage, both mapped and in the books."""
    fresh = first_day(tmp_path, clock, institutions=(FERNHILL,))
    fresh.link("avery", FERNHILL.id)
    fresh.map(fresh.signed_in("avery"), {"3131": CHECKING, "4242": BROKERAGE})
    until_booked(fresh, BROKERAGE)
    fresh.bookkeeper.recompute(wait=True)
    clock.advance(timedelta(minutes=15))
    return fresh


def move_the_transfer_onto_the_brokerage(fresh: FirstDay) -> None:
    """A ruling that counts checking's transfer onto the brokerage, whose holdings already
    hold it: the books no longer add up to what the brokerage reported, so no recompute can
    trust them (``tests.test_positions``). Recorded as the desk recorded such a ruling before it
    refused one, with no recompute after it."""
    conn = fresh.connect()
    try:
        registry = Registry(conn)
        (checking,) = [
            a.account_id
            for item in registry.all_items()
            for a in registry.accounts_of(item.item_id)
            if a.mask == "3131"
        ]
    finally:
        conn.close()
    with Feed.open(fresh.settings.feed_database) as found:
        (row,) = found.transactions(checking)
    review_id = plaid_review_id(row.transaction_id)
    (item,) = [i for i in fresh.books().pile if i.review_id == review_id]
    conn = fresh.connect()
    try:
        RulingStore(conn).record(
            member_id=fresh.member_ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.ACCOUNT,
            account=BROKERAGE,
            note=None,
            rows={review_id: item.proposed},
            says={review_id: item.says},
            at=fresh.clock(),
        )
    finally:
        conn.close()


def test_a_sync_whose_recompute_fails_says_so_and_leaves_the_books_as_they_were(
    brokerage: FirstDay, capsys: pytest.CaptureFixture[str], unproved: None
) -> None:
    fresh = brokerage
    before = fresh.settings.books_file.read_text()
    written_at = fresh.settings.books_file.stat().st_mtime
    move_the_transfer_onto_the_brokerage(fresh)
    post_to_fernhill(fresh)

    assert sync_by_hand(fresh) == plaid_cli.FAILED

    assert fresh.settings.books_file.read_text() == before
    said = capsys.readouterr().out
    assert ": complete, 1 page(s), +1 ~0 -0" in said
    assert "The books hold" not in said
    assert "hearth: the books were not recomputed, so they do not hold what was fetched:" in said
    assert "are not what its transactions add up to." in said
    stamp = datetime.fromtimestamp(written_at).astimezone()
    assert f"{fresh.settings.books_file} stays as it was written {stamp:%Y-%m-%d %H:%M}." in said


def test_the_serving_hearth_labels_its_previous_books_when_a_sync_by_hand_cannot_be_booked(
    brokerage: FirstDay,
    unproved: None,
) -> None:
    fresh = brokerage
    computed_at = fresh.books().computed_at
    move_the_transfer_onto_the_brokerage(fresh)
    post_to_fernhill(fresh)
    sync_by_hand(fresh)

    looks(fresh.bookkeeper)

    status = fresh.bookkeeper.status
    assert status.failure is not None
    assert status.books is not None
    assert status.books.computed_at == computed_at
    page = shown(fresh.signed_in("avery").get("/you").text)
    assert "Today's figures could not be computed. Everything below is from" in page
    assert PAYEE not in page


def post_to_fernhill(fresh: FirstDay) -> None:
    (item_id,) = fresh.plaid.items()
    fresh.plaid.change(
        item_id,
        "added",
        FakeTransaction(PAYEE, Decimal("18.40"), fresh.clock().astimezone().date()),
        "chk",
    )
    fresh.plaid.report(item_id, "chk", Decimal("2481.60"))


def test_confirming_where_an_account_goes_puts_it_in_the_books_and_says_so(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = first_day(tmp_path, clock, institutions=(FERNHILL,))
    fresh.link("avery", FERNHILL.id)
    avery = fresh.signed_in("avery")
    fresh.map(avery, {"3131": CHECKING})
    until_booked(fresh, CHECKING)
    fresh.bookkeeper.recompute(wait=True)
    assert BROKERAGE not in fresh.settings.books_file.read_text()

    fresh.map(avery, {"4242": BROKERAGE})

    until_booked(fresh, BROKERAGE)
    fresh.bookkeeper.recompute(wait=True)
    assert BROKERAGE in fresh.settings.books_file.read_text()
    page = shown(avery.get("/connect/import").text)
    assert "In your figures and in Review" in page
    assert "could not be computed" not in page


def test_a_confirmed_account_the_books_cannot_take_in_is_never_said_to_be_in_them(
    tmp_path: Path, clock: FakeClock, unproved: None
) -> None:
    """The page a member lands on once every account is confirmed says whether the books took
    them in: when the recompute that follows fails, it says so, and that the figures are the
    previous ones, rather than that the accounts are in the figures."""
    fresh = first_day(tmp_path, clock, institutions=(FERNHILL,))
    fresh.link("avery", FERNHILL.id)
    avery = fresh.signed_in("avery")
    fresh.map(avery, {"3131": CHECKING})
    until_booked(fresh, CHECKING)
    fresh.bookkeeper.recompute(wait=True)
    before = fresh.settings.books_file.read_text()
    move_the_transfer_onto_the_brokerage(fresh)

    fresh.map(avery, {"4242": BROKERAGE})

    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is not None
    assert fresh.settings.books_file.read_text() == before
    page = shown(avery.get("/connect/import").text)
    assert "In your figures and in Review" not in page
    assert "Not in your figures yet" in page
    assert "the accounts you confirmed are not in them yet" in page
    assert "Today's figures could not be computed. Your figures are still from" in page


def test_a_set_chosen_in_one_process_steers_a_sync_by_hand_and_the_serving_hearth(
    watching: FirstDay,
) -> None:
    """Avery chooses the Simple set through a desk of her own, as another process writes the
    database a serving hearth reads: `books.standing` moves, so the serving hearth recomputes;
    then a grocery row the bank posts, fetched by `hearth plaid sync` in a process of its own,
    lands on the set's Groceries in the books that process writes and in the serving
    hearth's, the set's map steering where the bank's own category goes."""
    from beancount.core.data import Transaction

    from hearth.disclosure import Disclosure
    from hearth.members import find
    from hearth.starters import Start

    fresh = watching
    standing = books.standing(fresh.settings)
    conn = fresh.connect()
    try:
        avery = find(conn, "avery")
        assert avery is not None
        desk = Disclosure.load(conn, avery, fresh.bookkeeper.status).category_desk(
            conn, fresh.clock
        )
        desk.start(Start.SIMPLE)
    finally:
        conn.close()
    assert books.standing(fresh.settings) != standing
    (item_id,) = fresh.plaid.items()
    day = fresh.clock().astimezone().date()
    row = FakeTransaction(PAYEE, Decimal("23.10"), day, "FOOD_AND_DRINK_GROCERIES")
    fresh.plaid.change(item_id, "added", row, "chk")

    assert sync_by_hand(fresh) == 0
    assert "Expenses:Groceries" in fresh.settings.books_file.read_text()
    held = until_holding(fresh)
    (entry,) = [e for e in held.entries if isinstance(e, Transaction) and e.payee == PAYEE]
    assert "Expenses:Groceries" in {p.account for p in entry.postings}
