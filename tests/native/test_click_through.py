"""Every figure the doorway sends leads somewhere, and where it leads is exactly what makes it
up (`docs/experience.md`, "Click-through, as a rule"; `hearth.native.leads`).

For every member, under every sharing scenario the doorway's crawl uses, every figure of every
answer of Overview, an account's page, Holdings and the four statements, found by walking the
answer rather than by a list kept here, is followed with the very ask its lead names, as the
viewer, at the same moment:

- `rows`: the journal's count of entries, or its sum, is the figure to the cent, and every
  window of the entries adds up to that sum;
- `parts`: each account's opening and its rows through the day add up to the figure;
- `sheet`: the balance sheet's net worth, at its start, end or change, is the figure;
- `of`: the figures named are in the same answer and make the figure up as `by` says;
- `why`: a reason, and `shared_total` only where the figure holds a part of the household the
  viewer may see no transactions of.

A figure with no lead fails, unless `NOT_YET` names it with what will lead it.
"""

import importlib
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth import amounts
from hearth.disclosure import Filter
from hearth.disclosure.journal import Entry, Opening, Show
from hearth.native.doorway import Doorway
from hearth.review.ids import says
from hearth.review.rulings import Action, Part, RulingStore, Scope
from hearth.sharing import DEFAULT_SHARED, Facet
from tests import household
from tests.conftest import FakeClock, World
from tests.firstday import FirstDay, first_day
from tests.native.test_doorway import STATEMENT_PERIODS
from tests.test_base_entries import Desk
from tests.test_by_hand import DAY, count, enter, wallet  # noqa: F401
from tests.test_privacy_boundary import SCENARIOS

journal = importlib.import_module("hearth.disclosure.journal")
"""The journal's module, which `hearth.disclosure`'s `journal` view shadows by name."""

FIGURE = re.compile(r"-?\d+(\.\d+)?")
"""A figure as the doorway writes one: money, units, a price or a rate, as a decimal string."""

NOT_FIGURES = frozenset({"id", "mask", "key", "name", "label", "symbol", "ticker"})
"""Keys whose values are never figures, however they read."""

COUNTS = frozenset({"rows", "waiting", "unplaced"})
"""Keys whose whole numbers count rows, and so are figures too: `waiting` but where it counts
accounts not known yet (`NOT_COUNTS`)."""

NOT_COUNTS = re.compile(r"(/accounts/\d+)?/totals/waiting|/held/totals/waiting")
"""Where `waiting` counts a brokerage's accounts not known yet, which no row makes up."""

BRIDGE = (
    "rows: the journal of exactly the entries in that line of why net worth changed, each by the "
    "part of it the line counts (3b: a narrowing of the statement's rows by bridge line)"
)
UNPLACED = "rows: the rows nothing has placed yet, each way (3b: a `show` of them)"
BY_KIND = (
    "rows: the year's rows of the categories of that kind (3b: each year says its categories "
    "of each kind, as a summary's lines do)"
)
LOTS = "rows: the lots that make up its cost, from the entries that bought them (3b)"
UNITS = (
    "rows: the journal of the account narrowed to the security, whose units add up to it "
    "(3b: a `security` narrowing)"
)

NOT_YET: dict[tuple[str, str], str] = {
    ("statement_summary", "/why/saved"): BRIDGE,
    ("statement_summary", "/why/investment_income"): BRIDGE,
    ("statement_summary", "/why/others/*/amount"): BRIDGE,
    ("statement_summary", "/why/other"): "of: its `others`, once each leads (3b)",
    ("statement_summary", "/why/difference"): (
        "of: the end, less the start and every line above it, once each leads (3b)"
    ),
    **{
        (screen, f"{at}/unreviewed/{key}"): UNPLACED
        for screen, at in (
            ("statement_summary", ""),
            ("income_statement", ""),
            ("income_statement", "/columns/*"),
        )
        for key in ("unplaced", "unplaced_out", "unplaced_in")
    },
    **{("year_by_year", f"/years/*/{key}"): BY_KIND for key in ("pay", "spending", "tax", "saved")},
    **{
        ("balance_sheet", f"/{top}{beneath}/{at}/{key}"): LOTS
        for top in ("assets",)
        for beneath in ("/children/*/children/*",)
        for at in ("start", "end")
        for key in ("cost", "value")
    },
    **{
        (screen, f"{at}/held/*/{key}"): reason
        for screen, at in (("holdings", "/accounts/*"), ("account", "/held"))
        for key, reason in (("units", UNITS), ("cost", LOTS))
    },
    ("holdings", "/accounts/*/totals/cost"): "of: the holdings' costs, once each leads (3b)",
    ("account", "/held/totals/cost"): "of: the holdings' costs, once each leads (3b)",
    ("holdings", "/totals/cost"): "of: the accounts' costs, once each leads (3b)",
    **{
        ("overview", f"/review/{at}"): (
            "rows: this month's rows on the viewer's own desk, as Review counts them (3b: the "
            "journal narrowed to the viewer's own desk)"
        )
        for at in (
            "waiting",
            "spending",
            "spending_with_tax",
            "tax",
            "tax_unreviewed",
            "not_spending",
            "unplaced_spending/rows",
            "unplaced_spending/moved",
            "unplaced_income/rows",
            "unplaced_income/moved",
        )
    },
}
"""Figures that lead nowhere yet, by screen and pointer pattern, with what will lead them: the
second engine PR of click-through empties this, and anything else without a lead fails."""


@dataclass(frozen=True, slots=True)
class Figure:
    """A figure of an answer: where it is, its value, and its lead, if it has one."""

    at: str
    value: Decimal | int
    lead: dict[str, Any] | None
    index: int | None = None
    """For a cell of a row of them, which cell it is."""
    above: tuple[Any, ...] = ()
    """The object its lead is in, and every one above it, nearest first."""


def figures(answer: Any, at: str = "", above: tuple[Any, ...] = ()) -> Iterator[Figure]:
    """Every figure of `answer`, with the lead its object writes beside it."""
    if isinstance(answer, list):
        for i, item in enumerate(answer):
            yield from figures(item, f"{at}/{i}", above)
        return
    if not isinstance(answer, dict):
        return
    above = (answer, *above)
    told = answer.get("leads") or {}
    for key, value in answer.items():
        if key == "leads" or key in NOT_FIGURES:
            continue
        here = f"{at}/{key}"
        if isinstance(value, str) and FIGURE.fullmatch(value):
            yield Figure(here, Decimal(value), told.get(key), above=above)
        elif (
            key in COUNTS
            and isinstance(value, int)
            and not isinstance(value, bool)
            and not NOT_COUNTS.fullmatch(here)
        ):
            yield Figure(here, value, told.get(key), above=above)
        elif (
            isinstance(value, list)
            and value
            and all(isinstance(v, str) and FIGURE.fullmatch(v) for v in value)
        ):
            for i, v in enumerate(value):
                yield Figure(f"{here}/{i}", Decimal(v), told.get(key), i, above)
        else:
            yield from figures(value, here, above)


