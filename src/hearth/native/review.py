"""Review, for the native app: the viewer's own queue, one row of it, the rows whose other
side hearth does not see, and the decisions the viewer makes on them.

Every screen here is written from the viewer's own desk (``Disclosure.review_desk``), so
nothing in an answer describes anyone else's pile, not even a count. Every decision is one of
the desk's own calls, the ones the review pages make, with the viewer as the one who makes it:
nothing here decides who may rule on what, or what a ruling may say. A row, group or ruling
that is not on the viewer's desk raises ``Concealed`` there, which the doorway answers as
missing, exactly like one that does not exist.

Every decision is bound to what the app showed, as a page's form is: an accept carries each
row it showed with the account it proposed then, and every other decision each row with what
it said then (``PileItem.says``). A row that changed in between is left waiting, and the app
is told.
"""

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from hearth.disclosure import Concealed, Disclosure
from hearth.disclosure.common import Unreviewed
from hearth.disclosure.journal import Entry as JournalEntry
from hearth.disclosure.journal import Filter as JournalFilter
from hearth.disclosure.journal import Kind, Origin, Show, Waiting
from hearth.disclosure.people import OwnMonth
from hearth.disclosure.whose import Kind as Whose
from hearth.merchants import merchant
from hearth.names import SAID, NewName, is_category, told_label
from hearth.native import leads
from hearth.native.common import (
    LONGEST_ID,
    LONGEST_TEXT,
    Acted,
    Answer,
    Around,
    Decided,
    Given,
    Malformed,
    Numbered,
    Viewer,
    day,
    moment,
    money,
    only,
    resolve,
    row_amount,
    table_in,
    text_in,
    token_in,
    told,
)
from hearth.native.editing import _desk as _entry_desk
from hearth.native.editing import history
from hearth.proposals import group_of as proposal_group
from hearth.review.desk import (
    FREE,
    UNCERTAIN_GROUPS,
    Acceptance,
    BanksAccount,
    BanksRow,
    Checked,
    ItemView,
    Left,
    NotOneDecision,
    NotOpen,
    NotShared,
    NotTheirs,
    ReviewDesk,
    State,
    Unanswered,
)
from hearth.review.leaves import LONGEST_NOTE
from hearth.review.queue import (
    NOTHING_SUGGESTED,
    Choice,
    Filter,
    Order,
    QueueGroup,
    Tally,
    category_label,
    explain,
    queue,
)
from hearth.review.rulings import Ruling
from hearth.review.where import Answer as WhereAnswer
from hearth.review.where import alike, answers, where

EARLIER = 5
"""How many earlier rows from the same merchant one row's detail shows."""


def _desk(view: Disclosure, around: Around) -> ReviewDesk:
    return view.review_desk(around.rulings, around.clock)


OWN_MONTH = frozenset({Whose.ALL, Whose.YOURS})
"""The choices of whose money a view of which holds the viewer's own month whole."""

NOT_OWN_MONTH = (
    "What rests on review this month is on Spending for these accounts. Mine shows it for your own."
)
"""Why a narrowed Home tells none of the viewer's own month's figures."""


def waiting(view: Disclosure, around: Around, asks: leads.Asks) -> Answer:
    """What waits for the viewer in Review, for the Overview to say: how many of their rows
    nobody has checked, those waiting to be told where their money went among them, as the
    pages count them; how much of their own spending this month rests on such rows, at their
    suggested category, without tax and with it; the rows nobody has said what they were yet,
    which are in no spending or income total until placed; what they booked as not spending,
    which no spending figure counts; and their tax, which is never spending, and how much of
    it is unreviewed. All of it as their own page says it (``disclosure.common.Unreviewed``),
    each figure with the rows that make it up in `asks` (`_Waiting`)."""
    desk = _desk(view, around)
    # The month figures are of the viewer's own accounts: told only of a view that holds them
    # whole, everything or Mine, never on a screen of another choice's accounts.
    own = view.chosen.kind in OWN_MONTH
    totals = view.you().totals
    spent = totals.spent_unreviewed if totals.covered and own else None
    earned = totals.earned_unreviewed if totals.covered and own else None
    out = spent if isinstance(spent, Unreviewed) else None
    with_tax = abs(out.amount + out.tax_unreviewed) if out is not None else None
    waits = [item for item in desk.items() if item.unreviewed]
    figures = _Waiting(asks, view.own_month(), min((w.item.date for w in waits), default=None))
    found: Answer = {
        "waiting": len(waits),
        "spending": money(abs(out.amount)) if out is not None and out.leans else None,
        "spending_with_tax": money(with_tax) if with_tax else None,
        # Signed: negative when more tax was refunded than paid this month.
        "tax": money(out.tax) if out is not None and out.tax else None,
        "tax_unreviewed": (
            money(out.tax_unreviewed) if out is not None and out.tax_unreviewed else None
        ),
        "unplaced_spending": _unplaced(spent, figures, Show.UNPLACED_SPENDING),
        "unplaced_income": _unplaced(earned, figures, Show.UNPLACED_INCOME),
        "not_spending": money(abs(out.kept)) if out is not None and out.kept else None,
        # Whether the figures above are of the viewer's own month, and if not, why not, in
        # words, so the app draws a sentence where they would be, never a hole.
        "own_month": own,
        "own_month_said": None if own else NOT_OWN_MONTH,
    }
    return {**leads.told(figures.figures(found, out)), **found}


