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
  viewer may see no transactions of; what why net worth changed says openings brought in,
  `opened`, is what crossed the statement's edges as no row, worked out from the books'
  entries alone (`crossed_unseen`).

A figure with no lead fails.
"""

import importlib
import json
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from beancount.core.data import Posting, Transaction
from beancount.core.position import Cost

from hearth import amounts, db, members
from hearth.accounts import claim
from hearth.books import Books, kept_in
from hearth.disclosure import Disclosure, Filter, statements
from hearth.disclosure.journal import Entry, Opening, Show, Within
from hearth.native.doorway import SCREENS, Doorway
from hearth.reports.common import is_balance_sheet
from hearth.review.ids import says
from hearth.review.rulings import Action, Part, RulingStore, Scope
from hearth.sharing import DEFAULT_SHARED, Facet
from tests import household
from tests.conftest import FakeClock, World
from tests.firstday import FirstDay, first_day
from tests.native.test_doorway import STATEMENT_PERIODS
from tests.native.untold import untold
from tests.test_base_entries import Desk
from tests.test_by_hand import DAY, count, enter, wallet  # noqa: F401
from tests.test_privacy_boundary import SCENARIOS

journal = importlib.import_module("hearth.disclosure.journal")
"""The journal's module, which `hearth.disclosure`'s `journal` view shadows by name."""

FIGURE = re.compile(r"-?\d+(\.\d+)?")
"""A figure as the doorway writes one: money, units, a price or a rate, as a decimal string."""

NOT_FIGURES = frozenset({"id", "mask", "key", "name", "label", "symbol", "ticker"})
"""Keys whose values are never figures, however they read."""

ROWS = frozenset({"latest"})
"""Keys whose values are rows of the journal, as the journal tells them, not figures: each says
where it opens, which the crawl asks and finds the very same row at (`Crawl.crawl`)."""

COUNTS = frozenset({"rows", "waiting", "unplaced"})
"""Keys whose whole numbers count rows, and so are figures too: `waiting` but where it counts
accounts not known yet (`NOT_COUNTS`)."""

NOT_COUNTS = re.compile(
    r"(/accounts/\d+)?/totals/waiting|/held/totals/waiting"
    r"|/not_counted/\d+/left_out/\d+/rows|/sections/\d+/moved/left_out/\d+/rows"
    r"|.*/unplaced_left_out/\d+/rows"
)
"""Where `waiting` counts a brokerage's accounts not known yet, which no row makes up; and
where `rows` counts what a sum of rows leaves out in a currency nothing converts, which is the
`left_out` of the journal the sum leads to (`Crawl.crawl`), no figure of its own."""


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
        if key == "leads" or key in NOT_FIGURES or key in ROWS:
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


HOUSEHOLD_FIGURES = frozenset(
    {
        "overview",
        "holdings",
        "statement_summary",
        "income_statement",
        "balance_sheet",
        "year_by_year",
        "spending",
        "categories",
    }
)
"""Screens every figure of money on which is a household figure, to its currency's places
(``amounts.money``); everywhere else money is a row, or a sum of rows listed, written
exactly (``amounts.written``)."""


SUMS_OF_ROWS = {
    "spending": (re.compile(r"/not_counted/2/amount"),),
    "categories": (re.compile(r"/sections/\d+/moved/amount"),),
}
"""Figures on a screen of household figures that are no household figure but a sum of rows
the viewer sees listed, written exactly (``amounts.written``): what moved between accounts,
which no statement line is, so no leaf either."""


def rounded(screen: str, figure: Figure) -> bool:
    """Whether `figure` is a household figure: on a screen of `HOUSEHOLD_FIGURES`, or what an
    account holds at prices on its own page. Never units of a security, which are a quantity,
    not money, written exactly wherever they are (`doorway._quantity`)."""
    if figure.at.endswith("/units"):
        return False
    if any(at.fullmatch(figure.at) for at in SUMS_OF_ROWS.get(screen, ())):
        # A sum of rows the viewer sees listed, on a screen of household figures: exactly
        # what its rows add up to, never cut to the cent, however few leaves it has.
        return False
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


def gained(screen: str, totals: dict[str, Any]) -> None:
    """Holdings' gain is their value less their cost as each total is written, wherever every
    holding has both: a gain made of exact gains, rounded, is a cent off it."""
    if totals["gain"] is None or totals["value"] is None or totals["cost"] is None:
        return
    if totals["unpriced"] or totals["uncosted"] or totals["ungained"]:
        return
    found = Decimal(totals["value"]) - Decimal(totals["cost"])
    assert Decimal(totals["gain"]) == found, (screen, totals)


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
        gained(screen, held)
    if screen == "holdings":
        # The classes of asset add up to the holdings' value exactly.
        allocation = answer["allocation"]
        classes = sum((Decimal(c["value"]) for c in allocation["classes"]), Decimal(0))
        assert classes == Decimal(allocation["total"]), (screen, allocation)
        assert allocation["total"] == answer["totals"]["value"], (screen, allocation)
        gained(screen, answer["totals"])
        for account in answer["accounts"]:
            gained(screen, account["totals"])
    if screen == "accounts":
        values = [
            amounts.money(Decimal(a["balance"]["value"]), "USD")
            for g in answer["groups"]
            for a in g["accounts"]
            if a["balance"] and a["balance"]["value"] is not None
        ]
        total = answer["total"]
        if total["counted"] == len(values) and values:
            # The headline is the balances listed, each a leaf written to the cent, added up.
            assert Decimal(total["value"]) == sum(values, Decimal(0)), (screen, total)
        for group in answer["groups"]:
            balances = {a["id"]: a["balance"] for a in group["accounts"]}

            def beneath(node: dict[str, Any]) -> list[str]:
                own = [node["account"]] if node.get("account") else []
                return own + [a for child in node["children"] for a in beneath(child)]

            def written(ids: list[str], balances: dict[str, Any] = balances) -> Decimal:
                # Each account's balance a leaf, written to the cent, then summed as written.
                return sum(
                    (amounts.money(Decimal(balances[i]["value"]), "USD") for i in ids), Decimal(0)
                )

            if group["total"] is not None:
                ids = list(balances)
                assert Decimal(group["total"]["value"]) == written(ids), (screen, group["name"])

            def walk_tree(node: dict[str, Any]) -> None:
                if node["total"] is not None:
                    total = Decimal(node["total"]["value"])
                    assert total == written(beneath(node)), (screen, node["name"])
                for child in node["children"]:
                    walk_tree(child)

            for node in group["tree"]:
                walk_tree(node)
    if screen == "overview" and answer["net_worth"]["made_of"] is not None:
        made = answer["net_worth"]["made_of"]
        parts = [Decimal(g["value"]) for g in made["groups"] + made["shared"]]
        assert sum(parts, Decimal(0)) == Decimal(made["total"]), (screen, made)
        assert made["total"] == answer["net_worth"]["value"], (screen, made)
    if screen == "spending":
        spent = sum((Decimal(c["amount"]) for c in answer["categories"]), Decimal(0))
        assert spent == Decimal(answer["spending"]), (screen, spent)
        last = answer["columns"][-1]
        assert (last["from"], last["to"]) == (answer["period"]["from"], answer["period"]["to"])
        assert last["spending"] == answer["spending"], (screen, last)
        for i, column in enumerate(answer["columns"]):
            each = sum((Decimal(c["months"][i]) for c in answer["categories"]), Decimal(0))
            assert each == Decimal(column["spending"]), (screen, column["month"])
        for category in answer["categories"]:
            assert category["months"][-1] == category["amount"], (screen, category["name"])
        # The usual month is its categories' usual months as written, added up: each the
        # leaf, never the mean of the months' totals rounded again.
        usual_summed(answer["usual"]["month"], answer["categories"], screen, "usual")
        footed_groups(screen, answer)
        by_day_footed(answer)
        # What `SUMS_OF_ROWS` holds exact is where it says.
        assert answer["not_counted"][2]["key"] == "moved", (screen, answer["not_counted"])
    if screen == "categories":
        footed_categories(answer)
    if screen == "income_statement":
        footed_statement_groups(answer)

        def walk(node: dict[str, Any]) -> None:
            cells = [Decimal(c) for c in node["cells"]]
            assert sum(cells, Decimal(0)) == Decimal(node["total"]), (screen, node["name"])
            if node["usual"] is not None:
                # A row's usual month is its own account's and its children's, added up.
                beneath = [c["usual"] for c in node["children"]] + [node["own_usual"]]
                found = sum((Decimal(u) for u in beneath if u is not None), Decimal(0))
                assert found == Decimal(node["usual"]), (screen, node["name"])
            for child in node["children"]:
                walk(child)

        walk(answer["income"])
        walk(answer["expenses"])
        net = answer["net"]
        assert sum((Decimal(c) for c in net["cells"]), Decimal(0)) == Decimal(net["total"])
        for row in answer.get("totals", []):
            cells = [Decimal(c) for c in row["cells"]]
            assert sum(cells, Decimal(0)) == Decimal(row["total"]), (screen, row["key"])


def footed_groups(screen: str, answer: dict[str, Any]) -> None:
    """Spending's groups hold every category of it once, and each group's money, months and
    usual month are its categories' as written, added up, so they add up to spending."""
    listed = {c["name"]: c for c in answer["categories"]}
    grouped = [name for g in answer["groups"] for name in g["categories"]]
    assert sorted(grouped) == sorted(listed), (screen, grouped)
    total = Decimal(0)
    for group in answer["groups"]:
        each = [listed[name] for name in group["categories"]]
        amount = sum((Decimal(c["amount"]) for c in each), Decimal(0))
        assert Decimal(group["amount"]) == amount, (screen, group["name"])
        for i, month in enumerate(group["months"]):
            found = sum((Decimal(c["months"][i]) for c in each), Decimal(0))
            assert Decimal(month) == found, (screen, group["name"], i)
        usual_summed(group["usual"], each, screen, group["name"])
        total += amount
    assert total == Decimal(answer["spending"]), (screen, total)


def footed_statement_groups(answer: dict[str, Any]) -> None:
    """The income statement's groups hold every category it books to once, each group's
    total its cells added up; and spending's groups add up to its spending total, column by
    column, each a sum of the same leaves."""
    screen = "income_statement"
    spending = next(t for t in answer["totals"] if t["key"] == "spending")
    columns = len(answer["columns"])
    sums = [Decimal(0)] * columns
    seen: list[str] = []
    for group in answer["groups"]:
        cells = [Decimal(c) for c in group["cells"]]
        assert len(cells) == columns, (screen, group["name"])
        assert sum(cells, Decimal(0)) == Decimal(group["total"]), (screen, group["name"])
        seen += group["categories"]
        if group["section"] == "spending":
            sums = [a + b for a, b in zip(sums, cells, strict=True)]
    assert len(seen) == len(set(seen)), (screen, seen)
    assert set(spending["categories"]) <= set(seen), (screen, spending["categories"])
    assert sums == [Decimal(c) for c in spending["cells"]], (screen, sums)


def by_day_footed(answer: dict[str, Any]) -> None:
    """The usual month by this day is its categories' usual months by this day as written,
    added up, each the mean of what its column tells it came to through the day; so it is
    never more than the usual month while no category came to more through the day than in
    its whole month, and is the usual month itself on the month's last day, when every usual
    month's rows have fallen."""
    screen = "spending"
    listed = answer["categories"]
    usual = answer["usual"]
    by_day = [c["usual_by_day"] for c in listed]
    usual_summed(usual["by_day"], [{"usual": u} for u in by_day], screen, "by_day")
    for column in answer["columns"]:
        cells = column["by_day_categories"]
        if column["by_day"] is None:
            assert cells is None, (screen, column["month"])
            continue
        assert [c["name"] for c in cells] == [c["name"] for c in listed], (screen, column["month"])
        told = sum((Decimal(c["amount"]) for c in cells), Decimal(0))
        assert told == Decimal(column["by_day"]), (screen, column["month"])
    if usual["by_day"] is None or usual["month"] is None:
        return
    usual_columns = [i for i, c in enumerate(answer["columns"]) if c["usual"]]
    within = all(
        Decimal(answer["columns"][i]["by_day_categories"][j]["amount"])
        <= Decimal(category["months"][i])
        for j, category in enumerate(listed)
        for i in usual_columns
    )
    if within:
        assert Decimal(usual["by_day"]) <= Decimal(usual["month"]), (screen, usual)
    last = date.fromisoformat(answer["period"]["to"])
    if (last + timedelta(days=1)).month != last.month:
        assert usual["by_day"] == usual["month"], (screen, usual)


def usual_summed(usual: str | None, listed: list[dict[str, Any]], *why: object) -> None:
    """A usual month above others is what their usual months add up to as written; where it
    is not known, none of theirs is either."""
    found = [c["usual"] for c in listed]
    if usual is None:
        assert all(u is None for u in found), (*why, found)
        return
    assert all(u is not None for u in found), (*why, found)
    assert Decimal(usual) == sum((Decimal(u) for u in found), Decimal(0)), (*why, usual, found)


def footed_categories(answer: dict[str, Any]) -> None:
    """Every section is its groups and every group its categories, each month and in all,
    as written; each category's month asked is its last of the twelve; and the one line
    beside them, what moved between accounts, is the not counted section's alone."""
    screen = "categories"
    twelve = len(answer["columns"])
    last = answer["columns"][-1]
    assert (last["from"], last["to"]) == (answer["period"]["from"], answer["period"]["to"])
    for section in answer["sections"]:
        groups = section["groups"]
        assert Decimal(section["amount"]) == sum((Decimal(g["amount"]) for g in groups), Decimal(0))
        # Every usual month above a category's is the sum of theirs as written.
        usual_summed(section["usual"], groups, screen, section["key"])
        for i in range(twelve):
            each = sum((Decimal(g["months"][i]) for g in groups), Decimal(0))
            assert Decimal(section["months"][i]) == each, (screen, section["key"], i)
        for group in groups:
            listed = group["categories"]
            assert listed or group["made"], (screen, group["name"])
            total = sum((Decimal(c["amount"]) for c in listed), Decimal(0))
            assert Decimal(group["amount"]) == total, (screen, group["name"])
            usual_summed(group["usual"], listed, screen, group["name"])
            for i in range(twelve):
                each = sum((Decimal(c["months"][i]) for c in listed), Decimal(0))
                assert Decimal(group["months"][i]) == each, (screen, group["name"], i)
            for category in listed:
                assert category["months"][-1] == category["amount"], (screen, category["name"])
    keys = [s["key"] for s in answer["sections"]]
    assert keys == ["spending", "income", "not_spending"], keys
    moved = [s["key"] for s in answer["sections"] if s["moved"] is not None]
    assert moved == ["not_spending"], moved


