"""Changing entries through the native app's doorway: the `entry` and `kept` screens, and the
`amend`, `enter`, `put_back`, `count`, `name_account` and `undo` acts, each through the
viewer's own desk (``hearth.native.editing``). Every value is invented."""

import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth.native import editing
from hearth.native.common import Acted, Decided
from hearth.native.doorway import Doorway
from hearth.review import hand
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.native.test_doorway import differences
from tests.test_base_entries import WALLET, id_of, newest
from tests.test_by_hand import CASH, DAY, based, based_on, wallet  # noqa: F401

FIXTURES = Path(__file__).parent / "fixtures"


def recompute(fresh: FirstDay) -> None:
    """The books once every act's recompute, behind the app, is done."""
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def door(fresh: FirstDay, viewer: str) -> Doorway:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer)


def account_id(fresh: FirstDay, ledger_account: str) -> str:
    from hearth import accounts

    conn = fresh.connect()
    try:
        (found,) = [a for a in accounts.all_accounts(conn) if a.ledger_account == ledger_account]
    finally:
        conn.close()
    return found.id


def ask(fresh: FirstDay, viewer: str, screen: str, given: Any = None) -> dict[str, Any]:
    return door(fresh, viewer).answer(screen, given)


def acted(fresh: FirstDay, viewer: str, action: str, **given: object) -> Decided:
    done = door(fresh, viewer).act(action, given)
    assert isinstance(done, Decided), done
    return done


def entry(fresh: FirstDay, viewer: str, entry_id: str) -> dict[str, Any]:
    answer = door(fresh, viewer).answer("entry", {"id": entry_id})
    assert answer["state"] == "ready", answer
    found = answer["entry"]
    assert isinstance(found, dict)
    return found


SHOP = "Corner Shop Zq"


def test_an_entry_of_the_ledger_is_told_as_it_is_and_as_it_came(based: FirstDay) -> None:  # noqa: F811
    found = entry(based, "avery", id_of(based, SHOP))

    assert found["from"] == "ledger"
    assert found["date"] == "2025-02-03"
    assert found["payee"] == SHOP
    postings = [
        (
            p["account"] and p["account"]["name"],
            p["category"] and p["category"]["name"],
            p["amount"],
        )
        for p in found["postings"]
    ]
    assert postings == [("Wallet", None, "-20.00"), (None, "Expenses:Zq:Groceries", "20.00")]
    assert found["original"]["payee"] == SHOP
    # Before the ledger's March check its day and amount keep the check, so they may change.
    assert found["may"]["booking"] is True
    assert found["history"] == []


def test_every_answer_has_the_shape_the_app_decodes(based: FirstDay) -> None:  # noqa: F811
    for name, answer in [
        ("entry", ask(based, "avery", "entry", {"id": id_of(based, SHOP)})),
        ("kept", ask(based, "avery", "kept")),
    ]:
        example = json.loads((FIXTURES / f"{name}.json").read_text())
        assert differences(answer, example["answer"]) == [], name


def test_an_entry_another_member_may_not_change_is_missing_whatever_is_asked(
    based: FirstDay,  # noqa: F811
) -> None:
    entry_id = id_of(based, SHOP)
    before = newest(based)
    blakes = door(based, "blake")

    assert blakes.answer("entry", {"id": entry_id}) == {"state": "missing"}
    assert blakes.answer("entry", {"id": "no-such-entry"}) == {"state": "missing"}
    shown = {"entry": entry_id, "version": 0, "says": entry(based, "avery", entry_id)["says"]}
    assert blakes.act("amend", {**shown, "set": {"note": "Zq not Blake's"}}) is Acted.MISSING
    assert blakes.act("put_back", shown) is Acted.MISSING
    assert (
        blakes.act(
            "count", {"account": account_id(based, WALLET), "date": "2025-09-01", "balance": "1.00"}
        )
        is Acted.MISSING
    )
    assert newest(based) == before


