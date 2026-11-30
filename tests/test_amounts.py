"""The one rule for amounts of money (``hearth.amounts``): a row's own amount is padded and
never cut, and only a total or a balance a person reads is rounded, to its currency's places.
"""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from beancount.core.data import Balance, Transaction

from hearth import amounts
from hearth.disclosure import Disclosure
from hearth.members import find
from hearth.native import doorway as asks
from hearth.native.doorway import Doorway
from hearth.plaid.fake import FakeAccount, FakeInstitution, FakeTransaction
from hearth.review.desk import NotAnAmount
from hearth.review.ids import ID_LENGTH
from hearth.review.rulings import Part, RulingStore
from hearth.web.templating import amount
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


@pytest.mark.parametrize(
    ("number", "currency", "given"),
    [
        ("1.50", "USD", True),
        ("1.500", "USD", True),
        ("1E+3", "USD", True),
        ("1.505", "USD", False),
        ("0.001", "USD", False),
        ("650", "JPY", True),
        ("650.0", "JPY", True),
        ("650.5", "JPY", False),
        ("1.005", "BHD", True),
        ("1.0050", "BHD", True),
        ("1.0005", "BHD", False),
        ("NaN", "USD", False),
        ("Infinity", "USD", False),
    ],
)
def test_what_a_member_types_is_its_currencys_places_by_value_not_by_how_it_is_written(
    number: str, currency: str, given: bool
) -> None:
    """1.500 dollars is 1.50, and taken; 1.505 is not, nor is half a yen."""
    assert amounts.typed(Decimal(number), currency) is given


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

    # The bank's 1.005 split: the share Avery gives is to the cent, and the share that takes
    # the rest is exactly what the row leaves, never cut to the cent.
    conn = fresh.connect()
    try:
        member = find(conn, "avery")
        assert member is not None
        desk = Disclosure.load(conn, member, fresh.bookkeeper.status).review_desk(
            RulingStore(conn), fresh.clock
        )
        interest = next(v.item for v in desk.items() if v.item.amount == Decimal("1.005"))
        desk.amend(
            interest.review_id,
            version=desk.version(interest.review_id),
            says=interest.says,
            parts=[
                Part("Income:Zq:Interest", Decimal("0.50"), "USD"),
                Part("Income:Zq:Bonus", None, "USD"),
            ],
        )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    text = fresh.settings.books_file.read_text()
    assert re.search(r"Income:Zq:Interest\s+-0\.50 USD", text)
    assert re.search(r"Income:Zq:Bonus\s+-0\.505 USD", text)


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


QUANTITIES = frozenset({"units", "price", "prices", "ratio", "rate", "savings_rate"})
"""Where a figure is no money (``native.common.quantity``): written with every place it has."""

NUMBER = re.compile(r"-?\d+(\.\d+)?")
NAMES = frozenset({"id", "key", "mask", "says", "version", "entry", "rows", "merchant_of"})
"""What is written in digits but names something: no figure at all. A group's `rows` are its
rows' ids and `merchant_of` a merchant's, whose digest is now and then all digits."""


def money_fields(found: object, path: tuple[str, ...] = ()) -> list[tuple[str, str]]:
    """Every figure of money in an answer, by where it is: every string that is a plain
    number, but under a key of `QUANTITIES`."""
    if isinstance(found, dict):
        return [
            got
            for key, value in found.items()
            if key not in QUANTITIES
            for got in money_fields(value, (*path, str(key)))
        ]
    if isinstance(found, list):
        return [got for value in found for got in money_fields(value, path)]
    if isinstance(found, str) and NUMBER.fullmatch(found) and path and path[-1] not in NAMES:
        return [] if _an_id(found) else [("/".join(path), found)]
    return []


def _an_id(found: str) -> bool:
    """Whether a string of digits is a row's or a merchant's id, not a figure: such an id is
    `ID_LENGTH` characters of a digest, now and then all of them digits, under whatever key an
    answer tells it by. No figure of these households runs to that many digits with nothing
    after its point, so nothing of money is let through by it."""
    return len(found) == ID_LENGTH and found.isdigit()


def _paths(found: object, path: str = "") -> list[str]:
    """Every key's place in an answer."""
    if isinstance(found, dict):
        return [p for k, v in found.items() for p in [f"{path}/{k}", *_paths(v, f"{path}/{k}")]]
    if isinstance(found, list):
        return [p for v in found for p in _paths(v, path)]
    return []


