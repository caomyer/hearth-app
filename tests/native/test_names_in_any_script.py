"""Accounts and categories named in any script beancount loads: one rule for an account's name,
beancount's own (``names.is_account``), and every screen and act working with such names.

Before this, hearth tested a name by an ASCII pattern of its own in several places, and so on
main a category such as `Expenses:Zq:Café` could not be labelled, grouped, ordered or hidden
(missing, as something not there), a row could not be booked to it (not an account), nothing
learned could be suggested as it, and a kind set on it before the log was dropped by the
log's reader. Every name here is invented.
"""

import hashlib
import json
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from beancount import loader

from hearth import books, categories, db
from hearth.catalogue import Catalogue, CatalogueStore, rule_name
from hearth.categories import Kind
from hearth.names import is_account, is_category
from hearth.native.common import Acted
from hearth.native.doorway import Doorway
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.native.test_spending import kept_as

CAFE = "Expenses:Zq:Café"
KAFE = "Expenses:Еда:Кафе"
SHOKUHI = "Expenses:Еда:1食費"
DOCTORS = "Income:Zq:Ärzte"
SAVINGS = "Assets:Avery:Épargne"
CHECKING = "Assets:Avery:Zq:Checking"
TODAY = date(2026, 6, 20)

TEXT = (
    f"""\
option "operating_currency" "USD"
2026-01-01 open {CHECKING} USD
2026-01-01 open {SAVINGS} USD
2026-01-01 open Assets:Blake:Zq:Wallet USD
2026-01-01 open {DOCTORS}
2026-01-01 open {CAFE}
2026-01-01 open {KAFE}
2026-01-01 open {SHOKUHI}
2026-01-01 open Equity:Zq:Opening
2026-01-01 open Equity:Review:Unresolved
2026-01-01 * "Zq Opening" ""
  {CHECKING}  20000.00 USD
  Equity:Zq:Opening
"""
    + "".join(
        f'2026-{m:02d}-03 * "Zq Café" ""\n  {CHECKING}  -30.00 USD\n  {CAFE}\n'
        f'2026-{m:02d}-04 * "Zq Столовая" ""\n  {CHECKING}  -40.00 USD\n  {KAFE}\n'
        f'2026-{m:02d}-05 * "Zq 市場" ""\n  {CHECKING}  -20.00 USD\n  {SHOKUHI}\n'
        f'2026-{m:02d}-06 * "Zq Praxis" ""\n  {CHECKING}  500.00 USD\n  {DOCTORS}\n'
        f'2026-{m:02d}-07 * "Zq Sweep" ""\n  {CHECKING}  -100.00 USD\n  {SAVINGS}  100.00 USD\n'
        for m in range(1, 7)
    )
    + f"""\
2026-06-10 ! "Zq Bistro" ""
  review-id: "row-1"
  review-group: "Zq Bistro"
  {CHECKING}  -12.34 USD
  Equity:Review:Unresolved
2026-06-11 ! "Zq Markt" ""
  review-id: "row-2"
  review-group: "Zq Markt"
  {CHECKING}  -50.00 USD
  Equity:Review:Unresolved
"""
)


def door(fresh: FirstDay, viewer: str = "avery") -> Any:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer, clock=fresh.clock)


def act(fresh: FirstDay, action: str, viewer: str = "avery", **given: object) -> Any:
    done = door(fresh, viewer).act(action, given)
    return done.value if isinstance(done, Acted) else done.wire()


def recomputed(fresh: FirstDay) -> None:
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def listed(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        c["name"]: {**c, "section": s["key"], "group": g["name"]}
        for s in answer["sections"]
        for g in s["groups"]
        for c in g["categories"]
    }


@pytest.fixture
def fresh(tmp_path: Path) -> FirstDay:
    return kept_as(tmp_path, FakeClock(noon(TODAY)), TEXT, TODAY, (SAVINGS,))


def test_one_rule_for_a_name_is_beancounts() -> None:
    for name in (CAFE, KAFE, SHOKUHI, DOCTORS, SAVINGS, "Expenses:Zq:Ärzte-Kosten"):
        assert is_account(name), name
    for name in ("Expenses:Zq:my_fund", "Expenses:食費", "Expenses:Zq:x y", "Zq:Café", "Expenses"):
        assert not is_account(name), name
    assert is_category(CAFE)
    assert not is_category(SAVINGS)