@dataclass(frozen=True, slots=True)
class _Waiting:
    """What the Overview's review figures lead to: the rows on the viewer's own desk, for how
    many wait; and of their own month, the rows of the accounts they alone own
    (`journal.Within.YOURS`) by the categories of each kind their page counts, unreviewed
    where the figure is of what rests on review. Every category, day and row is the viewer's
    own (`Disclosure.own_month`), so a lead tells nothing their own page does not."""

    asks: leads.Asks
    month: OwnMonth
    first: date | None
    """The day of the oldest row waiting on the viewer's desk, which the count runs from."""

    def rows(self, categories: tuple[str, ...], signed: Decimal, *, unreviewed: bool) -> Answer:
        asked: Answer = {"within": leads.YOURS, "categories": list(categories)}
        if unreviewed:
            asked["show"] = Show.UNREVIEWED.value
        # The page says each as money spent: the journal's money out, its sign turned.
        return self.asks.rows(asked, days=self._days, negated=signed > 0)

    def placed(self, show: Show) -> Answer:
        found = self.asks.rows({"within": leads.YOURS, "show": show.value}, days=self._days)
        moved = {**found, "negated": True} if show is Show.UNPLACED_SPENDING else found
        return {"rows": found, "moved": moved}

    @property
    def _days(self) -> dict[str, str]:
        return leads.days(self.month.start, self.month.end)

    def figures(self, found: Answer, out: Unreviewed | None) -> Answer:
        month = self.month
        start = min(self.first or month.start, month.end)
        waits = {"show": Show.REVIEW.value}
        told: Answer = {"waiting": self.asks.rows(waits, days=leads.days(start, month.end))}
        if out is None:
            return told
        both = tuple(sorted({*month.spending, *month.tax}))
        figures = {
            "spending": (month.spending, out.amount, True),
            "spending_with_tax": (both, out.amount + out.tax_unreviewed, True),
            "tax": (month.tax, out.tax, False),
            "tax_unreviewed": (month.tax, out.tax_unreviewed, True),
            "not_spending": (month.not_spending, out.kept, False),
        }
        for key, (categories, signed, unreviewed) in figures.items():
            if found[key] is not None:
                told[key] = self.rows(categories, signed, unreviewed=unreviewed)
        return told


def _unplaced(found: object, figures: _Waiting, show: Show) -> Answer | None:
    """How many rows a total leaves out as nobody has said what they were yet, and how much
    money they moved its way; None when it leaves out none, or the viewer may not know."""
    if not isinstance(found, Unreviewed) or not found.leaves_out:
        return None
    return {
        "leads": figures.placed(show),
        "rows": found.unplaced.rows,
        "moved": money(abs(found.unplaced.amount)),
    }


def reasons(view: Disclosure, around: Around, review_ids: Collection[str]) -> Mapping[str, str]:
    """Why each of `review_ids` on the viewer's own desk is suggested as it is, in the words
    Review gives it beside the row (`explain`); a row not on their desk has none."""
    if not review_ids:
        return {}
    return {
        found.item.review_id: explain(found)
        for found in _desk(view, around).items()
        if found.item.review_id in review_ids
    }


@dataclass(frozen=True, slots=True)
class Narrowed:
    """What the queue was asked for: what to put first, what to narrow it to, whether to take
    in the rows waiting to be told where their money went, and a row whose merchant alone to
    show."""

    order: Order
    filter: Filter
    elsewhere: bool = False
    merchant_of: str | None = None


_QUEUE = frozenset({"order", "account", "category", "group", "text", "elsewhere", "merchant_of"})


def read_queue(given: Given) -> Narrowed:
    """What the queue takes, as ``review.queue`` offers it: an order, an account by its id, a
    suggested account or `NOTHING_SUGGESTED`, a group, words, `elsewhere` (true) to take in
    the rows "Where did it go?" asks, and `merchant_of`, a row on the viewer's desk whose
    merchant alone to show. Anything else is malformed."""
    only(given, _QUEUE)
    order = text_in(given, "order", LONGEST_TEXT)
    if order is not None and order not in {o.value for o in Order}:
        raise Malformed
    category = text_in(given, "category", LONGEST_TEXT)
    if category is not None and category != NOTHING_SUGGESTED and not is_category(category):
        raise Malformed
    elsewhere = given.get("elsewhere", False)
    if not isinstance(elsewhere, bool):
        raise Malformed
    text = text_in(given, "text", LONGEST_TEXT)
    return Narrowed(
        Order(order) if order is not None else Order.SIZE,
        Filter(
            account=text_in(given, "account", LONGEST_ID) or "",
            category=category or "",
            group=text_in(given, "group", LONGEST_TEXT) or "",
            text=" ".join(text.split()) if text is not None else "",
        ),
        elsewhere,
        text_in(given, "merchant_of", LONGEST_ID),
    )


NO_MERCHANT = "\x00"
"""What a queue scoped to a row with no merchant is narrowed to: no merchant's rows at all, as
a row with no merchant is the same merchant as nothing (``hearth.merchants``)."""


