"""The statement screens, from disclosure's views, with figures worked out by hand here from
``tests/household.py``, never by hearth.

What each viewer may be told is checked against the contract in ``tests/household.py`` by the
leak crawl in ``test_doorway.py``; the last tests here show that nothing a statement says, on
any tab, for any period and at cost or at market value, depends on a part it leaves out.
"""

import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth import accounts, books, db, demo, figures, members
from hearth.config import Settings
from hearth.disclosure import Disclosure, Worth, may_learn, rulings_in
from hearth.months import Month
from hearth.native.doorway import Doorway
from hearth.plaid import feed
from hearth.reports import statements as statements_engine
from hearth.sharing import DEFAULT_SHARED, Facet
from hearth.valuation.pricestore import PriceStore
from hearth.valuation.pricetable import WIDE
from hearth.valuation.quotes import Quote
from tests import household
from tests.conftest import FakeClock, World
from tests.native.test_click_through import bare
from tests.native.test_doorway import differences
from tests.native.test_screens import kept  # noqa: F401 - a fixture
from tests.native.untold import untold
from tests.test_by_hand import wallet  # noqa: F401 - a fixture
from tests.test_positions import connected

FIXTURES = Path(__file__).parent / "fixtures"
EVERYTHING = frozenset(Facet)
NOTHING: frozenset[Facet] = frozenset()
D = Decimal


def ask(world: World, viewer: str, screen: str, **given: object) -> dict[str, Any]:
    return Doorway(world.settings, world.bookkeeper, viewer).answer(screen, given)


def others(why: dict[str, Any]) -> dict[str, Decimal]:
    return {o["key"]: D(o["amount"]) for o in why["others"]}


def line(answer: dict[str, Any], key: str) -> dict[str, Any]:
    return next(found for found in answer["lines"] if found["key"] == key)


# Avery's own accounts and the joint one, this year so far. Every account opened on Aug 1, so
# what each held before its history is an opening balance: Avery's 52,341.17 less the 917.31
# its rows added, the joint 20,000.42 less its -2,109.19, and ten ZQAA at their cost.
AVERY_OPENING = D("51423.86") + D("22109.61") + D("12345.60")
AVERY_SPENT = D("1311.07") + D("88.83") + D("19.06") + D("1640.84") + D("468.35")
AVERY_NET_WORTH = D("52341.17") + D("12345.60") + D("20000.42")


def test_the_summary_reads_the_viewers_own_and_joint_accounts(world: World) -> None:
    answer = ask(world, "avery", "statement_summary")

    assert answer["state"] == "ready"
    assert answer["period"] == {"from": "2026-01-01", "to": household.TODAY.isoformat()}
    assert answer["against"] == {"from": "2025-01-01", "to": "2025-10-15"}
    assert answer["scope"] == {
        "parts": ["Avery", "Joint accounts"],
        "without": ["Blake", "Casey"],
        "leaves_out": "1 of the joint accounts hearth does not see",
        "awaiting": 0,
        "taxed": False,
    }
    assert D(answer["net_worth"]["now"]) == AVERY_NET_WORTH
    assert D(answer["spending"]["now"]) == AVERY_SPENT
    # Nothing is pay by its name, so there is no rate to be had; Aardwork is other income.
    assert answer["savings_rate"]["now"] is None
    assert D(line(answer, "other_income")["now"]) == D("3113.58")
    assert D(line(answer, "saved")["now"]) == -AVERY_SPENT
    # The books begin on Aug 1, so neither period is held in full: nothing a year before is a
    # figure, and no change is coloured.
    assert answer["covered"] is False
    assert answer["against_covered"] is False
    assert all(found["before"] is None for found in answer["lines"])
    assert {found["tone"] for found in answer["lines"]} == {"quiet"}


def test_why_net_worth_changed_adds_up_to_the_balance_sheet(world: World) -> None:
    why = ask(world, "avery", "statement_summary")["why"]
    sheet = ask(world, "avery", "balance_sheet")

    assert D(why["start"]) == 0
    assert D(why["saved"]) == -AVERY_SPENT
    assert D(why["investment_income"]) == 0
    assert D(why["market"]) == 0  # ZQAA is priced at what it cost
    assert others(why) == {
        "other_income": D("3113.58"),
        "not_spending": 0,
        "opening": AVERY_OPENING,
        "unplaced": 0,
        # Avery said the 777.31 went to the joint savings hearth does not see.
        "outside": D("-777.31"),
        # ZQAA had no price until Sep 30: until then it was not valued, then it was, at what
        # it cost.
        "taken": 0,
        "unpriced": 0,
        "realised": 0,
        "rounding": 0,
        "before_valued": 0,
    }
    assert D(why["end"]) == AVERY_NET_WORTH == D(sheet["net_worth"]["end"]["value"])
    assert D(why["difference"]) == 0


@pytest.mark.parametrize("valuation", ["market", "cost"])
def test_the_rounding_line_is_nothing_where_no_leaf_is_finer_than_a_cent(
    world: World, valuation: str
) -> None:
    """Writing each leaf to the cent leaves something over only where a leaf is finer than a
    cent, and the household holds none: the rounding line reads nothing, and so does what
    nothing explains, for every member and every stretch, so the line never quietly takes a
    real error in (``docs/reports.md``, "Rounding")."""
    periods = [
        {},
        {"from": "2026-08-01", "to": "2026-09-30"},
        {"from": "2026-10-01", "to": "2026-10-15"},
    ]
    for viewer in household.USERNAMES:
        for period in periods:
            why = ask(world, viewer, "statement_summary", **period, valuation=valuation)["why"]
            if why is None:
                continue
            assert others(why).get("rounding", D(0)) == 0, (viewer, period, why)
            assert D(why["difference"]) == 0, (viewer, period, why)


SUB_CENTS = f"""
{household.OCT} * "Zq Interest" "four tenths of a cent, twice"
  Assets:Zq:AverySolo  0.004 USD
  Assets:Zq:AveryInvest  0.004 USD
  Income:Zq:Interest
{household.OPENED} open Income:Zq:Interest
"""
"""Two leaves of Avery's, each finer than a cent and each written 0.00: their exact sum, 0.008,
would round to 0.01."""


