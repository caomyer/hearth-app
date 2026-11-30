"""Changing an entry of the household's own ledger, through the member's own desk, and what the
next recompute makes of it (docs/editing.md, plan item 5). Every value is invented."""

import sqlite3
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from beancount.core.data import Transaction

from hearth import accounts, books, db
from hearth.books import CHECKED_ROW
from hearth.disclosure import Concealed, Disclosure
from hearth.ledger_import import ImportRefused, import_ledger
from hearth.members import MemberId, find
from hearth.review import entries as editing
from hearth.review.decision import NOT_OPEN, NOT_SPLIT
from hearth.review.desk import Changed, Checked, NotOpen, NotTheirs, ReviewDesk, TooMuch
from hearth.review.entrydesk import EntryDesk, Kept, Unbookable
from hearth.review.overlay import AMENDED, NOTE, WAS_PAYEE
from hearth.review.rulings import Action, Facts, Part, RulingStore, Scope
from tests.books_file import holds_the_books
from tests.conftest import FakeClock
from tests.firstday import FirstDay, first_day
from tests.household import NOW

WALLET = "Assets:Zq:Wallet"
JOINT = "Assets:Zq:Joint"
BLAKES = "Assets:Zq:BlakeCash"
LOAN = "Liabilities:Zq:OldLoan"
BROKERAGE = "Assets:Zq:Brokerage"
NOBODYS = "Assets:Zq:Nobody"

BASE = """option "operating_currency" "USD"

2025-01-01 open Assets:Zq:Wallet USD
2025-01-01 open Assets:Zq:Joint USD
2025-01-01 open Assets:Zq:BlakeCash USD
2025-01-01 open Assets:Zq:Nobody USD
2025-01-01 open Assets:Zq:Brokerage
2025-01-01 open Liabilities:Zq:OldLoan USD
2025-01-01 open Expenses:Zq:Groceries
2025-01-01 open Expenses:Zq:Books
2025-01-01 open Expenses:Zq:Garden
2025-01-01 open Expenses:Zq:Interest
2025-01-01 open Equity:Opening
2025-01-01 open Equity:Zq:Pads
2025-01-01 commodity ZQX

2025-01-02 * "Opening"
  Assets:Zq:Wallet  100.00 USD
  Assets:Zq:Joint  500.00 USD
  Assets:Zq:BlakeCash  30.00 USD
  Assets:Zq:Nobody  20.00 USD
  Liabilities:Zq:OldLoan  -1000.00 USD
  Equity:Opening

2025-02-01 * "Loan interest"
  Liabilities:Zq:OldLoan  -25.00 USD
  Expenses:Zq:Interest

2025-02-03 * "Corner Shop Zq" "Weekly shop"
  Assets:Zq:Wallet  -20.00 USD
  Expenses:Zq:Groceries

2025-02-10 * "Bookseller Zq"
  Assets:Zq:Wallet  -15.00 USD
  Expenses:Zq:Books

2025-02-20 * "Bought shares"
  Assets:Zq:Brokerage  10 ZQX {5.00 USD}
  Liabilities:Zq:OldLoan  -50.00 USD

2025-03-01 balance Assets:Zq:Wallet  65.00 USD

2025-03-05 * "Joint dinner Zq"
  Assets:Zq:Joint  -40.00 USD
  Expenses:Zq:Groceries

2025-03-06 * "To Blake Zq"
  Assets:Zq:Joint  -50.00 USD
  Assets:Zq:BlakeCash  50.00 USD

2025-03-07 * "Shared seeds Zq"
  Assets:Zq:Wallet  -10.00 USD
  Assets:Zq:BlakeCash  -5.00 USD
  Expenses:Zq:Garden  15.00 USD

2025-03-10 * "Nobody's shop Zq"
  Assets:Zq:Nobody  -7.00 USD
  Expenses:Zq:Groceries

2025-04-01 balance Assets:Zq:Joint  410.00 USD
2025-04-01 pad Assets:Zq:Wallet Equity:Zq:Pads

2025-04-10 * "Garden centre Zq"
  Assets:Zq:Wallet  -12.00 USD
  Expenses:Zq:Garden

2025-05-01 balance Assets:Zq:Wallet  80.00 USD

2025-06-10 * "Joint lunch Zq"
  Assets:Zq:Joint  -30.00 USD
  Expenses:Zq:Groceries

2025-06-01 * "Market Zq"
  Assets:Zq:Wallet  -8.00 USD
  Expenses:Zq:Groceries

2025-07-01 balance Assets:Zq:Wallet  72.00 USD

2025-08-01 * "Late bookseller Zq"
  Assets:Zq:Wallet  -5.00 USD
  Expenses:Zq:Books

2025-08-05 ! "Unsure shop Zq"
  Assets:Zq:Wallet  -3.00 USD
  Expenses:Zq:Groceries
"""
"""A household's own ledger: Avery's wallet, checked three times with a pad between, Avery's
loan, an account Avery and Blake hold together and checked once, Blake's cash, a brokerage
holding shares, and an account nobody has claimed."""

OWNERS = {
    WALLET: ("avery",),
    JOINT: ("avery", "blake"),
    BLAKES: ("blake",),
    LOAN: ("avery",),
    BROKERAGE: ("avery",),
}


def import_base(fresh: FirstDay, folder: Path, text: str = BASE) -> None:
    folder.mkdir(exist_ok=True)
    (folder / "main.beancount").write_text(text)
    import_ledger(fresh.settings, folder / "main.beancount", now=fresh.clock())


@pytest.fixture
def based(tmp_path: Path, clock: FakeClock) -> FirstDay:
    """Avery and Blake's household with its own ledger imported, and its accounts claimed."""
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept")
    conn = fresh.connect()
    try:
        for ledger_account, owners in OWNERS.items():
            accounts.claim(
                conn,
                ledger_account=ledger_account,
                name=ledger_account.rsplit(":", 1)[1],
                owners=[fresh.member_ids[o] for o in owners],
                now=clock(),
            )
    finally:
        conn.close()
    recompute(fresh)
    return fresh


def recompute(fresh: FirstDay) -> books.Books:
    fresh.bookkeeper.recompute()
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
    return fresh.books()


def desk_of(fresh: FirstDay, username: str) -> tuple[EntryDesk, sqlite3.Connection]:
    conn = fresh.connect()
    viewer = find(conn, username)
    assert viewer is not None
    desk = Disclosure.load(conn, viewer, fresh.bookkeeper.status).entry_desk(
        RulingStore(conn), fresh.clock
    )
    return desk, conn


class Desk:
    """One member's desk, open for one act at a time."""

    def __init__(self, fresh: FirstDay, username: str) -> None:
        self.fresh, self.username = fresh, username

    def __enter__(self) -> EntryDesk:
        self.desk, self.conn = desk_of(self.fresh, self.username)
        return self.desk

    def __exit__(self, *_: object) -> None:
        self.conn.close()


def desks_agree_with_the_books(fresh: FirstDay) -> None:
    """Every member's desks show what the books made of every row and entry: the review desk
    each row's decision as the books proved it, and the entry desk each entry's layers as the
    books laid them, set aside or not, with the same reasons."""
    found = fresh.books()
    for username in fresh.member_ids:
        desk, conn = review_desk_of(fresh, username)
        try:
            for view in desk.items():
                laid = found.decisions.get(view.item.review_id)
                if laid is None:
                    continue
                shown = view.decision
                assert (shown.state, shown.account, shown.parts, shown.reason) == (
                    laid.state,
                    laid.account,
                    laid.parts,
                    laid.reason,
                ), (username, view.item.review_id)
        finally:
            conn.close()
        with Desk(fresh, username) as entries:
            for entry_view in entries.entries():
                laid_entry = found.amended.get(entry_view.entry_id)
                if laid_entry is not None:
                    assert entry_view.amended == laid_entry, (username, entry_view.entry_id)


def id_of(fresh: FirstDay, payee: str) -> str:
    (found,) = [i for i, e in fresh.books().editable.items() if said(e.entry) == payee]
    return found


def newest(fresh: FirstDay) -> int:
    conn = fresh.connect()
    try:
        return RulingStore(conn).newest()
    finally:
        conn.close()


def said(entry: Transaction) -> str:
    """What an entry is called: its payee, or its description when it has none."""
    return entry.payee or entry.narration or ""


def in_books(fresh: FirstDay, entry_id: str) -> Transaction | None:
    found = [
        e
        for e in fresh.books().entries
        if isinstance(e, Transaction) and e.meta.get(editing.ENTRY_ID) == entry_id
    ]
    assert len(found) <= 1
    return found[0] if found else None


def amend(fresh: FirstDay, username: str, payee: str, **change: object) -> int:
    """`username` changes the entry `payee` names, as shown to them now."""
    entry_id = id_of(fresh, payee)
    with Desk(fresh, username) as desk:
        view = desk.entry(entry_id)
        ruling = desk.amend(
            entry_id,
            version=desk.version(entry_id),
            says=view.editable.says,
            **change,  # type: ignore[arg-type]
        )
    return ruling.id


def postings(entry: Transaction | None) -> list[tuple[str, Decimal | None]]:
    assert entry is not None
    return [(p.account, p.units.number if p.units else None) for p in entry.postings]


def balance_of(fresh: FirstDay, account: str, before: date) -> Decimal:
    return sum(
        (
            p.units.number
            for e in fresh.books().entries
            if isinstance(e, Transaction) and e.date < before
            for p in e.postings
            if p.account == account and p.units is not None and p.units.number is not None
        ),
        Decimal(0),
    )


def test_every_base_entry_is_named_by_the_digest_its_file_and_its_line(based: FirstDay) -> None:
    found = based.books().editable
    payees = sorted(said(e.entry) for e in found.values())
    # The opening posts to equity, and pad's own entry has no place of its own.
    assert "Opening" not in payees
    assert "Corner Shop Zq" in payees
    assert "Unsure shop Zq" in payees
    assert all(e.kind is editing.Kind.BASE for e in found.values())
    recompute(based)
    assert based.books().editable.keys() == found.keys()
    from hearth import base as frozen

    current = frozen.current(based.settings.ledger_base)
    assert current is not None
    entry = found[id_of(based, "Corner Shop Zq")].entry
    from hearth.review.ids import base_entry_id

    assert id_of(based, "Corner Shop Zq") == base_entry_id(
        current.base.digest, "main.beancount", entry.meta["lineno"]
    )


def test_a_category_a_split_and_words_reach_the_books_and_the_books_file(based: FirstDay) -> None:
    amend(based, "avery", "Corner Shop Zq", category="Expenses:Zq:Books")
    amend(
        based,
        "avery",
        "Market Zq",
        parts=[
            Part("Expenses:Zq:Groceries", Decimal("-5.00"), "USD"),
            Part("Expenses:Zq:Tea", None, "USD"),
        ],
        words={"payee": "Market Stall Zq", "note": "Tea and veg"},
    )
    found = recompute(based)

    shop = in_books(based, id_of(based, "Corner Shop Zq"))
    assert postings(shop) == [(WALLET, Decimal("-20.00")), ("Expenses:Zq:Books", Decimal("20.00"))]
    market = in_books(
        based, next(i for i, e in found.editable.items() if said(e.entry) == "Market Zq")
    )
    assert market is not None
    assert postings(market) == [
        (WALLET, Decimal("-8.00")),
        ("Expenses:Zq:Groceries", Decimal("5.00")),
        ("Expenses:Zq:Tea", Decimal("3.00")),
    ]
    assert market.payee == "Market Stall Zq"
    assert market.meta[WAS_PAYEE] == ""
    assert market.meta[NOTE] == "Tea and veg"
    assert AMENDED in market.meta
    holds_the_books(based.settings.books_file, found)


