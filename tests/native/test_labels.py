"""A category's label is what a person reads of it on every screen the doorway answers, read
through one function (``names.labelled``), its ledger name still sent beside it as the key
(``docs/categories.md``, "Where a label is read").

The household of ``tests/learned.py`` is where suggestions and their reasons are: Avery
booked a row of the shared grocer's as Pantry, so the grocer's later rows on Avery's account
are suggested as Pantry, "Pantry once before". The spending screen's household
(``tests/native/test_spending.py``) is where Spending, Categories and the statements are.
"""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from hearth import books, catalogue
from hearth.native.common import Acted
from hearth.native.doorway import SCREENS, Doorway
from hearth.sharing import DEFAULT_SHARED, Facet
from tests import learned as learned_household
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.learned import Learned
from tests.native.test_spending import TODAY, books_text, household, kept_as
from tests.native.untold import untold

PANTRY = learned_household.PANTRY
GROCERIES = "Expenses:Zq:Food:Groceries"
DINING = "Expenses:Zq:Food:Dining"
HOME = "Expenses:Zq:Home"


def door(fresh: FirstDay, viewer: str) -> Doorway:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer, clock=fresh.clock)


def act(fresh: FirstDay, viewer: str, action: str, **given: object) -> Any:
    done = door(fresh, viewer).act(action, given)
    return done.value if isinstance(done, Acted) else done.wire()


def walk(answer: object) -> Iterator[dict[str, Any]]:
    """Every object of an answer."""
    if isinstance(answer, dict):
        yield answer
        for value in answer.values():
            yield from walk(value)
    elif isinstance(answer, list):
        for item in answer:
            yield from walk(item)


def named(answer: Any, name: str) -> list[str]:
    """Every label an answer gives the category `name`, wherever it sends it by its key."""
    return [o["label"] for o in walk(answer) if o.get("name") == name and "label" in o]


@pytest.fixture
def labelled_pantry(learned: Learned) -> Iterator[Learned]:
    """Avery labels Pantry "Larder", for as long as a test needs; then takes it back."""
    done = act(learned.fresh, "avery", "label_category", category=PANTRY, label="Larder")
    yield learned
    assert act(learned.fresh, "avery", "undo_category", act=done["act"])["outcome"] == "undone"


def test_a_suggestion_its_reason_its_group_and_the_journal_read_the_label(
    labelled_pantry: Learned,
) -> None:
    fresh = labelled_pantry.fresh
    avery: Any = door(fresh, "avery")
    queue = avery.answer("review", {})
    rows = [r for g in queue["groups"] for r in g.get("rows", []) if isinstance(r, dict)]
    rows += [r for r in queue.get("rows", []) if isinstance(r, dict)]
    suggested = [r for r in rows if (r.get("suggested") or {}).get("name") == PANTRY]

    assert suggested, queue
    for row in suggested:
        assert row["suggested"] == {"name": PANTRY, "label": "Larder"}
        assert row["reason"] == "Larder once before"
    titles = [
        g["title"] for g in queue["groups"] if [s["name"] for s in g["suggested"]] == [PANTRY]
    ]
    assert titles == ["Larder"]
    # The group's key is the books' own, so a group decision made before still names it.
    keys = [g["name"] for g in queue["groups"] if [s["name"] for s in g["suggested"]] == [PANTRY]]
    assert keys == ["Zq: pantry"]
    journal = avery.answer("transactions", {"limit": 200})
    reasons = {e["reason"] for e in journal["entries"] if e["reason"]}
    assert "Larder once before" in reasons
    assert "Pantry once before" not in reasons
    assert set(named(journal, PANTRY)) == {"Larder"}
    # Searching the queue by the label finds what is suggested as it.
    found = avery.answer("review", {"text": "larder"})
    assert {
        r["suggested"]["name"]
        for g in found["groups"]
        for r in g.get("rows", [])
        if isinstance(r, dict)
    } <= {PANTRY}


