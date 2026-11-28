"""Rulings on unreviewed rows, kept for good in the app database.

The store is append-only: a ruling is never edited or deleted, and a later ruling supersedes an
earlier one on the same row by being later, and an undo withdraws exactly one ruling by naming
it (`Ruling.withdraws`), so whatever decided before that ruling decides again. Every ruling
names the rows it covers by review id, a group ruling included, so it covers exactly the rows
its author saw and nothing that arrives afterwards. An accept also records, row by row, the
account each row proposed when it was accepted, so it books nothing the import proposes later.
Every ruling records, row by row, what the row said when it was made
(``hearth.review.ids.says``), so it decides nothing about a row its bank has since revised. No
amount is stored: the ledger is the only place money is recorded.
"""

import json
import re
import sqlite3
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import NamedTuple

from hearth.db import transaction
from hearth.members import MemberId
from hearth.review.pile import WAITING

# beancount's rule for an account name.
ACCOUNT = re.compile(r"(Assets|Liabilities|Equity|Income|Expenses)(:[A-Z0-9][A-Za-z0-9-]*)+")


class Action(StrEnum):
    ACCEPT = "accept"
    """The account the import proposed is right, while it still proposes it."""
    ACCOUNT = "account"
    """The row belongs against an account the member names."""
    REJECT = "reject"
    """The row is not a transaction; book nothing."""
    REOPEN = "reopen"
    """Take a decision back. Recorded since as a withdrawal of exactly one ruling (`withdraws`),
    after which whatever decided before it decides again; one on record from before that leaves
    its rows unreviewed, as if nobody had ruled."""


class Scope(StrEnum):
    ROW = "row"
    GROUP = "group"


@dataclass(frozen=True, slots=True)
class Ruling:
    id: int
    member_id: MemberId
    scope: Scope
    group: str | None
    action: Action
    account: str | None
    note: str | None
    at: datetime
    withdraws: int | None = None
    """The ruling this one withdraws, for an undo (`RulingStore.withdraw`); None for every
    other ruling."""


class Covered(NamedTuple):
    """One row a ruling covers, as the ruling recorded it."""

    review_id: str
    ruling: Ruling
    accepted: str | None
    """The account the row proposed when it was accepted, for an accept."""
    says: str | None
    """What the row said when the ruling was made; None for a ruling recorded before that
    was kept."""
    bank: str | None = None
    """What the bank said the row's category was when the ruling was made, for a row hearth
    booked from a bank (`PileItem.bank`); None for any other row, or a ruling recorded before
    that was kept."""


WITHDRAWN_ONCE = "review_rulings.withdraws"
"""The column SQLite names when its unique index refuses a second withdrawal of one ruling."""


