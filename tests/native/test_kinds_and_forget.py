"""The two acts on the household's categories that change the books (``docs/categories.md``,
"Acts that change the books"): a category's kind, and forgetting what a rule learned. Each is
in the same log as the display acts, read by every recompute and part of ``books.standing``,
and each, like every act, can make no recompute fail.

The spending screen's household (``tests/native/test_spending.py``) is where kinds move money;
the household of ``tests/learned.py`` is where rules are learned and forgotten.
"""

import hashlib
import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from hearth import books, categories, db
from hearth.categories import Kind
from hearth.native.common import Acted
from hearth.native.doorway import Doorway
from hearth.sharing import DEFAULT_SHARED, Facet
from tests import learned as learned_household
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.learned import Learned
from tests.native.test_doorway import FIXTURES, differences
from tests.native.test_spending import TODAY, books_text, household, kept_as

GROCERIES = "Expenses:Zq:Food:Groceries"
DINING = "Expenses:Zq:Food:Dining"
HOME = "Expenses:Zq:Home"
FALCONRY = "Expenses:Zq:Falconry"
PANTRY = learned_household.PANTRY
GRYPHONRY = learned_household.GRYPHONRY


def door(fresh: FirstDay, viewer: str) -> Any:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer, clock=fresh.clock)


def act(fresh: FirstDay, viewer: str, action: str, **given: object) -> Any:
    done = door(fresh, viewer).act(action, given)
    return done.value if isinstance(done, Acted) else done.wire()


def recomputed(fresh: FirstDay) -> None:
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def categories_of(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        c["name"]: {**c, "section": s["key"]}
        for s in answer["sections"]
        for g in s["groups"]
        for c in g["categories"]
    }


def crawled(fresh: FirstDay, viewer: str = "avery") -> None:
    from tests.native.test_click_through import Crawl

    crawl = Crawl(door(fresh, viewer))
    for screen, given in (
        ("spending", {}),
        ("categories", {}),
        ("income_statement", {"columns": "month"}),
        ("statement_summary", {}),
        ("overview", {}),
    ):
        assert crawl.crawl(screen, given) > 0, screen