def bare(answer: Any) -> Any:
    """`answer` without the leads of its figures: what it said before they were written."""
    if isinstance(answer, list):
        return [bare(item) for item in answer]
    if isinstance(answer, dict):
        return {k: bare(v) for k, v in answer.items() if k != "leads"}
    return answer


def resolve(answer: Any, pointer: str, above: tuple[Any, ...] = ()) -> Any:
    """What `pointer` names: from the answer, or, for a relative pointer, from the object a
    lead is in, `above` nearest first, as many objects up as it says."""
    found = answer
    if not pointer.startswith("/"):
        up, _, rest = pointer.partition("/")
        found, pointer = above[int(up)], f"/{rest}"
    for step in pointer.split("/")[1:]:
        step = step.replace("~1", "/").replace("~0", "~")
        found = found[int(step)] if isinstance(found, list) else found[step]
    return found


HELD_ONLY = frozenset(k for k, reason in NOT_YET.items() if reason == LOTS)
"""Entries of `NOT_YET` only for what holds a security: money costs what it is, and leads."""


def pending(screen: str, answer: dict[str, Any], figure: Figure) -> tuple[str, str] | None:
    """The entry of `NOT_YET` a figure is on, if any: of `HELD_ONLY`, only what holds a
    security, and of its values only at cost, which its lots make, as prices make it at
    market value."""
    for asked, pattern in NOT_YET:
        shape = re.escape(pattern).replace(r"\*", r"[^/]+")
        if asked != screen or not re.fullmatch(shape, figure.at):
            continue
        if figure.above[0].get("key") == "before_valued":
            # Of why's other parts, the one that leads already.
            continue
        if (asked, pattern) in HELD_ONLY:
            if figure.above[0].get("securities") is False:
                continue
            if pattern.endswith("/value") and answer.get("valuation") != "cost":
                continue
        return asked, pattern
    return None


HOUSEHOLD_FIGURES = frozenset(
    {
        "overview",
        "holdings",
        "statement_summary",
        "income_statement",
        "balance_sheet",
        "year_by_year",
    }
)
"""Screens every figure of money on which is a household figure, to its currency's places
(``amounts.money``); everywhere else money is a row, or a sum of rows listed, written
exactly (``amounts.written``)."""


def rounded(screen: str, figure: Figure) -> bool:
    """Whether `figure` is a household figure: on a screen of `HOUSEHOLD_FIGURES`, or what an
    account holds at prices on its own page."""
    if screen in HOUSEHOLD_FIGURES:
        return True
    return screen == "account" and (
        figure.at.startswith("/held/") or any(a.get("priced") for a in figure.above[:1])
    )


def judged(screen: str, figure: Figure, found: Decimal, *why: object, leaves: int = 1) -> None:
    """`figure` is what makes it up, `found`, by the one rule (``hearth.amounts``).

    Any figure but a household one is `found` exactly. A household figure is written to the
    cent, and is the sum of its leaves as written, each one account's holding of a commodity
    on a day or one account's money over one period (``amounts.written_sum``): of one leaf,
    `found` to the cent, half to even; of `leaves` of them, as a lead to rows at another
    grain than the statement's own counts them, within half a cent of `found` for each, as
    writing each leaf moves it by at most that (``docs/reports.md``, "Rounding"). So a lead
    whose rows add up to 2491.995 holds under 2492.00 on a statement and under 2491.995 on an
    account's page, and under nothing else."""
    if rounded(screen, figure):
        assert isinstance(figure.value, Decimal), (screen, figure.at)
        exponent = figure.value.as_tuple().exponent
        assert exponent == -amounts.places("USD"), (screen, figure.at, figure.value, *why)
        if leaves <= 1:
            assert figure.value == amounts.money(found, "USD"), (screen, figure.at, found, *why)
        else:
            bound = Decimal("0.005") * leaves
            assert abs(figure.value - found) <= bound, (screen, figure.at, found, leaves, *why)
    else:
        assert figure.value == found, (screen, figure.at, figure.value, found, *why)


def foots(screen: str, answer: dict[str, Any]) -> None:
    """Every total a statement writes is the sum of what it writes beneath it, exactly: an
    income statement's total column of its columns, net income of income less expenses, and
    a balance sheet's group of its rows (which its `of` leads also say); and an account valued
    at prices is worth what its holdings are written as beside it."""
    if screen == "account" and answer.get("held") is not None:
        balance = answer["account"]["balance"]
        held = answer["held"]["totals"]
        if balance and balance["value"] is not None and not balance["is_floor"]:
            assert held["value"] is not None, (screen, held)
            assert Decimal(balance["value"]) == Decimal(held["value"]), (screen, balance, held)
    if screen == "income_statement":

        def walk(node: dict[str, Any]) -> None:
            cells = [Decimal(c) for c in node["cells"]]
            assert sum(cells, Decimal(0)) == Decimal(node["total"]), (screen, node["name"])
            for child in node["children"]:
                walk(child)

        walk(answer["income"])
        walk(answer["expenses"])
        net = answer["net"]
        assert sum((Decimal(c) for c in net["cells"]), Decimal(0)) == Decimal(net["total"])
        for row in answer.get("totals", []):
            cells = [Decimal(c) for c in row["cells"]]
            assert sum(cells, Decimal(0)) == Decimal(row["total"]), (screen, row["key"])


