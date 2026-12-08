"""Making a category before any row books to it, and starting the household's categories
from a set or its own ledger (``docs/categories.md``, "Making a category" and "Starting from a
set"): the `new_category`, `remove_category` and `start_categories` acts, the `starters`
screen, and what each changes in the books, in Review and for whom.

The household keeps no ledger: Avery's bank and Blake's own bank send rows with Plaid's own
categories, as a household starting from a bank login does. Every name and figure is invented.
"""

import hashlib
import json
import random
import re
import sqlite3
from collections.abc import Callable, Collection, Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from beancount import loader
from beancount.core.data import Open, Transaction

from hearth.catalogue import Catalogue, CatalogueStore
from hearth.merging import MERGED_FROM
from hearth.native.common import Acted
from hearth.native.doorway import Doorway
from hearth.plaid import booking
from hearth.plaid.fake import FakeAccount, FakeInstitution, FakeTransaction
from hearth.review.rulings import RulingStore
from hearth.sharing import Facet
from hearth.starters import DETAILED, DETAILED_CATEGORIES, SETS, SIMPLE
from tests.conftest import FakeClock
from tests.firstday import FirstDay, first_day
from tests.household import noon
from tests.native.test_categories import SHORT_IDS, SHORT_OF_EVERYTHING, share

TODAY = date(2026, 10, 15)
GROCERIES, RESTAURANT, WAGES = (
    "FOOD_AND_DRINK_GROCERIES",
    "FOOD_AND_DRINK_RESTAURANT",
    "INCOME_WAGES",
)
PETS, COFFEE = "GENERAL_MERCHANDISE_PET_SUPPLIES", "FOOD_AND_DRINK_COFFEE"
CHECKING, BLAKES = "Assets:Avery:Zq:Checking", "Assets:Blake:Zq:Checking"
PLAID_GROCERIES = "Expenses:FoodAndDrink:Groceries"
PLAID_RESTAURANT = "Expenses:FoodAndDrink:Restaurant"
PLAID_PETS = "Expenses:GeneralMerchandise:PetSupplies"
FALCONRY = "Expenses:Zq:Falconry"
"""Blake's own category, which only his rulings name."""


def _rows(day: int) -> tuple[FakeTransaction, ...]:
    return (
        FakeTransaction("Zq Green Grocer", Decimal("31.20"), date(2026, 9, day), GROCERIES),
        FakeTransaction("Zq Corner Bistro", Decimal("18.50"), date(2026, 9, day + 1), RESTAURANT),
        FakeTransaction("Zq Payroll", Decimal("-900.00"), date(2026, 9, day + 2), WAGES),
    )


AVERY_BANK = FakeInstitution(
    "ins_zq_avery_start",
    "Zq Avery Bank",
    (
        FakeAccount(
            "chk",
            "ZQ AVERY",
            "0101",
            "depository",
            "checking",
            Decimal("2000.00"),
            transactions=_rows(3) + _rows(10),
        ),
    ),
)


def blake_bank(spends: bool) -> FakeInstitution:
    rows = (
        (
            FakeTransaction("Zq Kibble Barn", Decimal("12.00"), date(2026, 9, 4), PETS),
            FakeTransaction("Zq Mews", Decimal("44.00"), date(2026, 9, 6), PETS),
            FakeTransaction("Zq Bean Counter", Decimal("4.50"), date(2026, 9, 8), COFFEE),
        )
        if spends
        else ()
    )
    return FakeInstitution(
        "ins_zq_blake_start",
        "Zq Blake Bank",
        (
            FakeAccount(
                "chk",
                "ZQ BLAKE",
                "0202",
                "depository",
                "checking",
                Decimal("500.00"),
                transactions=rows,
            ),
        ),
    )


def household(tmp_path: Path, *, spends: bool = True) -> FirstDay:
    """Avery's bank, and Blake's own: in one, Blake spends, and books his falconry himself."""
    clock = FakeClock(noon(TODAY))
    fresh = first_day(tmp_path, clock, institutions=(AVERY_BANK, blake_bank(spends)))
    fresh.link("avery", AVERY_BANK.id)
    fresh.map(fresh.signed_in("avery"), {"0101": CHECKING})
    fresh.link("blake", "ins_zq_blake_start")
    fresh.map(fresh.signed_in("blake"), {"0202": BLAKES}, owner="blake")
    recomputed(fresh)
    if spends:
        mews = next(r for r in rows(fresh, "blake") if r["payee"] == "Zq Mews")
        shown = door(fresh, "blake").answer("review_row", {"id": mews["id"]})["row"]
        done = act(fresh, "book", "blake", row=mews["id"], says=shown["says"], category=FALCONRY)
        assert done["outcome"] == "booked", done
    # The same tick in both, so a moment told is the same whether Blake booked or not.
    recomputed(fresh)
    return fresh


def door(fresh: FirstDay, viewer: str = "avery") -> Any:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer, clock=fresh.clock)


def act(fresh: FirstDay, action: str, viewer: str = "avery", **given: object) -> Any:
    done = door(fresh, viewer).act(action, given)
    return done.value if isinstance(done, Acted) else done.wire()


def recomputed(fresh: FirstDay) -> None:
    fresh.clock.advance(timedelta(seconds=1))
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def rows(fresh: FirstDay, viewer: str = "avery") -> list[dict[str, Any]]:
    found = door(fresh, viewer).answer("review", {})
    assert found["state"] == "ready", found
    return list(found["rows"])


