"""Plaid's Hosted Link, as the client asks for it and reads it, as the stand-in answers it, and
the bridge's taking up a connection another process made."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from hearth.plaid.approval import Approval, Operation
from hearth.plaid.client import Credentials, Environment, Institution, PlaidClient
from hearth.plaid.fake import DEMO_INSTITUTIONS, FakePlaid
from hearth.plaid.feed import Feed
from hearth.plaid.registry import History, Registry
from hearth.plaid.setup import STAND_IN_APPROVAL
from hearth.plaid.sync import FIRST_CHECK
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
