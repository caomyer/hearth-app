"""A brokerage account's activity read into entries (``hearth.plaid.trades``), in memory: each
shape brokerages were seen to send, and, over any sequence of them, entries beancount books
exactly as they stand under strict booking, holding what the reader says they hold, every
amount of money to the cent, with the lots and gains an independent FIFO in fractions finds.

Every security, account and figure is invented.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from beancount.core import convert, inventory
from beancount.core.amount import Amount
from beancount.core.data import Transaction
from beancount.core.position import Cost
from beancount.parser import printer
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from hearth.books import load_ledger
from hearth.plaid.client import Activity, Position, Security
from hearth.plaid.feed import Report
from hearth.plaid.trades import (
    PAID,
    UNCERTAIN,
    Accounts,
    Lot,
    Start,
    Traded,
    Why,
    cash_securities,
    start_of,
    trade,
)
from hearth.valuation.institution import commodity

ACCOUNT = "Assets:Avery:Zq:Brokerage"
ITEM = "item-zq"
DAY = date(2026, 3, 2)
BEFORE = DAY - timedelta(days=1)
"""The day the tests' account starts on, unless a test says otherwise: the day before any of
its activity, so none of it is on the start's own day."""
FUND = Security("sec-fund", "ZQFD", "Zq Fund", "etf")
TRUST = Security("sec-trust", None, "Zq Trust", "mutual fund")
SWEEP = Security("sec-sweep", "ZQSW", "Zq Sweep", "cash")
OPTION = Security("sec-call", "ZQCL", "Zq Call", "derivative")
SECURITIES = {s.security_id: s for s in (FUND, TRUST, SWEEP, OPTION)}
CASH = frozenset({SWEEP.security_id})
TRUSTED = commodity(TRUST.security_id, None)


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
    return trade(ACCOUNT, ITEM, start or Start(BEFORE), activity, SECURITIES, CASH)


def unread(found: Traded) -> dict[str, Why]:
    return {u.activity_id: u.why for u in found.unread}


def held(found: Traded, symbol: str) -> list[tuple[Decimal, Decimal | None]]:
    return [(lot.units, lot.cost) for lot in found.lots.get(symbol, ())]


def gains_of(entry: Transaction) -> list[Decimal]:
    return [
        p.units.number
        for p in entry.postings
        if p.account == Accounts().gains and p.units is not None and p.units.number is not None
    ]


def gains(found: Traded) -> list[Decimal]:
    return [
        p.units.number
        for e in found.entries
        for p in e.postings
        if p.account == Accounts().gains and p.units is not None and p.units.number is not None
    ]


def test_a_buy_is_a_lot_costing_all_the_money_that_left_for_it() -> None:
    found = read([act("b", DAY, "buy", "buy", FUND, "2.5", "251.00", price="100.00", fees="1.00")])
    (entry,) = found.entries
    assert held(found, "ZQFD") == [(Decimal("2.5"), Decimal("100.40"))]
    assert found.money == {"USD": Decimal("-251.00")}
    assert entry.meta["source"] == f"plaid:{ITEM}:b"
    assert entry.flag == "!"
    assert not found.uncertain


def test_a_lots_cost_per_unit_is_what_was_paid_to_the_cent_at_the_fewest_places() -> None:
    """Six-place units, as real holdings have: the cost per unit is written to the fewest places
    that make the lot what was paid, to the cent, so it is never 28 digits long."""
    found = read([act("b", DAY, "buy", "buy", FUND, "0.123456", "10.00")])
    ((units, cost),) = held(found, "ZQFD")
    assert cost is not None
    assert (units * cost).quantize(Decimal("0.01")) == Decimal("10.00")
    assert -cost.as_tuple().exponent <= 6, cost  # type: ignore[operator]


def test_a_sell_gives_up_lots_oldest_first_and_books_the_gain() -> None:
    found = read(
        [
            act("b1", DAY, "buy", "buy", FUND, "2", "200.00"),
            act("b2", DAY + timedelta(days=1), "buy", "buy", FUND, "2", "240.00"),
            act("s", DAY + timedelta(days=2), "sell", "sell", FUND, "-3", "-390.00"),
        ]
    )
    assert held(found, "ZQFD") == [(Decimal(1), Decimal(120))]
    # 390 for three: 200 for the first two, 120 for the third.
    assert gains(found) == [Decimal("-70.00")]