class Crawl:
    """One viewer's doorway, following leads."""

    def __init__(self, door: Doorway) -> None:
        self.door = door
        self.met: set[tuple[str, str]] = set()
        """The entries of `NOT_YET` a figure that leads nowhere was found on."""
        accounts = ask(door, "accounts")
        self.ids = {a["id"] for g in accounts["groups"] for a in g["accounts"]}
        whole = self.journal({"from": "1900-01-01"})
        self.categories = {"Income", "Expenses"} | {
            s["category"]["name"]
            for e in whole
            for s in e["sides"]
            if s.get("category") is not None
        }

    @staticmethod
    def leaves(
        screen: str,
        answer: dict[str, Any],
        lead: dict[str, Any],
        given: dict[str, Any],
        entries: list[dict[str, Any]],
    ) -> int:
        """How many leaves a household figure leading to rows is the written sum of: each
        category of its rows it stands over, in each column of the statement its days hold
        (an income statement's total column is its columns'). One, for any other figure."""
        if screen not in HOUSEHOLD_FIGURES or not entries:
            return 1
        over = [n for n in [*given.get("categories", []), given.get("category")] if n]
        if not over:
            return 1
        booked = {
            name
            for e in entries
            for side in e.get("sides", [])
            if (name := (side.get("category") or {}).get("name"))
            and any(name == n or name.startswith(f"{n}:") for n in over)
        }
        columns = len(answer.get("columns", [])) if lead.get("days", "period") == "period" else 1
        return max(1, len(booked)) * max(1, columns)

    def journal(self, given: dict[str, Any]) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        while True:
            found = ask(self.door, "transactions", {**given, "offset": len(entries), "limit": 200})
            assert found["state"] == "ready", (given, found)
            entries += found["entries"]
            if len(entries) >= found["total"] or not found["entries"]:
                return entries

    @staticmethod
    def days(answer: dict[str, Any], figure: Figure, days: Any) -> dict[str, str]:
        """The days a `rows` lead's ask is over, as its `days` names them."""
        if isinstance(days, dict):
            return days
        if days in {"period", "against"}:
            return {"from": answer[days]["from"], "to": answer[days]["to"]}
        assert days == "column", (figure.at, days)
        at = re.match(r"/columns/(\d+)/", figure.at)
        index = int(at.group(1)) if at else figure.index
        assert index is not None, figure.at
        column = answer["columns"][index]
        return {"from": column["from"], "to": column["to"]}

    def follow(self, screen: str, answer: dict[str, Any], figure: Figure) -> None:
        lead = figure.lead
        where = (screen, figure.at)
        on = pending(screen, answer, figure)
        if lead is None:
            assert on is not None, f"{where}: a figure that leads nowhere"
            self.met.add(on)
            return
        assert on is None, f"{where}: on NOT_YET, but it leads somewhere"
        kinds = {"rows", "parts", "sheet", "of", "why"} & lead.keys()
        assert len(kinds) == 1, (where, lead)
        (kind,) = kinds
        getattr(self, f"_{kind}")(screen, answer, figure, lead)

    def _rows(
        self, screen: str, answer: dict[str, Any], figure: Figure, lead: dict[str, Any]
    ) -> None:
        days = self.days(answer, figure, lead.get("days", "period"))
        given = {**answer["asks"][lead["rows"]], **days}
        for name in [*given.get("categories", []), given.get("category")]:
            # A category the journal books to, or a branch above some.
            known = name is None or any(
                c == name or c.startswith(f"{name}:") for c in self.categories
            )
            assert known, (screen, figure.at, name)
        if "account" in given:
            assert given["account"] in self.ids, (screen, figure.at)
        first = ask(self.door, "transactions", {**given, "limit": 1})
        assert first["state"] == "ready", (screen, figure.at, given, first)
        entries = self.journal(given)
        assert len(entries) == first["total"], (screen, figure.at)
        total = Decimal(first["sum"])
        parts = [e["part"] for e in entries]
        if all(p is not None for p in parts):
            assert sum((Decimal(p) for p in parts), Decimal(0)) == total, (screen, figure.at)
        if isinstance(figure.value, int):
            assert figure.value == first["total"], (screen, figure.at, figure.value, first["total"])
            return
        judged(
            screen,
            figure,
            -total if lead.get("negated") else total,
            given,
            leaves=self.leaves(screen, answer, lead, given, entries),
        )

    def _parts(
        self, screen: str, answer: dict[str, Any], figure: Figure, lead: dict[str, Any]
    ) -> None:
        on = lead["parts"]["on"]
        found = Decimal(0)
        for identity in lead["parts"]["accounts"]:
            assert identity in self.ids, (screen, figure.at)
            page = ask(self.door, "account", {"id": identity})
            opening = page["opening"]
            assert opening is not None, (screen, figure.at, identity)
            assert opening["day"] <= on, (screen, figure.at, identity, opening, on)
            rows = ask(
                self.door,
                "transactions",
                {"account": identity, "from": opening["day"], "to": on, "limit": 1},
            )
            found += Decimal(opening["value"]) + Decimal(rows["sum"])
        judged(screen, figure, found, lead)

    def _sheet(
        self, screen: str, answer: dict[str, Any], figure: Figure, lead: dict[str, Any]
    ) -> None:
        sheet = ask(self.door, "balance_sheet", lead["sheet"])
        assert sheet["state"] == "ready", (screen, figure.at, lead)
        worth = sheet["net_worth"]
        at = lead["at"]
        found = worth["change"] if at == "change" else (worth[at] or {}).get("value")
        if "without" in lead:
            # A start that claims nothing for the accounts the sheet shows with none: what
            # its rows of every other account held then.
            assert at == "start", (screen, figure.at, lead)
            assert lead["without"], (screen, figure.at, lead)
            rows = [
                r
                for top in ("assets", "liabilities")
                for r in _rows(sheet[top])
                if r["account"] is not None
            ]
            ids = {r["account"]["id"] for r in rows}
            assert set(lead["without"]) <= ids, (screen, figure.at, lead)
            for row in rows:
                if row["account"]["id"] in lead["without"]:
                    assert row["start"] is None, (screen, figure.at, row)
            found = str(
                sum(
                    (
                        Decimal(r["start"]["value"])
                        for r in rows
                        if r["account"]["id"] not in lead["without"] and r["start"] is not None
                    ),
                    Decimal(0),
                )
            )
        assert found is not None, (screen, figure.at, lead)
        assert Decimal(found) == figure.value, (screen, figure.at, found)

    def _of(
        self, screen: str, answer: dict[str, Any], figure: Figure, lead: dict[str, Any]
    ) -> None:
        made = []
        for pointer in lead["of"]:
            value = resolve(answer, pointer, figure.above)
            if isinstance(value, list):
                assert figure.index is not None, (screen, figure.at, pointer)
                value = value[figure.index]
            assert value is not None, (screen, figure.at, pointer)
            made.append(Decimal(value))
        if lead.get("by", "sum") == "sum":
            assert sum(made, Decimal(0)) == figure.value, (screen, figure.at, made)
        elif lead["by"] == "difference":
            assert made[0] - sum(made[1:], Decimal(0)) == figure.value, (screen, figure.at, made)
        else:
            assert lead["by"] == "ratio", (screen, figure.at)
            # A change over what it is set against, or saved over pay less tax: worked out
            # again from the figures as they are written, to the cent.
            assert len(made) in (2, 3), (screen, figure.at, made)
            below = abs(made[1]) if len(made) == 2 else made[1] - made[2]
            assert below != 0, (screen, figure.at, made)
            found = made[0] / below
            near = Decimal("0.0001") * max(Decimal(1), abs(found))
            assert abs(found - figure.value) <= near, (screen, figure.at, made, figure.value)

    def _why(
        self, screen: str, answer: dict[str, Any], figure: Figure, lead: dict[str, Any]
    ) -> None:
        """A reason is the one that is true of the figure, from what its own answer says."""
        reason, at, here = lead["why"], figure.at, figure.above[0]
        match reason:
            case "prices":
                true = (
                    screen == "holdings"
                    or at.startswith("/held/")
                    or here.get("securities") is True
                    or at in {"/market", "/why/market"}
                    or (at.endswith("/gain") and answer.get("valuation") == "cost")
                    or (screen == "account" and answer.get("held") is not None)
                )
            case "shared_total":
                true = (screen == "account" and not answer["account"]["transactions"]) or (
                    screen == "overview" and at.startswith(("/net_worth/", "/history/"))
                )
            case "opening":
                true = screen == "account" and at == "/opening/value"
            case "difference":
                true = (
                    screen == "account"
                    and at == "/opening/difference"
                    and answer["opening"]["since"] == "difference"
                )
            case "failed_check":
                true = screen == "account" and at.startswith("/account/failed/")
            case "first_valued":
                before = here.get("key") == "before_valued"
                true = (at == "/why/first_valued" or before) and bool(answer["late"])
            case "ledger":
                true = self._before_cut_over(screen, answer, figure)
            case _:
                true = False
        assert true, (screen, at, reason)

    def _before_cut_over(self, screen: str, answer: dict[str, Any], figure: Figure) -> bool:
        """Whether a balance is a carried account's before its cut-over: its imported ledger's
        own figure, as its page says, on a day before its running balance starts."""
        if screen == "account":
            return figure.above[0].get("ledger") is True
        if screen != "balance_sheet":
            return False
        row = figure.above[1]
        page = ask(self.door, "account", {"id": row["account"]["id"]})
        opening = page["opening"]
        period = answer["period"]
        on = period["to"] if figure.at.endswith("/end/value") else _before(period["from"])
        return opening is not None and opening["since"] == "difference" and on < opening["day"]

    def crawl(self, screen: str, given: dict[str, Any] | None = None) -> int:
        answer = ask(self.door, screen, given or {})
        if answer["state"] != "ready":
            return 0
        foots(screen, answer)
        found = list(figures(answer))
        for figure in found:
            self.follow(screen, answer, figure)
        return len(found)


