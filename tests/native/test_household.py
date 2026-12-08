"""The household itself over the doorway: where a first run stands (`setup`), the Plaid accounts
a member may connect through (`plaid`), and the two acts beside founding, adding a member and
saving a Plaid account's keys (``hearth.native.household``).

Each act is the one the web pages take, through the same call: a member added here is one
``/admin/members`` would add, keys saved here are the ones ``/connect/credentials`` saves, and
each side sees what the other wrote. What the viewer may not do is `missing`.
"""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from hearth import audit, auth, books, members, passwords
from hearth.audit import EventKind
from hearth.native.bridge import SIGNED_OUT, Acted, Bridge, Outcome
from hearth.native.common import Kept, Settled
from hearth.native.household import ADDED_SAID
from hearth.plaid.client import Environment
from hearth.plaid.credentials import HOUSEHOLD, CredentialStore, personal
from hearth.vault.secret import Secret
from tests import household
from tests.conftest import FakeClock, World, build_world, link, password_of
from tests.native.test_doorway import differences
from tests.plaid.linking import add_dana, form

FIXTURES = Path(__file__).parent / "fixtures"

KEYS = {"client_id": "invented-client-id", "secret": "invented-secret-value"}


def bridge(world: World, username: str | None = None) -> Bridge:
    door = Bridge(world.settings, world.bookkeeper, world.clock, plaid=world.setup)
    if username is not None:
        assert door.sign_in(username, password_of(username)) is Outcome.SIGNED_IN
    return door


def screen(door: Bridge, ask: str) -> Any:
    """An answer, read as the app reads it, whatever its shape."""
    return door.answer(ask)


def told(done: object) -> object:
    return done.value if isinstance(done, Acted) else done.wire()  # type: ignore[attr-defined]


def usernames(world: World) -> list[str]:
    conn = world.connect()
    try:
        return sorted(m.username for m in members.all_members(conn))
    finally:
        conn.close()


def everything_on_disk(world: World) -> str:
    return "\n".join(
        path.read_bytes().decode("latin-1")
        for path in world.settings.data_dir.rglob("*")
        if path.is_file()
    )


# Adding a member.


def test_an_admin_adds_a_member_nobody_can_sign_in_as_yet(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    unspoken = "kkkk-mmmm-nnnn-pppp"
    monkeypatch.setattr(passwords, "temporary_password", lambda: unspoken)
    door = bridge(world, "avery")

    added = door.act("add_member", {"name": "Dana Moor", "username": "Dana"})

    assert added == Settled(Kept.ADDED, said=ADDED_SAID)
    conn = world.connect()
    try:
        dana = members.find(conn, "dana")
        events = audit.all_events(conn)
    finally:
        conn.close()
    assert dana is not None
    assert dana.display_name == "Dana Moor"
    assert not dana.is_admin
    assert dana.must_change_password
    assert (EventKind.MEMBER_CREATED, world.member_ids["avery"], dana.id) in [
        (e.kind, e.actor_id, e.subject_id) for e in events
    ]
    # Told to nobody: not in the reply, not in any screen, not anywhere on disk in the clear.
    replies = json.dumps([told(added), screen(door, "setup")])
    assert unspoken not in replies
    assert unspoken not in everything_on_disk(world)
    # And even with it, the app is never signed in as them: a one-time password is changed
    # first, which only a password an admin gives them in person makes possible.
    app = Bridge(world.settings, world.bookkeeper, world.clock)
    assert app.sign_in("dana", unspoken) is Outcome.MUST_CHANGE_PASSWORD
    assert app.answer("overview") == SIGNED_OUT
    assert app.sign_in("dana", "a guess at it, wrong") is Outcome.REJECTED


def test_the_member_added_is_one_to_own_an_account_with(world: World) -> None:
    door = bridge(world, "avery")
    door.act("add_member", {"name": "Dana Moor", "username": "dana"})
    world.recompute()

    setup = screen(door, "setup")
    assert {"name": "Dana Moor", "hue": setup["others"][-1]["hue"]} in setup["others"]
    kept = screen(door, "kept")
    assert kept["state"] == "ready"
    assert "Dana Moor" in json.dumps(kept)


@pytest.mark.parametrize("viewer", ["blake", "casey"])
def test_anyone_but_an_admin_is_told_adding_a_member_is_missing(world: World, viewer: str) -> None:
    before = usernames(world)

    done = bridge(world, viewer).act("add_member", {"name": "Dana Moor", "username": "dana"})

    assert done is Acted.MISSING
    assert usernames(world) == before


def test_signed_out_nobody_adds_anybody(world: World) -> None:
    before = usernames(world)

    assert bridge(world).act("add_member", {"name": "Dana", "username": "dana"}) is (
        Acted.SIGNED_OUT
    )
    assert usernames(world) == before


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ({"name": "Dana", "username": "d"}, "username"),
        ({"name": "Dana", "username": "dana moor"}, "username"),
        ({"name": "   ", "username": "dana"}, "name"),
        ({"name": "D" * 65, "username": "dana"}, "name"),
        ({"name": "Another Blake", "username": "Blake"}, "taken"),
    ],
)
def test_a_member_the_rules_refuse_is_not_added_and_why_is_said(
    world: World, given: dict[str, str], why: str
) -> None:
    before = usernames(world)

    done = bridge(world, "avery").act("add_member", given)

    assert isinstance(done, Settled)
    assert done.outcome is Kept.REFUSED
    assert done.refused is not None
    assert done.refused[0] == why
    assert usernames(world) == before