def test_saving_a_change_on_an_entry_nobody_had_checked_reviews_it(based: FirstDay) -> None:
    assert in_books(based, id_of(based, "Unsure shop Zq")).flag == "!"  # type: ignore[union-attr]
    amend(based, "avery", "Unsure shop Zq", words={"note": "It was milk"})
    recompute(based)
    assert in_books(based, id_of(based, "Unsure shop Zq")).flag == "*"  # type: ignore[union-attr]


def test_a_day_moves_within_its_checks_and_is_refused_across_one(based: FirstDay) -> None:
    entry_id = id_of(based, "Bookseller Zq")
    amend(based, "avery", "Bookseller Zq", facts=Facts(day=date(2025, 2, 25)))
    recompute(based)
    entry = in_books(based, entry_id)
    assert entry is not None
    assert entry.date == date(2025, 2, 25)
    assert entry.meta[editing.WAS_DATE] == "2025-02-10"

    with pytest.raises(Checked):
        amend(based, "avery", "Bookseller Zq", facts=Facts(day=date(2025, 3, 5)))
    assert newest(based) == 1


def test_an_edit_inside_a_padded_stretch_is_refused_as_checked(based: FirstDay) -> None:
    """A pad is fixed when the base is loaded, so a change before the check it fills for
    moves that check, and is refused."""
    with pytest.raises(Checked):
        amend(based, "avery", "Garden centre Zq", facts=Facts(number=Decimal("-14.00")))
    with pytest.raises(Checked):
        amend(based, "avery", "Garden centre Zq", facts=Facts(removed=True))


def test_after_the_last_check_an_amount_an_account_and_leaving_out_are_free(
    based: FirstDay,
) -> None:
    late = id_of(based, "Late bookseller Zq")
    amend(based, "avery", "Late bookseller Zq", facts=Facts(number=Decimal("-6.50")))
    recompute(based)
    assert postings(in_books(based, late)) == [
        (WALLET, Decimal("-6.50")),
        ("Expenses:Zq:Books", Decimal("6.50")),
    ]
    amend(based, "avery", "Late bookseller Zq", facts=Facts(account=LOAN, number=Decimal("-6.50")))
    recompute(based)
    entry = in_books(based, late)
    assert postings(entry) == [(LOAN, Decimal("-6.50")), ("Expenses:Zq:Books", Decimal("6.50"))]
    assert entry is not None
    assert entry.meta[editing.WAS_ACCOUNT] == WALLET
    amend(based, "avery", "Late bookseller Zq", facts=Facts(removed=True))
    recompute(based)
    assert in_books(based, late) is None


def test_an_entry_holding_a_security_keeps_its_facts_and_has_no_category(based: FirstDay) -> None:
    with pytest.raises(Kept):
        amend(based, "avery", "Bought shares", facts=Facts(day=date(2025, 2, 21)))
    with pytest.raises(Unbookable):
        amend(based, "avery", "Bought shares", category="Expenses:Zq:Books")
    amend(based, "avery", "Bought shares", words={"note": "Long term"})


def test_a_target_must_be_a_category_open_on_the_day_or_the_members_own_account(
    based: FirstDay,
) -> None:
    with pytest.raises(NotTheirs):
        amend(based, "avery", "Corner Shop Zq", category=JOINT)
    with pytest.raises(NotTheirs):
        amend(based, "avery", "Late bookseller Zq", facts=Facts(account=BLAKES))
    with pytest.raises(TooMuch):
        amend(
            based,
            "avery",
            "Corner Shop Zq",
            parts=[
                Part("Expenses:Zq:Books", Decimal("-25.00"), "USD"),
                Part("Expenses:Zq:Tea", None, "USD"),
            ],
        )
    with pytest.raises(NotOpen):
        amend(based, "avery", "Late bookseller Zq", facts=Facts(day=date(2024, 12, 1)))


def test_who_may_change_an_entry_is_every_owner_of_every_account_it_touches(
    based: FirstDay,
) -> None:
    """The joint account's own entry is either owner's; the transfer from it to Blake's cash is
    Blake's alone, as Avery does not own Blake's side; the seeds paid from Avery's wallet and
    Blake's cash are nobody's, and the entry on an account nobody claimed is nobody's. To
    anyone else each is exactly what an entry that does not exist is."""
    ids = {p: id_of(based, p) for p in ("Joint dinner Zq", "To Blake Zq", "Shared seeds Zq")}
    nobodys = id_of(based, "Nobody's shop Zq")
    with Desk(based, "avery") as desk:
        mine = {v.entry_id for v in desk.entries()}
        assert ids["Joint dinner Zq"] in mine
        for other in (ids["To Blake Zq"], ids["Shared seeds Zq"], nobodys, "0123456789"):
            assert other not in mine
            with pytest.raises(Concealed):
                desk.entry(other)
            with pytest.raises(Concealed):
                desk.amend(other, version=0, says="", words={"note": "Mine now"})
            with pytest.raises(Concealed):
                desk.history(other)
    with Desk(based, "blake") as desk:
        mine = {v.entry_id for v in desk.entries()}
        assert {ids["Joint dinner Zq"], ids["To Blake Zq"]} <= mine
        assert ids["Shared seeds Zq"] not in mine
        assert nobodys not in mine
    assert newest(based) == 0


def test_joint_owners_each_see_who_changed_an_entry_by_name_and_a_stale_save_is_changed(
    based: FirstDay,
) -> None:
    entry_id = id_of(based, "Joint dinner Zq")
    with Desk(based, "avery") as avery, Desk(based, "blake") as blake:
        shown = blake.version(entry_id)
        says = blake.entry(entry_id).editable.says
        avery.amend(
            entry_id, version=avery.version(entry_id), says=says, category="Expenses:Zq:Books"
        )
        with pytest.raises(Changed):
            blake.amend(entry_id, version=shown, says=says, words={"note": "Blake's word"})
        blake.amend(entry_id, version=blake.version(entry_id), says=says, words={"note": "Fine"})
        (first, second) = blake.history(entry_id)
    assert (first.by, first.mine, first.sets) == ("Avery", False, ("category",))
    assert (second.by, second.mine, second.sets) == ("Blake", True, ("note",))


def test_undo_takes_back_one_change_and_a_split_leaning_on_its_amount_is_set_aside(
    based: FirstDay,
) -> None:
    """Undoing an earlier change that a later one leaned on sets the later aside, saying
    why, and the recompute passes."""
    late = id_of(based, "Late bookseller Zq")
    first = amend(based, "avery", "Late bookseller Zq", facts=Facts(number=Decimal("-10.00")))
    recompute(based)
    amend(
        based,
        "avery",
        "Late bookseller Zq",
        parts=[
            Part("Expenses:Zq:Books", Decimal("-9.00"), "USD"),
            Part("Expenses:Zq:Tea", None, "USD"),
        ],
    )
    recompute(based)
    assert postings(in_books(based, late))[1:] == [
        ("Expenses:Zq:Books", Decimal("9.00")),
        ("Expenses:Zq:Tea", Decimal("1.00")),
    ]
    with Desk(based, "avery") as desk:
        desk.undo(first)
        with pytest.raises(Concealed):
            desk.undo(first)
    found = recompute(based)
    assert postings(in_books(based, late)) == [
        (WALLET, Decimal("-5.00")),
        ("Expenses:Zq:Books", Decimal("5.00")),
    ]
    assert found.amended[late].reasons == (NOT_SPLIT,)
    desks_agree_with_the_books(based)
    # The split is on record, but the books set it aside: it does not stand.
    with Desk(based, "avery") as desk:
        told = desk.history(late)
    assert [(c.sets, c.standing) for c in told] == [
        (("amount",), False),
        (("split",), False),
        (("taken back",), False),
    ]


def test_put_back_returns_an_entry_to_what_the_ledger_holds(based: FirstDay) -> None:
    entry_id = id_of(based, "Bookseller Zq")
    amend(
        based,
        "avery",
        "Bookseller Zq",
        category="Expenses:Zq:Garden",
        words={"payee": "Books Zq"},
        facts=Facts(day=date(2025, 2, 12)),
    )
    recompute(based)
    with Desk(based, "avery") as desk:
        desk.put_back(
            entry_id, version=desk.version(entry_id), says=desk.entry(entry_id).editable.says
        )
    recompute(based)
    entry = in_books(based, entry_id)
    original = based.books().editable[entry_id].entry
    assert entry is not None
    assert (entry.date, entry.payee, postings(entry)) == (
        original.date,
        original.payee,
        postings(original),
    )


def test_importing_again_is_refused_once_a_change_rests_on_the_base(
    based: FirstDay, tmp_path: Path
) -> None:
    amend(based, "avery", "Corner Shop Zq", words={"note": "Rests on it"})
    based.clock.advance(timedelta(minutes=5))
    with pytest.raises(ImportRefused):
        import_base(
            based,
            tmp_path / "again",
            BASE + '\n2025-09-01 * "More"\n  Assets:Zq:Wallet  -1.00 USD\n  Expenses:Zq:Books\n',
        )


TAMPERED_FACTS = {
    "a day that is no day": (("2025-13-01", None, None, 0), editing.UNREADABLE),
    "a day no calendar has": (("2025-02-30", None, None, 0), editing.UNREADABLE),
    "an account that is no account": ((None, "Nope", None, 0), editing.UNREADABLE),
    "a category for an account": ((None, "Expenses:Zq:Books", None, 0), editing.UNREADABLE),
    "an amount that is no amount": ((None, None, "abc", 0), editing.UNREADABLE),
    "an amount of zero": ((None, None, "0", 0), editing.UNREADABLE),
    "an amount without end": ((None, None, "Infinity", 0), editing.UNREADABLE),
    "a flag that is neither": ((None, None, None, 2), editing.UNREADABLE),
    "a day across a check": (("2025-03-05", None, None, 0), editing.CHECKED),
    "an amount that breaks a check": ((None, None, "-99.00", 0), editing.CHECKED),
    "an account holding shares": ((None, BROKERAGE, None, 0), editing.CHECKED),
    "an account nobody claimed": ((None, NOBODYS, None, 0), editing.SET_ASIDE_CHANGE),
    "a day before its account opens": (("2024-06-01", None, None, 0), NOT_OPEN),
    "a day written another way": (("2025-W40-1", None, None, 0), editing.UNREADABLE),
    "an amount beyond any household's": ((None, None, "-1E+999999999", 0), editing.UNREADABLE),
    "an amount finer than a cent": ((None, None, "-1E-999999999", 0), editing.UNREADABLE),
    "an amount of a trillion": ((None, None, "-1000000000000.00", 0), editing.UNREADABLE),
}