def test_a_total_told_without_its_accounts_says_nothing_finer_than_its_leaves(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Casey is told Avery's net worth as a total alone, without the accounts it is of. It is
    the sum of Avery's leaves as written, so two households whose leaves are written alike tell
    Casey the same total, though one holds 0.008 more beneath it: a total told at a coarser
    grain never lets anyone infer what is finer than the leaves it is made of. Had the total
    been the exact sum, rounded, the 0.008 would show as a cent."""
    from tests.conftest import build_world

    told = []
    for extra in ("", SUB_CENTS):
        folder = tmp_path / ("finer" if extra else "plain")
        folder.mkdir()
        world = build_world(folder, clock)
        world.ledger.write_text(household.ledger_text() + extra)
        world.recompute()
        answer = ask(world, "casey", "overview")
        told.append(answer["net_worth"]["value"])
        # Avery, told her own leaves, reads each of them as written: the same, to the cent.
        mine = ask(world, "avery", "overview")["net_worth"]["value"]
        told.append(mine)
    assert told[0] == told[2], told
    assert told[1] == told[3], told


def test_a_part_seen_in_full_is_in_and_one_seen_only_in_part_is_named(world: World) -> None:
    world.choose("blake", EVERYTHING)
    world.choose("casey", EVERYTHING - {Facet.TRANSACTIONS})

    answer = ask(world, "avery", "statement_summary")

    assert answer["scope"]["parts"] == ["Avery", "Blake", "Joint accounts"]
    assert answer["scope"]["without"] == ["Casey"]
    blake = D(household.BALANCE["blake_solo"].replace(",", ""))
    assert D(answer["net_worth"]["now"]) == AVERY_NET_WORTH + blake


def test_caseys_statement_with_rows_waiting(world: World) -> None:
    answer = ask(world, "casey", "statement_summary")
    why = answer["why"]

    assert answer["scope"]["parts"] == ["Casey"]
    assert answer["scope"]["leaves_out"] == "1 account hearth does not see"
    assert D(answer["spending"]["now"]) == D("1045.19") + D("12.34") + D("357.24")
    # The shrike and the jerboa rows wait, placed nowhere yet: 23.45 and 55.55 out.
    assert bare(answer["unreviewed"]) == {
        "rows": 2,
        "income": "0.00",
        "expenses": "0.00",
        "unplaced": 2,
        "unplaced_out": "79.00",
        "unplaced_in": "0.00",
        "unplaced_left_out": [],
        "spending": "0.00",
        "tax": "0.00",
        "spending_with_tax": "0.00",
        "not_spending": "0.00",
    }
    # The checking account held 5,211.45 before its history and the card owed 297.91.
    assert others(why)["opening"] == D("5211.45") - D("297.91")
    assert others(why)["unplaced"] == D("-79.00")
    assert others(why)["outside"] == D("-333.17")  # to the loan hearth does not see
    assert D(why["end"]) == D(household.NET_WORTH["casey"].replace(",", ""))
    assert D(why["difference"]) == 0


def test_the_income_statement_is_the_account_tree_by_month(world: World) -> None:
    answer = ask(world, "avery", "income_statement", **{"from": "2026-08-01", "to": "2026-10-15"})

    assert [(c["from"], c["to"], c["partial"]) for c in answer["columns"]] == [
        ("2026-08-01", "2026-08-31", False),
        ("2026-09-01", "2026-09-30", False),
        ("2026-10-01", "2026-10-15", True),
    ]
    expenses = answer["expenses"]
    assert [D(c) for c in expenses["cells"]] == [
        0,
        D("88.83") + D("19.06") + D("468.35"),
        D("1311.07") + D("1640.84"),
    ]
    assert D(expenses["total"]) == AVERY_SPENT
    # Largest first.
    assert [c["label"] for c in expenses["children"]] == [
        "Jointery",
        "Avocados",
        "Junipers",
        "Umbrellas",
    ]
    assert answer["income"]["children"][0]["name"] == "Income:Aardwork"
    assert answer["income"]["children"][0]["kind"] == "other-income"
    assert D(answer["net"]["total"]) == D("3113.58") - AVERY_SPENT


def test_the_income_statement_splits_by_quarter_or_year(world: World) -> None:
    quarters = ask(world, "casey", "income_statement", columns="quarter")
    years = ask(world, "casey", "income_statement", columns="year")

    assert [c["from"] for c in quarters["columns"]] == [
        "2026-01-01",
        "2026-04-01",
        "2026-07-01",
        "2026-10-01",
    ]
    assert quarters["columns"][-1]["unreviewed"]["rows"] == 2
    assert len(years["columns"]) == 1
    assert years["expenses"]["total"] == quarters["expenses"]["total"]


def test_the_balance_sheet_groups_accounts_start_beside_end(world: World) -> None:
    answer = ask(world, "avery", "balance_sheet")

    assets = answer["assets"]
    assert [g["label"] for g in assets["children"]] == ["Cash", "Investments"]
    cash, invested = assets["children"]
    assert [a["label"] for a in cash["children"]] == ["Narwhal Joint", "Quokka Savings"]
    shares = invested["children"][0]
    assert shares["account"] == {"id": world.account_ids["avery_invest"], "name": "Wombat Shares"}
    assert bare(shares["end"]) == {
        "value": "12345.60",
        "cost": "12345.60",
        # Every lot it holds it opened with, which no row is.
        "opened": "12345.60",
        "moved": "0.00",
        "gain": "0.00",
        "securities": True,
        "is_floor": False,
    }
    # Every account's history begins inside the period, so it says from when.
    assert {a["since"] for g in assets["children"] for a in g["children"]} == {"2026-08-01"}
    assert D(answer["net_worth"]["start"]["value"]) == 0
    assert D(answer["net_worth"]["change"]) == AVERY_NET_WORTH
    assert answer["liabilities"]["children"] == []


def test_the_balance_sheet_says_what_holdings_cost_as_holdings_does(world: World) -> None:
    """Cost and gain come from the same lots Holdings reads, so the two never disagree."""
    sheet = ask(world, "avery", "balance_sheet")
    holdings = ask(world, "avery", "holdings")

    (invested,) = [g for g in sheet["assets"]["children"] if g["label"] == "Investments"]
    for row in invested["children"]:
        listed = next(a for a in holdings["accounts"] if a["id"] == row["account"]["id"])
        costs = [D(h["cost"]) for h in listed["held"] if h["cost"] is not None]
        assert D(row["end"]["cost"]) == sum(costs, D(0))
        gains = [h["gain"] for h in listed["held"] if not h["is_cash"]]
        if None not in gains:
            assert D(row["end"]["gain"]) == sum((D(g) for g in gains), D(0))


def test_casey_owes_on_the_card(world: World) -> None:
    answer = ask(world, "casey", "balance_sheet", valuation="cost")

    (credit,) = answer["liabilities"]["children"]
    assert credit["label"] == "Credit"
    assert credit["children"][0]["end"]["value"] == "-310.25"


def test_year_by_year_marks_a_year_with_too_little_history(world: World) -> None:
    answer = ask(world, "avery", "year_by_year")

    (year,) = answer["years"]
    assert year["year"] == 2026
    assert year["partial"] is True
    # Only August, September and October of its ten months are in the books.
    assert year["sparse"] is True
    assert D(year["net_worth"]) == AVERY_NET_WORTH
    assert D(year["spending"]) == AVERY_SPENT


def book(world: World, text: str) -> None:
    """Entries added to the household's ledger, and the books recomputed over them."""
    with world.ledger.open("a") as ledger:
        ledger.write(text)
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure


SPLIT = """
2026-10-09 * "Payee Split Shop" ""
  Assets:Zq:AverySolo  -100.00 USD
  Expenses:Avocados  60.00 USD
  Expenses:Umbrellas  40.00 USD
"""


def test_a_split_entry_opens_as_the_part_of_it_the_line_adds_up(world: World) -> None:
    """An entry split across two categories is in each of their lines by its own part, and
    the journal a line opens onto gives each entry's part, which add up to the line."""
    book(world, SPLIT)
    summary = ask(world, "avery", "statement_summary")
    avocados = line(summary, "spending:Expenses:Avocados")

    rows = ask(
        world,
        "avery",
        "transactions",
        within="statements",
        categories=avocados["categories"],
        **summary["period"],
    )

    split = next(e for e in rows["entries"] if e["payee"] == "Payee Split Shop")
    assert (D(split["amount"]), D(split["part"])) == (D("-100.00"), D("-60.00"))
    assert sum(-D(e["part"]) for e in rows["entries"]) == D(avocados["now"])
    assert D(avocados["now"]) == D("1311.07") + D("88.83") + D("60.00")


WITHHELD = """
2026-10-10 open Income:Salary
2026-10-10 open Expenses:Taxes
2026-10-10 * "Payee Employer" ""
  Assets:Zq:AverySolo  700.00 USD
  Income:Salary  -1000.00 USD
  Expenses:Taxes  300.00 USD
"""


def test_take_home_pay_is_pay_as_the_books_hold_it(world: World) -> None:
    """Pay booked before what was withheld from it, beside it in the same entry: take-home pay
    is pay as booked, 1,000, and the 300 withheld is tax, so saved from work is what reached
    the bank less what was spent."""
    book(world, WITHHELD)
    summary = ask(world, "avery", "statement_summary")

    assert D(line(summary, "pay")["now"]) == D("1000.00")
    assert D(line(summary, "tax")["now"]) == D("300.00")
    assert D(line(summary, "saved")["now"]) == D("700.00") - AVERY_SPENT


def test_spending_is_without_tax_on_the_dashboard_and_here(world: World) -> None:
    """For the same parts and month, what the dashboard counts as spending is the statement's
    spending, without tax, and the tax both count apart is the statement's tax."""
    book(world, WITHHELD)
    books_now = world.bookkeeper.status.books
    assert books_now is not None
    conn = world.connect()
    try:
        everyone = accounts.all_accounts(conn)
    finally:
        conn.close()
    owners = figures.ownership(everyone)
    october = figures.month_flows(books_now, owners, Month(2026, 10))
    parts = [
        frozenset({world.member_ids["avery"]}),
        frozenset(world.member_ids[u] for u in ("avery", "blake")),
    ]
    dashboard = sum((october.spent(p) for p in parts), D(0))

    summary = ask(world, "avery", "statement_summary", **{"from": "2026-10-01", "to": "2026-10-31"})

    assert dashboard == D(summary["spending"]["now"]) == D("1311.07") + D("1640.84")
    taxed = sum((october.taxed_out(p) for p in parts), D(0))
    assert taxed == D(line(summary, "tax")["now"]) == D("300.00")


def test_a_figure_opens_onto_exactly_the_rows_it_adds_up(world: World) -> None:
    summary = ask(world, "avery", "statement_summary")
    avocados = line(summary, "spending:Expenses:Avocados")

    rows = ask(
        world,
        "avery",
        "transactions",
        within="statements",
        categories=avocados["categories"],
        **summary["period"],
    )

    assert [e["payee"] for e in rows["entries"]] == [
        "Payee Avocet Market",
        "Payee Avocet September",
    ]
    assert sum(-D(e["amount"]) for e in rows["entries"]) == D(avocados["now"])
    # The statement reads no move to an account outside it, and nor does the journal of it.
    every = ask(world, "avery", "transactions", within="statements", limit=200)
    assert "Payee Saki Sweep" in [
        e["payee"] for e in ask(world, "avery", "transactions")["entries"]
    ]
    assert "Payee Saki Sweep" not in [e["payee"] for e in every["entries"]]


@pytest.mark.parametrize(
    ("screen", "given"),
    [
        ("statement_summary", {"valuation": "both"}),
        ("statement_summary", {"from": "2026-10-15", "to": "2026-10-01"}),
        ("statement_summary", {"from": "2026-02-30"}),
        ("statement_summary", {"from": "2027-01-01"}),
        ("statement_summary", {"columns": "month"}),
        ("balance_sheet", {"valuation": 1}),
        ("income_statement", {"columns": "week"}),
        ("income_statement", {"valuation": "cost"}),
        ("income_statement", {"from": "2020-01-01", "to": "2026-10-15"}),
        ("year_by_year", {"from": "2026-01-01"}),
        ("transactions", {"within": "everything"}),
        ("transactions", {"categories": "Expenses:Avocados"}),
        ("transactions", {"categories": []}),
        ("transactions", {"categories": ["Assets:Zq:AverySolo"]}),
    ],
)
def test_a_statement_asked_for_in_another_shape_is_missing(
    world: World, screen: str, given: dict[str, object]
) -> None:
    assert ask(world, "avery", screen, **given) == {"state": "missing"}


EXTREME = ["0001-01-01", "0002-02-29", "0002-03-01", "1899-12-31", "1900-01-01", "2025-12-31",
           "2026-01-01", "2026-10-15", "2026-10-16", "9999-12-31"]  # fmt: skip
"""Days from the first a date can be to the last, around the floor and the books' own day."""


def test_no_statement_ask_raises_whatever_days_it_is_given(world: World) -> None:
    """Every pair of extreme days, either way round, on every statement: each is answered,
    ready or missing, and one that starts before the year the books begin in is missing."""
    door = Doorway(world.settings, world.bookkeeper, "avery")
    for first in EXTREME:
        for last in EXTREME:
            for screen, more in [
                ("statement_summary", {"valuation": "cost"}),
                ("balance_sheet", {}),
                ("income_statement", {"columns": "year"}),
            ]:
                answer = door.answer(screen, {"from": first, "to": last, **more})
                assert answer["state"] in ("ready", "missing"), (screen, first, last)
                if first < "2026-01-01" or first > last or first > "2026-10-15":
                    assert answer["state"] == "missing", (screen, first, last)
        for screen in ("statement_summary", "balance_sheet", "income_statement"):
            assert door.answer(screen, {"from": first})["state"] in ("ready", "missing")
            assert door.answer(screen, {"to": first})["state"] in ("ready", "missing")


# Nothing of a part left out, by subtraction or otherwise


def every_statement(world: World, viewer: str) -> list[dict[str, Any]]:
    """Every statement screen, across periods, columns and both valuations."""
    periods: list[dict[str, object]] = [
        {},
        {"from": "2026-08-01", "to": "2026-08-31"},
        {"from": "2026-09-01", "to": "2026-10-15"},
        {"from": "2026-10-03", "to": "2026-10-03"},
        {"from": "2026-07-01", "to": "2026-09-30"},
    ]
    found = []
    for period in periods:
        for valuation in ("market", "cost"):
            found.append(ask(world, viewer, "statement_summary", **period, valuation=valuation))
            found.append(ask(world, viewer, "balance_sheet", **period, valuation=valuation))
        for by in ("month", "quarter", "year"):
            found.append(ask(world, viewer, "income_statement", **period, columns=by))
        found.append(ask(world, viewer, "transactions", **period, within="statements", limit=200))
    for valuation in ("market", "cost"):
        found.append(ask(world, viewer, "year_by_year", valuation=valuation))
    for answer in found:
        assert answer["state"] == "ready", answer
        answer.pop("computed_at")
    return found


@pytest.mark.parametrize("facet", list(Facet))
def test_a_part_shared_in_all_but_one_facet_is_named_and_changes_nothing(
    world: World, facet: Facet
) -> None:
    """Blake, and with Avery the joint account, share every facet but one: neither is in
    Casey's statements, both are named, and every statement Casey can ask for is what it is
    when they share nothing at all. Whichever facet is held back."""
    world.choose("avery", NOTHING)
    world.choose("blake", NOTHING)
    alone = every_statement(world, "casey")
    world.choose("avery", EVERYTHING - {facet})
    world.choose("blake", EVERYTHING - {facet})

    shared = every_statement(world, "casey")

    assert shared[0]["scope"]["parts"] == ["Casey"]
    assert shared[0]["scope"]["without"] == ["Avery", "Blake", "Joint accounts"]
    # The one thing a part left out adds is its own total, as one figure of no parts, where
    # its owners share their total: nothing of it is in any other figure.
    names = [s["name"] for s in shared[0].pop("shared")]
    totals = facet is not Facet.NET_WORTH_TOTAL
    assert names == (["Avery", "Blake", "Joint accounts"] if totals else [])
    for answer in [*shared, *alone]:
        answer.pop("shared", None)
    assert shared == alone
    # Shared in full, they are in.
    world.choose("avery", EVERYTHING)
    world.choose("blake", EVERYTHING)
    assert every_statement(world, "casey")[0]["scope"]["without"] == []


def test_nothing_of_the_joint_line_can_be_had_by_subtraction(world: World) -> None:
    """Blake shares everything, Avery keeps the joint line private: whatever moves in the joint
    account or in Avery's own, and whatever its holdings are worth, nothing in any of Casey's
    statements, on any tab, for any period, at cost or at market value, changes. So no figure
    of them, and no difference of two, holds anything of the joint account or of Avery's."""
    world.choose("blake", EVERYTHING)
    world.choose("avery", DEFAULT_SHARED - {Facet.NET_WORTH_TOTAL, Facet.MONTHLY_SPENDING_TOTAL})
    before = every_statement(world, "casey")
    summary = before[0]
    assert summary["scope"]["parts"] == ["Blake", "Casey"]
    assert summary["scope"]["without"] == ["Avery", "Joint accounts"]
    blake = D(household.BALANCE["blake_solo"].replace(",", ""))
    assert D(summary["net_worth"]["now"]) == blake + D(
        household.NET_WORTH["casey"].replace(",", "")
    )
    avery = ask(world, "avery", "statement_summary")["net_worth"]["now"]

    with world.ledger.open("a") as ledger:
        ledger.write(
            '\n2026-10-04 * "Payee Hidden Joint" ""\n'
            "  Assets:Zq:Joint  -999.11 USD\n"
            "  Expenses:Jointery\n"
            '\n2026-09-04 * "Payee Hidden Pay" ""\n'
            "  Assets:Zq:AverySolo  4444.44 USD\n"
            "  Income:Aardwork\n"
            "\n2026-10-05 price ZQAA 2000.00 USD\n"
        )
    world.recompute()
    assert world.bookkeeper.status.failure is None
    # What changed is real: Avery's own statement reads it.
    assert ask(world, "avery", "statement_summary")["net_worth"]["now"] != avery

    assert every_statement(world, "casey") == before


def test_the_fixtures_shapes_are_what_the_statement_screens_answer(kept: Doorway) -> None:  # noqa: F811
    """Each example in ``fixtures`` is what the app's own tests decode (``apple/HearthKit``)."""
    for screen in ("statement_summary", "income_statement", "balance_sheet", "year_by_year"):
        example = json.loads((FIXTURES / f"{screen}.json").read_text())
        assert differences(kept.answer(screen), example["answer"]) == [], screen


def sample(
    folder: Path, sources: tuple[str, ...] = (demo.PRICE_SOURCE,)
) -> tuple[Settings, books.Bookkeeper]:
    """The sample household the app opens, valued at the prices from `sources`: its own,
    unless asked for none."""
    now = datetime(2026, 10, 18, 9, 0, tzinfo=UTC)
    ledger = folder / "household.beancount"
    settings = Settings.in_directory(folder, ledger=ledger)
    db.initialise(settings.database)
    conn = db.connect(settings.database)
    try:
        demo.seed(conn, ledger, now=now)
    finally:
        conn.close()
    feed.initialise(settings.feed_database)
    demo.connect(settings, demo.plaid(lambda: now.astimezone().date(), ledger), now=now)
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn, sources=sources),
        lambda: now,
    )
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure
    return settings, keeper


