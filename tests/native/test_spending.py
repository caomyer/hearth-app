"""The spending screen (``docs/spending.md``), with every figure worked out here from the
invented books it is asked of, never by hearth.

Avery's books hold ten months of the same shape, each month's figures a little different, so
a mean is a mean: rent on the 1st, groceries on the 5th and the 28th, a meal on the 20th, a
payslip with its tax on the 15th, money put aside for retirement on the 16th, and a move to
savings on the 10th. Blake spends from an account of Blake's own. What leaks of Blake's to
Avery, from any field, count or presence, is the last tests' to say.
"""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth.accounts import claim
from hearth.native.doorway import Doorway
from hearth.sharing import DEFAULT_SHARED, Facet
from tests.conftest import FakeClock
from tests.firstday import FirstDay, first_day
from tests.household import noon
from tests.native.test_doorway import differences

FIXTURES = Path(__file__).parent / "fixtures"
D = Decimal
EVERYTHING = frozenset(Facet)

HEAD = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Checking USD
2026-01-01 open Assets:Avery:Zq:Savings USD
2026-01-01 open Assets:Blake:Zq:Wallet USD
2026-01-01 open Income:Zq:Salary
2026-01-01 open Expenses:Zq:Home
2026-01-01 open Expenses:Zq:Food:Groceries
2026-01-01 open Expenses:Zq:Food:Dining
2026-01-01 open Expenses:Zq:Taxes
2026-01-01 open Expenses:Zq:Retirement
2026-01-01 open Expenses:Zq:Falconry
2026-01-01 open Equity:Zq:Opening
2026-01-01 open Equity:Review:Unresolved
2026-01-01 * "Zq Opening" "Checking"
  Assets:Avery:Zq:Checking  20000.00 USD
  Equity:Zq:Opening
2026-01-01 * "Zq Opening" "Wallet"
  Assets:Blake:Zq:Wallet  5000.00 USD
  Equity:Zq:Opening
"""

MONTHS = range(1, 11)
"""January through October 2026; October is the month asked, so far."""


def groceries(month: int) -> Decimal:
    """What the groceries on the 5th came to: a little more each month."""
    return D("90.00") + D(month) + D("0.25")


def dining(month: int) -> Decimal:
    return D("25.50") + D(month)


LATE_GROCERIES = D("40.00")
"""Groceries on the 28th, after any day "by this day" is asked on here but the 30th."""
RENT, PAY, TAX, RETIREMENT, MOVED = (
    D("1000.00"),
    D("5000.00"),
    D("1200.00"),
    D("300.00"),
    D("500.00"),
)


def month_text(month: int, last: int = 31) -> str:
    """One month of Avery's books, through day `last`."""
    m = f"2026-{month:02d}"
    rows = [
        (
            1,
            f'{m}-01 * "Zq Landlord" ""\n  Assets:Avery:Zq:Checking  -{RENT} USD\n'
            "  Expenses:Zq:Home\n",
        ),
        (
            5,
            f'{m}-05 * "Zq Grocer" ""\n  Assets:Avery:Zq:Checking  -{groceries(month)} USD\n'
            "  Expenses:Zq:Food:Groceries\n",
        ),
        (
            10,
            f'{m}-10 * "Zq Sweep" ""\n  Assets:Avery:Zq:Checking  -{MOVED} USD\n'
            f"  Assets:Avery:Zq:Savings  {MOVED} USD\n",
        ),
        (
            15,
            f'{m}-15 * "Zq Payroll" ""\n  Assets:Avery:Zq:Checking  {PAY - TAX} USD\n'
            f"  Income:Zq:Salary  -{PAY} USD\n  Expenses:Zq:Taxes  {TAX} USD\n",
        ),
        (
            16,
            f'{m}-16 * "Zq Nest Egg" ""\n  Assets:Avery:Zq:Checking  -{RETIREMENT} USD\n'
            "  Expenses:Zq:Retirement\n",
        ),
        (
            20,
            f'{m}-20 * "Zq Bistro" ""\n  Assets:Avery:Zq:Checking  -{dining(month)} USD\n'
            "  Expenses:Zq:Food:Dining\n",
        ),
        (
            28,
            f'{m}-28 * "Zq Grocer" ""\n  Assets:Avery:Zq:Checking  -{LATE_GROCERIES} USD\n'
            "  Expenses:Zq:Food:Groceries\n",
        ),
    ]
    return "".join(text for day, text in rows if day <= last)


