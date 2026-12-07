"""What Home and the app's frame are told beyond Overview's net worth: who the viewer is, the
newest rows, what net worth is made of, each stale price by name, and each bank's accounts.

Every figure is worked out here from ``tests/household.py`` or the invented books a test
writes, never by hearth. What leaks of one member's to another is the pair tests' to say: the
household is asked, then changed only in what the viewer may not see, then asked again.
"""

import importlib
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth.native.doorway import Doorway
from hearth.sharing import DEFAULT_SHARED, Facet
from tests import household
from tests.conftest import FakeClock, World
from tests.firstday import FirstDay
from tests.household import noon
from tests.native.test_click_through import Crawl
from tests.native.test_screens import kept  # noqa: F401 - a fixture
from tests.native.test_spending import HEAD, kept_as

D = Decimal
EVERYTHING = frozenset(Facet)
NOTHING: frozenset[Facet] = frozenset()


def ask(world: World, viewer: str, screen: str = "overview", **given: object) -> dict[str, Any]:
    return dict(Doorway(world.settings, world.bookkeeper, viewer).answer(screen, given))


def told(door: Doorway, screen: str, given: dict[str, object] | None = None) -> Any:
    """What `door` answers, as the app reads it."""
    return door.answer(screen, given or {})


def bare(answer: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in answer.items() if k != "computed_at"}


@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_the_viewer_is_told_their_own_name(world: World, viewer: str) -> None:
    assert ask(world, viewer)["you"] == viewer.title()


def test_the_newest_rows_are_the_journals_newest_each_where_it_opens(world: World) -> None:
    door = Doorway(world.settings, world.bookkeeper, "avery")
    latest = ask(world, "avery")["latest"]
    whole = told(door, "transactions", {"from": "1900-01-01", "limit": 200})

    newest = [e for e in whole["entries"] if e["kind"] != "balance"][:5]
    assert [(e["date"], e["payee"], e["amount"]) for e in latest] == [
        (e["date"], e["payee"], e["amount"]) for e in newest
    ]
    assert [e["payee"] for e in latest] == [
        "Payee Jacana Hall",
        "Payee Aardvark Payroll",
        "Payee Avocet Market",
        "Payee Saki Sweep",
        "Payee Juniper Joint",
    ]
    Crawl(door).crawl("overview")


HIDDEN = """
2026-10-14 * "Payee Hidden Hoopoe" ""
  Assets:Zq:BlakeSolo  -321.09 USD
  Expenses:Bonsai
"""
"""A row of Blake's own, newer than any row of Avery's."""


def blake_spends(world: World) -> None:
    with world.ledger.open("a") as ledger:
        ledger.write(HIDDEN)
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure


WITHOUT_TRANSACTIONS = {
    "nothing": NOTHING,
    "the default": DEFAULT_SHARED,
    "everything but transactions": EVERYTHING - {Facet.TRANSACTIONS},
}


@pytest.mark.parametrize(
    "shared", list(WITHOUT_TRANSACTIONS.values()), ids=list(WITHOUT_TRANSACTIONS)
)
def test_no_newest_row_is_one_its_viewer_may_not_see(
    world: World, shared: frozenset[Facet]
) -> None:
    """Blake shares anything but transactions, or nothing: a row of Blake's own, however new,
    is none of Avery's or Casey's newest rows; and sharing nothing, Avery's and Casey's Home is
    what it was before Blake spent, every field of it."""
    world.choose("blake", shared)
    before = {v: bare(ask(world, v)) for v in ("avery", "casey")}

    blake_spends(world)

    for viewer in ("avery", "casey"):
        after = bare(ask(world, viewer))
        assert after["latest"] == before[viewer]["latest"], viewer
        assert "Hidden Hoopoe" not in str(after), viewer
        if not shared:
            assert after == before[viewer], viewer
    # Blake's own Home has it first.
    assert ask(world, "blake")["latest"][0]["payee"] == "Payee Hidden Hoopoe"


def test_shared_transactions_are_among_the_newest_rows(world: World) -> None:
    world.choose("blake", frozenset({Facet.TRANSACTIONS}))
    blake_spends(world)

    assert ask(world, "casey")["latest"][0]["payee"] == "Payee Hidden Hoopoe"


def made_of(answer: dict[str, Any]) -> dict[str, Any]:
    found = answer["net_worth"]["made_of"]
    assert found is not None
    return {
        "groups": {g["label"]: D(g["value"]) for g in found["groups"]},
        "shared": {s["name"]: D(s["value"]) for s in found["shared"]},
        "total": D(found["total"]),
    }


def amount(text: str) -> Decimal:
    return D(text.replace(",", ""))


