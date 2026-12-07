"""One member's review queue: their unreviewed rows, ordered, filtered and counted.

A first review can be a thousand rows. What makes that tractable is grouping, since most rows
are one decision about a kind of transaction, and ordering, since the rows that hide real
errors are the least confident and the largest. So the queue orders groups and rows by any one
dimension, narrows them by account, suggested category or group, and counts honestly: how many
rows are left, how much money they move, and how much of that the current filter leaves.

Everything here is worked out from the member's own desk, so nothing in it can describe
anyone else's pile.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from hearth.merchants import merchant
from hearth.names import labelled, last_part, told_label
from hearth.review.decision import (
    KEPT_IN,
    KEPT_OFF,
    PROPOSAL_CHANGED,
    REDESCRIBED,
    REVISED,
    SET_ASIDE,
    UNMATCHED,
    State,
)
from hearth.review.desk import ItemView, one_decision, summed
from hearth.review.reasons import Reason, Why

PAGE_SIZE = 50
"""Rows on one page of the one-by-one view: enough to work through, few enough to render."""

LOW_CONFIDENCE = Decimal("0.6")
HIGH_CONFIDENCE = Decimal("0.9")


class Order(StrEnum):
    """What to put first. Each order has the one direction that is useful for review."""

    SIZE = "size"
    """Largest group first, so the bulk of the queue goes in a few decisions."""
    CONFIDENCE = "confidence"
    """Least sure first: nothing suggested, then the lowest confidence."""
    AMOUNT = "amount"
    """Most money first, either way."""
    DATE = "date"
    """Newest first."""
    OLDEST = "oldest"
    """Oldest first, as a statement reads."""
    SURE = "sure"
    """Most sure first: what a member decided before, or the ledger books, then the rest."""
    ACCOUNT = "account"
    """By the account the money moved through."""
    CATEGORY = "category"
    """By the suggested category, rows with nothing suggested first."""

    @property
    def label(self) -> str:
        return ORDER_LABELS[self]


ORDER_LABELS = {
    Order.SIZE: "Group size",
    Order.CONFIDENCE: "Lowest confidence",
    Order.AMOUNT: "Largest amount",
    Order.DATE: "Newest",
    Order.OLDEST: "Oldest",
    Order.SURE: "Most sure",
    Order.ACCOUNT: "Account",
    Order.CATEGORY: "Category",
}


class Confidence(StrEnum):
    """How sure the import was, in words: a band tells you what to check, a score does not."""

    NONE = "Nothing suggested"
    LOW = "Low confidence"
    MEDIUM = "Fairly confident"
    HIGH = "Confident"
    UNSCORED = "Suggested by a rule"
    CHANGED = "Suggestion changed since you accepted it"
    REVISED = "Changed by the bank since it was reviewed"
    REDESCRIBED = "The bank changed how it describes it since you accepted it"
    KEPT_OFF = "Moved onto an account that now takes only its bank's transactions"
    KEPT_IN = "Excluded, but its bank now counts it in the balance it reports"
    RECONCILING = "A difference to confirm"
    SET_ASIDE = "A decision on it was set aside: it moves money on an account that is not yours"
    UNMATCHED = (
        "Its bank was connected again, and this could not be told for sure from what was"
        " decided before, so it is asked afresh"
    )


_CAME_BACK = {
    PROPOSAL_CHANGED: Confidence.CHANGED,
    REVISED: Confidence.REVISED,
    REDESCRIBED: Confidence.REDESCRIBED,
    # Decisions the books keep unreviewed, as they would break a carried account's balance.
    KEPT_OFF: Confidence.KEPT_OFF,
    KEPT_IN: Confidence.KEPT_IN,
    SET_ASIDE: Confidence.SET_ASIDE,
    UNMATCHED: Confidence.UNMATCHED,
}
"""Why a row that was decided waits again, in Review's words (``hearth.review.decision``)."""

RECONCILING_REASON = (
    "Confirm it once you know why they differ, or put the cause right, such as a transaction"
    " the ledger or the bank is missing, and it shrinks or goes at the next update."
)
"""What a carried account's reconciling entry asks of its owner (``docs/review.md``)."""


