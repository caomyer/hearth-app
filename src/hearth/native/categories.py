"""The categories screen: how its view is written for the app (``docs/categories.md``).

It is written from ``Disclosure.categories`` and nothing else, which reads only what the
viewer's statements read, as the spending screen does (``hearth.disclosure.spending``), and is
asked as it is, with a month. Every figure leads to what makes it up (``hearth.native.leads``):
a category's money, its rows and each of its months to the journal of its rows, within the
statement; a group's and a section's to the categories they add up, their usual months too; a
category's usual month to the months it is the mean of; and what moved between accounts to
the journal of those moves.

Read only: nothing here changes a category, and nothing it tells is stored anywhere.
"""

from collections.abc import Sequence
from decimal import Decimal

from hearth.categories import root
from hearth.disclosure import Disclosure
from hearth.disclosure.categories import Categories, Category, Group, Section, Sections
from hearth.disclosure.journal import Show
from hearth.disclosure.spending import Spending
from hearth.months import Month
from hearth.names import category_label
from hearth.native import leads
from hearth.native.common import Answer, Around, money, row_amount
from hearth.native.spending import NOT_COUNTED
from hearth.native.statements import period_answer, scope_answer
from hearth.proposals import Rule, Source

__all__ = ["categories_screen", "says"]


def categories_screen(view: Disclosure, asked: object, _around: Around) -> Answer:
    assert asked is None or isinstance(asked, Month)  # noqa: S101 - read by `read_month`
    return _categories(view.categories(asked))


def _usual(found: Spending) -> Answer:
    """A category's usual month: the mean of its months over the usual months."""
    return leads.of(*(leads.relative(0, "months", i) for i in found.usual), by="mean")


class _Asks:
    def __init__(self) -> None:
        self.asks = leads.Asks()

    def of(self, names: Sequence[str], days: leads.Days, *, income: bool) -> Answer:
        """The rows of `names` within the statement, money out turned to read as spent."""
        if not names:
            return leads.of()
        asked = {"within": leads.STATEMENTS, "categories": list(names)}
        return self.asks.rows(asked, days=days, negated=not income)


def _categories(found: Categories) -> Answer:
    spending = found.spending
    asks = _Asks()
    columns = [
        {
            "month": str(column.month),
            **period_answer(column.period),
            "partial": column.partial,
            "covered": column.covered,
            "usual": i in spending.usual,
        }
        for i, column in enumerate(spending.columns)
    ]
    return {
        "month": str(spending.month),
        "period": period_answer(spending.period),
        "so_far": spending.so_far,
        "through": spending.through,
        "covered": spending.covered,
        "scope": scope_answer(spending.scope, spending.taxed),
        # How many months the usual month is the mean of: none while fewer than three are
        # held in full, when no usual month is known.
        "usual": {"months": len(spending.usual)},
        "columns": columns,
        "sections": [_section(found, section, asks) for section in found.sections],
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.asks.found,
    }


def _section(found: Categories, section: Section, asks: _Asks) -> Answer:
    spending = found.spending
    groups = [_group(found, group, asks) for group in section.groups]
    months = _months(spending, section.categories)
    amount = sum((c.booked.amount for c in section.categories), Decimal(0))
    usual = spending.usual_sum(c.booked for c in section.categories)
    count = range(len(groups))
    figures: Answer = {
        "amount": leads.of(*(leads.relative(0, "groups", i, "amount") for i in count)),
        "months": leads.of(*(leads.relative(0, "groups", i, "months") for i in count)),
    }
    if usual is not None:
        figures["usual"] = leads.of(*(leads.relative(0, "groups", i, "usual") for i in count))
    return {
        **leads.told(figures),
        "key": section.key.value,
        "label": section.key.label,
        "amount": money(amount),
        "usual": money(usual),
        "months": [money(n) for n in months],
        "groups": groups,
        # What moved between the statement's own accounts: a line beside what is not counted
        # as spending, no category, as a move nets to nothing.
        "moved": _moved(spending, asks) if section.key is Sections.NOT_SPENDING else None,
    }


