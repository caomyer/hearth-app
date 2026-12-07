"""The categories screen (``docs/categories.md``), read only, with every figure checked against
the spending screen's own for the same month, never worked out a second way.

Avery's books are the spending screen's (``tests/native/test_spending.py``). Blake spends from
a wallet of Blake's own, in a category nobody else books, Falconry, and in Avery's own
categories too, and is paid; what leaks of it to Avery, from any field, count or presence, is
the pair's to say. What hearth has learned to suggest is the household of
``tests/learned.py``, whose members each teach it categories of their own.
"""

import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth.disclosure.categories import group_of
from hearth.native.doorway import Doorway
from hearth.sharing import DEFAULT_SHARED, Facet
from tests import learned as learned_household
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.learned import Learned
from tests.native.test_doorway import differences
from tests.native.test_spending import (
    HEAD,
    MONTHS,
    TODAY,
    books_text,
    household,
    kept_as,
)

FIXTURES = Path(__file__).parent / "fixtures"
D = Decimal
EVERYTHING = frozenset(Facet)
SHORT_OF_EVERYTHING = [frozenset(), DEFAULT_SHARED, *(EVERYTHING - {facet} for facet in Facet)]
SHORT_IDS = ["nothing", "the default", *(f"all but {facet.value}" for facet in Facet)]


def ask(fresh: FirstDay, viewer: str, *named: str, **given: object) -> Any:
    """`viewer`'s answer to the categories screen, or to the screen `named`, asked `given`."""
    screen = named[0] if named else "categories"
    return Doorway(fresh.settings, fresh.bookkeeper, viewer).answer(screen, given)


