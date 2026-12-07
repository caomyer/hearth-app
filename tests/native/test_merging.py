"""Merging one category into another, in the books (``hearth.merging``,
``docs/categories.md``, "Merging"): the `merge_category` act and its Undo, every screen after
one, what it refuses and sets aside, and who is told of it. Every name and figure is invented.
"""

import hashlib
import json
import random
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from beancount import loader
from beancount.core.data import Transaction

from hearth import books
from hearth.merging import MERGED_FROM
from hearth.native.common import Acted
from hearth.native.doorway import Doorway
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.native.test_spending import kept_as

TODAY = date(2026, 6, 20)
CHECKING = "Assets:Avery:Zq:Checking"
WALLET = "Assets:Blake:Zq:Wallet"
CAFE = "Expenses:Zq:Food:Cafe"
DINING = "Expenses:Zq:Food:Dining"
TREATS = "Expenses:Zq:Treats"
CHECKED = "Expenses:Zq:Checked"
LATE = "Expenses:Zq:Late"
EUROS = "Expenses:Zq:Euros"
SALARY = "Income:Zq:Salary"
HOBBY = "Expenses:Zq:Hobby"
FALCONRY = "Expenses:Zq:Falconry"
PURSE = "Assets:Avery:Zq:Purse"
"""Avery's purse of euros, which books to `EUROS`."""
"""Two categories only Blake's own wallet books, which Avery is not told of."""
CAFE_UNICODE = "Expenses:Zq:Café"

TEXT = (
    f"""\
option "operating_currency" "USD"
2026-01-01 open {CHECKING} USD
2026-01-01 open {WALLET} USD
2026-01-01 open Equity:Zq:Opening
2026-01-01 open Equity:Review:Unresolved
2026-01-01 open {CAFE}
2026-01-01 open {DINING}
2026-01-01 open {TREATS}
2026-01-01 open {CHECKED}
2026-04-01 open {LATE}
2026-01-01 open {EUROS} EUR
2026-01-01 open {PURSE} EUR
2026-01-01 open {SALARY}
2026-01-01 open {HOBBY}
2026-01-01 open {FALCONRY}
2026-01-01 open {CAFE_UNICODE}
2026-01-01 * "Zq Opening" ""
  {CHECKING}  20000.00 USD
  {WALLET}  500.00 USD
  Equity:Zq:Opening
2026-01-01 * "Zq Euro opening" ""
  {PURSE}  100.00 EUR
  Equity:Zq:Opening
2026-02-01 * "Zq Gelato" ""
  {PURSE}  -5.00 EUR
  {EUROS}
"""
    + "".join(
        f'2026-{m:02d}-03 * "Zq Corner Cafe" ""\n  {CHECKING}  -12.50 USD\n  {CAFE}\n'
        f'2026-{m:02d}-04 * "Zq Bistro" ""\n  {CHECKING}  -40.00 USD\n  {DINING}\n'
        f'2026-{m:02d}-05 * "Zq Sweets" ""\n  {CHECKING}  -7.25 USD\n  {TREATS}\n'
        f'2026-{m:02d}-06 * "Zq Fee" ""\n  {CHECKING}  -3.00 USD\n  {CHECKED}\n'
        f'2026-{m:02d}-07 * "Zq Pay" ""\n  {CHECKING}  900.00 USD\n  {SALARY}\n'
        f'2026-{m:02d}-08 * "Zq Kites" ""\n  {WALLET}  -9.00 USD\n  {HOBBY}\n'
        f'2026-{m:02d}-09 * "Zq Mews" ""\n  {WALLET}  -6.00 USD\n  {FALCONRY}\n'
        f'2026-{m:02d}-10 * "Zq Kaffee" ""\n  {CHECKING}  -2.00 USD\n  {CAFE_UNICODE}\n'
        for m in range(1, 7)
    )
    + f"""\
2026-05-02 * "Zq Late" ""
  {CHECKING}  -1.00 USD
  {LATE}
2026-06-30 balance {CHECKED}  18.00 USD
2026-06-10 ! "Zq Bakery" ""
  review-id: "zq-row-1"
  review-group: "Zq Bakery"
  {CHECKING}  -4.00 USD
  Equity:Review:Unresolved
"""
)


