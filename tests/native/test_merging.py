"""Merging one category into another, in the books (``hearth.merging``,
``docs/categories.md``, "Merging"): the `merge_category` act and its Undo, every screen after
one, what it refuses and sets aside, and who is told of it. Every name and figure is invented.
"""

import hashlib
import json
import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from beancount import loader
from beancount.core.data import Open, Transaction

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
    # Undo, and that both are the household's from the merge on, which Undo does not take back.
    assert answers(fresh, history=False) == before.replace(
        '"declared": false, "guessed_label": "Cafe"', '"declared": true, "guessed_label": "Cafe"'
    ).replace(
        '"declared": false, "guessed_label": "Dining"',
        '"declared": true, "guessed_label": "Dining"',
    )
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
        (CAFE, CHECKED, "merge_not_held"),
        (CHECKED, CAFE, "merge_not_held"),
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
    # Treats into Dining would close a loop: refused in words, Dining being declared.
    refused = act(fresh, "merge_category", category=TREATS, into=DINING)
    assert refused["refused"]["why"] == "merge_same", refused


def test_a_category_not_told_of_is_missing_whichever_side_it_is(fresh: FirstDay) -> None:
    assert act(fresh, "merge_category", category=HOBBY, into=DINING) == "missing"
    assert act(fresh, "merge_category", category=DINING, into=HOBBY) == "missing"
    assert act(fresh, "merge_category", category="Expenses:Zq:Nowhere", into=DINING) == "missing"


def test_a_merge_declares_both_and_figures_stay_each_viewers_own(
    fresh: FirstDay, tmp_path: Path
) -> None:
    """Blake merges two categories only his own rows book. A merge reaches every member's
    rows on the one merged, now and later, so it makes both names the household's: Avery is
    told of both, and of the merge, by Blake, when. Her figures stay her own: nothing of
    Blake's rows is in any of them, every figure the same as where no merge was made."""
    twin = kept_as(tmp_path / "twin", FakeClock(noon(TODAY)), TEXT, TODAY, (PURSE,))
    assert HOBBY not in listed(fresh, "avery")
    assert listed(fresh, "blake")[HOBBY]["declared"] is False
    done = act(fresh, "merge_category", viewer="blake", category=FALCONRY, into=HOBBY)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    for viewer in ("blake", "avery"):
        told = listed(fresh, viewer)[HOBBY]
        assert told["declared"] is True
        assert told["merged_from"] == [{"name": FALCONRY, "label": "Falconry"}]
        (merged,) = told["history"]
        assert (merged["by"], merged["says"]) == ("Blake", "Merged Falconry into Hobby")
    avery = listed(fresh, "avery")[HOBBY]
    assert (avery["amount"], avery["rows"]) == ("0.00", 0)
    for screen in ("spending", "statement_summary", "income_statement"):
        given: dict[str, Any] = {"columns": "month"} if screen == "income_statement" else {}
        mine = scrub(door(fresh).answer(screen, given), history=False)
        alike = scrub(door(twin).answer(screen, given), history=False)
        assert mine.get("spending") == alike.get("spending"), screen
        assert mine.get("lines", mine.get("sections")) == alike.get(
            "lines", alike.get("sections")
        ), screen


def test_a_merge_is_attributed_to_its_author_for_every_member(fresh: FirstDay) -> None:
    assert DINING not in listed(fresh, "blake")
    assert act(fresh, "merge_category", category=CAFE, into=DINING)["outcome"] == "amended"
    recomputed(fresh)
    for viewer in ("avery", "blake"):
        told = listed(fresh, viewer)[DINING]
        (merged,) = told["history"]
        assert (merged["by"], merged["says"]) == ("Avery", "Merged Cafe into Dining"), viewer
        assert told["merged_from"] == [{"name": CAFE, "label": "Cafe"}]


HELD = (
    "The books cannot hold the merge into Dining now, so this category and Dining stay as they"
    " were before it; it holds again by itself once the books can."
)
"""What a member is told of a merge into Dining that the books set aside, whatever the cause
that may rest on rows they are not told of (``native.categories.MERGE_CANNOT_HOLD``)."""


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
    # The category says so, with why, in words, for every member told of it.
    for viewer in ("avery", "blake"):
        told = listed(fresh, viewer)[CAFE]
        assert told["merged_into"] is None
        assert told["merge_aside"] == {"into": {"name": DINING, "label": "Dining"}, "says": HELD}
        assert listed(fresh, viewer)[DINING]["merged_from"] == []
    # A merge that stands sets nothing aside.
    assert all(c["merge_aside"] is None for n, c in listed(fresh).items() if n != CAFE)


@dataclass(frozen=True)
class BlakesTwo:
    """A household whose ledger holds nothing but its currency, where Blake's bank sends rows
    only he sees, and the books open two categories the bank files them as, `a` and `b`, for
    those rows alone. Blake has made both the household's, so Avery is told of them."""

    fresh: FirstDay
    ledger: Path
    a: str
    b: str
    rows: frozenset[str]
    """The review ids of Blake's rows the bank filed as either."""

    def withdraw(self) -> None:
        """The bank withdraws every row of Blake's filed as `a` or `b`, and Blake syncs."""
        from hearth.plaid.fake import FakeTransaction
        from hearth.review.ids import plaid_review_id
        from tests.test_booking import _feed_rows, _item

        item_id = _item(self.fresh)
        for row in _feed_rows(self.fresh):
            if plaid_review_id(row.transaction_id) in self.rows:
                gone = FakeTransaction(row.name or "", row.amount, row.day)
                account = row.account_id.removeprefix(f"{item_id}-")
                self.fresh.plaid.change(
                    item_id, "removed", gone, account, transaction_id=row.transaction_id
                )
        # Blake presses Sync now: the Item is his.
        blake = self.fresh.signed_in("blake")
        synced = blake.post(f"/connect/items/{item_id}/sync", data={"csrf": self.fresh.csrf(blake)})
        assert synced.status_code == 303

    def check(self) -> None:
        """The household's ledger opens `b` and checks a balance on it."""
        self.ledger.write_text(
            self.ledger.read_text()
            + f"2020-01-01 open {self.b}\n2020-01-02 balance {self.b}  0.00 USD\n"
        )


def closed(category: str) -> Callable[[books.Books], bool]:
    """Whether the books open `category` no more."""
    return lambda found: (
        not any(isinstance(e, Open) and e.account == category for e in found.entries)
    )