OCTOBER_EXTRA = """\
2026-10-06 * "Zq Grocer" "Groceries and a lamp"
  Assets:Avery:Zq:Checking  -100.00 USD
  Expenses:Zq:Food:Groceries  60.00 USD
  Expenses:Zq:Home  40.00 USD
2026-10-08 ! "Zq Bistro" ""
  Assets:Avery:Zq:Checking  -12.34 USD
  Expenses:Zq:Food:Dining
2026-10-09 ! "Zq Linen Loft" ""
  review-group: "Zq Linen Loft"
  Assets:Avery:Zq:Checking  -22.71 USD
  Equity:Review:Unresolved
"""
"""October's own: a row split across groceries and home, a meal nobody has checked yet, and a
row nothing has said what it was yet."""

BLAKE = """\
2026-{m:02d}-12 * "Zq Mews" ""
  Assets:Blake:Zq:Wallet  -{amount} USD
  Expenses:Zq:Falconry
"""


def blake_text() -> str:
    """Blake's falconry, every month, from Blake's own wallet."""
    return "".join(BLAKE.format(m=m, amount=D("73.19") + m) for m in MONTHS)


TODAY = date(2026, 10, 20)


def books_text(*, today: date = TODAY, blake: bool = True) -> str:
    text = HEAD + "".join(month_text(m) for m in MONTHS if m < today.month)
    text += month_text(today.month, today.day) + OCTOBER_EXTRA
    return text + (blake_text() if blake else "")


def household(
    tmp_path: Path, clock: FakeClock, *, today: date = TODAY, blake: bool = True
) -> FirstDay:
    clock.now = noon(today)
    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(books_text(today=today, blake=blake))
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        for name, owner in (
            ("Assets:Avery:Zq:Checking", "avery"),
            ("Assets:Avery:Zq:Savings", "avery"),
            ("Assets:Blake:Zq:Wallet", "blake"),
        ):
            claim(
                conn,
                ledger_account=name,
                name=name.rsplit(":", 1)[1],
                owners=[fresh.member_ids[owner]],
                now=clock(),
            )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
    return fresh


def ask(fresh: FirstDay, viewer: str, **given: object) -> dict[str, Any]:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer).answer("spending", given)


def bare(answer: dict[str, Any]) -> dict[str, Any]:
    """An answer without the moment its books were computed at."""
    return {k: v for k, v in answer.items() if k != "computed_at"}


def month_spent(month: int) -> Decimal:
    """A whole month of Avery's spending: rent, groceries twice and a meal."""
    return RENT + groceries(month) + LATE_GROCERIES + dining(month)


def spent_by(month: int, day: int) -> Decimal:
    """Avery's spending in `month` through `day`."""
    return month_spent(month) - (LATE_GROCERIES if day < 28 else D(0))


def mean(amounts: list[Decimal]) -> Decimal:
    return (sum(amounts, D(0)) / len(amounts)).quantize(D("0.01"))


def category(answer: dict[str, Any], name: str) -> dict[str, Any]:
    return next(c for c in answer["categories"] if c["name"] == name)


def kept(answer: dict[str, Any]) -> dict[str, tuple[Decimal, int]]:
    return {k["key"]: (D(k["amount"]), k["rows"]) for k in answer["not_counted"]}


OCTOBER = RENT + groceries(10) + dining(10) + D("100.00") + D("12.34")
"""October so far, to the 20th: rent, groceries on the 5th, a meal on the 20th, a row split
between groceries and home, and a meal nobody has checked yet."""


