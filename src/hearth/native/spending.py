"""The spending screen: what it is asked with, and how its view is written for the app.

It is written from ``Disclosure.spending`` and nothing else, which reads only what the viewer's
statements read (``hearth.disclosure.spending``). Every figure leads to what makes it up
(``hearth.native.leads``): a sum of rows to the journal of exactly those rows, within the
statement; the usual month to the months it is the mean of; saved to pay, tax and spending.
"""

from collections.abc import Sequence
from decimal import Decimal

from hearth.disclosure import Disclosure
from hearth.disclosure.journal import Show
from hearth.disclosure.spending import Category, Column, Kept, Spending
from hearth.months import Month
from hearth.native import leads
from hearth.native.common import (
    Answer,
    Around,
    Given,
    Malformed,
    money,
    only,
    row_amount,
    text_in,
)
from hearth.native.common import quantity as _ratio
from hearth.native.statements import (
    UnreviewedRows,
    period_answer,
    scope_answer,
    unreviewed_answer,
)

NOT_COUNTED = {
    "tax": "Tax",
    "not_spending": "Saving and investing",
    "moved": "Between your accounts",
    "unplaced": "No category yet",
}
"""What money out that is not spending is called, by its key, in the order it is listed."""


def read_month(given: Given) -> Month | None:
    """A month, `YYYY-MM`, or none for the books' own."""
    only(given, frozenset({"month"}))
    text = text_in(given, "month", 7)
    if text is None:
        return None
    try:
        return Month.parse(text)
    except ValueError:
        raise Malformed from None


def spending_screen(view: Disclosure, asked: object, around: Around) -> Answer:
    assert asked is None or isinstance(asked, Month)  # noqa: S101 - read by `read_month`
    return _spending(view.spending(asked, around.conn))


class _Asks:
    """The journal asks the screen's figures lead to, within the statement."""

    def __init__(self, found: Spending) -> None:
        self.asks = leads.Asks()
        self.found = found

    def rows(self, days: leads.Days, negated: bool = False, **narrowed: object) -> Answer:
        return self.asks.rows({"within": leads.STATEMENTS, **narrowed}, days=days, negated=negated)

    def categories(self, names: Sequence[str], days: leads.Days, *, negated: bool = True) -> Answer:
        """The rows of `names`, each by its part; the sum of nothing where there are none."""
        if not names:
            return leads.of()
        return self.rows(days, negated, categories=list(names))

    def spent(self, days: leads.Days) -> Answer:
        return self.categories(self.found.spending_categories, days)

    def income(self, days: leads.Days) -> Answer:
        return self.rows(days, category="Income")


