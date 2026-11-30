"""Every account the viewer may see, its balance, and how hearth knows that balance.

The native app's sidebar, its list of accounts and an account's own page are built from this.
An account is listed only when the viewer may see its balance or its transactions, as on its
web page (``Disclosure.account``). Each says what its balance rests on, and every absence is
its own state, never a blank: a balance not shared with the viewer, one hearth does not see,
one not known yet, one being brought in, and one whose check against its bank failed.

What goes with which facet follows the pages. The balance, what kind of account it is and
whether it agrees with its bank go with its balances; the day its data reaches and the day
its bank's balance covers are when its money last moved, which goes with its transactions;
why a balance is not known, and that a connection needs its member, go to the owners and the
connection's holder alone.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from beancount.core.data import Balance, Transaction

from hearth import amounts, figures
from hearth.accounts import Account
from hearth.amounts import written_sum
from hearth.books import CURRENCY, indexed, kept_in
from hearth.connections import Connection, State
from hearth.disclosure.common import Household, MemberRef, PartRef, Worth
from hearth.disclosure.gate import WITHHELD, Disclosed, Withheld
from hearth.disclosure.holdings import HeldAccount, HoldingsView
from hearth.disclosure.journal import (
    Exchanged,
    Opening,
    exchanged,
    opening,
    running,
    runs,
    runs_from,
)
from hearth.disclosure.people import AccountRow, account_rows
from hearth.names import household_name
from hearth.plaid.opening import anchors, held, reconciling
from hearth.reports.coverage import Span
from hearth.review.hand import is_count
from hearth.sharing import Facet
from hearth.valuation.networth import NetWorth, account_value


class Standing(StrEnum):
    """What an account's balance rests on, as far as the viewer may be told."""

    MATCHES = "matches"
    """It agrees with the balance its bank last reported, which hearth checks it against."""
    HOLDINGS = "holdings"
    """It is what its brokerage last reported the account holds, valued at hearth's prices."""
    CHECKED = "checked"
    """It agrees with a balance check the books hold, such as a statement's closing balance."""
    UNCHECKED = "unchecked"
    """It is what the books hold, and nothing in them checks it against a bank."""
    NOT_KNOWN = "not_known"
    """The books do not know it yet: not zero, not known."""
    ARRIVING = "arriving"
    """Hearth is bringing the account in now; its balance follows."""
    UNSEEN = "unseen"
    """Hearth does not see the account, and is never told its balance (`books.unseen`)."""
    FAILED = "failed"
    """The latest recompute found the books disagree with its bank, or a statement; the
    balance shown is from the books before."""
    WITHHELD = "withheld"
    """Its balance is not shared with the viewer."""


GROUPS = {"Cash": "Cash", "Credit": "Credit", "Investments": "Investments"}
"""The viewer's own accounts are grouped by kind, in this order, as the pages group them."""

UNSEEN_GROUP = "Not seen by hearth"


@dataclass(frozen=True, slots=True)
class Failed:
    """A balance check that failed: what the books say, what was asserted, and as of when."""

    asserted: Decimal
    computed: Decimal
    as_of: date


