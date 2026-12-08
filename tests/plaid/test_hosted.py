"""Plaid's Hosted Link, as the client asks for it and reads it, as the stand-in answers it, and
the bridge's taking up a connection another process made."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from hearth.plaid.approval import Approval, Operation
from hearth.plaid.client import Credentials, Environment, Institution, PlaidClient
from hearth.plaid.fake import DEMO_INSTITUTIONS, FakePlaid
from hearth.plaid.feed import Feed
from hearth.plaid.registry import History, ItemState, Registry
from hearth.plaid.setup import STAND_IN_APPROVAL
from hearth.plaid.sync import CHECKING_FOR, FIRST_CHECK, check_waits
from hearth.refresh import Refresher
from hearth.vault.secret import Secret
from tests.conftest import World, link
from tests.plaid.conftest import CLIENT_ID, SECRET
from tests.plaid.test_client import Recorder, production

LINK = Approval.of([Operation.LINK])
TOKEN = Secret("link-production-synthetic-0000")


def answered(*sessions: dict[str, object]) -> Recorder:
    return Recorder(
        body={
            "link_token": "link-production-synthetic-0000",
            "expiration": "2026-10-18T12:30:00Z",
            "link_sessions": list(sessions),
            "request_id": "req1",
        }
    )


def test_a_hosted_link_token_asks_for_hosted_link_and_no_redirect() -> None:
    transport = Recorder(
        body={
            "link_token": "link-production-synthetic-0000",
            "hosted_link_url": "https://hosted.plaid.com/link/synthetic",
            "expiration": "2026-10-18T12:30:00Z",
        }
    )

    hosted = production(transport, LINK).create_hosted_link(
        user="hearth-member-1", days_requested=730
    )

    ((url, sent),) = transport.sent
    assert url == "https://production.plaid.com/link/token/create"
    assert sent["hosted_link"] == {}
    assert "redirect_uri" not in sent
    assert sent["transactions"] == {"days_requested": 730}
    assert hosted.url.reveal() == "https://hosted.plaid.com/link/synthetic"
    assert hosted.token.reveal() == "link-production-synthetic-0000"
    assert hosted.expires == datetime(2026, 10, 18, 12, 30, tzinfo=UTC)
    assert "synthetic" not in repr(hosted)


def test_a_session_that_connected_gives_its_public_token() -> None:
    transport = answered(
        {
            "link_session_id": "s1",
            "started_at": "2026-10-18T12:00:00Z",
            "finished_at": "2026-10-18T12:05:00Z",
            "results": {
                "item_add_results": [
                    {
                        "public_token": "public-production-synthetic",
                        "institution": {"name": "Gryphon Mutual", "institution_id": "ins_1"},
                    }
                ]
            },
        }
    )

    session = production(transport, LINK).link_session(TOKEN)

    ((url, sent),) = transport.sent
    assert url == "https://production.plaid.com/link/token/get"
    assert sent["link_token"] == TOKEN.reveal()
    assert session.public_token == Secret("public-production-synthetic")
    assert session.institution is not None
    assert session.institution.name == "Gryphon Mutual"
    assert "public-production" not in repr(session)


def test_the_older_on_success_still_gives_its_public_token() -> None:
    transport = answered(
        {
            "link_session_id": "s1",
            "finished_at": "2026-10-18T12:05:00Z",
            "results": None,
            "on_success": {
                "public_token": "public-production-older",
                "metadata": {"institution": {"name": "Older", "institution_id": "ins_2"}},
            },
        }
    )

    session = production(transport, LINK).link_session(TOKEN)

    assert session.public_token == Secret("public-production-older")
    assert session.institution is not None
    assert session.institution.id == "ins_2"


def test_every_bank_of_every_session_comes_with_its_own_institution() -> None:
    def added(token: str, name: str, institution_id: str) -> dict[str, object]:
        return {
            "public_token": token,
            "institution": {"name": name, "institution_id": institution_id},
        }

    transport = answered(
        {
            "link_session_id": "s1",
            "finished_at": "2026-10-18T12:05:00Z",
            "results": {
                "item_add_results": [
                    added("public-production-a", "Gryphon Mutual", "ins_1"),
                    added("public-production-b", "Wyvern Savings", "ins_2"),
                ]
            },
        },
        {
            "link_session_id": "s2",
            "finished_at": "2026-10-18T12:09:00Z",
            "results": None,
            "on_success": {
                "public_token": "public-production-c",
                "metadata": {"institution": {"name": "Older", "institution_id": "ins_3"}},
            },
        },
        {
            "link_session_id": "s3",
            "finished_at": "2026-10-18T12:10:00Z",
            "results": {
                "item_add_results": [added("public-production-a", "Gryphon Mutual", "ins_1")]
            },
        },
    )

    session = production(transport, LINK).link_session(TOKEN)

    assert [(a.public_token.reveal(), a.institution) for a in session.added] == [
        ("public-production-a", Institution("ins_1", "Gryphon Mutual")),
        ("public-production-b", Institution("ins_2", "Wyvern Savings")),
        ("public-production-c", Institution("ins_3", "Older")),
    ]
    assert "public-production" not in repr(session)


def test_a_session_that_ended_without_a_bank_says_why_in_codes_alone() -> None:
    transport = answered(
        {
            "link_session_id": "s1",
            "finished_at": "2026-10-18T12:05:00Z",
            "exit": {
                "error": {
                    "error_type": "INSTITUTION_ERROR",
                    "error_code": "INSTITUTION_DOWN",
                    "error_message": "free text that is never read",
                    "request_id": "req9",
                },
                "metadata": {"status": "requires_oauth", "institution": None},
            },
            "events": [{"event_name": "OPEN_OAUTH"}],
        }
    )

    session = production(transport, LINK).link_session(TOKEN)

    assert session.finished
    assert session.public_token is None
    assert (session.error_type, session.error_code) == ("INSTITUTION_ERROR", "INSTITUTION_DOWN")
    assert session.status == "requires_oauth"
    assert session.at_bank
    assert session.request_id == "req9"
    assert "free text" not in repr(session)


@pytest.mark.parametrize(
    "sessions",
    [[], [{"link_session_id": "s1", "started_at": "2026-10-18T12:00:00Z", "finished_at": None}]],
)
def test_a_session_not_ended_is_not_finished(sessions: list[dict[str, object]]) -> None:
    session = production(answered(*sessions), LINK).link_session(TOKEN)

    assert not session.finished
    assert session.public_token is None
    assert session.expires == datetime(2026, 10, 18, 12, 30, tzinfo=UTC)


def test_another_stand_in_of_the_same_demo_takes_up_an_item_it_did_not_make() -> None:
    """``hearth link`` exchanges through a stand-in of its own process; the demo's bridge, whose
    own stand-in never saw the Item, syncs it."""
    credentials = Credentials(Secret(CLIENT_ID), Secret(SECRET), Environment.DEMO)
    linking = FakePlaid(DEMO_INSTITUTIONS, today=lambda: date(2026, 10, 18), accept_any_keys=True)
    serving = FakePlaid(DEMO_INSTITUTIONS, today=lambda: date(2026, 10, 18), accept_any_keys=True)
    made = PlaidClient(credentials, STAND_IN_APPROVAL, linking)
    hosted = made.create_hosted_link(user="hearth-member-1", days_requested=730)
    linking.hosted_connect(hosted.token.reveal(), "ins_lakeside")
    session = made.link_session(hosted.token)
    assert session.public_token is not None
    exchanged = made.exchange(session.public_token)

    synced = PlaidClient(credentials, STAND_IN_APPROVAL, serving)
    details = synced.item(exchanged.access_token)

    assert details.item_id == exchanged.item_id
    assert details.institution.id == "ins_lakeside"
    assert [a.name for a in synced.accounts(exchanged.access_token)] == ["Checking", "Savings"]
    assert serving.items() == [exchanged.item_id]
    # A token it cannot read, or one for an Item it removed, is never taken up.
    unknown = Secret("access-demo-zzz.ins_nowhere.730.2026-10-18")
    with pytest.raises(Exception, match="INVALID_ACCESS_TOKEN"):
        synced.item(unknown)
    synced_remover = PlaidClient(
        credentials, Approval.of([Operation.REMOVE, Operation.READ]), serving
    )
    synced_remover.remove(exchanged.access_token)
    with pytest.raises(Exception, match="INVALID_ACCESS_TOKEN"):
        synced.item(exchanged.access_token)


def test_the_stand_in_tells_how_a_hosted_session_stands() -> None:
    now = datetime(2026, 10, 18, 12, tzinfo=UTC)
    fake = FakePlaid(DEMO_INSTITUTIONS, today=lambda: now.date(), now=lambda: now)
    fake.register_client(CLIENT_ID, SECRET)
    credentials = Credentials(Secret(CLIENT_ID), Secret(SECRET), Environment.DEMO)
    client = PlaidClient(credentials, STAND_IN_APPROVAL, fake)
    hosted = client.create_hosted_link(user="hearth-member-1", days_requested=730)

    assert hosted.expires == now + timedelta(minutes=30)
    assert client.link_session(hosted.token).finished is False
    fake.hosted_open(hosted.token.reveal())
    assert client.link_session(hosted.token).finished is False
    fake.hosted_exit(hosted.token.reveal(), status="requires_credentials")
    ended = client.link_session(hosted.token)
    assert ended.finished
    assert ended.public_token is None
    with pytest.raises(Exception, match="INVALID_LINK_TOKEN"):
        client.link_session(Secret("link-demo-unknown"))


# The bridge takes up what ``hearth link`` connected.


def recorded(world: World, username: str) -> str:
    """An Item `username` connected that is recorded and was never synced, as ``hearth link``
    leaves one."""
    with world.connector(username) as connector:
        start = connector.start_link(served_at="http://testserver")
        token = world.plaid.public_token(start.link_token, "ins_casey")
        return connector.finish_link(Secret(token), "", first_sync=False)


def runs_of(world: World, item_id: str) -> int:
    with Feed.open(world.settings.feed_database) as feed:
        return len(feed.runs(item_id, now=world.clock()))


def test_a_bridge_approved_to_read_syncs_a_connection_another_process_made(
    world: World,
) -> None:
    item_id = recorded(world, "blake")
    assert runs_of(world, item_id) == 0
    syncs = Refresher(
        world.settings,
        replace(world.setup, approval=Approval.of([Operation.READ])),
        world.bookkeeper,
        world.clock,
    )

    assert syncs.take_up()
    syncs.wait()
    assert runs_of(world, item_id) == 1
    # Not due again until the first wait has passed, and then asked again.
    assert not syncs.take_up()
    world.clock.advance(FIRST_CHECK)
    assert syncs.take_up()
    syncs.wait()
    assert runs_of(world, item_id) == 2


def test_a_connection_whose_history_is_in_is_not_followed(world: World) -> None:
    item_id = link(world, "blake", "ins_casey")
    world.plaid.history_ready(item_id)
    syncs = Refresher(
        world.settings,
        replace(world.setup, approval=Approval.of([Operation.READ])),
        world.bookkeeper,
        world.clock,
    )
    syncs.start()
    syncs.wait()
    conn = world.connect()
    try:
        assert all(item.history is History.COMPLETE for item in Registry(conn).all_items())
    finally:
        conn.close()

    assert not syncs.take_up()


@pytest.mark.parametrize("approved", [[], [Operation.HOLDINGS]])
def test_a_bridge_not_approved_to_read_takes_up_nothing(
    world: World, approved: list[Operation]
) -> None:
    item_id = recorded(world, "blake")
    syncs = Refresher(
        world.settings,
        replace(world.setup, approval=Approval.of(approved)),
        world.bookkeeper,
        world.clock,
    )

    assert not syncs.take_up()
    stop = syncs.follow_new(every=0.01)
    stop.set()
    assert runs_of(world, item_id) == 0


def test_a_member_connected_without_a_first_sync_shows_as_connected(world: World) -> None:
    item_id = recorded(world, "blake")

    with world.connector("blake") as connector:
        found = [item for item in connector.overview().items if item.item_id == item_id]

    assert len(found) == 1
    assert found[0].last_run is None


# Signing an Item in again through Hosted Link (update mode).


def test_an_update_mode_hosted_token_sends_the_items_token_and_asks_for_nothing_new() -> None:
    transport = Recorder(
        body={
            "link_token": "link-production-synthetic-0000",
            "hosted_link_url": "https://hosted.plaid.com/link/synthetic",
            "expiration": "2026-10-18T12:30:00Z",
        }
    )

    production(transport, LINK).create_hosted_link(
        user="hearth-member-1",
        days_requested=730,
        access_token=Secret("access-production-synthetic"),
    )

    ((_, sent),) = transport.sent
    assert sent["hosted_link"] == {}
    assert sent["access_token"] == "access-production-synthetic"
    # Update mode keeps the Item as it was made: no products, and no history asked for again.
    assert "products" not in sent
    assert "optional_products" not in sent
    assert "transactions" not in sent
    assert "redirect_uri" not in sent


@pytest.mark.parametrize(
    ("session", "exited"),
    [
        ({"link_session_id": "s1", "finished_at": "2026-10-18T12:05:00Z"}, False),
        (
            {
                "link_session_id": "s1",
                "finished_at": "2026-10-18T12:05:00Z",
                "results": None,
                "exit": None,
            },
            False,
        ),
        (
            {
                "link_session_id": "s1",
                "finished_at": "2026-10-18T12:05:00Z",
                "exit": {"error": None, "metadata": {"status": "requires_credentials"}},
            },
            True,
        ),
        (
            {
                "link_session_id": "s1",
                "finished_at": "2026-10-18T12:05:00Z",
                "on_exit": {"error": None, "metadata": {"status": "requires_credentials"}},
            },
            True,
        ),
    ],
)
def test_a_session_that_finished_says_whether_it_holds_links_exit(
    session: dict[str, object], exited: bool
) -> None:
    found = production(answered(session), LINK).link_session(TOKEN)

    assert found.finished
    assert found.public_token is None
    assert found.exited is exited


def stand_in_client(fake: FakePlaid) -> PlaidClient:
    credentials = Credentials(Secret(CLIENT_ID), Secret(SECRET), Environment.DEMO)
    return PlaidClient(credentials, STAND_IN_APPROVAL, fake)


def test_the_stand_in_signs_an_item_in_again_through_hosted_link() -> None:
    now = datetime(2026, 10, 18, 12, tzinfo=UTC)
    fake = FakePlaid(DEMO_INSTITUTIONS, today=lambda: now.date(), now=lambda: now)
    fake.register_client(CLIENT_ID, SECRET)
    client = stand_in_client(fake)
    new = client.create_hosted_link(user="hearth-member-1", days_requested=730)
    fake.hosted_connect(new.token.reveal(), "ins_lakeside")
    session = client.link_session(new.token)
    assert session.public_token is not None
    item = client.exchange(session.public_token)
    fake.require_login(item.item_id)
    with pytest.raises(Exception, match="ITEM_LOGIN_REQUIRED"):
        client.accounts(item.access_token)
    # A new connection's token is never one to sign in again with.
    with pytest.raises(KeyError):
        fake.hosted_sign_in_again(new.token.reveal())

    again = client.create_hosted_link(
        user="hearth-member-1", days_requested=730, access_token=item.access_token
    )
    assert client.link_session(again.token).finished is False
    fake.hosted_sign_in_again(again.token.reveal())

    signed = client.link_session(again.token)
    assert signed.finished
    assert signed.public_token is not None
    assert not signed.exited
    assert [a.name for a in client.accounts(item.access_token)] == ["Checking", "Savings"]
    # What it returns is never exchanged: there is nothing to exchange it for.
    with pytest.raises(Exception, match="INVALID_PUBLIC_TOKEN"):
        client.exchange(signed.public_token)
    assert fake.items() == [item.item_id]


def test_the_stand_in_signs_in_again_without_a_public_token_when_asked() -> None:
    fake = FakePlaid(DEMO_INSTITUTIONS, today=lambda: date(2026, 10, 18))
    fake.register_client(CLIENT_ID, SECRET)
    client = stand_in_client(fake)
    new = client.create_hosted_link(user="hearth-member-1", days_requested=730)
    fake.hosted_connect(new.token.reveal(), "ins_lakeside")
    first = client.link_session(new.token).public_token
    assert first is not None
    item = client.exchange(first)
    again = client.create_hosted_link(
        user="hearth-member-1", days_requested=730, access_token=item.access_token
    )

    fake.hosted_sign_in_again(again.token.reveal(), public_token=False)

    signed = client.link_session(again.token)
    assert signed.finished
    assert signed.public_token is None
    assert not signed.exited


def test_another_stand_in_of_the_same_demo_signs_in_again_an_item_it_did_not_make() -> None:
    """``hearth demo --link`` signs in again, through a stand-in of its own process, an Item
    the demo's bridge made."""
    credentials = Credentials(Secret(CLIENT_ID), Secret(SECRET), Environment.DEMO)
    serving = FakePlaid(DEMO_INSTITUTIONS, today=lambda: date(2026, 10, 18), accept_any_keys=True)
    linking = FakePlaid(DEMO_INSTITUTIONS, today=lambda: date(2026, 10, 18), accept_any_keys=True)
    made = PlaidClient(credentials, STAND_IN_APPROVAL, serving)
    hosted = made.create_hosted_link(user="hearth-member-1", days_requested=730)
    serving.hosted_connect(hosted.token.reveal(), "ins_lakeside")
    public = made.link_session(hosted.token).public_token
    assert public is not None
    item = made.exchange(public)

    signing = PlaidClient(credentials, STAND_IN_APPROVAL, linking)
    again = signing.create_hosted_link(
        user="hearth-member-1", days_requested=730, access_token=item.access_token
    )
    linking.hosted_sign_in_again(again.token.reveal())

    assert signing.link_session(again.token).finished
    assert linking.items() == [item.item_id]
    # A token neither knows is refused, as Plaid refuses one.
    with pytest.raises(Exception, match="INVALID_ACCESS_TOKEN"):
        signing.create_hosted_link(
            user="hearth-member-1",
            days_requested=730,
            access_token=Secret("access-demo-zzz.ins_nowhere.730.2026-10-18"),
        )