def test_this_month_so_far_is_set_against_the_usual_month_by_the_same_day(
    tmp_path: Path, clock: FakeClock
) -> None:
    answer = ask(household(tmp_path, clock), "avery")

    assert answer["state"] == "ready"
    assert answer["month"] == "2026-10"
    assert answer["period"] == {"from": "2026-10-01", "to": "2026-10-20"}
    assert (answer["so_far"], answer["through"]) == (True, 20)
    assert D(answer["spending"]) == OCTOBER
    # The twelve months: November and December are before Avery's books begin, so the books
    # do not hold them in full, and the usual month is the mean of January to September.
    columns = answer["columns"]
    assert [c["month"] for c in columns] == [
        "2025-11",
        "2025-12",
        *(f"2026-{m:02d}" for m in MONTHS),
    ]
    assert [c["covered"] for c in columns] == [False, False, *[True] * 10]
    assert [c["usual"] for c in columns] == [False, False, *[True] * 9, False]
    assert [D(c["spending"]) for c in columns[2:-1]] == [month_spent(m) for m in range(1, 10)]
    assert [D(c["by_day"]) for c in columns[2:-1]] == [spent_by(m, 20) for m in range(1, 10)]
    assert D(columns[-1]["spending"]) == OCTOBER == D(columns[-1]["by_day"])
    usual = answer["usual"]
    assert usual["months"] == 9
    assert D(usual["month"]) == mean([month_spent(m) for m in range(1, 10)]) == D("1165.75")
    assert D(usual["by_day"]) == mean([spent_by(m, 20) for m in range(1, 10)]) == D("1125.75")


def test_each_category_is_its_own_money_beneath_its_branch(
    tmp_path: Path, clock: FakeClock
) -> None:
    answer = ask(household(tmp_path, clock), "avery")

    # Spending categories alone, in the books' order of names, each beneath its branch; never
    # tax, never money kept rather than spent, and nothing of Blake's.
    assert [(c["name"], c["label"], c["parent"], c["depth"]) for c in answer["categories"]] == [
        ("Expenses:Zq:Food:Dining", "Dining", "Expenses:Zq:Food", 2),
        ("Expenses:Zq:Food:Groceries", "Groceries", "Expenses:Zq:Food", 2),
        ("Expenses:Zq:Home", "Home", "Expenses:Zq", 1),
    ]
    meals = category(answer, "Expenses:Zq:Food:Dining")
    food = category(answer, "Expenses:Zq:Food:Groceries")
    home = category(answer, "Expenses:Zq:Home")
    # The row split between groceries and home is one row of each.
    assert (D(food["amount"]), food["rows"]) == (groceries(10) + D("60.00"), 2)
    assert (D(home["amount"]), home["rows"]) == (RENT + D("40.00"), 2)
    assert (D(meals["amount"]), meals["rows"]) == (dining(10) + D("12.34"), 2)
    # What rests on the meal nobody has checked yet.
    assert (meals["unreviewed"]["amount"], meals["unreviewed"]["rows"]) == ("12.34", 1)
    assert (food["unreviewed"]["amount"], food["unreviewed"]["rows"]) == ("0.00", 0)
    assert D(meals["share"]) == (dining(10) + D("12.34")) / OCTOBER
    # Its usual month is the mean of the same nine months.
    assert D(food["usual"]) == mean([groceries(m) + LATE_GROCERIES for m in range(1, 10)])
    assert D(meals["usual"]) == mean([dining(m) for m in range(1, 10)])
    assert D(home["usual"]) == RENT
    assert [D(n) for n in home["months"]] == [D(0), D(0), *[RENT] * 9, RENT + D("40.00")]
    assert sum((D(c["amount"]) for c in answer["categories"]), D(0)) == D(answer["spending"])


def test_what_is_not_counted_as_spending_is_each_kind_with_its_rows(
    tmp_path: Path, clock: FakeClock
) -> None:
    answer = ask(household(tmp_path, clock), "avery")

    assert [k["label"] for k in answer["not_counted"]] == [
        "Tax",
        "Saving and investing",
        "Between your accounts",
        "No category yet",
    ]
    assert kept(answer) == {
        "tax": (TAX, 1),
        "not_spending": (RETIREMENT, 1),
        "moved": (MOVED, 1),
        "unplaced": (D("22.71"), 1),
    }
    # Two rows nobody has checked: the meal, and the one nobody has said what it was.
    unreviewed = answer["unreviewed"]
    assert (unreviewed["rows"], D(unreviewed["spending"])) == (2, D("12.34"))