def _spending(found: Spending) -> Answer:
    asks = _Asks(found)
    flows = found.flows
    usual = found.usual
    usual_month, usual_by_day = found.usual_month(), found.usual_by_day()
    figures: Answer = {
        "spending": asks.spent(leads.PERIOD),
        "income": asks.income(leads.PERIOD),
        "pay": asks.categories(found.pay_categories, leads.PERIOD, negated=False),
        "tax": asks.categories(found.tax.categories, leads.PERIOD),
        # Saved from work, as the statements define it: pay less tax and spending.
        "saved": leads.of("/pay", "/tax", "/spending", by="difference"),
    }
    usual_figures: Answer = {}
    if usual_month is not None:
        # The sum of the categories' usual months, as written, each the mean of its months.
        count = range(len(found.categories))
        usual_figures["month"] = leads.of(*(leads.pointer("categories", i, "usual") for i in count))
    if usual_by_day is not None:
        # The sum of the categories' usual months by this day, as written.
        count = range(len(found.categories))
        made = (leads.pointer("categories", i, "usual_by_day") for i in count)
        usual_figures["by_day"] = leads.of(*made)
    rows = UnreviewedRows(
        asks.asks,
        leads.PERIOD,
        found.spending_categories,
        found.tax.categories,
        found.not_spending.categories,
    )
    return {
        "month": str(found.month),
        "period": period_answer(found.period),
        # Whether the month is not over, its last day not yet passed for the books' own day,
        # and the day of the month "by this day" is while it is not.
        "so_far": found.so_far,
        "through": found.through,
        "covered": found.covered,
        "scope": scope_answer(found.scope, found.taxed),
        "pay_label": found.pay_label,
        **leads.told(figures),
        "spending": money(flows.spending),
        "income": money(sum((n for a, n in flows.by_account.items() if _income(a)), Decimal(0))),
        "pay": money(flows.pay),
        "tax": money(flows.tax),
        "saved": money(flows.saved),
        # How many amounts were booked before anything priced them, converted on their own
        # day at the first price there was, said beside the figure as a statement says it.
        "later": flows.later,
        # The usual month: the mean of the months before this one, of the twelve, that the
        # books hold in full; not known while fewer than three are.
        "usual": {
            **leads.told(usual_figures),
            "months": len(usual),
            "month": money(usual_month),
            "by_day": money(usual_by_day),
        },
        "categories": [_category(found, i, c, asks) for i, c in enumerate(found.categories)],
        # The same categories by the household's groups, in its order: each group's figures
        # the sums of its categories' as written, leading to them.
        "groups": _groups(found),
        "not_counted": _not_counted(found, asks),
        "columns": [_column(found, i, column, asks) for i, column in enumerate(found.columns)],
        "unreviewed": unreviewed_answer(flows.unreviewed, rows),
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.asks.found,
    }


def _groups(found: Spending) -> list[Answer]:
    at = {c.name: i for i, c in enumerate(found.categories)}
    listed = []
    for group in found.groups:
        own = [at[name] for name in group.names if name in at]
        each = [c for c in found.categories if c.name in group.names]
        months = [sum((c.months[i] for c in each), Decimal(0)) for i in range(len(found.columns))]
        usuals = [found.category_usual(c) for c in each]
        usual = None
        if found.usual:
            usual = sum((u for u in usuals if u is not None), Decimal(0))
        figures: Answer = {
            "amount": leads.of(*(leads.pointer("categories", i, "amount") for i in own)),
            "months": leads.of(*(leads.pointer("categories", i, "months") for i in own)),
        }
        if usual is not None:
            figures["usual"] = leads.of(*(leads.pointer("categories", i, "usual") for i in own))
        listed.append(
            {
                **leads.told(figures),
                "name": group.key,
                "label": group.label,
                "made": group.made,
                "amount": money(sum((c.amount for c in each), Decimal(0))),
                "usual": money(usual),
                "months": [money(n) for n in months],
                "categories": [c.name for c in each],
            }
        )
    return listed


def _income(account: str) -> bool:
    return account.split(":", 1)[0] == "Income"


def _category(found: Spending, index: int, category: Category, asks: _Asks) -> Answer:
    own = [category.name]
    usual = found.category_usual(category)
    by_day = found.category_by_day(category)
    spending = found.flows.spending
    share = category.amount / spending if spending > 0 else None
    figures: Answer = {
        "amount": asks.categories(own, leads.PERIOD),
        "rows": asks.categories(own, leads.PERIOD),
        "months": asks.categories(own, leads.COLUMN),
    }
    if share is not None:
        figures["share"] = leads.of(leads.relative(0, "amount"), "/spending", by="ratio")
    if usual is not None:
        made = (leads.relative(0, "months", i) for i in found.usual)
        figures["usual"] = leads.of(*made, by="mean")
    if by_day is not None:
        # The mean of its money through the day in the usual months, each told in its column.
        cells = (
            leads.pointer("columns", i, "by_day_categories", index, "amount") for i in found.usual
        )
        figures["usual_by_day"] = leads.of(*cells, by="mean")
    waiting = asks.rows(leads.PERIOD, True, show=Show.UNREVIEWED.value, categories=own)
    return {
        **leads.told(figures),
        "name": category.name,
        "label": category.label,
        "parent": category.parent,
        "depth": category.name.count(":") - 1,
        "amount": money(category.amount),
        "share": _ratio(share),
        "usual": money(usual),
        # Its usual month by this day, while the month asked is not over: a leaf of the usual
        # month by this day.
        "usual_by_day": money(by_day),
        "rows": category.rows,
        "months": [money(n) for n in category.months],
        # What of it rests on rows nobody has checked yet, at their suggested category.
        "unreviewed": {
            "leads": {"amount": waiting, "rows": waiting},
            "amount": money(category.waiting),
            "rows": category.waiting_rows,
        },
    }