def _before(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def _rows(row: dict[str, Any]) -> list[dict[str, Any]]:
    """A balance sheet row and every row beneath it."""
    return [row, *(r for child in row["children"] for r in _rows(child))]


def ask(door: Doorway, screen: str, given: dict[str, Any] | None = None) -> dict[str, Any]:
    """An answer, as the app reads it."""
    found: dict[str, Any] = door.answer(screen, given or {})
    return found


def doorway(world: World, viewer: str) -> Doorway:
    return Doorway(world.settings, world.bookkeeper, viewer)


PERIODS: list[dict[str, Any]] = [
    *STATEMENT_PERIODS,
    {"from": "2026-01-01", "to": "2026-12-31"},
    {"from": "2026-08-01", "to": "2026-09-30"},
    {"from": "2026-09-02", "to": "2026-09-02"},
    {"from": "2026-09-01", "to": "2026-09-01"},
    {"from": "2026-05-01", "to": "2026-08-31"},
    {"from": "2025-01-01", "to": "2025-12-31"},
    {"from": "2024-01-01", "to": "2024-12-31"},
]
"""Every way the crawl narrows a statement: the doorway crawl's, a whole year, days that start
or end on a carried account's cut-over, a stretch before any history, and earlier years."""


def asked(
    door: Doorway, periods: list[dict[str, Any]] = PERIODS
) -> list[tuple[str, dict[str, Any]]]:
    """Every screen with figures: Overview, Holdings, the page of every account the viewer
    may see, and every statement every way `periods` narrows one."""
    found: list[tuple[str, dict[str, Any]]] = [("overview", {}), ("holdings", {})]
    accounts = ask(door, "accounts")
    found += [("account", {"id": a["id"]}) for g in accounts["groups"] for a in g["accounts"]]
    for period in periods:
        for valuation in ("market", "cost"):
            found += [
                ("statement_summary", {**period, "valuation": valuation}),
                ("balance_sheet", {**period, "valuation": valuation}),
            ]
        found += [
            ("income_statement", {**period, "columns": c}) for c in ("month", "quarter", "year")
        ]
    found += [("year_by_year", {"valuation": v}) for v in ("market", "cost")]
    return found


def walk(door: Doorway, periods: list[dict[str, Any]] = PERIODS) -> Crawl:
    crawl = Crawl(door)
    counted = sum(crawl.crawl(screen, given) for screen, given in asked(door, periods))
    assert counted > 0
    return crawl


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_every_figure_leads_to_exactly_what_makes_it_up(
    world: World, scenario: str, viewer: str
) -> None:
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)
    walk(doorway(world, viewer))


SIBLINGS = """
2026-01-01 open Expenses:Food
2026-01-01 open Expenses:FoodTruck
2026-10-06 * "Payee Corner Grocer" ""
  Assets:Zq:AverySolo  -30.00 USD
  Expenses:Food
2026-10-07 * "Payee Taco Van" ""
  Assets:Zq:AverySolo  -12.00 USD
  Expenses:FoodTruck
"""
"""Two categories whose names share a beginning, which a branch must never take in together."""


def _siblings(tmp_path: Path, clock: FakeClock, request: pytest.FixtureRequest) -> list[Doorway]:
    world: World = request.getfixturevalue("world")
    with world.ledger.open("a") as ledger:
        ledger.write(SIBLINGS)
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure
    return [doorway(world, viewer) for viewer in household.USERNAMES]


