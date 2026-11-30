"""The Accounts screen's tree: each group's accounts as the ledger nests them, each parent with
what everything beneath it adds up to where the viewer is told all of it, and nothing else.

What each viewer may be told is the contract in ``tests/household.py``, checked across every
screen by the leak crawl in ``test_doorway.py``; this file checks the tree's own rules.
"""

from decimal import Decimal
from typing import Any

from hearth.sharing import DEFAULT_SHARED, Facet
from tests import household
from tests.conftest import World
from tests.native.test_holdings import ask

CLOSED = f"""
{household.OPENED} open Assets:Zq:AverySolo:Old USD
2026-08-03 * "Opened and emptied"
  Assets:Zq:AverySolo:Old  40.00 USD
  Equity:Opening
2026-09-01 * "Moved on"
  Assets:Zq:AverySolo:Old  -40.00 USD
  Equity:Opening
2026-09-02 close Assets:Zq:AverySolo:Old
"""
"""An account of Avery's beneath Avery's own savings, closed once it held nothing."""


def group(answer: dict[str, Any], name: str) -> dict[str, Any]:
    return next(g for g in answer["groups"] if g["name"] == name)


def node(nodes: list[dict[str, Any]], *path: str) -> dict[str, Any]:
    found: dict[str, Any] = {"children": nodes}
    for part in path:
        found = next(n for n in found["children"] if n["path"].split(":")[-1] == part)
    return found


def test_a_group_is_nested_as_the_ledger_nests_it_under_its_kind(world: World) -> None:
    """The kind's own part of a path (Assets) is no level: the group already says it."""
    cash = group(ask(world, "avery", "accounts"), "Cash")

    assert [n["path"] for n in cash["tree"]] == ["Assets:Zq"]
    zq = cash["tree"][0]
    assert zq["account"] is None
    assert zq["name"] == "Zq"
    listed = {a["id"]: a for a in cash["accounts"]}
    children = {child["path"]: child for child in zq["children"]}
    solo = children["Assets:Zq:AverySolo"]
    # The household's own name for it, not the last part of its path.
    assert solo["name"] == "Quokka Savings"
    assert listed[solo["account"]]["ledger"] == "Assets:Zq:AverySolo"
    assert solo["total"] is None
    assert solo["children"] == []
    # What the parent adds up to is what each account beneath it is.
    beneath = sum(Decimal(listed[c["account"]]["balance"]["value"]) for c in zq["children"])
    assert Decimal(zq["total"]["value"]) == beneath
    assert zq["total"]["is_floor"] is False
    # The group is all of it: the one place at its top.
    assert cash["total"] == zq["total"]


def test_an_account_named_by_where_the_ledger_keeps_it_goes_by_its_last_part(
    world: World,
) -> None:
    conn = world.connect()
    try:
        conn.execute(
            "UPDATE accounts SET name = 'Zq AverySolo' WHERE ledger_account = 'Assets:Zq:AverySolo'"
        )
        conn.commit()
    finally:
        conn.close()
    world.recompute()

    cash = group(ask(world, "avery", "accounts"), "Cash")
    assert node(cash["tree"], "Zq", "AverySolo")["name"] == "AverySolo"


def test_an_account_can_be_a_parent_too_and_a_closed_one_says_so(world: World) -> None:
    world.ledger.write_text(household.ledger_text() + CLOSED)
    conn = world.connect()
    try:
        conn.execute(
            "INSERT INTO accounts (id, ledger_account, name) VALUES ('zq-old', ?, 'Old savings')",
            ("Assets:Zq:AverySolo:Old",),
        )
        conn.execute(
            "INSERT INTO account_owners (account_id, member_id) VALUES ('zq-old', ?)",
            (world.member_ids["avery"],),
        )
        conn.commit()
    finally:
        conn.close()
    world.recompute()

    answer = ask(world, "avery", "accounts")
    cash = group(answer, "Cash")
    solo = node(cash["tree"], "Zq", "AverySolo")
    assert solo["account"] is not None
    assert [c["name"] for c in solo["children"]] == ["Old savings"]
    # Itself and the closed account beneath it, which holds nothing.
    assert Decimal(solo["total"]["value"]) == Decimal(
        household.BALANCE["avery_solo"].replace(",", "")
    )
    listed = {a["ledger"]: a for g in answer["groups"] for a in g["accounts"]}
    assert listed["Assets:Zq:AverySolo:Old"]["closed"] is True
    # Kept in the ledger alone, it ends where its entries end, six weeks ago, and is not behind:
    # only an account a bank reports can stop arriving.
    assert listed["Assets:Zq:AverySolo:Old"]["updated"] == "2026-09-01"
    assert listed["Assets:Zq:AverySolo:Old"]["behind"] is False
    assert listed["Assets:Zq:AverySolo"]["closed"] is False


def test_a_group_over_a_balance_the_viewer_is_not_told_has_no_total(world: World) -> None:
    """Blake shares transactions and not balances: Avery sees Blake's account, without its
    balance, so the group is no sum of all it holds, and no total is given. Blake's ledger's
    names are Blake's: the account stands at the top of its group by its name, no path."""
    world.choose("blake", DEFAULT_SHARED | {Facet.TRANSACTIONS})
    world.recompute()

    answer = ask(world, "avery", "accounts")
    blakes = next(g for g in answer["groups"] if not g["yours"] and "Blake" in g["name"])
    (account,) = [a for a in blakes["accounts"] if a["name"] == "Bilby Brokerage"]
    assert account["balance"] is None
    assert account["closed"] is False
    assert account["ledger"] is None
    assert blakes["tree"] == [
        {
            "name": "Bilby Brokerage",
            "path": None,
            "account": account["id"],
            "total": None,
            "children": [],
        }
    ]
    assert blakes["total"] is None
    assert "Assets:Zq:BlakeSolo" not in str(answer)


def test_a_group_over_balances_the_viewer_is_told_sums_them(world: World) -> None:
    world.choose("blake", DEFAULT_SHARED | {Facet.ACCOUNT_BALANCES})
    world.recompute()

    answer = ask(world, "avery", "accounts")
    blakes = next(g for g in answer["groups"] if not g["yours"] and "Blake" in g["name"])
    told = sum(Decimal(a["balance"]["value"]) for a in blakes["accounts"])
    assert Decimal(blakes["total"]["value"]) == told