# The bridge takes up a connection ``hearth link`` signed in again.


def signed_in_again(world: World, item_id: str) -> None:
    """The member signed `item_id` in again from the app, as ``hearth link`` records it."""
    conn = world.connect()
    try:
        assert Registry(conn).signed_in_again(item_id, at=world.clock())
    finally:
        conn.close()


def reading(world: World) -> Refresher:
    return Refresher(
        world.settings,
        replace(world.setup, approval=Approval.of([Operation.READ])),
        world.bookkeeper,
        world.clock,
    )


def test_a_bridge_approved_to_read_syncs_a_connection_signed_in_again_once(world: World) -> None:
    item_id = link(world, "blake", "ins_casey")
    world.plaid.history_ready(item_id)
    syncs = reading(world)
    syncs.start()
    syncs.wait()
    before = runs_of(world, item_id)
    assert not syncs.take_up()
    world.clock.advance(timedelta(days=3))

    signed_in_again(world, item_id)

    assert syncs.take_up()
    syncs.wait()
    assert runs_of(world, item_id) == before + 1
    # Synced since: nothing more to take up, however long it waits.
    world.clock.advance(FIRST_CHECK)
    assert not syncs.take_up()


def test_a_connection_signed_in_again_that_still_wants_a_sign_in_is_not_asked_again(
    world: World,
) -> None:
    item_id = link(world, "blake", "ins_casey")
    world.plaid.history_ready(item_id)
    world.clock.advance(timedelta(days=3))
    signed_in_again(world, item_id)
    world.plaid.require_login(item_id)
    syncs = reading(world)

    assert syncs.take_up()
    syncs.wait()
    asked = len(world.plaid.calls)
    world.clock.advance(FIRST_CHECK)

    # The sync marked it as wanting a sign-in again, which nothing syncs.
    assert not syncs.take_up()
    assert len(world.plaid.calls) == asked


