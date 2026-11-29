"""Entries a member makes by hand, and counts of what an account kept by hand holds
(``docs/editing.md``, "Entries made by hand, and accounts kept by hand").

An account is **kept by hand** when no bank reports its balance: an account a member named,
which hearth does not see, or an account of the household's own ledger no connection feeds
or is matched to, holding no security. Its owners may make entries on it, each a ruling
(``Action.ENTER``) that names the entry it makes by an id of its own; the entry is laid in
the books on every recompute with ``source: "hand:<id>"``, which names no connection, and is
changed afterwards as any entry of the household's own ledger is (``hearth.review.entries``).

They may also count it (``Action.COUNT``): what it holds at the end of a day. On an account a
member named, the first count anchors it, an opening against ``Equity:Opening-Balances`` that
makes the books hold what was counted, claiming nothing about any earlier day; every later
count, and every count on an account the ledger holds, is asserted after a difference, one
entry dated the count's day for what the count and the books disagree by, flagged against
``Equity:Count-Difference`` and in Review. Each is derived afresh on every recompute from the
counts and the books, so a difference shrinks or vanishes once the entry a member forgot is
made, and every check a count makes passes by construction: no count fails a recompute.

A count on an account the ledger checks goes after its last check there, as a difference dated
earlier would move every check after it, which the ledger fixes. One on record dated earlier
decides nothing.

Whose each entry and count is, is the access policy's to say, through ``hearth.disclosure``;
this module knows nothing of it.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from beancount.core.amount import Amount
from beancount.core.data import (
    EMPTY_SET,
    Balance,
    Directive,
    Open,
    Posting,
    Transaction,
    new_metadata,
)

from hearth.review.decision import split, written
from hearth.review.entries import (
    CATEGORIES,
    ENTRY_ID,
    ENTRY_KIND,
    HELD,
    Kind,
    MayAmend,
    Opens,
    OwnersOf,
    standing,
)
from hearth.review.ids import count_review_id
from hearth.review.proof import Checks
from hearth.review.rulings import Action, Covered

ORIGIN = "<hearth>"
SOURCE = "hand:"
"""What an entry made by hand says it came from: its id after this, and no connection's."""

OPENING = "Equity:Opening-Balances"
DIFFERENCE = "Equity:Count-Difference"
COUNTED = "Where your count and the books disagree"
"""The group in Review every difference between a count and the books waits in."""

BASIS = "balance"
"""The metadata a count's opening, difference and check carry, which keeps them out of
history, as a bank's opening and its balance are (``opening.anchors``)."""
COUNT = "count"
COUNT_DIFFERENCE = "count-difference"


def _root(account: str) -> str:
    return account.split(":")[0]


@dataclass(frozen=True, slots=True)
class Made:
    """The entries made by hand and the counts that stand, each as the ruling that made it."""

    entries: Sequence[Covered] = ()
    counts: Sequence[Covered] = ()
    reasons: Mapping[str, str] = field(default_factory=dict)
    """Why each entry or count on record that is not among them decides nothing."""


type Hand = Callable[[], Made]
"""Every entry made by hand and every count that stands, as the access policy lets each
author make them (``hearth.disclosure``)."""


def nothing_by_hand() -> Made:
    return Made()


SET_ASIDE = "it was set aside: it is on an account that is not yours"


def resolve(covering: Sequence[Covered], owners: OwnersOf, may_amend: MayAmend) -> Made:
    """Every entry made by hand and every count still standing on record: the latest on each
    id its author has not taken back, made by an owner of every account it names."""
    by_id: defaultdict[str, list[Covered]] = defaultdict(list)
    for covered in covering:
        by_id[covered.review_id].append(covered)
    entries: list[Covered] = []
    counts: list[Covered] = []
    reasons: dict[str, str] = {}
    for made_id, rows in by_id.items():
        kept = [c for c in standing(rows) if c.ruling.action in (Action.ENTER, Action.COUNT)]
        if not kept:
            continue
        latest = kept[-1]
        facts = latest.facts
        accounts = [facts.account] if facts is not None and facts.account else []
        accounts += [p.account for p in latest.parts if _root(p.account) in HELD]
        if not accounts or not may_amend(
            latest.ruling.member_id, [owners(a) for a in dict.fromkeys(accounts)]
        ):
            reasons[made_id] = SET_ASIDE
            continue
        (entries if latest.ruling.action is Action.ENTER else counts).append(latest)
    return Made(tuple(entries), tuple(counts), reasons)