@dataclass(frozen=True, slots=True)
class AccountStanding:
    id: str
    name: str
    owners: tuple[MemberRef, ...]
    part: PartRef
    kind: Disclosed[str]
    """"Cash", "Credit" or "Investments", read off its positions, so it goes with its balance."""
    balance: Disclosed[Worth]
    standing: Standing
    why: str | None
    """Why its balance is not known (``plaid.opening.Unknown``), told to its owners alone."""
    checked: Disclosed[date | None]
    """The last day its bank's balance, or the books' latest check of it, covers."""
    failed: Failed | None
    updated: Disclosed[date | None]
    """The last day its data is known through (`figures.last_day`)."""
    behind: Disclosed[bool]
    """Whether that day is long enough before the books' own day to say so (`books.behind`)."""
    priced: date | None
    """For a brokerage account whose balance the viewer may see, its newest price's day."""
    transactions: bool
    """Whether the viewer may see its transactions."""
    spans: Disclosed[tuple[Span, ...]]
    institution: str | None
    """Where it is: its bank's name, from the viewer's own connection to it, or as its owner
    named it for an account hearth does not see. Nobody else's connection is ever named."""
    mask: str | None
    attention: bool
    """Whether the viewer's own connection that feeds it has to be signed in to again."""
    unseen_kind: str | None = None
    """What kind of account its owner said one hearth does not see is, in their words."""
    reconciling: bool = False
    """Whether its bank's balance agrees with the books only by an entry reconciling the
    imported ledger with the bank that nobody has confirmed yet (``books.reconciling``): its
    balance is then not shown as matching its bank. Told with its balance."""
    counting: bool = False
    """Whether a difference between one of its counts and the books waits in Review, placed
    or confirmed by nobody yet (``Books.count_waits``): its balance is then not shown as checked.
    Told with its balance, as `reconciling` is."""
    unseen_between: Disclosed[tuple[date, date] | None] = None
    """For a carried account, the days from its cut-over that neither the imported ledger nor
    its bank's history holds (``books.unseen_between``), which go with its transactions."""
    held_back: Disclosed[tuple[date, date] | None] = None
    """For a matched account not carried on yet, the last day its imported ledger knows of it
    today and the day ahead its ledger holds an entry on (``books.held_back``), which go with
    its transactions."""
    ledger_account: str | None = None
    """Where the ledger keeps it, the name a person who keeps a ledger thinks of it by: told to
    its owners alone, as a ledger's names are; None to anyone else."""
    closed: bool = False
    """Whether the books close it by their own day. Told with its balance, which a close
    says is nothing; to anyone else it is never closed."""
    currency: str | None = None
    """What `balance` is in, on the account's own page: the currency it is kept in, where that
    is not the books' (``books.kept_in``); None where it is the books', as in every list."""


@dataclass(frozen=True, slots=True)
class AccountGroup:
    name: str
    accounts: tuple[AccountStanding, ...]
    yours: bool
    """Whether these are the viewer's own accounts, alone or jointly; otherwise someone else's
    the viewer may see into, named by their owners."""


@dataclass(frozen=True, slots=True)
class AccountNode:
    """One place in the ledger's own hierarchy of a group's accounts: an account, a parent of
    some, or both."""

    name: str
    """What the tree calls it: the household's own name for the account where it has one,
    else the last part of where the ledger keeps it."""
    path: str | None
    """Where the ledger keeps it, in full; None for an account of someone else's, whose
    ledger's names are theirs."""
    account: AccountStanding | None
    """The account kept there, if one is: a parent may be only where others are kept."""
    total: Worth | None
    """For a parent, what every account beneath it adds up to, its own included; None for an
    account with nothing beneath it, and wherever any account beneath it has a balance the
    viewer is not told or that is not known, as a sum without it would be a sum of nothing in
    particular."""
    children: tuple[AccountNode, ...]


@dataclass(slots=True)
class _Place:
    path: str | None
    account: AccountStanding | None = None
    beneath: dict[str, _Place] = field(default_factory=dict)


def tree(group: AccountGroup) -> tuple[AccountNode, ...]:
    """The group's accounts as the ledger nests them, under the kind the group already says,
    so a path's first part (``Assets``, ``Liabilities``) is no level of its own. Each level is
    in the ledger's order, by name; an account whose ledger name the viewer is not told, as of
    another member's, stands at the top by its name, after the rest. Made from the group's own
    accounts alone, so it names no place but where an account of the viewer's is kept, and sums
    nothing they are not told."""
    top = _placed(group)
    return tuple(_node(part, place) for part, place in sorted(top.beneath.items()))


def group_total(group: AccountGroup) -> Worth | None:
    """What every account of the group adds up to, by the rule a parent's total is given
    (`AccountNode.total`)."""
    return _total(_placed(group))


def _placed(group: AccountGroup) -> _Place:
    top = _Place("")
    for found in group.accounts:
        if found.ledger_account is None:
            # After every path, by name: no path begins with this.
            top.beneath[f"\uffff{found.name}\u0000{found.id}"] = _Place(None, found)
            continue
        parts = found.ledger_account.split(":")
        skipped = 1 if len(parts) > 1 else 0
        place = top
        for depth in range(skipped, len(parts)):
            path = ":".join(parts[: depth + 1])
            place = place.beneath.setdefault(parts[depth], _Place(path))
        place.account = found
    return top


def _node(part: str, place: _Place) -> AccountNode:
    children = tuple(_node(p, beneath) for p, beneath in sorted(place.beneath.items()))
    found = place.account
    name = part
    if found is not None and (
        found.ledger_account is None or found.name != household_name(found.ledger_account)
    ):
        name = found.name
    return AccountNode(
        name=name,
        path=place.path,
        account=found,
        total=_total(place) if children else None,
        children=children,
    )