def test_a_removed_connection_is_never_signed_in_again(world: World) -> None:
    item_id = link(world, "blake", "ins_casey")
    conn = world.connect()
    try:
        Registry(conn).remove(item_id, at=world.clock())
        assert not Registry(conn).signed_in_again(item_id, at=world.clock())
        found = Registry(conn).item(item_id)
    finally:
        conn.close()
    assert found is not None
    assert found.signed_in_at is None


def test_a_connection_signed_in_again_is_taken_up_for_six_hours_and_no_longer(
    world: World,
) -> None:
    item_id = link(world, "blake", "ins_casey")
    world.plaid.history_ready(item_id)
    syncs = reading(world)
    syncs.start()
    syncs.wait()
    world.clock.advance(timedelta(days=3))
    signed_in_again(world, item_id)
    asked = len(world.plaid.calls)

    world.clock.advance(CHECKING_FOR)

    assert not syncs.take_up()
    assert len(world.plaid.calls) == asked
    world.clock.advance(-timedelta(seconds=1))
    assert syncs.take_up()


def test_a_connection_signed_in_again_that_wants_a_sign_in_once_more_is_not_taken_up(
    world: World,
) -> None:
    item_id = link(world, "blake", "ins_casey")
    world.plaid.history_ready(item_id)
    syncs = reading(world)
    syncs.start()
    syncs.wait()
    world.clock.advance(timedelta(days=3))
    signed_in_again(world, item_id)
    conn = world.connect()
    try:
        Registry(conn).set_state(item_id, ItemState.LOGIN_REQUIRED, problem="ITEM_LOGIN_REQUIRED")
    finally:
        conn.close()

    assert not syncs.take_up()