def made_entry(covered: Covered, precision: Mapping[str, int] | None = None) -> Transaction | None:
    """The entry an `Action.ENTER` ruling makes, or None for one the app database holds that
    cannot be an entry: no readable facts, parts that do not add up to its amount, or one in
    another currency than its parts'."""
    facts = covered.facts
    if covered.damaged or facts is None or facts.day is None or facts.account is None:
        return None
    if facts.number is None or not covered.parts:
        return None
    currencies = {p.currency for p in covered.parts}
    if len(currencies) != 1:
        return None
    (currency,) = currencies
    places = (precision or {}).get(currency)
    number = written(facts.number, places)
    found = split(number, covered.parts, currency, places)
    if found is None:
        return None
    # Written as the books write the currency, whatever the app database holds.
    shares = tuple((account, written(share, places)) for account, share in found)
    meta = new_metadata(ORIGIN, 0)
    meta[ENTRY_ID] = covered.review_id
    meta[ENTRY_KIND] = Kind.HAND.value
    meta["source"] = SOURCE + covered.review_id
    words = covered.words or {}
    if words.get("note"):
        meta["note"] = words["note"]
    return Transaction(
        meta,
        facts.day,
        "*",
        words.get("payee") or None,
        words.get("narration") or "",
        EMPTY_SET,
        EMPTY_SET,
        [
            Posting(facts.account, Amount(number, currency), None, None, None, None),
            *(
                Posting(account, Amount(-share, currency), None, None, None, None)
                for account, share in shares
            ),
        ],
    )


NOT_KEPT_BY_HAND = "it was set aside: a bank reports the balance of an account it is on"
NOT_OPEN_THEN = "it was set aside: an account it is on is not open on its day in the books"
CHECKED = "it was set aside: the books would no longer keep every balance check your ledger holds"
UNREADABLE = "it was set aside: what was saved of it cannot be read"
BEFORE_CHECKS = (
    "it was set aside: your ledger checks this account later than the day it was counted"
)


def lay_made(
    entries: Sequence[Directive],
    made: Made,
    fixed: Collection[str],
    opens: Opens,
    currency: str,
    precision: Mapping[str, int] | None = None,
) -> tuple[list[Transaction], dict[str, str]]:
    """The entries made by hand that hold: on accounts kept by hand, each open on its day,
    and keeping every check the books hold (``review.proof``); with why each other decides
    nothing."""
    checks = Checks(entries)
    laid: list[Transaction] = []
    reasons = dict(made.reasons)
    for covered in made.entries:
        entry = made_entry(covered, precision)
        if entry is None:
            reasons[covered.review_id] = UNREADABLE
            continue
        accounts = [p.account for p in entry.postings]
        if any(a in fixed for a in accounts if _root(a) in HELD):
            reasons[covered.review_id] = NOT_KEPT_BY_HAND
            continue
        if not all(_open(opens, a, entry.date) for a in accounts):
            reasons[covered.review_id] = NOT_OPEN_THEN
            continue
        if not checks.keeps(None, entry):
            reasons[covered.review_id] = CHECKED
            continue
        laid.append(entry)
    return laid, reasons


def _open(opens: Opens, account: str, day: date) -> bool:
    found = opens.get(account)
    if found is None:
        # A category a ruling names opens with it (``ownbooks._ruled``).
        return _root(account) in CATEGORIES
    opened, closed, _ = found
    return opened <= day and (closed is None or day <= closed)


@dataclass(frozen=True, slots=True)
class Counted:
    """What the counts that stand make of the books: each one's opening, difference and
    check, the day each account named was first counted, and why any count decides nothing."""

    entries: tuple[Directive, ...] = ()
    first: Mapping[str, date] = field(default_factory=dict)
    reasons: Mapping[str, str] = field(default_factory=dict)


def last_checks(entries: Sequence[Directive]) -> dict[str, date]:
    """The day of the last balance check each account holds in `entries`."""
    found: dict[str, date] = {}
    for entry in entries:
        if isinstance(entry, Balance):
            found[entry.account] = max(entry.date, found.get(entry.account, entry.date))
    return found


