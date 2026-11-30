"""A row's history on the review desk: who changed it, by name, told to its owners as an
entry's is (``ReviewDesk.history``, ``EntryDesk.history``). Every value is invented.

The crawl cannot see this: a history is names, field names and times, none of them a private
string. So each case is told to both owners here, and a property holds over any sequence."""

import dataclasses
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from hearth import db
from hearth.disclosure import Concealed
from hearth.members import MemberId
from hearth.review.desk import HELD, ReviewDesk, posted, resolve
from hearth.review.pile import PileItem
from hearth.review.rulings import Action, Part, RulingStore, Scope
from tests.conftest import FakeClock
from tests.review.conftest import ACCOUNTS, ALEX, BLAIR, OPENED, owners_of_all, owners_only

JOINT_ROW = "p2p0000002"
"""A row of the checking account Alex and Blair hold together."""


def desk(
    member: MemberId,
    pile: list[PileItem],
    rulings: RulingStore,
    clock: FakeClock,
    decided: dict | None = None,  # type: ignore[type-arg]
    carried: frozenset[str] = frozenset(),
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
        decided=decided,
        carried=carried,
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
    back: Blair is told the move away and the move back, the move back as that alone, never
    what Alex wrote meanwhile, nor the category the move back chose."""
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
        ("Alex", False, ("moved away",), True),
        ("Alex", False, ("brought back",), True),
    ]


def note(member: MemberId, pile: list[PileItem], rulings: RulingStore, clock: FakeClock) -> None:
    shown = desk(member, pile, rulings, clock)
    shown.amend(
        JOINT_ROW,
        version=shown.version(JOINT_ROW),
        says=shown.item(JOINT_ROW).item.says,
        words={"note": f"Zq a note of member {member}"},
    )


def sets_told(
    member: MemberId, pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> list[tuple[str, tuple[str, ...]]]:
    return [(by, sets) for by, _, sets, _ in told(member, pile, rulings, clock)]


def test_taking_back_an_earlier_category_leaves_a_row_moved_away_private(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """A category, a move onto Alex's own checking, the category taken back: the move still
    stands, so the row is Alex's alone, and nothing after the move is Blair's to be told."""
    first = desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, "Expenses:Shopping")
    desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, "Assets:Alex:Checking")
    desk(ALEX, pile, rulings, clock).undo(first.id)
    note(ALEX, pile, rulings, clock)

    assert sets_told(BLAIR, pile, rulings, clock) == [
        ("Alex", ("category",)),
        ("Alex", ("moved away",)),
    ]
    assert sets_told(ALEX, pile, rulings, clock) == [
        ("Alex", ("category",)),
        ("Alex", ("category",)),
        ("Alex", ("taken back",)),
        ("Alex", ("note",)),
    ]


def test_taking_back_the_move_itself_brings_the_row_back_to_both(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    moved = desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, "Assets:Alex:Checking")
    desk(ALEX, pile, rulings, clock).undo(moved.id)
    note(BLAIR, pile, rulings, clock)

    # The undo brought the row back; the note was made once it was theirs again.
    assert sets_told(BLAIR, pile, rulings, clock) == [
        ("Alex", ("moved away",)),
        ("Alex", ("brought back",)),
        ("Blair", ("accepted", "note")),
    ]
    assert [stands for *_, stands in told(BLAIR, pile, rulings, clock)] == [False, False, True]


def test_putting_back_a_row_moved_away_brings_it_back_to_both(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, "Assets:Alex:Checking")
    alex = desk(ALEX, pile, rulings, clock)
    alex.put_back(JOINT_ROW, version=alex.version(JOINT_ROW), says=alex.item(JOINT_ROW).item.says)
    note(ALEX, pile, rulings, clock)

    assert sets_told(BLAIR, pile, rulings, clock) == [
        ("Alex", ("moved away",)),
        ("Alex", ("brought back",)),
        ("Alex", ("accepted", "note")),
    ]


def test_a_split_with_a_part_on_ones_own_account_is_followed_and_so_is_its_undo(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    alex = desk(ALEX, pile, rulings, clock)
    split = alex.amend(
        JOINT_ROW,
        version=alex.version(JOINT_ROW),
        says=alex.item(JOINT_ROW).item.says,
        parts=[
            Part("Assets:Alex:Checking", Decimal("-10.00"), "USD"),
            Part("Expenses:Gifts", None, "USD"),
        ],
    )
    note(ALEX, pile, rulings, clock)
    desk(ALEX, pile, rulings, clock).undo(split.id)
    note(BLAIR, pile, rulings, clock)

    # While a part of it was on Alex's own account, it was not Blair's.
    assert sets_told(BLAIR, pile, rulings, clock) == [
        ("Alex", ("moved away",)),
        ("Alex", ("brought back",)),
        ("Blair", ("accepted", "note")),
    ]
    assert len(told(ALEX, pile, rulings, clock)) == 4


def test_a_move_away_that_sets_words_too_is_told_to_the_other_owner_as_that_alone(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    alex = desk(ALEX, pile, rulings, clock)
    alex.amend(
        JOINT_ROW,
        version=alex.version(JOINT_ROW),
        says=alex.item(JOINT_ROW).item.says,
        category="Assets:Alex:Checking",
        words={"note": "Zq set as it left"},
    )

    assert sets_told(BLAIR, pile, rulings, clock) == [("Alex", ("moved away",))]
    assert sets_told(ALEX, pile, rulings, clock) == [("Alex", ("category", "note"))]


def test_a_ruling_that_would_land_on_a_carried_account_leaves_the_row_where_it_was(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """Alex's own checking is carried on from the household's ledger, so the books never lay
    a row onto it: a move there, recorded round the desk, leaves the joint row on the joint
    account, as the books hold it, so the note Alex gives it next is Blair's to be told."""
    carried = frozenset({"Assets:Alex:Checking"})
    item = desk(ALEX, pile, rulings, clock).item(JOINT_ROW).item
    rulings.record(
        member_id=ALEX,
        scope=Scope.ROW,
        group=None,
        action=Action.ACCOUNT,
        account="Assets:Alex:Checking",
        note=None,
        rows={JOINT_ROW: None},
        says={JOINT_ROW: item.says},
        at=clock(),
    )
    alex = desk(ALEX, pile, rulings, clock, carried=carried)
    alex.amend(
        JOINT_ROW,
        version=alex.version(JOINT_ROW),
        says=item.says,
        words={"note": "Zq Alex's, on the joint account"},
    )

    told = desk(BLAIR, pile, rulings, clock, carried=carried).history(JOINT_ROW)
    assert [c.sets[-1] for c in told] == ["category", "note"]


def test_a_row_nobody_decided_is_where_its_proposal_is(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """A joint row the import proposed moving onto Alex's own checking is, undecided, where
    its proposal is, as the books hold it: on Alex's account, so a note Alex gives it there
    is not Blair's to be told."""
    proposed = [
        dataclasses.replace(i, proposed="Assets:Alex:Checking") if i.review_id == JOINT_ROW else i
        for i in pile
    ]
    alex = desk(ALEX, proposed, rulings, clock)
    alex.amend(
        JOINT_ROW,
        version=alex.version(JOINT_ROW),
        says=alex.item(JOINT_ROW).item.says,
        words={"note": "Zq Alex's, where it was proposed"},
    )

    assert sets_told(ALEX, proposed, rulings, clock) != []
    try:
        blairs = sets_told(BLAIR, proposed, rulings, clock)
    except Concealed:
        blairs = []
    assert blairs == []


def test_a_ruling_the_books_set_aside_does_not_stand(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """A category the books set aside, as one that would break a check: on record, not
    standing, whatever the rulings alone would make of it."""
    desk(BLAIR, pile, rulings, clock).set_account(JOINT_ROW, "Expenses:Shopping")
    laid = desk(BLAIR, pile, rulings, clock).item(JOINT_ROW).decision
    books = {JOINT_ROW: laid.set_aside("Zq that would break a check")}
    # Books laid before the ruling are not books that set it aside.
    assert [
        c.standing for c in desk(ALEX, pile, rulings, clock, decided={}).history(JOINT_ROW)
    ] == [True]

    for member in (ALEX, BLAIR):
        shown = desk(member, pile, rulings, clock, decided=books).history(JOINT_ROW)
        assert [(c.sets, c.standing) for c in shown] == [(("category",), False)]


def test_a_ruling_its_author_could_not_make_is_told_to_nobody(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """Moved onto Alex's own checking, the row is Alex's alone: a ruling Blair recorded on it
    round the desk decided nothing, and nobody is told Blair made it."""
    desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, "Assets:Alex:Checking")
    item = desk(ALEX, pile, rulings, clock).item(JOINT_ROW).item
    rulings.record(
        member_id=BLAIR,
        scope=Scope.ROW,
        group=None,
        action=Action.ACCOUNT,
        account="Expenses:Shopping",
        note=None,
        rows={JOINT_ROW: None},
        says={JOINT_ROW: item.says},
        at=clock(),
    )

    for member in (ALEX, BLAIR):
        assert all(by != "Blair" for by, _ in sets_told(member, pile, rulings, clock))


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


def kind(sets: tuple[str, ...]) -> str:
    alone: dict[tuple[str, ...], str] = {("moved away",): "away", ("brought back",): "back"}
    return alone.get(sets, "whole")


# Any sequence of rulings two owners may make on their joint row.
ACTS = st.lists(
    st.tuples(
        st.sampled_from([ALEX, BLAIR]),
        st.sampled_from(
            ["shopping", "gifts", "own", "own_noted", "note", "undo", "put_back", "split"]
        ),
    ),
    max_size=8,
)


def fresh_rulings(tmp: Path) -> tuple[sqlite3.Connection, RulingStore]:
    conn = db.connect(Path(":memory:"))
    db.migrate(conn)
    for member_id, name in ((ALEX, "alex"), (BLAIR, "blair")):
        conn.execute(
            "INSERT INTO members (id, username, display_name, password_hash, is_admin,"
            " must_change_password, created_at) VALUES (?, ?, ?, 'x', 0, 0, '2026-01-01')",
            (member_id, name, name.title()),
        )
    return conn, RulingStore(conn)


OWN = {ALEX: "Assets:Alex:Checking", BLAIR: "Liabilities:Blair:Card"}


def holders(pile: list[PileItem], rulings: RulingStore) -> set[MemberId]:
    """Who owns every account the row is on as the books decide it now: the oracle, read
    from the books' own `resolve`, never from the history under test."""
    (item,) = [i for i in pile if i.review_id == JOINT_ROW]
    decision = resolve(pile, ACCOUNTS, rulings, owners_only, owners_of_all)[JOINT_ROW]
    other = posted(decision) or ([item.proposed] if item.proposed else [])
    accounts = [item.account, *(a for a in other if a.split(":")[0] in HELD)]
    by_name = {a.ledger_account: a.owners for a in ACCOUNTS}
    return {m for m in (ALEX, BLAIR) if all(m in by_name[a] for a in accounts)}


def act(
    member: MemberId, what: str, pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    shown = desk(member, pile, rulings, clock)
    item = shown.item(JOINT_ROW).item
    version = shown.version(JOINT_ROW)
    if what == "shopping":
        shown.set_account(JOINT_ROW, "Expenses:Shopping")
    elif what == "gifts":
        shown.set_account(JOINT_ROW, "Expenses:Gifts")
    elif what == "own":
        shown.set_account(JOINT_ROW, OWN[member])
    elif what == "own_noted":
        shown.amend(
            JOINT_ROW,
            version=version,
            says=item.says,
            category=OWN[member],
            words={"note": "Zq moved with a note"},
        )
    elif what == "note":
        shown.amend(JOINT_ROW, version=version, says=item.says, words={"note": "Zq a note"})
    elif what == "put_back":
        shown.put_back(JOINT_ROW, version=version, says=item.says)
    elif what == "split":
        shown.amend(
            JOINT_ROW,
            version=version,
            says=item.says,
            parts=[
                Part(OWN[member], Decimal("-10.00"), "USD"),
                Part("Expenses:Gifts", None, "USD"),
            ],
        )
    elif what == "undo":
        mine = [c for c in shown.history(JOINT_ROW) if c.mine and c.standing]
        if mine:
            shown.undo(mine[-1].ruling_id)


@settings(
    max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(acts=ACTS)
def test_each_owner_is_told_exactly_what_was_made_while_the_row_was_theirs_before_or_after(
    pile: list[PileItem], tmp_path: Path, acts: list[tuple[MemberId, str]]
) -> None:
    conn, rulings = fresh_rulings(tmp_path)
    clock = FakeClock(datetime(2026, 2, 1, 9, 0, tzinfo=UTC))
    expected: dict[MemberId, list[tuple[int, str]]] = {ALEX: [], BLAIR: []}
    try:
        for member, what in acts:
            before, newest = holders(pile, rulings), rulings.newest()
            try:
                act(member, what, pile, rulings, clock)
            except Exception:  # A refusal, whichever it is, records nothing.
                assert rulings.newest() == newest
                continue
            after = holders(pile, rulings)
            for made in range(newest + 1, rulings.newest() + 1):
                for viewer in before | after:
                    # Whole while the row was theirs throughout; else only that it took the row
                    # out of their accounts, or brought it back into them.
                    told = (
                        "whole"
                        if viewer in before & after
                        else "away"
                        if viewer in before
                        else "back"
                    )
                    expected[viewer].append((made, told))
        for viewer in (ALEX, BLAIR):
            if viewer not in holders(pile, rulings) and not expected[viewer]:
                continue
            try:
                shown = desk(viewer, pile, rulings, clock).history(JOINT_ROW)
            except Concealed:
                shown = []
            assert [(c.ruling_id, kind(c.sets)) for c in shown] == expected[viewer]
    finally:
        conn.close()


def told_version(
    viewer: MemberId, pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> int | None:
    """The version the viewer is told of the joint row, as the editor tells it: only to one who
    may change the row now (``native.editing._bank_entry``)."""
    try:
        shown = desk(viewer, pile, rulings, clock)
        return shown.version(JOINT_ROW) if shown.may_change(JOINT_ROW) else None
    except Concealed:
        return None


def test_a_change_made_while_the_row_was_anothers_moves_no_version_its_other_owner_is_told(
    pile: list[PileItem], rulings: RulingStore, clock: FakeClock
) -> None:
    """Alex moves the joint row wholly onto Alex's own checking, then gives it a note there:
    Blair's history rightly tells Blair nothing of the note, so nor may the version Blair is
    told, by which Blair could count each time Alex acts on it."""
    desk(ALEX, pile, rulings, clock).set_account(JOINT_ROW, "Assets:Alex:Checking")
    history = told(BLAIR, pile, rulings, clock)
    version = told_version(BLAIR, pile, rulings, clock)
    kept = desk(BLAIR, pile, rulings, clock).version(JOINT_ROW)
    alex = desk(ALEX, pile, rulings, clock)
    alex.amend(
        JOINT_ROW,
        version=alex.version(JOINT_ROW),
        says=alex.item(JOINT_ROW).item.says,
        words={"note": "Zq private"},
    )

    assert told(BLAIR, pile, rulings, clock) == history
    assert told_version(BLAIR, pile, rulings, clock) == version
    assert version is None, "a row Blair may not change is told Blair no version"
    assert desk(BLAIR, pile, rulings, clock).version(JOINT_ROW) == kept, "nor does its own move"


@settings(
    max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(acts=ACTS)
def test_a_version_an_owner_is_told_moves_only_at_a_ruling_their_history_tells_them(
    pile: list[PileItem], tmp_path: Path, acts: list[tuple[MemberId, str]]
) -> None:
    """For any rulings the two owners make, the version each is told is none, or a ruling
    their own history tells them: so it never moves at one it does not."""
    conn, rulings = fresh_rulings(tmp_path)
    clock = FakeClock(datetime(2026, 2, 1, 9, 0, tzinfo=UTC))
    try:
        for member, what in acts:
            try:
                act(member, what, pile, rulings, clock)
            except Exception:  # noqa: S112 - a refusal records nothing, and is no step
                continue
            for viewer in (ALEX, BLAIR):
                try:
                    seen = desk(viewer, pile, rulings, clock)
                    shown = {c.ruling_id for c in seen.history(JOINT_ROW)}
                    versions = [seen.version(JOINT_ROW), told_version(viewer, pile, rulings, clock)]
                except Concealed:
                    continue
                for version in versions:
                    assert version in shown | {0, None}, (viewer, version, shown)
    finally:
        conn.close()