def explain(view: ItemView) -> str:
    """Why a row waits, in the words Review gives it beside the row, on the page and in the
    app alike: what a reconciling entry asks of its owner, and for any other row why it is
    suggested as it is (`said`)."""
    if view.item.reconciling and view.decision.reason not in _CAME_BACK:
        return RECONCILING_REASON
    return said(view)


def confidence(view: ItemView) -> Confidence:
    """How sure the suggestion is, as a band: why a decided row waits again, first; then a
    categoriser's score where the import kept one, and otherwise what was suggested, if
    anything (`said` gives the words a row is shown with)."""
    came_back = _CAME_BACK.get(view.decision.reason or "")
    if came_back is not None:
        return came_back
    if view.item.reconciling:
        return Confidence.RECONCILING
    if view.item.proposed is None:
        return Confidence.NONE
    score = view.item.confidence
    if score is None:
        return Confidence.UNSCORED
    if score < LOW_CONFIDENCE:
        return Confidence.LOW
    return Confidence.MEDIUM if score < HIGH_CONFIDENCE else Confidence.HIGH


SURER = {
    Why.REMEMBERED: Confidence.HIGH,
    Why.LEDGER: Confidence.HIGH,
    Why.BANK: Confidence.UNSCORED,
}
"""Where a reason ranks among the bands, for ordering by confidence: what a member decided
before, or the ledger books, is as sure as a confident score; the bank's category is as sure as
any rule."""


def said(view: ItemView) -> str:
    """Why a row is suggested as it is, or why nothing is, in words: "Dining twice before",
    "As your ledger books it", "Bank says Restaurant", "New merchant", or the band a
    categoriser's score falls in. Why a decided row waits again, such as the suggestion having
    changed since it was accepted, comes first, as what the member must know."""
    band = confidence(view)
    reason = view.item.reason
    if band in _CAME_BACK.values() or reason is None:
        return band.value
    if view.item.proposed is None and reason.why not in (Why.NEW, Why.MIXED, Why.ELSEWHERE):
        return band.value
    return relabelled(reason, view.item.proposed)


def relabelled(reason: Reason, proposed: str | None) -> str:
    """A reason's words, its category as it reads now: one the books wrote naming what a
    member decided before ("Dining twice before") names the category by its label, as every
    other place does (``names.labelled``); every other reason names none."""
    guess = last_part(proposed) if proposed else None
    if reason.why is Why.REMEMBERED and guess and reason.words.startswith(f"{guess} "):
        return labelled(proposed or "", last_part) + reason.words[len(guess) :]
    return reason.words


def _rank(view: ItemView) -> int:
    band = confidence(view)
    reason = view.item.reason
    if band is Confidence.UNSCORED and reason is not None:
        band = SURER.get(reason.why, band)
    return _CONFIDENCE_RANK.index(band)


@dataclass(frozen=True, slots=True)
class Filter:
    """What the member narrowed the queue to. An empty field narrows nothing.

    A value that matches none of the member's own rows, such as someone else's account,
    simply matches nothing: it is never told apart from a value that does not exist.
    """

    account: str = ""
    """An account's opaque id."""
    category: str = ""
    """A suggested account, or `NOTHING_SUGGESTED`."""
    group: str = ""
    text: str = ""
    """Words the row's merchant or description contains, in any case."""
    merchant: str = ""
    """A merchant, as ``hearth.merchants`` names one: only its rows."""

    def matches(self, view: ItemView) -> bool:
        return (
            (not self.account or (view.account is not None and view.account.id == self.account))
            and (not self.category or _category_key(view) == self.category)
            and (not self.group or view.item.group == self.group)
            and (not self.text or self.text.casefold() in _described(view))
            and (not self.merchant or merchant_of(view) == self.merchant)
        )

    @property
    def active(self) -> bool:
        return bool(self.account or self.category or self.group or self.text or self.merchant)