def counted(
    entries: Sequence[Directive],
    counts: Sequence[Covered],
    named: Collection[str],
    fixed: Collection[str],
    currency: str,
    precision: Mapping[str, int] | None = None,
) -> Counted:
    """Each count's opening, difference and check, derived from the counts and `entries`, the
    books with every other decision laid: on an account a member named (`named`) the first
    count anchors it, and every other count is asserted after what it and the books disagree
    by. A count on an account a bank reports, or dated before the ledger's last check on its
    account, decides nothing, saying why."""
    checked = last_checks(entries)
    by_account: defaultdict[str, list[tuple[date, Decimal, Covered]]] = defaultdict(list)
    reasons: dict[str, str] = {}
    for covered in counts:
        facts = covered.facts
        if (
            covered.damaged
            or facts is None
            or facts.day is None
            or facts.account is None
            or facts.number is None
        ):
            reasons[covered.review_id] = UNREADABLE
            continue
        if facts.account in fixed or _root(facts.account) not in HELD:
            reasons[covered.review_id] = NOT_KEPT_BY_HAND
            continue
        last = checked.get(facts.account)
        if last is not None and facts.day + timedelta(days=1) <= last:
            reasons[covered.review_id] = BEFORE_CHECKS
            continue
        by_account[facts.account].append(
            (facts.day, written(facts.number, (precision or {}).get(currency)), covered)
        )
    postings: defaultdict[str, list[tuple[date, Decimal]]] = defaultdict(list)
    for entry in entries:
        if isinstance(entry, Transaction):
            for p in entry.postings:
                units = p.units
                if (
                    p.account in by_account
                    and isinstance(units, Amount)
                    and isinstance(units.number, Decimal)
                    and units.currency == currency
                ):
                    postings[p.account].append((entry.date, units.number))
    derived: list[Directive] = []
    first: dict[str, date] = {}
    for account, found in by_account.items():
        rows = sorted(postings[account])
        days = [d for d, _ in rows]
        totals = [Decimal(0)]
        for _, number in rows:
            totals.append(totals[-1] + number)
        adjusted = Decimal(0)
        for n, (day, number, covered) in enumerate(sorted(found, key=lambda f: f[0])):
            held = totals[bisect_right(days, day)] + adjusted
            difference = number - held
            if n == 0 and account in named:
                first[account] = day
                if difference:
                    derived.append(_opening(account, day, difference, currency))
            elif difference:
                derived.append(_difference(account, day, difference, currency))
            adjusted += difference
            derived.append(_check(account, day, number, currency, covered))
    return Counted(tuple(derived), first, reasons)


def _meta(basis: str) -> dict[str, object]:
    meta = new_metadata(ORIGIN, 0)
    meta[BASIS] = basis
    return meta


def _opening(account: str, day: date, number: Decimal, currency: str) -> Transaction:
    units = Amount(number, currency)
    return Transaction(
        _meta(COUNT),
        day,
        "*",
        None,
        "What it held before the first count",
        EMPTY_SET,
        EMPTY_SET,
        [
            Posting(account, units, None, None, None, None),
            Posting(OPENING, -units, None, None, None, None),
        ],
    )


def _difference(account: str, day: date, number: Decimal, currency: str) -> Transaction:
    meta = _meta(COUNT_DIFFERENCE)
    meta["review-id"] = count_review_id(account, day)
    meta["review-group"] = COUNTED
    units = Amount(number, currency)
    return Transaction(
        meta,
        day,
        "!",
        None,
        "Your count and the books disagree by this much",
        EMPTY_SET,
        EMPTY_SET,
        [
            Posting(account, units, None, None, None, None),
            Posting(DIFFERENCE, -units, None, None, None, None),
        ],
    )


def _check(account: str, day: date, number: Decimal, currency: str, covered: Covered) -> Balance:
    meta = _meta(COUNT)
    meta["counted-at"] = covered.ruling.at.isoformat()
    return Balance(meta, day + timedelta(days=1), account, Amount(number, currency), None, None)


def counts_history(entry: Directive) -> bool:
    """Whether `entry` is a count's opening, difference or check: a balance, kept out of
    transaction lists as every balance is, but history of the account kept by hand it counts,
    as nothing else says that account is whole through a month."""
    return (entry.meta or {}).get(BASIS) in (COUNT, COUNT_DIFFERENCE)


def differences(entries: Sequence[Directive]) -> list[Transaction]:
    """The differences between a count and the books among `entries`."""
    return [
        e
        for e in entries
        if isinstance(e, Transaction) and (e.meta or {}).get(BASIS) == COUNT_DIFFERENCE
    ]


def unsettled(entries: Sequence[Directive]) -> frozenset[str]:
    """Each account a difference with its count waits on: flagged still once every decision
    is laid, as nobody has placed or confirmed it."""
    return frozenset(
        p.account
        for e in differences(entries)
        if e.flag == "!"
        for p in e.postings
        if _root(p.account) in HELD
    )


def opens_for(entries: Sequence[Directive]) -> set[str]:
    """The equity accounts the counts' entries post to that `entries` do not open."""
    opened = {e.account for e in entries if isinstance(e, Open)}
    return {OPENING, DIFFERENCE} - opened
