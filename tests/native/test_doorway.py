"""The native app's doorway answers with disclosure's views, and with nothing else.

The figures are the ones worked out by hand in ``tests/household.py``. The last test is the
doorway's share of the privacy boundary: whatever a viewer asks, under every sharing scenario
the page crawl uses, no datum they may not see is in any answer the app is given once they have
signed in to the bridge.
"""

import json
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth import accounts, books, ledger_import
from hearth.books import LedgerError
from hearth.disclosure import may_learn, rulings_in
from hearth.disclosure.journal import Show
from hearth.figures import MOVED_IN, MOVED_OUT
from hearth.native import doorway as asks
from hearth.native import editing
from hearth.native.bridge import Acted, Bridge, Outcome
from hearth.native.common import Decided
from hearth.native.doorway import Doorway
from hearth.native.importer import Importer
from hearth.plaid.approval import Approval
from hearth.refresh import ASKING, Begun, Refresher
from hearth.review.ids import says
from hearth.review.queue import Order
from hearth.review.rulings import RulingStore
from hearth.sharing import DEFAULT_SHARED, Facet
from hearth.told import Numbered
from tests import household
from tests import learned as learned_household
from tests.conftest import World, password_of
from tests.household import USERNAMES
from tests.learned import Learned
from tests.native.leaving import JOINT_ROW, LEAVE_NOTE, REVIEWERS, add_joint_row, leave_it
from tests.sequences import FIRST_LEAVE, FIRST_RULING, number_from, told_bare
from tests.test_privacy_boundary import LEARNED_SCENARIOS, SCENARIOS, TAX_SCENARIOS

FIXTURES = Path(__file__).parent / "fixtures"


def doorway(world: World, viewer: str) -> Doorway:
    return Doorway(world.settings, world.bookkeeper, viewer)


