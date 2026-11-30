"""A brokerage account's activity read into entries (``hearth.plaid.trades``), in memory: each
shape brokerages were seen to send, and, over any sequence of them, entries beancount books
exactly as they stand under strict booking, holding what the reader says they hold.

Every security, account and figure is invented.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from beancount.core import inventory
from beancount.core.amount import Amount
from beancount.core.data import Transaction
from beancount.core.position import Cost
from beancount.parser import printer
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from hearth.books import load_ledger
from hearth.plaid.client import Activity, Position, Security
from hearth.plaid.feed import Report
from hearth.plaid.trades import Accounts, Lot, Start, Traded, Why, start_of, trade

ACCOUNT = "Assets:Avery:Zq:Brokerage"
ITEM = "item-zq"
DAY = date(2026, 3, 2)
FUND = Security("sec-fund", "ZQFD", "Zq Fund", "etf")
TRUST = Security("sec-trust", None, "Zq Trust", "mutual fund")
SWEEP = Security("sec-sweep", "ZQSW", "Zq Sweep", "cash")
OPTION = Security("sec-call", "ZQCL", "Zq Call", "derivative")
SECURITIES = {s.security_id: s for s in (FUND, TRUST, SWEEP, OPTION)}
CASH = frozenset({SWEEP.security_id})


def act(
    key: str,
    day: date,
    type_: str,
    subtype: str,
    security: Security | None = None,
    quantity: str = "0",
    amount: str = "0",
    *,
    price: str = "0",
    fees: str = "0",
    cancels: str | None = None,
    currency: str | None = "USD",
) -> Activity:
    return Activity(
        activity_id=key,
        account_id="acct",
        security_id=None if security is None else security.security_id,
        day=day,
        name=f"{type_} {subtype}",
        type=type_,
        subtype=subtype,
        quantity=Decimal(quantity),
        price=Decimal(price),
        amount=Decimal(amount),
        fees=Decimal(fees),
        currency=currency,
        cancels=cancels,
    )


def read(activity: Sequence[Activity], start: Start | None = None) -> Traded:
    return trade(ACCOUNT, ITEM, start or Start(DAY), activity, SECURITIES, CASH)


def unread(found: Traded) -> dict[str, Why]:
    return {u.activity_id: u.why for u in found.unread}


def held(found: Traded, symbol: str) -> list[tuple[Decimal, Decimal | None]]:
    return [(lot.units, lot.cost) for lot in found.lots.get(symbol, ())]


def test_a_buy_is_a_lot_costing_all_the_money_that_left_for_it() -> None:
    found = read([act("b", DAY, "buy", "buy", FUND, "2.5", "251.00", price="100.00", fees="1.00")])
    (entry,) = found.entries
    assert held(found, "ZQFD") == [(Decimal("2.5"), Decimal("100.4"))]
    assert found.money == {"USD": Decimal("-251.00")}
    assert entry.meta["source"] == f"plaid:{ITEM}:b"
    assert entry.flag == "!"


def test_a_sell_gives_up_lots_oldest_first_and_books_the_gain() -> None:
    found = read(
        [
            act("b1", DAY, "buy", "buy", FUND, "2", "200.00"),
            act("b2", DAY + timedelta(days=1), "buy", "buy", FUND, "2", "240.00"),
            act("s", DAY + timedelta(days=2), "sell", "sell", FUND, "-3", "-390.00"),
        ]
    )
    assert held(found, "ZQFD") == [(Decimal(1), Decimal(120))]
    sold = found.entries[-1]
    gains = [p for p in sold.postings if p.account == Accounts().gains]
    # 390 for three: 200 for the first two, 120 for the third.
    assert [p.units.number for p in gains if p.units is not None] == [Decimal("-70.00")]


def test_a_sell_of_units_at_no_known_cost_books_no_gain_on_them() -> None:
    start = Start(DAY, {"ZQFD": (Lot(Decimal(4), DAY, None, "USD"),)})
    found = read([act("s", DAY, "sell", "sell", FUND, "-1", "-130.00")], start)
    (sold,) = found.entries
    assert not [p for p in sold.postings if p.account == Accounts().gains]
    assert held(found, "ZQFD") == [(Decimal(3), None)]


def test_a_sell_of_more_than_is_held_is_not_read() -> None:
    found = read([act("s", DAY, "sell", "sell", FUND, "-1", "-130.00")])
    assert unread(found) == {"s": Why.MORE_THAN_HELD}
    assert not found.entries


def test_a_dividend_and_a_buy_of_it_the_same_day_are_one_reinvestment() -> None:
    found = read(
        [
            act("d", DAY, "cash", "dividend", FUND, amount="-39.13"),
            act("r", DAY, "buy", "buy", FUND, "0.3913", "39.13", price="100.00"),
        ]
    )
    (entry,) = found.entries
    assert entry.meta["also"] == "r"
    assert held(found, "ZQFD") == [(Decimal("0.3913"), Decimal(100))]
    assert found.money == {}
    assert {p.account for p in entry.postings} == {ACCOUNT, Accounts().dividends}


def test_a_sweep_is_money_and_its_trades_move_nothing() -> None:
    found = read(
        [
            act("in", DAY, "buy", "buy", SWEEP, "300", "300.00"),
            act("out", DAY, "sell", "sell", SWEEP, "-300", "-300.00"),
            act("paid", DAY, "cash", "dividend", SWEEP, amount="-1.25"),
        ]
    )
    (paid,) = found.entries
    assert found.money == {"USD": Decimal("1.25")}
    assert {p.account for p in paid.postings} == {ACCOUNT, Accounts().dividends}
    assert not found.unread


def test_money_in_and_out_waits_for_pairing_and_fees_and_taxes_are_their_own() -> None:
    found = read(
        [
            act("dep", DAY, "cash", "deposit", amount="-500.00"),
            act("fee", DAY, "fee", "miscellaneous fee", amount="2.00"),
            act("tax", DAY, "cash", "tax withheld", FUND, amount="3.00"),
            act("int", DAY, "cash", "interest", amount="-0.42"),
        ]
    )
    others = {e.meta["source"].rsplit(":", 1)[1]: e.postings[1].account for e in found.entries}
    to = Accounts()
    assert others == {"dep": to.transfers, "fee": to.fees, "tax": to.taxes, "int": to.interest}
    assert found.money == {"USD": Decimal("495.42")}


def test_a_split_restates_every_lot_at_the_same_cost_in_all() -> None:
    found = read(
        [
            act("b", DAY, "buy", "buy", FUND, "5", "400.00"),
            act("x", DAY + timedelta(days=1), "transfer", "split", FUND, "5"),
        ]
    )
    assert held(found, "ZQFD") == [(Decimal(10), Decimal(40))]


def test_what_cannot_be_read_exactly_is_said_and_left_out() -> None:
    start = Start(DAY, {"ZQFD": (Lot(Decimal(4), DAY, None, "USD"),)})
    found = read(
        [
            act("old", DAY - timedelta(days=1), "buy", "buy", FUND, "1", "100.00"),
            act("opt", DAY, "buy", "buy", OPTION, "1", "350.00"),
            act("kind", DAY, "transfer", "transfer", FUND, "3"),
            act("vest", DAY, "cash", "withdrawal", FUND, "1.5"),
            act("oops", DAY, "buy", "buy", FUND, "1", "100.00"),
            act("undo", DAY, "cancel", "cancel", FUND, "-1", "-100.00", cancels="oops"),
            act("none", DAY, "cash", "deposit", amount="-5.00", currency=None),
            act("bare", DAY, "transfer", "split", FUND, "4"),
        ],
        start,
    )
    assert unread(found) == {
        "old": Why.BEFORE,
        "opt": Why.DERIVATIVE,
        "kind": Why.IN_KIND,
        "vest": Why.IN_KIND,
        "oops": Why.CANCELLED,
        "undo": Why.CANCELLED,
        "none": Why.CURRENCY,
        "bare": Why.OTHER,
    }
    assert not found.entries
    assert held(found, "ZQFD") == [(Decimal(4), None)]


def test_a_row_sent_again_is_read_once() -> None:
    once = act("b", DAY, "buy", "buy", FUND, "1", "100.00")
    found = read([once, once])
    assert len(found.entries) == 1


UNITS = st.decimals(min_value="0.0001", max_value="50", places=4)
MONEY = st.decimals(min_value="0.01", max_value="5000", places=2)


@st.composite
def histories(draw: st.DrawFn) -> list[Activity]:
    """Any run of buys, sells, reinvested dividends, splits and money in and out of two
    securities, fractional units among them, over a few weeks."""
    found: list[Activity] = []
    for n in range(draw(st.integers(min_value=1, max_value=25))):
        day = DAY + timedelta(days=draw(st.integers(min_value=0, max_value=30)))
        security = draw(st.sampled_from([FUND, TRUST]))
        kind = draw(st.sampled_from(["buy", "sell", "reinvest", "split", "deposit", "fee"]))
        key = f"a{n}"
        if kind == "buy":
            found.append(act(key, day, "buy", "buy", security, str(draw(UNITS)), str(draw(MONEY))))
        elif kind == "sell":
            units, money = draw(UNITS), draw(MONEY)
            found.append(act(key, day, "sell", "sell", security, str(-units), str(-money)))
        elif kind == "reinvest":
            money = draw(MONEY)
            found.append(act(key, day, "cash", "dividend", security, amount=str(-money)))
            found.append(act(f"{key}r", day, "buy", "buy", security, str(draw(UNITS)), str(money)))
        elif kind == "split":
            found.append(act(key, day, "transfer", "split", security, str(draw(UNITS))))
        elif kind == "deposit":
            found.append(act(key, day, "cash", "deposit", amount=str(-draw(MONEY))))
        else:
            found.append(act(key, day, "fee", "account fee", amount=str(draw(MONEY))))
    return found


@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(history=histories())
def test_any_history_books_exactly_under_strict_booking(
    tmp_path: Path, history: list[Activity]
) -> None:
    """Whatever the activity, the entries load under strict booking with no error, every
    reduction naming its lot, and the account then holds what the reader says it holds."""
    start = Start(DAY, {"ZQFD": (Lot(Decimal(3), DAY - timedelta(days=40), Decimal(90), "USD"),)})
    found = read(history, start)
    to = Accounts()
    opened = [ACCOUNT, to.dividends, to.interest, to.gains, to.fees, to.taxes, to.transfers]
    text = [
        'option "operating_currency" "USD"\n',
        'option "booking_method" "STRICT"\n',
        *(f"2026-01-01 open {name}\n" for name in [*opened, "Equity:Opening-Balances"]),
        '2026-01-21 * "Opening"\n'
        f"  {ACCOUNT}  3 ZQFD {{90 USD, 2026-01-21}}\n"
        "  Equity:Opening-Balances\n",
        *(printer.format_entry(e) for e in found.entries),
    ]
    ledger = tmp_path / f"trades-{abs(hash(tuple(a.activity_id for a in history)))}.beancount"
    ledger.write_text("\n".join(text))
    loaded = load_ledger(ledger)
    balance = inventory.Inventory()
    for entry in loaded.entries:
        if isinstance(entry, Transaction):
            for posting in entry.postings:
                if posting.account == ACCOUNT:
                    balance.add_position(posting)
    units = {
        position.units.currency: position.units.number
        for position in balance.reduce(lambda p: p.units).get_positions()  # type: ignore[no-untyped-call]
    }
    expected = {
        symbol: sum((lot.units for lot in lots), Decimal(0)) for symbol, lots in found.lots.items()
    }
    expected.update({c: n for c, n in found.money.items() if n})
    assert {k: v for k, v in units.items() if v} == {k: v for k, v in expected.items() if v}
    assert not any(
        position.units.number < 0
        for position in balance.get_positions()  # type: ignore[no-untyped-call]
        if position.cost
    )
    # As the books will hold them, never parsed: every reduction meets its own lot exactly.
    kept = inventory.Inventory()
    opened_on = DAY - timedelta(days=40)
    kept.add_amount(Amount(Decimal(3), "ZQFD"), Cost(Decimal(90), "USD", opened_on, None))
    for entry in found.entries:
        for posting in entry.postings:
            if posting.account == ACCOUNT:
                kept.add_position(posting)
    after = kept.get_positions()  # type: ignore[no-untyped-call]
    assert not any(p.units.number < 0 for p in after if p.cost), kept
    parsed = balance.get_positions()  # type: ignore[no-untyped-call]
    assert sorted(map(str, after)) == sorted(map(str, parsed))


def test_a_start_is_a_report_each_security_one_lot_of_the_reports_day() -> None:
    reported = datetime(2026, 3, 2, 12, tzinfo=UTC)
    report = Report(
        "item",
        "acct",
        reported,
        (
            Position(
                "acct",
                "sec-fund",
                "ZQFD",
                "Zq Fund",
                False,
                Decimal("2.5"),
                None,
                "USD",
                Decimal("240.00"),
            ),
            Position(
                "acct",
                "sec-sweep",
                "ZQSW",
                "Zq Sweep",
                True,
                Decimal(300),
                Decimal("300.00"),
                "USD",
            ),
        ),
    )
    day = reported.astimezone().date()
    assert start_of(report) == Start(
        day, {"ZQFD": (Lot(Decimal("2.5"), day, None, "USD"),)}, {"USD": Decimal("300.00")}
    )
    taken = start_of(report, basis=True)
    assert taken.lots["ZQFD"] == (Lot(Decimal("2.5"), day, Decimal(96), "USD"),)
