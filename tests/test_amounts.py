"""The one rule for amounts of money (``hearth.amounts``): a row's own amount is padded and
never cut, and only a total or a balance a person reads is rounded, to its currency's places.
"""

import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from beancount.core.data import Balance, Transaction

from hearth import amounts
from hearth.disclosure import Disclosure
from hearth.members import find
from hearth.native import doorway as asks
from hearth.native.doorway import Doorway
from hearth.plaid.fake import FakeAccount, FakeInstitution, FakeTransaction
from hearth.review.rulings import RulingStore
from tests import household
from tests.conftest import FakeClock, World, build_world
from tests.firstday import first_day, until_booked, written
from tests.native.test_doorway import NARROWED


@pytest.mark.parametrize(
    ("number", "currency", "shown"),
    [
        ("2000", "USD", "2000.00"),
        ("18400.0", "USD", "18400.00"),
        ("-1.1", "USD", "-1.10"),
        ("-1E+1", "USD", "-10.00"),
        ("1.005", "USD", "1.005"),
        ("12.345", "EUR", "12.345"),
        ("650", "JPY", "650"),
        ("600.5", "JPY", "600.5"),
        ("1.5", "BHD", "1.500"),
        ("1.5", "ZQD", "1.50"),
    ],
)
def test_a_rows_amount_is_padded_to_its_currencys_places_and_never_cut(
    number: str, currency: str, shown: str
) -> None:
    found = amounts.written(Decimal(number), currency)
    assert format(found, "f") == shown
    assert found == Decimal(number)


@pytest.mark.parametrize(
    ("number", "currency", "shown"),
    [
        ("4160.0000", "USD", "4160.00"),
        ("18400.0", "USD", "18400.00"),
        ("0.005", "USD", "0.00"),
        ("0.015", "USD", "0.02"),
        ("-0.001", "USD", "0.00"),
        ("1234.5", "JPY", "1234"),
        ("1.0005", "BHD", "1.000"),
        ("123456789012345678901234567.891", "USD", "123456789012345678901234567.89"),
    ],
)
def test_a_total_is_to_its_currencys_places_half_to_even_and_never_minus_zero(
    number: str, currency: str, shown: str
) -> None:
    assert amounts.money_text(Decimal(number), currency) == shown


def test_an_amount_is_kept_to_a_hundred_millionth_and_no_finer() -> None:
    assert amounts.kept(Decimal("0.00000001"))
    assert not amounts.kept(Decimal("0.000000001"))
    assert not amounts.kept(Decimal("NaN"))


MARSH = FakeInstitution(
    "ins_zq_marsh",
    "Zq Marsh Bank",
    (
        FakeAccount(
            "sav",
            "Savings",
            "4321",
            "depository",
            "savings",
            Decimal("1000.01"),
            transactions=(
                # Interest a bank pays to a tenth of a cent and finer: what they leave over the
                # cent is the opening's, which no rounding may lose.
                FakeTransaction(
                    "Interest", Decimal("-1.005"), date(2026, 9, 30), "INCOME_INTEREST_EARNED"
                ),
                FakeTransaction(
                    "Interest", Decimal("-2.0025"), date(2026, 10, 1), "INCOME_INTEREST_EARNED"
                ),
                FakeTransaction("Grocer", Decimal("40"), date(2026, 10, 2)),
            ),
        ),
    ),
)
SAVINGS = "Assets:Avery:Marsh:Savings"


