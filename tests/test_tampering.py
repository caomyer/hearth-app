"""Attempts to change what someone else shares, or to act as an admin, must change nothing."""

import pytest

from hearth import sharing
from hearth.sharing import DEFAULT_SHARED, Facet
from tests import household
from tests.conftest import World


def snapshot(world: World) -> tuple[list[tuple[object, ...]], ...]:
    conn = world.connect()
    try:
        return tuple(
            [tuple(row) for row in conn.execute(query)]
            for query in (
                "SELECT * FROM members ORDER BY id",
                "SELECT * FROM sharing_preferences ORDER BY member_id, facet",
                "SELECT token_hash, revoked_at FROM sessions ORDER BY token_hash",
            )
        )
    finally:
        conn.close()


def shared_by(world: World, username: str) -> frozenset[Facet]:
    conn = world.connect()
    try:
        return sharing.load(conn)[world.member_ids[username]]
    finally:
        conn.close()


def test_a_member_changes_only_their_own_sharing_whatever_the_form_claims(world: World) -> None:
    casey = world.signed_in("casey")

    response = casey.post(
        "/settings/sharing/transactions",
        data={
            "csrf": world.csrf(casey),
            "shared": "true",
            "member": "blake",
            "username": "blake",
            "member_id": str(world.member_ids["blake"]),
        },
        params={"username": "blake", "member_id": str(world.member_ids["blake"])},
    )

    assert response.status_code == 303
    assert shared_by(world, "casey") == DEFAULT_SHARED | {Facet.TRANSACTIONS}
    assert shared_by(world, "blake") == DEFAULT_SHARED


def test_a_sharing_change_updates_the_switch_and_the_preview_together(world: World) -> None:
    blake = world.signed_in("blake")

    response = blake.post(
        "/settings/sharing/account_balances",
        data={"shared": "true"},
        headers={"HX-Request": "true", "X-CSRF-Token": world.csrf(blake)},
    )
    page = blake.get(response.headers["location"]).text

    assert response.status_code == 303
    assert Facet.ACCOUNT_BALANCES in shared_by(world, "blake")
    assert "Saved. Account balances is now shared." in page
    assert "1 account with balances" in page


@pytest.mark.parametrize(
    ("method", "path", "form"),
    [
        ("POST", "/settings/sharing/transactions", {"shared": "true"}),
        ("POST", "/admin/members", {"username": "mallory", "display_name": "Mallory"}),
        ("POST", "/admin/members/blake/reset-password", {}),
        ("POST", "/settings/password", {"current": "x", "new": "y" * 12, "confirm": "y" * 12}),
        ("POST", "/sign-out", {}),
    ],
)
@pytest.mark.parametrize(
    "forgery",
    ["no token", "another session's token", "cross-site origin", "cross-site fetch"],
)
def test_a_forged_request_changes_nothing(
    world: World, method: str, path: str, form: dict[str, str], forgery: str
) -> None:
    avery = world.signed_in("avery")
    other = world.signed_in("blake")
    headers: dict[str, str] = {}
    match forgery:
        case "no token":
            pass
        case "another session's token":
            form = {**form, "csrf": world.csrf(other)}
        case "cross-site origin":
            form = {**form, "csrf": world.csrf(avery)}
            headers = {"Origin": "https://elsewhere.example"}
        case "cross-site fetch":
            form = {**form, "csrf": world.csrf(avery)}
            headers = {"Sec-Fetch-Site": "cross-site"}
    before = snapshot(world)

    response = avery.request(method, path, data=form, headers=headers)

    assert response.status_code == 403
    assert snapshot(world) == before


@pytest.mark.parametrize(
    ("path", "form"),
    [
        ("/admin/members", {"username": "mallory", "display_name": "Mallory"}),
        ("/admin/members/blake/reset-password", {}),
        ("/admin/members/avery/reset-password", {}),
    ],
)
def test_a_member_who_is_not_an_admin_cannot_administer(
    world: World, path: str, form: dict[str, str]
) -> None:
    casey = world.signed_in("casey")
    before = snapshot(world)

    response = casey.post(path, data={**form, "csrf": world.csrf(casey)})

    assert response.status_code == 404
    assert snapshot(world) == before


def test_an_admin_cannot_reset_their_own_password_behind_their_own_back(world: World) -> None:
    avery = world.signed_in("avery")
    before = snapshot(world)

    response = avery.post("/admin/members/avery/reset-password", data={"csrf": world.csrf(avery)})

    assert response.status_code == 404
    assert snapshot(world) == before


def test_reading_a_page_never_changes_anything(world: World) -> None:
    casey = world.signed_in("casey")
    before = snapshot(world)

    for path in (
        "/settings/sharing/transactions?shared=true",
        "/admin/members/blake/reset-password",
    ):
        assert casey.get(path).status_code == 404
    assert snapshot(world) == before


