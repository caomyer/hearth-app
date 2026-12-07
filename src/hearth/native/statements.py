"""The statement screens: what each is asked with, and how its view is written for the app.

Each is written from ``Disclosure``'s statement views and nothing else, which read only the
parts the viewer may see in full (``hearth.disclosure.statements``). What an ask is given is
read strictly here; whether the viewer may see what it reads is never decided here.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from hearth import amounts
from hearth.books import CURRENCY
from hearth.categories import Kind
from hearth.disclosure import Disclosure
from hearth.disclosure.journal import ByRows, Exchanged, Opening, Show, Since, Within
from hearth.disclosure.statements import (
    LABELS,
    BalanceSheet,
    Bridge,
    Columns,
    Grouped,
    Held,
    IncomeStatement,
    Line,
    Node,
    Other,
    Period,
    Scope,
    SheetRow,
    Summary,
    Total,
    Unreviewed,
    Valuing,
    Years,
    share,
)
from hearth.native import leads
from hearth.native.common import DAY, Answer, Around, Given, Malformed, only, row_amount, text_in
from hearth.native.common import day as _day
from hearth.native.common import quantity as _ratio

VALUATIONS = {"market": True, "cost": False}
"""How holdings are valued: at the latest price on or before the day, or at what they cost."""


@dataclass(frozen=True, slots=True)
class Asked:
    """What a statement was asked for: which days, how holdings are valued, and for the
    income statement, how its period is split."""

    start: date | None
    end: date | None
    market: bool = True
    by: Columns = Columns.MONTH


def _money(value: Decimal | None) -> str | None:
    """An amount of money in the books' currency, to its places, half to the even, never "-0"
    (``amounts.money``): the books are kept in dollars (`books.CURRENCY`), and what prices make
    of a fraction of a share is finer than any amount is ever booked."""
    return None if value is None else amounts.money_text(value, CURRENCY)


def _days(given: Given) -> tuple[date | None, date | None]:
    start, end = _day_in(given, "from"), _day_in(given, "to")
    if start is not None and end is not None and start > end:
        raise Malformed
    return start, end


def _day_in(given: Given, key: str) -> date | None:
    value = given.get(key)
    if value is None and key not in given:
        return None
    if not isinstance(value, str) or not DAY.fullmatch(value):
        raise Malformed
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Malformed from None


def _valued(given: Given) -> bool:
    valuation = text_in(given, "valuation", 16)
    if valuation is None:
        return True
    if valuation not in VALUATIONS:
        raise Malformed
    return VALUATIONS[valuation]


def read_valued(given: Given) -> Asked:
    """A summary or balance sheet: `from`, `to` and `valuation`."""
    only(given, frozenset({"from", "to", "valuation"}))
    start, end = _days(given)
    return Asked(start, end, _valued(given))


def read_columns(given: Given) -> Asked:
    """An income statement: `from`, `to` and `columns`."""
    only(given, frozenset({"from", "to", "columns"}))
    start, end = _days(given)
    by = text_in(given, "columns", 16)
    if by is not None and by not in {c.value for c in Columns}:
        raise Malformed
    return Asked(start, end, by=Columns(by) if by is not None else Columns.MONTH)


def read_years(given: Given) -> Asked:
    """Year by year: `valuation` alone."""
    only(given, frozenset({"valuation"}))
    return Asked(None, None, _valued(given))


def summary_screen(view: Disclosure, asked: object, _around: Around) -> Answer:
    assert isinstance(asked, Asked)  # noqa: S101 - read by `read_valued`
    found = view.statement_summary(asked.start, asked.end, market=asked.market)
    return _summary(found, asked.market)


def income_statement_screen(view: Disclosure, asked: object, around: Around) -> Answer:
    assert isinstance(asked, Asked)  # noqa: S101 - read by `read_columns`
    return _income(view.income_statement(asked.start, asked.end, asked.by, around.conn))


def balance_sheet_screen(view: Disclosure, asked: object, _around: Around) -> Answer:
    assert isinstance(asked, Asked)  # noqa: S101 - read by `read_valued`
    found = view.balance_sheet(asked.start, asked.end, market=asked.market)
    ids = _accounts(found.assets, found.liabilities)
    period = found.period
    costs = {(a, day): view.at_cost(a, day) for a in ids for day in (period.before, period.end)}
    return _sheet(
        found,
        {a: view.opening(a) for a in ids},
        costs,
        {a: view.exchanged(a) for a in ids},
    )


def _accounts(*rows: SheetRow) -> list[str]:
    """The id of every account the rows hold, beneath them."""
    return [
        found
        for row in rows
        for found in ([row.account.id] if row.account is not None else _accounts(*row.children))
    ]


def years_screen(view: Disclosure, asked: object, _around: Around) -> Answer:
    assert isinstance(asked, Asked)  # noqa: S101 - read by `read_years`
    return _years(view.years(market=asked.market))


def period_answer(period: Period) -> Answer:
    return {"from": _day(period.start), "to": _day(period.end)}


def scope_answer(scope: Scope, taxed: bool) -> Answer:
    return {
        "parts": [part.name for part in scope.refs],
        "without": [part.name for part in scope.without],
        "leaves_out": scope.leaves_out or None,
        "awaiting": len(scope.unknown),
        # Whether the scope's books hold any tax, so counting it as spending changes anything.
        "taxed": taxed,
    }


def _valuing(valuing: Valuing) -> Answer:
    return {
        "priced_on": _day(valuing.priced_on),
        "unpriced": list(valuing.unpriced),
        "unvalued": list(valuing.unvalued),
        "stale": valuing.stale,
        # Amounts booked before anything priced them, converted at the first price there was.
        "later": valuing.later,
    }


@dataclass(frozen=True, slots=True)
class UnreviewedRows:
    """What a statement's unreviewed figures lead to: the rows nobody has reviewed of its days,
    by the categories each figure counts."""

    asks: leads.Asks
    days: leads.Days
    spending: tuple[str, ...]
    tax: tuple[str, ...]
    not_spending: tuple[str, ...]

    @classmethod
    def of(cls, asks: leads.Asks, lines: Sequence[Line], days: leads.Days) -> UnreviewedRows:
        kinds = {line.key: line.categories for line in lines}
        return cls(
            asks,
            days,
            kinds.get("spending", ()),
            kinds.get("tax", ()),
            kinds.get("not_spending", ()),
        )

    def lead(self, negated: bool, **narrowed: object) -> Answer:
        asked: Answer = {"within": leads.STATEMENTS, "show": "unreviewed", **narrowed}
        return self.asks.rows(asked, days=self.days, negated=negated)

    def kind(self, categories: tuple[str, ...]) -> Answer:
        if not categories:
            return leads.of()
        return self.lead(True, categories=list(categories))

    def figures(self) -> Answer:
        return {
            "rows": self.lead(False),
            "income": self.lead(False, category="Income"),
            "expenses": self.lead(True, category="Expenses"),
            "spending": self.kind(self.spending),
            "tax": self.kind(self.tax),
            "spending_with_tax": self.kind(tuple(sorted({*self.spending, *self.tax}))),
            "not_spending": self.kind(self.not_spending),
            # The rows nothing has placed yet, each by the part of it not placed: money out,
            # which the journal says as less held, and money in.
            "unplaced": self.lead(False, show=Show.UNPLACED.value),
            "unplaced_out": self.lead(True, show=Show.UNPLACED_OUT.value),
            "unplaced_in": self.lead(False, show=Show.UNPLACED_IN.value),
        }


def unreviewed_answer(found: Unreviewed, figures: UnreviewedRows | None = None) -> Answer:
    told: Answer = {} if figures is None else leads.told(figures.figures())
    return {
        **told,
        "rows": found.rows,
        "income": _money(found.income),
        "expenses": _money(found.expenses),
        # Of expenses, by kind, and spending with tax in it, each worked out here so the app
        # says whichever its switch asks for and adds nothing up.
        "spending": _money(found.spending),
        "tax": _money(found.tax),
        "spending_with_tax": _money(found.spending + found.tax),
        "not_spending": _money(found.expenses - found.spending - found.tax),
        "unplaced": found.unplaced,
        "unplaced_out": _money(found.unplaced_out),
        "unplaced_in": _money(found.unplaced_in),
        # How many of the rows not placed are in a currency nothing converts, by currency:
        # counted in `unplaced`, in neither amount, as the journal of them says it.
        "unplaced_left_out": [{"currency": c, "rows": n} for c, n in found.unplaced_left_out],
    }


def _line(line: Line, figures: Answer | None = None) -> Answer:
    """A line, with what each of its figures is made of (`leads`), where `figures` says."""
    # A savings rate is a ratio, never money.
    write = _ratio if line.key == "savings_rate" else _money
    found: Answer = {
        "key": line.key,
        "label": line.label,
        "now": write(line.now),
        "before": write(line.before),
        # Of money, the change as its two figures are written, so it is their difference.
        "change": (
            _ratio(line.change)
            if write is _ratio or line.now is None or line.before is None
            else _money(_cents(line.now) - _cents(line.before))
        ),
        "share": _ratio(share(line.now, line.before)),
        "tone": line.tone.value,
        "categories": list(line.categories),
        "total": line.total,
        "depth": line.depth,
    }
    if figures is not None:
        found["leads"] = figures
    return found


EXPENSE_LINES = frozenset({"tax", "spending", "not_spending"})
"""The lines that count money spent, which the journal says as money out."""


def _spent(key: str) -> bool:
    return key in EXPENSE_LINES or key.startswith("spending:")


@dataclass(frozen=True, slots=True)
class _Lines:
    """What a summary's lines lead to: their days, and the lines a line is made of."""

    asks: leads.Asks
    here: tuple[str | int, ...]
    lines: tuple[Line, ...]

    def at(self, index: int, field: str) -> str:
        return leads.pointer(*self.here, index, field)

    def categories(self, line: Line) -> tuple[str, ...]:
        """The categories whose rows a line adds up: its own, or saved from work's, which is
        pay less tax and spending."""
        if line.key != "saved":
            return line.categories
        made = {
            c
            for other in self.lines
            if other.key in {"pay", "tax", "spending"}
            for c in other.categories
        }
        return tuple(sorted(made))

    def of(self, key: str, field: str) -> str | None:
        found = next((i for i, other in enumerate(self.lines) if other.key == key), None)
        return None if found is None else self.at(found, field)

    def figures(self, index: int) -> Answer:
        line = self.lines[index]
        found: Answer = {}
        for field, days in (("now", leads.PERIOD), ("before", leads.AGAINST)):
            if (line.now if field == "now" else line.before) is None:
                continue
            found[field] = self._lead(line, field, days)
        if line.change is not None:
            found["change"] = leads.of(
                self.at(index, "now"), self.at(index, "before"), by="difference"
            )
        if share(line.now, line.before) is not None:
            found["share"] = leads.of(
                self.at(index, "change"), self.at(index, "before"), by="ratio"
            )
        return found

    def _lead(self, line: Line, field: str, days: str) -> Answer:
        if line.key == "savings_rate":
            # Saved over pay less tax; with tax counted as spending, over pay.
            over = ("saved", "pay") if "with_tax" in self.here else ("saved", "pay", "tax")
            made = [self.of(key, field) for key in over]
            return leads.of(*(m for m in made if m is not None), by="ratio")
        categories = self.categories(line)
        if not categories:
            # Nothing booked to it either period: it is the sum of nothing.
            return leads.of()
        asked = {"within": leads.STATEMENTS, "categories": list(categories)}
        return self.asks.rows(asked, days=days, negated=_spent(line.key))


