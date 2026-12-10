"""Review in the app: the viewer's own queue, and every decision the review pages can make,
made through the same desk by the same rules.

Each decision is asked as the app asks it, through a bridge the member signed in to, and is
checked against the desk's own rules: what it accepts, what it refuses and how it says so, a
proposal or a row that changed since the app showed it, and anything that is not on the
member's desk, which changes nothing and answers like something that does not exist. What
each viewer may be told is checked by the leak crawl in ``test_doorway.py``.
"""

import importlib
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import ANY

import pytest

from hearth import books, categories, db
from hearth.categories import Kind
from hearth.disclosure import may_learn, rulings_in
from hearth.native import stdio
from hearth.native.bridge import Acted, Bridge
from hearth.native.common import Decided
from hearth.review.ids import says
from hearth.review.rulings import RulingStore
from hearth.sharing import Facet
from hearth.told import Numbered
from tests import household
from tests.conftest import FakeClock, World, password_of
from tests.native import on_disk
from tests.native.test_click_through import bare
from tests.native.test_doorway import FIXTURES, differences
from tests.test_review_web import KITES, add_rows

CHECKING = "Assets:Zq:CaseyChecking"
KITE_ROWS = (
    ("casey-kite-1", "Kites", "-10.00", KITES),
    ("casey-kite-2", "Kites", "-11.00", KITES),
    ("casey-kite-3", "Kites", "-12.00", KITES),
)


def bridge(world: World, username: str) -> Bridge:
    door = Bridge(world.settings, world.bookkeeper, world.clock)
    door.sign_in(username, password_of(username))
    return door


def ready(answer: dict[str, Any]) -> dict[str, Any]:
    assert answer["state"] == "ready", answer
    return answer


def decided(done: object) -> Decided:
    assert isinstance(done, Decided), done
    return done


def newest(world: World) -> int:
    conn = db.connect(world.settings.database)
    try:
        return RulingStore(conn).newest()
    finally:
        conn.close()


def said(amount: str, day: date = date(2026, 10, 4)) -> str:
    """What a row on Casey's checking says, as the app is shown it: one `add_rows` wrote, by
    default."""
    return says(CHECKING, day, Decimal(amount), "USD")


def rows_of(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["id"]: row for row in answer["rows"]}


@pytest.fixture
def kites(world: World) -> World:
    """Casey's three kite rows, all suggested as kites: a group that is one decision."""
    add_rows(world, *KITE_ROWS)
    return world


# What the app is shown


def test_the_queue_is_the_viewers_own_counted_as_the_desk_counts_it(kites: World) -> None:
    answer = ready(bridge(kites, "casey").answer("review"))

    assert answer["remaining"] == {"rows": 4, "moved": "56.45", "left_out": []}
    assert answer["elsewhere"] == {"rows": 1, "moved": "55.55", "left_out": []}
    assert answer["reviewed"] == 1
    assert answer["total"] == 5
    assert answer["groups_waiting"] == 2
    groups = {g["name"]: g for g in answer["groups"]}
    assert list(groups) == ["Kites", "Unsure"]
    assert groups["Kites"]["one_decision"] is True
    assert groups["Kites"]["suggested"] == [{"name": KITES, "label": "Kites"}]
    assert groups["Unsure"]["one_decision"] is False
    rows = rows_of(answer)
    assert set(rows) == {"casey-kite-1", "casey-kite-2", "casey-kite-3", "casey-row-1"}
    assert rows["casey-row-1"]["suggested"] is None
    assert rows["casey-row-1"]["reason"] == "Nothing suggested"
    assert rows["casey-kite-1"]["reason"] == "Low confidence"
    assert rows["casey-kite-1"]["says"] == said("-10.00")


def test_nobody_elses_queue_is_anyones_not_even_a_count(kites: World) -> None:
    for username in ("avery", "blake"):
        answer = ready(bridge(kites, username).answer("review"))
        assert answer["remaining"]["rows"] == 0
        assert answer["groups"] == []
        assert answer["rows"] == []
        assert ready(bridge(kites, username).answer("where"))["groups"] == []


def test_the_queue_is_ordered_and_narrowed_as_the_page_orders_and_narrows_it(
    kites: World,
) -> None:
    casey = bridge(kites, "casey")

    largest = ready(casey.answer("review", {"order": "amount"}))
    assert [r["id"] for r in largest["rows"]][:3] == ["casey-row-1", "casey-kite-3", "casey-kite-2"]
    found = ready(casey.answer("review", {"text": "KITE-2"}))
    assert [r["id"] for r in found["rows"]] == ["casey-kite-2"]
    assert found["shown"] == {"rows": 1, "moved": "11.00", "left_out": []}
    assert found["filtered"] is True
    assert found["remaining"]["rows"] == 4
    nothing = ready(casey.answer("review", {"category": "-"}))
    assert [r["id"] for r in nothing["rows"]] == ["casey-row-1"]
    elsewhere = kites.account_ids["avery_solo"]
    assert ready(casey.answer("review", {"account": elsewhere}))["rows"] == []


@pytest.mark.parametrize(
    "given",
    [
        {"order": "biggest"},
        {"order": 1},
        {"category": "groceries"},
        {"text": ""},
        {"account": "x" * 65},
        {"page": 2},
    ],
)
def test_a_queue_asked_with_what_it_does_not_take_is_missing(
    kites: World, given: dict[str, object]
) -> None:
    assert bridge(kites, "casey").answer("review", given) == {"state": "missing"}