@pytest.fixture
def fresh(tmp_path: Path) -> FirstDay:
    return kept_as(tmp_path, FakeClock(noon(TODAY)), TEXT, TODAY, (PURSE,))


def door(fresh: FirstDay, viewer: str = "avery") -> Any:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer, clock=fresh.clock)


def act(fresh: FirstDay, action: str, viewer: str = "avery", **given: object) -> Any:
    done = door(fresh, viewer).act(action, given)
    return done.value if isinstance(done, Acted) else done.wire()


def recomputed(fresh: FirstDay) -> None:
    fresh.clock.advance(timedelta(seconds=1))
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def listed(fresh: FirstDay, viewer: str = "avery") -> dict[str, dict[str, Any]]:
    return {
        c["name"]: {**c, "section": s["key"]}
        for s in door(fresh, viewer).answer("categories", {})["sections"]
        for g in s["groups"]
        for c in g["categories"]
    }


def digest(fresh: FirstDay) -> str:
    return hashlib.sha256(fresh.settings.books_file.read_bytes()).hexdigest()


def journal(fresh: FirstDay, category: str, viewer: str = "avery") -> list[dict[str, Any]]:
    answer = door(fresh, viewer).answer("transactions", {"category": category, "limit": 200})
    assert answer["state"] == "ready", answer
    entries = answer["entries"]
    assert isinstance(entries, list)
    return entries


SCREENS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("overview", {}),
    ("spending", {}),
    ("categories", {}),
    ("income_statement", {"columns": "month"}),
    ("statement_summary", {}),
    ("balance_sheet", {}),
    ("review", {}),
    ("transactions", {"limit": 200}),
)


RANDOM = frozenset({"id", "act", "ruling", "version", "forget", "says", "computed_at"})
"""What two households alike make each their own at random, or a moment: scrubbed by key."""


MADE = re.compile(r"[A-Za-z0-9_-]{16}")
"""An account's id, made at random by each household."""


def scrub(value: Any, history: bool) -> Any:
    if isinstance(value, str) and MADE.fullmatch(value):
        return "X"
    if isinstance(value, dict):
        return {
            k: "X" if k in RANDOM and isinstance(v, str) else scrub(v, history)
            for k, v in value.items()
            if history or k != "history"
        }
    if isinstance(value, list):
        return [scrub(v, history) for v in value]
    return value


def answers(fresh: FirstDay, viewer: str = "avery", *, history: bool = True) -> str:
    """Every screen of `SCREENS`, as `viewer` is told it, ids and tokens scrubbed by key; and
    without each category's history, which tells every act and its Undo, if not `history`."""
    found = {}
    for screen, given in SCREENS:
        answer = json.loads(json.dumps(door(fresh, viewer).answer(screen, given), default=str))
        found[f"{screen}{given}"] = scrub(answer, history)
    return json.dumps(found, sort_keys=True)


