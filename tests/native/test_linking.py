"""``hearth link``: one sign-in, one connection through Plaid's Hosted Link, then gone.

Every run here speaks the wire as the app would, line by line, against hearth's stand-in for
Plaid: as Plaid's own API (`Relay`), so approval is enforced as for a real Plaid account, or as
the stand-in the demo offers its invented banks through. Waiting between asks of Plaid is a
step of the script, which moves the test's clock; nothing here sleeps.
"""

import json
import logging
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path

import pytest

from hearth import auth, books, db, members
from hearth.disclosure import Concealed, Disclosure
from hearth.native.linking import END, Linked, Linker
from hearth.plaid.approval import Approval, Operation
from hearth.plaid.connector import (
    HOSTED_POLL_SECONDS,
    Connector,
    Ended,
    Refusal,
    Refused,
)
from hearth.plaid.feed import Feed
from hearth.plaid.registry import Registry
from hearth.plaid.setup import PlaidSetup
from hearth.vault.secret import Secret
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


def test_following_a_session_nobody_started_answers_as_missing(world: World) -> None:
    _, setup = production(world)
    keyed(world, setup, "dana")
    keyed(world, setup, "erin")
    with connector(world, setup, "dana") as mine:
        start = mine.start_hosted()
    with connector(world, setup, "erin") as theirs, pytest.raises(Concealed):
        theirs.follow_hosted(start, wait=lambda _seconds: False)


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