def test_a_group_an_import_set_aside_is_named_for_what_it_is(kites: World) -> None:
    answer = ready(bridge(kites, "casey").answer("review"))
    titles = {group["name"]: group["title"] for group in answer["groups"]}
    # "Unsure" would contradict a row in it whose suggestion is confident.
    assert titles == {"Kites": "Kites", "Unsure": "Set aside by the import"}
    rows = rows_of(answer)
    assert rows["casey-row-1"]["group"] == "Unsure"
    assert rows["casey-row-1"]["group_title"] == "Set aside by the import"


def test_a_rows_detail_holds_the_merchants_rows_the_books_already_hold(kites: World) -> None:
    text = kites.ledger.read_text()
    text += (
        '\n2026-09-20 * "Payee Shrike booked-1" ""\n'
        f"  {CHECKING}  -9.00 USD\n  {KITES}\n"
        '\n2026-09-21 * "Payee Someone Else" ""\n'
        f"  {CHECKING}  -8.00 USD\n  {KITES}\n"
        # The same merchant on Casey's card: another account's, so not this row's history.
        '\n2026-09-22 * "Payee Shrike booked-2" ""\n'
        f"  Liabilities:Zq:CaseyCard  -7.00 USD\n  {KITES}\n"
    )
    kites.ledger.write_text(text)
    kites.recompute()

    earlier = ready(bridge(kites, "casey").answer("review_row", {"id": "casey-kite-3"}))["earlier"]

    assert [(e["date"], e["amount"], e["decision"]) for e in earlier] == [
        ("2026-10-04", "-11.00", "waiting"),
        ("2026-10-04", "-10.00", "waiting"),
        ("2026-09-20", "-9.00", "reviewed"),
    ]
    assert earlier[-1]["category"] == {"name": KITES, "label": "Kites"}