class Crawl:
    """One viewer's doorway, following leads."""

    def __init__(self, door: Doorway) -> None:
        self.door = door
        self._crossed: dict[tuple[str, str, str], dict[str, Decimal]] = {}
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
        # An income statement's total column is the written sum of its columns'.
        whole = screen == "income_statement" and lead.get("days", "period") == "period"
        columns = len(answer.get("columns", [])) if whole else 1
        return max(1, len(booked)) * max(1, columns)

    def journal(self, given: dict[str, Any]) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        left_out: list[Any] = []
        while True:
            found = ask(self.door, "transactions", {**given, "offset": len(entries), "limit": 200})
            assert found["state"] == "ready", (given, found)
            entries += found["entries"]
            left_out = found["left_out"]
            if len(entries) >= found["total"] or not found["entries"]:
                break
        narrowed = [
            *given.get("categories", []),
            *([given["category"]] if given.get("category") else []),
        ]
        if narrowed:
            told(entries, narrowed, left_out, given)
        return entries

    @staticmethod
    def days(answer: dict[str, Any], figure: Figure, days: Any) -> dict[str, str]:
        """The days a `rows` lead's ask is over, as its `days` names them."""
        if isinstance(days, dict):
            return days
        if days in {"period", "against"}:
            return {"from": answer[days]["from"], "to": answer[days]["to"]}
        if days == "usual":
            # A row's own money in each usual month: item `i` is the answer's usual month `i`.
            assert figure.index is not None, figure.at
            month = answer["usual"]["months"][figure.index]
            return {"from": month["from"], "to": month["to"]}
        assert days == "column", (figure.at, days)
        at = re.match(r"/columns/(\d+)/", figure.at)
        index = int(at.group(1)) if at else figure.index
        assert index is not None, figure.at
        column = answer["columns"][index]
        return {"from": column["from"], "to": column["to"]}

    def follow(self, screen: str, answer: dict[str, Any], figure: Figure) -> None:
        lead = figure.lead
        where = (screen, figure.at)
        assert lead is not None, f"{where}: a figure that leads nowhere"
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
            if not known:
                # One booked only in a currency nothing converts is told only in a journal
                # narrowed to it, as a side in its own currency.
                rows = self.journal({"category": name, "from": "1900-01-01"})
                # One a member made that nothing books to yet leads to no rows, for nothing.
                known = bool(rows) or figure.value == 0
            assert known, (screen, figure.at, name)
        if "account" in given:
            assert given["account"] in self.ids, (screen, figure.at)
        first = ask(self.door, "transactions", {**given, "limit": 1})
        assert first["state"] == "ready", (screen, figure.at, given, first)
        entries = self.journal(given)
        assert len(entries) == first["total"], (screen, figure.at)
        total = Decimal(first["sum"])
        # A row in a currency nothing converts is in no sum (`left_out`), nor in any figure.
        parts = [e["part"] for e in entries if e["currency"] is None]
        left: dict[str, int] = {}
        for e in entries:
            # Once for each currency it is wholly in, or a side of it is told in.
            currencies = {s["currency"] for s in e["sides"] if s.get("currency")}
            if e["currency"] is not None:
                currencies.add(e["currency"])
            for currency in currencies:
                left[currency] = left.get(currency, 0) + 1
        found = {o["currency"]: o["rows"] for o in first["left_out"]}
        assert found == left or len(entries) < first["total"], (screen, figure.at, found, left)
        if all(p is not None for p in parts):
            assert sum((Decimal(p) for p in parts), Decimal(0)) == total, (screen, figure.at)
        if isinstance(figure.value, int):
            assert figure.value == first["total"], (screen, figure.at, figure.value, first["total"])
            if figure.at.endswith("/unplaced") and "unplaced_left_out" in figure.above[0]:
                # What the rows not placed leave out of every amount, the journal says too.
                told = figure.above[0]["unplaced_left_out"]
                assert told == first["left_out"], (screen, figure.at, told, first["left_out"])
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
            # What changing other money for its own moved it by, which no row holds, worked
            # out here from the entries alone: told as a part of its own wherever it is any.
            moved = self._exchanged(page, opening["day"], on)
            assert moved is not None, (screen, figure.at, identity)
            told = lead["parts"].get("exchanged")
            assert Decimal(told or 0) == moved, (screen, figure.at, told, moved)
            assert told is None or len(lead["parts"]["accounts"]) == 1, (screen, figure.at)
            found += moved
        judged(screen, figure, found, lead)

    def _unweighed(self, screen: str, answer: dict[str, Any], figure: Figure) -> bool:
        """Whether a balance is an account's on a day after it held other money its rows cannot
        weigh (`_exchanged`), from its opening: on its own page, or as a balance sheet's row."""
        if screen == "account" and figure.at.startswith(("/balances/", "/account/balance/")):
            page = answer
            on = figure.above[0].get("day") or answer["as_of"]
        elif screen == "balance_sheet":
            row = figure.above[1]
            page = ask(self.door, "account", {"id": row["account"]["id"]})
            period = answer["period"]
            on = period["to"] if figure.at.endswith("/end/value") else _before(period["from"])
        else:
            return False
        opening = page["opening"]
        if opening is None or on < opening["day"]:
            return False
        return self._exchanged(page, opening["day"], on) is None

    def _exchanged(self, page: dict[str, Any], start: str, on: str) -> Decimal | None:
        """What changing other money for its own moved an account by from `start` through
        `on` that none of its rows holds, by the rule stated here, not the engine's: its own
        money moves by every posting on it in the books' currency, while its rows tell each
        posting on it in anything else held at no cost by what it weighs, its units at the
        price it was booked at, or its units, converted at its day's rate; so what no row
        holds is those weights with the sign turned. None where one has no rate, which nothing
        can then make up exactly. A lot held at its cost is in neither. An account kept in
        another currency than the books' tells its own money alone in its rows, as in its
        balance, so nothing is left out of them."""
        books = self._disclosure()._household().books
        currency, ledger = books.currency, page["account"]["ledger"]
        if page["currency"] != currency:
            return Decimal(0)
        first, last = date.fromisoformat(start), date.fromisoformat(on)
        moved = Decimal(0)
        for place, entry in enumerate(books.entries):
            if not isinstance(entry, Transaction) or not first <= entry.date <= last:
                continue
            if not _a_row(books, place):
                continue
            for posting in entry.postings:
                units = posting.units
                if posting.account != ledger or units is None or units.number is None:
                    continue
                if units.currency == currency or isinstance(posting.cost, Cost):
                    continue
                number, commodity = units.number, units.currency
                if posting.price is not None and posting.price.number is not None:
                    number, commodity = units.number * posting.price.number, posting.price.currency
                # Its rate that day: its latest price on or before it, or, booked before
                # anything priced it, its first price ever, as every statement converts.
                rate = Decimal(1) if commodity == currency else None
                if rate is None:
                    rate = books.prices.price(commodity, entry.date, currency)
                if rate is None:
                    earliest = books.prices.first(commodity, currency)
                    if earliest is not None:
                        rate = books.prices.price(commodity, earliest, currency)
                if rate is None:
                    return None
                moved -= number * rate
        return moved

    def _sheet(
        self, screen: str, answer: dict[str, Any], figure: Figure, lead: dict[str, Any]
    ) -> None:
        sheet = ask(self.door, "balance_sheet", lead["sheet"])
        assert sheet["state"] == "ready", (screen, figure.at, lead)
        worth = sheet["net_worth"]
        at = lead["at"]
        if "group" in lead:
            # A group of the sheet's accounts, by its label, as it is written there.
            assert at in {"start", "end"}, (screen, figure.at, lead)
            (group,) = [
                g
                for top in ("assets", "liabilities")
                for g in sheet[top]["children"]
                if g["label"] == lead["group"]
            ]
            worth = group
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
        elif lead["by"] == "mean":
            # The usual month: the mean of the months it names as they are written, written to
            # the cent once (``amounts.money``).
            assert made, (screen, figure.at)
            mean = sum(made, Decimal(0)) / len(made)
            assert figure.value == amounts.money(mean, "USD"), (screen, figure.at, made)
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

    def _opened_cost(self, screen: str, answer: dict[str, Any], figure: Figure) -> None:
        """What a holding opened with at cost is written as its cost less what its rows moved,
        both as written, so the two always add up to the cost beside them (``amounts``). It is
        judged, not by that subtraction, but against what it opened with worked out on its own
        from the books (`journal.held_by_rows`), within one unit of the currency's last place:
        a journal that took a row's units for what its lots cost moves the rows, not the cost,
        and leaves the opening written further from that than a cent."""
        held = figure.above[1]
        account = next(a["id"] for a in figure.above[2:] if "id" in a)
        exact = self._openings()[account, held["symbol"]]
        unit = Decimal(1).scaleb(-amounts.places("USD"))
        assert abs(Decimal(str(figure.value)) - exact) <= unit, (
            screen,
            figure.at,
            figure.value,
            exact,
        )

    def _only_opened(self, answer: dict[str, Any], figure: Figure) -> bool:
        """Whether an account's balance on a day is what openings alone opened it with: every
        entry on it through that day an opening (`_a_row`), none of them a row, adding up in its
        own currency to the balance."""
        h = self._disclosure()._household()
        books = h.books
        ledger = answer["account"]["ledger"]
        own = kept_in(books, ledger)
        on = date.fromisoformat(figure.above[0]["day"])
        held, any_opening = Decimal(0), False
        for place, entry in enumerate(books.entries):
            if not isinstance(entry, Transaction) or entry.date > on:
                continue
            legs = [p for p in entry.postings if p.account == ledger]
            if not legs:
                continue
            if _a_row(books, place):
                return False
            any_opening = True
            for posting in legs:
                units = posting.units
                if units is not None and units.number is not None and units.currency == own:
                    held += units.number
        return any_opening and held == Decimal(str(figure.value))

    def _disclosure(self) -> Disclosure:
        """What the viewer may be told, read as the doorway reads it, apart from its answers."""
        # The doorway itself, under a `Recording` that keeps what it answers.
        door: Doorway = getattr(self.door, "door", self.door)
        conn = db.connect(door.settings.database)
        try:
            member = members.find(conn, door.viewer)
            assert member is not None
            view = Disclosure.load(conn, member, door.bookkeeper.status)
        finally:
            conn.close()
        # Under a choice of whose money, the view the doorway narrows to it.
        label = getattr(self.door, "label", None)
        if label is None:
            return view
        (chosen,) = [c for c in view.choices() if c.label == label]
        return view.narrowed(chosen)

    def _openings(self) -> dict[tuple[str, str], Decimal]:
        """What each holding the viewer is told of opened with at cost, exactly."""
        if not hasattr(self, "_opened"):
            found = self._disclosure().holdings()
            self._opened = {
                (account.id, held.commodity): held.rows.opened_cost
                for account in found.accounts
                for held in account.held
                if held.rows is not None
            }
        return self._opened

    def _opened_across(self, screen: str, answer: dict[str, Any], figure: Figure) -> None:
        """What the openings' line, or the moves across the statement's edge, brought in that no
        row is (`opened`) is judged against what crossed the statement's edges as no row of its
        journal, worked out on its own (`crossed_unseen`)."""
        line = figure.above[0]["key"]
        period, valuation = answer["period"], answer["valuation"]
        key = (period["from"], period["to"], valuation)
        if key not in self._crossed:
            self._crossed[key] = crossed_unseen(
                self._disclosure(),
                date.fromisoformat(period["from"]),
                date.fromisoformat(period["to"]),
                market=valuation == "market",
            )
        judged(screen, figure, self._crossed[key][line], line, period, valuation)

    def _why(
        self, screen: str, answer: dict[str, Any], figure: Figure, lead: dict[str, Any]
    ) -> None:
        """A reason is the one that is true of the figure, from what its own answer says."""
        reason, at, here = lead["why"], figure.at, figure.above[0]
        match reason:
            case "prices" if screen == "account" and at.startswith(
                ("/balances/", "/account/balance/")
            ):
                # An account's balance on a day: what prices make of it only on a day it held
                # anything but its own money, as the point and the balance say themselves.
                true = here.get("securities") is True
            case "prices":
                true = (
                    screen == "holdings"
                    or at.startswith("/held/")
                    or here.get("securities") is True
                    or at in {"/market", "/why/market"}
                    or (at.endswith("/gain") and answer.get("valuation") == "cost")
                    # Of why net worth changed, what prices made: a gain its value already
                    # held, lots no price values, a holding given up for more or less than it
                    # cost.
                    or (
                        at.startswith("/why/others/")
                        and here.get("key") in {"taken", "unpriced", "realised"}
                    )
                    or (screen == "account" and answer.get("held") is not None)
                )
            case "shared_total":
                true = (
                    (screen == "account" and not answer["account"]["transactions"])
                    or (screen == "overview" and at.startswith(("/net_worth/", "/history/")))
                    # A part a statement is without, as the total its owners share.
                    or (screen == "statement_summary" and at.startswith("/shared/"))
                    or (screen == "holdings" and not self._transactions(figure.above[1]["id"]))
                )
            case "exchanged":
                # A balance on a day it held its own money alone, after it held other money its
                # rows cannot weigh: what that gained or lost is in no row and nothing here.
                true = self._unweighed(screen, answer, figure)
            case "opening":
                # What an account opened with, or what of a holding it opened with.
                true = (
                    (screen == "account" and at == "/opening/value")
                    or (screen == "statement_summary" and at.endswith("/opened"))
                    or (screen in {"account", "holdings"} and "/opened/" in at)
                    or (screen == "balance_sheet" and at.endswith("/opened"))
                )
                if screen == "account" and at.startswith("/balances/"):
                    true = self._only_opened(answer, figure)
                if screen in {"account", "holdings"} and at.endswith("/opened/cost"):
                    self._opened_cost(screen, answer, figure)
                if screen == "statement_summary" and at.startswith("/why/others/"):
                    self._opened_across(screen, answer, figure)
            case "difference":
                true = (
                    screen == "account"
                    and at == "/opening/difference"
                    and answer["opening"]["since"] == "difference"
                )
            case "failed_check":
                true = screen == "account" and at.startswith("/account/failed/")
            case "rounding":
                true = at.startswith("/why/others/") and here.get("key") == "rounding"
            case "first_valued":
                before = here.get("key") == "before_valued"
                true = (at == "/why/first_valued" or before) and bool(answer["late"])
            case "ledger":
                true = self._before_cut_over(screen, answer, figure)
            case _:
                true = False
        assert true, (screen, at, reason)

    def _transactions(self, identity: str) -> bool:
        """Whether the account's own page says its transactions are the viewer's to see."""
        return bool(ask(self.door, "account", {"id": identity})["account"]["transactions"])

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
        for row in answer.get("latest", []) if screen == "overview" else []:
            # Each of the newest rows opens at its position of the journal of its day, where
            # the journal tells the very same row.
            day = {"from": row["date"], "to": row["date"]}
            there = ask(self.door, "transactions", {**day, "offset": row["position"], "limit": 1})
            (told,) = there["entries"]
            apart = {k: (row[k], told.get(k)) for k in row if row[k] != told.get(k)}
            assert not apart, (screen, apart)
            assert told.keys() == row.keys(), (screen, row, told)
        moves = (
            [s["moved"] for s in answer["sections"] if s["moved"]] if screen == "categories" else []
        )
        for kept in [*(answer.get("not_counted", []) if screen == "spending" else []), *moves]:
            if "left_out" not in kept:
                continue
            # What a sum of rows leaves out is what the journal it leads to says it leaves out.
            lead = kept["leads"]["amount"]
            period = {"from": answer["period"]["from"], "to": answer["period"]["to"]}
            asked = {**answer["asks"][lead["rows"]], **period}
            journal = ask(self.door, "transactions", {**asked, "limit": 1})
            assert kept["left_out"] == journal["left_out"], (screen, kept, journal["left_out"])
        return len(found)


