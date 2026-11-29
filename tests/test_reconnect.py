"""A bank removed and connected again keeps what its member decided (docs/review.md, "A bank
connected again"): the same transactions, sent again under new ids, are decided as before,
where the account and the row are recognised with confidence, and asked afresh where not."""

import contextlib
import random
import re
import sqlite3
from collections import Counter
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from html import unescape
from pathlib import Path

import pytest
from beancount.core.amount import Amount
from beancount.core.data import Transaction
from fastapi.testclient import TestClient

from hearth.accounts import all_accounts
from hearth.connections import item_of, transaction_of
from hearth.disclosure import Concealed, Disclosure
from hearth.members import find
from hearth.plaid.connector import NEW
from hearth.plaid.fake import FakeAccount, FakeInstitution, FakeTransaction
from hearth.plaid.registry import Registry
from hearth.review.decision import UNMATCHED, State
from hearth.review.desk import ReviewDesk
from hearth.review.pile import FORMERLY, INTERCHANGEABLE, PileItem
from hearth.review.queue import Confidence
from hearth.review.rulings import Part, RulingStore
from tests import household
from tests.conftest import FakeClock
from tests.firstday import FirstDay, first_day
from tests.review.conftest import ALEX

TODAY = household.TODAY
CHECKING = "Assets:Avery:Thistle:Checking"


def day(ago: int) -> date:
    return TODAY - timedelta(days=ago)


BANK = FakeInstitution(
    "ins_thistle",
    "Thistle Mutual",
    (
        FakeAccount(
            "chk",
            "EVERYDAY",
            "3301",
            "depository",
            "checking",
            Decimal("900.00"),
            transactions=(
                FakeTransaction("Zq Larder", Decimal("54.20"), day(25), "FOOD_AND_DRINK_GROCERIES"),
                FakeTransaction("Zq Payroll", Decimal("-2000.00"), day(20), "INCOME_WAGES"),
                # Two of one amount on one day from one kiosk: nothing tells them apart.
                FakeTransaction("Zq Kiosk", Decimal("4.50"), day(12)),
                FakeTransaction("Zq Kiosk", Decimal("4.50"), day(12)),
                FakeTransaction("Zq Bookshop", Decimal("31.00"), day(9)),
                # One amount a month apart: two rows, each the other's only one within a week.
                FakeTransaction("Zq Stream", Decimal("9.99"), day(28)),
                FakeTransaction("Zq Stream", Decimal("9.99"), day(7)),
            ),
        ),
    ),
)


def desk_of(fresh: FirstDay, username: str = "avery") -> tuple[ReviewDesk, sqlite3.Connection]:
    conn = fresh.connect()
    viewer = find(conn, username)
    assert viewer is not None
    desk = Disclosure.load(conn, viewer, fresh.bookkeeper.status).review_desk(
        RulingStore(conn), fresh.clock
    )
    return desk, conn


def rows(fresh: FirstDay) -> dict[str, PileItem]:
    """The rows on Avery's desk by the bank's name and amount, the kiosk's by their day."""
    found = fresh.books()
    return {
        f"{i.payee or i.narration} {i.amount} {i.date} {i.review_id}": i
        for i in found.pile
        if i.account == CHECKING
    }


def named(fresh: FirstDay, name: str) -> PileItem:
    (found,) = [item for key, item in rows(fresh).items() if key.startswith(name)]
    return found


def booked(fresh: FirstDay) -> list[Transaction]:
    return [
        e
        for e in fresh.books().entries
        if isinstance(e, Transaction)
        and any(p.account == CHECKING for p in e.postings)
        and "review-id" in (e.meta or {})
    ]


