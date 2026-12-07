"""Rulings on unreviewed rows, kept for good in the app database.

The store is append-only: a ruling is never edited or deleted, and a later ruling supersedes an
earlier one on the same row by being later, and an undo withdraws exactly one ruling by naming
it (`Ruling.withdraws`), so whatever decided before that ruling decides again. Every ruling
names the rows it covers by review id, a group ruling included, so it covers exactly the rows
its author saw and nothing that arrives afterwards. An accept also records, row by row, the
account each row proposed when it was accepted, so it books nothing the import proposes later.
Every ruling records, row by row, what the row said when it was made
(``hearth.review.ids.says``), so it decides nothing about a row its bank has since revised. The
amounts a ruling stores are a split's share of its row (`Part`), and a split's shares always
add up to the row's own amount, and an amount a member gives an entry of the household's own
ledger on an account no bank reports (`Facts`): a bank's amounts are only ever the feed's.
"""

import json
import re
import sqlite3
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import NamedTuple

from hearth import amounts
from hearth.db import storable, transaction
from hearth.members import MemberId
from hearth.names import is_account
from hearth.review.leaves import LeaveStore
from hearth.review.pile import WAITING

# beancount's rule for an account name.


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
    SPLIT = "split"
    """The row belongs across several parts, each an account and its share of the row's
    amount (`Part`), which add up to it exactly: one of them takes whatever the others leave."""
    WORDS = "words"
    """The row's words, its payee, its description and a note, are as the member says
    (`Words`); how it is booked is not changed, so it reviews nothing."""
    FACTS = "facts"
    """An entry of the household's own ledger on accounts no bank feeds has another day,
    amount or account, or is left out of the books (`Facts`); how it is booked is not
    changed. Only ever on an entry (``hearth.review.entries``), never on a bank's row."""
    ENTER = "enter"
    """A member makes an entry by hand on an account kept by hand (``hearth.review.hand``):
    its day, account and amount (`Facts`), where its money went (`Part`), and its words. It
    names the entry it makes by an id of its own, which later rulings change as any entry."""
    COUNT = "count"
    """A member counts what an account kept by hand holds at the end of a day (`Facts`): the
    books are checked against it from then on, and what the books and the count disagree by
    waits in Review (``hearth.review.hand``)."""


BOOKING = frozenset({Action.ACCEPT, Action.ACCOUNT, Action.REJECT, Action.REOPEN, Action.SPLIT})
"""The actions that say how a row is booked; `Action.WORDS` says only what it says."""

WORDS = ("payee", "narration", "note")
"""The words a member may give a row, each a snapshot of that word, or None for the one the
bank or the ledger gave it."""

type Words = Mapping[str, str | None]
"""A row's words as a ruling sets them: each of `WORDS` it names, its text or None."""


@dataclass(frozen=True, slots=True)
class Facts:
    """What a ruling sets an entry's facts to (``hearth.review.entries``): its day, and the
    account and amount of its one balance-sheet posting, each None where it keeps the
    ledger's own; or that it is left out of the books (`removed`). `touches` is every
    balance-sheet account the entry posts to as the ledger has it: what matching reads to
    know an account's history rests on an amendment (`RulingStore.amended_facts`)."""

    day: date | None = None
    account: str | None = None
    number: Decimal | None = None
    removed: bool = False
    touches: tuple[str, ...] = ()

    @property
    def original(self) -> bool:
        """Whether these facts are the ledger's own: what putting an entry back sets."""
        return (self.day, self.account, self.number, self.removed) == (None, None, None, False)


@dataclass(frozen=True, slots=True)
class Part:
    """One part of a split: the account it books to, and its share of the row's amount, in the
    row's own sign, or None for the one part that takes the rest."""

    account: str
    number: Decimal | None
    currency: str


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
    parts: tuple[Part, ...] = ()
    """A split's parts, in order; none for any other ruling."""
    words: Words | None = None
    """The words the ruling sets, or None for a ruling that sets none."""
    damaged: bool = False
    """Whether what the app database holds of the split's parts cannot be read as parts, as a
    number that is no number or an account that is no account's name: the split decides
    nothing (``decision.split``), and nothing of it reaches the books. So too for facts that
    cannot be read as facts."""
    facts: Facts | None = None
    """The facts the ruling sets an entry to, or None for a ruling that sets none."""