def test_words_are_saved_told_in_the_entry_and_taken_back_by_undo(based: FirstDay) -> None:  # noqa: F811
    entry_id = id_of(based, SHOP)
    shown = entry(based, "avery", entry_id)

    done = acted(
        based,
        "avery",
        "amend",
        entry=entry_id,
        version=shown["version"],
        says=shown["says"],
        set={"note": "Zq milk for the week", "payee": "Corner Shop"},
    )
    assert (done.outcome, done.entry) == (Acted.AMENDED, entry_id)
    recompute(based)
    now = entry(based, "avery", entry_id)
    assert (now["payee"], now["note"]) == ("Corner Shop", "Zq milk for the week")
    (change,) = now["history"]
    assert (change["by"], change["set"], change["undoable"]) == ("you", ["note", "payee"], True)

    # Shown before the change, a second save is told the entry changed, and saves nothing.
    stale = acted(
        based,
        "avery",
        "amend",
        entry=entry_id,
        version=shown["version"],
        says=shown["says"],
        set={"note": "Zq overwritten"},
    )
    assert stale.outcome is Acted.CHANGED
    undone = door(based, "avery").act("undo", {"ruling": done.ruling})
    assert isinstance(undone, Decided)
    assert undone.outcome is Acted.UNDONE
    recompute(based)
    assert entry(based, "avery", entry_id)["note"] is None


def test_a_change_that_would_break_a_check_is_refused_in_the_apps_words(
    based: FirstDay,  # noqa: F811
) -> None:
    entry_id = id_of(based, SHOP)
    shown = entry(based, "avery", entry_id)
    done = acted(
        based,
        "avery",
        "amend",
        entry=entry_id,
        version=shown["version"],
        says=shown["says"],
        set={"amount": "-21.00"},
    )

    assert done.outcome is Acted.REFUSED
    assert done.refused is not None
    assert done.refused[0] == "checked"
    assert "/" not in done.refused[1]
    assert done.wire()["refused"] == {"why": "checked", "said": done.refused[1]}


def test_put_back_returns_an_entry_as_the_ledger_had_it(based: FirstDay) -> None:  # noqa: F811
    entry_id = id_of(based, SHOP)
    shown = entry(based, "avery", entry_id)
    # Nothing to put back until it is changed.
    assert shown["may"]["put_back"] is False
    acted(
        based,
        "avery",
        "amend",
        entry=entry_id,
        version=shown["version"],
        says=shown["says"],
        set={"category": "Expenses:Zq:Books"},
    )
    recompute(based)
    now = entry(based, "avery", entry_id)
    assert now["may"]["put_back"] is True
    done = acted(
        based, "avery", "put_back", entry=entry_id, version=now["version"], says=now["says"]
    )
    assert done.outcome is Acted.PUT_BACK
    recompute(based)
    categories = [
        p["category"]["name"] for p in entry(based, "avery", entry_id)["postings"] if p["category"]
    ]
    assert categories == ["Expenses:Zq:Groceries"]
    assert entry(based, "avery", entry_id)["may"]["put_back"] is False


def test_an_entry_made_by_hand_has_an_id_its_owners_alone_are_told(wallet: FirstDay) -> None:  # noqa: F811
    cash = account_id(wallet, CASH)
    done = acted(
        wallet,
        "avery",
        "enter",
        account=cash,
        date=DAY.isoformat(),
        amount="-6.50",
        category="Expenses:Zq:Coffee",
        payee="Zq Corner Cart",
    )
    assert done.outcome is Acted.ENTERED
    assert done.entry is not None
    recompute(wallet)

    made = entry(wallet, "blake", done.entry)
    assert (made["from"], made["payee"]) == ("hand", "Zq Corner Cart")
    assert made["history"][0]["by"] == "Avery"


def test_an_account_kept_by_hand_says_its_currency_and_when_it_was_counted(
    wallet: FirstDay,  # noqa: F811
) -> None:
    cash = account_id(wallet, CASH)
    done = acted(wallet, "avery", "count", account=cash, date=DAY.isoformat(), balance="80.00")
    assert done.outcome is Acted.COUNTED
    recompute(wallet)

    kept = ask(wallet, "blake", "kept")
    (listed,) = kept["accounts"]
    assert (listed["id"], listed["currency"], listed["counted_on"]) == (
        cash,
        "USD",
        DAY.isoformat(),
    )
    assert listed["shared_with"] == ["Avery"]
    new = ask(wallet, "avery", "entry", {"account": cash})
    assert new["entry"] is None
    assert new["new"]["currency"] == "USD"
    account = ask(wallet, "avery", "account", {"id": cash})
    assert account["kept"]["counted_on"] == DAY.isoformat()
    # The first count anchors the account: nothing to disagree with.
    assert account["kept"]["waiting"] is None