def _total(place: _Place) -> Worth | None:
    balances: list[Worth] = []
    stack = [place]
    while stack:
        here = stack.pop()
        stack.extend(here.beneath.values())
        if here.account is None:
            continue
        balance = here.account.balance
        if (
            isinstance(balance, Withheld)
            or here.account.standing is Standing.UNSEEN
            or not balance.is_known
        ):
            return None
        balances.append(balance)
    # Each account's balance is a leaf of the total, written to the cent once, and the total
    # what they add up to as written (``amounts.written_sum``), so the tree foots.
    return Worth(
        value=written_sum((b.value for b in balances), CURRENCY),
        unpriced=tuple(sorted({u for b in balances for u in b.unpriced})),
    )


def visible(h: Household, account: Account) -> bool:
    """Whether the viewer may see the account at all: its balance or its transactions."""
    return h.gate.may(Facet.ACCOUNT_BALANCES, account.owners) or h.gate.may(
        Facet.TRANSACTIONS, account.owners
    )


def standings(
    h: Household,
    accounts: Sequence[Account],
    connections: Sequence[Connection],
    failed: tuple[str, Failed] | None,
) -> tuple[AccountGroup, ...]:
    """Every account the viewer may see, grouped: theirs by kind, then those hearth does not
    see, then everyone else's they may see into, by whose they are."""
    shown = [a for a in accounts if visible(h, a)]
    found = [standing(h, a, connections, failed) for a in shown]
    groups: list[AccountGroup] = []
    yours = [s for s, a in zip(found, shown, strict=True) if h.viewer.id in a.owners]
    for kind, name in GROUPS.items():
        rows = [s for s in yours if s.standing is not Standing.UNSEEN and s.kind == kind]
        if rows:
            groups.append(AccountGroup(name, _sorted(rows), yours=True))
    unseen = [s for s in yours if s.standing is Standing.UNSEEN]
    if unseen:
        groups.append(AccountGroup(UNSEEN_GROUP, _sorted(unseen), yours=True))
    theirs = [s for s, a in zip(found, shown, strict=True) if h.viewer.id not in a.owners]
    for part in h.parts:
        rows = [s for s in theirs if s.part.owners == h.part_ref(part).owners]
        if rows:
            groups.append(AccountGroup(h.part_ref(part).owner_names, _sorted(rows), yours=False))
    return tuple(groups)


def _sorted(rows: Sequence[AccountStanding]) -> tuple[AccountStanding, ...]:
    """By kind, where the viewer may know it, then by name, as the pages list accounts."""
    kinds = list(GROUPS)

    def order(row: AccountStanding) -> tuple[int, str]:
        kind = row.kind if isinstance(row.kind, str) and row.kind in kinds else None
        return (kinds.index(kind) if kind else len(kinds), row.name)

    return tuple(sorted(rows, key=order))