def test_homes_three_are_the_statements_own(tmp_path: Path, clock: FakeClock) -> None:
    """Spent so far, income and saved are the summary's spending, pay and saved from work for
    the same days, and each month of the twelve is the income statement's month."""
    fresh = household(tmp_path, clock)
    answer = ask(fresh, "avery")
    door = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    summary: dict[str, Any] = dict(
        door.answer("statement_summary", {"from": "2026-10-01", "to": "2026-10-20"})
    )
    lines = {line["key"]: line["now"] for line in summary["lines"]}

    assert answer["pay_label"] == summary["lines"][0]["label"] == "Pay before tax"
    assert (answer["spending"], answer["pay"], answer["tax"], answer["saved"]) == (
        lines["spending"],
        lines["pay"],
        lines["tax"],
        lines["saved"],
    )
    assert D(answer["saved"]) == PAY - TAX - OCTOBER
    assert D(answer["income"]) == PAY
    # The months of this year: the income statement starts no earlier than Avery's books do.
    income: dict[str, Any] = dict(
        door.answer(
            "income_statement", {"from": "2026-01-01", "to": "2026-10-20", "columns": "month"}
        )
    )
    totals = {t["key"]: t["cells"] for t in income["totals"]}
    assert [c["spending"] for c in answer["columns"][2:]] == totals["spending"]
    assert [c["income"] for c in answer["columns"][2:]] == income["income"]["cells"]


def test_fewer_than_three_months_in_full_is_no_usual_month(
    tmp_path: Path, clock: FakeClock
) -> None:
    answer = ask(household(tmp_path, clock, today=date(2026, 3, 10)), "avery")

    covered = [c["month"] for c in answer["columns"] if c["covered"]]
    assert covered == ["2026-01", "2026-02", "2026-03"]
    assert not any(c["usual"] for c in answer["columns"])
    assert answer["usual"] == {"months": 0, "month": None, "by_day": None}
    assert all(c["usual"] is None for c in answer["categories"])


def test_by_this_day_is_the_same_day_or_a_shorter_months_last(
    tmp_path: Path, clock: FakeClock
) -> None:
    answer = ask(household(tmp_path, clock, today=date(2026, 10, 30)), "avery")

    assert answer["through"] == 30
    days = {c["month"]: c["leads"]["by_day"]["days"] for c in answer["columns"][:-1]}
    assert days["2026-02"] == {"from": "2026-02-01", "to": "2026-02-28"}
    assert days["2026-09"] == {"from": "2026-09-01", "to": "2026-09-30"}
    assert days["2026-08"] == {"from": "2026-08-01", "to": "2026-08-30"}
    # Every earlier month's late groceries are by the 30th, or by a shorter month's last day.
    assert D(answer["usual"]["by_day"]) == D(answer["usual"]["month"])


def test_a_month_that_is_over_is_whole_and_set_against_whole_months(
    tmp_path: Path, clock: FakeClock
) -> None:
    answer = ask(household(tmp_path, clock), "avery", month="2026-09")

    assert answer["period"] == {"from": "2026-09-01", "to": "2026-09-30"}
    assert (answer["so_far"], answer["through"]) == (False, None)
    assert D(answer["spending"]) == month_spent(9)
    assert all(c["by_day"] is None for c in answer["columns"])
    assert answer["usual"]["by_day"] is None
    assert D(answer["usual"]["month"]) == mean([month_spent(m) for m in range(1, 9)])