def blakes_two(at: Path) -> BlakesTwo:
    from tests.firstday import first_day
    from tests.test_booking import PATHS, SHAPE
    from tests.test_booking import until as settled

    ledger = at / "household.beancount"
    at.mkdir()
    ledger.write_text('option "operating_currency" "USD"\n')
    fresh = first_day(
        at, FakeClock(noon(date(2026, 10, 15))), institutions=(SHAPE,), inherits=ledger
    )
    fresh.link("blake", "ins_willowmere")
    blakes = {mask: path.replace("Avery", "Blake") for mask, path in PATHS.items()}
    fresh.map(fresh.signed_in("blake"), blakes, owner="blake")
    pile = settled(fresh, lambda b: bool(b.pile)).pile
    spent = sorted({i.proposed for i in pile if i.proposed and i.proposed.startswith("Expenses")})
    a, b = spent[0], spent[1]
    for category in (a, b):
        shown = act(fresh, "hide_category", viewer="blake", category=category, hide=False)
        assert shown["outcome"] == "amended", shown
    rows = frozenset(i.review_id for i in pile if i.proposed in (a, b))
    return BlakesTwo(fresh, ledger, a, b, rows)


def test_a_merge_set_aside_tells_nothing_of_what_opened_the_category_it_went_into(
    tmp_path: Path,
) -> None:
    """The pair: Avery merges Blake's two categories (`BlakesTwo`). Then, in one household,
    the bank withdraws Blake's rows, so the books open neither and the merge is set aside; in
    its twin the household's ledger checks a balance on the one merged into instead. Whether a
    category is open may rest on another member's private rows, so Avery is told both alike,
    to the byte: the cause is never named.

    The other reasons a merge is set aside (`merging.Why` `same`, `roots` and `not_category`)
    rest only on the two names and the merges on record, which every member told of the merge
    is told, so each keeps a sentence of its own (``native.categories.MERGE_ASIDE``)."""
    from tests.test_booking import until as settled

    twins = []
    for name in ("withdrawn", "checked"):
        two = blakes_two(tmp_path / name)
        done = act(two.fresh, "merge_category", category=two.a, into=two.b)
        assert done["outcome"] == "amended", done
        recomputed(two.fresh)
        held = two.fresh.bookkeeper.status.books
        assert held is not None
        assert dict(held.merged.steps) == {two.a: two.b}, held.merged.aside
        twins.append(two)
    withdrawn, checked = twins
    withdrawn.withdraw()
    held = settled(withdrawn.fresh, lambda found: withdrawn.a in found.merged.aside)
    assert str(held.merged.aside[withdrawn.a]) == "not_held"
    checked.check()
    recomputed(checked.fresh)
    found = checked.fresh.bookkeeper.status.books
    assert found is not None
    assert str(found.merged.aside[checked.a]) == "checked"

    def told(two: BlakesTwo) -> str:
        found = {k: v for k, v in listed(two.fresh)[two.a].items() if k != "history"}
        return json.dumps(found, sort_keys=True)

    assert told(withdrawn) == told(checked)
    said = json.loads(told(withdrawn))["merge_aside"]
    assert said["says"].startswith("The books cannot hold the merge into"), said


def test_a_merge_refused_tells_nothing_of_what_opened_the_category_it_would_go_into(
    tmp_path: Path,
) -> None:
    """The desk's twin of the pair above: the bank has withdrawn Blake's rows, so the books
    open neither of his two categories, or the ledger checks a balance on the second; either
    way Avery's merge of the first into it is refused, and her reply is the same to the byte,
    one refusal naming no cause."""
    from tests.test_booking import until as settled

    replies = []
    for name in ("withdrawn", "checked"):
        two = blakes_two(tmp_path / name)
        if name == "withdrawn":
            two.withdraw()
            settled(two.fresh, closed(two.b))
        else:
            two.check()
            recomputed(two.fresh)
        before = digest(two.fresh)
        done = act(two.fresh, "merge_category", category=two.a, into=two.b)
        assert done["outcome"] == "refused", done
        recomputed(two.fresh)
        assert digest(two.fresh) == before
        replies.append(json.dumps(done, sort_keys=True))
    assert replies[0] == replies[1]
    assert json.loads(replies[0])["refused"] == {
        "why": "merge_not_held",
        "said": "The books cannot hold this merge now, so nothing was changed.",
    }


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
    from tests.native.test_click_through import Crawl

    remainders = 0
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
        # A posting stays on a category merged only where what it was merged into could not
        # take it, by that one's own directives.
        from hearth.merging import opens_of, takes

        opens = opens_of(held.entries)
        for e in held.entries:
            if isinstance(e, Transaction):
                for p in e.postings:
                    target = held.merged.steps.get(p.account)
                    if target is not None and p.units is not None:
                        assert not takes(opens, target, e.date, p.units.currency), (step, p)
                        remainders += 1
        if step % 7 == 6:
            # A category merged that keeps a remainder foots and leads as any other does.
            crawl = Crawl(door(fresh))
            for screen in ("categories", "spending"):
                assert crawl.crawl(screen, {}) > 0, (step, screen)
    assert remainders > 0
    for screen, given in SCREENS:
        assert door(fresh).answer(screen, given)["state"] == "ready", screen
    _, errors, _ = loader.load_string(fresh.settings.books_file.read_text())
    assert errors == []
    assert books.standing(fresh.settings) is not None


def test_each_posting_moves_exactly_when_the_other_could_take_it() -> None:
    """Laid over the books (``merging.lay``): a merge into a category kept in euros moves
    nothing of Cafe's in dollars; one into a category opened in April moves Treats' rows from
    April on and keeps those before; only the balance check sets a merge aside."""
    from hearth.merging import Why, lay, standing

    entries, errors, _ = loader.load_string(TEXT)
    assert errors == []
    merged = standing(entries, [(CAFE, EUROS), (TREATS, LATE), (DINING, CHECKED)])
    assert dict(merged.steps) == {CAFE: EUROS, TREATS: LATE}
    assert dict(merged.aside) == {DINING: Why.CHECKED}
    laid = lay(entries, merged)
    on = {
        (e.date.month, p.account)
        for e in laid
        if isinstance(e, Transaction)
        for p in e.postings
        if (p.meta or {}).get(MERGED_FROM) or p.account in (CAFE, TREATS)
    }
    assert {(m, CAFE) for m in range(1, 7)} <= on
    assert {(m, TREATS) for m in range(1, 4)} <= on
    assert {(m, LATE) for m in range(4, 7)} <= on
    assert not {(m, TREATS) for m in range(4, 7)} & on