@pytest.mark.parametrize("case", TAMPERED_FACTS)
def test_facts_the_app_database_holds_never_fail_a_recompute(based: FirstDay, case: str) -> None:
    """Whatever the app database holds of a change of facts, written round the desk, the
    recompute passes and the entry is as the ledger has it, saying why."""
    entry_id = id_of(based, "Bookseller Zq")
    first = amend(based, "avery", "Bookseller Zq", words={"note": "Before"})
    (day, account, number, removed), why = TAMPERED_FACTS[case]
    conn = based.connect()
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("UPDATE review_rulings SET action = 'facts' WHERE id = ?", (first,))
        conn.execute(
            "INSERT INTO amendment_facts (ruling_id, day, account, number, removed, touches)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (first, day, account, number, removed, WALLET),
        )
    finally:
        conn.close()
    found = recompute(based)
    entry = in_books(based, entry_id)
    assert postings(entry) == postings(found.editable[entry_id].entry)
    assert entry is not None
    assert entry.date == date(2025, 2, 10)
    assert found.amended[entry_id].facts is None
    assert found.amended[entry_id].reasons == (why,)
    desks_agree_with_the_books(based)


def test_the_recompute_proves_every_change_of_facts_in_the_order_it_was_made(
    based: FirstDay,
) -> None:
    """Two changes each of which kept every check, written round the desk so that together
    they break one: the later is set aside, saying why, and the earlier stands."""
    first = amend(based, "avery", "Late bookseller Zq", words={"note": "One"})
    second = amend(based, "avery", "Corner Shop Zq", words={"note": "Two"})
    conn = based.connect()
    try:
        for ruling, number in ((first, "-6.00"), (second, "-21.00")):
            conn.execute("UPDATE review_rulings SET action = 'facts' WHERE id = ?", (ruling,))
            conn.execute(
                "INSERT INTO amendment_facts (ruling_id, day, account, number, removed, touches)"
                " VALUES (?, NULL, NULL, ?, 0, ?)",
                (ruling, number, WALLET),
            )
    finally:
        conn.close()
    found = recompute(based)
    assert postings(in_books(based, id_of(based, "Late bookseller Zq")))[0] == (
        WALLET,
        Decimal("-6.00"),
    )
    shop = id_of(based, "Corner Shop Zq")
    assert postings(in_books(based, shop))[0] == (WALLET, Decimal("-20.00"))
    assert found.amended[shop].reasons == (editing.CHECKED,)


def test_a_change_its_author_may_no_longer_make_decides_nothing(based: FirstDay) -> None:
    """Blake gives the joint dinner a category; once the joint account is Avery's alone, it
    decides nothing, and says so."""
    entry_id = id_of(based, "Joint dinner Zq")
    amend(based, "blake", "Joint dinner Zq", category="Expenses:Zq:Books")
    recompute(based)
    conn = based.connect()
    try:
        conn.execute(
            "DELETE FROM account_owners WHERE member_id = ? AND account_id ="
            " (SELECT id FROM accounts WHERE ledger_account = ?)",
            (based.member_ids["blake"], JOINT),
        )
    finally:
        conn.close()
    found = recompute(based)
    assert postings(in_books(based, entry_id))[1] == ("Expenses:Zq:Groceries", Decimal("40.00"))
    assert found.amended[entry_id].reasons == (editing.SET_ASIDE_CHANGE,)
    desks_agree_with_the_books(based)


def test_a_ledger_inherited_where_it_is_has_no_entry_a_member_changes(
    tmp_path: Path, clock: FakeClock
) -> None:
    ledger = tmp_path / "main.beancount"
    ledger.write_text(BASE)
    fresh = first_day(tmp_path, clock, inherits=ledger)
    assert not [e for e in fresh.books().editable.values() if e.kind is editing.Kind.BASE]


def test_the_compute_sets_facts_aside_on_every_account_a_bank_reports(based: FirstDay) -> None:
    """Connected, matched, carried, postponed and a brokerage's: the recompute keeps the
    ledger's facts on each, whatever is on record."""
    amend(based, "avery", "Late bookseller Zq", facts=Facts(number=Decimal("-6.00")))
    household = books.household_entries(based.settings, based.clock().astimezone().date())
    conn = db.connect(based.settings.database)
    try:
        from hearth.disclosure import rulings_in
        from hearth.valuation import pricetable

        ruled = rulings_in(conn)
        entry_id = id_of(based, "Late bookseller Zq")
        for fixed in (
            {"fed": {WALLET}},
            {"held_back": {WALLET: (date(2025, 9, 1), date(2025, 9, 2))}},
            {"invested": frozenset({WALLET})},
        ):
            found = books.compute(
                household.entries,
                pricetable.none(),
                now=based.clock(),
                decide=ruled.decide,
                amend=ruled.amend,
                **fixed,
            )
            assert found.amended[entry_id].reasons == (editing.KEPT,), fixed
            assert postings(in_books_of(found, entry_id))[0] == (WALLET, Decimal("-5.00"))
    finally:
        conn.close()


def in_books_of(found: books.Books, entry_id: str) -> Transaction:
    (entry,) = [
        e
        for e in found.entries
        if isinstance(e, Transaction) and e.meta.get(editing.ENTRY_ID) == entry_id
    ]
    return entry


@pytest.fixture
def paying(tmp_path: Path, clock: FakeClock) -> FirstDay:
    """Avery's bank, its checking account paying its card, both connected and filed."""
    from tests.firstday import PATHS
    from tests.test_booking import CARD_BANK, SHAPE, until

    fresh = first_day(tmp_path, clock, institutions=(SHAPE, CARD_BANK))
    fresh.link("avery", "ins_willowmere")
    fresh.map(fresh.signed_in("avery"), PATHS)
    until(fresh, lambda b: any(e.kind is editing.Kind.PAIR for e in b.editable.values()))
    return fresh


def test_a_card_payment_takes_a_description_and_a_note_from_an_owner_of_both_sides(
    paying: FirstDay,
) -> None:
    found = paying.books()
    (entry_id,) = [i for i, e in found.editable.items() if e.kind is editing.Kind.PAIR]
    with Desk(paying, "blake") as desk, pytest.raises(Concealed):
        desk.entry(entry_id)
    with Desk(paying, "avery") as desk:
        says, version = desk.entry(entry_id).editable.says, desk.version(entry_id)
        with pytest.raises(ValueError, match="payee"):
            desk.amend(entry_id, version=version, says=says, words={"payee": "Card Zq"})
        with pytest.raises(Unbookable):
            desk.amend(entry_id, version=version, says=says, category="Expenses:Zq:Books")
        with pytest.raises(Kept):
            desk.amend(entry_id, version=version, says=says, facts=Facts(day=date(2026, 9, 1)))
        desk.amend(
            entry_id,
            version=version,
            says=says,
            words={"narration": "September's card bill", "note": "Paid early"},
        )
    recompute(paying)
    entry = in_books(paying, entry_id)
    assert entry is not None
    assert entry.narration == "September's card bill"
    assert entry.meta[NOTE] == "Paid early"
    assert entry.flag == "*"


CHECKING = "Assets:Zq:Checking"
MATCHED = (
    BASE
    + """
2025-01-01 open Assets:Zq:Checking USD
2025-01-01 open Income:Zq:Gifts

2025-02-15 * "Paycheck Zq"
  Assets:Zq:Checking  1000.00 USD
  Income:Zq:Gifts
"""
)
"""The household's ledger with a checking account its bank also reports."""


def checking_of(fresh: FirstDay, item: str) -> str:
    from hearth.plaid.registry import Registry

    conn = fresh.connect()
    try:
        (linked,) = [a for a in Registry(conn).accounts_of(item) if a.mask == "6616"]
    finally:
        conn.close()
    return linked.account_id


@pytest.fixture
def matched(tmp_path: Path, clock: FakeClock) -> FirstDay:
    """Avery and Blake's household, with Avery's checking account in its ledger matched to
    the bank that reports it."""
    from hearth import matching

    fresh = first_day(tmp_path, clock)
    item = fresh.link("avery", "ins_willowmere")
    clock.advance(timedelta(minutes=5))
    import_base(fresh, tmp_path / "kept", MATCHED)
    conn = fresh.connect()
    try:
        for ledger_account, owners in {**OWNERS, CHECKING: ("avery",)}.items():
            accounts.claim(
                conn,
                ledger_account=ledger_account,
                name=ledger_account.rsplit(":", 1)[1],
                owners=[fresh.member_ids[o] for o in owners],
                now=clock(),
            )
    finally:
        conn.close()
    matching.confirm(fresh.settings, [(checking_of(fresh, item), CHECKING)], now=clock())
    recompute(fresh)
    return fresh


def test_an_entry_on_an_account_its_bank_reports_keeps_its_facts_and_takes_a_category(
    matched: FirstDay,
) -> None:
    assert CHECKING in matched.books().fixed
    with pytest.raises(Kept):
        amend(matched, "avery", "Paycheck Zq", facts=Facts(day=date(2025, 2, 16)))
    with pytest.raises(Kept):
        amend(matched, "avery", "Late bookseller Zq", facts=Facts(account=CHECKING))
    amend(matched, "avery", "Paycheck Zq", category="Income:Zq:Salary")
    recompute(matched)
    entry = in_books(matched, id_of(matched, "Paycheck Zq"))
    assert postings(entry) == [
        (CHECKING, Decimal("1000.00")),
        ("Income:Zq:Salary", Decimal("-1000.00")),
    ]


def test_no_connection_is_matched_to_an_account_whose_entries_had_their_facts_changed(
    based: FirstDay,
) -> None:
    from hearth import matching
    from hearth.matching import MatchRefused, Refusal

    amend(based, "avery", "Late bookseller Zq", facts=Facts(number=Decimal("-6.00")))
    item = based.link("avery", "ins_willowmere")
    with pytest.raises(MatchRefused) as refused:
        matching.confirm(based.settings, [(checking_of(based, item), WALLET)], now=based.clock())
    assert refused.value.why is Refusal.AMENDED


def record_round_the_desk(fresh: FirstDay, username: str, payee: str, **ruling: object) -> int:
    """A ruling on an entry written straight into the app database, as nothing in hearth
    writes one: whatever it holds must decide only what its author may decide."""
    from hearth.review.rulings import Action, Scope

    entry_id = id_of(fresh, payee)
    found = fresh.books().editable[entry_id]
    conn = fresh.connect()
    try:
        return (
            RulingStore(conn)
            .record(
                member_id=fresh.member_ids[username],
                scope=Scope.ROW,
                group=None,
                action=ruling.pop("action", Action.WORDS),  # type: ignore[arg-type]
                account=ruling.pop("account", None),  # type: ignore[arg-type]
                note=None,
                rows={entry_id: None},
                says={entry_id: found.says},
                at=fresh.clock(),
                **ruling,  # type: ignore[arg-type]
            )
            .id
        )
    finally:
        conn.close()


def test_nobody_rebooks_an_entry_whose_standing_facts_put_it_on_an_account_not_theirs(
    based: FirstDay,
) -> None:
    """Avery moves the joint lunch onto Avery's own loan; Blake, who owns the joint account
    it was on but not the loan, may no longer change it, at the desk or round it, and Avery's
    change stands. Blake's desk no longer holds it as it stands: it says only that it left the
    joint account, the day and amount Blake saw, and who moved it, by name, when."""
    from hearth.review.rulings import Action

    entry_id = id_of(based, "Joint lunch Zq")
    amend(based, "avery", "Joint lunch Zq", facts=Facts(account=LOAN))
    recompute(based)
    assert postings(in_books(based, entry_id))[0] == (LOAN, Decimal("-30.00"))
    with Desk(based, "blake") as desk:
        assert entry_id not in {v.entry_id for v in desk.entries()}
        for act in (
            lambda: desk.entry(entry_id),
            lambda: desk.history(entry_id),
            lambda: desk.version(entry_id),
            lambda: desk.amend(entry_id, version=0, says="", category="Expenses:Zq:Books"),
            lambda: desk.put_back(entry_id, version=0, says=""),
        ):
            with pytest.raises(Concealed):
                act()
        (away,) = desk.moved_away()
    assert (away.account, away.day, away.amount, away.by) == (
        JOINT,
        date(2025, 6, 10),
        Decimal("-30.00"),
        "Avery",
    )
    assert LOAN not in repr(away)
    record_round_the_desk(
        based, "blake", "Joint lunch Zq", action=Action.ACCOUNT, account="Expenses:Zq:Books"
    )
    found = recompute(based)
    assert postings(in_books(based, entry_id)) == [
        (LOAN, Decimal("-30.00")),
        ("Expenses:Zq:Groceries", Decimal("30.00")),
    ]
    assert editing.SET_ASIDE_CHANGE in found.amended[entry_id].reasons


