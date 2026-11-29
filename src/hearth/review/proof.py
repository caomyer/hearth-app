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
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from beancount.core.amount import Amount
from beancount.core.data import Balance, Directive, Transaction


def _parents(account: str) -> list[str]:
    """`account` and every account above it, as a check on any of them covers it."""
    parts = account.split(":")
    return [":".join(parts[:n]) for n in range(len(parts), 0, -1)]


class Checks:
    """The balance checks of one set of books, by account and currency, each list of days in
    order."""

    def __init__(self, entries: Iterable[Directive]) -> None:
        found: defaultdict[tuple[str, str], list[date]] = defaultdict(list)
        for entry in entries:
            if isinstance(entry, Balance) and isinstance(entry.amount, Amount):
                found[entry.account, str(entry.amount.currency)].append(entry.date)
        self._days = {key: sorted(days) for key, days in found.items()}
        self._accounts = {account for account, _ in self._days}

    def keeps(self, before: Transaction | None, after: Transaction | None) -> bool:
        """Whether the books keep every check with `after` in place of `before`, either of
        them None for an entry added or left out: exactly when the change adds up to nothing
        before each check on every account it touches, and the accounts above them."""
        moved: defaultdict[tuple[str, str], list[tuple[date, Decimal]]] = defaultdict(list)
        for entry, sign in ((before, -1), (after, 1)):
            if entry is None:
                continue
            for posting in entry.postings:
                units = posting.units
                if not isinstance(units, Amount) or not isinstance(units.number, Decimal):
                    return False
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
        return all(total == 0 for total in totals.values())