def test_a_merge_lays_every_posting_on_the_other_and_undo_gives_the_books_back(
    fresh: FirstDay,
) -> None:
    before_digest, before = digest(fresh), answers(fresh, history=False)
    ledger_text = fresh.settings.ledger.read_text() if fresh.settings.ledger else ""
    cafe = listed(fresh)[CAFE]
    dining = listed(fresh)[DINING]

    done = act(fresh, "merge_category", category=CAFE, into=DINING)
    assert done["outcome"] == "amended", done
    recomputed(fresh)

    found = listed(fresh)
    assert CAFE not in found
    assert found[DINING]["merged_from"] == [{"name": CAFE, "label": "Cafe"}]
    assert found[DINING]["rows"] == dining["rows"] + cafe["rows"]
    assert found[DINING]["months"] != dining["months"]
    # The journal narrowed to where it went holds every row merged into it; narrowed to the
    # category merged, nothing, as the books hold nothing on it.
    payees = {e["payee"] for e in journal(fresh, DINING)}
    assert {"Zq Corner Cafe", "Zq Bistro"} <= payees
    assert journal(fresh, CAFE) == []
    # Every figure leads to rows that foot to it, Dining's twelve months and usual month among
    # them, restated over Cafe's rows.
    from tests.native.test_click_through import Crawl

    crawl = Crawl(door(fresh))
    for screen, given in (
        ("categories", {}),
        ("spending", {}),
        ("statement_summary", {}),
        ("income_statement", {"columns": "month"}),
        ("overview", {}),
    ):
        assert crawl.crawl(screen, given) > 0, screen
    # The books file traces each posting moved, and loads as written; the ledger is untouched.
    written = fresh.settings.books_file.read_text()
    assert f'{MERGED_FROM}: "{CAFE}"' in written
    entries, errors, _ = loader.load_string(written)
    assert errors == []
    assert not any(
        p.account == CAFE for e in entries if isinstance(e, Transaction) for p in e.postings
    )
    assert (fresh.settings.ledger.read_text() if fresh.settings.ledger else "") == ledger_text

    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert digest(fresh) == before_digest
    # Every answer as it was, but each category's history, which now tells the merge and its
    # Undo to their author.
    assert answers(fresh, history=False) == before
    told = listed(fresh)[CAFE]["history"]
    assert [h["says"] for h in told] == [
        "Merged Cafe into Dining",
        "Took back: merged Cafe into Dining",
    ]


@pytest.mark.parametrize(
    ("category", "into", "why"),
    [
        (CAFE, CAFE, "merge_same"),
        (SALARY, DINING, "merge_roots"),
        (CAFE, CHECKED, "merge_checked"),
        (CHECKED, CAFE, "merge_checked"),
        (CAFE, LATE, "merge_not_open"),
    ],
)
def test_a_merge_that_could_not_hold_is_refused_in_words(
    fresh: FirstDay, category: str, into: str, why: str
) -> None:
    before = digest(fresh)
    done = act(fresh, "merge_category", category=category, into=into)
    assert done["outcome"] == "refused", done
    assert done["refused"]["why"] == why
    recomputed(fresh)
    assert digest(fresh) == before


def test_a_loop_is_refused_and_a_chain_resolves_to_its_end(fresh: FirstDay) -> None:
    assert act(fresh, "merge_category", category=CAFE, into=DINING)["outcome"] == "amended"
    recomputed(fresh)
    # Dining into Treats: Cafe's rows go on with Dining's.
    assert act(fresh, "merge_category", category=DINING, into=TREATS)["outcome"] == "amended"
    recomputed(fresh)
    found = listed(fresh)
    assert CAFE not in found
    assert DINING not in found
    assert sorted(m["name"] for m in found[TREATS]["merged_from"]) == [CAFE, DINING]
    assert {"Zq Corner Cafe", "Zq Bistro", "Zq Sweets"} <= {
        e["payee"] for e in journal(fresh, TREATS)
    }
    # Treats into Dining would close a loop; Dining is not told of any more, so it is missing.
    assert act(fresh, "merge_category", category=TREATS, into=DINING) == "missing"


def test_a_category_not_told_of_is_missing_whichever_side_it_is(fresh: FirstDay) -> None:
    assert act(fresh, "merge_category", category=HOBBY, into=DINING) == "missing"
    assert act(fresh, "merge_category", category=DINING, into=HOBBY) == "missing"
    assert act(fresh, "merge_category", category="Expenses:Zq:Nowhere", into=DINING) == "missing"


def test_blakes_merge_of_his_own_categories_changes_nothing_avery_is_told(
    fresh: FirstDay, tmp_path: Path
) -> None:
    twin = kept_as(tmp_path / "twin", FakeClock(noon(TODAY)), TEXT, TODAY, (PURSE,))
    done = act(fresh, "merge_category", viewer="blake", category=FALCONRY, into=HOBBY)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    assert listed(fresh, "blake")[HOBBY]["merged_from"] == [{"name": FALCONRY, "label": "Falconry"}]
    assert listed(fresh, "blake")[HOBBY]["history"][0]["by"] == "Blake"
    assert answers(fresh, "avery") == answers(twin, "avery")


