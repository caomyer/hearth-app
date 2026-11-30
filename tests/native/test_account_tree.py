"""The Accounts screen's tree: each group's accounts as the ledger nests them, each parent with
what everything beneath it adds up to where the viewer is told all of it, and nothing else.

What each viewer may be told is the contract in ``tests/household.py``, checked across every
screen by the leak crawl in ``test_doorway.py``; this file checks the tree's own rules.
"""

import json
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from hearth import members
from hearth.connections import RegisteredConnections
from hearth.disclosure import Disclosure
from hearth.disclosure.balances import AccountGroup, AccountStanding, group_total, tree
from hearth.native import doorway as asks
from hearth.native.bridge import Bridge, Outcome
from hearth.sharing import DEFAULT_SHARED, Facet
from tests import household
from tests.conftest import World, password_of
from tests.native.test_doorway import NARROWED, narrowings
from tests.native.test_holdings import ADDED, ask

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


def test_an_accounts_balance_is_exact_and_a_total_over_accounts_to_the_cent(
    world: World,
) -> None:
    """By the one rule for money (``hearth.amounts``): an account's own balance is the sum of
    its rows, exact and padded, so a ledger's tenth of a cent stays; what a place or a kind adds
    up to is a household figure, to the cent, half to even."""
    from hearth import amounts
    from tests.test_amounts import FINER

    world.ledger.write_text(household.ledger_text() + FINER + CLOSED)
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
    held = Decimal(household.BALANCE["avery_solo"].replace(",", "")) + Decimal("1.005")
    listed = {a["ledger"]: a for g in answer["groups"] for a in g["accounts"]}
    # The account itself: exactly what its rows add up to, a tenth of a cent and all.
    assert listed["Assets:Zq:AverySolo"]["balance"]["value"] == format(held, "f")
    # The place it heads, itself and the closed account beneath: to the cent.
    solo = node(cash["tree"], "Zq", "AverySolo")
    assert solo["total"]["value"] == amounts.money_text(held, "USD")
    assert solo["total"]["value"] != format(held, "f")
    # Every total of a place and of the kind: to the cent, never finer.
    totals = [cash["total"]["value"]]

    def walk(nodes: list[dict[str, Any]]) -> None:
        for each in nodes:
            if each["total"] is not None:
                totals.append(each["total"]["value"])
            walk(each["children"])

    walk(cash["tree"])
    assert all(len(t.split(".")[-1]) == 2 for t in totals), totals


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


def standings(world: World, viewer: str) -> tuple[AccountGroup, ...]:
    """The viewer's groups of accounts, as disclosure gives them to the doorway."""
    conn = world.connect()
    try:
        member = members.find(conn, viewer)
        assert member is not None
        view = Disclosure.load(conn, member, world.bookkeeper.status)
        return view.accounts(RegisteredConnections(world.settings.database))
    finally:
        conn.close()


BLAKES_CLOSED = f"""
{household.OPENED} open Assets:Zq:BlakeSolo:Shut USD
2026-08-03 * "Opened and emptied"
  Assets:Zq:BlakeSolo:Shut  25.00 USD
  Equity:Opening
2026-09-01 * "Moved on"
  Assets:Zq:BlakeSolo:Shut  -25.00 USD
  Equity:Opening
2026-09-02 close Assets:Zq:BlakeSolo:Shut
"""
"""A closed account of Blake's alone."""


@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_a_close_is_told_only_with_the_balance_it_says_is_nothing(
    world: World, viewer: str
) -> None:
    """Blake shares transactions and not balances: a close says the account holds nothing, so
    no answer to anyone but Blake says Blake's closed account is closed."""
    world.ledger.write_text(household.ledger_text() + BLAKES_CLOSED)
    conn = world.connect()
    try:
        conn.execute(
            "INSERT INTO accounts (id, ledger_account, name) VALUES ('zq-shut', ?, 'Shut')",
            ("Assets:Zq:BlakeSolo:Shut",),
        )
        conn.execute(
            "INSERT INTO account_owners (account_id, member_id) VALUES ('zq-shut', ?)",
            (world.member_ids["blake"],),
        )
        conn.commit()
    finally:
        conn.close()
    world.choose("blake", DEFAULT_SHARED | {Facet.TRANSACTIONS})
    world.recompute()
    door = Bridge(world.settings, world.bookkeeper, world.clock, importer=None, worker=None)
    assert door.sign_in(viewer, password_of(viewer)) is Outcome.SIGNED_IN

    answers: list[object] = [
        door.answer(screen) for screen in asks.SCREENS if screen not in NARROWED
    ]
    answers += [door.answer(screen, given) for screen, given in narrowings(world)]
    seen = json.dumps(answers)

    listed: Any = door.answer("accounts")
    shut = next(a for g in listed["groups"] for a in g["accounts"] if a["id"] == "zq-shut")
    if viewer == "blake":
        assert shut["closed"] is True
    else:
        assert shut["balance"] is None
        assert shut["closed"] is False
        # Nothing else of the household is closed, so no answer may say anything is.
        assert '"closed": true' not in seen


def test_a_total_over_an_account_hearth_does_not_see_is_none(world: World) -> None:
    """A total is never a sum that leaves out an account hearth does not see, which would be
    the rejected sum of its rows: over one, there is no total."""
    groups = standings(world, "avery")
    unseen = next(g for g in groups if g.name == "Not seen by hearth")
    assert group_total(unseen) is None
    assert all(node.total is None for node in tree(unseen))
    # Beside accounts it does see, one it does not leaves their parent without a total.
    cash = next(g for g in groups if g.name == "Cash")
    assert group_total(cash) is not None
    mixed = AccountGroup("Cash", (*cash.accounts, *unseen.accounts), yours=True)
    assert group_total(mixed) is None


def test_a_total_over_a_holding_with_no_price_is_a_floor_and_says_so(world: World) -> None:
    world.ledger.write_text(household.ledger_text() + ADDED)
    world.recompute()

    investments = group(ask(world, "avery", "accounts"), "Investments")
    assert investments["total"]["is_floor"] is True
    parents = [n for n in investments["tree"] if n["children"]]
    assert parents
    assert all(n["total"]["is_floor"] is True for n in parents)


def test_another_members_accounts_stand_after_every_path_by_name(world: World) -> None:
    """An account whose ledger name the viewer is not told stands at the top of its group,
    after every place a path makes, in the order of its name: never where its path would
    have put it."""
    cash = next(g for g in standings(world, "avery") if g.name == "Cash")
    own = cash.accounts[0]
    assert own.ledger_account is not None

    def theirs(name: str) -> AccountStanding:
        # Named to sort before and after any path, so only the rule can place them.
        return replace(own, id=f"theirs-{name}", name=name, ledger_account=None)

    mixed = AccountGroup("Cash", (theirs("Zebra"), own, theirs("Aardvark")), yours=True)
    nodes = tree(mixed)

    assert [n.path for n in nodes][:1] == [own.ledger_account.split(":")[0] + ":Zq"]
    assert [(n.name, n.path) for n in nodes[1:]] == [("Aardvark", None), ("Zebra", None)]