def queue_screen(view: Disclosure, asked: object, around: Around) -> Answer:
    """The viewer's queue: how much waits and how much is done, as the desk counts it, then
    the groups in the order asked, and every row the filter leaves in that order.

    A group lists its rows by id; each row is written once, in `rows`, in the queue's order.
    Asked with `elsewhere`, the rows "Where did it go?" asks are in it too, each group of them
    answered as one (``hearth.review.where``), and counted in what is left. A row left for the
    viewer comes first, and one they left last, in every order (``ReviewDesk.left``).
    """
    assert isinstance(asked, Narrowed)  # noqa: S101 - read by `read_queue`
    desk = _desk(view, around)
    items = desk.items()
    narrow = asked.filter
    if asked.merchant_of is not None:
        key = _merchant(desk.item(asked.merchant_of))
        narrow = replace(narrow, merchant=key or NO_MERCHANT)
    lefts = desk.lefts()
    asking: dict[str, WhereAnswer] = {}
    elsewhere: dict[str, str] | None = None
    if asked.elsewhere:
        page = where(items, desk.learned(alike))
        asking = {a.group.key: a for a in answers(desk, page, items)}
        elsewhere = {row.item.review_id: g.key for g in page.groups for row in g.rows}
    found = queue(
        items,
        asked.order,
        narrow,
        elsewhere=elsewhere,
        left={review_id: told.mine for review_id, told in lefts.items()},
    )
    return {
        "order": found.order.value,
        "remaining": _tally(found.remaining),
        "shown": _tally(found.shown),
        "filtered": found.filter.active,
        "reviewed": found.reviewed,
        "total": found.total,
        # How much of the whole queue is done: rows decided of rows decided and waiting, so what
        # is left is what the sidebar and the queue's foot say wait; never a place in the queue,
        # which the row in front need not hold.
        "progress": {
            "of": found.total,
            "reviewed": found.reviewed,
        },
        "groups_waiting": found.group_count,
        "oldest": day(found.oldest),
        "changed": found.changed,
        "revised": found.revised,
        "kept": found.kept,
        "elsewhere": _tally(found.one_sided),
        "left": _lefts(lefts),
        # Each row of the viewer's own ledger marked for review that Review cannot hold, where
        # it is and why, in words: it is in the books as written, and asks nothing.
        "not_held": [
            {
                "file": u.file,
                "date": day(u.date),
                "payee": u.payee or u.narration or None,
                "amount": row_amount(u.amount, u.currency) if u.currency else row_amount(u.amount),
                "currency": u.currency,
                "account": {"id": u.account.id, "name": u.account.name},
                "why": u.why,
            }
            for u in view.unheld()
        ],
        "accounts": [_choice(choice) for choice in found.accounts],
        "categories": [_choice(choice) for choice in found.categories],
        "groups": [_group(group, asking.get(group.name)) for group in found.groups],
        "rows": [
            _row(
                row,
                asking=(asking.get(elsewhere[row.item.review_id]) if elsewhere else None)
                if row.one_sided
                else None,
                left=lefts.get(row.item.review_id),
                may_leave=desk.may_leave(row),
                viewer=around.teller,
            )
            for row in found.rows
        ],
    }


def _lefts(lefts: Mapping[str, Left]) -> Answer:
    """How many rows were left for the viewer and how many they left, in the queue's words."""
    for_you = [told for told in lefts.values() if not told.mine]
    by_you = [told for told in lefts.values() if told.mine]
    authors = sorted({told.by for told in for_you})
    told_for = sorted({name for told in by_you for name in told.left_for})
    words: list[str] = []
    if for_you:
        who = authors[0] if len(authors) == 1 else "Your joint owners"
        words.append(f"{who} left {_rows(len(for_you))} for you")
    if by_you:
        words.append(f"You left {_rows(len(by_you))} for {_names(told_for)}")
    return {
        "for_you": len(for_you),
        "by_you": len(by_you),
        "said": ". ".join(words) + "." if words else None,
    }


def _rows(count: int) -> str:
    return "one transaction" if count == 1 else f"{count} transactions"


def _names(names: Sequence[str]) -> str:
    if len(names) <= 1:
        return names[0] if names else "the other owner"
    return ", ".join(names[:-1]) + " and " + names[-1]


def row_screen(view: Disclosure, asked: object, around: Around) -> Answer:
    """One row on the viewer's desk, as its detail shows it: where it stands, what it could be
    booked against, how its merchant was booked before, the entry as the books hold it, who
    changed it, and whether it waits under a leave."""
    assert isinstance(asked, str)  # noqa: S101 - read by `_one`
    desk = _desk(view, around)
    found = desk.item(asked)
    items = desk.items()
    merchant = _merchant(found)
    earlier = sorted(
        (
            other
            for other in items
            if other.item.review_id != found.item.review_id
            and other.item.date <= found.item.date
            and merchant
            and _merchant(other) == merchant
        ),
        key=lambda v: (v.item.date, v.item.review_id),
        reverse=True,
    )[:EARLIER]
    used = Counter(
        i.decision.account
        for i in items
        if i.decision.state is State.REVIEWED and i.decision.account is not None
    )
    told = desk.left(asked)
    hidden = view.hidden_categories(around.conn)
    made = view.made_categories(around.conn)
    return {
        "row": _row(found, left=told, may_leave=desk.may_leave(found), viewer=around.teller),
        "decision": _standing(found),
        "booked": _category(found.decision.account),
        # Only the viewer's own rows name a category here, as the page's list does, and every
        # category a member made, the household's, whatever books to it: the most used first,
        # each saying whether the desk would book this row there (`NotOpen`).
        "categories": [
            _offered(desk, found, name, used[name])
            for name in sorted(
                {i.item.proposed for i in items if i.item.proposed}
                | {i.decision.account for i in items if i.decision.account}
                | made,
                key=lambda name: (-used[name], category_label(name).casefold(), name),
            )
            if name.split(":")[0] in FREE
            # Hidden when unused, unless this row is booked or suggested there.
            and (name not in hidden or name in {found.item.proposed, found.decision.account})
        ],
        # Its own account is no other side for it.
        "accounts": [
            {"id": a.id, "name": a.name}
            for a in desk.movable()
            if a.ledger_account != found.item.account
        ],
        "earlier": _before(view, found, [_earlier(other) for other in earlier]),
        "before": merchant_history(view, desk, found),
        # The entry exactly as the books file holds it, for reading; null where it touches an
        # account that is not the viewer's.
        "entry": desk.booked_text(asked),
        # Who changed it, by name, as a joint account's owners own its rows together.
        "history": history(desk.history(asked), around.teller, _entry_desk(view, around)),
    }


def _offered(desk: ReviewDesk, found: ItemView, name: str, used: int) -> Answer:
    opens, closes = desk.open_for(found.item.review_id, name)
    return {"name": name, "label": category_label(name), "used": used, "open": opens} | (
        {"closes": day(closes)} if closes is not None else {"closes": None}
    )