def test_a_rows_earlier_rows_read_only_as_far_back_as_they_need(
    kites: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """However long the account's history, finding the merchant's last few rows reads the same
    entries from the newest: the work does not grow with the history."""
    journals = importlib.import_module("hearth.disclosure.journal")
    read = 0
    real = journals._Reader.entries

    def counted(self: Any, entry: Any) -> Any:
        nonlocal read
        read += 1
        return real(self, entry)

    monkeypatch.setattr(journals._Reader, "entries", counted)

    def reads(year: int, rows: int) -> int:
        nonlocal read
        text = kites.ledger.read_text()
        for n in range(rows):
            text += (
                f'\n{year}-09-{1 + n % 28:02d} * "Payee Shrike old-{year}-{n}" ""\n'
                f"  {CHECKING}  -1.00 USD\n  {KITES}\n"
            )
        kites.ledger.write_text(text)
        kites.recompute()
        read = 0
        answer = ready(bridge(kites, "casey").answer("review_row", {"id": "casey-kite-3"}))
        assert len(answer["earlier"]) == 5
        return read

    few = reads(2026, 10)
    # Forty times the history, all of it older than the rows the detail shows.
    many = reads(2025, 400)

    assert many == few


def test_a_rows_detail_says_where_it_stands_and_what_it_may_go_to(kites: World) -> None:
    casey = bridge(kites, "casey")
    assert decided(casey.act("accept", {"row": "casey-kite-1", "shown": KITES})).rows == 1

    answer = ready(casey.answer("review_row", {"id": "casey-kite-3"}))

    assert answer["decision"] == "waiting"
    assert answer["row"]["id"] == "casey-kite-3"
    labels = [c["label"] for c in answer["categories"]]
    assert "Kites" in labels
    assert all(c["name"].split(":")[0] in {"Expenses", "Income"} for c in answer["categories"])
    assert {a["name"] for a in answer["accounts"]} >= {"Gharial Loan"}
    # Rows from the same merchant before it, by `hearth.merchants`: the other two kites,
    # whose payees differ only by a reference number, the newest first.
    assert [(e["amount"], e["decision"]) for e in answer["earlier"]] == [
        ("-11.00", "waiting"),
        ("-10.00", "reviewed"),
    ]
    done = ready(casey.answer("review_row", {"id": "casey-kite-1"}))
    assert done["decision"] == "reviewed"
    assert done["booked"] == {"name": KITES, "label": "Kites"}
    assert ready(casey.answer("review_row", {"id": "casey-where-1"}))["decision"] == "elsewhere"


def test_earlier_rows_from_the_same_merchant_say_how_they_were_booked(world: World) -> None:
    text = world.ledger.read_text()
    for review_id, day, amount in (
        ("casey-tea-1", "2026-09-02", "-4.00"),
        ("casey-tea-2", "2026-10-02", "-5.00"),
    ):
        text += (
            f'\n{day} ! "Teapot Corner" ""\n  review-id: "{review_id}"\n'
            f'  review-group: "Tea"\n  {CHECKING}  {amount} USD\n  {KITES}\n'
        )
    world.ledger.write_text(text)
    world.recompute()
    casey = bridge(world, "casey")
    shown = said("-4.00", date(2026, 9, 2))
    category = "Expenses:Cartography"
    assert decided(casey.act("book", {"row": "casey-tea-1", "says": shown, "category": category}))

    answer = ready(casey.answer("review_row", {"id": "casey-tea-2"}))

    assert answer["earlier"] == [
        {
            "date": "2026-09-02",
            "amount": "-4.00",
            "currency": "USD",
            "decision": "reviewed",
            "category": {"name": category, "label": "Cartography"},
        }
    ]


def test_a_row_in_another_currency_says_its_amount_in_it(world: World) -> None:
    """A row booked in euros reads in euros wherever Review shows it, the queue and the row's
    own detail, its amount exact and never converted into the books' dollars."""
    text = world.ledger.read_text()
    text += (
        '\n2026-10-04 ! "Payee Shrike casey-euro-1" ""\n  review-id: "casey-euro-1"\n'
        '  review-group: "Kites"\n  model-confidence: 0.5\n'
        "  Assets:Zq:CaseyChecking  -12.5 EUR\n  Expenses:Kites\n"
    )
    world.ledger.write_text(text)
    world.recompute()
    casey = bridge(world, "casey")

    listed = ready(casey.answer("review", {}))
    row = next(r for r in listed["rows"] if r["id"] == "casey-euro-1")
    detail = ready(casey.answer("review_row", {"id": "casey-euro-1"}))["row"]

    assert listed["currency"] == "USD"
    assert (row["amount"], row["currency"]) == ("-12.50", "EUR")
    assert (detail["amount"], detail["currency"]) == ("-12.50", "EUR")
    assert all(r["currency"] == "USD" for r in listed["rows"] if r["id"] != "casey-euro-1")


CASEY = "Assets:Zq:CaseyChecking"


def _euro_row(
    world: World,
    review_id: str,
    account: str,
    amount: str,
    *,
    priced: bool,
    currency: str = "EUR",
    group: str = "Kites",
    against: str = "Expenses:Kites",
    price: str = "2026-09-01 price EUR 1.10 USD",
) -> None:
    """A row booked in `currency`, unreviewed, on `account`; with `priced`, `price` for it."""
    text = world.ledger.read_text()
    if priced:
        text += f"\n{price}\n"
    text += (
        f'\n2026-10-04 ! "Payee Shrike {review_id}" ""\n  review-id: "{review_id}"\n'
        f'  review-group: "{group}"\n  model-confidence: 0.5\n'
        f"  {account}  {amount} {currency}\n  {against}\n"
    )
    world.ledger.write_text(text)
    world.recompute()


def test_a_sum_leaves_out_and_names_the_rows_nothing_converts(world: World) -> None:
    """The queue's sums are in the books' dollars: a row in euros nothing prices moves none of
    them and is told apart, by its currency, beside every sum it would have been in, so the
    figure is never a sum of dollars and euros (``docs/review.md``)."""
    add_rows(world, ("casey-row-9", "Kites", "-40.00", KITES))
    casey = bridge(world, "casey")
    before = ready(casey.answer("review", {}))
    _euro_row(world, "casey-euro-1", "Assets:Zq:CaseyChecking", "-12.5", priced=False)

    found = ready(casey.answer("review", {}))
    kites = next(g for g in found["groups"] if "casey-euro-1" in g["rows"])

    apart = [{"currency": "EUR", "rows": 1}]
    assert found["remaining"]["rows"] == before["remaining"]["rows"] + 1
    assert found["remaining"]["moved"] == before["remaining"]["moved"]
    assert (found["remaining"]["left_out"], found["shown"]["left_out"]) == (apart, apart)
    assert kites["left_out"] == apart
    before_kites = next(g for g in before["groups"] if g["name"] == kites["name"])
    assert (kites["total"], kites["moved"]) == (before_kites["total"], before_kites["moved"])
    assert before["remaining"]["left_out"] == []


def test_a_row_a_rate_converts_is_in_the_sum_at_that_rate(world: World) -> None:
    """With a rate for euros, a row in euros is in every sum at that currency's rate on its
    day, as the journal converts it, exactly, and nothing is left out."""
    casey = bridge(world, "casey")
    before = ready(casey.answer("review", {}))
    _euro_row(world, "casey-euro-1", "Assets:Zq:CaseyChecking", "-12.5", priced=True)

    found = ready(casey.answer("review", {}))

    moved = Decimal(found["remaining"]["moved"]) - Decimal(before["remaining"]["moved"])
    assert moved == Decimal("13.75")
    assert found["remaining"]["left_out"] == []


def test_a_converted_row_is_written_as_the_journal_writes_it(world: World) -> None:
    """12.50 euros at 1.10 are 13.75 dollars, in the queue as in the journal: never "13.750",
    the places a rate brings."""
    casey = bridge(world, "casey")
    _euro_row(world, "casey-euro-1", CASEY, "-12.5", priced=True, group="Solo")

    found = ready(casey.answer("review", {}))
    (solo,) = [g for g in found["groups"] if g["name"] == "Solo"]
    listed = ready(casey.answer("transactions", {}))
    (entry,) = [e for e in listed["entries"] if e["payee"] == "Payee Shrike casey-euro-1"]

    assert (solo["total"], solo["moved"]) == ("-13.75", "13.75")
    assert entry["amount"] == "-13.75"


def test_a_group_of_both_signs_adds_up_signed(world: World) -> None:
    """A group's total is the signed sum of its rows, each in the books' currency, and what it
    moves the sum of their sizes."""
    casey = bridge(world, "casey")
    add_rows(world, ("casey-solo-1", "Solo", "-40.00", KITES))
    _euro_row(world, "casey-euro-1", CASEY, "12.5", priced=True, group="Solo")

    (solo,) = [g for g in ready(casey.answer("review", {}))["groups"] if g["name"] == "Solo"]

    assert (solo["total"], solo["moved"], solo["left_out"]) == ("-26.25", "53.75", [])


def test_two_currencies_nothing_converts_are_told_apart_in_order(world: World) -> None:
    casey = bridge(world, "casey")
    _euro_row(world, "casey-pound-1", CASEY, "-3", priced=False, currency="GBP")
    _euro_row(world, "casey-euro-1", CASEY, "-12.5", priced=False)

    found = ready(casey.answer("review", {}))

    apart = [{"currency": "EUR", "rows": 1}, {"currency": "GBP", "rows": 1}]
    assert found["remaining"]["left_out"] == apart


def test_a_row_before_its_currencys_first_price_converts_at_that_price(world: World) -> None:
    """As the journal converts it (``statements.converted``): a row dated before anything
    priced its currency is converted at its first price, never left out."""
    casey = bridge(world, "casey")
    later = "2026-10-10 price EUR 1.20 USD"
    _euro_row(world, "casey-euro-1", CASEY, "-10", priced=True, group="Solo", price=later)

    (solo,) = [g for g in ready(casey.answer("review", {}))["groups"] if g["name"] == "Solo"]

    assert (solo["total"], solo["left_out"]) == ("-12.00", [])


def test_largest_first_is_by_what_a_row_is_worth_in_the_books_currency(world: World) -> None:
    """5,000 yen worth 33.50 dollars come after 100 dollars, as the sums beside them say; a
    group nothing converts comes after every group something does."""
    casey = bridge(world, "casey")
    yen = "2026-09-01 price JPY 0.0067 USD"
    _euro_row(
        world, "casey-yen-1", CASEY, "-5000", priced=True, currency="JPY", group="Yen", price=yen
    )
    add_rows(world, ("casey-usd-1", "Dollars", "-100.00", KITES))
    _euro_row(world, "casey-euro-1", CASEY, "-900", priced=False, group="Euros")

    found = ready(casey.answer("review", {"order": "amount"}))
    names = [g["name"] for g in found["groups"]]
    rows = [r["id"] for r in found["rows"]]

    assert names.index("Dollars") < names.index("Yen") < names.index("Euros")
    assert names[-1] == "Euros"
    assert rows.index("casey-usd-1") < rows.index("casey-yen-1") < rows.index("casey-euro-1")


def test_where_did_it_go_leaves_out_and_names_a_row_nothing_converts(world: World) -> None:
    """A row whose other side hearth does not see, in euros nothing prices: in "Where did it
    go?" it is in no sum, and counted apart by its currency."""
    casey = bridge(world, "casey")
    before = ready(casey.answer("where"))
    _euro_row(
        world,
        "casey-euro-out",
        CASEY,
        "-80",
        priced=False,
        group="Transfer out: account transfer",
        against="Equity:Review:Unresolved",
    )

    found = ready(casey.answer("where"))

    assert found["rows"] == before["rows"] + 1
    assert found["moved"] == before["moved"]
    assert found["left_out"] == [{"currency": "EUR", "rows": 1}]
    (group,) = [g for g in found["groups"] if "casey-euro-out" in {r["id"] for r in g["rows"]}]
    assert group["left_out"] == [{"currency": "EUR", "rows": 1}]


def test_what_a_sum_leaves_out_tells_nobody_of_rows_they_are_not_told(world: World) -> None:
    """A row in euros on Blake's own account is on Blake's desk alone: Casey's queue, every sum
    and what it leaves out, is exactly as it was."""
    casey = bridge(world, "casey")
    before = ready(casey.answer("review", {}))
    _euro_row(world, "blake-euro-1", "Assets:Zq:BlakeSolo", "-12.5", priced=False)

    after = ready(casey.answer("review", {}))
    blake = ready(bridge(world, "blake").answer("review", {}))

    assert {k: v for k, v in after.items() if k != "computed_at"} == {
        k: v for k, v in before.items() if k != "computed_at"
    }
    assert blake["remaining"]["left_out"] == [{"currency": "EUR", "rows": 1}]


def test_a_row_that_is_not_the_viewers_has_no_detail(kites: World) -> None:
    for username in ("avery", "blake"):
        door = bridge(kites, username)
        for review_id in ("casey-kite-1", "casey-row-1", "avery-moved-1x", "nothing"):
            assert door.answer("review_row", {"id": review_id}) == {"state": "missing"}


def test_where_it_went_is_asked_a_group_at_a_time(world: World) -> None:
    answer = ready(bridge(world, "casey").answer("where"))

    assert answer["rows"] == 1
    (group,) = answer["groups"]
    assert group["question"] == "went"
    assert [row["id"] for row in group["rows"]] == ["casey-where-1"]
    assert [a["name"] for a in group["accounts"]] == ["Gharial Loan"]
    assert group["chosen"] == "new"


def test_the_overview_says_how_much_waits_for_the_viewer(kites: World) -> None:
    review = bare(ready(bridge(kites, "casey").answer("overview"))["review"])

    # The row nothing was suggested for, and the one waiting to be told where its money went,
    # count at no category, so only the kites are spending. The first is in no total until
    # Casey places it, which is said; the second is a move, so it is not.
    assert review == {
        "waiting": 5,
        "spending": "33.00",
        "spending_with_tax": "33.00",
        "tax": None,
        "tax_unreviewed": None,
        "unplaced_spending": {"rows": 1, "moved": "23.45"},
        "unplaced_income": None,
        "not_spending": None,
        "own_month": True,
        "own_month_said": None,
    }
    assert bare(ready(bridge(kites, "avery").answer("overview"))["review"]) == {
        "waiting": 0,
        "spending": None,
        "spending_with_tax": None,
        "tax": None,
        "tax_unreviewed": None,
        "unplaced_spending": None,
        "unplaced_income": None,
        "not_spending": None,
        "own_month": True,
        "own_month_said": None,
    }


def test_the_overview_says_of_this_months_totals_what_the_viewers_own_page_says(
    kites: World,
) -> None:
    """Kites booked as not spending: no spending figure counts them, which the banner says, as
    Casey's own page does; and nobody else is told it, whatever Casey shares."""
    conn = kites.connect()
    try:
        categories.set_kind(conn, KITES, Kind.NOT_SPENDING, now=kites.clock())
    finally:
        conn.close()
    kites.choose("casey", frozenset(Facet))
    kites.recompute()

    review = bare(ready(bridge(kites, "casey").answer("overview"))["review"])

    assert review["spending"] is None
    # Every kite this month, the one already reviewed among them, as the page counts it.
    assert review["not_spending"] == "45.34"
    assert review["unplaced_spending"] == {"rows": 1, "moved": "23.45"}
    page = kites.signed_in("casey").get("/you").text
    assert "booked as not spending, such as a retirement contribution" in page
    assert "Leaves out" in page
    for other in ("avery", "blake"):
        told = bare(ready(bridge(kites, other).answer("overview"))["review"])
        assert (told["not_spending"], told["unplaced_spending"]) == (None, None), other


def test_the_overview_says_tax_apart_from_spending_and_with_it_as_the_own_page_does(
    kites: World,
) -> None:
    """Kites booked as tax: no spending figure counts them, so none of this month's spending
    waits in Review; the tax does, and the banner says how much of it waits, and both together
    for whoever counts tax as spending, each worked out by the engine. Casey's own page says the
    same; nobody else is told any of it, whatever Casey shares."""
    conn = kites.connect()
    try:
        categories.set_kind(conn, KITES, Kind.TAX, now=kites.clock())
    finally:
        conn.close()
    kites.choose("casey", frozenset(Facet))
    kites.recompute()

    review = bare(ready(bridge(kites, "casey").answer("overview"))["review"])

    assert review["spending"] is None
    assert review["spending_with_tax"] == "33.00"
    # Every kite this month, the one already reviewed among them, as the page counts it.
    assert (review["tax"], review["tax_unreviewed"]) == ("45.34", "33.00")
    page = kites.signed_in("casey").get("/you").text
    assert "of tax is not counted here" in page
    for other in ("avery", "blake"):
        told = bare(ready(bridge(kites, other).answer("overview"))["review"])
        assert (told["tax"], told["tax_unreviewed"], told["spending_with_tax"]) == (None,) * 3


def test_an_unreviewed_journal_entry_names_the_review_it_waits_on_to_its_reviewer(
    kites: World,
) -> None:
    # Casey shares everything, so the others see the rows, and nothing of the review.
    kites.choose("casey", frozenset(Facet))

    def reviews(username: str) -> tuple[int, set[str]]:
        answer = ready(bridge(kites, username).answer("transactions", {"show": "unreviewed"}))
        entries: list[dict[str, Any]] = answer["entries"]
        return len(entries), {e["review"] for e in entries if e["review"]}

    assert reviews("casey") == (
        5,
        {"casey-kite-1", "casey-kite-2", "casey-kite-3", "casey-row-1", "casey-where-1"},
    )
    for username in ("avery", "blake"):
        shown, named = reviews(username)
        assert shown >= 5
        assert not named & {"casey-kite-1", "casey-row-1", "casey-where-1"}


# Decisions, made through the desk


def test_accepting_a_row_takes_it_out_of_the_queue_and_recomputes(kites: World) -> None:
    casey = bridge(kites, "casey")

    done = decided(casey.act("accept", {"row": "casey-kite-1", "shown": KITES}))
    kites.recompute()

    assert done.outcome is Acted.ACCEPTED
    assert done.ruling == kites.told("casey", Numbered.RULING, newest(kites))
    assert (done.rows, done.changed) == (1, 0)
    assert "casey-kite-1" not in rows_of(ready(casey.answer("review")))
    assert ready(casey.answer("overview"))["review"]["waiting"] == 4


def test_an_accept_of_a_proposal_that_changed_since_it_was_shown_is_left_waiting(
    kites: World,
) -> None:
    casey = bridge(kites, "casey")
    before = newest(kites)

    done = decided(casey.act("accept", {"row": "casey-kite-1", "shown": "Expenses:Bunting"}))

    assert done == Decided(Acted.CHANGED, None, 0, 1)
    assert newest(kites) == before
    assert "casey-kite-1" in rows_of(ready(casey.answer("review")))


def test_a_group_is_accepted_bound_to_the_rows_shown(kites: World) -> None:
    casey = bridge(kites, "casey")
    shown = {"casey-kite-1": KITES, "casey-kite-2": KITES}

    done = decided(casey.act("accept_group", {"group": "Kites", "rows": shown}))

    assert (done.outcome, done.rows, done.changed) == (Acted.ACCEPTED, 2, 0)
    # A row of the group the app did not show waits to be seen.
    assert set(rows_of(ready(casey.answer("review")))) == {"casey-kite-3", "casey-row-1"}


def test_a_group_accept_that_names_a_changed_row_decides_the_rest_and_says_so(
    kites: World,
) -> None:
    casey = bridge(kites, "casey")
    shown = {"casey-kite-1": KITES, "casey-kite-2": "Expenses:Bunting", "nothing-at-all": KITES}

    done = decided(casey.act("accept_group", {"group": "Kites", "rows": shown}))

    assert (done.outcome, done.rows, done.changed) == (Acted.CHANGED, 1, 2)
    assert done.ruling == kites.told("casey", Numbered.RULING, newest(kites))


def test_a_decision_of_several_says_how_many_a_balance_check_held_back() -> None:
    """Of the rows a decision of several left waiting, those a balance check held back are told
    apart from those that changed, so the app can say why each was left; never when none was."""
    held = Decided(Acted.CHECKED, "token", rows=3, changed=2, checked=1).wire()
    assert (held["rows"], held["changed"], held["checked"]) == (3, 2, 1)
    assert "checked" not in Decided(Acted.CHANGED, "token", rows=3, changed=2).wire()


def test_a_group_with_no_answer_is_refused_never_accepted_as_nothing(kites: World) -> None:
    """Casey's row in "Unsure" has nothing suggested: an accept would apply no answer to it,
    so it is refused as unanswered, whatever it is said to be shown as, and nothing is saved."""
    casey = bridge(kites, "casey")
    before = newest(kites)

    done = casey.act("accept_group", {"group": "Unsure", "rows": {"casey-row-1": KITES}})

    assert done == Decided(Acted.UNANSWERED)
    assert newest(kites) == before


def test_a_row_is_booked_against_a_category_or_an_account_of_the_viewers_own(
    kites: World,
) -> None:
    casey = bridge(kites, "casey")
    shown = said("-10.00")

    booked = decided(
        casey.act("book", {"row": "casey-kite-1", "says": shown, "category": "Expenses:Bunting"})
    )
    loan = kites.account_ids["casey_named"]
    moved = decided(
        casey.act("book", {"row": "casey-kite-2", "says": said("-11.00"), "account": loan})
    )

    assert (booked.outcome, booked.rows) == (Acted.BOOKED, 1)
    assert (moved.outcome, moved.rows) == (Acted.MOVED, 1)
    assert set(rows_of(ready(casey.answer("review")))) == {"casey-kite-3", "casey-row-1"}


def test_a_rows_detail_tells_its_reviewer_its_history_by_name(kites: World) -> None:
    """``review_row`` tells the row's history as the desk does: each change, by whom, what it
    set and whether it stands; a change taken back stands no more."""
    casey = bridge(kites, "casey")
    first = decided(
        casey.act(
            "book", {"row": "casey-kite-1", "says": said("-10.00"), "category": "Expenses:Bunting"}
        )
    )
    assert ready(casey.answer("review_row", {"id": "casey-kite-1"}))["history"] == [
        {
            "ruling": first.ruling,
            "by": "you",
            "at": ANY,
            "set": ["category"],
            "standing": True,
            "undoable": True,
            "values": [
                {
                    "field": "category",
                    "was": {"category": {"name": "Expenses:Kites", "label": "Kites"}},
                    "now": {"category": {"name": "Expenses:Bunting", "label": "Bunting"}},
                }
            ],
            "left_for": [],
            "said": None,
        }
    ]
    decided(casey.act("undo", {"ruling": first.ruling}))

    history = ready(casey.answer("review_row", {"id": "casey-kite-1"}))["history"]
    assert [(c["set"], c["standing"]) for c in history] == [
        (["category"], False),
        (["taken back"], False),
    ]


@pytest.mark.parametrize(
    ("target", "outcome"),
    [
        ({"category": "groceries"}, Acted.NOT_AN_ACCOUNT),
        ({"category": "Equity:Review:Unresolved"}, Acted.NOT_AN_ACCOUNT),
        ({"category": "Equity:Opening"}, Acted.NOT_YOURS),
        ({"category": "Assets:Zq:AverySolo"}, Acted.NOT_YOURS),
        ({"account": "avery_solo"}, Acted.NOT_YOURS),
        ({"account": "joint_named"}, Acted.NOT_YOURS),
        ({"account": "no-such-account"}, Acted.NOT_YOURS),
    ],
)
def test_a_booking_the_desk_refuses_changes_nothing_and_says_why(
    kites: World, target: dict[str, str], outcome: Acted
) -> None:
    casey = bridge(kites, "casey")
    before = newest(kites)
    if "account" in target:
        target = {"account": kites.account_ids.get(target["account"], target["account"])}

    done = casey.act("book", {"row": "casey-kite-1", "says": said("-10.00"), **target})

    assert done == Decided(outcome)
    assert newest(kites) == before


def test_a_booking_of_a_row_the_bank_changed_since_it_was_shown_is_left_waiting(
    kites: World,
) -> None:
    casey = bridge(kites, "casey")
    before = newest(kites)
    stale = said("-99.00")

    assert casey.act("book", {"row": "casey-kite-1", "says": stale, "category": KITES}) == Decided(
        Acted.CHANGED, changed=1
    )
    assert casey.act("exclude", {"row": "casey-kite-1", "says": stale}) == Decided(
        Acted.CHANGED, changed=1
    )
    assert newest(kites) == before


def test_a_row_is_excluded_where_the_desk_allows_it(kites: World) -> None:
    casey = bridge(kites, "casey")

    done = decided(casey.act("exclude", {"row": "casey-kite-1", "says": said("-10.00")}))

    assert (done.outcome, done.rows) == (Acted.EXCLUDED, 1)
    assert ready(casey.answer("review_row", {"id": "casey-kite-1"}))["decision"] == "excluded"


def test_undo_takes_back_exactly_the_last_decision_and_only_the_viewers_own(kites: World) -> None:
    casey = bridge(kites, "casey")
    shown = {"casey-kite-1": KITES, "casey-kite-2": KITES, "casey-kite-3": KITES}
    accepted = decided(casey.act("accept_group", {"group": "Kites", "rows": shown}))
    assert accepted.ruling is not None

    # Nobody else can take it back, and the answer is the one a ruling that is not there gets.
    for username in ("avery", "blake"):
        assert bridge(kites, username).act("undo", {"ruling": accepted.ruling}) is Acted.MISSING
    # Nor by what another member would be told of it, nor by a number: a token is no id.
    ruled = newest(kites)
    avery = bridge(kites, "avery")
    assert avery.act("undo", {"ruling": kites.told("avery", Numbered.RULING, ruled)}) is (
        Acted.MISSING
    )
    assert casey.act("undo", {"ruling": ruled}) is Acted.MISSING
    assert casey.act("undo", {"ruling": str(ruled)}) is Acted.MISSING
    stale = kites.told("casey", Numbered.RULING, ruled + 100)
    assert casey.act("undo", {"ruling": stale}) is Acted.MISSING

    done = decided(casey.act("undo", {"ruling": accepted.ruling}))

    assert (done.outcome, done.rows) == (Acted.UNDONE, 3)
    assert set(rows_of(ready(casey.answer("review")))) >= {"casey-kite-1", "casey-kite-2"}
    # An undo is not a decision to take back.
    taken_back = kites.told("casey", Numbered.RULING, newest(kites))
    assert casey.act("undo", {"ruling": taken_back}) is Acted.MISSING


def test_where_it_went_is_answered_a_group_or_a_row_at_a_time(world: World) -> None:
    casey = bridge(world, "casey")
    (group,) = ready(casey.answer("where"))["groups"]
    rows = {row["id"]: row["says"] for row in group["rows"]}
    loan = world.account_ids["casey_named"]

    moved = decided(
        casey.act("move_group", {"title": group["title"], "rows": rows, "account": loan})
    )
    assert (moved.outcome, moved.rows) == (Acted.MOVED, 1)
    assert ready(casey.answer("where"))["groups"] == []
    assert moved.ruling is not None
    assert decided(casey.act("undo", {"ruling": moved.ruling})).outcome is Acted.UNDONE

    (row_id, shown) = next(iter(rows.items()))
    alone = decided(
        casey.act("move_row", {"row": row_id, "says": shown, "category": "Expenses:Kites"})
    )
    assert (alone.outcome, alone.rows) == (Acted.BOOKED, 1)
    stale = casey.act("move_row", {"row": row_id, "says": shown, "category": "Expenses:Kites"})
    assert stale == Decided(Acted.CHANGED, changed=1)


def test_where_it_went_takes_only_an_account_hearth_does_not_see(world: World) -> None:
    casey = bridge(world, "casey")
    (group,) = ready(casey.answer("where"))["groups"]
    rows = {row["id"]: row["says"] for row in group["rows"]}
    before = newest(world)

    for account in ("casey_checking", "casey_card", "joint_named", "avery_solo"):
        given = {"title": group["title"], "rows": rows, "account": world.account_ids[account]}
        assert casey.act("move_group", given) == Decided(Acted.NOT_YOURS)
    assert newest(world) == before


def test_a_row_its_bank_counts_offers_no_exclude_and_refuses_one(
    tmp_path: Path, clock: FakeClock
) -> None:
    settings = on_disk.build(tmp_path / "data", "fixture-passphrase", now=clock())
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)
    door = Bridge(settings, keeper, clock)
    door.sign_in("avery", "fixture-passphrase")

    rows = ready(door.answer("review"))["rows"]

    assert rows
    assert all(row["excludable"] is False for row in rows)
    row = rows[0]
    assert door.act("exclude", {"row": row["id"], "says": row["says"]}) == Decided(Acted.BANKS_ROW)


