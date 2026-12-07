"""The books read the way a business reads its own: what came in and went out over a period,
what was held at its start and its end, and why the one became the other.

A recompute builds one `Ledger` of the books (``books.Books.ledger``); every statement asked
of it afterwards is a few lookups, whatever the size of the history. It answers three things
that share one set of numbers, so they always agree:

- `Ledger.flows`: every income and expense account's money over a period, and every other
  amount that moved what the statement's accounts hold;
- `Ledger.held`: what each account held at the end of a day, at cost and at market value;
- `bridge`: why what was held at the start became what was held at the end, and `over`, the
  same where an account is valued only from a day inside the period, which it is taken in at.

A statement reads the accounts it is given (`scope`) and nothing else; who may see which is
``hearth.disclosure``'s to decide, and it decides before anything here is asked.

- A transaction whose balance-sheet postings are all in scope is read in full: its income and
  expense postings by account, each as the kind of money its account is
  (``hearth.categories``), and its equity postings as opening balances and adjustments, or, for
  a row that waits for review with nowhere to go, as money not placed yet.
- A transaction that also moves an account outside the scope is a move across the scope's
  edge: what it did to the accounts in scope is one amount, and none of its income or expense
  postings is counted, as nothing says whose they were.

How what is held is valued:

- Money is its units. A lot is held at its cost, and at market value at the latest price on or
  before the day. A lot with no price is not valued at market value, as Overview and Holdings
  do not value it: it is named, and the figure is a floor.
- A holding booked without a lot, as hearth books what a brokerage reports, costs what it was
  worth the day it was booked. One booked before anything priced it enters the books on its
  first price, as an opening, at cost and at market value alike. Less of one gives up its
  average cost; moved between accounts, it keeps it.
- Units of a holding already held, added against equity with no money and no price, as a split
  is booked, change its units and nothing else: no cost, no value, no opening.

Why it changed. Every transaction balances, so at cost what the accounts hold changes by
exactly what its other postings weigh, plus what a holding with no lot gave up beyond what it
weighs. At market value each posting is marked at the price of its day as well: market movement
is what prices did to what was held between those days, and the difference between a holding's
mark and what it was booked at is said where it belongs: with an opening or a move across the
edge that brought it, or, when a gain is booked as income on a sale, as a gain already counted
in value, so market movement reads nothing when prices did not move. Anything left is
`Bridge.difference`, shown, never hidden: it can only come from an amount nothing can price.
Nothing here reads a clock or decides who may see anything.
"""

import calendar
from array import array
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from copy import copy
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from beancount.core.amount import Amount
from beancount.core.data import Directive, Posting, Transaction
from beancount.core.position import Cost

from hearth.amounts import leaf
from hearth.categories import Kind
from hearth.categories import words as category_words
from hearth.reports.common import is_balance_sheet, root, units
from hearth.review.pile import WAITING
from hearth.valuation.networth import STALE_AFTER_MISSED_SESSIONS, missed_sessions

ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class Material:
    """How large a change must be, both in money and in proportion, before it is coloured."""

    amount: Decimal
    share: Decimal


MATERIAL = Material(amount=Decimal(1000), share=Decimal("0.10"))
"""A change is worth a colour only when it is over 1,000 in the operating currency and over
10% of what it is set against: either alone is ordinary in a household's year."""


class Better(StrEnum):
    """Which way a figure is good news for the household, whichever way is up."""

    MORE = "more"
    LESS = "less"
    NEITHER = "neither"


class Tone(StrEnum):
    """What a change means for the household: never up or down, which the sign says."""

    FAVOURABLE = "favourable"
    UNFAVOURABLE = "unfavourable"
    QUIET = "quiet"


def tone(now: Decimal | None, before: Decimal | None, better: Better) -> Tone:
    """Favourable or unfavourable only when the change is material by `MATERIAL` in both
    senses; quiet otherwise, or when either figure is not known."""
    if now is None or before is None or better is Better.NEITHER:
        return Tone.QUIET
    change = now - before
    if abs(change) <= MATERIAL.amount:
        return Tone.QUIET
    if before != 0 and abs(change) <= MATERIAL.share * abs(before):
        return Tone.QUIET
    return Tone.FAVOURABLE if (change > 0) == (better is Better.MORE) else Tone.UNFAVOURABLE


def share(now: Decimal | None, before: Decimal | None) -> Decimal | None:
    """The change as a share of what it is set against; None against nothing."""
    if now is None or before is None or before == 0:
        return None
    return (now - before) / abs(before)