def test_what_is_left_of_a_lot_keeps_its_place_before_a_later_lot_of_another_day() -> None:
    """A lot sold in part comes back dated the day it was bought, so the next sell still gives
    up the rest of it before a lot bought later."""
    found = read(
        [
            act("b1", DAY, "buy", "buy", FUND, "2", "200.00"),
            act("s1", DAY + timedelta(days=2), "sell", "sell", FUND, "-1", "-150.00"),
            act("b2", DAY + timedelta(days=1), "buy", "buy", FUND, "2", "300.00"),
            act("s2", DAY + timedelta(days=3), "sell", "sell", FUND, "-1", "-150.00"),
        ]
    )
    # The second sell gives up the first lot's rest, at 100.00, not the later lot at 150.00.
    assert gains(found) == [Decimal("-50.00"), Decimal("-50.00")]
    assert [(lot.units, lot.day) for lot in found.lots["ZQFD"]] == [
        (Decimal(2), DAY + timedelta(days=1))
    ]


def test_a_sell_on_the_day_of_its_buy_gives_up_what_was_bought_that_day() -> None:
    found = read(
        [
            act("s", DAY, "sell", "sell", FUND, "-1", "-110.00"),
            act("b", DAY, "buy", "buy", FUND, "1", "100.00"),
        ]
    )
    assert not found.unread
    assert gains(found) == [Decimal("-10.00")]
    assert held(found, "ZQFD") == []


def test_a_sell_of_units_at_no_known_cost_books_no_gain_on_them() -> None:
    start = Start(BEFORE, {"ZQFD": (Lot(Decimal(4), BEFORE, None, "USD"),)})
    found = read([act("s", DAY, "sell", "sell", FUND, "-1", "-130.00")], start)
    assert not gains(found)
    assert held(found, "ZQFD") == [(Decimal(3), None)]


def test_a_sell_for_nothing_or_less_gives_up_its_units_all_the_same() -> None:
    """A sell at no price gives up its units for nothing, a loss of what they cost; one whose
    fees came to more than it brought takes money out as well; later sells give up the lots
    that are left, not the ones these gave up."""
    found = read(
        [
            act("b", DAY, "buy", "buy", FUND, "10", "1000.00"),
            act("z", DAY + timedelta(days=1), "sell", "sell", FUND, "-4", "0"),
            act("f", DAY + timedelta(days=1), "sell", "sell", FUND, "-1", "0.50"),
            act("s", DAY + timedelta(days=2), "sell", "sell", FUND, "-5", "-600.00"),
        ]
    )
    assert not found.unread
    assert gains(found) == [Decimal("100.50"), Decimal("400.00"), Decimal("-100.00")]
    assert held(found, "ZQFD") == []
    assert found.money == {"USD": Decimal("-400.50")}
    # No leg of nothing: the sell for nothing writes no cash and no zero gain.
    for entry in found.entries:
        assert all(p.units is None or p.units.number != 0 for p in entry.postings), entry


def test_what_was_paid_is_kept_whole_across_many_fractional_lots() -> None:
    """A hundred buys of three units for 10.00 each: their lots cost 1,000.00 in all, as was
    paid, whatever the carrier's places; selling all 300 for 1,100.00 gains 100.00 exactly;
    selling part of a lot leaves the rest of what was paid on it."""
    buys = [act(f"b{n:03}", DAY, "buy", "buy", FUND, "3", "10.00") for n in range(100)]
    found = read(buys)
    assert sum((lot.paid or Decimal(0) for lot in found.lots["ZQFD"]), Decimal(0)) == Decimal(
        "1000.00"
    )
    (carried,) = {lot.cost for lot in found.lots["ZQFD"]}
    assert carried is not None
    assert carried.as_tuple().exponent < -2, carried  # type: ignore[operator]
    assert abs(3 * carried - Decimal("10.00")) <= Decimal("0.0000001")
    sold = read(
        [*buys, act("s", DAY + timedelta(days=1), "sell", "sell", FUND, "-300", "-1100.00")]
    )
    assert gains(sold) == [Decimal("-100.00")]
    part = read([*buys[:1], act("s", DAY + timedelta(days=1), "sell", "sell", FUND, "-1", "-5.00")])
    ((units, _),) = held(part, "ZQFD")
    (lot,) = part.lots["ZQFD"]
    # What is left keeps the day it was bought, for its holding period and its place in FIFO.
    assert lot.day == DAY
    back_posting = part.entries[-1].postings[1]
    assert back_posting.cost is not None
    assert back_posting.cost.date == DAY
    given_up, back = (Decimal((p.meta or {})[PAID]) for p in part.entries[-1].postings[:2])
    paid_given = given_up - back
    assert units == Decimal(2)
    assert lot.paid == Decimal("6.67")
    assert (given_up, back, paid_given) == (Decimal("10.00"), Decimal("6.67"), Decimal("3.33"))
    assert gains(part) == [-(Decimal("5.00") - paid_given)]


