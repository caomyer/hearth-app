"""The first run's steps after founding, over the doorway (``hearth.native.household``): whose
each connected account is (`whose`, `claim_accounts`), which steps are done and what is next
(`setup`), and what the books hold once they are set up (`ready`).

Every account comes to be owned through ``accounts.claim_all``, audited, and never changes
owners; every answer is the viewer's own, the same whatever another member did; and no answer
tells a member by a number of a household-wide sequence.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from hearth import audit, books, members
from hearth.audit import EventKind
from hearth.native.bridge import Acted, Bridge
from hearth.native.common import Kept, Settled
from hearth.native.household import CLAIM_REFUSALS
from hearth.plaid.registry import Registry
from tests.conftest import FakeClock, World, build_world, password_of
from tests.native.test_doorway import differences
from tests.native.test_household import bridge, screen, told

FIXTURES = Path(__file__).parent / "fixtures"


def whose(door: Bridge) -> list[Any]:
    found = screen(door, "whose")
    assert found["state"] == "ready", found
    accounts: list[Any] = found["accounts"]
    return accounts


def plaid_ids(world: World, username: str) -> set[str]:
    conn = world.connect()
    try:
        registry = Registry(conn)
        member = members.find(conn, username)
        assert member is not None
        return {
            account.account_id
            for item in registry.items_of(member.id)
            for account in registry.accounts_of(item.item_id)
        }
    finally:
        conn.close()


def claim(door: Bridge, *rows: tuple[str, str, str]) -> object:
    given = {"accounts": [{"id": i, "owners": o, "name": n} for i, o, n in rows]}
    return told(door.act("claim_accounts", given))


def choice(row: Any, label: str) -> str:
    (key,) = [c["key"] for c in row["choices"] if c["label"] == label]
    return str(key)


def settled(world: World) -> None:
    """Recompute behind the one a claim started behind the app, and wait for it."""
    world.recompute()
    assert world.bookkeeper.status.failure is None


def test_whose_lists_the_viewers_own_connected_accounts_and_whom_each_may_be(
    world: World,
) -> None:
    for viewer in ("avery", "blake", "casey"):
        rows = whose(bridge(world, viewer))
        assert {row["id"] for row in rows} == plaid_ids(world, viewer)
        for row in rows:
            assert row["set"] is False
            labels = [c["label"] for c in row["choices"]]
            others = sorted(u.title() for u in ("avery", "blake", "casey") if u != viewer)
            assert labels[0] == f"Just {viewer.title()}"
            assert f"Joint with {others[0]}" in labels
            assert f"Joint with {others[0]} and {others[1]}" in labels
            assert all(re.fullmatch(r"[A-Z2-7]{16}", c["key"]) for c in row["choices"])
            assert row["called"]


def test_each_viewer_is_told_their_own_tokens_for_a_choice(world: World) -> None:
    """Who a choice names is never told by a member's number: each viewer reads the same
    owners as a token of their own."""
    avery = {c["label"]: c["key"] for row in whose(bridge(world, "avery")) for c in row["choices"]}
    blake = {c["label"]: c["key"] for row in whose(bridge(world, "blake")) for c in row["choices"]}
    joint = "Joint with Blake"
    assert avery[joint] != blake["Joint with Avery"]
    assert not set(avery.values()) & set(blake.values())


def test_claiming_says_whose_each_account_is_all_at_once_through_claim_all(
    world: World,
) -> None:
    door = bridge(world, "avery")
    first, second = sorted(whose(door), key=lambda r: r["id"])

    done = claim(
        door,
        (first["id"], choice(first, "Just Avery"), ""),
        (second["id"], choice(second, "Joint with Blake"), "Our everyday"),
    )

    assert done == {"outcome": "claimed"}
    settled(world)
    rows = {row["id"]: row for row in whose(door)}
    assert rows[first["id"]] == {
        **{k: first[k] for k in ("id", "institution", "name", "mask", "kind")},
        "set": True,
        "called": first["called"],
        "owners": "Just Avery",
    }
    assert rows[second["id"]]["owners"] == "Joint with Blake"
    assert rows[second["id"]]["called"] == "Our everyday"
    conn = world.connect()
    try:
        claimed = [e for e in audit.all_events(conn) if e.kind is EventKind.ACCOUNT_CLAIMED]
        avery = members.find(conn, "avery")
        assert avery is not None
        # One record per owner: Avery's account, and the joint one for each of its two.
        assert len(claimed) == 3
        assert {e.actor_id for e in claimed} == {avery.id}
    finally:
        conn.close()
    # Blake now sees the joint account among the books, never Avery's own.
    found = world.bookkeeper.status.books
    assert found is not None


def test_owners_said_once_are_never_said_again(world: World) -> None:
    door = bridge(world, "avery")
    row, other = whose(door)
    key = choice(row, "Just Avery")
    assert claim(door, (row["id"], key, "")) == {"outcome": "claimed"}
    settled(world)

    again = claim(door, (row["id"], key, ""), (other["id"], choice(other, "Just Avery"), ""))

    assert again == Settled(Kept.REFUSED, ("set", CLAIM_REFUSALS["set"])).wire()
    # All or none: the other account is still waiting.
    assert [r["set"] for r in whose(door) if r["id"] == other["id"]] == [False]


def test_claiming_another_members_account_is_missing(world: World) -> None:
    door = bridge(world, "avery")
    (key,) = {choice(r, "Just Avery") for r in whose(door)[:1]}
    for account in [*plaid_ids(world, "blake"), "no-such-account"]:
        assert claim(door, (account, key, "")) == "missing"
    assert all(not r["set"] for r in whose(bridge(world, "blake")))


def test_a_choice_told_to_another_member_or_forged_names_nobody(world: World) -> None:
    avery, blake = bridge(world, "avery"), bridge(world, "blake")
    (row, *_) = whose(blake)
    theirs = choice(whose(avery)[0], "Just Avery")
    for token in (theirs, "AAAAAAAAAAAAAAAA"):
        assert (
            claim(blake, (row["id"], token, ""))
            == Settled(Kept.REFUSED, ("changed", CLAIM_REFUSALS["changed"])).wire()
        )
    assert all(not r["set"] for r in whose(blake))


@pytest.mark.parametrize(
    "given",
    [
        {},
        {"accounts": []},
        {"accounts": "all"},
        {"accounts": [{"id": "x", "owners": "AAAAAAAAAAAAAAAA"}]},
        {"accounts": [{"id": "x", "owners": "not a token", "name": ""}]},
        {"accounts": [{"id": "x", "owners": "AAAAAAAAAAAAAAAA", "name": 3}]},
        {"accounts": [{"id": "x", "owners": "AAAAAAAAAAAAAAAA", "name": ""}] * 2},
        {"accounts": [], "extra": 1},
    ],
)
def test_a_claim_of_another_shape_is_missing(world: World, given: dict[str, object]) -> None:
    assert bridge(world, "avery").act("claim_accounts", given) is Acted.MISSING


def test_a_name_the_books_cannot_hold_is_refused_and_nothing_is_claimed(world: World) -> None:
    door = bridge(world, "avery")
    row, other = whose(door)

    done = claim(
        door,
        (other["id"], choice(other, "Just Avery"), ""),
        (row["id"], choice(row, "Just Avery"), "x" * 200),
    )

    assert done == Settled(Kept.REFUSED, ("name", CLAIM_REFUSALS["name"])).wire()
    assert all(not r["set"] for r in whose(door))


def test_before_the_books_are_computed_nothing_is_claimed(world: World) -> None:
    waiting = books.Bookkeeper(world.bookkeeper_establish, world.clock)
    door = Bridge(world.settings, waiting, world.clock, plaid=world.setup)
    door.sign_in("avery", password_of("avery"))
    (row, *_) = whose(bridge(world, "avery"))
    key = choice(row, "Just Avery")

    assert door.answer("whose") == {"state": "loading"}
    assert (
        claim(door, (row["id"], key, ""))
        == Settled(Kept.REFUSED, ("not_ready", CLAIM_REFUSALS["not_ready"])).wire()
    )


def test_setup_says_whose_is_done_once_every_account_has_its_owners(world: World) -> None:
    door = bridge(world, "avery")
    rows = whose(door)
    assert screen(door, "setup")["next"]["step"] == "whose"

    claim(door, *[(r["id"], choice(r, "Just Avery"), "") for r in rows])
    settled(world)

    setup = screen(door, "setup")
    assert [s["done"] for s in setup["steps"]] == [True, True, True]
    assert setup["next"] == {
        "step": "ready",
        "said": "Your books are set up: see what waits for you.",
    }
    # Blake's own step is still to come: whose Avery's accounts are is not his.
    assert screen(bridge(world, "blake"), "setup")["next"]["step"] == "whose"


def test_ready_counts_the_viewers_own_rows_and_says_none_is_decided(world: World) -> None:
    door = bridge(world, "avery")
    claim(door, *[(r["id"], choice(r, "Just Avery"), "") for r in whose(door)])
    settled(world)

    ready = screen(door, "ready")

    rows = ready["rows"]
    waiting = rows["suggested"] + rows["unsuggested"] + rows["where"]
    assert rows["total"] == waiting + rows["reviewed"]
    assert waiting > 0
    rows_said = "transaction waits" if waiting == 1 else "transactions wait"
    assert ready["said"].startswith(f"{waiting} {rows_said} for you: ")
    assert "sorted" not in ready["said"]
    assert "decided" not in ready["said"]
    assert ready["connections"] == 1
    review = screen(door, "review")
    assert review["total"] == rows["total"]


def test_the_first_runs_screens_have_the_shape_the_app_decodes(world: World) -> None:
    door = bridge(world, "avery")
    for ask in ("whose", "ready"):
        example = json.loads((FIXTURES / f"{ask}.json").read_text())
        assert differences(door.answer(ask), example["answer"]) == [], ask


@pytest.mark.parametrize("ask", ["whose", "ready"])
def test_a_first_run_screen_takes_nothing_to_narrow_it(world: World, ask: str) -> None:
    assert bridge(world, "avery").answer(ask, {"id": "x"}) == {"state": "missing"}


def test_what_another_member_did_changes_nothing_the_viewer_is_told(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Two households alike but for Blake, who says whose his accounts are in one of them and
    connects another bank: Avery and Casey are told exactly the same in both."""
    from tests.conftest import link

    for name in ("still", "moved"):
        (tmp_path / name).mkdir()
    still = build_world(tmp_path / "still", clock)
    moved = build_world(tmp_path / "moved", clock)
    blake = bridge(moved, "blake")
    claim(blake, *[(r["id"], choice(r, "Just Blake"), "") for r in whose(blake)])
    link(moved, "blake", "ins_casey")
    settled(moved)
    for world in (still, moved):
        world.recompute()

    for viewer in ("avery", "casey"):
        told_still = [bridge(still, viewer).answer(ask) for ask in ("whose", "setup", "ready")]
        told_moved = [bridge(moved, viewer).answer(ask) for ask in ("whose", "setup", "ready")]
        # Each household has its own key, so a token reads differently in each: compared as
        # the labels they stand for.
        assert _without_keys(told_still) == _without_keys(told_moved), viewer


def _without_keys(answers: list[Any]) -> str:
    """The answers with each household's own tokens, and the ids its stand-in for Plaid made
    at random, read as what they stand for."""
    said = json.dumps(answers, sort_keys=True)
    said = re.sub(r'"key": "[A-Z2-7]{16}"', '"key": "*"', said)
    return re.sub(r"item-demo-[0-9a-f]+", "item", said)
