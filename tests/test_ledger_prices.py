"""A price the household's own ledger states is a price (``valuation.ledgerprices``).

A holding is unpriced only when no source has any price for it, the ledger included; one the
ledger prices only long ago is valued at that price and marked with its age, never dropped.
Every name and figure here is invented.
"""

import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from beancount import loader

from hearth import books
from hearth.disclosure import may_learn, rulings_in
from hearth.ledger_import import import_ledger
from hearth.native.bridge import Bridge, Outcome
from hearth.native.importer import Importer
from hearth.valuation import ledgerprices
from hearth.valuation.holdings import Holding
from hearth.valuation.networth import Freshness, value_holdings
from hearth.valuation.pricetable import PriceTable
from hearth.valuation.quotes import Quote
from tests import household
from tests.conftest import FakeClock, World, build_world
from tests.native import on_disk
from tests.native.test_holdings import ask
from tests.native.test_ledger import settled

READ_AT = datetime(2026, 10, 15, 12, tzinfo=UTC)
DAY = date(2026, 10, 15)


def stated(text: str, currency: str = "USD") -> PriceTable:
    entries, errors, _ = loader.load_string(text)
    assert not errors, errors
    return PriceTable.of(ledgerprices.quotes(entries, currency, READ_AT))


def worth(table: PriceTable, commodity: str, units: str = "10") -> Any:
    held = Holding("Assets:Zq:Fund", commodity, Decimal(units), None)
    return value_holdings([held], table, as_of=DAY, currency="USD").positions[0]


# -- what the ledger states, as the books take it ----------------------------------------------


def test_a_price_the_ledger_states_is_a_price_with_the_file_that_states_it() -> None:
    table = stated("2026-01-01 commodity ZQMF\n2026-10-14 price ZQMF 1.0005 USD\n")

    quote = table("ZQMF", DAY)
    assert quote is not None
    assert (quote.price, quote.as_of, quote.source) == (
        Decimal("1.0005"),
        date(2026, 10, 14),
        "ledger",
    )
    assert quote.source_ref == "<string>"
    assert quote.fetched_at == READ_AT
    assert worth(table, "ZQMF").value == Decimal("10.0050")
    assert worth(table, "ZQMF").freshness is Freshness.CURRENT


def test_an_old_ledger_price_values_the_holding_marked_with_its_age() -> None:
    table = stated("2026-01-01 commodity ZQMF\n2026-09-15 price ZQMF 1.04 USD\n")

    valued = worth(table, "ZQMF", "4000")
    assert valued.value == Decimal("4160.00")
    assert valued.freshness is Freshness.STALE
    assert valued.price_age_days == 30


def test_a_price_of_the_currency_in_a_commodity_prices_the_commodity_by_its_inverse() -> None:
    """As beancount's own price map reads one, exactly: a pound is 1 / 0.8 dollars."""
    table = stated("2026-01-01 commodity ZQGB\n2026-10-14 price USD 0.8 ZQGB\n")

    assert table.price("ZQGB", DAY, "USD") == Decimal(1) / Decimal("0.8")
    assert worth(table, "ZQGB").value == Decimal("12.5")


def test_of_a_direct_and_an_inverse_price_on_one_day_the_direct_one_stands() -> None:
    table = stated(
        "2026-01-01 commodity ZQGB\n2026-10-14 price ZQGB 1.30 USD\n2026-10-14 price USD 0.8 ZQGB\n"
    )

    assert table.price("ZQGB", DAY, "USD") == Decimal("1.30")


def test_a_commodity_priced_only_in_another_currency_says_so() -> None:
    """Two hops are never multiplied: a fund priced in a currency the ledger prices is unpriced,
    and says it is priced in that currency, while that currency held as cash is valued."""
    table = stated(
        "2026-01-01 commodity ZQEU\n2026-01-01 commodity ZQEF\n"
        "2026-10-14 price ZQEU 1.10 USD\n"
        "2026-10-14 price ZQEF 20.00 ZQEU\n"
    )

    fund = worth(table, "ZQEF")
    assert fund.freshness is Freshness.UNPRICED
    assert fund.value is None
    assert fund.quote is not None
    assert fund.quote.currency == "ZQEU"
    assert fund.reason == "priced in ZQEU, and currency conversion is not supported"
    cash = worth(table, "ZQEU", "100")
    assert cash.value == Decimal("110.00")