def equal_pieces(tmp_path: Path, units: Decimal, paid: Decimal, piece: Decimal, at: str) -> None:
    """A lot sold in equal pieces, the last of it in what is left: what is left of what was
    paid stays within nothing and what was paid after every sell and ends at nothing, every
    gain is what the sell brought less what was paid for what it gave up, exactly, and the
    entries load under strict booking."""
    pieces = int(units / piece)
    history = [act("b", DAY, "buy", "buy", FUND, str(units), str(paid))]
    history += [
        act(f"s{n:04}", DAY + timedelta(days=1), "sell", "sell", FUND, str(-piece), f"-{at}")
        for n in range(pieces)
    ]
    rest = units - pieces * piece
    if rest:
        history.append(
            act("z", DAY + timedelta(days=2), "sell", "sell", FUND, str(-rest), f"-{at}")
        )
    found = read(history)
    assert not found.unread
    assert held(found, "ZQFD") == []
    left = paid
    given_in_all = Decimal(0)
    for entry in found.entries[1:]:
        marks = [Decimal((p.meta or {})[PAID]) for p in entry.postings if PAID in (p.meta or {})]
        given = marks[0] - (marks[1] if len(marks) > 1 else Decimal(0))
        left = marks[1] if len(marks) > 1 else Decimal(0)
        assert Decimal(0) <= left <= paid, entry
        assert -sum(gains_of(entry), Decimal(0)) == Decimal(at) - given, entry
        given_in_all += given
    assert left == 0
    assert given_in_all == paid
    to = Accounts()
    opened = [ACCOUNT, to.gains, "Equity:Opening-Balances"]
    text = [
        'option "operating_currency" "USD"\n',
        'option "booking_method" "STRICT"\n',
        *(f"2026-01-01 open {name}\n" for name in opened),
        *(printer.format_entry(e) for e in found.entries),
    ]
    ledger = tmp_path / f"pieces-{units}-{piece}.beancount"
    ledger.write_text("\n".join(text))
    load_ledger(ledger)


def test_a_lot_sold_in_many_equal_pieces_gives_up_exactly_what_was_paid(tmp_path: Path) -> None:
    equal_pieces(tmp_path, Decimal(1000), Decimal("10.00"), Decimal("1.5"), "0.02")
    equal_pieces(tmp_path, Decimal("12.8913"), Decimal("1289.13"), Decimal("0.3913"), "40.00")
    equal_pieces(tmp_path, Decimal(3), Decimal("10.00"), Decimal(1), "4.00")


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    units=st.decimals(min_value="1", max_value="2000", places=4),
    paid=st.decimals(min_value="0.01", max_value="5000", places=2),
    pieces=st.integers(min_value=2, max_value=60),
    at=st.decimals(min_value="0.01", max_value="50", places=2),
)
def test_any_lot_sold_in_equal_pieces_gives_up_exactly_what_was_paid(
    tmp_path: Path, units: Decimal, paid: Decimal, pieces: int, at: Decimal
) -> None:
    piece = (units / pieces).quantize(Decimal("0.0001"))
    if piece <= 0:
        return
    equal_pieces(tmp_path, units, paid, piece, str(at))