def standing(
    h: Household,
    account: Account,
    connections: Sequence[Connection],
    failed: tuple[str, Failed] | None,
    *,
    own: bool = False,
) -> AccountStanding:
    """One account the viewer may see (`visible`), and what its balance rests on. With `own`,
    as its own page tells it: its balance in its own currency (``books.kept_in``), never
    converted, where that is not the books'. Every list converts it, as a household figure."""
    gate, books = h.gate, h.books
    balances = gate.may(Facet.ACCOUNT_BALANCES, account.owners)
    transactions = gate.may(Facet.TRANSACTIONS, account.owners)
    ledger = account.ledger_account
    row: AccountRow | None = account_rows(h, [account])[0] if balances else None
    unseen = ledger in books.unseen
    check = _latest_check(h, ledger)
    feeding = next((c for c in connections if ledger in c.ledger_accounts), None)
    why = books.unknown.get(ledger) if gate.may_see_why_unknown(account.owners) else None
    failure = failed[1] if failed is not None and failed[0] == ledger and balances else None
    updated = h.updated(account) if transactions and not unseen else None
    history = gate.may_see_balance_history(account.owners)
    kept = kept_in(books, ledger) if own else books.currency
    balance: Disclosed[Worth] = row.value if row else WITHHELD
    if row is not None and kept != books.currency:
        balance = replace(row.value, value=held_in(books.today, ledger, kept), unpriced=())

    def told(check: Balance) -> bool:
        return history or (anchors(check) and not is_count(check))

    return AccountStanding(
        id=account.id,
        name=account.name,
        owners=tuple(h.ref(m) for m in h.members if m.id in account.owners),
        part=h.part_ref(next(p for p in h.parts if p.owners == account.owners)),
        kind=row.kind if row else WITHHELD,
        balance=balance,
        standing=_standing(
            row,
            unseen,
            check,
            failure,
            ledger in books.reconciling,
            counting=ledger in books.count_waits,
        ),
        why=why.value if why is not None and row is not None and not row.value.is_known else None,
        # A count, or a check of the household's own ledger, is a member's word of what the
        # account held, never told without how its balance came to be: nothing says its day.
        # A bank's says only that the bank was asked.
        checked=(
            (check.date - timedelta(days=1) if check and told(check) else None)
            if transactions
            else WITHHELD
        ),
        failed=failure,
        updated=updated if transactions else WITHHELD,
        # Only an account a bank reports can stop arriving: one kept in a ledger alone, or by
        # hand, ends where its entries end, which is no sign of anything gone wrong.
        behind=(
            (books.behind(updated) if updated and ledger in books.reported else False)
            if transactions
            else WITHHELD
        ),
        priced=row.priced if row and row.invested else None,
        transactions=transactions,
        spans=gate.disclose(Facet.TRANSACTIONS, account.owners, lambda: _spans(h, account)),
        institution=(
            account.named.institution
            if unseen and account.named
            else feeding.institution
            if feeding
            else None
        ),
        mask=account.named.mask if unseen and account.named else None,
        attention=feeding is not None and feeding.state is State.EXPIRED,
        unseen_kind=account.named.kind.label if unseen and account.named else None,
        reconciling=row is not None and ledger in books.reconciling,
        counting=row is not None and ledger in books.count_waits,
        unseen_between=gate.disclose(
            Facet.TRANSACTIONS, account.owners, lambda: books.unseen_between.get(ledger)
        ),
        held_back=gate.disclose(
            Facet.TRANSACTIONS, account.owners, lambda: books.held_back.get(ledger)
        ),
        ledger_account=ledger if h.viewer.id in account.owners else None,
        closed=row is not None and _closed(h, ledger),
        currency=None if kept == books.currency else kept,
    )


def held_in(valuation: NetWorth, ledger_account: str, currency: str) -> Decimal:
    """What `ledger_account` held of `currency` in `valuation`, in its own units, exactly."""
    return sum(
        (
            p.holding.units
            for p in valuation.positions
            if p.holding.account == ledger_account and p.holding.commodity == currency
        ),
        Decimal(0),
    )


def _closed(h: Household, ledger: str) -> bool:
    """Whether the books close `ledger` on or before their own day."""
    closed = h.books.closes.get(ledger)
    return closed is not None and closed <= h.books.as_of


def _standing(
    row: AccountRow | None,
    unseen: bool,
    check: Balance | None,
    failure: Failed | None,
    reconciling: bool = False,
    *,
    counting: bool = False,
) -> Standing:
    if unseen:
        return Standing.UNSEEN
    if row is None:
        return Standing.WITHHELD
    if failure is not None:
        return Standing.FAILED
    if row.arriving:
        return Standing.ARRIVING
    if not row.value.is_known:
        return Standing.NOT_KNOWN
    if check is None:
        return Standing.UNCHECKED
    if held(check):
        return Standing.HOLDINGS
    if is_count(check):
        # A member's word, never a bank's: checked by it, unless what it and the books
        # disagree by still waits in Review.
        return Standing.UNCHECKED if counting else Standing.CHECKED
    if anchors(check) and reconciling:
        # Not proved by its bank until someone confirms what the ledger and the bank differ by.
        return Standing.UNCHECKED
    return Standing.MATCHES if anchors(check) else Standing.CHECKED


def _latest_check(h: Household, ledger_account: str) -> Balance | None:
    """The newest balance check the books hold of the account, in their currency or, for a
    brokerage's holdings, of anything it holds. Every one passed: books that fail one are not
    books (``books.compute``)."""
    books = h.books
    latest: Balance | None = None
    # The first of the newest day's, read from the newest back.
    for place in reversed(indexed(books).told(ledger_account, everything=True)):
        entry = books.entries[place]
        if not isinstance(entry, Balance):
            continue
        if latest is not None and entry.date < latest.date:
            break
        latest = entry
    return latest


def _spans(h: Household, account: Account) -> tuple[Span, ...]:
    coverage = h.coverage(account)
    return coverage.spans if coverage else ()