def test_review_suggestions_and_rulings_read_through_a_merge(tmp_path: Path) -> None:
    """The household whose suggestions are learned: Avery booked a grocer's row as Pantry, and
    the ledger books her deli as Marzipan. Pantry merged into Jointly: the grocer's next row
    is suggested as Jointly, as what Pantry taught is read through the merge; the row she
    booked as Pantry keeps its ruling and is booked to Jointly, visibly; Undo gives it all
    back. The export, which holds the bank's rows and no category, is the same throughout."""
    from hearth import db
    from hearth.plaid.export import export
    from hearth.plaid.feed import Feed
    from tests import learned as household

    # Pantry, which hearth opened, takes every currency: it merges only into a category that
    # does too, as Jointly, also opened by hearth, does; never into one the base keeps in USD.
    marzipan = household.JOINTLY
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
    # As B: a category in dollars merged into one kept in euros keeps every row in dollars,
    # and says so from Euros' own directives.
    kept = act(fresh, "merge_category", category=CAFE, into=EUROS)
    assert kept["outcome"] == "amended", kept
    recomputed(fresh)
    cafe = listed(fresh)[CAFE]
    assert cafe["merged_into"]["name"] == EUROS
    assert cafe["stays"]["only_in"] == ["EUR"]
    assert act(fresh, "undo_category", act=kept["act"])["outcome"] == "undone"
    recomputed(fresh)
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
    """After Cafe is merged into Dining, Dining's kind decides how the rows it took count:
    set to tax, both leave spending. Cafe, declared by the merge, takes acts as any declared
    category: its own kind, set while merged, decides how whatever stays on it counts, and
    stands when the merge is taken back."""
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
    # Cafe is declared by the merge: an act on it is made as on any declared category, and
    # counts for whatever of its rows stay on it, none here.
    assert act(fresh, "set_kind", category=CAFE, kind="tax")["outcome"] == "amended"
    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    found = listed(fresh)
    assert (found[CAFE]["kind"], found[DINING]["kind"]) == ("tax", "tax")


def test_a_merge_and_a_forget_of_what_suggested_the_merged_category(tmp_path: Path) -> None:
    """The grocer's next row waits in Review suggested as Pantry, which Avery's decisions
    taught. Pantry merged into Jointly, it is suggested as Jointly, and the rule reads as
    Jointly's; forgotten, the row is suggested neither; the merge taken back, still neither,
    as the forget stands; the forget taken back, Pantry again."""
    from tests import learned as household

    # Pantry, which hearth opened, takes every currency: it merges only into a category that
    # does too, as Jointly, also opened by hearth, does; never into one the base keeps in USD.
    marzipan = household.JOINTLY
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


def test_a_merge_set_aside_steers_nothing_in_a_household_with_a_feed_and_a_ledger(
    tmp_path: Path,
) -> None:
    """A bank feeds Avery's accounts and the household inherits a ledger. Rows the bank files
    as one of its categories are merged into a category of the ledger's; then the ledger checks
    a balance on that category, dated before every row: the merge is set aside, and with it
    goes everything it did, suggestions and bookings alike, in the one set the recompute reads
    (``books._merged_entries``). No recompute fails at any step."""
    from tests.test_booking import PATHS, SHAPE
    from tests.test_booking import until as settled

    grocer = "Expenses:Zq:Grocer"
    ledger = tmp_path / "household.beancount"
    ledger.write_text(f'option "operating_currency" "USD"\n2020-01-01 open {grocer}\n')
    clock = FakeClock(noon(date(2026, 10, 15)))
    from tests.firstday import first_day

    fresh = first_day(tmp_path, clock, institutions=(SHAPE,), inherits=ledger)
    fresh.link("avery", "ins_willowmere")
    fresh.map(fresh.signed_in("avery"), PATHS)
    held = settled(fresh, lambda b: bool(b.pile))
    proposed = sorted({i.proposed for i in held.pile if i.proposed and i.proposed != grocer})
    assert proposed, held.pile
    bank = proposed[0]
    # The grocer category is told of once a row of Avery's books to it.
    (row,) = [i for i in held.pile if i.proposed == bank][:1]
    other = next(i for i in held.pile if i.review_id != row.review_id)
    shown = door(fresh).answer("review_row", {"id": other.review_id})["row"]
    assert (
        act(fresh, "book", row=other.review_id, says=shown["says"], category=grocer)["outcome"]
        == "booked"
    )
    recomputed(fresh)
    done = act(fresh, "merge_category", category=bank, into=grocer)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    books_now = fresh.bookkeeper.status.books
    assert books_now is not None
    assert books_now.merged.into == {bank: grocer}
    assert {i.proposed for i in books_now.pile if i.review_id == row.review_id} == {grocer}

    ledger.write_text(ledger.read_text() + f"2020-06-01 balance {grocer}  0.00 USD\n")
    recomputed(fresh)
    books_now = fresh.bookkeeper.status.books
    assert books_now is not None
    assert books_now.merged.into == {}
    assert str(books_now.merged.aside[bank]) == "checked"
    # Set aside, it steers nothing: the row is suggested as the bank files it, and booked there.
    assert {i.proposed for i in books_now.pile if i.review_id == row.review_id} == {bank}
    assert not any(
        p.account == grocer and (p.meta or {}).get(MERGED_FROM)
        for e in books_now.entries
        if isinstance(e, Transaction)
        for p in e.postings
    )


COINS = "Assets:Blake:Zq:Coins"
"""Blake's coins in euros, which Avery cannot see."""

BLAKES = (
    f"2026-01-01 open {COINS} EUR\n"
    f'2026-01-01 * "Zq Coins" ""\n  {COINS}  50.00 EUR\n  Equity:Zq:Opening\n'
    f'2026-01-02 * "Zq Private" ""\n  {COINS}  -3.00 EUR\n  {CAFE}\n'
    f'2026-02-14 * "Zq Private" ""\n  {WALLET}  -1.00 USD\n  {CAFE}\n'
    f'2026-03-09 * "Zq Private" ""\n  {COINS}  -2.00 EUR\n  {DINING}\n'
)
"""Blake's own rows on the categories Avery merges, on days and in a currency of their own."""