def listed(fresh: FirstDay, viewer: str = "avery") -> dict[str, dict[str, Any]]:
    return {
        c["name"]: {**c, "section": s["key"], "group": g["label"]}
        for s in door(fresh, viewer).answer("categories", {})["sections"]
        for g in s["groups"]
        for c in g["categories"]
    }


def digest(fresh: FirstDay) -> str:
    return hashlib.sha256(fresh.settings.books_file.read_bytes()).hexdigest()


def suggested(fresh: FirstDay, viewer: str = "avery") -> dict[str, set[str | None]]:
    """Each payee waiting in the viewer's Review, with what its rows are suggested as."""
    found: dict[str, set[str | None]] = {}
    for row in rows(fresh, viewer):
        found.setdefault(row["payee"], set()).add((row.get("suggested") or {}).get("name"))
    return found


def chooser(fresh: FirstDay, viewer: str = "avery") -> set[str]:
    row = rows(fresh, viewer)[0]
    answer = door(fresh, viewer).answer("review_row", {"id": row["id"]})
    return {c["name"] for c in answer["categories"]}


@pytest.fixture
def fresh(tmp_path: Path) -> FirstDay:
    return household(tmp_path)


# The sets, as data.


def test_every_set_maps_only_plaids_categories_onto_its_own_of_the_same_root() -> None:
    """Each set's map names Plaid's detailed categories hearth names a category for, each onto
    a category of the set under the same root; no set holds "Between my accounts"."""
    for chosen in SETS.values():
        names = {c.name for c in chosen.categories}
        assert len(names) == len(chosen.categories)
        assert not any("Between" in n for n in names)
        for bank, into in chosen.bank.items():
            assert bank in DETAILED_CATEGORIES
            hearths = booking.proposal(bank)
            assert hearths.split(":")[0] == into.split(":")[0], (bank, into)
            assert into in names, (bank, into)
        for c in chosen.categories:
            assert c.group is None or c.group in chosen.groups
    assert all(
        booking.proposal(b).startswith(("Expenses:", "Income:")) for b in DETAILED_CATEGORIES
    )
    assert len([c for c in SIMPLE.categories if c.kind.value == "spending"]) == 8
    assert DETAILED.groups == ("Essentials", "Lifestyle")


# Making a category.


def test_a_category_made_is_listed_for_everyone_pickable_and_opened_by_the_books(
    fresh: FirstDay,
) -> None:
    """Avery makes Pets under a group of her own, before any row books to it: it is listed for
    her and Blake at nothing, made, in the group; Review's chooser offers it; the books open
    it; a row booked to it lands there; and it cannot be removed while her row books to it."""
    group = act(fresh, "new_group", section="spending", label="Zq Animals")["group"]
    before = digest(fresh)
    alone = act(fresh, "new_category", category="Expenses:Zq:Pets", section="spending")
    recomputed(fresh)
    assert act(fresh, "undo_category", act=alone["act"])["outcome"] == "undone"
    recomputed(fresh)
    # Made and taken back, it is as if never made, in the books and on every list.
    assert digest(fresh) == before
    assert "Expenses:Zq:Pets" not in listed(fresh)
    done = act(
        fresh,
        "new_category",
        category="Expenses:Zq:Pets",
        section="spending",
        group=group,
        label="Zq Critters",
    )
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    assert digest(fresh) != before
    for viewer in ("avery", "blake"):
        pets = listed(fresh, viewer)["Expenses:Zq:Pets"]
        assert (pets["made"], pets["declared"], pets["label"], pets["amount"]) == (
            True,
            True,
            "Zq Critters",
            "0.00",
        )
        assert pets["history"][0]["says"].startswith("Made it")
    assert listed(fresh)["Expenses:Zq:Pets"]["group"] == "Zq Animals"
    assert "Expenses:Zq:Pets" in chooser(fresh)
    assert "Expenses:Zq:Pets" in {e.account for e in fresh.books().entries if isinstance(e, Open)}
    row = next(r for r in rows(fresh) if r["payee"] == "Zq Green Grocer")
    shown = door(fresh).answer("review_row", {"id": row["id"]})["row"]
    booked = act(fresh, "book", row=row["id"], says=shown["says"], category="Expenses:Zq:Pets")
    assert booked["outcome"] == "booked", booked
    recomputed(fresh)
    assert act(fresh, "remove_category", category="Expenses:Zq:Pets")["refused"]["why"] == "in_use"
    assert act(fresh, "undo", ruling=booked["ruling"])["outcome"] == "undone"
    recomputed(fresh)
    removed = act(fresh, "remove_category", category="Expenses:Zq:Pets")
    assert removed["outcome"] == "amended", removed
    recomputed(fresh)
    assert "Expenses:Zq:Pets" not in listed(fresh)
    assert "Expenses:Zq:Pets" not in chooser(fresh)
    assert act(fresh, "undo_category", act=removed["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert "Expenses:Zq:Pets" not in listed(fresh)


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ({"category": "Expenses:FoodAndDrink:Groceries", "section": "spending"}, "exists"),
        ({"category": "Expenses:Foodanddrink:Groceries", "section": "spending"}, "name_taken"),
        ({"category": "Income:Zq:Gifts", "section": "spending"}, "section"),
        ({"category": "Expenses:Zq:Gifts", "section": "income"}, "section"),
        ({"category": "Assets:Zq:Jar", "section": "spending"}, "not_a_category"),
        ({"category": "Expenses:zq gifts", "section": "spending"}, "not_a_category"),
        ({"category": "Expenses:Zq:Gifts", "section": "spending", "kind": "tax"}, "kind"),
        ({"category": "Expenses:Zq:Gifts", "section": "spending", "label": ""}, "empty"),
        ({"category": "Expenses:Zq:G​ifts", "section": "spending"}, "name_unseen"),
    ],
)
def test_a_category_made_is_refused_in_words(
    fresh: FirstDay, given: dict[str, object], why: str
) -> None:
    done: Any = act(fresh, "new_category", "avery", **given)
    assert done["outcome"] == "refused", done
    assert done["refused"]["why"] == why
    assert done["refused"]["said"]