def amount(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def test_the_overview_is_the_households_net_worth_to_the_cent(world: World) -> None:
    answer = doorway(world, "avery").answer("overview")

    assert answer["state"] == "ready"
    assert answer["currency"] == "USD"
    assert answer["as_of"] == household.TODAY.isoformat()
    assert answer["connected"] is True
    worth = answer["net_worth"]
    assert isinstance(worth, dict)
    assert Decimal(worth["value"]) == amount(household.HOUSEHOLD_NET_WORTH)
    assert worth["is_known"] is True
    assert worth["is_partial"] is False
    assert worth["without"] == []


def test_money_crosses_as_a_decimal_string_never_a_float(world: World) -> None:
    answer = doorway(world, "avery").answer("overview")

    def floats(value: object) -> list[float]:
        if isinstance(value, float):
            return [value]
        if isinstance(value, dict):
            return [f for item in value.values() for f in floats(item)]
        if isinstance(value, list):
            return [f for item in value for f in floats(item)]
        return []

    assert floats(answer) == []
    history = answer["history"]
    assert isinstance(history, list)
    assert history
    assert Decimal(history[-1]["value"]) == amount(household.HOUSEHOLD_NET_WORTH)


def test_a_total_that_leaves_a_part_out_says_which(world: World) -> None:
    world.choose("avery", DEFAULT_SHARED - {Facet.NET_WORTH_TOTAL})

    worth = doorway(world, "casey").answer("overview")["net_worth"]

    assert isinstance(worth, dict)
    assert worth["is_partial"] is True
    assert set(worth["without"]) == {"Avery", "Joint accounts"}
    assert Decimal(worth["value"]) == amount(household.NET_WORTH["blake"]) + amount(
        household.NET_WORTH["casey"]
    )


def test_a_screen_that_does_not_exist_is_missing(world: World) -> None:
    assert doorway(world, "avery").answer("everything") == {"state": "missing"}


def test_someone_who_is_not_a_member_is_told_what_a_missing_screen_is(world: World) -> None:
    assert doorway(world, "mallory").answer("overview") == doorway(world, "avery").answer("nope")


def test_before_the_first_recompute_the_books_are_loading(world: World) -> None:
    waiting = books.Bookkeeper(world.bookkeeper_establish, world.clock)

    assert Doorway(world.settings, waiting, "avery").answer("overview") == {"state": "loading"}


def test_a_failed_first_recompute_says_so_in_one_sentence(world: World) -> None:
    def establish(now: datetime) -> books.Books:
        raise LedgerError("The ledger could not be read.")

    failed = books.Bookkeeper(establish, world.clock)
    failed.recompute(wait=True)

    assert Doorway(world.settings, failed, "avery").answer("overview") == {
        "state": "failed",
        "summary": "The ledger could not be read.",
    }


def test_moments_are_utc_to_the_second_in_one_shape(world: World) -> None:
    kolkata = timezone(timedelta(hours=5, minutes=30))
    world.clock.now = datetime(2026, 10, 15, 17, 30, 7, 250_000, tzinfo=kolkata)
    world.recompute()

    answer = doorway(world, "avery").answer("overview")

    assert answer["computed_at"] == "2026-10-15T12:00:07Z"


def test_the_overview_has_the_shape_the_app_decodes(world: World) -> None:
    """``overview.json`` is what the app's own tests decode (``apple/HearthKit``): a change of
    shape here that the app has not been taught fails on this side first."""
    example = json.loads((FIXTURES / "overview.json").read_text())

    assert differences(doorway(world, "avery").answer("overview"), example["answer"]) == []


def differences(told: object, example: object, at: str = "answer") -> list[str]:
    """Where `told` has another shape than `example`: other keys, or another kind of value.
    A null fits anything, as it is how a figure that is not known is written, and an empty
    list fits any list."""
    if told is None or example is None:
        return []
    if isinstance(told, dict) and isinstance(example, dict):
        if told.keys() != example.keys():
            return [f"{at}: keys {sorted(told)} != {sorted(example)}"]
        return [d for key in told for d in differences(told[key], example[key], f"{at}.{key}")]
    if isinstance(told, list) and isinstance(example, list):
        return differences(told[0], example[0], f"{at}[0]") if told and example else []
    return [] if type(told) is type(example) else [f"{at}: {type(told).__name__}"]


ADMINS_ALONE = frozenset({"ledger_owners"})
"""Screens only an admin is answered; anyone else is told what something missing is."""

NARROWED = {
    "account": "id",
    "transactions": "with",
    "review": "with",
    "review_row": "id",
    "statement_summary": "with",
    "income_statement": "with",
    "balance_sheet": "with",
    "year_by_year": "with",
    "price_history": "symbol",
    "ledger_check": "path",
    "entry": "id",
}
"""Screens that are asked with what narrows them, which the crawl asks every way
`narrowings` names. A screen added to `SCREENS` is asked plainly unless it is named here."""

REVIEW_ROWS = [(p[4], p[2], p[0], p[3], p[5]) for p in household.PILE] + [
    (m[4], m[2], m[0], m[3], m[5]) for m in household.MOVED
]
"""Every review row in the household: its id, account, day, amount and group."""

OWNER = {"Assets:Zq:CaseyChecking": "casey", "Assets:Zq:AverySolo": "avery"}
"""Whose desk each review row is on: its account's one owner."""


STATEMENTS = (
    "statement_summary",
    "income_statement",
    "balance_sheet",
    "year_by_year",
    "spending",
    "categories",
)
"""Screens that read the viewer's statements, there for every viewer whatever they share."""

STATEMENT_PERIODS: list[dict[str, object]] = [
    {},
    {"from": "2026-08-01", "to": "2026-08-31"},
    {"from": "2026-09-01", "to": "2026-10-15"},
    {"from": "2026-10-03", "to": "2026-10-03"},
    {"from": "2026-07-01", "to": "2026-09-30"},
]


KEPT_LEDGER = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Zq:KeptOnlyHereChecking USD
2026-01-01 open Expenses:Zq:KeptOnlyHereHobby USD
2026-01-01 open Equity:Zq:KeptOnlyHereOpening USD
2026-01-01 pad Assets:Zq:KeptOnlyHereChecking Equity:Zq:KeptOnlyHereOpening
2026-01-02 balance Assets:Zq:KeptOnlyHereChecking 4321.09 USD
2026-02-01 * "Zq Kept Only Here Atelier" "Easels"
  Expenses:Zq:KeptOnlyHereHobby 87.65 USD
  Assets:Zq:KeptOnlyHereChecking
"""
"""A ledger file nobody imported, read only when the app asks what it holds."""

KEPT_SECRETS = ("Assets:Zq:KeptOnlyHereChecking", "Expenses:Zq:KeptOnlyHereHobby", "4233.44")
"""What only that ledger says: its accounts, and its net worth today, which only the admin who
may bring a ledger in, and so asks what one holds, is told. The payee is in no answer at all."""

NOT_A_LEDGER = "Zq-never-echoed 6,543.21 at Zq Kept Only Here Atelier\n"
"""A file that is not a ledger, whose words are never told anyone."""


def ledger_paths(world: World) -> list[Path]:
    """Files the crawl asks what a ledger holds of: a ledger nobody imported, a file that is not
    a ledger, the household's own ledger where it is inherited, a folder, and nothing at all."""
    folder = world.settings.data_dir.parent / "elsewhere"
    folder.mkdir(exist_ok=True)
    (folder / "kept.beancount").write_text(KEPT_LEDGER)
    (folder / "notes.txt").write_text(NOT_A_LEDGER)
    return [
        folder / "kept.beancount",
        folder / "notes.txt",
        world.ledger,
        folder,
        folder / "nowhere.beancount",
    ]


def narrowings(world: World) -> list[tuple[str, dict[str, object]]]:
    """Every way the crawl narrows a screen: every account in the household by id, each
    member's and the one nobody owns among them, every category and payee in it, each chip,
    periods, windows, and things that are in nobody's books at all."""
    ids = [*world.account_ids.values(), "no-such-account"]
    categories = [*sorted({t[3] for t in household.TRANSACTIONS}), "Expenses", "Income"]
    words = [t[1] for t in household.TRANSACTIONS] + [p[1] for p in household.PILE]
    words += [m[1] for m in household.MOVED] + ["Transfer", "Memo", "zz-nothing"]
    asked: list[tuple[str, dict[str, object]]] = [("transactions", {})]
    asked += [("account", {"id": i}) for i in ids]
    asked += [("account", {"id": i, "from": "2026-09-01"}) for i in ids]
    asked += [("transactions", {"account": i}) for i in ids]
    asked += [("transactions", {"category": c}) for c in categories]
    asked += [("transactions", {"text": w}) for w in words]
    asked += [("transactions", {"show": s.value}) for s in Show]
    asked += [
        ("transactions", {"from": "2025-01-01", "to": "2026-12-31"}),
        ("transactions", {"from": "2026-09-01", "to": "2026-09-30", "show": "unreviewed"}),
    ]
    asked += [("transactions", {"offset": n, "limit": 1}) for n in range(0, 12, 3)]
    # The rows of the viewer's statements, by every category and all of them at once.
    asked += [("transactions", {"within": "statements", "limit": 200})]
    asked += [("transactions", {"within": "statements", "categories": [c]}) for c in categories]
    asked += [("transactions", {"categories": categories, "limit": 200})]
    # The rows of the viewer's own accounts alone, every way a figure leads to them.
    asked += [("transactions", {"within": "yours", "show": s.value, "limit": 200}) for s in Show]
    asked += [("transactions", {"within": "yours", "categories": [c]}) for c in categories]
    # The moves across the edge of the viewer's statements.
    asked += [("transactions", {"within": "across", "from": "2000-01-01", "limit": 200})]
    asked += [("transactions", {"within": "across", "show": s.value}) for s in Show]
    asked += [("transactions", {"within": "statements", "show": s.value}) for s in Show]
    # Every account's journal narrowed to every security in the household, cash and one
    # nobody holds among them.
    asked += [
        ("transactions", {"account": i, "security": s, "from": "2000-01-01", "limit": 200})
        for i in ids
        for s in [*household.SECURITIES, "USD", "ZQZZ"]
    ]
    asked += [
        ("transactions", {"account": i, "cost": True, "from": "2000-01-01", "limit": 200})
        for i in ids
    ]
    asked += [
        ("transactions", {"account": i, "security": s, "cost": True, "from": "2000-01-01"})
        for i in ids
        for s in household.SECURITIES
    ]
    # Every statement, for periods that cut months, a single day, a quarter, and none, at
    # market value and at cost, split every way.
    for period in STATEMENT_PERIODS:
        for valuation in ("market", "cost"):
            asked += [
                ("statement_summary", {**period, "valuation": valuation}),
                ("balance_sheet", {**period, "valuation": valuation}),
            ]
        asked += [
            ("income_statement", {**period, "columns": c}) for c in ("month", "quarter", "year")
        ]
    asked += [("year_by_year", {"valuation": v}) for v in ("market", "cost")]
    # Spending and categories, this month and every month the books hold, and one before any.
    months = ("2026-02", "2026-08", "2026-09", "2026-10")
    asked += [(screen, {"month": m}) for screen in ("spending", "categories") for m in months]
    groups = [*sorted({row[4] for row in REVIEW_ROWS}), "Kites", "zz-nothing"]
    asked += [("review", {})]
    orders = ("confidence", "sure", "amount", "date", "oldest", "account")
    asked += [("review", {"order": o}) for o in orders]
    asked += [("review", {"order": o, "elsewhere": True}) for o in orders]
    # A merchant's scope, its history's journal and the row itself, for every row there is,
    # the joint row a leave is on among them, whoever's it is.
    scoped = [row[0] for row in REVIEW_ROWS] + [JOINT_ROW, "no-such-row"]
    asked += [("review", {"merchant_of": r, "elsewhere": True}) for r in scoped]
    asked += [("transactions", {"merchant_of": r, "from": "1900-01-01"}) for r in scoped]
    asked += [("review_row", {"id": JOINT_ROW})]
    # A sitting begun before anything, as `starts` tells each member it: only the viewer's
    # own is theirs; anyone else's begins an empty one.
    asked += [
        (
            "review_sitting",
            {
                "since": world.told(u, Numbered.RULING, 0),
                "since_leave": world.told(u, Numbered.LEAVE, 0),
            },
        )
        for u in USERNAMES
    ]
    asked += [("review", {"account": i}) for i in ids]
    asked += [("review", {"category": c}) for c in ["-", *categories]]
    asked += [("review", {"group": g}) for g in groups]
    asked += [("review", {"text": w}) for w in words]
    asked += [("review_row", {"id": row[0]}) for row in REVIEW_ROWS]
    asked += [("review_row", {"id": "no-such-row"})]
    # Every security in the household, cash, and one nobody holds: a price history is a
    # holding's, so one the viewer may not see is missing, whoever holds it.
    symbols = [*household.SECURITIES, "USD", "ZQZZ"]
    asked += [("price_history", {"symbol": s}) for s in symbols]
    asked += [("ledger_check", {"path": str(path)}) for path in ledger_paths(world)]
    asked += [("ledger_check", {"path": "relative.beancount"})]
    # Every entry the books hold that anyone may change, gathered from the books themselves,
    # whoever's it is, invented ones, and a new entry asked of every account.
    asked += [("entry", {"id": entry_id}) for entry_id in [*editable(world), "no-such-entry"]]
    # And every bank's row by its review id, which opens in the same editor.
    asked += [("entry", {"id": row[0]}) for row in REVIEW_ROWS]
    asked += [("entry", {"account": i}) for i in ids]
    return asked


HAND_PAYEE = "Payee Zq Gharial Doorway"
HAND_NOTE = "Note Zq Gharial Doorway"
JOINT_HAND_PAYEE = "Payee Zq Tamarin Doorway"
JOINT_HAND_NOTE = "Note Zq Tamarin Doorway"


def by_hand(world: World) -> None:
    """Casey counts the loan Casey named and enters its interest by hand, with words of its
    own; Blake enters spending by hand on the savings Avery and Blake named, which hearth does
    not see. Each through the member's own desk."""
    from hearth.disclosure import Disclosure
    from hearth.members import find

    def desk(username: str) -> Any:
        conn = world.connect()
        member = find(conn, username)
        assert member is not None
        view = Disclosure.load(conn, member, world.bookkeeper.status)
        return conn, view.entry_desk(RulingStore(conn), world.clock)

    conn, casey = desk("casey")
    try:
        casey.count("Liabilities:Zq:CaseyLoan", day=household.OPENED, number=Decimal("-500.00"))
        casey.enter(
            "Liabilities:Zq:CaseyLoan",
            day=household.OCT,
            number=Decimal("-4.00"),
            currency="USD",
            category="Expenses:Zq:Gavials",
            words={"payee": HAND_PAYEE, "note": HAND_NOTE},
        )
    finally:
        conn.close()
    conn, blake = desk("blake")
    try:
        blake.enter(
            "Assets:Zq:JointSavings",
            day=household.OCT,
            number=Decimal("-9.17"),
            currency="USD",
            category="Expenses:Zq:Quetzals",
            words={"payee": JOINT_HAND_PAYEE, "note": JOINT_HAND_NOTE},
        )
    finally:
        conn.close()
    world.recompute()


def hand_secrets() -> Iterator[household.Secret]:
    """What the entries made by hand say: a payee with its account's transactions, or with
    the entry itself to whoever may change it, and a note to nobody but whoever may."""
    casey, joint = frozenset({"casey"}), household.JOINT
    yield household.secret(
        HAND_PAYEE,
        "casey's payee on an entry made by hand",
        household.any_of(household.among(casey), household.shared(Facet.TRANSACTIONS, casey)),
    )
    yield household.secret(
        HAND_NOTE, "casey's note on an entry made by hand", household.among(casey)
    )
    yield household.secret(
        JOINT_HAND_PAYEE,
        "blake's payee on an entry made by hand on the joint savings",
        household.any_of(household.among(joint), household.shared(Facet.TRANSACTIONS, joint)),
    )
    yield household.secret(
        JOINT_HAND_NOTE, "blake's note on an entry made by hand", household.among(joint)
    )


def editable(world: World) -> list[str]:
    """Every entry the books hold that anyone may change, by its id."""
    found = world.bookkeeper.status.books
    assert found is not None
    return sorted(found.editable)


def changers(world: World, entry_id: str) -> frozenset[str]:
    """Who may change an entry: an owner of every account it posts to (``access.may_amend``),
    as the household's own fixtures say who owns what."""
    found = world.bookkeeper.status.books
    assert found is not None
    owners = {a.ledger_account: a.owners for a in household.ACCOUNTS}
    owners |= {a.ledger_account: a.owners for a in household.NAMED}
    held = found.editable[entry_id].held
    each = [owners.get(account, frozenset()) for account in held]
    return frozenset(u for u in USERNAMES if each and all(u in o for o in each))


def positions() -> Iterator[household.Secret]:
    """What each position is, as the doorway writes it: its units and its price, each a quoted
    decimal, which every close of its price history is too. They go with its account's
    balances, as its symbol and its value do (``household.secrets``)."""
    for symbol, (held_in, units, price) in household.SECURITIES.items():
        owners = next(a.owners for a in household.ACCOUNTS if a.ledger_account == held_in)
        visible = household.shared(Facet.ACCOUNT_BALANCES, owners)
        yield household.secret(f'"units": "{units}"', f"{symbol} units", visible)
        yield household.secret(f'"{price}"', f"{symbol} price", visible)


def ledger_secrets() -> Iterator[household.Secret]:
    """What lives only in a ledger file the app asks about, which only an admin is told, and
    what is in a file that is not a ledger, or a payee of a ledger's, which nobody is."""
    for text in KEPT_SECRETS:
        yield household.secret(text, "a ledger file's", lambda v, _: v == household.ADMIN)
    for text in ("Zq-never-echoed", "6,543.21", "Kept Only Here Atelier"):
        yield household.secret(text, "a file's words", lambda _v, _c: False)


def decisions(world: World) -> list[tuple[str, frozenset[str], dict[str, object]]]:
    """Every review decision, on every row in the household and on rows that are in nobody's
    books, against every account and the categories, each with whose desk holds what it names
    (nobody's, for what is not there): as the row said, as it did not, and as a forged group
    would have it."""
    ids = [*world.account_ids.values(), "no-such-account"]
    found: list[tuple[str, frozenset[str], dict[str, object]]] = []
    for review_id, account, day, amount, group in [
        *REVIEW_ROWS,
        ("no-such-row", "Assets:Zq:CaseyChecking", household.OCT, "-1.00", "Unsure"),
    ]:
        mine = frozenset({OWNER[account]}) if review_id != "no-such-row" else frozenset()
        # A group is on the desk of everyone with a row in it, whichever row is named.
        grouped = frozenset(OWNER[row[1]] for row in REVIEW_ROWS if row[4] == group)
        said = says(account, day, Decimal(amount), "USD")
        stale = says(account, day, Decimal(amount) * 2, "USD")
        found += [
            ("accept", mine, {"row": review_id, "shown": "Expenses:Kites"}),
            ("exclude", mine, {"row": review_id, "says": stale}),
            ("book", mine, {"row": review_id, "says": stale, "category": "Expenses:Kites"}),
            ("accept_group", grouped, {"group": group, "rows": {review_id: "Expenses:Kites"}}),
            ("accept_group", frozenset(), {"group": "zz-forged", "rows": {review_id: "x"}}),
        ]
        found += [("book", mine, {"row": review_id, "says": said, "account": i}) for i in ids]
        found += [("move_row", mine, {"row": review_id, "says": said, "account": i}) for i in ids]
        found += [
            ("move_group", mine, {"title": group, "rows": {review_id: said}, "account": i})
            for i in ids
        ]
        found += [
            ("book", mine, {"row": review_id, "says": said, "category": "Expenses:Kites"}),
            ("exclude", mine, {"row": review_id, "says": said}),
            # A row of one member's own is left for nobody: refused, never recorded.
            ("leave", mine, {"row": review_id, "says": said, "note": "Note Zq crawl leave"}),
        ]
    # A leave nobody made, or another's, is taken back by nobody; nor is one named by a
    # number, which a token never is.
    found += [("undo_leave", frozenset(), {"leave": 999})]
    found += [("undo_leave", frozenset(), {"leave": str(FIRST_LEAVE)})]
    # Whose each ruling is, the crawl's own decisions among them, is the desk's to say.
    # A ruling on record is its author's alone to take back: an entry made by hand on the
    # joint savings is Blake's, never Avery's, though Avery owns the account too. One made
    # during the crawl is the viewer's own.
    # Each is named as a member is told it, and only its author's token for it names it: a
    # token a member was told is no other member's, and a ruling's number is nobody's.
    conn = world.connect()
    try:
        store = RulingStore(conn)
        numbers = sorted({*range(1, 40), *range(FIRST_RULING, FIRST_RULING + 40)})
        authors = {
            n: next(u for u, i in world.member_ids.items() if i == found_ruling[0].member_id)
            for n in numbers
            if (found_ruling := store.get(n)) is not None
        }
    finally:
        conn.close()
    for n in numbers:
        found += [("undo", frozenset(), {"ruling": n}), ("undo", frozenset(), {"ruling": str(n)})]
        found += [
            (
                "undo",
                frozenset({u}) if authors.get(n, u) == u else frozenset(),
                {"ruling": world.told(u, Numbered.RULING, n)},
            )
            for u in USERNAMES
        ]
        found += [
            (
                "undo_leave",
                frozenset({u}),
                {"leave": world.told(u, Numbered.LEAVE, n)},
            )
            for u in USERNAMES
            if n >= FIRST_RULING
        ]
    # Every act on an entry, on every entry anyone may change and one in nobody's books, as it
    # was not shown: on one not on the viewer's desk, missing, and nothing recorded.
    banks = {row[0]: frozenset({OWNER[row[1]]}) for row in REVIEW_ROWS}
    for entry_id in [*editable(world), *banks, "no-such-entry"]:
        mine = (
            banks[entry_id]
            if entry_id in banks
            else changers(world, entry_id)
            if entry_id != "no-such-entry"
            else frozenset()
        )
        shown: dict[str, object] = {"entry": entry_id, "version": STALE, "says": "zq-stale"}
        found += [
            ("amend", mine, {**shown, "set": {"note": "Zq forged note"}}),
            ("amend", mine, {**shown, "set": {"category": "Expenses:Kites"}}),
            ("put_back", mine, shown),
        ]
    # An entry of nothing and a count of what no currency writes, on every account: on one not
    # the viewer's own, missing; on their own, refused; on none, nothing is recorded.
    owned = {a.key: a.owners for a in household.ACCOUNTS}
    owned |= {a.key: a.owners for a in household.NAMED}
    for key, account_id in [*world.account_ids.items(), ("none", "no-such-account")]:
        mine = owned.get(key, frozenset())
        found += [
            (
                "enter",
                mine,
                {
                    "account": account_id,
                    "date": household.OCT.isoformat(),
                    "amount": "0",
                    "category": "Expenses:Kites",
                },
            ),
            (
                "count",
                mine,
                {"account": account_id, "date": household.OCT.isoformat(), "balance": "1E-20"},
            ),
        ]
    # Naming an account is every member's; a name of blanks is refused, naming nothing.
    found += [
        ("name_account", frozenset(USERNAMES), {"kind": "bank", "name": "   ", "owners": "1"})
    ]
    # No ledger is imported to match to, and none is brought in while HEARTH_LEDGER is set: an
    # admin's import starts and is refused, and anyone else's is missing.
    found += [
        ("bring_in_ledger", frozenset({household.ADMIN}), {"path": str(path)})
        for path in ledger_paths(world)[:1]
    ]
    found += [("match_accounts", frozenset(), {"matches": {i: "Assets:Zq:AverySolo"}}) for i in ids]
    # No ledger is brought in, so there is nothing to say whose: missing to everyone.
    found += [
        ("assign_owners", frozenset(), {"owners": {a.ledger_account: [u]}})
        for a in household.ACCOUNTS
        for u in USERNAMES
    ]
    # Adding a member, and entering the household's Plaid account, are an admin's alone; a
    # member's own keys are theirs to enter, refused here as each one's account has connections.
    admin = frozenset({household.ADMIN})
    found += [("add_member", admin, {"name": "Dana Moor", "username": "dana"})]
    found += [("plaid_keys", admin, {**CRAWLED_KEYS, "environment": "demo", "scope": "household"})]
    found += [("plaid_keys", frozenset(USERNAMES), {**CRAWLED_KEYS, "environment": "demo"})]
    # Whose a connected account is is said by its connection's member alone; a choice that
    # names nobody is refused, so nothing is claimed whoever asks.
    found += [
        ("claim_accounts", frozenset({u}), {"accounts": [{"id": i, "owners": STALE, "name": ""}]})
        for u, ids in plaid_accounts(world).items()
        for i in [*ids, "no-such-account"]
    ]
    return found


def plaid_accounts(world: World) -> dict[str, list[str]]:
    """Each member's connected accounts, by their Plaid ids."""
    from hearth.members import find
    from hearth.plaid.registry import Registry

    conn = world.connect()
    try:
        registry = Registry(conn)
        found: dict[str, list[str]] = {}
        for username in USERNAMES:
            member = find(conn, username)
            assert member is not None
            found[username] = sorted(
                a.account_id
                for item in registry.items_of(member.id)
                for a in registry.accounts_of(item.item_id)
            )
        return found
    finally:
        conn.close()


def bank_tokens(world: World, viewer: str) -> tuple[list[str], list[str]]:
    """The tokens `viewer` is told for their own connections, and every other token any
    connection in the household is told to any member as: theirs for another's connection, and
    another's for any."""
    from hearth.members import find
    from hearth.native.common import bank
    from hearth.plaid.registry import Registry
    from hearth.told import Viewer

    conn = world.connect()
    try:
        tellers = {}
        for username in USERNAMES:
            member = find(conn, username)
            assert member is not None
            tellers[username] = (member.id, Viewer.of(conn, member.id))
        own: list[str] = []
        others: list[str] = []
        for item in Registry(conn).all_items():
            for username, (member_id, teller) in tellers.items():
                token = bank(item.item_id, teller)
                mine = username == viewer and item.member == member_id and item.active
                (own if mine else others).append(token)
        return own, others
    finally:
        conn.close()


CRAWLED_KEYS = {"client_id": "crawled-client-id", "secret": "crawled-secret"}
"""Keys the crawl enters, which no answer may ever tell back."""


STALE = "AAAAAAAAAAAAAAAA"
"""A token shaped as one that names nothing: what a version from before a change reads as."""


def assert_within(narrowed: dict[str, object], whole: dict[str, object]) -> None:
    def rows(answer: dict[str, object]) -> list[str]:
        entries = answer["entries"]
        assert isinstance(entries, list)
        # Where it stands, the part of it a narrowing's categories are, and what the one account
        # a narrowing names held after it, say of the narrowing.
        return [
            json.dumps({k: v for k, v in e.items() if k not in ("position", "part", "balance")})
            for e in entries
        ]

    held = rows(whole)
    assert all(row in held for row in rows(narrowed)), "a narrowed journal found more"


def within_whole(narrowed: dict[str, Any], whole: dict[str, Any]) -> list[dict[str, Any]]:
    """The rows of a narrowed journal that are no row of the whole one. A narrowed row is the
    whole's row of its day whose accounts' sides hold its own, told by the same words, unless
    the narrowing leaves it a move of an account hearth does not see alone, which is told as
    such by which way it moved (``hearth.figures.MOVED_IN``), as it is to anyone it is all of."""

    def named(e: dict[str, Any]) -> list[tuple[str, str]]:
        return [(s["account"]["id"], s["amount"]) for s in e["sides"] if s["account"]]

    def holds(row: dict[str, Any], e: dict[str, Any]) -> bool:
        words = row["payee"] in (MOVED_IN, MOVED_OUT) or (
            (row["payee"], row["narration"]) == (e["payee"], e["narration"])
        )
        return (
            words
            and (row["date"], row["unreviewed"]) == (e["date"], e["unreviewed"])
            and all(side in named(e) for side in named(row))
        )

    return [row for row in narrowed["entries"] if not any(holds(row, e) for e in whole["entries"])]


def whose_crawl(
    door: Bridge | Doorway, world: World, whole: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Every narrowing screen asked under every choice the viewer is offered, plainly and
    narrowed every way the crawl narrows it, each answer held to the whole: it is there, a
    narrowed journal holds no row the whole one does not, and together they hold no word of the
    household's (a name, a payee, a note) that `whole`, what the viewer was told of
    everything, and the same screens asked of everything do not (``docs/native.md``, "Whose
    money"). A screen of the newest few may list under a narrowing what the whole lists past
    its few, so words are held to all the whole tells, not screen by screen. A narrowed figure
    is the sum of one part's accounts, which the whole may never write as one total: the
    caller's leak checks hold every figure to what the viewer may see. The answers, for them."""
    whose: Any = door.answer("overview")["whose"]
    offered = whose["choices"]
    assert offered[0]["key"] == whose["chosen"]
    narrowing = [name for name, screen in asks.SCREENS.items() if screen.narrows]
    asked: list[tuple[str, dict[str, object]]] = [(name, {}) for name in narrowing]
    asked += [(ask, given) for ask, given in narrowings(world) if ask in narrowing]
    texts = [
        text.replace(",", "")
        for secret in [
            *household.secrets(world.account_ids),
            *household.history_secrets(),
            *positions(),
            *ledger_secrets(),
            *hand_secrets(),
        ]
        for text in secret.texts
        if any(c.isalpha() for c in text)
    ]
    found: list[dict[str, Any]] = []
    for ask, given in asked:
        # A journal is asked for all its rows, so a narrowed page of them is not compared with
        # a different page of the whole; one asked at an offset is a page of either.
        paged = "offset" in given
        if ask == "transactions" and not paged:
            given = {**given, "limit": asks.MOST}
        everything = door.answer(ask, given)
        whole = [*whole, everything]
        for choice in offered[1:]:
            answer = door.answer(ask, {**given, "whose": choice["key"]})
            found.append(answer)
            if answer["state"] != "ready":
                # Only what is missing of everything, or names an account or a row of one
                # outside the part, is not there under it.
                assert answer == {"state": "missing"}, (ask, given, choice["label"])
                naming = {"account", "merchant_of"} & set(given)
                assert everything["state"] != "ready" or naming, (ask, given, choice["label"])
                continue
            assert everything["state"] == "ready", (ask, given)
            told: Any = answer["whose"]
            assert told["chosen"] == choice["key"]
            assert told["choices"] == offered
            if ask == "transactions" and not paged:
                # Words are found in what a row is told as, which a narrowing may tell as a move.
                unworded = {k: v for k, v in given.items() if k != "text"}
                extra = within_whole(
                    answer, door.answer(ask, unworded) if "text" in given else everything
                )
                assert not extra, (ask, given, choice["label"], extra)
    held = household.Seen("\n".join(json.dumps(answer) for answer in whole))
    seen = household.Seen("\n".join(json.dumps(answer) for answer in found))
    beyond = [text for text in texts if text in seen and text not in held]
    assert not beyond, f"a narrowed answer told words the whole did not: {beyond}"
    return found


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_no_answer_holds_what_its_viewer_may_not_see(
    world: World, scenario: str, viewer: str
) -> None:
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)

    # Every ruling and leave from here on is numbered from far beyond any count an answer
    # holds, so none of them can pass for one, and none may be told (`told_bare`).
    number_from(world)
    by_hand(world)
    # A joint row Avery left for Blake, with a note of the leave's own.
    add_joint_row(world)
    leave_it(world)
    # Asked as the app asks: through a bridge the viewer signed in to with their password, once
    # it has synced every member's connection, one of which needs its member to sign in again,
    # so the banks screen has every member's outcome to keep to the viewer's own.
    world.plaid.require_login(world.item_ids["blake"])
    syncs = Refresher(
        world.settings,
        replace(world.setup, approval=Approval.of(ASKING)),
        world.bookkeeper,
        world.clock,
    )
    assert syncs.start() is Begun.STARTED
    syncs.wait()
    importer = Importer(world.bookkeeper, world.clock)
    # Every answer worked out at once: a slow screen off the wire is `worker`'s test.
    door = Bridge(world.settings, world.bookkeeper, world.clock, syncs, importer, None, world.setup)
    assert door.sign_in(viewer, password_of(viewer)) is Outcome.SIGNED_IN
    plain = [ask for ask in asks.SCREENS if ask not in NARROWED]
    answers = [door.answer(ask) for ask in plain]
    # Every screen is there for everyone but one of an admin's, which is missing to anyone else.
    assert all(
        answer["state"] == "ready"
        or (ask in ADMINS_ALONE and viewer != household.ADMIN and answer == {"state": "missing"})
        for ask, answer in zip(plain, answers, strict=True)
    ), [(ask, a["state"]) for ask, a in zip(plain, answers, strict=True)]
    whole = door.answer("transactions", {"limit": asks.MOST})
    for ask, given in narrowings(world):
        answer = door.answer(ask, given)
        answers.append(answer)
        # Every statement is there for every viewer: one of nothing but their own, if need be.
        assert answer["state"] == "ready" or ask not in STATEMENTS, (ask, given)
        if ask == "transactions" and answer["state"] == "ready":
            # Narrowing the journal only ever leaves out: it never finds what the whole of it
            # did not hold, whatever it is asked to look for.
            assert_within(answer, whole)
    answers += whose_crawl(door, world, answers)
    # Every decision there is, on every row: one on a row on nobody's desk, or anyone else's,
    # changes nothing and is told what a row that does not exist is told.
    conn = world.connect()
    try:
        rulings = RulingStore(conn)
        for action, desks, given in decisions(world):
            before = rulings.newest()
            done = door.act(action, given)
            told = done.value if isinstance(done, Acted) else done.wire()
            answers.append({"action": action, "told": told})
            if viewer not in desks:
                assert done is Acted.MISSING, (action, given, done)
                assert rulings.newest() == before
            if action in editing.ACTS:
                # Every act on an entry here is one the desk refuses, whoever asks.
                assert rulings.newest() == before, (action, given, done)
            importer.wait()
    finally:
        conn.close()
    assert not world.settings.ledger_base.exists(), "a ledger was brought in"
    world.recompute()
    answers += [door.answer(ask) for ask in asks.SCREENS if ask not in NARROWED]
    answers += [door.answer(ask, given) for ask, given in narrowings(world) if "review" in ask]
    # The doorway writes money without the thousands separators a page shows it with.
    seen = household.Seen("\n".join(json.dumps(answer) for answer in answers))

    leaked = [
        f"{secret.what}: {text!r}"
        for secret in [
            *household.secrets(world.account_ids),
            *household.history_secrets(),
            *positions(),
            *ledger_secrets(),
            *hand_secrets(),
        ]
        if not secret.visible(viewer, choices)
        for text in secret.texts
        if text.replace(",", "") in seen
    ]
    assert not leaked, f"{viewer} could see private data: {leaked}"
    assert not [key for key in CRAWLED_KEYS.values() if key in seen], "keys were told back"
    # A connection is told only to its own member, by a token of theirs (``common.bank``): no
    # other member's Plaid Item id is told, nor any other token of any member's connection.
    own_banks, other_banks = bank_tokens(world, viewer)
    told_items = [i for u, i in world.item_ids.items() if u != viewer and i in seen]
    assert not told_items, f"{viewer} was told another member's Item id"
    assert not [t for t in other_banks if t in seen], f"{viewer} was told another bank's token"
    assert all(t in seen for t in own_banks), "the viewer's own banks are named"
    # A leave's note is its author's and those it was left for, whatever anyone shares.
    assert (LEAVE_NOTE in seen) == (viewer in REVIEWERS), viewer

    # Whatever anyone shares, nobody's queue is anyone else's: no row another member reviews,
    # not its id nor its payee, is in any review screen or any decision's reply.
    reviewing = household.Seen(
        "\n".join(
            json.dumps(door.answer(ask, given))
            for ask, given in [("where", {}), *narrowings(world)]
            if "review" in ask or ask == "where"
        )
        + json.dumps([a for a in answers if "action" in a])
    )
    others = [row for row in household.PILE + household.MOVED if OWNER[row[2]] != viewer]
    found = [text for row in others for text in (row[1], row[4]) if text in reviewing]
    if viewer not in REVIEWERS:
        found += [JOINT_ROW] if JOINT_ROW in reviewing else []
    assert not found, f"{viewer} was shown another member's review rows: {found}"
    # Nor any number of a household-wide sequence: what a member is told of a ruling, a
    # leave or a version is a token of their own (``hearth.told``).
    assert told_bare(world, answers) == [], viewer


@pytest.mark.parametrize("facet", list(Facet))
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_no_statement_holds_what_a_part_shared_in_all_but_one_facet_keeps(
    world: World, facet: Facet, viewer: str
) -> None:
    """Every member shares every facet but one, the same one: every part not the viewer's is
    left out of their statements, and no statement, nor the journal of a statement's rows,
    holds a datum the viewer may not see, on any tab, period, split or valuation."""
    choices = dict.fromkeys(household.USERNAMES, frozenset(Facet) - {facet})
    for username, shared in choices.items():
        world.choose(username, shared)
    door = Doorway(world.settings, world.bookkeeper, viewer)

    answers = [door.answer(ask, given) for ask, given in narrowings(world) if ask in STATEMENTS]
    answers += [
        door.answer(ask, given)
        for ask, given in narrowings(world)
        if ask == "transactions" and "within" in given
    ]
    assert all(answer["state"] == "ready" for answer in answers)
    seen = household.Seen("\n".join(json.dumps(answer) for answer in answers))

    leaked = [
        f"{secret.what}: {text!r}"
        for secret in [*household.secrets(world.account_ids), *positions()]
        if not secret.visible(viewer, choices)
        for text in secret.texts
        if text.replace(",", "") in seen
    ]
    assert not leaked, f"{viewer} could see private data: {leaked}"
    mine = {"avery": ["Avery", "Joint accounts"], "blake": ["Blake", "Joint accounts"]}
    parts = [a["scope"]["parts"] for a in answers if isinstance(a.get("scope"), dict)]  # type: ignore[index]
    assert all(p == mine.get(viewer, ["Casey"]) for p in parts), parts


def every_answer(door: Doorway, world: World) -> list[dict[str, Any]]:
    """Every screen the viewer can ask for, plainly and every way the crawl narrows it."""
    found = [door.answer(ask) for ask in asks.SCREENS if ask not in NARROWED]
    return found + [door.answer(ask, given) for ask, given in narrowings(world)]


def taxed_flags(answers: list[dict[str, Any]]) -> list[object]:
    """Whatever every answer says of whether the viewer's statements hold any tax."""
    return [
        flag
        for answer in answers
        for flag in (answer.get("taxed"), (answer.get("scope") or {}).get("taxed"))
        if flag is not None
    ]


@pytest.mark.parametrize("scenario", TAX_SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_a_members_tax_reaches_no_answer_its_viewer_may_not_see(
    world: World, scenario: str, viewer: str
) -> None:
    """Blake pays tax in a month that is over and in this one. No answer holds it for anyone
    who may not see Blake's categories or transactions; and whether a viewer's statements hold
    any tax, which the app's switch goes by, is judged on their statements alone: it is what
    it was before Blake paid any, unless Blake is in them."""
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)
    door = Doorway(world.settings, world.bookkeeper, viewer)
    before = taxed_flags(every_answer(door, world))
    assert before, "every statement and the overview say it"
    assert not any(before), "nobody's books hold tax yet"

    with world.ledger.open("a") as ledger:
        ledger.write("\n" + household.tax_text())
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure
    answers = every_answer(door, world)
    seen = household.Seen("\n".join(json.dumps(answer) for answer in answers))

    for secret in household.tax_secrets():
        present = [text for text in secret.texts if text.replace(",", "") in seen]
        if not secret.visible(viewer, choices):
            assert not present, f"{viewer} could see {secret.what}: {present!r}"
    in_statements = viewer == "blake" or choices["blake"] == frozenset(Facet)
    after = taxed_flags(answers)
    assert after == [in_statements] * len(after), (viewer, scenario)


@pytest.mark.parametrize("scenario", LEARNED_SCENARIOS)
@pytest.mark.parametrize("viewer", learned_household.USERNAMES)
def test_no_answer_carries_a_category_a_suggestion_could_have_carried(
    learned: Learned, scenario: str, viewer: str
) -> None:
    """The doorway's share of the suggestions' boundary (``tests/learned.py``): no answer holds
    another member's category, and a reason is told only on a row the viewer reviews."""
    choices = dict.fromkeys(learned_household.USERNAMES, DEFAULT_SHARED)
    choices.update(LEARNED_SCENARIOS[scenario])
    for username, shared in choices.items():
        learned.choose(username, shared)
    door = Doorway(learned.fresh.settings, learned.fresh.bookkeeper, viewer)

    ids = [*learned.account_ids.values(), "no-such-account"]
    categories = [f"Expenses:Zq:{word}" for word in learned_household.SECRETS] + ["Expenses"]
    words = [
        learned_household.DELI,
        learned_household.GROCER,
        learned_household.MARKET,
        *learned_household.SECRETS,
    ]
    asked: list[tuple[str, dict[str, object]]] = [("transactions", {"limit": asks.MOST})]
    asked += [("account", {"id": i}) for i in ids]
    asked += [("transactions", {"account": i}) for i in ids]
    asked += [("transactions", {"category": c}) for c in categories]
    asked += [("transactions", {"text": w}) for w in words]
    asked += [("transactions", {"show": "unreviewed"})]
    # Review, every way it is narrowed, and every row of everyone's pile on its own.
    pile = learned.pile()
    asked += [("review", {"category": c}) for c in categories]
    asked += [("review", {"text": w}) for w in words]
    asked += [("review", {"account": i}) for i in ids]
    asked += [("review", {"group": g}) for g in sorted({i.group for i in pile})]
    asked += [("review", {"order": o.value}) for o in Order]
    asked += [("review_row", {"id": i.review_id}) for i in pile]
    answers = [door.answer(ask) for ask in asks.SCREENS if ask not in NARROWED]
    answers += [door.answer(ask, given) for ask, given in asked]
    # Every decision on a row of another's desk is told it is missing, and records nothing,
    # whatever it would book it to: one of the secret categories among them.
    owner = {i.review_id: learned_household.OWNERS[i.account] for i in pile}
    others = [i for i in pile if viewer not in owner[i.review_id]]
    grouped = {i.group for i in pile if viewer in owner[i.review_id]}
    conn = learned.fresh.connect()
    try:
        rulings = RulingStore(conn)
        before = rulings.newest()
        for item in others:
            for category in categories:
                tries: list[tuple[str, dict[str, object]]] = [
                    ("accept", {"row": item.review_id, "shown": category}),
                    ("accept_group", {"group": item.group, "rows": {item.review_id: category}}),
                    ("book", {"row": item.review_id, "says": item.says, "category": category}),
                    ("exclude", {"row": item.review_id, "says": item.says}),
                    ("move_row", {"row": item.review_id, "says": item.says, "category": category}),
                    (
                        "move_group",
                        {"title": "x", "rows": {item.review_id: item.says}, "category": category},
                    ),
                ]
                for action, given in tries:
                    done = door.act(action, given)
                    if action == "accept_group" and item.group in grouped:
                        # A group is on the desk of everyone with a row in it: another's row
                        # in it is told what a row that is not there is, and decides nothing.
                        assert isinstance(done, Decided), (given, done)
                        assert done.rows == 0, (given, done)
                    else:
                        assert done is Acted.MISSING, (action, given)
        assert rulings.newest() == before
    finally:
        conn.close()
    seen = household.Seen("\n".join(json.dumps(answer) for answer in answers))

    leaked = [
        word
        for word, owner in learned_household.SECRETS.items()
        if word in seen and not learned_household.may_see(viewer, owner, choices)
    ]
    assert not leaked, f"{viewer} could see another member's categories: {leaked}"
    reviews = {
        learned.account_ids[account]
        for account, owners in learned_household.OWNERS.items()
        if viewer in owners
    }
    reasons = []
    for answer in answers:
        entries = answer.get("entries", [])
        assert isinstance(entries, list)
        for entry in entries:
            if entry["reason"] is not None:
                assert {a["id"] for a in entry["accounts"]} <= reviews, entry
                reasons.append(entry["reason"])
    mine = {"avery": "Pantry once before", "blake": "As your ledger books it"}
    assert mine[viewer] in reasons if viewer in mine else reasons == []

    # Review in the app shows only the viewer's own rows, and the journal says of each the
    # very words Review does: one source for a row's reason.
    said: dict[str, str] = {}
    shown: list[Any] = answers
    for answer in shown:
        rows = answer.get("rows")
        found = [*(rows if isinstance(rows, list) else []), *filter(None, [answer.get("row")])]
        found += [
            r for g in answer.get("groups", []) for r in g.get("rows", []) if isinstance(r, dict)
        ]
        for row in found:
            assert row["account"]["id"] in reviews, row
            assert said.setdefault(row["id"], row["reason"]) == row["reason"], row
    for answer in shown:
        for entry in answer.get("entries", []):
            if entry["review"] is not None:
                assert entry["reason"] == said[entry["review"]], entry
    assert (mine[viewer] in said.values()) if viewer in mine else said == {}


NOBODYS = "Assets:Zq:KeptAsideNobodys"
"""An account of the base nobody has claimed yet: no row of the household's names it."""

NOBODYS_LEDGER = f"""
{household.OPENED} open {NOBODYS} USD
{household.OCT} * "Zq Wigwam Kept Aside" "Tent pegs"
  {NOBODYS}  -246.81 USD
  Expenses:Zq:WigwamKeptAside
{household.OPENED} open Expenses:Zq:WigwamKeptAside USD
"""
"""What only that account's history holds, seen by nobody until it is someone's."""


def nobodys_secrets() -> Iterator[household.Secret]:
    """The account nobody owns is named to the admin alone, who says whose it is; its history
    is nobody's, so nobody sees it in this crawl, which never says it is theirs."""
    yield household.secret(
        NOBODYS, "the base account nobody owns", lambda v, _: v == household.ADMIN
    )
    yield household.secret("KeptAsideNobodys", "its name", lambda v, _: v == household.ADMIN)
    for text in ("Wigwam Kept Aside", "Tent pegs", "246.81", "WigwamKeptAside"):
        yield household.secret(text, "its history", lambda _v, _c: False)


def based(world: World) -> World:
    """The household with its ledger brought in as a base rather than inherited where it is,
    as the app leaves one, recomputed: so matching has a ledger to weigh every member's
    connections against, with every member's base accounts and one nobody owns in it, and one
    more nobody has claimed yet (`NOBODYS`)."""
    with world.ledger.open("a") as ledger:
        ledger.write(NOBODYS_LEDGER)
    settings = replace(world.settings, ledger=None)
    ledger_import.import_ledger(settings, world.ledger, now=world.clock())
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), world.clock
    )
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure
    return replace(world, settings=settings, bookkeeper=keeper)


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_no_ledger_answer_over_an_imported_base_holds_what_its_viewer_may_not_see(
    world: World, scenario: str, viewer: str
) -> None:
    """The ledger's screens and acts over the household's ledger brought in as a base, under
    every sharing scenario: matching weighs every member's connections against every member's
    base accounts and the one nobody owns, and no answer holds a datum its viewer may not see,
    nor names an account of the base they do not own."""
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)
    over = based(world)
    door = Bridge(over.settings, over.bookkeeper, over.clock, importer=None, worker=None)
    assert door.sign_in(viewer, password_of(viewer)) is Outcome.SIGNED_IN
    answers: list[object] = [door.answer(ask) for ask in ("ledger", "matching")]
    answers += [door.answer("ledger_check", {"path": str(p)}) for p in ledger_paths(over)]
    names = [a.ledger_account for a in household.ACCOUNTS] + ["Assets:Zq:Nowhere"]
    listed: Any = door.answer("matching")["accounts"]
    connected = [a["id"] for a in listed]
    for account in [*connected, *over.account_ids.values(), "no-such-account"]:
        for to in names:
            answers.append(str(door.act("match_accounts", {"matches": {account: to}})))
    # Whose each account is, said of every account the base opens and one it does not, as
    # each member and as nobody: only the admin is answered, and nothing is claimed but
    # what the admin says last.
    owners: Any = door.answer("ledger_owners")
    answers.append(owners)
    conn = over.connect()
    try:
        before = sorted((a.ledger_account, sorted(a.owners)) for a in accounts.all_accounts(conn))
    finally:
        conn.close()
    tries = [
        {account: who, NOBODYS: ["casey"]}
        for account in [*names, "Expenses:Zq:WigwamKeptAside"]
        for who in [[u] for u in USERNAMES] + [list(USERNAMES), ["zz-nobody"]]
    ]
    tries += [{NOBODYS: ["zz-nobody"]}, {NOBODYS: []}]
    for chosen in tries:
        done = door.act("assign_owners", {"owners": chosen})
        answers.append(str(done))
        if viewer != household.ADMIN:
            assert done is Acted.MISSING, (chosen, done)
        else:
            assert done in (Acted.MISSING, Acted.REFUSED), (chosen, done)
    conn = over.connect()
    try:
        after = sorted((a.ledger_account, sorted(a.owners)) for a in accounts.all_accounts(conn))
    finally:
        conn.close()
    assert after == before, "a claim was made or changed"
    if viewer == household.ADMIN:
        assert [a["account"] for a in owners["accounts"]] == [NOBODYS]
        done = door.act("assign_owners", {"owners": {NOBODYS: ["casey"]}})
        assert done is Acted.ASSIGNED
        over.bookkeeper.recompute(wait=True)
        assert over.bookkeeper.status.failure is None
        # Casey's now, so nothing of it reaches the admin who said so.
        answers += [door.answer(ask) for ask in ("ledger", "matching", "ledger_owners")]
        assert door.answer("ledger_owners")["accounts"] == []
    else:
        assert owners == {"state": "missing"}
    seen = household.Seen("\n".join(json.dumps(answer) for answer in answers))

    leaked = [
        f"{secret.what}: {text!r}"
        for secret in [
            *household.secrets(over.account_ids),
            *ledger_secrets(),
            *nobodys_secrets(),
        ]
        if not secret.visible(viewer, choices)
        for text in secret.texts
        if text.replace(",", "") in seen
    ]
    assert not leaked, f"{viewer} could see private data: {leaked}"
    matching = json.dumps(answers[1])
    owned = {a.ledger_account for a in household.ACCOUNTS if viewer in a.owners}
    named = [a.ledger_account for a in household.ACCOUNTS if a.ledger_account in matching]
    assert set(named) <= owned, f"{viewer} was named accounts of the base not theirs: {named}"