def merchant_of(view: ItemView) -> str | None:
    """The merchant a row is from, by ``hearth.merchants``, the one rule suggestions use."""
    return merchant(view.item.payee, view.item.narration)


def _described(view: ItemView) -> str:
    """What the queue's search reads of a row: its words, and the label a member gave the
    category it is suggested as, where it has one, so a row is found by what the member
    calls its category as well as by its own words."""
    label = told_label(view.item.proposed) if view.item.proposed else None
    return f"{view.item.payee or ''}\n{view.item.narration}\n{label or ''}".casefold()


NOTHING_SUGGESTED = "-"
"""The category filter's value for rows the import could suggest nothing for."""


def _category_key(view: ItemView) -> str:
    return view.item.proposed or NOTHING_SUGGESTED


@dataclass(frozen=True, slots=True)
class Tally:
    """A count of rows and the money they move, in either direction, in the books' currency:
    every row is counted, and a row nothing converts into it moves nothing here, counted
    instead in `left_out`, by its currency (`summed`)."""

    rows: int = 0
    moved: Decimal = Decimal(0)
    left_out: tuple[tuple[str, int], ...] = ()

    @classmethod
    def of(cls, views: Sequence[ItemView]) -> Tally:
        found = summed(views)
        return cls(len(views), found.moved, found.left_out)


@dataclass(frozen=True, slots=True)
class QueueGroup:
    name: str
    rows: tuple[ItemView, ...]
    """The group's unreviewed rows that pass the filter, in the queue's order."""
    waiting: tuple[ItemView, ...]
    """All the group's unreviewed rows, filtered or not."""
    elsewhere: bool = False
    """Whether it is a group of rows waiting to be told where their money went, answered as
    one (``hearth.review.where``), never accepted."""

    @property
    def size(self) -> int:
        return len(self.waiting)

    @property
    def tally(self) -> Tally:
        return Tally.of(self.rows)

    @property
    def suggested(self) -> tuple[str, ...]:
        return tuple(sorted({v.item.proposed for v in self.rows if v.item.proposed}))

    @property
    def acceptable(self) -> tuple[ItemView, ...]:
        """The rows one accept settles: those with the group's one suggestion.

        A group with several suggestions, or none, is no kind of transaction one decision
        covers, so it offers no accept: its rows are looked at one by one.
        """
        if not self.one_decision:
            return ()
        return self.rows

    @property
    def one_decision(self) -> bool:
        """Whether the whole group, not just the filtered rows, is one kind of transaction."""
        return not self.elsewhere and one_decision(self.name, [v.item for v in self.waiting])

    @property
    def lowest(self) -> str:
        """Why the least sure of its rows is suggested as it is, in words (`said`)."""
        return said(min(self.rows, key=lambda v: (_rank(v), v.item.date, v.item.review_id)))

    @property
    def total(self) -> Decimal:
        """What its rows add up to in the books' currency, each converted as the journal
        converts it; one nothing converts is in `tally.left_out` instead."""
        return summed(self.rows).total


_CONFIDENCE_RANK = [
    Confidence.SET_ASIDE,
    Confidence.UNMATCHED,
    Confidence.KEPT_OFF,
    Confidence.KEPT_IN,
    Confidence.REVISED,
    Confidence.REDESCRIBED,
    Confidence.CHANGED,
    Confidence.RECONCILING,
    Confidence.NONE,
    Confidence.LOW,
    Confidence.MEDIUM,
    Confidence.UNSCORED,
    Confidence.HIGH,
]


@dataclass(frozen=True, slots=True)
class Choice:
    """One value the queue can be narrowed to, and how many rows wait under it."""

    value: str
    label: str
    rows: int