@pytest.mark.parametrize(
    "name",
    ["Expenses:Zq:食費", "Expenses:Zq:Café", "Expenses:Zq:खाना-पीना", "Expenses:Zq:กินข้าว"],
)
def test_a_category_made_in_any_script_is_opened_listed_and_booked_to(
    fresh: FirstDay, name: str
) -> None:
    """A name beancount reads as a category is made whatever its script, and labelled as the
    app names it; a row books to it, and a crawl of the screens foots and leads."""
    from tests.native.test_click_through import Crawl

    done = act(fresh, "new_category", category=name, section="spending")
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    assert listed(fresh)[name]["made"]
    assert name in chooser(fresh)
    row = next(r for r in rows(fresh) if r["payee"] == "Zq Green Grocer")
    shown = door(fresh).answer("review_row", {"id": row["id"]})["row"]
    booked = act(fresh, "book", row=row["id"], says=shown["says"], category=name)
    assert booked["outcome"] == "booked", booked
    recomputed(fresh)
    assert "31.20" in listed(fresh)[name]["months"]
    crawl = Crawl(door(fresh))
    for screen in ("categories", "spending"):
        assert crawl.crawl(screen, {}) > 0, screen


@pytest.mark.parametrize(
    "given",
    [
        {"category": "Expenses:Zq:Gifts"},
        {"category": "Expenses:Zq:Gifts", "section": "everything"},
        {"category": "Expenses:Zq:Gifts", "section": "spending", "group": "0123456789"},
        {"category": "Expenses:Zq:Gifts", "section": "spending", "colour": "red"},
        {"category": 7, "section": "spending"},
    ],
)
def test_a_category_made_with_what_it_does_not_take_is_missing(
    fresh: FirstDay, given: dict[str, object]
) -> None:
    assert act(fresh, "new_category", "avery", **given) == "missing"


def test_a_category_made_of_a_name_only_another_members_rows_book_reads_as_one_nobody_has(
    tmp_path: Path,
) -> None:
    """Blake's own Falconry, which only his ruling names: Avery making it is answered as in a
    household where Blake never booked it, and its making tells her nothing of his row."""
    theirs, none = household(tmp_path / "a"), household(tmp_path / "b", spends=False)
    for found in (theirs, none):
        done = act(found, "new_category", category=FALCONRY, section="spending")
        assert done["outcome"] == "amended", done
        recomputed(found)
    falconry = [listed(found)[FALCONRY] for found in (theirs, none)]
    assert falconry[0]["amount"] == falconry[1]["amount"] == "0.00"
    assert falconry[0]["rows"] == falconry[1]["rows"] == 0
    # Blake's own row stays booked there, his to see.
    assert "44.00" in listed(theirs, "blake")[FALCONRY]["months"]


# Starting from a set.


def test_a_set_chosen_suggests_its_own_categories_folds_the_banks_and_undoes_whole(
    fresh: FirstDay,
) -> None:
    """Avery accepts one grocery row, then chooses Detailed: unruled rows are suggested as the
    set's Groceries and Dining, the accepted row stays decided and lands on Groceries by the
    merge, the bank's Groceries is no longer listed, and Undo gives back the books exactly."""
    grocer = [r for r in rows(fresh) if r["payee"] == "Zq Green Grocer"]
    first = door(fresh).answer("review_row", {"id": grocer[0]["id"]})["row"]
    accepted = act(fresh, "accept", row=grocer[0]["id"], shown=first["suggested"]["name"])
    assert accepted["outcome"] == "accepted", accepted
    recomputed(fresh)
    before, waiting = digest(fresh), len(rows(fresh))
    starts = door(fresh).answer("starters", {})
    assert starts["chosen"] is None
    detailed = next(s for s in starts["ways"] if s["key"] == "detailed")
    assert detailed["offered"]
    assert detailed["why_not"] is None
    assert all(s["why_not"] is None for s in starts["ways"] if s["offered"])
    assert {(f["name"], f["into"]["name"]) for f in detailed["folds"]} >= {
        (PLAID_GROCERIES, "Expenses:Groceries"),
        (PLAID_RESTAURANT, "Expenses:Dining"),
    }
    done = act(fresh, "start_categories", start="detailed")
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    assert door(fresh, "blake").answer("starters", {})["chosen"] == "detailed"
    assert suggested(fresh)["Zq Green Grocer"] == {"Expenses:Groceries"}
    assert suggested(fresh)["Zq Corner Bistro"] == {"Expenses:Dining"}
    assert suggested(fresh)["Zq Payroll"] == {"Income:Pay"}
    assert len(rows(fresh)) == waiting
    moved = [
        p
        for e in fresh.books().entries
        if isinstance(e, Transaction) and e.meta.get("review-id") == grocer[0]["id"]
        for p in e.postings
        if p.account == "Expenses:Groceries"
    ]
    assert moved
    assert (moved[0].meta or {})[MERGED_FROM] == PLAID_GROCERIES
    shown = listed(fresh)
    assert PLAID_GROCERIES not in shown
    assert shown["Expenses:Groceries"]["group"] == "Essentials"
    assert shown["Expenses:SavingAndInvesting"]["section"] == "not_spending"
    assert {b["category"] for b in shown["Expenses:Groceries"]["bank"]} >= {GROCERIES}
    assert shown["Expenses:Groceries"]["history"][0]["says"] == "Came with the Detailed set"
    assert listed(fresh, "blake")["Expenses:Groceries"]["amount"] == "0.00"
    again = act(fresh, "start_categories", start="simple")
    assert again["refused"]["why"] == "chosen"
    # A way not offered says why in the very sentence choosing it is refused with.
    assert {s["why_not"] for s in door(fresh).answer("starters", {})["ways"]} == {
        again["refused"]["said"]
    }
    assert act(fresh, "start_categories", start="detailed", viewer="blake")["refused"]["why"] == (
        "chosen"
    )
    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)
    assert digest(fresh) == before
    assert door(fresh).answer("starters", {})["chosen"] is None
    assert "Expenses:Groceries" not in listed(fresh)
    assert suggested(fresh)["Zq Green Grocer"] == {PLAID_GROCERIES}