def test_what_a_count_and_the_books_disagree_by_is_told_to_its_owners_while_it_waits(
    wallet: FirstDay,  # noqa: F811
) -> None:
    cash = account_id(wallet, CASH)
    later = DAY + timedelta(days=3)
    for day, balance in ((DAY, "80.00"), (later, "61.60")):
        done = acted(wallet, "avery", "count", account=cash, date=day.isoformat(), balance=balance)
        assert done.outcome is Acted.COUNTED
        recompute(wallet)

    for viewer in ("avery", "blake"):
        kept = ask(wallet, viewer, "account", {"id": cash})["kept"]
        waiting = {k: v for k, v in kept["waiting"].items() if k != "leads"}
        assert waiting == {"date": later.isoformat(), "amount": "-18.40"}
        # It leads to the one row of the journal that is that difference.
        assert "rows" in kept["waiting"]["leads"]["amount"]
    # Placed under a category, it waits no longer.
    queue = ask(wallet, "avery", "review")
    (row,) = [r for r in queue["rows"] if r["account"]["id"] == cash]
    booked = acted(
        wallet, "avery", "book", row=row["id"], says=row["says"], category="Expenses:Zq:Lost"
    )
    assert booked.outcome is Acted.BOOKED
    recompute(wallet)
    assert ask(wallet, "avery", "account", {"id": cash})["kept"]["waiting"] is None


def test_a_count_that_would_move_a_check_is_refused_as_a_counts_own(
    tmp_path: Path, clock: Any
) -> None:
    fresh = based_on(
        tmp_path, clock, "\n2025-01-01 open Assets:Zq\n2025-09-01 balance Assets:Zq  532.00 USD\n"
    )
    done = acted(
        fresh,
        "avery",
        "count",
        account=account_id(fresh, WALLET),
        date="2025-08-10",
        balance="50.00",
    )

    assert done.refused is not None
    assert done.refused[0] == "count_checked"
    assert newest(fresh) == 0


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ({"amount": "0"}, "not_an_amount"),
        ({"amount": "-0.001"}, "not_an_amount"),
        ({"amount": "-1000000000000"}, "too_large"),
        ({"date": "2020-01-01"}, None),
    ],
)
def test_an_entry_by_hand_is_refused_in_words_the_app_shows(
    wallet: FirstDay,  # noqa: F811
    given: dict[str, str],
    why: str | None,
) -> None:
    asked = {
        "account": account_id(wallet, CASH),
        "date": DAY.isoformat(),
        "amount": "-1.00",
        "category": "Expenses:Zq:Coffee",
        **given,
    }
    done = acted(wallet, "avery", "enter", **asked)

    if why is None:
        # An account a member named opens by the first day anything on it names.
        assert done.outcome is Acted.ENTERED
    else:
        assert done.refused is not None
        assert done.refused[0] == why
        if why == "not_an_amount":
            # Said from the account's own currency, the dollar's two places.
            assert done.refused[1] == editing.not_an_amount("USD")


def test_an_account_hearth_does_not_see_is_named_and_then_kept_by_hand(
    wallet: FirstDay,  # noqa: F811
) -> None:
    naming = ask(wallet, "avery", "kept")["naming"]
    alone = next(c["key"] for c in naming["owners"] if c["label"].startswith("Just"))

    refused = acted(wallet, "avery", "name_account", kind="cash", name="  ", owners=alone)
    assert refused.refused is not None
    assert refused.refused[0] == "name"
    done = acted(wallet, "avery", "name_account", kind="cash", name="Zq Jar", owners=alone)
    assert done.outcome is Acted.NAMED
    recompute(wallet)
    kept = ask(wallet, "avery", "kept")
    assert done.account in [a["id"] for a in kept["accounts"]]
    assert done.account not in [a["id"] for a in ask(wallet, "blake", "kept")["accounts"]]


