"""Entries of the household's own ledger, and card payments hearth books once, as members
change them (``docs/editing.md``).

An entry of the imported base is named by its place in it (``ids.base_entry_id``), which lasts
because the base can no longer change once anything rests on it, and a card payment hearth
pairs by both rows it is booked from (``ids.pair_entry_id``). Each is `Editable`, and the
rulings members record on it are laid over it on every recompute, as review rulings are laid
over review rows (``review.overlay``), in three layers decided apart:

- **booking**: where a base entry's categories go, one category or a split across several,
  keeping their total; a card payment has none, as nothing in it is a guess;
- **words**: its payee, its description and a note; a card payment's only its description
  and a note, as its payee says only that it is one;
- **facts**: a base entry's day, the account and amount of its one balance-sheet posting, or
  that it is left out of the books, only where no bank reports the balance of any account it
  touches (`free`), and only while the base's own balance checks on every account it touches
  still pass, given every change of facts laid before it (`lay`).

A ruling counts only while its author may change the entry (``access.may_amend``): an owner of
every balance-sheet account it touches as the ledger has it, every one the change would post
to, and every one its standing facts post to. Anything that no longer holds, a ruling round
that rule, facts on an account a bank reports now, a check an undo since broke, a split whose
entry's amount changed, decides nothing and says why (`Amended.reasons`). Nothing in the app
database can fail a recompute.

This module knows nothing of who may change what; ``hearth.disclosure`` says, through
``hearth.disclosure.gate``.
"""

import hashlib
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from beancount.core.amount import Amount
from beancount.core.data import (
    Balance,
    Close,
    Directive,
    Open,
    Posting,
    Transaction,
    entry_sortkey,
)

from hearth.members import MemberId
from hearth.review.decision import NOT_OPEN, NOT_SPLIT, SET_ASIDE, finest, split, written
from hearth.review.ids import ID_LENGTH
from hearth.review.overlay import AMENDED, REVIEWED_FLAG, lay_words
from hearth.review.proof import Checks
from hearth.review.proof import standing as proved_standing
from hearth.review.rulings import FINEST, Action, Covered, Facts, Ruling, RulingStore, Words

ENTRY_ID = "entry-id"
"""The metadata an editable entry carries its id in (`Editable`)."""

ENTRY_KIND = "entry-kind"
"""What hearth itself booked an editable entry as: `Kind.PAIR` for a card payment it pairs.
Never read from a ledger: every key hearth writes and trusts is taken off a ledger's entries
as it is read (``books.HEARTHS_OWN``), so an entry is a pair because booking made it one."""

ENTRY_FORMERLY = "entry-formerly"
"""The ids a card payment was booked under before, its bank or its card connected again
(``booking.succession``): what was decided on it then decides it now."""

WAS_DATE = "was-date"
WAS_ACCOUNT = "was-account"
WAS_AMOUNT = "was-amount"
"""The metadata an entry whose facts a member changed carries: the ledger's own day, account
and amount, where the member changed them, so the books file traces every change."""

HELD = frozenset({"Assets", "Liabilities"})
"""Where an entry's money is the household's: balance-sheet accounts, each with its owners."""

CATEGORIES = frozenset({"Expenses", "Income"})
"""Where an entry's money goes: categories, which say what it was, not whose money it is."""


class Kind(StrEnum):
    BASE = "base"
    """An entry of the imported base, named by its place in it."""
    PAIR = "pair"
    """A bank's payment to a card that hearth booked once (``hearth.plaid.pairing``)."""
    HAND = "hand"
    """An entry a member made by hand on an account kept by hand (``hearth.review.hand``),
    changed afterwards as an entry of the base is."""


def _root(account: str) -> str:
    return account.split(":")[0]


def _plain(posting: Posting) -> bool:
    """Whether a posting is an amount and nothing more: no cost, no price, a number."""
    units = posting.units
    return (
        posting.cost is None
        and posting.price is None
        and isinstance(units, Amount)
        and isinstance(units.number, Decimal)
    )


