"""Filing a connection's accounts, from the Mac app (`claim_accounts`) and from ``/connect/map``
alike, through ``Connector.confirm``: each new account claimed through ``accounts.claim_all``,
never audited, and the claim and every account's filing one transaction, so a failure of any
part leaves the household exactly as it was and the next try lands on the same names.
"""

import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from beancount.core.data import Open
from fastapi.testclient import TestClient

from hearth import accounts, audit, db, members
from hearth.audit import EventKind
from hearth.disclosure import Disclosure
from hearth.plaid.connector import NEW
from hearth.plaid.registry import Registry
from tests.conftest import FakeClock, World, build_world
from tests.native.test_first_run import choice, claim, plaid_ids, settled, whose
from tests.native.test_household import bridge


class Died(Exception):  # noqa: N818 - it names what happened, as `Concealed` does
    """Whatever stops a claim partway: the process killed, a disk full."""


def _activity(world: World, viewer: str) -> list[tuple[object, ...]]:
    """Every line of `viewer`'s Activity, as the page lists it."""
    conn = world.connect()
    try:
        member = members.find(conn, viewer)
        assert member is not None
        view = Disclosure.load(conn, member, world.bookkeeper.status)
        return [
            (
                line.at,
                line.kind.value,
                getattr(line.actor, "display_name", None),
                getattr(line.subject, "display_name", None),
                line.detail,
            )
            for line in view.activity(audit.all_events(conn))
        ]
    finally:
        conn.close()


def _two(tmp_path: Path, clock: FakeClock, extra: str = "") -> tuple[World, World]:
    for name in ("still", "moved"):
        (tmp_path / name).mkdir()
    return (
        build_world(tmp_path / "still", clock, extra=extra),
        build_world(tmp_path / "moved", clock, extra=extra),
    )