def _left(left: Left, viewer: Viewer) -> Answer:
    """A leave as the row's reviewers are told it: by whom, for whom, when, and its own
    note, never the row's note."""
    return {
        "leave": told(Numbered.LEAVE, left.leave_id, viewer, left.at),
        "by": "you" if left.mine else left.by,
        "for": list(left.left_for) if left.mine else ["you"],
        "at": moment(left.at),
        "note": left.note,
        "undoable": left.mine,
    }


HISTORY_ROWS = 5
"""How many of a merchant's rows its history shows; the rest are a journal ask away."""

WAYS = 3
"""How many of the ways a merchant was booked before a row offers as its own answers."""


def merchant_history(view: Disclosure, desk: ReviewDesk, found: ItemView) -> Answer:
    """How the row's merchant was booked before, from the books: every row of the merchant
    (``hearth.merchants`` alone) on an account with exactly the row's owners, which is what
    its suggestions learn from (``access.may_learn``), read through the viewer's own journal,
    so it holds nothing the viewer's Transactions do not. The newest `HISTORY_ROWS` but the
    row itself, each with who decided it; how the decided ones were booked, counted over all
    of them; the categories they were booked to most that the desk would book this row to;
    and the journal ask that lists every one of them."""
    key = _merchant(found)
    accounts = tuple(a.id for a in desk.alike(found.item.review_id))
    if key is None or not accounts:
        return {"rows": [], "count": 0, "said": None, "ways": [], "all": None}
    entries = list(view.newest(JournalFilter(start=_FIRST_DAY, merchant=key, among=accounts)))
    booked: Counter[str] = Counter()
    split = 0
    rows: list[Answer] = []
    for entry in entries:
        label, category = _booked_as(entry)
        if not entry.unreviewed and category is not None:
            booked[category] += 1
        elif not entry.unreviewed and label.startswith("Split"):
            split += 1
        if entry.entry == found.item.review_id or len(rows) >= HISTORY_ROWS:
            continue
        amount = _on_rows_account(entry, found)
        rows.append(
            {
                "date": day(entry.date),
                # As the journal tells it: in the books' currency, or, where nothing converts
                # its money, as it is with its own currency beside it (`Entry.currency`).
                "amount": row_amount(amount, entry.currency)
                if entry.currency
                else row_amount(amount),
                "currency": entry.currency,
                "booked": label,
                "category": _category(category),
                "by": _decided_by(desk, entry),
            }
        )
    ways = [
        _category(name)
        for name, _ in sorted(booked.items(), key=lambda kv: (-kv[1], kv[0]))
        if desk.open_for(found.item.review_id, name)[0]
    ][:WAYS]
    return {
        "rows": rows,
        "count": len(entries),
        "said": _said(booked, split, len(entries)),
        "ways": ways,
        # Every one of them, in Transactions: the same rows, by the same rule.
        "all": {"merchant_of": found.item.review_id, "from": day(_FIRST_DAY)},
    }


def _on_rows_account(entry: JournalEntry, found: ItemView) -> Decimal:
    """What one of the merchant's rows moved, read from the side the row it is shown under
    sits on: a move between two of the viewer's own accounts is told by the journal as what
    moved, unsigned, so it is said instead as what it did to the row's account, money out of
    it negative, as the row itself is; any other row as the journal tells it."""
    if entry.kind is not Kind.TRANSFER or found.account is None:
        return entry.amount
    account = found.account.id
    mine = [s.amount for s in entry.sides if s.account is not None and s.account.id == account]
    return sum(mine, Decimal(0)) if mine else entry.amount


def _booked_as(entry: JournalEntry) -> tuple[str, str | None]:
    """How the books hold one of the merchant's rows, in words, and its one category."""
    categories = entry.categories()
    if entry.waiting is not None:
        return ("Nothing suggested" if entry.waiting is Waiting.CATEGORY else "Waiting"), None
    if len(categories) == 1 and not any(s.elsewhere for s in entry.sides):
        return category_label(categories[0]), categories[0]
    if len(categories) > 1:
        return f"Split across {len(categories)}", None
    named = [s.account.name for s in entry.sides if s.account is not None and s.amount > 0]
    if entry.kind is Kind.TRANSFER and len(entry.accounts) > 1 and named:
        return named[0], None
    return "Another account", None


def _decided_by(desk: ReviewDesk, entry: JournalEntry) -> str:
    """Who decided one of the merchant's rows: "you", a joint owner by name, "waiting" for a
    row nobody has, "your ledger" for the household's own, "by hand", or "the bank" for one
    nobody needed to."""
    if entry.origin is Origin.HAND:
        return "by hand"
    if entry.origin is Origin.LEDGER:
        return "your ledger"
    if entry.unreviewed:
        return "waiting"
    if entry.entry is not None:
        try:
            ruling = desk.item(entry.entry).decision.ruling
        except Concealed:
            ruling = None
        if ruling is not None:
            return desk.name_of(ruling.member_id)
    return "the bank"


def _said(booked: Counter[str], split: int, count: int) -> str | None:
    """How a merchant's decided rows were booked, saying that it counts only those, which
    stand beside rows still waiting: "Decided once, as Groceries", "Decided 23 times, as
    Groceries", "Decided as Household 3 times, Gifts twice", "Decided as Wages 11 times, split
    once". Nothing when none is decided yet, unless the row is the merchant's only one."""
    if not booked and not split:
        return None if count > 1 else "New merchant"
    if len(booked) == 1 and not split:
        ((name, times),) = booked.items()
        return f"Decided {_times(times)}, as {category_label(name)}"
    said = [
        f"{category_label(name)} {_times(times)}"
        for name, times in sorted(booked.items(), key=lambda kv: (-kv[1], kv[0]))[:WAYS]
    ]
    if split:
        said.append(f"split {_times(split)}")
    return "Decided as " + ", ".join(said)


def _times(count: int) -> str:
    return "once" if count == 1 else "twice" if count == 2 else f"{count} times"