@pytest.mark.parametrize(
    "given",
    [
        {},
        {"name": "Dana"},
        {"username": "dana"},
        {"name": "Dana", "username": "dana", "admin": True},
        {"name": 1, "username": "dana"},
        {"name": "Dana", "username": ""},
        {"name": "D" * 201, "username": "dana"},
    ],
)
def test_an_add_given_what_it_does_not_take_is_missing(
    world: World, given: dict[str, object]
) -> None:
    before = usernames(world)

    assert bridge(world, "avery").act("add_member", given) is Acted.MISSING
    assert usernames(world) == before


# Saving a Plaid account's keys.


def stored(world: World, scope: str) -> bool:
    conn = world.connect()
    try:
        return CredentialStore(conn, None).get(scope) is not None
    finally:
        conn.close()


def dana_id(world: World) -> int:
    conn = world.connect()
    try:
        dana = members.find(conn, "dana")
        assert dana is not None
        return dana.id
    finally:
        conn.close()


def test_a_members_keys_are_sealed_never_told_back_and_ask_plaid_nothing(world: World) -> None:
    add_dana(world)

    def nobody(url: str, body: bytes) -> tuple[int, bytes]:
        raise AssertionError("saving keys asks Plaid nothing")

    door = Bridge(
        world.settings,
        world.bookkeeper,
        world.clock,
        plaid=replace(world.setup, transport=nobody),
    )
    assert door.sign_in("dana", password_of("dana")) is Outcome.SIGNED_IN
    assert screen(door, "setup")["keys"] is False

    saved = door.act("plaid_keys", {**KEYS, "environment": "production", "allowance": 5})

    assert saved == Settled(Kept.SAVED)
    found = screen(door, "plaid")
    assert found["using"] == "own"
    own = found["own"]
    assert own["environment"] == "production"
    assert (own["allowance"], own["remaining"], own["registered_by"]) == (5, 5, "Dana")
    assert screen(door, "setup")["keys"] is True
    shown = json.dumps([told(saved), found, screen(door, "setup"), door.answer("banks")])
    on_disk = everything_on_disk(world)
    for key in KEYS.values():
        assert key not in shown
        # Sealed under the vault's master key: never in the database in the clear.
        assert key not in on_disk
    assert stored(world, personal(dana_id(world)))  # type: ignore[arg-type]


def test_keys_the_app_saves_are_the_ones_the_pages_show_and_the_other_way_round(
    world: World,
) -> None:
    dana = add_dana(world)
    door = bridge(world, "dana")
    door.act("plaid_keys", {**KEYS, "environment": "demo", "allowance": 7, "used_elsewhere": 2})

    # Allowed 7, 2 used outside hearth, none here.
    assert "5 of 7 connections remaining" in dana.get("/connect").text

    avery = world.signed_in("avery")
    sent = {
        "client_id": "client-from-the-pages",
        "secret": "secret-from-the-pages",
        "environment": "demo",
        "item_limit": "10",
        "used_elsewhere": "3",
        "scope": "household",
    }
    assert avery.post("/connect/credentials", data=form(world, avery, **sent)).status_code == 303
    household = screen(door, "plaid")["household"]
    assert household["registered_by"] == "Avery"
    assert (household["allowance"], household["used_elsewhere"]) == (10, 3)


