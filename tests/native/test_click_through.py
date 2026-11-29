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
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from hearth.disclosure import Filter
from hearth.disclosure.journal import Entry, Opening, Show
from hearth.native.doorway import Doorway
from hearth.review.ids import says
from hearth.review.rulings import Action, Part, RulingStore, Scope
from hearth.sharing import DEFAULT_SHARED
from tests import household
from tests.conftest import World
from tests.firstday import FirstDay
from tests.native.test_doorway import STATEMENT_PERIODS
from tests.test_by_hand import DAY, count, enter, wallet  # noqa: F401
from tests.test_privacy_boundary import SCENARIOS

journal = importlib.import_module("hearth.disclosure.journal")
"""The journal's module, which `hearth.disclosure`'s `journal` view shadows by name."""

FIGURE = re.compile(r"-?\d+(\.\d+)?")
"""A figure as the doorway writes one: money, units, a price or a rate, as a decimal string."""

NOT_FIGURES = frozenset({"id", "mask", "key", "name", "label", "symbol", "ticker"})
"""Keys whose values are never figures, however they read."""

COUNTS = frozenset({"rows", "waiting"})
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
        for top in ("assets", "liabilities")
        for beneath in ("/children/*", "/children/*/children/*")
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
    ("overview", "/net_worth/over_year"): (
        "of: net worth less its point a year before, once the history sends that day (3b)"
    ),
    ("overview", "/net_worth/since_month_start"): (
        "of: net worth less last month's end, wherever the history holds that day (3b: "
        "where it does not, the history gains it)"
    ),
    **{
        ("account", f"/account/failed/{key}"): (
            "why: the bank's balance and the books', which disagree; 3b names this `bank`"
        )
        for key in ("asserted", "computed")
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


def pending(screen: str, at: str) -> str | None:
    for (asked, pattern), reason in NOT_YET.items():
        shape = re.escape(pattern).replace(r"\*", r"[^/]+")
        if asked == screen and re.fullmatch(shape, at):
            return reason
    return None


class Crawl:
    """One viewer's doorway, following leads."""

    def __init__(self, door: Doorway) -> None:
        self.door = door
        accounts = ask(door, "accounts")
        self.ids = {a["id"] for g in accounts["groups"] for a in g["accounts"]}
        whole = self.journal({"from": "1900-01-01"})
        self.categories = {"Income", "Expenses"} | {
            s["category"]["name"]
            for e in whole
            for s in e["sides"]
            if s.get("category") is not None
        }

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
        if lead is None:
            reason = pending(screen, figure.at)
            assert reason is not None, f"{where}: a figure that leads nowhere"
            return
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
            assert name is None or name in self.categories, (screen, figure.at, name)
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
        found = -total if lead.get("negated") else total
        assert found == figure.value, (screen, figure.at, given, figure.value, found)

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
        assert found == figure.value, (screen, figure.at, figure.value, found)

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
            assert at == "start" and lead["without"], (screen, figure.at, lead)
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
            assert made, (screen, figure.at)

    def _why(
        self, screen: str, answer: dict[str, Any], figure: Figure, lead: dict[str, Any]
    ) -> None:
        assert lead["why"] in {
            "prices",
            "ratio",
            "shared_total",
            "not_known",
            "opening",
            "first_valued",
        }, (
            screen,
            figure.at,
        )

    def crawl(self, screen: str, given: dict[str, Any] | None = None) -> int:
        answer = ask(self.door, screen, given or {})
        if answer["state"] != "ready":
            return 0
        found = list(figures(answer))
        for figure in found:
            self.follow(screen, answer, figure)
        return len(found)


def _rows(row: dict[str, Any]) -> list[dict[str, Any]]:
    """A balance sheet row and every row beneath it."""
    return [row, *(r for child in row["children"] for r in _rows(child))]


def ask(door: Doorway, screen: str, given: dict[str, Any] | None = None) -> dict[str, Any]:
    """An answer, as the app reads it."""
    found: dict[str, Any] = door.answer(screen, given or {})
    return found


def doorway(world: World, viewer: str) -> Doorway:
    return Doorway(world.settings, world.bookkeeper, viewer)


def asked(world: World) -> list[tuple[str, dict[str, Any]]]:
    """Every screen with figures: Overview, Holdings, every account's page, and every
    statement every way the doorway's crawl narrows one."""
    found: list[tuple[str, dict[str, Any]]] = [("overview", {}), ("holdings", {})]
    found += [("account", {"id": i}) for i in world.account_ids.values()]
    for period in STATEMENT_PERIODS:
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


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_every_figure_leads_to_exactly_what_makes_it_up(
    world: World, scenario: str, viewer: str
) -> None:
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)
    crawl = Crawl(doorway(world, viewer))
    counted = sum(crawl.crawl(screen, given) for screen, given in asked(world))
    assert counted > 0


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
