"""Accounts and categories named in any script beancount loads: one rule for an account's name,
beancount's own parser (``names.is_account``), and every screen and act working with such
names; and a second, for a name a member newly types alone (``names.is_typed_account``).

Before this, hearth tested a name by an ASCII pattern of its own in several places, and so on
main a category such as `Expenses:Zq:Café` could not be labelled, grouped, ordered or hidden
(missing, as something not there), a row could not be booked to it (not an account), nothing
learned could be suggested as it, and a kind set on it before the log was dropped by the
log's reader. Every name here is invented.
"""

import hashlib
import json
import os
import random
import string
import subprocess
import sys
import threading
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from beancount import loader
from beancount.core.data import Open, Transaction

from hearth import books, categories, db
from hearth.catalogue import Catalogue, CatalogueStore, rule_name
from hearth.categories import Kind
from hearth.config import DATA_DIR_VARIABLE, LEDGER_VARIABLE
from hearth.names import ROOTS, is_account, is_category, is_typed_account
from hearth.native.common import Acted
from hearth.native.doorway import Doorway
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.native.test_spending import kept_as
from tests.native.untold import untold

CAFE = "Expenses:Zq:Café"
KAFE = "Expenses:Еда:Кафе"
SHOKUHI = "Expenses:Еда:1食費"
DOCTORS = "Income:Zq:Ärzte"
SAVINGS = "Assets:Avery:Épargne"
CHECKING = "Assets:Avery:Zq:Checking"
# Each family of name beancount's parser reads that a stricter rule refused: a part starting
# with a letter of no case, letters with combining signs, a decomposed (NFD) "Café" that is
# another name than CAFE, a titlecase letter, a numeral letter, and a zero-width or a
# right-to-left mark inside a name the books already hold.
CJK = "Expenses:Zq:食費"
THAI = "Expenses:Zq:กินข้าว"
HINDI = "Expenses:Zq:खाना-पीना"
CAFE_NFD = unicodedata.normalize("NFD", CAFE)
TITLE = "Expenses:Zq:ǅemal"
ROMAN = "Expenses:Zq:Ⅳ-Fonds"
UNSEEN = "Expenses:Zq:Ge\u200bschenk"
TURNED = "Expenses:Zq:Spende\u200f2"
FAMILIES = (CJK, THAI, HINDI, CAFE_NFD, TITLE, ROMAN, UNSEEN, TURNED)
SHOPS = ("Alder", "Birch", "Cedar", "Dogwood", "Elm", "Fir", "Ginkgo", "Hazel")
"""The merchant each family of name is bought from, one each."""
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
{"".join(f"2026-01-01 open {name}{chr(10)}" for name in FAMILIES)}\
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
    + "".join(
        f'2026-{m:02d}-08 * "Zq {SHOPS[n]}" ""\n  {CHECKING}  -{n + 1}.00 USD\n  {name}\n'
        for m in range(1, 7)
        for n, name in enumerate(FAMILIES)
    )
    + "".join(
        f'2026-06-{day} ! "Zq {SHOPS[n]}" ""\n  review-id: "{row}-{n}"\n'
        f'  review-group: "Zq {SHOPS[n]}"\n  {CHECKING}  -{n + 1}.00 USD\n'
        "  Equity:Review:Unresolved\n"
        for day, row in ((12, "laden"), (14, "again"))
        for n in range(len(FAMILIES))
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
2026-06-13 ! "Zq Kiosk" ""
  review-id: "row-split"
  review-group: "Zq Kiosk"
  {CHECKING}  -7.00 USD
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
    held = (CAFE, KAFE, SHOKUHI, DOCTORS, SAVINGS, "Expenses:Zq:Ärzte-Kosten", *FAMILIES)
    for name in held:
        assert is_account(name), name
        assert is_category(name) == (name != SAVINGS), name
    assert CAFE != CAFE_NFD
    # What beancount's parser itself refuses: an underscore, a lowercase letter first, and the
    # first part under a root starting with a letter of no case, which its check of a name's
    # root and first part refuses ("Invalid account name"), though a later part may.
    for name in ("Expenses:Zq:my_fund", "Expenses:Zq:cafe", "Expenses:食費", "Zq:Café", "Expenses"):
        assert not is_account(name), name
    # What a member newly types passes a second rule as well: nothing unseen or turning a
    # line's direction, no part mixing scripts that pass for one another's. A name the books
    # hold is never asked it.
    for name in (CAFE, KAFE, SHOKUHI, CJK, THAI, HINDI, CAFE_NFD, TITLE, ROMAN):
        assert is_typed_account(name), name
    for name in (UNSEEN, TURNED, "Assets:Zq:\u0421ard", "Assets:Zq:A\u00adB", "Expenses:食費"):
        assert not is_typed_account(name), name


def test_the_books_own_check_takes_what_main_took_and_every_name_the_parser_reads() -> None:
    """`books.py` checks every name of hearth's own entries, which beancount never parsed. On
    main it asked ``account.is_valid``; now `is_account`, beancount's parser. On ASCII the two
    take exactly the same names; beyond it, the parser takes everything `is_valid` took and
    every family a ledger loads that `is_valid` refused, so a ruling booked to one no longer
    fails the recompute (driven end to end by the learned household's test above)."""
    from beancount.core.account import is_valid

    def on_main(name: str) -> bool:
        return name.split(":", 1)[0] in ROOTS and ":" in name and is_valid(name)

    rng = random.Random(64)  # noqa: S311 - names to try, not a secret
    alphabet = string.ascii_letters + string.digits + "-_:. ;\"'#\t"
    for _ in range(20_000):
        parts = [rng.choice(sorted(ROOTS))]
        parts += [
            "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 6)))
            for _ in range(rng.randint(0, 4))
        ]
        name = ":".join(parts)
        assert is_account(name) == on_main(name), name
    # Beyond ASCII: letters of many scripts, combining signs, marks that show nothing, other
    # spaces and line ends. Every name main took the head takes, and the head takes exactly
    # what beancount's loader reads back as one account of that very name.
    wide = (
        string.ascii_letters
        + string.digits
        + '-:_ ;\n\t"\u00e9\u00c9\u00df\u0301\u0416\u0436\u03a8\u98df\u8cbb\u0e01\u0e34'
        + "\u0916\u093e\u01c5\u2163\u0663\u200b\u200f\u2028\u0085\u00a0\uff21\u034f\ufe00"
    )
    for _ in range(5_000):
        parts = [rng.choice(sorted(ROOTS))]
        parts += [
            "".join(rng.choice(wide) for _ in range(rng.randint(0, 5)))
            for _ in range(rng.randint(0, 3))
        ]
        name = ":".join(parts)
        found = is_account(name)
        if on_main(name):
            assert found, name
        entries, errors, _ = loader.load_string(f"2000-01-01 open {name}\n")
        reads = not errors and [getattr(e, "account", None) for e in entries] == [name]
        assert found == reads, name
    both = ("Expenses:Zq:Groceries", "Assets:Zq:401k", "Income:Zq:Pay-Day", "Expenses:Zq:A-")
    for name in (*both, CAFE, KAFE, SHOKUHI, DOCTORS, SAVINGS):
        assert (is_account(name), on_main(name)) == (True, True), name
    for name in FAMILIES:
        assert (is_account(name), on_main(name)) == (True, False), name


INJECTIONS = (
    "Expenses:Zq:A\n2000-01-01 open Assets:Zq:Planted",
    "Expenses:Zq:A\r2000-01-01 open Assets:Zq:Planted",
    "Expenses:Zq:A ;Planted",
    "Expenses:Zq:A\tAssets:Zq:Planted",
    "Expenses:Zq:A 5 USD",
    'Expenses:Zq:A"',
    "Expenses:Zq:A\x00B",
    "Expenses:Zq:A:",
)


# A line or paragraph separator beancount takes as a letter of a name: never a new line to it,
# so a name it may hold, though never one a member may type (`is_typed_account`).
SEPARATED = ("Expenses:Zq:A\u2028B", "Expenses:Zq:A\u0085B")


@pytest.mark.parametrize("name", [*INJECTIONS, *SEPARATED, *FAMILIES, CAFE, SHOKUHI])
def test_no_name_accepted_carries_a_directive_or_a_line_of_its_own(name: str) -> None:
    """Whatever the rule accepts, written where the books write an account, reads back as that
    one account and nothing more; whatever would read as more is refused."""
    text = (
        f"2026-01-01 open Assets:Zq:Cash USD\n2026-01-01 open {name}\n"
        f'2026-01-02 * "Zq"\n  Assets:Zq:Cash  -5.00 USD\n  {name}  5.00 USD\n'
    )
    entries, errors, _ = loader.load_string(text)
    named = {
        account
        for entry in entries
        for account in (
            [entry.account]
            if isinstance(entry, Open)
            else [p.account for p in entry.postings]
            if isinstance(entry, Transaction)
            else []
        )
    }
    reads_as_itself = not errors and len(entries) == 3 and named == {"Assets:Zq:Cash", name}
    assert is_account(name) == reads_as_itself, name
    assert not (name in INJECTIONS and is_account(name)), name
    assert not (name in SEPARATED and is_typed_account(name)), name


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

    # Each family of name, in every screen and act a person can touch a category by.
    for n, name in enumerate(FAMILIES):
        row = f"laden-{n}"
        assert found[name]["name"] == name, name
        for screen, given in (
            ("transactions", {"category": name}),
            ("transactions", {"categories": [name]}),
            ("review", {"category": name}),
        ):
            answer = avery.answer(screen, given)
            assert answer["state"] == "ready", (screen, name)
        listing = avery.answer("transactions", {"category": name})["entries"]
        assert {e["payee"] for e in listing} == {f"Zq {SHOPS[n]}"}, name
        asked = avery.answer("review_row", {"id": row})
        assert act(fresh, "label_category", category=name, label=f"Laden {n}")["act"], name
        assert act(fresh, "hide_category", category=name, hide=False)["act"], name
        assert act(fresh, "set_kind", category=name, kind="not-spending")["act"], name
        done = act(fresh, "book", row=row, says=asked["row"]["says"], category=name)
        assert done["outcome"] == "booked", name
    made = act(fresh, "new_group", section="not_spending", label="Läden")["group"]
    assert act(fresh, "group_category", category=CJK, group=made)["act"]
    assert act(fresh, "order_categories", categories=[THAI, CJK, HINDI])["act"]
    # A split across an NFD name and one holding a zero-width mark: two other names than the
    # ones they read as.
    entry = avery.answer("entry", {"id": "row-split"})["entry"]
    parts = [{"category": CAFE_NFD, "amount": "-2.00"}, {"category": UNSEEN, "rest": True}]
    split = act(
        fresh,
        "amend",
        entry="row-split",
        version=entry["version"],
        says=entry["says"],
        set={"parts": parts},
    )
    assert split["outcome"] == "amended", split.get("refused")
    recomputed(fresh)

    found = listed(avery.answer("categories", {}))
    for n, name in enumerate(FAMILIES):
        assert (found[name]["label"], found[name]["kind"]) == (f"Laden {n}", "not-spending")
        assert found[name]["section"] == "not_spending", name
        listing = avery.answer("transactions", {"category": name})["entries"]
        assert len(listing) == 7 + (name in (CAFE_NFD, UNSEEN)), name
        # Offered in the chooser of the merchant's next row, as a category the viewer booked.
        again = avery.answer("review_row", {"id": f"again-{n}"})
        assert name in {c["name"] for c in again["categories"]}, name
    assert found[CJK]["group"] == made
    assert found[CAFE]["label"] == "Kaffeehaus"
    assert found[CAFE_NFD]["label"] == "Laden 3"
    spent = {c["name"] for c in avery.answer("spending", {})["categories"]}
    assert not spent & set(FAMILIES)

    # The books file, written by hearth, reads back as exactly the books: every entry, every
    # name as the ledger wrote it, and nothing more.
    held = fresh.bookkeeper.status.books
    assert held is not None
    entries, errors, _ = loader.load_string(fresh.settings.books_file.read_text())
    assert errors == []
    assert accounts_named(entries) == accounts_named(held.entries)
    assert set(FAMILIES) | {CAFE, KAFE, SHOKUHI, DOCTORS, SAVINGS} <= accounts_named(entries)
    assert sum(isinstance(e, Transaction) for e in entries) == sum(
        isinstance(e, Transaction) for e in held.entries
    )
    from tests.native.test_click_through import Crawl

    crawl = Crawl(door(fresh))
    for screen, given in (
        ("spending", {}),
        ("categories", {}),
        ("statement_summary", {}),
        ("income_statement", {"columns": "month"}),
    ):
        assert crawl.crawl(screen, given) > 0, screen


def accounts_named(entries: Any) -> set[str]:
    return {
        account
        for entry in entries
        for account in (
            [entry.account]
            if isinstance(entry, Open)
            else [p.account for p in entry.postings]
            if isinstance(entry, Transaction)
            else []
        )
    }


@pytest.mark.parametrize(
    ("kept", "decided"), [(CJK, TITLE), (THAI, CAFE_NFD), (UNSEEN, HINDI), (TURNED, ROMAN)]
)
def test_what_is_learned_and_suggested_and_forgotten_works_with_names_in_any_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kept: str, decided: str
) -> None:
    """The household whose suggestions are learned three ways, its own ledger booking Avery's
    deli as `kept` and Avery booking a grocer's row as `decided` on the review page's form:
    each is suggested for the merchant's next row, its rule is shown, and forgetting it takes
    the suggestion back."""
    from tests import learned as household

    monkeypatch.setitem(household.CATEGORY, household.AVERY_CHK, kept.rsplit(":", 1)[1])
    monkeypatch.setattr(household, "PANTRY", decided)
    learned = household.build(tmp_path, FakeClock(noon(household.TODAY)))
    fresh = learned.fresh
    recomputed(fresh)

    deli = learned.row(household.AVERY_CHK, household.DELI, "17.00")
    grocer = learned.row(household.AVERY_CHK, household.GROCER, "22.00")
    assert (deli.proposed, grocer.proposed) == (kept, decided)
    avery = door(fresh)
    asked = avery.answer("review_row", {"id": grocer.review_id})
    assert asked["row"]["suggested"]["name"] == decided
    found = listed(avery.answer("categories", {}))
    (rule,) = [r for r in found[decided]["rules"] if r["source"] == "decisions"]
    assert act(fresh, "forget_rule", rule=rule["forget"])["outcome"] == "amended"
    (rule,) = [r for r in found[kept]["rules"] if r["source"] == "ledger"]
    assert act(fresh, "forget_rule", rule=rule["forget"])["outcome"] == "amended"
    recomputed(fresh)

    forgotten = learned.row(household.AVERY_CHK, household.GROCER, "22.00")
    assert forgotten.proposed != decided
    # The ledger's way with the merchant forgotten, its rows of the bank's category still
    # name `kept` (step 3), for a reason of their own.
    again = learned.row(household.AVERY_CHK, household.DELI, "17.00")
    assert (again.proposed, again.reason != deli.reason) == (kept, True)
    entries, errors, _ = loader.load_string(fresh.settings.books_file.read_text())
    assert errors == []
    assert {kept, decided} <= accounts_named(entries)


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
    CJK: "not-spending",
    THAI: "tax",
    HINDI: "not-spending",
    CAFE_NFD: "tax",
    TITLE: "not-spending",
    ROMAN: "tax",
    UNSEEN: "not-spending",
    TURNED: "tax",
}
UNREAD = [("Expenses:Zq:my_fund", "tax"), ("Expenses:食費", "not-spending")]
"""Kinds of names beancount's parser itself refuses: kept, and said to decide nothing."""


