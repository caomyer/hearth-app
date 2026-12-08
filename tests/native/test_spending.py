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
from tests.native.untold import untold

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
    return kept_as(tmp_path, clock, books_text(today=today, blake=blake), today)


def kept_as(
    tmp_path: Path, clock: FakeClock, text: str, today: date, avery: tuple[str, ...] = ()
) -> FirstDay:
    """A household whose books are `text`, the clock at noon on `today`: Avery owns the
    checking and savings accounts and each of `avery`, Blake the wallet."""
    clock.now = noon(today)
    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(text)
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        for name, owner in (
            ("Assets:Avery:Zq:Checking", "avery"),
            ("Assets:Avery:Zq:Savings", "avery"),
            ("Assets:Blake:Zq:Wallet", "blake"),
            *((name, "avery") for name in avery),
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
    """An answer without the moment its books were computed at, its choices of whose money
    told as the app draws them."""
    return {k: v for k, v in untold(answer).items() if k != "computed_at"}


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


JUNE = date(2026, 6, 20)
"""The books' own day for the shapes below: June, so far."""

EURO = """\
2026-01-01 open Assets:Avery:Zq:Euro EUR
2026-01-01 * "Zq Opening" "Euro"
  Assets:Avery:Zq:Euro  1000.00 EUR
  Equity:Zq:Opening
"""


def june(tmp_path: Path, clock: FakeClock, text: str, *avery: str) -> FirstDay:
    return kept_as(tmp_path, clock, HEAD + text, JUNE, avery)


def crawled(fresh: FirstDay, *asked: tuple[str, dict[str, object]]) -> None:
    from tests.native.test_click_through import Crawl

    crawl = Crawl(Doorway(fresh.settings, fresh.bookkeeper, "avery"))
    for screen, given in asked:
        assert crawl.crawl(screen, given) > 0, (screen, given)


SUMMARY: tuple[str, dict[str, object]] = (
    "statement_summary",
    {"from": "2026-06-01", "to": "2026-06-20"},
)


def summary_unreviewed(fresh: FirstDay) -> dict[str, Any]:
    answer: dict[str, Any] = dict(
        Doorway(fresh.settings, fresh.bookkeeper, "avery").answer(*SUMMARY)
    )
    return dict(answer["unreviewed"])


def test_a_row_across_two_currencies_rests_on_each_of_its_categories(
    tmp_path: Path, clock: FakeClock
) -> None:
    """One unchecked row, groceries paid in euros and a meal in dollars: what rests on it is
    both, on the spending screen and the statements alike, and it is one row."""
    fresh = june(
        tmp_path,
        clock,
        EURO + "2026-01-01 price EUR 1.10 USD\n" + '2026-06-10 ! "Zq Market" ""\n'
        "  Assets:Avery:Zq:Euro  -50.00 EUR\n"
        "  Expenses:Zq:Food:Groceries  50.00 EUR\n"
        "  Assets:Avery:Zq:Checking  -20.00 USD\n"
        "  Expenses:Zq:Food:Dining  20.00 USD\n",
        "Assets:Avery:Zq:Euro",
    )
    answer = ask(fresh, "avery")

    meals = category(answer, "Expenses:Zq:Food:Dining")["unreviewed"]
    food = category(answer, "Expenses:Zq:Food:Groceries")["unreviewed"]
    assert (meals["amount"], meals["rows"]) == ("20.00", 1)
    assert (food["amount"], food["rows"]) == ("55.00", 1)
    assert (answer["unreviewed"]["spending"], answer["unreviewed"]["rows"]) == ("75.00", 1)
    summary = summary_unreviewed(fresh)
    assert (summary["spending"], summary["expenses"], summary["rows"]) == ("75.00", "75.00", 1)
    crawled(fresh, ("spending", {}), SUMMARY)


def test_what_rests_on_unchecked_rows_is_the_written_sum_of_its_leaves(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Two unchecked rows of 1.005, each its own category: each category's money is a leaf
    written once, 1.00, and what rests on them is those leaves added up, never more than the
    spending it is part of."""
    fresh = june(
        tmp_path,
        clock,
        '2026-06-08 ! "Zq Bistro" ""\n  Assets:Avery:Zq:Checking  -1.005 USD\n'
        "  Expenses:Zq:Food:Dining\n"
        '2026-06-09 ! "Zq Grocer" ""\n  Assets:Avery:Zq:Checking  -1.005 USD\n'
        "  Expenses:Zq:Food:Groceries\n",
    )
    answer = ask(fresh, "avery")

    assert [c["unreviewed"]["amount"] for c in answer["categories"]] == ["1.00", "1.00"]
    assert (answer["spending"], answer["unreviewed"]["spending"]) == ("2.00", "2.00")
    summary = summary_unreviewed(fresh)
    assert (summary["spending"], summary["expenses"]) == ("2.00", "2.00")
    crawled(fresh, ("spending", {}), SUMMARY)


def test_a_move_nothing_converts_is_counted_and_said_to_be_left_out(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = june(
        tmp_path,
        clock,
        "2026-01-01 open Assets:Avery:Zq:XA XQZ\n2026-01-01 open Assets:Avery:Zq:XB XQZ\n"
        '2026-01-01 * "Zq Opening" "X"\n  Assets:Avery:Zq:XA  1000 XQZ\n  Equity:Zq:Opening\n'
        '2026-06-10 * "Zq Sweep" ""\n  Assets:Avery:Zq:XA  -100 XQZ\n'
        "  Assets:Avery:Zq:XB  100 XQZ\n",
        "Assets:Avery:Zq:XA",
        "Assets:Avery:Zq:XB",
    )
    moved = ask(fresh, "avery")["not_counted"][2]

    assert (moved["key"], moved["amount"], moved["rows"]) == ("moved", "0.00", 1)
    assert moved["left_out"] == [{"currency": "XQZ", "rows": 1}]
    crawled(fresh, ("spending", {}))


def test_money_moved_is_its_rows_added_up_never_cut(tmp_path: Path, clock: FakeClock) -> None:
    sweep = (
        '2026-06-1{d} * "Zq Sweep" ""\n'
        "  Assets:Avery:Zq:Checking  -10.005 USD\n"
        "  Assets:Avery:Zq:Savings  10.005 USD\n"
    )
    fresh = june(tmp_path, clock, "".join(sweep.format(d=d) for d in range(3)))
    moved = ask(fresh, "avery")["not_counted"][2]

    assert (moved["amount"], moved["rows"], moved["left_out"]) == ("30.015", 3, [])
    crawled(fresh, ("spending", {}))


def test_spending_converted_at_a_later_first_price_says_so(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Groceries in euros before anything priced euros: converted on their own day at the
    first price there was, and said beside the month and its column, as statements say it:
    two amounts, the money out and the groceries."""
    fresh = june(
        tmp_path,
        clock,
        EURO + '2026-06-05 * "Zq Market" ""\n  Assets:Avery:Zq:Euro  -50.00 EUR\n'
        "  Expenses:Zq:Food:Groceries\n"
        "2026-06-10 price EUR 1.10 USD\n",
        "Assets:Avery:Zq:Euro",
    )
    answer = ask(fresh, "avery")

    assert (answer["spending"], answer["later"]) == ("55.00", 2)
    assert answer["columns"][-1]["later"] == 2


def test_a_category_refunded_to_nothing_is_listed_with_its_rows(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = june(
        tmp_path,
        clock,
        '2026-06-08 * "Zq Bistro" ""\n  Assets:Avery:Zq:Checking  -30.00 USD\n'
        "  Expenses:Zq:Food:Dining\n"
        '2026-06-09 * "Zq Bistro" "Refund"\n  Assets:Avery:Zq:Checking  30.00 USD\n'
        "  Expenses:Zq:Food:Dining\n",
    )
    (meals,) = ask(fresh, "avery")["categories"]

    assert (meals["name"], meals["amount"], meals["rows"]) == ("Expenses:Zq:Food:Dining", "0.00", 2)
    crawled(fresh, ("spending", {}))


def test_on_a_months_last_day_it_is_still_so_far(tmp_path: Path, clock: FakeClock) -> None:
    """The month is over only once its last day has passed for the books' own day: on
    February 28th it is so far, set against the usual month by the 28th."""
    answer = ask(household(tmp_path, clock, today=date(2026, 2, 28)), "avery")

    assert answer["period"] == {"from": "2026-02-01", "to": "2026-02-28"}
    last = answer["columns"][-1]
    assert (answer["so_far"], answer["through"], last["partial"]) == (True, 28, True)
    january = answer["columns"][-2]
    assert january["leads"]["by_day"]["days"] == {"from": "2026-01-01", "to": "2026-01-28"}
    # The late groceries on the 28th are by the 28th.
    assert D(january["by_day"]) == spent_by(1, 28) == month_spent(1)
    assert last["by_day"] == answer["spending"]


def test_a_security_bought_with_a_fee_is_its_fee_alone_here(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A row that books to a category is that category's row: a security bought with a fee
    is the fee, spending, and what it paid for the security is in no line of the screen, as
    it is what the brokerage holds. Bought with no fee, it is a move between Avery's own
    accounts, by what moved."""
    fresh = june(
        tmp_path,
        clock,
        "2026-01-01 open Assets:Avery:Zq:Broker\n2026-01-01 open Expenses:Zq:Fees\n"
        "2026-01-01 price ZQSTK 100.00 USD\n"
        '2026-06-11 * "Zq Broker" "Bought, with a fee"\n'
        "  Assets:Avery:Zq:Checking  -1001.00 USD\n"
        "  Assets:Avery:Zq:Broker  10 ZQSTK {100.00 USD}\n  Expenses:Zq:Fees  1.00 USD\n"
        '2026-06-12 * "Zq Broker" "Bought"\n  Assets:Avery:Zq:Checking  -500.00 USD\n'
        "  Assets:Avery:Zq:Broker  5 ZQSTK {100.00 USD}\n",
        "Assets:Avery:Zq:Broker",
    )
    answer = ask(fresh, "avery")

    assert answer["spending"] == "1.00"
    assert [(c["name"], c["rows"]) for c in answer["categories"]] == [("Expenses:Zq:Fees", 1)]
    assert kept(answer)["moved"] == (D("500.00"), 1)
    crawled(fresh, ("spending", {}))


def test_the_usual_month_and_by_this_day_add_up_their_categories_as_written(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Groceries and a meal, each 10.00, 10.01 and 10.00 in the three months before April:
    each category's usual month is 10.00, written once, and so is each one's by this day, and
    the usual month and the usual month by this day are what those add up to, 20.00, never
    the mean of the months' totals written again (20.01). On April's last day, every usual
    month's rows have fallen by the day, so the two are one figure."""
    rows = ""
    for m, cents in ((1, "10.00"), (2, "10.01"), (3, "10.00")):
        for name in ("Groceries", "Dining"):
            rows += (
                f'2026-{m:02d}-05 * "Zq {name}" ""\n  Assets:Avery:Zq:Checking  -{cents} USD\n'
                f"  Expenses:Zq:Food:{name}\n"
            )
    for m in range(1, 5):
        rows += (
            f'2026-{m:02d}-10 * "Zq Sweep" ""\n  Assets:Avery:Zq:Checking  -5.00 USD\n'
            "  Assets:Avery:Zq:Savings  5.00 USD\n"
        )
    for day in (20, 30):
        fresh = kept_as(tmp_path / str(day), clock, HEAD + rows, date(2026, 4, day))
        answer = ask(fresh, "avery")

        assert [c["usual"] for c in answer["categories"]] == ["10.00", "10.00"], day
        assert [c["usual_by_day"] for c in answer["categories"]] == ["10.00", "10.00"], day
        assert (answer["usual"]["month"], answer["usual"]["by_day"]) == ("20.00", "20.00"), day
        crawled(fresh, ("spending", {}))