# Nothing that is not the viewer's, and nothing malformed


def everything_named(world: World) -> list[tuple[str, dict[str, object]]]:
    """Every decision, naming rows, groups, accounts and rulings on Casey's desk and nobody
    else's: what a viewer who is not Casey must not be able to change."""
    rows = [p[4] for p in household.PILE] + ["casey-kite-1"]
    loan = world.account_ids["casey_named"]
    found: list[tuple[str, dict[str, object]]] = []
    for row in rows:
        found += [
            ("accept", {"row": row, "shown": KITES}),
            ("book", {"row": row, "says": said("-10.00"), "category": KITES}),
            ("book", {"row": row, "says": said("-10.00"), "account": loan}),
            ("exclude", {"row": row, "says": said("-10.00")}),
            ("move_row", {"row": row, "says": said("-10.00"), "account": loan}),
            ("move_group", {"title": "x", "rows": {row: said("-10.00")}, "category": KITES}),
        ]
    found += [
        ("accept_group", {"group": group, "rows": dict.fromkeys(rows, KITES)})
        for group in ("Kites", "Unsure")
    ]
    conn = db.connect(world.settings.database)
    try:
        caseys = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM review_rulings WHERE member_id = ?", (world.member_ids["casey"],)
            )
        ]
    finally:
        conn.close()
    assert caseys
    found += [("undo", {"ruling": ruling}) for ruling in caseys]
    return found