def figures(fresh: FirstDay) -> list[Any]:
    found = []
    for screen, given in (
        ("spending", {}),
        ("income_statement", {"columns": "month"}),
        ("statement_summary", {}),
    ):
        answer = untold(json.loads(json.dumps(door(fresh).answer(screen, given))))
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
        rows = [*KINDS.items(), *UNREAD]
        conn.executemany(
            "INSERT INTO category_kinds (account, kind, set_at)"
            " VALUES (?, ?, '2026-01-02T00:00:00+00:00')",
            rows,
        )
        conn.execute(f"PRAGMA user_version = {index}")
    finally:
        conn.close()
    # Nothing run first: the recompute itself brings the database up to date, as a household
    # upgraded and recomputed by whatever starts first must never fail (``books.from_household``).
    recomputed(before)
    conn = before.connect()
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
        assert categories.stored(conn) == {n: Kind(k) for n, k in KINDS.items()}
        assert sorted(categories.unread(conn)) == sorted(UNREAD)
        count = conn.execute("SELECT count(*) FROM category_acts WHERE action = 'kind'")
        assert count.fetchone()[0] == len(rows)
    finally:
        conn.close()

    assert figures(before) == figures(set_now)
    # And the kinds moved are the ones the figures read: none of these is spending.
    spent = {c["name"] for c in door(before).answer("spending", {})["categories"]}
    assert not spent & set(KINDS)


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
    for name in (CAFE, *FAMILIES):
        main(["categories", "--kind", f"{name}=tax"])
    conn = fresh.connect()
    try:
        assert categories.stored(conn) == dict.fromkeys((CAFE, *FAMILIES), Kind.TAX)
    finally:
        conn.close()
    for name in ("Expenses:Zq:my_fund", "Expenses:食費", "Expenses:Zq:A B", "Expenses:Zq:"):
        with pytest.raises(SystemExit, match=r"^hearth: "):
            main(["categories", "--kind", f"{name}=tax"])