@dataclass(frozen=True, slots=True)
class BalancePoint:
    """What an account held at the end of one day, at market value: a month end, or the day
    its data is known through."""

    day: Disclosed[date]
    """Withheld from a viewer who may not see the account's transactions: the last point's day
    is the day its data is known through, which goes with them, as the page's `updated` does."""
    value: Decimal
    is_floor: bool
    """It leaves out a holding with no price, so it is at least `value`."""
    priced: date | None = None
    """The newest price day behind `value`, for an account holding anything priced: the last
    point is valued at today's prices, as the page's balance is, whatever day it is dated."""
    ledger: bool = False
    """A carried account's point before its cut-over: the imported ledger's own figure, which
    its bank's balance has not been met against (``books.carried``)."""
    reconciling: bool = False
    """A carried account's point from its cut-over on, while its difference with its bank waits
    in Review: it folds in that difference, which nobody has confirmed (``books.reconciling``),
    as the account's page says of its balance."""
    securities: bool = False
    """Whether it held anything but its own currency that day, a security or money in another:
    then it is what prices make of what it held, never its opening and rows."""


def balance_history(h: Household, account: Account) -> Disclosed[tuple[BalancePoint, ...]]:
    """What the account held at the end of each month the books know it through, then on the
    day it is known through (`balance_points`), for whoever may see its balance; to a viewer
    who may not see how it came to be (`access.may_see_balance_history`), the last point
    alone, the balance its page shows."""

    def told() -> tuple[BalancePoint, ...]:
        points = balance_points(h, account)
        if h.gate.may_see_balance_history(account.owners):
            return points
        # The balance its page shows, and nothing of when it last moved: its day goes with its
        # transactions, as the page's `updated` does.
        if not points:
            return ()
        last = points[-1]
        day = h.gate.disclose(Facet.TRANSACTIONS, account.owners, lambda: last.day)
        return (replace(last, day=day),)

    return h.gate.disclose(Facet.ACCOUNT_BALANCES, account.owners, told)


def balance_points(h: Household, account: Account) -> tuple[BalancePoint, ...]:
    """Each month end of the books' history the account's balance is known on, then today.

    Never a day hearth does not know the account on: none for an account it does not see
    (`books.unseen`) or whose balance it does not hold (`books.unanchored`, `books.awaiting`);
    none before the account opened, before its brokerage first said what it held
    (`books.positioned`), inside the days neither its imported ledger nor its bank holds
    (`books.unseen_between`), or after the day its data is known through (`figures.last_day`)
    or its imported ledger knows it through while it holds it back (`books.held_back`).
    The last point is the balance the account's page shows, so the line ends where it does,
    dated the day the books know it through: today's, unless its data ends earlier, when a
    figure drawn as today's would be a stale one passed off as current. A carried account's
    points before its cut-over are the imported ledger's own (`BalancePoint.ledger`), and those
    from it on fold in its difference with its bank, marked while it is unconfirmed
    (`BalancePoint.reconciling`)."""
    books, ledger = h.books, account.ledger_account
    if ledger in books.unseen or ledger in books.unanchored or ledger in books.awaiting:
        return ()
    opened = next((c.opened for c in books.coverage if c.account == ledger), None)
    known = [d for d in (opened, books.positioned.get(ledger)) if d is not None]
    if not known:
        return ()
    first = max(known)
    through = figures.last_day(books, [account])
    held_back = books.held_back.get(ledger)
    if held_back is not None:
        through = held_back[0] if through is None else min(through, held_back[0])
    gap = books.unseen_between.get(ledger)
    last = books.as_of if through is None else min(through, books.as_of)
    cut_over = books.carried.get(ledger)
    unconfirmed = ledger in books.reconciling

    kept = kept_in(books, ledger)

    def point(valuation: NetWorth, day: date) -> BalancePoint:
        held = [p for p in valuation.positions if p.holding.account == ledger]
        before = cut_over is not None and day < cut_over
        others = any(p.holding.commodity != kept for p in held)
        if kept != books.currency and not others:
            # In its own currency, as its page's balance is: its units, never converted.
            return BalancePoint(day=day, value=held_in(valuation, ledger, kept), is_floor=False)
        return BalancePoint(
            day=day,
            value=account_value(held, valuation.currency),
            is_floor=any(p.value is None for p in held),
            priced=max((p.quote.as_of for p in held if p.quote), default=None),
            ledger=before,
            reconciling=cut_over is not None and not before and unconfirmed,
            securities=others,
        )

    points = []
    for valuation in books.month_ends:
        day = valuation.as_of
        # The last point is the day the data is known through; a month end on it is that one.
        if day < first or day >= last:
            continue
        if gap is not None and gap[0] <= day <= gap[1]:
            continue
        points.append(point(valuation, day))
    points.append(point(books.today, last))
    return tuple(points)