def test_a_merge_is_attributed_only_to_its_author_and_where_declared(fresh: FirstDay) -> None:
    assert act(fresh, "merge_category", category=CAFE, into=DINING)["outcome"] == "amended"
    recomputed(fresh)
    assert listed(fresh, "avery")[DINING]["history"][0]["says"] == "Merged Cafe into Dining"
    # Nobody declared Dining: Blake, told of nothing of Avery's, is told of none of it.
    assert DINING not in listed(fresh, "blake")
    # Labelled, Dining is the household's: its history, the merge among it, told to all.
    assert act(fresh, "label_category", category=DINING, label="Eating out")["act"]
    told = listed(fresh, "blake")[DINING]
    assert next(h["says"] for h in told["history"]) == "Merged a category into Eating out"


def test_a_merge_on_record_that_stops_holding_is_set_aside_and_never_fails_a_recompute(
    fresh: FirstDay,
) -> None:
    assert act(fresh, "merge_category", category=CAFE, into=DINING)["outcome"] == "amended"
    recomputed(fresh)
    assert fresh.settings.ledger is not None
    ledger = fresh.settings.ledger
    ledger.write_text(ledger.read_text() + f"2026-06-30 balance {DINING}  240.00 USD\n")
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    assert held.merged.into == {}
    assert str(held.merged.aside[CAFE]) == "checked"
    assert CAFE in listed(fresh)


def test_names_in_any_script_merge_and_nothing_typed_opens_an_account(fresh: FirstDay) -> None:
    assert act(fresh, "merge_category", category=CAFE_UNICODE, into=CAFE)["outcome"] == "amended"
    recomputed(fresh)
    assert listed(fresh)[CAFE]["merged_from"][0]["name"] == CAFE_UNICODE
    held = fresh.bookkeeper.status.books
    assert held is not None
    opened_before = {getattr(e, "account", None) for e in held.entries}
    # A name the member types that the books do not hold is no category they are told of.
    for typed in ("Expenses:Zq:Brand-New", "Expenses:Zq:Food:Cafe​", "Expenses:Zq:food"):
        assert act(fresh, "merge_category", category=CAFE, into=typed) == "missing"
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    assert {getattr(e, "account", None) for e in held.entries} == opened_before


ACTS = ("merge", "undo", "kind", "label", "hide")


def test_no_sequence_of_acts_makes_a_recompute_fail(fresh: FirstDay) -> None:
    """Random merges, undos, kinds and display acts, the ledger changing between some: every
    recompute succeeds, and the books always foot to what their entries say."""
    rng = random.Random(101)  # noqa: S311 - acts to try, not a secret
    names = [CAFE, DINING, TREATS, CHECKED, LATE, EUROS, SALARY, CAFE_UNICODE]
    spent = [CAFE, DINING, TREATS, CAFE_UNICODE]
    made: list[str] = []
    assert fresh.settings.ledger is not None
    ledger = fresh.settings.ledger
    for step in range(60):
        kind = rng.choice(ACTS)
        a = rng.choice(names)
        if kind == "merge":
            # Between categories listed now, so most merges are ones that can be made.
            now = sorted(listed(fresh))
            done = act(fresh, "merge_category", category=rng.choice(now), into=rng.choice(now))
        elif kind == "undo" and made:
            done = act(fresh, "undo_category", act=made.pop(rng.randrange(len(made))))
        elif kind == "kind":
            choice = "tax" if a.startswith("Expenses") else "other-income"
            done = act(fresh, "set_kind", category=a, kind=choice)
        elif kind == "label":
            done = act(fresh, "label_category", category=a, label=f"Zq {step}")
        else:
            done = act(fresh, "hide_category", category=a, hide=bool(step % 2))
        if isinstance(done, dict) and done.get("act"):
            made.append(done["act"])
        if step % 17 == 16:
            ledger.write_text(
                ledger.read_text()
                + f'2026-06-1{step % 9} * "Zq More" ""\n  {CHECKING}  -1.00 USD\n'
                + f"  {rng.choice(spent)}\n"
            )
        recomputed(fresh)
        held = fresh.bookkeeper.status.books
        assert held is not None
        for name in held.merged.into:
            assert not any(
                p.account == name
                for e in held.entries
                if isinstance(e, Transaction)
                for p in e.postings
            ), (step, name)
    for screen, given in SCREENS:
        assert door(fresh).answer(screen, given)["state"] == "ready", screen
    _, errors, _ = loader.load_string(fresh.settings.books_file.read_text())
    assert errors == []
    assert books.standing(fresh.settings) is not None


