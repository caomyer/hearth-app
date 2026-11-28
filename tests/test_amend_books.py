"""Changing a row reaches the books at the next recompute, through the member's own desk, as
a page or the app would make it (docs/editing.md)."""

import sqlite3
from decimal import Decimal

import pytest
from beancount.core.data import Transaction

from hearth.disclosure import Concealed, Disclosure
from hearth.members import find
from hearth.review.desk import ReviewDesk
from hearth.review.overlay import AMENDED, NOTE, WAS_PAYEE
from hearth.review.rulings import Part, RulingStore
from tests import household
from tests.books_file import holds_the_books
from tests.conftest import World

ROW = "casey-row-1"
"""Casey's row nothing was suggested for, -23.45 on Casey's checking."""


def desk_of(world: World, username: str) -> tuple[ReviewDesk, sqlite3.Connection]:
    conn = world.connect()
    viewer = find(conn, username)
    assert viewer is not None
    desk = Disclosure.load(conn, viewer, world.bookkeeper.status).review_desk(
        RulingStore(conn), world.clock
    )
    return desk, conn


def row_in_books(world: World) -> Transaction:
    found = world.bookkeeper.status.books
    assert found is not None
    (entry,) = [
        e for e in found.entries if isinstance(e, Transaction) and e.meta.get("review-id") == ROW
    ]
    return entry


def test_a_split_and_its_words_are_in_the_books_and_put_back_leaves_them(world: World) -> None:
    desk, conn = desk_of(world, "casey")
    try:
        desk.amend(
            ROW,
            version=desk.version(ROW),
            says=desk.item(ROW).item.says,
            parts=[
                Part("Expenses:Tapestries", Decimal("-20.00"), "USD"),
                Part("Liabilities:Zq:CaseyLoan", None, "USD"),
            ],
            words={"payee": "Payee Tidied Tayra", "note": "Two things at once"},
        )
    finally:
        conn.close()
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure

    entry = row_in_books(world)
    assert entry.flag == "*"
    assert [(p.account, p.units and p.units.number) for p in entry.postings] == [
        ("Assets:Zq:CaseyChecking", Decimal("-23.45")),
        ("Expenses:Tapestries", Decimal("20.00")),
        ("Liabilities:Zq:CaseyLoan", Decimal("3.45")),
    ]
    assert entry.payee == "Payee Tidied Tayra"
    assert entry.meta[WAS_PAYEE] == household.PILE[0][1]
    assert entry.meta[NOTE] == "Two things at once"
    assert AMENDED in entry.meta
    found = world.bookkeeper.status.books
    assert found is not None
    holds_the_books(world.settings.books_file, found)

    desk, conn = desk_of(world, "casey")
    try:
        desk.put_back(ROW, version=desk.version(ROW), says=desk.item(ROW).item.says)
    finally:
        conn.close()
    world.recompute()

    entry = row_in_books(world)
    assert entry.flag == "!"
    assert [p.account for p in entry.postings] == [
        "Assets:Zq:CaseyChecking",
        household.UNRESOLVED,
    ]
    assert entry.payee == household.PILE[0][1]
    assert NOTE not in entry.meta
    assert AMENDED not in entry.meta


@pytest.mark.parametrize("username", ["avery", "blake"])
def test_nobody_else_changes_a_members_row_whatever_is_shared(world: World, username: str) -> None:
    from hearth.sharing import Facet

    world.choose("casey", frozenset(Facet))
    desk, conn = desk_of(world, username)
    try:
        before = RulingStore(conn).newest()
        with pytest.raises(Concealed):
            desk.amend(ROW, version=0, says="x", words={"note": "not mine"})
        with pytest.raises(Concealed):
            desk.put_back(ROW, version=0, says="x")
        assert RulingStore(conn).newest() == before
    finally:
        conn.close()