def test_an_entry_id_is_in_the_journal_only_for_whoever_may_change_it(
    based: FirstDay,  # noqa: F811
) -> None:
    """Avery sees the joint account's move to Blake's cash, and the journal shows it, but only
    Blake owns both sides of it, so only Blake is told its id; Avery's own shop is Avery's."""
    shop, to_blake = id_of(based, SHOP), id_of(based, "To Blake Zq")

    def told(viewer: str) -> dict[str, object]:
        answer = ask(based, viewer, "transactions", {"from": "2025-01-01", "limit": 200})
        return {e["payee"]: e["entry"] for e in answer["entries"]}

    averys, blakes = told("avery"), told("blake")
    assert averys[SHOP] == shop
    assert averys["To Blake Zq"] is None
    assert blakes["To Blake Zq"] == to_blake
    assert SHOP not in blakes


def test_nothing_is_saved_before_there_are_books(wallet: FirstDay) -> None:  # noqa: F811
    from hearth.books import Bookkeeper

    # A bookkeeper that has not computed the books yet.
    def never(_now: Any) -> Any:
        raise AssertionError("not asked")

    waiting = Bookkeeper(never, wallet.clock)
    done = Doorway(wallet.settings, waiting, "avery").act(
        "count",
        {"account": account_id(wallet, CASH), "date": DAY.isoformat(), "balance": "1.00"},
    )

    assert isinstance(done, Decided)
    assert done.refused is not None
    assert done.refused[0] == "not_ready"
    assert newest(wallet) == 0


def test_an_act_recomputes_the_books_behind_the_app(wallet: FirstDay) -> None:  # noqa: F811
    """Nobody asks for a recompute: the act starts one, and the entry reaches the books."""
    import time

    done = acted(
        wallet,
        "avery",
        "enter",
        account=account_id(wallet, CASH),
        date=DAY.isoformat(),
        amount="-2.00",
        category="Expenses:Zq:Coffee",
    )
    deadline = time.monotonic() + 60
    while (books := wallet.bookkeeper.status.books) is None or done.entry not in books.editable:
        assert time.monotonic() < deadline, "the act never reached the books"
        time.sleep(0.05)


def test_a_banks_row_opens_in_the_same_editor_with_its_facts_fixed(world: Any) -> None:
    """Casey's bank row waiting in Review is an entry like any other: the bank's day, amount
    and account fixed, its words and booking Casey's to change, missing to everyone else."""
    caseys = Doorway(world.settings, world.bookkeeper, "casey")
    answer: dict[str, Any] = caseys.answer("entry", {"id": "casey-row-1"})
    assert answer["state"] == "ready", answer
    found = answer["entry"]
    assert (found["from"], found["fixed"], found["reviewed"]) == ("bank", "bank", False)
    assert found["may"]["date"] is False
    assert found["may"]["booking"] is True
    # As it came, it has nothing to put back.
    assert found["may"]["put_back"] is False
    assert found["postings"][0]["amount"] == "-23.45"
    for other in ("avery", "blake"):
        door_of = Doorway(world.settings, world.bookkeeper, other)
        assert door_of.answer("entry", {"id": "casey-row-1"}) == {"state": "missing"}
        assert (
            door_of.act(
                "amend",
                {"entry": "casey-row-1", "version": 0, "says": found["says"], "set": {"note": "x"}},
            )
            is Acted.MISSING
        )

    shown = {"entry": "casey-row-1", "version": found["version"], "says": found["says"]}
    fact = caseys.act("amend", {**shown, "set": {"date": "2026-10-01"}})
    assert isinstance(fact, Decided)
    assert fact.refused is not None
    assert fact.refused[0] == "bank_fact"
    done = caseys.act("amend", {**shown, "set": {"note": "Zq a note of Casey's"}})
    assert isinstance(done, Decided)
    assert (done.outcome, done.entry) == (Acted.AMENDED, "casey-row-1")
    world.bookkeeper.recompute(wait=True)
    now: dict[str, Any] = caseys.answer("entry", {"id": "casey-row-1"})["entry"]  # type: ignore[assignment]
    assert now["note"] == "Zq a note of Casey's"
    assert now["may"]["put_back"] is True
    (change,) = now["history"]
    assert (change["by"], change["set"], change["undoable"]) == ("you", ["note"], True)
    back = caseys.act(
        "put_back", {"entry": "casey-row-1", "version": now["version"], "says": now["says"]}
    )
    assert isinstance(back, Decided)
    assert back.outcome is Acted.PUT_BACK