SAMPLE_PERIODS: list[dict[str, object]] = [
    {},
    {"from": "2025-01-01", "to": "2025-12-31"},
    {"from": "2025-11-15", "to": "2026-02-10"},
    {"from": "2026-06-01", "to": "2026-06-30"},
]


def test_why_net_worth_changed_adds_up_on_the_sample_for_every_member(tmp_path: Path) -> None:
    """The sample household the app opens, at its own prices: two years of banks, cards,
    brokerages with lots at cost, moves between members, and lots bought for a cash amount not
    to the cent of units times cost, which the books' rounding line holds. Every member's
    change in net worth adds up to the cent, for a whole year, the year so far and stretches
    that cut months, at market value and at cost, with nothing left as a difference; and the
    market moved, so the market-value half of this proves something."""
    settings, keeper = sample(tmp_path)
    moved = []
    for viewer in ("avery", "blake"):
        door = Doorway(settings, keeper, viewer)
        for period in SAMPLE_PERIODS:
            for valuation in ("market", "cost"):
                why = door.answer("statement_summary", {**period, "valuation": valuation})["why"]
                assert isinstance(why, dict), (viewer, period)
                parts = [D(why["start"]), D(why["saved"]), D(why["investment_income"])]
                parts += [D(why["market"] or 0), *(D(o["amount"]) for o in why["others"])]
                assert sum(parts, D(0)).quantize(D("0.01")) == D(why["end"]).quantize(D("0.01"))
                assert D(why["difference"]) == 0, (viewer, period, valuation, why)
                if valuation == "market":
                    moved.append(D(why["market"]))
    assert any(abs(m) > 100 for m in moved), moved