def test_the_households_keys_are_an_admins_to_save(world: World) -> None:
    for viewer in ("blake", "casey"):
        done = bridge(world, viewer).act(
            "plaid_keys", {**KEYS, "environment": "demo", "scope": "household"}
        )
        assert done is Acted.MISSING
        assert not stored(world, HOUSEHOLD)
        assert screen(bridge(world, viewer), "plaid")["may_set_household"] is False

    door = bridge(world, "avery")
    assert screen(door, "plaid")["may_set_household"] is True
    saved = door.act("plaid_keys", {**KEYS, "environment": "demo", "scope": "household"})

    assert saved == Settled(Kept.SAVED)
    assert stored(world, HOUSEHOLD)
    # Every member may choose it, so every member is told it is there, and by whom.
    for viewer in ("blake", "casey"):
        assert screen(bridge(world, viewer), "plaid")["household"]["registered_by"] == "Avery"


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ({"client_id": "   ", "secret": "s", "environment": "demo"}, "incomplete"),
        ({"client_id": "an id", "secret": "s", "environment": "demo"}, "malformed"),
        ({"client_id": "i" * 129, "secret": "s", "environment": "demo"}, "malformed"),
        ({"client_id": "id", "secret": "sécret", "environment": "demo"}, "malformed"),
        ({"client_id": "id", "secret": "s", "environment": "development"}, "not_understood"),
        (
            {"client_id": "id", "secret": "s", "environment": "demo", "allowance": 0},
            "not_understood",
        ),
        (
            {"client_id": "id", "secret": "s", "environment": "demo", "allowance": 1001},
            "not_understood",
        ),
    ],
)
def test_keys_refused_are_not_saved_and_why_is_said(
    world: World, given: dict[str, object], why: str
) -> None:
    add_dana(world)

    done = bridge(world, "dana").act("plaid_keys", given)

    assert isinstance(done, Settled)
    assert done.refused is not None
    assert done.refused[0] == why
    assert not stored(world, personal(dana_id(world)))  # type: ignore[arg-type]


def test_keys_of_an_account_with_connections_keep_its_client_id(world: World) -> None:
    done = bridge(world, "avery").act("plaid_keys", {**KEYS, "environment": "demo"})

    assert isinstance(done, Settled)
    assert done.refused is not None
    assert done.refused[0] == "in_use"
    conn = world.connect()
    try:
        assert CredentialStore(conn, None).get(personal(world.member_ids["avery"])) is not None
    finally:
        conn.close()


@pytest.mark.parametrize(
    "given",
    [
        {},
        {"client_id": "id", "secret": "s"},
        {"client_id": "id", "environment": "demo"},
        {**KEYS, "environment": "demo", "scope": "someone's"},
        {**KEYS, "environment": "demo", "item_limit": "10"},
        {**KEYS, "environment": "demo", "allowance": "10"},
        {**KEYS, "environment": 1},
        {"client_id": 1, "secret": "s", "environment": "demo"},
    ],
)
def test_keys_given_what_the_act_does_not_take_are_missing(
    world: World, given: dict[str, object]
) -> None:
    add_dana(world)

    assert bridge(world, "dana").act("plaid_keys", given) is Acted.MISSING
    assert not stored(world, personal(dana_id(world)))  # type: ignore[arg-type]


# Where a first run stands.


def test_setup_says_what_the_household_holds_for_the_viewer_alone(world: World) -> None:
    # Avery connects a second bank; nobody else's count moves.
    link(world, "avery", "ins_blake")

    for viewer, admin, connections in [
        ("avery", True, 2),
        ("blake", False, 1),
        ("casey", False, 1),
    ]:
        setup = screen(bridge(world, viewer), "setup")
        assert setup["state"] == "ready"
        assert setup["you"]["username"] == viewer
        assert setup["you"]["admin"] is admin
        assert sorted(o["name"] for o in setup["others"]) == sorted(
            u.title() for u in ("avery", "blake", "casey") if u != viewer
        )
        assert setup["keys"] is True
        assert setup["connections"] == connections
        assert setup["accounts"] == 2 * connections
        assert setup["ledger"] == {
            "imported": False,
            "inherited": True,
            "unclaimed": None,
        }
        assert setup["named"] == sum(1 for a in household.NAMED if viewer in a.owners)
        # Their connections reach accounts nobody has said whose they are yet.
        assert setup["steps"] == [
            {"step": "household", "done": True},
            {"step": "banks", "done": True},
            {"step": "whose", "done": False},
        ]
        assert setup["next"] == {
            "step": "whose",
            "said": f"Say whose each of your {setup['accounts'] - setup['confirmed']} new"
            " accounts is.",
        }


