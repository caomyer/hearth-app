"""A household whose kinds were set before the log of acts on categories (``hearth.catalogue``),
on categories named in every family of name beancount reads, upgraded: recomputed on the code as
it is, with nothing run first, its figures are what they were, every kind standing.

`FIXTURE` holds the household as main 96607d8 left it: its data directory, the ledger it
inherits, and `capture.json`, what its screens said then. Both were made by this module run on
that code (``python -m tests.test_upgrade_kinds <folder>`` with that code first on the path);
the code before kept kinds in `category_kinds`, and the migration that made the log moves them.
Every name and figure is invented.
"""

import json
import shutil
import sys
from datetime import date
from pathlib import Path
from typing import Any

from hearth.books import Bookkeeper, from_household
from hearth.config import Settings
from hearth.disclosure import may_learn, rulings_in
from hearth.native.doorway import Doorway
from tests.conftest import FakeClock
from tests.household import noon

FIXTURE = Path(__file__).parent / "fixtures" / "upgrade_kinds"
TODAY = date(2026, 6, 20)
CHECKING = "Assets:Avery:Zq:Checking"
WALLET = "Assets:Blake:Zq:Wallet"
NAMES = (
    "Expenses:Zq:Groceries",
    "Expenses:Zq:Fund",
    "Expenses:Zq:\u98df\u8cbb",
    "Expenses:Zq:\u0e01\u0e34\u0e19\u0e02\u0e49\u0e32\u0e27",
    "Expenses:Zq:\u0916\u093e\u0928\u093e-\u092a\u0940\u0928\u093e",
    "Expenses:Zq:Cafe\u0301",
    "Expenses:Zq:Caf\u00e9",
    "Expenses:Zq:\u01c5emal",
    "Expenses:Zq:\u2163-Fonds",
    "Expenses:Zq:Ge\u200bschenk",
    "Expenses:Zq:Spende\u200f2",
    "Income:Zq:\u00c4rzte",
)
"""A category of each family of name: ASCII, a part starting with a letter of no case, letters
with combining signs, an NFD and an NFC "Cafe" (two names), a titlecase and a numeral letter,
and a zero-width and a right-to-left mark."""
KINDS = {
    "Expenses:Zq:Fund": "not-spending",
    "Expenses:Zq:\u98df\u8cbb": "tax",
    "Expenses:Zq:\u0e01\u0e34\u0e19\u0e02\u0e49\u0e32\u0e27": "not-spending",
    "Expenses:Zq:\u0916\u093e\u0928\u093e-\u092a\u0940\u0928\u093e": "tax",
    "Expenses:Zq:Cafe\u0301": "not-spending",
    "Expenses:Zq:\u01c5emal": "tax",
    "Expenses:Zq:\u2163-Fonds": "not-spending",
    "Expenses:Zq:Ge\u200bschenk": "tax",
    "Expenses:Zq:Spende\u200f2": "not-spending",
    "Income:Zq:\u00c4rzte": "other-income",
    "Expenses:Zq:my_fund": "tax",
}
"""Every kind set before: each family but the NFC "Cafe", which keeps its guess beside the NFD
one set, and one of a name beancount would never read, which is kept and decides nothing."""
SCREENS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("spending", {}),
    ("income_statement", {"columns": "month"}),
    ("statement_summary", {}),
    ("categories", {}),
)
LEFT = ("books.beancount", "hearth.log", "signing.key")


def text() -> str:
    lines = [
        'option "operating_currency" "USD"',
        f"2026-01-01 open {CHECKING} USD",
        f"2026-01-01 open {WALLET} USD",
        "2026-01-01 open Equity:Zq:Opening",
        *(f"2026-01-01 open {name}" for name in NAMES),
        '2026-01-01 * "Zq Opening" ""',
        f"  {CHECKING}  20000.00 USD",
        f"  {WALLET}  500.00 USD",
        "  Equity:Zq:Opening",
    ]
    for month in range(1, 7):
        for n, name in enumerate(NAMES):
            amount = f"{(n + 1) * 10}.00"
            signed = amount if name.startswith("Income") else f"-{amount}"
            lines += [
                f'2026-{month:02d}-{n + 2:02d} * "Zq Shop {n}" ""',
                f"  {CHECKING}  {signed} USD",
                f"  {name}",
            ]
    return "\n".join(lines) + "\n"