def test_every_screen_and_act_works_with_names_in_any_script(fresh: FirstDay) -> None:
    avery = door(fresh)
    for screen, given in (
        ("overview", {}),
        ("accounts", {}),
        ("spending", {}),
        ("categories", {}),
        ("income_statement", {"columns": "month"}),
        ("statement_summary", {}),
        ("balance_sheet", {}),
        ("review", {}),
        ("transactions", {"category": KAFE}),
        ("transactions", {"categories": [CAFE, SHOKUHI]}),
        ("review", {"category": KAFE}),
    ):
        assert avery.answer(screen, given)["state"] == "ready", (screen, given)
    found = listed(avery.answer("categories", {}))
    assert {CAFE, KAFE, SHOKUHI, DOCTORS} <= set(found)
    assert found[KAFE]["label"] == "Кафе"
    assert found[SHOKUHI]["group"] == "Expenses:Еда"

    # How each reads, in the log.
    assert act(fresh, "label_category", category=CAFE, label="Kaffeehaus")["act"]
    made = act(fresh, "new_group", section="spending", label="Essen")["group"]
    assert act(fresh, "group_category", category=KAFE, group=made)["act"]
    assert act(fresh, "order_categories", categories=[KAFE, CAFE])["act"]
    assert act(fresh, "hide_category", category=SHOKUHI, hide=False)["act"]
    assert act(fresh, "label_group", group="Expenses:Еда", label="Еда и напитки")["act"]
    # A kind, which moves money between spending and tax.
    assert act(fresh, "set_kind", category=KAFE, kind="tax")["act"]
    # A review row booked to a category of another script, and one split across two.
    row = avery.answer("review_row", {"id": "row-1"})["row"]
    assert act(fresh, "book", row="row-1", says=row["says"], category=KAFE)["outcome"] == "booked"
    entry = avery.answer("entry", {"id": "row-2"})["entry"]
    parts = [{"category": CAFE, "amount": "-20.00"}, {"category": SHOKUHI, "rest": True}]
    split = act(
        fresh,
        "amend",
        entry="row-2",
        version=entry["version"],
        says=entry["says"],
        set={"parts": parts},
    )
    assert split["outcome"] == "amended", split.get("refused")
    recomputed(fresh)

    found = listed(avery.answer("categories", {}))
    assert found[CAFE]["label"] == "Kaffeehaus"
    assert (found[KAFE]["section"], found[KAFE]["kind"]) == ("not_spending", "tax")
    spent = avery.answer("spending", {})
    assert KAFE not in {c["name"] for c in spent["categories"]}
    booked = avery.answer("transactions", {"category": KAFE})
    assert any(e["payee"] == "Zq Bistro" for e in booked["entries"])
    chooser = avery.answer("review_row", {"id": "row-1"})
    assert KAFE in {c["name"] for c in chooser["categories"]}
    # The books file, written by hearth, loads as beancount and holds every name as it is.
    _, errors, _ = loader.load_file(str(fresh.settings.books_file))
    assert errors == []
    text = fresh.settings.books_file.read_text()
    assert all(name in text for name in (CAFE, KAFE, SHOKUHI, DOCTORS, SAVINGS))
    from tests.native.test_click_through import Crawl

    crawl = Crawl(door(fresh))
    for screen, given in (("spending", {}), ("categories", {}), ("statement_summary", {})):
        assert crawl.crawl(screen, given) > 0, screen


def test_a_rule_and_a_forget_of_a_merchant_in_any_script_read_as_they_were_kept() -> None:
    name = rule_name("decisions", [1, 2], "zq столовая 市場")
    rows = [
        {
            "id": 1,
            "member_id": 1,
            "at": "2026-06-20T12:00:00+00:00",
            "subject": "rule",
            "name": name,
            "action": "forget",
            "said": "7",
            "batch": None,
            "withdraws": None,
        },
        {
            "id": 2,
            "member_id": None,
            "at": "2026-06-20T12:00:00+00:00",
            "subject": "category",
            "name": KAFE,
            "action": "kind",
            "said": "tax",
            "batch": None,
            "withdraws": None,
        },
    ]
    found = Catalogue.read(rows)  # type: ignore[arg-type]

    assert found.forgets == {("decisions", frozenset({1, 2}), "zq столовая 市場"): 7}
    assert found.kinds == {KAFE: "tax"}


KINDS = {
    CAFE: "not-spending",
    DOCTORS: "other-income",
    SHOKUHI: "tax",
}


def figures(fresh: FirstDay) -> list[Any]:
    found = []
    for screen, given in (
        ("spending", {}),
        ("income_statement", {"columns": "month"}),
        ("statement_summary", {}),
    ):
        answer = json.loads(json.dumps(door(fresh).answer(screen, given)))
        answer.pop("computed_at", None)
        found.append(answer)
    return found


