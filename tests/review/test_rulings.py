import sqlite3
from datetime import UTC, datetime
from typing import Any

import pytest

from hearth.review.rulings import Action, Covered, RulingStore, Scope
from tests.review.conftest import ALEX

AT = datetime(2026, 2, 1, 9, 0, tzinfo=UTC)
VALID: dict[str, Any] = {
    "member_id": ALEX,
    "scope": Scope.ROW,
    "group": None,
    "action": Action.REJECT,
    "account": None,
    "note": None,
    "rows": {"p2p0000001": None},
    "says": {"p2p0000001": "0f3a9c2e71"},
    "at": AT,
}


@pytest.mark.parametrize(
    ("change", "complaint"),
    [
        ({"group": "p2p"}, "group is named exactly"),
        ({"scope": Scope.GROUP}, "group is named exactly"),
        ({"action": Action.ACCOUNT}, "account is named exactly"),
        ({"account": "Expenses:Gifts"}, "account is named exactly"),
        ({"action": Action.ACCOUNT, "account": "Gifts"}, "not a beancount account"),
        ({"rows": {}, "says": {}}, "at least one row"),
        ({"says": {}}, "what each row says"),
        ({"says": {"p2p0000001": "0f3a9c2e71", "p2p0000002": "5b1d0e8a44"}}, "what each row says"),
        ({"action": Action.ACCEPT}, "proposal is recorded exactly"),
        ({"rows": {"p2p0000001": "Expenses:Gifts"}}, "proposal is recorded exactly"),
        ({"action": Action.ACCEPT, "rows": {"p2p0000001": "gifts"}}, "not a beancount account"),
        ({"at": datetime(2026, 2, 1, 9, 0)}, "timezone-aware"),
    ],
)
def test_a_malformed_ruling_is_refused(
    rulings: RulingStore, connection: sqlite3.Connection, change: dict[str, Any], complaint: str
) -> None:
    with pytest.raises(ValueError, match=complaint):
        rulings.record(**(VALID | change))

    assert connection.execute("SELECT count(*) FROM review_rulings").fetchone()[0] == 0


def test_a_ruling_by_someone_who_is_not_a_member_is_refused(rulings: RulingStore) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        rulings.record(**(VALID | {"member_id": 99}))


def test_the_store_keeps_every_ruling_and_returns_them_oldest_first(
    rulings: RulingStore,
) -> None:
    first = rulings.record(**VALID)
    second = rulings.record(**(VALID | {"action": Action.ACCOUNT, "account": "Expenses:Gifts"}))

    accepted = rulings.record(
        **(VALID | {"action": Action.ACCEPT, "rows": {"p2p0000001": "Expenses:Gifts"}})
    )

    assert list(rulings.covering({"p2p0000001"})) == [
        Covered("p2p0000001", first, None, "0f3a9c2e71"),
        Covered("p2p0000001", second, None, "0f3a9c2e71"),
        Covered("p2p0000001", accepted, "Expenses:Gifts", "0f3a9c2e71"),
    ]
    assert list(rulings.covering({"other00001"})) == []


def test_the_store_records_no_amount(connection: sqlite3.Connection, rulings: RulingStore) -> None:
    columns = {
        row[1]
        for table in ("review_rulings", "review_ruling_rows")
        for row in connection.execute(f"PRAGMA table_info({table})")
    }

    assert not {"amount", "number", "balance"} & columns


def test_rows_are_covered_through_their_former_ids_in_time_in_proportion_to_them(
    connection: sqlite3.Connection, rulings: RulingStore
) -> None:
    """Every recompute reads the rulings on every row of a bank connected again through the
    ids it was sent under before, so that must stay near-linear: 20,000 rows took 2.6 s when
    each former id was looked for in a list of them all, against about 0.08 s now on an Apple
    M4. Sixteen times the rows must take a quarter of the 256 times as long a lookup of every
    id among all of them would, four times what linear time takes: compared on one machine at
    one moment, best of five each, in the time this process spent working rather than the
    time that passed, so other work on a loaded machine does not count, with room either way
    for the noise of a few milliseconds. A ratio stretched all the same is asked again, up to
    three times: noise passes on some asking, while time growing with the square of the rows,
    256 times as long, never does."""
    import time

    count = 40_000
    connection.execute("BEGIN")
    connection.executemany(
        "INSERT INTO review_rulings (id, member_id, scope, action, account, at)"
        " VALUES (?, ?, 'row', 'account', 'Expenses:Zq:Kept', ?)",
        [(n + 1, ALEX, AT.isoformat()) for n in range(count)],
    )
    connection.executemany(
        "INSERT INTO review_ruling_rows (ruling_id, review_id, says) VALUES (?, ?, 's')",
        [(n + 1, f"old{n:06d}") for n in range(count)],
    )
    connection.execute("COMMIT")
    formerly = {f"new{n:06d}": (f"old{n:06d}",) for n in range(count)}

    def took(rows: int) -> float:
        asked = dict(list(formerly.items())[:rows])
        best = float("inf")
        for _ in range(5):
            started = time.process_time()
            found = list(rulings.covering(list(asked), asked))
            best = min(best, time.process_time() - started)
            assert {c.review_id for c in found} == set(asked)
        return best

    ratios = []
    for _ in range(3):
        small, large = took(count // 16), took(count)
        print(f"{count // 16:,} rows: {small:.3f}s; {count:,} rows: {large:.3f}s")
        ratios.append(large / small)
        if large < 64 * small:
            break
    assert min(ratios) < 64, f"{ratios} times as long for sixteen times the rows"