def _number(posting: Posting) -> Decimal:
    units = posting.units
    if not isinstance(units, Amount) or not isinstance(units.number, Decimal):
        raise TypeError(f"a posting to {posting.account} has no amount")
    return units.number


@dataclass(frozen=True, slots=True)
class Editable:
    """An entry members may change, as the books hold it before any change to it: a base
    entry, after any review ruling on it, or a card payment hearth booked."""

    entry_id: str
    entry: Transaction
    kind: Kind
    formerly: tuple[str, ...] = ()

    @property
    def held(self) -> tuple[str, ...]:
        """Every balance-sheet account it posts to, as the ledger has it, in order."""
        return tuple(
            dict.fromkeys(p.account for p in self.entry.postings if _root(p.account) in HELD)
        )

    @property
    def says(self) -> str:
        """What it says, as a ruling is bound to it: its day and every balance-sheet posting.
        A base entry never changes; a card payment's bank may revise either row."""
        content = [self.entry.date.isoformat()]
        for posting in self.entry.postings:
            if _root(posting.account) in HELD:
                units = posting.units
                number = units.number if isinstance(units, Amount) else None
                shown = f"{number.normalize():f}" if isinstance(number, Decimal) else ""
                currency = units.currency if isinstance(units, Amount) else ""
                content += [posting.account, shown, str(currency)]
        return hashlib.sha256("\x1f".join(content).encode()).hexdigest()[:ID_LENGTH]

    @property
    def categories(self) -> tuple[Posting, ...]:
        return tuple(p for p in self.entry.postings if _root(p.account) in CATEGORIES)

    @property
    def bookable(self) -> tuple[Decimal, str] | None:
        """For a base entry whose categories may be booked again or split: its amount, what
        its categories take in the sign of its balance-sheet side, and its currency; None
        for any other entry, as one with a cost or price on a category, or none."""
        if self.kind is Kind.PAIR:
            return None
        found = self.categories
        if not found or not all(_plain(p) for p in found):
            return None
        currencies = {p.units.currency for p in found if isinstance(p.units, Amount)}
        if len(currencies) != 1:
            return None
        total = sum((_number(p) for p in found), Decimal(0))
        if total == 0:
            return None
        return -total, next(iter(currencies))

    @property
    def shaped(self) -> bool:
        """Whether its amount and account may change: one balance-sheet posting and one
        category, both plain amounts in one currency, so a new amount is the category's too."""
        postings = self.entry.postings
        if self.kind is Kind.PAIR or len(postings) != 2 or not all(map(_plain, postings)):
            return False
        roots = sorted(_root(p.account) in HELD for p in postings)
        currencies = {p.units.currency for p in postings if isinstance(p.units, Amount)}
        return roots == [False, True] and len(currencies) == 1

    def facts_kept(self, fixed: Collection[str]) -> bool:
        """Whether its facts stay the ledger's: a card payment's, and a base entry's on any
        account whose balance a bank reports, connected, carried, matched, postponed or a
        brokerage's (`fixed`), or that holds a security."""
        if self.kind is Kind.PAIR:
            return True
        return any(p.account in fixed or not _plain(p) for p in self.entry.postings)


def editable(entries: Iterable[Directive]) -> dict[str, Editable]:
    """Every entry of `entries` that names itself editable (`ENTRY_ID`), by its id: a base
    entry hearth named on reading the base, or a card payment it booked. One that posts
    anywhere but balance-sheet accounts and categories, as an opening against equity, is
    nothing a member changes."""
    found: dict[str, Editable] = {}
    for entry in entries:
        if not isinstance(entry, Transaction) or not isinstance(entry.meta, dict):
            continue
        entry_id = entry.meta.get(ENTRY_ID)
        if not isinstance(entry_id, str):
            continue
        if not all(_root(p.account) in HELD | CATEGORIES for p in entry.postings):
            continue
        said = entry.meta.get(ENTRY_KIND)
        kind = Kind(said) if said in (Kind.PAIR.value, Kind.HAND.value) else Kind.BASE
        formerly = str(entry.meta.get(ENTRY_FORMERLY, "")).split()
        found[entry_id] = Editable(entry_id, entry, kind, tuple(formerly))
    return found


