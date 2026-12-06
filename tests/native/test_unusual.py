"""The household of Review's unusual rows (``tests.native.unusual``) holds each of them, as the
Mac app's snapshots and UI tests of them expect."""

from datetime import timedelta
from typing import Any

import pytest

from hearth import books
from hearth.config import Settings
from hearth.disclosure import may_learn, rulings_in
from hearth.native.common import Acted, Decided
from hearth.native.doorway import Doorway
from tests.conftest import FakeClock
from tests.native.unusual import GATE, HOME, LEFT_NOTE, STORE, STORE_CARD, ask, build_unusual
from tests.test_carrying import NOW


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    return build_unusual(tmp_path_factory.mktemp("unusual"))


def door(settings: Settings, who: str = "avery") -> Doorway:
    clock = FakeClock(NOW + timedelta(days=1))
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)
    assert keeper.status.failure is None
    return Doorway(settings, keeper, who, clock=clock)


def rows(found: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["payee"] or row["narration"]: row for row in found["rows"]}


def test_averys_review_holds_every_row_the_sample_has_none_of(made: Settings) -> None:
    avery = door(made)
    found = ask(avery, "review", {"elsewhere": True})
    waiting = rows(found)

    (carried,) = [r for r in found["rows"] if r["kind"] == "reconciling"]
    assert carried["amount"] == "-8.00"
    counted = "Where your count and the books disagree"
    (count,) = [r for r in found["rows"] if r["group_title"] == counted]
    assert count["amount"] == "-7.66"
    left = waiting[GATE]["left"]
    assert (left["by"], left["note"]) == ("Blake", LEFT_NOTE)
    paid = waiting[STORE_CARD]
    assert paid["elsewhere"] is True
    (asks,) = [g["where"] for g in found["groups"] if paid["id"] in g["rows"] and g["where"]]
    assert (asks["learned"]["account"]["name"], asks["learned"]["like"]) == (STORE, 2)
    # The row Blake decided is not Avery's to decide again from an older screen.
    assert "Zq Hardware Heron" not in waiting


def test_the_row_blake_decided_is_answered_as_changed_from_an_older_screen(
    made: Settings,
) -> None:
    avery = door(made)
    listed = ask(avery, "transactions", {"text": "Zq Hardware Heron"})
    (entry,) = [e for e in listed["entries"] if e["payee"] == "Zq Hardware Heron"]
    detail = ask(avery, "review_row", {"id": entry["entry"]})
    assert detail["booked"]["name"] == HOME

    done = avery.act("book", {"row": entry["entry"], "says": "as-shown-before", "category": HOME})

    assert isinstance(done, Decided)
    assert done.outcome is Acted.CHANGED


def test_the_joint_row_left_for_avery_offers_what_its_card_was_booked_as(
    made: Settings,
) -> None:
    avery = door(made)
    gate = rows(ask(avery, "review", {}))[GATE]
    offered = ask(avery, "review_row", {"id": gate["id"]})["categories"]
    # What Blake booked the card's other row as: the category the UI test books it to.
    assert "Home" in {c["label"] for c in offered}


def test_how_the_store_card_was_paid_before_reads_from_the_rows_own_side(made: Settings) -> None:
    """The payments Avery answered before moved money out of checking, as the row they are
    shown under does: told as what each did to checking, never as the store card's side."""
    avery = door(made)
    paid = rows(ask(avery, "review", {"elsewhere": True}))[STORE_CARD]
    before = ask(avery, "review_row", {"id": paid["id"]})["before"]["rows"]

    assert paid["amount"] == "-45.00"
    assert [(r["booked"], r["amount"]) for r in before] == [(STORE, "-45.00"), (STORE, "-45.00")]
