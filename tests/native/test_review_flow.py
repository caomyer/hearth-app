"""The Review flow's engine, as the app asks it: one queue with "Where did it go?" in it, its
orders and a merchant's scope, a merchant's history from the books, the entry as the books
hold it, a sitting's decisions, and leaving a joint row for its other owner. Every value is
invented; what each viewer may be told is crawled in ``test_doorway.py`` too."""

import json
from typing import Any

import pytest

from hearth.native.bridge import Acted, Bridge
from hearth.native.common import Decided
from hearth.native.doorway import SCREENS
from hearth.plaid.export import export
from hearth.plaid.feed import Feed
from hearth.sharing import DEFAULT_SHARED
from tests import household
from tests.conftest import World, password_of
from tests.native.leaving import (
    JOINT_PAYEE,
    JOINT_ROW,
    LEAVE_NOTE,
    REVIEWERS,
    SAID,
    add_joint_row,
    leave_it,
)
from tests.native.test_doorway import NARROWED, narrowings
from tests.native.test_review import KITE_ROWS, bridge, ready, rows_of
from tests.test_privacy_boundary import SCENARIOS, everything_seen
from tests.test_review_web import KITES, add_rows

REVIEW_SCREENS = frozenset({"review", "review_row", "review_sitting", "where"})


@pytest.fixture
def joint(world: World) -> World:
    add_joint_row(world)
    return world


# One queue


def test_one_queue_takes_in_where_did_it_go_and_counts_it_in_its_progress(
    world: World,
) -> None:
    add_rows(world, *KITE_ROWS)
    casey = bridge(world, "casey")
    apart = ready(casey.answer("review"))
    one = ready(casey.answer("review", {"elsewhere": True}))

    assert "casey-where-1" not in rows_of(apart)
    assert one["elsewhere"]["rows"] == 0
    assert one["remaining"]["rows"] == apart["remaining"]["rows"] + apart["elsewhere"]["rows"]
    assert one["progress"] == {"of": 6, "reviewed": 1}
    # What is left of it is what waits, as the sidebar and the queue's foot count it.
    assert one["progress"]["of"] - one["progress"]["reviewed"] == one["remaining"]["rows"]
    where_row = rows_of(one)["casey-where-1"]
    assert where_row["elsewhere"] is True
    (group,) = [g for g in one["groups"] if g["where"] is not None]
    assert where_row["group"] == group["name"] == group["where"]["key"]
    assert group["one_decision"] is False
    assert group["rows"] == ["casey-where-1"]


@pytest.mark.parametrize("order", ["oldest", "sure", "size", "confidence", "amount", "date"])
def test_every_order_holds_every_row_once(world: World, order: str) -> None:
    add_rows(world, *KITE_ROWS)
    answer = ready(bridge(world, "casey").answer("review", {"order": order, "elsewhere": True}))
    ids = [r["id"] for r in answer["rows"]]
    assert sorted(ids) == sorted({*ids})
    assert len(ids) == answer["remaining"]["rows"]


def test_most_sure_first_is_least_sure_first_turned_round(world: World) -> None:
    add_rows(world, *KITE_ROWS)
    casey = bridge(world, "casey")
    least = [r["reason"] for r in ready(casey.answer("review", {"order": "confidence"}))["rows"]]
    most = [r["reason"] for r in ready(casey.answer("review", {"order": "sure"}))["rows"]]
    assert most[0] == least[-1]
    assert most[-1] == least[0]


def test_a_queue_scoped_to_a_merchant_holds_its_rows_alone(world: World) -> None:
    add_rows(world, *KITE_ROWS)
    casey = bridge(world, "casey")
    # Every row add_rows writes is "Payee Shrike <id>": one merchant, by hearth.merchants.
    scoped = ready(casey.answer("review", {"merchant_of": "casey-kite-2"}))
    # "Payee Shrike Pending" is another merchant: "pending" holds no digit, so it is kept.
    assert {r["id"] for r in scoped["rows"]} == {"casey-kite-1", "casey-kite-2", "casey-kite-3"}
    assert scoped["filtered"] is True
    assert casey.answer("review", {"merchant_of": "avery-moved-1"}) == {"state": "missing"}


# A merchant's history