def test_syncs_of_a_connection_signed_in_again_that_keep_failing_are_bounded(
    world: World,
) -> None:
    """Polled every minute for seven hours with Plaid out of reach: no more syncs than the
    waits a new connection's follower keeps, then none."""
    item_id = link(world, "blake", "ins_casey")
    world.plaid.history_ready(item_id)
    syncs = reading(world)
    syncs.start()
    syncs.wait()
    world.clock.advance(timedelta(days=3))
    signed_in_again(world, item_id)
    world.plaid.unreachable = True
    started = 0

    for _minute in range(7 * 60):
        if syncs.take_up():
            started += 1
            syncs.wait()
        world.clock.advance(timedelta(minutes=1))

    assert 1 <= started <= len(list(check_waits())) + 1


def test_the_items_own_error_is_read_by_its_code_alone() -> None:
    transport = Recorder(
        body={
            "item": {
                "item_id": "item-synthetic",
                "institution_id": "ins_1",
                "error": {
                    "error_type": "ITEM_ERROR",
                    "error_code": "ITEM_LOGIN_REQUIRED",
                    "error_message": "free text that is never read",
                },
            },
            "request_id": "req1",
        }
    )
    reading_only = Approval.of([Operation.READ])

    details = production(transport, reading_only).item(Secret("access-production-synthetic"))

    assert details.error_code == "ITEM_LOGIN_REQUIRED"
    assert "free text" not in repr(details)
    working = Recorder(body={"item": {"item_id": "item-synthetic", "error": None}})
    assert production(working, reading_only).item(Secret("access-x")).error_code is None


def test_the_stand_in_tells_an_items_own_error_in_its_body() -> None:
    fake = FakePlaid(DEMO_INSTITUTIONS, today=lambda: date(2026, 10, 18))
    fake.register_client(CLIENT_ID, SECRET)
    client = stand_in_client(fake)
    new = client.create_hosted_link(user="hearth-member-1", days_requested=730)
    fake.hosted_connect(new.token.reveal(), "ins_lakeside")
    public = client.link_session(new.token).public_token
    assert public is not None
    item = client.exchange(public)
    assert client.item(item.access_token).error_code is None

    fake.report_item_error(item.item_id, "ITEM_LOGIN_REQUIRED")

    assert client.item(item.access_token).error_code == "ITEM_LOGIN_REQUIRED"
    fake.report_item_error(item.item_id, None)
    assert client.item(item.access_token).error_code is None
