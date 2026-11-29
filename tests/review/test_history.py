"""A row's history on the review desk: who changed it, by name, told to its owners as an
entry's is (``ReviewDesk.history``, ``EntryDesk.history``). Every value is invented."""

import pytest

from hearth.disclosure import Concealed
from hearth.members import MemberId
from hearth.review.desk import ReviewDesk
from hearth.review.pile import PileItem
from hearth.review.rulings import RulingStore
from tests.conftest import FakeClock
from tests.review.conftest import ACCOUNTS, ALEX, BLAIR, OPENED, owners_of_all, owners_only

JOINT_ROW = "p2p0000002"
"""A row of the checking account Alex and Blair hold together."""


def desk(
    member: MemberId, pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> ReviewDesk:
    return ReviewDesk(
        member,
        pile=pile,
        accounts=ACCOUNTS,
        rulings=rulings,
        may_review=owners_only,
        opened=OPENED,
        may_move_to=lambda owners: member in owners,
        clock=clock,
        may_amend=owners_of_all,
        names={ALEX: "Alex", BLAIR: "Blair"},
    )


def told(
    member: MemberId, pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> list[tuple[str, bool, tuple[str, ...], bool]]:
    return [
        (c.by, c.mine, c.sets, c.standing)
        for c in desk(member, pile, rulings, clock).history(JOINT_ROW)
    ]


def test_a_joint_rows_history_names_who_changed_it_to_both_owners(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    desk(BLAIR, pile, rulings, clock).set_account(JOINT_ROW, "Expenses:Shopping")
    shown = desk(ALEX, pile, rulings, clock)
    view = shown.item(JOINT_ROW)
    shown.amend(
        JOINT_ROW,
        version=shown.version(JOINT_ROW),
        says=view.item.says,
        words={"note": "Zq for the party"},
    )

    assert told(ALEX, pile, rulings, clock) == [
        ("Blair", False, ("category",), True),
        ("Alex", True, ("note",), True),
    ]
    assert told(BLAIR, pile, rulings, clock) == [
        ("Blair", True, ("category",), True),
        ("Alex", False, ("note",), True),
    ]


def test_what_was_done_to_a_row_while_it_was_another_members_is_not_told(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """Alex moves the joint row onto Alex's own checking, gives it words there, and moves it
    back: Blair is told the move away and the move back, never what Alex wrote meanwhile."""
    alex = desk(ALEX, pile, rulings, clock)
    alex.set_account(JOINT_ROW, "Assets:Alex:Checking")
    alex = desk(ALEX, pile, rulings, clock)
    alex.amend(
        JOINT_ROW,
        version=alex.version(JOINT_ROW),
        says=alex.item(JOINT_ROW).item.says,
        words={"note": "Zq Alex's alone"},
    )
    desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, "Expenses:Gifts")

    assert [sets for _, _, sets, _ in told(ALEX, pile, rulings, clock)] == [
        ("category",),
        ("note",),
        ("category",),
    ]
    assert told(BLAIR, pile, rulings, clock) == [
        ("Alex", False, ("category",), True),
        ("Alex", False, ("category",), True),
    ]


def test_an_undo_is_in_the_history_and_what_it_took_back_no_longer_stands(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    ruling = desk(BLAIR, pile, rulings, clock).set_account(JOINT_ROW, "Expenses:Shopping")
    desk(BLAIR, pile, rulings, clock).undo(ruling.id)

    assert told(ALEX, pile, rulings, clock) == [
        ("Blair", False, ("category",), False),
        # An undo itself stands for nothing to take back, as on an entry's history.
        ("Blair", False, ("taken back",), False),
    ]


def test_a_rows_history_is_its_owners_alone(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    with pytest.raises(Concealed):
        desk(BLAIR, pile, rulings, clock).history("pay0000001")