def test_a_banks_row_split_finer_than_its_currency_is_refused_as_an_amount(world: Any) -> None:
    """Casey splits her bank's -23.45 with a share finer than a dollar is written: it is
    refused as the amount it is, in words from the dollar's places, never as a category, and
    nothing is saved."""
    caseys = Doorway(world.settings, world.bookkeeper, "casey")
    found: dict[str, Any] = caseys.answer("entry", {"id": "casey-row-1"})["entry"]  # type: ignore[assignment]
    shown = {"entry": "casey-row-1", "version": found["version"], "says": found["says"]}
    for finer in ("-1.005", "-0.00000001", "-0.000000001"):
        parts = [
            {"category": "Expenses:Zq:Aa", "amount": finer},
            {"category": "Expenses:Zq:Bb", "rest": True},
        ]
        done = caseys.act("amend", {**shown, "set": {"parts": parts}})
        assert isinstance(done, Decided)
        assert done.refused == ("not_an_amount", editing.not_an_amount("USD")), finer
    assert "2 decimal places" in editing.not_an_amount("USD")
    now: dict[str, Any] = caseys.answer("entry", {"id": "casey-row-1"})["entry"]  # type: ignore[assignment]
    assert now["version"] == found["version"]


@pytest.mark.parametrize(
    ("currency", "said"),
    [
        ("JPY", "Enter an amount other than nothing, in whole JPY: JPY has no smaller unit."),
        (
            "USD",
            "Enter an amount other than nothing, to at most 2 decimal places, as USD is written.",
        ),
        (
            "BHD",
            "Enter an amount other than nothing, to at most 3 decimal places, as BHD is written.",
        ),
        (None, "Enter an amount other than nothing."),
    ],
)
def test_an_amount_is_refused_in_words_from_its_currencys_places(
    currency: str | None, said: str
) -> None:
    """Never "to the cent" for yen or dinars: the refusal says how finely its currency is
    written."""
    assert editing.not_an_amount(currency) == said


def test_a_reviewed_banks_row_keeps_its_id_in_the_journal_for_its_reviewer(world: Any) -> None:
    caseys = Doorway(world.settings, world.bookkeeper, "casey")
    found: dict[str, Any] = caseys.answer("entry", {"id": "casey-row-1"})["entry"]  # type: ignore[assignment]
    caseys.act(
        "amend",
        {
            "entry": "casey-row-1",
            "version": found["version"],
            "says": found["says"],
            "set": {"category": "Expenses:Kites"},
        },
    )
    world.bookkeeper.recompute(wait=True)

    def ids(viewer: str) -> set[object]:
        answer: dict[str, Any] = Doorway(world.settings, world.bookkeeper, viewer).answer(
            "transactions", {"limit": 200}
        )
        return {e["entry"] for e in answer.get("entries", [])}

    assert "casey-row-1" in ids("casey")
    assert "casey-row-1" not in ids("avery")


def test_the_accounts_an_entry_is_offered_are_exactly_those_its_act_takes(
    based: FirstDay,  # noqa: F811
) -> None:
    """For every entry on every member's desk, every one of their own accounts: `amend` moving
    the entry onto it, or putting a part of it there, is taken exactly when the entry screen
    offers it, so the app can always say whom a note will reach before it is saved."""
    for viewer in ("avery", "blake"):
        door = door_of = Doorway(based.settings, based.bookkeeper, viewer)
        mine = [
            a["id"]
            for group in ask(based, viewer, "accounts")["groups"]
            for a in group["accounts"]
            if a["yours"]
        ]
        journal = ask(based, viewer, "transactions", {"from": "2000-01-01", "limit": 200})
        for entry_id in [e["entry"] for e in journal["entries"] if e["entry"]]:
            for account in mine:
                answer = ask(based, viewer, "entry", {"id": entry_id})
                found, choices = answer["entry"], answer["choices"]
                shown = {"entry": entry_id, "version": found["version"], "says": found["says"]}
                moved = door_of.act("amend", {**shown, "set": {"account": account}})
                taken = isinstance(moved, Decided) and moved.outcome is Acted.AMENDED
                offered = account in [a["id"] for a in choices["accounts"]]
                assert taken == offered, (viewer, found["payee"], account, moved)
                if taken:
                    assert isinstance(moved, Decided)
                    door.act("undo", {"ruling": moved.ruling})
                    recompute(based)
                parted = door_of.act(
                    "amend",
                    {
                        **shown,
                        "set": {
                            "parts": [
                                {"account": account, "amount": "-1.00"},
                                {"category": "Expenses:Zq:Groceries", "rest": True},
                            ]
                        },
                    },
                )
                taken = isinstance(parted, Decided) and parted.outcome is Acted.AMENDED
                assert taken == (account in [a["id"] for a in choices["parts"]])


