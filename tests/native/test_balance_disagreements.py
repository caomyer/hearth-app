"""What a balance and the books disagree by is a statement about the balance: a carried
account's difference with its bank, a count's difference, and what a pad adds to meet a check
are told only to whoever may see how the account's balance came to be
(``access.may_see_balance_history``), and leave no trace in any row, span, day or count anyone
else is told (``books.states_a_balance``, ``Books.told_coverage``).

Each household here is built twice, the same in every way but that one has the difference
and the other has none, and every answer the member who does not own the account is given is
compared under each way its owner may share: they are the same, but for what the way shares
of the balance itself."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth import accounts
from hearth import sharing as hs
from hearth.books import Bookkeeper
from hearth.config import Settings
from hearth.disclosure.journal import Show
from hearth.native.doorway import _TRANSACTIONS, WITHIN, Doorway
from hearth.sharing import DEFAULT_SHARED, Facet
from tests.conftest import FakeClock
from tests.firstday import FirstDay, first_day
from tests.native.untold import untold

WAYS: dict[str, frozenset[Facet]] = {
    "defaults": DEFAULT_SHARED,
    "balances only": DEFAULT_SHARED | {Facet.ACCOUNT_BALANCES},
    "transactions only": DEFAULT_SHARED | {Facet.TRANSACTIONS},
    "transactions and categories": DEFAULT_SHARED
    | {Facet.TRANSACTIONS, Facet.CATEGORY_BREAKDOWN, Facet.MONTHLY_INCOME_TOTAL},
    "balances and transactions": DEFAULT_SHARED | {Facet.ACCOUNT_BALANCES, Facet.TRANSACTIONS},
    "everything": frozenset(Facet),
}
"""How Avery, who owns the account, shares it with Blake, who does not."""

OF_A_BALANCE = frozenset({"balance", "balances", "standing", "reconciling", "counting", "total"})
"""What an account's answer says of its balance: its value, the one point of it a viewer
shown only the balance is drawn, what it rests on, and whether it waits on a difference or a
count, told to whoever is shown the balance; and on Accounts, what a kind or a place adds up
to, which is told only where every balance beneath it is (`disclosure.balances.tree`)."""


@dataclass(frozen=True, slots=True)
class Built:
    settings: Settings
    bookkeeper: Bookkeeper
    share: Callable[[frozenset[Facet]], None]


def sharing(fresh: FirstDay) -> Callable[[frozenset[Facet]], None]:
    def share(way: frozenset[Facet]) -> None:
        conn = fresh.connect()
        try:
            for facet in Facet:
                hs.choose(
                    conn,
                    fresh.member_ids["avery"],
                    facet,
                    shared=facet in way,
                    now=datetime(2026, 10, 15, tzinfo=UTC),
                )
        finally:
            conn.close()
        fresh.bookkeeper.recompute(wait=True)

    return share


def carried(tmp_path: Path, clock: FakeClock, differs: bool) -> Built:
    """Avery's checking carried on from the base, its bank's balance agreeing with the base
    and the rows since, or 8.00 short of them."""
    from tests.test_carrying import CHECKING_HELD, build

    household = build(tmp_path, clock)
    if differs:
        household.fresh.plaid.report(household.item, "chk", CHECKING_HELD - Decimal("8.00"))
    household.sync()
    fresh = household.fresh
    return Built(fresh.settings, fresh.bookkeeper, sharing(fresh))


JAR = "Assets:Avery:Zq:Jar"


def counted(tmp_path: Path, clock: FakeClock, differs: bool) -> Built:
    """Avery's jar, kept by hand: counted at 100.00 on Sep 30, 6.50 taken out by hand on
    Oct 1, and counted again on Oct 3 at what is left, or at 3.50 less."""
    return jar(tmp_path, clock, "90.00" if differs else "93.50")


def jar(tmp_path: Path, clock: FakeClock, recount: str | None) -> Built:
    """Avery's jar, counted at 100.00 on Sep 30, 6.50 taken out by hand on Oct 1, and
    counted again on Oct 3 at `recount`, or never again."""
    from tests.test_by_hand import count, enter

    fresh = first_day(tmp_path, clock)
    conn = fresh.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account=JAR,
            name="Jar",
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[fresh.member_ids["avery"]],
            by=fresh.member_ids["avery"],
            now=clock(),
        )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    count(fresh, "avery", date(2026, 9, 30), "100.00", account=JAR)
    enter(fresh, "avery", date(2026, 10, 1), "-6.50", account=JAR)
    if recount is not None:
        count(fresh, "avery", date(2026, 10, 3), recount, account=JAR)
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None
    return Built(fresh.settings, fresh.bookkeeper, sharing(fresh))


PURSE = "Assets:Avery:Zq:Purse"


def padded(tmp_path: Path, clock: FakeClock, differs: bool) -> Built:
    """Avery's purse in the household's own ledger: opened at 100.00 by a pad, 6.50 spent on
    Oct 1, and a check on Oct 3 that the rows meet, or, 3.50 less, that a pad meets. Beancount
    refuses a pad that adds nothing, so only the second has one."""
    held = "90.00" if differs else "93.50"
    pad = f"2026-10-02 pad {PURSE} Equity:Zq:Opening\n" if differs else ""
    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(
        'option "operating_currency" "USD"\n'
        f"2026-01-01 open {PURSE} USD\n"
        "2026-01-01 open Expenses:Zq:Snacks USD\n"
        "2026-01-01 open Equity:Zq:Opening USD\n"
        f"2026-08-30 pad {PURSE} Equity:Zq:Opening\n"
        f"2026-08-31 balance {PURSE} 100.00 USD\n"
        '2026-10-01 * "Zq Corner Kiosk" "Snacks"\n'
        f"  {PURSE} -6.50 USD\n"
        "  Expenses:Zq:Snacks\n"
        f"{pad}2026-10-03 balance {PURSE} {held} USD\n"
    )
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        accounts.claim(
            conn,
            ledger_account=PURSE,
            name="Purse",
            owners=[fresh.member_ids["avery"]],
            now=clock(),
        )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None
    return Built(fresh.settings, fresh.bookkeeper, sharing(fresh))


WALLET = "Assets:Avery:Zq:Euros"


def abroad(tmp_path: Path, clock: FakeClock, differs: bool, *, priced: bool = True) -> Built:
    """Avery's wallet kept in euros, which a price converts into the household's dollars, or,
    not `priced`, nothing does, so the household's journal tells its rows in euros and leaves
    them out of its sums, saying how many: opened at 100.00 euros, 6.50 spent on Oct 1, and
    counted on Oct 3 at what is left, or at 3.50 less. Its own page and journal tell euros;
    every household figure converts them, so a difference that appeared or vanished in a
    total, or in what a sum leaves out, would tell its balance."""
    from tests.test_by_hand import count

    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(
        'option "operating_currency" "USD"\n'
        f"2026-01-01 open {WALLET} EUR\n"
        "2026-01-01 open Expenses:Zq:Snacks\n"
        "2026-01-01 open Equity:Zq:Opening\n"
        + ("2026-03-01 price EUR 1.0850 USD\n" if priced else "")
        + '2026-08-30 * "Zq Opening" "Euros"\n'
        f"  {WALLET}  100.00 EUR\n"
        "  Equity:Zq:Opening\n"
        '2026-10-01 * "Zq Corner Kiosk" "Snacks"\n'
        f"  {WALLET}  -6.50 EUR\n"
        "  Expenses:Zq:Snacks\n"
    )
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        accounts.claim(
            conn,
            ledger_account=WALLET,
            name="Euros",
            owners=[fresh.member_ids["avery"]],
            now=clock(),
        )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    count(fresh, "avery", date(2026, 10, 3), "90.00" if differs else "93.50", account=WALLET)
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None
    assert fresh.bookkeeper.status.books is not None
    assert fresh.bookkeeper.status.books.keeping.currencies[WALLET] == "EUR"
    return Built(fresh.settings, fresh.bookkeeper, sharing(fresh))


def abroad_unpriced(tmp_path: Path, clock: FakeClock, differs: bool) -> Built:
    return abroad(tmp_path, clock, differs, priced=False)


HOUSEHOLDS = {
    "carried": carried,
    "counted": counted,
    "padded": padded,
    "abroad": abroad,
    "abroad, nothing pricing it": abroad_unpriced,
}


def ask(door: Doorway, screen: str, given: dict[str, Any] | None = None) -> Any:
    """The screen's answer, as JSON the app reads."""
    return door.answer(screen, given or {})