SET_ASIDE_CHANGE = SET_ASIDE.replace("a decision on it", "a change to it")
"""Why a change to an entry decides nothing whose author may not make it."""
REVISED = "its bank has changed it since it was changed"
NOT_BOOKABLE = "a change to how it is booked was set aside: it cannot be booked so"
UNREADABLE = "a change to it was set aside: what was saved of it cannot be read"
KEPT = (
    "a change to its date or amount was set aside: a bank reports the balance of an account"
    " it is on"
)
CHECKED = (
    "a change to its date or amount was set aside: the books would no longer keep every"
    " balance check your ledger holds"
)
UNSHAPED = "a change to its amount or account was set aside: it is not one amount on one account"


@dataclass(frozen=True, slots=True)
class Amended:
    """What the rulings on an entry make of it, layer by layer, and why anything recorded on
    it decides nothing (`reasons`)."""

    booking: Covered | None = None
    """The ruling that books its categories, a category or a split, or puts them back."""
    words: Covered | None = None
    facts: Covered | None = None
    reasons: tuple[str, ...] = ()

    def without(self, layer: str, reason: str) -> Amended:
        """This, with one layer set aside, saying why."""
        reasons = self.reasons if reason in self.reasons else (*self.reasons, reason)
        return replace(self, **{layer: None}, reasons=reasons)

    @property
    def rulings(self) -> tuple[Ruling, ...]:
        found = {c.ruling.id: c.ruling for c in (self.booking, self.words, self.facts) if c}
        return tuple(found[i] for i in sorted(found))


type OwnersOf = Callable[[str], frozenset[MemberId]]
"""Who owns a ledger account, nobody for one nobody claimed."""

type MayAmend = Callable[[MemberId, Collection[Collection[MemberId]]], bool]


def touched(
    found: Editable, owners: OwnersOf, targets: Iterable[str | None] = ()
) -> list[frozenset[MemberId]]:
    """The owners of every balance-sheet account a change to `found` touches: each it posts
    to as the ledger has it, and each of `targets` that is one."""
    accounts = [*found.held, *(t for t in targets if t is not None and _root(t) in HELD)]
    return [owners(account) for account in dict.fromkeys(accounts)]


def standing(covering: Iterable[Covered]) -> list[Covered]:
    """The rulings on one entry, oldest first, that still stand: an undo takes out the one
    ruling it names, and only its author's own, and decides nothing itself."""
    found = list(covering)
    authors = {c.ruling.id: c.ruling.member_id for c in found}
    withdrawn = {
        c.ruling.withdraws
        for c in found
        if c.ruling.withdraws is not None and authors.get(c.ruling.withdraws) == c.ruling.member_id
    }
    return [c for c in found if c.ruling.withdraws is None and c.ruling.id not in withdrawn]


BOOKS = frozenset({Action.ACCOUNT, Action.SPLIT, Action.REOPEN})
"""The actions that say how an entry's categories are booked: a category, a split, or the
ledger's own, as putting an entry back sets them."""


def layers(found: Editable, covering: Iterable[Covered]) -> Amended:
    """What the rulings still standing on `found` decide of each layer: the latest that sets
    it, while the entry says what it said when it was set."""
    booking = words = facts = None
    reasons: list[str] = []
    for covered in standing(covering):
        if covered.says is not None and covered.says != found.says:
            if REVISED not in reasons:
                reasons.append(REVISED)
            continue
        if covered.ruling.action in BOOKS:
            booking = covered
        if covered.words is not None:
            words = covered
        if covered.facts is not None or (covered.damaged and covered.ruling.action is Action.FACTS):
            facts = covered
    return Amended(booking, words, facts, tuple(reasons))


def posted(amended: Amended) -> list[str]:
    """Every balance-sheet account the standing facts move an entry's posting onto."""
    facts = amended.facts.facts if amended.facts is not None else None
    return [facts.account] if facts is not None and facts.account is not None else []


