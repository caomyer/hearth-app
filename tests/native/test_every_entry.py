"""The answers HearthKit is tested on (``EntryAnswersTests``) are every shape of `entry` answer
the engine gives on the invented households today, no more and no fewer: a new shape, a
history step of a kind the fixture lacks or a value null where it never was, fails here until
the fixture is written again, and then the app's own test decodes it
(``tests/native/every_entry.py``)."""

import json
from pathlib import Path

from tests.native.every_entry import FIXTURE, every, key


def test_the_apps_entry_fixture_holds_every_shape_the_engine_answers(tmp_path: Path) -> None:
    told = set(every(tmp_path))
    kept = {key(reply["answer"]) for reply in json.loads(FIXTURE.read_text())}
    assert told == kept, (
        f"{len(told - kept)} shapes the engine gives are not in {FIXTURE.name}, and"
        f" {len(kept - told)} there it no longer gives:"
        " write it again with `uv run python -m tests.native.every_entry`"
    )
