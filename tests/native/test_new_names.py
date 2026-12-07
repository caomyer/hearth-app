"""A name a member gives hearth for an account or a category: one rule on every path that takes
one (``names.check_named``), its tier decided by whether the member is told of that exact
account, never by the act. A name they are told of is an account's whatever it looks like; any
other is newly typed, so must show everything it holds, keep to one of the scripts that pass for
one another's, and not read as one they are told of. A refusal never tells of an account the
member is not told of. Every name and figure is invented.
"""

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from hearth.names import SAID, Unlike, check_named, reads_as
from hearth.native.common import Decided
from hearth.native.doorway import Doorway
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.native.test_spending import kept_as
from tests.test_base_entries import WALLET, id_of
from tests.test_by_hand import based_on

HOME = "Expenses:Zq:Home"
CHECKING = "Assets:Avery:Zq:Checking"
WALLET_OF_BLAKE = "Assets:Blake:Zq:Wallet"
HIDDEN = "Expenses:Zq:Hidden"
"""A category only Blake's own wallet books, which Avery is not told of."""

ALIKE = {
    "zero_width_space": ("Expenses:Zq:Home\u200b", Unlike.UNSEEN),
    "right_to_left_override": ("Expenses:Zq:Ho\u202eme", Unlike.UNSEEN),
    "line_separator": ("Expenses:Zq:Ho\u2028me", Unlike.UNSEEN),
    "next_line": ("Expenses:Zq:Ho\u0085me", Unlike.UNSEEN),
    "no_break_space": ("Expenses:Zq:Ho\u00a0me", Unlike.UNSEEN),
    "cyrillic_o": ("Expenses:Zq:H\u043eme", Unlike.MIXED),
    "capitals": ("Expenses:Zq:HOME", Unlike.TAKEN),
    "full_width": ("Expenses:Zq:\uff28\uff4f\uff4d\uff45", Unlike.TAKEN),
}
"""The reviewer's six names that read as `HOME` and are not it, and two more that differ from
it only in capitals or width, each with why it is refused as a new name."""

TODAY = date(2026, 6, 20)


def text(*, held: tuple[str, ...] = (), hidden: bool = True) -> str:
    """Avery's checking books `HOME` each month; each of `held` once; Blake's wallet books
    `HIDDEN`, unless not `hidden`; and five rows wait in Avery's review."""
    opened = "".join(f"2026-01-01 open {name}\n" for name in (HOME, *held))
    found = f"""\
option "operating_currency" "USD"
2026-01-01 open {CHECKING} USD
2026-01-01 open {WALLET_OF_BLAKE} USD
2026-01-01 open Equity:Zq:Opening
2026-01-01 open Equity:Review:Unresolved
{opened}{f"2026-01-01 open {HIDDEN}" if hidden else ""}
2026-01-01 * "Zq Opening" ""
  {CHECKING}  20000.00 USD
  {WALLET_OF_BLAKE}  500.00 USD
  Equity:Zq:Opening
"""
    for m in range(1, 7):
        found += f'2026-{m:02d}-03 * "Zq Landlord" ""\n  {CHECKING}  -1000.00 USD\n  {HOME}\n'
        if hidden:
            found += f'2026-{m:02d}-04 * "Zq Kept" ""\n  {WALLET_OF_BLAKE}  -5.00 USD\n  {HIDDEN}\n'
    for n, name in enumerate(held):
        found += f'2026-02-{n + 5:02d} * "Zq Held {n}" ""\n  {CHECKING}  -1.00 USD\n  {name}\n'
    for n in range(5):
        found += (
            f'2026-06-1{n} ! "Zq Shop {n}" ""\n  review-id: "zq-row-{n}"\n'
            f'  review-group: "Zq Shop {n}"\n  {CHECKING}  -{n + 10}.00 USD\n'
            "  Equity:Review:Unresolved\n"
        )
    return found


def household(tmp_path: Path, **given: Any) -> FirstDay:
    return kept_as(tmp_path, FakeClock(noon(TODAY)), text(**given), TODAY)