def _targets(covered: Covered) -> list[str]:
    facts = covered.facts
    return [facts.account] if facts is not None and facts.account is not None else []


def resolve(
    found: Mapping[str, Editable],
    rulings: RulingStore,
    owners: OwnersOf,
    may_amend: MayAmend,
) -> dict[str, Amended]:
    """Every editable entry's layers as the rulings on record decide them, read in the order
    they were made: a ruling counts only while its author may make it (`touched`, and the
    accounts the facts standing before it post to), an undo always, as it takes back only
    its author's own. Only entries a ruling covers are named."""
    lineage = {i: e.formerly for i, e in found.items() if e.formerly}
    covering: defaultdict[str, list[Covered]] = defaultdict(list)
    for covered in rulings.covering(found, lineage):
        covering[covered.review_id].append(covered)
    decided: dict[str, Amended] = {}
    for entry_id, rows in covering.items():
        steps = timeline(found[entry_id], rows, owners, may_amend)
        amended = steps[-1].after if steps else Amended()
        if any(not step.counts for step in steps):
            amended = replace(amended, reasons=(*amended.reasons, SET_ASIDE_CHANGE))
        decided[entry_id] = amended
    return decided


@dataclass(frozen=True, slots=True)
class Step:
    """One ruling on an entry, in the order they were made, with the entry's layers before
    and after it, and whether it counted: what the entry's history is told from."""

    covered: Covered
    before: Amended
    after: Amended
    counts: bool


def timeline(
    found: Editable, rows: Sequence[Covered], owners: OwnersOf, may_amend: MayAmend
) -> list[Step]:
    """The rulings on `found`, oldest first, each with what the entry's layers were before
    it and after it, read as `resolve` reads them: a ruling counts only while its author may
    make it, an undo always."""
    applicable: list[Covered] = []
    steps: list[Step] = []
    before = layers(found, applicable)
    for covered in rows:
        counts = True
        if covered.ruling.withdraws is None:
            accounts = [*_targets(covered), *posted(before)]
            counts = may_amend(covered.ruling.member_id, touched(found, owners, accounts))
        if counts:
            applicable.append(covered)
        after = layers(found, applicable)
        steps.append(Step(covered, before, after, counts))
        before = after
    return steps


type Amend = Callable[[Mapping[str, Editable]], Mapping[str, Amended]]
"""How the rulings members may make decide every editable entry's layers (`resolve`, as
``hearth.disclosure`` applies the access policy to it)."""


def keep_as_imported(found: Mapping[str, Editable]) -> Mapping[str, Amended]:
    """No entry changed: for books computed without an app database's rulings."""
    return {}


type Opens = Mapping[str, tuple[date, date | None, frozenset[str] | None]]


def opens_of(entries: Sequence[Directive]) -> Opens:
    """Each account `entries` open: the day it opens, the day it closes, if it does, and the
    currencies it takes, if it names any."""
    found: dict[str, tuple[date, date | None, frozenset[str] | None]] = {}
    closes: dict[str, date] = {}
    for entry in entries:
        if isinstance(entry, Open):
            found[entry.account] = (
                entry.date,
                None,
                frozenset(entry.currencies) if entry.currencies else None,
            )
        elif isinstance(entry, Close):
            closes[entry.account] = entry.date
    return {
        account: (opens, closes.get(account), currencies)
        for account, (opens, _, currencies) in found.items()
    }


def _open(opens: Opens, account: str, day: date, currency: str | None) -> bool:
    found = opens.get(account)
    if found is None:
        return False
    opened, closed, currencies = found
    return (
        opened <= day
        and (closed is None or day <= closed)
        and (currencies is None or currency is None or currency in currencies)
    )


def _currency(posting: Posting) -> str | None:
    units = posting.units
    return units.currency if isinstance(units, Amount) else None