def test_every_figure_of_money_on_every_screen_follows_the_one_rule(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Every screen the app asks for, Review's among them (its queue, each row with its
    merchant's history and the entry as the books hold it, "Where did it go?" and the
    sitting): every figure of money is written to at least its currency's places, never in
    exponent form and never "-0"; a row's own amount and every sum of rows listed with it
    are exact, so the bank's 1.005 and 2.0025 of interest read as sent and their group adds up
    to 3.0075; and a household figure is to the cent."""
    fresh = first_day(tmp_path, clock, institutions=(MARSH,))
    fresh.link("avery", MARSH.id)
    fresh.map(fresh.signed_in("avery"), {"4321": SAVINGS})
    until_booked(fresh, SAVINGS)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    found: list[Any] = [
        door.answer(screen, {}) for screen in asks.SCREENS if screen not in NARROWED
    ]
    review: Any = door.answer("review", {})
    ids = [row for group in review["groups"] for row in group["rows"]]
    rows: list[Any] = [door.answer("review_row", {"id": row}) for row in ids]
    entries = [door.answer("entry", {"id": row}) for row in ids]
    # Where a sitting begins, as the app is told it, then the sitting from there.
    begun: Any = door.answer("review_sitting", {})
    sitting = door.answer("review_sitting", begun["starts"])
    found += [review, *rows, *entries, sitting]
    listed: Any = door.answer("accounts", {})
    account = next(a["id"] for g in listed["groups"] for a in g["accounts"])
    found += [
        door.answer("account", {"id": account}),
        door.answer("transactions", {"account": account, "limit": 50}),
    ]
    assert all(answer["state"] == "ready" for answer in found), [a["state"] for a in found]

    fields = [field for answer in found for field in money_fields(answer)]
    assert len(fields) > 50
    for where, figure in fields:
        assert re.fullmatch(r"-?\d+\.\d{2,}", figure), (where, figure)
        assert Decimal(figure) != 0 or not figure.startswith("-"), (where, figure)

    interest = next(g for g in review["groups"] if len(g["rows"]) == 2)
    assert (interest["total"], interest["moved"]) == ("3.0075", "3.0075")
    assert review["remaining"]["moved"] == "43.0075"
    told = {r["row"]["amount"] for r in rows}
    assert {"1.005", "2.0025", "-40.00"} <= told
    history = next(r for r in rows if r["row"]["amount"] == "2.0025")
    assert [b["amount"] for b in history["before"]["rows"]] == ["1.005"]
    assert [e["amount"] for e in history["earlier"]] == ["1.005"]
    assert "2.0025 USD" in history["entry"]
    # An account's opening is the bank's balance less its rows, exactly, and what it leads to,
    # walked with every other figure, says nothing the rule does not hold.
    page: Any = found[-2]
    assert page["opening"]["value"] == "1037.0025", page["opening"]
    assert page["opening"]["leads"] == {"value": {"why": "opening"}}
    walked = {where for where, _ in fields}
    assert "opening/value" in walked
    assert any("leads" in where for answer in found for where in _paths(answer)), "no leads"
    overview: Any = found[list(asks.SCREENS).index("overview")]
    assert re.fullmatch(r"-?\d+\.\d{2}", overview["net_worth"]["value"])


FINER = f"""
{household.OCT} * "Zq Interest" "a tenth of a cent"
  Assets:Zq:AverySolo  1.005 USD
  Income:Zq:Interest
{household.OPENED} open Income:Zq:Interest
"""
"""Interest the household's own ledger states to a tenth of a cent, on Avery's savings."""


def test_what_a_member_may_enter_is_their_currencys_places_whatever_any_ledger_holds(
    tmp_path: Path, clock: FakeClock
) -> None:
    """With a tenth of a cent in the books, Casey still enters -4.1 dollars as -4.10, never
    -4.100, and is refused -4.105 in words, as without it: what a member may type is the
    currency's own places (``amounts.typed``), never what anyone else's entries hold."""
    world = build_world(tmp_path, clock)
    world.ledger.write_text(household.ledger_text() + FINER)
    world.recompute()
    assert "1.005 USD" in world.settings.books_file.read_text()
    enter(world, "casey", "Liabilities:Zq:CaseyLoan", "-4.1", "Expenses:Zq:Gavials")
    text = world.settings.books_file.read_text()
    assert "-4.10 USD" in text
    assert "-4.100 USD" not in text
    with pytest.raises(NotAnAmount):
        enter(world, "casey", "Liabilities:Zq:CaseyLoan", "-4.105", "Expenses:Zq:Gavials")


def test_a_bank_or_ledgers_finer_amount_is_told_exactly_and_totals_to_the_cent(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A row's own amount, and its account's balance and running balance, which are sums of
    rows the viewer sees listed, are told exactly; a household total is told to the cent."""
    world = build_world(tmp_path, clock)
    world.ledger.write_text(household.ledger_text() + FINER)
    world.recompute()
    door = Doorway(world.settings, world.bookkeeper, "avery")
    solo = world.account_ids["avery_solo"]
    held = Decimal(household.BALANCE["avery_solo"].replace(",", "")) + Decimal("1.005")

    page: Any = door.answer("account", {"id": solo})
    assert page["account"]["balance"]["value"] == format(held, "f")
    journal: Any = door.answer("transactions", {"account": solo, "limit": 50})
    interest = next(e for e in journal["entries"] if e["payee"] == "Zq Interest")
    assert interest["amount"] == "1.005"
    # Its running balance steps by it exactly: to the tenth of a cent, never rounded.
    assert re.fullmatch(r"-?\d+\.\d\d5", interest["balance"]), interest["balance"]
    # What the rows listed add up to is their sum to the last digit, never rounded again; of a
    # journal narrowed to a category too, what its parts add up to.
    assert re.fullmatch(r"-?\d+\.\d\d5", journal["sum"]), journal["sum"]
    parts: Any = door.answer(
        "transactions", {"categories": ["Income:Zq:Interest"], "from": "2000-01-01", "limit": 50}
    )
    assert [e["part"] for e in parts["entries"]] == ["1.005"]
    assert parts["sum"] == "1.005"
    overview: Any = door.answer("overview", {})
    value = overview["net_worth"]["value"]
    assert re.fullmatch(r"-?\d+\.\d{2}", value), value


def test_a_page_writes_a_row_as_the_app_does_exactly() -> None:
    """One row, one reading on both surfaces: a bank's 1.005 reads +1.005 on a page too."""
    assert amount(Decimal("1.005")) == "+1.005"
    assert amount(Decimal("-3299.6")) == "\N{MINUS SIGN}3,299.60"
    assert amount(Decimal("2000")) == "+2,000.00"