def _carried(kind: str) -> Callable[[Path, FakeClock, pytest.FixtureRequest], list[Doorway]]:
    def build_it(
        tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest
    ) -> list[Doorway]:
        from tests.native.test_carried import door
        from tests.test_carrying import CHECKING, CHECKING_HELD, EARLY, build

        if kind == "early":
            h = build(tmp_path, clock, match=("chk",), base=EARLY, claims=(CHECKING,))
            h.fresh.plaid.report(h.item, "chk", CHECKING_HELD + Decimal("50.00"))
        else:
            h = build(tmp_path, clock)
            if kind == "differing":
                h.fresh.plaid.report(h.item, "chk", CHECKING_HELD - Decimal("8.00"))
        h.sync()
        return [door(h, viewer) for viewer in ("avery", "blake")]

    return build_it


def _based(tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest) -> list[Doorway]:
    from tests.test_by_hand import based_on

    fresh = based_on(tmp_path, clock, "")
    return [Doorway(fresh.settings, fresh.bookkeeper, v) for v in ("avery", "blake")]


def _wallet(tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest) -> list[Doorway]:
    """A wallet kept by hand, counted twice with a difference between, and an entry made by
    hand split across two categories."""
    from tests.test_by_hand import CASH

    fresh = first_day(tmp_path, clock)
    conn = fresh.connect()
    try:
        from hearth import accounts

        accounts.name_account(
            conn,
            ledger_account=CASH,
            name="Cash",
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[fresh.member_ids["avery"], fresh.member_ids["blake"]],
            by=fresh.member_ids["avery"],
            now=clock(),
        )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    count(fresh, "avery", date(2026, 9, 30), "100.00")
    with Desk(fresh, "avery") as desk:
        desk.enter(
            CASH,
            day=date(2026, 10, 1),
            number=Decimal("-6.50"),
            currency="USD",
            category=None,
            parts=[
                Part("Expenses:Zq:Coffee", Decimal("-2.50"), "USD"),
                Part("Expenses:Zq:Cake", None, "USD"),
            ],
            words=None,
        )
    count(fresh, "avery", date(2026, 10, 3), "90.00")
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
    return [Doorway(fresh.settings, fresh.bookkeeper, v) for v in ("avery", "blake")]


def _sample(tmp_path: Path, _clock: FakeClock, _request: pytest.FixtureRequest) -> list[Doorway]:
    """The sample household the app opens: two years of history, so a period set against the
    same days a year before has rows on both sides, and prices that move every day."""
    from tests.native.test_statements import sample

    settings, keeper = sample(tmp_path)
    return [Doorway(settings, keeper, v) for v in ("avery", "blake")]


FINER = "Assets:Avery:Zq:Checking"


def _finer(tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest) -> list[Doorway]:
    """A bank that writes interest finer than the cent: its account holds 2491.995, which its
    page and every sum of its rows say exactly, and Overview and the statements say as
    2492.00, to the cent (``hearth.amounts``)."""
    from hearth.plaid.fake import FakeAccount, FakeInstitution, FakeTransaction
    from tests.firstday import until_booked

    bank = FakeInstitution(
        "ins_zq_finer",
        "Zq Finer Bank",
        (
            FakeAccount(
                "chk",
                "Checking",
                "2468",
                "depository",
                "checking",
                Decimal("2491.995"),
                transactions=(
                    FakeTransaction(
                        "Interest", Decimal("-1.005"), date(2026, 9, 30), "INCOME_INTEREST_EARNED"
                    ),
                    FakeTransaction(
                        "Interest", Decimal("-2.0025"), date(2026, 10, 1), "INCOME_INTEREST_EARNED"
                    ),
                    FakeTransaction("Zq Grocer", Decimal("40.0025"), date(2026, 10, 2)),
                    FakeTransaction("Zq Pay", Decimal("-1200"), date(2026, 10, 5)),
                ),
            ),
        ),
    )
    fresh = first_day(tmp_path, clock, institutions=(bank,))
    fresh.link("avery", bank.id)
    fresh.map(fresh.signed_in("avery"), {"2468": FINER})
    until_booked(fresh, FINER)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    overview = ask(door, "overview")
    assert overview["net_worth"]["value"] == "2492.00", overview["net_worth"]
    account = next(a for g in ask(door, "accounts")["groups"] for a in g["accounts"])
    assert Decimal(account["balance"]["value"]) == Decimal("2491.995"), account
    return [door]


HALF_CENTS = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Broker
2026-01-01 open Assets:Avery:Zq:Checking USD
2026-01-01 open Equity:Zq:Opening
2026-01-01 open Income:Zq:Interest
2026-01-02 * "Zq Opening" "One share it held"
  Assets:Avery:Zq:Broker  1 ZQCT {10.005 USD}
  Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Another it held"
  Assets:Avery:Zq:Broker  1 ZQCU {10.014 USD}
  Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Cash"
  Assets:Avery:Zq:Checking  100.00 USD
  Equity:Zq:Opening
2026-09-10 * "Zq Broker" "One more share"
  Assets:Avery:Zq:Broker  1 ZQCT {20.005 USD}
  Assets:Avery:Zq:Checking  -20.005 USD
2026-09-15 * "Zq Bank" "Interest"
  Assets:Avery:Zq:Checking  0.005 USD
  Income:Zq:Interest
2026-10-15 * "Zq Bank" "Interest"
  Assets:Avery:Zq:Checking  0.005 USD
  Income:Zq:Interest