def merchant_scope(view: Disclosure, around: Around, review_id: str) -> tuple[str, tuple[str, ...]]:
    """What a journal narrowed to a row's merchant reads (`merchant_history`'s "all"): the
    merchant, and the accounts with exactly the row's owners. A row not on the viewer's desk is
    concealed, as one that does not exist."""
    desk = _desk(view, around)
    key = _merchant(desk.item(review_id))
    return key or NO_MERCHANT, tuple(a.id for a in desk.alike(review_id)) or ("",)


_FIRST_DAY = date(1900, 1, 1)
"""Before any day the books hold: how far back the row's account's journal is read."""


def _before(view: Disclosure, found: ItemView, waiting: list[Answer]) -> list[Answer]:
    """The rows from the same merchant before `found`: those on the desk, and those the books
    already hold on its account, booked before anyone reviewed anything, the newest first.

    Read from the viewer's own journal of the row's account, which they own, as the row is on
    their desk; a merchant is matched by `hearth.merchants` alone, as suggestions match one."""
    key = _merchant(found)
    if key is None or found.account is None:
        return waiting
    shown = {(answer["date"], answer["amount"]) for answer in waiting}
    held: list[Answer] = []
    for entry in view.newest(
        JournalFilter(start=_FIRST_DAY, end=found.item.date, account=found.account.id)
    ):
        if len(held) >= EARLIER:
            break
        if entry.kind is not Kind.TRANSACTION:
            continue
        if merchant(entry.payee or None, entry.narration) != key:
            continue
        answer: Answer = {
            "date": day(entry.date),
            "amount": row_amount(entry.amount),
            "decision": "waiting" if entry.unreviewed else "reviewed",
            "category": _category(entry.category),
        }
        if (answer["date"], answer["amount"]) in shown or (
            entry.date == found.item.date and entry.amount == found.item.amount
        ):
            continue
        held.append(answer)
    both = sorted(waiting + held, key=lambda answer: str(answer["date"]), reverse=True)
    return both[:EARLIER]


def where_screen(view: Disclosure, _asked: object, around: Around) -> Answer:
    """The viewer's rows whose other side hearth does not see, grouped so that one answer
    settles each group (``hearth.review.where``), with what may answer each."""
    desk = _desk(view, around)
    items = desk.items()
    page = where(items, desk.learned(alike))
    return {
        "rows": page.rows,
        "moved": row_amount(page.moved),
        "left_out": _apart(page.left_out),
        "groups": [_where(found) for found in answers(desk, page, items)],
    }


@dataclass(frozen=True, slots=True)
class Decision:
    """One decision the app may make: how to read what it was given, and how to make it on the
    viewer's desk."""

    read: Callable[[Given], object]
    make: Callable[[ReviewDesk, object, Viewer], Decided]


@dataclass(frozen=True, slots=True)
class Accept:
    row: str
    shown: str


def _read_accept(given: Given) -> Accept:
    only(given, frozenset({"row", "shown"}))
    return Accept(_required(given, "row", LONGEST_ID), _required(given, "shown", LONGEST_TEXT))


def _accept(desk: ReviewDesk, asked: object, viewer: Viewer) -> Decided:
    """Accept one row as suggested, while it still waits and still proposes what was shown."""
    assert isinstance(asked, Accept)  # noqa: S101 - read by `_read_accept`
    return _accepted(desk.accept(asked.row, asked.shown), viewer)


@dataclass(frozen=True, slots=True)
class AcceptGroup:
    group: str
    shown: Mapping[str, str]


def _read_accept_group(given: Given) -> AcceptGroup:
    only(given, frozenset({"group", "rows"}))
    return AcceptGroup(_required(given, "group", LONGEST_TEXT), table_in(given, "rows"))


def _accept_group(desk: ReviewDesk, asked: object, viewer: Viewer) -> Decided:
    """Accept the rows of a group the app showed, each as the account it was shown with, when
    the group is one decision (``desk.one_decision``); a group a row of which has nothing
    suggested is refused as having no answer to apply (``desk.Unanswered``), never accepted as
    nothing."""
    assert isinstance(asked, AcceptGroup)  # noqa: S101 - read by `_read_accept_group`
    try:
        return _accepted(desk.accept_group(asked.group, asked.shown), viewer)
    except Unanswered:
        return Decided(Acted.UNANSWERED)
    except NotOneDecision:
        return Decided(Acted.NOT_ONE_DECISION)


def _accepted(acceptance: Acceptance, viewer: Viewer) -> Decided:
    ruling = _told(acceptance.ruling, viewer)
    outcome = (
        Acted.CHECKED
        if acceptance.checked
        else Acted.CHANGED
        if acceptance.changed
        else Acted.ACCEPTED
    )
    return Decided(
        outcome, ruling, acceptance.accepted, acceptance.changed, checked=acceptance.checked
    )


@dataclass(frozen=True, slots=True)
class Booking:
    """One row, as it said when it was shown, and where it goes: a category or another account
    by its full name, or one of the viewer's own accounts by its id."""

    row: str
    says: str
    category: str | None
    account: str | None


def _read_booking(given: Given) -> Booking:
    only(given, frozenset({"row", "says", "category", "account"}))
    category = text_in(given, "category", LONGEST_TEXT)
    account = text_in(given, "account", LONGEST_ID)
    if (category is None) == (account is None) or (category is not None and not category.strip()):
        raise Malformed
    return Booking(
        _required(given, "row", LONGEST_ID),
        _required(given, "says", LONGEST_ID),
        category.strip() if category is not None else None,
        account,
    )