def test_the_move_into_the_log_loses_no_kind_whatever_its_name(tmp_path: Path) -> None:
    """Two households alike: in one each kind is set in the log as the command line sets it;
    the other's kinds were kept in `category_kinds`, before the log, and moved by the
    migration. Every figure is the same in both, and a kind of a name beancount would never
    load is kept, read as nothing, and said, never dropped."""
    now = FakeClock(noon(TODAY))
    set_now = kept_as(tmp_path / "now", now, TEXT, TODAY, (SAVINGS,))
    conn = set_now.connect()
    try:
        for name, kind in KINDS.items():
            categories.set_kind(conn, name, Kind(kind), now=now())
    finally:
        conn.close()
    recomputed(set_now)

    before = kept_as(tmp_path / "before", FakeClock(noon(TODAY)), TEXT, TODAY, (SAVINGS,))
    conn = before.connect()
    try:
        (index,) = [n for n, m in enumerate(db.MIGRATIONS) if "category_acts_v2" in m]
        conn.execute("DROP TABLE category_acts")
        conn.executescript(_category_tables(index))
        rows = [*KINDS.items(), ("Expenses:Zq:my_fund", "tax")]
        conn.executemany(
            "INSERT INTO category_kinds (account, kind, set_at)"
            " VALUES (?, ?, '2026-01-02T00:00:00+00:00')",
            rows,
        )
        conn.execute(f"PRAGMA user_version = {index}")
        db.migrate(conn)
        assert categories.stored(conn) == {n: Kind(k) for n, k in KINDS.items()}
        assert categories.unread(conn) == [("Expenses:Zq:my_fund", "tax")]
        count = conn.execute("SELECT count(*) FROM category_acts WHERE action = 'kind'")
        assert count.fetchone()[0] == len(rows)
    finally:
        conn.close()
    recomputed(before)

    assert figures(before) == figures(set_now)


def _category_tables(index: int) -> str:
    """The category tables as they were before the migration at `index`: what the migrations
    before it made of them, `category_kinds` and the display acts' log."""
    found = [m for m in db.MIGRATIONS[:index] if "CREATE TABLE category_kinds" in m]
    acts = [m for m in db.MIGRATIONS[:index] if "CREATE TABLE category_acts (" in m]
    return "\n".join([*found, *acts])


def test_a_command_never_crashes_on_a_name(
    fresh: FirstDay, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hearth.cli import main
    from hearth.config import DATA_DIR_VARIABLE, LEDGER_VARIABLE

    monkeypatch.setenv(DATA_DIR_VARIABLE, str(fresh.settings.data_dir))
    monkeypatch.setenv(LEDGER_VARIABLE, str(fresh.settings.ledger))
    main(["categories", "--kind", f"{CAFE}=tax"])
    conn = fresh.connect()
    try:
        assert categories.stored(conn) == {CAFE: Kind.TAX}
    finally:
        conn.close()
    with pytest.raises(SystemExit, match="hearth: "):
        main(["categories", "--kind", "Expenses:Zq:my_fund=tax"])


def test_every_earlier_schema_migrates_forward_keeping_its_kinds(tmp_path: Path) -> None:
    (kinds,) = [n for n, m in enumerate(db.MIGRATIONS) if "CREATE TABLE category_kinds" in m]
    for upto in range(1, len(db.MIGRATIONS)):
        path = tmp_path / f"{upto}.sqlite3"
        conn = db.connect(path)
        try:
            db.migrate(conn, db.MIGRATIONS[:upto])
            has = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'category_kinds'"
            ).fetchone()
            if has:
                conn.execute(
                    "INSERT INTO category_kinds (account, kind, set_at)"
                    " VALUES (?, 'tax', '2026-01-02T00:00:00+00:00')",
                    (CAFE,),
                )
            db.migrate(conn)
            assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
            assert categories.stored(conn) == ({CAFE: Kind.TAX} if has else {}), upto
            assert (upto > kinds) == bool(has), upto
        finally:
            conn.close()


def test_a_migration_stopped_halfway_leaves_the_household_as_it_was(tmp_path: Path) -> None:
    (index,) = [n for n, m in enumerate(db.MIGRATIONS) if "category_acts_v2" in m]
    path = tmp_path / "app.sqlite3"
    conn = db.connect(path)
    try:
        db.migrate(conn, db.MIGRATIONS[:index])
        conn.execute(
            "INSERT INTO category_kinds (account, kind, set_at)"
            " VALUES (?, 'tax', '2026-01-02T00:00:00+00:00')",
            (CAFE,),
        )
        broken = [*db.MIGRATIONS[:index], db.MIGRATIONS[index] + "\nSELECT * FROM zq_nowhere;"]
        with pytest.raises(Exception, match="zq_nowhere"):
            db.migrate(conn, broken)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == index
        assert [tuple(r) for r in conn.execute("SELECT account FROM category_kinds")] == [(CAFE,)]
        db.migrate(conn)
        assert categories.stored(conn) == {CAFE: Kind.TAX}
    finally:
        conn.close()