def test_every_earlier_schema_migrates_forward_keeping_its_kinds(tmp_path: Path) -> None:
    (kinds,) = [n for n, m in enumerate(db.MIGRATIONS) if "CREATE TABLE category_kinds" in m]
    (moved,) = [n for n, m in enumerate(db.MIGRATIONS) if "category_acts_v2" in m]
    for upto in range(1, len(db.MIGRATIONS)):
        path = tmp_path / f"{upto}.sqlite3"
        conn = db.connect(path)
        try:
            db.migrate(conn, db.MIGRATIONS[:upto])
            has = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'category_kinds'"
            ).fetchone()
            logged = upto > moved
            if has:
                conn.execute(
                    "INSERT INTO category_kinds (account, kind, set_at)"
                    " VALUES (?, 'tax', '2026-01-02T00:00:00+00:00')",
                    (CAFE,),
                )
            elif logged:
                # Kept in the log already: every later migration keeps it as it is.
                conn.execute(
                    "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
                    " VALUES (NULL, '2026-01-02T00:00:00+00:00', 'category', ?, 'kind', 'tax')",
                    (CAFE,),
                )
            db.migrate(conn)
            assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
            kept = {CAFE: Kind.TAX} if has or logged else {}
            assert categories.stored(conn) == kept, upto
            assert (kinds < upto <= moved) == bool(has), upto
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
    """`hearth categories`, run as its own process, writes the database a bridge serves from:
    the serving hearth's watch recomputes once for it, and not again while nothing changes."""
    keeper = fresh.bookkeeper
    seen: list[object] = []
    original = keeper.recompute

    def counted(*a: Any, **k: Any) -> Any:
        seen.append(books.standing(fresh.settings))
        return original(*a, **k)

    keeper.recompute = counted  # type: ignore[method-assign]
    stop = keeper.recompute_on_change(every=0.02)
    try:
        for _ in range(10):
            time.sleep(0.02)
        assert seen == []
        command = Path(sys.executable).with_name("hearth")
        environment = {
            **os.environ,
            DATA_DIR_VARIABLE: str(fresh.settings.data_dir),
            LEDGER_VARIABLE: str(fresh.settings.ledger),
        }
        for count, name in enumerate((CJK, CAFE_NFD), start=1):
            done = subprocess.run(  # noqa: S603 - hearth's own command, on its own data dir
                [str(command), "categories", "--kind", f"{name}=tax"],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
            assert done.returncode == 0, done.stderr
            assert f"{name}  tax  set" in done.stdout
            for _ in range(500):
                held = keeper.status.books
                if held is not None and held.kind(name) is Kind.TAX:
                    break
                time.sleep(0.01)
            assert keeper.status.books is not None
            assert keeper.status.books.kind(name) is Kind.TAX
            for _ in range(20):
                time.sleep(0.02)
            # Once for each command, and not again while nothing more changes.
            assert len(seen) == count, seen
        # The NFD name is another category than the NFC one it reads as.
        assert keeper.status.books is not None
        assert keeper.status.books.kind(CAFE) is not Kind.TAX
        assert listed(door(fresh).answer("categories", {}))[CJK]["kind"] == "tax"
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


PAGES = ("/", "/you", "/members/blake", "/net-worth", "/activity")
"""Every page a member reads figures on."""


def test_every_page_reads_the_kind_the_log_holds(tmp_path: Path) -> None:
    """The web pages read the books' kinds, which are the log's, as the app does: a kind set
    in the app moves each page that counts spending, and taken back by Undo leaves every page
    exactly as it was, so a page holds no kind of its own."""
    from tests.native.test_spending import TODAY as SPENT_DAY
    from tests.native.test_spending import household

    groceries = "Expenses:Zq:Food:Groceries"
    fresh = household(tmp_path, FakeClock(noon(SPENT_DAY)))
    page = fresh.signed_in("avery")

    def read() -> dict[str, str]:
        found = {}
        for path in PAGES:
            response = page.get(path)
            assert response.status_code == 200, path
            found[path] = response.text
        return found

    from decimal import Decimal

    from hearth.web.templating import hero

    def figure() -> str:
        """The doorway's spending this month, as the page draws its hero figure."""
        return str(hero(Decimal(door(fresh).answer("spending", {})["spending"])))

    before = read()
    spent = door(fresh).answer("spending", {})
    # Each page's spending figure is the doorway's, before and after: one source.
    assert figure() in before["/you"]
    done = act(fresh, "set_kind", category=groceries, kind="tax")
    recomputed(fresh)
    after = read()
    assert figure() in after["/you"]
    assert figure() not in before["/you"]

    assert fresh.bookkeeper.status.books is not None
    assert fresh.bookkeeper.status.books.kind(groceries) is Kind.TAX
    assert door(fresh).answer("spending", {}) != spent
    changed = {path for path in PAGES if before[path] != after[path]}
    assert {"/", "/you"} <= changed, changed
    conn = fresh.connect()
    try:
        assert categories.stored(conn) == {groceries: Kind.TAX}
        assert [r[0] for r in CatalogueStore(conn).unread_kinds()] == []
    finally:
        conn.close()

    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert read() == before