def _lines_of(lines: Sequence[Line], asks: leads.Asks, *here: str) -> list[Answer]:
    told = _Lines(asks, here, tuple(lines))
    return [_line(line, told.figures(i)) for i, line in enumerate(lines)]


def _net_worth(line: Line, period: Period, market: bool) -> Answer:
    """Net worth at the end of the period against its start: the balance sheet of the period."""
    figures: Answer = {}
    if line.now is not None:
        figures["now"] = leads.sheet(period.start, period.end, market=market, at="end")
    if line.before is not None:
        figures["before"] = leads.sheet(period.start, period.end, market=market, at="start")
    if line.change is not None:
        figures["change"] = leads.of("/net_worth/now", "/net_worth/before", by="difference")
    if share(line.now, line.before) is not None:
        figures["share"] = leads.of("/net_worth/change", "/net_worth/before", by="ratio")
    return _line(line, figures)


@dataclass(frozen=True, slots=True)
class _Bridge:
    """What why net worth changed leads to: each line the journal's rows of exactly that line
    over the period, within the statement, each by the part of it the line counts; saved from
    work, investment income and the parts of "Other" a line of the summary says by that line's
    categories, and the rows not placed by what the journal narrows to them. The openings, and
    the moves across the statement's edge, are each told apart: what openings brought in, which
    no row is, and what the journal's rows moved, the adjustments and the moves across."""

    asks: leads.Asks
    lines: tuple[Line, ...]
    rows_of: Mapping[Other, Decimal]
    """Of the openings and of the moves across the edge, what the journal's rows of each moved
    over the period, exactly as it adds them up (`Summary.adjusted`, `Summary.crossed`)."""
    market: bool = True
    """Whether the statement values at market, as the moves across its edge are then valued."""

    def rows(self, **narrowed: object) -> Answer:
        return self.asks.rows({"within": leads.STATEMENTS, **narrowed}, days=leads.PERIOD)

    def categories(self, *keys: str) -> Answer:
        found = sorted({c for line in self.lines if line.key in keys for c in line.categories})
        return self.rows(categories=found) if found else leads.of()

    def other(self, key: Other) -> Answer:
        match key:
            case Other.OTHER_INCOME | Other.NOT_SPENDING:
                return self.categories(key.value)
            case Other.UNPLACED:
                return self.rows(show=Show.UNPLACED.value)
            case Other.OPENING | Other.OUTSIDE:
                return leads.of(leads.relative(0, "opened"), leads.relative(0, "moved"))
            case Other.ROUNDING:
                return leads.why(leads.Why.ROUNDING)
        # What prices made: a gain its value already held, lots no price values, a holding
        # given up for more or less than it cost.
        return leads.why(leads.Why.PRICES)

    def apart(self, key: Other, amount: Decimal) -> Answer:
        """The openings' line, or the moves across the edge, told apart: what the journal's
        rows of it moved, exactly as they add up, and what openings brought in, which no row is,
        the rest of the line as it is written."""
        if key not in self.rows_of:
            return {"leads": {"amount": self.other(key)}}
        moved = self.rows_of[key]
        rows = (
            self.rows(show=Show.ADJUSTMENTS.value)
            if key is Other.OPENING
            else self.asks.rows(
                {"within": Within.ACROSS.value, "valuation": "market" if self.market else "cost"},
                days=leads.PERIOD,
            )
        )
        return {
            # Money the journal's rows moved, which is to the cent as every row is.
            "opened": _money(amount - moved),
            "moved": _money(moved),
            "leads": {
                "amount": self.other(key),
                "opened": leads.why(leads.Why.OPENING),
                "moved": rows,
            },
        }


