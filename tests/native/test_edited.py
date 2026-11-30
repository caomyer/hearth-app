"""The household the Mac app's snapshots of an edited entry are drawn on (``tests.native.edited``),
read as ``hearth bridge`` reads it: Avery signs in, finds the joint dinner in the journal, and
its editor says what both members changed, Blake by name."""

from pathlib import Path
from typing import Any

from hearth import books
from hearth.disclosure import may_learn, rulings_in
from hearth.native.bridge import Bridge, Outcome
from tests.conftest import FakeClock
from tests.native import edited


def test_the_edited_household_shows_avery_an_entry_both_members_changed(
    tmp_path: Path, clock: FakeClock
) -> None:
    settings = edited.build(tmp_path / "data", "fixture-passphrase", now=clock())
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)
    door = Bridge(settings, keeper, clock)
    assert door.sign_in("avery", "fixture-passphrase") is Outcome.SIGNED_IN

    journal: dict[str, Any] = door.answer("transactions", {"text": edited.DINNER})
    (row,) = journal["entries"]
    answer: dict[str, Any] = door.answer("entry", {"id": row["entry"]})
    entry = answer["entry"]
    assert entry["note"] == "Zq birthday dinner, ours"
    assert [(c["by"], c["set"]) for c in entry["history"]] == [
        ("Blake", ["note"]),
        ("you", ["category"]),
    ]
    assert entry["may"]["put_back"] is True

    # Her wallet, counted short, says by how much while the difference waits.
    kept: dict[str, Any] = door.answer("kept")
    (wallet,) = [a for a in kept["accounts"] if a["name"] == "Wallet"]
    page: dict[str, Any] = door.answer("account", {"id": wallet["id"]})
    assert page["account"]["counting"] is True
    assert page["kept"]["waiting"]["amount"].startswith("-")