def test_no_refusal_or_set_aside_tells_of_another_members_rows(tmp_path: Path) -> None:
    """Whether a merge stands is the categories' own directives' to say, never a row's: two
    households alike but for Blake's private rows on the categories Avery merges, early, in
    another currency, give Avery the same answer to every merge, and the same merges stand;
    a row of Blake's arriving after the merge sets nothing aside."""
    plain = kept_as(tmp_path / "plain", FakeClock(noon(TODAY)), TEXT, TODAY, (PURSE,))
    private = kept_as(tmp_path / "private", FakeClock(noon(TODAY)), TEXT + BLAKES, TODAY, (PURSE,))
    told = []
    for fresh in (plain, private):
        found = []
        for category, into in ((CAFE, LATE), (DINING, CAFE), (CAFE, DINING), (TREATS, CHECKED)):
            done = act(fresh, "merge_category", category=category, into=into)
            found.append(
                done
                if isinstance(done, str)
                else done.get("refused", {}).get("why") or done["outcome"]
            )
            recomputed(fresh)
        held = fresh.bookkeeper.status.books
        assert held is not None
        told.append((found, dict(held.merged.into), dict(held.merged.aside)))
    assert told[0] == told[1]
    assert private.settings.ledger is not None
    ledger = private.settings.ledger
    ledger.write_text(
        ledger.read_text() + f'2026-06-15 * "Zq Late" ""\n  {COINS}  -4.00 EUR\n  {DINING}\n'
    )
    recomputed(private)
    held = private.bookkeeper.status.books
    assert held is not None
    assert dict(held.merged.into) == told[0][1]


def test_a_merge_changes_what_a_leaf_is_so_a_total_may_move_by_a_cent(tmp_path: Path) -> None:
    """A merge changes what a leaf is (``amounts.leaf``): Cafe's 1.005 and Dining's 1.005 in
    May are two leaves, each written 1.00, so May's spending is 2.00 more for them; merged,
    they are one leaf of 2.01. The household total moves by that cent, once for the pair, and
    every screen still foots and leads (``docs/amounts.md``)."""
    odd = (
        f'2026-05-20 * "Zq Odd" ""\n  {CHECKING}  -1.005 USD\n  {CAFE}\n'
        f'2026-05-21 * "Zq Odd" ""\n  {CHECKING}  -1.005 USD\n  {DINING}\n'
    )
    fresh = kept_as(tmp_path, FakeClock(noon(TODAY)), TEXT + odd, TODAY, (PURSE,))
    from decimal import Decimal

    def may() -> Decimal:
        return Decimal(door(fresh).answer("spending", {"month": "2026-05"})["spending"])

    before = may()
    assert act(fresh, "merge_category", category=CAFE, into=DINING)["outcome"] == "amended"
    recomputed(fresh)
    assert may() - before == Decimal("0.01")
    from tests.native.test_click_through import Crawl

    crawl = Crawl(door(fresh))
    for screen, given in (
        ("spending", {"month": "2026-05"}),
        ("categories", {"month": "2026-05"}),
        ("statement_summary", {}),
        ("income_statement", {"columns": "month"}),
    ):
        assert crawl.crawl(screen, given) > 0, screen


def _merged_books(size: int) -> tuple[list[Any], list[tuple[str, str]]]:
    """`size` categories in one long chain of merges, each into the next, and `size` rows."""
    from decimal import Decimal

    from beancount.core.amount import Amount
    from beancount.core.data import Open, Posting, new_metadata

    meta = new_metadata("zq", 0)
    day = date(2026, 1, 1)
    names = [f"Expenses:Zq:C{n}" for n in range(size + 1)]
    entries: list[Any] = [Open(meta, day, "Assets:Zq:Cash", [], None)]
    entries += [Open(meta, day, name, [], None) for name in names]
    for n in range(size):
        legs = [
            Posting("Assets:Zq:Cash", Amount(Decimal(-1), "USD"), None, None, None, None),
            Posting(names[n], Amount(Decimal(1), "USD"), None, None, None, None),
        ]
        entries.append(Transaction(meta, day, "*", "Zq", "", frozenset(), frozenset(), legs))
    # Merged in the order that walks the longest chain each time it is asked.
    return entries, [(names[n], names[n + 1]) for n in reversed(range(size))]


def test_laying_merges_grows_with_the_postings_and_merges_never_faster() -> None:
    """What stands and its laying cost work in proportion to the rows and the merges, however
    long a chain grows (``tests/work.py``): twice of each is about twice the work."""
    from hearth.merging import lay, standing
    from tests.work import work

    def cost(size: int) -> int:
        entries, merges = _merged_books(size)

        def run() -> object:
            return lay(entries, standing(entries, merges))

        laid, ran = work(run)
        assert isinstance(laid, tuple)
        return ran

    small, large = cost(200), cost(400)
    assert large < 2.5 * small, (small, large)


def _merge_somewhere(fresh: FirstDay) -> tuple[str, str]:
    """Merge the first pair of categories Avery is told of that can stand, check every screen
    foots and leads, take it back, and check the books are as they were; the pair."""
    from tests.native.test_click_through import Crawl

    recomputed(fresh)
    if len([n for n in listed(fresh) if n.startswith("Expenses")]) < 2:
        # One of Avery's rows booked to a category of its own, so there are two to merge.
        (row, *_) = door(fresh).answer("review", {})["rows"]
        shown = door(fresh).answer("review_row", {"id": row["id"]})["row"]
        booked = act(fresh, "book", row=row["id"], says=shown["says"], category="Expenses:Zq:Other")
        assert booked["outcome"] == "booked", booked
        recomputed(fresh)
    first = digest(fresh)
    names = sorted(listed(fresh))
    for a in names:
        for b in names:
            if a == b or a.split(":")[0] != b.split(":")[0]:
                continue
            done = act(fresh, "merge_category", category=a, into=b)
            if not (isinstance(done, dict) and done.get("outcome") == "amended"):
                continue
            recomputed(fresh)
            held = fresh.bookkeeper.status.books
            assert held is not None
            assert held.merged.into == {a: b}
            crawl = Crawl(door(fresh))
            for screen, given in (
                ("categories", {}),
                ("spending", {}),
                ("statement_summary", {}),
                ("income_statement", {"columns": "month"}),
            ):
                assert crawl.crawl(screen, given) > 0, screen
            assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
            recomputed(fresh)
            assert digest(fresh) == first
            return a, b
    raise AssertionError(names)


