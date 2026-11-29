"""Changing an entry of the household's own ledger, through the member's own desk, and what the
next recompute makes of it (docs/editing.md, plan item 5). Every value is invented."""

import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from beancount.core.data import Transaction

from hearth import accounts, books, db
from hearth.disclosure import Concealed, Disclosure
from hearth.ledger_import import ImportRefused, import_ledger
from hearth.members import find
from hearth.review import entries as editing
from hearth.review.decision import NOT_OPEN, NOT_SPLIT
from hearth.review.desk import Changed, NotOpen, NotTheirs, TooMuch
from hearth.review.entrydesk import Checked, EntryDesk, Kept, Unbookable
from hearth.review.overlay import AMENDED, NOTE, WAS_PAYEE
from hearth.review.rulings import Facts, Part, RulingStore
from tests.books_file import holds_the_books
from tests.conftest import FakeClock
from tests.firstday import FirstDay, first_day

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
    it was on but not the loan, may no longer change how it is booked, at the desk or round
    it, and Avery's change stands."""
    from hearth.review.rulings import Action

    entry_id = id_of(based, "Joint lunch Zq")
    amend(based, "avery", "Joint lunch Zq", facts=Facts(account=LOAN))
    recompute(based)
    assert postings(in_books(based, entry_id))[0] == (LOAN, Decimal("-30.00"))
    with pytest.raises(NotTheirs):
        amend(based, "blake", "Joint lunch Zq", category="Expenses:Zq:Books")
    with pytest.raises(NotTheirs):
        amend(based, "blake", "Joint lunch Zq", facts=Facts(account=JOINT))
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