def test_an_undo_takes_back_only_its_authors_own(based: FirstDay) -> None:
    from hearth.review.rulings import Action

    entry_id = id_of(based, "Joint dinner Zq")
    ruling = amend(based, "avery", "Joint dinner Zq", category="Expenses:Zq:Books")
    with Desk(based, "blake") as desk, pytest.raises(Concealed):
        desk.undo(ruling)
    record_round_the_desk(based, "blake", "Joint dinner Zq", action=Action.REOPEN, withdraws=ruling)
    recompute(based)
    assert postings(in_books(based, entry_id))[1] == ("Expenses:Zq:Books", Decimal("40.00"))


def test_a_card_payment_never_takes_a_payee_whatever_is_on_record(paying: FirstDay) -> None:
    (entry_id, found) = next(
        (i, e) for i, e in paying.books().editable.items() if e.kind is editing.Kind.PAIR
    )
    conn = paying.connect()
    try:
        from hearth.review.rulings import Action, Scope

        RulingStore(conn).record(
            member_id=paying.member_ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.WORDS,
            account=None,
            note=None,
            rows={entry_id: None},
            says={entry_id: found.says},
            at=paying.clock(),
            words={"payee": "Card Zq Named", "narration": "Described Zq"},
        )
    finally:
        conn.close()
    recompute(paying)
    entry = in_books(paying, entry_id)
    assert entry is not None
    assert (entry.payee, entry.narration) == (None, "Described Zq")


def test_an_amount_changes_only_on_an_entry_of_one_amount_on_one_account(
    based: FirstDay,
) -> None:
    from hearth.review.rulings import Action

    entry_id = id_of(based, "To Blake Zq")
    with pytest.raises(ValueError, match="one amount"):
        amend(based, "blake", "To Blake Zq", facts=Facts(number=Decimal("-40.00")))
    record_round_the_desk(
        based,
        "blake",
        "To Blake Zq",
        action=Action.FACTS,
        facts=Facts(number=Decimal("-40.00"), touches=(JOINT, BLAKES)),
    )
    found = recompute(based)
    assert postings(in_books(based, entry_id)) == postings(found.editable[entry_id].entry)
    assert found.amended[entry_id].reasons == (editing.UNSHAPED,)
    desks_agree_with_the_books(based)


CHECKED_CATEGORY = BASE + "\n2025-09-01 balance Expenses:Zq:Books  20.00 USD\n"
"""The household's ledger, checking what its books category holds by September."""


ASIDE = (
    CHECKED_CATEGORY.replace(
        "2025-01-01 open Equity:Zq:Pads\n",
        "2025-01-01 open Equity:Zq:Pads\n2025-01-01 open Equity:Review:Unresolved\n",
    )
    + """
2025-08-20 ! "Set aside Zq"
  review-id: "zq-aside-1"
  review-group: "Unsure"
  Assets:Zq:Wallet  -2.00 USD
  Equity:Review:Unresolved
"""
)
"""The ledger checking its books category, with a row it set aside for review before then."""


@pytest.fixture
def category_checked(tmp_path: Path, clock: FakeClock) -> FirstDay:
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", CHECKED_CATEGORY)
    claim_all(fresh)
    recompute(fresh)
    return fresh


def claim_all(fresh: FirstDay, owners: dict[str, tuple[str, ...]] = OWNERS) -> None:
    conn = fresh.connect()
    try:
        for ledger_account, who in owners.items():
            accounts.claim(
                conn,
                ledger_account=ledger_account,
                name=ledger_account.rsplit(":", 1)[1],
                owners=[fresh.member_ids[o] for o in who],
                now=fresh.clock(),
            )
    finally:
        conn.close()


@pytest.mark.parametrize(
    "change",
    [
        {"category": "Expenses:Zq:Groceries"},
        {
            "parts": [
                Part("Expenses:Zq:Books", Decimal("-1.00"), "USD"),
                Part("Expenses:Zq:Tea", None, "USD"),
            ]
        },
        {"facts": Facts(number=Decimal("-6.00"))},
        {"facts": Facts(day=date(2025, 9, 2))},
        {"facts": Facts(removed=True)},
    ],
    ids=["a category", "a split", "an amount", "a day past the check", "leaving it out"],
)
def test_a_check_on_a_category_is_kept_at_the_desk_and_at_the_recompute(
    category_checked: FirstDay, change: dict[str, object]
) -> None:
    """The ledger checks its books category: a change that would move what it holds is
    refused at the desk, and, written round it, set aside at the recompute, which passes."""
    from hearth.review.rulings import Action

    fresh = category_checked
    with pytest.raises(Checked):
        amend(fresh, "avery", "Late bookseller Zq", **change)
    action = (
        Action.ACCOUNT
        if "category" in change
        else Action.SPLIT
        if "parts" in change
        else Action.FACTS
    )
    extra: dict[str, object] = {}
    if "category" in change:
        extra["account"] = change["category"]
    if "parts" in change:
        extra["parts"] = change["parts"]
    if "facts" in change:
        extra["facts"] = replace(change["facts"], touches=(WALLET,))  # type: ignore[type-var]
    record_round_the_desk(fresh, "avery", "Late bookseller Zq", action=action, **extra)
    found = recompute(fresh)
    entry_id = id_of(fresh, "Late bookseller Zq")
    assert postings(in_books(fresh, entry_id)) == postings(found.editable[entry_id].entry)
    assert editing.CHECKED in found.amended[entry_id].reasons
    desks_agree_with_the_books(fresh)


def test_a_review_ruling_that_would_break_a_category_check_waits_and_says_why(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A row the ledger set aside, booked in Review to the category the ledger checks before
    the check: the recompute passes, the row waits as imported, and the books say why."""
    from hearth.books import CHECKED_ROW

    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", ASIDE)
    claim_all(fresh)
    recompute(fresh)
    conn = fresh.connect()
    try:
        viewer = find(conn, "avery")
        assert viewer is not None
        desk: ReviewDesk = Disclosure.load(conn, viewer, fresh.bookkeeper.status).review_desk(
            RulingStore(conn), fresh.clock
        )
        # Refused at once, by the recompute's own proof.
        with pytest.raises(Checked):
            desk.set_account("zq-aside-1", "Expenses:Zq:Books")
        (item,) = [i for i in fresh.books().pile if i.review_id == "zq-aside-1"]
        # Recorded round the desk, it is set aside at the recompute instead.
        RulingStore(conn).record(
            member_id=fresh.member_ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.ACCOUNT,
            account="Expenses:Zq:Books",
            note=None,
            rows={"zq-aside-1": None},
            says={"zq-aside-1": item.says},
            at=clock(),
        )
    finally:
        conn.close()
    found = recompute(fresh)
    (row,) = [
        e
        for e in found.entries
        if isinstance(e, Transaction) and e.meta.get("review-id") == "zq-aside-1"
    ]
    assert row.flag == "!"
    assert [p.account for p in row.postings] == [WALLET, "Equity:Review:Unresolved"]
    desks_agree_with_the_books(fresh)
    assert CHECKED_ROW.startswith("a decision on it was set aside")


def test_review_says_at_once_why_a_row_cannot_go_to_a_category_the_ledger_checks(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Booking the ledger's set-aside row from the Review page to the category the ledger
    checks: the page says so at once, the row waits, and nothing is recorded."""
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", ASIDE)
    claim_all(fresh)
    recompute(fresh)
    client = fresh.signed_in("avery")
    response = client.post(
        "/review/rows/book",
        data={
            "csrf": fresh.csrf(client),
            "review_id": "zq-aside-1",
            "account": "Expenses:Zq:Books",
        },
    )
    assert response.status_code == 303
    assert "checked" in response.headers["location"]
    page = client.get(response.headers["location"]).text
    assert "Your ledger checks the balance of an account" in page
    assert newest(fresh) == 0


def test_a_check_on_an_account_above_covers_the_accounts_under_it(
    tmp_path: Path, clock: FakeClock
) -> None:
    """The ledger checks every Zq account together: moving the joint dinner back across that
    check is refused, though the joint account has no check of its own then."""
    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        BASE + "\n2025-01-01 open Assets:Zq\n2025-03-02 balance Assets:Zq  615.00 USD\n",
    )
    claim_all(fresh)
    recompute(fresh)
    amend(fresh, "avery", "Joint dinner Zq", facts=Facts(day=date(2025, 3, 20)))
    with pytest.raises(Checked):
        amend(fresh, "avery", "Joint dinner Zq", facts=Facts(day=date(2025, 3, 1)))


def test_an_entry_of_the_ledger_is_its_own_whatever_metadata_it_carries(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A ledger kept by an importer writes `source` on its entries, and one copied from a
    books file writes hearth's own keys too: neither makes it a card payment, nor names it."""
    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        BASE
        + """
2025-08-10 * "Imported shop Zq"
  source: "plaid:item-zq:txn-zq-1"
  entry-kind: "pair"
  entry-id: "0123456789"
  entry-formerly: "9876543210"
  review-formerly: "abcdefabcd"
  Assets:Zq:Wallet  -4.00 USD
  Expenses:Zq:Groceries
""",
    )
    claim_all(fresh)
    found = recompute(fresh)
    entry_id = id_of(fresh, "Imported shop Zq")
    entry = found.editable[entry_id]
    assert entry.kind is editing.Kind.BASE
    assert entry_id != "0123456789"
    assert entry.formerly == ()
    assert entry.entry.meta["source"] == "plaid:item-zq:txn-zq-1"
    amend(fresh, "avery", "Imported shop Zq", category="Expenses:Zq:Books")


INHERITED_NAMED = """option "operating_currency" "USD"

2025-01-01 open Assets:Zq:Wallet USD
2025-01-01 open Expenses:Zq:Groceries
2025-01-01 open Equity:Opening

2025-01-02 * "Opening"
  Assets:Zq:Wallet  100.00 USD
  Equity:Opening

2025-02-03 * "Corner Shop Zq" "Weekly shop"
  entry-id: "0123456789"
  entry-kind: "pair"
  Assets:Zq:Wallet  -20.00 USD
  Expenses:Zq:Groceries
"""


def test_an_entry_of_an_inherited_ledger_naming_itself_is_still_nobodys_to_change(
    tmp_path: Path, clock: FakeClock
) -> None:
    ledger = tmp_path / "inherited.beancount"
    ledger.write_text(INHERITED_NAMED)
    fresh = first_day(tmp_path, clock, inherits=ledger)
    claim_all(fresh, {WALLET: ("avery",)})
    found = recompute(fresh)
    assert found.editable == {}
    with Desk(fresh, "avery") as desk:
        assert desk.entries() == []
        with pytest.raises(Concealed):
            desk.amend("0123456789", version=0, says="", facts=Facts(removed=True))