@pytest.mark.parametrize("sources", [(demo.PRICE_SOURCE,), ()], ids=["priced", "no prices"])
def test_the_balance_sheet_says_the_net_worth_overview_does(
    tmp_path: Path, sources: tuple[str, ...]
) -> None:
    """For the same day and the same parts, the balance sheet's net worth at market value is
    Overview's to the cent: with the sample's prices, and with none, when every holding is
    named, left out, and both totals are floors."""
    settings, keeper = sample(tmp_path, sources)
    conn = db.connect(settings.database)
    try:
        for viewer in ("avery", "blake"):
            member = members.find(conn, viewer)
            assert member is not None
            view = Disclosure.load(conn, member, keeper.status)
            sheet = view.balance_sheet(None, None, market=True)
            parts = {p.name for p in sheet.scope.refs}
            overview = view.household()
            rows = [*overview.members, *overview.joint]
            worths = [r.net_worth for r in rows if r.part.name in parts]
            assert all(isinstance(w, Worth) for w in worths)
            known = sum((w.value for w in worths if isinstance(w, Worth)), D(0))
            floor = any(w.is_floor for w in worths if isinstance(w, Worth))
            assert sheet.net_worth.end is not None
            assert sheet.net_worth.end.market == known, (viewer, sources)
            assert sheet.net_worth.end.is_floor(market=True) == floor
            assert floor == (sources == ())
    finally:
        conn.close()