def test_two_members_setting_kinds_at_once_each_save_and_the_last_stands(
    fresh: FirstDay,
) -> None:
    # Blake is told of the café once Avery's act made it the household's.
    act(fresh, "label_category", category=CAFE, label="Kaffeehaus")
    told: list[Any] = []
    start = threading.Barrier(2)

    def kind(viewer: str, value: str) -> None:
        start.wait()
        for _ in range(5):
            told.append(act(fresh, "set_kind", viewer=viewer, category=CAFE, kind=value))

    threads = [
        threading.Thread(target=kind, args=("avery", "tax")),
        threading.Thread(target=kind, args=("blake", "not-spending")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert all(t["outcome"] == "amended" for t in told), told
    conn = fresh.connect()
    try:
        last = conn.execute(
            "SELECT said FROM category_acts WHERE action = 'kind' ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        assert (
            conn.execute("SELECT count(*) FROM category_acts WHERE action = 'kind'").fetchone()[0]
            == 10
        )
        assert categories.stored(conn) == {CAFE: Kind(last)}
    finally:
        conn.close()
    recomputed(fresh)
    assert listed(door(fresh).answer("categories", {}))[CAFE]["kind"] == last


def test_a_kind_set_by_another_process_is_taken_up_by_a_serving_hearth_once(
    fresh: FirstDay,
) -> None:
    """`hearth categories` writes the database a bridge serves from: the serving hearth's
    watch recomputes once for it, and not again while nothing more changes."""
    keeper = fresh.bookkeeper
    seen: list[object] = []
    original = keeper.recompute

    def counted(*a: Any, **k: Any) -> Any:
        seen.append(books.standing(fresh.settings))
        return original(*a, **k)

    keeper.recompute = counted  # type: ignore[method-assign]
    stop = keeper.recompute_on_change(every=0.02)
    try:
        conn = db.connect(fresh.settings.database)
        try:
            categories.set_kind(conn, CAFE, Kind.TAX, now=fresh.clock())
        finally:
            conn.close()
        for _ in range(500):
            if keeper.status.books is not None and keeper.status.books.kind(CAFE) is Kind.TAX:
                break
            time.sleep(0.01)
        assert keeper.status.books is not None
        assert keeper.status.books.kind(CAFE) is Kind.TAX
        settled = len(seen)
        for _ in range(20):
            time.sleep(0.02)
        assert len(seen) == settled
    finally:
        stop.set()


def test_a_forget_made_twice_and_taken_back_gives_back_the_books(tmp_path: Path) -> None:
    from tests import learned as learned_household

    learned = learned_household.build(tmp_path, FakeClock(noon(learned_household.TODAY)))
    fresh = learned.fresh
    recomputed(fresh)
    written = hashlib.sha256(fresh.settings.books_file.read_bytes()).hexdigest()
    before = listed(door(fresh).answer("categories", {}))
    rules = before[learned_household.PANTRY]["rules"]
    (rule,) = [r for r in rules if r["source"] == "decisions"]

    first = act(fresh, "forget_rule", rule=rule["forget"])
    second = act(fresh, "forget_rule", rule=rule["forget"])
    assert first["outcome"] == "amended"
    recomputed(fresh)
    for done in (first, second):
        if isinstance(done, dict):
            assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    fresh.clock.advance(timedelta(minutes=1))
    recomputed(fresh)

    assert hashlib.sha256(fresh.settings.books_file.read_bytes()).hexdigest() == written
    after = listed(door(fresh).answer("categories", {}))
    assert after[learned_household.PANTRY]["rules"] == rules


def test_a_page_reads_the_kind_the_log_holds(tmp_path: Path) -> None:
    """The web pages read the books' kinds, which are the log's: a kind set in the app moves
    the page's spending as it moves the app's."""
    from tests.native.test_spending import TODAY as SPENT_DAY
    from tests.native.test_spending import household

    fresh = household(tmp_path, FakeClock(noon(SPENT_DAY)))
    page = fresh.signed_in("avery")
    before = page.get("/you").text
    act(fresh, "set_kind", category="Expenses:Zq:Food:Groceries", kind="tax")
    recomputed(fresh)
    after = page.get("/you").text

    assert before != after
    assert fresh.bookkeeper.status.books is not None
    assert fresh.bookkeeper.status.books.kind("Expenses:Zq:Food:Groceries") is Kind.TAX
    conn = fresh.connect()
    try:
        assert categories.stored(conn) == {"Expenses:Zq:Food:Groceries": Kind.TAX}
        assert [r[0] for r in CatalogueStore(conn).unread_kinds()] == []
    finally:
        conn.close()