def test_an_unknown_facet_is_simply_not_there(world: World) -> None:
    casey = world.signed_in("casey")

    response = casey.post(
        "/settings/sharing/everything", data={"csrf": world.csrf(casey), "shared": "true"}
    )

    assert response.status_code == 404
    assert shared_by(world, "casey") == DEFAULT_SHARED


def test_the_app_database_holds_no_money(world: World) -> None:
    """Figures belong to the ledger; no column here is even named like one.

    The amounts a member gives that the app database keeps are a split's share of a row,
    `amendment_parts.number`, in the row's own sign, whose shares always add up to the bank's
    or the ledger's own amount for it, and a ledger entry's amount on an account no bank
    reports, `amendment_facts.number`, which the ledger's own balance checks must still pass
    with (``docs/editing.md``): they are held to that below and in
    ``tests/test_base_entries.py``."""
    conn = world.connect()
    try:
        tables = [
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        ]
        columns = {
            (table, column[1])
            for table in tables
            for column in conn.execute(f"PRAGMA table_info({table})")
        }
    finally:
        conn.close()
    money_words = ("amount", "balance", "total", "value", "price", "worth")
    # A market price is not household money: the decisions keep price history in this
    # database, each price with its source and date (hearth.valuation). It is the one
    # column allowed a money word, and only in that table.
    market_data = {("price", "price")}
    assert not [
        (table, column)
        for table, column in columns
        if (table, column) not in market_data and any(word in column for word in money_words)
    ]
    numbers = {(t, c) for t, c in columns if c == "number" or c.endswith("_number")}
    assert numbers == {("amendment_parts", "number"), ("amendment_facts", "number")}


TAMPERED_PARTS = {
    "a number that is no number": "UPDATE amendment_parts SET number = 'zq' WHERE n = 0",
    "a number that is not a number": "UPDATE amendment_parts SET number = 'NaN' WHERE n = 0",
    "an infinite number": "UPDATE amendment_parts SET number = '-Infinity' WHERE n = 0",
    "a share finer than its row": (
        "UPDATE amendment_parts SET number = '-20.0000000000000000000000001' WHERE n = 0"
    ),
    "a share of the other sign": "UPDATE amendment_parts SET number = '5.00' WHERE n = 0",
    "two parts taking the rest": "UPDATE amendment_parts SET number = NULL WHERE n = 0",
    "another currency": "UPDATE amendment_parts SET currency = 'EUR' WHERE n = 0",
    "a currency that is no currency": "UPDATE amendment_parts SET currency = 'u$d' WHERE n = 0",
    "an account that is no account": "UPDATE amendment_parts SET account = 'not an account'",
    "a place a row waits": (
        "UPDATE amendment_parts SET account = 'Equity:Review:Unresolved' WHERE n = 0"
    ),
    "another member's account": (
        "UPDATE amendment_parts SET account = 'Assets:Zq:AverySolo' WHERE n = 0"
    ),
    "no parts at all": "DELETE FROM amendment_parts",
}
"""Each way the app database's record of a split could be changed outside hearth."""


@pytest.mark.parametrize("tamper", TAMPERED_PARTS)
def test_nothing_the_app_database_holds_of_a_split_can_fail_the_recompute(
    world: World, tamper: str
) -> None:
    """Casey splits Casey's row; then its parts are changed in the database by hand. The
    recompute never fails: a split it cannot read, or that does not add up, or that would
    post onto another member's account, decides nothing, and the row waits as imported."""
    from decimal import Decimal

    from beancount.core.data import Transaction

    from hearth.review.ids import says
    from hearth.review.rulings import Action, Part, RulingStore, Scope

    conn = world.connect()
    try:
        RulingStore(conn).record(
            member_id=world.member_ids["casey"],
            scope=Scope.ROW,
            group=None,
            action=Action.SPLIT,
            account=None,
            note=None,
            rows={"casey-row-1": None},
            says={
                "casey-row-1": says(
                    "Assets:Zq:CaseyChecking", household.OCT, Decimal("-23.45"), "USD"
                )
            },
            at=household.NOW,
            parts=(
                Part("Expenses:Tapestries", Decimal("-20.00"), "USD"),
                Part("Expenses:Kites", None, "USD"),
            ),
        )
        world.recompute()
        laid = world.bookkeeper.status.books
        assert laid is not None
        split_row = [
            e
            for e in laid.entries
            if isinstance(e, Transaction) and e.meta.get("review-id") == "casey-row-1"
        ]
        assert [len(e.postings) for e in split_row] == [3]
        conn.execute(TAMPERED_PARTS[tamper])
    finally:
        conn.close()

    world.recompute()

    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure
    found = world.bookkeeper.status.books
    assert found is not None
    (entry,) = [
        e
        for e in found.entries
        if isinstance(e, Transaction) and e.meta.get("review-id") == "casey-row-1"
    ]
    assert entry.flag == "!"
    assert [p.account for p in entry.postings] == [
        "Assets:Zq:CaseyChecking",
        household.UNRESOLVED,
    ]
    assert "not an account" not in {getattr(e, "account", None) for e in found.entries}