def _why(
    found: Bridge | None,
    period: Period,
    market: bool,
    late: Sequence[str] = (),
    bridged: _Bridge | None = None,
) -> Answer | None:
    if found is None:
        return None
    # Each figure to the cent, and the lines add up to the end as written: what is left of
    # the cents over the lines is in the one that is itself what is left, market movement at
    # market value, and at cost the rounding the books allow.
    others = {key: _cents(amount) for key, amount in found.others.items()}
    end, difference = _cents(found.end), _cents(found.difference)
    lines = [_cents(found.start), _cents(found.first_valued), _cents(found.saved)]
    lines.append(_cents(found.investment_income))
    movement = None
    if found.movement is not None:
        movement = end - difference - sum(lines, Decimal(0)) - sum(others.values(), Decimal(0))
    else:
        rest = sum((v for k, v in others.items() if k is not Other.ROUNDING), Decimal(0))
        others[Other.ROUNDING] = end - difference - sum(lines, Decimal(0)) - rest
    figures: Answer = {
        "start": leads.sheet(period.start, period.end, market=market, at="start", without=late),
        "end": leads.sheet(period.start, period.end, market=market, at="end"),
        "first_valued": leads.why(leads.Why.FIRST_VALUED) if late else leads.of(),
    }
    if found.movement is not None:
        figures["market"] = leads.why(leads.Why.PRICES)
    if bridged is not None:
        figures["saved"] = bridged.categories("pay", "tax", "spending")
        figures["investment_income"] = bridged.categories("investment_income")
        figures["other"] = leads.of(
            *(leads.pointer("why", "others", i, "amount") for i in range(len(others)))
        )
        made = ["start", "first_valued", "saved", "investment_income"]
        made += ["market"] if found.movement is not None else []
        figures["difference"] = leads.of(
            *(leads.pointer("why", at) for at in ["end", *made, "other"]), by="difference"
        )
    return {
        **leads.told(figures),
        "start": _money(found.start),
        # What the accounts first valued inside the period held the day each was, which no
        # start claims: the summary's `late` names them.
        "first_valued": _money(found.first_valued),
        "saved": _money(found.saved),
        "investment_income": _money(found.investment_income),
        "market": _money(movement),
        "other": _money(sum(others.values(), Decimal(0))),
        "others": [
            {
                "key": key.value,
                "label": LABELS[key],
                "amount": _money(amount),
                # What rows before a first valuation moved in the lines, which what the
                # account was first valued at holds.
                **(
                    {"leads": {"amount": leads.why(leads.Why.FIRST_VALUED) if late else leads.of()}}
                    if key is Other.BEFORE_VALUED
                    else {}
                    if bridged is None
                    else bridged.apart(key, amount)
                ),
            }
            for key, amount in others.items()
        ],
        "end": _money(end),
        "difference": _money(difference),
    }