def _group(found: Categories, group: Group, asks: _Asks) -> Answer:
    spending = found.spending
    listed = [_category(found, category, asks) for category in group.categories]
    months = _months(spending, group.categories)
    amount = sum((c.booked.amount for c in group.categories), Decimal(0))
    usual = spending.usual_sum(c.booked for c in group.categories)
    count = range(len(listed))
    figures: Answer = {
        "amount": leads.of(*(leads.relative(0, "categories", i, "amount") for i in count)),
        "months": leads.of(*(leads.relative(0, "categories", i, "months") for i in count)),
    }
    if usual is not None:
        figures["usual"] = leads.of(*(leads.relative(0, "categories", i, "usual") for i in count))
    return {
        **leads.told(figures),
        "name": group.name,
        "label": group.label,
        "amount": money(amount),
        "usual": money(usual),
        "months": [money(n) for n in months],
        "categories": listed,
    }


def _months(spending: Spending, among: Sequence[Category]) -> list[Decimal]:
    """What `among` come to in each of the twelve months: the sum of their leaves as written."""
    return [
        sum((c.booked.months[i] for c in among), Decimal(0)) for i in range(len(spending.columns))
    ]


def _category(found: Categories, category: Category, asks: _Asks) -> Answer:
    spending = found.spending
    booked = category.booked
    income = root(booked.name) == "Income"
    own = [booked.name]
    usual = spending.category_usual(booked)
    period = asks.of(own, leads.PERIOD, income=income)
    figures: Answer = {
        "amount": period,
        "rows": period,
        "months": asks.of(own, leads.COLUMN, income=income),
    }
    if usual is not None:
        figures["usual"] = _usual(spending)
    return {
        **leads.told(figures),
        "name": booked.name,
        "label": booked.label,
        "kind": category.kind.value,
        "kind_label": category.kind.label,
        "amount": money(booked.amount),
        "usual": money(usual),
        "months": [money(n) for n in booked.months],
        "rows": booked.rows,
        "rules": [_rule(found, rule) for rule in category.rules],
    }


def _moved(spending: Spending, asks: _Asks) -> Answer:
    lead = asks.asks.rows({"within": leads.STATEMENTS, "show": Show.MOVED.value}, days=leads.PERIOD)
    return {
        "leads": {"amount": lead, "rows": lead},
        "label": NOT_COUNTED["moved"],
        # A sum of rows the viewer sees listed: exact, never cut (``amounts.written``).
        "amount": row_amount(spending.moved),
        "rows": spending.moves,
        # How many of its rows it leaves out, by the currency each is in, which nothing
        # converts: said beside it, never left out silently.
        "left_out": [{"currency": c, "rows": n} for c, n in spending.moved_left_out],
    }


def _rule(found: Categories, rule: Rule) -> Answer:
    return {
        "source": rule.source.value,
        "merchant": rule.named,
        "suggested": rule.account is not None,
        "among": [{"name": name, "label": category_label(name)} for name in rule.among],
        "latest": rule.latest,
        "agree": rule.agree,
        "in_all": rule.in_all,
        # The accounts it learned on: those its owners own together and alone.
        "on": [{"id": a.id, "name": a.name} for a in found.on.get(rule.owners, ())],
        "says": says(rule),
    }


def says(rule: Rule) -> str:
    """A rule in words, saying no more than is true: a suggestion, never a booking, and how
    many of the latest decisions or entries it rests on."""
    named = rule.named
    if rule.account is None:
        among = " and ".join(category_label(name) for name in rule.among) or "nothing"
        of = "decisions" if rule.source is Source.DECISIONS else "entries in your ledger"
        return (
            f"{named} was booked more than one way in the last {rule.latest} {of} ({among}),"
            " so hearth suggests nothing for it from them."
        )
    label = category_label(rule.account)
    if rule.source is Source.BANK:
        return (
            f"What the bank calls {named} is usually {label}: hearth suggests it when nothing"
            f" decided for the merchant says otherwise, as {rule.agree} of the {rule.latest}"
            " rows of it your ledger holds are booked so."
        )
    if rule.source is Source.DECISIONS:
        one, many = "the one decision so far says so", f"the last {rule.latest} decisions agree"
    else:
        one = "the one entry of it in your ledger says so"
        many = f"the last {rule.latest} entries of it in your ledger agree"
    more = f", {rule.in_all} in all" if rule.in_all > rule.latest else ""
    rests = one if rule.latest == 1 else many
    return f"{named} is usually {label}: hearth suggests it, as {rests}{more}."