def test_the_books_set_aside_a_merge_into_a_category_of_another_currency() -> None:
    """Laid over the books, a merge whose target keeps another currency than a posting it
    would take is set aside with its reason, and nothing moves (``merging.lay``)."""
    from hearth.merging import Why, lay

    entries, errors, _ = loader.load_string(TEXT)
    assert errors == []
    laid, merged = lay(entries, [(CAFE, EUROS), (TREATS, LATE), (DINING, CHECKED)])
    assert merged.into == {}
    assert merged.aside == {CAFE: Why.CURRENCY, TREATS: Why.NOT_OPEN, DINING: Why.CHECKED}
    assert laid == tuple(entries)


def test_review_suggestions_and_rulings_read_through_a_merge(tmp_path: Path) -> None:
    """The household whose suggestions are learned: Avery booked a grocer's row as Pantry, and
    the ledger books her deli as Marzipan. Pantry merged into Marzipan: the grocer's next row
    is suggested as Marzipan, as what Pantry taught is read through the merge; the row she
    booked as Pantry keeps its ruling and is booked to Marzipan, visibly; Undo gives it all
    back. The export, which holds the bank's rows and no category, is the same throughout."""
    from hearth import db
    from hearth.plaid.export import export
    from hearth.plaid.feed import Feed
    from tests import learned as household

    marzipan = "Expenses:Zq:Marzipan"
    learned = household.build(tmp_path, FakeClock(noon(household.TODAY)))
    fresh = learned.fresh
    recomputed(fresh)
    grocer = learned.row(household.AVERY_CHK, household.GROCER, "22.00")
    ruled = learned.row(household.AVERY_CHK, household.GROCER, "14.00")
    assert grocer.proposed == household.PANTRY
    before_digest = digest(fresh)

    def exported() -> object:
        conn = db.connect(fresh.settings.database)
        try:
            with Feed.open(fresh.settings.feed_database) as fed:
                member = fresh.member_ids["avery"]
                found = export(conn, fed, member, now=noon(household.TODAY))
        finally:
            conn.close()
        assert isinstance(found, dict)
        return {k: v for k, v in found.items() if k != "generated_at"}

    shown = exported()
    page = fresh.signed_in("avery")
    you = page.get("/you").text

    done = act(fresh, "merge_category", category=household.PANTRY, into=marzipan)
    assert done["outcome"] == "amended", done
    recomputed(fresh)

    assert learned.row(household.AVERY_CHK, household.GROCER, "22.00").proposed == marzipan
    held = fresh.bookkeeper.status.books
    assert held is not None
    assert held.decisions[ruled.review_id].account == household.PANTRY
    (entry,) = [
        e
        for e in held.entries
        if isinstance(e, Transaction) and (e.meta or {}).get("review-id") == ruled.review_id
    ]
    (moved,) = [p for p in entry.postings if p.account == marzipan]
    assert (moved.meta or {})[MERGED_FROM] == household.PANTRY
    rows = {e["payee"] for e in journal(fresh, marzipan)}
    assert household.GROCER in rows
    assert exported() == shown
    assert page.get("/you").text != you

    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert learned.row(household.AVERY_CHK, household.GROCER, "22.00").proposed == household.PANTRY
    assert digest(fresh) == before_digest
    assert page.get("/you").text == you