WITHDRAWN_ONCE = "review_rulings.withdraws"
"""The column SQLite names when its unique index refuses a second withdrawal of one ruling."""


class Stale(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """A ruling bound to the newest ruling on its rows when they were shown, recorded after
    another was recorded on them since: nothing of it is kept (`RulingStore.record`)."""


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


CURRENCY = re.compile(r"[A-Z][A-Z0-9'._-]{0,22}[A-Z0-9]")
"""beancount's rule for a currency's name."""


def _named(account: str) -> bool:
    """Whether `account` is an account's name a ruling may book to."""
    return is_account(account) and account not in WAITING


def _part(account: object, number: object, currency: object) -> Part | None:
    """A part of a split as the app database holds it, or None when it cannot be one: an
    account that is no account's name, a number that is no finite number, a currency that
    is no currency's name."""
    if not isinstance(account, str) or not _named(account):
        return None
    if not isinstance(currency, str) or CURRENCY.fullmatch(currency) is None:
        return None
    if number is None:
        return Part(account, None, currency)
    if not isinstance(number, str):
        return None
    try:
        found = amount_of(Decimal(number))
    except InvalidOperation:
        return None
    return Part(account, found, currency) if found is not None else None


HELD_ROOTS = ("Assets", "Liabilities")

DAY = re.compile(r"\d{4}-\d{2}-\d{2}")

DIGITS = 12
LARGEST = Decimal(10) ** DIGITS
"""Every amount a member gives, a split's share or an entry's amount, is less than this: a
trillion, far beyond any household's, and well within what every sum hearth makes can carry."""

FINEST = amounts.FINEST
"""The finest an amount a member gives is ever written: a hundred-millionth, as finely as any
currency hearth meets is written."""


def amount_of(number: Decimal) -> Decimal | None:
    """`number` as the books write an amount a member gives: in full, as "1E+1" is ten; None
    for one that is no finite amount below `LARGEST`."""
    # Its order of magnitude, read without any arithmetic, which an amount of a billion
    # digits would overflow.
    if not number.is_finite() or (number != 0 and number.adjusted() >= DIGITS):
        return None
    exponent = number.as_tuple().exponent
    # Written out in full, as "1E+1" is ten: a ledger writes no exponent.
    return number.quantize(Decimal(1)) if isinstance(exponent, int) and exponent > 0 else number


def _facts(row: Mapping[str, object]) -> Facts | None:
    """An entry's facts as the app database holds them, or None when they cannot be facts: a
    day that is no day, an account that is no balance-sheet account's name, an amount that is
    no finite amount, or a flag that is neither."""
    day, account, number, removed = row["day"], row["account"], row["number"], row["removed"]
    found_day = None
    if day is not None:
        # Only as hearth writes a day: an ISO calendar date, never a week or an ordinal.
        if not isinstance(day, str) or not DAY.fullmatch(day):
            return None
        try:
            found_day = date.fromisoformat(day)
        except ValueError:
            return None
    if account is not None and (
        not isinstance(account, str)
        or not _named(account)
        or account.split(":")[0] not in HELD_ROOTS
    ):
        return None
    found_number = None
    if number is not None:
        if not isinstance(number, str):
            return None
        try:
            read = amount_of(Decimal(number))
        except InvalidOperation:
            return None
        # As finely as any currency is written, and no finer: whether it is as fine as its
        # entry's own is read where it is laid (``entries.fits``), and whether it may be zero,
        # as only a count's may, where it is laid too (``entries.fits``, ``hand.made_entry``).
        exponent = read.as_tuple().exponent if read is not None else None
        if read is None or not isinstance(exponent, int) or exponent < FINEST:
            return None
        found_number = read
    if removed not in (0, 1):
        return None
    touched = row["touches"]
    touches = tuple(
        a for a in (touched.split("\n") if isinstance(touched, str) else ()) if _named(a)
    )
    return Facts(found_day, account, found_number, bool(removed), touches)


def check_account(account: str) -> None:
    if not is_account(account):
        raise ValueError(f"{account!r} is not a beancount account name")
    if account in WAITING:
        raise ValueError(f"{account} is where an unruled row waits; name where it belongs")


class RulingStore:
    def __init__(self, connection: sqlite3.Connection) -> None:
        if connection.autocommit is not True:
            raise ValueError("open the connection with hearth.db.connect, in autocommit mode")
        self._db = connection

    @property
    def connection(self) -> sqlite3.Connection:
        """The app database the rulings are kept in, for what an act asks beside them."""
        return self._db

    def leaves(self) -> LeaveStore:
        """The rows left for their other owners, kept beside the rulings and never read by a
        recompute (``hearth.review.leaves``)."""
        return LeaveStore(self._db)

    def ids_of(self, member_id: MemberId) -> list[tuple[int, datetime]]:
        """The id of every ruling `member_id` recorded, newest first, with the moment each was
        recorded: all an act of theirs may name (``hearth.told``)."""
        return [
            (int(row[0]), datetime.fromisoformat(row[1]))
            for row in self._db.execute(
                "SELECT id, at FROM review_rulings WHERE member_id = ? ORDER BY id DESC",
                (member_id,),
            )
        ]

    def at(self, found: int) -> datetime | None:
        """When the ruling `found` was recorded, or None for none: what its token
        binds beside its number (``hearth.told``)."""
        row = self._db.execute("SELECT at FROM review_rulings WHERE id = ?", (found,)).fetchone()
        return None if row is None else datetime.fromisoformat(row[0])

    def newest_of(self, member_id: MemberId) -> int:
        """The id of the newest ruling `member_id` made, or 0 for none."""
        (found,) = self._db.execute(
            "SELECT coalesce(max(id), 0) FROM review_rulings WHERE member_id = ?", (member_id,)
        ).fetchone()
        return int(found)

    def by(self, member_id: MemberId, since: int) -> list[tuple[Ruling, list[str]]]:
        """Every ruling `member_id` recorded after the ruling `since`, oldest first, with the
        rows each names: a sitting's own decisions (``native.review.sitting_screen``)."""
        ids = [
            int(row[0])
            for row in self._db.execute(
                "SELECT id FROM review_rulings WHERE member_id = ? AND id > ? ORDER BY id",
                (member_id, since),
            )
        ]
        return [found for i in ids if (found := self.get(i)) is not None]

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
        parts: Sequence[Part] = (),
        words: Words | None = None,
        shown: tuple[int, Collection[str]] | None = None,
        facts: Facts | None = None,
    ) -> Ruling:
        """Record a ruling covering `rows`: each review id, with the account it was accepted as
        and what it said (`says`), and, for a row hearth booked from a bank, what the bank said
        its category was (`banks`). A split names its `parts`; any ruling on one row may set
        its `words` beside how it books it.

        With `shown`, the newest ruling on the review ids it names when the ruling's rows
        were shown, it is recorded only while that is still the newest, checked inside the
        transaction that records it, so of two saves from one showing only one is kept and the
        other raises `Stale`."""
        if (scope is Scope.GROUP) != (group is not None):
            raise ValueError("a group is named exactly when the ruling is on a group")
        texts = [group, account, note, *rows, *(words or {}).values(), *(p.account for p in parts)]
        texts += [facts.account, *facts.touches] if facts is not None else []
        if not all(storable(t) for t in texts if t is not None):
            raise ValueError("a ruling's text is text UTF-8 can hold")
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
        if (action in (Action.SPLIT, Action.ENTER)) != bool(parts):
            raise ValueError("parts are named exactly when the ruling splits or makes an entry")
        if parts:
            for part in parts:
                check_account(part.account)
            if sum(1 for part in parts if part.number is None) != 1:
                raise ValueError("exactly one part of a split, or of an entry, takes the rest")
            if any(p.number is not None and amount_of(p.number) != p.number for p in parts):
                raise ValueError("a share is a finite amount below a trillion, as written")
        if (action is Action.WORDS) and not words:
            raise ValueError("a ruling on a row's words names at least one of them")
        if words is not None:
            if set(words) - set(WORDS):
                raise ValueError(f"a row's words are {', '.join(WORDS)}")
            if scope is not Scope.ROW or len(rows) != 1:
                raise ValueError("words are set on one row at a time")
        if (action in (Action.FACTS, Action.ENTER, Action.COUNT)) and facts is None:
            raise ValueError("a ruling on an entry's facts names them")
        if action in (Action.ENTER, Action.COUNT):
            assert facts is not None  # noqa: S101 - refused just above
            if None in (facts.day, facts.account, facts.number) or facts.removed:
                raise ValueError(
                    "an entry made by hand, or a count, names its day, account and amount"
                )
            if action is Action.COUNT and (parts or words):
                raise ValueError("a count is of an account, and says nothing else")
            if action is Action.ENTER and not parts:
                raise ValueError("an entry made by hand says where its money went")
        if facts is not None:
            if scope is not Scope.ROW or len(rows) != 1:
                raise ValueError("facts are set on one entry at a time")
            if action not in (
                Action.FACTS,
                Action.ACCOUNT,
                Action.SPLIT,
                Action.REOPEN,
                Action.ENTER,
                Action.COUNT,
            ):
                raise ValueError("facts are set beside a booking, or alone")
            if facts.account is not None:
                check_account(facts.account)
            # A count may be of nothing; an entry's amount never is.
            if facts.number is not None and (
                (facts.number == 0 and action is not Action.COUNT)
                or amount_of(facts.number) != facts.number
            ):
                raise ValueError("an entry's amount is a finite amount below a trillion, not zero")
        try:
            ruling_id = self._insert(
                member_id,
                scope,
                group,
                action,
                account,
                note,
                rows,
                says,
                at,
                banks,
                withdraws,
                parts,
                words,
                shown,
                facts,
            )
        except sqlite3.IntegrityError as error:
            # Two undos of one ruling at once, each having found it not withdrawn yet: the
            # database's unique index lets the first through and refuses the second whole.
            if withdraws is not None and WITHDRAWN_ONCE in str(error):
                raise TakenBack from error
            raise
        return Ruling(ruling_id, member_id, scope, group, action, account, note, at, withdraws)

    def _amended(
        self, ruling_id: int, parts: Sequence[Part], words: Words | None, facts: Facts | None
    ) -> None:
        """Keep what ruling `ruling_id` splits a row into and sets its words and facts to, in
        the transaction that records the ruling, so no recompute reads one without the other."""
        self._db.executemany(
            "INSERT INTO amendment_parts (ruling_id, n, account, number, currency)"
            " VALUES (?, ?, ?, ?, ?)",
            [
                (
                    ruling_id,
                    n,
                    part.account,
                    None if part.number is None else str(part.number),
                    part.currency,
                )
                for n, part in enumerate(parts)
            ],
        )
        self._db.executemany(
            "INSERT INTO amendment_words (ruling_id, field, text) VALUES (?, ?, ?)",
            [(ruling_id, field, text) for field, text in (words or {}).items()],
        )
        if facts is not None:
            self._db.execute(
                "INSERT INTO amendment_facts (ruling_id, day, account, number, removed, touches)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    ruling_id,
                    None if facts.day is None else facts.day.isoformat(),
                    facts.account,
                    None if facts.number is None else str(facts.number),
                    int(facts.removed),
                    "\n".join(facts.touches),
                ),
            )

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
        parts: Sequence[Part],
        words: Words | None,
        shown: tuple[int, Collection[str]] | None,
        facts: Facts | None,
    ) -> int:
        with transaction(self._db):
            if shown is not None and self._newest_on(shown[1]) != shown[0]:
                raise Stale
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
            if ruling_id is not None:
                self._amended(ruling_id, parts, words, facts)
        if ruling_id is None:
            raise RuntimeError("the ruling was not recorded")
        return ruling_id

    def covering(
        self,
        review_ids: Collection[str],
        formerly: Mapping[str, Collection[str]] | None = None,
    ) -> Iterator[Covered]:
        """Every ruling that covers one of `review_ids`, oldest first, row by row.

        `formerly` is each of them with the review ids it was sent under before, by a bank
        since connected again (``booking.succession``): a ruling on one of those covers it,
        as the same transaction's, and is given with its review id now. Each former id is one
        row's alone, as succession is one to one."""
        # A set, so finding the rows a former id is not one of takes time in proportion to them.
        asking = set(review_ids)
        now_of = {
            before: now
            for now in asking
            for before in (formerly or {}).get(now, ())
            if before not in asking
        }
        asked = asking | set(now_of)
        rows = self._db.execute(
            "SELECT r.review_id, r.account, r.says, r.bank, s.id, s.member_id, s.scope,"
            " s.group_name,"
            " s.action, s.account, s.note, s.at, s.withdraws"
            " FROM review_ruling_rows AS r JOIN review_rulings AS s ON s.id = r.ruling_id"
            " WHERE r.review_id IN (SELECT value FROM json_each(?))"
            " ORDER BY s.id, r.review_id",
            (json.dumps(sorted(asked)),),
        ).fetchall()
        parts, words, damaged, facts = self._amendments({row[4] for row in rows})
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
                now_of.get(review_id, review_id),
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
                parts.get(ruling_id, ()),
                words.get(ruling_id),
                ruling_id in damaged,
                facts.get(ruling_id),
            )

    def _amendments(
        self, ruling_ids: Collection[int]
    ) -> tuple[dict[int, tuple[Part, ...]], dict[int, Words], set[int], dict[int, Facts]]:
        """The parts, words and facts each of `ruling_ids` recorded, for those that recorded
        any, and the rulings whose parts or facts cannot be read as such (`Covered.damaged`):
        whatever the database holds, reading it never fails, and nothing unreadable is ever
        laid."""
        chosen = json.dumps(sorted(ruling_ids))
        parts: dict[int, list[Part]] = {}
        damaged: set[int] = set()
        for row in self._db.execute(
            "SELECT ruling_id, account, number, currency FROM amendment_parts"
            " WHERE ruling_id IN (SELECT value FROM json_each(?)) ORDER BY ruling_id, n",
            (chosen,),
        ):
            part = _part(row["account"], row["number"], row["currency"])
            if part is None:
                damaged.add(row["ruling_id"])
                continue
            parts.setdefault(row["ruling_id"], []).append(part)
        words: dict[int, dict[str, str | None]] = {}
        for row in self._db.execute(
            "SELECT ruling_id, field, text FROM amendment_words"
            " WHERE ruling_id IN (SELECT value FROM json_each(?))",
            (chosen,),
        ):
            words.setdefault(row["ruling_id"], {})[row["field"]] = row["text"]
        facts: dict[int, Facts] = {}
        for row in self._db.execute(
            "SELECT ruling_id, day, account, number, removed, touches FROM amendment_facts"
            " WHERE ruling_id IN (SELECT value FROM json_each(?))",
            (chosen,),
        ):
            found = _facts(row)
            if found is None:
                damaged.add(row["ruling_id"])
            else:
                facts[row["ruling_id"]] = found
        return (
            {k: tuple(v) for k, v in parts.items() if k not in damaged},
            dict(words),
            damaged,
            {k: v for k, v in facts.items() if k not in damaged},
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

    def _newest_on(self, review_ids: Collection[str]) -> int:
        """The newest ruling recorded on any of `review_ids`, or 0 for none."""
        row = self._db.execute(
            "SELECT coalesce(max(ruling_id), 0) FROM review_ruling_rows"
            " WHERE review_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(set(review_ids))),),
        ).fetchone()
        return int(row[0])

    def words(self, ruling_id: int) -> Words | None:
        """The words ruling `ruling_id` set, or None for a ruling that set none."""
        return self._amendments([ruling_id])[1].get(ruling_id)

    def facts(self, ruling_id: int) -> Facts | None:
        """The facts ruling `ruling_id` set, or None for a ruling that set none."""
        return self._amendments([ruling_id])[3].get(ruling_id)

    def _readable(self, account: object) -> bool:
        return isinstance(account, str) and _named(account)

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
            " UNION SELECT account FROM amendment_parts"
        )
        # Whatever the database holds, only an account's name is ever opened in the books.
        return {row["account"] for row in rows if self._readable(row["account"])}

    def ruled_onto(self) -> dict[str, set[str]]:
        """Every account a ruling has moved a row onto, with the review ids of the rows it
        moved, whether or not the ruling still decides them: how a later connection of that
        account finds what members said went into it."""
        rows = self._db.execute(
            "SELECT s.account, r.review_id FROM review_ruling_rows AS r"
            " JOIN review_rulings AS s ON s.id = r.ruling_id"
            " WHERE s.action = ? AND s.account IS NOT NULL"
            " UNION SELECT p.account, r.review_id FROM amendment_parts AS p"
            " JOIN review_ruling_rows AS r ON r.ruling_id = p.ruling_id",
            (Action.ACCOUNT,),
        )
        found: dict[str, set[str]] = {}
        for row in rows:
            if self._readable(row["account"]):
                found.setdefault(row["account"], set()).add(row["review_id"])
        return found

    def made(self) -> list[Covered]:
        """Every entry made by hand and every count on record, oldest first, with every undo
        that takes one back (``hearth.review.hand``): what each says is read as any ruling's,
        so nothing the app database holds is ever taken as it is."""
        rows = self._db.execute(
            "SELECT DISTINCT r.review_id FROM review_ruling_rows AS r"
            " JOIN review_rulings AS s ON s.id = r.ruling_id WHERE s.action IN (?, ?)",
            (Action.ENTER, Action.COUNT),
        ).fetchall()
        ids = [row["review_id"] for row in rows]
        return [
            c
            for c in self.covering(ids)
            if c.ruling.action in (Action.ENTER, Action.COUNT) or c.ruling.withdraws is not None
        ]

    def amended_facts(self) -> set[str]:
        """Every balance-sheet account the standing change of an entry's facts touches, as the
        ledger has the entry or as the change moves it: an account whose history rests on one
        is never matched to a connection, which would hold the bank's rows beside it
        (``hearth.matching``).

        On each entry, the latest ruling that sets its facts and that its author has not taken
        back stands. One that puts the facts back as the ledger has them, as putting an entry
        back does, rests nothing on any account, so once every change of facts on an account
        is taken back or put back, its entries are the ledger's again and it may be matched:
        a later undo of that putting back that changed its facts again would then be set aside
        at the recompute, on an account its bank reports (``review.entries.KEPT``)."""
        rows = self._db.execute(
            "SELECT r.review_id, s.id, s.member_id, f.day, f.account, f.number, f.removed,"
            " f.touches FROM amendment_facts AS f JOIN review_rulings AS s ON s.id = f.ruling_id"
            " JOIN review_ruling_rows AS r ON r.ruling_id = s.id ORDER BY s.id"
        ).fetchall()
        taken_back = {
            (row["withdraws"], row["member_id"])
            for row in self._db.execute(
                "SELECT withdraws, member_id FROM review_rulings WHERE withdraws IS NOT NULL"
            )
        }
        standing: dict[str, Mapping[str, object]] = {}
        for row in rows:
            if (row["id"], row["member_id"]) not in taken_back:
                standing[row["review_id"]] = row
        found: set[str] = set()
        for row in standing.values():
            facts = _facts(row)
            if facts is not None and facts.original:
                continue
            touched = row["touches"]
            named = [row["account"], *(touched.split("\n") if isinstance(touched, str) else ())]
            found |= {a for a in named if self._readable(a)}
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
            "SELECT at FROM review_rulings WHERE member_id = ?"
            " AND action NOT IN (?, ?, ?, ?, ?) "
            "ORDER BY id DESC LIMIT 1",
            (member_id, Action.REOPEN, Action.WORDS, Action.FACTS, Action.ENTER, Action.COUNT),
        ).fetchone()
        return None if row is None else datetime.fromisoformat(row["at"])