def test_a_price_in_another_currency_never_hides_one_in_the_books_own() -> None:
    table = stated(
        "2026-01-01 commodity ZQAA\n"
        "2026-10-01 price ZQAA 10.25 USD\n"
        "2026-10-14 price ZQAA 9.50 ZQEU\n"
    )

    assert table.price("ZQAA", DAY, "USD") == Decimal("10.25")


def test_nothing_priced_at_all_is_unpriced() -> None:
    table = stated("2026-01-01 commodity ZQNP\n")

    valued = worth(table, "ZQNP")
    assert valued.freshness is Freshness.UNPRICED
    assert valued.quote is None
    assert valued.reason == "no price recorded"


def test_against_a_stored_price_the_newest_day_wins_and_on_one_day_the_stored_one() -> None:
    """A stored price was fetched or typed after the ledger was written, and a frozen base can
    no longer be corrected; a newer ledger price still beats an older stored one."""
    ledger = ledgerprices.quotes(
        loader.load_string(
            "2026-01-01 commodity ZQAA\n2026-10-10 price ZQAA 11.00 USD\n"
            "2026-10-14 price ZQAA 12.00 USD\n"
        )[0],
        "USD",
        READ_AT,
    )
    fetched = READ_AT - timedelta(days=1)
    stored = PriceTable.of(
        [
            Quote("ZQAA", date(2026, 10, 9), Decimal("10.50"), "USD", "eodhd", "ZQAA.US", fetched),
            Quote("ZQAA", date(2026, 10, 14), Decimal("12.34"), "USD", "plaid", "sec", fetched),
        ]
    )
    table = stored.stating(ledger)

    assert table.price("ZQAA", date(2026, 10, 9), "USD") == Decimal("10.50")
    assert table("ZQAA", date(2026, 10, 12)).source == "ledger"  # type: ignore[union-attr]
    assert table.price("ZQAA", date(2026, 10, 12), "USD") == Decimal("11.00")
    assert table("ZQAA", DAY).source == "plaid"  # type: ignore[union-attr]
    assert [(q.as_of.day, q.source) for q in table.closes("ZQAA", DAY, "USD")] == [
        (9, "eodhd"),
        (10, "ledger"),
        (14, "plaid"),
    ]
    # The table it was made from is left as it was.
    assert stored("ZQAA", date(2026, 10, 12)).source == "eodhd"  # type: ignore[union-attr]


# -- end to end, as the owner met it -----------------------------------------------------------

FUND_ACCOUNT = "Assets:Zq:Brokerage:MoneyMarket"


def kept_ledger(today: date) -> str:
    """A ledger kept before hearth: a money market fund at cost in a brokerage account nothing
    connects, priced forty times by the ledger, the newest a month before today, beside cash
    and euros the ledger prices."""
    text = 'option "operating_currency" "USD"\n\n'
    text += "2020-01-01 commodity ZQMMF\n2020-01-01 commodity ZQEU\n"
    text += f"2020-01-01 open {FUND_ACCOUNT} ZQMMF\n2020-01-01 open Assets:Zq:Cash USD\n"
    text += "2020-01-01 open Assets:Zq:Euros ZQEU\n2020-01-01 open Equity:Opening\n\n"
    text += f'2023-01-05 * "Bought the fund"\n  {FUND_ACCOUNT}  4000 ZQMMF {{1.00 USD}}\n'
    text += "  Equity:Opening\n\n"
    text += '2023-01-05 * "Cash"\n  Assets:Zq:Cash  1000.00 USD\n  Equity:Opening\n\n'
    text += '2023-01-05 * "Euros"\n  Assets:Zq:Euros  200 ZQEU\n  Equity:Opening\n\n'
    last = today - timedelta(days=30)
    for n in range(40):
        text += f"{last - timedelta(days=30 * n)} price ZQMMF {1 + (40 - n) / 1000:.4f} USD\n"
        # Euros are priced the other way round, a dollar in euros, as some ledgers keep them:
        # 1 / 0.8 is 1.25 dollars a euro, the same every month.
        text += f"{last - timedelta(days=30 * n)} price USD 0.8 ZQEU\n"
    return text


