"""The books of a household with no brokerage activity are byte for byte what they were before
brokerage trades were booked, through every phase of that work (``docs/books.md``).

Each household here is recomputed and its ``books.beancount`` compared with the one kept under
`GOLDEN`, written by this module before booking a brokerage's activity began. A change to them is
a change to what every household without activity is told, so it is made on purpose or not at
all: run ``HEARTH_WRITE_GOLDEN=1 uv run pytest tests/test_books_unchanged.py`` to write them
again, and say why in the commit.
"""

import os
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

import pytest

from hearth.books import Bookkeeper
from hearth.config import Settings
from tests.conftest import FakeClock, build_world
from tests.test_positions import connected

GOLDEN = Path(__file__).parent / "fixtures" / "books_unchanged"

SIGNED = b"; hearth wrote everything above; its sha256 is "
"""The closing line, a digest of the books as written where the test ran (``hearth.ownbooks``)."""


class Books(Protocol):
    """A household running, as a test builds one."""

    @property
    def settings(self) -> Settings: ...

    @property
    def bookkeeper(self) -> Bookkeeper: ...


def _inherited(tmp_path: Path, clock: FakeClock) -> Books:
    return build_world(tmp_path, clock)


def _imported(tmp_path: Path, clock: FakeClock) -> Books:
    return build_world(tmp_path, clock, imported=True)


def _brokerage(tmp_path: Path, clock: FakeClock) -> Books:
    """A household with no ledger that connected a bank and a brokerage, which has said what it
    holds and whose activity was never asked for."""
    return connected(tmp_path, clock)


HOUSEHOLDS: dict[str, Callable[[Path, FakeClock], Books]] = {
    "inherited": _inherited,
    "imported": _imported,
    "brokerage-without-activity": _brokerage,
}


@pytest.mark.parametrize("name", sorted(HOUSEHOLDS))
def test_the_books_of_a_household_without_activity_are_unchanged(
    tmp_path: Path, clock: FakeClock, name: str
) -> None:
    world = HOUSEHOLDS[name](tmp_path, clock)
    world.bookkeeper.recompute(wait=True)
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure
    written = _comparable(world.settings.books_file.read_bytes(), tmp_path)
    golden = GOLDEN / f"{name}.golden"
    if os.environ.get("HEARTH_WRITE_GOLDEN") == "1":
        golden.parent.mkdir(parents=True, exist_ok=True)
        golden.write_bytes(written)
    assert written == golden.read_bytes(), f"{name}: the books changed"


def _comparable(written: bytes, tmp_path: Path) -> bytes:
    """The books as written, with where the test ran in place of its own folder, each id the
    stand-in makes at random, and each review id made from one, in place of its ordinal, and
    without the closing digest, which is of the books as written there."""
    lines = written.replace(str(tmp_path).encode(), b"<tmp>").splitlines(keepends=True)
    text = b"".join(line for line in lines if not line.startswith(SIGNED))
    for pattern in RANDOM:
        text = _ordinals(pattern, text)
    return MOMENT.sub(_local, text)


MOMENT = re.compile(rb'(?<=-at: ")[0-9T:.+-]+(?=")')
"""A moment the books keep, as UTC: the test's clock reads its day at noon, local to the zone it
runs in, so the moment is written as that local time, the same in every zone CI runs in."""


def _local(found: re.Match[bytes]) -> bytes:
    moment = datetime.fromisoformat(found.group(0).decode())
    return moment.astimezone().replace(tzinfo=None).isoformat().encode()


def _ordinals(pattern: re.Pattern[bytes], text: bytes) -> bytes:
    """`text` with each match of `pattern` written as the ordinal of its first appearance."""
    seen: dict[bytes, bytes] = {}
    return pattern.sub(lambda m: seen.setdefault(m.group(0), b"<%d>" % (len(seen) + 1)), text)


RANDOM = (
    re.compile(rb"item-demo-[0-9a-f]+"),
    re.compile(rb"tx-[0-9a-f]+"),
    re.compile(rb'(?<=review-id: ")[0-9a-f]+(?=")'),
)
"""What the stand-in makes at random each run: an Item's id, a transaction's, and a review id
made of one."""