def test_an_amount_finer_than_the_cent_is_rounded_before_anything_is_read() -> None:
    """A Plaid amount with three places is rounded half to even first: the cash leg and what
    was paid agree, to the cent, and what the rounding left is in neither, for a later report's
    cash to find."""
    found = read([act("b", DAY, "buy", "buy", FUND, "1", "10.005")])
    (entry,) = found.entries
    cash = [p for p in entry.postings if p.units is not None and p.units.currency == "USD"]
    assert [p.units.number for p in cash if p.units is not None] == [Decimal("-10.00")]
    assert found.lots["ZQFD"][0].paid == Decimal("10.00")


def test_a_sell_giving_up_any_unit_of_unknown_cost_books_no_gain_as_known() -> None:
    """Two units at no known cost and three bought: selling four writes what the known lots
    gained, so the entry balances, and says its gain is not known; so does units at no known
    cost given up for money out."""
    start = Start(BEFORE, {"ZQFD": (Lot(Decimal(2), BEFORE, None, ""),)})
    found = read(
        [
            act("b", DAY, "buy", "buy", FUND, "3", "300.00"),
            act("s", DAY + timedelta(days=1), "sell", "sell", FUND, "-4", "-500.00"),
        ],
        start,
    )
    sold = found.entries[-1]
    assert sold.meta[UNCERTAIN] is True
    # 500.00 for four: two at no known cost at 125.00 each, two of the 100.00 lots: what the
    # known lots gained, 50.00, never what all four brought over the known lots' cost.
    assert gains_of(sold) == [Decimal("-50.00")]
    # Marked on the leg itself, so no reader of postings sums it as a known gain.
    (leg,) = [p for p in sold.postings if p.account == Accounts().gains]
    assert (leg.meta or {}).get(UNCERTAIN) is True
    out = read([act("s", DAY, "sell", "sell", FUND, "-1", "2.00")], start)
    assert out.entries[-1].meta[UNCERTAIN] is True


def test_a_reinvestment_of_negative_units_is_not_one() -> None:
    found = read(
        [
            act("d", DAY, "cash", "dividend", FUND, amount="-10.00"),
            act("b", DAY, "buy", "buy", FUND, "-0.5", "10.00"),
        ]
    )
    assert unread(found) == {"b": Why.NO_UNITS}
    assert found.money == {"USD": Decimal("10.00")}
    assert found.uncertain == {"ZQFD": DAY}


def test_a_split_of_units_at_no_known_cost_needs_no_exact_ratio() -> None:
    start = Start(
        BEFORE,
        {"ZQFD": (Lot(Decimal(3), BEFORE, None, ""), Lot(Decimal(3), BEFORE, None, ""))},
    )
    found = read([act("x", DAY, "transfer", "split", FUND, "1")], start)
    assert not found.unread
    assert sum((units for units, _ in held(found, "ZQFD")), Decimal(0)) == Decimal(7)


def test_a_sell_of_more_than_is_held_is_not_read_and_its_security_is_uncertain() -> None:
    found = read(
        [
            act("s", DAY, "sell", "sell", FUND, "-1", "-130.00"),
            act("b", DAY + timedelta(days=1), "buy", "buy", FUND, "2", "200.00"),
            act("t", DAY + timedelta(days=2), "sell", "sell", FUND, "-1", "-120.00"),
        ]
    )
    assert unread(found) == {"s": Why.MORE_THAN_HELD}
    assert found.uncertain == {"ZQFD": DAY}
    later = found.entries[-1]
    assert later.meta[UNCERTAIN] is True


def test_a_dividend_and_a_buy_of_it_the_same_day_are_one_reinvestment() -> None:
    found = read(
        [
            act("d", DAY, "cash", "dividend", FUND, amount="-39.13"),
            act("r", DAY, "buy", "buy", FUND, "0.3913", "39.13", price="100.00"),
        ]
    )
    (entry,) = found.entries
    assert entry.meta["also"] == "r"
    assert held(found, "ZQFD") == [(Decimal("0.3913"), Decimal("100.00"))]
    assert found.money == {}
    assert {p.account for p in entry.postings} == {ACCOUNT, Accounts().dividends}


