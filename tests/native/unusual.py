"""An invented household on disk with the rows of Review the sample has none of: what the Mac
app's snapshots and UI tests of them are drawn on.

    uv run python -m tests.native.unusual <folder>

prints the data directory it made under `folder`; Avery and Blake sign in with the passwords
``tests.conftest.password_of`` gives them. Every name and figure is invented.

Avery's bank (``tests.test_carrying``) is connected and carried on from the household's own
ledger, its card claimed by Avery and Blake together, and in Avery's Review wait:

- the checking account's difference with its bank, which the bank reports 8.00 short of the
  ledger and every row it sent (``books.reconciling``);
- a count of a cash jar Avery named that disagrees with the books by 7.66 (``review.hand``);
- a row of the joint card Blake left for Avery, with a note (``review.leaves``);
- and none of the joint card's row Blake decided: a debug build books it from a screen shown
  before Blake did, so the engine answers that it changed (`-reviewState changed:<payee>`);
- a payment from checking to a store card nobody connected, which Avery answered twice before as
  the store card Avery named, so "Where did it go?" offers that answer (``where.learned``);
- and five pay days the bank calls transfers in, one merchant's words alike, which nothing pairs
  and nothing suggests: one group "Where did it go?" asks of, with no answer to begin with, as
  Plaid's Sandbox sends a payroll's deposits (``WREN``).
"""

import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from hearth import accounts, matching
from hearth.config import Settings
from hearth.native.common import Acted, Decided
from hearth.native.doorway import Doorway
from hearth.plaid.fake import FakeAccount, FakeInstitution, FakeTransaction
from tests.conftest import FakeClock
from tests.test_carrying import (
    BANK,
    BROKERAGE,
    CARD,
    CARD_CREDIT,
    CHECKING,
    CHECKING_HELD,
    NOW,
    PAYMENT,
    build,
)

STORE_CARD = "Payment to Zq Pipit store card 7788"
"""What the bank calls a payment to a card nobody connected."""
JAR = "Zq Cash jar"
STORE = "Zq Pipit store card"
LEFT_NOTE = "Zq yours, the hardware run"
HOME = "Expenses:Zq:Home"
"""What Blake booked the other joint row as, after Avery's screen last showed it."""
GATE = "Zq Hardware Ibis"
HARDWARE = "HOME_IMPROVEMENT_HARDWARE"

WREN = "ACH Electronic CreditZQ WREN PAY 004411"
"""What the bank calls each pay day's deposit: a transfer in, from an account it does not name."""
WREN_PAID = Decimal("1200.00")
WREN_DAYS = tuple(date(2026, 9, 4) + timedelta(weeks=week) for week in range(5))
TRANSFER_IN = "TRANSFER_IN_ACCOUNT_TRANSFER"

PAID = (date(2026, 9, 8), date(2026, 9, 22))
"""The store card's payments Avery answered before; another comes after."""
LATER = date(2026, 10, 9)


def _bank() -> FakeInstitution:
    """The carried household's bank, its checking account also paying the store card."""
    payments = tuple(FakeTransaction(STORE_CARD, Decimal("45.00"), day, PAYMENT) for day in PAID)
    # Plaid's amounts are what left the account: a deposit is negative.
    payments += tuple(FakeTransaction(WREN, -WREN_PAID, day, TRANSFER_IN) for day in WREN_DAYS)
    found = []
    for account in BANK.accounts:
        if account.key == "chk":
            account = FakeAccount(
                account.key,
                account.name,
                account.mask,
                account.type,
                account.subtype,
                account.current,
                transactions=(*(account.transactions or ()), *payments),
            )
        found.append(account)
    return FakeInstitution(BANK.id, BANK.name, tuple(found))


