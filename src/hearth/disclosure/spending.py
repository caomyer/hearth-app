"""Spending, as one viewer may see it: a month of their statements' own figures, by category,
set against the usual month (``docs/spending.md``).

It reads exactly what the viewer's statements read (``hearth.disclosure.statements``): the
parts of the household they may see in full, decided once, before any figure, and nothing
else. Every figure is the statements' own: spending is ``Flows.spending``, saved is
``Flows.saved``, each category one account's money over one span, a leaf written once
(``Ledger.written``), and every total the sum of its leaves as written. Nothing is worked out
again here but which spans to read, and the mean of months the books hold in full.
"""

import calendar
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from hearth.amounts import written_sum
from hearth.categories import Kind
from hearth.disclosure.common import Household
from hearth.disclosure.grouping import Placed
from hearth.disclosure.statements import (
    FEWEST_USUAL,
    USUAL_MONTHS,
    Period,
    Scope,
    covered,
    ledger,
    pay_label,
    period_of,
    scope,
    taxed,
    usual_leaf,
    usual_months,
)
from hearth.months import Month
from hearth.names import labelled
from hearth.reports.statements import Flows

__all__ = ["FEWEST_USUAL", "USUAL_MONTHS", "Category", "Column", "Spending", "spending"]


@dataclass(frozen=True, slots=True)
class Column:
    """One calendar month of the twelve: its days, the books' figures over them, and over its
    first days alone, through the day of the month the month asked has reached."""

    month: Month
    period: Period
    partial: bool
    """Whether it is not over: the month asked, while the books' own day is in it, its last day
    among them, as that day has not passed yet."""
    covered: bool
    """Whether the books hold every day of it in full for every part of the scope that can
    move income or spending (`statements.covered`)."""
    usual: bool
    """Whether it is one the usual month is the mean of: a month before the one asked that the
    books hold in full."""
    flows: Flows
    by_day: Flows | None
    """Its days through the day of the month the month asked has reached, when that month is
    not over; None when it is, as a whole month is then set against whole months."""


@dataclass(frozen=True, slots=True)
class Category:
    """One income or expense category over the month asked and each of the twelve."""

    name: str
    """Its ledger name, which narrows the journal to it."""
    label: str
    parent: str
    """The ledger name of the branch it is beneath, as the books name it: `Expenses` for one
    at the top, so the app can indent it under its branch."""
    amount: Decimal
    rows: int
    """How many rows book to it in the month asked, each once, however split."""
    waiting: Decimal
    """What of `amount` rests on rows nobody has checked yet, at their suggested category."""
    waiting_rows: int
    months: tuple[Decimal, ...]
    """Its money in each of the twelve months, in their order; the last is `amount`."""


@dataclass(frozen=True, slots=True)
class Kept:
    """Money out that is not spending, of one kind: its categories, its money and its rows."""

    categories: tuple[str, ...]
    amount: Decimal
    rows: int