def test_a_dividend_that_carries_units_is_its_money() -> None:
    """Plaid writes units beside some dividends, either sign: the dividend is its money all the
    same, and its reinvestment is read with it; units no buy spends leave its security
    uncertain, as nothing here says what they were."""
    for units in ("-0.5", "0.5"):
        found = read(
            [
                act("d", DAY, "cash", "dividend", FUND, units, "-10.00"),
                act("b", DAY, "buy", "buy", FUND, "0.5", "10.00"),
            ]
        )
        assert not found.unread, units
        assert held(found, "ZQFD") == [(Decimal("0.5"), Decimal(20))], units
        assert not found.uncertain
    alone = read([act("d", DAY, "cash", "dividend", FUND, "-0.5", "-10.00")])
    assert not alone.unread
    assert alone.money == {"USD": Decimal("10.00")}
    assert alone.uncertain == {"ZQFD": DAY}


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


def test_a_split_of_units_at_no_known_cost_restates_their_units() -> None:
    start = Start(BEFORE, {"ZQFD": (Lot(Decimal(4), BEFORE, None, ""),)})
    found = read([act("x", DAY, "transfer", "split", FUND, "2")], start)
    assert not found.unread
    assert held(found, "ZQFD") == [(Decimal(6), None)]
    later = read(
        [
            act("x", DAY, "transfer", "split", FUND, "2"),
            act("s", DAY + timedelta(days=1), "sell", "sell", FUND, "-6", "-600.00"),
        ],
        start,
    )
    assert not later.unread
    assert held(later, "ZQFD") == []


def test_a_split_no_decimal_holds_is_said_and_its_security_uncertain() -> None:
    found = read(
        [
            act("b", DAY, "buy", "buy", FUND, "3", "100.00"),
            act("x", DAY + timedelta(days=1), "transfer", "split", FUND, "1"),
        ]
    )
    assert unread(found) == {"x": Why.INEXACT}
    assert found.uncertain == {"ZQFD": DAY + timedelta(days=1)}


def test_a_trade_on_the_starts_own_day_leaves_its_security_uncertain() -> None:
    """A report made late in its day may hold that day's trades already: read, as the morning
    rule says, and its security uncertain until a later report tells."""
    found = read([act("b", DAY, "buy", "buy", FUND, "1", "100.00")], Start(DAY))
    assert len(found.entries) == 1
    assert found.uncertain == {"ZQFD": DAY}