def test_a_brokerage_known_only_from_inside_the_period_is_never_read_as_nothing_before(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A brokerage connected today holds what it reported today: what it held on Jan 1 is not
    known. Net worth's start says nothing, no change is coloured, why it changed takes it in
    at what it was first valued at and ends where net worth and the balance sheet do, its own
    start on the balance sheet is not known, and a period that ended before today has no net
    worth at all, so nothing to say why it changed."""
    fresh = connected(tmp_path, clock)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")

    def answer(screen: str, given: dict[str, object] | None = None) -> dict[str, Any]:
        return door.answer(screen, given or {})

    summary = answer("statement_summary")
    sheet = answer("balance_sheet")
    (invested,) = [g for g in sheet["assets"]["children"] if g["label"] == "Investments"]
    assert summary["late"] == [invested["children"][0]["label"]]
    assert summary["net_worth"]["before"] is None
    assert summary["net_worth"]["tone"] == "quiet"
    assert D(summary["net_worth"]["now"]) == D("12500.00")  # the brokerage's 10,000 in it
    # Why it changed starts from nothing, takes the brokerage in at the 10,000 it was first
    # valued at today, and ends where net worth does; the checking account's 500 out on
    # 2 September, which nothing pairs with the brokerage, waits as money not placed.
    why = summary["why"]
    assert D(why["start"]) == 0
    assert D(why["first_valued"]) == D("10000.00")
    end = D(sheet["net_worth"]["end"]["value"])
    assert D(why["end"]) == D(summary["net_worth"]["now"]) == end == D("12500.00")
    assert others(why)["unplaced"] == D("-500.00")
    assert D(why["difference"]) == 0
    assert invested["children"][0]["start"] is None
    assert D(invested["children"][0]["end"]["value"]) == D("10000.00")
    assert sheet["net_worth"]["start"] is None
    september = answer("statement_summary", {"from": "2026-09-01", "to": "2026-09-30"})
    assert september["net_worth"]["now"] is None
    assert september["net_worth"]["tone"] == "quiet"
    assert september["why"] is None


@pytest.mark.parametrize("valuation", ["market", "cost"])
def test_a_brokerage_first_valued_in_the_period_tells_nobody_its_statements_leave_out(
    tmp_path: Path, clock: FakeClock, valuation: str
) -> None:
    """Avery's brokerage, first valued today, is in Avery's why net worth changed; to anyone
    whose statements do not read it, every statement answers as it would had Avery connected
    the checking account alone, so neither the line, its amount nor its absence tells them it
    exists."""
    from dataclasses import replace

    from tests.firstday import first_day, until_booked
    from tests.test_positions import CHECKING, FERNHILL

    connected_ = connected(tmp_path / "connected", clock)
    bank = replace(FERNHILL, accounts=FERNHILL.accounts[:1])
    alone = first_day(tmp_path / "alone", clock, institutions=(bank,))
    alone.link("avery", bank.id)
    alone.map(alone.signed_in("avery"), {"3131": CHECKING})
    until_booked(alone, CHECKING)
    alone.bookkeeper.recompute(wait=True)
    for viewer in ("blake", "casey"):
        for screen in ("statement_summary", "balance_sheet", "income_statement", "year_by_year"):
            given = {"valuation": valuation} if screen != "income_statement" else {}
            told = [
                {
                    k: v
                    for k, v in untold(
                        Doorway(h.settings, h.bookkeeper, viewer).answer(screen, given)
                    ).items()
                    if k != "computed_at"
                }
                for h in (connected_, alone)
            ]
            assert told[0] == told[1], (viewer, screen)


RATIOS = frozenset({"share", "savings_rate", "savings_rate_with_tax"})
"""Keys whose figures are ratios, never money."""


def figures_of(answer: Any, at: str = "", ratio: bool = False) -> list[tuple[str, str, bool]]:
    """Every decimal figure of a statement answer, where it is, and whether it is a ratio: one
    under a ratio's key, or of a line whose key is the savings rate."""
    found: list[tuple[str, str, bool]] = []
    if isinstance(answer, list):
        for i, item in enumerate(answer):
            found += figures_of(item, f"{at}/{i}", ratio)
    elif isinstance(answer, dict):
        line_ratio = ratio or answer.get("key") in RATIOS
        for key, value in answer.items():
            if key in {"key", "label", "name", "year"}:
                continue
            here = f"{at}/{key}"
            if isinstance(value, str) and re.fullmatch(r"-?\d+(\.\d+)?", value):
                found.append((here, value, line_ratio or key in RATIOS))
            else:
                found += figures_of(value, here, line_ratio or key in RATIOS)
    return found


def test_every_amount_of_money_a_statement_says_is_to_the_cent(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Holdings valued at a price, a fraction of a share at a time, are worth amounts finer
    than a cent; every statement says each amount of money to the places the books write
    dollars to, never "12500.000000", and never "-0.00"."""
    fresh = connected(tmp_path, clock)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    asked: list[tuple[str, dict[str, object]]] = [("year_by_year", {}), ("income_statement", {})]
    for period in ({}, {"from": "2026-10-15", "to": "2026-10-15"}):
        for valuation in ("market", "cost"):
            asked += [
                ("statement_summary", {**period, "valuation": valuation}),
                ("balance_sheet", {**period, "valuation": valuation}),
            ]
    counted = 0
    for screen, given in asked:
        answer = door.answer(screen, given)
        assert answer["state"] == "ready", (screen, answer)
        for at, value, ratio in figures_of(answer):
            if at in {"/as_of", "/computed_at"} or ratio:
                continue
            counted += 1
            assert re.fullmatch(r"-?\d+\.\d{2}", value), (screen, given, at, value)
            assert value != "-0.00", (screen, given, at)
    assert counted > 100


def test_a_wallet_first_counted_in_the_period_is_taken_in_at_its_count(
    wallet: Any,  # noqa: F811
) -> None:
    """A wallet kept by hand, first counted on 30 September at 100.00, then 6.50 spent from it
    and counted at 90.00 on 3 October: this year so far, why net worth changed takes it in at
    its first count, says the 6.50 as spending and the 3.50 nobody entered as an adjustment,
    and ends at its 90.00, as net worth and the balance sheet do; October alone starts from
    the count and reads as any account would."""
    from tests.test_by_hand import count, enter

    count(wallet, "avery", date(2026, 9, 30), "100.00")
    enter(wallet, "avery", date(2026, 10, 1), "-6.50")
    count(wallet, "avery", date(2026, 10, 3), "90.00")
    wallet.bookkeeper.recompute(wait=True)
    assert wallet.bookkeeper.status.failure is None, wallet.bookkeeper.status.failure
    door = Doorway(wallet.settings, wallet.bookkeeper, "avery")
    summary: dict[str, Any] = door.answer("statement_summary", {})
    sheet: dict[str, Any] = door.answer("balance_sheet", {})
    why = summary["why"]
    assert summary["late"] == ["Cash"]
    assert summary["valued_from"] == [{"account": "Cash", "day": "2026-09-30"}]
    assert [why["start"], why["first_valued"], why["saved"]] == ["0.00", "100.00", "-6.50"]
    assert others(why)["opening"] == D("-3.50")
    end = sheet["net_worth"]["end"]["value"]
    assert why["end"] == summary["net_worth"]["now"] == end == "90.00"
    assert D(why["difference"]) == 0
    october: dict[str, Any] = door.answer(
        "statement_summary", {"from": "2026-10-01", "to": "2026-10-15"}
    )
    assert october["late"] == []
    assert [october["why"]["start"], october["why"]["first_valued"]] == ["100.00", "0.00"]
    assert october["why"]["end"] == "90.00"


OWN_CASH = "Assets:Avery:Zq:OwnCash"


def _name_own_cash(fresh: Any, owners: tuple[str, ...] = ("avery",)) -> None:
    from hearth import accounts as accounts_

    conn = fresh.connect()
    try:
        accounts_.name_account(
            conn,
            ledger_account=OWN_CASH,
            name="Own cash",
            kind=accounts_.Kind.CASH,
            institution=None,
            mask=None,
            owners=[fresh.member_ids[o] for o in owners],
            by=fresh.member_ids["avery"],
            now=fresh.clock(),
        )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)


def counted_after_spending(fresh: Any, owners: tuple[str, ...] = ("avery",)) -> None:
    """Avery's own cash, named, 7.00 spent from it on 20 September before anyone counted it,
    counted at 100.00 on 30 September, 6.50 spent on 1 October and counted at 90.00 on
    3 October."""
    from tests.test_by_hand import count, enter

    cash = OWN_CASH
    _name_own_cash(fresh, owners)
    enter(fresh, "avery", date(2026, 9, 20), "-7.00", account=cash)
    count(fresh, "avery", date(2026, 9, 30), "100.00", account=cash)
    enter(fresh, "avery", date(2026, 10, 1), "-6.50", account=cash)
    count(fresh, "avery", date(2026, 10, 3), "90.00", account=cash)
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def test_spending_before_an_account_was_first_valued_is_spending_on_both_tabs(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The 7.00 spent from the cash before its first count is spending on the summary as on
    the income statement; why net worth changed takes it back out under "Before it was first
    valued", as the count already holds what was left, and still ends at net worth."""
    from tests.firstday import first_day

    fresh = first_day(tmp_path, clock)
    counted_after_spending(fresh)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    for period in ({}, {"from": "2026-09-01", "to": "2026-10-15"}):
        summary: dict[str, Any] = door.answer("statement_summary", period)
        income: dict[str, Any] = door.answer("income_statement", period)
        spent = next(t for t in income["totals"] if t["key"] == "spending")
        assert summary["spending"]["now"] == spent["total"] == "13.50", period
        why = summary["why"]
        assert [why["first_valued"], why["saved"]] == ["100.00", "-13.50"], period
        assert others(why)["before_valued"] == D("7.00"), period
        assert why["end"] == summary["net_worth"]["now"], period
        assert D(why["difference"]) == 0, period
    # October starts after the count: nothing comes in, nothing is taken back.
    october: dict[str, Any] = door.answer(
        "statement_summary", {"from": "2026-10-01", "to": "2026-10-15"}
    )
    assert others(october["why"])["before_valued"] == 0


@pytest.mark.parametrize("valuation", ["market", "cost"])
def test_what_was_spent_before_an_account_was_first_valued_tells_nobody_else(
    tmp_path: Path, clock: FakeClock, valuation: str
) -> None:
    """Avery's own cash, spent from before its first count, is in no statement of Blake's: each
    answers exactly as it would had Avery only counted it once, with nothing spent."""
    from tests.firstday import first_day
    from tests.test_by_hand import count

    counted = first_day(tmp_path / "counted", clock)
    counted_after_spending(counted)
    alone = first_day(tmp_path / "alone", clock)
    _name_own_cash(alone)
    count(alone, "avery", date(2026, 10, 3), "90.00", account=OWN_CASH)
    alone.bookkeeper.recompute(wait=True)
    for screen in ("statement_summary", "balance_sheet", "income_statement", "year_by_year"):
        given = {"valuation": valuation} if screen != "income_statement" else {}
        told = [
            {
                k: v
                for k, v in untold(
                    Doorway(h.settings, h.bookkeeper, "blake").answer(screen, given)
                ).items()
                if k != "computed_at"
            }
            for h in (counted, alone)
        ]
        assert told[0] == told[1], screen


def why_of(**figures: str) -> Any:
    """A bridge of hand-written figures, at market value or at cost."""
    from hearth.reports.statements import Bridge, Other

    market = "movement" in figures
    others = dict.fromkeys(Other, D(0))
    others[Other.OPENING] = D(figures.get("opening", "0"))
    others[Other.ROUNDING] = D(figures.get("rounding", "0"))
    return Bridge(
        market=market,
        start=D(figures["start"]),
        end=D(figures["end"]),
        saved=D(figures["saved"]),
        investment_income=D(0),
        movement=D(figures["movement"]) if market else None,
        others=others,
    )


@pytest.mark.parametrize("market", [True, False])
def test_a_difference_is_said_as_it_is_and_never_written_into_another_line(market: bool) -> None:
    """Amounts finer than a cent, and 5.00 nothing explains: written to the cent, the lines add
    up to the end with the 5.00 said as the difference, and what the cents leave is under a
    cent per line, in market movement at market value and the rounding line at cost."""
    from hearth.native.statements import _why

    figures = {
        "start": "100.004",
        "end": "1105.015",
        "saved": "400.003",
        "opening": "300.004",
    }
    if market:
        figures["movement"] = "300.000"
    else:
        figures["rounding"] = "300.000"
    found = why_of(**figures)
    assert found.difference == D("5.004")
    from hearth.reports.statements import Period

    period = Period(date(2026, 1, 1), date(2026, 10, 15))
    written: dict[str, Any] | None = _why(found, period, market)
    assert written is not None
    assert written["difference"] == "5.00"
    parts = [D(written[k]) for k in ("start", "first_valued", "saved", "investment_income")]
    parts += [D(written["market"] or 0), *(D(o["amount"]) for o in written["others"])]
    assert sum(parts, D(0)) + D(written["difference"]) == D(written["end"])
    absorbed = D(written["market"]) - D("300.000") if market else others(written)["rounding"]
    if not market:
        absorbed -= D("300.000")
    # Five figures rounded, so what they leave is under five half-cents.
    assert abs(absorbed) < D("0.025")


def test_money_is_written_to_the_cent_half_to_even() -> None:
    from hearth.native.statements import _money

    assert [_money(D("2.505")), _money(D("2.515")), _money(D("-0.004"))] == [
        "2.50",
        "2.52",
        "0.00",
    ]


def test_the_recompute_reads_the_ledger_once_and_every_statement_reads_that(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The books a recompute leaves hold the ledger read once; a statement asked afterwards
    reads that and never the history again."""
    found = world.bookkeeper.status.books
    assert found is not None
    assert found.ledger is not None

    def replayed(*_: object) -> None:
        raise AssertionError("a statement read the history again")

    monkeypatch.setattr(statements_engine.Ledger, "read", replayed)
    for screen in ("statement_summary", "income_statement", "balance_sheet", "year_by_year"):
        assert ask(world, "avery", screen)["state"] == "ready", screen


@pytest.mark.parametrize("price", ["1234.567890123456789012345", "1E+200", "0.1E-130"])
def test_a_price_no_table_can_pack_is_refused_at_entry_and_never_stops_a_recompute(
    world: World, price: str
) -> None:
    """Typed by hand, a price too long or too large is refused with a plain word; one that is
    stored all the same, as an older hearth may have kept it, is held whole, and the books are
    still worked out."""
    avery = world.signed_in("avery")
    form = {"csrf": world.csrf(avery), "symbol": "ZQAA", "day": "2026-10-14", "price": price}

    refused = avery.post("/net-worth/prices", data=form)

    assert refused.headers["location"] == "/net-worth?outcome=price-out-of-range"
    page = avery.get(refused.headers["location"]).text
    assert "between 0.000000000001 and 1,000,000,000" in page
    conn = world.connect()
    try:
        PriceStore(conn).record(
            Quote("ZQAA", date(2026, 10, 14), Decimal(price), "USD", "hand", "older", world.clock())
        )
    finally:
        conn.close()
    world.recompute()
    status = world.bookkeeper.status
    assert status.failure is None, status.failure
    assert status.books is not None
    assert status.books.prices("ZQAA", date(2026, 10, 15)).price == Decimal(price)  # type: ignore[union-attr]
    assert ask(world, "avery", "balance_sheet")["state"] == "ready"


@pytest.mark.parametrize("price", ["0.00000002", "0.000000000001", "0.000000000001234567890123"])
def test_a_token_priced_at_a_tiny_fraction_of_a_cent_is_kept_when_typed_by_hand(
    world: World, price: str
) -> None:
    """A token can trade at 0.00000002 or less: typed by hand, it is kept as typed, and the
    books are worked out at it."""
    avery = world.signed_in("avery")
    form = {"csrf": world.csrf(avery), "symbol": "ZQAA", "day": "2026-10-14", "price": price}

    recorded = avery.post("/net-worth/prices", data=form)

    assert recorded.headers["location"] == "/net-worth?outcome=price-recorded"
    world.recompute()
    status = world.bookkeeper.status
    assert status.failure is None, status.failure
    assert status.books is not None
    assert status.books.prices("ZQAA", date(2026, 10, 15)).price == Decimal(price)  # type: ignore[union-attr]
    assert ask(world, "avery", "balance_sheet")["state"] == "ready"


@pytest.mark.parametrize(
    ("price", "as_kept"),
    [
        ("1.000000000000000000000000000000", "1"),
        ("0.000000020000000000000", "2E-8"),
        ("1E+2", "100"),
        ("101.2500", "101.25"),
    ],
)
def test_a_price_typed_by_hand_is_kept_as_it_was_checked(
    world: World, price: str, as_kept: str
) -> None:
    """Zeros that say nothing are dropped before a price is checked for its digits, and the
    price kept is the one checked: never stored longer, so it packs in the price table."""
    avery = world.signed_in("avery")
    form = {"csrf": world.csrf(avery), "symbol": "ZQAA", "day": "2026-10-14", "price": price}

    recorded = avery.post("/net-worth/prices", data=form)

    assert recorded.headers["location"] == "/net-worth?outcome=price-recorded"
    conn = world.connect()
    try:
        stored = PriceStore(conn).latest("ZQAA", date(2026, 10, 14), "hand")
    finally:
        conn.close()
    assert stored is not None
    assert str(stored.price) == as_kept
    world.recompute()
    status = world.bookkeeper.status
    assert status.books is not None
    series = status.books.prices._series["ZQAA", "USD"]
    i = list(series.days).index(date(2026, 10, 14).toordinal())
    assert series.exponents[i] != WIDE


def test_whether_a_statement_is_there_says_nothing_of_anyone_elses_history(world: World) -> None:
    """An account nobody in Avery's statements owns, whose history begins in 2020: every
    statement Avery can ask for, over every year back to then, is there or missing exactly as
    before it was in the books."""
    years = [{"from": f"{y}-01-01", "to": f"{y}-12-31"} for y in range(2019, 2027)]

    def states(viewer: str) -> list[str]:
        return [
            ask(world, viewer, screen, **period)["state"]
            for period in years
            for screen in ("statement_summary", "income_statement", "balance_sheet")
        ]

    before = {viewer: states(viewer) for viewer in household.USERNAMES}
    book(
        world,
        "\n2020-01-01 open Assets:Zq:Elsewhere2020\n2020-01-01 open Equity:Elsewhere\n"
        '2020-01-02 * "Opening"\n  Assets:Zq:Elsewhere2020  100.00 USD\n  Equity:Elsewhere\n',
    )
    assert {viewer: states(viewer) for viewer in household.USERNAMES} == before


FOREIGN_GIFT = """
2026-08-01 open Assets:Zq:Abroad
2026-10-06 * "Payee Two Currencies" ""
  Assets:Zq:AverySolo  -50.00 USD
  Assets:Zq:Abroad  -10 EUR
  Expenses:Avocados  50.00 USD
  Expenses:Avocados  10 EUR
"""


def journal_sum(
    world: World, viewer: str, line_: dict[str, Any], period: dict[str, Any]
) -> Decimal:
    """What the journal a line opens onto adds up to, every page of it."""
    found, offset = Decimal(0), 0
    while True:
        page = ask(
            world,
            viewer,
            "transactions",
            within="statements",
            categories=line_["categories"],
            offset=offset,
            limit=200,
            **period,
        )
        found += sum((Decimal(e["part"]) for e in page["entries"]), Decimal(0))
        offset += len(page["entries"])
        if offset >= page["total"] or not page["entries"]:
            return found


def test_every_line_is_what_the_rows_it_opens_onto_add_up_to(world: World) -> None:
    """For every viewer and every line of the summary that adds up rows, the journal it opens
    onto adds up to it, with an entry in two currencies that crosses the statement's edge
    left out of both."""
    book(world, FOREIGN_GIFT)
    for viewer in household.USERNAMES:
        summary = ask(world, viewer, "statement_summary")
        for found in summary["lines"]:
            if not found["categories"]:
                continue
            rows = journal_sum(world, viewer, found, summary["period"])
            income = found["key"] in ("pay", "investment_income", "other_income")
            assert (rows if income else -rows) == D(found["now"]), (viewer, found["key"])
    avocados = line(ask(world, "avery", "statement_summary"), "spending:Expenses:Avocados")
    assert D(avocados["now"]) == D("1311.07") + D("88.83")


def test_every_line_of_the_sample_is_what_its_rows_add_up_to(tmp_path: Path) -> None:
    settings, keeper = sample(tmp_path)
    for viewer in ("avery", "blake"):
        door = Doorway(settings, keeper, viewer)
        summary: dict[str, Any] = door.answer("statement_summary")
        for found in summary["lines"]:
            if not found["categories"]:
                continue
            total, offset = Decimal(0), 0
            while True:
                page: dict[str, Any] = door.answer(
                    "transactions",
                    {
                        "within": "statements",
                        "categories": found["categories"],
                        "offset": offset,
                        "limit": 200,
                        **summary["period"],
                    },
                )
                total += sum((Decimal(e["part"]) for e in page["entries"]), Decimal(0))
                offset += len(page["entries"])
                if offset >= page["total"] or not page["entries"]:
                    break
            income = found["key"] in ("pay", "investment_income", "other_income")
            assert (total if income else -total) == D(found["now"]), (viewer, found["key"])


PAYSLIP = """
2026-10-10 open Income:Salary
2026-10-10 open Expenses:Taxes
2026-10-10 open Expenses:Payroll:Retirement401k
2026-10-10 * "Payee Employer" ""
  Assets:Zq:AverySolo  600.00 USD
  Income:Salary  -1000.00 USD
  Expenses:Taxes  300.00 USD
  Expenses:Payroll:Retirement401k  100.00 USD
"""
"""Pay booked gross, with what was withheld as tax and a retirement contribution beside what
reached the bank, in one entry, as a household's own ledger books a payslip."""


def shown(summary: dict[str, Any], with_tax: bool) -> dict[str, Any]:
    """The summary's spending, savings rate and lines, as the app shows them by its switch."""
    found: dict[str, Any] = summary["with_tax"] if with_tax else summary
    return found


@pytest.mark.parametrize("with_tax", [False, True], ids=["tax apart", "tax as spending"])
def test_the_summary_adds_up_line_by_line_whichever_way_tax_is_counted(
    world: World, with_tax: bool
) -> None:
    """Gross pay, tax and a retirement contribution in one entry: income less tax, spending and
    what was not spending is what was left over, line by line, with tax its own line counted
    apart or under spending; saved from work is the same either way, and only the savings rate
    changes, as its name says."""
    book(world, PAYSLIP)
    summary = ask(world, "avery", "statement_summary")
    assert summary["scope"]["taxed"] is True
    figures_ = shown(summary, with_tax)
    lines = figures_["lines"]
    by = {found["key"]: D(found["now"]) for found in lines}

    assert by["pay"] == D("1000.00")
    assert by["tax"] == D("300.00")
    assert by["not_spending"] == D("100.00")
    apart = D(0) if with_tax else by["tax"]
    assert by["spending"] == AVERY_SPENT + (by["tax"] if with_tax else 0)
    assert D(figures_["spending"]["now"]) == by["spending"]
    # Every line under spending, tax among them when counted in it, adds up to it.
    assert sum((D(f["now"]) for f in lines if f["depth"] == 1), D(0)) == by["spending"]
    assert next(f for f in lines if f["key"] == "tax")["depth"] == int(with_tax)
    assert by["pay"] - apart - by["spending"] == by["saved"] == D("700.00") - AVERY_SPENT
    # Every income, less tax, spending and what was not spending, is what was left over, as
    # why net worth changed says it.
    income = by["pay"] + by["investment_income"] + by["other_income"]
    left = income - apart - by["spending"] - by["not_spending"]
    why, parts = summary["why"], others(summary["why"])
    elsewhere = parts["other_income"] + parts["not_spending"]
    assert left == D(why["saved"]) + D(why["investment_income"]) + elsewhere
    rate = D(figures_["savings_rate"]["now"])
    assert rate == by["saved"] / (by["pay"] - apart)
    assert figures_["savings_rate"]["label"] == (
        "Savings rate, with tax" if with_tax else "Savings rate, after tax"
    )


def test_a_scope_without_tax_says_so_and_has_one_way_to_count(world: World) -> None:
    summary = ask(world, "avery", "statement_summary")

    assert summary["scope"]["taxed"] is False
    assert summary["with_tax"] is None
    assert summary["savings_rate"]["label"] == "Savings rate"
    assert ask(world, "avery", "overview")["taxed"] is False


def test_every_figure_with_tax_is_what_the_rows_it_opens_onto_add_up_to(world: World) -> None:
    """Every line of the summary, either way tax is counted, its headline spending, and every
    cell of the income statement's spending and tax by kind, is what the journal it opens onto
    adds up to."""
    book(world, PAYSLIP)
    summary = ask(world, "avery", "statement_summary")
    for with_tax in (False, True):
        figures_ = shown(summary, with_tax)
        for found in [figures_["spending"], *figures_["lines"]]:
            if not found["categories"]:
                continue
            rows = journal_sum(world, "avery", found, summary["period"])
            income = found["key"] in ("pay", "investment_income", "other_income")
            assert (rows if income else -rows) == D(found["now"]), (with_tax, found["key"])
    statement = ask(world, "avery", "income_statement")
    totals = {t["key"]: t for t in statement["totals"]}
    assert D(totals["tax"]["total"]) == D("300.00")
    assert D(totals["spending_with_tax"]["total"]) == AVERY_SPENT + D("300.00")
    for total in totals.values():
        assert -journal_sum(world, "avery", total, statement["period"]) == D(total["total"])
        for column, cell in zip(statement["columns"], total["cells"], strict=True):
            days = {"from": column["from"], "to": column["to"]}
            assert -journal_sum(world, "avery", total, days) == D(cell), (total["key"], days)


def test_year_by_year_says_spending_and_its_rate_both_ways(world: World) -> None:
    book(world, PAYSLIP)
    (year,) = ask(world, "avery", "year_by_year")["years"]

    assert D(year["tax"]) == D("300.00")
    assert D(year["spending"]) == AVERY_SPENT
    assert D(year["spending_with_tax"]) == AVERY_SPENT + D("300.00")
    assert D(year["saved"]) == D("700.00") - AVERY_SPENT
    assert D(year["savings_rate"]) == D(year["saved"]) / D("700.00")
    assert D(year["savings_rate_with_tax"]) == D(year["saved"]) / D("1000.00")


def test_whether_a_statement_holds_tax_says_nothing_of_tax_outside_it(world: World) -> None:
    """Avery pays tax: Avery's statements, and the overview's switch, say so; Casey's, which
    read none of Avery's accounts, are exactly what they were, whatever else Avery shares."""
    world.choose("avery", EVERYTHING - {Facet.TRANSACTIONS})
    before = every_statement(world, "casey")
    overview = ask(world, "casey", "overview")["taxed"]
    book(world, PAYSLIP)

    assert ask(world, "avery", "overview")["taxed"] is True
    assert every_statement(world, "casey") == before
    assert ask(world, "casey", "overview")["taxed"] is overview is False


NETTED = """
2026-10-10 open Expenses:Taxes
2026-10-10 * "Payee Tax Office" ""
  Assets:Zq:AverySolo  -300.00 USD
  Expenses:Taxes
2026-10-11 * "Payee Tax Office" ""
  Assets:Zq:AverySolo  300.00 USD
  Expenses:Taxes
"""


def test_tax_refunded_to_nothing_is_still_tax_the_books_hold(world: World) -> None:
    """Tax paid and refunded in full: the books hold tax, so the switch is offered, though it
    comes to nothing."""
    book(world, NETTED)

    assert ask(world, "avery", "statement_summary")["scope"]["taxed"] is True
    assert ask(world, "avery", "overview")["taxed"] is True


REFUND = """
2026-10-10 open Expenses:Taxes
2026-10-10 * "Payee Tax Office" ""
  Assets:Zq:AverySolo  -100.00 USD
  Expenses:Taxes
2026-10-11 * "Payee Tax Office" ""
  Assets:Zq:AverySolo  400.00 USD
  Expenses:Taxes
"""


def test_a_refund_larger_than_the_tax_is_tax_less_refunds(world: World) -> None:
    """More refunded than paid: the tax line is "Tax, less refunds" at a negative figure, in
    the summary either way tax is counted and by kind in the income statement."""
    book(world, REFUND)
    summary = ask(world, "avery", "statement_summary")
    for lines in (summary["lines"], summary["with_tax"]["lines"]):
        tax = line({"lines": lines}, "tax")
        assert (tax["label"], D(tax["now"])) == ("Tax, less refunds", D("-300.00"))
    totals = {t["key"]: t for t in ask(world, "avery", "income_statement")["totals"]}
    assert (totals["tax"]["label"], D(totals["tax"]["total"])) == (
        "Tax, less refunds",
        D("-300.00"),
    )


def test_pay_is_called_what_it_is(world: World) -> None:
    """Pay as booked is before tax where the books hold tax, and take-home where they hold
    none."""
    assert line(ask(world, "avery", "statement_summary"), "pay")["label"] == "Take-home pay"
    book(world, PAYSLIP)
    summary = ask(world, "avery", "statement_summary")
    assert line(summary, "pay")["label"] == "Pay before tax"
    assert line(summary["with_tax"], "pay")["label"] == "Pay before tax"


def test_pay_beside_tax_paid_apart_is_take_home_pay(world: World) -> None:
    """Blake pays tax apart from pay, and shares everything: Avery's statements read Blake's
    books, which hold tax, but no pay booked before it, so pay is take-home pay, in the summary
    and in Year by year."""
    world.choose("blake", EVERYTHING)
    book(world, household.tax_text())
    summary = ask(world, "avery", "statement_summary")

    assert summary["scope"]["taxed"] is True
    assert line(summary, "pay")["label"] == "Take-home pay"
    assert line(summary["with_tax"], "pay")["label"] == "Take-home pay"
    assert ask(world, "avery", "year_by_year")["pay_label"] == "Take-home pay"
    book(world, PAYSLIP.replace("2026-10-10 open Expenses:Taxes\n", ""))
    assert ask(world, "avery", "year_by_year")["pay_label"] == "Pay before tax"


REFUND_WITHOUT_PAY = """
2026-10-10 open Expenses:Taxes
2026-10-11 * "Payee Tax Office" ""
  Assets:Zq:AverySolo  500.00 USD
  Expenses:Taxes
"""


def test_a_refund_without_pay_is_no_savings_rate(world: World) -> None:
    """No pay and 500 refunded: there is no pay to save from, so neither savings rate is a
    figure, in the summary or in Year by year."""
    book(world, REFUND_WITHOUT_PAY)
    summary = ask(world, "avery", "statement_summary")

    assert line(summary, "pay")["now"] == "0.00"
    assert summary["savings_rate"]["now"] is None
    assert summary["with_tax"]["savings_rate"]["now"] is None
    (year,) = ask(world, "avery", "year_by_year")["years"]
    assert (year["savings_rate"], year["savings_rate_with_tax"]) == (None, None)


def test_what_rests_on_unreviewed_rows_is_said_by_kind(world: World) -> None:
    """Blake's tax this month waits in review: what rests on unreviewed rows is said as spending
    and tax apart, and both together, each worked out by the engine."""
    world.choose("blake", EVERYTHING)
    before = ask(world, "avery", "statement_summary")["unreviewed"]
    book(world, household.tax_text())
    after = ask(world, "avery", "statement_summary")["unreviewed"]

    assert D(after["tax"]) == D("1348.27")
    assert D(after["spending"]) == D(before["spending"])
    assert D(after["spending_with_tax"]) == D(after["spending"]) + D("1348.27")
    assert D(after["expenses"]) == D(after["spending_with_tax"]) + D(after["not_spending"])


def test_pay_booked_both_ways_is_called_pay(world: World) -> None:
    """One payslip booked before tax, and pay that reached the bank booked as it came: pay is
    neither all before tax nor all take-home, so it is plain "Pay", in every period; and the
    savings rates beside it still say how tax is counted."""
    book(world, PAYSLIP)
    book(
        world,
        '\n2026-10-12 * "Payee Employer" ""\n  Assets:Zq:AverySolo  600.00 USD\n  Income:Salary\n',
    )
    summary = ask(world, "avery", "statement_summary")

    assert line(summary, "pay")["label"] == "Pay"
    assert ask(world, "avery", "year_by_year")["pay_label"] == "Pay"
    august = ask(world, "avery", "statement_summary", **{"from": "2026-08-01", "to": "2026-08-31"})
    assert line(august, "pay")["label"] == "Pay"
    assert summary["savings_rate"]["label"] == "Savings rate, after tax"


EURO_WALLET = (
    "2026-08-01 open Assets:Zq:Wallet\n2026-08-01 open Equity:Zq:Euros EUR\n"
    '2026-08-02 * "Zq" "Wallet in"\n  Assets:Zq:Wallet  50.00 USD\n  Equity:Zq:Opening\n\n'
    '2026-08-03 * "Zq" "Wallet euros"\n  Assets:Zq:Wallet  40.00 EUR\n  Equity:Zq:Euros\n\n'
)
"""A wallet the imported ledger keeps in dollars and euros, nothing pricing the euros."""


def test_an_account_holding_what_nothing_prices_is_at_least_its_value_on_the_balance_sheet(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Forty euros nothing prices: the wallet's page says its balance is at least 50.00, and
    the balance sheet's line for it, and the total it is in, say the same, never that 50.00 is
    all it holds."""
    from tests.native.test_carried import account_id, door, ready
    from tests.test_carrying import BROKERAGE, CARD, CHECKING, build

    claims = (CHECKING, CARD, BROKERAGE, "Assets:Zq:Wallet")
    household = build(tmp_path, clock, extra=EURO_WALLET, claims=claims)
    household.books()
    identity = account_id(household, "Assets:Zq:Wallet")
    page = ready(door(household).answer("account", {"id": identity}))
    assert page["account"]["balance"]["is_floor"]
    sheet = ready(door(household).answer("balance_sheet", {}))

    def rows(node: dict[str, Any]) -> list[dict[str, Any]]:
        return [node, *(r for child in node.get("children", []) for r in rows(child))]

    (euro,) = [r for r in rows(sheet["assets"]) if (r["account"] or {}).get("id") == identity]
    assert euro["end"]["value"] == "50.00"
    assert euro["end"]["is_floor"]
    assert sheet["assets"]["end"]["is_floor"]
    assert sheet["net_worth"]["end"]["is_floor"]
    # At cost the euros are left out as well: nothing says what they cost.
    at_cost = ready(door(household).answer("balance_sheet", {"valuation": "cost"}))
    assert at_cost["net_worth"]["end"]["is_floor"]
    summary = ready(door(household).answer("statement_summary", {}))
    assert summary["is_floor"]