def with_facts(
    found: Editable, facts: Facts, precision: Precision | None = None
) -> Transaction | None:
    """`found` as `facts` set it, the ledger's own kept beside what changed; None for one
    left out of the books. Facts are checked to fit first (`fits`)."""
    if facts.removed:
        return None
    entry = found.entry
    meta = dict(entry.meta or {})
    day = entry.date
    postings = list(entry.postings)
    if facts.day is not None and facts.day != entry.date:
        meta[WAS_DATE] = entry.date.isoformat()
        day = facts.day
    if facts.account is not None or facts.number is not None:
        (held,) = (p for p in postings if _root(p.account) in HELD)
        (category,) = (p for p in postings if _root(p.account) in CATEGORIES)
        was, currency = _number(held), str(_currency(held))
        account = facts.account or held.account
        number = (
            written(facts.number, (precision or {}).get(currency))
            if facts.number is not None
            else was
        )
        if account != held.account:
            meta[WAS_ACCOUNT] = held.account
        if number != was:
            meta[WAS_AMOUNT] = f"{was} {currency}"
        moved = held._replace(account=account, units=Amount(number, currency))
        balanced = category._replace(units=Amount(-number, currency))
        postings = [moved if p is held else balanced for p in postings]
    return entry._replace(meta=meta, date=day, postings=postings)


def held_amount(found: Editable) -> Decimal:
    """The amount of an entry's one balance-sheet posting as the ledger writes it, which a new
    amount for it is written no more finely than; a cent for an entry without one."""
    for posting in found.entry.postings:
        if _root(posting.account) in HELD and _plain(posting):
            return _number(posting)
    return Decimal("0.01")


type Precision = Mapping[str, int]
"""How many places each currency is written to in the books, as finely as any amount of it
is (`places_of`): what an amount a member gives in it is written no more finely than."""


def places_of(entries: Iterable[Directive]) -> dict[str, int]:
    """How many places each currency is written to in `entries`: the most any amount of it
    has, a currency written in whole numbers having none, and never more than eight."""
    found: dict[str, int] = {}
    for entry in entries:
        amounts: list[object] = []
        if isinstance(entry, Transaction):
            amounts = [p.units for p in entry.postings]
        elif isinstance(entry, Balance):
            amounts = [entry.amount]
        for units in amounts:
            if not isinstance(units, Amount) or not isinstance(units.number, Decimal):
                continue
            exponent = units.number.as_tuple().exponent
            if isinstance(exponent, int):
                currency = str(units.currency)
                found[currency] = max(found.get(currency, 0), -exponent)
    # Never finer than the app database reads an amount (``rulings.FINEST``): one bound.
    return {currency: min(places, -FINEST) for currency, places in found.items()}


def places_for(found: Editable, precision: Precision | None) -> int | None:
    """The places an entry's own currency is written to in the books, or None where unknown."""
    if precision is None:
        return None
    for posting in found.entry.postings:
        units = posting.units
        if _root(posting.account) in HELD and isinstance(units, Amount):
            return precision.get(str(units.currency))
    return None


def fits(
    found: Editable,
    facts: Facts,
    fixed: Collection[str],
    opens: Opens,
    precision: Precision | None = None,
) -> str | None:
    """Why `facts` cannot be laid on `found`, or None when they can: a base entry no bank
    reports any account of, the new account no bank's either, an amount or account only on an
    entry of one amount on one account, and every account it would post to open on its day.
    Whether the balance checks still pass is proved apart, given every change before it."""
    if facts.original:
        return None
    if found.facts_kept(fixed) or (facts.account is not None and facts.account in fixed):
        return KEPT
    if (facts.account is not None or facts.number is not None) and not found.shaped:
        return UNSHAPED
    if facts.number is not None:
        exponent = facts.number.as_tuple().exponent
        if (
            facts.number == 0
            or not isinstance(exponent, int)
            or exponent < finest(held_amount(found), places_for(found, precision))
        ):
            return UNREADABLE
    if facts.removed:
        return None
    day = facts.day or found.entry.date
    accounts = [(p.account, _currency(p)) for p in found.entry.postings]
    if facts.account is not None:
        held = next(p for p in found.entry.postings if _root(p.account) in HELD)
        accounts.append((facts.account, _currency(held)))
    if not all(_open(opens, account, day, currency) for account, currency in accounts):
        return NOT_OPEN
    return None