def act(fresh: FirstDay, viewer: str, action: str, **given: object) -> Any:
    done = Doorway(fresh.settings, fresh.bookkeeper, viewer, clock=fresh.clock).act(action, given)
    return done.wire() if isinstance(done, Decided) else done


def says(fresh: FirstDay, row: str) -> str:
    door: Any = Doorway(fresh.settings, fresh.bookkeeper, "avery", clock=fresh.clock)
    found = door.answer("review_row", {"id": row})["row"]["says"]
    assert isinstance(found, str)
    return found


def book(fresh: FirstDay, name: str) -> Any:
    return act(fresh, "avery", "book", row="zq-row-0", says=says(fresh, "zq-row-0"), category=name)


def move_group(fresh: FirstDay, name: str) -> Any:
    rows = {"zq-row-2": says(fresh, "zq-row-2")}
    return act(fresh, "avery", "move_group", title="Zq", rows=rows, category=name)


def split(fresh: FirstDay, name: str) -> Any:
    door: Any = Doorway(fresh.settings, fresh.bookkeeper, "avery", clock=fresh.clock)
    entry = door.answer("entry", {"id": "zq-row-3"})["entry"]
    parts = [{"category": HOME, "amount": "-5.00"}, {"category": name, "rest": True}]
    return act(
        fresh,
        "avery",
        "amend",
        entry="zq-row-3",
        version=entry["version"],
        says=entry["says"],
        set={"parts": parts},
    )