@dataclass(frozen=True, slots=True)
class Period:
    """The days from `start` to `end`, both included."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.start > self.end:
            raise ValueError(f"start {self.start} is after end {self.end}")

    def __contains__(self, day: object) -> bool:
        return isinstance(day, date) and self.start <= day <= self.end

    @property
    def before(self) -> date:
        """The last day before it: its opening sheet is what was held at the end of it."""
        return self.start - timedelta(days=1)

    def a_year_before(self) -> Period:
        """The same days a year before, so part of a year is never set against a whole one."""
        return Period(_a_year_before(self.start), _a_year_before(self.end))


def _a_year_before(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year - 1, day=28)


class Columns(StrEnum):
    """How an income statement splits its period."""

    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"


def columns(period: Period, by: Columns) -> list[Period]:
    """The calendar months, quarters or years the period touches, each cut to the period."""
    found = []
    start = period.start
    while start <= period.end:
        end = min(_column_end(start, by), period.end)
        found.append(Period(start, end))
        start = end + timedelta(days=1)
    return found


def _column_end(day: date, by: Columns) -> date:
    if by is Columns.YEAR:
        return date(day.year, 12, 31)
    months = 3 if by is Columns.QUARTER else 1
    last = ((day.month - 1) // months + 1) * months
    return date(day.year, last, calendar.monthrange(day.year, last)[1])


# -- what the engine is given -----------------------------------------------------------------


class Prices(Protocol):
    """The prices a ledger is valued at (``valuation.pricetable.PriceTable``)."""

    def price(self, symbol: str, on_or_before: date, currency: str) -> Decimal | None: ...

    def day(self, symbol: str, on_or_before: date, currency: str) -> date | None: ...

    def first(self, symbol: str, currency: str) -> date | None: ...


def converted(
    prices: Prices, commodity: str, day: date, currency: str
) -> tuple[Decimal | None, bool]:
    """The rate an amount in `commodity` is converted into `currency` at on `day`: its latest
    price on or before it, or, for an amount booked before anything priced it, its first
    price, on its own day, and whether it is that later day's (`Flows.later`). None where
    nothing ever priced it. The one rate every statement, and every row a statement's figure
    leads to, converts by."""
    if commodity == currency:
        return Decimal(1), False
    rate = prices.price(commodity, day, currency)
    if rate is not None:
        return rate, False
    first = prices.first(commodity, currency)
    if first is None:
        return None, False
    return prices.price(commodity, first, currency), True


# -- what each account held -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Held:
    """What one account, or a group of them, held at the end of a day, in the operating
    currency, at cost and at market value.

    A lot with no price is in `cost` and not in `market`, and named in `unpriced`, as no screen
    values it. A holding with neither a price nor a cost is in neither and named in `unvalued`.
    """

    cost: Decimal = ZERO
    market: Decimal = ZERO
    unpriced: frozenset[str] = frozenset()
    unvalued: frozenset[str] = frozenset()
    priced: date | None = None
    """The newest price day behind `market`, when any position was priced."""
    stale: int = 0
    """Positions valued at a price older than ``networth.STALE_AFTER_MISSED_SESSIONS`` allows."""
    securities: bool = False
    """Whether anything held is not the operating currency."""

    def __add__(self, other: Held) -> Held:
        days = [d for d in (self.priced, other.priced) if d is not None]
        return Held(
            self.cost + other.cost,
            self.market + other.market,
            self.unpriced | other.unpriced,
            self.unvalued | other.unvalued,
            max(days, default=None),
            self.stale + other.stale,
            self.securities or other.securities,
        )

    def value(self, market: bool) -> Decimal:
        return self.market if market else self.cost

    def is_floor(self, market: bool) -> bool:
        """Whether its value, at market or at cost, leaves something it holds out, so it is at
        least what it says: at market a lot with no price, and at either a holding with neither
        a price nor a cost."""
        return bool(self.unvalued) or (market and bool(self.unpriced))


def total(held: Iterable[Held]) -> Held:
    found = Held()
    for each in held:
        found += each
    return found


# -- the parts of a change -------------------------------------------------------------------


class Other(StrEnum):
    """What moved what the statement's accounts hold without being earned from work, earned
    from investments or spent: the parts of "Other" in `Bridge`, each its own line."""

    OTHER_INCOME = "other_income"
    """Income of no other kind (``categories.Kind.OTHER_INCOME``)."""
    NOT_SPENDING = "not_spending"
    """Booked as an expense but kept, not spent, such as a retirement contribution: it left
    these accounts, so it is less held, never spending."""
    OPENING = "opening"
    """Opening balances and adjustments: what an account held before its history in the
    books, a pad, a difference reconciling an imported ledger with a bank; at market value,
    with any gain a holding came in with."""
    UNPLACED = "unplaced"
    """Rows nobody has said what they were yet, which count in no income or spending."""
    OUTSIDE = "outside"
    """Moves to and from accounts outside the statement, at market value with the gain the
    holdings moved carried with them."""
    TAKEN = "taken"
    """At market value: a gain booked as income when a holding was sold, which its value
    already counted. Investment income says it; this takes it back out, so it is not counted
    twice, and market movement says only what prices did."""
    UNPRICED = "unpriced"
    """At market value: what was paid for lots with no price, which no screen values, and
    what a lot was worth when its first price came."""
    REALISED = "realised"
    """At cost: a holding with no lot given up for more or less than its average cost, a gain
    the books did not book as income."""
    ROUNDING = "rounding"
    """What entries leave over within the tolerance beancount balances them to."""
    BEFORE_VALUED = "before_valued"
    """What an account first valued inside the period moved in the lines above before that
    day, taken back out: it is in what it was first valued at (`Bridge.first_valued`), as net
    worth never held the account until then (`bridge`, `over`)."""


class PayBooking(StrEnum):
    """How a statement's books book pay: before tax, with what was withheld beside it in the
    same entry (`GROSS`); as it reached the bank (`NET`, and where there is no pay); or some of
    each (`MIXED`)."""

    GROSS = "gross"
    NET = "net"
    MIXED = "mixed"


@dataclass(frozen=True, slots=True)
class Unreviewed:
    """Of a flow, what rests on rows nobody has checked yet, at their suggested category, and
    the rows nothing says what they were yet, which are in no category at all."""

    rows: int = 0
    income: Decimal = ZERO
    expenses: Decimal = ZERO
    unplaced: int = 0
    unplaced_out: Decimal = ZERO
    unplaced_in: Decimal = ZERO
    spending: Decimal = ZERO
    """Of `expenses`, what is of kind spending."""
    tax: Decimal = ZERO
    """Of `expenses`, what is of kind tax, which is never spending."""
    unplaced_rows_out: int = 0
    """Of the `unplaced` rows, how many took money out that nothing has placed yet."""
    unplaced_left_out: tuple[tuple[str, int], ...] = ()
    """Of the `unplaced` rows, how many are in a currency nothing converts, by that currency:
    counted, but in no amount, as the journal of them says it (`Journal.left_out`)."""


@dataclass(frozen=True, slots=True)
class Flows:
    """What each income and expense account came to over a period, and what else moved what
    the statement's accounts hold, at cost (`at_cost`) and at market value (`at_market`).

    Amounts are signed as a person reads them: income positive when earned, expenses positive
    when paid; each of the others positive when it added to what was held.
    """

    period: Period
    by_account: Mapping[str, Decimal]
    kinds: Mapping[str, Kind]
    at_cost: Mapping[Other, Decimal]
    at_market: Mapping[Other, Decimal]
    marks: Decimal
    """At market value: every posting moved what was held by its value on its day."""
    priced: Decimal
    """At market value: lots first priced in the period, at that price."""
    beside: Decimal
    """At market value: the gap between a mark and what a posting was booked at, in rows that
    neither open, nor move across the edge, nor book a gain, such as a buy a little off the
    day's close. It is what the market did, so it is market movement's."""
    unreviewed: Unreviewed
    unconverted: int
    """Postings with no price to convert them: left out, and the difference if any."""
    later: int = 0
    """Postings booked before anything priced what they are in, converted on their own day at
    the first price there was: said beside the figure, as a stale price is."""
    waiting: Mapping[str, Decimal] = field(default_factory=dict)
    """Of each expense account, what rests on rows nobody has checked yet, at their suggested
    category, signed as `by_account` is: what of `unreviewed.expenses` is that account's."""

    def of_kind(self, kind: Kind) -> Decimal:
        return sum(
            (n for account, n in self.by_account.items() if self.kinds[account] is kind), ZERO
        )

    @property
    def pay(self) -> Decimal:
        """Take-home pay: pay as the books hold it, which is pay as it reached the bank; a
        ledger that books pay before what was withheld from it shows that here, and what was
        withheld under tax."""
        return self.of_kind(Kind.PAY)

    @property
    def tax(self) -> Decimal:
        return self.of_kind(Kind.TAX)

    @property
    def spending(self) -> Decimal:
        return self.of_kind(Kind.SPENDING)

    @property
    def not_spending(self) -> Decimal:
        return self.of_kind(Kind.NOT_SPENDING)

    @property
    def investment_income(self) -> Decimal:
        return self.of_kind(Kind.INVESTMENT_INCOME)

    @property
    def other_income(self) -> Decimal:
        return self.of_kind(Kind.OTHER_INCOME)

    @property
    def saved(self) -> Decimal:
        """Saved from work: take-home pay less tax and spending."""
        return self.pay - self.tax - self.spending

    @property
    def savings_rate(self) -> Decimal | None:
        """Saved from work over pay after tax; None without pay, or with none left after tax,
        since a rate would be invented: a refund with no pay is no pay to save from."""
        after_tax = self.pay - self.tax
        return self.saved / after_tax if self.pay > 0 and after_tax > 0 else None

    @property
    def spending_with_tax(self) -> Decimal:
        """Spending with tax counted in it, for whoever reads tax as money spent."""
        return self.spending + self.tax

    @property
    def savings_rate_with_tax(self) -> Decimal | None:
        """Saved from work over pay, tax counted as spending; None without pay."""
        return self.saved / self.pay if self.pay > 0 else None

    def others(self, market: bool) -> dict[Other, Decimal]:
        """Each part of "Other", at cost or at market value."""
        found = {
            Other.OTHER_INCOME: self.other_income,
            Other.NOT_SPENDING: -self.not_spending,
            **(self.at_market if market else self.at_cost),
        }
        return {key: found.get(key, ZERO) for key in Other}