def narrowings(door: Doorway, listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every way the doorway narrows a journal, each alone over the whole history and on every
    account listed, derived from the keys it accepts (`doorway._TRANSACTIONS`): a key it comes
    to accept that is not taught here fails, so no ask is ever left out of the comparison."""
    whole = {"from": "2000-01-01", "to": "2026-12-31", "offset": 0, "limit": 200}
    ids = [a["id"] for a in listed]
    reviews = [
        e["review"]
        for e in ask(door, "transactions", {"from": "2000-01-01", "limit": 200})["entries"]
        if e.get("review")
    ]
    symbols = sorted(
        {"USD"}
        | {h["symbol"] for a in ask(door, "holdings").get("accounts", []) for h in a["held"]}
    )
    per_key: dict[str, list[dict[str, Any]]] = {
        "from": [{}],
        "to": [{}],
        "offset": [{}],
        "limit": [{}],
        "account": [{"account": i} for i in ids],
        "category": [{"category": c} for c in ("Expenses", "Income")],
        "categories": [{"categories": ["Expenses:Zq:Snacks"]}],
        "text": [{"text": "Zq"}],
        "show": [{"show": s.value} for s in Show],
        "within": [{"within": w} for w in sorted(WITHIN)],
        "security": [{"account": i, "security": s} for i in ids for s in symbols],
        "cost": [{"account": i, "cost": True} for i in ids],
        "valuation": [{"within": "across", "valuation": v} for v in ("cost", "market")],
        "merchant_of": [{"merchant_of": r} for r in reviews[:3]],
    }
    untaught = set(_TRANSACTIONS) - set(per_key)
    assert not untaught, f"teach the comparison the doorway's new asks: {untaught}"
    found = [{**whole, **given} for key in sorted(per_key) for given in per_key[key]]
    # And every way of showing on each account, as an account's page asks.
    found += [{**whole, "account": i, "show": s.value} for i in ids for s in Show]
    return found


def answers(door: Doorway) -> Iterator[tuple[str, dict[str, Any], Any]]:
    """Every screen the viewer is given, of every account they are listed, with each id
    written as its account's name, so the same account in two households is the same."""
    listed = [a for g in ask(door, "accounts")["groups"] for a in g["accounts"]]
    names = {a["id"]: a["name"] for a in listed}
    asks: list[tuple[str, dict[str, Any]]] = [
        (screen, {}) for screen in ("overview", "accounts", "holdings", "review", "banks", "kept")
    ]
    asks += [("transactions", given) for given in narrowings(door, listed)]
    for account in listed:
        asks += [("account", {"id": account["id"]})]
    for period in ({}, {"from": "2026-08-01", "to": "2026-10-15"}):
        asks += [("statement_summary", period), ("balance_sheet", period)]
        asks += [("income_statement", {**period, "columns": "month"})]
    asks.append(("year_by_year", {}))

    def named(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: named(v) for k, v in value.items() if k != "computed_at"}
        if isinstance(value, list):
            return [named(v) for v in value]
        return f"<{names[value]}>" if isinstance(value, str) and value in names else value

    for screen, given in asks:
        yield screen, named(given), named(untold(ask(door, screen, given)))


def differences(x: Any, y: Any, at: str = "") -> Iterator[str]:
    if isinstance(x, dict) and isinstance(y, dict):
        for key in sorted(set(x) | set(y)):
            yield from differences(x.get(key), y.get(key), f"{at}/{key}")
    elif isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
        for n, (u, v) in enumerate(zip(x, y, strict=True)):
            yield from differences(u, v, f"{at}/{n}")
    elif x != y:
        yield at


def shares_it(way: frozenset[Facet], screen: str, path: str) -> bool:
    """Whether a difference at `path` of `screen` is in what `way` shares of the balance
    itself: the household's net worth with its total, the account's balance and what it rests
    on with its balance, and everything with how the balance came to be."""
    if Facet.ACCOUNT_BALANCES in way and Facet.TRANSACTIONS in way:
        return True
    parts = path.split("/")
    if screen == "overview" and parts[1] in ("net_worth", "history"):
        return Facet.NET_WORTH_TOTAL in way
    if screen in ("accounts", "account") and OF_A_BALANCE & set(parts):
        return Facet.ACCOUNT_BALANCES in way
    return False


@pytest.mark.parametrize("way", list(WAYS))
@pytest.mark.parametrize("kind", list(HOUSEHOLDS))
def test_nobody_is_told_a_balances_difference_with_the_books_but_with_how_it_came_to_be(
    tmp_path: Path, clock: FakeClock, kind: str, way: str
) -> None:
    agreeing = HOUSEHOLDS[kind](tmp_path / "agreeing", clock, False)
    differing = HOUSEHOLDS[kind](tmp_path / "differing", clock, True)
    told: list[str] = []
    for built in (agreeing, differing):
        built.share(WAYS[way])
    for (screen, given, left), (_, _, right) in zip(
        answers(Doorway(agreeing.settings, agreeing.bookkeeper, "blake")),
        answers(Doorway(differing.settings, differing.bookkeeper, "blake")),
        strict=True,
    ):
        told += [
            f"{screen} {given} {path}"
            for path in differences(left, right)
            if not shares_it(WAYS[way], screen, path)
        ]
    assert not told, told


@pytest.mark.parametrize("way", list(WAYS))
def test_a_recount_with_a_difference_is_told_only_with_the_balance_history(
    tmp_path: Path, clock: FakeClock, way: str
) -> None:
    """The jar recounted with a difference waiting, beside the jar never recounted: Blake,
    who does not own it, is told nothing of the recount beyond what the way shares of the
    balance itself."""
    without = jar(tmp_path / "without", clock, None)
    recounted = jar(tmp_path / "recounted", clock, "90.00")
    for built in (without, recounted):
        built.share(WAYS[way])
    told: list[str] = []
    for (screen, given, left), (_, _, right) in zip(
        answers(Doorway(without.settings, without.bookkeeper, "blake")),
        answers(Doorway(recounted.settings, recounted.bookkeeper, "blake")),
        strict=True,
    ):
        told += [
            f"{screen} {given} {path}"
            for path in differences(left, right)
            if not shares_it(WAYS[way], screen, path)
        ]
    assert not told, told


@pytest.mark.parametrize("kind", list(HOUSEHOLDS))
def test_the_difference_is_told_to_whoever_sees_how_the_balance_came_to_be(
    tmp_path: Path, clock: FakeClock, kind: str
) -> None:
    """The comparison above is not vacuous: shown how the balance came to be, the member who
    does not own the account is told the row, as its owner is."""
    agreeing = HOUSEHOLDS[kind](tmp_path / "agreeing", clock, False)
    differing = HOUSEHOLDS[kind](tmp_path / "differing", clock, True)
    for built in (agreeing, differing):
        built.share(WAYS["balances and transactions"])

    def rows(built: Built, viewer: str) -> int:
        door = Doorway(built.settings, built.bookkeeper, viewer)
        return int(ask(door, "transactions", {"from": "2000-01-01"})["counts"]["everything"])

    for viewer in ("avery", "blake"):
        assert rows(differing, viewer) == rows(agreeing, viewer) + 1, viewer


ROWS_ONLY = [
    way for way, f in WAYS.items() if Facet.TRANSACTIONS in f and Facet.ACCOUNT_BALANCES not in f
]
"""The ways that show the account's rows but not how its balance came to be."""


@pytest.mark.parametrize("way", ROWS_ONLY)
@pytest.mark.parametrize("kind", ["counted", "padded"])
def test_whoever_sees_only_the_rows_is_told_no_day_but_theirs(
    tmp_path: Path, clock: FakeClock, kind: str, way: str
) -> None:
    """A count and a check of the household's own ledger are a member's word of what the
    account held: shown only the rows, the member who does not own it is told no day of either,
    in its spans, the day its data is known through, or the day it was last checked."""
    built = HOUSEHOLDS[kind](tmp_path, clock, False)
    built.share(WAYS[way])
    door = Doorway(built.settings, built.bookkeeper, "blake")
    (listed,) = [a for g in ask(door, "accounts")["groups"] for a in g["accounts"]]
    page = ask(door, "account", {"id": listed["id"]})
    rows = ask(door, "transactions", {"account": listed["id"], "from": "2000-01-01"})
    days = {row["date"] for row in rows["entries"]}
    assert days == {"2026-10-01"}
    named = {d for span in page["history"] for d in (span["from"], span["to"])}
    assert named <= days, page["history"]
    for told in (listed, page["account"]):
        assert told["updated"] in days, told
        assert told["checked"] is None, told