def test_a_books_file_fed_back_as_a_ledger_gains_nothing(based: FirstDay, tmp_path: Path) -> None:
    """The books file names every entry hearth may change and says what kind each is: read
    back as a household's ledger, none of that is believed."""
    amend(based, "avery", "Corner Shop Zq", words={"note": "Zq fed back"})
    recompute(based)
    fed_back = tmp_path / "fed-back.beancount"
    fed_back.write_text(based.settings.books_file.read_text())
    assert editing.ENTRY_ID in fed_back.read_text()
    loaded = books.load_ledger(fed_back)
    assert not [
        e
        for e in loaded.entries
        if isinstance(e, Transaction) and books.HEARTHS_OWN & set(e.meta or {})
    ]


@pytest.mark.parametrize(
    "number", ["-1E+999999999", "-1E+12", "-123456789012345678901234567890.01"]
)
def test_an_amount_beyond_any_households_is_refused_in_words_of_its_own(
    based: FirstDay, number: str
) -> None:
    from hearth.review.desk import TooLarge

    with pytest.raises(TooLarge):
        amend(based, "avery", "Late bookseller Zq", facts=Facts(number=Decimal(number)))
    with pytest.raises(TooLarge):
        amend(
            based,
            "avery",
            "Late bookseller Zq",
            parts=[
                Part("Expenses:Zq:Books", Decimal(number), "USD"),
                Part("Expenses:Zq:Tea", None, "USD"),
            ],
        )
    assert newest(based) == 0


def test_an_amount_written_coarsely_is_written_to_the_cent(based: FirstDay) -> None:
    """ "1E+1" is ten: the books file says 10.00, and plain beancount reads it."""
    from beancount import loader

    amend(based, "avery", "Late bookseller Zq", facts=Facts(number=Decimal("-1E+1")))
    recompute(based)
    entry = in_books(based, id_of(based, "Late bookseller Zq"))
    assert postings(entry)[0] == (WALLET, Decimal("-10.00"))
    assert "-10.00 USD" in based.settings.books_file.read_text()
    _, errors, _ = loader.load_string(based.settings.books_file.read_text())
    assert not errors


def test_putting_back_an_entry_whose_facts_never_changed_leaves_matching_open(
    based: FirstDay,
) -> None:
    amend(based, "avery", "Late bookseller Zq", words={"note": "x"})
    entry_id = id_of(based, "Late bookseller Zq")
    with Desk(based, "avery") as desk:
        desk.put_back(
            entry_id, version=desk.version(entry_id), says=desk.entry(entry_id).editable.says
        )
    assert WALLET not in amended_facts(based)


def test_once_every_change_of_facts_is_put_back_or_taken_back_matching_opens_again(
    based: FirstDay,
) -> None:
    late, shop = id_of(based, "Late bookseller Zq"), id_of(based, "Market Zq")
    amend(based, "avery", "Late bookseller Zq", facts=Facts(number=Decimal("-6.00")))
    second = amend(based, "avery", "Market Zq", facts=Facts(day=date(2025, 6, 2)))
    assert WALLET in amended_facts(based)
    with Desk(based, "avery") as desk:
        desk.put_back(late, version=desk.version(late), says=desk.entry(late).editable.says)
    assert WALLET in amended_facts(based)
    with Desk(based, "avery") as desk:
        desk.undo(second)
    assert WALLET not in amended_facts(based)
    assert shop


def amended_facts(fresh: FirstDay) -> set[str]:
    conn = fresh.connect()
    try:
        return RulingStore(conn).amended_facts()
    finally:
        conn.close()


def test_a_change_recorded_since_a_desk_was_shown_still_decides_who_may_put_it_back(
    based: FirstDay,
) -> None:
    """Blake's desk was shown before Avery moved the joint lunch onto Avery's loan: putting
    it back from that desk, at the version as it is now, is refused, as Blake does not own
    where it went."""
    entry_id = id_of(based, "Joint lunch Zq")
    with Desk(based, "blake") as blake:
        says = blake.entry(entry_id).editable.says
        amend(based, "avery", "Joint lunch Zq", facts=Facts(account=LOAN))
        with pytest.raises(NotTheirs):
            blake.put_back(entry_id, version=blake.version(entry_id), says=says)
        with pytest.raises(NotTheirs):
            blake.amend(
                entry_id, version=blake.version(entry_id), says=says, category="Expenses:Zq:Books"
            )


def test_of_two_saves_from_one_showing_one_is_kept_and_the_other_is_changed(
    based: FirstDay,
) -> None:
    """Avery and Blake both shown the joint dinner at one version, saving at once: the check
    inside the transaction that records a save keeps the first and refuses the second."""
    entry_id = id_of(based, "Joint dinner Zq")
    with Desk(based, "avery") as avery, Desk(based, "blake") as blake:
        shown, says = avery.version(entry_id), avery.entry(entry_id).editable.says
        # Each desk asked for the version before either recorded.
        blake.version = lambda entry_id: shown  # type: ignore[method-assign]
        avery.amend(entry_id, version=shown, says=says, words={"note": "Avery's"})
        with pytest.raises(Changed):
            blake.amend(entry_id, version=shown, says=says, words={"note": "Blake's"})
    assert newest(based) == 1


def test_two_entries_at_one_place_are_named_by_neither(tmp_path: Path) -> None:
    from beancount.core.data import new_metadata

    from hearth import base

    frozen = base.Base(tmp_path, "main.beancount", ("main.beancount",), "d" * 64)
    where = str(tmp_path / "main.beancount")

    def made(lineno: int, narration: str) -> Transaction:
        meta = new_metadata(where, lineno)
        return Transaction(
            meta, date(2025, 1, 5), "*", None, narration, frozenset(), frozenset(), []
        )

    named = books._named_entries((made(7, "a"), made(7, "b"), made(9, "c")), frozen)
    assert [editing.ENTRY_ID in e.meta for e in named] == [False, False, True]