def test_net_worth_is_its_groups_and_each_shared_total(world: World) -> None:
    """Avery reads Avery's and the joint accounts in full, grouped as the balance sheet groups
    them; Blake and Casey share their totals alone, each one figure; all of them add up to
    net worth exactly."""
    answer = ask(world, "avery")

    assert made_of(answer) == {
        "groups": {
            "Cash": amount(household.BALANCE["avery_solo"]) + amount(household.BALANCE["joint"]),
            "Investments": amount(household.BALANCE["avery_invest"]),
        },
        "shared": {
            "Blake": amount(household.NET_WORTH["blake"]),
            "Casey": amount(household.NET_WORTH["casey"]),
        },
        "total": amount(household.HOUSEHOLD_NET_WORTH),
    }
    casey = made_of(ask(world, "casey"))
    assert casey["groups"] == {
        "Cash": amount(household.BALANCE["casey_checking"]),
        "Credit": -amount(household.BALANCE["casey_card"]),
    }
    assert casey["shared"] == {
        "Avery": amount(household.NET_WORTH["avery"]),
        "Blake": amount(household.NET_WORTH["blake"]),
        "Joint accounts": amount(household.JOINT_NET_WORTH),
    }


def test_a_part_sharing_everything_is_in_the_groups_and_one_sharing_nothing_in_none(
    world: World,
) -> None:
    world.choose("blake", EVERYTHING)
    world.choose("casey", NOTHING)

    found = made_of(ask(world, "avery"))

    assert found["shared"] == {}
    assert found["groups"]["Investments"] == amount(household.BALANCE["avery_invest"]) + amount(
        household.BALANCE["blake_solo"]
    )
    assert found["total"] == amount(household.NET_WORTH["avery"]) + amount(
        household.JOINT_NET_WORTH
    ) + amount(household.NET_WORTH["blake"])


@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_what_net_worth_is_made_of_leads_where_it_can(world: World, viewer: str) -> None:
    Crawl(Doorway(world.settings, world.bookkeeper, viewer)).crawl("overview")


def stale(world: World) -> None:
    """Eleven days on from the newest price: every holding is valued at a stale price."""
    world.clock.now = noon(date(2026, 10, 26))
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure


def test_a_stale_price_is_told_by_its_holding_to_whoever_may_see_it(world: World) -> None:
    stale(world)

    avery = ask(world, "avery")
    (found,) = avery["stale"]
    assert (found["symbol"], found["account"]["name"], found["day"], found["age"]) == (
        "ZQAA",
        "Wombat Shares",
        "2026-10-14",
        12,
    )
    assert avery["net_worth"]["stale_prices"] == 1
    # Casey may see no holding of anyone's: the count, as today, and no name.
    assert ask(world, "casey")["stale"] == []
    # Blake shares balances but not net worth: Blake's holdings are behind no figure of
    # Casey's Home, so no stale price of them is told there, by count or name.
    world.choose("blake", frozenset({Facet.ACCOUNT_BALANCES}))
    casey = ask(world, "casey")
    assert (casey["stale"], casey["net_worth"]["stale_prices"]) == ([], 0)
    # Blake shares both: Casey is told Blake's stale price, by name, and counts it.
    world.choose("blake", frozenset({Facet.ACCOUNT_BALANCES, Facet.NET_WORTH_TOTAL}))
    casey = ask(world, "casey")
    assert [s["symbol"] for s in casey["stale"]] == ["ZQBB"]
    assert casey["net_worth"]["stale_prices"] == 1


def test_a_bank_names_the_accounts_it_feeds_to_its_holder_alone(
    kept: Doorway,  # noqa: F811
) -> None:
    avery = told(kept, "banks")
    listed = {a["id"]: a["name"] for g in told(kept, "accounts")["groups"] for a in g["accounts"]}

    (bank,) = avery["banks"]
    assert bank["accounts"]
    assert {a["id"]: a["name"] for a in bank["accounts"]}.items() <= listed.items()
    assert bank["needs_sign_in"] is False
    blake = Doorway(kept.settings, kept.bookkeeper, "blake")
    assert told(blake, "banks")["banks"] == []


UNPRICED_WAITING = """\
2026-01-01 open Assets:Avery:Zq:XA XQZ
2026-01-01 * "Zq Opening" "X"
  Assets:Avery:Zq:XA  1000 XQZ
  Equity:Zq:Opening
2026-06-10 ! "Zq Stall" ""
  review-group: "Zq Stall"
  Assets:Avery:Zq:XA  -100 XQZ
  Equity:Review:Unresolved
2026-06-11 ! "Zq Linen Loft" ""
  review-group: "Zq Linen Loft"
  Assets:Avery:Zq:Checking  -22.71 USD
  Equity:Review:Unresolved
"""
"""Two rows nobody has placed: one in a currency nothing converts, one in dollars."""