def _cents(value: Decimal) -> Decimal:
    written = _money(value)
    assert written is not None  # noqa: S101 - written from an amount
    return Decimal(written)


def _figures(line: Line) -> dict[str, Decimal | None]:
    return {
        "now": line.now,
        "before": line.before,
        "change": line.change,
        "share": share(line.now, line.before),
    }


def _headline(line: Line, lines: Sequence[Line], *here: str) -> Answer:
    """A headline line, which is the same figure as the line of its key below it."""
    index = next(i for i, other in enumerate(lines) if other.key == line.key)
    figures: Answer = {
        field: leads.of(leads.pointer(*here, index, field))
        for field, value in _figures(line).items()
        if value is not None
    }
    return _line(line, figures)


def _summary(found: Summary, market: bool) -> Answer:
    period, against = found.period, found.against
    with_tax = found.with_tax
    asks = leads.Asks()
    return {
        "period": period_answer(period),
        "against": period_answer(against),
        "valuation": "market" if market else "cost",
        "covered": found.covered,
        "against_covered": found.against_covered,
        "scope": scope_answer(found.scope, found.taxed),
        "net_worth": _net_worth(found.net_worth, period, market),
        "savings_rate": _headline(found.savings_rate, found.lines, "lines"),
        "spending": _headline(found.spending, found.lines, "lines"),
        # Saved from work, the statements' own: pay less tax and spending.
        "saved": _headline(_saved(found.lines), found.lines, "lines"),
        "market": _money(found.market),
        "lines": _lines_of(found.lines, asks, "lines"),
        # The same three with tax counted as spending, each worked out by the engine; null
        # when the scope holds no tax, as they would be the same.
        "with_tax": (
            {
                "spending": _headline(with_tax.spending, with_tax.lines, "with_tax", "lines"),
                "savings_rate": _headline(
                    with_tax.savings_rate, with_tax.lines, "with_tax", "lines"
                ),
                "lines": _lines_of(with_tax.lines, asks, "with_tax", "lines"),
            }
            if with_tax is not None
            else None
        ),
        "why": _why(
            found.bridge,
            period,
            market,
            [a.id for a in found.late],
            _Bridge(
                asks,
                found.lines,
                {Other.OPENING: found.adjusted, Other.OUTSIDE: found.crossed},
                market,
            ),
        ),
        # Each part the statement is without whose total is shared with the viewer: what that
        # total changed by over the period, one figure of no parts, which leads to no rows but
        # says why (`shared_total`); null where the books hold nothing to say it by.
        "shared": [
            {
                **leads.told(
                    {"change": leads.why(leads.Why.SHARED_TOTAL)} if change is not None else {}
                ),
                "name": part.name,
                "change": _money(change),
            }
            for part, change in found.shared
        ],
        "valuing": _valuing(found.valuing),
        "unreviewed": unreviewed_answer(
            found.unreviewed, UnreviewedRows.of(asks, found.lines, leads.PERIOD)
        ),
        # Net worth at least this much: it leaves out holdings with no price.
        "is_floor": found.floor,
        # Accounts whose holdings are known only from inside the period, which net worth's
        # start is without, and why it changed takes in on `valued_from`, the day each was
        # first valued, told as `late` is, to whoever's statements read the account.
        "late": [account.name for account in found.late],
        "valued_from": [
            {"account": account.name, "day": _day(day)}
            for account, day in zip(found.late, found.valued_from, strict=True)
        ],
        **leads.told({"market": leads.why(leads.Why.PRICES)} if found.market is not None else {}),
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.found,
    }