def test_entries_of_files_the_base_includes_are_named_by_their_own_paths(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A base whose main file includes a year's file, which includes a month's: every entry
    is named by its own file's path within the base and its line, the same on every
    recompute, and two entries on the same line of two files are two."""
    from hearth import base as frozen
    from hearth.review.ids import base_entry_id

    fresh = first_day(tmp_path, clock)
    folder = tmp_path / "kept"
    (folder / "years" / "2025").mkdir(parents=True)
    (folder / "main.beancount").write_text(
        'option "operating_currency" "USD"\n'
        "2025-01-01 open Assets:Zq:Wallet USD\n"
        "2025-01-01 open Expenses:Zq:Groceries\n"
        'include "years/2025.beancount"\n'
    )
    (folder / "years" / "2025.beancount").write_text(
        'include "2025/feb.beancount"\n2025-01-09 * "January Zq"\n'
        "  Assets:Zq:Wallet  -1.00 USD\n  Expenses:Zq:Groceries\n"
    )
    (folder / "years" / "2025" / "feb.beancount").write_text(
        '\n2025-02-09 * "February Zq"\n  Assets:Zq:Wallet  -2.00 USD\n  Expenses:Zq:Groceries\n'
    )
    import_ledger(fresh.settings, folder / "main.beancount", now=clock())
    claim_all(fresh, {WALLET: ("avery",)})
    found = recompute(fresh)
    current = frozen.current(fresh.settings.ledger_base)
    assert current is not None
    digest = current.base.digest
    assert id_of(fresh, "January Zq") == base_entry_id(digest, "years/2025.beancount", 2)
    assert id_of(fresh, "February Zq") == base_entry_id(digest, "years/2025/feb.beancount", 2)
    assert recompute(fresh).editable.keys() == found.editable.keys()


def test_a_leap_day_is_a_day_like_any_other(tmp_path: Path, clock: FakeClock) -> None:
    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        """option "operating_currency" "USD"
2024-01-01 open Assets:Zq:Wallet USD
2024-01-01 open Expenses:Zq:Groceries

2024-02-29 * "Leap Zq"
  Assets:Zq:Wallet  -3.00 USD
  Expenses:Zq:Groceries
""",
    )
    claim_all(fresh, {WALLET: ("avery",)})
    recompute(fresh)
    entry_id = id_of(fresh, "Leap Zq")
    amend(fresh, "avery", "Leap Zq", facts=Facts(day=date(2028, 2, 29)))
    recompute(fresh)
    entry = in_books(fresh, entry_id)
    assert entry is not None
    assert (entry.date, entry.meta[editing.WAS_DATE]) == (date(2028, 2, 29), "2024-02-29")


def test_changes_to_every_entry_are_proved_in_time_in_proportion_to_them() -> None:
    """Every change is proved against the checks it meets, on its own: 500 changes on a
    ledger of 20,000 entries checked every month took 41 s when the books were laid out again
    for each. Thirty-one times the changes must take far less than the 961 times as long that
    took, compared on one machine at one moment, best of three each, however busy it is."""
    import time

    from beancount import loader

    from hearth.review.rulings import Covered, Ruling, Scope

    lines = [
        'option "operating_currency" "USD"',
        "2019-12-01 open Assets:Zq:Wallet USD",
        "2019-12-01 open Expenses:Zq:Groceries",
        "2019-12-01 open Equity:Opening",
        '2019-12-02 * "Opening"\n  Assets:Zq:Wallet  1000000.00 USD\n  Equity:Opening',
    ]
    held, day, month = Decimal("1000000.00"), date(2020, 1, 1), 0
    for n in range(20_000):
        if day.month != month:
            lines.append(f"{day} balance Assets:Zq:Wallet  {held} USD")
            month = day.month
        lines.append(f'{day} * "Shop {n}"\n  Assets:Zq:Wallet  -1.00 USD\n  Expenses:Zq:Groceries')
        held -= 1
        if n % 10 == 9:
            day += timedelta(days=1)
    entries, errors, _ = loader.load_string("\n\n".join(lines))
    assert not errors
    named = [
        e._replace(meta={**e.meta, editing.ENTRY_ID: f"{i:010d}"})
        if isinstance(e, Transaction) and (e.narration or "").startswith("Shop")
        else e
        for i, e in enumerate(entries)
    ]
    found = editing.editable(named)
    ids = [i for i, e in found.items() if 2 <= e.entry.date.day <= 26]
    opens = books.opens_of(named)

    def decided(count: int) -> dict[str, editing.Amended]:
        made = {}
        for n, entry_id in enumerate(ids[:: len(ids) // count][:count]):
            entry = found[entry_id].entry
            ruling = Ruling(n + 1, MemberId(1), Scope.ROW, None, Action.FACTS, None, None, NOW)
            facts = Facts(day=entry.date + timedelta(days=1), touches=(WALLET,))
            covered = Covered(entry_id, ruling, None, found[entry_id].says, facts=facts)
            made[entry_id] = editing.Amended(facts=covered)
        return made

    def took(count: int) -> float:
        changes = decided(count)
        best = float("inf")
        for _ in range(3):
            started = time.perf_counter()
            laid = editing.lay(named, found, changes, frozenset(), opens)
            best = min(best, time.perf_counter() - started)
        assert all(not a.reasons for a in laid.amended.values())
        return best

    few, many = took(16), took(500)
    print(f"16 changes: {few:.3f}s; 500 changes: {many:.3f}s")
    # Linear time takes up to 31 times as long, laying the books out again 961 times: the
    # bound sits between them, far enough from both for a machine busy with other work.
    assert many < 150 * few, f"{many / few:.1f} times as long for 31 times the changes"


ROUND_THE_DESK = {
    "far in the future": "UPDATE amendment_facts SET day = '9999-12-31', number = NULL",
    "in the year one": "UPDATE amendment_facts SET day = '0001-01-01', number = NULL",
    "left out and moved": "UPDATE amendment_facts SET removed = 1, account = 'Assets:Zq:Joint'",
    "onto equity": "UPDATE amendment_facts SET account = 'Equity:Opening', number = NULL",
    "onto an account nothing opens": (
        "UPDATE amendment_facts SET account = 'Assets:Zq:Never', number = NULL"
    ),
    "a ruling on words holding facts": "UPDATE review_rulings SET action = 'words'",
    "a split with no parts": "UPDATE review_rulings SET action = 'split'",
    "booked onto an account": (
        "UPDATE review_rulings SET action = 'account', account = 'Assets:Zq:Joint'"
    ),
    "booked to a category nothing opens": (
        "UPDATE review_rulings SET action = 'account', account = 'Expenses:Zq:NeverSeen'"
    ),
    "by another member": "UPDATE review_rulings SET member_id = 2",
    "taking itself back": "UPDATE review_rulings SET withdraws = id",
}


@pytest.mark.parametrize("case", ROUND_THE_DESK)
def test_whatever_is_written_round_the_desk_never_fails_a_recompute(
    based: FirstDay, case: str
) -> None:
    amend(based, "avery", "Late bookseller Zq", facts=Facts(number=Decimal("-6.00")))
    conn = based.connect()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(ROUND_THE_DESK[case])
    finally:
        conn.close()
    recompute(based)


def test_the_connect_page_files_no_connection_into_an_account_whose_history_was_changed(
    based: FirstDay,
) -> None:
    """Filing a connected account into the ledger's wallet from the Connect page, once a
    member changed an entry's amount there, is refused in words, and nothing is saved."""
    from hearth.plaid.registry import Registry

    amend(based, "avery", "Late bookseller Zq", facts=Facts(number=Decimal("-6.00")))
    item = based.link("avery", "ins_willowmere")
    conn = based.connect()
    try:
        (checking,) = [a for a in Registry(conn).accounts_of(item) if a.mask == "6616"]
    finally:
        conn.close()
    import re
    from html import unescape

    client = based.signed_in("avery")
    account = checking.account_id
    data: dict[str, str | list[str]] = {
        "csrf": based.csrf(client),
        "account": [account],
        "near": [],
        f"target-{account}": WALLET,
        f"owners-{account}": str(based.member_ids["avery"]),
        f"confirm-{account}": "1",
    }
    response = client.post("/connect/map", data=data)
    near = re.findall(r'<input type="hidden" name="near" value="([^"]+)">', response.text)
    if near:
        # The page asks first whether a name near another is meant; the member says it is.
        data["near"] = [unescape(v) for v in near]
        response = client.post("/connect/map", data=data)
    # Refused, the page goes back to the form, saying why.
    assert response.status_code == 303
    page = client.get(response.headers["location"])
    assert "was changed in Hearth" in page.text
    conn = based.connect()
    try:
        assert Registry(conn).account(account).hearth_account is None  # type: ignore[union-attr]
    finally:
        conn.close()


def test_a_base_made_from_an_earlier_books_file_keeps_its_rows_decided_as_before(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A household that imports the books file of an earlier hearth as its base: its rows set
    aside for review keep every review key hearth wrote on them, the bank's own words and the
    ids the row was sent under before, so a decision made on the row's former id decides it
    as it did, and an accept still holds by the bank's own category."""
    from hearth.review.ids import says

    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        """option "operating_currency" "USD"
2025-01-01 open Assets:Zq:Wallet USD
2025-01-01 open Expenses:Zq:Groceries
2025-01-01 open Equity:Review:Unresolved

2025-03-03 ! "Grocer Zq"
  review-id: "zqnow00001"
  review-group: "Groceries"
  review-bank: "FOOD_AND_DRINK_GROCERIES"
  review-plain: "Expenses:Zq:Groceries"
  review-formerly: "zqwas00001"
  Assets:Zq:Wallet  -9.00 USD
  Equity:Review:Unresolved
""",
    )
    claim_all(fresh, {WALLET: ("avery",)})
    found = recompute(fresh)
    (item,) = found.pile
    assert (item.bank, item.plain, item.formerly) == (
        "FOOD_AND_DRINK_GROCERIES",
        "Expenses:Zq:Groceries",
        ("zqwas00001",),
    )
    conn = fresh.connect()
    try:
        RulingStore(conn).record(
            member_id=fresh.member_ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.ACCOUNT,
            account="Expenses:Zq:Groceries",
            note=None,
            rows={"zqwas00001": None},
            says={"zqwas00001": says(WALLET, date(2025, 3, 3), Decimal("-9.00"), "USD")},
            at=clock(),
        )
    finally:
        conn.close()
    (row,) = [
        e
        for e in recompute(fresh).entries
        if isinstance(e, Transaction) and e.meta.get("review-id") == "zqnow00001"
    ]
    assert row.flag == "*"
    assert row.postings[1].account == "Expenses:Zq:Groceries"


def test_a_group_decision_leaves_a_row_it_would_break_a_check_with_waiting(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Moving the rows a page showed together to the category the ledger checks: the row it
    would break the check with is left waiting and counted as changed, as a row that changed
    since it was shown is, and nothing is recorded for it."""
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", ASIDE)
    claim_all(fresh)
    recompute(fresh)
    conn = fresh.connect()
    try:
        viewer = find(conn, "avery")
        assert viewer is not None
        desk = Disclosure.load(conn, viewer, fresh.bookkeeper.status).review_desk(
            RulingStore(conn), fresh.clock
        )
        (item,) = [i for i in fresh.books().pile if i.review_id == "zq-aside-1"]
        moved = desk.move_group("Unsure", "Expenses:Zq:Books", {"zq-aside-1": item.says})
    finally:
        conn.close()
    assert (moved.ruling, moved.accepted, moved.changed) == (None, 0, 1)
    assert newest(fresh) == 0


CANCELLING = """option "operating_currency" "USD"

2025-01-01 open Assets:Zq:Wallet USD
2025-01-01 open Liabilities:Zq:OldLoan USD
2025-01-01 open Expenses:Zq:Groceries
2025-01-01 open Expenses:Zq:Books
2025-01-01 open Equity:Opening
2025-01-01 open Equity:Review:Unresolved

2025-01-02 * "Opening"
  Assets:Zq:Wallet  100.00 USD
  Liabilities:Zq:OldLoan  -1000.00 USD
  Equity:Opening

2025-03-01 ! "Mystery in Zq"
  review-id: "zq-in-1"
  review-group: "Unsure"
  Liabilities:Zq:OldLoan  -10.00 USD
  Equity:Review:Unresolved

2025-03-02 ! "Mystery out Zq"
  review-id: "zq-out-1"
  review-group: "Unsure"
  Liabilities:Zq:OldLoan  10.00 USD
  Equity:Review:Unresolved

2025-04-01 balance Assets:Zq:Wallet  100.00 USD
"""
"""A ledger with two rows set aside on Avery's loan, ten in and ten out, before a check on
Avery's wallet: either moved onto the wallet alone breaks the check, both together keep it."""


def review_desk_of(fresh: FirstDay, username: str) -> tuple[ReviewDesk, sqlite3.Connection]:
    conn = fresh.connect()
    viewer = find(conn, username)
    assert viewer is not None
    desk = Disclosure.load(conn, viewer, fresh.bookkeeper.status).review_desk(
        RulingStore(conn), fresh.clock
    )
    return desk, conn


@pytest.fixture
def cancelling(tmp_path: Path, clock: FakeClock) -> FirstDay:
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", CANCELLING)
    claim_all(fresh, {WALLET: ("avery",), LOAN: ("avery",)})
    recompute(fresh)
    return fresh


def flags(found: books.Books) -> dict[str, str]:
    return {
        str(e.meta["review-id"]): str(e.flag)
        for e in found.entries
        if isinstance(e, Transaction) and str(e.meta.get("review-id", "")).startswith("zq-")
    }


def test_decisions_that_keep_a_check_only_together_all_stand_at_the_recompute(
    cancelling: FirstDay,
) -> None:
    """Recorded one by one before decisions were proved, as on main, the two moves keep the
    check together, so both stand: nothing decided then comes back to Review."""
    fresh = cancelling
    conn = fresh.connect()
    try:
        for review_id in ("zq-in-1", "zq-out-1"):
            (item,) = [i for i in fresh.books().pile if i.review_id == review_id]
            RulingStore(conn).record(
                member_id=fresh.member_ids["avery"],
                scope=Scope.ROW,
                group=None,
                action=Action.ACCOUNT,
                account=WALLET,
                note=None,
                rows={review_id: None},
                says={review_id: item.says},
                at=fresh.clock(),
            )
    finally:
        conn.close()
    assert flags(recompute(fresh)) == {"zq-in-1": "*", "zq-out-1": "*"}


def test_at_the_desk_rows_that_keep_a_check_only_together_are_decided_together(
    cancelling: FirstDay,
) -> None:
    """Each alone is refused, as the books as they stand would break with it; decided as one,
    on the page that shows them together, both are saved. A known limit, said in
    docs/review.md."""
    fresh = cancelling
    desk, conn = review_desk_of(fresh, "avery")
    try:
        with pytest.raises(Checked):
            desk.set_account("zq-in-1", WALLET)
        says = {i.review_id: i.says for i in fresh.books().pile}
        moved = desk.move_group("Unsure", WALLET, says)
    finally:
        conn.close()
    assert (moved.accepted, moved.checked) == (2, 0)
    assert flags(recompute(fresh)) == {"zq-in-1": "*", "zq-out-1": "*"}


def test_a_group_decision_says_how_many_rows_a_check_left_waiting(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        ASIDE
        + """
2025-08-21 ! "Set aside too Zq"
  review-id: "zq-aside-2"
  review-group: "Unsure"
  Assets:Zq:Wallet  -1.00 USD
  Equity:Review:Unresolved
""",
    )
    claim_all(fresh)
    recompute(fresh)
    # The books category is checked; booking both there breaks the check, and so does either.
    desk, conn = review_desk_of(fresh, "avery")
    try:
        says = {i.review_id: i.says for i in fresh.books().pile}
        moved = desk.move_group("Unsure", "Expenses:Zq:Books", says)
    finally:
        conn.close()
    assert (moved.ruling, moved.accepted, moved.checked) == (None, 0, 2)


def test_a_row_booked_otherwise_on_record_is_proved_as_it_stands_now(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A row split across three postings on record, then booked to one category: the desk
    proves the change against the row as the books hold it, split, never refusing it for the
    split being rebuilt as the import wrote it."""
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", ASIDE)
    claim_all(fresh)
    recompute(fresh)
    desk, conn = review_desk_of(fresh, "avery")
    try:
        desk.amend(
            "zq-aside-1",
            version=desk.version("zq-aside-1"),
            says=desk.item("zq-aside-1").item.says,
            parts=[
                Part("Expenses:Zq:Groceries", Decimal("-1.50"), "USD"),
                Part("Expenses:Zq:Garden", None, "USD"),
            ],
        )
    finally:
        conn.close()
    recompute(fresh)
    desk, conn = review_desk_of(fresh, "avery")
    try:
        desk.set_account("zq-aside-1", "Expenses:Zq:Garden")
    finally:
        conn.close()
    (row,) = [
        e
        for e in recompute(fresh).entries
        if isinstance(e, Transaction) and e.meta.get("review-id") == "zq-aside-1"
    ]
    assert postings(row) == [(WALLET, Decimal("-2.00")), ("Expenses:Zq:Garden", Decimal("2.00"))]


def test_a_refusal_for_a_check_tells_only_that_the_ledger_checks_an_account(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Blake booking his own row to a category the ledger checks is told only that the
    ledger checks the balance of an account the booking would change: never which, what it
    holds, or when, a deliberate disclosure of the ledger's own check (docs/privacy-
    boundary.md)."""
    from hearth.review import desk as review_desk

    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        """option "operating_currency" "USD"

2025-01-01 open Assets:Zq:BlakeCash USD
2025-01-01 open Expenses:Zq:Books
2025-01-01 open Equity:Opening
2025-01-01 open Equity:Review:Unresolved

2025-01-02 * "Opening"
  Assets:Zq:BlakeCash  100.00 USD
  Equity:Opening

2025-03-01 ! "Blake's unsure shop Zq"
  review-id: "zq-blake-1"
  review-group: "Unsure"
  Assets:Zq:BlakeCash  -5.00 USD
  Equity:Review:Unresolved

2025-06-01 balance Expenses:Zq:Books  0 USD
""",
    )
    claim_all(fresh, {BLAKES: ("blake",)})
    recompute(fresh)
    desk, conn = review_desk_of(fresh, "blake")
    try:
        with pytest.raises(Checked) as refused:
            desk.set_account("zq-blake-1", "Expenses:Zq:Books")
    finally:
        conn.close()
    assert refused.value.args == review_desk.Checked().args
    told = str(refused.value)
    assert "Books" not in told
    assert not any(ch.isdigit() for ch in told)


def test_a_move_onto_its_checks_own_day_is_a_move_past_it(based: FirstDay) -> None:
    """A check counts what is dated before its day, as beancount does: an entry moved onto
    the day of the check after it is no longer counted by it, so it is refused."""
    with pytest.raises(Checked):
        amend(based, "avery", "Bookseller Zq", facts=Facts(day=date(2025, 3, 1)))
    amend(based, "avery", "Bookseller Zq", facts=Facts(day=date(2025, 2, 28)))
    recompute(based)


def test_a_check_counts_its_own_currency_and_every_cent(tmp_path: Path, clock: FakeClock) -> None:
    """The wallet holds euros beside dollars and is checked in dollars: moving the euros past
    the check keeps it; changing the dollars by a cent does not."""
    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        """option "operating_currency" "USD"
2025-01-01 open Assets:Zq:Wallet
2025-01-01 open Expenses:Zq:Groceries
2025-01-01 open Equity:Opening

2025-01-02 * "Opening"
  Assets:Zq:Wallet  100.00 USD
  Assets:Zq:Wallet  50.00 EUR
  Equity:Opening  -100.00 USD
  Equity:Opening  -50.00 EUR

2025-02-03 * "Euro shop Zq"
  Assets:Zq:Wallet  -5.00 EUR
  Expenses:Zq:Groceries

2025-02-04 * "Dollar shop Zq"
  Assets:Zq:Wallet  -5.00 USD
  Expenses:Zq:Groceries

2025-03-01 balance Assets:Zq:Wallet  95.00 USD
""",
    )
    claim_all(fresh, {WALLET: ("avery",)})
    recompute(fresh)
    amend(fresh, "avery", "Euro shop Zq", facts=Facts(day=date(2025, 3, 10)))
    with pytest.raises(Checked):
        amend(fresh, "avery", "Dollar shop Zq", facts=Facts(number=Decimal("-5.01")))
    recompute(fresh)


def test_an_amount_is_written_as_finely_as_its_currency_is(
    tmp_path: Path, clock: FakeClock
) -> None:
    """An amount a member gives is taken to its currency's own places and no finer
    (``amounts.typed``), whatever the ledger writes: a Bahraini dinar takes three, and a
    fourth is refused; a currency ISO does not name takes two, though the ledger writes it to
    three."""
    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        """option "operating_currency" "USD"
2025-01-01 commodity BHD
2025-01-01 commodity ZQD
2025-01-01 open Assets:Zq:Wallet
2025-01-01 open Expenses:Zq:Groceries

2025-02-03 * "Dinar shop Zq"
  Assets:Zq:Wallet  -1.250 BHD
  Expenses:Zq:Groceries

2025-02-04 * "Zq dinar shop"
  Assets:Zq:Wallet  -1.250 ZQD
  Expenses:Zq:Groceries
""",
    )
    claim_all(fresh, {WALLET: ("avery",)})
    recompute(fresh)
    amend(fresh, "avery", "Dinar shop Zq", facts=Facts(number=Decimal("-1.375")))
    recompute(fresh)
    entry = in_books(fresh, id_of(fresh, "Dinar shop Zq"))
    assert postings(entry)[0] == (WALLET, Decimal("-1.375"))
    with pytest.raises(ValueError, match="written as its currency is"):
        amend(fresh, "avery", "Dinar shop Zq", facts=Facts(number=Decimal("-1.3755")))
    with pytest.raises(ValueError, match="written as its currency is"):
        amend(fresh, "avery", "Zq dinar shop", facts=Facts(number=Decimal("-1.375")))
    amend(fresh, "avery", "Zq dinar shop", facts=Facts(number=Decimal("-1.38")))
    recompute(fresh)
    assert postings(in_books(fresh, id_of(fresh, "Zq dinar shop")))[0] == (WALLET, Decimal("-1.38"))


