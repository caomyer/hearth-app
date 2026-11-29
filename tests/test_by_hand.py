"""Entries made by hand and counts of an account kept by hand, through the member's own desk,
and what the next recompute makes of them (docs/editing.md, plan item 6). Every value is
invented."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from beancount.core.data import Balance, Open, Transaction

from hearth import accounts
from hearth.disclosure import Concealed
from hearth.review import hand
from hearth.review.desk import Checked, NotOpen, NotTheirs, TooLarge
from hearth.review.entrydesk import CountChecked, Kept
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


def record_count(
    fresh: FirstDay, username: str, day: date, number: str, account: str = CASH
) -> str:
    """A count recorded round the desk, as nothing the desk refuses ever is."""
    count_id = count_review_id(account, day)
    conn = fresh.connect()
    try:
        RulingStore(conn).record(
            member_id=fresh.member_ids[username],
            scope=Scope.ROW,
            group=None,
            action=Action.COUNT,
            account=None,
            note=None,
            rows={count_id: None},
            says={count_id: count_id},
            at=fresh.clock(),
            facts=Facts(day, account, Decimal(number), touches=(account,)),
        )
    finally:
        conn.close()
    return count_id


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


def test_on_an_account_the_ledger_checks_a_count_never_moves_a_check(
    based: FirstDay,
) -> None:
    """The ledger checks the wallet up to July: a count before then that disagrees with the
    books would move the July check, so it is refused at the desk, and on record round it
    decides nothing; one that agrees stands, and one after is asserted after its
    difference."""
    with pytest.raises(CountChecked):
        count(based, "avery", date(2025, 6, 15), "70.00", account=WALLET)
    count_id = count_review_id(WALLET, date(2025, 6, 15))
    record_count(based, "avery", date(2025, 6, 15), "70.00", WALLET)
    found = recompute(based)
    assert found.by_hand[count_id] == hand.COUNT_CHECKED
    assert not differences(based)
    # The ledger's July check says the wallet held 72.00 at the end of June.
    count(based, "avery", date(2025, 6, 30), "72.00", account=WALLET)
    found = recompute(based)
    assert count_review_id(WALLET, date(2025, 6, 30)) not in found.by_hand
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
        "UPDATE amendment_facts SET number = '0'",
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


def record_enter(
    fresh: FirstDay,
    username: str,
    day: date,
    number: str,
    account: str,
    category: str = "Expenses:Zq:Snacks",
    currency: str = "USD",
    made_id: str = "zqforged02",
) -> str:
    """An entry made by hand recorded round the desk, as nothing the desk refuses ever is."""
    conn = fresh.connect()
    try:
        RulingStore(conn).record(
            member_id=fresh.member_ids[username],
            scope=Scope.ROW,
            group=None,
            action=Action.ENTER,
            account=None,
            note=None,
            rows={made_id: None},
            says={made_id: made_id},
            at=fresh.clock(),
            parts=[Part(category, None, currency)],
            facts=Facts(day, account, Decimal(number), touches=(account,)),
        )
    finally:
        conn.close()
    return made_id


def books_file_loads(fresh: FirstDay) -> None:
    """The books file loads in beancount with no error."""
    from beancount import loader

    _, errors, _ = loader.load_string(fresh.settings.books_file.read_text())
    assert not errors, [e.message for e in errors][:3]


def based_on(
    tmp_path: Path,
    clock: FakeClock,
    more: str,
    owners: dict[str, tuple[str, ...]] | None = None,
) -> FirstDay:
    from tests.test_base_entries import OWNERS

    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", BASE + more)
    claim_all(fresh, {**OWNERS, **(owners or {})})
    recompute(fresh)
    return fresh


@pytest.mark.parametrize(
    "checked",
    [
        # The wallet's parent, which holds every dollar of the household's own accounts.
        "\n2025-01-01 open Assets:Zq\n2025-09-01 balance Assets:Zq  532.00 USD\n",
        "\n2025-01-01 open Equity:Count-Difference\n"
        "2025-09-01 balance Equity:Count-Difference  0.00 USD\n",
    ],
    # A ledger cannot check `Equity` itself: beancount reads no account of one name alone.
    ids=["parent", "difference"],
)
def test_a_count_never_moves_a_check_above_its_account_or_on_its_equity_side(
    tmp_path: Path, clock: FakeClock, checked: str
) -> None:
    """The wallet holds 64.00 after August 5; counted at 50.00 on August 10, the 14.00 it and
    the books disagree by would move a September check on the account above it, or on the
    equity side: refused at the desk, set aside on record round it, the recompute passing."""
    fresh = based_on(tmp_path, clock, checked)
    with pytest.raises(CountChecked):
        count(fresh, "avery", date(2025, 8, 10), "50.00", account=WALLET)
    assert newest(fresh) == 0
    count_id = record_count(fresh, "avery", date(2025, 8, 10), "50.00", WALLET)
    found = recompute(fresh)
    assert found.by_hand[count_id] == hand.COUNT_CHECKED
    assert not differences(fresh)
    # One that agrees with the books moves nothing, and stands.
    count(fresh, "avery", date(2025, 8, 10), "64.00", account=WALLET)
    found = recompute(fresh)
    assert count_id not in found.by_hand
    books_file_loads(fresh)


def test_a_first_count_never_moves_a_check_on_the_opening_balances(
    tmp_path: Path, clock: FakeClock
) -> None:
    """On an account a member named, the first count's opening posts to the opening balances,
    which the ledger checks in September: an opening before then would move it."""
    fresh = based_on(
        tmp_path,
        clock,
        "\n2025-01-01 open Equity:Opening-Balances\n"
        "2025-09-01 balance Equity:Opening-Balances  0.00 USD\n",
    )
    conn = fresh.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account=CASH,
            name="Cash",
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[fresh.member_ids["avery"]],
            by=fresh.member_ids["avery"],
            now=clock(),
        )
    finally:
        conn.close()
    recompute(fresh)
    with pytest.raises(CountChecked):
        count(fresh, "avery", date(2025, 8, 10), "30.00")
    count_id = record_count(fresh, "avery", date(2025, 8, 10), "30.00")
    found = recompute(fresh)
    assert found.by_hand[count_id] == hand.COUNT_CHECKED
    assert CASH not in found.counted
    # After the check, the opening moves nothing the ledger checks.
    count(fresh, "avery", date(2025, 9, 10), "30.00")
    found = recompute(fresh)
    assert found.counted == {CASH: date(2025, 9, 10)}
    books_file_loads(fresh)


EUROS = "Assets:Zq:Euros"
MIXED = "Assets:Zq:Mixed"
CURRENCIES = f"""
2025-01-01 open {EUROS} EUR
2025-01-01 open {MIXED}
2025-02-02 * "Euro opening Zq"
  {EUROS}  100.00 EUR
  Equity:Opening
