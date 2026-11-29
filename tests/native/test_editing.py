"""Changing entries through the native app's doorway: the `entry` and `kept` screens, and the
`amend`, `enter`, `put_back`, `count`, `name_account` and `undo` acts, each through the
viewer's own desk (``hearth.native.editing``). Every value is invented."""

import json
from pathlib import Path
from typing import Any

import pytest

from hearth.native.common import Acted, Decided
from hearth.native.doorway import Doorway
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
    done = acted(
        based, "avery", "put_back", entry=entry_id, version=now["version"], says=now["says"]
    )
    assert done.outcome is Acted.PUT_BACK
    recompute(based)
    categories = [
        p["category"]["name"] for p in entry(based, "avery", entry_id)["postings"] if p["category"]
    ]
    assert categories == ["Expenses:Zq:Groceries"]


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
    # Casey owns nothing of it: nothing of it is there, and no act on it either.
    caseys = door(wallet, "casey")
    assert caseys.answer("entry", {"id": done.entry}) == {"state": "missing"}
    assert caseys.answer("entry", {"account": cash}) == {"state": "missing"}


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
        ({"amount": "-1E+12"}, "too_large"),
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
    back = caseys.act(
        "put_back", {"entry": "casey-row-1", "version": now["version"], "says": now["says"]}
    )
    assert isinstance(back, Decided)
    assert back.outcome is Acted.PUT_BACK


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