def _before(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def _rows(row: dict[str, Any]) -> list[dict[str, Any]]:
    """A balance sheet row and every row beneath it."""
    return [row, *(r for child in row["children"] for r in _rows(child))]


def crossed_unseen(
    disclosure: Disclosure, start: date, end: date, *, market: bool
) -> dict[str, Decimal]:
    """What crossed the edges of the viewer's statement over `start` through `end` as no row
    of its journal (`within: "statements"`), worked out from the books' entries alone, never
    from what the statement read (``reports.statements.Ledger``): every entry dated inside
    those days that the journal never shows, an opening balance or position, a brokerage's
    report, by what it moved the statement's accounts, each posting at cost or at its day's
    price as ``docs/reports.md`` ("What each account holds") values one. An account valued
    only from a day of its own (`books.positioned`) is outside the statement through that day,
    as its first valuation, not any opening, brings it in. Keyed by the line of why net worth
    changed that tells it: the openings' (`opening`), where every account the entry moves is
    inside, or the moves across the edge (`outside`)."""
    h = disclosure._household()
    books = h.books
    within = statements.within(h)
    found = {"opening": Decimal(0), "outside": Decimal(0)}
    carried = _carried_costs(books, end)
    for place, entry in enumerate(books.entries):
        if not isinstance(entry, Transaction) or not start <= entry.date <= end:
            continue
        inside = {a for a in within if books.positioned.get(a, date.min) < entry.date}
        legs = [(i, p) for i, p in enumerate(entry.postings) if p.account in inside]
        if not legs or _a_row(books, place):
            continue
        moves = {p.account for p in entry.postings if is_balance_sheet(p.account)}
        line = "opening" if moves <= inside else "outside"
        for i, p in legs:
            at_cost = carried.get((place, i))
            # At cost, what it cost as carried over; at market value what it weighs or its
            # mark, as `_worth` says.
            if at_cost is not None and not market:
                found[line] += at_cost
            else:
                found[line] += _worth(books, p, entry.date, market)
    return found


def _carried_costs(books: Books, through: date) -> dict[tuple[int, int], Decimal]:
    """What each posting of a holding with no lot moved at cost, by its entry's place and its
    own, through `through`, by the rule ``docs/reports.md`` states ("What each account holds"):
    less of one gives up its average cost, whatever it went for; moved between two accounts in
    one entry, the units moved in keep what they cost there, and any more cost what they
    weigh. Worked out here from the entries alone, never from the statements' ledger."""
    positions: dict[tuple[str, str], list[Decimal]] = {}
    found: dict[tuple[int, int], Decimal] = {}
    for place, entry in enumerate(books.entries):
        if not isinstance(entry, Transaction) or entry.date > through:
            continue
        bare = [
            (i, p)
            for i, p in enumerate(entry.postings)
            if is_balance_sheet(p.account)
            and p.cost is None
            and p.units is not None
            and p.units.number is not None
            and p.units.currency != books.currency
        ]
        pool: dict[str, list[Decimal]] = {}
        increases = []
        for i, p in bare:
            assert p.units is not None
            assert p.units.number is not None
            held = positions.setdefault((p.account, p.units.currency), [Decimal(0), Decimal(0)])
            n = p.units.number
            if held[0] != 0 and (held[0] > 0) != (n > 0):
                given = held[1] * n / held[0]
                found[place, i] = given
                pooled = pool.setdefault(p.units.currency, [Decimal(0), Decimal(0)])
                pooled[0] -= n
                pooled[1] -= given
                held[0] += n
                held[1] += given
            else:
                increases.append((i, p))
        for i, p in increases:
            assert p.units is not None
            assert p.units.number is not None
            n = p.units.number
            weighs = _worth(books, p, entry.date, market=False)
            pooled = pool.get(p.units.currency, [Decimal(0), Decimal(0)])
            taken = min(pooled[0], n) if n > 0 else Decimal(0)
            kept = pooled[1] * taken / pooled[0] if taken else Decimal(0)
            if taken:
                pooled[0] -= taken
                pooled[1] -= kept
            cost = kept + (weighs * (n - taken) / n if n != taken else Decimal(0))
            found[place, i] = cost
            held = positions.setdefault((p.account, p.units.currency), [Decimal(0), Decimal(0)])
            held[0] += n
            held[1] += cost
    return found


def _a_row(books: Books, place: int) -> bool:
    """Whether the entry at `place` is a row of a statement's journal, by the rule stated here
    rather than the engine's (``docs/native.md``, "The journal"): every entry but an opening
    balance, and an opening that comes after an account's rows, a pad's, is an adjustment, which
    is a row, as a carried account's difference with its bank is. An opening is an anchor
    hearth derived, or any entry with an equity posting outside Review, a security moved in
    kind at a new cost against equity among them, but a count's difference, which is a row."""
    from hearth.books import indexed
    from hearth.plaid.opening import anchors, reconciling
    from hearth.review import hand

    entry = books.entries[place]
    assert isinstance(entry, Transaction)
    if (entry.meta or {}).get(hand.BASIS) == hand.COUNT_DIFFERENCE:
        return True
    equity = any(
        p.account.startswith("Equity:") and not p.account.startswith("Equity:Review:")
        for p in entry.postings
    )
    opening = anchors(entry) or equity
    return not opening or place in indexed(books).adjusts or reconciling(entry)


def _worth(books: Books, posting: Posting, day: date, market: bool) -> Decimal:
    """What a posting moved in the books' currency on `day`: money itself; at market value a
    security at its latest price on or before `day`; otherwise what it weighs, its lot's cost,
    the price it was booked at or its units, converted at that day's rate, or at the first
    there is where nothing priced it yet."""
    currency, prices = books.currency, books.prices
    units = posting.units
    assert units is not None, posting
    assert units.number is not None, posting
    held: Decimal = units.number
    if units.currency == currency:
        return held
    price = prices.price(units.currency, day, currency)
    if market and price is not None:
        return held * price
    cost, booked = posting.cost, posting.price
    number, commodity = held, units.currency
    if isinstance(cost, Cost) and cost.number is not None:
        number, commodity = held * cost.number, cost.currency
    elif booked is not None and booked.number is not None:
        number, commodity = held * booked.number, booked.currency
    if commodity == currency:
        return number
    rate = prices.price(commodity, day, currency)
    if rate is None:
        first = prices.first(commodity, currency)
        rate = None if first is None else prices.price(commodity, first, currency)
    return Decimal(0) if rate is None else number * rate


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
    ids = [a["id"] for g in accounts["groups"] for a in g["accounts"]]
    found += [("account", {"id": i}) for i in ids]
    # And since the start of a period asked, as a statement's account opens its page.
    found += [("account", {"id": i, "from": "2026-09-01"}) for i in ids]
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
    # Spending, this month so far and every month the periods touch.
    months = {str(p[k])[:7] for p in periods for k in ("from", "to") if k in p}
    found += [("spending", {}), *(("spending", {"month": m}) for m in sorted(months))]
    found += [("categories", {}), *(("categories", {"month": m}) for m in sorted(months))]
    return found


def walk(door: Doorway, periods: list[dict[str, Any]] = PERIODS) -> Crawl:
    crawl = Crawl(door)
    counted = sum(crawl.crawl(screen, given) for screen, given in asked(door, periods))
    assert counted > 0
    # Accounts' kinds and places add up their accounts' balances, each written to the cent.
    foots("accounts", ask(door, "accounts"))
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


OWN_MONTH = """
2026-01-01 open Expenses:Zq:Taxes
2026-01-01 open Expenses:Zq:Retirement
2026-10-06 ! "Payee Zq Levy" ""
  Assets:Zq:AverySolo  -40.00 USD
  Expenses:Zq:Taxes
2026-10-07 * "Payee Zq Levy Refund" ""
  Assets:Zq:AverySolo  4.00 USD
  Expenses:Zq:Taxes
2026-10-08 * "Payee Zq Nest Egg" ""
  Assets:Zq:AverySolo  -25.00 USD
  Expenses:Zq:Retirement
2026-01-01 open Income:Zq:Gifts
2026-10-09 ! "Payee Zq Windfall" ""
  review-group: "Payee Zq Windfall"
  Assets:Zq:AverySolo  60.00 USD
  Income:Zq:Gifts  -10.00 USD
  Equity:Review:Unresolved
2026-10-10 ! "Payee Zq Joint Levy" ""
  Assets:Zq:Joint  -7.00 USD
  Expenses:Zq:Taxes
"""
"""Avery's own month: tax unreviewed and reviewed, money kept rather than spent, and money in
that nothing has placed yet beside some that is, each of which Overview says on its own; and
tax on the joint account, which is no part of Avery's own month."""


def own_month(world: World) -> None:
    with world.ledger.open("a") as ledger:
        ledger.write(OWN_MONTH)
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure
    review = ask(doorway(world, "avery"), "overview")["review"]
    for key in ("tax", "tax_unreviewed", "not_spending", "unplaced_income"):
        assert review[key] is not None, (key, review)


def _own_month(tmp_path: Path, clock: FakeClock, request: pytest.FixtureRequest) -> list[Doorway]:
    world: World = request.getfixturevalue("world")
    own_month(world)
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


LOTS_AND_INTEREST = """\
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
    ledger.write_text(LOTS_AND_INTEREST)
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


OWING_HALF_CENTS = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Checking USD
2026-01-01 open Assets:Avery:Zq:Savings USD
2026-01-01 open Liabilities:Avery:Zq:Loan USD
2026-01-01 open Equity:Zq:Opening
2026-01-01 open Expenses:Zq:Interest
2026-01-02 * "Zq Opening" "Cash"
  Assets:Avery:Zq:Checking  100.125 USD
  Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Savings"
  Assets:Avery:Zq:Savings  50.125 USD
  Equity:Zq:Opening
2026-01-02 * "Zq Opening" "What the loan was"
  Liabilities:Avery:Zq:Loan  -500.005 USD
  Equity:Zq:Opening
2026-09-15 * "Zq Lender" "Interest"
  Liabilities:Avery:Zq:Loan  -0.015 USD
  Expenses:Zq:Interest
"""
"""Half-even ties both ways and a debt finer than a cent. Checking's 100.125 and Savings'
50.125 are each written down to the even cent, 100.12 and 50.12, so Cash is 150.24 as written
where 150.250 would read 150.25; the interest of 0.015 is written up, 0.02; and the loan's
-500.020 is a negative leaf, -500.02. Net worth as written is -349.78, where the exact
-349.770 would read -349.77."""


def _owing_half_cents(
    tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest
) -> list[Doorway]:
    from hearth.accounts import claim

    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(OWING_HALF_CENTS)
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        for name in (
            "Assets:Avery:Zq:Checking",
            "Assets:Avery:Zq:Savings",
            "Liabilities:Avery:Zq:Loan",
        ):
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


TWO_CURRENCIES = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Checking USD
2026-01-01 open Assets:Avery:Zq:Euros EUR
2026-01-01 open Expenses:Zq:Travel
2026-01-01 open Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Dollars"
  Assets:Avery:Zq:Checking  1000.00 USD
  Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Euros"
  Assets:Avery:Zq:Euros  500.00 EUR
  Equity:Zq:Opening
2026-03-01 price EUR 1.0850 USD
2026-09-12 * "Zq Hotel" "Two nights"
  Assets:Avery:Zq:Euros  -180.00 EUR
  Expenses:Zq:Travel
2026-09-20 * "Zq Exchange" "Dollars for euros"
  Assets:Avery:Zq:Checking  -110.00 USD
  Assets:Avery:Zq:Euros  100.00 EUR @ 1.10 USD
2026-10-01 price EUR 1.1125 USD
"""
"""Avery's dollars and euros: a hotel paid in euros, and euros bought with dollars."""

UNPRICED_EUROS = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Checking USD
2026-01-01 open Assets:Avery:Zq:Euros EUR
2026-01-01 open Expenses:Zq:Travel
2026-01-01 open Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Dollars"
  Assets:Avery:Zq:Checking  1000.00 USD
  Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Euros"
  Assets:Avery:Zq:Euros  500.00 EUR
  Equity:Zq:Opening
2026-09-12 ! "Zq Hotel" "Two nights"
  Assets:Avery:Zq:Euros  -180.00 EUR
  Expenses:Zq:Travel
2026-09-14 ! "Zq Cafe" "Coffee"
  Assets:Avery:Zq:Checking  -5.00 USD
  Expenses:Zq:Travel
"""
"""Avery's dollars and euros, which nothing prices: a hotel paid in euros and a coffee in
dollars, neither reviewed. The hotel is in no figure in dollars: the journal tells it in euros,
counted among the rows nobody has reviewed and left out of every sum, which says so."""


AT_A_PRICE = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Checking USD
2026-01-01 open Expenses:Zq:Food
2026-01-01 open Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Dollars"
  Assets:Avery:Zq:Checking  1000.00 USD
  Equity:Zq:Opening
2026-03-01 price EUR 1.0850 USD
2026-09-12 * "Zq Bistro" "Dinner"
  Expenses:Zq:Food  100.00 EUR @ 1.10 USD
  Assets:Avery:Zq:Checking  -110.00 USD
2026-09-14 * "Zq Cafe" "Lunch"
  Expenses:Zq:Food  20.00 EUR @@ 22.30 USD
  Assets:Avery:Zq:Checking  -22.30 USD
2026-10-01 price EUR 1.1125 USD
"""
"""Avery's meals abroad, paid from dollars and booked in euros at the price the card charged,
per euro (`@`) and in all (`@@`): each is spending at that price, which neither the day's rate
nor today's is."""


def two_currencies(tmp_path: Path, clock: FakeClock, text: str = TWO_CURRENCIES) -> FirstDay:
    """`text`, `TWO_CURRENCIES` unless told, as Avery's books."""
    from hearth.accounts import claim

    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(text)
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        for name, called in (
            ("Assets:Avery:Zq:Checking", "Checking"),
            ("Assets:Avery:Zq:Euros", "Euros"),
        ):
            claim(
                conn,
                ledger_account=name,
                name=called,
                owners=[fresh.member_ids["avery"]],
                now=clock(),
            )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
    return fresh


def _two_currencies(
    tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest
) -> list[Doorway]:
    fresh = two_currencies(tmp_path, clock)
    return [Doorway(fresh.settings, fresh.bookkeeper, v) for v in ("avery", "blake")]


FOREIGN_HEAD = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Checking USD
2026-01-01 open Assets:Avery:Zq:Euros EUR
2026-01-01 open Assets:Avery:Zq:Pounds GBP
2026-01-01 open Liabilities:Avery:Zq:EuroLoan EUR
2026-01-01 open Expenses:Zq:Travel
2026-01-01 open Expenses:Zq:Food
2026-01-01 open Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Dollars"
  Assets:Avery:Zq:Checking  1000.00 USD
  Equity:Zq:Opening
"""

FOREIGN = {
    "euros bought at a price, then spent": FOREIGN_HEAD
    + """\
2026-03-01 price EUR 1.0850 USD
2026-09-01 * "Zq Exchange" "Dollars for euros"
  Assets:Avery:Zq:Checking  -110.00 USD
  Assets:Avery:Zq:Euros  100.00 EUR @ 1.10 USD
2026-09-12 * "Zq Hotel" "One night"
  Assets:Avery:Zq:Euros  -60.00 EUR
  Expenses:Zq:Travel
""",
    "euros into pounds, a rate partway": FOREIGN_HEAD
    + """\
2026-01-02 * "Zq Opening" "Euros"
  Assets:Avery:Zq:Euros  500.00 EUR
  Equity:Zq:Opening
2026-03-01 price EUR 1.0850 USD
2026-09-01 * "Zq Exchange" "Euros for pounds"
  Assets:Avery:Zq:Euros  -100.00 EUR
  Assets:Avery:Zq:Pounds  85.00 GBP @@ 100.00 EUR
2026-09-20 price GBP 1.27 USD
2026-10-01 * "Zq Pub" "Pounds spent"
  Assets:Avery:Zq:Pounds  -20.00 GBP
  Expenses:Zq:Food
""",
    "an expense at a total price and a lot at cost in euros": FOREIGN_HEAD
    + """\
2026-01-01 open Assets:Avery:Zq:Fund
2026-01-02 * "Zq Opening" "Euros"
  Assets:Avery:Zq:Euros  500.00 EUR
  Equity:Zq:Opening
2026-03-01 price EUR 1.0850 USD
2026-09-12 * "Zq Bistro" "Dinner"
  Expenses:Zq:Food  100.00 EUR @@ 112.00 USD
  Assets:Avery:Zq:Checking  -112.00 USD
2026-09-13 * "Zq Fund" "A fund bought in euros"
  Assets:Avery:Zq:Fund  2 ZQE {50.00 EUR}
  Assets:Avery:Zq:Euros  -100.00 EUR
2026-10-01 price EUR 1.1125 USD
""",
    "a loan in euros": FOREIGN_HEAD
    + """\
2026-01-02 * "Zq Opening" "Euros"
  Assets:Avery:Zq:Euros  500.00 EUR
  Equity:Zq:Opening
2026-01-03 * "Zq Loan" "Borrowed"
  Liabilities:Avery:Zq:EuroLoan  -300.00 EUR
  Equity:Zq:Opening
2026-03-01 price EUR 1.0850 USD
2026-09-12 * "Zq Loan" "Paid down"
  Assets:Avery:Zq:Euros  -100.00 EUR
  Liabilities:Avery:Zq:EuroLoan  100.00 EUR
""",
}
"""Accounts kept in euros and pounds beside dollars: euros bought at a price and spent, euros
changed into pounds at a price in all before anything prices pounds, and a loan in euros paid
down from euros."""


def foreign(text: str) -> Callable[[Path, FakeClock, pytest.FixtureRequest], list[Doorway]]:
    def build_it(
        tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest
    ) -> list[Doorway]:
        from hearth.accounts import claim

        fresh = two_currencies(tmp_path, clock, text)
        conn = fresh.connect()
        try:
            for name in (
                "Assets:Avery:Zq:Pounds",
                "Liabilities:Avery:Zq:EuroLoan",
                "Assets:Avery:Zq:Fund",
            ):
                claim(
                    conn,
                    ledger_account=name,
                    name=name.rsplit(":", 1)[1],
                    owners=[fresh.member_ids["avery"]],
                    now=clock(),
                )
        finally:
            conn.close()
        fresh.bookkeeper.recompute(wait=True)
        assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
        return [Doorway(fresh.settings, fresh.bookkeeper, v) for v in ("avery", "blake")]

    return build_it


@pytest.mark.parametrize("name", FOREIGN)
def test_an_account_in_another_currency_steps_by_its_own_rows(
    tmp_path: Path, clock: FakeClock, request: pytest.FixtureRequest, name: str
) -> None:
    """Each account's own journal runs in its own currency: every step of its running balance
    is what its row moved it by, and its newest is the balance its page says, in the same
    currency as the page."""
    for door in foreign(FOREIGN[name])(tmp_path / "household", clock, request):
        for identity in Crawl(door).ids:
            page = ask(door, "account", {"id": identity})
            given = {"account": identity, "from": "2000-01-01", "limit": 200}
            rows = ask(door, "transactions", given)
            assert rows["currency"] == page["currency"], (name, identity)
            run = [e for e in rows["entries"] if e["balance"] is not None]
            for newer, older in pairwise(run):
                moved = sum(
                    (
                        Decimal(side["amount"])
                        for side in newer["sides"]
                        if side["account"] and side["account"]["id"] == identity
                    ),
                    Decimal(0),
                )
                assert Decimal(newer["balance"]) - Decimal(older["balance"]) == moved, newer
            balance = (page["account"]["balance"] or {}).get("value")
            if run and balance is not None:
                assert Decimal(run[0]["balance"]) == Decimal(balance), (name, page["account"])


@pytest.mark.parametrize("way", ["defaults", "balances only", "transactions only", "everything"])
def test_a_row_nothing_converts_is_told_only_as_its_account_is_shared(
    tmp_path: Path, clock: FakeClock, way: str
) -> None:
    """Two households alike but for one hotel Avery paid in euros, which nothing prices: Blake,
    who does not own the euros, is told them apart, the row in its own currency and what a sum
    leaves out among it, only where Avery shares the account's transactions; shown its balance
    alone, only that balance, as the pairs of ``test_balance_disagreements`` allow."""
    from datetime import UTC, datetime

    from hearth import sharing as hs
    from tests.native.test_balance_disagreements import WAYS, answers, differences, shares_it

    hotel = '2026-09-12 ! "Zq Hotel" "Two nights"\n  Assets:Avery:Zq:Euros  -180.00 EUR\n'
    hotel += "  Expenses:Zq:Travel\n"
    assert hotel in UNPRICED_EUROS
    doors = []
    for name, text in (("with", UNPRICED_EUROS), ("without", UNPRICED_EUROS.replace(hotel, ""))):
        fresh = two_currencies(tmp_path / name, clock, text)
        conn = fresh.connect()
        try:
            for facet in Facet:
                hs.choose(
                    conn,
                    fresh.member_ids["avery"],
                    facet,
                    shared=facet in WAYS[way],
                    now=datetime(2026, 10, 15, tzinfo=UTC),
                )
        finally:
            conn.close()
        fresh.bookkeeper.recompute(wait=True)
        doors.append(Doorway(fresh.settings, fresh.bookkeeper, "blake"))
    apart = [
        (screen, path, f"{screen} {given} {path}")
        for (screen, given, left), (_, _, right) in zip(
            answers(doors[0]), answers(doors[1]), strict=True
        )
        for path in differences(left, right)
    ]
    if Facet.TRANSACTIONS in WAYS[way]:
        # Shown the account's transactions, Blake is told the row: the pair is not vacuous.
        assert any(screen == "transactions" for screen, _, _ in apart), apart
    else:
        told = [said for screen, path, said in apart if not shares_it(WAYS[way], screen, path)]
        assert not told, told


def test_no_act_on_a_wallet_in_euros_fails_a_recompute(tmp_path: Path, clock: FakeClock) -> None:
    """Counts, entries by hand finer than the cent and before the account opens, a recount of
    a day already counted, a count of nothing, and an undo, each asked of the doorway as the
    app asks it: after every one the books recompute."""
    from tests.test_by_hand import CURRENCIES, EUROS, MIXED, based_on

    fresh = based_on(tmp_path, clock, CURRENCIES, {EUROS: ("avery",), MIXED: ("avery",)})
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    listed = {a["name"]: a["id"] for g in ask(door, "accounts")["groups"] for a in g["accounts"]}
    euros = listed["Euros"]
    groceries = "Expenses:Zq:Groceries"
    for action, given in [
        ("count", {"account": euros, "date": "2025-09-01", "balance": "90.00"}),
        (
            "enter",
            {"account": euros, "date": "2025-09-02", "amount": "-12.34", "category": groceries},
        ),
        ("count", {"account": euros, "date": "2025-09-03", "balance": "70.00"}),
        ("count", {"account": euros, "date": "2025-09-01", "balance": "95.00"}),
        (
            "enter",
            {"account": euros, "date": "2025-09-04", "amount": "-1.005", "category": groceries},
        ),
        (
            "enter",
            {"account": euros, "date": "2024-01-01", "amount": "-5.00", "category": groceries},
        ),
        ("count", {"account": euros, "date": "2026-10-15", "balance": "0"}),
        ("undo", {"ruling": 1}),
    ]:
        door.act(action, given)
        fresh.bookkeeper.recompute(wait=True)
        assert fresh.bookkeeper.status.failure is None, (action, given)
    assert ask(door, "account", {"id": euros})["currency"] == "EUR"


def test_an_account_in_another_currency_never_fails_a_recompute(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A wallet kept in euros, entered on by hand in euros and counted again, and an account
    named beside it: each recompute holds, as no sequence of actions hearth allows may make
    one fail, and the wallet's page says what its rows and counts leave it holding, in euros."""
    from hearth import accounts
    from tests.test_by_hand import EUROS

    fresh = kept_in_euros(tmp_path, clock)
    with Desk(fresh, "avery") as desk:
        desk.enter(
            EUROS,
            day=date(2025, 9, 2),
            number=Decimal("-12.50"),
            currency="EUR",
            category="Expenses:Zq:Groceries",
        )
    count(fresh, "avery", date(2025, 9, 3), "70.00", account=EUROS)
    conn = fresh.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account="Assets:Zq:Abroad",
            name="Abroad",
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
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    listed = {a["name"]: a["id"] for g in ask(door, "accounts")["groups"] for a in g["accounts"]}
    page = ask(door, "account", {"id": listed["Euros"]})
    assert (page["currency"], page["account"]["balance"]["value"]) == ("EUR", "70.00"), page
    walk(door)


def _at_a_price(tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest) -> list[Doorway]:
    fresh = two_currencies(tmp_path, clock, AT_A_PRICE)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    september = {"from": "2026-09-01", "to": "2026-09-30", "within": "statements"}
    rows = ask(door, "transactions", {**september, "categories": ["Expenses:Zq:Food"]})
    assert (rows["total"], rows["sum"]) == (2, "-132.30"), rows
    return [door, Doorway(fresh.settings, fresh.bookkeeper, "blake")]


def _unpriced_euros(
    tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest
) -> list[Doorway]:
    fresh = two_currencies(tmp_path, clock, UNPRICED_EUROS)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    september = {"from": "2026-09-01", "to": "2026-09-30"}
    unreviewed = ask(door, "statement_summary", september)["unreviewed"]
    assert unreviewed["rows"] == 2, unreviewed
    asked = {**september, "within": "statements", "show": "unreviewed", "limit": 200}
    rows = ask(door, "transactions", asked)
    assert rows["left_out"] == [{"currency": "EUR", "rows": 1}], rows
    (hotel,) = [e for e in rows["entries"] if e["currency"] == "EUR"]
    assert (hotel["payee"], hotel["amount"], rows["sum"]) == ("Zq Hotel", "-180.00", "-5.00")
    return [door, Doorway(fresh.settings, fresh.bookkeeper, "blake")]


def kept_in_euros(tmp_path: Path, clock: FakeClock) -> FirstDay:
    """Avery's wallet kept in euros, which nothing prices, opened at 100.00 and counted at
    90.00, so what the count and the books disagree by waits in Review; beside an account
    kept in euros and dollars at once, which is kept in neither."""
    from tests.test_by_hand import CURRENCIES, EUROS, MIXED, based_on

    fresh = based_on(tmp_path, clock, CURRENCIES, {EUROS: ("avery",), MIXED: ("avery",)})
    count(fresh, "avery", date(2025, 9, 1), "90.00", account=EUROS)
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
    return fresh


def _kept_in_euros(
    tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest
) -> list[Doorway]:
    fresh = kept_in_euros(tmp_path, clock)
    return [Doorway(fresh.settings, fresh.bookkeeper, v) for v in ("avery", "blake")]


def test_an_account_kept_in_euros_tells_its_own_figures_in_euros(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Its page and its own journal are the account's own figures, so they are in euros,
    exact, whether or not anything converts euros: its balance, its opening, each row, its
    running balance and its sum, the count's difference among its rows. It is cash, not an
    investment, and holds no security. An account in two currencies is in the books'."""
    fresh = kept_in_euros(tmp_path, clock)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    ids = {a["name"]: a["id"] for g in ask(door, "accounts")["groups"] for a in g["accounts"]}
    euros, mixed = ids["Euros"], ids["Mixed"]
    page = ask(door, "account", {"id": euros})
    assert (page["currency"], page["account"]["kind"]) == ("EUR", "Cash"), page["account"]
    assert page["account"]["balance"]["value"] == "90.00", page["account"]["balance"]
    assert not page["account"]["balance"]["is_floor"]
    assert page["held"] is None
    assert (page["opening"]["value"], page["opening"]["since"]) == ("100.00", None)
    rows = ask(door, "transactions", {"account": euros, "from": "2025-01-01"})
    assert (rows["currency"], rows["sum"]) == ("EUR", "-10.00"), rows
    (difference,) = [e for e in rows["entries"] if e["kind"] == "transaction"]
    assert (difference["amount"], difference["balance"]) == ("-10.00", "90.00"), difference
    # Nothing prices euros, so the household's journal, in dollars, has none of them to tell.
    assert ask(door, "transactions", {"from": "2025-01-01"})["currency"] == "USD"
    assert ask(door, "account", {"id": mixed})["currency"] == "USD"
    Crawl(door).crawl("account", {"id": euros})


def test_spending_in_another_currency_leads_to_its_row_at_the_statements_rate(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The hotel's 180.00 euros is spending of 195.30 dollars, at the 1.0850 of its day, not
    the 1.1125 of the books' own: its row says that, so the line adds up to its row. A journal
    that told only the dollars' legs would lead to no row at all."""
    fresh = two_currencies(tmp_path, clock)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    september = {"from": "2026-09-01", "to": "2026-09-30"}
    lines = ask(door, "statement_summary", september)["lines"]
    (spending,) = [line for line in lines if line["key"] == "spending"]
    assert spending["now"] == "195.30", spending
    asked = {**september, "within": "statements", "categories": ["Expenses:Zq:Travel"]}
    rows = ask(door, "transactions", asked)
    assert (rows["total"], rows["sum"]) == (1, "-195.30"), rows
    (hotel,) = rows["entries"]
    assert (hotel["payee"], hotel["amount"], hotel["part"]) == ("Zq Hotel", "-195.30", "-195.30")
    Crawl(door).crawl("statement_summary", september)


HOUSEHOLDS: dict[str, Callable[[Path, FakeClock, pytest.FixtureRequest], list[Doorway]]] = {
    "siblings": _siblings,
    "a month of one's own": _own_month,
    "carried": _carried("plain"),
    "carried, differing from its bank": _carried("differing"),
    "carried, its base far before its bank": _carried("early"),
    "an imported ledger with accounts kept by hand": _based,
    "a wallet counted twice": _wallet,
    "the sample": _sample,
    "a bank writing finer than the cent": _finer,
    "a brokerage whose lots cost half cents": _half_cents,
    "half-even ties both ways, and a debt finer than a cent": _owing_half_cents,
    "money in two currencies": _two_currencies,
    "money in a currency nothing prices": _unpriced_euros,
    "an account kept in euros, which nothing prices": _kept_in_euros,
    "an expense booked in euros at a price": _at_a_price,
    **{name: foreign(text) for name, text in FOREIGN.items()},
}
"""Households beside the crawl's own, each a shape a figure's lead must hold in."""

SAMPLE_PERIODS: list[dict[str, Any]] = [
    {},
    {"from": "2025-01-01", "to": "2025-12-31"},
    {"from": "2026-01-01", "to": "2026-09-30"},
    {"from": "2025-12-31", "to": "2025-12-31"},
]


@pytest.mark.parametrize("build", [_half_cents, _owing_half_cents], ids=["lots", "owing"])
def test_accounts_kinds_add_up_to_the_balance_sheet_at_the_same_scope(
    tmp_path: Path, clock: FakeClock, request: pytest.FixtureRequest, build: Any
) -> None:
    """Every account here is Avery's alone, so her Accounts and her balance sheet are of the
    same accounts: what Accounts' kinds add up to, each the sum of its accounts' balances as
    written, is the sheet's net worth today at market value, to the cent, as both sum the
    same leaves."""
    (door, _) = build(tmp_path, clock, request)
    groups = ask(door, "accounts")["groups"]
    assert all(g["total"] is not None for g in groups), groups
    kinds = sum((Decimal(g["total"]["value"]) for g in groups), Decimal(0))
    sheet = ask(door, "balance_sheet", {"valuation": "market"})
    assert kinds == Decimal(sheet["net_worth"]["end"]["value"]), (kinds, sheet["net_worth"])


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
            return {
                k: without_ids(v)
                for k, v in untold(found).items()
                if k not in {"id", "computed_at"}
            }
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


OVERVIEW: list[tuple[str, dict[str, Any]]] = [("overview", {})]


def test_overview_leads_to_the_viewers_own_rows_alone(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Avery's own month leads to the rows of the accounts Avery alone owns: a journal that let
    in the joint account's tax would not add up to Avery's."""
    own_month(world)
    assert not caught(world, "avery", OVERVIEW)
    within = Disclosure._within

    def with_joint(self: Disclosure, h: Any, narrowed: Any) -> frozenset[str] | None:
        if narrowed is not Within.YOURS:
            return within(self, h, narrowed)
        return frozenset(a.ledger_account for a in self._accounts if self._viewer.id in a.owners)

    monkeypatch.setattr(Disclosure, "_within", with_joint)
    assert caught(world, "avery", OVERVIEW)


def test_what_waits_leads_to_the_viewers_own_desk_alone(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """How many rows wait on Avery's desk leads to those rows: a journal that took every row
    nobody has reviewed, the ledger's own among them, which no desk holds, would not add up."""
    own_month(world)
    assert not caught(world, "avery", OVERVIEW)
    shows = journal._shows

    def every_unreviewed(entry: Entry, show: Show) -> bool:
        return entry.unreviewed if show is Show.REVIEW else shows(entry, show)

    monkeypatch.setattr(journal, "_shows", every_unreviewed)
    assert caught(world, "avery", OVERVIEW)


def test_money_not_placed_leads_to_the_part_not_placed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of a row partly placed, only what waits is money nothing has placed: a journal that
    summed the whole row would not add up to it."""
    own_month(world)
    assert not caught(world, "avery", OVERVIEW)

    def whole(entry: Entry, show: Show) -> Decimal:
        return entry.amount

    monkeypatch.setattr(journal, "_not_placed", whole)
    assert caught(world, "avery", OVERVIEW)


def test_rows_not_placed_are_not_transfers_waiting(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Casey's money out nothing has placed is the one row of a new merchant's, never the
    transfer waiting to be told its other account, which no spending counts either way."""
    assert not caught(world, "casey", OVERVIEW)
    shows = journal._shows

    def with_transfers(entry: Entry, show: Show) -> bool:
        if show is Show.UNPLACED_SPENDING:
            return entry.waits is not None and entry.waits[0] != 0
        return bool(shows(entry, show))

    monkeypatch.setattr(journal, "_shows", with_transfers)
    assert caught(world, "casey", OVERVIEW)


OCTOBER = {"from": "2026-10-01", "to": "2026-10-15"}
STATEMENTS_OF_OCTOBER: list[tuple[str, dict[str, Any]]] = [
    ("statement_summary", OCTOBER),
    ("income_statement", OCTOBER),
]


def test_a_statements_money_not_placed_leads_to_the_part_not_placed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of Avery's windfall, partly placed as a gift, only what waits is money a statement says
    nothing has placed: a journal that summed the whole row would not add up to it."""
    own_month(world)
    assert not caught(world, "avery", STATEMENTS_OF_OCTOBER)

    def whole(entry: Entry, show: Show) -> Decimal:
        return entry.amount

    monkeypatch.setattr(journal, "_not_placed", whole)
    assert caught(world, "avery", STATEMENTS_OF_OCTOBER)


def test_a_statements_rows_not_placed_are_every_row_that_waits(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A statement counts as not placed every row that waits against Review's accounts, the
    transfer waiting to be told its other account among them: a journal of only the rows no
    category was proposed for would leave Casey's transfer out."""
    assert not caught(world, "casey", STATEMENTS_OF_OCTOBER)
    shows = journal._shows

    def categories_alone(entry: Entry, show: Show) -> bool:
        if show is Show.UNPLACED:
            return entry.unresolved is not None
        return bool(shows(entry, show))

    monkeypatch.setattr(journal, "_shows", categories_alone)
    assert caught(world, "casey", STATEMENTS_OF_OCTOBER)


YEARS: list[tuple[str, dict[str, Any]]] = [("year_by_year", {})]


def test_a_years_saved_from_work_leads_to_its_pay_tax_and_spending(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Saved from work is pay less tax and spending: a year whose saved led to its pay and
    spending alone would not add up where Avery paid tax that year."""
    from hearth.categories import Kind
    from hearth.native import statements

    own_month(world)
    assert not caught(world, "avery", YEARS)
    kinds = {**statements.YEAR_KINDS, "saved": ((Kind.PAY, Kind.SPENDING), False)}
    monkeypatch.setattr(statements, "YEAR_KINDS", kinds)
    assert caught(world, "avery", YEARS)


def holdings_caught(doors: list[Doorway]) -> bool:
    """Whether the crawl finds a figure of Holdings, or of an account's page, its lead does
    not add up to, for any of `doors`."""
    for door in doors:
        crawl = Crawl(door)
        try:
            crawl.crawl("holdings")
            for identity in crawl.ids:
                crawl.crawl("account", {"id": identity})
        except AssertionError:
            return True
    return False


def test_a_holdings_units_lead_to_the_units_its_rows_moved(
    tmp_path: Path,
    clock: FakeClock,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sample's monthly purchases each move a few units of a fund: a journal that summed
    what each row moved in money, rather than in units of the security, would not add up to
    what the holding's rows moved."""
    doors = _sample(tmp_path, clock, request)
    assert not holdings_caught(doors)
    moved_on = journal._Reader.moved_on

    def in_money(self: Any, entry: Any, account: Any, commodity: Any, *, cost: bool) -> Any:
        found = moved_on(self, entry, account, commodity, cost=cost)
        return [replace(e, part=e.amount) for e in found]

    monkeypatch.setattr(journal._Reader, "moved_on", in_money)
    assert holdings_caught(doors)


def test_how_a_holding_came_to_be_is_told_only_with_its_transactions(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where everyone shares balances but not transactions, a holding of someone else's says
    what it holds and leads to a total shared without its rows: told how its units came to be,
    the viewer would be led to rows that are not theirs to see."""
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS["everyone shares balances but not transactions"])
    for username, shared in choices.items():
        world.choose(username, shared)
    doors = [doorway(world, viewer) for viewer in household.USERNAMES]
    assert not holdings_caught(doors)
    holdings = importlib.import_module("hearth.disclosure.holdings")

    real = holdings._held

    def always(
        valued: Any, currency: str, names: Any, rows: Any = None, classes: Any = None
    ) -> Any:
        found = real(valued, currency, names, rows, classes)
        return (
            found
            if rows is not None
            else replace(
                found,
                rows=journal.ByRows(found.units, Decimal(0), date(2026, 1, 1), date(2026, 10, 15)),
            )
        )

    monkeypatch.setattr(holdings, "_held", always)
    assert holdings_caught(doors)


def test_a_cost_leads_to_what_its_rows_lots_cost(
    tmp_path: Path,
    clock: FakeClock,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sample's monthly purchases each buy a lot at its own cost: a journal that took
    each row's units for what its lots cost would not add up to a holding's cost, nor to a
    brokerage's on the balance sheet."""
    doors = _sample(tmp_path, clock, request)
    sheets = [("balance_sheet", {"from": "2026-01-01", "to": "2026-09-30", "valuation": "cost"})]

    def anywhere() -> bool:
        if holdings_caught(doors):
            return True
        for door in doors:
            try:
                for screen, given in sheets:
                    Crawl(door).crawl(screen, given)
            except AssertionError:
                return True
        return False

    assert not anywhere()
    moved_of = journal._moved_of

    def in_units(entry: Any, ledger_account: str, commodity: Any, at_cost: Any) -> Decimal:
        found: Decimal = moved_of(entry, ledger_account, commodity, None)
        return found

    monkeypatch.setattr(journal, "_moved_of", in_units)
    assert anywhere()


def openings_apart(door: Doorway) -> dict[str, tuple[str, str]]:
    """Of Avery's 2025 in the imported ledger, why net worth changed by its openings and by its
    moves across the statement's edge, each told apart: what openings brought in, and what
    the journal's rows moved."""
    why = ask(door, "statement_summary", {"from": "2025-01-01", "to": "2025-12-31"})["why"]
    return {
        o["key"]: (o["opened"], o["moved"])
        for o in why["others"]
        if o["key"] in {"opening", "outside"}
    }


def test_why_net_worth_changed_tells_openings_from_rows(
    tmp_path: Path,
    clock: FakeClock,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In the imported ledger, Avery's 2025 opens every account in one entry, which crosses
    the statement's edge to Blake's cash and to the account nobody owns, and pads the wallet
    later. The pad is a row of the openings' line, and the opening entry none; of the moves
    across the edge, the opening entry is none of the rows, and the move to Blake and the seeds
    shared with Blake are, each by what moved Avery's own accounts. What openings brought in
    is the rest of each line, so only the rows' part is the journal's to add up: a journal of
    adjustments that found none, or of moves across that counted both sides, says another
    part, and is told apart from the openings wrongly."""
    (avery, _) = _based(tmp_path, clock, request)
    expected = {"opening": ("0.00", "37.00"), "outside": ("-400.00", "-60.00")}
    assert openings_apart(avery) == expected
    shows, across = journal._shows, journal._Reader.across

    def no_adjustments(entry: Entry, show: Show) -> bool:
        return show is not Show.ADJUSTMENTS and bool(shows(entry, show))

    def both_sides(
        self: Any, entry: Any, within: frozenset[str], place: int, *, market: bool
    ) -> list[Entry]:
        every = frozenset(p.account for p in entry.postings)
        found: list[Entry] = across(self, entry, every, place, market=market)
        return found

    with monkeypatch.context() as patched:
        patched.setattr(journal, "_shows", no_adjustments)
        assert openings_apart(avery) != expected
    with monkeypatch.context() as patched:
        patched.setattr(journal._Reader, "across", both_sides)
        assert openings_apart(avery) != expected


def test_what_openings_brought_in_is_what_crossed_the_edge_as_no_row(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the openings' line brought in that no row is, `opened`, is the rest of its line
    beside its rows, so it adds up whatever the line says: it is held instead to the openings
    the books hold, Avery's investments' opening position among them, which no page tells as
    an account's opening. A statement that told its openings as what entries leave over would
    still add up to its end, and is caught."""
    from hearth.reports import statements as reports
    from hearth.reports.statements import Other

    days = {"from": "2026-01-01", "to": "2026-12-31"}
    year = [("statement_summary", {**days, "valuation": v}) for v in ("cost", "market")]
    assert not caught(world, "avery", year)
    flows = reports.Ledger.flows

    def leftover(told: dict[Other, Decimal]) -> dict[Other, Decimal]:
        opened = told.pop(Other.OPENING, Decimal(0))
        return {**told, Other.ROUNDING: told.get(Other.ROUNDING, Decimal(0)) + opened}

    def as_rounding(self: Any, *args: Any) -> Any:
        found = flows(self, *args)
        return replace(
            found,
            at_cost=leftover(dict(found.at_cost)),
            at_market=leftover(dict(found.at_market)),
        )

    monkeypatch.setattr(reports.Ledger, "flows", as_rounding)
    assert caught(world, "avery", year)


def test_why_saved_from_work_leads_to_its_pay_tax_and_spending(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Why net worth changed says saved from work, which is pay less tax and spending: a lead
    to its pay and spending alone would not add up where Avery paid tax that month."""
    from hearth.native import statements

    own_month(world)
    assert not caught(world, "avery", STATEMENTS_OF_OCTOBER)
    categories = statements._Bridge.categories

    def without_tax(self: Any, *keys: str) -> Any:
        return categories(self, *(k for k in keys if k != "tax"))

    monkeypatch.setattr(statements._Bridge, "categories", without_tax)
    assert caught(world, "avery", STATEMENTS_OF_OCTOBER)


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


IN_KIND_HEAD = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Shares
2026-01-01 open Assets:Blake:Zq:Shares
2026-01-01 open Assets:Avery:Zq:More
2026-01-01 open Equity:Zq:Opening
2026-01-01 open Equity:Zq:Transfers
2026-01-01 open Income:Zq:Gifts
"""

TEN_SHARES = """\
2026-01-02 * "Zq Bought" "Ten shares"
  Assets:Avery:Zq:Shares  10 ZQKD {100.00 USD}
  Equity:Zq:Opening
2026-09-01 price ZQKD 110.00 USD
"""

CASH_FIRST = """\
2026-01-02 * "Zq Opening" "Cash"
  Assets:Avery:Zq:Shares  1000.00 USD
  Equity:Zq:Opening
2026-02-10 * "Zq Gift" "Cash in"
  Assets:Avery:Zq:Shares  50.00 USD
  Income:Zq:Gifts
"""
"""An account that holds money alone for its first two months."""

IN_KIND = {
    "a security given in kind": IN_KIND_HEAD
    + """\
2026-01-02 * "Zq Bought" "Ten shares"
  Assets:Avery:Zq:Shares  10 ZQKD {100.00 USD}
  Equity:Zq:Opening
2026-09-01 price ZQKD 110.00 USD
2026-10-01 * "Zq Gift" "Four shares to Blake"
  Assets:Avery:Zq:Shares  -4 ZQKD {100.00 USD}
  Assets:Blake:Zq:Shares   4 ZQKD {100.00 USD}
2026-10-02 price ZQKD 120.00 USD
""",
    "part of a holding of several lots given in kind": IN_KIND_HEAD
    + """\
2026-01-02 * "Zq Bought" "Ten shares"
  Assets:Avery:Zq:Shares  10 ZQKD {100.00 USD}
  Equity:Zq:Opening
2026-03-02 * "Zq Bought" "Five more, dearer"
  Assets:Avery:Zq:Shares  5 ZQKD {130.00 USD}
  Equity:Zq:Opening
2026-09-01 price ZQKD 110.00 USD
2026-10-01 * "Zq Gift" "Two of each lot to Blake"
  Assets:Avery:Zq:Shares  -2 ZQKD {100.00 USD}
  Assets:Avery:Zq:Shares  -2 ZQKD {130.00 USD}
  Assets:Blake:Zq:Shares   2 ZQKD {100.00 USD}
  Assets:Blake:Zq:Shares   2 ZQKD {130.00 USD}
2026-10-02 price ZQKD 120.00 USD
""",
    "a security given in kind and booked at another cost": IN_KIND_HEAD
    + """\
2026-01-02 * "Zq Bought" "Ten shares"
  Assets:Avery:Zq:Shares  10 ZQKD {100.00 USD}
  Equity:Zq:Opening
2026-09-01 price ZQKD 110.00 USD
2026-10-01 * "Zq Gift" "Four shares to Blake, at what they were worth"
  Assets:Avery:Zq:Shares  -4 ZQKD {100.00 USD}
  Assets:Blake:Zq:Shares   4 ZQKD {110.00 USD}
  Income:Zq:Gifts  -40.00 USD
2026-10-02 price ZQKD 120.00 USD
""",
    "a gift booked at another cost against equity": IN_KIND_HEAD
    + TEN_SHARES
    + """\
2026-10-01 * "Zq Gift" "Four shares to Blake, at their worth"
  Assets:Avery:Zq:Shares  -4 ZQKD {100.00 USD}
  Assets:Blake:Zq:Shares   4 ZQKD {110.00 USD}
  Equity:Zq:Transfers  -40.00 USD
""",
    "gifts on a period's first and last day": IN_KIND_HEAD
    + TEN_SHARES
    + """\
2026-09-01 * "Zq Gift" "One on the first"
  Assets:Avery:Zq:Shares  -1 ZQKD {100.00 USD}
  Assets:Blake:Zq:Shares   1 ZQKD {100.00 USD}
2026-09-30 * "Zq Gift" "One on the last"
  Assets:Avery:Zq:Shares  -1 ZQKD {100.00 USD}
  Assets:Blake:Zq:Shares   1 ZQKD {100.00 USD}
""",
    "shares bought and given the same day": IN_KIND_HEAD
    + TEN_SHARES
    + """\
2026-10-01 * "Zq Bought" "Two more"
  Assets:Avery:Zq:Shares  2 ZQKD {112.00 USD}
  Equity:Zq:Opening
2026-10-01 * "Zq Gift" "The two to Blake"
  Assets:Avery:Zq:Shares  -2 ZQKD {112.00 USD}
  Assets:Blake:Zq:Shares   2 ZQKD {112.00 USD}
""",
    "a true opening beside a gift": IN_KIND_HEAD
    + TEN_SHARES
    + """\
2026-10-01 * "Zq Opening" "Blake's own shares"
  Assets:Blake:Zq:Shares  3 ZQKD {90.00 USD}
  Equity:Zq:Opening
2026-10-01 * "Zq Gift" "Four to Blake"
  Assets:Avery:Zq:Shares  -4 ZQKD {100.00 USD}
  Assets:Blake:Zq:Shares   4 ZQKD {100.00 USD}
""",
    "shares moved between two of Avery's own accounts at a new cost": IN_KIND_HEAD
    + TEN_SHARES
    + """\
2026-10-01 * "Zq Move" "Four to the other account, basis up"
  Assets:Avery:Zq:Shares  -4 ZQKD {100.00 USD}
  Assets:Avery:Zq:More     4 ZQKD {110.00 USD}
  Equity:Zq:Transfers  -40.00 USD
""",
    "shares moved into the account's own sub-account at a new cost": IN_KIND_HEAD
    + "2026-01-01 open Assets:Avery:Zq:Shares:Sub\n"
    + TEN_SHARES
    + """\
2026-10-01 * "Zq Move" "Into the sub-account, basis up"
  Assets:Avery:Zq:Shares      -4 ZQKD {100.00 USD}
  Assets:Avery:Zq:Shares:Sub   4 ZQKD {110.00 USD}
  Equity:Zq:Transfers  -40.00 USD
""",
    "a long and a short opened together": IN_KIND_HEAD
    + """\
2026-01-02 * "Zq Opening" "Long and short"
  Assets:Avery:Zq:Shares  10 ZQKD {100.00 USD}
  Assets:Avery:Zq:More    -5 ZQKD {100.00 USD}
  Equity:Zq:Opening
2026-09-01 price ZQKD 110.00 USD
2026-10-01 * "Zq Opening" "Blake long, Avery short"
  Assets:Blake:Zq:Shares  3 ZQKD {100.00 USD}
  Assets:Avery:Zq:More   -3 ZQKD {100.00 USD}
  Equity:Zq:Opening
""",
    "a split moved across accounts": IN_KIND_HEAD
    + TEN_SHARES
    + """\
2026-10-01 * "Zq Split" "Two for one, moved"
  Assets:Avery:Zq:Shares  -10 ZQKD {100.00 USD}
  Assets:Blake:Zq:Shares   20 ZQKD {50.00 USD}
""",
    "euros held a while": IN_KIND_HEAD
    + CASH_FIRST
    + """\
2026-03-01 price EUR 1.10 USD
2026-03-15 * "Zq Gift" "Euros"
  Assets:Avery:Zq:Shares  20.00 EUR @ 1.10 USD
  Income:Zq:Gifts  -22.00 USD
2026-06-15 * "Zq Changed" "Euros to dollars"
  Assets:Avery:Zq:Shares  -20.00 EUR @ 1.20 USD
  Assets:Avery:Zq:Shares  24.00 USD
""",
    "euros nothing converts, held a while": IN_KIND_HEAD
    + CASH_FIRST
    + """\
2026-03-15 * "Zq Gift" "Euros"
  Assets:Avery:Zq:Shares  20.00 EUR
  Income:Zq:Gifts  -20.00 EUR
2026-06-15 * "Zq Changed" "Euros to dollars"
  Assets:Avery:Zq:Shares  -20.00 EUR @ 1.20 USD
  Assets:Avery:Zq:Shares  24.00 USD
""",
    "euros before any euro price": IN_KIND_HEAD
    + """\
2026-01-02 * "Zq Opening" "Cash"
  Assets:Avery:Zq:Shares  1000.00 USD
  Equity:Zq:Opening
2026-02-15 * "Zq Gift" "Euros, unpriced then"
  Assets:Avery:Zq:Shares  20.00 EUR
  Income:Zq:Gifts  -20.00 EUR
2026-04-01 price EUR 1.10 USD
2026-06-15 * "Zq Changed" "Euros to dollars"
  Assets:Avery:Zq:Shares  -20.00 EUR @ 1.20 USD
  Assets:Avery:Zq:Shares  24.00 USD
""",
    "euros in its opening": IN_KIND_HEAD
    + """\
2026-01-02 * "Zq Opening" "Cash and euros"
  Assets:Avery:Zq:Shares  1000.00 USD
  Assets:Avery:Zq:Shares  20.00 EUR @ 1.10 USD
  Equity:Zq:Opening  -1022.00 USD
2026-03-01 price EUR 1.10 USD
2026-06-15 * "Zq Changed" "Euros to dollars"
  Assets:Avery:Zq:Shares  -20.00 EUR @ 1.20 USD
  Assets:Avery:Zq:Shares  24.00 USD
2026-08-10 * "Zq Gift" "Cash after"
  Assets:Avery:Zq:Shares  25.00 USD
  Income:Zq:Gifts
""",
    "a buy after a cash-only stretch": IN_KIND_HEAD
    + CASH_FIRST
    + """\
2026-06-15 * "Zq Bought" "Five"
  Assets:Avery:Zq:Shares  5 ZQKD {100.00 USD}
  Assets:Avery:Zq:Shares  -500.00 USD
2026-07-01 price ZQKD 110.00 USD
2026-09-01 price ZQKD 120.00 USD
""",
    "a dividend in cash while holding": IN_KIND_HEAD
    + CASH_FIRST
    + """\
2026-03-15 * "Zq Bought" "Ten"
  Assets:Avery:Zq:Shares  10 ZQKD {50.00 USD}
  Assets:Avery:Zq:Shares  -500.00 USD
2026-04-01 price ZQKD 55.00 USD
2026-05-15 * "Zq Dividend" "Cash"
  Assets:Avery:Zq:Shares  12.34 USD
  Income:Zq:Gifts
""",
    "shares sold within the same account, cash only now": IN_KIND_HEAD
    + TEN_SHARES
    + """\
2026-10-01 * "Zq Sold" "All ten, for cash in the account"
  Assets:Avery:Zq:Shares  -10 ZQKD {100.00 USD} @ 120.00 USD
  Assets:Avery:Zq:Shares  1200.00 USD
  Income:Zq:Gifts  -200.00 USD
""",
    "shares moved between two of Avery's own accounts": IN_KIND_HEAD
    + TEN_SHARES
    + """\
2026-10-01 * "Zq Move" "Four to the other account"
  Assets:Avery:Zq:Shares  -4 ZQKD {100.00 USD}
  Assets:Avery:Zq:More     4 ZQKD {100.00 USD}
""",
}
"""Shares Avery gives Blake in kind, each account its own member's: all of one lot; two of
each of two lots; and four booked on arrival at what they were worth that day, the gain over
what they cost booked as a gift."""


def in_kind(tmp_path: Path, clock: FakeClock, text: str) -> FirstDay:
    """`text` as the household's ledger, each member claiming their own shares."""
    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(text)
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        for name, owner, called in (
            ("Assets:Avery:Zq:Shares", "avery", "Avery shares"),
            ("Assets:Blake:Zq:Shares", "blake", "Blake shares"),
            ("Assets:Avery:Zq:More", "avery", "Avery more"),
            ("Assets:Avery:Zq:Shares:Sub", "avery", "Avery sub"),
        ):
            if f"open {name}\n" not in text:
                continue
            claim(
                conn,
                ledger_account=name,
                name=called,
                owners=[fresh.member_ids[owner]],
                now=clock(),
            )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
    return fresh


def _in_kind(text: str) -> Callable[[Path, FakeClock, pytest.FixtureRequest], list[Doorway]]:
    def build_it(
        tmp_path: Path, clock: FakeClock, _request: pytest.FixtureRequest
    ) -> list[Doorway]:
        fresh = in_kind(tmp_path, clock, text)
        return [Doorway(fresh.settings, fresh.bookkeeper, v) for v in ("avery", "blake")]

    return build_it


HOUSEHOLDS.update({name: _in_kind(text) for name, text in IN_KIND.items()})

NO_LOT_REPRICED = (
    IN_KIND_HEAD
    + """\
2026-01-02 * "Zq Bought" "No lot"
  Assets:Avery:Zq:Shares  10 ZQKD @ 100.00 USD
  Equity:Zq:Opening  -1000.00 USD
2026-09-01 price ZQKD 110.00 USD
2026-10-01 * "Zq Gift" "Four, no lot, repriced"
  Assets:Avery:Zq:Shares  -4 ZQKD @ 100.00 USD
  Assets:Blake:Zq:Shares   4 ZQKD @ 110.00 USD
  Equity:Zq:Transfers  -40.00 USD
"""
)
"""Avery's ten shares held with no lot, four moved to Blake at a new price against equity:
the four keep what they cost in Avery's account, as ``docs/reports.md`` says of a holding with
no lot moved between two accounts in one entry."""
HOUSEHOLDS["a holding with no lot moved and repriced against equity"] = _in_kind(NO_LOT_REPRICED)


@pytest.mark.parametrize("viewer", ["avery", "blake"])
def test_a_holding_with_no_lot_moved_keeps_what_it_cost(
    tmp_path: Path, clock: FakeClock, viewer: str
) -> None:
    """Moved against equity, the four shares are an opening, which at cost is what they cost
    in Avery's account, 400.00, whatever price Blake's side books: every figure of the
    statements leads to what makes it up, the crawl's own sum of what crossed the edge among
    them."""
    fresh = in_kind(tmp_path, clock, NO_LOT_REPRICED)
    door = Doorway(fresh.settings, fresh.bookkeeper, viewer)
    given = {"from": "2026-09-01", "to": "2026-10-15", "valuation": "cost"}
    why = ask(door, "statement_summary", given)["why"]
    (outside,) = [o for o in why["others"] if o["key"] == "outside"]
    assert outside["opened"] == ("-400.00" if viewer == "avery" else "400.00"), outside
    crawl = Crawl(door)
    for period in PERIODS:
        for valuation in ("cost", "market"):
            crawl.crawl("statement_summary", {**period, "valuation": valuation})
            crawl.crawl("balance_sheet", {**period, "valuation": valuation})


@pytest.mark.parametrize(
    ("name", "viewer", "valuation", "moved"),
    [
        ("a security given in kind", "avery", "cost", "-400.00"),
        ("a security given in kind", "avery", "market", "-440.00"),
        ("a security given in kind", "blake", "cost", "400.00"),
        ("a security given in kind", "blake", "market", "440.00"),
        ("part of a holding of several lots given in kind", "avery", "cost", "-460.00"),
        ("part of a holding of several lots given in kind", "avery", "market", "-440.00"),
        ("part of a holding of several lots given in kind", "blake", "cost", "460.00"),
        ("a security given in kind and booked at another cost", "avery", "cost", "-400.00"),
        ("a security given in kind and booked at another cost", "avery", "market", "-440.00"),
        ("a security given in kind and booked at another cost", "blake", "cost", "440.00"),
        ("a security given in kind and booked at another cost", "blake", "market", "440.00"),
    ],
)
def test_a_security_moved_in_kind_across_the_edge_is_a_row_of_what_moved(
    tmp_path: Path, clock: FakeClock, name: str, viewer: str, valuation: str, moved: str
) -> None:
    """Shares moved in kind across a statement's edge move what the statement's own ledger
    values them at: at cost what they cost, the lots given up for the giver and as they are
    booked on arrival for the receiver; at market value what they were worth that day. So why
    net worth changed tells it all as moved across the edge, leading to the row, and nothing
    as opened; and the row says only what moved on the viewer's own account."""
    fresh = in_kind(tmp_path, clock, IN_KIND[name])
    door = Doorway(fresh.settings, fresh.bookkeeper, viewer)
    given = {"from": "2026-09-01", "to": "2026-10-15", "valuation": valuation}
    why = ask(door, "statement_summary", given)["why"]
    (outside,) = [o for o in why["others"] if o["key"] == "outside"]
    assert (outside["amount"], outside["moved"], outside["opened"]) == (moved, moved, "0.00")
    days = {"from": given["from"], "to": given["to"]}
    rows = ask(door, "transactions", {**days, "within": "across", "valuation": valuation})
    (row,) = rows["entries"]
    assert Decimal(row["part"]) == Decimal(moved), row
    (shares,) = row["accounts"]
    assert shares["name"] == f"{viewer.title()} shares", row
    assert row["sides"] == [], row
    Crawl(door).crawl("statement_summary", given)


def test_the_moves_across_are_valued_as_the_statement_asks(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A journal of the moves across valued at cost under a statement valued at market would
    not add up to its line: the crawl catches it."""
    fresh = in_kind(tmp_path, clock, IN_KIND["a security given in kind"])
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    given = {"from": "2026-09-01", "to": "2026-10-15", "valuation": "market"}
    Crawl(door).crawl("statement_summary", given)
    across = journal._Reader.across

    def at_cost(self: Any, entry: Any, within: Any, place: int, *, market: bool) -> Any:
        found: Any = across(self, entry, within, place, market=False)
        return found

    monkeypatch.setattr(journal._Reader, "across", at_cost)
    with pytest.raises(AssertionError):
        Crawl(door).crawl("statement_summary", given)


def test_the_moves_across_without_a_valuation_are_at_market_value_and_none_else_is_taken(
    tmp_path: Path, clock: FakeClock
) -> None:
    """An ask of the moves across that names no valuation, as an app told an older lead would
    send, is at market value, as a statement is unless told; a valuation of any other journal,
    or any other word, is no ask at all."""
    fresh = in_kind(tmp_path, clock, IN_KIND["a security given in kind"])
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    days = {"from": "2026-09-01", "to": "2026-10-15"}
    plain = ask(door, "transactions", {**days, "within": "across"})
    market = ask(door, "transactions", {**days, "within": "across", "valuation": "market"})
    assert plain == market
    assert plain["sum"] == "-440.00"
    for wrong in (
        {**days, "within": "statements", "valuation": "cost"},
        {**days, "valuation": "cost"},
        {**days, "within": "across", "valuation": "worth"},
    ):
        assert ask(door, "transactions", wrong) == {"state": "missing"}, wrong


HALF_CENTS = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Broker
2026-01-01 open Assets:Avery:Zq:Checking USD
2026-01-01 open Equity:Zq:Opening
2026-01-02 * "Zq Opening" "One share it held"
  Assets:Avery:Zq:Broker  1 ZQCT {10.005 USD}
  Equity:Zq:Opening
2026-01-02 * "Zq Opening" "Cash"
  Assets:Avery:Zq:Checking  100.00 USD
  Equity:Zq:Opening
2026-09-10 * "Zq Broker" "One more share"
  Assets:Avery:Zq:Broker  1 ZQCT {20.005 USD}
  Assets:Avery:Zq:Checking  -20.005 USD
2026-10-01 price ZQCT 25.00 USD
"""


def half_cents(tmp_path: Path, clock: FakeClock) -> Doorway:
    """Avery's brokerage, which opened with a share that cost 10.005 and bought another for
    20.005: each part rounds down to the even cent, their whole up, so the parts as each is
    rounded add to a cent less than the cost as written."""
    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(HALF_CENTS)
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        for name, called in (
            ("Assets:Avery:Zq:Broker", "Broker"),
            ("Assets:Avery:Zq:Checking", "Checking"),
        ):
            claim(
                conn,
                ledger_account=name,
                name=called,
                owners=[fresh.member_ids["avery"]],
                now=clock(),
            )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None
    return Doorway(fresh.settings, fresh.bookkeeper, "avery")


def test_what_a_holding_opened_with_and_its_rows_add_up_to_its_cost_as_written(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its cost is 30.01, what its rows moved 20.00 (20.005 to the even cent), so what it opened
    with is written 10.01: the two add up to the cost beside them, and the opening is within a
    cent of the 10.005 it was. A journal that took a row's units for its lots' cost is caught."""
    door = half_cents(tmp_path, clock)
    (account,) = ask(door, "holdings")["accounts"]
    (share,) = [h for h in account["held"] if h["symbol"] == "ZQCT"]
    assert (share["cost"], share["opened"]["cost"], share["moved"]["cost"]) == (
        "30.01",
        "10.01",
        "20.00",
    )
    assert not holdings_caught([door])
    moved_of = journal._moved_of

    def in_units(entry: Any, ledger_account: str, commodity: Any, at_cost: Any) -> Decimal:
        found: Decimal = moved_of(entry, ledger_account, commodity, None)
        return found

    monkeypatch.setattr(journal, "_moved_of", in_units)
    assert holdings_caught([door])


@pytest.mark.parametrize("way", ["defaults", "balances only"])
def test_what_a_receiver_is_told_of_a_gift_in_kind_says_nothing_else_of_the_givers(
    tmp_path: Path, clock: FakeClock, way: str
) -> None:
    """Two households alike but for what else Avery holds, another lot of the shares and a
    second security, before giving Blake the same four shares: Blake, who does not own Avery's
    account, is told the gift as it sits in Blake's own account, and nothing of Avery's other
    lots, what is left or what else is held rides along; shown Avery's balances alone, only
    those balances and holdings differ."""
    from datetime import UTC, datetime

    from hearth import sharing as hs
    from tests.native.test_balance_disagreements import WAYS, answers, differences, shares_it

    plain = IN_KIND["a security given in kind"]
    more = plain.replace(
        "2026-09-01 price ZQKD 110.00 USD\n",
        "2026-01-01 commodity ZQOT\n"
        '2026-03-02 * "Zq Bought" "Seven more, cheaper"\n'
        "  Assets:Avery:Zq:Shares  7 ZQKD {90.00 USD}\n"
        "  Equity:Zq:Opening\n"
        '2026-03-03 * "Zq Bought" "Another security"\n'
        "  Assets:Avery:Zq:Shares  3 ZQOT {50.00 USD}\n"
        "  Equity:Zq:Opening\n"
        "2026-09-01 price ZQKD 110.00 USD\n",
    )
    assert more != plain
    doors = []
    for name, text in (("plain", plain), ("more", more)):
        fresh = in_kind(tmp_path / name, clock, text)
        conn = fresh.connect()
        try:
            for facet in Facet:
                hs.choose(
                    conn,
                    fresh.member_ids["avery"],
                    facet,
                    shared=facet in WAYS[way],
                    now=datetime(2026, 10, 15, tzinfo=UTC),
                )
        finally:
            conn.close()
        fresh.bookkeeper.recompute(wait=True)
        doors.append(Doorway(fresh.settings, fresh.bookkeeper, "blake"))
    # Shown Avery's balances, Blake is asked of each security Avery holds as well: only the
    # asks both households are asked are compared, and those of Avery's balances may differ.
    plain_asks = {(screen, repr(given)): told for screen, given, told in answers(doors[0])}
    more_asks = {(screen, repr(given)): told for screen, given, told in answers(doors[1])}
    if Facet.ACCOUNT_BALANCES not in WAYS[way]:
        assert plain_asks.keys() == more_asks.keys()
    told = [
        f"{screen} {given} {path}"
        for (screen, given) in sorted(plain_asks.keys() & more_asks.keys())
        for path in differences(plain_asks[screen, given], more_asks[screen, given])
        if not shares_it(WAYS[way], screen, path)
        # What an account holds goes with its balance, on Holdings and on its own page.
        and not (
            Facet.ACCOUNT_BALANCES in WAYS[way]
            and (screen == "holdings" or path.startswith("/held/"))
        )
    ]
    assert not told, told
    days = {"from": "2026-09-01", "to": "2026-10-15"}
    for valuation, gift in (("cost", "400.00"), ("market", "440.00")):
        for door in doors:
            rows = ask(door, "transactions", {**days, "within": "across", "valuation": valuation})
            (row,) = rows["entries"]
            assert row["part"] == gift, (way, valuation, row)
            assert [a["name"] for a in row["accounts"]] == ["Blake shares"], row


@pytest.mark.parametrize("viewer", ["avery", "blake"])
@pytest.mark.parametrize("valuation", ["cost", "market"])
def test_a_move_in_kind_with_an_equity_posting_is_an_opening(
    tmp_path: Path, clock: FakeClock, viewer: str, valuation: str
) -> None:
    """Pins a limit: shares moved in kind at a new cost on arrival against equity, a basis
    stepped up, have an equity posting, so they are an opening by the one rule of what an
    opening is (``reports.entries.opens``), told as one on both sides at both valuations: all
    `opened`, nothing `moved`, its figures adding up. Telling such a move as a row needs that
    rule refined without breaking a true opening, which an earlier attempt did."""
    fresh = in_kind(tmp_path, clock, IN_KIND["a gift booked at another cost against equity"])
    door = Doorway(fresh.settings, fresh.bookkeeper, viewer)
    given = {"from": "2026-09-01", "to": "2026-10-15", "valuation": valuation}
    why = ask(door, "statement_summary", given)["why"]
    (outside,) = [o for o in why["others"] if o["key"] == "outside"]
    assert Decimal(outside["moved"]) == 0, outside
    assert Decimal(outside["opened"]) == Decimal(outside["amount"]) != 0, outside
    Crawl(door).crawl("statement_summary", given)


def test_what_changing_euros_back_gained_is_a_part_of_the_balance_no_row_holds(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Twenty euros come in at 1.10 and go back at 1.20: the journal tells them as rows of
    22.00 and 0.00, by what they weighed, while the account's dollars grew by 2.00 more. Each
    day it held euros its balance is what prices make of it; from the day it changed them back
    its balance is its opening, its rows and that 2.00, told as its own part; and no running
    balance of its dollars alone is told, as one would have been false while it held euros."""
    fresh = in_kind(tmp_path, clock, IN_KIND["euros held a while"])
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    ids = {a["name"]: a["id"] for g in ask(door, "accounts")["groups"] for a in g["accounts"]}
    page = ask(door, "account", {"id": ids["Avery shares"]})
    balance = page["account"]["balance"]
    assert (balance["value"], balance["securities"]) == ("1074.00", False), balance
    assert balance["leads"]["value"]["parts"]["exchanged"] == "2.00", balance["leads"]
    held = {p["day"]: (p["securities"], p["leads"]["value"]) for p in page["balances"]}
    assert held["2026-04-30"] == (True, {"why": "prices"}), held
    assert held["2026-02-28"][1]["parts"].get("exchanged") is None, held
    assert held["2026-06-15"][1]["parts"]["exchanged"] == "2.00", held
    rows = ask(door, "transactions", {"account": ids["Avery shares"], "from": "2026-01-01"})
    assert rows["entries"]
    assert all(e["balance"] is None for e in rows["entries"]), rows


def test_euros_nothing_weighs_leave_later_balances_with_nothing_that_adds_up(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Euros that came in at no price, which nothing converts, are in no row's sum: what they
    gained or lost as they went back for dollars is not known, so a balance after leads to no
    rows that would add up to it, but says why."""
    fresh = in_kind(tmp_path, clock, IN_KIND["euros nothing converts, held a while"])
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    ids = {a["name"]: a["id"] for g in ask(door, "accounts")["groups"] for a in g["accounts"]}
    page = ask(door, "account", {"id": ids["Avery shares"]})
    assert page["account"]["balance"]["leads"]["value"] == {"why": "exchanged"}
    held = {p["day"]: p["leads"]["value"] for p in page["balances"]}
    assert "parts" in held["2026-02-28"], held
    assert held["2026-06-15"] == {"why": "exchanged"}, held


def test_an_account_holding_shares_today_tells_its_money_only_days_by_its_rows(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The rule holds whatever an account holds today: an account that bought shares after two
    months of money alone, and holds them still, has an opening, and those months are its
    opening and rows; the days it held shares are what prices make of it."""
    fresh = in_kind(tmp_path, clock, IN_KIND["a dividend in cash while holding"])
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    ids = {a["name"]: a["id"] for g in ask(door, "accounts")["groups"] for a in g["accounts"]}
    page = ask(door, "account", {"id": ids["Avery shares"]})
    assert page["opening"] is not None
    assert page["account"]["balance"]["securities"] is True
    kinds = {
        (p["securities"], "parts" if "parts" in p["leads"]["value"] else p["leads"]["value"]["why"])
        for p in page["balances"]
    }
    assert kinds == {(False, "parts"), (True, "prices")}, kinds


def test_an_account_that_held_shares_tells_no_running_balance_of_its_money_alone(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery's account held ten shares until it sold them for cash in the account: a running
    balance of its money alone would be false on every day it held them, so none is told; each
    day it held them its balance is what prices make of it, and each day it held only money,
    today's among them, its opening and its rows, which then make it up."""
    fresh = in_kind(tmp_path, clock, IN_KIND["shares sold within the same account, cash only now"])
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    ids = {a["name"]: a["id"] for g in ask(door, "accounts")["groups"] for a in g["accounts"]}
    page = ask(door, "account", {"id": ids["Avery shares"]})
    assert page["opening"] is not None
    # What of its rows waits on review is a count of rows, as true as ever.
    assert page["on_review"] is not None
    assert page["account"]["balance"]["securities"] is False
    assert "parts" in page["account"]["balance"]["leads"]["value"]
    kinds = {
        (
            p["securities"],
            "parts" if "parts" in p["leads"]["value"] else p["leads"]["value"].get("why"),
        )
        for p in page["balances"]
    }
    assert kinds == {(True, "prices"), (False, "parts")}, kinds
    rows = ask(door, "transactions", {"account": ids["Avery shares"], "from": "2026-01-01"})
    assert rows["entries"]
    assert all(e["balance"] is None for e in rows["entries"]), rows
    Crawl(door).crawl("account", {"id": ids["Avery shares"]})


EUROS_THEN_COUNTED = (
    IN_KIND_HEAD
    + "2026-01-01 open Equity:Zq:Counted\n"
    + CASH_FIRST
    + """\
2026-03-01 price EUR 1.10 USD
2026-03-15 * "Zq Gift" "Euros"
  Assets:Avery:Zq:Shares  20.00 EUR @ 1.10 USD
  Income:Zq:Gifts  -22.00 USD
2026-06-15 * "Zq Changed" "Euros to dollars"
  Assets:Avery:Zq:Shares  -20.00 EUR @ 1.20 USD
  Assets:Avery:Zq:Shares  24.00 USD
2026-07-01 * "Zq Count" "Counted"
  balance: "count"
  Assets:Avery:Zq:Shares  6.00 USD
  Equity:Zq:Counted
2026-08-10 * "Zq Gift" "Cash after"
  Assets:Avery:Zq:Shares  25.00 USD
  Income:Zq:Gifts
"""
)
"""Avery's account holds euros a while, changes them back, and is then counted, which its
running balance starts again from (`EntryIndex.Account.restart`); then cash comes in. A count
is hearth's for an account a member named, written here into a ledger only to make one."""


def test_a_running_balance_is_told_again_from_a_restart_after_other_money(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Whether an account held anything but its own money is asked only of the days its running
    balance would tell: from the day it starts again on, so euros held before a count say
    nothing of the balance after it, which is told."""
    fresh = in_kind(tmp_path, clock, EUROS_THEN_COUNTED)
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    ids = {a["name"]: a["id"] for g in ask(door, "accounts")["groups"] for a in g["accounts"]}
    page = ask(door, "account", {"id": ids["Avery shares"]})
    assert page["opening"]["since"] == "count", page["opening"]
    rows = ask(door, "transactions", {"account": ids["Avery shares"], "from": "2026-07-01"})
    assert [(e["date"], e["balance"]) for e in rows["entries"]] == [("2026-08-10", "1105.00")]


@pytest.mark.parametrize(
    "way",
    [
        "defaults",
        "balances only",
        "transactions only",
        "transactions and categories",
        "balances and transactions",
        "everything",
    ],
)
def test_whether_an_account_held_shares_is_told_only_with_how_its_balance_came_to_be(
    tmp_path: Path, clock: FakeClock, way: str
) -> None:
    """Whether Avery's account ever held a security, told by a running balance there or not
    and by which kind of lead each day of its balance has, is told only to whoever may see how
    its balance came to be: Blake, shown only its balances or only its transactions, is told
    alike of the account that held shares and of one that never did, which end alike."""
    from datetime import UTC, datetime

    from hearth import sharing as hs
    from tests.native.test_balance_disagreements import WAYS

    held = IN_KIND["shares sold within the same account, cash only now"]
    never = (
        IN_KIND_HEAD
        + """\
2026-01-02 * "Zq Opening" "Cash"
  Assets:Avery:Zq:Shares  1000.00 USD
  Equity:Zq:Opening
2026-10-01 * "Zq Gift" "Cash in the account"
  Assets:Avery:Zq:Shares  200.00 USD
  Income:Zq:Gifts  -200.00 USD
"""
    )
    told: list[tuple[object, ...] | None] = []
    for name, text in (("held", held), ("never", never)):
        fresh = in_kind(tmp_path / name, clock, text)
        conn = fresh.connect()
        try:
            for facet in Facet:
                hs.choose(
                    conn,
                    fresh.member_ids["avery"],
                    facet,
                    shared=facet in WAYS[way],
                    now=datetime(2026, 10, 15, tzinfo=UTC),
                )
        finally:
            conn.close()
        fresh.bookkeeper.recompute(wait=True)
        door = Doorway(fresh.settings, fresh.bookkeeper, "blake")
        groups: list[dict[str, Any]] = ask(door, "accounts")["groups"]
        listed = {a["name"]: a["id"] for g in groups for a in g["accounts"]}
        if "Avery shares" not in listed:
            told.append(None)
            continue
        page = ask(door, "account", {"id": listed["Avery shares"]})
        rows = ask(door, "transactions", {"account": listed["Avery shares"], "from": "2026-01-01"})
        told.append(
            (
                page.get("opening") is not None,
                (page["account"].get("balance") or {}).get("securities"),
                tuple(
                    (p.get("securities"), json.dumps(p.get("leads"), sort_keys=True))
                    for p in page.get("balances") or []
                ),
                any(e.get("balance") is not None for e in rows.get("entries", [])),
            )
        )
    shares = WAYS[way]
    if Facet.ACCOUNT_BALANCES in shares and Facet.TRANSACTIONS in shares:
        # Shown how its balance came to be, Blake is told the shares, as Avery is.
        assert told[0] != told[1], told
    else:
        assert told[0] == told[1], (way, told)


def told(
    entries: list[dict[str, Any]], narrowed: list[str], left_out: list[Any], given: Any
) -> None:
    """A journal narrowed to categories lists a row only for a side of it on one of them
    (``docs/native.md``, "A row of a narrowed journal"), and counts in `left_out`, once per
    row and currency, every row it lists wholly or partly in a currency nothing converts."""

    def wanted(name: str | None) -> bool:
        return name is not None and any(name == c or name.startswith(f"{c}:") for c in narrowed)

    counted: Counter[str] = Counter()
    for entry in entries:
        sides = entry["sides"]
        assert any(wanted((s.get("category") or {}).get("name")) for s in sides), (given, entry)
        shown = {s["currency"] for s in sides if s.get("currency")}
        if entry.get("currency"):
            shown.add(entry["currency"])
        counted.update(shown)
        # Its sides in each currency nothing converts add up to nothing: every leg that paid
        # them and every category's part, the categories asked or not, as in the journal's.
        for currency in {s["currency"] for s in sides if s.get("currency")}:
            moved = sum(
                (Decimal(s["amount"]) for s in sides if s.get("currency") == currency), Decimal(0)
            )
            assert moved == 0, (given, entry, currency)
    assert dict(counted) == {item["currency"]: item["rows"] for item in left_out}, (given, left_out)


class Under:
    """A doorway asked as the app asks it under one choice of whose money: every screen that
    narrows is asked with its token, and every answer is held to it: it says the choice is the
    one chosen, and every lead it gives, to rows or to a sheet, asks the same narrowing."""

    def __init__(self, door: Doorway, choice: dict[str, Any]) -> None:
        self.door = door
        self.whose: str = choice["key"]
        self.label: str = choice["label"]
        self.narrowing = {name for name, screen in SCREENS.items() if screen.narrows}

    def answer(self, ask: str, given: dict[str, Any] | None = None) -> dict[str, Any]:
        given = dict(given or {})
        if ask in self.narrowing:
            assert given.setdefault("whose", self.whose) == self.whose, (ask, given)
        found: dict[str, Any] = self.door.answer(ask, given)
        if ask in self.narrowing and found["state"] == "ready":
            assert found["whose"]["chosen"] == self.whose, (ask, given)
            for asked in found.get("asks", []):
                assert asked.get("whose") == self.whose, (ask, asked)
            for sheet in sheets(found):
                assert sheet.get("whose") == self.whose, (ask, sheet)
        return found


def sheets(answer: Any) -> Iterator[dict[str, Any]]:
    """Every balance sheet a lead of `answer` asks for."""
    if isinstance(answer, list):
        for item in answer:
            yield from sheets(item)
    elif isinstance(answer, dict):
        if isinstance(answer.get("sheet"), dict):
            yield answer["sheet"]
        for value in answer.values():
            yield from sheets(value)


WHOSE_SCENARIOS = (
    "defaults",
    "everyone shares everything",
    "blake shares detail but no totals",
    "everyone shares transactions but not balances",
)
"""Sharing under which each viewer is offered a different set of choices to crawl."""


@pytest.mark.parametrize("scenario", WHOSE_SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_under_every_choice_every_figure_leads_to_exactly_what_makes_it_up(
    world: World, scenario: str, viewer: str
) -> None:
    """Narrowed to any part a viewer may choose, every figure still leads to exactly what
    makes it up, every lead asks the same narrowing, and the journal it leads to adds up to
    the figure clicked (``docs/native.md``, "Whose money")."""
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)
    door = doorway(world, viewer)
    offered = ask(door, "overview")["whose"]["choices"]
    for choice in offered[1:]:
        walk(Under(door, choice))  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["money in two currencies", "carried", "the sample"])
def test_under_every_choice_every_figure_leads_to_what_makes_it_up_in_other_households(
    tmp_path: Path, clock: FakeClock, request: pytest.FixtureRequest, name: str
) -> None:
    """Under every choice, in a household with money in two currencies, one carried on from
    its own ledger, and the sample: every figure, in every currency, leads to what makes it
    up."""
    periods = SAMPLE_PERIODS if name == "the sample" else PERIODS
    for door in HOUSEHOLDS[name](tmp_path / "household", clock, request):
        for choice in ask(door, "overview")["whose"]["choices"][1:]:
            walk(Under(door, choice), periods)  # type: ignore[arg-type]