@pytest.mark.parametrize(
    "given",
    [
        {"month": "2025-12"},
        {"month": "2026-11"},
        {"month": "2026-13"},
        {"month": "2026-1"},
        {"month": "26-10"},
        {"month": 202610},
        {"month": None},
        {"month": "2026-10", "from": "2026-10-01"},
        {"from": "2026-10-01"},
    ],
)
def test_a_month_that_is_not_there_or_not_a_month_is_missing(
    tmp_path: Path, clock: FakeClock, given: dict[str, object]
) -> None:
    """Before the year Avery's statements begin in, after the books' own day, or no month at
    all: each is what a screen that is not there is."""
    assert ask(household(tmp_path, clock), "avery", **given) == {"state": "missing"}


def test_every_figure_leads_to_exactly_what_makes_it_up(tmp_path: Path, clock: FakeClock) -> None:
    from tests.native.test_click_through import Crawl

    fresh = household(tmp_path, clock)
    for viewer in ("avery", "blake"):
        crawl = Crawl(Doorway(fresh.settings, fresh.bookkeeper, viewer))
        for given in ({}, {"month": "2026-09"}, {"month": "2026-02"}):
            assert crawl.crawl("spending", given) > 0, (viewer, given)


def test_the_fixtures_shape_is_what_the_spending_screen_answers(
    tmp_path: Path, clock: FakeClock
) -> None:
    """``spending.json`` is what the app's own tests decode (``apple/HearthKit``)."""
    example = json.loads((FIXTURES / "spending.json").read_text())

    assert differences(ask(household(tmp_path, clock), "avery"), example["answer"]) == []


@dataclass(frozen=True)
class Pair:
    """The same household twice: once with Blake's falconry, once without."""

    spent: FirstDay
    not_spent: FirstDay

    def choose(self, username: str, shared: frozenset[Facet]) -> None:
        for fresh in (self.spent, self.not_spent):
            conn = fresh.connect()
            try:
                for facet in Facet:
                    conn.execute(
                        "INSERT INTO sharing_preferences (member_id, facet, shared, updated_at)"
                        " VALUES (?, ?, ?, ?) ON CONFLICT (member_id, facet)"
                        " DO UPDATE SET shared = excluded.shared",
                        (fresh.member_ids[username], facet.value, facet in shared, "2026-01-01"),
                    )
            finally:
                conn.close()


@pytest.fixture
def pair(tmp_path: Path) -> Pair:
    return Pair(
        household(tmp_path / "spent", FakeClock(noon(TODAY))),
        household(tmp_path / "not-spent", FakeClock(noon(TODAY)), blake=False),
    )


ASKED: list[dict[str, object]] = [{}] + [{"month": f"2026-{m:02d}"} for m in MONTHS]
"""This month plainly, and every month of Avery's books by name."""


def every_month(fresh: FirstDay, viewer: str) -> list[dict[str, Any]]:
    return [bare(ask(fresh, viewer, **given)) for given in ASKED]


@pytest.mark.parametrize(
    "shared",
    [frozenset(), DEFAULT_SHARED, *(EVERYTHING - {facet} for facet in Facet)],
    ids=["nothing", "the default", *(f"all but {facet.value}" for facet in Facet)],
)
def test_nothing_of_a_members_spending_they_do_not_share_in_full_reaches_another(
    pair: Pair, shared: frozenset[Facet]
) -> None:
    """Blake shares less than everything: whatever Blake spends, every field, count and
    presence of every month Avery can ask for is what it is when Blake spent nothing at all."""
    pair.choose("blake", shared)

    spent = every_month(pair.spent, "avery")

    assert all(a["state"] == "ready" for a in spent)
    assert all(a["scope"]["without"] == ["Blake"] for a in spent)
    assert spent == every_month(pair.not_spent, "avery")
    assert "Falconry" not in json.dumps(spent)


def test_a_member_sharing_everything_is_in_the_spending_of_whoever_they_share_with(
    pair: Pair,
) -> None:
    """The pair can tell: once Blake shares every facet, Blake's falconry is Avery's to see."""
    pair.choose("blake", EVERYTHING)

    spent = ask(pair.spent, "avery")

    assert spent["scope"]["parts"] == ["Avery", "Blake"]
    assert category(spent, "Expenses:Zq:Falconry")["amount"] == str(D("73.19") + 10)
    assert bare(spent) != bare(ask(pair.not_spent, "avery"))