def test_brought_back_the_other_owner_is_told_only_what_was_done_while_they_owned_it(
    based: FirstDay,
) -> None:
    """Avery moves the joint lunch onto her loan, changes it there and gives it a note, a week
    later, and moves it back: Blake owns it again and sees it whole as it stands, note
    included, but its history tells Blake only the move away and the move back, by whom and
    when, the move back as that alone, never what Avery did to it while it was hers alone."""
    entry_id = id_of(based, "Joint lunch Zq")
    with Desk(based, "blake") as desk:
        before = desk.version(entry_id)
    amend(based, "avery", "Joint lunch Zq", facts=Facts(account=LOAN))
    recompute(based)
    with Desk(based, "blake") as desk:
        (away,) = desk.moved_away()
    based.clock.advance(timedelta(days=7))
    amend(
        based,
        "avery",
        "Joint lunch Zq",
        facts=Facts(account=LOAN, number=Decimal("-31.00")),
        words={"note": "Note Private While Away Zq"},
    )
    recompute(based)
    with Desk(based, "blake") as desk:
        (later,) = desk.moved_away()
    assert later == away
    amend(based, "avery", "Joint lunch Zq", facts=Facts(number=Decimal("-30.00")))
    recompute(based)
    with Desk(based, "blake") as desk:
        view = desk.entry(entry_id)
        told = desk.history(entry_id)
    assert before == 0
    assert view.entry is not None
    assert view.entry.meta["note"] == "Note Private While Away Zq"
    assert [(c.by, c.sets) for c in told] == [
        ("Avery", ("moved away",)),
        ("Avery", ("brought back",)),
    ]
    assert told[0].at == away.at


def test_taking_back_an_earlier_change_leaves_an_entry_moved_away_private(
    based: FirstDay,
) -> None:
    """Avery books the joint lunch under another category, moves it onto her loan, takes the
    category back and gives it a note: the move still stands, so the entry is Avery's alone,
    and Blake is told the category and the move, nothing after."""
    entry_id = id_of(based, "Joint lunch Zq")
    first = amend(based, "avery", "Joint lunch Zq", category="Expenses:Zq:Books")
    amend(based, "avery", "Joint lunch Zq", facts=Facts(account=LOAN))
    recompute(based)
    with Desk(based, "avery") as desk:
        desk.undo(first)
    recompute(based)
    amend(based, "avery", "Joint lunch Zq", words={"note": "Zq Avery's alone"})
    recompute(based)

    with Desk(based, "avery") as desk:
        assert [c.sets for c in desk.history(entry_id)] == [
            ("category",),
            ("account",),
            ("taken back",),
            ("note",),
        ]
    # Brought back to the joint account, it is Blake's again, and so is what is done since.
    amend(based, "avery", "Joint lunch Zq", facts=Facts(account=JOINT))
    recompute(based)
    amend(based, "avery", "Joint lunch Zq", words={"note": "Zq ours again"})
    recompute(based)
    with Desk(based, "blake") as desk:
        assert [c.sets for c in desk.history(entry_id)] == [
            ("category",),
            ("moved away",),
            ("brought back",),
            ("note",),
        ]


def test_an_entrys_history_is_the_rulings_that_counted_told_while_its_viewer_owned_it(
    based: FirstDay,
) -> None:
    """Moved onto Avery's loan, a ruling Blake recorded on the joint lunch round the desk
    decided nothing: once the entry is back on the joint account, neither owner is told
    Blake made it."""
    entry_id = id_of(based, "Joint lunch Zq")
    away = amend(based, "avery", "Joint lunch Zq", facts=Facts(account=LOAN))
    recompute(based)
    conn = based.connect()
    try:
        RulingStore(conn).record(
            member_id=find(conn, "blake").id,  # type: ignore[union-attr]
            scope=Scope.ROW,
            group=None,
            action=Action.WORDS,
            account=None,
            note=None,
            rows={entry_id: None},
            says={entry_id: "zq"},
            at=based.clock(),
            words={"note": "Zq Blake round the desk"},
        )
    finally:
        conn.close()
    with Desk(based, "avery") as desk:
        desk.undo(away)
    recompute(based)

    for member in ("avery", "blake"):
        with Desk(based, member) as desk:
            told = desk.history(entry_id)
        assert all(c.by != "Blake" for c in told), member


BLAKES_OWN = """
2025-01-01 open Assets:Zq:BlakeCash USD

2025-01-03 * "Blake opening"
  Assets:Zq:BlakeCash  50.00 USD
  Equity:Opening

2025-05-01 ! "Blake unsure Zq"
  review-id: "zq-blake-1"
  review-group: "Blake's"
  Assets:Zq:BlakeCash  -5.00 USD
  Equity:Review:Unresolved

2025-06-01 balance Assets:Zq:BlakeCash  45.00 USD
"""
"""Blake's cash beside Avery's accounts, checked on its own, with a row of its own."""


@pytest.fixture
def pair_and_blake(tmp_path: Path, clock: FakeClock) -> FirstDay:
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", CANCELLING + BLAKES_OWN)
    claim_all(fresh, {WALLET: ("avery",), LOAN: ("avery",), BLAKES: ("blake",)})
    recompute(fresh)
    desk, conn = review_desk_of(fresh, "avery")
    try:
        shown = {i.review_id: i.says for i in fresh.books().pile if i.review_id != "zq-blake-1"}
        moved = desk.move_group("Unsure", WALLET, shown)
    finally:
        conn.close()
    assert moved.accepted == 2
    recompute(fresh)
    return fresh


def round_the_desk(fresh: FirstDay, username: str, review_id: str, action: Action) -> None:
    (item,) = [i for i in fresh.books().pile if i.review_id == review_id]
    conn = fresh.connect()
    try:
        RulingStore(conn).record(
            member_id=fresh.member_ids[username],
            scope=Scope.ROW,
            group=None,
            action=action,
            account=None,
            note=None,
            rows={review_id: None},
            says={review_id: item.says},
            at=fresh.clock(),
        )
    finally:
        conn.close()