def test_setup_and_plaid_are_answered_before_the_books_are_computed(world: World) -> None:
    waiting = books.Bookkeeper(world.bookkeeper_establish, world.clock)
    door = Bridge(world.settings, waiting, world.clock, plaid=world.setup)
    door.sign_in("blake", password_of("blake"))

    assert screen(door, "setup")["state"] == "ready"
    assert screen(door, "plaid")["state"] == "ready"
    assert door.answer("overview") == {"state": "loading"}


@pytest.mark.parametrize("ask", ["setup", "plaid"])
def test_a_screen_of_the_household_takes_nothing_to_narrow_it(world: World, ask: str) -> None:
    assert bridge(world, "avery").answer(ask, {"id": "x"}) == {"state": "missing"}


@pytest.mark.parametrize("ask", ["setup", "plaid"])
def test_a_screen_of_the_household_has_the_shape_the_app_decodes(world: World, ask: str) -> None:
    example = json.loads((FIXTURES / f"{ask}.json").read_text())
    door = bridge(world, "avery")
    door.act("plaid_keys", {**KEYS, "environment": "demo", "scope": "household"})
    door.act("add_member", {"name": "Dana Moor", "username": "dana"})

    assert differences(door.answer(ask), example["answer"]) == []


def test_an_act_on_the_household_starts_no_recompute(world: World) -> None:
    before = books.standing(world.settings)
    door = bridge(world, "avery")
    door.act("add_member", {"name": "Dana Moor", "username": "dana"})
    door.act("plaid_keys", {**KEYS, "environment": "demo", "scope": "household"})

    assert world.bookkeeper.status.recomputing is False
    assert books.standing(world.settings) == before


def test_environments_are_those_this_engine_may_reach(world: World) -> None:
    offered = screen(bridge(world, "avery"), "plaid")["environments"]
    assert offered == [e.value for e in world.setup.environments]
    assert Environment.DEMO.value in offered
    plain = Bridge(world.settings, world.bookkeeper, world.clock)
    plain.sign_in("avery", password_of("avery"))
    assert screen(plain, "plaid")["environments"] == ["production", "sandbox"]


def test_what_the_screens_show_never_opens_the_vaults_keys(world: World) -> None:
    """Neither screen needs a key, so neither opens the Keychain: one that cannot be reached,
    as on a machine without one, still lets the app see where the first run stands."""

    def unreachable() -> object:
        raise AssertionError("a screen opened the vault's master keys")

    door = Bridge(
        world.settings,
        world.bookkeeper,
        world.clock,
        plaid=replace(world.setup, keys=unreachable),  # type: ignore[arg-type]
    )
    door.sign_in("avery", password_of("avery"))

    assert screen(door, "setup")["keys"] is True
    assert screen(door, "plaid")["own"]["environment"] == "demo"


def test_what_another_member_holds_changes_no_screen_of_the_household_the_viewer_is_told(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Two households alike but for what is Blake's own: another connection, another
    allowance on Blake's own Plaid account, Blake an admin, and a fourth member who can sign
    in in one and cannot in the other. Every other member's `setup` and `plaid` are the same,
    byte for byte."""
    (tmp_path / "plain").mkdir()
    (tmp_path / "other").mkdir()
    plain = build_world(tmp_path / "plain", clock)
    other = build_world(tmp_path / "other", FakeClock(clock()))
    for world, chosen in ((plain, None), (other, "dana's invented passphrase")):
        conn = world.connect()
        try:
            auth.create_member(
                conn,
                actor=None,
                username="dana",
                display_name="Dana",
                is_admin=False,
                password=chosen,
                now=world.clock(),
            )
        finally:
            conn.close()
    link(other, "blake", "ins_casey")
    with other.connector("blake") as connector:
        connector.save_credentials(
            household=False,
            client_id=Secret("client-blake"),
            secret=Secret("secret-blake"),
            environment="demo",
            item_limit="25",
            used_elsewhere="9",
        )
    conn = other.connect()
    try:
        conn.execute("UPDATE members SET is_admin = 1 WHERE username = 'blake'")
    finally:
        conn.close()

    for viewer in ("avery", "casey"):
        told = [
            json.dumps([screen(bridge(world, viewer), ask) for ask in ("setup", "plaid")])
            for world in (plain, other)
        ]
        assert told[0] == told[1], viewer
    # And the difference is real: Blake is told their own.
    blake = [screen(bridge(world, "blake"), "setup") for world in (plain, other)]
    assert (blake[0]["connections"], blake[1]["connections"]) == (1, 2)