def test_what_the_merged_category_had_stays_on_record_unused_and_returns_with_undo(
    fresh: FirstDay,
) -> None:
    """Cafe counted as tax and labelled, merged into Dining, which counts as spending: its rows
    count as Dining does while the merge holds, and Cafe's kind, label and place come back with
    Undo, never lost."""
    assert act(fresh, "set_kind", category=CAFE, kind="tax")["outcome"] == "amended"
    assert act(fresh, "label_category", category=CAFE, label="Coffee")["act"]
    recomputed(fresh)
    before = listed(fresh)[CAFE]
    assert (before["kind"], before["label"]) == ("tax", "Coffee")
    spent = door(fresh).answer("spending", {})["spending"]

    done = act(fresh, "merge_category", category=CAFE, into=DINING)
    recomputed(fresh)
    assert CAFE not in listed(fresh)
    assert listed(fresh)[DINING]["merged_from"] == [{"name": CAFE, "label": "Coffee"}]
    # Its rows count as Dining's kind, spending, now.
    assert door(fresh).answer("spending", {})["spending"] != spent

    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    after = listed(fresh)[CAFE]
    assert (after["kind"], after["label"], after["section"]) == ("tax", "Coffee", before["section"])
    assert door(fresh).answer("spending", {})["spending"] == spent


def test_a_row_booked_to_the_merged_category_after_the_merge_lands_where_it_went(
    fresh: FirstDay,
) -> None:
    """After Cafe is merged into Dining, a member who books a row to Cafe by its name makes a
    ruling that says Cafe, as they typed it; the books lay it on Dining, saying it was merged
    from Cafe, and Undo of the merge puts it on Cafe."""
    assert act(fresh, "merge_category", category=CAFE, into=DINING)["outcome"] == "amended"
    recomputed(fresh)
    row = door(fresh).answer("review_row", {"id": "zq-row-1"})["row"]
    done = act(fresh, "book", row="zq-row-1", says=row["says"], category=CAFE)
    assert done["outcome"] == "booked", done
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    assert held.decisions["zq-row-1"].account == CAFE
    assert "Zq Bakery" in {e["payee"] for e in journal(fresh, DINING)}
    assert journal(fresh, CAFE) == []


def test_a_category_only_a_currency_nothing_converts_books_is_one_every_act_reaches(
    fresh: FirstDay,
) -> None:
    """Euros is booked only from Avery's purse of euros, which nothing converts into dollars.
    The screen lists it and the desk acts on it by one definition (``categories.told_of``):
    every act on it is made, and the merge into it of a category in dollars is refused in
    words, through the app."""
    assert EUROS in listed(fresh)
    made = act(fresh, "new_group", section="spending", label="Zq Abroad")["group"]
    for action, given in (
        ("label_category", {"category": EUROS, "label": "Zq Travel"}),
        ("group_category", {"category": EUROS, "group": made}),
        ("hide_category", {"category": EUROS, "hide": True}),
        ("order_categories", {"categories": [EUROS, CAFE]}),
        ("set_kind", {"category": EUROS, "kind": "not-spending"}),
    ):
        done = act(fresh, action, **given)
        assert isinstance(done, dict), (action, done)
        assert done["outcome"] == "amended", (action, done)
    recomputed(fresh)
    found = listed(fresh)[EUROS]
    assert (found["label"], found["kind"], found["hides"]) == ("Zq Travel", "not-spending", True)
    # As B: a category in dollars cannot go into one that keeps euros.
    refused = act(fresh, "merge_category", category=CAFE, into=EUROS)
    assert refused["refused"]["why"] == "merge_not_open", refused
    # As A: its rows in euros go into a category that keeps any currency.
    done = act(fresh, "merge_category", category=EUROS, into=DINING)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    assert listed(fresh)[DINING]["merged_from"] == [{"name": EUROS, "label": "Zq Travel"}]
    assert "Zq Gelato" in {e["payee"] for e in journal(fresh, DINING)}
    # Its rules: none is learned of it here, and a rule nobody was told of is missing.
    assert act(fresh, "forget_rule", rule="AAAAAAAAAAAAAAAA") == "missing"