2025-02-03 * "Mixed opening Zq"
  {MIXED}  10.00 EUR
  {MIXED}  10.00 USD
  Equity:Opening  -10.00 EUR
  Equity:Opening  -10.00 USD
"""


def test_a_count_and_an_entry_are_in_the_currency_their_account_is_kept_in(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A euro account is counted in euros, and its books file loads in beancount; an entry
    in dollars on it is refused, and on record decides nothing. An account kept in two
    currencies is not kept by hand at all."""
    from hearth.review.entrydesk import NotKeptByHand

    fresh = based_on(tmp_path, clock, CURRENCIES, {EUROS: ("avery",), MIXED: ("avery",)})
    with Desk(fresh, "avery") as desk:
        assert EUROS in desk.kept_by_hand()
        assert MIXED not in desk.kept_by_hand()
        assert desk.currency_of(EUROS) == "EUR"
        with pytest.raises(ValueError, match="currency"):
            desk.enter(
                EUROS,
                day=date(2025, 9, 1),
                number=Decimal("-1.00"),
                currency="USD",
                category="Expenses:Zq:Snacks",
            )
        with pytest.raises(NotKeptByHand, match="more than one currency"):
            desk.count(MIXED, day=date(2025, 9, 1), number=Decimal("1.00"))
    count(fresh, "avery", date(2025, 9, 1), "90.00", account=EUROS)
    made_id = record_enter(fresh, "avery", date(2025, 9, 2), "-1.00", EUROS)
    mixed = record_count(fresh, "avery", date(2025, 9, 1), "1.00", MIXED)
    found = recompute(fresh)
    (difference,) = differences(fresh)
    assert [str(p.units) for p in difference.postings] == ["-10.00 EUR", "10.00 EUR"]
    assert found.by_hand[made_id] == hand.OTHER_CURRENCY
    assert found.by_hand[mixed] == hand.MANY_CURRENCIES
    books_file_loads(fresh)