def test_a_row_and_its_history_read_the_label_its_key_stays_the_books_name(
    labelled_pantry: Learned,
) -> None:
    fresh = labelled_pantry.fresh
    avery: Any = door(fresh, "avery")
    pile = labelled_pantry.pile()
    (booked,) = [
        i
        for i in pile
        if i.account == learned_household.AVERY_CHK
        and i.payee == learned_household.GROCER
        and i.amount == -14
    ]
    row = avery.answer("review_row", {"id": booked.review_id})

    assert row["state"] == "ready"
    assert row["booked"] == {"name": PANTRY, "label": "Larder"}
    assert "Larder" in named(row["categories"], PANTRY)
    # Its history said what was true, by ledger name, and reads it with today's label.
    told = [v for h in row["history"] for v in h["values"] if v["field"] == "category"]
    assert told
    assert all(
        (v["now"] or {}).get("category", {}).get("label") == "Larder" for v in told if v["now"]
    )
    assert all("Pantry" not in json.dumps(x) for x in named(row, PANTRY))


def test_nothing_in_the_books_or_what_they_are_computed_from_names_a_label(
    labelled_pantry: Learned,
) -> None:
    fresh = labelled_pantry.fresh
    standing = books.standing(fresh.settings)
    fresh.bookkeeper.recompute(wait=True)

    assert books.standing(fresh.settings) == standing
    assert "Larder" not in fresh.settings.books_file.read_text()
    assert all("Larder" not in i.group for i in labelled_pantry.pile())