def test_a_kind_moves_money_from_spending_to_tax_and_every_figure_still_foots(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = household(tmp_path, clock)
    spent = door(fresh, "avery").answer("spending", {})
    groceries = next(c for c in spent["categories"] if c["name"] == GROCERIES)

    done = act(fresh, "avery", "set_kind", category=GROCERIES, kind="tax")
    assert done["outcome"] == "amended"
    assert done["act"]
    recomputed(fresh)

    after = door(fresh, "avery").answer("spending", {})
    assert GROCERIES not in {c["name"] for c in after["categories"]}
    moved = float(groceries["amount"])
    assert float(after["spending"]) == pytest.approx(float(spent["spending"]) - moved)
    assert float(after["tax"]) == pytest.approx(float(spent["tax"]) + moved)
    told = categories_of(door(fresh, "avery").answer("categories", {}))[GROCERIES]
    assert (told["section"], told["kind"], told["kind_set"]) == ("not_spending", "tax", True)
    assert told["history"][-1]["says"] == "Counted it as Tax"
    crawled(fresh)
    # The web pages read the same kinds: the books' own, from the one log.
    assert fresh.bookkeeper.status.books is not None
    assert fresh.bookkeeper.status.books.kind(GROCERIES) is Kind.TAX


@pytest.mark.parametrize("kind", ["pay", "nothing", "Tax"])
def test_a_kind_no_category_of_its_root_may_be_is_refused(
    tmp_path: Path, clock: FakeClock, kind: str
) -> None:
    fresh = household(tmp_path, clock)

    done = act(fresh, "avery", "set_kind", category=GROCERIES, kind=kind)

    assert done["outcome"] == "refused"
    assert done["refused"]["why"] == "kind"
    assert act(fresh, "avery", "set_kind", category=FALCONRY, kind="tax") == "missing"


def test_the_command_line_and_the_app_make_one_act_in_one_log(
    tmp_path: Path, clock: FakeClock
) -> None:
    """`hearth categories` sets a kind as the app does, in the same log, by nobody named; a
    serving hearth sees it by `books.standing`, as an act made in another process."""
    fresh = household(tmp_path, clock)
    standing = books.standing(fresh.settings)
    conn = fresh.connect()
    try:
        categories.set_kind(conn, HOME, Kind.NOT_SPENDING, now=clock())
        rows = [tuple(r) for r in conn.execute("SELECT member_id, action, said FROM category_acts")]
    finally:
        conn.close()

    assert rows == [(None, "kind", "not-spending")]
    assert books.standing(fresh.settings) != standing
    recomputed(fresh)
    told = categories_of(door(fresh, "avery").answer("categories", {}))[HOME]
    assert (told["kind"], told["kind_set"]) == ("not-spending", True)
    # A kind is the household's: on a category nobody declared, it is told as how it counts,
    # and as nobody's act.
    assert told["history"] == []
    # A kind set by nobody declares nothing: Blake, who books no home, is told of none.
    assert HOME not in categories_of(door(fresh, "blake").answer("categories", {}))
    # A display act declaring the category later never tells the kind's act, recorded while
    # nothing declared it: its history holds the label alone, and later kinds, made once it
    # is the household's, are told.
    labelled = act(fresh, "avery", "label_category", category=HOME, label="Zq Rent")
    assert labelled["outcome"] == "amended"
    told = categories_of(door(fresh, "avery").answer("categories", {}))[HOME]
    assert [t["says"] for t in told["history"]] == ["Renamed it Zq Rent"]
    assert (told["kind"], told["kind_set"]) == ("not-spending", True)
    conn = fresh.connect()
    try:
        categories.set_kind(conn, HOME, Kind.TAX, now=clock())
    finally:
        conn.close()
    told = categories_of(door(fresh, "avery").answer("categories", {}))[HOME]
    assert [(t["by"], t["says"]) for t in told["history"]] == [
        ("Avery", "Renamed it Zq Rent"),
        (None, "Counted it as Tax"),
    ]


def test_a_display_act_leaves_the_books_standing_and_a_kind_moves_it(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = household(tmp_path, clock)
    standing = books.standing(fresh.settings)
    computed = fresh.bookkeeper.status.books

    act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
    assert books.standing(fresh.settings) == standing
    assert fresh.bookkeeper.status.books is computed
    done = act(fresh, "avery", "set_kind", category=GROCERIES, kind="tax")
    kinded = books.standing(fresh.settings)
    assert kinded != standing
    act(fresh, "avery", "undo_category", act=done["act"])
    assert books.standing(fresh.settings) not in {standing, kinded}


def answers(fresh: FirstDay) -> list[Any]:
    found = []
    for screen, given in (
        ("spending", {}),
        ("income_statement", {"columns": "month"}),
        ("statement_summary", {}),
        ("overview", {}),
        ("categories", {}),
    ):
        answer = json.loads(json.dumps(door(fresh, "avery").answer(screen, given)))
        answer.pop("computed_at", None)
        for section in answer.get("sections", []):
            for group in section["groups"]:
                for category in group["categories"]:
                    category["history"] = []
        found.append(answer)
    return found


def digest(fresh: FirstDay) -> str:
    return hashlib.sha256(fresh.settings.books_file.read_bytes()).hexdigest()


def test_undo_by_its_maker_gives_back_the_books_exactly(tmp_path: Path, clock: FakeClock) -> None:
    fresh = household(tmp_path, clock)
    before, written = answers(fresh), digest(fresh)
    done = act(fresh, "avery", "set_kind", category=GROCERIES, kind="not-spending")
    clock.advance(timedelta(minutes=1))
    recomputed(fresh)
    assert answers(fresh) != before

    assert act(fresh, "blake", "undo_category", act=done["act"]) == "missing"
    assert act(fresh, "avery", "undo_category", act=done["act"])["outcome"] == "undone"
    clock.advance(timedelta(minutes=1))
    recomputed(fresh)

    assert answers(fresh) == before
    assert digest(fresh) == written


# Forgetting what a rule learned.


def build(tmp_path: Path) -> Learned:
    return learned_household.build(tmp_path, FakeClock(noon(learned_household.TODAY)))


def pantry_rule(learned: Learned, viewer: str = "avery") -> dict[str, Any] | None:
    told = categories_of(door(learned.fresh, viewer).answer("categories", {}))
    rules = told.get(PANTRY, {"rules": []})["rules"]
    return next((r for r in rules if r["source"] == "decisions"), None)


def suggested(learned: Learned, payee: str, amount: str) -> dict[str, Any]:
    (row,) = [
        i
        for i in learned.pile()
        if i.account == learned_household.AVERY_CHK
        and i.payee == payee
        and i.amount == -float(amount)
    ]
    answer = door(learned.fresh, "avery").answer("review_row", {"id": row.review_id})
    return dict(answer["row"])


def test_a_forgotten_rule_teaches_nothing_and_undo_remembers_it(tmp_path: Path) -> None:
    learned = build(tmp_path)
    rule = pantry_rule(learned)
    assert rule is not None
    assert rule["forget"]
    later = suggested(learned, learned_household.GROCER, "22.00")
    assert later["suggested"]["name"] == PANTRY

    done = act(learned.fresh, "avery", "forget_rule", rule=rule["forget"])
    assert done["outcome"] == "amended"
    example = json.loads((FIXTURES / "category_acts.json").read_text())["forget_rule"]
    assert differences(done, example) == []
    recomputed(learned.fresh)

    assert pantry_rule(learned) is None
    after = suggested(learned, learned_household.GROCER, "22.00")
    assert (after["suggested"] or {}).get("name") != PANTRY
    forgotten = door(learned.fresh, "avery").answer("categories", {})["forgotten"]
    assert [(f["source"], f["merchant"], f["act"] is not None) for f in forgotten] == [
        ("decisions", "zq shared grocer", True)
    ]

    act(learned.fresh, "avery", "undo_category", act=done["act"])
    recomputed(learned.fresh)
    assert pantry_rule(learned) is not None
    assert suggested(learned, learned_household.GROCER, "22.00")["suggested"]["name"] == PANTRY


def test_an_accepted_row_keeps_its_category_whatever_is_forgotten(tmp_path: Path) -> None:
    """Avery accepts the grocer's later row as suggested, Pantry; then forgets the rule that
    suggested it. The row was decided, so it stays booked to Pantry (``review.decision``)."""
    learned = build(tmp_path)
    (row,) = [
        i
        for i in learned.pile()
        if i.account == learned_household.AVERY_CHK
        and i.payee == learned_household.GROCER
        and i.amount == -22
    ]
    done = act(learned.fresh, "avery", "accept", row=row.review_id, shown=PANTRY)
    assert done["outcome"] == "accepted", done
    recomputed(learned.fresh)
    rule = pantry_rule(learned)
    assert rule is not None

    act(learned.fresh, "avery", "forget_rule", rule=rule["forget"])
    recomputed(learned.fresh)

    answer = door(learned.fresh, "avery").answer("review_row", {"id": row.review_id})
    assert answer["booked"]["name"] == PANTRY


def test_a_rule_is_forgotten_only_by_its_owners_and_tells_nobody_else_anything(
    tmp_path: Path,
) -> None:
    learned = build(tmp_path)
    rule = pantry_rule(learned)
    assert rule is not None

    assert act(learned.fresh, "blake", "forget_rule", rule=rule["forget"]) == "missing"
    assert act(learned.fresh, "casey", "forget_rule", rule=rule["forget"]) == "missing"
    assert act(learned.fresh, "avery", "forget_rule", rule="AAAAAAAAAAAAAAAA") == "missing"
    blakes = door(learned.fresh, "blake").answer("categories", {})
    tokens = [r["forget"] for c in categories_of(blakes).values() for r in c["rules"]]
    assert rule["forget"] not in tokens

    # Forgotten, it is told, with who and when, to the rule's owners alone.
    assert act(learned.fresh, "avery", "forget_rule", rule=rule["forget"])["outcome"] == "amended"
    learned.fresh.bookkeeper.recompute(wait=True)
    forgotten = {
        viewer: door(learned.fresh, viewer).answer("categories", {})["forgotten"]
        for viewer in ("avery", "blake", "casey")
    }
    assert [f["by"] for f in forgotten["avery"]] == ["Avery"]
    assert forgotten["blake"] == forgotten["casey"] == []


EVERYTHING = frozenset(Facet)
SHORT = [frozenset(), DEFAULT_SHARED, *(EVERYTHING - {facet} for facet in Facet)]
SHORT_IDS = ["nothing", "the default", *(f"all but {facet.value}" for facet in Facet)]

SCREENS: list[tuple[str, dict[str, object]]] = [
    ("spending", {}),
    ("categories", {}),
    ("income_statement", {"columns": "month"}),
    ("statement_summary", {}),
    ("review", {}),
    ("transactions", {"within": "statements", "limit": 200}),
]


RANDOM = re.compile(r"[0-9a-f]{10}|[A-Za-z0-9_-]{16}|[A-Z2-7]{16}")
"""Ids and tokens two households, however alike, make each their own at random."""


def scrub(value: Any) -> Any:
    """An answer without what two households differ by however alike: the moment it was
    worked out, and every id and token each made at random."""
    if isinstance(value, str) and RANDOM.fullmatch(value):
        return "X"
    if isinstance(value, dict):
        return {
            k: ("X" if k in {"id", "act", "forget", "ruling"} and isinstance(v, str) else scrub(v))
            for k, v in value.items()
            if k != "computed_at"
        }
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def told(fresh: FirstDay, viewer: str) -> list[Any]:
    return [scrub(door(fresh, viewer).answer(s, g)) for s, g in SCREENS]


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


@pytest.mark.parametrize("shared", SHORT, ids=SHORT_IDS)
def test_a_kind_blake_sets_on_his_own_category_tells_avery_nothing(
    tmp_path: Path, shared: frozenset[Facet]
) -> None:
    pair = []
    for kinded in (True, False):
        fresh = kept_as(tmp_path / str(kinded), FakeClock(noon(TODAY)), books_text(), TODAY)
        share(fresh, "blake", shared)
        if kinded:
            assert act(fresh, "blake", "set_kind", category=FALCONRY, kind="not-spending")["act"]
            recomputed(fresh)
        pair.append(told(fresh, "avery"))

    assert pair[0] == pair[1]
    assert "Falconry" not in json.dumps(pair[0])


@pytest.fixture(scope="module")
def taught(tmp_path_factory: pytest.TempPathFactory) -> tuple[Learned, Learned]:
    """The household of ``tests/learned.py`` twice, alike but that in one Blake forgets what
    hearth learned of the deli from Blake's own decision."""
    one = build(tmp_path_factory.mktemp("forgot"))
    two = build(tmp_path_factory.mktemp("kept"))
    rules = categories_of(door(one.fresh, "blake").answer("categories", {}))[GRYPHONRY]["rules"]
    (rule,) = [r for r in rules if r["source"] == "decisions"]
    assert act(one.fresh, "blake", "forget_rule", rule=rule["forget"])["act"]
    recomputed(one.fresh)
    return one, two


@pytest.mark.parametrize("shared", SHORT, ids=SHORT_IDS)
def test_a_rule_blake_forgets_of_his_own_tells_avery_and_casey_nothing(
    taught: tuple[Learned, Learned], shared: frozenset[Facet]
) -> None:
    for learned in taught:
        learned.choose("blake", shared)
    for viewer in ("avery", "casey"):
        assert told(taught[0].fresh, viewer) == told(taught[1].fresh, viewer), viewer


TAMPERED = {
    "a kind its root does not take": (
        "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
        " VALUES (NULL, '2026-10-20T12:00:00+00:00', 'category', 'Expenses:Zq:Home', 'kind', 'pay')"
    ),
    "a kind of nothing known": (
        "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
        " VALUES (NULL, '2026-10-20T12:00:00+00:00', 'category', 'Expenses:Zq:Home', 'kind', 'zq')"
    ),
    "a kind of no category": (
        "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
        " VALUES (NULL, '2026-10-20T12:00:00+00:00', 'category', 'Assets:Avery:Zq:Checking',"
        " 'kind', 'tax')"
    ),
    "a forget of no rule": (
        "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
        " VALUES (1, '2026-10-20T12:00:00+00:00', 'rule', 'nonsense', 'forget', '5')"
    ),
    "a forget of the ledger up to a ruling": (
        "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
        " VALUES (1, '2026-10-20T12:00:00+00:00', 'rule', 'ledger;1;zq grocer', 'forget', '5')"
    ),
    "a forget by nobody": (
        "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
        " VALUES (NULL, '2026-10-20T12:00:00+00:00', 'rule', 'decisions;1;zq grocer', 'kind', '5')"
    ),
}


@pytest.mark.parametrize("tamper", TAMPERED)
def test_a_row_of_the_new_acts_put_in_by_hand_is_read_by_shape_and_stops_nothing(
    tmp_path: Path, clock: FakeClock, tamper: str
) -> None:
    fresh = household(tmp_path, clock)
    conn = fresh.connect()
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(TAMPERED[tamper])
    finally:
        conn.close()

    recomputed(fresh)
    for viewer in ("avery", "blake"):
        for screen, given in SCREENS:
            assert door(fresh, viewer).answer(screen, given)["state"] == "ready", (tamper, screen)
    assert categories_of(door(fresh, "avery").answer("categories", {}))[HOME]["kind"] == "spending"


def test_a_kind_set_before_the_log_moves_into_it_as_the_command_lines(tmp_path: Path) -> None:
    """A household whose kinds were kept in `category_kinds` keeps every one, as an act by
    nobody named, which declares nothing."""
    path = tmp_path / "app.sqlite3"
    conn = db.connect(path)
    try:
        (before,) = [n for n, m in enumerate(db.MIGRATIONS) if "category_acts_v2" in m]
        db.migrate(conn, db.MIGRATIONS[:before])
        conn.execute(
            "INSERT INTO category_kinds (account, kind, set_at)"
            " VALUES ('Expenses:Zq:Home', 'not-spending', '2026-01-02T00:00:00+00:00')"
        )
        db.migrate(conn)
        assert categories.stored(conn) == {"Expenses:Zq:Home": Kind.NOT_SPENDING}
        rows = [tuple(r) for r in conn.execute("SELECT member_id, action FROM category_acts")]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    finally:
        conn.close()
    assert rows == [(None, "kind")]
    assert "category_kinds" not in tables