# -- why it changed ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Bridge:
    """Why what the statement's accounts hold changed over a period, at cost or at market
    value: from `start` through saved from work, investment income, market movement and each
    part of "Other" to `end`. `difference` is whatever is left, shown, never hidden."""

    market: bool
    start: Decimal
    end: Decimal
    saved: Decimal
    investment_income: Decimal
    movement: Decimal | None
    """What prices did to what was held; None at cost."""
    others: Mapping[Other, Decimal]
    first_valued: Decimal = ZERO
    """What the accounts first valued inside the period held at the end of the day each was
    (`Over.first_valued`): in `end`, and in no `start`, as nothing says what they held before."""
    exact: Decimal | None = None
    """For a bridge of written leaves, what the same bridge of the exact books leaves over: the
    only `difference`, so writing each leaf to the cent never makes one; what writing them
    leaves over is `rounded`."""

    @property
    def other(self) -> Decimal:
        return sum(self.others.values(), ZERO)

    @property
    def explained(self) -> Decimal:
        return (
            self.start
            + self.first_valued
            + self.saved
            + self.investment_income
            + (self.movement or ZERO)
            + self.other
        )

    @property
    def difference(self) -> Decimal:
        """What nothing explains, of the books themselves: never what writing leaves left."""
        return self.end - self.explained if self.exact is None else self.exact

    @property
    def rounded(self) -> Decimal:
        """What writing each leaf to its currency's places left over the lines: nothing where
        no leaf is finer than that, and never more than half a unit for each leaf."""
        return self.end - self.explained - self.difference


def movement(
    opening: Held, closing: Held, moved: Flows, first_valued: Held | None = None
) -> Decimal:
    """What prices did to what was held over the period: its market value at the end, less at
    the start and what accounts first valued in it were worth then, less every posting's value
    on its day and each lot's value on its first price, and with what the market made of rows
    booked a little off the day's price."""
    came = first_valued.market if first_valued is not None else ZERO
    return closing.market - opening.market - came - moved.marks - moved.priced + moved.beside


LINED = (Other.OTHER_INCOME, Other.NOT_SPENDING, Other.UNPLACED)
"""The parts of "Other" a statement's lines say as well: income and expenses of other kinds,
and rows not placed yet, which its unreviewed rows count."""


def bridge(
    opening: Held,
    closing: Held,
    moved: Flows,
    *,
    market: bool,
    first_valued: Held | None = None,
    lines: Flows | None = None,
) -> Bridge:
    """Why what was held at the start became what was held at the end. `moved` is what moved
    what was held; `lines`, where it is other, what the statement's lines read, every row of
    every account in scope over the whole period, an account's rows before it was first valued
    among them (`Over.lines`). Saved from work, investment income and the parts of "Other" a
    line of the statement says (`LINED`) are then the lines', and what those earlier rows moved
    in them is taken back out on its own line, `Other.BEFORE_VALUED`, so the change adds up as
    before and says each line as the statement does."""
    told = moved if lines is None else lines
    others = moved.others(market)
    if lines is not None:
        said = lines.others(market)
        before = moved.saved - lines.saved + moved.investment_income - lines.investment_income
        for key in LINED:
            before += others[key] - said[key]
            others[key] = said[key]
        others[Other.BEFORE_VALUED] = before
    return Bridge(
        market=market,
        start=opening.value(market),
        end=closing.value(market),
        saved=told.saved,
        investment_income=told.investment_income,
        movement=movement(opening, closing, moved, first_valued) if market else None,
        others=others,
        first_valued=first_valued.value(market) if first_valued is not None else ZERO,
    )


@dataclass(frozen=True, slots=True)
class Over:
    """A period over a scope some of whose accounts are first valued inside it (`over`)."""

    opening: dict[str, Held]
    """What each account held at the end of the day before the period, of those valued then."""
    closing: dict[str, Held]
    """What each account held at the end of the period, of those valued by then."""
    flows: Flows
    """What moved what was held: each account's rows from the day after it was first valued."""
    lines: Flows
    """What the statement's lines read: every row of every account in scope, over the whole
    period, as the income statement reads them."""
    first_valued: dict[str, Held]
    """Each account first valued inside the period, at what it held at the end of that day."""

    @property
    def came(self) -> Held:
        return total(self.first_valued.values())


def over(
    ledger: Ledger,
    period: Period,
    scope: Collection[str],
    kind: Callable[[str], Kind],
    known_from: Mapping[str, date],
) -> Over:
    """The period over `scope`, where an account in `known_from` is valued only from the end of
    the day it names, which claims nothing about any day before (``books.positioned``, the day a
    brokerage first reported its holdings or an account kept by hand was first counted).

    An account valued from before the period is read as any other; one valued from a day after
    it ends is left out of all of it; and one first valued inside it is in no opening, enters at
    what it held at the end of its day (`Over.first_valued`), and is read with the rest from the
    next day on. So the period is read in spans, each ending on such a day, over the accounts
    valued through all of it, and the spans' flows added up: their sum and what came in this
    way make up the change from the opening to the closing, to the cent."""
    valued = {
        a: known_from[a] if a in known_from and known_from[a] > period.before else None
        for a in scope
        if a not in known_from or known_from[a] <= period.end
    }
    days = sorted({d for d in valued.values() if d is not None})
    spans: list[tuple[Period, frozenset[str]]] = []
    first = period.start
    for last in [*days, period.end]:
        if first <= last:
            inside = frozenset(a for a, d in valued.items() if d is None or d < first)
            spans.append((Period(first, last), inside))
        first = last + timedelta(days=1)
    from_start = frozenset(a for a, d in valued.items() if d is None)
    return Over(
        opening=ledger.held(period.before, from_start),
        closing=ledger.held(period.end, valued.keys()),
        flows=joined(period, [ledger.flows(span, inside, kind) for span, inside in spans]),
        lines=ledger.flows(period, scope, kind),
        first_valued={
            a: total(ledger.held(d, {a}).values()) for a, d in valued.items() if d is not None
        },
    )