def test_a_merge_holds_over_carried_accounts(tmp_path: Path) -> None:
    """The household whose base hearth carries on: a merge among its categories lays the
    base's rows and the bank's alike, every screen foots, and Undo gives the books back."""
    from tests.test_carrying import build

    carried = build(tmp_path, FakeClock(noon(TODAY)))
    _merge_somewhere(carried.fresh)


def test_a_merge_holds_over_a_bank_connected_again(tmp_path: Path) -> None:
    """A bank removed and connected again, its rows decided as before: a merge among the
    categories they book to holds, foots, and is taken back exactly."""
    from tests.test_reconnect import connect, decide_before, remove_and_connect_again

    clock = FakeClock(noon(TODAY))
    from tests.firstday import first_day
    from tests.test_reconnect import BANK

    fresh = first_day(tmp_path, clock, institutions=(BANK,))
    connect(fresh, clock)
    decide_before(fresh)
    remove_and_connect_again(fresh, clock)
    _merge_somewhere(fresh)


def test_every_months_tax_and_not_spending_leads_to_its_rows_after_a_merge(
    tmp_path: Path,
) -> None:
    """Spending's month columns, of tax and of what is not spending, unreviewed rows among
    them, lead to exactly their rows in every month of the twelve once a category counted as
    tax is merged into one not counted as spending, and back."""
    from tests import learned as household
    from tests.native.test_click_through import Crawl

    learned = household.build(tmp_path, FakeClock(noon(household.TODAY)))
    fresh = learned.fresh
    assert act(fresh, "set_kind", category=household.PANTRY, kind="tax")["outcome"] == "amended"
    assert (
        act(fresh, "set_kind", category=household.JOINTLY, kind="not-spending")["outcome"]
        == "amended"
    )
    recomputed(fresh)
    done = act(fresh, "merge_category", category=household.PANTRY, into=household.JOINTLY)
    assert done["outcome"] == "amended", done
    for step in ("merged", "undone"):
        recomputed(fresh)
        crawl = Crawl(door(fresh))
        for month in ("2026-08", "2026-09", "2026-10"):
            assert crawl.crawl("spending", {"month": month}) > 0, (step, month)
        if step == "merged":
            assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"


def test_a_merge_keeps_on_the_merged_category_what_the_other_cannot_take(fresh: FirstDay) -> None:
    """Cafe merged into Late, which opens in April: Cafe's rows from April on move, those
    before stay on Cafe, untouched and saying no merge. Cafe is still listed, as Avery's rows
    stay on it, and says it is merged into Late and that rows before Late's opening day stay;
    every screen foots and leads; Undo gives the books back."""
    first = digest(fresh)
    done = act(fresh, "merge_category", category=CAFE, into=LATE)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    cafe = listed(fresh)[CAFE]
    assert cafe["merged_into"] == {"name": LATE, "label": "Late"}
    assert cafe["stays"] == {"before": "2026-04-01", "after": None, "only_in": None}
    assert listed(fresh)[LATE]["merged_from"] == [{"name": CAFE, "label": "Cafe"}]
    stayed = {e["date"][:7] for e in journal(fresh, CAFE)}
    moved = {e["date"][:7] for e in journal(fresh, LATE) if e["payee"] == "Zq Corner Cafe"}
    assert stayed == {"2026-01", "2026-02", "2026-03"}
    assert moved == {"2026-04", "2026-05", "2026-06"}
    held = fresh.bookkeeper.status.books
    assert held is not None
    assert not any(
        (p.meta or {}).get(MERGED_FROM)
        for e in held.entries
        if isinstance(e, Transaction)
        for p in e.postings
        if p.account == CAFE
    )
    from tests.native.test_click_through import Crawl

    crawl = Crawl(door(fresh))
    for screen, given in (
        ("categories", {}),
        ("categories", {"month": "2026-02"}),
        ("spending", {}),
        ("spending", {"month": "2026-02"}),
        ("statement_summary", {}),
        ("income_statement", {"columns": "month"}),
    ):
        assert crawl.crawl(screen, given) > 0, (screen, given)
    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert digest(fresh) == first


def test_a_posting_goes_along_a_chain_as_far_as_each_next_category_takes_it(
    fresh: FirstDay,
) -> None:
    """Treats into Dining, which takes every day, and Dining into Late, which opens in April:
    Treats' rows before April stop at Dining, the last that can take them, and those from April
    on go on to Late."""
    assert act(fresh, "merge_category", category=TREATS, into=DINING)["outcome"] == "amended"
    recomputed(fresh)
    assert act(fresh, "merge_category", category=DINING, into=LATE)["outcome"] == "amended"
    recomputed(fresh)
    on_dining = {e["date"][:7] for e in journal(fresh, DINING) if e["payee"] == "Zq Sweets"}
    on_late = {e["date"][:7] for e in journal(fresh, LATE) if e["payee"] == "Zq Sweets"}
    assert on_dining == {"2026-01", "2026-02", "2026-03"}
    assert on_late == {"2026-04", "2026-05", "2026-06"}
    assert journal(fresh, TREATS) == []