def test_another_members_ruling_on_accounts_sharing_no_check_never_unsettles_a_decision(
    pair_and_blake: FirstDay,
) -> None:
    """Avery decided the cancelling pair as one act. A ruling of Blake's, round the desk, that
    breaks the check on Blake's own cash decides nothing; Avery's act stands as it did."""
    fresh = pair_and_blake
    assert flags(fresh.books()) == {"zq-in-1": "*", "zq-out-1": "*", "zq-blake-1": "!"}
    fresh.clock.advance(timedelta(minutes=1))
    round_the_desk(fresh, "blake", "zq-blake-1", Action.REJECT)
    assert flags(recompute(fresh)) == {"zq-in-1": "*", "zq-out-1": "*", "zq-blake-1": "!"}


def test_a_row_of_an_act_its_bank_revised_leaves_the_rest_of_that_act_proved_without_it(
    pair_and_blake: FirstDay,
) -> None:
    """One row of Avery's act is no longer what it said when Avery decided it, as a bank's
    revision makes it: its ruling no longer decides it, what is left of the act is proved
    without it, and as the other row breaks the check alone, both wait; Blake's decision on
    his own cash, sharing no check with them, stands throughout."""
    fresh = pair_and_blake
    desk, conn = review_desk_of(fresh, "blake")
    try:
        desk.set_account("zq-blake-1", "Expenses:Zq:Groceries")
    finally:
        conn.close()
    conn = fresh.connect()
    try:
        conn.execute("UPDATE review_ruling_rows SET says = 'revised00' WHERE review_id = 'zq-in-1'")
    finally:
        conn.close()
    assert flags(recompute(fresh)) == {"zq-in-1": "!", "zq-out-1": "!", "zq-blake-1": "*"}
    desks_agree_with_the_books(fresh)
    desk, conn = review_desk_of(fresh, "avery")
    try:
        views = {v.item.review_id: v for v in desk.items()}
        assert views["zq-out-1"].unreviewed
        assert views["zq-out-1"].decision.reason == CHECKED_ROW
        assert views["zq-in-1"].unreviewed
        shown = {r: views[r].item.says for r in ("zq-in-1", "zq-out-1")}
        moved = desk.move_group("Unsure", WALLET, shown)
    finally:
        conn.close()
    assert (moved.accepted, moved.checked) == (2, 0)
    assert flags(recompute(fresh)) == {"zq-in-1": "*", "zq-out-1": "*", "zq-blake-1": "*"}
    desks_agree_with_the_books(fresh)


def test_a_currency_written_in_whole_numbers_takes_what_is_given(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Yen are written in whole numbers: a whole amount is taken and written whole; half a yen
    a member gives is refused (``amounts.typed``), as a split's share of it is."""
    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        """option "operating_currency" "USD"
2025-01-01 commodity JPY
2025-01-01 open Assets:Zq:Wallet
2025-01-01 open Expenses:Zq:Groceries
2025-01-01 open Expenses:Zq:Books

2025-02-03 * "Yen shop Zq"
  Assets:Zq:Wallet  -600 JPY
  Expenses:Zq:Groceries
""",
    )
    claim_all(fresh, {WALLET: ("avery",)})
    recompute(fresh)
    with pytest.raises(ValueError, match="written as its currency is"):
        amend(fresh, "avery", "Yen shop Zq", facts=Facts(number=Decimal("-600.5")))
    with pytest.raises(ValueError, match="written as its currency is"):
        amend(
            fresh,
            "avery",
            "Yen shop Zq",
            parts=[
                Part("Expenses:Zq:Books", Decimal("-100.5"), "JPY"),
                Part("Expenses:Zq:Groceries", None, "JPY"),
            ],
        )
    amend(fresh, "avery", "Yen shop Zq", facts=Facts(number=Decimal("-650")))
    recompute(fresh)
    entry = in_books(fresh, id_of(fresh, "Yen shop Zq"))
    assert postings(entry)[0] == (WALLET, Decimal("-650"))
    assert str(postings(entry)[0][1]) == "-650"


def test_an_act_is_proved_whole_beside_one_that_breaks_the_same_check(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery's pair decided as one act keeps the wallet's check; another decision of hers,
    round the desk, onto the wallet breaks it: the pair stands as the one act it is, and only
    the other waits."""
    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        CANCELLING.replace(
            "2025-04-01 balance",
            """2025-03-03 ! "Mystery odd Zq"
  review-id: "zq-odd-1"
  review-group: "Odd"
  Liabilities:Zq:OldLoan  -3.00 USD
  Equity:Review:Unresolved

2025-04-01 balance""",
        ),
    )
    claim_all(fresh, {WALLET: ("avery",), LOAN: ("avery",)})
    recompute(fresh)
    desk, conn = review_desk_of(fresh, "avery")
    try:
        shown = {i.review_id: i.says for i in fresh.books().pile if i.review_id != "zq-odd-1"}
        assert desk.move_group("Unsure", WALLET, shown).accepted == 2
    finally:
        conn.close()
    recompute(fresh)
    (odd,) = [i for i in fresh.books().pile if i.review_id == "zq-odd-1"]
    conn = fresh.connect()
    try:
        RulingStore(conn).record(
            member_id=fresh.member_ids["avery"],
            scope=Scope.ROW,
            group=None,
            action=Action.ACCOUNT,
            account=WALLET,
            note=None,
            rows={"zq-odd-1": None},
            says={"zq-odd-1": odd.says},
            at=fresh.clock(),
        )
    finally:
        conn.close()
    assert flags(recompute(fresh)) == {"zq-in-1": "*", "zq-out-1": "*", "zq-odd-1": "!"}


def test_the_desk_never_takes_an_amount_finer_than_the_app_database_reads(
    tmp_path: Path, clock: FakeClock
) -> None:
    """A token the ledger writes to ten places, which ISO does not name: what the ledger
    holds is kept exact, but an amount a member gives of it is to its two places and no finer
    (``amounts.typed``)."""
    fresh = first_day(tmp_path, clock)
    import_base(
        fresh,
        tmp_path / "kept",
        """option "operating_currency" "USD"
2025-01-01 commodity ZQT
2025-01-01 open Assets:Zq:Wallet
2025-01-01 open Expenses:Zq:Groceries

2025-02-03 * "Token shop Zq"
  Assets:Zq:Wallet  -0.0000000123 ZQT
  Expenses:Zq:Groceries
""",
    )
    claim_all(fresh, {WALLET: ("avery",)})
    recompute(fresh)
    entry_id = id_of(fresh, "Token shop Zq")
    assert postings(in_books(fresh, entry_id))[0] == (WALLET, Decimal("-0.0000000123"))
    for finer in ("-0.0000000456", "-0.00000045", "-0.001"):
        with pytest.raises(ValueError, match="written as its currency is"):
            amend(fresh, "avery", "Token shop Zq", facts=Facts(number=Decimal(finer)))
    amend(fresh, "avery", "Token shop Zq", facts=Facts(number=Decimal("-0.01")))
    found = recompute(fresh)
    assert found.amended[entry_id].reasons == ()
    assert postings(in_books(fresh, entry_id))[0] == (WALLET, Decimal("-0.01"))


PLACES = """option "operating_currency" "USD"
2025-01-01 commodity JPY
2025-01-01 commodity ZQD
2025-01-01 open Assets:Zq:Wallet
2025-01-01 open Expenses:Zq:Groceries
2025-01-01 open Expenses:Zq:Books

2025-02-03 * "Dollar shop Zq"
  Assets:Zq:Wallet  -12.50 USD
  Expenses:Zq:Groceries

2025-02-04 * "Yen shop Zq"
  Assets:Zq:Wallet  -600 JPY
  Expenses:Zq:Groceries

2025-02-05 * "Dinar shop Zq"
  Assets:Zq:Wallet  -1.250 ZQD
  Expenses:Zq:Groceries
"""
"""A wallet holding a two-place, a zero-place and a three-place currency."""


def test_every_amount_a_member_gives_is_written_as_its_currency_is(
    tmp_path: Path, clock: FakeClock
) -> None:
    """An amount or a share typed more coarsely than its currency is written in the books is
    written to the currency's own places, at the desk, in the books and in the books file:
    -1.1 dollars is -1.10, -1E+1 is -10.00, yen stay whole, a currency ISO does not name takes
    two, whatever the ledger writes it to; and
    the recompute writes one the app database holds coarsely the same way."""
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", PLACES)
    claim_all(fresh, {WALLET: ("avery",)})
    recompute(fresh)
    amend(fresh, "avery", "Dollar shop Zq", facts=Facts(number=Decimal("-1.1")))
    amend(fresh, "avery", "Yen shop Zq", facts=Facts(number=Decimal("-650")))
    amend(fresh, "avery", "Dinar shop Zq", facts=Facts(number=Decimal("-1.5")))
    recompute(fresh)
    amend(
        fresh,
        "avery",
        "Dollar shop Zq",
        parts=[
            Part("Expenses:Zq:Books", Decimal("-1E-1"), "USD"),
            Part("Expenses:Zq:Groceries", None, "USD"),
        ],
    )
    found = recompute(fresh)
    dollars = in_books(fresh, id_of(fresh, "Dollar shop Zq"))
    assert [str(p.units.number) for p in dollars.postings] == ["-1.10", "0.10", "1.00"]  # type: ignore[union-attr]
    assert str(postings(in_books(fresh, id_of(fresh, "Yen shop Zq")))[0][1]) == "-650"
    # A currency ISO does not name is written to two places, whatever a ledger writes it to.
    assert str(postings(in_books(fresh, id_of(fresh, "Dinar shop Zq")))[0][1]) == "-1.50"
    text = fresh.settings.books_file.read_text()
    for written in ("-1.10 USD", "0.10 USD", "-650 JPY", "-1.50 ZQD"):
        assert written in text, written
    assert found.amended

    # Written round the desk, as typed: the recompute writes it the same way.
    conn = fresh.connect()
    try:
        conn.execute("UPDATE amendment_facts SET number = '-2.2' WHERE number = '-1.10'")
    finally:
        conn.close()
    recompute(fresh)
    dollars = in_books(fresh, id_of(fresh, "Dollar shop Zq"))
    assert str(postings(dollars)[0][1]) == "-2.20"


def test_a_rows_share_is_written_as_its_currency_is_too(tmp_path: Path, clock: FakeClock) -> None:
    fresh = first_day(tmp_path, clock)
    import_base(fresh, tmp_path / "kept", ASIDE)
    claim_all(fresh)
    recompute(fresh)
    desk, conn = review_desk_of(fresh, "avery")
    try:
        desk.amend(
            "zq-aside-1",
            version=desk.version("zq-aside-1"),
            says=desk.item("zq-aside-1").item.says,
            parts=[
                Part("Expenses:Zq:Groceries", Decimal("-1.5"), "USD"),
                Part("Expenses:Zq:Garden", None, "USD"),
            ],
        )
        (stored,) = conn.execute("SELECT number FROM amendment_parts WHERE number IS NOT NULL")
    finally:
        conn.close()
    assert stored[0] == "-1.50"
    (row,) = [
        e
        for e in recompute(fresh).entries
        if isinstance(e, Transaction) and e.meta.get("review-id") == "zq-aside-1"
    ]
    assert [str(p.units.number) for p in row.postings] == ["-2.00", "1.50", "0.50"]  # type: ignore[union-attr]