def test_an_amount_is_a_plain_decimal_and_nothing_else(wallet: FirstDay) -> None:  # noqa: F811
    cash = account_id(wallet, CASH)
    for written in (
        " -6.50 ",
        "-6_50",
        "-\u0666.50",
        "-1E+2",
        "NaN",
        "-Infinity",
        "+6.50",
        "6.",
        ".5",
    ):
        done = acted(
            wallet,
            "avery",
            "enter",
            account=cash,
            date=DAY.isoformat(),
            amount=written,
            category="Expenses:Zq:Coffee",
        )
        assert done.refused is not None, written
        assert done.refused[0] == "not_an_amount", written
    assert newest(wallet) == 0


def test_a_count_or_an_entry_after_today_is_not_yet(wallet: FirstDay) -> None:  # noqa: F811
    """Nothing raises out of an act, however far ahead its day: after today is `not_yet`, at the
    desk and on record round it."""
    from tests.test_by_hand import record_count

    cash = account_id(wallet, CASH)
    for day in ("2099-01-01", "9999-12-31"):
        counted = acted(wallet, "avery", "count", account=cash, date=day, balance="1.00")
        assert counted.refused is not None
        assert counted.refused[0] == "not_yet"
        entered = acted(
            wallet,
            "avery",
            "enter",
            account=cash,
            date=day,
            amount="-1.00",
            category="Expenses:Zq:X",
        )
        assert entered.refused is not None
        assert entered.refused[0] == "not_yet"
    assert newest(wallet) == 0
    count_id = record_count(wallet, "avery", date(9999, 12, 31), "1.00")
    recompute(wallet)
    assert wallet.books().by_hand[count_id] == hand.NOT_YET


def test_naming_for_owners_the_page_does_not_offer_is_missing(wallet: FirstDay) -> None:  # noqa: F811
    """Blake and Casey are no owners Avery may name an account for alone or with: whatever the
    name, the answer is missing, as of anything not Avery's."""
    for owners in ("2", "2,3", "zz", ""):
        given = {"kind": "cash", "name": "Zq Jar", "owners": owners, "ledger_account": CASH}
        assert Doorway(wallet.settings, wallet.bookkeeper, "avery").act("name_account", given) in (
            Acted.MISSING,
        ), owners
    assert newest(wallet) == 0


def test_what_the_books_set_aside_is_told_to_its_author_alone(based: FirstDay) -> None:  # noqa: F811
    """An entry recorded round the desk before the ledger's March check is set aside: the
    `kept` screen tells Avery, who made it, and Blake, who owns no account it is on, nothing."""
    from tests.test_by_hand import record_enter

    made_id = record_enter(based, "avery", date(2025, 2, 20), "-1.00", WALLET)
    recompute(based)

    averys = ask(based, "avery", "kept")["set_aside"]
    assert averys == [{"id": made_id, "why": hand.CHECKED}]
    assert ask(based, "blake", "kept")["set_aside"] == []