def test_the_banks_category_merged_into_the_ledgers_moves_what_the_ledger_takes(
    tmp_path: Path,
) -> None:
    """A bank feeds Avery's card, filing the utility bills as its own category, which hearth
    opens; the household's ledger keeps its own utilities category in dollars, and once
    booked a bill in euros to the bank's category. Merged into the ledger's: every bill in
    dollars moves, the one in euros stays, every screen foots and leads, a bill arriving later
    lands on the ledger's, and Undo gives the books back."""
    from decimal import Decimal

    from hearth.plaid.booking import proposal
    from hearth.plaid.fake import FakeTransaction
    from tests.firstday import first_day
    from tests.native.test_click_through import Crawl
    from tests.test_booking import PATHS, SHAPE
    from tests.test_booking import until as settled

    bank = proposal("RENT_AND_UTILITIES_GAS_AND_ELECTRICITY")
    ours = "Expenses:Home:Utilities"
    abroad = "Assets:Avery:Zq:Euros"
    ledger = tmp_path / "household.beancount"
    ledger.write_text(
        'option "operating_currency" "USD"\n'
        f"2020-01-01 open {ours} USD\n"
        f"2020-01-01 open {bank}\n"
        f"2020-01-01 open {abroad} EUR\n"
        "2020-01-01 open Equity:Zq:Opening\n"
        f'2020-01-01 * "Zq Opening" ""\n  {abroad}  100.00 EUR\n  Equity:Zq:Opening\n'
        f'2026-03-03 * "Zq Stadtwerke" ""\n  {abroad}  -40.00 EUR\n  {bank}\n'
    )
    clock = FakeClock(noon(date(2026, 10, 15)))
    fresh = first_day(tmp_path, clock, institutions=(SHAPE,), inherits=ledger)
    conn = fresh.connect()
    try:
        from hearth import accounts

        accounts.claim(
            conn,
            ledger_account=abroad,
            name="Euros",
            owners=[fresh.member_ids["avery"]],
            now=clock(),
        )
    finally:
        conn.close()
    item = fresh.link("avery", "ins_willowmere")
    fresh.map(fresh.signed_in("avery"), PATHS)
    settled(fresh, lambda b: bool(b.pile))
    recomputed(fresh)
    # The ledger's own category is told of once a row of Avery's books to it.
    held = fresh.bookkeeper.status.books
    assert held is not None
    other = next(i for i in held.pile if i.proposed != bank)
    shown = door(fresh).answer("review_row", {"id": other.review_id})["row"]
    assert (
        act(fresh, "book", row=other.review_id, says=shown["says"], category=ours)["outcome"]
        == "booked"
    )
    recomputed(fresh)
    first = digest(fresh)

    done = act(fresh, "merge_category", category=bank, into=ours)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    stayed = journal(fresh, bank)
    assert [e["payee"] for e in stayed] == ["Zq Stadtwerke"]
    assert listed(fresh)[bank]["stays"]["only_in"] == ["USD"]
    assert "Cobblestone Utilities" in {e["payee"] for e in journal(fresh, ours)}
    crawl = Crawl(door(fresh))
    for screen, given in (
        ("categories", {}),
        ("spending", {}),
        ("statement_summary", {}),
        ("income_statement", {"columns": "month"}),
    ):
        assert crawl.crawl(screen, given) > 0, screen
    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert digest(fresh) == first

    # Merged again, a bill arriving later, filed by the bank as its own category, lands on the
    # ledger's.
    assert act(fresh, "merge_category", category=bank, into=ours)["outcome"] == "amended"
    later = FakeTransaction(
        "Cobblestone Utilities",
        Decimal("95.00"),
        date(2026, 10, 12),
        "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY",
    )
    fresh.plaid.change(item, "added", later, "c1")
    client = fresh.signed_in("avery")
    synced = client.post(f"/connect/items/{item}/sync", data={"csrf": fresh.csrf(client)})
    assert synced.status_code == 303
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    (arrived,) = [
        e for e in held.entries if isinstance(e, Transaction) and e.date == date(2026, 10, 12)
    ]
    assert {p.account for p in arrived.postings} & {ours, bank} == {ours}


def test_the_banks_category_merged_into_the_imported_bases_own(tmp_path: Path) -> None:
    """The owner's own case: a base imported and frozen, and a bank feeding the accounts hearth
    carries on from it. Avery books the bank's rows to the bank's own category, which hearth
    opens taking every currency; the base keeps her own groceries in dollars; and an entry
    made by hand on her purse of euros books to the bank's category too. Merged into the
    base's own: every row in dollars moves, the one in euros stays and is said to, the carried
    accounts and their reconciling entry are untouched, every screen foots and leads, the
    books file loads back as exactly the books, Undo gives them back, and a row of the same
    merchant arriving later through a sync lands on the base's category. The export, which
    holds the bank's rows and no category, is the same throughout."""
    from decimal import Decimal

    from hearth import db
    from hearth.plaid.booking import proposal
    from hearth.plaid.export import export
    from hearth.plaid.fake import FakeTransaction
    from hearth.plaid.feed import Feed
    from tests.native.test_click_through import Crawl
    from tests.native.test_names_in_any_script import accounts_named
    from tests.test_carrying import BROKERAGE, CARD, CHECKING, R, build

    bank = proposal("FOOD_AND_DRINK_COFFEE")
    ours = "Expenses:Zq:Food:Groceries"
    purse = "Assets:Zq:Euros"
    extra = (
        f"2026-08-01 open {ours} USD\n"
        f"2026-08-01 open {purse} EUR\n"
        "2026-08-01 open Equity:Zq:EuroOpening EUR\n"
        f'2026-08-01 * "Zq Purse" ""\n  {purse}  100.00 EUR\n  Equity:Zq:EuroOpening\n'
        f'2026-08-04 * "Zq Market" ""\n  {CARD}  -7.00 USD\n  {ours}\n'
    )
    clock = FakeClock(noon(date(2026, 10, 15)))
    house = build(tmp_path, clock, extra=extra, claims=(CHECKING, CARD, BROKERAGE, purse))
    fresh = house.fresh
    recomputed(fresh)

    # Avery books the bank's coffee and diner rows to the bank's own category, by its name.
    held = fresh.bookkeeper.status.books
    assert held is not None
    for name in ("R6", "R7"):
        (item,) = [i for i in held.pile if i.payee == R[name].name]
        shown = door(fresh).answer("review_row", {"id": item.review_id})["row"]
        done = act(fresh, "book", row=item.review_id, says=shown["says"], category=bank)
        assert done["outcome"] == "booked", done
    recomputed(fresh)
    # And an entry by hand on her purse of euros books to the bank's category.
    from tests.native.test_editing import account_id

    entered = act(
        fresh,
        "enter",
        account=account_id(fresh, purse),
        date="2026-09-15",
        amount="-5.00",
        category=bank,
    )
    assert entered["outcome"] == "entered", entered
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    opened = {e.account: e for e in held.entries if isinstance(e, Open)}
    assert not opened[bank].currencies
    assert opened[ours].currencies == ["USD"]
    carried = dict(held.carried)
    reconciling = [
        e for e in held.entries if isinstance(e, Transaction) and "reconciling" in str(e.meta)
    ]
    first = digest(fresh)

    def exported() -> object:
        conn = db.connect(fresh.settings.database)
        try:
            with Feed.open(fresh.settings.feed_database) as fed:
                found = export(conn, fed, fresh.member_ids["avery"], now=clock())
        finally:
            conn.close()
        assert isinstance(found, dict)
        return {k: v for k, v in found.items() if k != "generated_at"}

    shown_export = exported()

    done = act(fresh, "merge_category", category=bank, into=ours)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    assert [e["date"] for e in journal(fresh, bank)] == ["2026-09-15"]
    assert listed(fresh)[bank]["stays"]["only_in"] == ["USD"]
    assert listed(fresh)[bank]["merged_into"]["name"] == ours
    moved = {e["payee"] for e in journal(fresh, ours)}
    assert {R["R6"].name, R["R7"].name, "Zq Market"} <= moved
    assert dict(held.carried) == carried
    assert [
        e for e in held.entries if isinstance(e, Transaction) and "reconciling" in str(e.meta)
    ] == reconciling
    crawl = Crawl(door(fresh))
    for screen, given in (
        ("categories", {}),
        ("spending", {}),
        ("statement_summary", {}),
        ("income_statement", {"columns": "month"}),
        ("balance_sheet", {}),
    ):
        assert crawl.crawl(screen, given) > 0, screen
    written, errors, _ = loader.load_string(fresh.settings.books_file.read_text())
    assert errors == []
    assert accounts_named(written) == accounts_named(held.entries)
    assert sum(isinstance(e, Transaction) for e in written) == sum(
        isinstance(e, Transaction) for e in held.entries
    )
    assert exported() == shown_export

    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert digest(fresh) == first

    # Merged again, a row of the same merchant arriving later, suggested as the bank's
    # category by Avery's own decisions, lands on the base's.
    assert act(fresh, "merge_category", category=bank, into=ours)["outcome"] == "amended"
    later = FakeTransaction(
        R["R6"].name, Decimal("9.00"), date(2026, 10, 10), "FOOD_AND_DRINK_COFFEE"
    )
    house.add("chk", later)
    held = house.sync()
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    (arrived,) = [
        e for e in held.entries if isinstance(e, Transaction) and e.date == date(2026, 10, 10)
    ]
    assert {p.account for p in arrived.postings} & {ours, bank} == {ours}
    assert exported() != shown_export  # the bank's new row, and nothing of the merge