def _saved(lines: Sequence[Line]) -> Line:
    """Saved from work, the line of the summary that says it."""
    return next(line for line in lines if line.key == "saved")


def _node(node: Node, asks: leads.Asks) -> Answer:
    """A row of the tree: each cell the rows booked to it or beneath it over its column's days,
    its total over the period's; its usual month, its own account's usual month and its
    children's added up, and its own account's, the mean of its money in the usual months."""
    asked = {"category": node.name, "within": leads.STATEMENTS}
    spent = node.name.split(":")[0] == "Expenses"
    figures: Answer = {
        "cells": asks.rows(asked, days=leads.COLUMN, negated=spent),
        "total": asks.rows(asked, days=leads.PERIOD, negated=spent),
    }
    if node.usual is not None:
        made = [leads.relative(0, "children", i, "usual") for i in range(len(node.children))]
        if node.own_usual is not None:
            made.insert(0, leads.relative(0, "own_usual"))
        figures["usual"] = leads.of(*made)
    if node.own_usual is not None:
        # What its own months lead to is asked after every other figure's (`_own_months`), so
        # the asks every other figure names keep their places.
        figures["own_usual"] = leads.of(
            *(leads.relative(0, "own_months", i) for i in range(len(node.own_months))),
            by="mean",
        )
    return {
        "name": node.name,
        "label": node.label,
        "kind": node.kind.value if node.kind is not None else None,
        "cells": [_money(cell) for cell in node.cells],
        "total": _money(node.total),
        # Its usual month, as the spending screen's is (``docs/spending.md``): null while
        # there is none.
        "usual": _money(node.usual),
        "own_usual": _money(node.own_usual),
        "own_months": [_money(n) for n in node.own_months],
        "children": [_node(child, asks) for child in node.children],
        "leads": figures,
    }


def _own_months(told: Any, node: Node, asks: leads.Asks) -> None:
    """Each row's own money in the usual months, leading to its rows of each, asked after every
    figure an income statement told before it said a usual month, so theirs keep their places
    in `asks`."""
    if node.own_usual is not None:
        mine = {"categories": [node.name], "within": leads.STATEMENTS}
        spent = node.name.split(":")[0] == "Expenses"
        told["leads"]["own_months"] = asks.rows(mine, days=leads.USUAL, negated=spent)
    for child, written in zip(node.children, told["children"], strict=True):
        _own_months(written, child, asks)


