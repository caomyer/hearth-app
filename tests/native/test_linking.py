"""``hearth link``: one sign-in, one connection through Plaid's Hosted Link, then gone.

Every run here speaks the wire as the app would, line by line, against hearth's stand-in for
Plaid: as Plaid's own API (`Relay`), so approval is enforced as for a real Plaid account, or as
the stand-in the demo offers its invented banks through. Waiting between asks of Plaid is a
step of the script, which moves the test's clock; nothing here sleeps.
"""

import json
import logging
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from hearth import auth, books, db, members
from hearth.disclosure import Concealed, Disclosure, may_learn, rulings_in
from hearth.native.common import Viewer, bank
from hearth.native.linking import END, Linked, Linker, stdin_lines
from hearth.plaid.approval import Approval, Operation
from hearth.plaid.connector import (
    CLAIM_POLL_SECONDS,
    HOSTED_POLL_SECONDS,
    Connector,
    Ended,
    HostedStart,
    Refusal,
    Refused,
    claim_lock,
)
from hearth.plaid.feed import Feed
from hearth.plaid.registry import Item, ItemState, Registry
from hearth.plaid.setup import PlaidSetup
from hearth.refresh import Refresher
from hearth.vault.secret import Secret
from hearth.vault.tokens import TokenVault
from tests.conftest import FakeClock, World, build_world, password_of, run_now
from tests.plaid.linking import Relay

LINK_READ = Approval.of([Operation.LINK, Operation.READ])
WAIT = object()
"""A step of a script: the time the engine waits for passes with no line from the app."""

type Step = str | dict[str, object] | object | Callable[[list[dict[str, object]]], None]


@dataclass
class Script:
    """What the app sends, a step at a time, and what the engine was told so far."""

    clock: FakeClock
    steps: deque[Step]
    told: list[dict[str, object]] = field(default_factory=list)
    waited: list[float | None] = field(default_factory=list)

    def __call__(self, timeout: float | None) -> object:
        while self.steps:
            step = self.steps.popleft()
            if step is WAIT:
                assert timeout is not None, "the engine waited forever where it should poll"
                self.waited.append(timeout)
                self.clock.advance(timedelta(seconds=timeout))
                return None
            if callable(step):
                step(self.told)
                continue
            return json.dumps(step) if isinstance(step, dict) else step
        # Out of steps: the app closed its end.
        return END


def run(world: World, setup: PlaidSetup, *steps: Step) -> Script:
    script = Script(world.clock, deque(steps))

    def write(line: str) -> None:
        script.told.append(json.loads(line))

    Linker(world.settings, setup, world.clock, script, write).run()  # type: ignore[arg-type]
    return script


def sign_in(username: str, number: int = 1) -> dict[str, object]:
    return {"id": number, "sign_in": {"username": username, "password": password_of(username)}}


CONNECT = {"id": 2, "act": "connect"}


def production(world: World, approval: Approval = LINK_READ) -> tuple[Relay, PlaidSetup]:
    """Plaid's own API, answered by the stand-in, for a run approved for `approval`."""
    relay = Relay(world)
    return relay, replace(world.setup, stand_in=None, transport=relay, approval=approval)


def add_member(world: World, username: str) -> None:
    conn = world.connect()
    try:
        auth.create_member(
            conn,
            actor=None,
            username=username,
            display_name=username.title(),
            is_admin=False,
            password=password_of(username),
            now=world.clock(),
        )
    finally:
        conn.close()
    world.plaid.register_client(f"client-{username}", f"secret-{username}")


@contextmanager
def connector(world: World, setup: PlaidSetup, username: str) -> Iterator[Connector]:
    conn = world.connect()
    try:
        member = members.find(conn, username)
        assert member is not None
        yield Disclosure.load(conn, member, world.bookkeeper.status).connector(
            conn,
            database=world.settings.database,
            feed_path=world.settings.feed_database,
            data_dir=world.settings.data_dir,
            setup=setup,
            clock=world.clock,
            runner=run_now,
        )
    finally:
        conn.close()


def keyed(world: World, setup: PlaidSetup, username: str, *, limit: str = "10") -> None:
    """`username`, a member with a sandbox Plaid account of their own and no connection."""
    add_member(world, username)
    with connector(world, setup, username) as mine:
        mine.save_credentials(
            household=False,
            client_id=Secret(f"client-{username}"),
            secret=Secret(f"secret-{username}"),
            environment="sandbox",
            item_limit=limit,
            used_elsewhere="0",
        )


def url_of(told: list[dict[str, object]]) -> str:
    (opening,) = [t for t in told if t.get("outcome") == "opening"]
    url = opening["url"]
    assert isinstance(url, str)
    return url


def token_of(told: list[dict[str, object]]) -> str:
    return url_of(told).rsplit("/", 1)[1]


def connects(world: World, institution: str) -> Callable[[list[dict[str, object]]], None]:
    """The person signs in at `institution` in the browser, as Plaid then tells it."""
    return lambda told: world.plaid.hosted_connect(token_of(told), institution)


def live_sessions(world: World, username: str) -> int:
    conn = world.connect()
    try:
        member = members.find(conn, username)
        assert member is not None
        (count,) = conn.execute(
            "SELECT count(*) FROM sessions WHERE member_id = ? AND revoked_at IS NULL",
            (member.id,),
        ).fetchone()
    finally:
        conn.close()
    return int(count)


def items_of(world: World, username: str) -> list[str]:
    conn = world.connect()
    try:
        member = members.find(conn, username)
        assert member is not None
        return [item.item_id for item in Registry(conn).items_of(member.id)]
    finally:
        conn.close()


def waiting(world: World, username: str) -> bool:
    conn = world.connect()
    try:
        member = members.find(conn, username)
        assert member is not None
        found = conn.execute(
            "SELECT count(*) FROM hosted_links WHERE member_id = ?", (member.id,)
        ).fetchone()
        sealed = conn.execute(
            "SELECT count(*) FROM vault_token WHERE member_id = ? AND item_id LIKE 'hosted-link:%'",
            (member.id,),
        ).fetchone()
    finally:
        conn.close()
    assert found[0] in (0, 1)
    assert sealed[0] == 2 * found[0], "a waiting session is its token and its address, sealed"
    return bool(found[0])


def final(script: Script) -> dict[str, object]:
    return script.told[-1]


# Every outcome.