@pytest.mark.parametrize(("viewer", "assignee"), [("blake", "casey"), ("casey", "blake")])
def test_an_account_said_to_be_another_members_changes_no_answer_a_member_is_given(
    world: World, viewer: str, assignee: str
) -> None:
    """The admin says the base's account nobody owned is another member's, who shares nothing:
    every answer the viewer is given, every screen and every way the crawl narrows one, is the
    same before and after it, byte for byte, but for when the books were computed."""
    over = based(world)
    world.choose(assignee, frozenset())
    over.bookkeeper.recompute(wait=True)
    door = Doorway(over.settings, over.bookkeeper, viewer)

    def told() -> str:
        found = every_answer(door, over)
        return json.dumps(
            [{k: v for k, v in a.items() if k not in ("computed_at", "recomputing")} for a in found]
        )

    before = told()
    admin = Doorway(over.settings, over.bookkeeper, household.ADMIN)
    assert admin.act("assign_owners", {"owners": {NOBODYS: [assignee]}}) is Acted.ASSIGNED
    over.bookkeeper.recompute(wait=True)
    assert over.bookkeeper.status.failure is None

    assert told() == before
    mine = Doorway(over.settings, over.bookkeeper, assignee)
    assert "Wigwam Kept Aside" in json.dumps(every_answer(mine, over)), "it is theirs now"