def test_a_set_adopts_a_category_of_the_very_name_and_refuses_one_that_only_reads_alike(
    tmp_path: Path,
) -> None:
    """A household with its own Expenses:Groceries keeps it, rows and all; one whose category
    reads the same in capitals refuses the set, whole, in words."""
    fresh = household(tmp_path / "same")
    assert act(fresh, "new_category", category="Expenses:Groceries", section="spending")[
        "outcome"
    ] == ("amended")
    recomputed(fresh)
    assert act(fresh, "start_categories", start="simple")["outcome"] == "amended"
    recomputed(fresh)
    assert listed(fresh)["Expenses:Groceries"]["made"]
    alike = household(tmp_path / "alike")
    made = act(alike, "new_category", category="Expenses:GROCERIES", section="spending")
    assert made["outcome"] == "amended", made
    recomputed(alike)
    done = act(alike, "start_categories", start="simple")
    assert done["refused"]["why"] == "name_taken", done
    assert door(alike).answer("starters", {})["chosen"] is None


def test_a_household_that_keeps_a_ledger_starts_from_it_and_declares_nothing(
    tmp_path: Path,
) -> None:
    """With a ledger of its own, a set is refused in words and "From my ledger" makes nothing
    household-wide: every member is told of what they were told before, and the household has
    started; without one, the ledger is refused."""
    from tests.native.test_merging import PURSE, TEXT
    from tests.native.test_spending import kept_as

    kept = kept_as(
        tmp_path / "kept", FakeClock(noon(date(2026, 6, 20))), TEXT, date(2026, 6, 20), (PURSE,)
    )
    told = {v: set(listed(kept, v)) for v in ("avery", "blake")}
    refused = act(kept, "start_categories", start="simple")["refused"]
    assert refused["why"] == "ledger"
    ways = {w["key"]: w["why_not"] for w in door(kept).answer("starters", {})["ways"]}
    assert ways == {"simple": refused["said"], "detailed": refused["said"], "ledger": None}
    done = act(kept, "start_categories", start="ledger")
    assert done["outcome"] == "amended", done
    recomputed(kept)
    assert {v: set(listed(kept, v)) for v in ("avery", "blake")} == told
    assert door(kept, "blake").answer("starters", {})["chosen"] == "ledger"
    fresh = household(tmp_path / "bank")
    no_ledger = act(fresh, "start_categories", start="ledger")["refused"]
    assert no_ledger["why"] == "no_ledger"
    ledger = next(w for w in door(fresh).answer("starters", {})["ways"] if w["key"] == "ledger")
    assert ledger["why_not"] == no_ledger["said"]


@pytest.fixture(scope="module")
def pair(tmp_path_factory: pytest.TempPathFactory) -> tuple[FirstDay, FirstDay]:
    """Two households alike but that in one Blake spends from his own bank and books it."""
    return (
        household(tmp_path_factory.mktemp("spends")),
        household(tmp_path_factory.mktemp("quiet"), spends=False),
    )