def _book(desk: ReviewDesk, asked: object, viewer: Viewer) -> Decided:
    """Book one row against a category, or one of the viewer's own accounts the desk allows,
    as the review page's row form does."""
    assert isinstance(asked, Booking)  # noqa: S101 - read by `_read_booking`
    desk.item(asked.row)
    target = _target(desk, asked, unseen=False)
    if target is None:
        return Decided(Acted.NOT_YOURS)
    try:
        ruling = desk.book_shown(asked.row, asked.says, target)
    except NotTheirs:
        return Decided(Acted.NOT_YOURS)
    except BanksAccount:
        return Decided(Acted.BANKS_ACCOUNT)
    except NotOpen:
        return Decided(Acted.NOT_OPEN)
    except Checked:
        return Decided(Acted.CHECKED)
    except NewName as error:
        return unlike(error)
    except ValueError:
        return Decided(Acted.NOT_AN_ACCOUNT)
    return _settled(ruling, target, viewer)


def _move_row(desk: ReviewDesk, asked: object, viewer: Viewer) -> Decided:
    """Say where one row's money went, on its own, as the page of a group's rows one by one
    does: one of the viewer's own accounts hearth does not see, or a category."""
    assert isinstance(asked, Booking)  # noqa: S101 - read by `_read_booking`
    desk.item(asked.row)
    target = _target(desk, asked, unseen=True)
    if target is None:
        return Decided(Acted.NOT_YOURS)
    try:
        ruling = desk.answer_shown(asked.row, asked.says, target)
    except NotOpen:
        return Decided(Acted.NOT_OPEN)
    except Checked:
        return Decided(Acted.CHECKED)
    except NewName as error:
        return unlike(error)
    except ValueError:
        return Decided(Acted.NOT_YOURS)
    return _settled(ruling, target, viewer)


def unlike(error: NewName) -> Decided:
    """A booking or move to a name the books do not hold that hearth does not take as a new
    one (``names.check_named``): not saved, as a name that is no account is, and why in words
    a person can act on."""
    return Decided(Acted.NOT_AN_ACCOUNT, refused=(f"new_name_{error.why.value}", SAID[error.why]))


def _target(desk: ReviewDesk, asked: Booking | Moving, *, unseen: bool) -> str | None:
    if asked.account is not None:
        found = desk.own(asked.account, unseen=unseen)
        return found.ledger_account if found is not None else None
    return asked.category or None


def _settled(ruling: Ruling | None, target: str, viewer: Viewer) -> Decided:
    if ruling is None:
        return Decided(Acted.CHANGED, changed=1)
    booked = target.split(":")[0] in FREE
    return Decided(Acted.BOOKED if booked else Acted.MOVED, _told(ruling, viewer), 1)


def _told(ruling: Ruling | None, viewer: Viewer) -> str | None:
    """The ruling an Undo would take back, as the viewer is told it."""
    return told(Numbered.RULING, ruling.id, viewer, ruling.at) if ruling is not None else None


@dataclass(frozen=True, slots=True)
class Excluding:
    row: str
    says: str


def _read_exclude(given: Given) -> Excluding:
    only(given, frozenset({"row", "says"}))
    return Excluding(_required(given, "row", LONGEST_ID), _required(given, "says", LONGEST_ID))


def _exclude(desk: ReviewDesk, asked: object, viewer: Viewer) -> Decided:
    """One row is not a transaction, where the desk allows it."""
    assert isinstance(asked, Excluding)  # noqa: S101 - read by `_read_exclude`
    try:
        ruling = desk.reject_shown(asked.row, asked.says)
    except BanksRow:
        return Decided(Acted.BANKS_ROW)
    except Checked:
        return Decided(Acted.CHECKED)
    if ruling is None:
        return Decided(Acted.CHANGED, changed=1)
    return Decided(Acted.EXCLUDED, _told(ruling, viewer), 1)


@dataclass(frozen=True, slots=True)
class Moving:
    """A group of rows whose other side hearth does not see, each as it said when shown, and
    where they went."""

    title: str
    shown: Mapping[str, str]
    category: str | None
    account: str | None


def _read_move_group(given: Given) -> Moving:
    only(given, frozenset({"title", "rows", "category", "account"}))
    category = text_in(given, "category", LONGEST_TEXT)
    account = text_in(given, "account", LONGEST_ID)
    if (category is None) == (account is None) or (category is not None and not category.strip()):
        raise Malformed
    return Moving(
        _required(given, "title", LONGEST_TEXT).strip(),
        table_in(given, "rows"),
        category.strip() if category is not None else None,
        account,
    )


def _move_group(desk: ReviewDesk, asked: object, viewer: Viewer) -> Decided:
    """Answer one group of "Where did it go?": every row shown goes to one of the viewer's own
    accounts hearth does not see, or to a category, as one decision."""
    assert isinstance(asked, Moving)  # noqa: S101 - read by `_read_move_group`
    for review_id in asked.shown:
        desk.item(review_id)
    target = _target(desk, asked, unseen=True)
    if target is None:
        return Decided(Acted.NOT_YOURS)
    try:
        moved = desk.move_group(asked.title or "Where did it go?", target, asked.shown)
    except NotOpen:
        return Decided(Acted.NOT_OPEN)
    except Checked:
        return Decided(Acted.CHECKED)
    except NewName as error:
        return unlike(error)
    except ValueError:
        return Decided(Acted.NOT_YOURS)
    ruling = _told(moved.ruling, viewer)
    # Every row shown is answered or counted as left waiting, and why: changed since it was
    # shown, or held back by a balance check (`checked`, of `changed`), never silently.
    if moved.checked:
        return Decided(Acted.CHECKED, ruling, moved.accepted, moved.changed, checked=moved.checked)
    if moved.changed:
        return Decided(Acted.CHANGED, ruling, moved.accepted, moved.changed)
    booked = target.split(":")[0] in FREE
    return Decided(Acted.BOOKED if booked else Acted.MOVED, ruling, moved.accepted)


def _read_undo(given: Given) -> str:
    only(given, frozenset({"ruling"}))
    return token_in(given, "ruling")