@dataclass(frozen=True, slots=True)
class Spending:
    currency: str
    """The books' own, which every figure is in and written to."""
    month: Month
    period: Period
    scope: Scope
    covered: bool
    taxed: bool
    pay_label: str
    flows: Flows
    """The month asked, as the statements read it, every leaf to the cent."""
    columns: tuple[Column, ...]
    """The twelve months, oldest first, the month asked last."""
    categories: tuple[Category, ...]
    """Every spending category any of the twelve months books to, in the books' own order of
    names, so each comes beneath its branch."""
    every: tuple[Category, ...]
    """Every income and expense category any of the twelve months books to, of every kind, in
    the books' own order of names: `categories` among them (``hearth.disclosure.categories``)."""
    spending_categories: tuple[str, ...]
    """Every spending category of the twelve months, for the journal: one ask for every
    spending figure, which books nothing to those a span does not."""
    pay_categories: tuple[str, ...]
    tax: Kept
    not_spending: Kept
    tax_categories: tuple[str, ...] = ()
    """Every tax category of the twelve months, as `spending_categories` is: what each month's
    figures of tax lead to, whichever month books to which."""
    not_spending_categories: tuple[str, ...] = ()
    """Every category of the twelve months not counted as spending, as `tax_categories`."""
    groups: tuple[Placed, ...] = ()
    """Its spending categories by the household's groups and order (``disclosure.grouping``),
    where the household's acts were read; each group's money is its categories' as written."""
    moved: Decimal = Decimal(0)
    """What moved between accounts the statement reads, the journal's own sum of those rows
    (`journal.Show.MOVED`): a move nets to nothing, so it is no line of any statement."""
    moves: int = 0
    moved_left_out: tuple[tuple[str, int], ...] = ()
    """How many moves `moved` leaves out, by the currency each is in: money nothing converts,
    as the journal of those rows says it (`Journal.left_out`), never left out silently."""

    @property
    def so_far(self) -> bool:
        """Whether the month asked is not over by the books' own day."""
        return self.columns[-1].partial

    @property
    def through(self) -> int | None:
        """The day of the month "by this day" means, while the month asked is not over."""
        return self.period.end.day if self.so_far else None

    @property
    def usual(self) -> tuple[int, ...]:
        """The columns the usual month is the mean of; none when fewer than `FEWEST_USUAL`."""
        found = tuple(i for i, column in enumerate(self.columns) if column.usual)
        return found if len(found) >= FEWEST_USUAL else ()

    def usual_month(self) -> Decimal | None:
        """The usual month of spending: its categories' usual months as written, added up
        (`amounts.written_sum`), so it is the sum of the figures listed beneath it. None
        while there is no usual month."""
        return self.usual_sum(self.categories)

    def usual_sum(self, among: Iterable[Category]) -> Decimal | None:
        """The usual month of `among` together: the sum of each one's usual month as written."""
        if not self.usual:
            return None
        found = [self.usual_of(c.months) for c in among]
        return written_sum((n for n in found if n is not None), self.currency)

    def usual_by_day(self) -> Decimal | None:
        """The usual month by this day: the spending categories' usual months by this day as
        written, added up, as `usual_month` adds up their whole months; so it is never more
        than the usual month while no category is refunded after the day, and is it once every
        usual month's rows have fallen. None while the month asked is over, or there is no
        usual month."""
        if not self.so_far or not self.usual:
            return None
        found = [self.category_by_day(c) for c in self.categories]
        return written_sum((n for n in found if n is not None), self.currency)

    def by_day_of(self, category: Category) -> tuple[Decimal, ...] | None:
        """A category's money in each of the twelve months through the day of the month the
        month asked has reached, each a leaf; None while the month asked is over."""
        if not self.so_far:
            return None
        found = [
            c.by_day.by_account.get(category.name, Decimal(0)) for c in self.columns if c.by_day
        ]
        return tuple(found) if len(found) == len(self.columns) else None

    def category_by_day(self, category: Category) -> Decimal | None:
        """A category's usual month by this day: the mean of its money through the day over
        the usual months, written once (`amounts.leaf`)."""
        days = self.by_day_of(category)
        if days is None or not self.usual:
            return None
        return usual_leaf([days[i] for i in self.usual], self.currency)

    def category_usual(self, category: Category) -> Decimal | None:
        """A category's usual month: the mean of its own months, a leaf written once
        (`amounts.leaf`), which every usual month above it adds up."""
        return usual_leaf([category.months[i] for i in self.usual], self.currency)

    def usual_of(self, months: Sequence[Decimal]) -> Decimal | None:
        """The usual month of a figure, by its money in each of the twelve months: their mean
        over the months the usual month is the mean of; None when there is no usual month."""
        return _mean([months[i] for i in self.usual])


def _mean(amounts: Sequence[Decimal]) -> Decimal | None:
    """The mean of `amounts`, exactly as far as a decimal carries it; None of nothing."""
    return sum(amounts, Decimal(0)) / len(amounts) if amounts else None