def test_filing_from_the_app_tells_an_admin_nothing_of_an_account_she_has_no_part_in(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Blake files his account as joint with Casey. Avery, the admin, owns neither side of it,
    and her Activity is the same whether he did or not: no line says the account exists."""
    still, moved = _two(tmp_path, clock)
    for world in (still, moved):
        rows = whose(bridge(world, "blake"))
    blake = bridge(moved, "blake")
    rows = whose(blake)
    done = claim(blake, *[(r["id"], choice(r, "Joint with Casey"), "Zq Owl fund") for r in rows])
    assert done == {"outcome": "claimed"}
    settled(moved)
    # Blake signed in as often in each.
    bridge(still, "blake")

    assert _activity(still, "avery") == _activity(moved, "avery")
    conn = moved.connect()
    try:
        assert not [e for e in audit.all_events(conn) if e.kind is EventKind.ACCOUNT_CLAIMED]
    finally:
        conn.close()


def _owners(world: World, *usernames: str) -> str:
    """The web mapping page's key for a choice of owners."""
    return ",".join(str(i) for i in sorted(world.member_ids[u] for u in usernames))


def _map(
    world: World,
    client: TestClient,
    filed: dict[str, tuple[str, str]],
    owners: tuple[str, ...],
) -> Any:
    """Post the mapping page as a member does: each account to `(target, new path)`, owned by
    `owners`, confirmed, taking the page's warning about near names once."""
    data: dict[str, str | list[str]] = {
        "csrf": world.csrf(client),
        "account": list(filed),
        "near": [],
    }
    for account_id, (target, path) in filed.items():
        data |= {
            f"target-{account_id}": target,
            f"path-{account_id}": path,
            f"name-{account_id}": "",
            f"owners-{account_id}": _owners(world, *owners),
            f"confirm-{account_id}": "1",
        }
    response = client.post("/connect/map", data=data)
    if response.status_code == 400:
        data["near"] = re.findall(
            r'<input type="hidden" name="near" value="([^"]+)">', response.text
        )
        response = client.post("/connect/map", data=data)
    return response


def _proposed(world: World, username: str) -> dict[str, str]:
    """Where hearth proposes each of `username`'s connected accounts goes."""
    with world.connector(username) as connector:
        return {
            row.account.account_id: row.chosen.ledger_account for row in connector.mapping().rows
        }


def _new(world: World, username: str) -> dict[str, tuple[str, str]]:
    return {i: (NEW, path) for i, path in _proposed(world, username).items()}


def test_filing_on_the_mapping_page_tells_an_admin_nothing_either(
    tmp_path: Path, clock: FakeClock
) -> None:
    still, moved = _two(tmp_path, clock)
    blakes = [w.signed_in("blake") for w in (still, moved)]
    avery = [w.signed_in("avery") for w in (still, moved)]
    for client in blakes:
        assert client.get("/connect/map").status_code == 200

    response = _map(moved, blakes[1], _new(moved, "blake"), ("blake", "casey"))

    assert response.status_code == 303, response.text
    settled(moved)
    pages = [_rows(client.get("/activity").text) for client in avery]
    assert pages[0] == pages[1]
    assert _activity(still, "avery") == _activity(moved, "avery")


def _rows(page: str) -> list[str]:
    return re.findall(r"<tr>.*?</tr>", page, flags=re.S)


def test_activity_says_truly_who_claimed_an_account_and_how(world: World) -> None:
    """The claims the log holds: one from the command line, which names nobody, and an admin's
    in the app, which names the admin. Each is told as it was made."""
    conn = world.connect()
    try:
        accounts.claim_all(
            conn,
            [accounts.Claim("Assets:Zq:Spare", "Spare", frozenset({world.member_ids["blake"]}))],
            now=world.clock(),
            audited=True,
        )
        accounts.claim_all(
            conn,
            [accounts.Claim("Assets:Zq:Other", "Other", frozenset({world.member_ids["blake"]}))],
            now=world.clock(),
            audited=True,
            by=world.member_ids["avery"],
        )
    finally:
        conn.close()

    page = world.signed_in("avery").get("/activity").text

    assert "An account was claimed for Blake from the command line" in page
    assert "An account was claimed for Blake by Avery" in page


def _serialised(world: World) -> bytes:
    """The app database as the next opening finds it, every byte of every page."""
    conn = sqlite3.connect(world.settings.database)
    try:
        return conn.serialize()
    finally:
        conn.close()


def _owned(world: World) -> dict[str, tuple[str, list[int]]]:
    conn = world.connect()
    try:
        owners: dict[str, list[int]] = {}
        for row in conn.execute("SELECT account_id, member_id FROM account_owners"):
            owners.setdefault(row["account_id"], []).append(row["member_id"])
        return {
            row["ledger_account"]: (row["name"], sorted(owners.get(row["id"], [])))
            for row in conn.execute("SELECT * FROM accounts")
        }
    finally:
        conn.close()


def _filed(world: World) -> dict[str, str | None]:
    conn = world.connect()
    try:
        registry = Registry(conn)
        return {
            a.account_id: a.hearth_account
            for item in registry.all_items()
            for a in registry.accounts_of(item.item_id)
        }
    finally:
        conn.close()


@contextmanager
def _failing(monkeypatch: pytest.MonkeyPatch, where: str, at: int) -> Iterator[None]:
    """Fail the `at`-th time a claim reaches `where`: a new account's rows (`register`), a
    connection's account filed (`confirm`), or the commit that ends them (`commit`)."""
    calls = 0

    def count() -> None:
        nonlocal calls
        calls += 1
        if calls == at:
            raise Died

    if where == "register":
        real_register = accounts.register

        def register(*arguments: Any, **keywords: Any) -> accounts.Account:
            count()
            return real_register(*arguments, **keywords)

        monkeypatch.setattr(accounts, "register", register)
    elif where == "confirm":
        real_confirm = Registry.confirm_within

        def confirm(self: Registry, *arguments: Any, **keywords: Any) -> None:
            count()
            real_confirm(self, *arguments, **keywords)

        monkeypatch.setattr(Registry, "confirm_within", confirm)
    else:
        real_transaction = db.transaction

        @contextmanager
        def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
            with real_transaction(conn):
                yield conn
                count()

        monkeypatch.setattr(accounts, "transaction", transaction)
    yield
    monkeypatch.undo()


POINTS = [("register", 1), ("register", 2), ("confirm", 1), ("confirm", 2), ("commit", 1)]


def _by_app(world: World) -> Callable[[], object]:
    door = bridge(world, "avery")
    rows = sorted(whose(door), key=lambda r: r["id"])
    chosen = [
        (rows[0]["id"], choice(rows[0], "Just Avery"), ""),
        (rows[1]["id"], choice(rows[1], "Joint with Blake"), "Zq Shared"),
    ]
    return lambda: claim(door, *chosen)


def _by_page(world: World) -> Callable[[], object]:
    client = world.signed_in("avery")
    filed = _new(world, "avery")
    return lambda: _map(world, client, filed, ("avery", "blake")).status_code


@pytest.mark.parametrize("by", [_by_app, _by_page], ids=["app", "page"])
@pytest.mark.parametrize(("where", "at"), POINTS)
def test_a_claim_that_fails_anywhere_leaves_nothing_and_the_retry_lands_the_same(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    by: Callable[[World], Callable[[], object]],
    where: str,
    at: int,
) -> None:
    proposed = _proposed(world, "avery")
    file = by(world)
    before = _serialised(world)

    with _failing(monkeypatch, where, at), pytest.raises(Died):
        file()

    assert _serialised(world) == before
    assert file() in ({"outcome": "claimed"}, 303)
    owned = _owned(world)
    assert set(proposed.values()) <= set(owned)
    filed = _filed(world)
    assert all(filed[i] is not None for i in plaid_ids(world, "avery"))
    settled(world)


@pytest.mark.parametrize("by", [_by_app, _by_page], ids=["app", "page"])
def test_a_claim_that_finds_the_database_busy_leaves_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch, by: Callable[[World], Callable[[], object]]
) -> None:
    file = by(world)
    before = _serialised(world)
    monkeypatch.setattr(db, "BUSY_FOR", 0.05)
    holder = db.connect(world.settings.database)
    try:
        holder.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            file()
        holder.execute("ROLLBACK")
    finally:
        holder.close()
    monkeypatch.undo()

    assert _serialised(world) == before
    assert file() in ({"outcome": "claimed"}, 303)