def joined(period: Period, parts: Iterable[Flows]) -> Flows:
    """The flows of consecutive spans of `period`, added up into the period's."""
    by_account: defaultdict[str, Decimal] = defaultdict(Decimal)
    kinds: dict[str, Kind] = {}
    cost: defaultdict[Other, Decimal] = defaultdict(Decimal)
    market: defaultdict[Other, Decimal] = defaultdict(Decimal)
    marks = priced = beside = ZERO
    waiting = Unreviewed()
    resting: defaultdict[str, Decimal] = defaultdict(Decimal)
    unconverted = later = 0
    for part in parts:
        for account, amount in part.by_account.items():
            by_account[account] += amount
        kinds.update(part.kinds)
        for other, amount in part.at_cost.items():
            cost[other] += amount
        for other, amount in part.at_market.items():
            market[other] += amount
        marks += part.marks
        priced += part.priced
        beside += part.beside
        u = part.unreviewed
        waiting = Unreviewed(
            waiting.rows + u.rows,
            waiting.income + u.income,
            waiting.expenses + u.expenses,
            waiting.unplaced + u.unplaced,
            waiting.unplaced_out + u.unplaced_out,
            waiting.unplaced_in + u.unplaced_in,
            waiting.spending + u.spending,
            waiting.tax + u.tax,
            waiting.unplaced_rows_out + u.unplaced_rows_out,
            _left_out(waiting.unplaced_left_out, u.unplaced_left_out),
        )
        for account, amount in part.waiting.items():
            resting[account] += amount
        unconverted += part.unconverted
        later += part.later
    kept = {a: n for a, n in sorted(by_account.items()) if n != 0}
    return Flows(
        period=period,
        by_account=kept,
        kinds={a: kinds[a] for a in kept},
        at_cost=dict(cost),
        at_market=dict(market),
        marks=marks,
        priced=priced,
        beside=beside,
        unreviewed=waiting,
        unconverted=unconverted,
        later=later,
        waiting={a: n for a, n in sorted(resting.items()) if n != 0},
    )


# -- the ledger, as one recompute reads it once ----------------------------------------------


@dataclass(frozen=True, slots=True)
class _Leg:
    """A balance-sheet posting, as the ledger read it."""

    account: str
    commodity: str
    units: Decimal
    weight: Decimal | None
    """What it weighs in the operating currency: what the entry balances by, at its day."""
    cost: Decimal | None
    """What it moved its position's cost by."""
    mark: Decimal | None
    """What it is worth at its day's price; None for a holding with no price yet."""
    lot: bool = False
    """Whether it reduces a lot: what of its mark is over its cost is a gain the books may
    book as income, which its value already held."""


@dataclass(frozen=True, slots=True)
class _Event:
    """One entry, or the part of it that balances in one currency: a part in a currency
    nothing priced on its day is read on the day it is first priced."""

    day: date
    accounts: frozenset[str]
    legs: tuple[_Leg, ...]
    others: tuple[tuple[str, Decimal | None], ...]
    flag: str
    first: bool
    """Whether it is the entry's first part, which counts the entry once."""
    later: int = 0
    """How many of its postings were converted at a later day's first price."""

    @property
    def opens(self) -> bool:
        return any(root(a) == "Equity" and a not in WAITING for a, _ in self.others)

    @property
    def earns(self) -> bool:
        return any(root(a) == "Income" for a, _ in self.others)


class _Running:
    """A running total that changes on some days, read as the total over any span of days."""

    __slots__ = ("days", "totals")

    def __init__(self) -> None:
        self.days: array[int] = array("l")
        self.totals: list[Decimal] = []

    def add(self, day: int, amount: Decimal) -> None:
        last = self.totals[-1] if self.totals else ZERO
        if self.days and self.days[-1] == day:
            self.totals[-1] = last + amount
        else:
            self.days.append(day)
            self.totals.append(last + amount)

    def at(self, day: int) -> Decimal:
        index = bisect_right(self.days, day)
        return self.totals[index - 1] if index else ZERO

    def over(self, after: int, through: int) -> Decimal:
        return self.at(through) - self.at(after)


@dataclass(slots=True)
class _Signature:
    """Every entry that moves exactly these balance-sheet accounts, added up by day."""

    accounts: frozenset[str]
    sums: dict[tuple[str, ...], _Running] = field(default_factory=dict)

    def add(self, key: tuple[str, ...], day: int, amount: Decimal) -> None:
        if amount == 0:
            return
        self.sums.setdefault(key, _Running()).add(day, amount)

    def over(self, key: tuple[str, ...], after: int, through: int) -> Decimal:
        found = self.sums.get(key)
        return found.over(after, through) if found is not None else ZERO

    @property
    def others(self) -> list[str]:
        return [key[1] for key in self.sums if key[0] == "o"]

    @property
    def booked(self) -> set[str]:
        """Every account its entries post to beside the balance sheet: each one an amount was
        weighed on (`others`), and each a row books to whatever it comes to, one in a currency
        nothing converts among them (``("n", flag, *booked)``, `Ledger._count`)."""
        found = set(self.others)
        for key in self.sums:
            if key[0] == "n":
                found.update(key[2:])
        return found


@dataclass(slots=True)
class _Position:
    units: Decimal = ZERO
    cost: Decimal | None = ZERO
    days: array[int] = field(default_factory=lambda: array("l"))
    unit_history: list[Decimal] = field(default_factory=list)
    cost_history: list[Decimal | None] = field(default_factory=list)

    def note(self, day: int) -> None:
        if self.days and self.days[-1] == day:
            self.unit_history[-1], self.cost_history[-1] = self.units, self.cost
        else:
            self.days.append(day)
            self.unit_history.append(self.units)
            self.cost_history.append(self.cost)

    def at(self, day: int) -> tuple[Decimal, Decimal | None]:
        index = bisect_right(self.days, day)
        return (
            (self.unit_history[index - 1], self.cost_history[index - 1]) if index else (ZERO, ZERO)
        )


