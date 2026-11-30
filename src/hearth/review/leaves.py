"""Rows a reviewer left for the other owners of their joint account, kept in the app database.

A leave decides nothing (docs/review.md, "Leaving a row for the other owner"): it is kept apart
from the rulings, which every recompute reads, and no recompute, proposal, export or books file
ever reads it. Only the review desk does (``ReviewDesk.left``), to tell a row's reviewers who
left it, when, for whom, and the leave's own note, which is never the row's note.

The store is append-only, as the rulings are: a leave is never edited or deleted, and an undo is
a leave of its own that withdraws exactly one (`Leave.withdraws`), once. Each leave records the
newest ruling on record when it was made (`Leave.after`), so whether a decision came after it
is known exactly, never by comparing two clocks' moments.
"""

import json
import sqlite3
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import datetime

from hearth.db import storable, transaction
from hearth.members import MemberId

LONGEST_NOTE = 1000
"""The most characters a leave's note may hold, as a row's note may."""


@dataclass(frozen=True, slots=True)
class Leave:
    id: int
    member_id: MemberId
    review_id: str
    says: str | None
    """What the row said when it was left (``hearth.review.ids.says``); None for an undo."""
    after: int
    """The newest ruling on record, of any kind, when it was made (``RulingStore.newest``)."""
    at: datetime
    note: str | None = None
    """The leave's own note, for the row's reviewers alone; None for none."""
    withdraws: int | None = None
    """The leave this one withdraws, for an undo; None for a leave."""


class TakenBack(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """The leave an undo would withdraw has been withdrawn already."""


class LeaveStore:
    def __init__(self, connection: sqlite3.Connection) -> None:
        if connection.autocommit is not True:
            raise ValueError("open the connection with hearth.db.connect, in autocommit mode")
        self._db = connection

    def record(
        self,
        *,
        member_id: MemberId,
        review_id: str,
        says: str,
        note: str | None,
        at: datetime,
    ) -> Leave:
        """Leave one row, as it said when it was shown, with an optional note of its own. The
        newest ruling is read inside the transaction that records it, so a ruling recorded at
        the same moment is either before it or after it, never both."""
        if note is not None and (not note.strip() or len(note) > LONGEST_NOTE):
            raise ValueError("a leave's note holds 1 to 1000 characters")
        if not storable(review_id) or not storable(says) or (note and not storable(note)):
            raise ValueError("text no file can hold")
        with transaction(self._db):
            (after,) = self._db.execute(
                "SELECT coalesce(max(id), 0) FROM review_rulings"
            ).fetchone()
            leave_id = self._db.execute(
                "INSERT INTO review_leaves (member_id, review_id, says, after, at)"
                " VALUES (?, ?, ?, ?, ?)",
                (member_id, review_id, says, after, at.isoformat()),
            ).lastrowid
            if note is not None:
                self._db.execute(
                    "INSERT INTO review_leave_notes (leave_id, text) VALUES (?, ?)",
                    (leave_id, note),
                )
        assert leave_id is not None  # noqa: S101 - an insert always gives a row id
        return Leave(leave_id, member_id, review_id, says, int(after), at, note)

    def withdraw(self, leave: Leave, *, member_id: MemberId, at: datetime) -> Leave:
        """Take one leave back: it tells nobody anything from then on. A leave is taken back
        once (`TakenBack` for a second time)."""
        try:
            with transaction(self._db):
                (after,) = self._db.execute(
                    "SELECT coalesce(max(id), 0) FROM review_rulings"
                ).fetchone()
                leave_id = self._db.execute(
                    "INSERT INTO review_leaves"
                    " (member_id, review_id, says, after, at, withdraws)"
                    " VALUES (?, ?, NULL, ?, ?, ?)",
                    (member_id, leave.review_id, after, at.isoformat(), leave.id),
                ).lastrowid
        except sqlite3.IntegrityError:
            raise TakenBack from None
        assert leave_id is not None  # noqa: S101 - an insert always gives a row id
        return Leave(leave_id, member_id, leave.review_id, None, int(after), at, withdraws=leave.id)

    def on(self, review_ids: Collection[str]) -> list[Leave]:
        """Every leave and undo of one recorded on `review_ids`, oldest first."""
        return list(
            self._read("WHERE l.review_id IN (SELECT value FROM json_each(?))", _ids(review_ids))
        )

    def get(self, leave_id: int) -> Leave | None:
        return next(iter(self._read("WHERE l.id = ?", leave_id)), None)

    def by(self, member_id: MemberId, since: int) -> list[Leave]:
        """Every leave and undo `member_id` recorded after the leave `since`, oldest first."""
        return list(self._read("WHERE l.member_id = ? AND l.id > ?", member_id, since))

    def ids_of(self, member_id: MemberId) -> list[tuple[int, datetime]]:
        """The id of every leave and undo `member_id` recorded, newest first, with the moment
        each was recorded: all an act of theirs may name (``hearth.told``)."""
        return [
            (int(row[0]), datetime.fromisoformat(row[1]))
            for row in self._db.execute(
                "SELECT id, at FROM review_leaves WHERE member_id = ? ORDER BY id DESC",
                (member_id,),
            )
        ]

    def at(self, found: int) -> datetime | None:
        """When the leave `found` was recorded, or None for none: what its token
        binds beside its number (``hearth.told``)."""
        row = self._db.execute("SELECT at FROM review_leaves WHERE id = ?", (found,)).fetchone()
        return None if row is None else datetime.fromisoformat(row[0])

    def newest_of(self, member_id: MemberId) -> int:
        """The id of the newest leave or undo `member_id` recorded, or 0 for none."""
        (found,) = self._db.execute(
            "SELECT coalesce(max(id), 0) FROM review_leaves WHERE member_id = ?", (member_id,)
        ).fetchone()
        return int(found)

    def newest(self) -> int:
        """The id of the newest leave anyone recorded, or 0 for none."""
        (found,) = self._db.execute("SELECT coalesce(max(id), 0) FROM review_leaves").fetchone()
        return int(found)

    def withdrawn(self) -> set[int]:
        return {
            int(row[0])
            for row in self._db.execute(
                "SELECT withdraws FROM review_leaves WHERE withdraws IS NOT NULL"
            )
        }

    def _read(self, where: str, *given: object) -> Iterator[Leave]:
        for row in self._db.execute(
            "SELECT l.id, l.member_id, l.review_id, l.says, l.after, l.at, l.withdraws, n.text"  # noqa: S608 - `where` is one of this module's own literals
            " FROM review_leaves AS l LEFT JOIN review_leave_notes AS n ON n.leave_id = l.id "
            + where
            + " ORDER BY l.id",
            given,
        ):
            yield Leave(
                int(row[0]),
                MemberId(row[1]),
                str(row[2]),
                row[3],
                int(row[4]),
                datetime.fromisoformat(row[5]),
                row[7],
                row[6],
            )


def _ids(review_ids: Collection[str]) -> str:
    return json.dumps(sorted(set(review_ids)))