def test_what_cannot_be_read_exactly_is_said_and_left_out() -> None:
    start = Start(BEFORE, {"ZQFD": (Lot(Decimal(4), BEFORE, None, "USD"),)})
    found = read(
        [
            act("old", BEFORE - timedelta(days=1), "buy", "buy", FUND, "1", "100.00"),
            act("opt", DAY, "buy", "buy", OPTION, "1", "350.00"),
            act("kind", DAY, "transfer", "transfer", FUND, "3"),
            act("vest", DAY, "cash", "withdrawal", TRUST, "1.5"),
            act("oops", DAY, "buy", "buy", FUND, "1", "100.00"),
            act("undo", DAY, "cancel", "cancel", FUND, "-1", "-100.00", cancels="oops"),
            act("none", DAY, "cash", "deposit", amount="-5.00", currency=None),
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
    }
    assert not found.entries
    assert held(found, "ZQFD") == [(Decimal(4), None)]
    assert found.uncertain == {"ZQFD": DAY, TRUSTED: DAY}


def test_a_row_sent_again_is_read_once_as_last_sent() -> None:
    first = act("b", DAY, "buy", "buy", FUND, "1", "100.00")
    again = act("b", DAY, "buy", "buy", FUND, "2", "210.00")
    found = read([first, again])
    assert len(found.entries) == 1
    assert held(found, "ZQFD") == [(Decimal(2), Decimal(105))]


def test_a_start_is_a_report_each_security_one_lot_of_the_reports_day() -> None:
    reported = datetime(2026, 3, 2, 12, tzinfo=UTC)
    fund = Position(
        "acct", "sec-fund", "ZQFD", "Zq Fund", False, Decimal("2.5"), None, "USD", Decimal("240.00")
    )
    sweep = Position(
        "acct", "sec-sweep", "ZQSW", "Zq Sweep", True, Decimal(300), Decimal("300.00"), "USD"
    )
    report = Report("item", "acct", reported, (fund, sweep))
    cash = cash_securities([report], {})
    assert cash == {"sec-sweep"}
    day = reported.astimezone().date()
    assert start_of(report, cash) == Start(
        day, {"ZQFD": (Lot(Decimal("2.5"), day, None, "USD"),)}, {"USD": Decimal("300.00")}
    )
    taken = start_of(report, cash, basis=True)
    assert taken.lots["ZQFD"] == (
        Lot(Decimal("2.5"), day, Decimal("96.00"), "USD", Decimal("240.00")),
    )


UNITS = st.decimals(min_value="0.000001", max_value="50", places=6)
MONEY = st.decimals(min_value="0.01", max_value="5000", places=2)


@st.composite
def histories(draw: st.DrawFn) -> list[Activity]:
    """Any run of buys, sells (for nothing among them), reinvested dividends, splits and money
    in and out of two securities, six-place units among them, over a few weeks."""
    found: list[Activity] = []
    for n in range(draw(st.integers(min_value=1, max_value=25))):
        day = DAY + timedelta(days=draw(st.integers(min_value=0, max_value=30)))
        security = draw(st.sampled_from([FUND, TRUST]))
        kind = draw(st.sampled_from(["buy", "sell", "free", "reinvest", "split", "deposit", "fee"]))
        key = f"a{n}"
        if kind == "buy":
            found.append(act(key, day, "buy", "buy", security, str(draw(UNITS)), str(draw(MONEY))))
        elif kind in {"sell", "free"}:
            units = draw(UNITS)
            money = draw(MONEY) if kind == "sell" else Decimal(0)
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


def fifo(history: Sequence[Activity], start: Start, found: Traded) -> Fraction:
    """The gain an independent FIFO finds, in fractions, over the rows the reader read, every
    sell's money at its cent and every known lot at what was paid for it."""
    read_ids = {u.activity_id for u in found.unread}
    lots: dict[str, list[list[Fraction | None]]] = {
        k: [[Fraction(lot.units), None if lot.cost is None else Fraction(lot.cost)] for lot in v]
        for k, v in start.lots.items()
    }
    total = Fraction(0)
    order = {"buy": 0, "cash": 1, "fee": 2, "transfer": 3, "sell": 4}
    for a in sorted(history, key=lambda a: (a.day, order.get(a.type, 5), a.activity_id)):
        if a.activity_id in read_ids or a.security_id is None or a.quantity is None:
            continue
        symbol = commodity(a.security_id, SECURITIES[a.security_id].ticker)
        units = Fraction(a.quantity)
        if a.type == "buy" and a.amount is not None:
            lots.setdefault(symbol, []).append([units, Fraction(a.amount) / units])
        elif a.type == "transfer" and a.subtype == "split":
            have = sum((lot[0] or Fraction(0) for lot in lots[symbol]), Fraction(0))
            ratio = (have + units) / have
            for lot in lots[symbol]:
                assert lot[0] is not None
                lot[0] *= ratio
                lot[1] = None if lot[1] is None else lot[1] / ratio
        elif a.type == "sell" and a.amount is not None:
            left = -units
            price = -Fraction(a.amount) / left
            while left:
                lot = lots[symbol][0]
                assert lot[0] is not None
                taken = min(lot[0], left)
                left -= taken
                lot[0] -= taken
                if lot[1] is not None:
                    total += taken * (price - lot[1])
                if not lot[0]:
                    lots[symbol].pop(0)
    return total


@settings(
    max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(history=histories(), unknown=st.decimals(min_value="0", max_value="5", places=3))
def test_any_history_books_exactly_under_strict_booking(
    tmp_path: Path, history: list[Activity], unknown: Decimal
) -> None:
    """Whatever the activity, the entries load under strict booking with no error, every
    reduction naming its lot; the account then holds what the reader says it holds; every
    amount of money is to the cent and every entry is out by at most half of one; and the
    gains are what an independent FIFO finds, within half a cent a sell."""
    lots = [Lot(Decimal(3), DAY - timedelta(days=40), Decimal(90), "USD", Decimal(270))]
    if unknown:
        lots.append(Lot(unknown, DAY - timedelta(days=40), None, ""))
    start = Start(BEFORE, {"ZQFD": tuple(lots)})
    found = read(history, start)
    to = Accounts()
    opened = [ACCOUNT, to.dividends, to.interest, to.gains, to.fees, to.taxes, to.transfers]
    text = [
        'option "operating_currency" "USD"\n',
        'option "booking_method" "STRICT"\n',
        *(f"2026-01-01 open {name}\n" for name in [*opened, "Equity:Opening-Balances"]),
        '2026-01-21 * "Opening"\n'
        f"  {ACCOUNT}  3 ZQFD {{90 USD, 2026-01-21}}\n"
        + (f"  {ACCOUNT}  {unknown} ZQFD\n" if unknown else "")
        + "  Equity:Opening-Balances  -270 USD\n"
        + (f"  Equity:Opening-Balances  -{unknown} ZQFD\n" if unknown else ""),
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
    parsed = balance.get_positions()  # type: ignore[no-untyped-call]
    units: dict[str, Decimal] = {}
    for position in parsed:
        units[position.units.currency] = units.get(position.units.currency, Decimal(0)) + (
            position.units.number
        )
    expected = {
        symbol: sum((lot.units for lot in lots), Decimal(0)) for symbol, lots in found.lots.items()
    }
    expected.update({c: n for c, n in found.money.items() if n})
    assert {k: v for k, v in units.items() if v} == {k: v for k, v in expected.items() if v}
    assert not any(p.units.number < 0 for p in parsed if p.cost)
    # As the books will hold them, never parsed: every reduction meets its own lot exactly.
    kept = inventory.Inventory()
    opened_on = DAY - timedelta(days=40)
    kept.add_amount(Amount(Decimal(3), "ZQFD"), Cost(Decimal(90), "USD", opened_on, None))
    if unknown:
        kept.add_amount(Amount(unknown, "ZQFD"))
    for entry in found.entries:
        for posting in entry.postings:
            if posting.account == ACCOUNT:
                kept.add_position(posting)
        # Money to the cent; the entry out by at most half of one, in nothing but its rounding.
        for posting in entry.postings:
            if posting.units is not None and posting.units.currency == "USD":
                number = posting.units.number
                assert number is not None
                assert number == number.quantize(Decimal("0.01")), posting
        residue = sum(
            (convert.get_weight(p).number for p in entry.postings if p.units is not None),  # type: ignore[no-untyped-call]
            Decimal(0),
        )
        assert abs(residue) <= Decimal("0.005"), (entry, residue)
    after = kept.get_positions()  # type: ignore[no-untyped-call]
    assert not any(p.units.number < 0 for p in after if p.cost), kept
    assert sorted(map(str, after)) == sorted(map(str, parsed))
    # What was paid is the truth, to the cent: a holding's cost is what was paid for what it
    # still holds, and every gain anyone may know is what was brought less what was paid.
    paid_in = Decimal(270)
    for entry in found.entries:
        given = Decimal(0)
        for posting in entry.postings:
            if (
                posting.account != ACCOUNT
                or posting.cost is None
                or PAID not in (posting.meta or {})
            ):
                continue
            number = Decimal((posting.meta or {})[PAID])
            assert posting.units is not None
            assert posting.units.number is not None
            if posting.units.number > 0:
                paid_in += number
                given -= number
            else:
                paid_in -= number
                given += number
        if entry.meta.get(UNCERTAIN) or entry.narration != "sell sell":
            continue
        cash = sum(
            (
                p.units.number or Decimal(0)
                for p in entry.postings
                if p.account == ACCOUNT and p.units is not None and p.units.currency == "USD"
            ),
            Decimal(0),
        )
        assert -sum((Decimal(n) for n in gains_of(entry)), Decimal(0)) == cash - given, entry
    held_paid = sum(
        (lot.paid or Decimal(0) for lots in found.lots.values() for lot in lots), Decimal(0)
    )
    assert held_paid == paid_in
    sells = sum(1 for a in history if a.type == "sell")
    booked = -sum((Fraction(n) for n in gains(found)), Fraction(0))
    # Bare units given up for money out are a loss the reader books and FIFO cannot price.
    if not unknown:
        assert abs(booked - fifo(history, start, found)) <= Fraction(sells + 1, 200)
