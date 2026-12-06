"""What a row's or an entry's history tells of what each change set, as it was before it and
after (``review.history.Value``), through the native app's doorway: whole to whoever owned
the row on both sides of the change, judged by what they may see today; nothing to anyone
else, and no more than "moved away" or "brought back" to whoever owned it on one side alone
(``docs/editing.md``, "History"). Every value is invented."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth import accounts
from hearth.disclosure import Disclosure
from hearth.members import find
from hearth.native import editing
from hearth.native.common import Acted
from hearth.native.doorway import Doorway
from hearth.review.history import Change, Value
from hearth.review.rulings import RulingStore
from hearth.told import Viewer
from tests.conftest import FakeClock
from tests.firstday import FirstDay, first_day
from tests.native import test_balance_disagreements as bd
from tests.native.test_editing import account_id, acted, ask, entry, recompute
from tests.test_by_hand import CASH, DAY, wallet  # noqa: F401

JAR = "Assets:Avery:Zq:Jar"

SECRET = {"Plum": "Expenses:Zq:Plum", "Pear": "Expenses:Zq:Pear"}
"""A category for each of a pair of households, which tells one from the other."""
"""A jar of Avery's alone, kept by hand."""


def name(fresh: FirstDay, ledger_account: str, title: str, *owners: str) -> str:
    conn = fresh.connect()
    try:
        accounts.name_account(
            conn,
            ledger_account=ledger_account,
            name=title,
            kind=accounts.Kind.CASH,
            institution=None,
            mask=None,
            owners=[fresh.member_ids[o] for o in owners],
            by=fresh.member_ids[owners[0]],
            now=fresh.clock(),
        )
    finally:
        conn.close()
    recompute(fresh)
    return account_id(fresh, ledger_account)


def amend(fresh: FirstDay, viewer: str, entry_id: str, **change: object) -> Any:
    shown = entry(fresh, viewer, entry_id)
    done = acted(
        fresh,
        viewer,
        "amend",
        entry=entry_id,
        version=shown["version"],
        says=shown["says"],
        set=change,
    )
    assert done.outcome is Acted.AMENDED, done
    recompute(fresh)
    return done.ruling


def enter(fresh: FirstDay, viewer: str, account: str, payee: str = "Zq Corner Cart") -> str:
    done = acted(
        fresh,
        viewer,
        "enter",
        account=account,
        date=DAY.isoformat(),
        amount="-6.50",
        category="Expenses:Zq:Snacks",
        payee=payee,
    )
    assert done.outcome is Acted.ENTERED, done
    assert done.entry is not None
    recompute(fresh)
    return done.entry


LATER = DAY + timedelta(days=2)


def counted(fresh: FirstDay, account: str, *balances: str) -> str:
    """The account counted at 100.00 on `DAY`, which anchors one a member named, then on
    `LATER` at each of `balances` in turn: the review id of what the latest of those and
    the books disagree by."""
    for day, held in ((DAY, "100.00"), *((LATER, b) for b in balances)):
        done = acted(fresh, "avery", "count", account=account, date=day.isoformat(), balance=held)
        assert done.outcome is Acted.COUNTED, done
        recompute(fresh)
    page = ask(fresh, "avery", "transactions", {"account": account, "show": "unreviewed"})
    (difference,) = [e for e in page["entries"] if e.get("review")]
    return str(difference["review"])


def category(name: str, label: str) -> dict[str, Any]:
    return {"category": {"name": name, "label": label}}


def told(history: list[dict[str, Any]]) -> list[tuple[str, list[str], list[Any]]]:
    return [(c["by"], c["set"], c["values"]) for c in history]