def test_a_category_only_an_entry_by_hand_opens_is_one_a_merge_stands_into(
    tmp_path: Path,
) -> None:
    """A category nothing but an entry made by hand books to, opened only as the books lay
    that entry: the desk and the recompute read the same directives, so a merge into it the
    desk takes stands, and Undo gives the books back."""
    from tests.native.test_editing import account_id
    from tests.test_base_entries import WALLET
    from tests.test_by_hand import based_on

    fresh = based_on(tmp_path, FakeClock(noon(date(2026, 10, 1))), "")
    handmade = "Expenses:Zq:Handmade"
    groceries = "Expenses:Zq:Groceries"
    entered = act(
        fresh,
        "enter",
        account=account_id(fresh, WALLET),
        date="2025-08-20",
        amount="-2.00",
        category=handmade,
    )
    assert entered["outcome"] == "entered", entered
    recomputed(fresh)
    assert handmade in listed(fresh)
    first = digest(fresh)
    done = act(fresh, "merge_category", category=groceries, into=handmade)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    assert dict(held.merged.steps) == {groceries: handmade}, held.merged.aside
    rows = door(fresh).answer(
        "transactions", {"category": handmade, "from": "2025-01-01", "limit": 200}
    )["entries"]
    assert "Corner Shop Zq" in {e["payee"] for e in rows}
    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert digest(fresh) == first


def test_a_category_only_a_counts_difference_is_booked_to_is_one_a_merge_stands_into(
    tmp_path: Path,
) -> None:
    """A count of the wallet disagrees with the books, and Avery books the difference to a
    category nothing else books to: the recompute opens it as it opens every category a ruling
    names, so the desk and the recompute agree, and a merge into it stands."""
    from tests.native.test_editing import account_id
    from tests.test_base_entries import WALLET
    from tests.test_by_hand import based_on

    fresh = based_on(tmp_path, FakeClock(noon(date(2026, 10, 1))), "")
    counted = act(
        fresh, "count", account=account_id(fresh, WALLET), date="2025-09-01", balance="60.00"
    )
    assert counted["outcome"] == "counted", counted
    recomputed(fresh)
    (row,) = [r for r in door(fresh).answer("review", {})["rows"] if "count" in str(r).lower()][:1]
    shown = door(fresh).answer("review_row", {"id": row["id"]})["row"]
    lost = "Expenses:Zq:Lost"
    booked = act(fresh, "book", row=row["id"], says=shown["says"], category=lost)
    assert booked["outcome"] == "booked", booked
    recomputed(fresh)
    assert lost in listed(fresh)
    done = act(fresh, "merge_category", category="Expenses:Zq:Groceries", into=lost)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    assert dict(held.merged.steps) == {"Expenses:Zq:Groceries": lost}, held.merged.aside


def test_a_split_with_parts_on_both_lands_whole_on_the_one_merged_into(fresh: FirstDay) -> None:
    """A row split between Cafe and Dining: merged, both parts are Dining's, the one from Cafe
    saying so, and Dining's figures and journal foot to it; Undo gives the books back."""
    entry = door(fresh).answer("entry", {"id": "zq-row-1"})["entry"]
    parts = [{"category": CAFE, "amount": "-1.50"}, {"category": DINING, "rest": True}]
    split = act(
        fresh,
        "amend",
        entry="zq-row-1",
        version=entry["version"],
        says=entry["says"],
        set={"parts": parts},
    )
    assert split["outcome"] == "amended", split
    recomputed(fresh)
    first = digest(fresh)
    done = act(fresh, "merge_category", category=CAFE, into=DINING)
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    (row,) = [
        e
        for e in held.entries
        if isinstance(e, Transaction) and (e.meta or {}).get("review-id") == "zq-row-1"
    ]
    on = {(p.account, (p.meta or {}).get(MERGED_FROM)) for p in row.postings}
    assert {(DINING, None), (DINING, CAFE)} <= on
    from tests.native.test_click_through import Crawl

    crawl = Crawl(door(fresh))
    for screen in ("categories", "spending"):
        assert crawl.crawl(screen, {}) > 0, screen
    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert digest(fresh) == first