def test_any_sequence_of_merges_rulings_forgets_and_entries_holds_and_undoes_to_the_start(
    tmp_path: Path,
) -> None:
    """In the household whose suggestions are learned: random merges, kinds, labels, forgets,
    bookings and splits of review rows naming categories merged or not, moves of a group,
    entries made by hand, and undos of rulings and of acts, in any order. Every recompute
    succeeds, the screens foot and lead on a sample of steps, and undoing everything in
    reverse gives back the first books byte for byte."""
    from tests import learned as household
    from tests.native.test_click_through import Crawl

    learned = household.build(tmp_path, FakeClock(noon(household.TODAY)))
    fresh = learned.fresh
    named = door(fresh).answer("kept", {})["naming"]
    alone = next(c["key"] for c in named["owners"] if c["label"].startswith("Just"))
    jar = act(fresh, "name_account", kind="cash", name="Zq Jar", owners=alone)
    assert jar["outcome"] == "named", jar
    recomputed(fresh)
    first = digest(fresh)
    names = sorted(listed(fresh))
    rng = random.Random(107)  # noqa: S311 - acts to try, not a secret
    done_list: list[tuple[str, Any]] = []

    def rows() -> list[dict[str, Any]]:
        found = door(fresh).answer("review", {}).get("rows", [])
        assert isinstance(found, list)
        return found

    merged = 0
    for step in range(90):
        a, b = rng.choice(names), rng.choice(names)
        kind = rng.choice(
            ("merge", "merge", "kind", "label", "forget", "book", "split", "move", "enter", "undo")
        )
        done: Any = None
        if kind == "merge":
            # Between categories listed now, so most merges are ones that can be made.
            now = sorted(listed(fresh))
            done = act(fresh, "merge_category", category=rng.choice(now), into=rng.choice(now))
        elif kind == "kind":
            done = act(fresh, "set_kind", category=a, kind="tax" if a.startswith("Exp") else "pay")
        elif kind == "label":
            done = act(fresh, "label_category", category=a, label=f"Zq {step}")
        elif kind == "forget":
            tokens = [r["forget"] for c in listed(fresh).values() for r in c["rules"]]
            if tokens:
                done = act(fresh, "forget_rule", rule=rng.choice(tokens))
        elif kind in ("book", "split") and rows():
            row = rng.choice(rows())
            if kind == "book":
                shown = door(fresh).answer("review_row", {"id": row["id"]})["row"]
                done = act(fresh, "book", row=row["id"], says=shown["says"], category=a)
            else:
                entry = door(fresh).answer("entry", {"id": row["id"]})
                if entry.get("state") == "ready":
                    entry = entry["entry"]
                    parts = [{"category": a, "amount": "-1.00"}, {"category": b, "rest": True}]
                    done = act(
                        fresh,
                        "amend",
                        entry=row["id"],
                        version=entry["version"],
                        says=entry["says"],
                        set={"parts": parts},
                    )
        elif kind == "move" and rows():
            row = rng.choice(rows())
            shown = door(fresh).answer("review_row", {"id": row["id"]})["row"]
            done = act(fresh, "move_group", title="Zq", rows={row["id"]: shown["says"]}, category=a)
        elif kind == "enter":
            done = act(
                fresh,
                "enter",
                account=jar["account"],
                date="2026-10-0" + str(1 + step % 9),
                amount="-2.00",
                category=a,
            )
        elif kind == "undo" and done_list:
            what, token = done_list.pop()
            undone = _undone(fresh, what, token)
            assert undone in {"undone", "put_back"}, (step, what, undone)
        if isinstance(done, dict):
            merged += kind == "merge" and done.get("outcome") == "amended"
            if done.get("act"):
                done_list.append(("act", done["act"]))
            elif done.get("outcome") == "entered":
                done_list.append(("entry", done["entry"]))
            elif done.get("ruling"):
                done_list.append(("ruling", done["ruling"]))
        recomputed(fresh)
        if step % 6 == 5:
            crawl = Crawl(door(fresh))
            for screen in ("categories", "spending"):
                assert crawl.crawl(screen, {}) > 0, (step, screen)

    assert merged >= 3, merged
    while done_list:
        what, token = done_list.pop()
        assert _undone(fresh, what, token) in {"undone", "put_back"}, (what, token)
        recomputed(fresh)
    assert digest(fresh) == first