def _scrubbed(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: "X"
            if k in {"id", "act", "group", "ruling", "version", "forget", "computed_at"}
            and isinstance(v, str)
            else _scrubbed(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrubbed(v) for v in value]
    # What is drawn afresh in each household: a group's id, and a token told per member.
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{10}|[A-Za-z0-9_-]{16}", value):
        return "X"
    return value


def _told(fresh: FirstDay, viewer: str) -> str:
    found = {
        screen: door(fresh, viewer).answer(screen, {})
        for screen in ("categories", "starters", "spending", "review")
    }
    found["rows"] = suggested(fresh, viewer)
    return json.dumps(_scrubbed(json.loads(json.dumps(found, default=sorted))), sort_keys=True)


@pytest.mark.parametrize("shared", SHORT_OF_EVERYTHING, ids=SHORT_IDS)
def test_a_set_and_a_category_blake_makes_tell_avery_names_and_nothing_of_his_rows(
    pair: tuple[FirstDay, FirstDay], shared: frozenset[Facet]
) -> None:
    """Blake chooses Detailed and makes a category, in both households, and Avery chooses
    nothing: whatever Blake shares short of everything, every answer Avery is told, her
    suggestions among it, is the same in both, the set's names and their history in it."""
    told = []
    for found in pair:
        share(found, "blake", shared)
        conn = found.connect()
        try:
            store = CatalogueStore(conn)
            if store.read().start is None:
                assert act(found, "start_categories", "blake", start="detailed")["outcome"] == (
                    "amended"
                )
                made = act(
                    found, "new_category", "blake", category="Expenses:Zq:Owls", section="spending"
                )
                assert made["outcome"] == "amended", made
        finally:
            conn.close()
        recomputed(found)
        told.append(_told(found, "avery"))
    assert told[0] == told[1]
    assert "Expenses:Groceries" in listed(pair[0], "avery")
    assert "Expenses:Zq:Owls" in listed(pair[0], "avery")
    # Blake's own rows of the pet shop went to the set's Pets, his to see.
    assert "12.00" in listed(pair[0], "blake")["Expenses:Pets"]["months"]


def test_the_bank_map_never_routes_a_members_rows_by_what_another_member_decided(
    tmp_path: Path,
) -> None:
    """Blake shops at Avery's grocer too, and books his rows there as Falconry, again and
    again; then Avery chooses a set. Her grocer's rows are suggested as the set's Groceries,
    never as anything learned from Blake; Blake's own last row there is still suggested as
    what he taught, for the map steers only the bank's step, after what was learned."""
    grocer = tuple(
        FakeTransaction("Zq Green Grocer", Decimal("9.00"), date(2026, 9, d), GROCERIES)
        for d in (2, 5, 9)
    )
    bank = FakeInstitution(
        "ins_zq_blake_start",
        "Zq Blake Bank",
        (
            FakeAccount(
                "chk",
                "ZQ BLAKE",
                "0202",
                "depository",
                "checking",
                Decimal("500.00"),
                transactions=grocer,
            ),
        ),
    )
    fresh = first_day(tmp_path, FakeClock(noon(TODAY)), institutions=(AVERY_BANK, bank))
    fresh.link("avery", AVERY_BANK.id)
    fresh.map(fresh.signed_in("avery"), {"0101": CHECKING})
    fresh.link("blake", bank.id)
    fresh.map(fresh.signed_in("blake"), {"0202": BLAKES}, owner="blake")
    recomputed(fresh)
    for row in rows(fresh, "blake"):
        shown = door(fresh, "blake").answer("review_row", {"id": row["id"]})["row"]
        done = act(fresh, "book", "blake", row=row["id"], says=shown["says"], category=FALCONRY)
        assert done["outcome"] == "booked", done
        recomputed(fresh)
    # A row of the grocer arrives for each of them after Blake decided, so learning could
    # reach it.
    fresh.clock.advance(timedelta(hours=1))
    for who, item in zip(("avery", "blake"), fresh.plaid.items(), strict=True):
        later = FakeTransaction("Zq Green Grocer", Decimal("7.00"), date(2026, 10, 14), GROCERIES)
        fresh.plaid.change(item, "added", later, "chk")
        client = fresh.signed_in(who)
        synced = client.post(f"/connect/items/{item}/sync", data={"csrf": fresh.csrf(client)})
        assert synced.status_code == 303
    recomputed(fresh)
    assert suggested(fresh, "blake")["Zq Green Grocer"] == {FALCONRY}
    assert act(fresh, "start_categories", start="simple")["outcome"] == "amended"
    recomputed(fresh)
    assert suggested(fresh)["Zq Green Grocer"] == {"Expenses:Groceries"}
    assert suggested(fresh)["Zq Corner Bistro"] == {"Expenses:EatingOut"}
    assert suggested(fresh, "blake")["Zq Green Grocer"] == {FALCONRY}


# Another member's private kind, and two members at once.


def _twins(tmp_path: Path, name: str) -> tuple[FirstDay, FirstDay]:
    """Two households alike but that in one Blake, whose own row books `name`, privately set
    its kind, which declares nothing."""
    found = []
    for twin, kinded in (("plain", False), ("kinded", True)):
        fresh = household(tmp_path / twin)
        mews = next(r for r in rows(fresh, "blake") if r["payee"] == "Zq Kibble Barn")
        shown = door(fresh, "blake").answer("review_row", {"id": mews["id"]})["row"]
        done = act(fresh, "book", "blake", row=mews["id"], says=shown["says"], category=name)
        assert done["outcome"] == "booked", done
        recomputed(fresh)
        if kinded:
            assert act(fresh, "set_kind", "blake", category=name, kind="tax")["outcome"] == (
                "amended"
            )
        recomputed(fresh)
        found.append(fresh)
    return found[0], found[1]


@pytest.mark.parametrize(
    ("name", "action", "given"),
    [
        (
            "Expenses:Zq:Owls",
            "new_category",
            {"category": "Expenses:Zq:Owls", "section": "spending"},
        ),
        ("Expenses:Pets", "start_categories", {"start": "detailed"}),
    ],
    ids=["new_category", "start_categories"],
)
def test_another_members_private_kind_on_a_name_tells_the_maker_nothing(
    tmp_path: Path, name: str, action: str, given: dict[str, object]
) -> None:
    """Blake books a row of his to a name and privately says it counts as tax; Avery then
    makes that very name, or chooses a set holding it. Her act's reply and every answer she
    is given are the same as in the household where Blake set no kind: what she writes never
    reads his act, the kind is hers from then on, and his act is told to him alone."""
    told = []
    for fresh in _twins(tmp_path, name):
        done = act(fresh, action, "avery", **given)
        assert done["outcome"] == "amended", done
        recomputed(fresh)
        told.append((_scrubbed(done), _told(fresh, "avery")))
        made = listed(fresh)[name]
        assert (made["kind"], made["kind_set"]) == ("spending", True)
        assert all(t["by"] != "Blake" for t in made["history"])
        # Blake is told of his own kind act, and of Avery's, a household act.
        blakes = [t["by"] for t in listed(fresh, "blake")[name]["history"]]
        assert "Avery" in blakes
    assert told[0] == told[1]


def test_a_merge_declaring_a_name_never_tells_an_earlier_private_kind_on_it(
    tmp_path: Path,
) -> None:
    """Blake privately says his own category counts as tax, then merges it into one the
    household has: Avery is told of the merge, never of the kind act he made while the
    category was his alone, field for field as where he set no kind."""
    told = []
    for fresh in _twins(tmp_path, FALCONRY):
        group = act(fresh, "new_category", category="Expenses:Zq:Birds", section="spending")
        assert group["outcome"] == "amended", group
        recomputed(fresh)
        done = act(fresh, "merge_category", "blake", category=FALCONRY, into="Expenses:Zq:Birds")
        assert done["outcome"] == "amended", done
        recomputed(fresh)
        told.append(_told(fresh, "avery"))
        assert "Counted it as Tax" not in told[-1]
    assert told[0] == told[1]


@pytest.fixture
def desks(fresh: FirstDay) -> Iterator[Callable[[], tuple[Any, Any]]]:
    """Builds Avery's desk and Blake's, each from the log as it stands when built, before
    either acts; every connection they hold is closed after the test."""
    from hearth.disclosure import Disclosure
    from hearth.members import find

    opened: list[sqlite3.Connection] = []

    def build() -> tuple[Any, Any]:
        conn = fresh.connect()
        opened.append(conn)
        found = []
        for who in ("avery", "blake"):
            member = find(conn, who)
            assert member is not None
            view = Disclosure.load(conn, member, fresh.bookkeeper.status)
            found.append(view.category_desk(conn, fresh.clock))
        return found[0], found[1]

    yield build
    for conn in opened:
        conn.close()


@pytest.mark.parametrize("second", ["simple", "detailed"])
def test_two_members_choosing_a_set_at_once_choose_one(
    fresh: FirstDay, desks: Callable[[], tuple[Any, Any]], second: str
) -> None:
    """Avery and Blake each read the log before either chose: Avery's choice is saved, and
    Blake's, decided again on the log as it then stands, is refused, so one set stands."""
    from hearth.disclosure.categories import NotSaved
    from hearth.starters import Start

    avery, blake = desks()
    avery.start(Start.SIMPLE)
    with pytest.raises(NotSaved) as refused:
        blake.start(Start(second))
    assert refused.value.why == "chosen"
    recomputed(fresh)
    assert door(fresh).answer("starters", {})["chosen"] == "simple"


def test_two_members_making_one_name_at_once_make_it_once(
    fresh: FirstDay, desks: Callable[[], tuple[Any, Any]]
) -> None:
    """Each desk read the log before either made Owls: the second is refused as one the
    member is shown already, and a look-alike made at once is refused as reading the same."""
    from hearth.categories import Kind
    from hearth.disclosure.categories import NotSaved
    from hearth.disclosure.grouping import Sections

    avery, blake = desks()
    avery.make("Expenses:Zq:Owls", Sections.SPENDING)
    with pytest.raises(NotSaved) as refused:
        blake.make("Expenses:Zq:Owls", Sections.SPENDING)
    assert refused.value.why == "exists"
    avery, blake = desks()
    avery.make("Expenses:Zq:Hawks", Sections.SPENDING, Kind.SPENDING.value)
    with pytest.raises(NotSaved) as alike:
        blake.make("Expenses:Zq:HAWKS", Sections.SPENDING)
    assert alike.value.why == "name_taken"


def test_an_act_refused_on_a_log_that_moved_on_is_decided_again(
    fresh: FirstDay, desks: Callable[[], tuple[Any, Any]]
) -> None:
    """A removal decided on a log another act moved on since is decided again: Blake's desk
    read the log before Avery made a category; his removal of it, never made in what he read,
    is decided on the log as it is and goes through."""
    from hearth.disclosure.grouping import Sections

    stale = desks()[1]
    avery = desks()[0]
    avery.make("Expenses:Zq:Owls", Sections.SPENDING)
    stale.remove("Expenses:Zq:Owls")
    recomputed(fresh)
    assert "Expenses:Zq:Owls" not in listed(fresh)


# A ledger brought in after a set.


def test_a_ledger_brought_in_after_a_set_carries_its_account_and_no_recompute_fails(
    tmp_path: Path,
) -> None:
    """A household chooses Simple before it has any ledger, then brings its own in and
    matches its checking account to the ledger's, which the ledger checks a balance of: the
    account is carried on, every recompute succeeds under the map's merges, the set's
    categories stay made and listed, and from then on the bank's step suggests only what the
    ledger books, as for every household with one."""
    from hearth import accounts, matching
    from hearth.ledger_import import import_ledger
    from hearth.plaid.registry import Registry
    from tests.test_learning import IMPORTED_BANK, LEDGER_CHECKING, NOW, _base

    clock = FakeClock(NOW)
    fresh = first_day(tmp_path, clock, institutions=(IMPORTED_BANK,))
    item = fresh.link("avery", IMPORTED_BANK.id)
    recomputed(fresh)
    done = act(fresh, "start_categories", start="simple")
    assert done["outcome"] == "amended", done
    recomputed(fresh)
    folder = tmp_path / "kept"
    folder.mkdir()
    (folder / "main.beancount").write_text(_base())
    clock.advance(timedelta(minutes=5))
    import_ledger(fresh.settings, folder / "main.beancount", now=clock())
    conn = fresh.connect()
    try:
        (linked,) = Registry(conn).accounts_of(item)
        accounts.claim(
            conn,
            ledger_account=LEDGER_CHECKING,
            name="Checking",
            owners=[fresh.member_ids["avery"]],
            now=clock(),
        )
    finally:
        conn.close()
    matching.confirm(fresh.settings, [(linked.account_id, LEDGER_CHECKING)], now=clock())
    recomputed(fresh)
    shown = listed(fresh)
    assert {"Expenses:Groceries", "Expenses:EatingOut"} <= set(shown)
    assert shown["Expenses:Groceries"]["made"]
    for name, found in suggested(fresh).items():
        # Nothing suggested is a category of the set the ledger does not book.
        assert not found & {"Expenses:EatingOut", "Expenses:Shopping"}, (name, found)
    # A merge of the ledger's own category into the set's, and its Undo, fail nothing.
    merged = act(
        fresh, "merge_category", category="Expenses:Zq:Groceries", into="Expenses:Groceries"
    )
    recomputed(fresh)
    assert merged["outcome"] in {"amended", "refused"}, merged
    if merged["outcome"] == "amended":
        assert act(fresh, "undo_category", act=merged["act"])["outcome"] == "undone"
        recomputed(fresh)
    assert act(fresh, "undo_category", act=done["act"])["outcome"] == "undone"
    recomputed(fresh)


# Upgrades.


def test_a_household_of_the_schema_before_keeps_every_act_and_then_takes_the_new_ones(
    fresh: FirstDay,
) -> None:
    """A household whose log was written before making, maps and sets: a label, a group made,
    a kind, a merge and an Undo, in the log as the schema before keeps it. The recompute
    brings it up to date with every row as it was and every answer as it was, and a category
    made and a set chosen after it are taken; the schema before refuses them, by its own
    checks."""
    import sqlite3

    from hearth import db

    group = act(fresh, "new_group", section="spending", label="Zq Out")["group"]
    act(fresh, "group_category", category=PLAID_RESTAURANT, group=group)
    act(fresh, "set_kind", category=PLAID_GROCERIES, kind="tax")
    label = act(fresh, "label_category", category=PLAID_GROCERIES, label="Zq Shop")
    act(fresh, "undo_category", act=label["act"])
    act(fresh, "merge_category", category=PLAID_RESTAURANT, into=PLAID_GROCERIES)
    recomputed(fresh)
    answers = {v: _told(fresh, v) for v in ("avery", "blake")}
    first = digest(fresh)
    (index,) = [n for n, m in enumerate(db.MIGRATIONS) if "category_acts_v4" in m]
    conn = fresh.connect()
    try:
        rows = [tuple(r) for r in conn.execute("SELECT * FROM category_acts ORDER BY id")]
        # The table exactly as the migration before this one made it, holding these rows.
        conn.executescript(db.MIGRATIONS[index - 1])
        conn.execute(f"PRAGMA user_version = {index}")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
                " SELECT member_id, at, 'category', 'Expenses:Zq:Owls', 'make', '1'"
                " FROM category_acts LIMIT 1"
            )
    finally:
        conn.close()
    recomputed(fresh)
    conn = fresh.connect()
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
        assert [tuple(r) for r in conn.execute("SELECT * FROM category_acts ORDER BY id")] == rows
    finally:
        conn.close()
    assert digest(fresh) == first
    assert {v: _told(fresh, v) for v in ("avery", "blake")} == answers
    assert act(fresh, "new_category", category="Expenses:Zq:Owls", section="spending")[
        "outcome"
    ] == ("amended")
    assert act(fresh, "start_categories", start="simple")["outcome"] == "amended"
    recomputed(fresh)
    assert {"Expenses:Zq:Owls", "Expenses:Groceries"} <= set(listed(fresh))