def connect(fresh: FirstDay, clock: FakeClock) -> None:
    clock.now = household.noon(day(6))
    fresh.link("avery", BANK.id)
    fresh.map(fresh.signed_in("avery"), {"3301": CHECKING})
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def remove_and_connect_again(
    fresh: FirstDay, clock: FakeClock, *, onto: str = CHECKING, at: date = TODAY
) -> None:
    """Avery removes the bank, connects it again a few days later, and files its account
    where it went before, as the mapping page offers by default."""
    avery = fresh.signed_in("avery")
    old = active_item(fresh)
    response = avery.post(f"/connect/items/{old}/remove", data={"csrf": fresh.csrf(avery)})
    assert response.status_code == 303
    clock.now = household.noon(at)
    fresh.link("avery", BANK.id)
    file_newest(fresh, fresh.signed_in("avery"), onto)
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def active_item(fresh: FirstDay) -> str:
    conn = fresh.connect()
    try:
        (item,) = [i.item_id for i in Registry(conn).all_items() if i.active]
    finally:
        conn.close()
    return item


def file_newest(
    fresh: FirstDay,
    client: TestClient,
    onto: str,
    owner: str = "avery",
    *,
    owners: str | None = None,
) -> None:
    """File the newest connection's accounts into `onto`: the account Avery holds already, or
    else a new one of that name."""
    conn = fresh.connect()
    try:
        registry = Registry(conn)
        newest = registry.all_items()[-1]
        found = registry.accounts_of(newest.item_id)
    finally:
        conn.close()
    data: dict[str, str | list[str]] = {
        "csrf": fresh.csrf(client),
        "account": [a.account_id for a in found],
        "near": [],
    }
    conn = fresh.connect()
    try:
        known = onto in {a.ledger_account for a in all_accounts(conn)}
    finally:
        conn.close()
    for account in found:
        data |= {
            f"target-{account.account_id}": onto if known else NEW,
            f"owners-{account.account_id}": owners or str(fresh.member_ids[owner]),
            f"confirm-{account.account_id}": "1",
        }
        if not known:
            data |= {f"path-{account.account_id}": onto, f"name-{account.account_id}": "Fresh"}
    response = client.post("/connect/map", data=data)
    if response.status_code == 400:
        data["near"] = [
            unescape(v)
            for v in re.findall(r'<input type="hidden" name="near" value="([^"]+)">', response.text)
        ]
        response = client.post("/connect/map", data=data)
    assert response.status_code == 303, response.text


def decide_before(fresh: FirstDay) -> dict[str, int]:
    """Avery's decisions on the first connection's rows: an accept, a split with words, a
    booking of each kiosk row and a booking of the bookshop's."""
    desk, conn = desk_of(fresh)
    try:
        larder, payroll = named(fresh, "Zq Larder"), named(fresh, "Zq Payroll")
        kiosks = sorted(
            (i for k, i in rows(fresh).items() if k.startswith("Zq Kiosk")), key=lambda i: i.date
        )
        shop = named(fresh, "Zq Bookshop")
        assert larder.proposed is not None
        made = {
            "larder": desk.accept(larder.review_id, larder.proposed).ruling,
            "payroll": desk.amend(
                payroll.review_id,
                version=desk.version(payroll.review_id),
                says=payroll.says,
                parts=[
                    Part("Income:Zq:Salary", Decimal("1800.00"), "USD"),
                    Part("Income:Zq:Bonus", None, "USD"),
                ],
                words={"note": "Zq salary and a bonus"},
            ),
            "kiosk": desk.set_account(kiosks[0].review_id, "Expenses:Zq:Snacks"),
            # The two kiosk charges decided differently: which is which, nobody can tell.
            "kiosk2": desk.set_account(kiosks[1].review_id, "Expenses:Zq:Treats"),
            "shop": desk.set_account(shop.review_id, "Expenses:Zq:Books"),
            **{
                f"stream {i.date}": desk.set_account(i.review_id, "Expenses:Zq:Streaming")
                for k, i in rows(fresh).items()
                if k.startswith("Zq Stream")
            },
        }
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    return {k: r.id for k, r in made.items() if r is not None}


@pytest.fixture
def again(tmp_path: Path, clock: FakeClock) -> FirstDay:
    fresh = first_day(tmp_path, clock, institutions=(BANK,))
    connect(fresh, clock)
    decide_before(fresh)
    remove_and_connect_again(fresh, clock)
    return fresh