def keeps_checks(
    entries: Sequence[Directive], before: Transaction | None, after: Transaction | None
) -> bool:
    """Whether `entries` keep every balance check with `after` in place of `before`, on every
    account either touches, categories as much as balance-sheet accounts, and every account
    above them (``review.proof``)."""
    return Checks(entries).keeps(before, after)


@dataclass(frozen=True, slots=True)
class Laid:
    """The books with every change laid, and what each editable entry's layers came to."""

    entries: tuple[Directive, ...]
    amended: Mapping[str, Amended] = field(default_factory=dict)


def lay(
    entries: Sequence[Directive],
    found: Mapping[str, Editable],
    decided: Mapping[str, Amended],
    fixed: Collection[str],
    opens: Opens,
    precision: Precision | None = None,
) -> Laid:
    """`entries` with every editable entry as its layers make it.

    Each entry's facts are laid first, then its categories booked on the entry as its facts
    made it, so a split whose entry's amount has changed since decides nothing, then its
    words. The whole change is proved against the books' balance checks on every account it
    touches and every account above them, a category's as much as a bank account's
    (``review.proof``), in time in proportion to the checks it meets: every change stands
    when together they keep every check, and otherwise each in the order it was made while
    the checks hold with it and those kept before it. A change that does not stand, as one
    written round the desk or one an undo left standing on nothing, gives up its booking
    first, then its facts, until what is left keeps them, saying why; the recompute goes on."""
    checks = Checks(entries)
    amended = dict(decided)
    made: dict[str, Transaction | None] = {}
    for entry_id, layered in decided.items():
        editable_entry = found[entry_id]
        covered = layered.facts
        if covered is not None:
            why = UNREADABLE if covered.facts is None else None
            if covered.facts is not None:
                why = fits(editable_entry, covered.facts, fixed, opens, precision)
            if why is not None:
                layered = layered.without("facts", why)
        made[entry_id], amended[entry_id] = laid(editable_entry, layered, opens, precision)
    # Every change stands when together they keep every check; otherwise each in the order
    # its latest ruling was made, while every check holds with it and those before it.
    order = sorted(made, key=lambda i: (_latest(amended[i]), i))
    kept = proved_standing(checks, [(i, [(found[i].entry, made[i])]) for i in order])
    for entry_id in order:
        if entry_id in kept:
            continue
        # One that does not stand gives up its booking first, then its facts, until what is
        # left keeps every check on its own, which then stands with those kept, as changes
        # to different entries add up.
        editable_entry, layered = found[entry_id], amended[entry_id]
        entry = made[entry_id]
        if layered.booking is not None:
            layered = layered.without("booking", CHECKED)
            entry, layered = laid(editable_entry, layered, opens, precision)
        if not checks.keeps(editable_entry.entry, entry) and layered.facts is not None:
            layered = layered.without("facts", CHECKED)
            entry, layered = laid(editable_entry, layered, opens, precision)
        made[entry_id], amended[entry_id] = entry, layered
    changed: dict[str, Transaction | None] = {}
    for entry_id, entry in made.items():
        if entry is None:
            changed[entry_id] = None
        elif entry is not found[entry_id].entry:
            changed[entry_id] = _marked(entry, amended[entry_id])
    return Laid(_with(entries, changed), amended)


def _latest(amended: Amended) -> int:
    """The newest ruling that sets any layer of an entry, 0 for none."""
    return max((r.id for r in amended.rulings), default=0)


