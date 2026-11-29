"""Whether a change to one entry keeps every balance check the books hold.

Every check in the books passes before anything a member decided is laid (`books.compute`
refuses books that fail one), and a check is a sum: what the postings dated before it on its
account, and the accounts under it, add up to. So a change to an entry keeps every check
exactly when what it adds and takes away, posting by posting, adds up to nothing before each
check on every account it touches, whatever else has changed: changes to different entries
add up, and each is proved on its own (`Checks.keeps`). That holds for every account, a
category's as much as a bank account's, and for a check on an account above the one posted
to, which covers it.

Proving one change reads only the checks on the accounts it touches and their parents, so a
recompute proves every change in time in proportion to them, never laying the books out again
for each.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal

from beancount.core.amount import Amount
from beancount.core.data import Balance, Directive, Transaction

COUNTED_BY, COUNTED = "balance", "count"
"""What a check a count derived carries (``review.hand.BASIS``, ``review.hand.COUNT``)."""


def _parents(account: str) -> list[str]:
    """`account` and every account above it, as a check on any of them covers it."""
    parts = account.split(":")
    return [":".join(parts[:n]) for n in range(len(parts), 0, -1)]


class Checks:
    """The balance checks of one set of books, by account and currency, each list of days in
    order."""

    def __init__(self, entries: Iterable[Directive], *, counts: bool = False) -> None:
        found: defaultdict[tuple[str, str], list[date]] = defaultdict(list)
        for entry in entries:
            # A count's check is derived after every other decision but those on its own
            # difference, so it holds by construction whatever changes before it
            # (``review.hand``); only a decision on a difference is proved against it.
            if not counts and (entry.meta or {}).get(COUNTED_BY) == COUNTED:
                continue
            if isinstance(entry, Balance) and isinstance(entry.amount, Amount):
                found[entry.account, str(entry.amount.currency)].append(entry.date)
        self._days = {key: sorted(days) for key, days in found.items()}
        self._accounts = {account for account, _ in self._days}

    def keeps(self, before: Transaction | None, after: Transaction | None) -> bool:
        """Whether the books keep every check with `after` in place of `before`, either of
        them None for an entry added or left out: exactly when the change adds up to nothing
        before each check on every account it touches, and the accounts above them."""
        found = self.moves(before, after)
        return found is not None and not any(found.values())

    def moves(self, before: Transaction | None, after: Transaction | None) -> Moves | None:
        """What a change moves each check it meets by, every check on an account it touches
        or one above it named, those it moves by nothing among them; None for a change with a
        posting that is no amount."""
        moved: defaultdict[tuple[str, str], list[tuple[date, Decimal]]] = defaultdict(list)
        for entry, sign in ((before, -1), (after, 1)):
            if entry is None:
                continue
            for posting in entry.postings:
                units = posting.units
                if not isinstance(units, Amount) or not isinstance(units.number, Decimal):
                    return None
                moved[posting.account, str(units.currency)].append(
                    (entry.date, sign * units.number)
                )
        totals: defaultdict[tuple[str, str, date], Decimal] = defaultdict(Decimal)
        for (account, currency), changes in moved.items():
            for parent in _parents(account):
                if parent not in self._accounts:
                    continue
                days = self._days.get((parent, currency), [])
                for day, number in changes:
                    # Every check dated after the posting sees it; one on its own day does not.
                    for checked in days[bisect_right(days, day) :]:
                        totals[parent, currency, checked] += number
        return dict(totals)


type Moves = dict[tuple[str, str, date], Decimal]
"""What a change moves each check it meets by, by account, currency and day."""


def standing[K](
    checks: Checks,
    acts: Sequence[tuple[K, Sequence[tuple[Transaction | None, Transaction | None]]]],
) -> set[K]:
    """Which of `acts` stand, each everything one act recorded, a group decision's rows or one
    entry's change.

    Acts are proved apart unless they meet a check on one account, or on one above both:
    they fall into groups by the checked accounts they touch, and nothing in one group ever
    changes what stands in another, so whether a member's decisions stand never rests on
    another member's on accounts they share no check with. In each group, every act stands
    when together they keep every check, as decisions that stood before they were proved
    and keep the checks only together do; otherwise each act stands that keeps every check
    on its own, which is every act that keeps them with those kept, as those always add up
    to nothing: the order acts are given in never matters. An act with a posting that is no
    amount never stands."""
    moved: dict[K, Moves | None] = {}
    for key, changes in acts:
        total: Moves = {}
        for before, after in changes:
            moves = checks.moves(before, after)
            if moves is None:
                total = {}
                moved[key] = None
                break
            for check, number in moves.items():
                total[check] = total.get(check, Decimal(0)) + number
        else:
            moved[key] = total
    # Acts that meet a check on one account are in one group (union by checked account).
    parent: dict[object, object] = {}

    def root(node: object) -> object:
        while parent.setdefault(node, node) != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for key, found_moves in moved.items():
        for account, currency, _ in found_moves or {}:
            parent[root(("check", account, currency))] = root(("act", key))
        root(("act", key))
    groups: defaultdict[object, list[K]] = defaultdict(list)
    for key, _ in acts:
        groups[root(("act", key))].append(key)
    kept: set[K] = set()
    for members in groups.values():
        whole = all(moved[key] is not None for key in members)
        together: dict[tuple[str, str, date], Decimal] = {}
        for key in members:
            for check, number in (moved[key] or {}).items():
                together[check] = together.get(check, Decimal(0)) + number
        if whole and not any(together.values()):
            kept.update(members)
            continue
        running: dict[tuple[str, str, date], Decimal] = {}
        for key in members:
            found = moved[key]
            if found is None:
                continue
            total = found
            trial = dict(running)
            for check, number in total.items():
                trial[check] = trial.get(check, Decimal(0)) + number
            if not any(trial.values()):
                running = trial
                kept.add(key)
    return kept