def figures(settings: Settings, keeper: Bookkeeper, clock: FakeClock) -> dict[str, Any]:
    """What each member's screens say of the household's figures and every category's kind,
    without the moment of the recompute or what later code added beside them."""
    found: dict[str, Any] = {}
    for viewer in ("avery", "blake"):
        door: Any = Doorway(settings, keeper, viewer, clock=clock)
        for screen, given in SCREENS:
            answer = json.loads(json.dumps(door.answer(screen, given), default=str))
            if screen == "categories":
                answer = {
                    c["name"]: (c["kind"], c["amount"], s["key"])
                    for s in answer["sections"]
                    for g in s["groups"]
                    for c in g["categories"]
                }
            else:
                answer.pop("computed_at", None)
            found[f"{viewer}/{screen}"] = answer
    return found


def keeper_of(settings: Settings, clock: FakeClock) -> Bookkeeper:
    keeper = Bookkeeper(from_household(settings, rulings=rulings_in, learns=may_learn), clock)
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure
    return keeper


def make(folder: Path) -> None:
    """The household as the code first on the path makes it, kinds set as it sets them, with
    what its screens say: run on the code before to make `FIXTURE`."""
    from hearth import categories
    from tests.native.test_spending import kept_as

    clock = FakeClock(noon(TODAY))
    fresh = kept_as(folder / "made", clock, text(), TODAY, ())
    conn = fresh.connect()
    try:
        for name, kind in KINDS.items():
            categories.set_kind(conn, name, categories.Kind(kind), now=clock())
    finally:
        conn.close()
    keeper = keeper_of(fresh.settings, clock)
    shutil.copytree(fresh.settings.data_dir, folder / "data", ignore=shutil.ignore_patterns(*LEFT))
    assert fresh.settings.ledger is not None
    shutil.copyfile(fresh.settings.ledger, folder / "household.beancount")
    captured = figures(fresh.settings, keeper, clock)
    (folder / "capture.json").write_text(json.dumps(captured, indent=1, ensure_ascii=False))
    shutil.rmtree(folder / "made")


def test_kinds_set_before_the_log_stand_after_the_upgrade_in_every_figure(
    tmp_path: Path,
) -> None:
    """Recomputed on the code as it is, with no command run first: the recompute brings the
    app database up to date itself (``books.from_household``), the kinds move into the log,
    and every figure and every category's kind and section is what the code before said."""
    shutil.copytree(FIXTURE / "data", tmp_path / "data")
    shutil.copyfile(FIXTURE / "household.beancount", tmp_path / "household.beancount")
    settings = Settings.in_directory(tmp_path / "data", ledger=tmp_path / "household.beancount")
    clock = FakeClock(noon(TODAY))
    keeper = keeper_of(settings, clock)

    before = json.loads((FIXTURE / "capture.json").read_text())
    after = figures(settings, keeper, clock)
    for key, was in before.items():
        if key.endswith("/categories"):
            assert {k: tuple(v) for k, v in was.items()} == after[key], key
        else:
            assert _shared(was, after[key]) == was, key
    from hearth import categories, db

    conn = db.connect(settings.database)
    try:
        assert {n: k.value for n, k in categories.stored(conn).items()} == {
            n: k for n, k in KINDS.items() if n != "Expenses:Zq:my_fund"
        }
        assert categories.unread(conn) == [("Expenses:Zq:my_fund", "tax")]
    finally:
        conn.close()


def _shared(was: Any, now: Any) -> Any:
    """`now` with only what `was` has: the keys later code added beside it left out."""
    if isinstance(was, dict) and isinstance(now, dict):
        return {k: _shared(v, now.get(k)) for k, v in was.items()}
    if isinstance(was, list) and isinstance(now, list) and len(was) == len(now):
        return [_shared(w, n) for w, n in zip(was, now, strict=True)]
    return now


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    make(target)