def test_rows_not_placed_in_a_currency_nothing_converts_are_said_to_be_left_out(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = kept_as(
        tmp_path, clock, HEAD + UNPRICED_WAITING, date(2026, 6, 20), ("Assets:Avery:Zq:XA",)
    )
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    given: dict[str, object] = {"from": "2026-06-01", "to": "2026-06-20"}

    unreviewed = told(door, "statement_summary", given)["unreviewed"]

    assert (unreviewed["unplaced"], unreviewed["unplaced_out"]) == (2, "22.71")
    assert unreviewed["unplaced_left_out"] == [{"currency": "XQZ", "rows": 1}]
    crawl = Crawl(door)
    crawl.crawl("statement_summary", given)
    crawl.crawl("income_statement", given)
    crawl.crawl("spending", {})


IN_KIND = """\
2026-01-01 open Assets:Avery:Zq:BrokerA
2026-01-01 open Assets:Avery:Zq:BrokerB
2026-01-01 price ZQSTK 100.00 USD
2026-01-02 * "Zq Opening" "Broker"
  Assets:Avery:Zq:BrokerA  10 ZQSTK {90.00 USD}
  Equity:Zq:Opening  -900.00 USD
2026-06-10 * "Zq Move" "In kind"
  Assets:Avery:Zq:BrokerA  -4 ZQSTK {90.00 USD}
  Assets:Avery:Zq:BrokerB  4 ZQSTK {90.00 USD}
"""


def test_a_security_moved_in_kind_between_ones_own_accounts_is_a_row_of_its_holding_alone(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Pins a limit (``docs/native.md``, "The journal"): the journal tells money, and four
    shares moved at their cost between two of Avery's own brokerages move none. So the move
    is no row of the household's journal, nor of either account's, nor of "Between your
    accounts"; it is a row of each account's journal narrowed to the security, by the units
    it moved there, which is where the account's holding of it opens."""
    brokers = ("Assets:Avery:Zq:BrokerA", "Assets:Avery:Zq:BrokerB")
    fresh = kept_as(tmp_path, clock, HEAD + IN_KIND, date(2026, 6, 20), brokers)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    ids = {a["name"]: a["id"] for g in told(door, "accounts")["groups"] for a in g["accounts"]}
    june: dict[str, object] = {"from": "2026-06-01", "to": "2026-06-20"}

    assert told(door, "transactions", june)["total"] == 0
    for name, units in (("BrokerA", "-4.00"), ("BrokerB", "4.00")):
        assert told(door, "transactions", {**june, "account": ids[name]})["total"] == 0
        held = dict(told(door, "transactions", {**june, "account": ids[name], "security": "ZQSTK"}))
        assert (held["total"], held["sum"]) == (1, units), name
    moved = told(door, "spending")["not_counted"][2]
    assert (moved["key"], moved["rows"], moved["amount"]) == ("moved", 0, "0.00")


def test_an_in_kind_move_nobody_has_checked_is_no_row_any_count_holds(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The same move, flagged as nobody has checked it: it is no row of the journal, so no
    count of rows holds it, as every count of rows is of the rows its journal lists, by one
    rule (`statements.a_row`); and with no review id it waits in no Review either."""
    brokers = ("Assets:Avery:Zq:BrokerA", "Assets:Avery:Zq:BrokerB")
    text = HEAD + IN_KIND.replace('2026-06-10 * "Zq Move"', '2026-06-10 ! "Zq Move"')
    fresh = kept_as(tmp_path, clock, text, date(2026, 6, 20), brokers)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    june: dict[str, object] = {"from": "2026-06-01", "to": "2026-06-20"}

    assert told(door, "statement_summary", june)["unreviewed"]["rows"] == 0
    assert told(door, "transactions", {**june, "show": "unreviewed"})["total"] == 0
    assert told(door, "review")["state"] == "ready"
    assert "Zq Move" not in str(told(door, "review"))
    crawl = Crawl(door)
    crawl.crawl("statement_summary", june)
    crawl.crawl("spending", {})


def private_rows(n: int, start: date) -> str:
    """`n` rows of Blake's own wallet, from `start` on, on the days Avery's newest rows are."""
    return "".join(
        f'{start + timedelta(days=i % 5)} * "Zq Mews {i}" ""\n'
        "  Assets:Blake:Zq:Wallet  -1.00 USD\n  Expenses:Zq:Falconry\n"
        for i in range(n)
    )


def reads(fresh: FirstDay) -> int:
    """How many entries the journal reader turns into rows to answer Avery's Home."""
    journal = importlib.import_module("hearth.disclosure.journal")
    original = journal._Reader.entries
    count = [0]

    def counted(self: Any, entry: Any) -> Any:
        count[0] += 1
        return original(self, entry)

    journal._Reader.entries = counted
    try:
        answer = told(Doorway(fresh.settings, fresh.bookkeeper, "avery"), "overview")
    finally:
        journal._Reader.entries = original
    assert len(answer["latest"]) == 5
    return count[0]


def test_the_newest_rows_cost_nothing_of_anyone_elses_rows(tmp_path: Path) -> None:
    """Home's newest rows read only entries of accounts the viewer may see: as Blake's private
    rows grow, on Avery's own days and after them, what Avery's Home reads stays the same."""
    june = date(2026, 6, 15)
    mine = "".join(
        f'{june + timedelta(days=i)} * "Zq Shop {i}" ""\n'
        "  Assets:Avery:Zq:Checking  -2.00 USD\n  Expenses:Zq:Home\n"
        for i in range(5)
    )
    found = [
        reads(
            kept_as(
                tmp_path / str(n),
                FakeClock(noon(date(2026, 6, 20))),
                HEAD + mine + private_rows(n, june),
                date(2026, 6, 20),
            )
        )
        for n in (100, 200, 400)
    ]
    assert found[0] == found[1] == found[2], found