def test_the_mapping_page_files_and_claims_end_to_end(world: World) -> None:
    client = world.signed_in("avery")
    proposed = _proposed(world, "avery")

    response = _map(world, client, _new(world, "avery"), ("avery", "blake"))

    assert response.status_code == 303, response.text
    settled(world)
    owned = _owned(world)
    ids = sorted([world.member_ids["avery"], world.member_ids["blake"]])
    for path in proposed.values():
        assert owned[path][1] == ids
    rows = whose(bridge(world, "avery"))
    assert all(r["set"] and r["owners"] == "Joint with Blake" for r in rows)
    # Blake, an owner, sees them in his books; Casey, who is not, never does.
    assert all(not r["set"] for r in whose(bridge(world, "casey")))
    found = world.bookkeeper.status.books
    assert found is not None
    assert set(proposed.values()) <= {e.account for e in found.entries if isinstance(e, Open)}


INHERITED = """
2020-01-01 open Assets:Avery:Gryphon:Checking USD
2020-01-01 open Liabilities:Avery:Gryphon:Card USD
"""
INHERITED_NAMES = {"Assets:Avery:Gryphon:Checking", "Liabilities:Avery:Gryphon:Card"}


def test_a_claim_from_the_app_beside_a_name_the_inherited_ledger_holds_lands_beside_it(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The inherited ledger already opens the names hearth would propose for Avery's accounts,
    and nobody owns them. The app shows no ledger name, so she could never answer a refusal of
    one: her accounts are filed under the nearest names nothing uses, the ledger's own stay
    unclaimed and as they are, and the books are worked out again without failing."""
    world = build_world(tmp_path, clock, extra=INHERITED)
    world.recompute()
    proposed = _proposed(world, "avery")
    assert set(proposed.values()) == INHERITED_NAMES
    door = bridge(world, "avery")
    rows = whose(door)

    done = claim(door, *[(r["id"], choice(r, "Just Avery"), "") for r in rows])

    assert done == {"outcome": "claimed"}
    settled(world)
    owned = _owned(world)
    assert not INHERITED_NAMES & set(owned)
    landed = {path for path in owned if path.startswith(("Assets:Avery", "Liabilities:Avery"))}
    assert len(landed) == 2
    assert all(any(path.startswith(name) for name in INHERITED_NAMES) for path in landed)
    assert all(owned[path][1] == [world.member_ids["avery"]] for path in landed)
    assert all(r["set"] for r in whose(door))
    assert world.bookkeeper.status.failure is None
    found = world.bookkeeper.status.books
    assert found is not None
    assert {e.account for e in found.entries if isinstance(e, Open)} >= INHERITED_NAMES


def test_the_mapping_page_refuses_a_new_account_on_a_name_the_inherited_ledger_holds(
    tmp_path: Path, clock: FakeClock
) -> None:
    """On the page, where names are shown, the same name is refused as in use, saying nothing
    of whose, and nothing is written; the books stand as they were."""
    world = build_world(tmp_path, clock, extra=INHERITED)
    world.recompute()
    client = world.signed_in("avery")
    before = _serialised(world)

    response = _map(world, client, _new(world, "avery"), ("avery",))

    assert response.status_code == 400
    assert _serialised(world) == before
    settled(world)