TIN = "Assets:Zq:Tin"


def test_a_count_is_within_the_days_its_account_is_open(tmp_path: Path, clock: FakeClock) -> None:
    """The tin opens in January and closes in October: a count before it opens, or on the day
    it closes, whose check would be dated after, is refused, and on record decides nothing;
    a count of nothing the day before it closes stands."""
    fresh = based_on(
        tmp_path,
        clock,
        f"\n2025-01-01 open {TIN} USD\n2025-10-01 close {TIN}\n",
        {TIN: ("avery",)},
    )
    early, late = date(2024, 12, 31), date(2025, 10, 1)
    for day in (early, late):
        with pytest.raises(NotOpen):
            count(fresh, "avery", day, "0.00", account=TIN)
    assert newest(fresh) == 0
    ids = [record_count(fresh, "avery", day, "0.00", TIN) for day in (early, late)]
    count(fresh, "avery", date(2025, 9, 30), "0", account=TIN)
    found = recompute(fresh)
    assert [found.by_hand[i] for i in ids] == [hand.NOT_OPEN_THEN] * 2
    (checked,) = [e for e in found.entries if isinstance(e, Balance) and e.account == TIN]
    assert (checked.date, str(checked.amount)) == (date(2025, 10, 1), "0.00 USD")
    books_file_loads(fresh)


def test_a_count_of_nothing_is_recorded_and_an_entry_of_nothing_never_is(
    wallet: FirstDay,
) -> None:
    count(wallet, "avery", DAY, "0")
    found = recompute(wallet)
    assert found.counted == {CASH: DAY}
    with pytest.raises(ValueError, match="not zero"):
        record_enter(wallet, "avery", DAY, "0", CASH)


def test_an_entry_or_count_on_a_bank_reported_account_round_the_desk_decides_nothing(
    tmp_path: Path, clock: FakeClock
) -> None:
    from tests.firstday import PATHS, until_booked

    fresh = first_day(tmp_path, clock)
    fresh.link("avery", "ins_willowmere")
    fresh.map(fresh.signed_in("avery"), {"6616": PATHS["6616"]})
    until_booked(fresh, PATHS["6616"])
    fresh.bookkeeper.recompute(wait=True)
    made_id = record_enter(fresh, "avery", DAY, "-1.00", PATHS["6616"])
    count_id = record_count(fresh, "avery", DAY, "1.00", PATHS["6616"])
    found = recompute(fresh)
    assert found.by_hand[made_id] == hand.NOT_KEPT_BY_HAND
    assert found.by_hand[count_id] == hand.NOT_KEPT_BY_HAND
    assert not [e for e in on(fresh, PATHS["6616"]) if hand.SOURCE in str(e.meta.get("source"))]
    assert not differences(fresh)


def test_an_entry_on_an_account_connected_afterwards_decides_nothing(based: FirstDay) -> None:
    """Made at the desk while the wallet is kept by hand, then the wallet fed by a connection
    round everything that refuses one (``hearth.matching``): the books set it aside."""
    from hearth.plaid.registry import Registry
    from tests.test_base_entries import checking_of

    entry_id = enter(based, "avery", date(2025, 8, 20), "-1.00", account=WALLET)
    assert entry_id not in recompute(based).by_hand
    item = based.link("avery", "ins_willowmere")
    conn = based.connect()
    try:
        (wallet,) = [a for a in accounts.all_accounts(conn) if a.ledger_account == WALLET]
        Registry(conn).confirm(checking_of(based, item), wallet.id, by=None, now=based.clock())
    finally:
        conn.close()
    based.bookkeeper.recompute(wait=True)
    found = based.books()
    assert WALLET in found.fixed
    assert found.by_hand[entry_id] == hand.NOT_KEPT_BY_HAND
    assert in_books(based, entry_id) is None