def _undo(desk: ReviewDesk, asked: object, viewer: Viewer) -> Decided:
    """Take back one of the viewer's own decisions: its rows on their desk are as they were
    before it."""
    assert isinstance(asked, str)  # noqa: S101 - read by `_read_undo`
    ruling = resolve(asked, Numbered.RULING, desk.own_rulings(), viewer)
    if ruling is None:
        raise Concealed
    reopened = desk.undo(ruling)
    found = desk.ruling(reopened.id)
    return Decided(Acted.UNDONE, rows=found[1] if found is not None else 0)


@dataclass(frozen=True, slots=True)
class Leaving:
    row: str
    says: str
    note: str | None


def _read_leave(given: Given) -> Leaving:
    only(given, frozenset({"row", "says", "note"}))
    note = text_in(given, "note", LONGEST_NOTE)
    return Leaving(
        _required(given, "row", LONGEST_ID),
        _required(given, "says", LONGEST_ID),
        note if note is not None and note.strip() else None,
    )


def _leave(desk: ReviewDesk, asked: object, viewer: Viewer) -> Decided:
    """Leave one row for its other owners, with a note of its own: it decides nothing, so
    nothing is recomputed, and it waits for all of them."""
    assert isinstance(asked, Leaving)  # noqa: S101 - read by `_read_leave`
    try:
        left = desk.leave(asked.row, asked.says, asked.note)
    except NotShared:
        return Decided(Acted.NOT_SHARED)
    except ValueError:
        raise Concealed from None
    if left is None:
        return Decided(Acted.CHANGED, changed=1)
    return Decided(Acted.LEFT, leave=told(Numbered.LEAVE, left.id, viewer, left.at))


def _read_undo_leave(given: Given) -> str:
    only(given, frozenset({"leave"}))
    return token_in(given, "leave")


def _undo_leave(desk: ReviewDesk, asked: object, viewer: Viewer) -> Decided:
    """Take back one of the viewer's own leaves: from then on it tells nobody anything."""
    assert isinstance(asked, str)  # noqa: S101 - read by `_read_undo_leave`
    leave = resolve(asked, Numbered.LEAVE, desk.own_leaves(), viewer)
    if leave is None:
        raise Concealed
    desk.undo_leave(leave)
    return Decided(Acted.UNDONE)


NARROWING = frozenset({"accept_group"})
"""The decisions that take `whose`, the choice of whose money the queue they were offered on
showed (``docs/native.md``, "Whose money"): a group's accept is one decision over the group's
rows on the desk, and narrowed, that desk holds the chosen part's rows alone, as its queue did.
What is learned is learned per exact owners, so a group can be one decision on one part's rows
and not on the whole of it."""


DECISIONS: Mapping[str, Decision] = {
    "accept": Decision(_read_accept, _accept),
    "accept_group": Decision(_read_accept_group, _accept_group),
    "book": Decision(_read_booking, _book),
    "exclude": Decision(_read_exclude, _exclude),
    "move_group": Decision(_read_move_group, _move_group),
    "move_row": Decision(_read_booking, _move_row),
    "undo": Decision(_read_undo, _undo),
    "leave": Decision(_read_leave, _leave),
    "undo_leave": Decision(_read_undo_leave, _undo_leave),
}
"""Every review decision the app may make, by the name it asks with."""


def _required(given: Given, key: str, longest: int) -> str:
    found = text_in(given, key, longest)
    if found is None:
        raise Malformed
    return found


def _tally(tally: Tally) -> Answer:
    # The rows it counts are listed: what they move is their sum, exactly (``amounts``), in
    # the books' currency; the rows nothing converts into it are counted apart, by currency.
    return {
        "rows": tally.rows,
        "moved": row_amount(tally.moved),
        "left_out": _apart(tally.left_out),
    }


def _apart(left_out: Sequence[tuple[str, int]]) -> list[Answer]:
    """Rows a sum leaves out, as the journal tells them (`Journal.left_out`): by the currency
    each is in, which nothing converts into the books'; of the viewer's own desk alone."""
    return [{"currency": currency, "rows": rows} for currency, rows in left_out]


def _choice(choice: Choice) -> Answer:
    return {"value": choice.value, "label": choice.label, "rows": choice.rows}


def _category(name: str | None) -> Answer | None:
    """An account a row is or may be booked against, as review names it."""
    return None if name is None else {"name": name, "label": category_label(name)}


SET_ASIDE_TITLE = "Set aside by the import"
"""How a group an import made of what it could not place reads (`UNCERTAIN_GROUPS`): its own
name, "Unsure" or "Other", would contradict a row in it whose suggestion is confident."""


def group_title(name: str) -> str:
    """A group as Review names it to a person: its own name, or for a group an import made of
    what it could not place, what that group is."""
    return SET_ASIDE_TITLE if name.casefold() in UNCERTAIN_GROUPS else name


def _titled(group: QueueGroup) -> str:
    """A group's title: its name, or, for the group of rows suggested as one category, which
    is named after it, that category's label where a member gave it one (``names.labelled``).
    Its name, the group's key, stays as the books wrote it."""
    if len(group.suggested) == 1 and group.name == proposal_group(group.suggested[0]):
        label = told_label(group.suggested[0])
        if label is not None:
            return label
    return group_title(group.name)


def _group(group: QueueGroup, asking: WhereAnswer | None = None) -> Answer:
    """One group of the queue; for a group "Where did it go?" asks, what it asks and what may
    answer it, as `where` says, answered as one (`move_group`) and never accepted."""
    return {
        "name": group.name,
        "title": asking.group.title if asking is not None else _titled(group),
        "size": group.size,
        # Sums of the rows it lists, exactly, as the rows are written (``amounts``).
        "total": row_amount(group.total),
        "moved": row_amount(group.tally.moved),
        "left_out": _apart(group.tally.left_out),
        "suggested": [_category(name) for name in group.suggested],
        "one_decision": group.one_decision,
        "least_sure": group.lowest,
        "rows": [row.item.review_id for row in group.rows],
        "where": _asks(asking) if asking is not None else None,
    }