def _total(found: Total, asks: leads.Asks) -> Answer:
    """A figure by kind, each cell the rows of its categories over its column's days."""
    asked = {"categories": list(found.categories), "within": leads.STATEMENTS}
    figures = (
        {
            "cells": asks.rows(asked, days=leads.COLUMN, negated=True),
            "total": asks.rows(asked, days=leads.PERIOD, negated=True),
        }
        if found.categories
        else {"cells": leads.of(), "total": leads.of()}
    )
    return {
        "key": found.key,
        "label": found.label,
        "cells": [_money(cell) for cell in found.cells],
        "total": _money(found.total),
        "categories": list(found.categories),
        **leads.told(figures),
    }


def _grouped(found: Grouped, asks: leads.Asks) -> Answer:
    """A group of categories, each cell its categories' rows over its column's days, money out
    turned to read as spent."""
    group = found.placed
    asked = {"categories": list(group.names), "within": leads.STATEMENTS}
    spent = group.section.value != "income"
    figures = (
        {
            "cells": asks.rows(asked, days=leads.COLUMN, negated=spent),
            "total": asks.rows(asked, days=leads.PERIOD, negated=spent),
        }
        if group.names
        else {"cells": leads.of(), "total": leads.of()}
    )
    return {
        **leads.told(figures),
        "section": group.section.value,
        "name": group.key,
        "label": group.label,
        "made": group.made,
        "categories": list(group.names),
        "cells": [_money(cell) for cell in found.cells],
        "total": _money(found.total),
    }


def _of_kind(node: Node, kind: str) -> tuple[str, ...]:
    """Every category of the tree of `kind`."""
    mine = (node.name,) if node.kind is not None and node.kind.value == kind else ()
    return mine + tuple(c for child in node.children for c in _of_kind(child, kind))


def _income_rows(asks: leads.Asks, found: IncomeStatement, days: leads.Days) -> UnreviewedRows:
    by = {total.key: total.categories for total in found.totals}
    return UnreviewedRows(
        asks,
        days,
        by.get("spending", ()),
        by.get("tax", ()),
        _of_kind(found.expenses, "not-spending"),
    )


def _income(found: IncomeStatement) -> Answer:
    period = found.period
    asks = leads.Asks()
    told: Answer = {
        "period": period_answer(period),
        "columns_by": found.by.value,
        "covered": found.covered,
        "scope": scope_answer(found.scope, found.taxed),
        "columns": [
            {
                **period_answer(column.period),
                "partial": column.partial,
                "unreviewed": unreviewed_answer(
                    column.unreviewed, _income_rows(asks, found, leads.COLUMN)
                ),
            }
            for column in found.columns
        ],
        # The months each row's usual month is the mean of, of the month the period ends in:
        # none while the books hold fewer than three of them in full.
        "usual": {"months": [period_answer(p) for p in found.usual]},
        "income": _node(found.income, asks),
        "expenses": _node(found.expenses, asks),
        "net": {
            "cells": [_money(n) for n in found.net],
            "total": _money(found.net_total),
            "leads": {
                "cells": leads.of("/income/cells", "/expenses/cells", by="difference"),
                "total": leads.of("/income/total", "/expenses/total", by="difference"),
            },
        },
        # Spending without tax, tax, and spending with tax, by column: by kind, not by the tree.
        "totals": [_total(each, asks) for each in found.totals],
        # Every category by section and by the household's groups, in its order: each group
        # its categories' rows over its column's days.
        "groups": [_grouped(each, asks) for each in found.groups],
        "unreviewed": unreviewed_answer(found.unreviewed, _income_rows(asks, found, leads.PERIOD)),
        "later": found.later,
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.found,
    }
    for top in ("income", "expenses"):
        _own_months(told[top], getattr(found, top), asks)
    return told