def test_a_banks_row_id_is_told_only_to_its_reviewers(world: Any) -> None:
    """Under every sharing scenario, a bank's row's id reaches the journal of whoever reviews
    it and nobody else, though others may see the row; and an id told opens."""
    from tests import household
    from tests.test_privacy_boundary import SCENARIOS

    owners = {a.key: a.owners for a in household.ACCOUNTS}
    owners |= {a.key: a.owners for a in household.NAMED}
    by_id = {i: owners.get(k, frozenset()) for k, i in world.account_ids.items()}
    for scenario, chosen in SCENARIOS.items():
        for who, facets in chosen.items():
            world.choose(who, facets)
        for viewer in household.USERNAMES:
            door_now = Doorway(world.settings, world.bookkeeper, viewer)
            journal: dict[str, Any] = door_now.answer(
                "transactions", {"from": "2000-01-01", "limit": 200}
            )
            for entry in journal["entries"]:
                if not entry["entry"]:
                    continue
                bank = next(side for side in entry["sides"] if side["account"])
                reviewers = by_id.get(bank["account"]["id"], frozenset())
                assert viewer in reviewers, (scenario, viewer, entry["payee"])
                assert door_now.answer("entry", {"id": entry["entry"]})["state"] == "ready"


def test_a_counted_accounts_journal_has_a_row_for_every_step_of_its_balance(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """Counted twice, the second off by what nobody entered: the difference is a row of the
    cash's journal, waiting in Review and opening in the editor, and every step of the running
    balance after the first count is a row's amount, to the cent."""
    cash = account_id(wallet, CASH)
    for given in (
        {"account": cash, "date": "2026-09-30", "balance": "100.00"},
        {"account": cash, "date": "2026-10-03", "balance": "90.00"},
    ):
        assert acted(wallet, "avery", "count", **given).outcome is Acted.COUNTED
        recompute(wallet)
    acted(
        wallet,
        "avery",
        "enter",
        account=cash,
        date="2026-10-01",
        amount="-6.50",
        category="Expenses:Zq:Coffee",
    )
    recompute(wallet)

    journal = ask(wallet, "blake", "transactions", {"account": cash, "from": "2000-01-01"})
    rows = [e for e in reversed(journal["entries"]) if e["kind"] == "transaction"]
    (difference,) = [e for e in rows if e["review"]]
    assert (difference["amount"], difference["unreviewed"]) == ("-3.50", True)
    # Called shortly, and waiting to be placed or confirmed, never asked for a category.
    assert (difference["payee"] or difference["narration"]) == "Difference with your count"
    assert difference["waiting"] == "difference"
    assert ask(wallet, "blake", "entry", {"id": difference["entry"]})["entry"]["from"] == "count"
    held = Decimal("100.00")
    for row in rows:
        held += Decimal(row["amount"])
        assert Decimal(row["balance"]) == held, row
    assert Decimal(journal["sum"]) == sum(Decimal(e["amount"]) for e in rows)
    page = ask(wallet, "blake", "account", {"id": cash})
    on_review = page["on_review"]
    assert (on_review["rows"], on_review["moved"]) == (1, "-3.50")
    checks = [e for e in journal["entries"] if e["kind"] == "balance"]
    # A count's own check is told apart from a check the books hold: a member's word.
    assert {e["checked"] for e in checks} == {"count"}


def follow(fresh: FirstDay, viewer: str, page: dict[str, Any]) -> tuple[int, Decimal]:
    """How many rows `kept.waiting.amount`'s lead finds, and what they add up to, as the
    click-through crawl follows it."""
    lead = page["kept"]["waiting"]["leads"]["amount"]
    given = {**page["asks"][lead["rows"]], **lead["days"], "limit": 200}
    found = ask(fresh, viewer, "transactions", given)
    assert found["state"] == "ready", found
    return found["total"], Decimal(found["sum"])


def test_the_latest_difference_still_waiting_is_told_and_leads_to_it_alone(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """Two differences wait on the cash wallet, and one on a second wallet on the day of the
    latest: what is told is the latest, and its lead finds that one row alone. Once it is
    confirmed, the one before it, still waiting in Review, is told instead."""
    from hearth import accounts
    from hearth.disclosure import Disclosure
    from hearth.members import find
    from hearth.review.rulings import RulingStore
    from tests import test_by_hand as by_hand

    tin = "Assets:Avery:Zq:Tin"
    conn = wallet.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account=tin,
            name="Tin",
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[wallet.member_ids["avery"]],
            by=wallet.member_ids["avery"],
            now=wallet.clock(),
        )
    finally:
        conn.close()
    recompute(wallet)
    second, third = DAY + timedelta(days=2), DAY + timedelta(days=4)
    for account, day, held in (
        (CASH, DAY, "100.00"),
        (CASH, second, "90.00"),
        (CASH, third, "70.00"),
        (tin, DAY, "50.00"),
        (tin, third, "45.00"),
    ):
        acted(
            wallet,
            "avery",
            "count",
            account=account_id(wallet, account),
            date=day.isoformat(),
            balance=held,
        )
        recompute(wallet)
    cash = account_id(wallet, CASH)
    page = ask(wallet, "avery", "account", {"id": cash})
    waiting = {k: v for k, v in page["kept"]["waiting"].items() if k != "leads"}
    assert waiting == {"date": third.isoformat(), "amount": "-20.00"}
    assert follow(wallet, "avery", page) == (1, Decimal("-20.00"))
    (latest,) = [
        d
        for d in by_hand.differences(wallet)
        if d.date == third and any(p.account == CASH for p in d.postings)
    ]
    conn = wallet.connect()
    try:
        viewer = find(conn, "avery")
        assert viewer is not None
        desk = Disclosure.load(conn, viewer, wallet.bookkeeper.status).review_desk(
            RulingStore(conn), wallet.clock
        )
        desk.set_account(str(latest.meta["review-id"]), "Expenses:Zq:Snacks")
    finally:
        conn.close()
    recompute(wallet)
    page = ask(wallet, "avery", "account", {"id": cash})
    waiting = {k: v for k, v in page["kept"]["waiting"].items() if k != "leads"}
    assert waiting == {"date": second.isoformat(), "amount": "-10.00"}
    assert follow(wallet, "avery", page) == (1, Decimal("-10.00"))


def test_what_waits_is_the_journal_row_through_every_step(wallet: FirstDay) -> None:  # noqa: F811
    """Count, recount later, enter before the recount, recount the same day in too many
    places and then rightly: after each act the books recompute, and what is told as waiting
    is exactly the one row its lead finds, for whoever is told it."""
    cash = account_id(wallet, CASH)
    later = DAY + timedelta(days=3)
    steps: list[tuple[str, dict[str, object]]] = [
        ("count", {"account": cash, "date": DAY.isoformat(), "balance": "80.00"}),
        ("count", {"account": cash, "date": later.isoformat(), "balance": "61.60"}),
        (
            "enter",
            {
                "account": cash,
                "date": (DAY + timedelta(days=1)).isoformat(),
                "amount": "-10.00",
                "category": "Expenses:Zq:Snacks",
            },
        ),
        ("count", {"account": cash, "date": later.isoformat(), "balance": "75.005"}),
        ("count", {"account": cash, "date": later.isoformat(), "balance": "75.00"}),
    ]
    told = 0
    for action, given in steps:
        door(wallet, "avery").act(action, given)
        recompute(wallet)
        for viewer in ("avery", "blake"):
            page = ask(wallet, viewer, "account", {"id": cash})
            waiting = page.get("kept") and page["kept"]["waiting"]
            if not waiting:
                continue
            told += 1
            assert follow(wallet, viewer, page) == (1, Decimal(waiting["amount"])), (
                action,
                waiting,
            )
    assert told, "a difference waited at some step"


def test_a_waiting_difference_on_an_account_kept_in_euros_leads_to_its_row(
    tmp_path: Path, clock: FakeClock
) -> None:
    """An account kept by hand in another currency than the books': its count's difference is
    told as waiting, in euros, and its lead finds the one row that is it."""
    from tests.test_by_hand import CURRENCIES, EUROS, MIXED

    fresh = based_on(tmp_path, clock, CURRENCIES, {EUROS: ("avery",), MIXED: ("avery",)})
    euros = account_id(fresh, EUROS)
    done = acted(fresh, "avery", "count", account=euros, date="2025-09-01", balance="90.00")
    assert done.outcome is Acted.COUNTED, done
    recompute(fresh)
    page = ask(fresh, "avery", "account", {"id": euros})
    waiting = {k: v for k, v in page["kept"]["waiting"].items() if k != "leads"}
    assert waiting == {"date": "2025-09-01", "amount": "-10.00"}
    assert follow(fresh, "avery", page) == (1, Decimal("-10.00"))