2026-10-01 price ZQCT 25.0025 USD
2026-10-01 price ZQCU 10.014 USD
"""
"""A brokerage holding two securities whose lots cost fractions of a cent, the checking account
that paid for one, and interest of half a cent in each of two months, so that every total made
as the rounded exact sum is a cent off the sum of what is written under it. On 2026-10-15
Checking holds 80.005, written 80.00. At cost the brokerage's lots are 30.010 and 10.014,
written 30.01 and 10.01, so assets are 120.02 as written where 120.029 would round to 120.03.
At market value its holdings are worth 50.005 and 10.014, written 50.00 and 10.01: the
brokerage is 60.01 where 60.019 would round to 60.02, and net worth 140.01 where 140.024 would
round to 140.02. The interest, 0.005 in each month, is 0.00 in each column and in its total,
where 0.010 would round to 0.01."""


def _half_cents(tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest) -> list[Doorway]:
    from hearth.accounts import claim

    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(HALF_CENTS)
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        for name in ("Assets:Avery:Zq:Broker", "Assets:Avery:Zq:Checking"):
            claim(
                conn,
                ledger_account=name,
                name=f"Avery {name.rsplit(':', 1)[1]}",
                owners=[fresh.member_ids["avery"]],
                now=clock(),
            )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None
    return [Doorway(fresh.settings, fresh.bookkeeper, v) for v in ("avery", "blake")]


HOUSEHOLDS: dict[str, Callable[[Path, FakeClock, pytest.FixtureRequest], list[Doorway]]] = {
    "siblings": _siblings,
    "carried": _carried("plain"),
    "carried, differing from its bank": _carried("differing"),
    "carried, its base far before its bank": _carried("early"),
    "an imported ledger with accounts kept by hand": _based,
    "a wallet counted twice": _wallet,
    "the sample": _sample,
    "a bank writing finer than the cent": _finer,
    "a brokerage whose lots cost half cents": _half_cents,
}
"""Households beside the crawl's own, each a shape a figure's lead must hold in."""

SAMPLE_PERIODS: list[dict[str, Any]] = [
    {},
    {"from": "2025-01-01", "to": "2025-12-31"},
    {"from": "2026-01-01", "to": "2026-09-30"},
    {"from": "2025-12-31", "to": "2025-12-31"},
]


@pytest.mark.parametrize("valuation", ["market", "cost"])
def test_writing_leaves_moves_only_the_rounding_line_and_by_no_more_than_they_can(
    tmp_path: Path, clock: FakeClock, request: pytest.FixtureRequest, valuation: str
) -> None:
    """In the brokerage of half cents, its leaves written to the cent leave something over
    why net worth changed: it is in the rounding line, at most half a cent for each leaf the
    figures are written of, and nothing is a difference, which says only what the exact
    books leave unexplained (``docs/reports.md``, "Rounding")."""
    (door, _) = _half_cents(tmp_path, clock, request)
    period = {"from": "2026-01-01", "to": "2026-10-15", "valuation": valuation}
    why = ask(door, "statement_summary", period)["why"]
    assert Decimal(why["difference"]) == 0, why
    rounding = next(
        (Decimal(o["amount"]) for o in why["others"] if o["key"] == "rounding"), Decimal(0)
    )
    # Its leaves: three holdings at the start and three at the end, and each line's account.
    leaves = 6 + len(why["others"]) + 3
    assert abs(rounding) <= Decimal("0.005") * leaves, (rounding, why)
    parts = [Decimal(why[k] or 0) for k in ("start", "first_valued", "saved", "investment_income")]
    parts += [Decimal(why["market"] or 0), *(Decimal(o["amount"]) for o in why["others"])]
    assert sum(parts, Decimal(0)) == Decimal(why["end"]), why


@pytest.mark.parametrize("name", HOUSEHOLDS)
def test_every_figure_leads_to_exactly_what_makes_it_up_in_every_household(
    tmp_path: Path, clock: FakeClock, request: pytest.FixtureRequest, name: str
) -> None:
    periods = SAMPLE_PERIODS if name == "the sample" else PERIODS
    for door in HOUSEHOLDS[name](tmp_path / "household", clock, request):
        walk(door, periods)


def test_not_yet_names_exactly_the_figures_that_lead_nowhere(
    tmp_path: Path, clock: FakeClock, world: World, request: pytest.FixtureRequest
) -> None:
    """Every pattern on `NOT_YET` is met by a figure that leads nowhere, in some household;
    and no figure that leads anywhere is on it (`Crawl.follow`)."""
    met: set[tuple[str, str]] = set()
    for scenario in ("defaults", "everyone shares everything"):
        choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
        choices.update(SCENARIOS[scenario])
        for username, shared in choices.items():
            world.choose(username, shared)
        for viewer in household.USERNAMES:
            met |= walk(doorway(world, viewer)).met
    for door in _carried("differing")(tmp_path / "carried", clock, request):
        met |= walk(door).met
    for door in _sample(tmp_path / "sample", clock, request):
        met |= walk(door, SAMPLE_PERIODS).met
    unmet = set(NOT_YET) - met - UNMET
    assert not unmet, "\n".join(map(str, sorted(unmet)))
    assert not UNMET & met, "met now: take it off UNMET"


UNMET = frozenset(
    ("overview", f"/review/{at}")
    for at in ("not_spending", "tax_unreviewed", "unplaced_income/rows", "unplaced_income/moved")
)
"""Entries of `NOT_YET` no household here meets: this month's rows on the viewer's own desk
that are tax, not spending, or income nothing has placed. Part 3b leads them all, with a
household that has such rows."""


TOLD_APART = (
    "everyone shares transactions but not balances",
    "everyone shares balances but not transactions",
    "blake shares detail but no totals",
    "defaults",
)
"""Where a balance and the rows that make it up are shared apart, so a lead could tell which."""


def kind(lead: dict[str, Any] | None) -> str | None:
    if lead is None:
        return None
    reason = lead.get("why")
    if reason is not None:
        return str(reason)
    return next(k for k in ("rows", "parts", "sheet", "of") if k in lead)


@pytest.mark.parametrize("scenario", TOLD_APART)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_what_a_figure_leads_to_says_nothing_its_page_does_not(
    world: World, scenario: str, viewer: str
) -> None:
    """Whether a figure leads to rows, to its parts, or to a total shared without them follows
    from what its own page already says, so a lead never tells that a part of the household
    exists, or has rows, where the page keeps that back."""
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)
    door = doorway(world, viewer)
    ids = {a["id"] for g in ask(door, "accounts")["groups"] for a in g["accounts"]}
    for identity in world.account_ids.values():
        page = ask(door, "account", {"id": identity})
        if page["state"] != "ready":
            continue
        told = page["account"]["transactions"]
        for figure in figures(page):
            found = kind(figure.lead)
            # A balance whose rows the page says are not shared is a shared total; one whose
            # rows it shows leads to them, or to what prices make it.
            if found == "shared_total":
                assert not told, (scenario, viewer, figure.at)
            if found in {"rows", "parts"}:
                assert told, (scenario, viewer, figure.at)
            for named in (figure.lead or {}).get("parts", {}).get("accounts", []):
                assert named in ids, (scenario, viewer, figure.at)
    worth = ask(door, "overview")["net_worth"]
    found = kind(worth["leads"]["value"])
    statements = set(ask(door, "statement_summary")["scope"]["parts"])
    others = {p["name"] for p in worth["parts"] if not p["yours"] and not p["joint"]}
    if not worth["is_known"]:
        assert found == "not_known", (scenario, viewer)
    elif found == "sheet":
        # Every part it adds up is one the viewer's statements already say they read in full.
        assert others <= statements, (scenario, viewer)
        assert not worth["without"], (scenario, viewer)
    else:
        assert found == "shared_total", (scenario, viewer)
        assert worth["without"] or others - statements, (scenario, viewer)


def split_across_two_categories(world: World) -> None:
    """Casey splits Casey's own row between two expense categories, as Casey's desk records
    it, so a line of both is the whole row and a row of either is its own part."""
    conn = world.connect()
    try:
        RulingStore(conn).record(
            member_id=world.member_ids["casey"],
            scope=Scope.ROW,
            group=None,
            action=Action.SPLIT,
            account=None,
            note=None,
            rows={"casey-row-1": None},
            says={
                "casey-row-1": says(
                    "Assets:Zq:CaseyChecking", household.OCT, Decimal("-23.45"), "USD"
                )
            },
            at=household.NOW,
            parts=(
                Part(household.AMENDED_PART, Decimal("-20.00"), "USD"),
                Part("Expenses:Cormorants", None, "USD"),
            ),
            words={},
        )
    finally:
        conn.close()
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure


def caught(world: World, viewer: str, screens: list[tuple[str, dict[str, Any]]]) -> bool:
    """Whether the crawl finds a figure its lead does not add up to, on any of `screens`."""
    crawl = Crawl(doorway(world, viewer))
    try:
        for screen, given in screens:
            crawl.crawl(screen, given)
    except AssertionError:
        return True
    return False


STATEMENTS_ASKED = [
    ("statement_summary", {"from": "2026-10-01", "to": "2026-10-15"}),
    ("income_statement", {"from": "2026-10-01", "to": "2026-10-15"}),
]


def test_what_a_line_was_a_year_before_leads_over_those_days(world: World) -> None:
    """No household here holds a whole year before its statements, so no figure is ever set
    against one that the crawl could add up; each line's earlier figure still leads to the rows
    of the same days a year before, and its figure now to the period's."""
    from hearth.disclosure.statements import Line
    from hearth.native import leads
    from hearth.native.statements import _Lines
    from hearth.reports.statements import Tone

    line = Line("pay", "Pay", Decimal(10), Decimal(8), Tone.QUIET, ("Income:Wages",))
    found: dict[str, Any] = _Lines(leads.Asks(), ("lines",), (line,)).figures(0)
    assert "days" not in found["now"]
    assert found["before"]["days"] == "against"
    assert found["now"]["rows"] == found["before"]["rows"]


