"""Leaving a joint row for its other owner (``ReviewDesk.leave``, docs/review.md, "Leaving a row
for the other owner"). Every value is invented.

A leave decides nothing, so each case checks both owners' desks, and a property holds over any
sequence of leaves, decisions, moves and undos by two owners: each is told exactly the leave
the rule allows, read from the books' own decision of the row and of who owns where it is."""

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from beancount import loader
from beancount.core.data import Transaction
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from hearth.accounts import Account
from hearth.disclosure import Concealed
from hearth.disclosure.journal import merchant_of
from hearth.members import MemberId
from hearth.review.decision import State
from hearth.review.desk import NotShared, ReviewDesk, resolve
from hearth.review.pile import PileItem
from hearth.review.rulings import BOOKING, RulingStore
from tests.conftest import FakeClock
from tests.review.conftest import ACCOUNTS, ALEX, BLAIR, OPENED, owners_of_all, owners_only
from tests.review.test_history import JOINT_ROW, OWN, desk, fresh_rulings, holders

ALEXS_ROW = "pay0000001"
"""A row of Alex's own checking, which nobody else reviews."""

NOTE = "Zq thanksgiving shop, half is a gift"


def told(
    member: MemberId, pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> tuple[bool, str, tuple[str, ...], str | None] | None:
    found = desk(member, pile, rulings, clock).left(JOINT_ROW)
    return None if found is None else (found.mine, found.by, found.left_for, found.note)


def says(shown: ReviewDesk, review_id: str = JOINT_ROW) -> str:
    return shown.item(review_id).item.says


def test_a_joint_row_left_for_the_other_owner_tells_them_who_and_the_note(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    blair = desk(BLAIR, pile, rulings, clock)
    assert blair.may_leave(blair.item(JOINT_ROW))
    left = blair.leave(JOINT_ROW, says(blair), NOTE)
    assert left is not None

    assert told(ALEX, pile, rulings, clock) == (False, "Blair", (), NOTE)
    assert told(BLAIR, pile, rulings, clock) == (True, "Blair", ("Alex",), NOTE)
    # It decides nothing: the row waits for both, its note is not the row's.
    for member in (ALEX, BLAIR):
        view = desk(member, pile, rulings, clock).item(JOINT_ROW)
        assert view.decision.state is State.UNREVIEWED
        assert view.decision.words is None


def test_a_leave_decides_nothing_the_books_read(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    before = resolve(pile, ACCOUNTS, rulings, owners_only, owners_of_all)
    blair = desk(BLAIR, pile, rulings, clock)
    blair.leave(JOINT_ROW, says(blair), NOTE)
    newest = rulings.newest()

    assert resolve(pile, ACCOUNTS, rulings, owners_only, owners_of_all) == before
    assert rulings.newest() == newest
    assert rulings.latest_by(BLAIR) is None
    assert desk(ALEX, pile, rulings, clock).version(JOINT_ROW) == 0


def test_a_row_nobody_else_reviews_cannot_be_left(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    alex = desk(ALEX, pile, rulings, clock)
    assert not alex.may_leave(alex.item(ALEXS_ROW))
    with pytest.raises(NotShared):
        alex.leave(ALEXS_ROW, says(alex, ALEXS_ROW))
    with pytest.raises(Concealed):
        desk(BLAIR, pile, rulings, clock).leave(ALEXS_ROW, says(alex, ALEXS_ROW))
    assert rulings.leaves().newest() == 0


def test_a_row_changed_since_it_was_shown_is_not_left(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    blair = desk(BLAIR, pile, rulings, clock)
    assert blair.leave(JOINT_ROW, "0000000000") is None
    desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, "Expenses:Gifts")
    assert desk(BLAIR, pile, rulings, clock).leave(JOINT_ROW, says(blair)) is None
    assert rulings.leaves().newest() == 0


def test_a_decision_ends_a_leave_and_taking_it_back_brings_it_back(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    blair = desk(BLAIR, pile, rulings, clock)
    blair.leave(JOINT_ROW, says(blair), NOTE)
    ruling = desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, "Expenses:Gifts")
    assert told(ALEX, pile, rulings, clock) is None
    assert told(BLAIR, pile, rulings, clock) is None

    desk(ALEX, pile, rulings, clock).undo(ruling.id)
    assert told(ALEX, pile, rulings, clock) == (False, "Blair", (), NOTE)


def test_saving_words_on_a_waiting_row_reviews_it_and_so_ends_a_leave(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    blair = desk(BLAIR, pile, rulings, clock)
    blair.leave(JOINT_ROW, says(blair), NOTE)
    alex = desk(ALEX, pile, rulings, clock)
    alex.amend(
        JOINT_ROW,
        version=alex.version(JOINT_ROW),
        says=says(alex),
        words={"payee": "Zq the corner shop"},
    )
    # Saving words accepts the row as shown (`desk.SAVING_REVIEWS`), a decision like any.
    assert told(ALEX, pile, rulings, clock) is None


def test_a_row_moved_onto_one_owners_account_takes_the_leave_from_the_other(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    blair = desk(BLAIR, pile, rulings, clock)
    blair.leave(JOINT_ROW, says(blair), NOTE)
    moved = desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, OWN[ALEX])
    assert told(BLAIR, pile, rulings, clock) is None
    assert told(ALEX, pile, rulings, clock) is None

    desk(ALEX, pile, rulings, clock).undo(moved.id)
    assert told(BLAIR, pile, rulings, clock) == (True, "Blair", ("Alex",), NOTE)


def test_only_its_author_takes_a_leave_back_and_only_once(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    blair = desk(BLAIR, pile, rulings, clock)
    left = blair.leave(JOINT_ROW, says(blair), NOTE)
    assert left is not None
    with pytest.raises(Concealed):
        desk(ALEX, pile, rulings, clock).undo_leave(left.id)
    desk(BLAIR, pile, rulings, clock).undo_leave(left.id)
    assert told(ALEX, pile, rulings, clock) is None
    with pytest.raises(Concealed):
        desk(BLAIR, pile, rulings, clock).undo_leave(left.id)


def test_a_later_leave_replaces_an_earlier_one(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    blair = desk(BLAIR, pile, rulings, clock)
    blair.leave(JOINT_ROW, says(blair), NOTE)
    alex = desk(ALEX, pile, rulings, clock)
    alex.leave(JOINT_ROW, says(alex))
    assert told(BLAIR, pile, rulings, clock) == (False, "Alex", (), None)
    assert told(ALEX, pile, rulings, clock) == (True, "Alex", ("Blair",), None)


def test_a_sitting_lists_its_own_decisions_newest_first_with_what_undo_takes_back(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    since, since_leave = rulings.newest(), rulings.leaves().newest()
    alex = desk(ALEX, pile, rulings, clock)
    first = alex.set_account("p2p0000001", "Expenses:Gifts")
    clock.advance(timedelta(minutes=1))
    alex.leave(JOINT_ROW, says(alex))
    clock.advance(timedelta(minutes=1))
    alex.set_account(ALEXS_ROW, "Expenses:Shopping")
    alex.undo(first.id)

    steps = desk(ALEX, pile, rulings, clock).sitting(since, since_leave)
    assert [(s.said.split(" ")[0], s.undoable) for s in steps] == [
        ("Booked", True),
        ("Left", True),
        ("Booked", False),
    ]
    assert steps[1].said.endswith("for Blair")
    assert desk(BLAIR, pile, rulings, clock).sitting(since, since_leave) == []


# Any sequence of acts two owners may make on their joint row, leaves among them.
ACTS = st.lists(
    st.tuples(
        st.sampled_from([ALEX, BLAIR]),
        st.sampled_from(["leave", "unleave", "gifts", "own", "undo", "put_back", "words"]),
    ),
    max_size=10,
)


def act(
    member: MemberId, what: str, pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> int | None:
    """Make one act; the leave it made, if it made one."""
    shown = desk(member, pile, rulings, clock)
    item = shown.item(JOINT_ROW).item
    version = shown.version(JOINT_ROW)
    if what == "leave":
        left = shown.leave(JOINT_ROW, item.says, f"Zq note {member}")
        return None if left is None else left.id
    if what == "unleave":
        mine = [
            leave.id
            for leave in rulings.leaves().on([JOINT_ROW])
            if leave.member_id == member and leave.withdraws is None
        ]
        if mine:
            shown.undo_leave(mine[-1])
    elif what == "gifts":
        shown.set_account(JOINT_ROW, "Expenses:Gifts")
    elif what == "own":
        shown.set_account(JOINT_ROW, OWN[member])
    elif what == "put_back":
        shown.put_back(JOINT_ROW, version=version, says=item.says)
    elif what == "words":
        shown.amend(JOINT_ROW, version=version, says=item.says, words={"payee": "Zq a shop"})
    elif what == "undo":
        mine_rulings = [c for c in shown.history(JOINT_ROW) if c.mine and c.standing]
        if mine_rulings:
            shown.undo(mine_rulings[-1].ruling_id)
    return None


def standing_bookings_after(rulings: RulingStore, conn: sqlite3.Connection, after: int) -> bool:
    """Whether a ruling saying how the row is booked, made after `after`, still stands: read
    from the store itself, never from the desk under test."""
    for (ruling_id,) in conn.execute(
        "SELECT id FROM review_rulings WHERE id > ? AND withdraws IS NULL", (after,)
    ):
        found = rulings.get(int(ruling_id))
        assert found is not None
        if found[0].action in BOOKING and not rulings.withdrawn(int(ruling_id)):
            return True
    return False


@settings(
    max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(acts=ACTS)
def test_each_owner_is_told_exactly_the_leave_the_rule_allows(
    pile: list[PileItem], tmp_path: Path, acts: list[tuple[MemberId, str]]
) -> None:
    conn, rulings = fresh_rulings(tmp_path)
    clock = FakeClock(datetime(2026, 2, 1, 9, 0, tzinfo=UTC))
    # The newest leave nobody took back: by whom, its id, and the newest ruling when made.
    latest: tuple[MemberId, int, int] | None = None
    try:
        for member, what in acts:
            newest = rulings.leaves().newest()
            try:
                made = act(member, what, pile, rulings, clock)
            except Concealed, NotShared, ValueError:
                continue
            if made is not None:
                latest = (member, made, rulings.leaves().get(made).after)  # type: ignore[union-attr]
            elif what == "unleave" and rulings.leaves().newest() != newest and latest:
                withdrawn = rulings.leaves().withdrawn()
                kept = [
                    leave
                    for leave in rulings.leaves().on([JOINT_ROW])
                    if leave.withdraws is None and leave.id not in withdrawn
                ]
                latest = (kept[-1].member_id, kept[-1].id, kept[-1].after) if kept else None
            clock.advance(timedelta(seconds=1))
        decided = resolve(pile, ACCOUNTS, rulings, owners_only, owners_of_all)[JOINT_ROW]
        now = holders(pile, rulings)
        for viewer in (ALEX, BLAIR):
            expected = (
                latest is not None
                and decided.state is State.UNREVIEWED
                and not standing_bookings_after(rulings, conn, latest[2])
                and latest[0] in now
                and viewer in now
                and len(now) == 2
            )
            try:
                found = desk(viewer, pile, rulings, clock).left(JOINT_ROW)
            except Concealed:
                found = None
            assert (found is not None) == expected, (viewer, acts)
            if found is not None and latest is not None:
                assert found.leave_id == latest[1]
                assert found.mine == (viewer == latest[0])
    finally:
        conn.close()


def booked_desk(
    member: MemberId, pile: list[PileItem], rulings: RulingStore, clock: FakeClock, text: str
) -> ReviewDesk:
    """A desk over books that hold the joint row as `text` says."""
    entries, errors, _ = loader.load_string(text)
    assert errors == []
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
        entries=entries,
    )


BOOKED = """
2026-01-01 open Assets:Joint:Checking USD
2026-01-01 open Assets:Alex:Checking USD
2026-01-01 open Expenses:Gifts USD
2026-01-20 ! "Zq Corner" ""
  review-id: "p2p0000002"
  Assets:Joint:Checking  -40.00 USD
  Expenses:Gifts
"""


def test_the_entry_is_told_in_the_books_text_and_only_where_every_account_is_ones_own(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    text = desk(BLAIR, pile, rulings, clock)
    shown = booked_desk(BLAIR, pile, rulings, clock, BOOKED).booked_text(JOINT_ROW)
    assert shown is not None
    assert shown.startswith('2026-01-20 ! "Zq Corner"')
    assert "Expenses:Gifts" in shown
    # hearth's own ids are not the member's reading: the review id is held, and left out.
    assert "p2p0000002" not in shown
    # A part on Alex's own account is Alex's alone to see named.
    split = BOOKED.replace(
        "  Expenses:Gifts\n", "  Assets:Alex:Checking  10.00 USD\n  Expenses:Gifts\n"
    )
    assert booked_desk(BLAIR, pile, rulings, clock, split).booked_text(JOINT_ROW) is None
    assert booked_desk(ALEX, pile, rulings, clock, split).booked_text(JOINT_ROW) is not None
    assert text.booked_text(JOINT_ROW) is None


def test_a_booking_before_a_leave_does_not_end_it(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """Alex books the row and puts it back, which still stands and leaves it waiting: a leave
    made after holds."""
    alex = desk(ALEX, pile, rulings, clock)
    alex.set_account(JOINT_ROW, "Expenses:Gifts")
    alex = desk(ALEX, pile, rulings, clock)
    alex.put_back(JOINT_ROW, version=alex.version(JOINT_ROW), says=says(alex))
    blair = desk(BLAIR, pile, rulings, clock)
    blair.leave(JOINT_ROW, says(blair), NOTE)
    assert told(ALEX, pile, rulings, clock) == (False, "Blair", (), NOTE)


def test_a_joint_row_set_aside_onto_one_owners_account_is_left_by_nobody(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """The ledger set the joint row aside onto Alex's own checking: Blair may not see where it
    is, so neither owner may leave it for the other."""
    aside = [replace(i, proposed=OWN[ALEX]) if i.review_id == JOINT_ROW else i for i in pile]
    for member in (ALEX, BLAIR):
        shown = desk(member, aside, rulings, clock)
        assert not shown.may_leave(shown.item(JOINT_ROW)), member
        with pytest.raises(NotShared):
            shown.leave(JOINT_ROW, says(shown))


def test_a_merchant_is_the_banks_never_a_members_words() -> None:
    entries, _, _ = loader.load_string(
        "2026-01-01 open Assets:Joint:Checking USD\n2026-01-01 open Expenses:Gifts USD\n"
        '2026-01-20 * "Zq my own words" ""\n'
        '  was-payee: "BLUE HERON MKT #12"\n'
        "  Assets:Joint:Checking  -40.00 USD\n  Expenses:Gifts  40.00 USD\n"
    )
    (entry,) = [e for e in entries if isinstance(e, Transaction)]
    assert merchant_of(entry) == "blue heron mkt"


CAREY = MemberId(3)
TRIO = Account("t1", "Assets:Trio:Checking", "Trio checking", frozenset({ALEX, BLAIR, CAREY}))
DUO = Account("d1", "Assets:Duo:Savings", "Duo savings", frozenset({ALEX, BLAIR}))


def trio_desk(
    member: MemberId, pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> ReviewDesk:
    return ReviewDesk(
        member,
        pile=pile,
        accounts=[*ACCOUNTS, TRIO, DUO],
        rulings=rulings,
        may_review=owners_only,
        opened=OPENED,
        may_move_to=lambda owners: member in owners,
        clock=clock,
        may_amend=owners_of_all,
        names={ALEX: "Alex", BLAIR: "Blair", CAREY: "Carey"},
    )


def test_a_leave_is_told_only_to_those_who_own_where_the_row_is(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """A row of an account three members hold, set aside onto savings two of them hold: Alex
    leaves it for Blair; Carey reviews the row too, but may not see where it is, so is not
    told the leave, nor that it exists."""
    trio = [
        replace(i, account=TRIO.ledger_account, proposed=DUO.ledger_account)
        if i.review_id == JOINT_ROW
        else i
        for i in pile
    ]
    alex = trio_desk(ALEX, trio, rulings, clock)
    assert alex.leave(JOINT_ROW, says(alex), NOTE) is not None

    assert trio_desk(ALEX, trio, rulings, clock).left(JOINT_ROW).left_for == ("Blair",)  # type: ignore[union-attr]
    assert trio_desk(BLAIR, trio, rulings, clock).left(JOINT_ROW) is not None
    assert trio_desk(CAREY, trio, rulings, clock).left(JOINT_ROW) is None


def test_a_leave_ends_when_its_bank_changes_the_row(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """A leave is bound to what the row said: once its bank revises the amount, it is
    another question, and neither owner is told the leave."""
    blair = desk(BLAIR, pile, rulings, clock)
    blair.leave(JOINT_ROW, says(blair), NOTE)
    revised = [replace(i, amount=i.amount * 2) if i.review_id == JOINT_ROW else i for i in pile]
    for member in (ALEX, BLAIR):
        assert desk(member, revised, rulings, clock).left(JOINT_ROW) is None, member
    assert told(ALEX, pile, rulings, clock) == (False, "Blair", (), NOTE)


@pytest.mark.parametrize("note", ["", "   ", "x" * 1001, "\ud800"])
def test_the_leave_store_keeps_no_note_out_of_bounds(rulings: RulingStore, note: str) -> None:
    with pytest.raises(ValueError, match=r"note|text"):
        rulings.leaves().record(
            member_id=ALEX,
            review_id=JOINT_ROW,
            says="0123456789",
            note=note,
            at=datetime(2026, 2, 1, tzinfo=UTC),
        )
    assert rulings.leaves().newest() == 0


def test_the_leave_store_keeps_a_note_of_the_longest_allowed(rulings: RulingStore) -> None:
    left = rulings.leaves().record(
        member_id=ALEX,
        review_id=JOINT_ROW,
        says="0123456789",
        note="x" * 1000,
        at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    assert rulings.leaves().get(left.id).note == "x" * 1000  # type: ignore[union-attr]