def test_an_opening_is_exactly_the_banks_balance_less_its_rows(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Rows a bank sends to a tenth of a cent are booked as sent; the opening is the bank's
    balance less them exactly, padded and never rounded, so the books' check against the
    bank's balance holds exactly, and beancount agrees, whatever the rows carry."""
    fresh = first_day(tmp_path, clock, institutions=(MARSH,))
    fresh.link("avery", MARSH.id)
    fresh.map(fresh.signed_in("avery"), {"4321": SAVINGS})
    found = until_booked(fresh, SAVINGS)
    assert fresh.bookkeeper.status.failure is None

    amounts_on = [
        p.units.number
        for e in found.entries
        if isinstance(e, Transaction)
        for p in e.postings
        if p.account == SAVINGS and p.units is not None
    ]
    # The rows as the bank sent them, padded: 40 is -40.00, 1.005 stays 1.005.
    assert {format(n, "f") for n in amounts_on} >= {"1.005", "2.0025", "-40.00"}
    # The opening: 1000.01 - 1.005 - 2.0025 + 40, exactly, never rounded to 1037.00.
    assert any(format(n, "f") == "1037.0025" for n in amounts_on)
    checks = [e for e in found.entries if isinstance(e, Balance) and e.account == SAVINGS]
    assert checks
    assert all(format(c.amount.number, "f") == "1000.01" for c in checks)
    entries, errors = written(fresh.settings)
    assert errors == []
    assert entries


def enter(world: World, username: str, account: str, number: str, category: str) -> None:
    """An entry made by hand through the member's own desk."""
    conn = world.connect()
    try:
        member = find(conn, username)
        assert member is not None
        desk = Disclosure.load(conn, member, world.bookkeeper.status).entry_desk(
            RulingStore(conn), world.clock
        )
        desk.enter(
            account,
            day=household.OCT,
            number=Decimal(number),
            currency="USD",
            category=category,
        )
    finally:
        conn.close()
    world.recompute()


def answers(world: World, viewer: str) -> list[object]:
    door = Doorway(world.settings, world.bookkeeper, viewer)
    return [door.answer(screen, {}) for screen in asks.SCREENS if screen not in NARROWED]


HAND_ID = re.compile(r'"(entry|id|review|review_id)": "[0-9a-f]{10}"')


def told(world: World, viewer: str) -> str:
    """Everything `viewer` is told, its random ids written as what they name: each account
    by its key, and an entry made by hand as one."""
    text = json.dumps(answers(world, viewer), sort_keys=True)
    for key, account_id in world.account_ids.items():
        text = text.replace(account_id, key)
    return HAND_ID.sub(r'"\1": "hand"', text)


def test_no_member_is_told_or_refused_anything_by_another_members_finer_amount(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery enters an amount to a tenth of a cent on the savings Avery and Blake keep by
    hand: what Casey may enter, and how it is written, and everything Casey is told, is as it
    would be without it. Before, the finest amount anyone's entry held set how every member's
    was written."""
    (tmp_path / "plain").mkdir()
    (tmp_path / "finer").mkdir()
    plain = build_world(tmp_path / "plain", clock)
    finer = build_world(tmp_path / "finer", FakeClock(clock()))
    enter(finer, "avery", "Assets:Zq:JointSavings", "-1.005", "Expenses:Zq:Quetzals")
    for world in (plain, finer):
        enter(world, "casey", "Liabilities:Zq:CaseyLoan", "-4.1", "Expenses:Zq:Gavials")
        text = world.settings.books_file.read_text()
        assert "-4.10 USD" in text
        assert "-4.100 USD" not in text
    assert told(plain, "casey") == told(finer, "casey")
    assert "-1.005 USD" in finer.settings.books_file.read_text()


TOTALS = re.compile(r"-?\d+\.\d{2}")
ROWS = frozenset({"amount", "part", "moved", "units", "price", "savings_rate"})
"""What a total is not: a row's own amount and a share of it, written as they are, and a
security's units, a price and a ratio, which are no money."""


def _money(found: object, key: str | None = None) -> list[tuple[str, str]]:
    """Every money figure in an answer that is no row's own amount, with its key."""
    if isinstance(found, dict):
        return [m for k, v in found.items() for m in _money(v, k)]
    if isinstance(found, list):
        return [m for v in found for m in _money(v, key)]
    if isinstance(found, str) and key is not None and key not in ROWS and NUMERIC.fullmatch(found):
        return [(key, found)]
    return []


NUMERIC = re.compile(r"-?\d+\.\d+")


def test_every_total_the_app_is_told_is_to_the_cent(tmp_path: Path, clock: FakeClock) -> None:
    """With an amount to a tenth of a cent in the books, every total and balance every
    member is told on every screen is to the cent."""
    world = build_world(tmp_path, clock)
    enter(world, "avery", "Assets:Zq:JointSavings", "-1.005", "Expenses:Zq:Quetzals")
    found = [m for viewer in household.USERNAMES for m in _money(answers(world, viewer))]
    assert found
    assert [m for m in found if not TOTALS.fullmatch(m[1])] == []