# What the app decodes.


def test_the_fixtures_shape_is_what_the_new_acts_and_the_starters_screen_reply(
    fresh: FirstDay,
) -> None:
    """``starters.json`` is the app's example of the screen, and ``category_acts.json`` of
    the replies of making, removing and starting from a set, and of a name refused."""
    from tests.native.test_doorway import FIXTURES, differences

    example = json.loads((FIXTURES / "starters.json").read_text())["answer"]
    assert differences(door(fresh).answer("starters", {}), example) == []
    acts = json.loads((FIXTURES / "category_acts.json").read_text())
    told = {
        "new_category": act(fresh, "new_category", category="Expenses:Zq:Owls", section="spending"),
        "refused_name": act(
            fresh, "new_category", category="Expenses:Foodanddrink:Groceries", section="spending"
        ),
    }
    told["remove_category"] = act(fresh, "remove_category", category="Expenses:Zq:Owls")
    told["start_categories"] = act(fresh, "start_categories", start="simple")
    for key, reply in told.items():
        assert differences(reply, acts[key]) == [], key
    assert told["refused_name"]["refused"] == acts["refused_name"]["refused"]


# Any sequence.


def _without_opens(text: str, ruled: Collection[str]) -> str:
    """Books as written, less their digest line and the `open` of each name in `ruled`."""
    lines = [
        line
        for line in text.splitlines()
        if line
        and not line.startswith("; hearth wrote everything above")
        and not any(line.endswith(f" open {name}") for name in ruled)
    ]
    return "\n".join(lines)


