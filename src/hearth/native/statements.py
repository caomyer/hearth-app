"""The statement screens: what each is asked with, and how its view is written for the app.

Each is written from ``Disclosure``'s statement views and nothing else, which read only the
parts the viewer may see in full (``hearth.disclosure.statements``). What an ask is given is
read strictly here; whether the viewer may see what it reads is never decided here.
"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal

from hearth.disclosure import Disclosure
from hearth.disclosure.statements import (
    LABELS,
    BalanceSheet,
    Bridge,
    Columns,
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
from hearth.native.common import DAY, Answer, Around, Given, Malformed, only, text_in
from hearth.native.common import day as _day
from hearth.native.common import money as _ratio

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


CENT = Decimal("0.01")
"""What every amount of money is said to: the books are kept in dollars (`books.CURRENCY`), and
what prices make of a fraction of a share is finer than any amount is ever booked."""


def _money(value: Decimal | None) -> str | None:
    """An amount of money, to the cent, half a cent to the even cent, and never "-0.00"."""
    if value is None:
        return None
    # Precise enough for any amount, however large, that a price typed by hand can make.
    precise = Context(prec=max(28, value.adjusted() + 3))
    found = value.quantize(CENT, rounding=ROUND_HALF_EVEN, context=precise)
    return format(found if found != 0 else abs(found), "f")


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


def income_statement_screen(view: Disclosure, asked: object, _around: Around) -> Answer:
    assert isinstance(asked, Asked)  # noqa: S101 - read by `read_columns`
    return _income(view.income_statement(asked.start, asked.end, asked.by))


def balance_sheet_screen(view: Disclosure, asked: object, _around: Around) -> Answer:
    assert isinstance(asked, Asked)  # noqa: S101 - read by `read_valued`
    return _sheet(view.balance_sheet(asked.start, asked.end, market=asked.market))


def years_screen(view: Disclosure, asked: object, _around: Around) -> Answer:
    assert isinstance(asked, Asked)  # noqa: S101 - read by `read_years`
    return _years(view.years(market=asked.market))


def _period(period: Period) -> Answer:
    return {"from": _day(period.start), "to": _day(period.end)}


def _scope(scope: Scope, taxed: bool) -> Answer:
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


def _unreviewed(found: Unreviewed) -> Answer:
    return {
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
    }


def _line(line: Line) -> Answer:
    # A savings rate is a ratio, never money.
    write = _ratio if line.key == "savings_rate" else _money
    return {
        "key": line.key,
        "label": line.label,
        "now": write(line.now),
        "before": write(line.before),
        "change": write(line.change),
        "share": _ratio(share(line.now, line.before)),
        "tone": line.tone.value,
        "categories": list(line.categories),
        "total": line.total,
        "depth": line.depth,
    }


def _why(found: Bridge | None) -> Answer | None:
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
    return {
        "start": _money(found.start),
        # What the accounts first valued inside the period held the day each was, which no
        # start claims: the summary's `late` names them.
        "first_valued": _money(found.first_valued),
        "saved": _money(found.saved),
        "investment_income": _money(found.investment_income),
        "market": _money(movement),
        "other": _money(sum(others.values(), Decimal(0))),
        "others": [
            {"key": key.value, "label": LABELS[key], "amount": _money(amount)}
            for key, amount in others.items()
        ],
        "end": _money(end),
        "difference": _money(difference),
    }


def _cents(value: Decimal) -> Decimal:
    written = _money(value)
    assert written is not None  # noqa: S101 - written from an amount
    return Decimal(written)


def _summary(found: Summary, market: bool) -> Answer:
    return {
        "period": _period(found.period),
        "against": _period(found.against),
        "valuation": "market" if market else "cost",
        "covered": found.covered,
        "against_covered": found.against_covered,
        "scope": _scope(found.scope, found.taxed),
        "net_worth": _line(found.net_worth),
        "savings_rate": _line(found.savings_rate),
        "spending": _line(found.spending),
        "market": _money(found.market),
        "lines": [_line(line) for line in found.lines],
        # The same three with tax counted as spending, each worked out by the engine; null
        # when the scope holds no tax, as they would be the same.
        "with_tax": (
            {
                "spending": _line(found.with_tax.spending),
                "savings_rate": _line(found.with_tax.savings_rate),
                "lines": [_line(line) for line in found.with_tax.lines],
            }
            if found.with_tax is not None
            else None
        ),
        "why": _why(found.bridge),
        "valuing": _valuing(found.valuing),
        "unreviewed": _unreviewed(found.unreviewed),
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
    }


def _node(node: Node) -> Answer:
    return {
        "name": node.name,
        "label": node.label,
        "kind": node.kind.value if node.kind is not None else None,
        "cells": [_money(cell) for cell in node.cells],
        "total": _money(node.total),
        "children": [_node(child) for child in node.children],
    }


def _total(found: Total) -> Answer:
    return {
        "key": found.key,
        "label": found.label,
        "cells": [_money(cell) for cell in found.cells],
        "total": _money(found.total),
        "categories": list(found.categories),
    }


def _income(found: IncomeStatement) -> Answer:
    return {
        "period": _period(found.period),
        "columns_by": found.by.value,
        "covered": found.covered,
        "scope": _scope(found.scope, found.taxed),
        "columns": [
            {
                **_period(column.period),
                "partial": column.partial,
                "unreviewed": _unreviewed(column.unreviewed),
            }
            for column in found.columns
        ],
        "income": _node(found.income),
        "expenses": _node(found.expenses),
        "net": {"cells": [_money(n) for n in found.net], "total": _money(found.net_total)},
        # Spending without tax, tax, and spending with tax, by column: by kind, not by the tree.
        "totals": [_total(each) for each in found.totals],
        "unreviewed": _unreviewed(found.unreviewed),
        "later": found.later,
    }


def _held(held: Held | None, paid: Decimal | None, market: bool) -> Answer | None:
    """What a row held: its value as asked, and what it cost by its lots with the gain not
    yet realised over that, as Holdings says them; null where nothing says what it cost."""
    if held is None:
        return None
    return {
        "value": _money(held.value(market)),
        "cost": _money(paid),
        # A holding with no price has no gain to tell, only its cost, as Holdings says.
        "gain": _money(held.market - paid) if paid is not None and not held.unpriced else None,
        "securities": held.securities,
        # A value without something it holds, as asked, is at least what it says.
        "is_floor": held.is_floor(market),
    }


def _row(row: SheetRow, market: bool) -> Answer:
    change = (
        row.end.value(market) - row.start.value(market)
        if row.start is not None and row.end is not None
        else None
    )
    return {
        "label": row.label,
        "account": (
            {"id": row.account.id, "name": row.account.name} if row.account is not None else None
        ),
        "since": _day(row.since),
        "start": _held(row.start, row.paid[0], market),
        "end": _held(row.end, row.paid[1], market),
        "change": _money(change),
        "children": [_row(child, market) for child in row.children],
    }


def _sheet(found: BalanceSheet) -> Answer:
    return {
        "period": _period(found.period),
        "valuation": "market" if found.market else "cost",
        "scope": _scope(found.scope, found.taxed),
        "assets": _row(found.assets, found.market),
        "liabilities": _row(found.liabilities, found.market),
        "net_worth": _row(found.net_worth, found.market),
        "valuing": _valuing(found.valuing),
    }


def _years(found: Years) -> Answer:
    return {
        "valuation": "market" if found.market else "cost",
        "scope": _scope(found.scope, found.taxed),
        # What the engine calls pay, "Pay before tax" or "Take-home pay": the column's heading.
        "pay_label": found.pay_label,
        "years": [
            {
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
            for year in found.years
        ],
    }