def ask(door: Doorway, screen: str, given: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the doorway answers `screen`, read as the app reads it."""
    return cast(dict[str, Any], door.answer(screen, given or {}))


def _done(found: object) -> Decided:
    assert isinstance(found, Decided), found
    return found


def build_unusual(root: Path) -> Settings:
    """The household, made under `root`, as each member would have made it."""
    root.mkdir(parents=True, exist_ok=True)
    clock = FakeClock(NOW)
    household = build(
        root, clock, institution=_bank(), match=("chk", "ira"), claims=(CHECKING, BROKERAGE)
    )
    fresh = household.fresh
    conn = fresh.connect()
    try:
        # The card is Avery's and Blake's: its rows are either's to decide.
        accounts.claim(
            conn,
            ledger_account=CARD,
            name="Card",
            owners=[fresh.member_ids["avery"], fresh.member_ids["blake"]],
            now=NOW,
        )
    finally:
        conn.close()
    matching.confirm(fresh.settings, [(household.accounts["card"], CARD)], now=NOW)
    keeper = fresh.bookkeeper

    def door(who: str) -> Doorway:
        return Doorway(fresh.settings, keeper, who, clock=clock)

    def recompute() -> None:
        keeper.recompute(wait=True)
        assert keeper.status.failure is None, keeper.status.failure

    recompute()
    avery = door("avery")

    # A cash jar Avery keeps by hand: counted, spent from, and counted again short.
    naming = ask(avery, "kept")["naming"]
    alone = next(c["key"] for c in naming["owners"] if c["label"].startswith("Just"))
    assert (
        _done(avery.act("name_account", {"kind": "cash", "name": JAR, "owners": alone})).outcome
        is Acted.NAMED
    )
    recompute()
    # And the store card nobody connected, which the checking account pays.
    assert (
        _done(avery.act("name_account", {"kind": "card", "name": STORE, "owners": alone})).outcome
        is Acted.NAMED
    )
    recompute()
    listed = {a["name"]: a["id"] for g in ask(avery, "accounts")["groups"] for a in g["accounts"]}
    jar, store = listed[JAR], listed[STORE]
    for action, given in (
        ("count", {"account": jar, "date": "2026-09-01", "balance": "100.00"}),
        (
            "enter",
            {
                "account": jar,
                "date": "2026-09-05",
                "amount": "-12.34",
                "category": "Expenses:Zq:Groceries",
            },
        ),
        ("count", {"account": jar, "date": "2026-09-10", "balance": "80.00"}),
    ):
        _done(avery.act(action, given))
        recompute()

    # The store card's payments, answered as the store card, as one group.
    where = ask(avery, "where")
    (paid,) = [
        g for g in where["groups"] if any(STORE_CARD in (r["narration"] or "") for r in g["rows"])
    ]
    rows = {row["id"]: row["says"] for row in paid["rows"]}
    _done(avery.act("move_group", {"title": paid["title"], "rows": rows, "account": store}))
    recompute()

    # A month on: another payment to the store card, and the bank 8.00 short of the ledger.
    clock.now = NOW + timedelta(days=1)
    fresh.plaid.change(
        household.item,
        "added",
        FakeTransaction(STORE_CARD, Decimal("45.00"), LATER, PAYMENT),
        "chk",
    )
    # What it holds is every row it sent, the store card's three payments and the pay days
    # among them, 8.00 short.
    paid = Decimal("45.00") * (len(PAID) + 1)
    wages = WREN_PAID * len(WREN_DAYS)
    fresh.plaid.report(household.item, "chk", CHECKING_HELD - paid + wages - Decimal("8.00"))
    # And on the joint card, a second row for Blake to change the words of.
    fresh.plaid.change(
        household.item, "added", FakeTransaction(GATE, Decimal("20.00"), LATER, HARDWARE), "card"
    )
    fresh.plaid.report(household.item, "card", -CARD_CREDIT + Decimal("20.00"))
    household.sync()
    recompute()

    # The joint card: Blake leaves one row for Avery, and changes the words of another.
    blake = door("blake")
    queue = ask(blake, "review", {})
    card_rows = [r for r in queue["rows"] if r["account"] and r["account"]["name"] == "Card"]
    assert len(card_rows) >= 2, [r["payee"] for r in queue["rows"]]
    left, changed = card_rows[0], card_rows[1]
    _done(blake.act("leave", {"row": left["id"], "says": left["says"], "note": LEFT_NOTE}))
    _done(blake.act("book", {"row": changed["id"], "says": changed["says"], "category": HOME}))
    recompute()
    return fresh.settings


if __name__ == "__main__":
    print(build_unusual(Path(sys.argv[1])).data_dir)