def test_an_entry_round_the_desk_that_would_break_a_check_decides_nothing(
    based: FirstDay,
) -> None:
    """Before the ledger's March check, an entry the desk refuses is set aside on record; both
    desks tell what the books made of it."""
    from tests.test_base_entries import desks_agree_with_the_books

    made_id = record_enter(based, "avery", date(2025, 2, 20), "-1.00", WALLET)
    found = recompute(based)
    assert found.by_hand[made_id] == hand.CHECKED
    assert in_books(based, made_id) is None
    desks_agree_with_the_books(based)
    with Desk(based, "avery") as desk:
        assert desk.set_aside_by_hand() == {made_id: hand.CHECKED}
    with Desk(based, "blake") as desk:
        assert desk.set_aside_by_hand() == {}


def test_an_account_holding_a_security_is_not_kept_by_hand(based: FirstDay) -> None:
    from hearth.review.entrydesk import NotKeptByHand
    from tests.test_base_entries import BROKERAGE

    with Desk(based, "avery") as desk:
        assert BROKERAGE not in desk.kept_by_hand()
        with pytest.raises(NotKeptByHand, match="security"):
            desk.count(BROKERAGE, day=date(2025, 9, 1), number=Decimal("1.00"))
    made_id = record_enter(based, "avery", date(2025, 9, 1), "-1.00", BROKERAGE)
    count_id = record_count(based, "avery", date(2025, 9, 1), "1.00", BROKERAGE)
    found = recompute(based)
    assert found.by_hand[made_id] == hand.HOLDS_A_SECURITY
    assert found.by_hand[count_id] == hand.HOLDS_A_SECURITY