def test_the_same_transactions_sent_again_are_decided_as_before(again: FirstDay) -> None:
    desk, conn = desk_of(again)
    try:
        views = {i.item.review_id: i for i in desk.items()}
    finally:
        conn.close()
    new = active_item(again)
    larder, payroll, shop = (named(again, n) for n in ("Zq Larder", "Zq Payroll", "Zq Bookshop"))
    for item in (larder, payroll, shop):
        assert item_of(item.source) == new
        assert item.formerly

    assert views[larder.review_id].decision.state is State.REVIEWED
    assert views[shop.review_id].decision.account == "Expenses:Zq:Books"
    payroll_decided = views[payroll.review_id].decision
    assert payroll_decided.parts == (
        ("Income:Zq:Salary", Decimal("1800.00")),
        ("Income:Zq:Bonus", Decimal("200.00")),
    )
    assert payroll_decided.words == {"note": "Zq salary and a bonus"}
    (entry,) = [e for e in booked(again) if e.meta["review-id"] == payroll.review_id]
    assert entry.flag == "*"
    assert entry.meta[FORMERLY] == " ".join(payroll.formerly)


def test_each_transaction_is_booked_once_and_from_the_working_connection(again: FirstDay) -> None:
    counted = Counter((e.date, e.postings[0].units) for e in booked(again))
    sent = Counter((t.day, Amount(-t.amount, "USD")) for t in BANK.accounts[0].transactions or ())

    assert counted == sent
    assert {item_of(e.meta["source"]) for e in booked(again)} == {active_item(again)}


def test_two_rows_nothing_tells_apart_decided_differently_inherit_nothing_and_say_why(
    again: FirstDay,
) -> None:
    """Two kiosk charges of one amount on one day, booked one to snacks and one to treats:
    sent again, which is which is nothing anyone can tell, so neither keeps either decision,
    and their owner, alone, is told why."""
    desk, conn = desk_of(again)
    try:
        kiosks = [v for v in desk.items() if (v.item.payee or "").startswith("Zq Kiosk")]
    finally:
        conn.close()

    assert len(kiosks) == 2
    for view in kiosks:
        assert len(view.item.interchangeable) == 2
        assert (view.decision.state, view.decision.reason) == (State.UNREVIEWED, UNMATCHED)
    entries = [
        e for e in booked(again) if e.meta["review-id"] in {k.item.review_id for k in kiosks}
    ]
    assert all(e.flag == "!" and INTERCHANGEABLE in e.meta for e in entries)
    # Review says so in words, to Avery, and nobody else is shown Avery's queue at all.
    page = again.signed_in("avery").get("/review", params={"view": "rows"}).text
    assert Confidence.UNMATCHED.value in page
    for other in ("blake",):
        text = again.signed_in(other).get("/review", params={"view": "rows"}).text
        assert "connected again" not in text
        assert "Zq Kiosk" not in text


def test_an_inherited_decision_holds_only_while_the_bank_says_what_it_said(
    again: FirstDay,
) -> None:
    """The bank revises the bookshop's row it sent again: the decision recorded on the row as
    it was is no decision about it as it is, inherited or not."""
    shop = named(again, "Zq Bookshop")
    transaction = transaction_of(shop.source)
    assert transaction is not None
    item = active_item(again)
    again.plaid.change(
        item,
        "modified",
        FakeTransaction("Zq Bookshop", Decimal("31.00"), day(8)),
        "chk",
        transaction_id=transaction,
    )
    avery = again.signed_in("avery")
    response = avery.post(f"/connect/items/{item}/sync", data={"csrf": again.csrf(avery)})
    assert response.status_code == 303
    again.bookkeeper.recompute(wait=True)

    desk, conn = desk_of(again)
    try:
        decision = desk.item(shop.review_id).decision
        larder = desk.item(named(again, "Zq Larder").review_id).decision
    finally:
        conn.close()
    # Sent again a day later, it is no longer certainly the row decided before: asked afresh.
    assert (decision.state, decision.reason) == (State.UNREVIEWED, UNMATCHED)
    assert larder.state is State.REVIEWED


