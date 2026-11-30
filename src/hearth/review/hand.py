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
made. What a count derives, its opening or its difference, is proved against every balance
check the books hold, as every change is (``review.proof``): only the check a count makes
itself passes by construction, and a count whose difference would break another decides
nothing, so no count fails a recompute.

A count is in its account's currency (``Keeping``), and an account above others, holding a
security, or kept in more than one currency is not kept by hand.

Whose each entry and count is, is the access policy's to say, through ``hearth.disclosure``;
this module knows nothing of it.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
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

from hearth.amounts import kept, written
from hearth.review.decision import split
from hearth.review.entries import (
    CATEGORIES,
    ENTRY_ID,
    ENTRY_KIND,
    HELD,
    Kind,
    MayAmend,
    Opens,
    OwnersOf,
    opens_of,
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
OPENED = "count-opened"
"""What the equity accounts a count's opening and difference post to carry, where the books
open them for it."""
DERIVED = (COUNT, COUNT_DIFFERENCE, OPENED)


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


def made_on(made: Made, without: Collection[str] = ()) -> dict[str, date]:
    """Each account the entries made by hand and counts in `made` name, those `without`
    names left out, with the earliest day any of them is dated: what an account a member named
    opens by (``ownbooks._unseen``). Only records that stand, by an author who may make them
    (`resolve`), and only on the accounts each names itself, so one member's record never moves
    another's account, and one taken back moves nothing."""
    found: dict[str, date] = {}
    for covered in (*made.entries, *made.counts):
        facts = covered.facts
        if covered.review_id in without or covered.damaged or facts is None:
            continue
        if facts.day is None or facts.account is None:
            continue
        named = [facts.account, *(p.account for p in covered.parts if _root(p.account) in HELD)]
        for account in named:
            found[account] = min(facts.day, found.get(account, facts.day))
    return found


def until(made: Made, today: date) -> Made:
    """`made` without any entry or count dated after `today`, the household's own day, each
    set aside saying why: the books hold what has happened, and a day years ahead bounds
    nothing a count or an entry derives."""
    later = {
        c.review_id
        for c in (*made.entries, *made.counts)
        if c.facts is not None and c.facts.day is not None and c.facts.day > today
    }
    if not later:
        return made
    return Made(
        tuple(c for c in made.entries if c.review_id not in later),
        tuple(c for c in made.counts if c.review_id not in later),
        {**made.reasons, **dict.fromkeys(later, NOT_YET)},
    )


def made_entry(covered: Covered) -> Transaction | None:
    """The entry an `Action.ENTER` ruling makes, or None for one the app database holds that
    cannot be an entry: no readable facts, parts that do not add up to its amount, or one in
    another currency than its parts'."""
    facts = covered.facts
    if covered.damaged or facts is None or facts.day is None or facts.account is None:
        return None
    # An amount of zero splits into no shares (``decision.split``), so it is no entry.
    if facts.number is None or not covered.parts:
        return None
    currencies = {p.currency for p in covered.parts}
    if len(currencies) != 1:
        return None
    (currency,) = currencies
    # On record as it was given: only new typing is held to its currency's places, at the desk.
    if not kept(facts.number):
        return None
    number = written(facts.number, currency)
    found = split(number, covered.parts, currency)
    if found is None:
        return None
    # Written as the books write the currency, whatever the app database holds.
    shares = tuple((account, written(share, currency)) for account, share in found)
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
HOLDS_A_SECURITY = "it was set aside: an account it is on holds a security"
ABOVE_OTHERS = "it was set aside: an account it is on has other accounts beneath it"
MANY_CURRENCIES = "it was set aside: an account it is on is kept in more than one currency"
OTHER_CURRENCY = "it was set aside: it is in another currency than an account it is on"
NOT_OPEN_THEN = "it was set aside: an account it is on is not open on its day in the books"
CHECKED = "it was set aside: the books would no longer keep every balance check your ledger holds"
COUNT_CHECKED = (
    "it was set aside: what the books and this count disagree by would break a balance check"
    " your ledger holds"
)
UNREADABLE = "it was set aside: what was saved of it cannot be read"
NOT_YET = "it was set aside: it is dated after today, which has not come yet"
REPLACED = "it was set aside: a later count of the same account on the same day replaces it"


@dataclass(frozen=True, slots=True)
class Keeping:
    """Which accounts are kept by hand, each with the one currency it is kept in, and why each
    other account of the balance sheet the books open is not: what entries made by hand and
    counts are laid over, at the recompute and at the desk alike (``Books.keeping``)."""

    currencies: Mapping[str, str] = field(default_factory=dict)
    """Each account kept by hand, with its currency: the one its open declares, else the one
    it holds, else, holding nothing yet, the household's."""
    named: frozenset[str] = frozenset()
    """Each account a member named, whose first count says what it held."""
    why_not: Mapping[str, str] = field(default_factory=dict)
    """Each other account of the balance sheet the books open, with why it is not kept by
    hand."""
    household: str = ""
    """The household's currency, which an account holding nothing yet is kept in."""

    def with_named(self, named: Collection[str]) -> Keeping:
        """This, with each account in `named` the books do not open yet kept by hand in the
        household's currency: one named since the books were last computed, which holds
        nothing, has no account beneath it (``disclosure.naming`` refuses a name at, under or
        above any the books know) and no bank reports, as the recompute will keep it."""
        new = [a for a in named if a not in self.currencies and a not in self.why_not]
        if not new or not self.household:
            return self
        return replace(
            self,
            currencies={**self.currencies, **dict.fromkeys(new, self.household)},
            named=self.named | frozenset(new),
        )


def keeping(
    entries: Sequence[Directive], named: Collection[str], fixed: Collection[str], household: str
) -> Keeping:
    """Which balance-sheet accounts `entries` open are kept by hand: none a bank reports the
    balance of (`fixed`), none holding a security, none with accounts beneath it, whose check
    would count theirs too, and none kept in more than one currency, which one count cannot
    say."""
    opened: dict[str, frozenset[str]] = {}
    for entry in entries:
        if isinstance(entry, Open) and _root(entry.account) in HELD:
            opened[entry.account] = frozenset(entry.currencies or ())
    above = {
        ":".join(parts[:n])
        for account in opened
        for parts in [account.split(":")]
        for n in range(1, len(parts))
    }
    held: defaultdict[str, set[str]] = defaultdict(set)
    securities: set[str] = set()
    for entry in entries:
        if isinstance(entry, Transaction):
            for p in entry.postings:
                if p.cost is not None:
                    securities.add(p.account)
                if isinstance(p.units, Amount):
                    held[p.account].add(str(p.units.currency))
    currencies: dict[str, str] = {}
    why_not: dict[str, str] = {}
    for account, declared in opened.items():
        found = declared or frozenset(held.get(account, ())) or frozenset({household})
        if account in fixed:
            why_not[account] = NOT_KEPT_BY_HAND
        elif account in securities:
            why_not[account] = HOLDS_A_SECURITY
        elif account in above:
            why_not[account] = ABOVE_OTHERS
        elif len(found) != 1:
            why_not[account] = MANY_CURRENCIES
        else:
            (currencies[account],) = found
    return Keeping(currencies, frozenset(named), why_not, household)


def _kept(keeping: Keeping, entry: Transaction) -> str | None:
    """Why `entry` is on an account not kept by hand, or in another currency than one it is
    on, or None when neither."""
    for posting in entry.postings:
        if _root(posting.account) not in HELD:
            continue
        currency = keeping.currencies.get(posting.account)
        if currency is None:
            return keeping.why_not.get(posting.account, NOT_KEPT_BY_HAND)
        if not isinstance(posting.units, Amount) or posting.units.currency != currency:
            return OTHER_CURRENCY
    return None


def lay_made(
    entries: Sequence[Directive],
    made: Made,
    keeping: Keeping,
    opens: Opens,
) -> tuple[list[Transaction], dict[str, str]]:
    """The entries made by hand that hold: on accounts kept by hand, in their currency, each
    open on its day, and keeping every check the books hold (``review.proof``); with why each
    other decides nothing."""
    checks = Checks(entries)
    laid: list[Transaction] = []
    reasons = dict(made.reasons)
    for covered in made.entries:
        entry = made_entry(covered)
        if entry is None:
            reasons[covered.review_id] = UNREADABLE
            continue
        why = _kept(keeping, entry)
        if why is not None:
            reasons[covered.review_id] = why
            continue
        if not all(_open(opens, p.account, entry.date, _currency(p)) for p in entry.postings):
            reasons[covered.review_id] = NOT_OPEN_THEN
            continue
        if not checks.keeps(None, entry):
            reasons[covered.review_id] = CHECKED
            continue
        laid.append(entry)
    return laid, reasons


def _currency(posting: Posting) -> str | None:
    return str(posting.units.currency) if isinstance(posting.units, Amount) else None


def _open(opens: Opens, account: str, day: date, currency: str | None) -> bool:
    found = opens.get(account)
    if found is None:
        # A category a ruling names opens with it (``ownbooks._ruled``).
        return _root(account) in CATEGORIES
    opened, closed, currencies = found
    return (
        opened <= day
        and (closed is None or day <= closed)
        and (currencies is None or currency in currencies)
    )


@dataclass(frozen=True, slots=True)
class Counted:
    """What the counts that stand make of the books: each one's opening, difference and
    check, the day each account named was first counted, and why any count decides nothing."""

    entries: tuple[Directive, ...] = ()
    first: Mapping[str, date] = field(default_factory=dict)
    reasons: Mapping[str, str] = field(default_factory=dict)


def counted(
    entries: Sequence[Directive],
    counts: Sequence[Covered],
    keeping: Keeping,
) -> Counted:
    """Each count's opening, difference and check, derived from the counts and `entries`, the
    books with every other decision laid and nothing a count derives (`before_counts`): on an
    account a member named the first count anchors it, and every other count is asserted
    after what it and the books disagree by.

    What a count derives, its opening or its difference, is proved as every change is
    (``review.proof``), against every check on each account it posts to and each account
    above them, the equity side's too; the counts on one account are taken in the order of
    their days, each against what those before it that stand made of the books. A count that
    would not keep every check decides nothing, nor does one on an account not kept by hand
    (`keeping`), or dated before its account opens or once it has closed; each says why. Only
    the check a count makes passes by construction."""
    checks = Checks(entries)
    opens = opens_of(entries)
    by_account: defaultdict[str, dict[date, tuple[Decimal, Covered]]] = defaultdict(dict)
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
        currency = keeping.currencies.get(facts.account)
        if currency is None:
            reasons[covered.review_id] = keeping.why_not.get(facts.account, NOT_KEPT_BY_HAND)
            continue
        if not kept(facts.number):
            reasons[covered.review_id] = UNREADABLE
            continue
        named = facts.account in keeping.named
        if not _counts_on(opens, facts.account, facts.day, currency, named=named):
            reasons[covered.review_id] = NOT_OPEN_THEN
            continue
        # One count of an account a day: the latest on record, as a count replaces one of
        # the same account and day (``ids.count_review_id``), whatever the database holds.
        on_day = by_account[facts.account]
        if facts.day in on_day:
            replaced = on_day[facts.day][1]
            if replaced.review_id != covered.review_id:
                reasons[replaced.review_id] = REPLACED
        on_day[facts.day] = (written(facts.number, currency), covered)
    derived: list[Directive] = []
    first: dict[str, date] = {}
    for account, found in by_account.items():
        currency = keeping.currencies[account]
        rows = sorted(_postings(entries, account, currency))
        days = [d for d, _ in rows]
        totals = [Decimal(0)]
        for _, number in rows:
            totals.append(totals[-1] + number)
        adjusted = Decimal(0)
        opening = account in keeping.named
        for day, (number, covered) in sorted(found.items(), key=lambda f: f[0]):
            difference = number - (totals[bisect_right(days, day)] + adjusted)
            change: Transaction | None = None
            if difference:
                change = (_opening if opening else _difference)(account, day, difference, currency)
            if change is not None and not checks.keeps(None, change):
                reasons[covered.review_id] = COUNT_CHECKED
                continue
            if opening:
                first[account] = day
                opening = False
            if change is not None:
                derived.append(change)
            adjusted += difference
            derived.append(_check(account, day, number, currency, covered))
    return Counted(tuple(derived), first, reasons)


def _postings(
    entries: Sequence[Directive], account: str, currency: str
) -> list[tuple[date, Decimal]]:
    found: list[tuple[date, Decimal]] = []
    for entry in entries:
        if isinstance(entry, Transaction):
            for p in entry.postings:
                units = p.units
                if (
                    p.account == account
                    and isinstance(units, Amount)
                    and isinstance(units.number, Decimal)
                    and units.currency == currency
                ):
                    found.append((entry.date, units.number))
    return found


def _counts_on(opens: Opens, account: str, day: date, currency: str, *, named: bool) -> bool:
    """Whether a count of `account` on `day` can be laid: the account open from that day to
    the day after, which its check is dated, and the equity accounts its opening or
    difference posts to open on the day, in its currency, where the books open them. An
    account a member named opens by the first day any count or entry on it names
    (``ownbooks._unseen``), so only its equity side is asked of."""
    found = opens.get(account)
    if found is None:
        # An account a member named opens with the records on it (``ownbooks._unseen``).
        if not named:
            return False
    elif not named:
        opened, closed, _ = found
        if day < opened or (closed is not None and closed <= day):
            return False
    return all(
        _open(opens, equity, day, currency) for equity in (OPENING, DIFFERENCE) if equity in opens
    )


def before_counts(entries: Sequence[Directive]) -> list[Directive]:
    """`entries` without anything a count derived: what `counted` derives them over."""
    return [e for e in entries if (e.meta or {}).get(BASIS) not in DERIVED]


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
        DIFFERENCE_WORDS,
        EMPTY_SET,
        EMPTY_SET,
        [
            Posting(account, units, None, None, None, None),
            Posting(DIFFERENCE, -units, None, None, None, None),
        ],
    )