@pytest.fixture
def owned(tmp_path: Path, clock: FakeClock) -> Bridge:
    """The household of ``tests.native.on_disk``, with that ledger imported through the path
    ``hearth import-ledger`` takes, every account of it said to be Avery's."""
    settings = on_disk.build(tmp_path / "data", "fixture-passphrase", now=clock())
    source = tmp_path / "kept" / "kept.beancount"
    source.parent.mkdir()
    source.write_text(kept_ledger(clock().astimezone().date()))
    import_ledger(settings, source, now=clock())
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)
    door = Bridge(settings, keeper, clock, importer=Importer(keeper, clock))
    assert door.sign_in("avery", "fixture-passphrase") is Outcome.SIGNED_IN
    owners = settled(door, "ledger_owners")
    door.act("assign_owners", {"owners": {a["account"]: ["avery"] for a in owners["accounts"]}})
    keeper.recompute(wait=True)
    assert keeper.status.failure is None
    return door


def listed(door: Bridge, name: str) -> dict[str, Any]:
    accounts = [a for g in settled(door, "accounts")["groups"] for a in g["accounts"]]
    return next(a for a in accounts if a["name"] == name)


def test_a_fund_only_the_imported_ledger_prices_is_valued_on_every_screen(owned: Bridge) -> None:
    """The owner's finding: the fund was "unpriced", left out of its account and net worth."""
    fund = listed(owned, "Zq Brokerage MoneyMarket")
    # 4,000 units at the newest price the ledger states, 1.0400.
    assert Decimal(fund["balance"]["value"]) == Decimal("4160")
    assert fund["balance"]["is_floor"] is False
    assert fund["balance"]["unpriced"] == []
    # Euros held as cash, priced by the ledger the other way round, at 1.25.
    assert Decimal(listed(owned, "Zq Euros")["balance"]["value"]) == Decimal("250")

    page = settled(owned, "account", {"id": fund["id"]})
    assert page["state"] == "ready"
    assert Decimal(page["account"]["balance"]["value"]) == Decimal("4160")

    held = settled(owned, "holdings")["accounts"]
    found = next(a for a in held if a["name"] == "Zq Brokerage MoneyMarket")["held"][0]
    assert found["freshness"] == "stale"
    assert found["price"]["source"] == "ledger"
    assert found["price"]["age"] == 30
    assert Decimal(found["price"]["value"]) == Decimal("1.04")
    assert found["priced_in"] is None
    assert Decimal(found["gain"]) == Decimal("160")

    overview = settled(owned, "overview")["net_worth"]
    # The bank's 21,038.25, the fund's 4,160.00, 1,000.00 cash and 250.00 in euros.
    assert Decimal(overview["value"]) == on_disk.NET_WORTH + Decimal("5410")
    assert overview["is_floor"] is False
    assert overview["stale_prices"] == 2  # the fund and the euros, each priced a month ago

    sheet = settled(owned, "balance_sheet")
    assert sheet["state"] == "ready"
    assert sheet["assets"]["end"]["is_floor"] is False
    assert Decimal(sheet["assets"]["end"]["value"]) == Decimal("21650.40") + Decimal("5410")
    assert sheet["valuing"]["unpriced"] == []
    assert sheet["valuing"]["stale"] == 2  # the fund and the euros

    history = settled(owned, "price_history", {"symbol": "ZQMMF"})
    assert len(history["closes"]) == 40
    assert {c["source"] for c in history["closes"]} == {"ledger"}


def test_the_import_and_the_books_value_the_ledger_alike(tmp_path: Path, clock: FakeClock) -> None:
    settings = on_disk.build(tmp_path / "data", "fixture-passphrase", now=clock())
    source = tmp_path / "kept.beancount"
    source.write_text(kept_ledger(clock().astimezone().date()))

    outcome = import_ledger(settings, source, now=clock())

    assert outcome.check.worth.complete
    assert outcome.check.worth.known_total == Decimal("5410")


