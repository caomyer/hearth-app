"""An account's page over time: what it held at each month end and today, its running balance
beside its journal, a brokerage's holdings on its own page, and what of its balance rests on
rows nobody has reviewed. Every figure must add up to what the page already shows, and none
may be told of a day hearth does not know the account on."""

import itertools
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth import accounts as hearth_accounts
from hearth.native.common import Decided
from hearth.native.doorway import MOST, Doorway
from hearth.sharing import DEFAULT_SHARED, Facet
from tests import household
from tests.conftest import FakeClock, World
from tests.native.test_review import CHECKING, KITE_ROWS, bridge
from tests.test_positions import BROKERAGE, REPORTED, connected
from tests.test_review_web import KITES, add_rows

EVERYTHING = frozenset(Facet)

Asker = Callable[..., dict[str, Any]]
"""Asks one screen of the doorway, as one viewer: `asker(screen, **given)`."""


def asker(world: World, viewer: str) -> Asker:
    def ask(screen: str, **given: object) -> dict[str, Any]:
        return Doorway(world.settings, world.bookkeeper, viewer).answer(screen, given)

    return ask


def ask(world: World, viewer: str, screen: str, **given: object) -> dict[str, Any]:
    return asker(world, viewer)(screen, **given)


def money(text: str | None) -> Decimal:
    assert text is not None
    return Decimal(text)


def accounts(world: World, viewer: str) -> list[dict[str, Any]]:
    return [a for g in ask(world, viewer, "accounts")["groups"] for a in g["accounts"]]


def entries_of(ask: Asker, account_id: str) -> list[dict[str, Any]]:
    """Every entry of the account's journal over all its history, newest first."""
    entries: list[dict[str, Any]] = []
    while True:
        answer = ask(
            "transactions",
            account=account_id,
            offset=len(entries),
            limit=MOST,
            **{"from": "2000-01-01"},
        )
        entries += answer["entries"]
        if len(entries) >= answer["total"]:
            return entries


def journal(world: World, viewer: str, account_id: str) -> list[dict[str, Any]]:
    return entries_of(asker(world, viewer), account_id)


def moved(entry: dict[str, Any], account_id: str) -> Decimal:
    """What one journal entry moved the account by: nothing for a balance check."""
    return sum(
        (
            money(s["amount"])
            for s in entry["sides"]
            if s["account"] and s["account"]["id"] == account_id
        ),
        Decimal(0),
    )


def unseen_on(page: dict[str, Any], day: str) -> bool:
    gap = page["unseen"]
    return gap is not None and gap["from"] <= day <= gap["to"]


def adds_up(ask: Asker, account_id: str) -> int:
    """Check that every figure over time on the account's page adds up to the balance it shows
    and tells nothing of a day nobody holds; how many kinds of figure it found to check."""
    page = ask("account", id=account_id)
    assert page["state"] == "ready", page
    balance = page["account"]["balance"]
    checked = 0
    # The line over time ends on the balance the page shows, a point a day.
    if page["balances"]:
        assert balance is not None
        assert balance["is_known"]
        assert money(page["balances"][-1]["value"]) == money(balance["value"])
        assert page["balances"][-1]["is_floor"] == balance["is_floor"]
        days = [p["day"] for p in page["balances"]]
        assert days == sorted(set(days))
        assert not [d for d in days if unseen_on(page, d)]
        held_back = page["held_back"]
        if held_back is not None:
            assert all(d <= held_back["through"] for d in days[:-1])
        checked += 1
    # A brokerage's holdings add up to its balance.
    if page["held"] is not None and page["held"]["known"]:
        assert money(page["held"]["totals"]["value"]) == money(balance["value"])
        checked += 1
    if not page["account"]["transactions"]:
        assert page["on_review"] is None
        return checked
    entries = entries_of(ask, account_id)
    told = [e for e in entries if e["balance"] is not None]
    if not told:
        assert page["on_review"] is None
        return checked
    # The running balance runs unbroken from today back to where it starts, but for the days
    # nobody holds, ends on the balance today, meets every balance check, and steps by exactly
    # what each entry moved.
    oldest = max(i for i, e in enumerate(entries) if e["balance"] is not None)
    assert [
        e for e in entries[:oldest] if e["balance"] is None and not unseen_on(page, e["date"])
    ] == []
    assert money(told[0]["balance"]) == money(balance["value"])
    for entry in told:
        if entry["kind"] == "balance":
            assert money(entry["balance"]) == money(entry["amount"])
    for newer, older in itertools.pairwise(told):
        assert money(newer["balance"]) - money(older["balance"]) == moved(newer, account_id)
    # What rests on review is exactly its unreviewed rows among them, and what they moved.
    waiting = [e for e in told if e["unreviewed"]]
    assert page["on_review"] == {
        "rows": len(waiting),
        "moved": str(sum((moved(e, account_id) for e in waiting), Decimal(0))),
    }
    return checked + 1