def last_day(month: Month) -> date:
    return date(month.year, month.month, calendar.monthrange(month.year, month.month)[1])


def first_day(month: Month) -> date:
    return date(month.year, month.month, 1)


def spending(h: Household, month: Month | None) -> Spending:
    """The month asked, the books' own month unless told, over the viewer's statement scope.

    A month the viewer's statements could not be asked for, one after the books' own day or
    before the year their statements begin in, is not there (`statements.period_of`)."""
    s = scope(h)
    today = h.books.as_of
    asked = month or Month.of(today)
    period = period_of(h, s, first_day(asked), last_day(asked))
    books = ledger(h).written()
    kind = h.books.kind
    months = [asked]
    for _ in range(USUAL_MONTHS):
        months.insert(0, months[0].previous())
    # The month is over only once its last day has passed for the books' own day: on that
    # day it is still so far, set against the usual month by this day.
    so_far = asked == Month.of(today)
    through = period.end.day if so_far else None
    # The one definition of which months a usual month is the mean of (`usual_months`).
    usual = {span.start for span in usual_months(h, s, asked)}
    columns = []
    for m in months:
        span = period if m == asked else Period(first_day(m), last_day(m))
        early = None
        if through is not None:
            # The same day of an earlier month, or its last where it is shorter.
            end = date(m.year, m.month, min(through, last_day(m).day))
            early = books.flows(Period(span.start, end), s.ledger, kind)
        whole = covered(h, s, span)
        columns.append(
            Column(
                month=m,
                period=span,
                partial=so_far and m == asked,
                covered=whole,
                usual=first_day(m) in usual,
                flows=books.flows(span, s.ledger, kind),
                by_day=early,
            )
        )
    flows = columns[-1].flows

    # Every category the twelve months book to, a row refunded to nothing among them, as
    # the statements keep a category booked to whatever it comes to (`Ledger.books_to`).
    span = Period(columns[0].period.start, period.end)
    booked = set(books.rows(span, s.ledger)) | {a for c in columns for a in c.flows.by_account}

    def of_kind(kind_of: Kind, among: Iterable[str]) -> tuple[str, ...]:
        return tuple(sorted(a for a in set(among) if kind(a) is kind_of))

    spent = of_kind(Kind.SPENDING, booked)
    rows = books.rows(period, s.ledger)
    waiting = books.rows(period, s.ledger, unreviewed=True)
    every = tuple(
        Category(
            name=name,
            label=labelled(name),
            parent=name.rsplit(":", 1)[0],
            amount=flows.by_account.get(name, Decimal(0)),
            rows=rows.get(name, 0),
            waiting=flows.waiting.get(name, Decimal(0)),
            waiting_rows=waiting.get(name, 0),
            months=tuple(c.flows.by_account.get(name, Decimal(0)) for c in columns),
        )
        for name in sorted(booked)
    )

    # Of the month asked, every category booked to, whatever it comes to.
    month_booked = set(rows) | set(flows.by_account)

    def kept(found: Kind, amount: Decimal) -> Kept:
        names = of_kind(found, month_booked)
        return Kept(names, amount, books.rows_of(period, s.ledger, names) if names else 0)

    return Spending(
        currency=h.books.currency,
        month=asked,
        period=period,
        scope=s,
        covered=columns[-1].covered,
        taxed=taxed(h, s),
        pay_label=pay_label(h, s),
        flows=flows,
        columns=tuple(columns),
        categories=tuple(c for c in every if c.name in spent),
        every=every,
        spending_categories=spent,
        pay_categories=of_kind(Kind.PAY, month_booked),
        tax=kept(Kind.TAX, flows.tax),
        not_spending=kept(Kind.NOT_SPENDING, flows.not_spending),
        tax_categories=of_kind(Kind.TAX, booked),
        not_spending_categories=of_kind(Kind.NOT_SPENDING, booked),
    )