def laid(
    found: Editable, layered: Amended, opens: Opens, precision: Precision | None = None
) -> tuple[Transaction | None, Amended]:
    """`found` as its layers make it, its facts, then its booking, then its words; None for
    one left out of the books. Facts are checked to fit before (`fits`)."""
    facts = layered.facts.facts if layered.facts is not None else None
    entry = found.entry if facts is None or facts.original else with_facts(found, facts, precision)
    if entry is None:
        return None, layered
    entry, layered = _booked(found, entry, layered, opens, precision)
    return _worded(found, entry, layered), layered


def _with(
    entries: Sequence[Directive], replaced: Mapping[str, Transaction | None]
) -> tuple[Directive, ...]:
    """`entries` with each editable entry `replaced` names as it is there, or left out."""
    if not replaced:
        return tuple(entries)
    found: list[Directive] = []
    for entry in entries:
        entry_id = (entry.meta or {}).get(ENTRY_ID) if isinstance(entry, Transaction) else None
        if isinstance(entry_id, str) and entry_id in replaced:
            now = replaced[entry_id]
            if now is not None:
                found.append(now)
            continue
        found.append(entry)
    return tuple(sorted(found, key=entry_sortkey))


def booked_as(
    found: Editable,
    entry: Transaction,
    covered: Covered,
    opens: Opens,
    precision: Precision | None = None,
) -> tuple[Transaction | None, str | None]:
    """`entry` with its categories booked as `covered` says, or None and why it cannot be:
    a category or a split's parts, each a category open on its day, the parts adding up to
    what its categories take exactly. Putting it back books it as the ledger did."""
    ruling = covered.ruling
    if ruling.action is Action.REOPEN:
        return entry, None
    now = replace(found, entry=entry)
    bookable = now.bookable
    if bookable is None:
        return None, NOT_BOOKABLE
    amount, currency = bookable
    if ruling.action is Action.ACCOUNT:
        account = ruling.account
        if account is None or _root(account) not in CATEGORIES:
            return None, NOT_BOOKABLE
        shares: tuple[tuple[str, Decimal], ...] = ((account, amount),)
    else:
        if covered.damaged:
            return None, NOT_SPLIT
        if not all(_root(p.account) in CATEGORIES for p in covered.parts):
            return None, NOT_BOOKABLE
        found_shares = split(amount, covered.parts, currency, (precision or {}).get(currency))
        if found_shares is None:
            return None, NOT_SPLIT
        places = (precision or {}).get(currency)
        shares = tuple((account, written(share, places)) for account, share in found_shares)
    if not all(_open(opens, account, entry.date, currency) for account, _ in shares):
        return None, NOT_OPEN
    first = now.categories[0]
    held = [p for p in entry.postings if _root(p.account) not in CATEGORIES]
    parts = [
        first._replace(account=account, units=Amount(-share, currency)) for account, share in shares
    ]
    return entry._replace(postings=[*held, *parts]), None


def _booked(
    found: Editable,
    entry: Transaction,
    layered: Amended,
    opens: Opens,
    precision: Precision | None = None,
) -> tuple[Transaction, Amended]:
    covered = layered.booking
    if covered is None:
        return entry, layered
    booked, why = booked_as(found, entry, covered, opens, precision)
    if booked is None:
        return entry, layered.without("booking", why or NOT_BOOKABLE)
    return booked, layered


def _worded(found: Editable, entry: Transaction, layered: Amended) -> Transaction:
    covered = layered.words
    if covered is None or covered.words is None:
        return entry
    words: Words = covered.words
    if found.kind is Kind.PAIR:
        # A card payment's payee says only that it is one, on both members' accounts.
        words = {k: v for k, v in words.items() if k != "payee"}
    return lay_words(entry, words, covered.ruling)


def _marked(entry: Transaction, layered: Amended) -> Transaction:
    """`entry`, changed, naming every ruling that changed it, which names no member; flagged
    reviewed, as saving a change to an entry nobody had checked reviews it."""
    meta = dict(entry.meta or {})
    rulings = layered.rulings
    if rulings:
        meta[AMENDED] = " ".join(str(r.id) for r in rulings)
    flag = REVIEWED_FLAG if entry.flag == "!" and rulings else entry.flag
    return entry._replace(meta=meta, flag=flag)