def test_a_merchants_history_is_what_its_journal_ask_lists(world: World) -> None:
    add_rows(world, *KITE_ROWS)
    casey = bridge(world, "casey")
    casey.act("accept", {"row": "casey-kite-1", "shown": KITES})
    world.recompute()
    before = ready(casey.answer("review_row", {"id": "casey-kite-2"}))["before"]

    assert before["rows"][0]["by"] in {"you", "waiting"}
    assert any(r["by"] == "you" and r["booked"] == "Kites" for r in before["rows"])
    assert "casey-kite-2" not in json.dumps(before["rows"])
    # Counting only the one decided, beside the rows still waiting.
    assert before["said"] == "Decided once, as Kites"
    assert before["ways"] == [{"name": KITES, "label": "Kites"}]
    listed = ready(casey.answer("transactions", before["all"]))
    assert listed["total"] == before["count"]
    assert {e["payee"] for e in listed["entries"]} <= {
        f"Payee Shrike {i}" for i in ("casey-kite-1", "casey-kite-2", "casey-kite-3", "casey-row-1")
    }


def test_a_merchants_history_is_asked_only_of_ones_own_row(world: World) -> None:
    for username in ("avery", "blake"):
        door = bridge(world, username)
        assert door.answer("transactions", {"merchant_of": "casey-row-1"}) == {"state": "missing"}


def test_the_entry_is_the_books_files_own_lines_without_hearths_ids(joint: World) -> None:
    """Every line told is a line the books file holds for the entry, by the same printer;
    the lines left out are hearth's own ids alone."""
    books = joint.settings.books_file.read_text()
    held = books[books.index(f'"{JOINT_PAYEE}"') - 13 :].split("\n\n")[0].splitlines()
    for username in REVIEWERS:
        entry = ready(bridge(joint, username).answer("review_row", {"id": JOINT_ROW}))["entry"]
        assert entry is not None
        lines = entry.rstrip("\n").splitlines()
        assert lines[0] == held[0]
        assert JOINT_PAYEE in lines[0]
        assert set(lines) <= set(held)
        left_out = [line.split(":")[0].strip() for line in held if line not in lines]
        assert left_out
        assert set(left_out) <= {"review-id", "review-group", "model-confidence", "source"}


# Leaving a joint row for its other owner


def test_a_row_left_for_the_other_owner_comes_first_for_them_and_last_for_its_author(
    joint: World,
) -> None:
    add_rows(joint, ("avery-row-9", "Kites", "-1.00", KITES))
    avery = ready(bridge(joint, "avery").answer("review", {"elsewhere": True}))
    assert rows_of(avery)[JOINT_ROW]["may"]["leave"] is True
    leave_it(joint)

    blake = ready(bridge(joint, "blake").answer("review", {"elsewhere": True}))
    first = blake["rows"][0]
    assert first["id"] == JOINT_ROW
    assert first["left"] == {
        "leave": first["left"]["leave"],
        "by": "Avery",
        "for": ["you"],
        "at": first["left"]["at"],
        "note": LEAVE_NOTE,
        "undoable": False,
    }
    assert blake["left"] == {
        "for_you": 1,
        "by_you": 0,
        "said": "Avery left one transaction for you.",
    }
    avery = ready(bridge(joint, "avery").answer("review", {"elsewhere": True}))
    assert avery["rows"][-1]["id"] == JOINT_ROW
    assert avery["rows"][-1]["left"]["for"] == ["Blake"]
    assert avery["left"]["said"] == "You left one transaction for Blake."
    row = ready(bridge(joint, "blake").answer("review_row", {"id": JOINT_ROW}))
    assert row["row"]["left"]["note"] == LEAVE_NOTE


def test_a_row_only_one_member_reviews_says_it_cannot_be_left(world: World) -> None:
    add_rows(world, *KITE_ROWS)
    casey = bridge(world, "casey")
    assert not any(r["may"]["leave"] for r in ready(casey.answer("review"))["rows"])
    row = ready(casey.answer("review_row", {"id": "casey-kite-2"}))["row"]
    assert row["may"]["leave"] is False
    done = casey.act("leave", {"row": "casey-kite-2", "says": row["says"]})
    assert isinstance(done, Decided)
    assert done.outcome is Acted.NOT_SHARED


def test_a_leave_is_taken_back_by_its_author_alone(joint: World) -> None:
    leave = leave_it(joint)
    assert bridge(joint, "blake").act("undo_leave", {"leave": leave}) is Acted.MISSING
    done = bridge(joint, "avery").act("undo_leave", {"leave": leave})
    assert isinstance(done, Decided)
    assert done.outcome is Acted.UNDONE
    blake = ready(bridge(joint, "blake").answer("review"))
    assert rows_of(blake)[JOINT_ROW]["left"] is None