@pytest.mark.parametrize("viewer", ["avery", "blake"])
def test_no_decision_on_what_is_not_the_viewers_changes_anything(kites: World, viewer: str) -> None:
    door = bridge(kites, viewer)
    casey = bridge(kites, "casey")
    # One decision of Casey's to try taking back.
    casey.act("accept", {"row": "casey-kite-3", "shown": KITES})
    kites.recompute()
    before = newest(kites)
    queue = ready(casey.answer("review"))

    for action, given in everything_named(kites):
        assert door.act(action, given) is Acted.MISSING, (action, given)

    assert newest(kites) == before
    assert ready(casey.answer("review")) == queue


@pytest.mark.parametrize(
    ("action", "given"),
    [
        ("accept", {"row": "casey-kite-1"}),
        ("accept", {"row": "casey-kite-1", "shown": KITES, "note": "x"}),
        ("accept", {"row": 5, "shown": KITES}),
        ("accept_group", {"group": "Kites", "rows": []}),
        ("accept_group", {"group": "Kites", "rows": {}}),
        ("accept_group", {"group": "Kites", "rows": {"casey-kite-1": 5}}),
        ("book", {"row": "casey-kite-1", "says": "x", "category": KITES, "account": "y"}),
        ("book", {"row": "casey-kite-1", "says": "x"}),
        ("book", {"row": "casey-kite-1", "says": "x", "category": "  "}),
        ("exclude", {"row": "casey-kite-1"}),
        ("undo", {}),
        ("undo", {"ruling": "1"}),
        ("undo", {"ruling": True}),
        ("undo", {"ruling": 0}),
        ("split", {"row": "casey-kite-1"}),
        ("note", {"row": "casey-kite-1", "note": "x"}),
    ],
)
def test_a_decision_given_what_it_does_not_take_is_missing(
    kites: World, action: str, given: dict[str, object]
) -> None:
    before = newest(kites)

    assert bridge(kites, "casey").act(action, given) is Acted.MISSING
    assert newest(kites) == before