def _undone(fresh: FirstDay, what: str, token: str) -> str:
    """Take back one act, ruling or entry made by hand; its outcome."""
    if what == "act":
        found = act(fresh, "undo_category", act=token)
    elif what == "ruling":
        found = act(fresh, "undo", ruling=token)
    else:
        entry = door(fresh).answer("entry", {"id": token})["entry"]
        found = act(fresh, "put_back", entry=token, version=entry["version"], says=entry["says"])
    return str(found["outcome"] if isinstance(found, dict) else found)


def test_a_kind_changed_after_a_merge_is_the_merged_into_ones_or_waits(fresh: FirstDay) -> None:
    """After Cafe is merged into Dining, Dining's kind decides how Cafe's rows count: set to
    tax, both leave spending. Cafe is listed nowhere while merged, so its kind, like any act
    on it, answers missing until the merge is taken back; a kind it had before returns then."""
    spent = door(fresh).answer("spending", {})["spending"]
    done = act(fresh, "merge_category", category=CAFE, into=DINING)
    recomputed(fresh)
    merged = door(fresh).answer("spending", {})["spending"]
    assert merged == spent
    assert act(fresh, "set_kind", category=DINING, kind="tax")["outcome"] == "amended"
    recomputed(fresh)
    assert "Zq Corner Cafe" in {e["payee"] for e in journal(fresh, DINING)}
    assert "Expenses:Zq:Food:Dining" not in {
        c["name"] for c in door(fresh).answer("spending", {})["categories"]
    }
    assert act(fresh, "set_kind", category=CAFE, kind="tax") == "missing"
    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    found = listed(fresh)
    assert (found[CAFE]["kind"], found[DINING]["kind"]) == ("spending", "tax")


def test_a_merge_and_a_forget_of_what_suggested_the_merged_category(tmp_path: Path) -> None:
    """The grocer's next row waits in Review suggested as Pantry, which Avery's decisions
    taught. Pantry merged into Marzipan, it is suggested as Marzipan, and the rule reads as
    Marzipan's; forgotten, the row is suggested neither; the merge taken back, still neither,
    as the forget stands; the forget taken back, Pantry again."""
    from tests import learned as household

    marzipan = "Expenses:Zq:Marzipan"
    learned = household.build(tmp_path, FakeClock(noon(household.TODAY)))
    fresh = learned.fresh
    recomputed(fresh)

    def suggested() -> str | None:
        return learned.row(household.AVERY_CHK, household.GROCER, "22.00").proposed

    assert suggested() == household.PANTRY
    merge = act(fresh, "merge_category", category=household.PANTRY, into=marzipan)
    recomputed(fresh)
    assert suggested() == marzipan
    (rule,) = [
        r
        for r in listed(fresh)[marzipan]["rules"]
        if r["source"] == "decisions" and r["merchant"] == household.GROCER
    ]
    forget = act(fresh, "forget_rule", rule=rule["forget"])
    assert forget["outcome"] == "amended", forget
    recomputed(fresh)
    assert suggested() not in {marzipan, household.PANTRY}
    assert act(fresh, "undo_category", act=merge["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert suggested() not in {marzipan, household.PANTRY}
    assert act(fresh, "undo_category", act=forget["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert suggested() == household.PANTRY