def page(fresh: FirstDay, name: str) -> Any:
    """The review page's form for one row, as a browser posts it."""
    client = fresh.signed_in("avery")
    response = client.post(
        "/review/rows/book",
        data={"csrf": fresh.csrf(client), "review_id": "zq-row-4", "account": name},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    return {"outcome": location.split("outcome=", 1)[1].split("&", 1)[0]}


REVIEW_PATHS: dict[str, Callable[[FirstDay, str], Any]] = {
    "book": book,
    "move_group": move_group,
    "split": split,
    "review_page": page,
}
"""Every path of a review row that takes a category's name from a member."""


def refused_as(done: Any, why: Unlike) -> bool:
    """Whether `done` refused a name as new, saying `why` in words."""
    if done.get("outcome", "").startswith("new-name-"):
        return bool(done["outcome"] == f"new-name-{why.value}")
    refusal = done.get("refused") or {}
    return refusal.get("why") == f"new_name_{why.value}" and refusal.get("said") == SAID[why]


def test_reads_as_is_how_a_name_reads_to_a_person() -> None:
    for name, why in ALIKE.values():
        # Every one but the look-alike letter reads exactly as HOME does.
        assert (reads_as(name) == reads_as(HOME)) == (why is not Unlike.MIXED), name
        with pytest.raises(ValueError, match=SAID[why].split(",")[0]):
            check_named(name, {HOME})
        # Told of the exact name, a member's word for it is the books' own.
        check_named(name, {HOME, name})


@pytest.mark.parametrize("path", sorted(REVIEW_PATHS))
def test_no_review_path_opens_a_category_that_reads_as_one_the_member_has(
    tmp_path: Path, path: str
) -> None:
    fresh = household(tmp_path)
    for case, (name, why) in ALIKE.items():
        done = REVIEW_PATHS[path](fresh, name)
        assert refused_as(done, why), (path, case, done)
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None
    books = fresh.bookkeeper.status.books
    assert books is not None
    opened = {getattr(e, "account", None) for e in books.entries}
    assert not opened & {name for name, _ in ALIKE.values()}


@pytest.mark.parametrize("path", sorted(REVIEW_PATHS))
def test_every_review_path_takes_the_same_names_where_the_books_hold_them(
    tmp_path: Path, path: str
) -> None:
    names = tuple(name for name, _ in ALIKE.values())
    fresh = household(tmp_path, held=names)
    for case, (name, _) in ALIKE.items():
        done = REVIEW_PATHS[path](fresh, name)
        assert done.get("outcome") in {"booked", "amended", "moved"}, (path, case, done)
        undo = done.get("ruling")
        if path != "review_page" and undo is not None:
            act(fresh, "avery", "undo", ruling=undo)
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None


def test_a_refusal_never_tells_of_a_category_the_member_is_not_told_of(tmp_path: Path) -> None:
    """Avery is not told of Blake's `HIDDEN`: a name that reads as it answers as it does in a
    household without it, and booking to it by its exact name books there, as it always did.
    Blake, told of it, is refused the name that reads as it."""
    alike = "Expenses:Zq:HIDDEN"
    told: list[Any] = []
    for hidden in (True, False):
        fresh = household(tmp_path / str(hidden), hidden=hidden)
        found = []
        for path in ("book", "move_group", "split"):
            done = REVIEW_PATHS[path](fresh, alike)
            found.append({k: v for k, v in done.items() if k != "ruling"})
        told.append(found)
    assert told[0] == told[1]
    assert all(done["outcome"] in {"booked", "amended"} for done in told[0]), told[0]

    fresh = household(tmp_path / "exact")
    assert book(fresh, HIDDEN)["outcome"] == "booked"
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None


ENTRY_BASE = (
    "2025-01-01 open Expenses:Zq:Hidden\n"
    '2025-02-05 * "Blake kept Zq"\n  Assets:Zq:BlakeCash  -4.00 USD\n  Expenses:Zq:Hidden\n'
)
"""Blake's cash books a category only Blake is told of."""

GROCERIES = "Expenses:Zq:Groceries"
LIKE_GROCERIES = {
    "zero_width_space": ("Expenses:Zq:Groceries\u200b", Unlike.UNSEEN),
    "right_to_left_override": ("Expenses:Zq:Groc\u202eeries", Unlike.UNSEEN),
    "line_separator": ("Expenses:Zq:Groc\u2028eries", Unlike.UNSEEN),
    "next_line": ("Expenses:Zq:Groc\u0085eries", Unlike.UNSEEN),
    "no_break_space": ("Expenses:Zq:Groc\u00a0eries", Unlike.UNSEEN),
    "cyrillic_o": ("Expenses:Zq:Gr\u043eceries", Unlike.MIXED),
    "capitals": ("Expenses:Zq:GROCERIES", Unlike.TAKEN),
}


def _entry_household(tmp_path: Path, clock: FakeClock, held: tuple[str, ...] = ()) -> FirstDay:
    more = ENTRY_BASE + "".join(f"2025-01-01 open {name}\n" for name in held)
    more += "".join(
        f'2025-08-1{n} * "Zq Held {n}"\n  Assets:Zq:Wallet  -1.00 USD\n  {name}\n'
        for n, name in enumerate(held)
    )
    return based_on(tmp_path, clock, more)


def amend_entry(fresh: FirstDay, name: str) -> Any:
    entry_id = id_of(fresh, "Corner Shop Zq")
    door: Any = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    entry = door.answer("entry", {"id": entry_id})["entry"]
    shown = {"entry": entry_id, "version": entry["version"], "says": entry["says"]}
    return act(fresh, "avery", "amend", **shown, set={"category": name})


def split_entry(fresh: FirstDay, name: str) -> Any:
    entry_id = id_of(fresh, "Corner Shop Zq")
    door: Any = Doorway(fresh.settings, fresh.bookkeeper, "avery")
    entry = door.answer("entry", {"id": entry_id})["entry"]
    shown = {"entry": entry_id, "version": entry["version"], "says": entry["says"]}
    parts = [{"category": GROCERIES, "amount": "-5.00"}, {"category": name, "rest": True}]
    return act(fresh, "avery", "amend", **shown, set={"parts": parts})


def wallet_id(fresh: FirstDay) -> str:
    from tests.native.test_editing import account_id

    return account_id(fresh, WALLET)


def enter(fresh: FirstDay, name: str) -> Any:
    given = {"account": wallet_id(fresh), "date": "2025-08-20", "amount": "-2.00"}
    return act(fresh, "avery", "enter", **given, category=name)


def enter_split(fresh: FirstDay, name: str) -> Any:
    given = {"account": wallet_id(fresh), "date": "2025-08-21", "amount": "-2.00"}
    parts = [{"category": GROCERIES, "amount": "-1.00"}, {"category": name, "rest": True}]
    return act(fresh, "avery", "enter", **given, parts=parts)


ENTRY_PATHS: dict[str, Callable[[FirstDay, str], Any]] = {
    "amend_entry": amend_entry,
    "split_entry": split_entry,
    "enter": enter,
    "enter_split": enter_split,
}
"""Every path of an entry, the ledger's or one made by hand, that takes a category's name."""


@pytest.mark.parametrize("path", sorted(ENTRY_PATHS))
def test_no_entry_path_opens_a_category_that_reads_as_one_the_member_has(
    tmp_path: Path, clock: FakeClock, path: str
) -> None:
    fresh = _entry_household(tmp_path, clock)
    for case, (name, why) in LIKE_GROCERIES.items():
        done = ENTRY_PATHS[path](fresh, name)
        assert refused_as(done, why), (path, case, done)


@pytest.mark.parametrize("path", sorted(ENTRY_PATHS))
def test_every_entry_path_takes_the_same_names_where_the_books_hold_them(
    tmp_path: Path, clock: FakeClock, path: str
) -> None:
    names = tuple(name for name, _ in LIKE_GROCERIES.values())
    fresh = _entry_household(tmp_path, clock, held=names)
    for case, (name, _) in LIKE_GROCERIES.items():
        done = ENTRY_PATHS[path](fresh, name)
        assert done.get("outcome") in {"amended", "entered"}, (path, case, done.get("refused"))
        fresh.bookkeeper.recompute(wait=True)
        assert fresh.bookkeeper.status.failure is None, (path, case)


def test_an_entry_path_never_tells_of_a_category_the_member_is_not_told_of(
    tmp_path: Path, clock: FakeClock
) -> None:
    alike = "Expenses:Zq:HIDDEN"
    told = []
    for hidden in (True, False):
        more = ENTRY_BASE if hidden else ""
        fresh = based_on(tmp_path / str(hidden), FakeClock(clock()), more)
        told.append(
            [
                {k: v for k, v in ENTRY_PATHS[path](fresh, alike).items() if k == "outcome"}
                for path in ("enter", "enter_split")
            ]
        )
    assert told[0] == told[1]
    assert all(done["outcome"] == "entered" for done in told[0]), told[0]


def name_account(fresh: FirstDay, viewer: str, ledger_account: str) -> Any:
    door: Any = Doorway(fresh.settings, fresh.bookkeeper, viewer)
    naming = door.answer("kept", {})["naming"]
    owners = next(c["key"] for c in naming["owners"] if c["label"].startswith("Just"))
    return act(
        fresh,
        viewer,
        "name_account",
        kind="cash",
        name="Zq Jar",
        owners=owners,
        ledger_account=ledger_account,
    )


def test_naming_an_account_refuses_a_new_name_that_reads_as_one_the_member_owns(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = _entry_household(tmp_path, clock)
    for name, why in (
        ("Assets:Zq:Wallet\u200b", Unlike.UNSEEN),
        ("Assets:Zq:Wa\u202ellet", Unlike.UNSEEN),
        ("Assets:Zq:Wa\u00a0llet", Unlike.UNSEEN),
        ("Assets:Zq:W\u0430llet", Unlike.MIXED),
        ("Assets:Zq:WALLET", Unlike.TAKEN),
    ):
        assert refused_as(name_account(fresh, "avery", name), why), name
    # Blake is not told of Avery's wallet: the very name is in use, to everyone, as on main,
    # but a name that reads as it is no refusal of theirs, as it would not be in a household
    # without it, so Blake may name it, and is then told of their own.
    assert name_account(fresh, "blake", WALLET)["refused"]["why"] == "ledger_name"
    assert name_account(fresh, "blake", "Assets:Zq:WALLET")["outcome"] == "named"
    assert refused_as(name_account(fresh, "blake", "Assets:Zq:Wallet\u200b"), Unlike.UNSEEN)