LEDGER_PRICED = f"""
{household.OPENED} commodity ZQLP
2026-10-01 * "A private holding only the ledger prices"
  Assets:Zq:BlakeSolo  3 ZQLP {{40.00 USD}}
  Equity:Opening
2026-10-13 price ZQLP 41.4141 USD
2026-08-31 price ZQBB 688.8888 USD
"""
"""Blake's sole account, holding a commodity only the ledger prices, and a price the ledger
states of what it already holds, on a day nothing else prices it."""


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_a_price_the_ledger_states_is_told_only_to_whoever_may_see_a_holding_of_it(
    world: World, scenario: str, viewer: str
) -> None:
    """A price is a market fact, but one the household's own ledger states of a private
    holding is the household's: every screen, each price history among them, tells it only
    to a viewer who may see a holding of it, as a stored price is told."""
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)
    with world.ledger.open("a") as ledger:
        ledger.write(LEDGER_PRICED)
    world.recompute()
    door = Bridge(world.settings, world.bookkeeper, world.clock, importer=None, worker=None)
    assert door.sign_in(viewer, password_of(viewer)) is Outcome.SIGNED_IN
    answers: list[object] = [door.answer(ask) for ask in asks.SCREENS if ask not in NARROWED]
    answers += [door.answer("price_history", {"symbol": s}) for s in ("ZQLP", "ZQBB")]
    answers += [door.answer(ask, given) for ask, given in narrowings(world)]
    seen = json.dumps(answers)

    visible = household.shared(Facet.ACCOUNT_BALANCES, frozenset({"blake"}))
    for text in ("41.4141", "688.8888", "ZQLP"):
        # Told as a word of its own: an account's random id may hold the same letters.
        told = re.search(rf"(?<![\w-]){re.escape(text)}(?![\w-])", seen) is not None
        if visible(viewer, choices):
            # The crawl reaches it: told where the holding is.
            assert told, f"{viewer} was not told {text!r}"
        else:
            assert not told, f"{viewer} could see the ledger's price: {text!r}"