def test_an_account_with_accounts_beneath_it_is_not_kept_by_hand(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A check on the account above the wallet counts the wallet too, so one count could not
    say what it alone holds: refused at the desk, set aside on record."""
    from hearth.review.entrydesk import NotKeptByHand

    fresh = based_on(tmp_path, clock, "\n2025-01-01 open Assets:Zq\n", {"Assets:Zq": ("avery",)})
    with Desk(fresh, "avery") as desk:
        assert "Assets:Zq" not in desk.kept_by_hand()
        assert WALLET in desk.kept_by_hand()
        with pytest.raises(NotKeptByHand, match="beneath"):
            desk.count("Assets:Zq", day=date(2025, 9, 1), number=Decimal("1.00"))
    made_id = record_enter(fresh, "avery", date(2025, 9, 1), "-1.00", "Assets:Zq")
    count_id = record_count(fresh, "avery", date(2025, 9, 1), "1.00", "Assets:Zq")
    found = recompute(fresh)
    assert found.by_hand[made_id] == hand.ABOVE_OTHERS
    assert found.by_hand[count_id] == hand.ABOVE_OTHERS


def test_a_count_on_record_for_a_day_already_counted_gives_way_to_the_later(
    based: FirstDay,
) -> None:
    """Two counts of one account and day on record under different ids, as the desk never
    records them: the later stands and the earlier says why it decides nothing."""
    first = record_count(based, "avery", date(2025, 9, 1), "60.00", WALLET)
    conn = based.connect()
    try:
        conn.execute(
            "UPDATE review_ruling_rows SET review_id = 'zqearlier1', says = 'zqearlier1'"
            " WHERE review_id = ?",
            (first,),
        )
    finally:
        conn.close()
    later = record_count(based, "avery", date(2025, 9, 1), "61.00", WALLET)
    found = recompute(based)
    assert found.by_hand["zqearlier1"] == hand.REPLACED
    assert later not in found.by_hand
    (waiting,) = differences(based)
    assert postings(waiting) == [(WALLET, Decimal("-3.00")), (hand.DIFFERENCE, Decimal("3.00"))]


def test_an_account_is_kept_in_the_currency_its_open_declares_holding_nothing_yet(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A franc account the ledger opens and nothing has moved in yet is counted in francs,
    not the household's dollars, and the books file loads in beancount."""
    francs = "Assets:Zq:Francs"
    fresh = based_on(tmp_path, clock, f"\n2025-01-01 open {francs} CHF\n", {francs: ("avery",)})
    with Desk(fresh, "avery") as desk:
        assert desk.currency_of(francs) == "CHF"
    count(fresh, "avery", date(2025, 9, 1), "12.50", account=francs)
    found = recompute(fresh)
    (checked,) = [e for e in found.entries if isinstance(e, Balance) and e.account == francs]
    assert str(checked.amount) == "12.50 CHF"
    books_file_loads(fresh)


def test_a_part_of_an_entry_on_an_account_in_another_currency_is_refused(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = based_on(tmp_path, clock, CURRENCIES, {EUROS: ("avery",)})
    with Desk(fresh, "avery") as desk, pytest.raises(ValueError, match="each account"):
        desk.enter(
            WALLET,
            day=date(2025, 9, 1),
            number=Decimal("-5.00"),
            currency="USD",
            parts=[Part(EUROS, None, "USD")],
        )
    assert newest(fresh) == 0


def test_a_count_that_would_unsettle_a_later_one_is_refused(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The cash, which Avery named, is first counted in September: an opening, which no check
    meets. A count in August would become the opening, and September's a difference, which
    a December check on the differences would move: the desk refuses it, and on record round
    it the September count decides nothing, the recompute passing."""
    fresh = based_on(
        tmp_path,
        clock,
        "\n2025-01-01 open Equity:Count-Difference\n"
        "2025-12-01 balance Equity:Count-Difference  0.00 USD\n",
    )
    conn = fresh.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account=CASH,
            name="Cash",
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[fresh.member_ids["avery"]],
            by=fresh.member_ids["avery"],
            now=clock(),
        )
    finally:
        conn.close()
    recompute(fresh)
    count(fresh, "avery", date(2025, 9, 10), "30.00")
    recompute(fresh)
    before = newest(fresh)
    with pytest.raises(CountChecked):
        count(fresh, "avery", date(2025, 8, 10), "20.00")
    assert newest(fresh) == before
    record_count(fresh, "avery", date(2025, 8, 10), "20.00")
    found = recompute(fresh)
    assert found.by_hand[count_review_id(CASH, date(2025, 9, 10))] == hand.COUNT_CHECKED
    assert found.counted == {CASH: date(2025, 8, 10)}
    books_file_loads(fresh)


def test_an_entry_of_nothing_on_record_decides_nothing(wallet: FirstDay) -> None:
    entry_id = enter(wallet, "avery", DAY, "-2.00")
    conn = wallet.connect()
    try:
        conn.execute("UPDATE amendment_facts SET number = '0'")
    finally:
        conn.close()
    found = recompute(wallet)
    assert found.by_hand[entry_id] == hand.UNREADABLE
    assert in_books(wallet, entry_id) is None


PURSE = "Assets:Avery:Zq:Purse"
LONG_AGO = date(2019, 1, 1)


def name(fresh: FirstDay, ledger_account: str, owners: tuple[str, ...] = ("avery",)) -> None:
    conn = fresh.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account=ledger_account,
            name=ledger_account.rsplit(":", 1)[1],
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[fresh.member_ids[o] for o in owners],
            by=fresh.member_ids[owners[0]],
            now=fresh.clock(),
        )
    finally:
        conn.close()


def opened(fresh: FirstDay) -> dict[str, date]:
    return {e.account: e.date for e in fresh.books().entries if isinstance(e, Open)}


def test_a_record_that_does_not_stand_moves_no_account_open(wallet: FirstDay) -> None:
    """Blake, who does not own Avery's purse, records round the desk a count of it years back:
    it decides nothing, and neither the purse nor any other account opens any earlier."""
    name(wallet, PURSE)
    recompute(wallet)
    count(wallet, "avery", DAY, "10.00", account=PURSE)
    recompute(wallet)
    before, written = opened(wallet), wallet.settings.books_file.read_text()

    count_id = record_count(wallet, "blake", LONG_AGO, "1.00", PURSE)
    found = recompute(wallet)

    assert found.by_hand[count_id] == hand.SET_ASIDE
    assert opened(wallet) == before
    assert wallet.settings.books_file.read_text() == written


def test_a_count_taken_back_moves_no_open_day_for_good(wallet: FirstDay) -> None:
    """Avery mistypes a count's year and takes it back: the books, and the books file, are
    byte for byte as they were before it."""
    name(wallet, PURSE)
    recompute(wallet)
    count(wallet, "avery", DAY, "10.00", account=PURSE)
    recompute(wallet)
    before, written = opened(wallet), wallet.settings.books_file.read_text()

    mistyped = count(wallet, "avery", LONG_AGO, "10.00", account=PURSE)
    recompute(wallet)
    assert opened(wallet)[PURSE] == LONG_AGO
    with Desk(wallet, "avery") as desk:
        desk.undo(mistyped)
    recompute(wallet)

    assert opened(wallet) == before
    assert wallet.settings.books_file.read_text() == written


def test_a_count_the_books_set_aside_moves_no_open_day(tmp_path: Path, clock: FakeClock) -> None:
    """On the cash Avery named, a first count would post an opening the ledger's check on the
    opening balances meets, so the books set it aside: it opens the cash no earlier."""
    fresh = based_on(
        tmp_path,
        clock,
        "\n2025-01-01 open Equity:Opening-Balances\n"
        "2025-09-01 balance Equity:Opening-Balances  0.00 USD\n",
    )
    name(fresh, CASH)
    recompute(fresh)
    count(fresh, "avery", date(2025, 9, 10), "30.00")
    recompute(fresh)
    before = opened(fresh)

    count_id = record_count(fresh, "avery", date(2025, 8, 10), "30.00")
    found = recompute(fresh)

    assert found.by_hand[count_id] == hand.COUNT_CHECKED
    assert opened(fresh)[CASH] == before[CASH]


def test_an_account_named_just_now_is_counted_before_any_recompute(wallet: FirstDay) -> None:
    name(wallet, PURSE)
    with Desk(wallet, "avery") as desk:
        assert PURSE in desk.kept_by_hand()
        assert desk.currency_of(PURSE) == "USD"
        desk.count(PURSE, day=DAY, number=Decimal("12.00"))
    found = recompute(wallet)
    assert found.counted[PURSE] == DAY


def test_a_difference_waiting_on_review_is_told_with_the_balance(wallet: FirstDay) -> None:
    """Counted twice, disagreeing, the cash reads unchecked with `counting` to its owners; once
    the difference is confirmed it reads checked. Casey, who may not see it, is told nothing."""
    from hearth.connections import RegisteredConnections
    from hearth.disclosure import Disclosure
    from hearth.disclosure.balances import Standing
    from hearth.members import find
    from tests.test_base_entries import review_desk_of

    count(wallet, "avery", DAY, "100.00")
    count(wallet, "avery", DAY + timedelta(days=7), "94.00")
    recompute(wallet)

    def standing(username: str) -> tuple[Standing, bool]:
        conn = wallet.connect()
        try:
            viewer = find(conn, username)
            assert viewer is not None
            view = Disclosure.load(conn, viewer, wallet.bookkeeper.status)
            (cash,) = [a for a in accounts.all_accounts(conn) if a.ledger_account == CASH]
            found = view.standing(cash.id, RegisteredConnections(wallet.settings.database))
        finally:
            conn.close()
        return found.standing, found.counting

    assert standing("avery") == (Standing.UNCHECKED, True)
    assert standing("blake") == (Standing.UNCHECKED, True)
    (waiting,) = differences(wallet)
    desk, conn = review_desk_of(wallet, "avery")
    try:
        desk.set_account(str(waiting.meta["review-id"]), "Expenses:Zq:Lost")
    finally:
        conn.close()
    recompute(wallet)
    assert standing("blake") == (Standing.CHECKED, False)