def test_a_sync_takes_nothing_beside_its_name(kites: World) -> None:
    assert bridge(kites, "casey").act("sync", {"row": "casey-kite-1"}) is Acted.MISSING


def test_signed_out_a_decision_is_told_what_every_action_is(kites: World) -> None:
    door = Bridge(kites.settings, kites.bookkeeper, kites.clock)
    before = newest(kites)

    assert door.act("accept", {"row": "casey-kite-1", "shown": KITES}) is Acted.SIGNED_OUT
    assert newest(kites) == before


def test_a_decision_crosses_the_wire_with_what_it_decided(kites: World) -> None:
    written: list[str] = []
    lines = [
        json.dumps({"id": 1, "sign_in": {"username": "casey", "password": password_of("casey")}}),
        json.dumps({"id": 2, "act": "accept", "with": {"row": "casey-kite-1", "shown": KITES}}),
        json.dumps({"id": 3, "act": "accept", "with": {"row": "nobody", "shown": KITES}}),
        json.dumps({"id": 4, "act": "accept", "with": [1]}),
    ]

    stdio.serve(Bridge(kites.settings, kites.bookkeeper, kites.clock), lines, written.append)

    replies = [json.loads(line) for line in written]
    assert replies[1] == {
        "id": 2,
        "outcome": "accepted",
        "ruling": kites.told("casey", Numbered.RULING, newest(kites)),
        "rows": 1,
        "changed": 0,
    }
    assert replies[2] == {"id": 3, "outcome": "missing"}
    assert replies[3] == {"id": None, "error": "bad request"}