@pytest.mark.parametrize("viewer", household.USERNAMES)
@pytest.mark.parametrize("shared", [DEFAULT_SHARED, EVERYTHING], ids=["defaults", "everything"])
def test_every_figure_of_an_accounts_page_adds_up_to_its_balance(
    world: World, viewer: str, shared: frozenset[Facet]
) -> None:
    for who in household.USERNAMES:
        world.choose(who, shared)
    checked = sum(adds_up(asker(world, viewer), a["id"]) for a in accounts(world, viewer))
    assert checked


def test_what_rests_on_review_is_told_and_shrinks_as_rows_are_reviewed(world: World) -> None:
    add_rows(world, *KITE_ROWS)
    conn = world.connect()
    try:
        checking = next(
            a.id for a in hearth_accounts.all_accounts(conn) if a.ledger_account == CHECKING
        )
    finally:
        conn.close()
    before = ask(world, "casey", "account", id=checking)["on_review"]
    assert before["rows"] >= len(KITE_ROWS)
    assert adds_up(asker(world, "casey"), checking)

    casey = bridge(world, "casey")
    assert isinstance(casey.act("accept", {"row": "casey-kite-1", "shown": KITES}), Decided)
    world.recompute()

    after = ask(world, "casey", "account", id=checking)["on_review"]
    assert after == {
        "rows": before["rows"] - 1,
        "moved": str(money(before["moved"]) - Decimal("-10.00")),
    }
    assert adds_up(asker(world, "casey"), checking)


def test_balances_and_running_balances_go_only_to_whoever_may_see_them(world: World) -> None:
    """Casey may see Avery's transactions but not their balance: no line over time, no running
    balance; with the balance but not the transactions, a line but no running balance."""
    world.choose("avery", DEFAULT_SHARED | {Facet.TRANSACTIONS})
    quokka = next(a for a in accounts(world, "casey") if a["name"] == "Quokka Savings")
    page = ask(world, "casey", "account", id=quokka["id"])
    assert page["balances"] is None
    assert page["held"] is None
    assert page["on_review"] is None
    assert all(e["balance"] is None for e in journal(world, "casey", quokka["id"]))

    world.choose("avery", DEFAULT_SHARED | {Facet.ACCOUNT_BALANCES})
    page = ask(world, "casey", "account", id=quokka["id"])
    assert page["balances"]
    assert page["on_review"] is None


def test_an_account_hearth_does_not_see_has_no_balance_over_time(world: World) -> None:
    found = 0
    for viewer in household.USERNAMES:
        for listed in accounts(world, viewer):
            if listed["standing"] != "unseen":
                continue
            found += 1
            page = ask(world, viewer, "account", id=listed["id"])
            assert page["balances"] in ([], None)
            assert page["on_review"] is None
            if listed["transactions"]:
                assert all(e["balance"] is None for e in journal(world, viewer, listed["id"]))
    assert found


def test_a_brokerage_shows_what_it_holds_on_its_own_page(world: World) -> None:
    holdings = ask(world, "avery", "holdings")
    assert holdings["accounts"]
    for held in holdings["accounts"]:
        page = ask(world, "avery", "account", id=held["id"])
        assert page["held"] == held
        # Its balance is what it holds, never a sum of rows, so it has no running balance.
        assert all(e["balance"] is None for e in journal(world, "avery", held["id"]))
        assert page["on_review"] is None


def test_a_brokerage_has_no_balance_before_its_brokerage_first_said_what_it_held(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A brokerage connected today holds what it reported from today, so its line is today's
    point alone; a month on, it gains the month end between, and never a day before."""
    fresh = connected(tmp_path, clock)
    conn = fresh.connect()
    try:
        brokerage = next(
            a.id for a in hearth_accounts.all_accounts(conn) if a.ledger_account == BROKERAGE
        )
    finally:
        conn.close()

    def ask(screen: str, **given: object) -> dict[str, Any]:
        return Doorway(fresh.settings, fresh.bookkeeper, "avery").answer(screen, given)

    today = household.NOW.astimezone().date()
    page = ask("account", id=brokerage)
    assert [p["day"] for p in page["balances"]] == [today.isoformat()]
    assert money(page["held"]["totals"]["value"]) == REPORTED
    assert adds_up(ask, brokerage) == 2

    clock.advance(timedelta(days=40))
    fresh.bookkeeper.recompute(wait=True)
    days = [p["day"] for p in ask("account", id=brokerage)["balances"]]
    assert len(days) == 2
    assert days[0] >= today.isoformat()
    assert adds_up(ask, brokerage) == 2
