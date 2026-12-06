"""Every `entry` answer the engine gives on the invented households, one of each shape, for
the app's own decoder to read (``tests/native/fixtures/entries.json``, read by HearthKit's
``EntryAnswersTests``). Rewritten by:

    uv run python -m tests.native.every_entry

and checked against what the engine answers today by ``tests/native/test_every_entry.py``, so
the answers the app is tested on never drift from the engine's. Every value is invented."""

import json
import sys
import tempfile
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

from hearth import books
from hearth.config import Settings
from hearth.disclosure import may_learn, rulings_in
from hearth.native.doorway import Doorway
from tests import household
from tests.conftest import FakeClock, build_world
from tests.native import edited, on_disk
from tests.native.unusual import build_unusual
from tests.test_carrying import NOW

FIXTURE = Path(__file__).parent / "fixtures" / "entries.json"

PASSWORD = "fixture-passphrase"


def _door(settings: Settings, clock: FakeClock, viewer: str) -> Doorway:
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), clock
    )
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure
    return Doorway(settings, keeper, viewer, clock=clock)


def doors(root: Path) -> Iterator[tuple[str, Doorway]]:
    """A doorway for each member of each invented household: the sample, its ledger imported
    so its entries may be changed; the household whose ledger both members changed; the one
    on disk the bridge is tested on; and the one with Review's unusual rows."""
    clock = FakeClock(household.NOW)
    (root / "sample").mkdir()
    world = build_world(root / "sample", clock, imported=True)
    for viewer in household.USERNAMES:
        yield "sample", Doorway(world.settings, world.bookkeeper, viewer)
    clock = FakeClock(NOW)
    settings = edited.build(root / "edited", PASSWORD, now=clock())
    for viewer in ("avery", "blake"):
        yield "edited", _door(settings, clock, viewer)
    settings = on_disk.build(root / "on_disk", PASSWORD, now=clock())
    for viewer in ("avery", "blake"):
        yield "on_disk", _door(settings, clock, viewer)
    settings = build_unusual(root / "unusual")
    later = FakeClock(NOW + timedelta(days=1))
    for viewer in ("avery", "blake"):
        yield "unusual", _door(settings, later, viewer)


def answers(door: Doorway) -> Iterator[dict[str, Any]]:
    """The `entry` answer of every row the viewer is shown that opens in the editor: each
    entry on their desk, and each bank's row on their review desk."""
    ids: list[str] = []
    for given in ({"from": "2000-01-01", "limit": 200}, {"show": "unreviewed", "limit": 200}):
        found: dict[str, Any] = door.answer("transactions", given)
        for row in found.get("entries", []):
            for field in ("entry", "review"):
                if row.get(field) and row[field] not in ids:
                    ids.append(row[field])
    for row_id in ids:
        answer = door.answer("entry", {"id": row_id})
        if answer.get("state") == "ready":
            yield answer


def shape(value: Any) -> Any:
    """What kind of value each part of an answer is, its own value aside: what the app's
    decoder reads, and so what tells one answer's shape from another's."""
    if isinstance(value, dict):
        return {key: shape(v) for key, v in sorted(value.items())}
    if isinstance(value, list):
        return sorted({json.dumps(shape(v), sort_keys=True) for v in value})
    if value is None:
        return "null"
    return type(value).__name__


def key(value: Any) -> str:
    return json.dumps(shape(value), sort_keys=True)


def every(root: Path) -> dict[str, dict[str, Any]]:
    """One answer of each shape the engine gives, by its shape."""
    found: dict[str, dict[str, Any]] = {}
    for _, door in doors(root):
        for answer in answers(door):
            found.setdefault(key(answer), answer)
    return found


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        found = every(Path(folder))
    replies = [{"id": n + 1, "answer": found[k]} for n, k in enumerate(sorted(found))]
    FIXTURE.write_text(json.dumps(replies, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(replies)} shapes written to {FIXTURE}", file=sys.stderr)


if __name__ == "__main__":
    main()