class TakenBack(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """The ruling an undo would withdraw has been withdrawn already, by an undo recorded since
    it was asked whether it had been: a ruling is withdrawn once at most."""


def standing(covering: Iterable[Covered]) -> tuple[list[Covered], list[Covered]]:
    """`covering`, the rulings on one row oldest first, split into those that still stand and
    the withdrawals among them: a withdrawal (`Ruling.withdraws`) takes exactly the ruling it
    names out, and decides nothing itself, so whatever decided before that ruling decides
    again."""
    found = list(covering)
    withdrawals = [c for c in found if c.ruling.withdraws is not None]
    withdrawn = {c.ruling.withdraws for c in withdrawals}
    kept = [c for c in found if c.ruling.withdraws is None and c.ruling.id not in withdrawn]
    return kept, withdrawals


def check_account(account: str) -> None:
    if not ACCOUNT.fullmatch(account):
        raise ValueError(f"{account!r} is not a beancount account name")
    if account in WAITING:
        raise ValueError(f"{account} is where an unruled row waits; name where it belongs")


class RulingStore:
    def __init__(self, connection: sqlite3.Connection) -> None:
        if connection.autocommit is not True:
            raise ValueError("open the connection with hearth.db.connect, in autocommit mode")
        self._db = connection

    def record(
        self,
        *,
        member_id: MemberId,
        scope: Scope,
        group: str | None,
        action: Action,
        account: str | None,
        note: str | None,
        rows: Mapping[str, str | None],
        says: Mapping[str, str],
        at: datetime,
        banks: Mapping[str, str | None] | None = None,
        withdraws: int | None = None,
    ) -> Ruling:
        """Record a ruling covering `rows`: each review id, with the account it was accepted as
        and what it said (`says`), and, for a row hearth booked from a bank, what the bank said
        its category was (`banks`)."""
        if (scope is Scope.GROUP) != (group is not None):
            raise ValueError("a group is named exactly when the ruling is on a group")
        if (action is Action.ACCOUNT) != (account is not None):
            raise ValueError("an account is named exactly when the ruling books against one")
        if account is not None:
            check_account(account)
        if not rows:
            raise ValueError("a ruling must cover at least one row")
        if set(says) != set(rows):
            raise ValueError("what each row says is recorded for exactly the rows ruled on")
        for accepted in rows.values():
            if (action is Action.ACCEPT) != (accepted is not None):
                raise ValueError("a row's proposal is recorded exactly when the ruling accepts")
            if accepted is not None:
                check_account(accepted)
        if at.utcoffset() is None:
            raise ValueError("a ruling's time must be timezone-aware")
        if withdraws is not None and action is not Action.REOPEN:
            raise ValueError("only a ruling that takes a decision back withdraws one")
        try:
            ruling_id = self._insert(
                member_id, scope, group, action, account, note, rows, says, at, banks, withdraws
            )
        except sqlite3.IntegrityError as error:
            # Two undos of one ruling at once, each having found it not withdrawn yet: the
            # database's unique index lets the first through and refuses the second whole.
            if withdraws is not None and WITHDRAWN_ONCE in str(error):
                raise TakenBack from error
            raise
        return Ruling(ruling_id, member_id, scope, group, action, account, note, at, withdraws)

    def _insert(
        self,
        member_id: MemberId,
        scope: Scope,
        group: str | None,
        action: Action,
        account: str | None,
        note: str | None,
        rows: Mapping[str, str | None],
        says: Mapping[str, str],
        at: datetime,
        banks: Mapping[str, str | None] | None,
        withdraws: int | None,
    ) -> int:
        with transaction(self._db):
            ruling_id = self._db.execute(
                "INSERT INTO review_rulings"
                " (member_id, scope, group_name, action, account, note, at, withdraws)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (member_id, scope, group, action, account, note, at.isoformat(), withdraws),
            ).lastrowid
            self._db.executemany(
                "INSERT INTO review_ruling_rows (ruling_id, review_id, account, says, bank)"
                " VALUES (?, ?, ?, ?, ?)",
                [
                    (
                        ruling_id,
                        review_id,
                        rows[review_id],
                        says[review_id],
                        (banks or {}).get(review_id),
                    )
                    for review_id in sorted(rows)
                ],
            )
        if ruling_id is None:
            raise RuntimeError("the ruling was not recorded")
        return ruling_id

    def covering(self, review_ids: Collection[str]) -> Iterator[Covered]:
        """Every ruling that covers one of `review_ids`, oldest first, row by row."""
        rows = self._db.execute(
            "SELECT r.review_id, r.account, r.says, r.bank, s.id, s.member_id, s.scope,"
            " s.group_name,"
            " s.action, s.account, s.note, s.at, s.withdraws"
            " FROM review_ruling_rows AS r JOIN review_rulings AS s ON s.id = r.ruling_id"
            " WHERE r.review_id IN (SELECT value FROM json_each(?))"
            " ORDER BY s.id, r.review_id",
            (json.dumps(sorted(set(review_ids))),),
        )
        for (
            review_id,
            accepted,
            said,
            bank,
            ruling_id,
            member,
            scope,
            group,
            action,
            account,
            note,
            at,
            withdraws,
        ) in rows:
            yield Covered(
                review_id,
                Ruling(
                    ruling_id,
                    MemberId(member),
                    Scope(scope),
                    group,
                    Action(action),
                    account,
                    note,
                    datetime.fromisoformat(at),
                    withdraws,
                ),
                accepted,
                said,
                bank,
            )

    def get(self, ruling_id: int) -> tuple[Ruling, list[str]] | None:
        """A ruling and the review ids it covers, or `None` when there is no such ruling."""
        found = self._db.execute(
            "SELECT id, member_id, scope, group_name, action, account, note, at, withdraws"
            " FROM review_rulings WHERE id = ?",
            (ruling_id,),
        ).fetchone()
        if found is None:
            return None
        rows = self._db.execute(
            "SELECT review_id FROM review_ruling_rows WHERE ruling_id = ? ORDER BY review_id",
            (ruling_id,),
        )
        ruling_id, member, scope, group, action, account, note, at, withdraws = found
        ruling = Ruling(
            ruling_id,
            MemberId(member),
            Scope(scope),
            group,
            Action(action),
            account,
            note,
            datetime.fromisoformat(at),
            withdraws,
        )
        return ruling, [row["review_id"] for row in rows]

    def withdrawn(self, ruling_id: int) -> bool:
        """Whether an undo has withdrawn the ruling `ruling_id` already."""
        row = self._db.execute(
            "SELECT 1 FROM review_rulings WHERE withdraws = ?", (ruling_id,)
        ).fetchone()
        return row is not None

    def accounts(self) -> set[str]:
        """Every account a ruling has booked a row against, an accept's included, whether or
        not it still decides one."""
        rows = self._db.execute(
            "SELECT account FROM review_rulings WHERE account IS NOT NULL"
            " UNION SELECT account FROM review_ruling_rows WHERE account IS NOT NULL"
        )
        return {row["account"] for row in rows}

    def ruled_onto(self) -> dict[str, set[str]]:
        """Every account a ruling has moved a row onto, with the review ids of the rows it
        moved, whether or not the ruling still decides them: how a later connection of that
        account finds what members said went into it."""
        rows = self._db.execute(
            "SELECT s.account, r.review_id FROM review_ruling_rows AS r"
            " JOIN review_rulings AS s ON s.id = r.ruling_id"
            " WHERE s.action = ? AND s.account IS NOT NULL",
            (Action.ACCOUNT,),
        )
        found: dict[str, set[str]] = {}
        for row in rows:
            found.setdefault(row["account"], set()).add(row["review_id"])
        return found

    def formerly(self) -> dict[str, tuple[str, ...]]:
        """Each ledger account a connected account was moved onto when hearth began carrying
        it on from the base, with every account its rows were booked on before
        (``hearth.matching``, `carry_over`): a ruling made on one of them is bound to what the
        row said there, and still decides the same row of the same bank account."""
        rows = self._db.execute("SELECT before, after FROM carried_over ORDER BY id")
        direct: dict[str, set[str]] = {}
        for row in rows:
            direct.setdefault(row["after"], set()).add(row["before"])
        # A name moved onto one that was itself moved before: a ruling made under either still
        # names its own rows, each one transaction by its review id, so every name a row was
        # booked under before counts, however long the chain.
        found: dict[str, tuple[str, ...]] = {}
        for after in direct:
            seen: set[str] = set()
            waiting = list(direct[after])
            while waiting:
                name = waiting.pop()
                if name in seen or name == after:
                    continue
                seen.add(name)
                waiting += direct.get(name, ())
            found[after] = tuple(sorted(seen))
        return found

    def carry_over(self, before: str, after: str, *, at: datetime) -> None:
        """Record that the rows booked on `before` are booked on `after` from now on, the base's
        account hearth carries the same bank account on as (`formerly`). A name moved before
        may be moved again, once a newly filed account has taken it: a ruling is bound to its
        row by review id, one Plaid transaction's, so the rows of two accounts that once shared
        a name are never confused."""
        self._db.execute(
            "INSERT INTO carried_over (before, after, at) VALUES (?, ?, ?)",
            (before, after, at.isoformat()),
        )

    def newest(self) -> int:
        """The id of the newest ruling anyone has made, of any kind, or 0 if none: ids only
        grow, so a ruling made after this call has a greater one."""
        row = self._db.execute("SELECT coalesce(max(id), 0) AS id FROM review_rulings").fetchone()
        return int(row["id"])

    def latest_by(self, member_id: MemberId) -> datetime | None:
        """When `member_id` last ruled, or `None` if they never have; taking a
        decision back is not reviewing."""
        row = self._db.execute(
            "SELECT at FROM review_rulings WHERE member_id = ? AND action != ? "
            "ORDER BY id DESC LIMIT 1",
            (member_id, Action.REOPEN),
        ).fetchone()
        return None if row is None else datetime.fromisoformat(row["at"])