@dataclass(frozen=True, slots=True)
class Queue:
    order: Order
    filter: Filter
    groups: tuple[QueueGroup, ...]
    """Groups with a row that passes the filter, in order."""
    group_count: int
    """Groups with anything waiting, whatever the filter."""
    reviewed: int
    """Rows on the member's pile they or a co-owner have reviewed or rejected."""
    remaining: Tally
    """Every row waiting on the member, whatever the filter: what is left is only what they
    can act on here, so a row waiting to be told where its money went is counted apart
    (`one_sided`)."""
    changed: int
    """Unreviewed rows that were accepted once and have since changed their suggestion."""
    revised: int
    """Unreviewed rows that were reviewed once and that their bank has since changed."""
    kept: int
    """Unreviewed rows whose decision the books do not apply, as it would put a row its bank
    never sent on a carried account or leave out one it did (``decision.guarded``)."""
    oldest: date | None
    accounts: tuple[Choice, ...]
    categories: tuple[Choice, ...]
    decided: tuple[ItemView, ...] = field(default=())
    """The member's reviewed and rejected rows, most recently decided first."""
    one_sided: Tally = field(default_factory=Tally)
    """Rows waiting to be told where their money went (`ItemView.one_sided`), whatever the
    filter: counted apart from what is left, as they are answered a group at a time on a page
    of their own (``hearth.review.where``), unless the queue takes them in (`elsewhere`)."""
    left: Mapping[str, bool] = field(default_factory=dict)
    """The rows that stand under a leave, by review id, each with whether the member left it:
    one left for them comes first in every order, one they left last."""

    @property
    def rows(self) -> tuple[ItemView, ...]:
        """Every row that passes the filter, one after another in the queue's order: first
        those left for the member, last those the member left, each in the queue's order."""
        if self.order is Order.SIZE:
            ordered = tuple(view for group in self.groups for view in group.rows)
        else:
            ordered = tuple(
                sorted((v for g in self.groups for v in g.rows), key=_row_key(self.order))
            )
        if not self.left:
            return ordered

        def place(view: ItemView) -> int:
            mine = self.left.get(view.item.review_id)
            return 1 if mine is None else 2 if mine else 0

        return tuple(sorted(ordered, key=place))

    @property
    def shown(self) -> Tally:
        """What the filter leaves."""
        return Tally.of(self.rows)

    @property
    def total(self) -> int:
        return self.reviewed + self.remaining.rows

    def page(self, number: int) -> Page:
        rows = self.rows
        pages = max(1, -(-len(rows) // PAGE_SIZE))
        number = min(max(number, 1), pages)
        start = (number - 1) * PAGE_SIZE
        return Page(number, pages, rows[start : start + PAGE_SIZE], start)


@dataclass(frozen=True, slots=True)
class Page:
    number: int
    pages: int
    rows: tuple[ItemView, ...]
    start: int
    """How many filtered rows come before this page."""


def queue(
    views: Sequence[ItemView],
    order: Order,
    narrow: Filter,
    *,
    elsewhere: Mapping[str, str] | None = None,
    left: Mapping[str, bool] | None = None,
) -> Queue:
    """The member's queue over `views`, all of them rows on their own desk.

    `elsewhere`, given, takes the rows waiting to be told where their money went into the
    queue, each in the group of ``hearth.review.where`` it names by review id, so one queue
    orders them with the rest and counts them in what is left. `left` are the rows that stand
    under a leave (`Queue.left`)."""
    within = elsewhere is not None
    waiting = [v for v in views if v.actionable or (within and v.one_sided)]
    decided = [v for v in views if v.decision.state is not State.UNREVIEWED]
    by_group: dict[str, list[ItemView]] = {}
    apart: set[str] = set()
    for view in waiting:
        name = view.item.group
        if within and view.one_sided:
            name = (elsewhere or {})[view.item.review_id]
            apart.add(name)
        by_group.setdefault(name, []).append(view)
    row_key = _row_key(Order.DATE if order is Order.SIZE else order)
    groups = [
        QueueGroup(name, tuple(sorted(shown, key=row_key)), tuple(rows), name in apart)
        for name, rows in by_group.items()
        if (shown := [v for v in rows if narrow.matches(v)])
    ]
    groups.sort(key=_group_key(order))
    return Queue(
        order=order,
        filter=narrow,
        groups=tuple(groups),
        group_count=len(by_group),
        reviewed=len(decided),
        remaining=Tally.of(waiting),
        changed=sum(1 for v in waiting if v.decision.reason == PROPOSAL_CHANGED),
        revised=sum(1 for v in waiting if v.decision.reason in (REVISED, REDESCRIBED)),
        kept=sum(1 for v in waiting if v.decision.reason in (KEPT_OFF, KEPT_IN)),
        oldest=min((v.item.date for v in waiting), default=None),
        accounts=_choices(waiting, lambda v: (v.account.id, v.account.name) if v.account else None),
        categories=_choices(waiting, lambda v: (_category_key(v), _category_label(v))),
        decided=tuple(
            sorted(decided, key=lambda v: v.decision.ruling.id if v.decision.ruling else 0)[::-1]
        ),
        one_sided=Tally.of([] if within else [v for v in views if v.one_sided]),
        left=dict(left or {}),
    )


def _category_label(view: ItemView) -> str:
    return category_label(view.item.proposed)


def category_label(account: str | None) -> str:
    """A suggested or chosen account as review names it: its most specific part, so wages and
    interest read apart, which on review is the whole point."""
    return labelled(account, last_part) if account else "Nothing suggested"


def _choices(
    views: Sequence[ItemView], pick: Callable[[ItemView], tuple[str, str] | None]
) -> tuple[Choice, ...]:
    counts: dict[tuple[str, str], int] = {}
    for view in views:
        if (key := pick(view)) is not None:
            counts[key] = counts.get(key, 0) + 1
    return tuple(
        Choice(value, label, rows) for (value, label), rows in sorted(counts.items(), key=_label)
    )


def _label(entry: tuple[tuple[str, str], int]) -> tuple[str, str]:
    (value, label), _ = entry
    return (label.casefold(), value)


def _by_worth(group: QueueGroup) -> tuple[bool, Decimal, int, str]:
    found = summed(group.rows)
    unpriced = all(v.worth is None for v in group.rows)
    newest = max(v.item.date for v in group.rows).toordinal()
    return (unpriced, -found.moved, -newest if unpriced else 0, group.name.casefold())


def _row_key(order: Order) -> Callable[[ItemView], Any]:
    """Ties always fall back to newest first, then the row's id, so the order is stable."""

    def newest(view: ItemView) -> tuple[int, str]:
        return (-view.item.date.toordinal(), view.item.review_id)

    match order:
        case Order.CONFIDENCE:
            return lambda v: (_rank(v), _score(v), *newest(v))
        case Order.AMOUNT:
            # By what it is worth in the books' currency, as the sums beside it count it; one
            # nothing converts after every one something does, newest first among themselves.
            return lambda v: (
                v.worth is None,
                -abs(v.worth) if v.worth is not None else Decimal(0),
                *newest(v),
            )
        case Order.ACCOUNT:
            return lambda v: (v.account.name.casefold() if v.account else "", *newest(v))
        case Order.CATEGORY:
            return lambda v: (_category_order(v), *newest(v))
        case Order.SURE:
            return lambda v: (-_rank(v), -_score(v), *newest(v))
        case Order.OLDEST:
            return lambda v: (v.item.date.toordinal(), v.item.review_id)
        case Order.DATE | Order.SIZE:
            return newest


def _score(view: ItemView) -> Decimal:
    return view.item.confidence if view.item.confidence is not None else Decimal(1)


def _category_order(view: ItemView) -> tuple[bool, str]:
    return (view.item.proposed is not None, _category_label(view).casefold())


def _group_key(order: Order) -> Callable[[QueueGroup], Any]:
    """Groups go in the order of their first row, except by size, where the biggest go first."""
    match order:
        case Order.SIZE:
            return lambda g: (-g.size, g.name.casefold())
        case Order.AMOUNT:
            # By what its rows move in the books' currency, the figure beside it; a group none
            # of whose rows anything converts after every other, newest first among themselves.
            return lambda g: _by_worth(g)
        case _:
            row_key = _row_key(order)
            return lambda g: (row_key(g.rows[0]), g.name.casefold())