@dataclass(frozen=True, slots=True)
class OnReview:
    """What of an account's balance rests on rows nobody has reviewed yet: how many of the rows
    its running balance runs through are unreviewed, and how much they moved it. A difference
    with its bank waiting in Review is said by its standing (`reconciling`), not here.

    A row its bank sent moves the account by the bank's amount whatever it is booked as, so
    what waits on review is mostly where the money went; but a row may yet be moved, split or
    ruled not a transaction, so the page says how much of the balance stands on rows nobody
    has checked."""

    rows: int
    moved: Decimal
    """What those rows moved the account by, in the books' currency, through today."""


def on_review(h: Household, account: Account) -> OnReview | None:
    """`OnReview` for whoever may see both the account's balance and its transactions, as it
    counts rows and says how much they moved; None for anyone else, and for an account whose
    balance is not a sum of its rows at all (`journal.runs`). One that holds or held a security
    is told it all the same: how many of its rows wait, and what they moved, is no less true
    for its balance being what prices make of it."""
    if not runs(h, account):
        return None
    ledger, books = account.ledger_account, h.books
    gap = books.unseen_between.get(ledger)
    rows, moved = 0, Decimal(0)
    for place in indexed(books).told(ledger):
        entry = books.entries[place]
        if entry.date > books.as_of:
            break
        # Its difference with its bank is in its opening, never a row of its own journal.
        if not isinstance(entry, Transaction) or entry.flag != "!" or reconciling(entry):
            continue
        if gap is not None and gap[0] <= entry.date <= gap[1]:
            continue
        mine = [
            p.units.number
            for p in entry.postings
            if p.account == ledger
            and p.units is not None
            and p.units.currency == kept_in(books, ledger)
            and p.units.number is not None
        ]
        if mine:
            rows += 1
            moved += sum(mine, Decimal(0))
    # What rows the viewer sees listed add up to, exactly, padded to the places of the books'
    # one currency (`books.CURRENCY`), so none reads as "0" (``amounts.written``).
    return OnReview(rows, amounts.written(moved, kept_in(books, ledger)))


@dataclass(frozen=True, slots=True)
class AccountHistory:
    """An account's own page beyond its standing: what it held at each month end and today
    (`balance_history`), what it holds now when that is securities (`held`), and what of its
    balance rests on rows nobody has reviewed (`on_review`)."""

    points: Disclosed[tuple[BalancePoint, ...]]
    held: HeldAccount | None
    """Its holdings, as Holdings lists them, for whoever may see its balance; None for anyone
    else and for an account Holdings does not list."""
    on_review: OnReview | None
    runs_from: date | None = None
    """The day of the account's last difference with its bank, which its running balance
    starts after, from the imported ledger's balance then (`journal.runs_from`); None when it
    runs from the account's first entry, and for whoever is told no running balance."""
    opening: Opening | None = None
    """What it held before the first entry its running balance runs through (`journal.opening`),
    so its balance on any day is that and its entries since; None wherever the running balance
    is not told."""
    holds_other: bool = False
    """Whether it holds anything but its own currency today, a security or money in another,
    for whoever may see its balance: what prices make of it, never its opening and rows."""
    exchanged: Exchanged = ()
    """What changing other money for its own moved it by that no row holds, from each day on
    (`journal.exchanged`): on a day it holds its own money alone, its balance is its `opening`,
    its rows and this. Told with its `opening`, to whoever may see how its balance came to be."""


def history(h: Household, account: Account, listed: HoldingsView) -> AccountHistory:
    """`AccountHistory` for one account the viewer may see. `listed` is what Holdings shows the
    viewer, which already holds only accounts whose balances they may see."""
    return AccountHistory(
        points=balance_history(h, account),
        held=next((a for a in listed.accounts if a.id == account.id), None),
        on_review=on_review(h, account),
        # With the running balance it starts, and only where one is told (`journal.running`).
        runs_from=runs_from(h, account) if running(h, account) is not None else None,
        opening=opening(h, account),
        exchanged=exchanged(h, account),
        holds_other=h.gate.may(Facet.ACCOUNT_BALANCES, account.owners)
        and any(
            p.holding.commodity != kept_in(h.books, account.ledger_account)
            for p in h.books.today.positions
            if p.holding.account == account.ledger_account
        ),
    )