def test_a_joint_owner_is_told_what_each_change_set_before_and_after(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """Blake is told what Avery added on the wallet they keep together, as she made it, and
    Avery what Blake changed of it, its category and note each as it was and is."""
    cash = account_id(wallet, CASH)
    made = enter(wallet, "avery", cash)
    seen = entry(wallet, "blake", made)
    (added,) = seen["history"]
    assert (added["by"], added["set"]) == ("Avery", ["added"])
    assert {v["field"]: (v["was"], v["now"]) for v in added["values"]} == {
        "category": (None, category("Expenses:Zq:Snacks", "Snacks")),
        "payee": (None, "Zq Corner Cart"),
        "date": (None, DAY.isoformat()),
        "account": (
            None,
            {"account": {"id": cash, "name": "Cash", "shared_with": ["Avery"]}},
        ),
        "amount": (None, "-6.50"),
    }
    amend(wallet, "blake", made, category="Expenses:Zq:Coffee", note="Zq ours")
    (_, changed) = entry(wallet, "avery", made)["history"]
    assert told([changed]) == [
        (
            "Blake",
            ["category", "note"],
            [
                {
                    "field": "category",
                    "was": category("Expenses:Zq:Snacks", "Snacks"),
                    "now": category("Expenses:Zq:Coffee", "Coffee"),
                },
                {"field": "note", "was": None, "now": "Zq ours"},
            ],
        )
    ]


def test_a_split_is_told_part_by_part_in_the_rows_own_amounts(
    wallet: FirstDay,  # noqa: F811
) -> None:
    cash = account_id(wallet, CASH)
    made = enter(wallet, "avery", cash)
    amend(
        wallet,
        "avery",
        made,
        parts=[
            {"category": "Expenses:Zq:Snacks", "amount": "-4.00"},
            {"category": "Expenses:Zq:Coffee", "rest": True},
        ],
    )
    (_, split) = entry(wallet, "blake", made)["history"]
    assert split["set"] == ["split"]
    (value,) = split["values"]
    assert value["now"] == {
        "parts": [
            {**category("Expenses:Zq:Snacks", "Snacks"), "amount": "-4.00"},
            {**category("Expenses:Zq:Coffee", "Coffee"), "amount": "-2.50"},
        ]
    }


def test_a_count_and_a_recount_are_told_with_the_balance_before_and_after(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """What a count and the books disagree by tells who counted what: the first count from
    nothing, a recount of the same day from what was counted before."""
    cash = account_id(wallet, CASH)
    enter(wallet, "avery", cash)
    review = counted(wallet, cash, "80.00", "75.00")
    history = ask(wallet, "blake", "review_row", {"id": review})["history"]
    assert told(history) == [
        ("Avery", ["counted"], [{"field": "balance", "was": None, "now": "80.00"}]),
        ("Avery", ["counted"], [{"field": "balance", "was": "80.00", "now": "75.00"}]),
    ]
    assert entry(wallet, "blake", review)["history"] == history


def test_a_leave_is_told_with_its_note_to_whom_it_was_left_for(
    wallet: FirstDay,  # noqa: F811
) -> None:
    cash = account_id(wallet, CASH)
    enter(wallet, "avery", cash)
    review = counted(wallet, cash, "80.00")
    row = ask(wallet, "avery", "review_row", {"id": review})
    done = acted(wallet, "avery", "leave", row=review, says=row["row"]["says"], note="Zq yours?")
    assert done.outcome is Acted.LEFT, done
    for viewer, by, left_for in (("avery", "you", ["Blake"]), ("blake", "Avery", ["you"])):
        history = ask(wallet, viewer, "review_row", {"id": review})["history"]
        (left,) = [c for c in history if c["set"] == ["left"]]
        assert (left["by"], left["left_for"], left["said"], left["undoable"]) == (
            by,
            left_for,
            "Zq yours?",
            False,
        )


def leave(fresh: FirstDay, review: str, note: str) -> Any:
    row = ask(fresh, "avery", "review_row", {"id": review})
    done = acted(fresh, "avery", "leave", row=review, says=row["row"]["says"], note=note)
    assert done.outcome is Acted.LEFT, done
    return done.leave


def test_a_leave_taken_back_tells_that_it_was_left_and_no_note(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """Taken back, a leave tells nobody anything more of what it said: its history says it
    was left and taken back, by whom and when, and no note."""
    cash = account_id(wallet, CASH)
    enter(wallet, "avery", cash)
    review = counted(wallet, cash, "80.00")
    token = leave(wallet, review, "Zq yours?")
    done = acted(wallet, "avery", "undo_leave", leave=token)
    assert done.outcome is Acted.UNDONE, done
    for viewer in ("avery", "blake"):
        history = ask(wallet, viewer, "review_row", {"id": review})["history"]
        leaves = [(c["set"], c["said"]) for c in history if c["set"][0].startswith("le")]
        assert leaves == [(["left"], None), (["leave taken back"], None)], viewer


def test_a_bank_rows_split_and_words_are_told_as_the_editor_takes_them(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """A row on the review desk, what a count and the books disagree by: its payee and its
    split, each part in the row's own sign, as typed; and a leave made between two changes is
    told between them."""
    cash = account_id(wallet, CASH)
    enter(wallet, "avery", cash)
    review = counted(wallet, cash, "80.00")
    said = amend(wallet, "avery", review, payee="Zq Till")
    # Saving words reviews the row; taken back, it waits again, and may be left.
    assert acted(wallet, "avery", "undo", ruling=said).outcome is Acted.UNDONE
    recompute(wallet)
    leave(wallet, review, "Zq yours?")
    amend(
        wallet,
        "blake",
        review,
        parts=[
            {"category": "Expenses:Zq:Snacks", "amount": "-12.00"},
            {"category": "Expenses:Zq:Coffee", "rest": True},
        ],
    )
    history = ask(wallet, "avery", "review_row", {"id": review})["history"]
    assert [(c["by"], c["set"]) for c in history if c["set"] != ["counted"]] == [
        ("you", ["accepted", "payee"]),
        ("you", ["taken back"]),
        ("you", ["left"]),
        ("Blake", ["split"]),
    ]
    (payee,) = [c for c in history if c["set"] == ["accepted", "payee"]]
    assert payee["values"] == [{"field": "payee", "was": None, "now": "Zq Till"}]
    (split,) = [c for c in history if c["set"] == ["split"]]
    (value,) = split["values"]
    assert value["now"] == {
        "parts": [
            {**category("Expenses:Zq:Snacks", "Snacks"), "amount": "-12.00"},
            {**category("Expenses:Zq:Coffee", "Coffee"), "amount": "-8.00"},
        ]
    }


def test_a_leave_is_told_to_nobody_who_did_not_own_the_row_when_it_was_left(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """A leave on record from while the row was on Avery's jar alone, recorded round the desk
    as nothing it refuses ever is, is not Blake's to be told once the row is back."""
    cash = account_id(wallet, CASH)
    jar = name(wallet, JAR, "Jar", "avery")
    enter(wallet, "avery", cash)
    enter(wallet, "avery", jar)
    review = counted(wallet, cash, "80.00")
    book(wallet, review, account=jar)
    conn = wallet.connect()
    try:
        store = RulingStore(conn).leaves()
        says = ask(wallet, "avery", "review_row", {"id": review})["row"]["says"]
        store.record(
            member_id=wallet.member_ids["avery"],
            review_id=review,
            says=says,
            note="Zq mine alone",
            at=wallet.clock(),
        )
    finally:
        conn.close()
    amend(wallet, "avery", review, category="Expenses:Zq:Snacks")
    history = ask(wallet, "blake", "review_row", {"id": review})["history"]
    assert [c["set"] for c in history if c["set"] != ["counted"]] == [
        ["moved away"],
        ["brought back"],
    ]
    assert "left" in [
        c["set"][0] for c in ask(wallet, "avery", "review_row", {"id": review})["history"]
    ]


def test_the_journal_gives_an_entry_made_by_hand_its_id_only_to_its_owners(
    tmp_path: Path, clock: FakeClock
) -> None:
    """An entry made by hand on an account Hearth does not see opens from its journal, and
    so its history, for each of its owners; whoever is only shown it, by any way it is
    shared, is given no id."""
    fresh = first_day(tmp_path, clock)
    cash = name(fresh, CASH, "Cash", "avery", "blake")
    jar = name(fresh, JAR, "Jar", "avery")
    shared = enter(fresh, "avery", cash)
    mine = enter(fresh, "avery", jar)
    for way in bd.WAYS.values():
        bd.sharing(fresh)(way)
        for viewer, ids in (("avery", {shared, mine}), ("blake", {shared})):
            rows = ask(fresh, viewer, "transactions", {"from": "2000-01-01"})["entries"]
            assert {r["entry"] for r in rows if r["entry"]} == ids, (viewer, way)


# Pairs of households: the same but for one value nobody may tell the viewer.


@dataclass(frozen=True, slots=True)
class Pair:
    """A household, and the rows whose entry and Review detail are asked of it."""

    fresh: FirstDay
    rows: tuple[str, ...]


NUMBERED = frozenset({"ruling", "version", "leave", "says", "id", "entry", "review"})
"""What differs between two households built the same way however alike they are: ids, told
tokens and what a row says, each written as the order it first appears in; and the moment of
each change, which the clock decides, written alike."""


def plain(value: Any, seen: dict[tuple[str, str], int], key: str = "") -> Any:
    if isinstance(value, dict):
        return {k: plain(v, seen, k) for k, v in value.items() if k != "computed_at"}
    if isinstance(value, list):
        return [plain(v, seen, key) for v in value]
    if key in NUMBERED and isinstance(value, str):
        return f"<{key} {seen.setdefault((key, value), len(seen))}>"
    if key == "at" and isinstance(value, str):
        return "<at>"
    return value


def entry_answers(door: Doorway, rows: Sequence[str]) -> Iterator[tuple[str, Any, Any]]:
    """Every screen `bd.answers` asks, and the entry and Review detail of each of `rows`,
    with what differs between any two households written
    plainly (`plain`)."""
    seen: dict[tuple[str, str], int] = {}
    for screen, given, answer in bd.answers(door):
        yield screen, given, plain(answer, seen)
    for at, row_id in enumerate(rows):
        for screen in ("entry", "review_row"):
            yield screen, {"row": at}, plain(door.answer(screen, {"id": row_id}), seen)


def compare(left: Pair, right: Pair, viewer: str) -> list[str]:
    found = []
    for (screen, given, x), (_, _, y) in zip(
        entry_answers(Doorway(left.fresh.settings, left.fresh.bookkeeper, viewer), left.rows),
        entry_answers(Doorway(right.fresh.settings, right.fresh.bookkeeper, viewer), right.rows),
        strict=True,
    ):
        found += [f"{screen} {given} {path}" for path in bd.differences(x, y)]
    return found


def lost_and_won_back(tmp_path: Path, clock: FakeClock, secret: str) -> Pair:
    """Avery's entry on the wallet she keeps with Blake, moved onto her own jar with a note
    that is hers alone, given words, a category and a split there, and moved back in the
    same change that puts them as they were: what it was just before it came back, and just
    after it left, are the one thing telling the two households apart."""
    fresh = first_day(tmp_path, clock)
    cash = name(fresh, CASH, "Cash", "avery", "blake")
    jar = name(fresh, JAR, "Jar", "avery")
    enter(fresh, "avery", jar)
    made = enter(fresh, "avery", cash)
    amend(fresh, "avery", made, account=jar, note=secret)
    amend(fresh, "avery", made, payee=secret, category=SECRET[secret])
    amend(
        fresh,
        "avery",
        made,
        parts=[
            {"category": "Expenses:Zq:Snacks", "amount": "-1.00" if secret == "Plum" else "-2.00"},
            {"category": "Expenses:Zq:Coffee", "rest": True},
        ],
    )
    amend(
        fresh,
        "avery",
        made,
        account=cash,
        note=None,
        payee="Zq Corner Cart",
        category="Expenses:Zq:Snacks",
    )
    return Pair(fresh, (made,))


def test_what_was_set_while_a_row_was_not_theirs_is_told_to_nobody_it_was_not(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Blake owned the entry before it moved onto Avery's jar and after it came back: what
    she set while it was hers alone, words, a category and a split on it, is never told him,
    by any screen; he is told it moved away and was brought back."""
    plum = lost_and_won_back(tmp_path / "plum", clock, "Plum")
    pear = lost_and_won_back(tmp_path / "pear", clock, "Pear")
    assert not compare(plum, pear, "blake")
    # Not vacuous: Avery, whose it was throughout, is told the difference.
    assert compare(plum, pear, "avery")
    (made,) = plum.rows
    assert [c["set"] for c in entry(plum.fresh, "blake", made)["history"]] == [
        ["added"],
        ["moved away"],
        ["brought back"],
    ]


def book(fresh: FirstDay, review: str, **target: str) -> None:
    row = ask(fresh, "avery", "review_row", {"id": review})
    done = acted(fresh, "avery", "book", row=review, says=row["row"]["says"], **target)
    assert done.outcome in (Acted.BOOKED, Acted.MOVED), done
    recompute(fresh)


def gained(tmp_path: Path, clock: FakeClock, secret: str) -> Pair:
    """What Avery's count of the wallet she keeps with Blake and the books disagree by, moved
    onto her own jar, given words there and put as it was, and then placed under a category:
    Blake, who lost it, gains it back."""
    fresh = first_day(tmp_path, clock)
    cash = name(fresh, CASH, "Cash", "avery", "blake")
    jar = name(fresh, JAR, "Jar", "avery")
    enter(fresh, "avery", cash)
    enter(fresh, "avery", jar)
    review = counted(fresh, cash, "80.00")
    book(fresh, review, account=jar)
    amend(fresh, "avery", review, note=secret, payee=secret)
    amend(fresh, "avery", review, note=None, payee=None)
    amend(fresh, "avery", review, category="Expenses:Zq:Snacks")
    return Pair(fresh, (review,))


def test_what_a_row_was_before_a_member_gained_it_is_told_them_as_brought_back_alone(
    tmp_path: Path, clock: FakeClock
) -> None:
    plum = gained(tmp_path / "plum", clock, "Plum")
    pear = gained(tmp_path / "pear", clock, "Pear")
    assert not compare(plum, pear, "blake")
    assert compare(plum, pear, "avery")
    (review,) = plum.rows
    history = ask(plum.fresh, "blake", "review_row", {"id": review})["history"]
    assert [c["set"] for c in history][-2:] == [["moved away"], ["brought back"]]
    assert [c["values"] for c in history][-2:] == [[], []]


def jarred(tmp_path: Path, clock: FakeClock, secret: str, way: str) -> Pair:
    """Avery's jar, an entry on it given words and put as it was, counted, and counted again
    on a later day three times, the middle count at one of two balances; shared with Blake,
    who owns none of it, by `way`."""
    fresh = first_day(tmp_path, clock)
    jar = name(fresh, JAR, "Jar", "avery")
    made = enter(fresh, "avery", jar)
    amend(fresh, "avery", made, note=secret, category=SECRET[secret])
    amend(fresh, "avery", made, note=None, category="Expenses:Zq:Snacks")
    review = counted(fresh, jar, "80.00", "70.00" if secret == "Plum" else "71.00", "75.00")
    bd.sharing(fresh)(bd.WAYS[way])
    return Pair(fresh, (made, review))


@pytest.mark.parametrize("way", list(bd.WAYS))
def test_a_member_shown_a_row_by_sharing_is_told_none_of_its_history(
    tmp_path: Path, clock: FakeClock, way: str
) -> None:
    """Shown Avery's jar by any way she shares it, balances only, transactions only, totals
    only or everything, Blake is told nothing of what an entry on it was before, nor what she
    counted before her latest count of a day."""
    plum = jarred(tmp_path / "plum", clock, "Plum", way)
    pear = jarred(tmp_path / "pear", clock, "Pear", way)
    assert not compare(plum, pear, "blake")
    assert compare(plum, pear, "avery")


def test_a_count_is_told_to_nobody_who_may_not_see_its_accounts_balance_history(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """A count is told only with the account's balance history: a desk the policy gives none
    of it to is told no count at all, not who counted nor when."""
    cash = account_id(wallet, CASH)
    enter(wallet, "avery", cash)
    review = counted(wallet, cash, "80.00", "75.00")
    conn = wallet.connect()
    try:
        viewer = find(conn, "blake")
        assert viewer is not None
        view = Disclosure.load(conn, viewer, wallet.bookkeeper.status)
        shown = view.review_desk(RulingStore(conn), wallet.clock)
        hidden = view.review_desk(RulingStore(conn), wallet.clock)
        hidden._may_see_counts = lambda owners: False
        assert [c.sets for c in shown.history(review)] == [("counted",), ("counted",)]
        assert hidden.history(review) == []
    finally:
        conn.close()


def test_a_value_on_an_account_the_viewer_does_not_own_today_is_elsewhere(
    wallet: FirstDay,  # noqa: F811
) -> None:
    """A value is judged as the viewer may see today: an account they do not own now is
    "elsewhere", in the same words whether it is a member's account named by hand, one nobody
    claimed, or one that is gone; a category is named, and one of their own accounts."""
    cash = account_id(wallet, CASH)
    name(wallet, JAR, "Jar", "avery")
    change = Change(
        1,
        "Avery",
        False,
        wallet.clock(),
        ("account",),
        True,
        (
            Value("account", JAR, CASH),
            Value("account", "Assets:Zq:Nobodys", "Liabilities:Zq:Gone"),
            Value("category", "Expenses:Zq:Snacks", ((JAR, Decimal("-1.00")),)),
        ),
        "USD",
    )
    conn = wallet.connect()
    try:
        viewer = find(conn, "blake")
        assert viewer is not None
        desk = Disclosure.load(conn, viewer, wallet.bookkeeper.status).entry_desk(
            RulingStore(conn), wallet.clock
        )
        (said,) = editing.history([change], Viewer(viewer.id, b"k" * 32), desk)
    finally:
        conn.close()
    elsewhere = {"elsewhere": True}
    assert said["values"] == [
        {
            "field": "account",
            "was": elsewhere,
            "now": {"account": {"id": cash, "name": "Cash", "shared_with": ["Avery"]}},
        },
        {"field": "account", "was": elsewhere, "now": elsewhere},
        {
            "field": "category",
            "was": category("Expenses:Zq:Snacks", "Snacks"),
            "now": {"parts": [{**elsewhere, "amount": "-1.00"}]},
        },
    ]