def _row(
    view: ItemView,
    *,
    asking: WhereAnswer | None = None,
    left: Left | None = None,
    may_leave: bool | None = None,
    viewer: Viewer | None = None,
) -> Answer:
    item = view.item
    found: Answer = {
        "id": item.review_id,
        # A carried account's difference with its bank is its own kind of row, which is
        # confirmed, never booked elsewhere, excluded or accepted with a group.
        "kind": "reconciling" if item.reconciling else "transaction",
        "group": asking.group.key if asking is not None else item.group,
        "group_title": asking.group.title if asking is not None else group_title(item.group),
        "date": day(item.date),
        "payee": item.payee or None,
        "narration": item.narration,
        "account": {"id": view.account.id, "name": view.account.name} if view.account else None,
        "amount": row_amount(item.amount, item.currency),
        # What its amount is in: its bank's, or its ledger's, currency, never converted.
        "currency": item.currency,
        "suggested": _category(item.proposed),
        "reason": explain(view),
        # A row its bank counts in the balance it reports cannot be left out (`BanksRow`).
        "excludable": not view.bank_counts,
        "says": item.says,
    }
    if may_leave is None or viewer is None:
        return found
    # Told only on the viewer's own desk: whether the row waits to be told where its money
    # went, the leave it stands under, and what else the desk would do with it.
    return found | {
        "elsewhere": view.one_sided,
        "left": _left(left, viewer) if left is not None else None,
        "may": {"leave": may_leave, "scope": _merchant(view) is not None},
    }


def _standing(view: ItemView) -> str:
    if view.one_sided:
        return "elsewhere"
    match view.decision.state:
        case State.UNREVIEWED:
            return "waiting"
        case State.REVIEWED:
            return "reviewed"
        case State.REJECTED:
            return "excluded"


def _merchant(view: ItemView) -> str | None:
    """The merchant a row is from, by `hearth.merchants`, the one rule suggestions use."""
    return merchant(view.item.payee, view.item.narration)


def _earlier(view: ItemView) -> Answer:
    booked = view.decision.account if view.decision.state is State.REVIEWED else None
    return {
        "date": day(view.item.date),
        "amount": row_amount(view.item.amount, view.item.currency),
        "currency": view.item.currency,
        "decision": _standing(view),
        "category": _category(booked or (view.item.proposed if view.unreviewed else None)),
    }


def _where(found: WhereAnswer) -> Answer:
    return _asks(found) | {"rows": [_row(row) for row in found.group.rows]}


def _asks(found: WhereAnswer) -> Answer:
    """What one group of "Where did it go?" asks, and what may answer it."""
    group = found.group
    learned = group.learned
    return {
        "key": group.key,
        "title": group.title,
        "question": group.question.value,
        # Sums of the rows it lists, exactly, as the rows are written (``amounts``).
        "total": row_amount(group.total),
        "moved": row_amount(group.moved),
        "left_out": _apart(group.left_out),
        "since": day(group.since),
        "mask": group.mask,
        "described_once": group.described_once,
        "learned": (
            None
            if learned is None
            else {
                "account": {"id": learned.account.id, "name": learned.account.name},
                "like": learned.like,
            }
        ),
        "accounts": [{"id": a.id, "name": a.name} for a in found.accounts],
        "categories": [_category(name) for name in found.categories],
        "chosen": found.chosen,
        "by_account": found.by_account,
    }


@dataclass(frozen=True, slots=True)
class Since:
    """Where a sitting began, as `starts` told it then: the viewer's newest ruling and newest
    leave, each a token, or None for a sitting about to begin."""

    ruling: str | None
    leave: str | None


def read_sitting(given: Given) -> Since:
    """`since` and `since_leave`, both or neither: what `starts` said when the sitting began."""
    only(given, frozenset({"since", "since_leave"}))
    if ("since" in given) != ("since_leave" in given):
        raise Malformed
    if "since" not in given:
        return Since(None, None)
    return Since(token_in(given, "since"), token_in(given, "since_leave"))


def sitting_screen(view: Disclosure, asked: object, around: Around) -> Answer:
    """What the viewer decided in Review since a sitting began, newest first, each in words
    and whether Undo still takes it back (``ReviewDesk.sitting``), so Command-Z steps back
    through the sitting one decision at a time; and where a sitting beginning now begins,
    which the app keeps for as long as it runs: a sitting ends when the app quits."""
    assert isinstance(asked, Since)  # noqa: S101 - read by `read_sitting`
    desk = _desk(view, around)
    viewer = around.teller
    # The viewer's own newest of each, never anyone's: how many others ruled is not theirs.
    (since, ruled_at), (since_leave, left_at) = desk.sitting_starts()
    starts = {
        "since": told(Numbered.RULING, since, viewer, ruled_at),
        "since_leave": told(Numbered.LEAVE, since_leave, viewer, left_at),
    }
    if asked.ruling is None or asked.leave is None:
        return {"starts": starts, "steps": []}
    # Read back against only the viewer's own, 0 for none: a token that names none of them,
    # held from before a database was restored, say, begins a sitting with nothing in it.
    ruling = resolve(asked.ruling, Numbered.RULING, ((0, None), *desk.own_rulings()), viewer)
    leave = resolve(asked.leave, Numbered.LEAVE, ((0, None), *desk.own_leaves()), viewer)
    if ruling is None or leave is None:
        return {"starts": starts, "steps": []}
    return {
        "starts": starts,
        "steps": [
            {
                "ruling": told(Numbered.RULING, step.ruling, viewer, step.at)
                if step.ruling
                else None,
                "leave": told(Numbered.LEAVE, step.leave, viewer, step.at) if step.leave else None,
                "said": step.said,
                "rows": step.rows,
                "at": moment(step.at),
                "undoable": step.undoable,
            }
            for step in desk.sitting(ruling, leave)
        ],
    }
