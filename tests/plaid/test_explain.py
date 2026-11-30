"""``hearth plaid activity --explain``: how far a brokerage's activity explains each step
between what it said an account holds, told in counts alone (``hearth.plaid.explain``).

Its output is meant to leave the machine, so the tests hold it to saying nothing anyone holds:
every digit it prints is a count it makes, and no id, symbol, name or figure from the feed
appears in it, whatever the feed holds.
"""

import argparse
import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from hearth.plaid import cli as plaid_cli
from hearth.plaid import explain as explain_module
from hearth.plaid.activity import fetch_activity
from hearth.plaid.explain import explain
from hearth.plaid.fake import FakeAccount, FakeActivity, FakeHolding, FakeInstitution
from hearth.plaid.feed import Feed
from hearth.plaid.holdings import price_holdings
from tests.conftest import World, link

MARKET = FakeHolding("ZQMK", "Zq Whole Market", Decimal(10), Decimal("100.00"), "etf")
TRUST = FakeHolding(None, "Sorrel Stable Value Trust", Decimal(40), Decimal("10.00"))
SWEEP = FakeHolding("ZQSW", "Zq Sweep Fund", Decimal(500), Decimal("1.00"), "cash")
SPLIT = FakeHolding("ZQSP", "Zq Splitting Co", Decimal(5), Decimal("80.00"), "equity")

BROKERAGE = FakeInstitution(
    "ins_sorrel",
    "Sorrel Brokerage",
    (
        FakeAccount(
            "ind",
            "Individual",
            "6021",
            "investment",
            "brokerage",
            Decimal("3000.00"),
            holdings=(MARKET, TRUST, SWEEP, SPLIT),
        ),
    ),
)
"""Between its two reports the account buys more of a fund, sells some of a trust with the
sell's quantity sent positive, reinvests a dividend, sweeps cash into and out of its sweep fund,
buys by mistake and cancels it, takes a contribution, and a stock doubles its shares in a split
the activity never mentions."""

CURRENT_AFTER = Decimal("3000.00") + Decimal("39.13") + Decimal("250.00")
"""What the account is worth after: the reinvested dividend and the contribution are new; every
other trade moved money and securities alike, and the split changed neither."""


