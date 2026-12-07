"""Every screen of the doorway, as each member of two invented households with ASCII names
alone is told it, written to one JSON file, so two versions of hearth can be compared screen
by screen: a dump-and-diff, run by hand.

    uv run python tests/screens_dump.py dump OUT.json
    PYTHONPATH=<an older checkout>:<its src> uv run python tests/screens_dump.py dump OLD.json
    uv run python tests/screens_dump.py compare OLD.json OUT.json

It uses only what hearth's doorway and test households offered as of main 570a5e6, so the
same file dumps an older checkout put first on PYTHONPATH. What two households differ by
however alike (the moment of a recompute, ids and tokens made at random) is scrubbed; every
other difference `compare` prints is a change in what a screen tells.
"""

import json
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

MADE = frozenset(
    {
        "id",
        "act",
        "forget",
        "ruling",
        "version",
        "leave",
        "entry",
        "undo",
        "account",
        "review",
        "merchant_of",
    }
)
"""The keys whose value is an id or a token two households, however alike, each make their own
at random: scrubbed by key, never by how a value looks, so a real value of the same shape, a
payee of sixteen letters say, is compared as it is."""

MADE_LISTS = frozenset({"accounts", "rows"})
"""The keys whose value, where it is a list of text, is a list of such ids; where it is a list
of choices, each choice's `value` is one."""

EVERY = ("overview", "accounts", "banks", "review", "where", "statement_summary", "starters")
"""The screens asked with nothing given."""

GIVEN: tuple[tuple[str, dict[str, Any]], ...] = (
    ("transactions", {"limit": 200}),
    ("transactions", {"within": "statements", "limit": 200}),
    ("income_statement", {"columns": "month"}),
    ("balance_sheet", {}),
    ("year_by_year", {}),
    ("spending", {}),
    ("categories", {}),
    ("holdings", {}),
    ("kept", {}),
    ("ledger", {}),
    ("ledger_owners", {}),
    ("review_sitting", {}),
)
"""The screens asked with what each is given."""


def scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _scrubbed(k, v) for k, v in value.items() if k != "computed_at"}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


MADE_WITHIN = frozenset({"starts"})
"""The keys whose value is a set of tokens, each of its text values one."""


def _scrubbed(key: str, value: Any) -> Any:
    if key in MADE and isinstance(value, str):
        return "X"
    if key in MADE_WITHIN and isinstance(value, dict):
        return {k: "X" if isinstance(v, str) else scrub(v) for k, v in value.items()}
    if key in MADE_LISTS and isinstance(value, list):
        if all(isinstance(v, str) for v in value):
            return ["X" for _ in value]
        return [
            {**scrub(v), "value": "X"} if isinstance(v, dict) and "value" in v else scrub(v)
            for v in value
        ]
    return scrub(value)


def _households(root: Path) -> Iterator[tuple[str, Any]]:
    from tests import learned
    from tests.conftest import FakeClock
    from tests.household import noon
    from tests.native import test_spending

    spending = FakeClock(noon(test_spending.TODAY))
    yield "spending", test_spending.household(root / "spending", spending)
    yield "learned", learned.build(root / "learned", FakeClock(noon(learned.TODAY))).fresh


def dump(out: Path) -> None:
    from hearth.native.doorway import SCREENS, Doorway

    found: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as folder:
        for name, fresh in _households(Path(folder)):
            fresh.bookkeeper.recompute(wait=True)
            for viewer in ("avery", "blake", "casey"):
                door: Any = Doorway(fresh.settings, fresh.bookkeeper, viewer, clock=fresh.clock)
                asks: list[tuple[str, dict[str, Any]]] = [(s, {}) for s in EVERY] + list(GIVEN)
                accounts = door.answer("accounts", {})
                for group in accounts.get("groups", []) if isinstance(accounts, dict) else []:
                    for account in group.get("accounts", []):
                        asks.append(("account", {"id": account["id"]}))
                queue = door.answer("review", {})
                for row in queue.get("rows", []) if isinstance(queue, dict) else []:
                    asks.append(("review_row", {"id": row["id"]}))
                for n, (screen, given) in enumerate(asks):
                    if screen not in SCREENS:
                        continue
                    answer = door.answer(screen, given)
                    asked = json.dumps(given, sort_keys=True)
                    which = n if screen in ("account", "review_row") else asked
                    key = f"{name}/{viewer}/{screen}/{which}"
                    found[key] = scrub(json.loads(json.dumps(answer, default=str)))
    out.write_text(json.dumps(found, indent=1, sort_keys=True, ensure_ascii=False))


def _differences(before: Any, after: Any, at: str) -> Iterator[str]:
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            if key not in after:
                yield f"{at}/{key}: only before"
            elif key not in before:
                yield f"{at}/{key}: only after"
            else:
                yield from _differences(before[key], after[key], f"{at}/{key}")
    elif isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        for n, (b, a) in enumerate(zip(before, after, strict=True)):
            yield from _differences(b, a, f"{at}/{n}")
    elif before != after:
        yield f"{at}: {json.dumps(before)[:80]} -> {json.dumps(after)[:80]}"


def compare(before: Path, after: Path) -> list[str]:
    """Every difference between two dumps, by where it is: a field one has and the other has
    not, or a value that differs."""
    return list(_differences(json.loads(before.read_text()), json.loads(after.read_text()), ""))


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["dump", out]:
            dump(Path(out))
        case ["compare", before, after]:
            for line in compare(Path(before), Path(after)):
                print(line)
        case _:
            sys.exit(__doc__)