# One shape, checked from both sides


@pytest.mark.parametrize(
    ("fixture", "ask", "given"),
    [
        ("review", "review", {}),
        ("review_row", "review_row", {"id": "casey-kite-2"}),
        ("where", "where", {}),
        ("review_sitting", "review_sitting", {"since": "none", "since_leave": "none"}),
    ],
)
def test_the_review_screens_have_the_shape_the_app_decodes(
    kites: World, fixture: str, ask: str, given: dict[str, object]
) -> None:
    """``review.json``, ``review_row.json`` and ``where.json`` are what the app's own tests
    decode (``apple/HearthKit``)."""
    casey = bridge(kites, "casey")
    if given.get("since") == "none":
        # A sitting begun before anything: what `starts` tells casey of none.
        given = {
            "since": kites.told("casey", Numbered.RULING, 0),
            "since_leave": kites.told("casey", Numbered.LEAVE, 0),
        }
    casey.act("accept", {"row": "casey-kite-1", "shown": KITES})
    example = json.loads((FIXTURES / f"{fixture}.json").read_text())

    assert differences(ready(casey.answer(ask, given)), example["answer"]) == []


def test_a_decisions_reply_has_the_shape_the_app_decodes(kites: World) -> None:
    example = json.loads((FIXTURES / "decided.json").read_text())
    done = decided(bridge(kites, "casey").act("accept", {"row": "casey-kite-1", "shown": KITES}))

    assert differences({"id": 1, **done.wire()}, example) == []