@pytest.fixture
def explained(world: World) -> tuple[World, list[str]]:
    world.plaid.institutions[BROKERAGE.id] = BROKERAGE
    item_id = link(world, "avery", BROKERAGE.id)
    conn = world.connect()
    try:
        price_holdings(conn, world.settings.feed_database, world.setup, world.clock)
        day = world.clock().astimezone().date()
        world.plaid.trade(
            item_id,
            "ind",
            (
                FakeActivity(
                    "more",
                    day + timedelta(days=1),
                    "buy",
                    "buy",
                    MARKET,
                    Decimal("2.5"),
                    Decimal("100.00"),
                    Decimal("250.00"),
                ),
                FakeActivity(
                    "trim",
                    day + timedelta(days=1),
                    "sell",
                    "sell",
                    TRUST,
                    Decimal(4),
                    Decimal("10.00"),
                    Decimal("-40.00"),
                ),
                FakeActivity(
                    "paid",
                    day + timedelta(days=2),
                    "cash",
                    "dividend",
                    MARKET,
                    amount=Decimal("-39.13"),
                ),
                FakeActivity(
                    "again",
                    day + timedelta(days=2),
                    "buy",
                    "dividend reinvestment",
                    MARKET,
                    Decimal("0.3913"),
                    Decimal("100.00"),
                    Decimal("39.13"),
                ),
                FakeActivity(
                    "in",
                    day + timedelta(days=3),
                    "buy",
                    "buy",
                    SWEEP,
                    Decimal(300),
                    Decimal("1.00"),
                    Decimal("300.00"),
                ),
                FakeActivity(
                    "out",
                    day + timedelta(days=4),
                    "sell",
                    "sell",
                    SWEEP,
                    Decimal(-500),
                    Decimal("1.00"),
                    Decimal("-500.00"),
                ),
                FakeActivity(
                    "oops",
                    day + timedelta(days=4),
                    "buy",
                    "buy",
                    MARKET,
                    Decimal(1),
                    Decimal("100.00"),
                    Decimal("100.00"),
                ),
                FakeActivity(
                    "undo",
                    day + timedelta(days=4),
                    "cancel",
                    "cancel",
                    MARKET,
                    Decimal(-1),
                    Decimal("100.00"),
                    Decimal("-100.00"),
                    cancels="oops",
                ),
                FakeActivity(
                    "added",
                    day + timedelta(days=5),
                    "cash",
                    "contribution",
                    amount=Decimal("-250.00"),
                ),
            ),
        )
        world.clock.advance(timedelta(days=7))
        world.plaid.report(item_id, "ind", CURRENT_AFTER)
        world.plaid.hold(
            item_id,
            "ind",
            (
                FakeHolding(
                    "ZQMK", "Zq Whole Market", Decimal("12.8913"), Decimal("100.00"), "etf"
                ),
                FakeHolding(None, "Sorrel Stable Value Trust", Decimal(36), Decimal("10.00")),
                FakeHolding("ZQSW", "Zq Sweep Fund", Decimal(300), Decimal("1.00"), "cash"),
                FakeHolding("ZQSP", "Zq Splitting Co", Decimal(10), Decimal("40.00"), "equity"),
            ),
        )
        price_holdings(conn, world.settings.feed_database, world.setup, world.clock)
        fetch_activity(conn, world.settings.feed_database, world.setup, world.clock)
    finally:
        conn.close()
    with Feed.reading(world.settings.feed_database) as feed:
        return world, explain(feed)


def test_each_security_is_told_whether_its_activity_explains_its_step(
    explained: tuple[World, list[str]],
) -> None:
    """The fund bought and reinvested agrees as sent; the trust agrees once its sell is taken
    as negative; the cancelled buy nets out as sent; the split is units changed by a whole
    multiple that no activity explains."""
    _, lines = explained
    text = "\n".join(lines)
    span = lines.index("  whole span: compared 1")
    step = lines[span + 1]
    assert step.startswith("    securities: agree 1; "), text
    assert "agree with sells taken as negative 1" in step, text
    assert "disagree, units changed by a whole multiple with no activity 1" in step, text
    assert "security " in text


def test_the_shapes_plaid_sends_are_counted(explained: tuple[World, list[str]]) -> None:
    _, lines = explained
    text = "\n".join(lines)
    assert "  buy/dividend reinvestment: 1 - " in text
    assert "  cancel/cancel: 1 - " in text
    assert "  sell/sell: 2 - " in text
    assert (
        "Rows whose subtype says reinvestment: 1;"
        " cash dividends sharing their day and security with a buy: 1."
    ) in lines
    assert "Rows trading a cash security, a sweep's: 2." in lines
    assert "Rows naming one they cancel: 1; of them naming one kept here: 1;" in text


def test_cash_is_told_whether_activity_explains_its_step(
    explained: tuple[World, list[str]],
) -> None:
    """Cash moved by every trade but the sweep's, which is cash to cash, and by the
    contribution: as sent, they explain it."""
    _, lines = explained
    span = lines.index("  whole span: compared 1")
    assert lines[span + 2] == "    cash: agree 1", lines