def test_no_sequence_of_makes_removals_sets_and_undos_fails_a_recompute(fresh: FirstDay) -> None:
    """Random categories made and removed, sets chosen, merges, bookings into them, labels and
    undos, in any order: every recompute succeeds, the screens foot and lead on a sample of
    steps, and taking everything back in reverse gives back the first books byte for byte."""
    from tests.native.test_click_through import Crawl
    from tests.native.test_merging import _undone

    first = fresh.settings.books_file.read_text()
    rng = random.Random(211)  # noqa: S311 - acts to try, not a secret
    names = [f"Expenses:Zq:Made{n}" for n in range(4)] + ["Income:Zq:Prize", "Expenses:Groceries"]
    done_list: list[tuple[str, str]] = []
    for step in range(60):
        kind = rng.choice(("make", "make", "remove", "start", "merge", "book", "label", "undo"))
        name = rng.choice(names)
        done: Any = None
        if kind == "make":
            section = "income" if name.startswith("Income") else "spending"
            done = act(fresh, "new_category", category=name, section=section)
        elif kind == "remove":
            done = act(fresh, "remove_category", category=name)
        elif kind == "start":
            done = act(fresh, "start_categories", start=rng.choice(("simple", "detailed")))
        elif kind == "merge":
            now = sorted(listed(fresh))
            done = act(fresh, "merge_category", category=rng.choice(now), into=rng.choice(now))
        elif kind == "book" and rows(fresh):
            row = rng.choice(rows(fresh))
            shown = door(fresh).answer("review_row", {"id": row["id"]})["row"]
            done = act(fresh, "book", row=row["id"], says=shown["says"], category=name)
        elif kind == "label":
            done = act(fresh, "label_category", category=name, label=f"Zq {step}")
        elif kind == "undo" and done_list:
            what, token = done_list.pop()
            assert _undone(fresh, what, token) == "undone", (step, what)
        if isinstance(done, dict):
            if done.get("act"):
                done_list.append(("act", done["act"]))
            elif done.get("ruling"):
                done_list.append(("ruling", done["ruling"]))
        recomputed(fresh)
        if step % 10 == 9:
            crawl = Crawl(door(fresh))
            for screen in ("categories", "spending"):
                assert crawl.crawl(screen, {}) > 0, (step, screen)
    _, errors, _ = loader.load_string(fresh.settings.books_file.read_text())
    assert errors == []
    while done_list:
        what, token = done_list.pop()
        assert _undone(fresh, what, token) == "undone", (what, token)
        recomputed(fresh)
    # Byte for byte, but for one thing hearth keeps on purpose: a category a ruling ever
    # booked a row to stays open once the ruling is withdrawn (``RulingStore.accounts``).
    conn = fresh.connect()
    try:
        ruled = RulingStore(conn).accounts()
    finally:
        conn.close()
    assert ruled, "no ruling booked a row"
    last = fresh.settings.books_file.read_text()
    assert _without_opens(last, ruled) == _without_opens(first, ruled)