def test_one_row_on_the_merged_category_in_two_currencies_moves_only_what_the_other_takes(
    tmp_path: Path,
) -> None:
    """One entry posts to Cafe in dollars and in euros; Cafe is merged into a category kept in
    dollars: the dollar posting moves and the euro one stays, in the same entry, and every
    screen foots and leads."""
    dollars = "Expenses:Zq:Dollars"
    both = (
        f"2026-01-01 open {dollars} USD\n"
        f'2026-02-20 * "Zq Duty Free" ""\n'
        f"  {CHECKING}  -5.00 USD\n  {CAFE}  5.00 USD\n"
        f"  {PURSE}  -3.00 EUR\n  {CAFE}  3.00 EUR\n"
        f'2026-03-20 * "Zq Dollars" ""\n  {CHECKING}  -1.00 USD\n  {dollars}\n'
    )
    fresh = kept_as(tmp_path, FakeClock(noon(TODAY)), TEXT + both, TODAY, (PURSE,))
    done = act(fresh, "merge_category", category=CAFE, into=dollars)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    (entry,) = [e for e in held.entries if isinstance(e, Transaction) and e.payee == "Zq Duty Free"]
    landed = {
        (p.account, p.units.currency if p.units else None)
        for p in entry.postings
        if p.account in (CAFE, dollars)
    }
    assert landed == {(dollars, "USD"), (CAFE, "EUR")}
    assert listed(fresh)[CAFE]["stays"]["only_in"] == ["USD"]
    from tests.native.test_click_through import Crawl

    crawl = Crawl(door(fresh))
    for screen, given in (
        ("categories", {}),
        ("spending", {"month": "2026-02"}),
        ("statement_summary", {}),
        ("income_statement", {"columns": "month"}),
    ):
        assert crawl.crawl(screen, given) > 0, screen


def test_a_merge_into_a_category_only_its_own_suggestions_open_stands_and_is_stable(
    tmp_path: Path,
) -> None:
    """The bank files rows as two of its own categories; the second is merged into, and then
    every row of its own is booked elsewhere, so the books open it only because rows suggested
    as the first now go there through the merge. It stands, as the recompute derives the
    entries through the merges that resolve and keeps those still standing over what that
    opens (``books._merged_entries``); a second recompute gives exactly the same books."""
    from tests.firstday import first_day
    from tests.test_booking import PATHS, SHAPE
    from tests.test_booking import until as settled

    ledger = tmp_path / "household.beancount"
    ledger.write_text('option "operating_currency" "USD"\n')
    clock = FakeClock(noon(date(2026, 10, 15)))
    fresh = first_day(tmp_path, clock, institutions=(SHAPE,), inherits=ledger)
    fresh.link("avery", "ins_willowmere")
    fresh.map(fresh.signed_in("avery"), PATHS)
    pile = settled(fresh, lambda b: bool(b.pile)).pile
    by: dict[str, list[Any]] = {}
    for item in pile:
        if item.proposed:
            by.setdefault(item.proposed, []).append(item)
    spent = sorted(k for k in by if k.startswith("Expenses"))
    assert len(spent) >= 2, by.keys()
    a, b = spent[0], spent[1]
    done = act(fresh, "merge_category", category=a, into=b)
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    for item in by[b]:
        shown = door(fresh).answer("review_row", {"id": item.review_id})["row"]
        booked = act(
            fresh, "book", row=item.review_id, says=shown["says"], category="Expenses:Zq:Else"
        )
        assert booked["outcome"] == "booked", booked
        recomputed(fresh)
    held = fresh.bookkeeper.status.books
    assert held is not None
    assert dict(held.merged.steps) == {a: b}, held.merged.aside
    # The bank's rows of the first are suggested as the second through the merge, which is
    # what opens it now.
    asked = {i.review_id for i in by[a]}
    assert {i.proposed for i in held.pile if i.review_id in asked} == {b}
    assert any(isinstance(e, Open) and e.account == b for e in held.entries)
    once = digest(fresh)
    recomputed(fresh)
    assert digest(fresh) == once


def test_the_bank_map_reads_a_chain_hop_by_hop_as_the_books_do() -> None:
    """An imported base whose own rows of the bank's restaurant category all book Deli: the
    bank's map suggests Deli for a new restaurant row. Deli is merged into Bistro, open since
    the year began, and Bistro into Brasserie, opened only in July: a row in June is
    suggested as Bistro, the last of the chain open on its day, exactly where the books lay a
    posting of Deli's that day (``merging.Reach``); one in August goes on to Brasserie."""
    from hearth.carrying import BaseEntry
    from hearth.members import MemberId
    from hearth.merging import Merged, Reach
    from hearth.proposals import Ledger, Proposer, Target

    deli, bistro, brasserie = "Expenses:Zq:Deli", "Expenses:Zq:Bistro", "Expenses:Zq:Brasserie"
    owners = frozenset({MemberId(1)})
    held = [
        BaseEntry(
            n, date(2026, 2, n), "Zq Deli", "", frozenset({CHECKING}), deli, True, None, "USD"
        )
        for n in range(1, 4)
    ]
    ledger = Ledger(
        held,
        {e.entry: frozenset({f"zq deli {e.entry}"}) for e in held},
        [("FOOD_AND_DRINK_RESTAURANT", e.entry) for e in held],
        lambda account: owners,
    )
    opens = {
        deli: (date(2026, 1, 1), None, None),
        bistro: (date(2026, 1, 1), None, None),
        brasserie: (date(2026, 7, 1), None, None),
    }
    merged = Merged({deli: bistro, bistro: brasserie})
    proposer = Proposer(lambda *_: True, (), ledger, opens, {}, merged)

    def suggested(day: date) -> str | None:
        row = Target(
            "zq", "zq new place", day, "USD", owners, "FOOD_AND_DRINK_RESTAURANT", None, None, None
        )
        return proposer.propose(row).account

    reach = Reach(merged, opens)
    assert suggested(date(2026, 6, 10)) == bistro == reach(deli, date(2026, 6, 10), "USD")
    assert suggested(date(2026, 8, 10)) == brasserie == reach(deli, date(2026, 8, 10), "USD")