class Ledger:
    """The books, read once, so a statement over any accounts and days is a few lookups."""

    def __init__(self, prices: Prices, currency: str) -> None:
        self.prices = prices
        self.currency = currency
        self._signatures: dict[frozenset[str], _Signature] = {}
        self._positions: dict[tuple[str, str], _Position] = {}
        self._first: dict[str, date] = {}
        self._leaves = False
        self._moved: dict[int, list[tuple[str, Decimal | None, Decimal | None]]] = {}
        """Each entry's balance-sheet legs by its place in the books, with what each moved at
        cost and at market value, as every figure here weighs it (`moved`)."""

    def written(self) -> Ledger:
        """The same books, read as a statement writes them: every leaf, one account's holding
        of one commodity on a day or one account's money under one line over a period, written
        once to the currency's places (``amounts.leaf``), so every sum of leaves is as written.
        The books themselves stay exact, which is what says whether a change adds up."""
        found = copy(self)
        found._leaves = True
        return found

    def _leaf(self, amount: Decimal) -> Decimal:
        return leaf(amount, self.currency) if self._leaves else amount

    @classmethod
    def read(cls, entries: Iterable[Directive], prices: Prices, currency: str) -> Ledger:
        ledger = cls(prices, currency)
        events = sorted(ledger._parts(entries), key=lambda pair: pair[0])
        for (_, _), part in events:
            ledger._book(*part)
        return ledger

    # Reading entries into the parts that balance in one currency.

    def _parts(
        self, entries: Iterable[Directive]
    ) -> Iterator[tuple[tuple[date, int], tuple[Transaction, list[Posting], date, bool, int]]]:
        order = 0
        for place, entry in enumerate(entries):
            if not isinstance(entry, Transaction):
                continue
            groups: defaultdict[str, list[Posting]] = defaultdict(list)
            for posting in entry.postings:
                groups[weight(posting, entry).currency].append(posting)
            first = True
            for postings in groups.values():
                order += 1
                yield (entry.date, order), (entry, postings, entry.date, first, place)
                first = False

    def _rate(self, commodity: str, day: date) -> Decimal | None:
        """What one of `commodity` was worth on `day`: its latest price on or before it."""
        if commodity == self.currency:
            return Decimal(1)
        return self.prices.price(commodity, day, self.currency)

    def _converted(self, commodity: str, day: date) -> tuple[Decimal | None, bool]:
        """The rate an amount in `commodity` is converted at on `day`, and whether it is a
        later day's: an amount booked before anything priced it is converted at its first
        price, on its own day, and the figure says so (`Flows.later`)."""
        return converted(self.prices, commodity, day, self.currency)

    def moved(self, place: int, within: Collection[str], *, market: bool) -> Decimal:
        """What the entry at `place` in the books moved the accounts in `within`, as the
        statements weigh it: at cost, money at itself and a holding at what its units cost, a
        lot at its own and one with no lot at the average its account gave up; at market value,
        a holding at its day's price, and at cost where nothing prices it. So a security moved
        in kind across a statement's edge is a row of what moved, never an opening."""
        found = Decimal(0)
        for account, at_cost, at_market in self._moved.get(place, ()):
            value = at_market if market else at_cost
            if account in within and value is not None:
                found += value
        return found

    def _book(
        self,
        entry: Transaction,
        postings: list[Posting],
        day: date,
        first: bool,
        place: int = -1,
    ) -> None:
        ordinal = day.toordinal()
        legs_in = [p for p in postings if is_balance_sheet(p.account)]
        converted = {id(p): self._weighs(p, entry, day) for p in postings}
        weights: dict[int, Decimal | None] = {key: w for key, (w, _) in converted.items()}
        later = sum(1 for _, late in converted.values() if late)
        splits = self._splits(entry, postings, legs_in)
        if splits:
            weights = dict.fromkeys(weights, ZERO)
        # What holdings with no lot gave up, by commodity, for holdings moved into others.
        pool: defaultdict[str, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
        moved: list[tuple[Posting, _Position, Decimal | None]] = []
        given: Decimal | None
        lots: set[int] = set()
        for posting in legs_in:
            amount = units(posting, entry)
            held = self._positions.setdefault((posting.account, amount.currency), _Position())
            bare = posting.cost is None and amount.currency != self.currency
            reducing = held.units != 0 and (held.units > 0) != (amount.number > 0)
            if reducing and posting.cost is not None:
                lots.add(id(posting))
            if splits:
                # A split changes units and nothing else: no leg gives up or takes on cost.
                moved.append((posting, held, ZERO))
            elif bare and reducing and held.cost is not None:
                given = held.cost * amount.number / held.units
                pool[amount.currency][0] += -amount.number
                pool[amount.currency][1] += -given
                moved.append((posting, held, given))
            else:
                moved.append((posting, held, None))
        legs: list[_Leg] = []
        for posting, held, given in moved:
            amount = units(posting, entry)
            weighs = weights[id(posting)]
            cost: Decimal | None
            if given is not None:
                cost = given
            elif posting.cost is None and amount.currency != self.currency and amount.number > 0:
                # A holding with no lot, moved in from another account in the same entry,
                # keeps what it cost there; anything more costs what it weighs.
                units_left, cost_left = pool[amount.currency]
                taken = min(units_left, amount.number)
                carried = cost_left * taken / units_left if units_left else ZERO
                pool[amount.currency] = [units_left - taken, cost_left - carried]
                rest = amount.number - taken
                if rest == 0:
                    cost = carried
                elif weighs is None:
                    cost = None
                else:
                    cost = carried + weighs * rest / amount.number
            else:
                cost = weighs
            held.units += amount.number
            held.cost = None if held.cost is None or cost is None else held.cost + cost
            if held.units == 0 and not splits:
                held.cost = ZERO
            held.note(ordinal)
            rate = self._rate(amount.currency, day)
            mark = ZERO if splits else (None if rate is None else amount.number * rate)
            legs.append(
                _Leg(
                    posting.account,
                    amount.currency,
                    amount.number,
                    weighs,
                    cost,
                    mark,
                    id(posting) in lots,
                )
            )
            if amount.currency != self.currency and amount.currency not in self._first:
                found = self.prices.first(amount.currency, self.currency)
                if found is not None:
                    self._first[amount.currency] = found
        others = tuple(
            (p.account, weights[id(p)]) for p in postings if not is_balance_sheet(p.account)
        )
        event = _Event(
            day,
            # Whether an entry crosses the statement's edge is the whole entry's to say, in
            # every currency it moves, as the journal of a statement's rows reads it.
            frozenset(p.account for p in entry.postings if is_balance_sheet(p.account)),
            tuple(legs),
            others,
            entry.flag or "*",
            first,
            later,
        )
        if legs:
            self._file(event)
        if first:
            self._count(entry, day)
        self._moved.setdefault(place, []).extend(
            (
                leg.account,
                leg.cost if leg.cost is not None else leg.weight,
                leg.mark if leg.mark is not None else leg.weight,
            )
            for leg in legs
        )

    def _weighs(
        self, posting: Posting, entry: Transaction, day: date
    ) -> tuple[Decimal | None, bool]:
        weighs = weight(posting, entry)
        rate, late = self._converted(weighs.currency, day)
        if rate is None or weighs.number is None:
            return None, False
        return weighs.number * rate, late

    def _splits(self, entry: Transaction, postings: list[Posting], legs: list[Posting]) -> bool:
        """Whether a part is a split of a holding with no lot: in one commodity, with no lot
        and no price, it changes units and nothing else. It is one of two shapes alone. Either
        it takes the old position out of an account and puts the new one in the same account;
        or it adds units to, or takes some but not all units from, accounts that each already
        hold that commodity, against equity accounts every one of which is named for a split
        (`split_equity`), as `Equity:Splits`. Anything else, against any other equity account
        and in either direction, came from somewhere or went somewhere, and is an opening at
        what it was worth; so is every entry a `pad` made, whatever account it pads from."""
        if entry.flag == PADDED:
            return False
        commodities = {units(p, entry).currency for p in postings}
        if len(commodities) != 1 or self.currency in commodities:
            return False
        if any(p.cost is not None or p.price is not None for p in postings):
            return False
        by_account: defaultdict[str, set[bool]] = defaultdict(set)
        for posting in legs:
            by_account[posting.account].add(units(posting, entry).number > 0)
        if any(signs == {True, False} for signs in by_account.values()):
            return True
        equity = [p.account for p in postings if root(p.account) == "Equity"]
        if not legs or not equity or len(equity) + len(legs) != len(postings):
            return False
        if not all(split_equity(account) for account in equity):
            return False
        (commodity,) = commodities
        changed: defaultdict[str, Decimal] = defaultdict(lambda: ZERO)
        for posting in legs:
            changed[posting.account] += units(posting, entry).number
        for account, change in changed.items():
            held = self._positions.get((account, commodity), _Position()).units
            # Nothing left to carry the cost, or more taken than was held: not a split.
            if held == 0 or (held > 0) != (held + change > 0) or held + change == 0:
                return False
        return True

    def _count(self, entry: Transaction, day: date) -> None:
        """Count `entry` once: whether anyone has checked it, whether anything of it waits to
        be placed, and money out among that, and by every income and expense account it books
        to (`rows`). Never once a part, as a row split across currencies is still one row.
        Filed under the whole entry's balance-sheet accounts, as the journal of a statement's
        rows keeps or leaves out the whole entry."""
        accounts = frozenset(p.account for p in entry.postings if is_balance_sheet(p.account))
        if not accounts or not a_row(entry, self.prices, self.currency):
            # Only a row of the journal is counted, by the one rule the journal keeps them by.
            return
        signature = self._signatures.setdefault(accounts, _Signature(accounts))
        on = day.toordinal()
        if entry.flag == "!":
            signature.add(("rows",), on, Decimal(1))
        waiting = [p for p in entry.postings if p.account in WAITING]
        if waiting:
            signature.add(("prow",), on, Decimal(1))
        if any(_out(p) for p in waiting):
            signature.add(("prow-out",), on, Decimal(1))
        booked = sorted({p.account for p in entry.postings if root(p.account) in ROWS_ROOTS})
        if booked:
            signature.add(("n", entry.flag or "*", *booked), on, Decimal(1))
        if waiting and not any(
            self._weighs(p, entry, day)[0] is not None
            for p in entry.postings
            if is_balance_sheet(p.account)
        ):
            # Waiting in a currency nothing converts: counted, and in no amount.
            signature.add(("unplaced-left", weight(waiting[0], entry).currency), on, Decimal(1))

    def _file(self, event: _Event) -> None:
        signature = self._signatures.setdefault(event.accounts, _Signature(event.accounts))
        day = event.day.toordinal()
        add = signature.add
        weights = [leg.weight for leg in event.legs] + [w for _, w in event.others]
        known = [w for w in weights if w is not None]
        add(("unconverted",), day, Decimal(len(weights) - len(known)))
        if len(known) == len(weights):
            add(("rounding",), day, sum(known, ZERO))
        add(("later",), day, Decimal(event.later))
        for leg in event.legs:
            a = leg.account
            # A gap at an opening is the opening's; one on a lot given up for a gain booked as
            # income is a gain its value already held; any other, a buy off the day's close,
            # a dividend reinvested, a split of lots, is what the market did.
            kind = "open" if event.opens else "earn" if leg.lot and event.earns else "beside"
            if leg.weight is not None:
                add(("w", a), day, leg.weight)
                if leg.cost is not None:
                    add(("cost-w", a), day, leg.cost - leg.weight)
                if leg.mark is not None:
                    add(("mark", a), day, leg.mark)
                    add(("mark-w", kind, a), day, leg.mark - leg.weight)
                else:
                    add(("unpriced", a), day, leg.weight)
        for account, weighs in event.others:
            if weighs is not None:
                add(("o", account), day, weighs)
        if event.flag == "!":
            # What rests on it, by account, of every part, as a row split across currencies
            # rests on each of its categories alike: each account's a leaf, so every sum of it
            # is written as its leaves are, and what is said by kind, a recompute decides.
            for account, weighs in event.others:
                if weighs is not None and root(account) in ROWS_ROOTS:
                    add(("unreviewed-o", account), day, weighs)
        # Each income account with the expense accounts of its entry, so whether pay was
        # booked before tax, with a tax posting beside it as a payslip books one, is a
        # recompute's to say (`pay_booking`), which knows what kind each account is.
        paid = tuple(sorted({a for a, _ in event.others if root(a) == "Expenses"}))
        for income_account in {a for a, _ in event.others if root(a) == "Income"}:
            add(("with", income_account, *paid), day, Decimal(1))
        # What nobody has placed yet, by the account it waits against and which way it went:
        # each a leaf, as what rests on unchecked rows is.
        for account, weighs in event.others:
            if account in WAITING and weighs is not None and weighs > 0:
                add(("unplaced-out", account), day, weighs)
            elif account in WAITING and weighs is not None and weighs < 0:
                add(("unplaced-in", account), day, -weighs)

    # Asking it.

    def pay_booking(self, scope: Collection[str], kind: Callable[[str], Kind]) -> PayBooking:
        """How the entries read in full over `scope` book pay, over all their history: every
        pay posting beside a tax posting in its entry, as a payslip that books pay before
        what was withheld does; none; or some of each. All history, so every period and every
        column of the scope's statements call pay one thing."""
        inside = frozenset(scope)
        found = {
            any(kind(e) is Kind.TAX for e in key[2:])
            for accounts, signature in self._signatures.items()
            if accounts and accounts <= inside
            for key in signature.sums
            if key[0] == "with" and kind(key[1]) is Kind.PAY
        }
        if found == {True}:
            return PayBooking.GROSS
        return PayBooking.MIXED if True in found else PayBooking.NET

    def books_to(self, scope: Collection[str]) -> frozenset[str]:
        """Every income and expense account that an entry read in full over `scope` posts to,
        at any time and whatever it comes to: one refunded to nothing is still booked to, and
        so is one in a currency nothing converts."""
        inside = frozenset(scope)
        return frozenset(
            other
            for accounts, signature in self._signatures.items()
            if accounts and accounts <= inside
            for other in signature.booked
            if root(other) in ("Income", "Expenses")
        )

    def first_day(self, scope: Collection[str] | None) -> date | None:
        """The first day any account in `scope` moved, or any account at all."""
        days = [
            date.fromordinal(p.days[0])
            for (account, _), p in self._positions.items()
            if (scope is None or account in scope) and p.days
        ]
        return min(days, default=None)

    def held(self, day: date, scope: Collection[str]) -> dict[str, Held]:
        """What each account in `scope` held at the end of `day`. One holding nothing is not
        in it."""
        ordinal = day.toordinal()
        found: dict[str, Held] = {}
        for (account, commodity), position in self._positions.items():
            if account not in scope:
                continue
            quantity, cost = position.at(ordinal)
            if quantity == 0:
                continue
            held = self._value(commodity, quantity, cost, day)
            found[account] = found[account] + held if account in found else held
        return found

    def _value(self, commodity: str, quantity: Decimal, cost: Decimal | None, day: date) -> Held:
        """One account's holding of one commodity on `day`: a leaf, each figure of it written
        once to the currency's places where the books are read as written (`written`), so
        whatever an account, a group or net worth sums of leaves is what is written beside it."""
        written = self._leaf

        if commodity == self.currency:
            return Held(written(quantity), written(quantity))
        price = self.prices.price(commodity, day, self.currency)
        if cost is None:
            if price is None:
                return Held(unvalued=frozenset({commodity}), securities=True)
            # Nothing said what it cost; it costs what it is worth, as Holdings has no cost.
            worth = written(quantity * price)
            return Held(worth, worth, securities=True)
        if price is None:
            return Held(written(cost), ZERO, unpriced=frozenset({commodity}), securities=True)
        priced = self.prices.day(commodity, day, self.currency)
        stale = priced is not None and missed_sessions(priced, day) > STALE_AFTER_MISSED_SESSIONS
        return Held(
            written(cost),
            written(quantity * price),
            priced=priced,
            stale=int(stale),
            securities=True,
        )

    def flows(self, period: Period, scope: Collection[str], kind: Callable[[str], Kind]) -> Flows:
        """Every income and expense account's money over `period`, and what else moved what
        the accounts in `scope` hold, read as the module says."""
        inside_scope = frozenset(scope)
        after, through = period.before.toordinal(), period.end.toordinal()
        by_account: defaultdict[str, Decimal] = defaultdict(Decimal)
        cost: defaultdict[Other, Decimal] = defaultdict(Decimal)
        market: defaultdict[Other, Decimal] = defaultdict(Decimal)
        marks = beside = ZERO
        counts: defaultdict[str, Decimal] = defaultdict(Decimal)
        resting: defaultdict[str, Decimal] = defaultdict(Decimal)
        unplaced: defaultdict[tuple[str, bool], Decimal] = defaultdict(Decimal)
        left: defaultdict[str, int] = defaultdict(int)
        for accounts, signature in self._signatures.items():
            inside = accounts & inside_scope
            if not inside:
                continue

            def over(*key: str, signature: _Signature = signature) -> Decimal:
                return signature.over(key, after, through)

            others = signature.others
            counts["unconverted"] += over("unconverted")
            counts["later"] += over("later")
            rounding = over("rounding")
            cost[Other.ROUNDING] += rounding
            market[Other.ROUNDING] += rounding
            marks += sum((over("mark", a) for a in inside), ZERO)
            market[Other.UNPRICED] -= sum((over("unpriced", a) for a in inside), ZERO)
            gaps = {k: sum((over("mark-w", k, a) for a in inside), ZERO) for k in _KINDS}
            given = sum((over("cost-w", a) for a in inside), ZERO)
            if not accounts <= inside_scope:
                # Across the edge: one amount, whatever the entries were for.
                edge = -sum((over("o", o) for o in others), ZERO)
                edge -= sum((over("w", a) for a in accounts - inside_scope), ZERO)
                cost[Other.OUTSIDE] += edge + given
                market[Other.OUTSIDE] += edge + sum(gaps.values(), ZERO)
                continue
            for other in others:
                amount = over("o", other)
                if root(other) in ("Income", "Expenses"):
                    by_account[other] += -amount if root(other) == "Income" else amount
                elif other in WAITING:
                    cost[Other.UNPLACED] -= amount
                    market[Other.UNPLACED] -= amount
                else:
                    cost[Other.OPENING] -= amount
                    market[Other.OPENING] -= amount
            cost[Other.REALISED] += given
            market[Other.OPENING] += gaps["open"]
            market[Other.TAKEN] += gaps["earn"]
            beside += gaps["beside"]
            for key in ("rows", "prow", "prow-out"):
                counts[key] += over(key)
            for summed in signature.sums:
                if summed[0] == "unplaced-left":
                    left[summed[1]] += int(over(*summed))
            for other in others:
                resting[other] += over("unreviewed-o", other)
                unplaced[other, True] += over("unplaced-out", other)
                unplaced[other, False] += over("unplaced-in", other)
        priced = self._priced(period, inside_scope)
        market[Other.UNPRICED] += priced

        # Each account's money over the period, and each other line, is a leaf: written once
        # to the currency's places where the books are read as written (`written`).
        written = self._leaf

        kept = {a: written(n) for a, n in sorted(by_account.items()) if written(n) != 0}
        # What rests on unchecked rows, each account's a leaf, signed as `by_account` is, and
        # every figure of it the sum of its leaves as written (``amounts.written_sum``).
        leaves = {
            a: written(-n if root(a) == "Income" else n)
            for a, n in sorted(resting.items())
            if written(n) != 0
        }

        def rests(top: str, kinds: Collection[Kind] = tuple(Kind)) -> Decimal:
            return sum((n for a, n in leaves.items() if root(a) == top and kind(a) in kinds), ZERO)

        def waits(out: bool) -> Decimal:
            return sum((written(n) for (_, o), n in unplaced.items() if o is out), ZERO)

        return Flows(
            period=period,
            by_account=kept,
            kinds={account: kind(account) for account in kept},
            at_cost={line: written(n) for line, n in cost.items()},
            at_market={line: written(n) for line, n in market.items()},
            marks=written(marks),
            priced=priced,
            beside=written(beside),
            unreviewed=Unreviewed(
                int(counts["rows"]),
                rests("Income"),
                rests("Expenses"),
                int(counts["prow"]),
                waits(True),
                waits(False),
                rests("Expenses", {Kind.SPENDING}),
                rests("Expenses", {Kind.TAX}),
                int(counts["prow-out"]),
                tuple(sorted((c, n) for c, n in left.items() if n)),
            ),
            unconverted=int(counts["unconverted"]),
            later=int(counts["later"]),
            waiting={a: n for a, n in leaves.items() if root(a) == "Expenses"},
        )

    def rows(
        self, period: Period, scope: Collection[str], *, unreviewed: bool = False
    ) -> dict[str, int]:
        """How many entries read in full over `scope` in `period` book to each income and
        expense account, each entry once however many times it books to one; with
        `unreviewed`, only those nobody has checked yet. The rows a statement's line of one
        category opens onto, counted."""
        found: defaultdict[str, int] = defaultdict(int)
        for booked, n in self._counted(period, scope, unreviewed=unreviewed):
            for account in booked:
                found[account] += n
        return dict(found)

    def rows_of(
        self,
        period: Period,
        scope: Collection[str],
        categories: Collection[str],
        *,
        unreviewed: bool = False,
    ) -> int:
        """How many entries read in full over `scope` in `period` book to any of
        `categories`: each once, however many of them it books to, as the journal narrowed to
        them lists it once."""
        wanted = frozenset(categories)
        return sum(
            n
            for booked, n in self._counted(period, scope, unreviewed=unreviewed)
            if wanted.intersection(booked)
        )

    def _counted(
        self, period: Period, scope: Collection[str], *, unreviewed: bool
    ) -> Iterator[tuple[tuple[str, ...], int]]:
        """Each set of income and expense accounts entries read in full over `scope` book to,
        with how many did in `period` (`_count`)."""
        inside_scope = frozenset(scope)
        after, through = period.before.toordinal(), period.end.toordinal()
        for accounts, signature in self._signatures.items():
            if not accounts or not accounts <= inside_scope:
                continue
            for key, running in signature.sums.items():
                if key[0] != "n" or (unreviewed and key[1] != "!"):
                    continue
                n = int(running.over(after, through))
                if n:
                    yield key[2:], n

    def _priced(self, period: Period, scope: frozenset[str]) -> Decimal:
        """Lots in `scope` first priced inside the period, at that first price: until then
        they were not valued."""
        found = ZERO
        for (account, commodity), position in self._positions.items():
            first = self._first.get(commodity)
            if account not in scope or first is None or not period.start <= first <= period.end:
                continue
            quantity, _ = position.at(first.toordinal() - 1)
            price = self.prices.price(commodity, first, self.currency)
            if quantity and price is not None:
                # What one holding was first valued at: a leaf, as any value of it is.
                found += self._leaf(quantity * price)
        return found


SPLIT_WORDS = frozenset({"split", "splits", "stocksplit", "stocksplits"})
"""The words an equity account is named for a split by, each a whole word of its name as
``hearth.categories`` reads them, which separates `Equity:StockSplit`, `Equity:Stock-Split` and
`Equity:Reverse-Splits` into words of their own. Never part of a word: `Equity:Splitwise`,
`Equity:Splitting-Bills` and `Equity:Unsplit` are named for no split, and units moved against
an equity account named for nothing here are an opening."""
PADDED = "P"
"""The flag beancount gives an entry a `pad` made."""


def split_equity(account: str) -> bool:
    """Whether an equity account is named for a split, by `SPLIT_WORDS`."""
    return root(account) == "Equity" and any(
        word in SPLIT_WORDS for word in category_words(account)
    )


def money_of(entry: Transaction, prices: Prices, currency: str) -> dict[int, Decimal]:
    """What each posting of `entry` that is money moved, in `currency`: one in it at its units;
    one in another currency, held at no cost, by what it weighs (its units, or the price it was
    booked at), converted at that currency's rate on the entry's day (`converted`), and kept
    exact. Keyed by the posting's identity; a lot held at its cost, which moves no money a row
    can say, or money with no rate at all, is not in it."""
    found: dict[int, Decimal] = {}
    for p in entry.postings:
        held = units(p, entry)
        if held.number is None:
            continue
        if held.currency == currency:
            found[id(p)] = held.number
            continue
        if isinstance(p.cost, Cost):
            continue
        # What it weighs: money at its units, or at the price it was booked at, `@` and `@@`
        # alike, converted at that currency's rate.
        weighs = weight(p, entry)
        rate, _ = converted(prices, weighs.currency, entry.date, currency)
        if rate is not None and weighs.number is not None:
            # The same number, without the places the rate's own digits add on.
            found[id(p)] = (weighs.number * rate).normalize()
    return found


def unconverted(entry: Transaction) -> tuple[str, dict[int, Decimal]] | None:
    """For an entry no balance-sheet posting of which is money of the books' currency, the one
    other currency its money is in, which nothing converts, and what each posting in it moved,
    at its units: told as it is, never converted and never summed. None for one in no such
    currency, or in more than one."""
    found: dict[str, dict[int, Decimal]] = {}
    for p in entry.postings:
        held = units(p, entry)
        if held.number is None or weight(p, entry).currency != held.currency:
            continue
        found.setdefault(held.currency, {})[id(p)] = held.number
    moving = {
        each
        for each, moved in found.items()
        if any(is_balance_sheet(p.account) and id(p) in moved for p in entry.postings)
    }
    if len(moving) != 1:
        return None
    (each,) = moving
    return each, found[each]


def a_row(entry: Transaction, prices: Prices, currency: str) -> bool:
    """Whether the journal tells `entry` as a row: it moves money on a balance-sheet account,
    in `currency` or one that converts into it (`money_of`), or in the one other currency
    nothing converts (`unconverted`). A security moved in kind at its cost alone moves none,
    so it is no row. The one rule the journal keeps rows by and the statements' ledger counts
    them by, so a count of rows is always what its journal lists."""
    money = money_of(entry, prices, currency)
    if any(is_balance_sheet(p.account) and id(p) in money for p in entry.postings):
        return True
    other = unconverted(entry)
    return other is not None and any(
        is_balance_sheet(p.account) and id(p) in other[1] for p in entry.postings
    )


def _left_out(*counted: Iterable[tuple[str, int]]) -> tuple[tuple[str, int], ...]:
    """How many rows each currency leaves out, added up."""
    found: defaultdict[str, int] = defaultdict(int)
    for each in counted:
        for currency, n in each:
            found[currency] += n
    return tuple(sorted(found.items()))


def _out(posting: Posting) -> bool:
    """Whether a posting against Review's waiting accounts says money went out: a debit."""
    return posting.units is not None and (posting.units.number or ZERO) > 0


ROWS_ROOTS = frozenset({"Income", "Expenses"})
"""The roots whose accounts each row is counted by (`Ledger.rows`): its categories."""

_KINDS = ("open", "earn", "beside")


def weight(posting: Posting, entry: Transaction) -> Amount:
    """What a posting weighs: its cost, its price, or its units, as beancount balances it."""
    amount = units(posting, entry)
    cost, price = posting.cost, posting.price
    if isinstance(cost, Cost) and isinstance(cost.number, Decimal):
        return Amount(amount.number * cost.number, cost.currency)
    if isinstance(price, Amount) and isinstance(price.number, Decimal):
        return Amount(amount.number * price.number, price.currency)
    return Amount(amount.number, amount.currency)


def read(entries: Iterable[Directive], prices: Prices, currency: str) -> Ledger:
    """The books, read once (``books.compute`` keeps it)."""
    return Ledger.read(entries, prices, currency)