# -- a ledger inherited where it is ------------------------------------------------------------


def test_a_change_to_the_prices_an_inherited_ledger_includes_is_seen(world: World) -> None:
    """The prices a ledger states are often a file of their own it includes, which a tool
    rewrites: the books stand on it, so it is part of where they stand."""
    prices = world.ledger.parent / "prices.beancount"
    prices.write_text(f"{household.PRICED} price ZQAA 1300.00 USD\n")
    world.ledger.write_text(household.ledger_text() + '\ninclude "prices.beancount"\n')
    world.recompute()
    before = books.standing(world.settings)

    prices.write_text(f"{household.PRICED} price ZQAA 1310.00 USD\n")
    stat = prices.stat()
    os.utime(prices, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    assert books.standing(world.settings) != before


def test_a_ledger_price_on_the_day_of_a_stored_one_gives_way_to_it(world: World) -> None:
    world.ledger.write_text(
        household.ledger_text() + f"\n{household.PRICED} price ZQAA 1300.00 USD\n"
    )
    world.recompute()

    answer = ask(world, "avery", "holdings")
    zqaa = next(h for a in answer["accounts"] for h in a["held"] if h["symbol"] == "ZQAA")
    assert zqaa["price"]["source"] == "eodhd"
    assert zqaa["price"]["value"] == "1234.56"


def test_a_ledger_price_newer_than_a_stored_one_is_the_price(world: World) -> None:
    newer = household.PRICED + timedelta(days=1)
    world.ledger.write_text(household.ledger_text() + f"\n{newer} price ZQAA 1300.00 USD\n")
    world.recompute()

    answer = ask(world, "avery", "holdings")
    zqaa = next(h for a in answer["accounts"] for h in a["held"] if h["symbol"] == "ZQAA")
    assert zqaa["price"]["source"] == "ledger"
    assert zqaa["value"] == "13000.00"


def test_a_holding_priced_only_in_another_currency_says_which(world: World) -> None:
    world.ledger.write_text(
        household.ledger_text()
        + f"""
{household.OPENED} commodity ZQEU
{household.OPENED} commodity ZQEF
2026-10-01 * "Bought a euro fund"
  Assets:Zq:AveryInvest  3 ZQEF {{20.00 USD}}
  Equity:Opening
{household.PRICED} price ZQEU 1.10 USD
{household.PRICED} price ZQEF 18.00 ZQEU
"""
    )
    world.recompute()

    answer = ask(world, "avery", "holdings")
    zqef = next(h for a in answer["accounts"] for h in a["held"] if h["symbol"] == "ZQEF")
    assert zqef["freshness"] == "unpriced"
    assert zqef["value"] is None
    assert zqef["priced_in"] == "ZQEU"


def test_statements_and_history_value_at_the_ledgers_prices(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The balance sheet at market value and net worth at each month end read the same price
    table the books were valued at, the ledger's prices in it."""
    extra = f"""
{household.OPENED} commodity ZQLM
2026-08-03 * "Bought a fund only the ledger prices"
  Assets:Zq:AveryInvest  100 ZQLM {{5.00 USD}}
  Equity:Opening
2026-08-31 price ZQLM 5.50 USD
2026-09-30 price ZQLM 6.00 USD
"""
    world = build_world(tmp_path, clock, imported=True, extra=extra)
    held = world.bookkeeper.status.books
    assert held is not None
    september = next(w for w in held.month_ends if w.as_of == date(2026, 9, 30))
    fund = next(p for p in september.positions if p.holding.commodity == "ZQLM")
    assert fund.value == Decimal("600.00")
    today = next(p for p in held.today.positions if p.holding.commodity == "ZQLM")
    assert today.value == Decimal("600.00")
    assert today.freshness is Freshness.STALE
    assert held.ledger is not None
    assert held.prices.price("ZQLM", date(2026, 8, 31), "USD") == Decimal("5.50")
    assert "ledger" in held.price_sources

    sheet = ask(world, "avery", "balance_sheet")
    assert sheet["state"] == "ready"
    assert sheet["valuing"]["unpriced"] == []
