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
from tests.native.unusual import (
    GATE,
    HOME,
    LEFT_NOTE,
    STORE,
    STORE_CARD,
    WREN,
    WREN_DAYS,
    ask,
    build_unusual,
)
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


def _wren(avery: Doorway) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The pay days' group, as the one queue holds it, and its rows."""
    found = ask(avery, "review", {"elsewhere": True})
    paid = [r for r in found["rows"] if WREN in (r["narration"], r["payee"])]
    groups = [g for g in found["groups"] if paid and paid[0]["id"] in g["rows"]]
    return (groups[0] if groups else {}), paid


def _income(group: dict[str, Any]) -> str:
    """The first category the group may be answered with, income first where there is one."""
    return str(group["where"]["categories"][0]["name"])


def test_the_pay_days_wait_as_one_group_with_no_answer_to_begin_with(made: Settings) -> None:
    group, paid = _wren(door(made))

    assert len(paid) == len(WREN_DAYS)
    assert all(r["elsewhere"] and r["suggested"] is None for r in paid)
    assert set(group["rows"]) == {r["id"] for r in paid}
    asks = group["where"]
    assert (asks["question"], asks["learned"], asks["by_account"]) == ("came", None, False)
    # Named by the bank's words as given, and never one decision to accept.
    assert group["title"] == WREN
    assert group["one_decision"] is False


@pytest.mark.parametrize("named", ["queue", "import"])
def test_a_group_with_no_answer_is_refused_never_accepted(made: Settings, named: str) -> None:
    """Accepting rows nothing is suggested for would apply nothing: refused, saying so, and
    nothing recorded, by the name the queue gives the group or the one the import gave it."""
    avery = door(made)
    group, paid = _wren(avery)
    shown = {r["id"]: "Equity:Review:Unresolved" for r in paid}
    imported = ask(avery, "review_row", {"id": paid[0]["id"]})["row"]["group"]
    assert imported == "Transfer in: account transfer"
    before = [(r["id"], r["says"]) for r in paid]

    done = avery.act(
        "accept_group", {"group": imported if named == "import" else group["name"], "rows": shown}
    )

    # The group the queue shows is answered, never accepted: no such group to accept.
    assert done == (Decided(Acted.UNANSWERED) if named == "import" else Acted.MISSING)
    assert [(r["id"], r["says"]) for r in _wren(door(made))[1]] == before


def test_the_pay_days_answered_once_are_all_five_and_one_undo_takes_them_back(
    made: Settings,
) -> None:
    avery = door(made)
    group, paid = _wren(avery)
    rows = {r["id"]: r["says"] for r in paid}

    done = avery.act(
        "move_group", {"title": group["title"], "rows": rows, "category": _income(group)}
    )

    assert isinstance(done, Decided)
    assert (done.outcome, done.rows, done.changed, done.checked) == (Acted.BOOKED, 5, 0, 0)
    assert _wren(door(made))[1] == []
    assert done.ruling is not None
    assert avery.act("undo", {"ruling": done.ruling}) == Decided(Acted.UNDONE, rows=5)
    assert len(_wren(door(made))[1]) == len(WREN_DAYS)


def test_rows_an_answer_cannot_stand_for_are_left_waiting_and_counted(made: Settings) -> None:
    """Two of the five changed since they were shown: three are answered, two left waiting, and
    the answer says how many of each, and why."""
    avery = door(made)
    group, paid = _wren(avery)
    rows = {r["id"]: r["says"] for r in paid}
    for review_id in list(rows)[:2]:
        rows[review_id] = "as-shown-before"

    done = avery.act(
        "move_group", {"title": group["title"], "rows": rows, "category": _income(group)}
    )

    assert isinstance(done, Decided)
    assert (done.outcome, done.rows, done.changed, done.checked) == (Acted.CHANGED, 3, 2, 0)
    assert done.ruling is not None
    assert avery.act("undo", {"ruling": done.ruling}) == Decided(Acted.UNDONE, rows=3)
    assert len(_wren(door(made))[1]) == len(WREN_DAYS)