DIFFERENCE_WORDS = "Difference with your count"
"""What a count's difference is called, short, as the journal and Review title it; what it is
is said beside it, where it is shown."""


def _check(account: str, day: date, number: Decimal, currency: str, covered: Covered) -> Balance:
    meta = _meta(COUNT)
    meta["counted-at"] = covered.ruling.at.isoformat()
    return Balance(meta, day + timedelta(days=1), account, Amount(number, currency), None, None)


def counts_history(entry: Directive) -> bool:
    """Whether `entry` is a count's opening, difference or check: a balance, kept out of
    transaction lists as every balance is, but history of the account kept by hand it counts,
    as nothing else says that account is whole through a month."""
    return (entry.meta or {}).get(BASIS) in (COUNT, COUNT_DIFFERENCE)


def opens_count(entry: Directive) -> bool:
    """Whether `entry` is the opening a first count gives an account a member named: what it
    held at the end of that day, whatever its rows from nothing came to before."""
    return isinstance(entry, Transaction) and (entry.meta or {}).get(BASIS) == COUNT


def is_count(entry: Directive) -> bool:
    """Whether `entry` is the check a count makes: a member's word of what an account held,
    never a bank's."""
    return isinstance(entry, Balance) and (entry.meta or {}).get(BASIS) == COUNT


def count_days(entries: Sequence[Directive]) -> list[tuple[str, date]]:
    """Each account a count among `entries` counts, with the day it was counted: the day
    before its check, which says what it held at the end of that day."""
    return [
        (e.account, e.date - timedelta(days=1))
        for e in entries
        if isinstance(e, Balance) and is_count(e)
    ]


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


def opens_for(entries: Sequence[Directive], derived: Sequence[Directive]) -> list[Open]:
    """An open of each equity account the counts' `derived` entries post to that `entries` do
    not open, dated the first of them."""
    if not derived:
        return []
    opened = {e.account for e in entries if isinstance(e, Open)}
    first = min(e.date for e in derived)
    return [
        Open(_meta(OPENED), first, account, [], None)
        for account in sorted({OPENING, DIFFERENCE} - opened)
    ]
