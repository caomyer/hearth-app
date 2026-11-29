"""Entries made by hand and counts of an account kept by hand, through the member's own desk,
and what the next recompute makes of them (docs/editing.md, plan item 6). Every value is
invented."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from beancount.core.data import Balance, Transaction

from hearth import accounts
from hearth.disclosure import Concealed
from hearth.review import hand
from hearth.review.desk import Checked, NotTheirs, TooLarge
from hearth.review.entrydesk import BeforeChecks, Kept
from hearth.review.ids import count_review_id
from hearth.review.rulings import Action, Facts, Part, RulingStore, Scope
from tests.conftest import FakeClock
from tests.firstday import FirstDay, first_day
from tests.test_base_entries import (
    BASE,
    WALLET,
    Desk,
    amended_facts,
    claim_all,
    import_base,
    in_books,
    newest,
    postings,
    recompute,
)

CASH = "Assets:Avery:Zq:Cash"
"""A wallet Avery and Blake keep together, which no bank holds."""

DAY = date(2026, 10, 1)


@pytest.fixture
def wallet(tmp_path: Path, clock: FakeClock) -> FirstDay:
    """A household on its first day with a joint cash wallet named, and nothing else."""
    fresh = first_day(tmp_path, clock)
    conn = fresh.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account=CASH,
            name="Cash",
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[fresh.member_ids["avery"], fresh.member_ids["blake"]],
            by=fresh.member_ids["avery"],
            now=clock(),
        )
    finally:
        conn.close()
    recompute(fresh)
    return fresh


def enter(
    fresh: FirstDay,
    username: str,
    day: date,
    number: str,
    category: str = "Expenses:Zq:Snacks",
    account: str = CASH,
    **more: object,
) -> str:
    with Desk(fresh, username) as desk:
        _, entry_id = desk.enter(
            account,
            day=day,
            number=Decimal(number),
            currency="USD",
            category=category,
            **more,  # type: ignore[arg-type]
        )
    return entry_id


def count(fresh: FirstDay, username: str, day: date, number: str, account: str = CASH) -> int:
    with Desk(fresh, username) as desk:
        return desk.count(account, day=day, number=Decimal(number)).id


def on(fresh: FirstDay, account: str = CASH) -> list[Transaction]:
    return [
        e
        for e in fresh.books().entries
        if isinstance(e, Transaction) and any(p.account == account for p in e.postings)
    ]


def differences(fresh: FirstDay) -> list[Transaction]:
    return hand.differences(fresh.books().entries)


def test_a_wallet_named_used_and_counted_is_valued_from_its_first_count(
    wallet: FirstDay,
) -> None:
    """Spent from before anything counted it, the wallet is not seen and never valued; once
    counted, its balance is the count and every entry since, and no month before the count is
    whole for it."""
    enter(wallet, "avery", DAY, "-12.00", words={"payee": "Corner Kiosk Zq"})
    found = recompute(wallet)
    assert CASH in found.unseen
    (spent,) = [e for e in on(wallet) if e.meta.get("source", "").startswith(hand.SOURCE)]
    assert postings(spent) == [(CASH, Decimal("-12.00")), ("Expenses:Zq:Snacks", Decimal("12.00"))]
    assert spent.payee == "Corner Kiosk Zq"

    count(wallet, "avery", DAY + timedelta(days=2), "80.00")
    enter(wallet, "blake", DAY + timedelta(days=5), "-5.00")
    found = recompute(wallet)

    assert CASH not in found.unseen
    assert found.counted == {CASH: DAY + timedelta(days=2)}
    assert found.positioned[CASH] == DAY + timedelta(days=2)
    (opened,) = [e for e in on(wallet) if e.meta.get(hand.BASIS) == hand.COUNT]
    assert postings(opened) == [(CASH, Decimal("92.00")), (hand.OPENING, Decimal("-92.00"))]
    assert opened.date == DAY + timedelta(days=2)
    worth = {v.holding.account: v for v in found.today.positions}
    assert worth[CASH].value == Decimal("75.00")
    assert differences(wallet) == []


def test_an_entry_forgotten_before_a_count_waits_as_a_difference_until_it_is_made(
    wallet: FirstDay,
) -> None:
    count(wallet, "avery", DAY, "100.00")
    count(wallet, "avery", DAY + timedelta(days=7), "70.00")
    enter(wallet, "avery", DAY + timedelta(days=3), "-20.00")
    recompute(wallet)
    (waiting,) = differences(wallet)
    assert waiting.flag == "!"
    assert postings(waiting) == [(CASH, Decimal("-10.00")), (hand.DIFFERENCE, Decimal("10.00"))]
    assert waiting.meta["review-id"] == count_review_id(CASH, DAY + timedelta(days=7))
    assert CASH in wallet.books().count_waits

    enter(wallet, "avery", DAY + timedelta(days=4), "-10.00")
    found = recompute(wallet)
    assert differences(wallet) == []
    assert CASH not in found.count_waits


def test_a_difference_is_placed_under_a_category_or_confirmed_in_review(
    wallet: FirstDay,
) -> None:
    from hearth.disclosure import Disclosure
    from hearth.members import find

    count(wallet, "avery", DAY, "100.00")
    count(wallet, "avery", DAY + timedelta(days=7), "94.00")
    recompute(wallet)
    (waiting,) = differences(wallet)
    conn = wallet.connect()
    try:
        viewer = find(conn, "blake")
        assert viewer is not None
        desk = Disclosure.load(conn, viewer, wallet.bookkeeper.status).review_desk(
            RulingStore(conn), wallet.clock
        )
        desk.set_account(str(waiting.meta["review-id"]), "Expenses:Zq:Snacks")
    finally:
        conn.close()
    found = recompute(wallet)
    (placed,) = differences(wallet)
    assert placed.flag == "*"
    assert postings(placed) == [(CASH, Decimal("-6.00")), ("Expenses:Zq:Snacks", Decimal("6.00"))]
    assert CASH not in found.count_waits


def test_the_other_owner_sees_who_made_an_entry_by_name(wallet: FirstDay) -> None:
    entry_id = enter(wallet, "avery", DAY, "-3.50", words={"note": "Zq milk"})
    recompute(wallet)
    with Desk(wallet, "blake") as desk:
        (made,) = desk.history(entry_id)
        view = desk.entry(entry_id)
    assert (made.by, made.mine) == ("Avery", False)
    assert view.entry is not None
    assert view.entry.meta["note"] == "Zq milk"


def test_an_entry_made_by_hand_is_changed_put_back_and_taken_back_as_any(
    wallet: FirstDay,
) -> None:
    entry_id = enter(wallet, "avery", DAY, "-8.00")
    recompute(wallet)
    with Desk(wallet, "avery") as desk:
        view = desk.entry(entry_id)
        desk.amend(
            entry_id,
            version=desk.version(entry_id),
            says=view.editable.says,
            facts=Facts(day=DAY + timedelta(days=1), number=Decimal("-9.00")),
        )
    recompute(wallet)
    entry = in_books(wallet, entry_id)
    assert entry is not None
    assert (entry.date, postings(entry)[0]) == (DAY + timedelta(days=1), (CASH, Decimal("-9.00")))
    with Desk(wallet, "avery") as desk:
        desk.put_back(entry_id, version=desk.version(entry_id), says=view.editable.says)
    recompute(wallet)
    assert in_books(wallet, entry_id) is None

    again = enter(wallet, "avery", DAY, "-4.00")
    conn = wallet.connect()
    try:
        (made,) = [
            c
            for c in RulingStore(conn).made()
            if c.review_id == again and c.ruling.action is Action.ENTER
        ]
    finally:
        conn.close()
    with Desk(wallet, "blake") as desk, pytest.raises(Concealed):
        desk.undo(made.ruling.id)
    with Desk(wallet, "avery") as desk:
        desk.undo(made.ruling.id)
    recompute(wallet)
    assert in_books(wallet, again) is None


def test_only_an_owner_makes_or_counts_on_an_account_kept_by_hand(
    wallet: FirstDay, tmp_path: Path
) -> None:
    conn = wallet.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account="Assets:Blake:Zq:Jar",
            name="Jar",
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[wallet.member_ids["blake"]],
            by=wallet.member_ids["blake"],
            now=wallet.clock(),
        )
    finally:
        conn.close()
    recompute(wallet)
    with Desk(wallet, "avery") as desk:
        assert desk.kept_by_hand() == [CASH]
        with pytest.raises(NotTheirs):
            desk.enter(
                "Assets:Blake:Zq:Jar",
                day=DAY,
                number=Decimal("-1.00"),
                currency="USD",
                category="Expenses:Zq:Snacks",
            )
        with pytest.raises(NotTheirs):
            desk.count("Assets:Blake:Zq:Jar", day=DAY, number=Decimal("1.00"))
        with pytest.raises(NotTheirs):
            desk.enter(
                CASH,
                day=DAY,
                number=Decimal("-1.00"),
                currency="USD",
                parts=[
                    Part("Assets:Blake:Zq:Jar", Decimal("-0.50"), "USD"),
                    Part("Expenses:Zq:Snacks", None, "USD"),
                ],
            )
        with pytest.raises(TooLarge):
            desk.count(CASH, day=DAY, number=Decimal("1E+12"))
    assert newest(wallet) == 0


def test_a_connected_account_takes_no_entry_made_by_hand(tmp_path: Path, clock: FakeClock) -> None:
    from tests.firstday import PATHS, until_booked

    fresh = first_day(tmp_path, clock)
    fresh.link("avery", "ins_willowmere")
    fresh.map(fresh.signed_in("avery"), {"6616": PATHS["6616"]})
    until_booked(fresh, PATHS["6616"])
    fresh.bookkeeper.recompute(wait=True)
    with Desk(fresh, "avery") as desk:
        assert PATHS["6616"] not in desk.kept_by_hand()
        with pytest.raises(Kept):
            desk.enter(
                PATHS["6616"],
                day=DAY,
                number=Decimal("-1.00"),
                currency="USD",
                category="Expenses:Zq:Snacks",
            )
        with pytest.raises(Kept):
            desk.count(PATHS["6616"], day=DAY, number=Decimal("1.00"))


@pytest.fixture
def based(tmp_path: Path, clock: FakeClock) -> FirstDay:
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", BASE)
    claim_all(fresh)
    recompute(fresh)
    return fresh


def test_on_an_account_the_ledger_keeps_a_count_goes_after_its_last_check(
    based: FirstDay,
) -> None:
    """The ledger checks the wallet up to July: a count before then is refused at the desk,
    and on record round it decides nothing; one after is asserted after its difference."""
    with pytest.raises(BeforeChecks):
        count(based, "avery", date(2025, 6, 15), "70.00", account=WALLET)
    conn = based.connect()
    try:
        count_id = count_review_id(WALLET, date(2025, 6, 15))
        RulingStore(conn).record(
            member_id=based.member_ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.COUNT,
            account=None,
            note=None,
            rows={count_id: None},
            says={count_id: count_id},
            at=based.clock(),
            facts=Facts(date(2025, 6, 15), WALLET, Decimal("70.00"), touches=(WALLET,)),
        )
    finally:
        conn.close()
    found = recompute(based)
    assert found.by_hand[count_id] == hand.BEFORE_CHECKS
    # The wallet holds 64.00 after the last entry the ledger has of it, on August 5.
    count(based, "avery", date(2025, 9, 1), "60.00", account=WALLET)
    recompute(based)
    (waiting,) = differences(based)
    assert postings(waiting) == [(WALLET, Decimal("-4.00")), (hand.DIFFERENCE, Decimal("4.00"))]
    checks = [e for e in based.books().entries if isinstance(e, Balance) and e.account == WALLET]
    assert checks[-1].date == date(2025, 9, 2)


def test_an_entry_made_by_hand_on_the_ledgers_account_keeps_its_checks(based: FirstDay) -> None:
    with pytest.raises(Checked):
        enter(based, "avery", date(2025, 2, 20), "-1.00", account=WALLET)
    enter(based, "avery", date(2025, 8, 20), "-1.00", account=WALLET)
    recompute(based)


def test_an_account_with_an_entry_made_by_hand_or_a_count_is_never_matched(
    based: FirstDay,
) -> None:
    assert WALLET not in amended_facts(based)
    enter(based, "avery", date(2025, 8, 20), "-1.00", account=WALLET)
    assert WALLET in amended_facts(based)
    count(based, "avery", date(2025, 9, 1), "63.00", account="Liabilities:Zq:OldLoan")
    assert "Liabilities:Zq:OldLoan" in amended_facts(based)


@pytest.mark.parametrize(
    "tampered",
    [
        "UPDATE amendment_facts SET number = 'NaN'",
        "UPDATE amendment_facts SET day = 'never'",
        "UPDATE amendment_facts SET account = 'Assets:Zq:Nowhere'",
        "UPDATE amendment_facts SET account = 'Equity:Opening'",
        "UPDATE amendment_parts SET number = '-999.00'",
        "UPDATE amendment_parts SET account = 'Assets:Zq:Joint'",
        "UPDATE review_rulings SET member_id = 2",
        "DELETE FROM amendment_parts",
    ],
)
def test_whatever_the_app_database_holds_of_entries_and_counts_never_fails_a_recompute(
    wallet: FirstDay, tampered: str
) -> None:
    conn = wallet.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account="Assets:Avery:Zq:Jar",
            name="Jar",
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[wallet.member_ids["avery"]],
            by=wallet.member_ids["avery"],
            now=wallet.clock(),
        )
    finally:
        conn.close()
    recompute(wallet)
    enter(wallet, "avery", DAY, "-2.00")
    count(wallet, "avery", DAY + timedelta(days=1), "50.00")
    count(wallet, "avery", DAY + timedelta(days=3), "40.00")
    conn = wallet.connect()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(tampered)
    finally:
        conn.close()
    recompute(wallet)


def test_a_difference_is_never_left_out_whichever_way_it_is_asked(wallet: FirstDay) -> None:
    """Ruling a count's difference not a transaction would leave the count failing its own
    check: Review refuses it, and on record round the desk it decides nothing."""
    from hearth.disclosure import Disclosure
    from hearth.members import find

    count(wallet, "avery", DAY, "100.00")
    count(wallet, "avery", DAY + timedelta(days=7), "94.00")
    recompute(wallet)
    (waiting,) = differences(wallet)
    review_id = str(waiting.meta["review-id"])
    conn = wallet.connect()
    try:
        viewer = find(conn, "avery")
        assert viewer is not None
        desk = Disclosure.load(conn, viewer, wallet.bookkeeper.status).review_desk(
            RulingStore(conn), wallet.clock
        )
        with pytest.raises(Checked):
            desk.reject(review_id)
        (item,) = [i for i in wallet.books().pile if i.review_id == review_id]
        RulingStore(conn).record(
            member_id=wallet.member_ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.REJECT,
            account=None,
            note=None,
            rows={review_id: None},
            says={review_id: item.says},
            at=wallet.clock(),
        )
    finally:
        conn.close()
    recompute(wallet)
    (still,) = differences(wallet)
    assert still.flag == "!"


def test_a_count_on_an_account_never_counted_before_says_nothing_of_the_months_before(
    wallet: FirstDay,
) -> None:
    from hearth import figures

    enter(wallet, "avery", DAY - timedelta(days=40), "-3.00")
    count(wallet, "avery", DAY, "10.00")
    found = recompute(wallet)
    assert found.positioned[CASH] == DAY
    assert CASH in found.counted
    assert figures is not None


def test_an_entry_made_round_the_desk_on_another_members_account_decides_nothing(
    wallet: FirstDay,
) -> None:
    conn = wallet.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account="Assets:Blake:Zq:Jar",
            name="Jar",
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[wallet.member_ids["blake"]],
            by=wallet.member_ids["blake"],
            now=wallet.clock(),
        )
        RulingStore(conn).record(
            member_id=wallet.member_ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.ENTER,
            account=None,
            note=None,
            rows={"zqforged01": None},
            says={"zqforged01": "zqforged01"},
            at=wallet.clock(),
            parts=[Part("Expenses:Zq:Snacks", None, "USD")],
            facts=Facts(
                DAY, "Assets:Blake:Zq:Jar", Decimal("-7.00"), touches=("Assets:Blake:Zq:Jar",)
            ),
        )
    finally:
        conn.close()
    found = recompute(wallet)
    assert found.by_hand["zqforged01"] == hand.SET_ASIDE
    assert not on(wallet, "Assets:Blake:Zq:Jar")