@dataclass(frozen=True, slots=True)
class _Held:
    """What a balance sheet row's figures on one day lead to, every pointer relative to the
    object they are in, so a row reads the same wherever it is."""

    on: date
    market: bool
    account: str | None
    children: tuple[str, ...]
    """Where the figures it adds up are, for a group or a total."""
    since: date | None = None
    """The day an account's history begins, when that is inside the period."""
    opening: Opening | None = None
    """An account's opening, as its page says it (`Disclosure.opening`)."""
    cost: ByRows | None = None
    """What an account held at cost that day, told apart as its journal tells it
    (`Disclosure.at_cost`)."""
    exchanged: Exchanged = ()
    """What changing other money for its own moved an account by that no row holds
    (`Disclosure.exchanged`)."""
    currency: str = CURRENCY

    def figures(self, held: Held, paid: Decimal | None, asks: leads.Asks) -> Answer:
        value = self._value(held, paid)
        found: Answer = {"value": value} if value is not None else {}
        if paid is not None:
            if not held.securities:
                # Money costs what it is.
                found["cost"] = leads.of(leads.relative(0, "value"))
            elif self.account is None:
                found["cost"] = leads.of(*(f"{c}/cost" for c in self.children))
            elif self.cost is not None:
                # What it opened with, which no row is, and what its rows moved at cost, from
                # the entries that bought its lots.
                found["cost"] = leads.of(leads.relative(0, "opened"), leads.relative(0, "moved"))
                found["opened"] = leads.why(leads.Why.OPENING)
                found["moved"] = asks.rows(
                    {"account": self.account, "cost": True},
                    days=leads.days(self.cost.since, self.cost.until),
                )
            if not held.unpriced and self.market:
                at = (leads.relative(0, "value"), leads.relative(0, "cost"))
                found["gain"] = leads.of(*at, by="difference")
            elif not held.unpriced:
                # At cost, its value is its cost: the gain is what prices make of it over that.
                found["gain"] = leads.why(leads.Why.PRICES)
        return found

    def _value(self, held: Held, paid: Decimal | None) -> Answer | None:
        if self.account is None:
            return leads.of(*(f"{c}/value" for c in self.children))
        if held.securities:
            # What a brokerage holds is worth what prices say; at cost, what its lots cost,
            # where its lots say what all of it cost, and what prices make of anything they do
            # not say the cost of.
            if not self.market and paid is not None and _cents(held.cost) == _cents(paid):
                return leads.of(leads.relative(0, "cost"))
            return leads.why(leads.Why.PRICES)
        if self.since is not None and self.on < self.since:
            # Before its history began it held nothing the books know of.
            return leads.of()
        opening = self.opening
        if opening is not None and self.on >= opening.day:
            return leads.balance(
                self.account, self.on, self.exchanged, lambda n: row_amount(n, self.currency)
            )
        if opening is not None and opening.since is Since.DIFFERENCE:
            # Before a carried account's cut-over: its imported ledger's own figure.
            return leads.why(leads.Why.LEDGER)
        if opening is not None and opening.since is None:
            # Before its opening the books hold nothing of it.
            return leads.of()
        if held == Held():
            # The books hold nothing of it that day, as an account holding securities bought
            # only later, whose page tells no opening: the sum of nothing.
            return leads.of()
        return leads.why(leads.Why.NOT_KNOWN)


def _held(
    held: Held | None,
    paid: Decimal | None,
    market: bool,
    asks: leads.Asks,
    figures: _Held | None = None,
) -> Answer | None:
    """What a row held: its value as asked, and what it cost by its lots with the gain not
    yet realised over that, as Holdings says them; null where nothing says what it cost. Of an
    account holding securities, its cost told apart: what it `opened` with, which no row is,
    and what its rows `moved` at cost; null for anything else."""
    if held is None:
        return None
    apart = (
        figures.cost
        if figures is not None and figures.account is not None and held.securities
        else None
    )
    told = apart is not None and paid is not None
    return {
        **leads.told({} if figures is None else figures.figures(held, paid, asks)),
        "value": _money(held.value(market)),
        "cost": _money(paid),
        # What its rows moved, to the cent, and what it opened with, which no row is: the rest
        # of its cost as it is written.
        "opened": (
            _money(_cents(paid) - _cents(apart.moved_cost))
            if told and apart is not None and paid is not None
            else None
        ),
        "moved": _money(apart.moved_cost) if told and apart is not None else None,
        # A holding with no price has no gain to tell, only its cost, as Holdings says.
        "gain": (
            _money(_cents(held.market) - _cents(paid))
            if paid is not None and not held.unpriced
            else None
        ),
        "securities": held.securities,
        # A value without something it holds, as asked, is at least what it says.
        "is_floor": held.is_floor(market),
    }


@dataclass(frozen=True, slots=True)
class _Sheet:
    """What the balance sheet's rows lead to: each account's opening, and what each held at
    cost on each day, told apart; and the journal asks they name."""

    period: Period
    market: bool
    openings: Mapping[str, Opening | None]
    costs: Mapping[tuple[str, date], ByRows | None]
    asks: leads.Asks
    exchanged: Mapping[str, Exchanged]
    currency: str