def test_the_household_the_mac_app_reviews_has_a_group_one_accept_settles_and_a_transfer(
    tmp_path: Path, clock: FakeClock
) -> None:
    """What the Mac app's end-to-end test of Review counts on, read as ``hearth bridge``
    reads the household ``tests.native.on_disk`` writes."""
    settings = on_disk.build(tmp_path / "data", "fixture-passphrase", now=clock())
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)
    door = Bridge(settings, keeper, clock)
    door.sign_in("avery", "fixture-passphrase")

    answer = ready(door.answer("review"))

    assert answer["remaining"]["rows"] == on_disk.WAITING
    assert answer["elsewhere"]["rows"] == on_disk.ELSEWHERE
    waiting = on_disk.WAITING + on_disk.ELSEWHERE
    assert ready(door.answer("overview"))["review"]["waiting"] == waiting
    (transfer,) = ready(door.answer("where"))["groups"]
    assert (transfer["title"], transfer["accounts"]) == ("Online transfer to SAV 0417", [])
    assert "Expenses:FoodAndDrink:Groceries" in [c["name"] for c in transfer["categories"]]
    first = answer["groups"][0]
    assert (first["name"], first["size"], first["one_decision"]) == (
        "Food and drink: groceries",
        2,
        True,
    )
    assert first["suggested"][0]["label"] == "Groceries"


def test_the_review_page_names_a_rows_currency_beside_it(world: World) -> None:
    """On the web as in the app: a row in euros says so beside its amount, under the sum that
    leaves it out and says so."""
    _euro_row(world, "casey-euro-1", CASEY, "-12.5", priced=False)

    page = world.signed_in("casey").get("/review").text

    assert "not counting 1 in EUR" in page
    assert re.search(r"12\.50 EUR</td>", page), "the row does not say its currency"