def test_an_account_filed_elsewhere_or_another_members_inherits_nothing(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Recognition never crosses ledger accounts: connected again and filed into a new
    account, the bank's rows are asked afresh."""
    fresh = first_day(tmp_path, clock, institutions=(BANK,))
    connect(fresh, clock)
    decide_before(fresh)
    remove_and_connect_again(fresh, clock, onto="Assets:Avery:Thistle:Fresh")

    found = [i for i in fresh.books().pile if i.account == "Assets:Avery:Thistle:Fresh"]
    assert found
    assert all(not i.formerly and not i.alike for i in found)
    desk, conn = desk_of(fresh)
    try:
        assert all(desk.item(i.review_id).decision.state is State.UNREVIEWED for i in found)
    finally:
        conn.close()


def test_undoing_an_inherited_decision_takes_it_back_on_the_row_sent_again(
    again: FirstDay,
) -> None:
    desk, conn = desk_of(again)
    try:
        shop = named(again, "Zq Bookshop")
        ruling = desk.item(shop.review_id).decision.ruling
        assert ruling is not None
        assert desk.ruling(ruling.id) == (ruling, 1)
        # A save made from the row as if nothing were decided on it is a save of a row that
        # changed since: what was decided before is on record for it.
        assert desk.version(shop.review_id) == ruling.id
        desk.undo(ruling.id)
        assert desk.item(shop.review_id).decision.state is State.UNREVIEWED
        assert desk.version(shop.review_id) > ruling.id
    finally:
        conn.close()


def test_connecting_again_twice_keeps_the_first_decisions(tmp_path: Path, clock: FakeClock) -> None:
    fresh = first_day(tmp_path, clock, institutions=(BANK,))
    connect(fresh, clock)
    decide_before(fresh)
    remove_and_connect_again(fresh, clock)
    remove_and_connect_again(fresh, clock, at=TODAY + timedelta(days=2))

    shop = named(fresh, "Zq Bookshop")
    assert len(shop.formerly) == 2
    desk, conn = desk_of(fresh)
    try:
        assert desk.item(shop.review_id).decision.account == "Expenses:Zq:Books"
    finally:
        conn.close()


def test_another_members_connection_of_the_same_bank_inherits_nothing(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery removes the bank and Blake connects the same one, the same last digits, into an
    account of Blake's: Avery's decisions are Avery's, and never reach Blake's rows."""
    fresh = first_day(tmp_path, clock, institutions=(BANK,))
    connect(fresh, clock)
    decide_before(fresh)
    avery = fresh.signed_in("avery")
    old = active_item(fresh)
    assert (
        avery.post(f"/connect/items/{old}/remove", data={"csrf": fresh.csrf(avery)}).status_code
        == 303
    )
    clock.now = household.NOW
    fresh.link("blake", BANK.id)
    file_newest(fresh, fresh.signed_in("blake"), "Assets:Blake:Thistle:Checking", owner="blake")
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure

    found = [i for i in fresh.books().pile if i.account == "Assets:Blake:Thistle:Checking"]
    assert found
    assert all(not i.formerly and not i.alike for i in found)
    desk, conn = desk_of(fresh, "blake")
    try:
        assert all(v.decision.ruling is None for v in desk.items())
        page = fresh.signed_in("blake").get("/review", params={"view": "rows"}).text
        assert "connected again" not in page
    finally:
        conn.close()


def test_an_inherited_decision_never_lands_a_row_on_a_carried_account(
    pile_with_formerly: tuple[list[PileItem], RulingStore, FakeClock],
) -> None:
    """A decision made on the row as it was sent before moved it onto an account that is
    carried on from the imported ledger since: on the row sent again, the books keep it off,
    as they keep any such decision off (``decision.guarded``)."""
    from hearth.review.decision import KEPT_OFF
    from tests.review.conftest import ACCOUNTS, OPENED, owners_of_all, owners_only

    pile, store, clock = pile_with_formerly
    desk = ReviewDesk(
        ALEX,
        pile=pile,
        accounts=ACCOUNTS,
        rulings=store,
        may_review=owners_only,
        opened=OPENED,
        may_move_to=lambda owners: ALEX in owners,
        clock=clock,
        carried={"Assets:Joint:Checking"},
        may_amend=owners_of_all,
    )

    decision = desk.item("new0000001").decision

    assert (decision.state, decision.reason) == (State.UNREVIEWED, KEPT_OFF)


@pytest.fixture
def pile_with_formerly(
    clock: FakeClock,
) -> Iterator[tuple[list[PileItem], RulingStore, FakeClock]]:
    """Alex's row, sent again as `new0000001`, decided before as `old0000001` onto the joint
    checking account, as a row may be moved onto an account of one's own."""
    from beancount import loader

    from hearth import db
    from hearth.review.ids import says
    from hearth.review.pile import read_pile
    from hearth.review.rulings import Action, Scope

    text = """
2026-01-01 open Assets:Alex:Checking
2026-01-01 open Assets:Joint:Checking
2026-01-01 open Expenses:Gifts
2026-01-20 ! "P2P TRANSFER"
  review-id: "new0000001"
  review-group: "p2p"
  review-formerly: "old0000001"
  Assets:Alex:Checking  -40.00 USD
  Expenses:Gifts
"""
    entries, errors, _ = loader.load_string(text)
    assert errors == []
    conn = db.connect(Path(":memory:"))
    db.migrate(conn)
    conn.execute(
        "INSERT INTO members (id, username, display_name, password_hash, is_admin,"
        " must_change_password, created_at) VALUES (1, 'alex', 'Alex', 'x', 0, 0, '2026-01-01')"
    )
    store = RulingStore(conn)
    store.record(
        member_id=ALEX,
        scope=Scope.ROW,
        group=None,
        action=Action.ACCOUNT,
        account="Assets:Joint:Checking",
        note=None,
        rows={"old0000001": None},
        says={
            "old0000001": says("Assets:Alex:Checking", date(2026, 1, 20), Decimal("-40.00"), "USD")
        },
        at=clock(),
    )
    yield read_pile(entries), store, clock
    conn.close()


@pytest.mark.parametrize("seed", range(8))
def test_no_sequence_of_removing_reconnecting_syncing_undoing_and_changing_breaks_the_books(
    tmp_path: Path, clock: FakeClock, seed: int
) -> None:
    """Whatever a member does, in whatever order: every recompute succeeds, each transaction
    is booked once, from the working connection, and every booked row is a row its bank sent."""
    rng = random.Random(seed)  # noqa: S311 - a test's sequence, not a secret
    fresh = first_day(tmp_path, clock, institutions=(BANK,))
    connect(fresh, clock)
    made: list[int] = []
    on = TODAY
    for _ in range(7):
        step = rng.choice(["again", "sync", "undo", "amend", "accept", "amend"])
        if step == "again":
            on += timedelta(days=1)
            remove_and_connect_again(fresh, clock, at=on)
        elif step == "sync":
            item = active_item(fresh)
            avery = fresh.signed_in("avery")
            avery.post(f"/connect/items/{item}/sync", data={"csrf": fresh.csrf(avery)})
        else:
            desk, conn = desk_of(fresh)
            try:
                views = sorted(desk.items(), key=lambda v: v.item.review_id)
                view = rng.choice(views)
                if step == "undo" and made:
                    with contextlib.suppress(Concealed):
                        desk.undo(made.pop(rng.randrange(len(made))))
                elif step == "accept" and view.item.proposed and view.unreviewed:
                    found = desk.accept(view.item.review_id, view.item.proposed).ruling
                    made += [found.id] if found is not None else []
                elif step == "amend":
                    ruling = desk.amend(
                        view.item.review_id,
                        version=desk.version(view.item.review_id),
                        says=view.item.says,
                        category=rng.choice(["Expenses:Zq:Snacks", "Expenses:Zq:Books"]),
                        words={"note": f"step {len(made)}"},
                    )
                    made.append(ruling.id)
            finally:
                conn.close()
        fresh.bookkeeper.recompute(wait=True)
        assert fresh.bookkeeper.status.failure is None, (
            seed,
            step,
            fresh.bookkeeper.status.failure,
        )
        entries = booked(fresh)
        assert len(entries) == len(BANK.accounts[0].transactions or ()), (seed, step)
        assert {item_of(e.meta["source"]) for e in entries} == {active_item(fresh)}


def test_one_amount_a_month_apart_is_two_rows_each_keeping_its_own_decision(
    again: FirstDay,
) -> None:
    desk, conn = desk_of(again)
    try:
        streams = [v for v in desk.items() if v.item.payee == "Zq Stream"]
    finally:
        conn.close()

    assert len(streams) == 2
    for view in streams:
        assert len(view.item.formerly) == 1
        assert view.decision.account == "Expenses:Zq:Streaming"


def test_an_account_whose_history_mostly_differs_is_not_recognised(again: FirstDay) -> None:
    """The bank, connected again, sends back too little of what it sent before for the history
    to agree: nothing is inherited, even by the rows it did send again."""
    item = active_item(again)
    kept = {"Zq Larder", "Zq Payroll"}
    for found in again.books().pile:
        if found.account != CHECKING or found.payee in kept:
            continue
        transaction = transaction_of(found.source)
        assert transaction is not None
        again.plaid.change(
            item,
            "removed",
            FakeTransaction(found.payee or "", -found.amount, found.date),
            "chk",
            transaction_id=transaction,
        )
    avery = again.signed_in("avery")
    response = avery.post(f"/connect/items/{item}/sync", data={"csrf": again.csrf(avery)})
    assert response.status_code == 303
    again.bookkeeper.recompute(wait=True)
    assert again.bookkeeper.status.failure is None

    left = [i for i in again.books().pile if i.account == CHECKING and i.payee in kept]
    assert {i.payee for i in left} == kept
    assert all(not i.formerly for i in left)


def test_a_joint_account_connected_again_by_its_other_owner_inherits_nothing(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery connects the joint account and decides its rows; Avery removes the connection
    and Blake, its other owner, connects the same bank into the same joint account. The rows
    are the same transactions, but a decision comes back only to the member who made it: the
    rows are asked afresh, and Blake is not told what Avery decided before."""
    fresh = first_day(tmp_path, clock, institutions=(BANK,))
    both = ",".join(
        str(fresh.member_ids[m])
        for m in sorted(("avery", "blake"), key=lambda m: fresh.member_ids[m])
    )
    clock.now = household.noon(day(6))
    fresh.link("avery", BANK.id)
    file_newest(fresh, fresh.signed_in("avery"), "Assets:Zq:Thistle:Joint", owners=both)
    fresh.bookkeeper.recompute(wait=True)
    desk, conn = desk_of(fresh)
    try:
        for view in desk.items():
            desk.set_account(view.item.review_id, "Expenses:Zq:Household")
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    avery = fresh.signed_in("avery")
    old = active_item(fresh)
    removed = avery.post(f"/connect/items/{old}/remove", data={"csrf": fresh.csrf(avery)})
    assert removed.status_code == 303

    clock.now = household.NOW
    fresh.link("blake", BANK.id)
    file_newest(fresh, fresh.signed_in("blake"), "Assets:Zq:Thistle:Joint", "blake", owners=both)
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure

    found = [i for i in fresh.books().pile if i.account == "Assets:Zq:Thistle:Joint"]
    assert found
    assert all(item_of(i.source) == active_item(fresh) for i in found)
    assert all(not i.formerly and not i.alike for i in found)
    desk, conn = desk_of(fresh, "blake")
    try:
        assert all(desk.item(i.review_id).decision.ruling is None for i in found)
    finally:
        conn.close()


def test_rows_nothing_tells_apart_decided_alike_keep_their_decision(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The two kiosk charges, both booked to snacks: whichever is which, the decision is the
    same, so both keep it."""
    fresh = first_day(tmp_path, clock, institutions=(BANK,))
    connect(fresh, clock)
    desk, conn = desk_of(fresh)
    try:
        for view in desk.items():
            if view.item.payee == "Zq Kiosk":
                desk.set_account(view.item.review_id, "Expenses:Zq:Snacks")
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    remove_and_connect_again(fresh, clock)

    desk, conn = desk_of(fresh)
    try:
        kiosks = [v for v in desk.items() if v.item.payee == "Zq Kiosk"]
    finally:
        conn.close()
    assert len(kiosks) == 2
    for view in kiosks:
        assert view.item.interchangeable
        assert (view.decision.state, view.decision.account) == (
            State.REVIEWED,
            "Expenses:Zq:Snacks",
        )


def test_a_carried_account_connected_again_keeps_its_decisions_split_and_words(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The matching household: Avery's checking account matched to the base and carried on,
    a row on it decided and another split and given words, the bank removed, connected again
    an hour later and matched again. Every decision, split and word stands on the rows the bank
    sends again, nothing is booked twice, the reconciling entry is the same entry, still to be
    confirmed, and the match stays fixed through the rows' former ids (``books.begun``)."""
    from hearth import books, matching
    from hearth.disclosure import may_learn, rulings_in
    from hearth.plaid import opening
    from tests.test_matching import _connected, build

    carried = "Assets:Zq:Checking"
    h = build(tmp_path, clock)
    matching.confirm(h.settings, [(h.ids["ins_zq_bank/chk"], carried)], now=clock())

    def recomputed() -> books.Books:
        keeper = books.Bookkeeper(
            books.from_household(h.settings, rulings=rulings_in, learns=may_learn), clock
        )
        keeper.recompute(wait=True)
        assert keeper.status.failure is None, keeper.status.failure
        assert keeper.status.books is not None
        return keeper.status.books

    def on(found: books.Books) -> list[Transaction]:
        return [
            e
            for e in found.entries
            if isinstance(e, Transaction) and any(p.account == carried for p in e.postings)
        ]

    def desk() -> tuple[ReviewDesk, sqlite3.Connection]:
        conn = h.fresh.connect()
        viewer = find(conn, "avery")
        assert viewer is not None
        keeper = books.Bookkeeper(
            books.from_household(h.settings, rulings=rulings_in, learns=may_learn), clock
        )
        keeper.recompute(wait=True)
        return Disclosure.load(conn, viewer, keeper.status).review_desk(
            RulingStore(conn), clock
        ), conn

    review, conn = desk()
    try:
        rows = sorted(
            (
                v.item
                for v in review.items()
                if v.item.account == carried and not v.item.reconciling
            ),
            key=lambda i: (i.date, i.review_id),
        )
        decided, split = rows[0], rows[1]
        review.set_account(decided.review_id, "Expenses:Zq:Kept")
        review.amend(
            split.review_id,
            version=review.version(split.review_id),
            says=split.says,
            parts=[
                Part(
                    "Expenses:Zq:Treats", Decimal("-1.00") * (1 if split.amount < 0 else -1), "USD"
                ),
                Part("Expenses:Zq:Kept", None, "USD"),
            ],
            words={"payee": "Zq Tidied Payee", "note": "Zq kept note"},
        )
    finally:
        conn.close()
    before = recomputed()
    assert carried in before.begun

    def shape(found: books.Books) -> list[tuple[object, ...]]:
        return sorted(
            (
                e.date,
                e.flag,
                e.payee,
                tuple((p.account, p.units and p.units.number) for p in e.postings),
            )
            for e in on(found)
            if not opening.anchors(e)
        )

    def reconciling(found: books.Books) -> list[tuple[object, ...]]:
        return [
            (e.date, e.flag, e.meta.get("review-id")) for e in on(found) if opening.reconciling(e)
        ]

    items, _ = _connected(h.fresh)
    avery = h.fresh.signed_in("avery")
    response = avery.post(
        f"/connect/items/{items['ins_zq_bank']}/remove", data={"csrf": h.fresh.csrf(avery)}
    )
    assert response.status_code == 303
    clock.advance(timedelta(hours=1))
    h.fresh.link("avery", "ins_zq_bank")
    _, ids = _connected(h.fresh)
    matching.confirm(h.settings, [(ids["ins_zq_bank/chk"], carried)], now=clock())
    after = recomputed()

    assert shape(after) == shape(before)
    assert reconciling(after) == reconciling(before)
    assert reconciling(after)[0][1] == "!"
    sources = Counter(e.meta.get("source") for e in on(after) if e.meta.get("source"))
    assert not [s for s, n in sources.items() if n > 1]
    assert carried in after.begun
    assert carried in books.begun_in(h.settings, clock().astimezone().date())
    kept = [e for e in on(after) if e.payee == "Zq Tidied Payee"]
    assert len(kept) == 1
    assert kept[0].meta["note"] == "Zq kept note"
    assert FORMERLY in kept[0].meta


def _kiosks_decided(fresh: FirstDay, clock: FakeClock, decide: object) -> list[object]:
    """The two kiosk charges nothing tells apart, decided by `decide(desk, item, n)`, sent
    again: what each is decided as now."""
    connect(fresh, clock)
    desk, conn = desk_of(fresh)
    try:
        kiosks = sorted(
            (v.item for v in desk.items() if v.item.payee == "Zq Kiosk"),
            key=lambda i: i.review_id,
        )
        for n, item in enumerate(kiosks):
            decide(desk, item, n)  # type: ignore[operator]
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    remove_and_connect_again(fresh, clock)
    desk, conn = desk_of(fresh)
    try:
        return [v.decision for v in desk.items() if v.item.payee == "Zq Kiosk"]
    finally:
        conn.close()


def test_rows_nothing_tells_apart_decided_alike_but_for_their_words_keep_nothing(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Both kiosk charges booked to snacks, but only one given a note: which is which nobody
    can tell, so neither keeps its decision or its words."""

    def decide(desk: ReviewDesk, item: PileItem, n: int) -> None:
        desk.amend(
            item.review_id,
            version=desk.version(item.review_id),
            says=item.says,
            category="Expenses:Zq:Snacks",
            words={"note": "Zq the second one"} if n else None,
        )

    decided = _kiosks_decided(first_day(tmp_path, clock, institutions=(BANK,)), clock, decide)
    assert len(decided) == 2
    for decision in decided:
        assert (decision.state, decision.reason, decision.words) == (  # type: ignore[attr-defined]
            State.UNREVIEWED,
            UNMATCHED,
            None,
        )


def test_rows_nothing_tells_apart_split_differently_keep_nothing(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Both kiosk charges split between snacks and treats, but at different shares: which is
    which nobody can tell, so neither keeps its split."""

    def decide(desk: ReviewDesk, item: PileItem, n: int) -> None:
        share = Decimal("-1.00") if n else Decimal("-2.00")
        desk.amend(
            item.review_id,
            version=desk.version(item.review_id),
            says=item.says,
            parts=[
                Part("Expenses:Zq:Snacks", share, "USD"),
                Part("Expenses:Zq:Treats", None, "USD"),
            ],
        )

    decided = _kiosks_decided(first_day(tmp_path, clock, institutions=(BANK,)), clock, decide)
    assert len(decided) == 2
    for decision in decided:
        assert (decision.state, decision.reason, decision.parts) == (  # type: ignore[attr-defined]
            State.UNREVIEWED,
            UNMATCHED,
            (),
        )


def test_a_save_from_a_row_as_shown_is_refused_once_its_former_self_changed(
    again: FirstDay,
) -> None:
    """The bookshop's row sent again was shown at the newest ruling on its former self; a
    ruling recorded since on that former id, as from a desk still holding the row as it was,
    changes it, so the save made from the row as shown is refused, inside the transaction
    that would have recorded it."""
    from hearth.review.desk import Changed
    from hearth.review.rulings import Action, Scope

    desk, conn = desk_of(again)
    try:
        (view,) = [v for v in desk.items() if v.item.payee == "Zq Bookshop"]
        (before,) = view.item.formerly
        # A word on the row as it is now, so the newest ruling on its own id is the one shown.
        desk.amend(
            view.item.review_id,
            version=desk.version(view.item.review_id),
            says=view.item.says,
            words={"note": "Zq first"},
        )
        shown = desk.version(view.item.review_id)
        RulingStore(conn).record(
            member_id=again.member_ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.WORDS,
            account=None,
            note=None,
            rows={before: None},
            says={before: view.item.says},
            at=again.clock(),
            words={"note": "Zq said elsewhere"},
        )
        # The check inside the transaction alone, as if the desk had asked before the other.
        desk.version = lambda review_id: shown  # type: ignore[method-assign]
        with pytest.raises(Changed):
            desk.amend(
                view.item.review_id,
                version=shown,
                says=view.item.says,
                words={"note": "Zq mine"},
            )
    finally:
        conn.close()