def _row(row: SheetRow, sheet: _Sheet, made: tuple[str, ...] = ()) -> Answer:
    """A row of the balance sheet: an account's balances lead to its rows, a group's to the
    rows beneath it, and net worth to the rows `made` names in the answer, assets and
    liabilities."""
    period, market, openings = sheet.period, sheet.market, sheet.openings
    # The change as its two figures are written, so it is their difference to the cent.
    change = (
        _cents(row.end.value(market)) - _cents(row.start.value(market))
        if row.start is not None and row.end is not None
        else None
    )
    account = row.account.id if row.account is not None else None

    def told(at: str, on: date) -> _Held:
        # From a start or an end, its row is one object up and the answer two.
        beneath = (
            tuple(f"2/{m}/{at}" for m in made)
            if made
            else tuple(leads.relative(1, "children", i, at) for i in range(len(row.children)))
        )
        opening = openings.get(account) if account is not None else None
        cost = sheet.costs.get((account, on)) if account is not None else None
        moved = sheet.exchanged.get(account, ()) if account is not None else ()
        return _Held(on, market, account, beneath, row.since, opening, cost, moved, sheet.currency)

    figures: Answer = {}
    if change is not None:
        moved = (leads.relative(0, "end", "value"), leads.relative(0, "start", "value"))
        figures["change"] = leads.of(*moved, by="difference")
    return {
        "label": row.label,
        "account": (
            {"id": row.account.id, "name": row.account.name} if row.account is not None else None
        ),
        "since": _day(row.since),
        "start": _held(row.start, row.paid[0], market, sheet.asks, told("start", period.before)),
        "end": _held(row.end, row.paid[1], market, sheet.asks, told("end", period.end)),
        "change": _money(change),
        "children": [_row(child, sheet) for child in row.children],
        **leads.told(figures),
    }


def _sheet(
    found: BalanceSheet,
    openings: Mapping[str, Opening | None],
    costs: Mapping[tuple[str, date], ByRows | None],
    exchanged: Mapping[str, Exchanged],
) -> Answer:
    period, market = found.period, found.market
    asks = leads.Asks()
    sheet = _Sheet(period, market, openings, costs, asks, exchanged, CURRENCY)
    return {
        "period": period_answer(period),
        "valuation": "market" if market else "cost",
        "scope": scope_answer(found.scope, found.taxed),
        "assets": _row(found.assets, sheet),
        "liabilities": _row(found.liabilities, sheet),
        "net_worth": _row(found.net_worth, sheet, ("assets", "liabilities")),
        "valuing": _valuing(found.valuing),
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.found,
    }


def _years(found: Years) -> Answer:
    asks = leads.Asks()
    return {
        "valuation": "market" if found.market else "cost",
        "scope": scope_answer(found.scope, found.taxed),
        # What the engine calls pay, "Pay before tax" or "Take-home pay": the column's heading.
        "pay_label": found.pay_label,
        "years": [
            {
                **leads.told(_year(found, i, asks)),
                "year": year.year,
                "partial": year.partial,
                "sparse": year.sparse,
                "net_worth": _money(year.net_worth),
                "pay": _money(year.pay),
                "spending": _money(year.spending),
                "tax": _money(year.tax),
                "spending_with_tax": _money(year.spending_with_tax),
                "saved": _money(year.saved),
                "savings_rate": _ratio(year.savings_rate),
                "savings_rate_with_tax": _ratio(year.savings_rate_with_tax),
            }
            for i, year in enumerate(found.years)
        ],
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.found,
    }


YEAR_KINDS = {
    "pay": ((Kind.PAY,), False),
    "spending": ((Kind.SPENDING,), True),
    "tax": ((Kind.TAX,), True),
    "saved": ((Kind.PAY, Kind.TAX, Kind.SPENDING), False),
}
"""What each of a year's sums of rows adds up: the categories of these kinds, and whether it is
money spent, which the journal says as money out. Saved from work is pay less tax and
spending, so it is the rows of all three."""


def _year(found: Years, index: int, asks: leads.Asks) -> Answer:
    """What a year's figures lead to: its sums, the rows of the categories of their kinds over
    its days; its net worth, the balance sheet at its end; its rates, the figures they
    divide."""
    year = found.years[index]
    figures: Answer = {}
    if year.period is not None:
        days = leads.days(year.period.start, year.period.end)
        for key, (kinds, spent) in YEAR_KINDS.items():
            categories = year.of_kind(*kinds)
            figures[key] = (
                asks.rows(
                    {"within": leads.STATEMENTS, "categories": list(categories)},
                    days=days,
                    negated=spent,
                )
                if categories
                else leads.of()
            )
    if year.net_worth is not None:
        figures["net_worth"] = leads.sheet(
            date(year.year, 1, 1), date(year.year, 12, 31), market=found.market, at="end"
        )
    made = [leads.pointer("years", index, f) for f in ("saved", "pay", "tax")]
    if year.savings_rate is not None:
        figures["savings_rate"] = leads.of(*made, by="ratio")
    if year.savings_rate_with_tax is not None:
        figures["savings_rate_with_tax"] = leads.of(*made[:2], by="ratio")
    if year.spending_with_tax is not None:
        at = (leads.pointer("years", index, "spending"), leads.pointer("years", index, "tax"))
        figures["spending_with_tax"] = leads.of(*at)
    return figures