def test_a_bank_connected_in_the_browser_is_recorded_and_not_synced(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    before = books.standing(world.settings)

    script = run(world, setup, sign_in("dana"), CONNECT, WAIT, connects(world, "ins_casey"), WAIT)

    assert script.told[0] == {"id": 1, "outcome": "signed_in"}
    opening = script.told[1]
    assert opening["id"] == 2
    assert opening["outcome"] == "opening"
    assert opening["resumed"] is False
    assert str(opening["url"]).startswith("https://plaid.demo.invalid/hosted/link-demo-")
    assert final(script) == {"id": 2, "outcome": "connected"}
    assert len(script.told) == 3
    (item_id,) = items_of(world, "dana")
    with Feed.open(world.settings.feed_database) as feed:
        assert feed.runs(item_id, now=world.clock()) == []
    assert "/transactions/sync" not in [path for path, _ in relay.sent]
    # Hosted Link: no redirect address, and the address Plaid hosts it at.
    (made,) = relay.link_requests()
    assert made["hosted_link"] == {}
    assert "redirect_uri" not in made
    # The serving bridge sees the new Item through what the books are computed from.
    assert books.standing(world.settings) != before
    assert not waiting(world, "dana")
    assert live_sessions(world, "dana") == 0


def test_the_engine_asks_plaid_every_few_seconds_and_never_more_often(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")

    script = run(
        world,
        setup,
        sign_in("dana"),
        CONNECT,
        WAIT,
        {"id": 3, "ask": "overview"},
        {"id": 4, "ask": "overview"},
        WAIT,
        connects(world, "ins_casey"),
        WAIT,
    )

    assert script.waited == [HOSTED_POLL_SECONDS] * 3
    asked = [path for path, _ in relay.sent if path == "/link/token/get"]
    assert len(asked) == 4
    assert final(script)["outcome"] == "connected"


@pytest.mark.parametrize(
    ("status", "code", "events", "told"),
    [
        (None, None, (), "closed"),
        ("requires_credentials", None, (), "closed"),
        ("institution_not_found", None, (), "closed"),
        ("requires_credentials", None, ("OPEN_OAUTH",), "left"),
        ("requires_oauth", None, (), "left"),
        ("choose_device", None, (), "left"),
        ("requires_credentials", "INSTITUTION_DOWN", (), "failed"),
    ],
)
def test_a_session_that_ended_without_a_bank_is_told_how(
    world: World, status: str | None, code: str | None, events: tuple[str, ...], told: str
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")

    def leaves(seen: list[dict[str, object]]) -> None:
        world.plaid.hosted_exit(token_of(seen), status=status, error_code=code, events=events)

    script = run(world, setup, sign_in("dana"), CONNECT, WAIT, leaves, WAIT)

    ended = final(script)
    assert ended["outcome"] == told
    if told in ("left", "failed"):
        assert ended["code"] == code
        request = ended["request"]
        assert isinstance(request, str)
        assert request.startswith("demo")
    else:
        assert set(ended) == {"id", "outcome"}
    assert items_of(world, "dana") == []
    assert not waiting(world, "dana")
    assert live_sessions(world, "dana") == 0


def test_an_address_nobody_finished_expires(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    polls = (30 * 60) // int(HOSTED_POLL_SECONDS)

    def opens(seen: list[dict[str, object]]) -> None:
        world.plaid.hosted_open(token_of(seen))

    script = run(world, setup, sign_in("dana"), CONNECT, opens, *([WAIT] * (polls + 2)))

    assert final(script) == {"id": 2, "outcome": "expired"}
    assert sum(1 for t in script.told if t.get("outcome") == "opening") == 1
    assert not waiting(world, "dana")
    assert live_sessions(world, "dana") == 0


def test_a_plaid_refusal_while_asking_keeps_the_session_for_later(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")

    def refuses(_seen: list[dict[str, object]]) -> None:
        world.plaid.fail_next("/link/token/get", "INTERNAL_SERVER_ERROR")

    script = run(world, setup, sign_in("dana"), CONNECT, refuses, WAIT)

    ended = final(script)
    assert ended["outcome"] == "failed"
    assert ended["code"] == "INTERNAL_SERVER_ERROR"
    assert waiting(world, "dana")


def test_plaid_out_of_reach_is_asked_again(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")

    def away(_seen: list[dict[str, object]]) -> None:
        world.plaid.unreachable = True

    def back(seen: list[dict[str, object]]) -> None:
        world.plaid.unreachable = False
        world.plaid.hosted_connect(token_of(seen), "ins_casey")

    script = run(world, setup, sign_in("dana"), CONNECT, away, WAIT, back, WAIT)

    assert final(script) == {"id": 2, "outcome": "connected"}


def test_a_plaid_account_out_of_connections_is_told_before_plaid_is_asked(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana", limit="1")
    connected = run(world, setup, sign_in("dana"), CONNECT, connects(world, "ins_casey"), WAIT)
    assert final(connected)["outcome"] == "connected"
    sent = len(relay.sent)

    script = run(world, setup, sign_in("dana"), CONNECT)

    assert script.told == [{"id": 1, "outcome": "signed_in"}, {"id": 2, "outcome": "no_slot"}]
    assert len(relay.sent) == sent
    assert live_sessions(world, "dana") == 0


def test_a_member_without_plaid_keys_is_told_before_plaid_is_asked(world: World) -> None:
    relay, setup = production(world)
    add_member(world, "dana")

    script = run(world, setup, sign_in("dana"), CONNECT)

    assert script.told == [{"id": 1, "outcome": "signed_in"}, {"id": 2, "outcome": "no_keys"}]
    assert relay.sent == []
    assert live_sessions(world, "dana") == 0


# Approval.


@pytest.mark.parametrize(
    "approved", [[], [Operation.READ], [Operation.LINK], [Operation.REMOVE, Operation.READ]]
)
def test_unapproved_linking_is_refused_before_any_plaid_call(
    world: World, approved: list[Operation]
) -> None:
    relay, setup = production(world, Approval.of(approved))
    keyed(world, setup, "dana")

    with connector(world, setup, "dana") as mine, pytest.raises(Refused) as refused:
        mine.start_hosted()
    script = run(world, setup, sign_in("dana"), CONNECT)

    assert refused.value.reason is Refusal.NOT_APPROVED
    assert final(script) == {"id": 2, "outcome": "failed", "code": None, "request": None}
    assert relay.sent == []
    assert not waiting(world, "dana")


@pytest.mark.parametrize(
    "argv",
    [
        ["link"],
        ["link", "--approve-plaid", "link"],
        ["link", "--approve-plaid", "read"],
        ["link", "--approve-plaid", "link", "--approve-plaid", "read", "--approve-plaid", "remove"],
        ["link", "--approve-plaid", "link", "--approve-plaid", "read", "--token", "x"],
        ["link", "--approve-plaid", "link", "--approve-plaid", "read", "access-sandbox-x"],
        ["bridge", "--approve-plaid", "link"],
        ["demo", "--link"],
        ["demo", "--link", "--dir", "x", "--from-zero"],
        ["demo", "--dir", "x"],
        ["demo", "--bridge", "--dir", "x"],
    ],
)
def test_hearth_link_starts_approved_for_linking_and_reading_and_nothing_else(
    argv: list[str],
) -> None:
    from hearth import cli

    with pytest.raises(SystemExit) as refused:
        cli.main(argv)

    assert refused.value.code == 2


def test_hearth_link_starts_with_no_argument_but_its_approval(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from hearth import cli

    started: list[Approval] = []
    monkeypatch.setattr(cli, "_link", started.append)

    cli.main(["link", "--approve-plaid", "link", "--approve-plaid", "read"])

    assert started == [LINK_READ]


# The wire.


def test_signed_out_it_answers_nothing_and_connects_nothing(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")

    script = run(
        world,
        setup,
        {"id": 1, "ask": "overview"},
        {"id": 2, "act": "connect"},
        {"id": 3, "act": "sync"},
        {"id": 4, "choose": "ins_casey"},
        "not json",
        {"id": 5, "sign_out": True},
        sign_in("dana", 6),
    )

    assert script.told == [
        {"id": 1, "answer": {"state": "signed_out"}},
        {"id": 2, "outcome": "signed_out"},
        {"id": 3, "outcome": "signed_out"},
        {"id": 4, "outcome": "signed_out"},
        {"id": None, "error": "bad request"},
        {"id": 5, "outcome": "signed_out"},
    ]
    assert relay.sent == []


@pytest.mark.parametrize("password", ["not dana's password", None])
def test_one_sign_in_and_no_other(world: World, password: str | None) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    attempt = {
        "id": 1,
        "sign_in": {"username": "dana", "password": password or password_of("dana")},
    }
    if password is None:
        # A one-time password is changed in the pages first.
        conn = world.connect()
        try:
            admin = members.find(conn, "avery")
            dana = members.find(conn, "dana")
            assert admin is not None
            assert dana is not None
            attempt["sign_in"] = {
                "username": "dana",
                "password": auth.reset_password(conn, admin, dana, now=world.clock()),
            }
        finally:
            conn.close()

    script = run(world, setup, attempt, sign_in("dana", 2), {"id": 3, "act": "connect"})

    told = "rejected" if password else "must_change_password"
    assert script.told == [{"id": 1, "outcome": told}]
    assert relay.sent == []
    assert live_sessions(world, "dana") == 0


def test_signed_in_it_answers_no_ask_and_takes_no_other_act(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")

    script = run(
        world,
        setup,
        sign_in("dana"),
        sign_in("dana", 2),
        {"id": 3, "ask": "overview"},
        {"id": 4, "ask": "setup"},
        {"id": 5, "act": "sync"},
        {"id": 6, "act": "remove"},
        {"id": 7, "act": "connect", "with": {"item": "x"}},
        {"id": 8, "choose": "ins_casey"},
        {"id": 9, "found": {"name": "x", "username": "x", "password": "x"}},
    )

    assert script.told == [
        {"id": 1, "outcome": "signed_in"},
        {"id": 2, "outcome": "not_allowed"},
        {"id": 3, "answer": {"state": "missing"}},
        {"id": 4, "answer": {"state": "missing"}},
        {"id": 5, "outcome": "missing"},
        {"id": 6, "outcome": "missing"},
        {"id": 7, "outcome": "missing"},
        {"id": 8, "outcome": "missing"},
        {"id": 9, "outcome": "missing"},
    ]
    assert relay.sent == []
    assert live_sessions(world, "dana") == 0


def test_a_second_act_or_sign_in_while_link_is_open_is_refused(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")

    script = run(
        world,
        setup,
        sign_in("dana"),
        CONNECT,
        {"id": 3, "act": "connect"},
        sign_in("casey", 4),
        {"id": 5, "ask": "overview"},
        {"id": 6, "choose": "ins_casey"},
        WAIT,
        connects(world, "ins_casey"),
        WAIT,
    )

    assert [t["id"] for t in script.told] == [1, 2, 3, 4, 5, 6, 2]
    assert script.told[2] == {"id": 3, "outcome": "not_allowed"}
    assert script.told[3] == {"id": 4, "outcome": "not_allowed"}
    assert script.told[4] == {"id": 5, "answer": {"state": "missing"}}
    # Only the stand-in takes a choice.
    assert script.told[5] == {"id": 6, "outcome": "missing"}
    assert final(script) == {"id": 2, "outcome": "connected"}
    assert len(items_of(world, "dana")) == 1
    assert live_sessions(world, "dana") == 0


@pytest.mark.parametrize("leaving", ["closed", "signed out", "signed out elsewhere"])
def test_the_session_is_revoked_however_the_app_leaves_mid_poll(world: World, leaving: str) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")

    def elsewhere(_seen: list[dict[str, object]]) -> None:
        conn = world.connect()
        try:
            dana = members.find(conn, "dana")
            assert dana is not None
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE member_id = ?",
                (world.clock().isoformat(), dana.id),
            )
        finally:
            conn.close()

    steps: list[Step] = [sign_in("dana"), CONNECT, WAIT]
    if leaving == "signed out":
        steps.append({"id": 3, "sign_out": True})
    elif leaving == "signed out elsewhere":
        steps += [elsewhere, WAIT]
    asked = len(relay.sent)
    script = run(world, setup, *steps)

    if leaving == "signed out":
        assert final(script) == {"id": 3, "outcome": "signed_out"}
    elif leaving == "signed out elsewhere":
        assert final(script) == {"id": 2, "outcome": "signed_out"}
    else:
        assert final(script)["outcome"] == "opening"
    assert len(relay.sent) > asked
    assert live_sessions(world, "dana") == 0
    # Still sealed, for the next run to finish.
    assert waiting(world, "dana")


def test_the_session_is_revoked_when_the_engine_stops_on_an_error(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")

    def broken(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("an error hearth did not expect")

    monkeypatch.setattr(Connector, "follow_hosted", broken)

    with pytest.raises(RuntimeError):
        run(world, setup, sign_in("dana"), CONNECT)

    assert live_sessions(world, "dana") == 0


# Resuming.


def test_a_connection_made_after_the_engine_was_killed_is_finished_by_the_next(
    world: World,
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")

    first = run(world, setup, sign_in("dana"), CONNECT, WAIT)
    assert final(first)["outcome"] == "opening"
    assert waiting(world, "dana")
    with connector(world, setup, "dana") as mine:
        assert mine.overview().waiting
    # The person carries on in the browser with the engine gone.
    world.plaid.hosted_connect(token_of(first.told), "ins_casey")
    made = len([p for p, _ in relay.sent if p == "/link/token/create"])

    second = run(world, setup, sign_in("dana"), CONNECT)

    assert second.told == [{"id": 1, "outcome": "signed_in"}, {"id": 2, "outcome": "connected"}]
    assert len([p for p, _ in relay.sent if p == "/link/token/create"]) == made
    assert len(items_of(world, "dana")) == 1
    assert not waiting(world, "dana")
    with connector(world, setup, "dana") as mine:
        assert not mine.overview().waiting


def test_a_session_still_open_is_opened_again_at_its_own_address(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    first = run(world, setup, sign_in("dana"), CONNECT)
    world.plaid.hosted_open(token_of(first.told))

    second = run(world, setup, sign_in("dana"), CONNECT, WAIT, connects(world, "ins_casey"), WAIT)

    assert second.told[1]["outcome"] == "opening"
    assert second.told[1]["resumed"] is True
    assert url_of(second.told) == url_of(first.told)
    assert final(second) == {"id": 2, "outcome": "connected"}
    assert len(relay.link_requests()) == 1


def test_a_waiting_session_that_ended_without_a_bank_is_told_and_forgotten(
    world: World,
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    first = run(world, setup, sign_in("dana"), CONNECT)
    world.plaid.hosted_exit(token_of(first.told), status="requires_credentials")

    second = run(world, setup, sign_in("dana"), CONNECT)

    assert final(second) == {"id": 2, "outcome": "closed"}
    assert not waiting(world, "dana")
    third = run(world, setup, sign_in("dana"), CONNECT)
    assert third.told[1]["resumed"] is False
    assert url_of(third.told) != url_of(first.told)


def test_a_waiting_session_whose_plaid_account_is_gone_is_forgotten(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    run(world, setup, sign_in("dana"), CONNECT)
    with connector(world, setup, "dana") as mine:
        mine.remove_credentials(household=False)
    sent = len(relay.sent)

    script = run(world, setup, sign_in("dana"), CONNECT)

    assert final(script) == {"id": 2, "outcome": "no_keys"}
    assert len(relay.sent) == sent
    assert not waiting(world, "dana")


# Whose.


def test_a_member_connects_for_themselves_alone(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    keyed(world, setup, "erin")
    danas = run(world, setup, sign_in("dana"), CONNECT)

    erins = run(world, setup, sign_in("erin"), CONNECT, WAIT, connects(world, "ins_casey"), WAIT)

    assert erins.told[1]["resumed"] is False
    assert url_of(erins.told) != url_of(danas.told)
    assert final(erins)["outcome"] == "connected"
    assert len(items_of(world, "erin")) == 1
    assert items_of(world, "dana") == []
    assert waiting(world, "dana")
    assert not waiting(world, "erin")
    # Dana's own session is still Dana's to finish, and hers alone.
    world.plaid.hosted_connect(token_of(danas.told), "ins_blake")
    finished = run(world, setup, sign_in("dana"), CONNECT)
    assert final(finished)["outcome"] == "connected"
    assert len(items_of(world, "dana")) == 1
    assert len(items_of(world, "erin")) == 1


def test_following_another_members_session_asks_plaid_nothing_and_leaves_it(
    world: World,
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    keyed(world, setup, "erin")
    with connector(world, setup, "dana") as mine:
        start = mine.start_hosted()
    assert start is not None
    world.plaid.hosted_connect(start.link_token.reveal(), "ins_casey")
    asked = len(relay.sent)

    with connector(world, setup, "erin") as theirs:
        followed = theirs.follow_hosted(start, wait=lambda _seconds: False)

    assert followed.ended is Ended.CLOSED
    assert len(relay.sent) == asked
    assert items_of(world, "erin") == []
    assert waiting(world, "dana")


def test_what_hearth_link_says_tells_nothing_of_the_household(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Two households alike but for what other members hold: another bank connected, an
    account named by hand, and another member's own Link session waiting. A member connecting
    a bank in either is told exactly the same."""

    def told_in(world: World, *, more: bool) -> list[dict[str, object]]:
        _, setup = production(world)
        keyed(world, setup, "dana")
        if more:
            with world.connector("blake") as blakes:
                start = blakes.start_link(served_at="http://testserver")
                token = world.plaid.public_token(start.link_token, "ins_casey")
                blakes.finish_link(Secret(token), "")
            keyed(world, setup, "erin")
            run(world, setup, sign_in("erin"), CONNECT)
        script = run(
            world, setup, sign_in("dana"), CONNECT, WAIT, connects(world, "ins_avery"), WAIT
        )
        return [
            {k: ("<address>" if k == "url" else v) for k, v in told.items()} for told in script.told
        ]

    (tmp_path / "plain").mkdir()
    (tmp_path / "busier").mkdir()
    plain = told_in(build_world(tmp_path / "plain", clock), more=False)
    busier = told_in(build_world(tmp_path / "busier", clock), more=True)

    assert plain == busier
    assert [t["outcome"] for t in plain] == ["signed_in", "opening", "connected"]


# The token.


def test_the_link_token_is_told_only_in_the_address_and_never_logged(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    _, setup = production(world)
    keyed(world, setup, "dana")

    def leaves(seen: list[dict[str, object]]) -> None:
        world.plaid.hosted_exit(token_of(seen), status="requires_oauth", events=("OPEN_OAUTH",))

    first = run(world, setup, sign_in("dana"), CONNECT, WAIT, leaves, WAIT)
    second = run(world, setup, sign_in("dana"), CONNECT, WAIT, connects(world, "ins_casey"), WAIT)

    for script in (first, second):
        token = token_of(script.told)
        url = url_of(script.told)
        carrying = [told for told in script.told if token in json.dumps(told)]
        assert carrying == [told for told in script.told if told.get("outcome") == "opening"]
        for record in caplog.records:
            assert token not in record.getMessage()
            assert url not in record.getMessage()
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "Hosted Link left" in logged
    assert "Hosted Link connected" in logged
    assert password_of("dana") not in logged


def test_the_address_and_token_are_sealed_never_stored_plain(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    script = run(world, setup, sign_in("dana"), CONNECT)
    token = token_of(script.told)

    raw = world.settings.database.read_bytes()
    for suffix in ("-wal", "-journal"):
        side = Path(f"{world.settings.database}{suffix}")
        if side.exists():
            raw += side.read_bytes()

    assert token.encode() not in raw
    assert waiting(world, "dana")


# The stand-in.


def test_on_the_stand_in_the_invented_banks_are_offered_and_nothing_opened(
    world: World,
) -> None:
    calls = len(world.plaid.calls)
    script = run(
        world,
        world.setup,
        sign_in("casey"),
        CONNECT,
        {"id": 3, "choose": "ins_nowhere"},
        {"id": 4, "choose": "ins_avery"},
        WAIT,
    )

    opening = script.told[1]
    assert opening["outcome"] == "opening"
    assert "url" not in opening
    assert opening["banks"] == [
        {"name": name, "id": bank} for name, bank in world.plaid.hosted_banks()
    ]
    assert script.told[2] == {"id": 3, "outcome": "missing"}
    assert script.told[3] == {"id": 4, "outcome": "chosen"}
    assert final(script) == {"id": 2, "outcome": "connected"}
    assert "/link/token/get" in world.plaid.calls[calls:]
    assert len(items_of(world, "casey")) == 2


def test_on_the_stand_in_closing_link_connects_nothing(world: World) -> None:
    script = run(world, world.setup, sign_in("casey"), CONNECT, {"id": 3, "choose": None})

    assert script.told[2] == {"id": 3, "outcome": "chosen"}
    assert final(script) == {"id": 2, "outcome": "closed"}
    assert len(items_of(world, "casey")) == 1


def test_the_outcomes_are_the_wires_words() -> None:
    assert {e.value for e in Ended} - {"stopped"} <= {e.value for e in Linked}
    assert {e.value for e in Linked} == {
        "opening",
        "connected",
        "closed",
        "left",
        "failed",
        "expired",
        "no_slot",
        "no_keys",
        "busy",
        "not_needed",
    }


def test_a_new_database_has_no_waiting_session(tmp_path: Path) -> None:
    database = tmp_path / "hearth.sqlite3"
    db.initialise(database)
    conn = db.connect(database)
    try:
        assert conn.execute("SELECT count(*) FROM hosted_links").fetchone()[0] == 0
    finally:
        conn.close()


def test_the_demos_link_opens_only_a_directory_a_demo_was_started_in(tmp_path: Path) -> None:
    from hearth import cli

    with pytest.raises(SystemExit) as refused:
        cli.main(["demo", "--link", "--dir", str(tmp_path)])

    assert "is not a directory hearth demo --dir started in" in str(refused.value.code)
    assert list(tmp_path.iterdir()) == []


def test_a_demo_is_founded_only_in_an_empty_directory(tmp_path: Path) -> None:
    from hearth import cli

    (tmp_path / "kept.txt").write_text("someone's file")

    with pytest.raises(SystemExit) as refused:
        cli.main(["demo", "--bridge", "--from-zero", "--dir", str(tmp_path)])

    assert "is not an empty directory" in str(refused.value.code)
    assert [p.name for p in tmp_path.iterdir()] == ["kept.txt"]


# A session is forgotten no later than the moment it can no longer succeed.


def creates(relay: Relay) -> int:
    return len(relay.link_requests())


def test_a_bank_whose_public_token_expired_unexchanged_is_told_expired_and_forgotten(
    world: World,
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    first = run(world, setup, sign_in("dana"), CONNECT, WAIT)
    world.plaid.hosted_connect(token_of(first.told), "ins_casey")
    world.clock.advance(timedelta(minutes=45))
    world.plaid.expire_public_tokens()

    second = run(world, setup, sign_in("dana"), CONNECT)

    assert second.told[1:] == [{"id": 2, "outcome": "expired"}]
    assert not waiting(world, "dana")
    assert items_of(world, "dana") == []
    third = run(world, setup, sign_in("dana"), CONNECT)
    assert third.told[1]["outcome"] == "opening"
    assert third.told[1]["resumed"] is False
    assert creates(relay) == 2


def test_a_bank_exchanged_by_a_process_killed_before_forgetting_is_told_connected(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    with monkeypatch.context() as killed:
        # Killed between recording the Item and forgetting the session.
        killed.setattr(Connector, "_forget_hosted", lambda _self, _start: None)
        first = run(
            world, setup, sign_in("dana"), CONNECT, WAIT, connects(world, "ins_casey"), WAIT
        )
    assert final(first)["outcome"] == "connected"
    assert waiting(world, "dana")

    second = run(world, setup, sign_in("dana"), CONNECT)

    assert second.told[1:] == [{"id": 2, "outcome": "connected"}]
    assert len(items_of(world, "dana")) == 1
    assert not waiting(world, "dana")


def failing_exchange(relay: Relay) -> Callable[[str, bytes], tuple[int, bytes]]:
    """Plaid, failing for a while to exchange any public token."""

    def transport(url: str, body: bytes) -> tuple[int, bytes]:
        if url.endswith("/item/public_token/exchange"):
            return 500, json.dumps(
                {
                    "error_type": "API_ERROR",
                    "error_code": "INTERNAL_SERVER_ERROR",
                    "error_message": "invented",
                    "request_id": "req-invented",
                }
            ).encode()
        return relay(url, body)

    return transport


def test_an_exchange_failing_for_a_while_keeps_the_session_only_while_it_can_succeed(
    world: World,
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    failing = replace(setup, transport=failing_exchange(relay))
    first = run(world, setup, sign_in("dana"), CONNECT)
    world.plaid.hosted_connect(token_of(first.told), "ins_casey")

    second = run(world, failing, sign_in("dana"), CONNECT)
    assert final(second)["outcome"] == "failed"
    assert final(second)["code"] == "INTERNAL_SERVER_ERROR"
    assert waiting(world, "dana")
    # Past the address's half hour and the public token's after it, nothing of it can succeed.
    world.clock.advance(timedelta(minutes=60))

    third = run(world, failing, sign_in("dana"), CONNECT)

    assert third.told[1:] == [{"id": 2, "outcome": "expired"}]
    assert not waiting(world, "dana")
    fourth = run(world, setup, sign_in("dana"), CONNECT)
    assert fourth.told[1]["resumed"] is False
    assert creates(relay) == 2


def test_an_exchange_failing_for_a_while_is_finished_by_the_next_click(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    first = run(world, setup, sign_in("dana"), CONNECT)
    world.plaid.hosted_connect(token_of(first.told), "ins_casey")
    failed = run(world, replace(setup, transport=failing_exchange(relay)), sign_in("dana"), CONNECT)
    assert final(failed)["outcome"] == "failed"

    world.clock.advance(timedelta(minutes=20))
    second = run(world, setup, sign_in("dana"), CONNECT)

    assert second.told[1:] == [{"id": 2, "outcome": "connected"}]
    assert len(items_of(world, "dana")) == 1
    assert not waiting(world, "dana")


# Two clicks at once.


def claimed(world: World, username: str, *, at: datetime) -> Path:
    """A claim on `username`'s session, as a process asking Plaid for one has made it, started
    `at` by its own clock; the lock its process would hold."""
    conn = world.connect()
    try:
        member = members.find(conn, username)
        assert member is not None
        conn.execute(
            "INSERT INTO hosted_links (member_id, claim, credentials, started_at)"
            " VALUES (?, 'another-process', 'whichever', ?)",
            (member.id, at.isoformat()),
        )
    finally:
        conn.close()
    lock = claim_lock(world.settings.data_dir, member.id)
    lock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return lock


HOLDS = """
import fcntl, os, signal, sys
descriptor = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(descriptor, fcntl.LOCK_EX)
print("held", flush=True)
signal.pause()
"""
"""A process that holds a claim lock until it is killed."""


def test_two_clicks_at_once_open_one_session_between_them(world: World) -> None:
    """Two ``hearth link`` for one member, on threads of their own: whichever claims first
    asks Plaid, and the other waits on its claim, then follows the very same session."""
    relay, setup = production(world)
    keyed(world, setup, "dana")
    other_waits = threading.Event()
    opened = threading.Event()

    def transport(url: str, body: bytes) -> tuple[int, bytes]:
        if url.endswith("/link/token/create"):
            # The Plaid round trip is held open until the other click is waiting on the claim.
            assert other_waits.wait(30), "the other click never met the claim"
        return relay(url, body)

    racing = replace(setup, transport=transport)
    told: list[list[dict[str, object]]] = []

    def click() -> None:
        answers: list[dict[str, object]] = []
        steps = deque([json.dumps(sign_in("dana")), json.dumps(CONNECT)])

        def read(timeout: float | None) -> object:
            if steps:
                return steps.popleft()
            if timeout is not None and timeout <= CLAIM_POLL_SECONDS and not opened.is_set():
                other_waits.set()
                assert opened.wait(30)
                return None
            return END

        def write(line: str) -> None:
            answers.append(json.loads(line))
            if answers[-1].get("outcome") == "opening":
                opened.set()

        Linker(world.settings, racing, world.clock, read, write).run()  # type: ignore[arg-type]
        told.append(answers)

    threads = [threading.Thread(target=click) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not any(thread.is_alive() for thread in threads)

    assert creates(relay) == 1
    openings = sorted((a[1] for a in told), key=lambda o: bool(o["resumed"]))
    assert [o["resumed"] for o in openings] == [False, True]
    assert openings[0]["url"] == openings[1]["url"]
    world.plaid.hosted_connect(str(openings[0]["url"]).rsplit("/", 1)[1], "ins_casey")
    finished = run(world, setup, sign_in("dana"), CONNECT)
    assert final(finished)["outcome"] == "connected"
    assert len(items_of(world, "dana")) == 1
    assert creates(relay) == 1


def test_a_claim_whose_process_lives_is_waited_on_however_long_and_taken_once_it_dies(
    world: World,
) -> None:
    """Whether the process that claimed a session lives is what the system says of its lock: a
    real process holds it, so the claim is waited on whatever the clock reads, and once that
    process is killed, with no chance to let go of anything, the next click takes over."""
    relay, setup = production(world)
    keyed(world, setup, "dana")
    lock = claimed(world, "dana", at=world.clock())
    holder = subprocess.Popen(  # noqa: S603 - this interpreter, running the script above
        [sys.executable, "-c", HOLDS, str(lock)], stdout=subprocess.PIPE, text=True
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline() == "held\n"
        sent = len(relay.sent)

        script = run(
            world,
            setup,
            sign_in("dana"),
            CONNECT,
            WAIT,
            lambda _told: world.clock.advance(timedelta(hours=3)),
            WAIT,
        )

        assert script.told == [{"id": 1, "outcome": "signed_in"}]
        assert script.waited == [CLAIM_POLL_SECONDS, CLAIM_POLL_SECONDS]
        assert len(relay.sent) == sent
    finally:
        holder.kill()
        holder.communicate()

    taken = run(world, setup, sign_in("dana"), CONNECT)

    assert taken.told[1]["outcome"] == "opening"
    assert taken.told[1]["resumed"] is False
    assert creates(relay) == 1
    assert waiting(world, "dana")


@pytest.mark.parametrize("by", [timedelta(0), timedelta(hours=1), -timedelta(days=1)])
def test_a_claim_nobody_holds_is_taken_over_at_once_whatever_the_clock(
    world: World, by: timedelta
) -> None:
    """A process killed between claiming and sealing: its claim is taken over by the next
    click straight away, whether the clock reads the claim as just made, as made in the future
    after the clock was set back, or as long ago."""
    relay, setup = production(world)
    keyed(world, setup, "dana")
    claimed(world, "dana", at=world.clock() + by)

    script = run(world, setup, sign_in("dana"), CONNECT)

    assert script.told[1]["outcome"] == "opening"
    assert script.told[1]["resumed"] is False
    assert creates(relay) == 1
    assert waiting(world, "dana")


def test_a_claim_lost_before_sealing_never_hands_out_its_address(world: World) -> None:
    """If the row stops being a process's claim while it asks Plaid, its session is never
    told: its seals are taken away and it follows the session the row now holds."""
    relay, setup = production(world)
    keyed(world, setup, "dana")
    holders: list[HostedStart] = []

    def transport(url: str, body: bytes) -> tuple[int, bytes]:
        answer = relay(url, body)
        if url.endswith("/link/token/create") and not holders:
            # Another process takes the row meanwhile, its own session sealed in it.
            conn = world.connect()
            try:
                conn.execute("DELETE FROM hosted_links")
            finally:
                conn.close()
            with connector(world, setup, "dana") as theirs:
                taken = theirs._open_hosted(None)
            assert taken is not None
            holders.append(taken)
        return answer

    script = run(world, replace(setup, transport=transport), sign_in("dana"), CONNECT)

    (theirs,) = holders
    assert script.told[1] == {
        "id": 2,
        "outcome": "opening",
        "url": theirs.url.reveal(),
        "resumed": True,
    }
    assert len(script.told) == 2
    assert creates(relay) == 2
    assert waiting(world, "dana")


def test_a_bank_connected_elsewhere_meanwhile_never_stands_for_one_the_session_lost(
    world: World,
) -> None:
    """The person connects at the address, the public token expires unexchanged, and they
    connect another bank through the pages meanwhile: the session is told `expired`, as it
    took in nothing, whatever else the member connected."""
    _, setup = production(world)
    keyed(world, setup, "dana")
    first = run(world, setup, sign_in("dana"), CONNECT, WAIT)
    world.plaid.hosted_connect(token_of(first.told), "ins_casey")
    world.plaid.expire_public_tokens()
    with connector(world, setup, "dana") as mine:
        started = mine.start_link(served_at="https://localhost:8000")
        public = world.plaid.public_token(started.link_token, "ins_blake")
        mine.finish_link(Secret(public), "", first_sync=False)

    resumed = run(world, setup, sign_in("dana"), CONNECT)

    assert resumed.told[1:] == [{"id": 2, "outcome": "expired"}]
    assert institutions_of(world, "dana") == ["ins_blake"]
    assert not waiting(world, "dana")


# A wait is to a deadline.


def test_lines_from_the_app_never_put_off_asking_plaid_or_noticing_a_sign_out(
    world: World,
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    told: list[dict[str, object]] = []
    steps = deque([json.dumps(sign_in("dana")), json.dumps(CONNECT)])
    lines = 0

    def read(timeout: float | None) -> object:
        nonlocal lines
        if steps:
            return steps.popleft()
        lines += 1
        if lines > 100:
            return END
        world.clock.advance(timedelta(seconds=1))
        if lines == 10:
            signed_out_everywhere(world, "dana")
        return json.dumps({"id": 10 + lines, "ask": "overview"})

    Linker(world.settings, setup, world.clock, read, lambda s: told.append(json.loads(s))).run()  # type: ignore[arg-type]

    polls = [p for p, _ in relay.sent if p == "/link/token/get"]
    # Asked at the start and every three seconds after, whatever came meanwhile.
    assert len(polls) == 4
    assert told[-1] == {"id": 2, "outcome": "signed_out"}
    assert lines <= 12


def signed_out_everywhere(world: World, username: str) -> None:
    conn = world.connect()
    try:
        member = members.find(conn, username)
        assert member is not None
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE member_id = ?",
            (world.clock().isoformat(), member.id),
        )
    finally:
        conn.close()


# Every way it ends says how.


@pytest.mark.parametrize("connected", [False, True])
def test_a_session_another_process_finished_meanwhile_is_told_how_it_ended(
    world: World, monkeypatch: pytest.MonkeyPatch, connected: bool
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    real = Connector.start_hosted

    def finished_meanwhile(self: Connector, **given: object) -> HostedStart | None:
        start = real(self, **given)  # type: ignore[arg-type]
        assert start is not None
        if connected:
            world.plaid.hosted_connect(start.link_token.reveal(), "ins_casey")
            self.follow_hosted(start, wait=lambda _seconds: False)
        else:
            self._forget_hosted(start)
        return start

    monkeypatch.setattr(Connector, "start_hosted", finished_meanwhile)

    script = run(world, setup, sign_in("dana"), CONNECT, WAIT)

    assert final(script) == {"id": 2, "outcome": "connected" if connected else "closed"}
    assert len(items_of(world, "dana")) == (1 if connected else 0)


def test_a_bank_another_follower_exchanged_first_is_told_connected(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    run(world, setup, sign_in("dana"), CONNECT)
    with connector(world, setup, "dana") as one, connector(world, setup, "dana") as other:
        mine, theirs = one.start_hosted(), other.start_hosted()
        assert mine is not None
        assert theirs is not None
        firsts: list[Ended] = []

        def meanwhile(_seconds: float) -> bool:
            # The person connects, and the other follower takes it in first.
            world.plaid.hosted_connect(mine.link_token.reveal(), "ins_casey")
            firsts.append(other.follow_hosted(theirs, wait=lambda _s: False).ended)
            return True

        followed = one.follow_hosted(mine, wait=meanwhile)

    assert firsts == [Ended.CONNECTED]
    assert followed.ended is Ended.CONNECTED
    assert len(items_of(world, "dana")) == 1
    assert not waiting(world, "dana")


# Every bank of every session.


def institutions_of(world: World, username: str) -> list[str | None]:
    conn = world.connect()
    try:
        member = members.find(conn, username)
        assert member is not None
        return sorted((item.institution_id for item in Registry(conn).items_of(member.id)), key=str)
    finally:
        conn.close()


def test_every_bank_connected_under_one_address_is_taken_in(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    first = run(world, setup, sign_in("dana"), CONNECT)
    world.plaid.hosted_connect(token_of(first.told), "ins_casey")
    world.plaid.hosted_connect(token_of(first.told), "ins_blake")

    second = run(world, setup, sign_in("dana"), CONNECT)

    assert second.told[1:] == [{"id": 2, "outcome": "connected"}]
    assert institutions_of(world, "dana") == ["ins_blake", "ins_casey"]
    assert not waiting(world, "dana")


def test_a_bank_beyond_the_connections_left_is_not_taken_and_said_by_code(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana", limit="1")
    first = run(world, setup, sign_in("dana"), CONNECT)
    world.plaid.hosted_connect(token_of(first.told), "ins_casey")
    world.plaid.hosted_connect(token_of(first.told), "ins_blake")

    with caplog.at_level(logging.WARNING, logger="hearth.plaid.connector"):
        second = run(world, setup, sign_in("dana"), CONNECT)

    assert second.told[1:] == [{"id": 2, "outcome": "connected"}]
    assert institutions_of(world, "dana") == ["ins_casey"]
    assert any("NO_SLOT" in record.getMessage() for record in caplog.records)
    assert not waiting(world, "dana")


# Nothing of a session outlives it, and the lock is a plain file of this user's or nothing.


def seals_of(world: World, username: str) -> list[str]:
    conn = world.connect()
    try:
        member = members.find(conn, username)
        assert member is not None
        return [
            row[0]
            for row in conn.execute(
                "SELECT item_id FROM vault_token WHERE member_id = ?"
                " AND item_id LIKE 'hosted-link:%' ORDER BY item_id",
                (member.id,),
            )
        ]
    finally:
        conn.close()


def test_a_process_killed_while_forgetting_leaves_no_seal_behind(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    first = run(world, setup, sign_in("dana"), CONNECT)
    world.plaid.hosted_exit(token_of(first.told), status="requires_credentials")

    def killed(_self: Connector, _claim: str) -> bool:
        raise SystemExit(0)  # as a SIGTERM lands, between the seals and the row

    with monkeypatch.context() as patched:
        patched.setattr(Connector, "_unclaim", killed)
        with pytest.raises(SystemExit):
            run(world, setup, sign_in("dana"), CONNECT)
    assert seals_of(world, "dana") == []

    again = run(world, setup, sign_in("dana"), CONNECT)

    assert again.told[1]["outcome"] == "opening"
    assert again.told[1]["resumed"] is False
    assert len(seals_of(world, "dana")) == 2
    assert waiting(world, "dana")


def test_seals_no_row_names_are_swept_by_the_next_click(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    with connector(world, setup, "dana") as mine:
        vault = mine._vault()
        vault.put(mine._viewer.id, "hosted-link:orphan:token", Secret("link-demo-orphan"))
        vault.put(mine._viewer.id, "hosted-link:orphan:url", Secret("https://orphan.invalid"))

    script = run(world, setup, sign_in("dana"), CONNECT)

    assert script.told[1]["outcome"] == "opening"
    sealed = seals_of(world, "dana")
    assert len(sealed) == 2
    assert not any("orphan" in name for name in sealed)


def junk(world: World, what: str) -> None:
    """Something other than a plain file of this user's where the claim lock is kept."""
    conn = world.connect()
    try:
        member = members.find(conn, "dana")
        assert member is not None
    finally:
        conn.close()
    lock = claim_lock(world.settings.data_dir, member.id)
    elsewhere = world.settings.data_dir.parent / f"elsewhere-{what}"
    match what:
        case "folder_at_lock":
            lock.mkdir(parents=True)
        case "file_at_folder":
            lock.parent.write_text("")
        case "link_at_lock":
            lock.parent.mkdir(mode=0o700)
            elsewhere.write_text("")
            lock.symlink_to(elsewhere)
        case "link_at_folder":
            elsewhere.mkdir()
            lock.parent.symlink_to(elsewhere)


@pytest.mark.parametrize(
    "what", ["folder_at_lock", "file_at_folder", "link_at_lock", "link_at_folder"]
)
def test_a_claim_lock_that_cannot_be_used_is_told_failed_by_hearths_own_code(
    world: World, caplog: pytest.LogCaptureFixture, what: str
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    junk(world, what)
    sent = len(relay.sent)

    with caplog.at_level(logging.WARNING):
        script = run(world, setup, sign_in("dana"), CONNECT)

    assert script.told[1:] == [
        {"id": 2, "outcome": "failed", "code": "HEARTH_CLAIM_LOCK", "request": None}
    ]
    assert len(relay.sent) == sent
    assert live_sessions(world, "dana") == 0
    assert not waiting(world, "dana")
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "claim lock cannot be used" in logged
    assert str(world.settings.data_dir) not in logged
    assert "elsewhere" not in logged


def test_the_claim_locks_folder_is_kept_private_as_the_others_are(world: World) -> None:
    from hearth import datadir

    _, setup = production(world)
    keyed(world, setup, "dana")
    run(world, setup, sign_in("dana"), CONNECT)
    folder = world.settings.data_dir / "hosted-links"
    assert folder.stat().st_mode & 0o777 == 0o700
    folder.chmod(0o755)

    assert datadir.keep_private(world.settings.data_dir) >= 1

    assert folder.stat().st_mode & 0o777 == 0o700


# Signing a bank in again (Link's update mode).


def needing_sign_in(world: World, setup: PlaidSetup, username: str, bank: str = "ins_casey") -> str:
    """A bank `username` connected through ``hearth link``, which then wants its member to sign
    in to it again, as a sync told of Plaid's ``ITEM_LOGIN_REQUIRED`` marks it."""
    before = set(items_of(world, username))
    connected = run(world, setup, sign_in(username), CONNECT, connects(world, bank), WAIT)
    assert final(connected)["outcome"] == "connected"
    (item_id,) = set(items_of(world, username)) - before
    wants_sign_in(world, item_id)
    return item_id


def wants_sign_in(world: World, item_id: str) -> None:
    world.plaid.require_login(item_id)
    conn = world.connect()
    try:
        Registry(conn).set_state(item_id, ItemState.LOGIN_REQUIRED, problem="ITEM_LOGIN_REQUIRED")
    finally:
        conn.close()


def item(world: World, item_id: str) -> Item:
    conn = world.connect()
    try:
        found = Registry(conn).item(item_id)
    finally:
        conn.close()
    assert found is not None
    return found


def bank_as_told(world: World, username: str, item_id: str) -> str:
    """The token `username` is told for the connection of `item_id`, as ``banks`` tells it."""
    conn = world.connect()
    try:
        member = members.find(conn, username)
        assert member is not None
        return bank(item_id, Viewer.of(conn, member.id))
    finally:
        conn.close()


def again(token: object, number: int = 2) -> dict[str, object]:
    return {"id": number, "act": "sign_in_again", "with": {"bank": token}}


def signs_in(
    world: World, *, public_token: bool = True
) -> Callable[[list[dict[str, object]]], None]:
    """The person signs in again at their bank in the browser, as Plaid then tells it."""
    return lambda told: world.plaid.hosted_sign_in_again(token_of(told), public_token=public_token)


@pytest.mark.parametrize("public_token", [True, False])
def test_a_bank_wanting_a_sign_in_is_signed_in_again_and_nothing_is_made(
    world: World, public_token: bool
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    before = books.standing(world.settings)
    sent = len(relay.sent)

    script = run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", item_id)),
        WAIT,
        signs_in(world, public_token=public_token),
        WAIT,
    )

    assert script.told[0] == {"id": 1, "outcome": "signed_in"}
    opening = script.told[1]
    assert opening["outcome"] == "opening"
    assert opening["resumed"] is False
    assert str(opening["url"]).startswith("https://plaid.demo.invalid/hosted/link-demo-")
    assert final(script) == {"id": 2, "outcome": "connected"}
    assert len(script.told) == 3
    signed = item(world, item_id)
    assert signed.state is ItemState.WORKING
    assert signed.problem is None
    assert signed.signed_in_at == world.clock()
    # No Item made, nothing exchanged, no connection used.
    assert items_of(world, "dana") == [item_id]
    paths = [path for path, _ in relay.sent[sent:]]
    assert paths.count("/link/token/create") == 1
    assert "/item/public_token/exchange" not in paths
    assert "/transactions/sync" not in paths
    (made,) = relay.link_requests()[-1:]
    assert made["hosted_link"] == {}
    assert str(made["access_token"]).startswith("access-")
    assert "products" not in made
    assert "redirect_uri" not in made
    with connector(world, setup, "dana") as mine:
        assert mine.overview().remaining == 9
    # The serving bridge sees it through what the books are computed from.
    assert books.standing(world.settings) != before
    assert not waiting(world, "dana")
    assert live_sessions(world, "dana") == 0


def test_a_bridge_approved_to_read_syncs_the_bank_signed_in_again(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", item_id)),
        signs_in(world),
        WAIT,
    )
    syncs = Refresher(
        world.settings,
        replace(setup, approval=Approval.of([Operation.READ])),
        world.bookkeeper,
        world.clock,
    )

    assert syncs.take_up()
    syncs.wait()

    synced = item(world, item_id)
    assert synced.state is ItemState.WORKING
    assert synced.last_synced_at == world.clock()
    # Synced since it was signed in again: nothing is left to take up.
    assert synced.signed_in_at is None
    assert not syncs.take_up()
    with Feed.open(world.settings.feed_database) as feed:
        assert len(feed.runs(item_id, now=world.clock())) == 1


@pytest.mark.parametrize(
    ("status", "code", "events", "told"),
    [
        ("requires_credentials", None, (), "closed"),
        ("requires_credentials", None, ("OPEN_OAUTH",), "left"),
        ("requires_credentials", "INSTITUTION_DOWN", (), "failed"),
    ],
)
def test_a_sign_in_that_ended_without_signing_in_is_told_how_and_changes_nothing(
    world: World, status: str, code: str | None, events: tuple[str, ...], told: str
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")

    def leaves(seen: list[dict[str, object]]) -> None:
        world.plaid.hosted_exit(token_of(seen), status=status, error_code=code, events=events)

    script = run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", item_id)),
        WAIT,
        leaves,
        WAIT,
    )

    assert final(script)["outcome"] == told
    if told != "closed":
        assert final(script)["code"] == code
    assert item(world, item_id).state is ItemState.LOGIN_REQUIRED
    assert item(world, item_id).signed_in_at is None
    assert not waiting(world, "dana")
    assert live_sessions(world, "dana") == 0


def test_a_sign_in_nobody_finished_expires(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    polls = (30 * 60) // int(HOSTED_POLL_SECONDS)

    script = run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", item_id)),
        *([WAIT] * (polls + 2)),
    )

    assert final(script) == {"id": 2, "outcome": "expired"}
    assert item(world, item_id).state is ItemState.LOGIN_REQUIRED
    assert not waiting(world, "dana")


def test_plaid_refusing_to_open_a_sign_in_is_told_failed_and_keeps_nothing(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    world.plaid.fail_next("/link/token/create", "INTERNAL_SERVER_ERROR")

    script = run(world, setup, sign_in("dana"), again(bank_as_told(world, "dana", item_id)))

    assert [t["outcome"] for t in script.told] == ["signed_in", "failed"]
    assert final(script)["code"] == "INTERNAL_SERVER_ERROR"
    assert item(world, item_id).state is ItemState.LOGIN_REQUIRED
    assert not waiting(world, "dana")
    assert live_sessions(world, "dana") == 0


def test_signing_in_again_unapproved_is_refused_before_any_plaid_call(world: World) -> None:
    _, linking = production(world)
    keyed(world, linking, "dana")
    item_id = needing_sign_in(world, linking, "dana")
    relay, setup = production(world, Approval.of([Operation.READ]))

    script = run(world, setup, sign_in("dana"), again(bank_as_told(world, "dana", item_id)))

    assert [t["outcome"] for t in script.told] == ["signed_in", "failed"]
    assert relay.sent == []
    assert not waiting(world, "dana")


def test_only_the_holder_may_sign_a_bank_in_again_and_anything_else_is_missing(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """Another member's connection, by the token told them or one made for the viewer, a
    removed connection, a forged token and no name at all are told alike, before Plaid is
    asked anything, and change nothing."""
    caplog.set_level(logging.INFO)
    relay, setup = production(world)
    keyed(world, setup, "dana")
    keyed(world, setup, "erin")
    danas = needing_sign_in(world, setup, "dana")
    erins = needing_sign_in(world, setup, "erin", "ins_blake")
    removed = needing_sign_in(world, setup, "dana", "ins_avery")
    conn = world.connect()
    try:
        Registry(conn).remove(removed, at=world.clock())
    finally:
        conn.close()
    sent = len(relay.sent)
    standing = books.standing(world.settings)

    named = [
        again(bank_as_told(world, "erin", erins)),
        again(bank_as_told(world, "dana", erins)),
        again(bank_as_told(world, "dana", removed)),
        again("A" * 16),
        again("not a token"),
        again(None),
        again(7),
        {"id": 2, "act": "sign_in_again", "with": None},
        {"id": 2, "act": "sign_in_again", "with": "K7QW2M4XRT5PZB3N"},
        {"id": 2, "act": "sign_in_again"},
        {"id": 2, "act": "sign_in_again", "with": {}},
        {
            "id": 2,
            "act": "sign_in_again",
            "with": {"bank": bank_as_told(world, "dana", danas), "x": 1},
        },
        {"id": 2, "act": "sign_in_again", "with": [bank_as_told(world, "dana", danas)]},
        {"id": 2, "act": "sign_in_again", "with": {"item_id": erins}},
    ]
    for asked in named:
        script = run(world, setup, sign_in("dana"), asked)
        assert script.told == [
            {"id": 1, "outcome": "signed_in"},
            {"id": 2, "outcome": "missing"},
        ], asked
        assert live_sessions(world, "dana") == 0

    assert len(relay.sent) == sent
    assert books.standing(world.settings) == standing
    assert item(world, erins).state is ItemState.LOGIN_REQUIRED
    assert item(world, danas).state is ItemState.LOGIN_REQUIRED
    assert not waiting(world, "dana")
    assert not waiting(world, "erin")
    # The holder alone, with the token told to them.
    mine = run(
        world,
        setup,
        sign_in("erin"),
        again(bank_as_told(world, "erin", erins)),
        signs_in(world),
        WAIT,
    )
    assert final(mine) == {"id": 2, "outcome": "connected"}


def test_the_connector_conceals_a_connection_that_is_not_the_viewers_own(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    keyed(world, setup, "erin")
    erins = needing_sign_in(world, setup, "erin")

    with connector(world, setup, "dana") as mine:
        for named in (erins, "item-nowhere"):
            with pytest.raises(Concealed):
                mine.start_hosted(item_id=named)
    assert not waiting(world, "dana")
    assert not waiting(world, "erin")


# One session at a time, never resumed as another.


def left_open(world: World, setup: PlaidSetup, username: str, act: dict[str, object]) -> str:
    """`username` starts `act` and quits while Link is still open: its address."""
    script = run(world, setup, sign_in(username), act)
    assert script.told[1]["outcome"] == "opening"
    assert waiting(world, username)
    return url_of(script.told)


def test_a_sign_in_left_open_is_resumed_for_the_same_bank_alone(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    first = needing_sign_in(world, setup, "dana")
    second = needing_sign_in(world, setup, "dana", "ins_blake")
    url = left_open(world, setup, "dana", again(bank_as_told(world, "dana", first)))
    sent = len(relay.sent)

    # Neither a new connection nor another bank's sign-in crosses into it.
    for crossing in (CONNECT, again(bank_as_told(world, "dana", second))):
        script = run(world, setup, sign_in("dana"), crossing)
        assert script.told == [{"id": 1, "outcome": "signed_in"}, {"id": 2, "outcome": "busy"}]
    assert len(relay.sent) == sent
    assert waiting(world, "dana")
    with connector(world, setup, "dana") as mine:
        assert mine.signing_in() == first
        assert mine.overview().waiting is False

    resumed = run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", first)),
        signs_in(world),
        WAIT,
    )

    assert resumed.told[1]["resumed"] is True
    assert url_of(resumed.told) == url
    assert final(resumed) == {"id": 2, "outcome": "connected"}
    assert "/link/token/create" not in [path for path, _ in relay.sent[sent:]]
    assert item(world, first).state is ItemState.WORKING
    assert item(world, second).state is ItemState.LOGIN_REQUIRED
    assert len(items_of(world, "dana")) == 2


def test_a_new_connection_left_open_is_never_resumed_as_a_sign_in(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    url = left_open(world, setup, "dana", CONNECT)
    sent = len(relay.sent)

    script = run(world, setup, sign_in("dana"), again(bank_as_told(world, "dana", item_id)))

    assert script.told == [{"id": 1, "outcome": "signed_in"}, {"id": 2, "outcome": "busy"}]
    assert len(relay.sent) == sent
    with connector(world, setup, "dana") as mine:
        assert mine.signing_in() is None
        assert mine.overview().waiting is True
    resumed = run(world, setup, sign_in("dana"), CONNECT, connects(world, "ins_blake"), WAIT)
    assert url_of(resumed.told) == url
    assert final(resumed) == {"id": 2, "outcome": "connected"}
    assert item(world, item_id).state is ItemState.LOGIN_REQUIRED


def test_a_session_of_the_other_kind_that_can_no_longer_succeed_is_forgotten(
    world: World,
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    left_open(world, setup, "dana", CONNECT)
    world.clock.advance(timedelta(hours=1, seconds=1))

    script = run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", item_id)),
        signs_in(world),
        WAIT,
    )

    assert script.told[1]["resumed"] is False
    assert final(script) == {"id": 2, "outcome": "connected"}
    assert not waiting(world, "dana")


def test_a_sign_in_waiting_on_a_removed_bank_is_forgotten_not_busy(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    left_open(world, setup, "dana", again(bank_as_told(world, "dana", item_id)))
    conn = world.connect()
    try:
        Registry(conn).remove(item_id, at=world.clock())
    finally:
        conn.close()
    with connector(world, setup, "dana") as mine:
        assert mine.signing_in() is None

    script = run(world, setup, sign_in("dana"), CONNECT, connects(world, "ins_blake"), WAIT)

    assert script.told[1]["resumed"] is False
    assert final(script) == {"id": 2, "outcome": "connected"}


def test_a_sign_in_another_process_finished_meanwhile_is_told_connected(world: World) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    with connector(world, setup, "dana") as mine:
        start = mine.start_hosted(item_id=item_id)
    assert start is not None
    assert start.item_id == item_id
    world.plaid.hosted_sign_in_again(start.link_token.reveal())
    with connector(world, setup, "dana") as mine:
        assert mine.follow_hosted(start, wait=lambda _s: False).ended is Ended.CONNECTED
    asked = len(relay.sent)

    with connector(world, setup, "dana") as later:
        followed = later.follow_hosted(start, wait=lambda _s: False)

    assert followed.ended is Ended.CONNECTED
    assert followed.item_id == item_id
    assert len(relay.sent) == asked


def test_while_a_sign_in_is_open_another_act_is_not_allowed(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    token = bank_as_told(world, "dana", item_id)

    script = run(
        world,
        setup,
        sign_in("dana"),
        again(token),
        again(token, 3),
        {"id": 4, "act": "connect"},
        {"id": 5, "ask": "banks"},
        signs_in(world),
        WAIT,
    )

    assert script.told[2] == {"id": 3, "outcome": "not_allowed"}
    assert script.told[3] == {"id": 4, "outcome": "not_allowed"}
    assert script.told[4] == {"id": 5, "answer": {"state": "missing"}}
    assert final(script) == {"id": 2, "outcome": "connected"}


def test_the_items_token_is_never_told_logged_or_stored_plain(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    conn = world.connect()
    try:
        access = TokenVault(conn, setup.keys()).get(item(world, item_id).member, item_id).reveal()
    finally:
        conn.close()

    script = run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", item_id)),
        signs_in(world),
        WAIT,
    )

    assert access not in json.dumps(script.told)
    assert item_id not in json.dumps(script.told)
    for record in caplog.records:
        assert access not in record.getMessage()
        assert token_of(script.told) not in record.getMessage()
    raw = world.settings.database.read_bytes()
    assert access.encode() not in raw


# On the stand-in.


def test_on_the_stand_in_signing_in_again_offers_the_one_bank(world: World) -> None:
    (casey,) = items_of(world, "casey")
    wants_sign_in(world, casey)
    found = item(world, casey)

    script = run(
        world,
        world.setup,
        sign_in("casey"),
        again(bank_as_told(world, "casey", casey)),
        {"id": 3, "choose": "ins_avery"},
        {"id": 4, "choose": found.institution_id},
        WAIT,
    )

    opening = script.told[1]
    assert "url" not in opening
    assert opening["banks"] == [{"name": found.institution, "id": found.institution_id}]
    assert script.told[2] == {"id": 3, "outcome": "missing"}
    assert script.told[3] == {"id": 4, "outcome": "chosen"}
    assert final(script) == {"id": 2, "outcome": "connected"}
    assert items_of(world, "casey") == [casey]
    assert item(world, casey).state is ItemState.WORKING


def test_on_the_stand_in_closing_a_sign_in_signs_in_nothing(world: World) -> None:
    (casey,) = items_of(world, "casey")
    wants_sign_in(world, casey)

    script = run(
        world,
        world.setup,
        sign_in("casey"),
        again(bank_as_told(world, "casey", casey)),
        {"id": 3, "choose": None},
    )

    assert final(script) == {"id": 2, "outcome": "closed"}
    assert item(world, casey).state is ItemState.LOGIN_REQUIRED


def test_the_demo_shows_a_bank_wanting_a_sign_in_that_hearth_link_signs_in_again(
    tmp_path: Path,
) -> None:
    """``hearth demo --bridge --from-zero --connected --needs-sign-in --dir`` beside ``hearth
    demo --link --dir``: each process its own stand-in, the bridge's syncing what the other
    signed in again."""
    from hearth import demo
    from hearth.config import Settings

    keys = demo.DemoKeys(tmp_path / demo.DEMO_KEYS)
    settings = Settings.in_directory(tmp_path / demo.DEMO_HOUSEHOLD)
    db.initialise(settings.database)
    conn = db.connect(settings.database)
    try:
        auth.create_member(
            conn,
            actor=None,
            username="founder",
            display_name="Founder",
            is_admin=True,
            password=password_of("founder"),
            now=datetime.now(UTC),
        )
    finally:
        conn.close()
    bridging = replace(
        demo.plaid_from_zero(lambda: datetime.now(UTC).astimezone().date(), keys),
        approval=Approval.of([Operation.READ]),
    )
    demo.connect_founder(settings, bridging, now=datetime.now(UTC), needs_sign_in=True)
    conn = db.connect(settings.database)
    try:
        founder = members.find(conn, "founder")
        assert founder is not None
        lakeside, pinecone = Registry(conn).items_of(founder.id)
        viewer = Viewer.of(conn, founder.id)
    finally:
        conn.close()
    assert lakeside.state is ItemState.WORKING
    assert pinecone.state is ItemState.LOGIN_REQUIRED
    assert pinecone.institution_id == "ins_pinecone"

    linking = demo.plaid_from_zero(lambda: datetime.now(UTC).astimezone().date(), keys)
    told: list[dict[str, object]] = []
    lines = [
        json.dumps(
            {"id": 1, "sign_in": {"username": "founder", "password": password_of("founder")}}
        ),
        json.dumps(again(bank(pinecone.item_id, viewer))),
        json.dumps({"id": 3, "choose": "ins_pinecone"}),
    ]
    Linker(
        settings,
        linking,
        lambda: datetime.now(UTC),
        stdin_lines(lines),
        lambda line: told.append(json.loads(line)),
    ).run()

    assert told[1]["banks"] == [{"name": pinecone.institution, "id": "ins_pinecone"}]
    assert told[-1] == {"id": 2, "outcome": "connected"}
    bookkeeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn),
        lambda: datetime.now(UTC),
    )
    syncs = Refresher(settings, bridging, bookkeeper, lambda: datetime.now(UTC))
    assert syncs.take_up()
    syncs.wait()
    conn = db.connect(settings.database)
    try:
        synced = Registry(conn).item(pinecone.item_id)
    finally:
        conn.close()
    assert synced is not None
    assert synced.state is ItemState.WORKING
    # Its sync finished, as only a finished sync clears it.
    assert synced.signed_in_at is None


def test_needs_sign_in_goes_with_connected_alone() -> None:
    from hearth import cli

    with pytest.raises(SystemExit):
        cli.main(["demo", "--bridge", "--from-zero", "--needs-sign-in"])


def test_the_banks_screen_names_the_viewers_own_banks_and_the_sign_in_waiting(
    world: World,
) -> None:
    from hearth.native.bridge import Bridge

    _, setup = production(world)
    keyed(world, setup, "dana")
    keyed(world, setup, "erin")
    first = needing_sign_in(world, setup, "dana")
    second = needing_sign_in(world, setup, "dana", "ins_blake")
    erins = needing_sign_in(world, setup, "erin", "ins_avery")
    left_open(world, setup, "dana", again(bank_as_told(world, "dana", first)))

    def banks_of(username: str) -> list[dict[str, object]]:
        door = Bridge(world.settings, world.bookkeeper, world.clock, None, None, None, setup)
        door.sign_in(username, password_of(username))
        answer = door.answer("banks")
        assert answer["state"] == "ready"
        setup_answer = door.answer("setup")
        # A sign-in waiting is no new connection waiting to be taken in.
        assert setup_answer["link_waiting"] is False
        found = answer["banks"]
        assert isinstance(found, list)
        return found

    danas = banks_of("dana")
    assert [(b["id"], b["needs_sign_in"], b["sign_in_waiting"]) for b in danas] == [
        (bank_as_told(world, "dana", first), True, True),
        (bank_as_told(world, "dana", second), True, False),
    ]
    (erin,) = banks_of("erin")
    assert (erin["id"], erin["sign_in_waiting"]) == (bank_as_told(world, "erin", erins), False)
    # Each member's token for a bank reads differently, and none is the Item's id.
    shown = json.dumps([danas, erin])
    for item_id in (first, second, erins):
        assert item_id not in shown
    assert bank_as_told(world, "erin", first) not in shown


# What the attack review found (pass 88).


def test_a_sign_in_again_given_null_never_opens_a_new_connection(world: World) -> None:
    """Which act it is comes from the act alone: given null, ``sign_in_again`` is missing, and
    the person choosing a bank in a window nothing opened connects nothing."""
    relay, setup = production(world)
    keyed(world, setup, "dana")
    needing_sign_in(world, setup, "dana")
    before = items_of(world, "dana")
    sent = len(relay.sent)

    script = run(
        world,
        setup,
        sign_in("dana"),
        {"id": 2, "act": "sign_in_again", "with": None},
        WAIT,
    )

    assert script.told == [{"id": 1, "outcome": "signed_in"}, {"id": 2, "outcome": "missing"}]
    assert len(relay.sent) == sent
    assert items_of(world, "dana") == before
    assert not waiting(world, "dana")


def test_a_second_follower_of_a_sign_in_another_took_the_end_of_changes_nothing(
    world: World,
) -> None:
    """Plaid keeps a finished session six hours and nothing is exchanged, so nothing would
    refuse a second follower: the row's claim is what says whose the end was."""
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    with connector(world, setup, "dana") as first:
        start = first.start_hosted(item_id=item_id)
    with connector(world, setup, "dana") as second:
        resumed = second.start_hosted(item_id=item_id)
    assert start is not None
    assert resumed is not None
    assert resumed.resumed
    waits: list[float] = []

    def meanwhile(seconds: float) -> bool:
        waits.append(seconds)
        if len(waits) > 1:
            return False
        # The person signs in, the first follower hears it and marks the bank working, and a
        # sync since is told the bank wants a sign-in again.
        world.plaid.hosted_sign_in_again(start.link_token.reveal())
        with connector(world, setup, "dana") as first:
            assert first.follow_hosted(start, wait=lambda _s: False).ended is Ended.CONNECTED
        wants_sign_in(world, item_id)
        return True

    with connector(world, setup, "dana") as second:
        followed = second.follow_hosted(resumed, wait=meanwhile)

    # Told how it ended, as a session another process finished is, and nothing changed.
    assert followed.ended is Ended.CONNECTED
    assert item(world, item_id).state is ItemState.LOGIN_REQUIRED
    assert not waiting(world, "dana")


def finishes_saying_nothing(world: World) -> Callable[[list[dict[str, object]]], None]:
    """The session finishes holding neither a public token nor Link's exit, and the bank still
    wants its member to sign in."""

    def finish(told: list[dict[str, object]]) -> None:
        token = token_of(told)
        world.plaid.hosted_sign_in_again(token, public_token=False)

    return finish


def test_a_sign_in_that_finished_saying_nothing_is_settled_by_the_items_own_status(
    world: World,
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    sent = len(relay.sent)

    script = run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", item_id)),
        finishes_saying_nothing(world),
        WAIT,
    )

    assert final(script) == {"id": 2, "outcome": "connected"}
    paths = [path for path, _ in relay.sent[sent:]]
    assert paths.count("/item/get") == 1
    assert "/item/public_token/exchange" not in paths
    assert item(world, item_id).state is ItemState.WORKING


@pytest.mark.parametrize("told_how", ["refused", "in its body"])
def test_a_sign_in_that_said_nothing_and_still_wants_one_is_closed(
    world: World, told_how: str
) -> None:
    """Never working on the absence of evidence: Plaid's word on the Item decides, whether it
    refuses the read for wanting a sign-in or tells it as the Item's own error."""
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")

    def still_wants_one(told: list[dict[str, object]]) -> None:
        world.plaid.hosted_sign_in_again(token_of(told), public_token=False)
        if told_how == "refused":
            world.plaid.require_login(item_id)
        else:
            world.plaid.report_item_error(item_id, "ITEM_LOGIN_REQUIRED")

    script = run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", item_id)),
        still_wants_one,
        WAIT,
    )

    assert final(script) == {"id": 2, "outcome": "closed"}
    assert item(world, item_id).state is ItemState.LOGIN_REQUIRED
    assert item(world, item_id).signed_in_at is None
    assert not waiting(world, "dana")


@pytest.mark.parametrize("told_how", ["refused", "in its body"])
def test_a_sign_in_that_said_nothing_and_plaid_cannot_say_is_failed_and_kept(
    world: World, told_how: str
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")

    def cannot_say(told: list[dict[str, object]]) -> None:
        world.plaid.hosted_sign_in_again(token_of(told), public_token=False)
        if told_how == "refused":
            world.plaid.fail_next("/item/get", "INTERNAL_SERVER_ERROR")
        else:
            world.plaid.report_item_error(item_id, "INSTITUTION_DOWN")

    script = run(
        world,
        setup,
        sign_in("dana"),
        again(bank_as_told(world, "dana", item_id)),
        cannot_say,
        WAIT,
    )

    ended = final(script)
    assert ended["outcome"] == "failed"
    assert ended["code"] == (
        "INTERNAL_SERVER_ERROR" if told_how == "refused" else "INSTITUTION_DOWN"
    )
    assert item(world, item_id).state is ItemState.LOGIN_REQUIRED
    assert item(world, item_id).signed_in_at is None
    # Kept, to be asked again by the next click while it can succeed.
    assert waiting(world, "dana")


def test_a_sign_in_that_said_nothing_unapproved_to_read_is_failed_and_kept(
    world: World,
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    with connector(world, setup, "dana") as mine:
        start = mine.start_hosted(item_id=item_id)
    assert start is not None
    world.plaid.hosted_sign_in_again(start.link_token.reveal(), public_token=False)
    sent = len(relay.sent)

    linking_only = replace(setup, approval=Approval.of([Operation.LINK]))
    with connector(world, linking_only, "dana") as mine:
        followed = mine.follow_hosted(start, wait=lambda _s: False)

    assert followed.ended is Ended.FAILED
    assert "/item/get" not in [path for path, _ in relay.sent[sent:]]
    assert item(world, item_id).state is ItemState.LOGIN_REQUIRED
    assert waiting(world, "dana")


def test_a_bank_that_wants_no_sign_in_is_told_not_needed_and_nothing_is_asked(
    world: World,
) -> None:
    relay, setup = production(world)
    keyed(world, setup, "dana")
    keyed(world, setup, "erin")
    working = needing_sign_in(world, setup, "dana")
    erins = needing_sign_in(world, setup, "erin", "ins_blake")
    conn = world.connect()
    try:
        Registry(conn).set_state(working, ItemState.WORKING)
        Registry(conn).set_state(erins, ItemState.WORKING)
    finally:
        conn.close()
    sent = len(relay.sent)

    mine = run(world, setup, sign_in("dana"), again(bank_as_told(world, "dana", working)))
    # Another member's bank that wants no sign-in is still missing: it is not the viewer's.
    theirs = run(world, setup, sign_in("dana"), again(bank_as_told(world, "erin", erins)))

    assert mine.told == [{"id": 1, "outcome": "signed_in"}, {"id": 2, "outcome": "not_needed"}]
    assert theirs.told == [{"id": 1, "outcome": "signed_in"}, {"id": 2, "outcome": "missing"}]
    assert len(relay.sent) == sent
    assert item(world, working).signed_in_at is None
    assert not waiting(world, "dana")
    with connector(world, setup, "dana") as connector_, pytest.raises(Refused) as refused:
        connector_.start_hosted(item_id=working)
    assert refused.value.reason is Refusal.NOT_NEEDED


def test_not_needed_is_told_before_any_session_waiting_is_looked_at(world: World) -> None:
    """Asked before the member's session is: a bank that wants no sign-in is `not_needed`
    even while a new connection waits, never `busy`, and the waiting session is left as it is."""
    relay, setup = production(world)
    keyed(world, setup, "dana")
    working = needing_sign_in(world, setup, "dana")
    conn = world.connect()
    try:
        Registry(conn).set_state(working, ItemState.WORKING)
    finally:
        conn.close()
    url = left_open(world, setup, "dana", CONNECT)
    sent = len(relay.sent)

    script = run(world, setup, sign_in("dana"), again(bank_as_told(world, "dana", working)))

    assert script.told == [{"id": 1, "outcome": "signed_in"}, {"id": 2, "outcome": "not_needed"}]
    assert len(relay.sent) == sent
    assert waiting(world, "dana")
    resumed = run(world, setup, sign_in("dana"), CONNECT)
    assert url_of(resumed.told) == url


def test_a_bank_signed_in_another_way_while_a_click_waited_on_the_lock_is_not_needed(
    world: World,
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    stale = item(world, item_id)
    conn = world.connect()
    try:
        Registry(conn).set_state(item_id, ItemState.WORKING)
    finally:
        conn.close()

    with connector(world, setup, "dana") as mine, pytest.raises(Refused) as refused:
        mine._open_hosted(stale)

    assert refused.value.reason is Refusal.NOT_NEEDED
    assert not waiting(world, "dana")


def test_a_bank_removed_while_a_click_waited_on_the_lock_is_concealed(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    stale = item(world, item_id)
    conn = world.connect()
    try:
        Registry(conn).remove(item_id, at=world.clock())
    finally:
        conn.close()

    with connector(world, setup, "dana") as mine, pytest.raises(Concealed):
        mine._open_hosted(stale)
    assert not waiting(world, "dana")


def test_a_waiting_sign_in_of_a_removed_bank_is_never_resumed(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    left_open(world, setup, "dana", again(bank_as_told(world, "dana", item_id)))
    conn = world.connect()
    try:
        Registry(conn).remove(item_id, at=world.clock())
    finally:
        conn.close()

    with connector(world, setup, "dana") as mine:
        row = mine._hosted_row()
        assert row is not None
        assert mine._waiting(row) is None
    assert not waiting(world, "dana")


@pytest.mark.parametrize("act", ["connect", "sign_in_again"])
def test_a_waiting_session_that_can_no_longer_succeed_is_not_shown_waiting(
    world: World, act: str
) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    left_open(
        world,
        setup,
        "dana",
        CONNECT if act == "connect" else again(bank_as_told(world, "dana", item_id)),
    )
    with connector(world, setup, "dana") as mine:
        assert (mine.overview().waiting, mine.signing_in()) == (
            (True, None) if act == "connect" else (False, item_id)
        )

    world.clock.advance(timedelta(hours=1, seconds=1))

    with connector(world, setup, "dana") as mine:
        assert mine.overview().waiting is False
        assert mine.signing_in() is None


def test_a_waiting_sign_in_of_a_bank_working_again_is_not_shown_waiting(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    item_id = needing_sign_in(world, setup, "dana")
    left_open(world, setup, "dana", again(bank_as_told(world, "dana", item_id)))
    conn = world.connect()
    try:
        Registry(conn).set_state(item_id, ItemState.WORKING)
    finally:
        conn.close()

    with connector(world, setup, "dana") as mine:
        assert mine.signing_in() is None
    # Nor does it keep a new connection waiting: it can no longer succeed.
    script = run(world, setup, sign_in("dana"), CONNECT, connects(world, "ins_blake"), WAIT)
    assert script.told[1]["resumed"] is False
    assert final(script) == {"id": 2, "outcome": "connected"}


def test_hearth_link_names_a_bank_only_among_the_viewers_own_connections(world: World) -> None:
    """``Linker._named`` on its own, not masked by the connector's own check."""
    _, setup = production(world)
    keyed(world, setup, "dana")
    keyed(world, setup, "erin")
    danas = needing_sign_in(world, setup, "dana")
    erins = needing_sign_in(world, setup, "erin", "ins_blake")
    removed = needing_sign_in(world, setup, "dana", "ins_avery")
    conn = world.connect()
    try:
        Registry(conn).remove(removed, at=world.clock())
        dana = members.find(conn, "dana")
        assert dana is not None
        view = Disclosure.load(conn, dana, world.bookkeeper.status)
        linker = Linker(world.settings, setup, world.clock, lambda _t: END, lambda _l: None)

        def named(token: object) -> str | None:
            return linker._named(conn, view, dana, {"bank": token})

        assert named(bank_as_told(world, "dana", danas)) == danas
        assert named(bank_as_told(world, "dana", erins)) is None
        assert named(bank_as_told(world, "erin", erins)) is None
        assert named(bank_as_told(world, "erin", danas)) is None
        assert named(bank_as_told(world, "dana", removed)) is None
    finally:
        conn.close()