def test_spending_categories_and_statements_read_the_label_and_group_as_members_said(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = household(tmp_path, clock)
    act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
    made = act(fresh, "avery", "new_group", section="spending", label="Essentials")["group"]
    act(fresh, "avery", "group_category", category=HOME, group=made)
    act(fresh, "avery", "group_category", category=GROCERIES, group=made)
    act(fresh, "avery", "order_groups", groups=[made])
    avery: Any = door(fresh, "avery")

    spent = avery.answer("spending", {})
    assert set(named(spent["categories"], GROCERIES)) == {"Food shop"}
    assert [(g["name"], g["label"], g["categories"]) for g in spent["groups"]] == [
        (made, "Essentials", [GROCERIES, HOME]),
        ("Expenses:Zq", "Zq", [DINING]),
    ]
    statement = avery.answer("income_statement", {"columns": "month"})
    spending = [g for g in statement["groups"] if g["section"] == "spending"]
    assert [(g["name"], g["categories"]) for g in spending] == [
        (made, [GROCERIES, HOME]),
        ("Expenses:Zq", [DINING]),
    ]
    assert "Food shop" in named(statement["expenses"], GROCERIES)
    assert set(named(avery.answer("categories", {}), GROCERIES)) == {"Food shop"}


def test_a_hidden_category_leaves_the_pickers_but_never_a_row_that_uses_it(
    labelled_pantry: Learned,
) -> None:
    """Avery hides Pantry when unused; Avery's twelve months book to it, so it shows."""
    fresh = labelled_pantry.fresh
    act(fresh, "avery", "hide_category", category=PANTRY, hide=True)
    pile = labelled_pantry.pile()
    (row,) = [
        i
        for i in pile
        if i.account == learned_household.AVERY_CHK
        and i.payee == learned_household.GROCER
        and i.amount == -14
    ]
    found: Any = door(fresh, "avery").answer("review_row", {"id": row.review_id})
    assert PANTRY in [c["name"] for c in found["categories"]]
    act(fresh, "avery", "hide_category", category=PANTRY, hide=False)


def reads(fresh: FirstDay, screen: str, given: dict[str, object]) -> int:
    """How many times the household's acts are read to answer one ask."""
    count = [0]
    read = catalogue.CatalogueStore.read

    def counting(self: Any) -> Any:
        count[0] += 1
        return read(self)

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(catalogue.CatalogueStore, "read", counting)
        assert door(fresh, "avery").answer(screen, given)["state"] == "ready", screen
    return count[0]


@pytest.mark.parametrize("screen", sorted(SCREENS))
def test_the_households_acts_are_read_once_for_each_ask(
    tmp_path: Path, clock: FakeClock, screen: str
) -> None:
    fresh = household(tmp_path, clock)
    act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
    given: dict[str, object] = {}
    if screen in {"account", "review_row", "price_history", "ledger_check", "entry"}:
        pytest.skip("asked of one thing, which the screens' own tests name")
    if screen == "income_statement":
        given = {"columns": "month"}
    answer = door(fresh, "avery").answer(screen, given)
    if answer["state"] != "ready":
        pytest.skip(f"{screen} is not there for this household")

    assert reads(fresh, screen, given) == 1


EVERYTHING = frozenset(Facet)
SHORT = [frozenset(), DEFAULT_SHARED, *(EVERYTHING - {facet} for facet in Facet)]
SHORT_IDS = ["nothing", "the default", *(f"all but {facet.value}" for facet in Facet)]


CATEGORY_SCREENS: list[tuple[str, Any]] = [
    ("spending", {}),
    *(("spending", {"month": f"2026-{m:02d}"}) for m in (2, 9, 10)),
    ("categories", {}),
    ("categories", {"month": "2026-09"}),
    *(("income_statement", {"columns": c}) for c in ("month", "quarter", "year")),
    ("statement_summary", {}),
    ("year_by_year", {}),
    ("review", {}),
    ("review", {"text": "food shop"}),
    ("where", {}),
    ("transactions", {"within": "statements", "limit": 200}),
    ("transactions", {"within": "statements", "text": "Zq Grocer"}),
    ("transactions", {"within": "statements", "category": GROCERIES}),
    ("transactions", {"within": "statements", "category": "Expenses:Zq:Falconry"}),
]
"""Every screen that tells a category, asked every way that reads only the viewer's own scope:
a figure another member shares as a total, such as Overview's, is no category's."""


def every_screen(fresh: FirstDay) -> list[Any]:
    avery: Any = door(fresh, "avery")
    found = []
    for screen, given in CATEGORY_SCREENS:
        answer = avery.answer(screen, given)
        found.append({k: v for k, v in untold(answer).items() if k != "computed_at"})
    return found


@pytest.mark.parametrize("shared", SHORT, ids=SHORT_IDS)
def test_labels_tell_nothing_of_another_members_private_activity(
    tmp_path: Path, shared: frozenset[Facet]
) -> None:
    """Two households alike but that in one Blake keeps falcons from Blake's own wallet.
    Avery labels groceries and makes a group of them: on every screen that tells a category,
    Avery is told the same of both, every field, whatever Blake shares short of everything."""
    told = []
    for blake in (True, False):
        fresh = kept_as(
            tmp_path / str(blake), FakeClock(noon(TODAY)), books_text(blake=blake), TODAY
        )
        share(fresh, "blake", shared)
        act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
        made = act(fresh, "avery", "new_group", section="spending", label="Essentials")
        act(fresh, "avery", "group_category", category=GROCERIES, group=made["group"])
        told.append(scrub(every_screen(fresh), made["group"]))

    assert told[0] == told[1]
    assert "Falconry" not in json.dumps(told[0])


def scrub(answers: Any, group: str) -> Any:
    """Answers without what two households differ by however alike: an act's token and a
    group's random id."""
    text = json.dumps(answers).replace(group, "GROUP")
    found = json.loads(text)
    for o in walk(found):
        for key in ("act", "id"):
            if isinstance(o.get(key), str):
                o[key] = "X"
    return found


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


def test_a_page_reads_every_category_as_its_name_says(labelled_pantry: Learned) -> None:
    """The web pages are not the doorway: they read no label, and say Pantry still."""
    page = labelled_pantry.fresh.signed_in("avery").get("/review").text
    assert "Larder" not in page


BRANCHED = "2026-01-01 open Expenses:Food\n2026-01-01 open Expenses:Food:Dining\n" + "".join(
    f'2026-{m:02d}-03 * "Zq Landlord" ""\n  Assets:Avery:Zq:Checking  -1000.00 USD\n'
    f"  {HOME}\n"
    f'2026-{m:02d}-05 * "Zq Snack" ""\n  Assets:Avery:Zq:Checking  -5.00 USD\n'
    "  Expenses:Food\n"
    f'2026-{m:02d}-06 * "Zq Bistro" ""\n  Assets:Avery:Zq:Checking  -50.00 USD\n'
    "  Expenses:Food:Dining\n"
    for m in range(1, 7)
)
"""Avery books a category, `Expenses:Food`, and one beneath it, `Expenses:Food:Dining`, so
`Expenses:Food` is both one category's own money and the branch that adds up both."""


def branched(tmp_path: Path, clock: FakeClock) -> FirstDay:
    from tests.native.test_spending import HEAD

    return kept_as(tmp_path, clock, HEAD + BRANCHED, date(2026, 6, 20))


def lines(answer: Any) -> dict[str, tuple[str, str]]:
    """The summary's lines by key: each with its label and its money now."""
    return {
        line["key"]: (line["label"], line["now"])
        for line in walk(answer)
        if "key" in line and "now" in line
    }


def nodes(node: Any) -> dict[str, str]:
    """Every line of an income statement's tree by its name, with its label."""
    found = {node["name"]: node["label"]}
    for child in node["children"]:
        found |= nodes(child)
    return found


def test_a_categorys_label_names_its_own_money_never_its_branchs_line(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery labels the category `Expenses:Food` "Snacks": its own 5.00 reads so, in the
    tree's line of it beneath the branch and wherever it is told alone; the line that adds up
    the branch, 55.00 with dining, is the branch's, and reads "Food"."""
    fresh = branched(tmp_path, clock)
    act(fresh, "avery", "label_category", category="Expenses:Food", label="Snacks")
    avery: Any = door(fresh, "avery")

    summary = avery.answer("statement_summary", {"from": "2026-06-01", "to": "2026-06-20"})
    assert lines(summary)["spending:Expenses:Food"] == ("Food", "55.00")
    tree = nodes(avery.answer("income_statement", {"columns": "month"})["expenses"])
    assert tree["Expenses:Food"] == "Food"
    assert "Snacks" not in json.dumps(summary)
    spent = avery.answer("spending", {})
    assert set(named(spent["categories"], "Expenses:Food")) == {"Snacks"}
    groups = [(g["name"], g["label"]) for g in spent["groups"]]
    assert ("Expenses:Food", "Food") in groups
    journal = avery.answer("transactions", {"category": "Expenses:Food", "limit": 50})
    assert set(named(journal, "Expenses:Food")) == {"Snacks"}
    assert set(named(journal, "Expenses:Food:Dining")) == {"Dining"}


def test_a_branch_reads_as_its_group_label_and_its_category_as_its_own(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The branch labelled "Eating" as a group, and the category of its name "Snacks": every
    line that adds up the branch reads "Eating", and every one of the category's own money
    reads "Snacks", on every screen."""
    fresh = branched(tmp_path, clock)
    act(fresh, "avery", "label_category", category="Expenses:Food", label="Snacks")
    assert act(fresh, "avery", "label_group", group="Expenses:Food", label="Eating")["act"]
    avery: Any = door(fresh, "avery")

    summary = avery.answer("statement_summary", {"from": "2026-06-01", "to": "2026-06-20"})
    assert lines(summary)["spending:Expenses:Food"] == ("Eating", "55.00")
    statement = avery.answer("income_statement", {"columns": "month"})
    assert nodes(statement["expenses"])["Expenses:Food"] == "Eating"
    assert [g["label"] for g in statement["groups"] if g["name"] == "Expenses:Food"] == ["Eating"]
    spent = avery.answer("spending", {})
    assert set(named(spent["categories"], "Expenses:Food")) == {"Snacks"}
    assert [g["label"] for g in spent["groups"] if g["name"] == "Expenses:Food"] == ["Eating"]
    categories = avery.answer("categories", {})
    assert [
        g["label"]
        for s in categories["sections"]
        for g in s["groups"]
        if g["name"] == "Expenses:Food"
    ] == ["Eating"]
    told = [c for s in categories["sections"] for g in s["groups"] for c in g["categories"]]
    assert set(named(told, "Expenses:Food")) == {"Snacks"}


def test_a_branch_label_is_told_only_where_the_viewer_is_shown_the_branch(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Blake's private falconry is under no branch Avery's categories are in: Blake labels it
    as a group; the label reaches no line of Avery's, whose branches are her own."""
    fresh = kept_as(
        tmp_path,
        clock,
        books_text(blake=True).replace("Expenses:Zq:Falconry", "Expenses:Mews:Falconry"),
        TODAY,
    )
    assert act(fresh, "blake", "label_group", group="Expenses:Mews", label="Secret birds")["act"]
    for viewer in ("avery",):
        for screen, given in CATEGORY_SCREENS:
            assert "Secret birds" not in json.dumps(door(fresh, viewer).answer(screen, given))