# Rows written by hand.


@pytest.mark.parametrize(
    ("subject", "name", "action", "said"),
    [
        ("category", "Expenses:Zq:Owls", "make", "2"),
        ("category", "Expenses:zq owls", "make", "1"),
        ("bank", "food and drink", "map", "Expenses:Groceries"),
        ("bank", "FOOD_AND_DRINK_GROCERIES", "map", "Income:Pay"),
        ("bank", "INCOME_WAGES", "map", "Expenses:Groceries"),
        ("household", "spending", "start", "everything"),
        ("household", "income", "start", "simple"),
        ("category", "Expenses:Zq:Owls", "start", "simple"),
        ("household", "spending", "make", "1"),
    ],
)
def test_a_row_written_by_hand_shaped_as_no_act_decides_nothing(
    fresh: FirstDay, subject: str, name: str, action: str, said: str
) -> None:
    """A row in the log of a new kind that no act this hearth makes reads so is read as
    nothing, by its shape alone: nothing is made, mapped or started, and every screen and
    recompute goes on."""
    before = digest(fresh)
    conn = fresh.connect()
    try:
        conn.execute(
            "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (fresh.member_ids["avery"], "2026-10-15T12:00:00+00:00", subject, name, action, said),
        )
        found = CatalogueStore(conn).read()
    finally:
        conn.close()
    assert (found.made, found.mapped, found.start) == (frozenset(), {}, None)
    recomputed(fresh)
    assert digest(fresh) == before
    for screen in ("categories", "starters", "review", "spending"):
        assert door(fresh).answer(screen, {})["state"] == "ready", screen


def test_reading_the_log_and_laying_its_map_grow_with_the_acts() -> None:
    """What stands of the log and the merges its map lays cost work in proportion to the acts
    (``tests/work.py``): twice the acts is about twice the work."""
    from tests.work import work

    def rows_of(size: int) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for n in range(size):
            base = {
                "member_id": 1,
                "at": "2026-10-15T12:00:00+00:00",
                "batch": None,
                "withdraws": None,
            }
            found.append(
                {
                    **base,
                    "id": 2 * n + 1,
                    "subject": "category",
                    "name": f"Expenses:Zq:C{n}",
                    "action": "make",
                    "said": "1",
                }
            )
            found.append(
                {
                    **base,
                    "id": 2 * n + 2,
                    "subject": "bank",
                    "name": f"ZQ_CATEGORY_{n}",
                    "action": "map",
                    "said": f"Expenses:Zq:C{n}",
                }
            )
        return found

    def cost(size: int) -> int:
        given = rows_of(size)

        def run() -> object:
            found = Catalogue.read(given)  # type: ignore[arg-type]
            return found.laid(lambda bank: f"Expenses:Zq:Bank{bank}")

        laid, ran = work(run)
        assert isinstance(laid, tuple)
        assert len(laid) == size
        return ran

    small, large = cost(200), cost(400)
    assert large < 2.5 * small, (small, large)