def test_a_journal_narrowed_both_ways_keeps_and_sums_by_one_rule(world: World) -> None:
    """Narrowed to categories and to a category at once, an entry is kept, and its part
    summed, only for a side that is in both: of Casey's row split between tapestries and
    cormorants, asked for both with the branch of tapestries, the tapestries alone; asked
    for tapestries with the branch of cormorants, nothing."""
    split_across_two_categories(world)
    door = doorway(world, "casey")
    both = [household.AMENDED_PART, "Expenses:Cormorants"]
    days = {"from": "2026-10-01", "to": "2026-10-15"}
    asked = {**days, "categories": both, "category": household.AMENDED_PART}
    one = ask(door, "transactions", asked)
    assert (one["total"], one["sum"]) == (1, "-20.00")
    assert [e["part"] for e in one["entries"]] == ["-20.00"]
    none = ask(
        door,
        "transactions",
        {**days, "categories": [household.AMENDED_PART], "category": "Expenses:Cormorants"},
    )
    # A sum of no rows is nothing, written to the cent as every amount is (``amounts``).
    assert (none["total"], none["sum"]) == (0, "0.00")


def test_the_crawl_holds_a_split_to_both_its_parts(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A split's parts each lead to their own share of the row; a journal that told only the
    first would not add up to the line that holds both."""
    split_across_two_categories(world)
    assert not caught(world, "casey", STATEMENTS_ASKED)

    def first_only(entry: Entry, narrowed: Filter) -> Entry:
        wanted = [s for s in entry.sides if journal._wanted(s.category, narrowed)]
        if not journal._by_part(narrowed):
            return entry
        return replace(entry, part=-(wanted[0].amount if wanted else Decimal(0)))

    monkeypatch.setattr(journal, "_part", first_only)
    assert caught(world, "casey", STATEMENTS_ASKED)


def test_the_crawl_holds_a_figure_to_every_row_it_counts(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A figure that counts a row its journal does not show, as a pending row would be, does
    not add up to the rows it leads to."""
    assert not caught(world, "casey", STATEMENTS_ASKED)
    shows = journal._shows

    def without_one(entry: Entry, show: Show) -> bool:
        return "Shrike" not in entry.payee and shows(entry, show)

    monkeypatch.setattr(journal, "_shows", without_one)
    assert caught(world, "casey", STATEMENTS_ASKED)


def test_the_crawl_holds_a_balance_to_its_opening(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A balance is its account's opening and its rows since; an opening left out does not add
    up to it."""
    pages = [("account", {"id": i}) for i in world.account_ids.values()]
    assert not caught(world, "avery", pages)
    real = journal.opening

    def from_nothing(h: Any, account: Any) -> Opening | None:
        found = real(h, account)
        return None if found is None else replace(found, value=Decimal(0))

    monkeypatch.setattr("hearth.disclosure.balances.opening", from_nothing)
    assert caught(world, "avery", pages)


def test_a_counted_accounts_balance_leads_to_its_rows_and_its_counts_difference(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """An account kept by hand opens at its first count, and a later count the books disagree
    with is a row of its journal (`review.hand`): its balance is that opening and its rows,
    the difference among them, and every figure of every screen still leads to what makes it
    up for both its owners."""
    count(wallet, "avery", date(2026, 9, 1), "100.00")
    enter(wallet, "avery", date(2026, 9, 15), "-6.50")
    count(wallet, "avery", DAY, "80.00")
    wallet.bookkeeper.recompute(wait=True)
    assert wallet.bookkeeper.status.failure is None, wallet.bookkeeper.status.failure
    period = {"from": "2026-09-01", "to": DAY.isoformat()}
    for viewer in ("avery", "blake"):
        door = Doorway(wallet.settings, wallet.bookkeeper, viewer)
        crawl = Crawl(door)
        (identity,) = crawl.ids
        page = ask(door, "account", {"id": identity})
        balance = page["account"]["balance"]
        assert (balance["value"], page["opening"]["value"]) == ("80.00", "100.00"), page
        assert "parts" in balance["leads"]["value"], balance["leads"]
        rows = crawl.journal({"account": identity, "from": "2026-09-01"})
        moved = sorted(Decimal(e["amount"]) for e in rows if e["kind"] == "transaction")
        assert moved == [Decimal("-13.50"), Decimal("-6.50")], rows
        for screen, given in [
            ("account", {"id": identity}),
            ("overview", {}),
            ("holdings", {}),
            ("statement_summary", period),
            ("income_statement", period),
            ("balance_sheet", period),
            ("year_by_year", {}),
        ]:
            crawl.crawl(screen, given)


JOURNALS: list[dict[str, Any]] = [
    {"from": "2000-01-01", "limit": 200},
    {"from": "2000-01-01", "limit": 200, "show": "unreviewed"},
    {"from": "2000-01-01", "limit": 200, "within": "statements"},
]
"""Every journal a carried account's difference with its bank could be a row of."""


def carried(tmp_path: Path, clock: FakeClock, *, off: str, shared: frozenset[Any]) -> Any:
    """Avery's carried checking, its bank `off` from its base, Avery sharing `shared`."""
    from datetime import UTC, datetime

    from hearth import sharing
    from tests.test_carrying import CHECKING_HELD, build

    h = build(tmp_path, clock)
    if off != "0":
        h.fresh.plaid.report(h.item, "chk", CHECKING_HELD + Decimal(off))
    h.sync()
    conn = h.fresh.connect()
    try:
        for facet in Facet:
            sharing.choose(
                conn,
                h.fresh.member_ids["avery"],
                facet,
                shared=facet in shared,
                now=datetime(2026, 10, 15, tzinfo=UTC),
            )
    finally:
        conn.close()
    h.books()
    return h


def test_a_difference_with_the_bank_is_told_only_with_the_balance(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery shares the carried checking's transactions but not its balance: Blake's journals,
    every count and sum of them, and his statements answer exactly as they would were the
    bank and the base agreed, so nothing tells him that it disagrees, by how much, or when."""
    from tests.native.test_carried import door

    shared = DEFAULT_SHARED | {Facet.TRANSACTIONS}
    differing = carried(tmp_path / "differing", clock, off="-8.00", shared=shared)
    agreed = carried(tmp_path / "agreed", clock, off="0", shared=shared)

    def without_ids(found: Any) -> Any:
        # Each household names its accounts by ids of its own.
        if isinstance(found, list):
            return [without_ids(f) for f in found]
        if isinstance(found, dict):
            return {k: without_ids(v) for k, v in found.items() if k not in {"id", "computed_at"}}
        return found

    for given in JOURNALS:
        told = [
            without_ids(door(h, "blake").answer("transactions", given)) for h in (differing, agreed)
        ]
        assert told[0] == told[1], given
    for screen in ("statement_summary", "income_statement"):
        told = [without_ids(door(h, "blake").answer(screen, {})) for h in (differing, agreed)]
        assert told[0] == told[1], screen
    # Avery, who may see the balance, is told it, once, as a row of the journal.
    rows = ask(door(differing, "avery"), "transactions", JOURNALS[1])["entries"]
    (difference,) = [e for e in rows if e["waiting"] == "difference" and e["date"] == "2026-09-02"]
    assert (difference["payee"], difference["narration"], difference["amount"]) == (
        "Difference with the bank",
        "",
        "-8.00",
    )


def test_no_journal_row_names_the_bank(tmp_path: Path, clock: FakeClock) -> None:
    """Which bank a connection is with is its member's alone: no row of any journal, of the
    member or anyone else, says its name, a carried account's difference with it among them."""
    from tests.native.test_carried import door
    from tests.test_carrying import BANK

    h = carried(tmp_path, clock, off="-8.00", shared=frozenset(Facet))
    for viewer in ("avery", "blake"):
        for given in JOURNALS:
            for entry in ask(door(h, viewer), "transactions", given)["entries"]:
                said = f"{entry['payee']} {entry['narration']}"
                assert BANK.name not in said, (viewer, given, said)


def test_the_rows_of_a_first_counts_day_run_from_what_it_found(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """Counted at 100.00 at the end of 30 September, with 6.50 spent that day: whatever order
    the day's entries are in, the running balance starts from 106.50 that morning, and the
    day's row leaves it at the count."""
    enter(wallet, "avery", date(2026, 9, 30), "-6.50")
    count(wallet, "avery", date(2026, 9, 30), "100.00")
    wallet.bookkeeper.recompute(wait=True)
    door = Doorway(wallet.settings, wallet.bookkeeper, "avery")
    (identity,) = Crawl(door).ids
    page = ask(door, "account", {"id": identity})
    assert (page["opening"]["day"], page["opening"]["value"]) == ("2026-09-30", "106.50")
    rows = ask(door, "transactions", {"account": identity, "from": "2026-09-01"})["entries"]
    (spent,) = [e for e in rows if e["kind"] == "transaction"]
    assert (spent["amount"], spent["balance"]) == ("-6.50", "100.00")


class Recording:
    """A doorway that keeps every answer it gives, as the crawl asks for them."""

    def __init__(self, door: Doorway) -> None:
        self.door = door
        self.answers: list[dict[str, Any]] = []

    def answer(self, ask: str, given: dict[str, Any] | None = None) -> dict[str, Any]:
        found = self.door.answer(ask, given)
        self.answers.append(found)
        return found


@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_no_lead_ask_or_answer_a_crawl_follows_tells_a_number_of_a_sequence(
    world: World, viewer: str
) -> None:
    """Every figure followed to what makes it up, after members decided, changed and left rows
    with every ruling and leave numbered far beyond any count: no answer the crawl met, no
    lead, no `asks` it followed, holds one of their numbers (``hearth.told``)."""
    from tests.native.leaving import add_joint_row, leave_it
    from tests.sequences import FIRST_RULING, number_from, told_bare

    number_from(world)
    add_joint_row(world)
    leave_it(world)
    casey = Doorway(world.settings, world.bookkeeper, "casey")
    rows: list[dict[str, Any]] = ask(casey, "review", {"elsewhere": True})["rows"]
    for row in rows:
        casey.act("book", {"row": row["id"], "says": row["says"], "category": "Expenses:Gifts"})
    conn = world.connect()
    try:
        assert RulingStore(conn).newest() > FIRST_RULING, "nothing was decided to tell"
    finally:
        conn.close()
    world.recompute()
    recording = Recording(doorway(world, viewer))

    walk(recording)  # type: ignore[arg-type]

    met = json.dumps(recording.answers)
    assert '"leads"' in met, "the crawl met no lead"
    assert '"asks"' in met, "the crawl followed no ask"
    assert told_bare(world, recording.answers) == []