def _kept(key: str, kept: Kept, asks: _Asks) -> Answer:
    lead = asks.categories(kept.categories, leads.PERIOD)
    return {
        "leads": {"amount": lead, "rows": lead},
        "key": key,
        "label": NOT_COUNTED[key],
        "amount": money(kept.amount),
        "rows": kept.rows,
    }


def _not_counted(found: Spending, asks: _Asks) -> list[Answer]:
    """Money out of the period that is not spending, each kind with its rows: tax, money kept
    rather than spent, what moved between the statement's own accounts, and what nobody has
    said what it was yet, which is in no total at all."""
    moved = asks.rows(leads.PERIOD, show=Show.MOVED.value)
    unplaced = asks.rows(leads.PERIOD, True, show=Show.UNPLACED_OUT.value)
    waiting = found.flows.unreviewed
    return [
        _kept("tax", found.tax, asks),
        _kept("not_spending", found.not_spending, asks),
        {
            "leads": {"amount": moved, "rows": moved},
            "key": "moved",
            "label": NOT_COUNTED["moved"],
            # A sum of rows the viewer sees listed: exact, never cut (``amounts.written``).
            "amount": row_amount(found.moved),
            "rows": found.moves,
            # How many of its rows it leaves out, by the currency each is in, which nothing
            # converts: said beside it, never left out silently.
            "left_out": [{"currency": c, "rows": n} for c, n in found.moved_left_out],
        },
        {
            "leads": {"amount": unplaced, "rows": unplaced},
            "key": "unplaced",
            "label": NOT_COUNTED["unplaced"],
            "amount": money(waiting.unplaced_out),
            "rows": waiting.unplaced_rows_out,
        },
    ]


def _by_day(found: Spending, column: Column, asks: _Asks) -> list[Answer] | None:
    if column.by_day is None:
        return None
    early = column.by_day.period
    days = leads.days(early.start, early.end)
    return [
        {
            "leads": {"amount": asks.categories([c.name], days)},
            "name": c.name,
            "amount": money(column.by_day.by_account.get(c.name, Decimal(0))),
        }
        for c in found.categories
    ]


def _column(found: Spending, index: int, column: Column, asks: _Asks) -> Answer:
    flows = column.flows
    figures: Answer = {
        "spending": asks.spent(leads.COLUMN),
        "income": asks.income(leads.COLUMN),
    }
    if column.by_day is not None:
        early = column.by_day.period
        figures["by_day"] = asks.spent(leads.days(early.start, early.end))
    # A month's own unreviewed figures lead by the categories of each kind any of the twelve
    # months books to: a category of tax only this column's month books to among them.
    rows = UnreviewedRows(
        asks.asks,
        leads.COLUMN,
        found.spending_categories,
        found.tax_categories,
        found.not_spending_categories,
    )
    return {
        **leads.told(figures),
        "month": str(column.month),
        **period_answer(column.period),
        "partial": column.partial,
        "covered": column.covered,
        "usual": index in found.usual,
        "spending": money(flows.spending),
        "income": money(sum((n for a, n in flows.by_account.items() if _income(a)), Decimal(0))),
        "by_day": money(column.by_day.spending) if column.by_day is not None else None,
        # Each spending category's money through the same day, in the order of `categories`,
        # while the month asked is not over: what its usual month by this day is the mean of.
        "by_day_categories": _by_day(found, column, asks),
        "later": flows.later,
        "unreviewed": unreviewed_answer(flows.unreviewed, rows),
    }