def test_a_leave_is_a_step_of_its_authors_sitting(joint: World) -> None:
    avery = bridge(joint, "avery")
    starts = ready(avery.answer("review_sitting"))["starts"]
    leave_it(joint)
    steps = ready(avery.answer("review_sitting", starts))["steps"]
    assert [(s["leave"], s["said"], s["undoable"]) for s in steps] == [
        (steps[0]["leave"], f"Left {JOINT_PAYEE} for Blake", True)
    ]
    assert ready(bridge(joint, "blake").answer("review_sitting", starts))["steps"] == []


def test_a_leaves_note_reaches_neither_the_books_nor_an_export(joint: World) -> None:
    leave_it(joint)
    joint.recompute()
    assert LEAVE_NOTE not in joint.settings.books_file.read_text()
    conn = joint.connect()
    try:
        with Feed.open(joint.settings.feed_database) as feed:
            for username in household.USERNAMES:
                document = export(conn, feed, joint.member_ids[username], now=joint.clock())
                assert LEAVE_NOTE not in json.dumps(document)
    finally:
        conn.close()


def answers(door: Bridge, world: World) -> dict[str, str]:
    """Every answer the viewer can be given, by what was asked, each written as it crosses."""
    asked: list[tuple[str, dict[str, object]]] = [
        (ask, {}) for ask in SCREENS if ask not in NARROWED
    ]
    asked += [*narrowings(world), ("review_row", {"id": JOINT_ROW}), ("review_sitting", {})]
    return {
        f"{ask} {json.dumps(given, sort_keys=True)}": json.dumps(door.answer(ask, given))
        for ask, given in asked
    }


PAGES_UNDER = ("defaults", "everyone shares everything", "everyone shares nothing")
"""The scenarios every web page is compared under too. No page reads a leave at all, which
`test_architecture.py` holds (only the review desk asks for one), so a page could differ only
through something every scenario shares: the three ends of sharing cover it, and keep CI's
jobs in time; every doorway answer is compared under every scenario."""


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_a_leave_changes_no_figure_anywhere_and_nothing_for_anyone_else(
    joint: World, scenario: str
) -> None:
    """Every doorway answer outside the review screens, and every web page, is the same byte
    for byte with a leave on record and without, for everyone; the review screens too, for
    whoever does not review the row. Web pages under `PAGES_UNDER`."""
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        joint.choose(username, shared)
    doors = {}
    for username in household.USERNAMES:
        doors[username] = Bridge(joint.settings, joint.bookkeeper, joint.clock, worker=None)
        doors[username].sign_in(username, password_of(username))
    web = scenario in PAGES_UNDER
    clients = {u: joint.signed_in(u) for u in household.USERNAMES} if web else {}
    before = {u: answers(doors[u], joint) for u in household.USERNAMES}
    pages = {u: everything_seen(joint, c).text for u, c in clients.items()}

    # Through a bridge signed in already: signing in is itself on record, a leave is not.
    leave_it(joint, door=doors["avery"])

    for username in household.USERNAMES:
        after = answers(doors[username], joint)
        changed = [k for k in after if after[k] != before[username][k]]
        if username in REVIEWERS:
            changed = [k for k in changed if k.split(" ")[0] not in REVIEW_SCREENS]
        assert changed == [], (username, changed)
        assert LEAVE_NOTE not in json.dumps(
            {k: v for k, v in after.items() if k.split(" ")[0] not in REVIEW_SCREENS}
        )
        if web:
            assert everything_seen(joint, clients[username]).text == pages[username], username


def test_a_leave_on_record_answers_every_screen_as_the_app_decodes_it(joint: World) -> None:
    leave_it(joint, by="blake")
    found: Any = ready(bridge(joint, "avery").answer("review_row", {"id": JOINT_ROW}))
    assert found["row"]["left"]["by"] == "Blake"
    assert found["row"]["left"]["undoable"] is False
    assert found["row"]["says"] == SAID


def test_a_joint_rows_history_holds_nothing_of_one_owners_own_accounts(joint: World) -> None:
    """Avery booked the same merchant on Avery's own account: the joint row's suggestions
    may not learn from it, so its history neither shows nor counts it, to either owner."""
    text = joint.ledger.read_text()
    joint.ledger.write_text(
        text + f'\n2026-10-03 * "{JOINT_PAYEE}" ""\n  Assets:Zq:AverySolo  -5.00 USD\n'
        "  Expenses:Jointery\n"
    )
    joint.recompute()
    for username in REVIEWERS:
        before = ready(bridge(joint, username).answer("review_row", {"id": JOINT_ROW}))["before"]
        assert before["count"] == 1, username
        assert before["rows"] == []
        assert before["said"] == "New merchant"