def listed(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every category of the answer, by its ledger name, with its section and group."""
    return {
        c["name"]: {**c, "section": s["key"], "group": g["name"]}
        for s in answer["sections"]
        for g in s["groups"]
        for c in g["categories"]
    }


def section(answer: dict[str, Any], key: str) -> dict[str, Any]:
    return next(s for s in answer["sections"] if s["key"] == key)


def test_every_category_is_in_its_section_with_the_spending_screens_own_figures(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = household(tmp_path, clock)
    answer, spent = ask(fresh, "avery"), ask(fresh, "avery", "spending")

    assert answer["state"] == "ready"
    for key in ("month", "period", "so_far", "through", "covered", "scope"):
        assert answer[key] == spent[key], key
    assert answer["usual"] == {"months": spent["usual"]["months"]} == {"months": 9}
    assert [c["month"] for c in answer["columns"]] == [c["month"] for c in spent["columns"]]
    found = listed(answer)
    assert {name: (c["section"], c["kind"]) for name, c in found.items()} == {
        "Expenses:Zq:Food:Dining": ("spending", "spending"),
        "Expenses:Zq:Food:Groceries": ("spending", "spending"),
        "Expenses:Zq:Home": ("spending", "spending"),
        "Income:Zq:Salary": ("income", "pay"),
        "Expenses:Zq:Retirement": ("not_spending", "not-spending"),
        "Expenses:Zq:Taxes": ("not_spending", "tax"),
    }
    # Each spending category is the spending screen's, figure for figure.
    for category in spent["categories"]:
        mine = found[category["name"]]
        for key in ("label", "amount", "usual", "rows", "months"):
            assert mine[key] == category[key], (category["name"], key)
    # And each section adds up to the spending screen's lines.
    assert section(answer, "spending")["amount"] == spent["spending"]
    assert section(answer, "spending")["usual"] == spent["usual"]["month"]
    assert section(answer, "income")["amount"] == spent["income"]
    kept = {k["key"]: k for k in spent["not_counted"]}
    not_spending = section(answer, "not_spending")
    assert D(not_spending["amount"]) == D(kept["tax"]["amount"]) + D(kept["not_spending"]["amount"])
    assert found["Expenses:Zq:Taxes"]["amount"] == kept["tax"]["amount"]
    assert found["Income:Zq:Salary"]["label"] == "Zq: Salary"
    # What moved between Avery's own accounts is a line beside them, no category.
    moved = not_spending["moved"]
    assert (moved["label"], moved["amount"], moved["rows"]) == (
        "Between your accounts",
        kept["moved"]["amount"],
        kept["moved"]["rows"],
    )
    assert [s["moved"] for s in answer["sections"][:2]] == [None, None]
    assert not any("Between" in name for name in found)
    # Nothing is learned from an inherited ledger alone: there is no rule to tell.
    assert all(c["rules"] == [] for c in found.values())


def test_groups_are_guessed_from_the_ledger_tree() -> None:
    among = ["Expenses:Food", "Expenses:Food:Dining", "Expenses:Groceries", "Expenses:A:B:C"]

    assert group_of("Expenses:Food:Dining", among) == "Expenses:Food"
    assert group_of("Expenses:Food", among) == "Expenses:Food"
    assert group_of("Expenses:Groceries", among) is None
    assert group_of("Expenses:A:B:C", among) == "Expenses:A"
    assert group_of("Income:Salary:Avery", []) == "Income:Salary"


def test_a_group_is_its_branch_in_words(tmp_path: Path, clock: FakeClock) -> None:
    answer = ask(household(tmp_path, clock), "avery")

    groups = [(g["name"], g["label"]) for g in section(answer, "spending")["groups"]]
    assert groups == [("Expenses:Zq", "Zq")]


def test_a_category_booked_only_before_the_twelve_months_is_listed_at_nothing(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Kites were bought in January 2026; asked in February 2027, that is before the twelve
    months, so it is listed, as a category the books hold rows of, at nothing in every one."""
    text = (
        HEAD
        + "2026-01-01 open Expenses:Zq:Kites\n"
        + '2026-01-07 * "Zq Kite Shop" ""\n  Assets:Avery:Zq:Checking  -42.00 USD\n'
        "  Expenses:Zq:Kites\n"
        + '2027-02-03 * "Zq Grocer" ""\n  Assets:Avery:Zq:Checking  -10.00 USD\n'
        "  Expenses:Zq:Food:Groceries\n"
    )
    fresh = kept_as(tmp_path, clock, text, date(2027, 2, 10))
    kites = listed(ask(fresh, "avery"))["Expenses:Zq:Kites"]

    assert (kites["amount"], kites["rows"], kites["usual"]) == ("0.00", 0, "0.00")
    assert kites["months"] == ["0.00"] * 12
    crawled(fresh, ("categories", {}))


def test_a_month_that_is_not_there_is_missing(tmp_path: Path, clock: FakeClock) -> None:
    fresh = household(tmp_path, clock)

    for given in ({"month": "2026-11"}, {"month": "2025-01"}, {"month": "October"}):
        assert ask(fresh, "avery", **given) == {"state": "missing"}, given


def crawled(fresh: FirstDay, *asked: tuple[str, dict[str, object]], viewer: str = "avery") -> None:
    from tests.native.test_click_through import Crawl

    crawl = Crawl(Doorway(fresh.settings, fresh.bookkeeper, viewer))
    for screen, given in asked:
        assert crawl.crawl(screen, given) > 0, (screen, given)


def test_every_figure_leads_to_exactly_what_makes_it_up(tmp_path: Path, clock: FakeClock) -> None:
    fresh = household(tmp_path, clock, blake=True)
    for viewer in ("avery", "blake"):
        months: list[dict[str, object]] = [{}, {"month": "2026-09"}, {"month": "2026-02"}]
        for given in months:
            crawled(fresh, ("categories", given), viewer=viewer)


def test_the_fixtures_shape_is_what_the_categories_screen_answers(
    tmp_path: Path, clock: FakeClock, learned: Learned
) -> None:
    """``categories.json`` is what the app's own tests decode (``apple/HearthKit``): told of a
    household with no rule to tell, and of one whose rules are the viewer's."""
    example = json.loads((FIXTURES / "categories.json").read_text())["answer"]

    assert differences(ask(household(tmp_path, clock), "avery"), example) == []
    from tests.native.test_click_through import bare

    # Its months there are too few for a usual month, which no figure then leads to.
    taught = Doorway(learned.fresh.settings, learned.fresh.bookkeeper, "avery")
    assert differences(bare(taught.answer("categories", {})), bare(example)) == []


# Blake's private money, the pair.

BLAKES = """\
2026-{m:02d}-12 * "Zq Mews" ""
  Assets:Blake:Zq:Wallet  -{falconry} USD
  Expenses:Zq:Falconry
2026-{m:02d}-13 * "Zq Grocer" ""
  Assets:Blake:Zq:Wallet  -{groceries} USD
  Expenses:Zq:Food:Groceries
2026-{m:02d}-14 * "Zq Bistro" ""
  Assets:Blake:Zq:Wallet  -7.77 USD
  Expenses:Zq:Food:Dining
2026-{m:02d}-15 * "Zq Payroll" ""
  Assets:Blake:Zq:Wallet  900.00 USD
  Income:Zq:Salary
"""
"""Each month, Blake's falconry, groceries and a meal from Blake's own wallet, and pay into it:
a category nobody else books, and Avery's own, and Avery's own income."""


def blakes(today: date) -> str:
    text = ""
    for m in MONTHS:
        if m > today.month:
            break
        amount = D("73.19") + m
        text += BLAKES.format(m=m, falconry=amount, groceries=amount + D("0.50"))
    return text


def paired(tmp_path: Path, spends: bool) -> FirstDay:
    text = books_text(blake=False) + (blakes(TODAY) if spends else "")
    return kept_as(tmp_path, FakeClock(noon(TODAY)), text, TODAY)


def share(fresh: FirstDay, username: str, shared: frozenset[Facet]) -> None:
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


ASKED: list[dict[str, object]] = [{}] + [{"month": f"2026-{m:02d}"} for m in MONTHS]
"""This month plainly, and every month of Avery's books by name."""


def every_month(fresh: FirstDay, viewer: str) -> list[dict[str, Any]]:
    return [
        {k: v for k, v in ask(fresh, viewer, **given).items() if k != "computed_at"}
        for given in ASKED
    ]


@pytest.fixture(scope="module")
def pair(tmp_path_factory: pytest.TempPathFactory) -> tuple[FirstDay, FirstDay]:
    """Two households the same in every way but that in one Blake spends and is paid."""
    return (
        paired(tmp_path_factory.mktemp("spent"), True),
        paired(tmp_path_factory.mktemp("not-spent"), False),
    )


@pytest.mark.parametrize("shared", SHORT_OF_EVERYTHING, ids=SHORT_IDS)
def test_nothing_of_a_members_categories_they_do_not_share_in_full_reaches_another(
    pair: tuple[FirstDay, FirstDay], shared: frozenset[Facet]
) -> None:
    """Blake shares less than everything: whatever Blake spends or is paid, in a category of
    Blake's own or in Avery's, no category, figure, count or rule of any month Avery can ask
    for is other than it is when Blake spent and earned nothing at all."""
    spent, not_spent = pair
    for fresh in pair:
        share(fresh, "blake", shared)

    told = every_month(spent, "avery")

    assert all(a["state"] == "ready" for a in told)
    assert all(a["scope"]["without"] == ["Blake"] for a in told)
    assert told == every_month(not_spent, "avery")
    assert "Falconry" not in json.dumps(told)


def test_a_member_sharing_everything_is_in_the_categories_of_whoever_they_share_with(
    tmp_path: Path,
) -> None:
    """The pair can tell: once Blake shares every facet, Blake's falconry is a category Avery
    is told of, and Blake's groceries are in Avery's."""
    spent, not_spent = paired(tmp_path / "spent", True), paired(tmp_path / "not-spent", False)
    for fresh in (spent, not_spent):
        share(fresh, "blake", EVERYTHING)

    told, alone = listed(ask(spent, "avery")), listed(ask(not_spent, "avery"))

    assert told["Expenses:Zq:Falconry"]["amount"] == str(D("73.19") + 10)
    assert "Expenses:Zq:Falconry" not in alone
    groceries = D(told["Expenses:Zq:Food:Groceries"]["amount"])
    assert groceries == D(alone["Expenses:Zq:Food:Groceries"]["amount"]) + D("73.19") + 10 + D(
        "0.50"
    )
    crawled(spent, ("categories", {}))


# What hearth has learned, told only to those it learned for.

RULES: dict[str, dict[str, set[str]]] = {
    "avery": {
        "Expenses:Zq:Hearthstone": {"Zq Joint Market is usually Hearthstone"},
        "Expenses:Zq:Jointly": {"Zq Avery Deli is usually Jointly"},
        "Expenses:Zq:Marzipan": {
            "Zq Avery Deli is usually Marzipan",
            "What the bank calls Restaurant is usually Marzipan",
        },
        "Expenses:Zq:Pantry": {"Zq Shared Grocer is usually Pantry"},
    },
    "blake": {
        "Expenses:Zq:Hearthstone": {"Zq Joint Market is usually Hearthstone"},
        "Expenses:Zq:Jointly": {"Zq Avery Deli is usually Jointly"},
        "Expenses:Zq:Falconry": {
            "Zq Shared Grocer is usually Falconry",
            "What the bank calls Groceries is usually Falconry",
        },
        "Expenses:Zq:Gryphonry": {"Zq Avery Deli is usually Gryphonry"},
    },
    "casey": {},
}
"""What each member is told hearth has learned, by category, as each rule begins: from the
accounts they own, alone or together, and from no other."""


def rules_of(answer: dict[str, Any]) -> dict[str, set[str]]:
    return {
        name: {rule["says"].split(":", 1)[0] for rule in c["rules"]}
        for name, c in listed(answer).items()
        if c["rules"]
    }


@pytest.mark.parametrize(
    "scenario",
    ["defaults", "everyone shares nothing", "both share everything", "everyone shares everything"],
)
@pytest.mark.parametrize("viewer", learned_household.USERNAMES)
def test_a_rule_is_told_to_the_owners_it_learned_for_and_to_nobody_else(
    learned: Learned, scenario: str, viewer: str
) -> None:
    """Whatever anyone shares, a member is told what hearth learned on the accounts they own,
    alone or with others, each said as a suggestion with what it rests on, and never what it
    learned on anyone else's, though every category of it be theirs to see."""
    from tests.test_privacy_boundary import LEARNED_SCENARIOS

    choices = dict.fromkeys(learned_household.USERNAMES, DEFAULT_SHARED)
    choices.update(LEARNED_SCENARIOS[scenario])
    for username, shared in choices.items():
        learned.choose(username, shared)
    answer = Doorway(learned.fresh.settings, learned.fresh.bookkeeper, viewer).answer(
        "categories", {}
    )

    assert rules_of(answer) == RULES[viewer]
    owned = {
        learned.account_ids[account]
        for account, owners in learned_household.OWNERS.items()
        if viewer in owners
    }
    for category in listed(answer).values():
        for rule in category["rules"]:
            assert rule["on"], rule
            assert {a["id"] for a in rule["on"]} <= owned, rule
            assert rule["suggested"] is True
            assert "hearth suggests it" in rule["says"]
    marzipan = listed(answer).get("Expenses:Zq:Marzipan", {"rules": []})["rules"]
    if viewer == "avery":
        deli = next(r for r in marzipan if r["source"] == "ledger")
        assert (deli["latest"], deli["agree"], deli["in_all"]) == (3, 3, 3)
        assert deli["says"] == (
            "Zq Avery Deli is usually Marzipan: hearth suggests it, as the last 3 entries of it"
            " in your ledger agree."
        )
        bank = next(r for r in marzipan if r["source"] == "bank")
        assert (bank["merchant"], bank["latest"], bank["agree"]) == ("Restaurant", 3, 3)


@pytest.fixture(scope="module")
def taught_twice(tmp_path_factory: pytest.TempPathFactory) -> tuple[Learned, Learned]:
    """The household of ``tests/learned.py`` twice, the same in every way but that in one
    Blake also books a later row of Blake's own as a category nobody else has."""
    day = noon(learned_household.TODAY)
    once = learned_household.build(tmp_path_factory.mktemp("once"), FakeClock(day))
    twice = learned_household.build(tmp_path_factory.mktemp("twice"), FakeClock(day))
    clock = twice.fresh.clock
    clock.advance(timedelta(hours=1))
    learned_household._book(
        twice,
        "blake",
        twice.row(learned_household.BLAKE_CHK, learned_household.GROCER, "23.50"),
        "Expenses:Zq:Wyvernry",
    )
    for fresh in (once, twice):
        fresh.pile()
    return once, twice


def unnamed(answer: Any) -> Any:
    """`answer` without the ids of accounts, which differ between two households however
    alike, as each is made at random (``accounts.register``)."""
    if isinstance(answer, list):
        return [unnamed(item) for item in answer]
    if isinstance(answer, dict):
        return {k: unnamed(v) for k, v in answer.items() if k != "id"}
    return answer


@pytest.mark.parametrize("shared", SHORT_OF_EVERYTHING, ids=SHORT_IDS)
def test_what_a_member_teaches_on_their_own_accounts_changes_nothing_another_is_told(
    taught_twice: tuple[Learned, Learned], shared: frozenset[Facet]
) -> None:
    """Blake shares less than everything: whatever Blake decides on Blake's own rows, and so
    whatever hearth learns from it, no field of Avery's or Casey's categories is other than it
    is when Blake decided nothing more."""
    once, twice = taught_twice
    for fresh in (once, twice):
        fresh.choose("blake", shared)

    def told(fresh: Learned, viewer: str) -> list[Any]:
        door = Doorway(fresh.fresh.settings, fresh.fresh.bookkeeper, viewer)
        found = [door.answer("categories", g) for g in ({}, {"month": "2026-09"})]
        return [unnamed({k: v for k, v in a.items() if k != "computed_at"}) for a in found]

    for viewer in ("avery", "casey"):
        assert told(once, viewer) == told(twice, viewer), viewer
        assert "Wyvernry" not in json.dumps(told(twice, viewer))
    # Blake is told what Blake taught.
    assert "Wyvernry" in json.dumps(told(twice, "blake"))
