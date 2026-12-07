"""Numbers of a household-wide sequence, made findable for the crawls that check none is told.

A ruling's, leave's or version's number would let a member count what others decided, so no
answer and no page may hold one (``hearth.told``). Small numbers cannot be looked for among
counts and days, so a crawl first has every ruling and leave from then on numbered from far
beyond anything an answer or page holds (`number_from`), then looks for each of them
(`bare`).
"""

import json
import re
from collections.abc import Sequence

from tests import household
from tests.conftest import World

FIRST_RULING = 7_340_000
"""Where a crawl numbers its rulings from: beyond any count, day or amount it holds."""
FIRST_LEAVE = 7_350_000
FIRST_ACT = 7_360_000

TOLD = frozenset({"ruling", "leave", "version", "since", "since_leave", "act"})
"""Every key an answer tells a number of a household-wide sequence under."""


def number_from(world: World) -> None:
    """Number every ruling, leave and act on a category recorded from now on from
    `FIRST_RULING`, `FIRST_LEAVE` and `FIRST_ACT`: one of each, on no row and no category any
    row names, is recorded there, which decides nothing."""
    conn = world.connect()
    try:
        admin = world.member_ids[household.ADMIN]
        conn.execute(
            "INSERT INTO review_rulings (id, member_id, scope, action, at)"
            " VALUES (?, ?, 'row', 'reopen', '2000-01-01T00:00:00+00:00')",
            (FIRST_RULING, admin),
        )
        conn.execute(
            "INSERT INTO review_leaves (id, member_id, review_id, says, after, at)"
            " VALUES (?, ?, 'zq-no-row', 'zq', 0, '2000-01-01T00:00:00+00:00')",
            (FIRST_LEAVE, admin),
        )
        conn.execute(
            "INSERT INTO category_acts (id, member_id, at, subject, name, action, said)"
            " VALUES (?, ?, '2000-01-01T00:00:00+00:00', 'group', 'Expenses:ZqNowhere',"
            " 'position', '0')",
            (FIRST_ACT, admin),
        )
    finally:
        conn.close()


def bare(world: World, text: str) -> list[str]:
    """Every ruling's, leave's and act's number from `FIRST_RULING` on that `text` holds."""
    conn = world.connect()
    try:
        numbers = {
            str(row[0])
            for table in ("review_rulings", "review_leaves", "category_acts")
            # Two literals, never anything given.
            for row in conn.execute(f"SELECT id FROM {table} WHERE id >= ?", (FIRST_RULING,))  # noqa: S608
        }
    finally:
        conn.close()
    return [f"the number {n}" for n in sorted(numbers) if re.search(rf"(?<!\d){n}(?!\d)", text)]


def told_bare(world: World, answers: Sequence[object]) -> list[str]:
    """Where `answers` tell a number of a household-wide sequence: any ruling's or leave's
    number from `FIRST_RULING` on, anywhere, and any number at all, or a number written out,
    under a key such a number is told under (a token, a day or a word are no number)."""
    found: list[str] = []

    def walk(value: object, at: str) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                if key in TOLD and _not_told(inner):
                    found.append(f"{at}.{key}: {inner!r}")
                walk(inner, f"{at}.{key}")
        elif isinstance(value, list):
            for i, inner in enumerate(value):
                walk(inner, f"{at}[{i}]")

    for i, answer in enumerate(answers):
        walk(answer, f"[{i}]")
    return found + bare(world, json.dumps(answers))


NUMBER = re.compile(r"[+-]?\d+")


def _not_told(value: object) -> bool:
    if value is None or isinstance(value, bool | dict):
        return False
    if isinstance(value, str):
        # A token, a day, or a word such as an opening's "count"; never a number written out.
        return NUMBER.fullmatch(value.strip()) is not None
    return True