def test_every_digit_it_prints_is_a_count_it_makes(
    explained: tuple[World, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With every count it makes printed as a mark, nothing it prints holds a digit at all: no
    figure of the feed's reaches its output except as a count."""
    world, _ = explained
    monkeypatch.setattr(explain_module, "_count", lambda n: "#")
    with Feed.reading(world.settings.feed_database) as feed:
        text = "\n".join(explain(feed))
    assert not re.search(r"[0-9]", text), text


def test_a_figure_is_refused_as_a_count() -> None:
    for figure in (Decimal("12.8913"), 1.5, True, "3"):
        with pytest.raises(TypeError):
            explain_module._count(figure)  # type: ignore[arg-type]


def test_nothing_anyone_holds_or_is_named_appears(explained: tuple[World, list[str]]) -> None:
    world, lines = explained
    text = "\n".join(lines)
    with Feed.reading(world.settings.feed_database) as feed:
        accounts = feed.invested()
        securities = feed.securities()
        kept = [a for account in accounts for a in feed.activity(account)]
        reports = [r for account in accounts for r in feed.reports(account)]
    told = {*accounts, *(i for r in reports for i in [r.item_id])}
    for s in securities.values():
        told |= {s.security_id, *(t for t in (s.ticker, s.name) if t)}
    for a in kept:
        told |= {a.activity_id, a.name}
        told |= {str(n) for n in (a.quantity, a.price, a.amount) if n}
    for r in reports:
        for p in r.positions:
            told |= {str(p.quantity), *(str(n) for n in (p.value, p.cost_basis) if n is not None)}
    told -= {"0", "1"}
    leaked = sorted(t for t in told if t and t in text and len(t) > 2)
    assert not leaked, leaked
    assert "Sorrel" not in text


def test_the_command_reads_the_feed_and_writes_nothing(
    explained: tuple[World, list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    world, lines = explained
    feed = world.settings.feed_database
    before = feed.read_bytes()
    stamp = feed.stat().st_mtime_ns

    code = plaid_cli.run(
        argparse.Namespace(plaid_command="activity", approved=False, explain=True), world.settings
    )

    assert code == 0
    assert capsys.readouterr().out.splitlines() == lines
    assert (feed.read_bytes(), feed.stat().st_mtime_ns) == (before, stamp)


def test_with_no_feed_it_says_so_and_makes_none(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from dataclasses import replace

    settings = replace(world.settings, data_dir=tmp_path / "none")
    code = plaid_cli.run(
        argparse.Namespace(plaid_command="activity", approved=False, explain=True), settings
    )
    assert code == 0
    assert "nothing to explain" in capsys.readouterr().out
    assert not settings.feed_database.exists()


ODD = FakeInstitution(
    "ins_tamarack",
    "Tamarack Brokerage",
    (
        FakeAccount(
            "ind",
            "Individual",
            "5150",
            "investment",
            "brokerage",
            Decimal("2000.00"),
            holdings=(
                FakeHolding("ZQOD", "Zq Odd Fund", Decimal(10), Decimal("100.00"), "etf"),
                FakeHolding("ZQSV", "Zq Saver Sweep", Decimal(500), Decimal("1.00"), "cash"),
            ),
        ),
    ),
)
"""A brokerage that sends what booking cannot read at sight: a withdrawal paid from its sweep
fund as the fund's units with no amount, a dividend with units below zero, and a sell at no
price."""


def test_odd_shapes_are_told_by_what_sits_around_them(world: World) -> None:
    """The withdrawal names the sweep fund; cash agrees with the step only once the fund's units
    are taken as money leaving; the dividend and the sell at no price are each explained by the
    step their security makes, as sent."""
    world.plaid.institutions[ODD.id] = ODD
    item_id = link(world, "avery", ODD.id)
    fund = FakeHolding("ZQOD", "Zq Odd Fund", Decimal(10), Decimal("100.00"), "etf")
    sweep = FakeHolding("ZQSV", "Zq Saver Sweep", Decimal(500), Decimal("1.00"), "cash")
    conn = world.connect()
    try:
        day = world.clock().astimezone().date()
        world.plaid.trade(
            item_id,
            "ind",
            (
                FakeActivity(
                    "paid", day + timedelta(days=1), "cash", "withdrawal", sweep, Decimal(100)
                ),
                FakeActivity(
                    "back", day + timedelta(days=2), "cash", "dividend", fund, Decimal("-0.5")
                ),
                FakeActivity("gone", day + timedelta(days=3), "sell", "sell", fund, Decimal(-1)),
            ),
        )
        world.clock.advance(timedelta(days=7))
        world.plaid.report(item_id, "ind", Decimal("1750.00"))
        world.plaid.hold(
            item_id,
            "ind",
            (
                FakeHolding("ZQOD", "Zq Odd Fund", Decimal("8.5"), Decimal("100.00"), "etf"),
                FakeHolding("ZQSV", "Zq Saver Sweep", Decimal(400), Decimal("1.00"), "cash"),
            ),
        )
        price_holdings(conn, world.settings.feed_database, world.setup, world.clock)
        fetch_activity(conn, world.settings.feed_database, world.setup, world.clock)
    finally:
        conn.close()
    with Feed.reading(world.settings.feed_database) as feed:
        lines = explain(feed)
    text = "\n".join(lines)
    (withdrawal,) = [
        line for line in lines if line.startswith("  cash/withdrawal naming a security with no")
    ]
    assert "a cash security 1" in withdrawal, text
    (dividend,) = [line for line in lines if line.startswith("  a dividend with units below zero")]
    assert "its step agrees with it as sent 1" in dividend, text
    assert "same day, another row: " not in dividend, text
    (sell,) = [line for line in lines if line.startswith("  a sell at no price")]
    assert "its step agrees with it as sent 1" in sell, text
    span = lines.index("  whole span: compared 1")
    assert lines[span + 2] == "    cash: disagree 1", text
    assert lines[span + 3].startswith("    where cash disagrees, steps with rows of: "), text
    assert "cash/withdrawal on cash 1" in lines[span + 3], text
    assert lines[span + 4] == (
        "    where cash disagrees, steps it agrees in:"
        " with cash securities' units counted as money, sign turned 1"
    ), text


MISSING = FakeInstitution(
    "ins_aspen",
    "Aspen Brokerage",
    (
        FakeAccount(
            "ind",
            "Individual",
            "7071",
            "investment",
            "brokerage",
            Decimal("1000.00"),
            holdings=(FakeHolding("ZQAS", "Zq Aspen Fund", Decimal(10), Decimal("100.00"), "etf"),),
        ),
    ),
)
"""A brokerage whose cash, after a sale, grows by twice what the sale says it brought."""


def test_a_cash_step_no_reading_explains_is_told_by_what_it_misses(world: World) -> None:
    world.plaid.institutions[MISSING.id] = MISSING
    item_id = link(world, "avery", MISSING.id)
    fund = FakeHolding("ZQAS", "Zq Aspen Fund", Decimal(10), Decimal("100.00"), "etf")
    conn = world.connect()
    try:
        day = world.clock().astimezone().date()
        world.plaid.trade(
            item_id,
            "ind",
            (
                FakeActivity(
                    "sold",
                    day + timedelta(days=1),
                    "sell",
                    "sell",
                    fund,
                    Decimal(-4),
                    Decimal("100.00"),
                    Decimal("-400.00"),
                ),
            ),
        )
        world.clock.advance(timedelta(days=7))
        world.plaid.report(item_id, "ind", Decimal("1400.00"))
        world.plaid.hold(
            item_id,
            "ind",
            (FakeHolding("ZQAS", "Zq Aspen Fund", Decimal(6), Decimal("100.00"), "etf"),),
        )
        price_holdings(conn, world.settings.feed_database, world.setup, world.clock)
        fetch_activity(conn, world.settings.feed_database, world.setup, world.clock)
    finally:
        conn.close()
    with Feed.reading(world.settings.feed_database) as feed:
        lines = explain(feed)
    span = lines.index("  whole span: compared 1")
    assert lines[span + 2] == "    cash: disagree 1", lines
    assert lines[span + 4] == "    where cash disagrees, steps it agrees in: none of these 1", lines
    # All the sale brought, as the fund's worth fell by it, while its units left as sold.
    told = lines[span + 5]
    assert told.startswith("    where no reading agrees, what cash misses: "), lines
    for said in (
        "its sells' units left as the reports say 1",
        "missing by 100 to 1000 in money 1",
        "missing one row's amount: sell/sell on a security 1",
        "missing the change in one position's worth: a security 1",
        "missing the step's sells together 1",
        "missing with the sign of its sells 1",
        "missing, against the step's sells, all 1",
        "the number of cash positions changed across it 1",
        # The sale's amount once more, the one row that alone makes the miss up.
        "a subset of the step's rows, 1 in it, without rows on cash securities,"
        " the only one of its size: sell/sell on a security as sent 1",
        "in the only subset, rows dated the step's first day: 1 1",
        "in the only subset, rows dated its last day: 0 1",
        "in the only subset, days its rows fall on: 1 1",
    ):
        assert said in told, (said, told)


LATE = FakeInstitution(
    "ins_hazel",
    "Hazel Brokerage",
    (
        FakeAccount(
            "ind",
            "Individual",
            "8181",
            "investment",
            "brokerage",
            Decimal("1500.00"),
            holdings=(
                FakeHolding("ZQHZ", "Zq Hazel Fund", Decimal(10), Decimal("100.00"), "etf"),
                FakeHolding("ZQTW", "Zq Twice Fund", Decimal(2), Decimal("50.00"), "etf"),
            ),
        ),
    ),
)
"""A brokerage whose sale's money reaches cash a report late, and which sends one buy under two
ids."""


def test_a_late_sale_and_a_buy_sent_twice_are_told_by_the_readings_that_explain_them(
    world: World,
) -> None:
    world.plaid.institutions[LATE.id] = LATE
    item_id = link(world, "avery", LATE.id)
    hazel = FakeHolding("ZQHZ", "Zq Hazel Fund", Decimal(10), Decimal("100.00"), "etf")
    twice = FakeHolding("ZQTW", "Zq Twice Fund", Decimal(2), Decimal("50.00"), "etf")
    conn = world.connect()
    try:
        day = world.clock().astimezone().date()
        world.plaid.trade(
            item_id,
            "ind",
            (
                FakeActivity(
                    "sold",
                    day + timedelta(days=1),
                    "sell",
                    "sell",
                    hazel,
                    Decimal(-4),
                    Decimal("100.00"),
                    Decimal("-400.00"),
                ),
                FakeActivity(
                    "once",
                    day + timedelta(days=1),
                    "buy",
                    "buy",
                    twice,
                    Decimal(1),
                    Decimal("50.00"),
                    Decimal("50.00"),
                ),
                FakeActivity(
                    "once-again",
                    day + timedelta(days=1),
                    "buy",
                    "buy",
                    twice,
                    Decimal(1),
                    Decimal("50.00"),
                    Decimal("50.00"),
                ),
            ),
        )
        moved = (
            FakeHolding("ZQHZ", "Zq Hazel Fund", Decimal(6), Decimal("100.00"), "etf"),
            FakeHolding("ZQTW", "Zq Twice Fund", Decimal(3), Decimal("50.00"), "etf"),
        )
        # The next morning: shares gone, the bought one in, the sale's money not in cash yet.
        world.clock.advance(timedelta(days=2))
        world.plaid.report(item_id, "ind", Decimal("1050.00"))
        world.plaid.hold(item_id, "ind", moved)
        price_holdings(conn, world.settings.feed_database, world.setup, world.clock)
        # Two days on: the sale's money is in.
        world.clock.advance(timedelta(days=2))
        world.plaid.report(item_id, "ind", Decimal("1450.00"))
        price_holdings(conn, world.settings.feed_database, world.setup, world.clock)
        fetch_activity(conn, world.settings.feed_database, world.setup, world.clock)
    finally:
        conn.close()
    with Feed.reading(world.settings.feed_database) as feed:
        lines = explain(feed)
    text = "\n".join(lines)
    each = lines.index("  each step: compared 2")
    assert "agree with rows alike but for their id counted once 1" in lines[each + 1], text
    # The step the sale is in, and the one its money lands in, each disagree; joined, they
    # agree, and so does the whole span.
    assert lines[each + 2] == "    cash: disagree 2", text
    assert "joined with the next step 1" in lines[each + 4], text
    span = lines.index("  whole span: compared 1")
    assert lines[span + 2] == "    cash: agree 1", text


TWO_CASH = FakeInstitution(
    "ins_rowan",
    "Rowan Brokerage",
    (
        FakeAccount(
            "ind",
            "Individual",
            "9191",
            "investment",
            "brokerage",
            Decimal("1000.00"),
            holdings=(FakeHolding("ZQMM", "Zq Money Fund", Decimal(400), Decimal("1.00"), "cash"),),
        ),
    ),
)
"""A brokerage holding two cash positions, its money fund and its cash, whose money fund grows
by what no row says."""


def test_a_miss_in_one_of_two_cash_positions_is_told_by_which(world: World) -> None:
    world.plaid.institutions[TWO_CASH.id] = TWO_CASH
    item_id = link(world, "avery", TWO_CASH.id)
    conn = world.connect()
    try:
        day = world.clock().astimezone().date()
        world.plaid.trade(
            item_id, "ind", (FakeActivity("dep", day + timedelta(days=1), "cash", "deposit"),)
        )
        world.clock.advance(timedelta(days=3))
        world.plaid.report(item_id, "ind", Decimal("1050.00"))
        world.plaid.hold(
            item_id,
            "ind",
            (FakeHolding("ZQMM", "Zq Money Fund", Decimal(450), Decimal("1.00"), "cash"),),
        )
        price_holdings(conn, world.settings.feed_database, world.setup, world.clock)
        fetch_activity(conn, world.settings.feed_database, world.setup, world.clock)
    finally:
        conn.close()
    with Feed.reading(world.settings.feed_database) as feed:
        lines = explain(feed)
    span = lines.index("  whole span: compared 1")
    told = next(line for line in lines[span:] if "what cash misses" in line)
    assert "a report holds more than one cash position 1" in told, lines
    assert "left out 1" in told, told
    assert "alone as the cash 1" in told, told


def test_a_miss_no_few_rows_make_up_says_so(world: World) -> None:
    """A money fund grows by what no row of the step is near: no subset of its rows explains
    the miss, and it says so."""
    world.plaid.institutions[TWO_CASH.id] = TWO_CASH
    item_id = link(world, "avery", TWO_CASH.id)
    conn = world.connect()
    try:
        day = world.clock().astimezone().date()
        fund = FakeHolding("ZQMM", "Zq Money Fund", Decimal(400), Decimal("1.00"), "cash")
        world.plaid.trade(
            item_id,
            "ind",
            (
                FakeActivity(
                    "fee", day + timedelta(days=1), "fee", "account fee", amount=Decimal("7.00")
                ),
                FakeActivity(
                    "paid",
                    day + timedelta(days=1),
                    "cash",
                    "dividend",
                    fund,
                    amount=Decimal("-3.00"),
                ),
            ),
        )
        world.clock.advance(timedelta(days=3))
        world.plaid.report(item_id, "ind", Decimal("1046.00"))
        world.plaid.hold(
            item_id,
            "ind",
            (FakeHolding("ZQMM", "Zq Money Fund", Decimal(450), Decimal("1.00"), "cash"),),
        )
        price_holdings(conn, world.settings.feed_database, world.setup, world.clock)
        fetch_activity(conn, world.settings.feed_database, world.setup, world.clock)
    finally:
        conn.close()
    with Feed.reading(world.settings.feed_database) as feed:
        lines = explain(feed)
    span = lines.index("  whole span: compared 1")
    told = next(line for line in lines[span:] if "what cash misses" in line)
    assert "no subset of the step's rows explains it 1" in told, told
