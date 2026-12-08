"""What one viewer may see of the household, assembled for rendering.

This package is the only place that reads the books and ownership on behalf of a page. Pages
receive the views built here and nothing else, so a figure the viewer may not see is never
computed into a view, let alone rendered into a response. Every decision goes through one
``Gate`` (``hearth.disclosure.gate``), the only importer of ``hearth.access``.

Anything that does not exist and anything the viewer may not see raise the same
``Concealed``, so a response can never tell the two apart.
"""

import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import islice
from typing import TYPE_CHECKING

from hearth import audit, members, ownbooks, sharing
from hearth.accounts import Account, all_accounts
from hearth.audit import EventKind
from hearth.books import Books, Failure, Ruled, Status, indexed, reviewers_of
from hearth.catalogue import Action, Catalogue, CatalogueStore, Subject
from hearth.connections import Answered, Connection, Connections, State
from hearth.disclosure import categories as categories_view
from hearth.disclosure import grouping, statements
from hearth.disclosure import spending as spending_view
from hearth.disclosure.balances import (
    AccountGroup,
    AccountHistory,
    AccountStanding,
    Failed,
    history,
    standing,
    standings,
)
from hearth.disclosure.balances import visible as _visible
from hearth.disclosure.common import (
    IDENTITY_HUES,
    Household,
    LeftOut,
    MemberRef,
    PartRef,
    Worth,
    left_out,
)
from hearth.disclosure.gate import (
    WITHHELD,
    Concealed,
    Disclosed,
    Gate,
    Withheld,
    may_administer,
    may_amend,
    may_learn,
    may_review,
)
from hearth.disclosure.holdings import HoldingsView, PriceHistory, holdings, price_history
from hearth.disclosure.household import HouseholdView, household
from hearth.disclosure.journal import (
    ByRows,
    Entry,
    Exchanged,
    Filter,
    Journal,
    Opening,
    Show,
    Within,
    held_by_rows,
    journal,
    newest,
)
from hearth.disclosure.journal import exchanged as journal_exchanged
from hearth.disclosure.journal import opening as journal_opening
from hearth.disclosure.naming import Namer
from hearth.disclosure.people import (
    AccountRow,
    Day,
    OwnMonth,
    PersonView,
    account_rows,
    days,
    other_side,
    own_month,
    person,
    person_of,
)
from hearth.disclosure.whose import EVERY, Choice
from hearth.disclosure.whose import choices as whose_choices
from hearth.disclosure.worth import NetWorthView, PrivateHoldings, net_worth
from hearth.figures import COMPARE_FROM_DAY, Pace, covers, lines
from hearth.members import Member, MemberId
from hearth.months import Month
from hearth.names import Labels
from hearth.reports.balances import AssertionCheck
from hearth.reports.coverage import Span
from hearth.reports.statements import Columns
from hearth.review.pile import Cause, Unheld
from hearth.sharing import Facet, SharingChoices
from hearth.valuation.networth import Freshness

if TYPE_CHECKING:
    # hearth.review and hearth.plaid raise this package's Concealed, so they are imported where
    # they are used.
    from pathlib import Path

    from hearth.clock import Clock
    from hearth.config import Settings
    from hearth.disclosure.ledger import LedgerDesk
    from hearth.plaid.connector import Connector, Runner
    from hearth.plaid.setup import PlaidSetup
    from hearth.review.desk import Decision, ReviewDesk
    from hearth.review.entries import Amended, Editable
    from hearth.review.entrydesk import EntryDesk
    from hearth.review.hand import Made
    from hearth.review.pile import PileItem
    from hearth.review.rulings import RulingStore

EARLIEST = date(1900, 1, 1)
"""Where the newest rows are looked for back to: before any history the books hold."""

MOST_A_DAY = 1_000_000
"""More rows than any one day of a journal holds: the whole of a day is read to place a row."""

__all__ = [
    "COMPARE_FROM_DAY",
    "WITHHELD",
    "AccountGroup",
    "AccountRow",
    "AccountStanding",
    "ActivityLine",
    "Bank",
    "BankAccount",
    "Concealed",
    "Day",
    "Disclosed",
    "Disclosure",
    "FailureNotice",
    "Filter",
    "HoldingsView",
    "HouseholdView",
    "Journal",
    "LeftOut",
    "MemberRef",
    "NetWorthView",
    "Pace",
    "PartRef",
    "PersonView",
    "PriceHistory",
    "Withheld",
    "Worth",
    "left_out",
    "may_administer",
    "may_learn",
    "review_decisions",
    "rulings_in",
]

OUTSIDER = Member(MemberId(0), "", "", is_admin=False, must_change_password=False)
"""A household member who owns nothing: what anyone else sees, for the sharing preview."""


@dataclass(frozen=True, slots=True)
class ActivityLine:
    at: datetime
    kind: EventKind
    actor: MemberRef | None
    subject: MemberRef | None
    detail: str


@dataclass(frozen=True, slots=True)
class Bank:
    """One of the viewer's own connections, as fresh as it is."""

    institution: str
    synced_at: datetime | None
    """When its bank was last asked and answered in full."""
    needs_sign_in: bool
    """Its bank wants its member to sign in again, which Link's update mode does: in the
    pages, or from the app through ``hearth link``."""
    answered: Answered | None
    """How it answered the last time this hearth asked it; None when it has not asked it."""
    accounts: tuple[BankAccount, ...] = ()
    """The accounts it feeds that the viewer may see, as Accounts lists them."""
    item_id: str | None = None
    """The Plaid Item it is, which the doorway tells the viewer only as a token of their own."""


@dataclass(frozen=True, slots=True)
class NotHeld:
    """A row of the viewer's own ledger marked for review that Review does not hold, as they
    are told it: by what they may see of it, and why, in words."""

    file: str
    date: date
    payee: str | None
    narration: str
    amount: Decimal | None
    currency: str | None
    account: Account
    why: str


AS_WRITTEN = "It still counts in your figures, exactly as your ledger has it."
"""What is true of every row Review does not hold, said last."""

UNHELD_SAID: Mapping[Cause, str] = {
    Cause.NO_GROUP: "Your ledger marks it to check, but not in a way Review can keep a decision"
    " on.",
    Cause.POSTINGS: "Review asks only about a transaction with two sides, the account and"
    " where the money went; this one has {sides}.",
    Cause.NO_AMOUNT: "Your ledger does not say how much it moved in or out of the account.",
    Cause.NO_MONEY: "It moves an investment at what it cost rather than money, so no list"
    " shows it as a transaction and Review does not ask about it.",
    Cause.TWICE: "Another transaction in your ledger is marked to check with the same label, so"
    " Review asks only about that one.",
}
"""Why Review does not hold a row, by its cause, in words for a person who has never seen a
ledger's insides: one place to change them. `TWICE` only where the viewer may see the other
entry; otherwise `UNHELD_UNUSABLE`."""

UNHELD_UNUSABLE = "Your ledger marks it to check, but with a label Review cannot use."
UNHELD_RULED = "Your earlier decision on it no longer applies."


def _unheld_why(found: Unheld, twin_seen: bool) -> str:
    """Why Review does not hold a row, in words that tell nothing of an entry the viewer may
    not see: of a review id two entries share, the cause only where the viewer may see the
    other."""
    if found.cause is Cause.TWICE and not twin_seen:
        why = UNHELD_UNUSABLE
    else:
        why = UNHELD_SAID[found.cause].format(sides=found.postings)
    if found.ruled:
        why += f" {UNHELD_RULED}"
    return f"{why} {AS_WRITTEN}"


@dataclass(frozen=True, slots=True)
class BankAccount:
    """An account a connection feeds that the viewer may see, by its id and name."""

    id: str
    name: str


@dataclass(frozen=True, slots=True)
class FailedCheck:
    account: str
    owners: tuple[MemberRef, ...]
    check: AssertionCheck
    location: str | None
    reported_by: str | None = None
    """The bank whose reported balance failed, when it was a bank's, not a statement's."""

    @property
    def difference(self) -> Decimal:
        return self.check.asserted - self.check.computed

    @property
    def as_of(self) -> date:
        """The last day the balance checked covers: a check is of the start of its day."""
        return self.check.date - timedelta(days=1)


@dataclass(frozen=True, slots=True)
class FailureNotice:
    """Why today's figures are missing. The detail names an account and amounts, so only
    those the account's balances are visible to may read it; everyone else gets one sentence."""

    at: datetime
    summary: str
    showing_from: datetime | None
    detail: Disclosed[FailedCheck] | None


@dataclass(frozen=True, slots=True)
class AccountView:
    """One account, which the viewer may see the balance of, the transactions of, or both.

    What kind of account it is reads off its positions, so it goes with the balance."""

    id: str
    name: str
    owners: tuple[MemberRef, ...]
    spans: Disclosed[tuple[Span, ...]]
    kind: Disclosed[str]
    balance: Disclosed[Worth]
    month: Month
    days: Disclosed[tuple[Day, ...]]
    covered: Disclosed[bool]
    """Whether the account's history is known in full for `month`, so that no transactions
    in it is a fact. It is decided by its transactions, so it goes with them."""
    arriving: bool = False
    """Whether the books have not caught up with the account yet (`Household.arriving`)."""
    unknown: str | None = None
    """Why its balance is not known, when the books say (``books.unknown``), told to its owners
    alone (``access.may_see_why_unknown``)."""
    unseen: UnseenAccount | None = None
    """What else there is to say of an account hearth does not see (`books.unseen`); None for
    any other account."""
    priced: date | None = None
    """For a brokerage account whose balance the viewer may see, the day of the newest price
    its holdings are valued at."""
    unseen_between: Disclosed[tuple[date, date] | None] = None
    """For a carried account, the days from its cut-over that neither the imported ledger nor
    its bank's history holds (``books.unseen_between``), which go with its transactions."""
    held_back: Disclosed[tuple[date, date] | None] = None
    """For a matched account not carried on yet, the last day its imported ledger knows of it
    today and the day ahead its ledger holds an entry on (``books.held_back``), which go with
    its transactions."""


@dataclass(frozen=True, slots=True)
class UnseenAccount:
    """An account hearth does not see, beside its balance, which is never known."""

    kind: str | None
    """What kind of account its owner said it is, in their words: "Bank account", "Loan"."""
    where: str | None
    mask: str | None
    ledger_account: str | None
    """Its ledger name, shown to its owners alone, who move money into it."""
    takes_moves: bool
    """Whether members may say money went to it or came from it: one a member named. One
    claimed that nothing opens takes none (``ownbooks.Derived.unfed``), so a bank connected to
    it later counts nothing twice; until then nothing of it reaches hearth."""
    moves: Disclosed[Moves]
    """What hearth has seen move into and out of it, which goes with its transactions."""
    said: Mapping[str, datetime] = field(default_factory=dict)
    """When the viewer moved each of its rows here, by review id: their own rulings only."""


@dataclass(frozen=True, slots=True)
class Moves:
    """The money hearth has seen move into and out of an account it does not see: a flow, by
    its dates, never what the account holds, which hearth is never told."""

    net: Decimal
    """In less out. What moved, not a balance: interest, and anything spent from the account,
    never reach hearth."""
    count: int
    since: Month | None
    other: str | None
    """The one account every move came from or went to, when the viewer may be told it
    (``access.may_name_other_side``); None when there are several, or it is not theirs."""
    yours: bool
    """Whether the viewer may be told the other side of every move: all of them their own."""


class Disclosure:
    """The household as one viewer is allowed to see it."""

    def __init__(
        self,
        viewer: Member,
        *,
        household: Sequence[Member],
        accounts: Sequence[Account],
        choices: SharingChoices,
        status: Status,
    ) -> None:
        self._viewer = viewer
        self._members = list(household)
        self._accounts = list(accounts)
        self._choices = choices
        self._gate = Gate(viewer, choices)
        self.status = status
        self._catalogue: Catalogue | None = None
        self._chosen: Choice = EVERY
        """Whose money this view shows (`narrowed`): everything the viewer may see, unless
        narrowed to one part they read in full."""

    @classmethod
    def load(cls, conn: sqlite3.Connection, viewer: Member, status: Status) -> Disclosure:
        return cls(
            viewer,
            household=members.all_members(conn),
            accounts=all_accounts(conn),
            choices=sharing.load(conn),
            status=status,
        )

    @property
    def books(self) -> Books | None:
        return self.status.books

    def choices(self) -> tuple[Choice, ...]:
        """Whose money the viewer may choose to be shown: everything they may see, and each
        part their statements read in full (``hearth.disclosure.whose``), whatever this view is
        narrowed to."""
        return whose_choices(self._whole_household())

    @property
    def chosen(self) -> Choice:
        """Whose money this view shows."""
        return self._chosen

    def narrowed(self, choice: Choice) -> Disclosure:
        """This view narrowed to `choice`, one of `choices`: the one place a narrowing is made.
        Its household's parts are cut to the part chosen before any figure is worked out, and
        every figure of it is of that part's accounts alone; every member and account stays
        known to it for naming, as the whole view knows them. A choice not among the viewer's
        is not there."""
        if choice not in self.choices():
            raise Concealed
        return self._under(choice)

    def _whole(self) -> Disclosure:
        """This view, whole: narrowed to nothing."""
        return self if not self._chosen.narrows else self._under(EVERY)

    def _under(self, choice: Choice) -> Disclosure:
        found = Disclosure(
            self._viewer,
            household=self._members,
            accounts=self._accounts,
            choices=self._choices,
            status=self.status,
        )
        found._catalogue = self._catalogue
        found._chosen = choice
        return found

    @property
    def _read(self) -> list[Account]:
        """The accounts this view's figures are of: every account, or the chosen part's."""
        owners = self._chosen.owners
        if owners is None:
            return self._accounts
        return [a for a in self._accounts if a.owners == owners]

    def household(self) -> HouseholdView:
        return household(self._household())

    def you(self) -> PersonView:
        """The viewer's own page, of the accounts they alone own, whatever this view is
        narrowed to."""
        return person_of(self._whole_household(), self._viewer)

    def own_month(self) -> OwnMonth:
        """The viewer's own month so far, and the categories their own accounts' rows book to
        of each kind their page counts, so its figures lead to their rows."""
        return own_month(self._whole_household())

    def person(self, username: str) -> PersonView:
        return person(self._whole_household(), username)

    def net_worth(self) -> NetWorthView:
        return net_worth(self._household())

    def holdings(self) -> HoldingsView:
        """What the investment accounts the viewer may see the balances of hold, what each
        holding cost and is worth, and whose positions are withheld from them."""
        return holdings(self._household())

    def price_history(self, symbol: str) -> PriceHistory:
        """Where the price of a security comes from and every price hearth holds of it, for one
        the viewer may see a holding of; any other is concealed, whoever holds it."""
        return price_history(self._whole_household(), symbol)

    def account(
        self, account_id: str, month: Month, rulings: RulingStore | None = None
    ) -> AccountView:
        """One account, as the viewer may see it. With `rulings`, the page can say which rows of
        an account hearth does not see the viewer moved there, and when."""
        h = self._whole_household()
        account = next((a for a in self._accounts if a.id == account_id), None)
        if account is None or not (
            self._gate.may(Facet.ACCOUNT_BALANCES, account.owners)
            or self._gate.may(Facet.TRANSACTIONS, account.owners)
        ):
            raise Concealed
        row = self._gate.disclose(
            Facet.ACCOUNT_BALANCES, account.owners, lambda: account_rows(h, [account])[0]
        )
        coverage = h.coverage(account)
        # Judged with its part, as `covers` asks, so a quiet month is not read as a gap; but
        # another account with no history yet says nothing of whether this one is whole.
        part = next(p for p in h.parts if p.owners == account.owners)
        judged = [
            a for a in part.accounts if a == account or a.ledger_account not in h.books.awaiting
        ]
        return AccountView(
            id=account.id,
            name=account.name,
            owners=tuple(h.ref(m) for m in h.members if m.id in account.owners),
            spans=self._gate.disclose(
                Facet.TRANSACTIONS, account.owners, lambda: coverage.spans if coverage else ()
            ),
            unseen_between=self._gate.disclose(
                Facet.TRANSACTIONS,
                account.owners,
                lambda: h.books.unseen_between.get(account.ledger_account),
            ),
            held_back=self._gate.disclose(
                Facet.TRANSACTIONS,
                account.owners,
                lambda: h.books.held_back.get(account.ledger_account),
            ),
            kind=row.kind if isinstance(row, AccountRow) else WITHHELD,
            balance=row.value if isinstance(row, AccountRow) else WITHHELD,
            month=month,
            days=self._gate.disclose(
                Facet.TRANSACTIONS, account.owners, lambda: days(h, [account], month)
            ),
            # An account the books hold nothing of yet has no history to be whole, not an empty one.
            covered=self._gate.disclose(
                Facet.TRANSACTIONS,
                account.owners,
                lambda: account.ledger_account not in h.arriving and covers(h.books, judged, month),
            ),
            arriving=isinstance(row, AccountRow) and row.arriving,
            unknown=(
                h.books.unknown.get(account.ledger_account)
                if isinstance(row, AccountRow) and self._gate.may_see_why_unknown(account.owners)
                else None
            ),
            unseen=(
                self._unseen(h, account, rulings)
                if account.ledger_account in h.books.unseen
                else None
            ),
            priced=row.priced if isinstance(row, AccountRow) and row.invested else None,
        )

    def accounts(self, known: Connections) -> tuple[AccountGroup, ...]:
        """Every account the viewer may see, grouped, and what each balance rests on: theirs by
        kind, then those hearth does not see, then others' they may see into, by whose."""
        return standings(self._household(), self._read, self.connections(known), self._failed())

    def accounts_withheld(self) -> tuple[PrivateHoldings, ...]:
        """Each part of the household with accounts, none of which the viewer may see at all
        (`balances.visible`), and whether its total is shared with them, as Holdings names the
        parts whose positions it withholds."""
        h = self._household()
        return tuple(
            PrivateHoldings(h.part_ref(p), h.gate.may(Facet.NET_WORTH_TOTAL, p.owners))
            for p in h.parts
            if p.accounts and not any(_visible(h, a) for a in p.accounts)
        )

    def standing(self, account_id: str, known: Connections) -> AccountStanding:
        """One account the viewer may see, and what its balance rests on, as its own page tells
        it: in its own currency (``books.kept_in``)."""
        h = self._whole_household()
        account = next((a for a in self._accounts if a.id == account_id), None)
        if account is None or not _visible(h, account):
            raise Concealed
        return standing(h, account, self.connections(known), self._failed(), own=True)

    def history(self, account_id: str) -> AccountHistory:
        """What one account the viewer may see held over time, what it holds now when that is
        securities, and what of its balance rests on unreviewed rows: each only as far as the
        viewer may see it (`balances.history`)."""
        h = self._whole_household()
        account = next((a for a in self._accounts if a.id == account_id), None)
        if account is None or not _visible(h, account):
            raise Concealed
        return history(h, account, holdings(h))

    def opening(self, account_id: str) -> Opening | None:
        """What one account the viewer may see held before the first entry its running balance
        runs through (`journal.opening`), as its page says it: None wherever its running
        balance is not told. The same as `history`'s, without its balances over time."""
        h = self._whole_household()
        account = next((a for a in self._accounts if a.id == account_id), None)
        if account is None or not _visible(h, account):
            raise Concealed
        return journal_opening(h, account)

    def exchanged(self, account_id: str) -> Exchanged:
        """What changing other money for its own moved one account the viewer may see by that
        no row holds (`journal.exchanged`), told with its opening: empty wherever that is."""
        h = self._whole_household()
        account = next((a for a in self._accounts if a.id == account_id), None)
        if account is None or not _visible(h, account):
            raise Concealed
        return journal_exchanged(h, account)

    def at_cost(self, account_id: str, day: date) -> ByRows | None:
        """What one account held at cost at the end of `day`, told apart as its journal tells
        it (`journal.held_by_rows`): what it opened with, which no row is, and what its rows
        moved, money at itself and a lot at what it cost. None to a viewer who may not see the
        account's transactions, to whom how its cost came to be is not theirs to know."""
        h = self._whole_household()
        account = next((a for a in self._accounts if a.id == account_id), None)
        if account is None or not _visible(h, account):
            raise Concealed
        if not self._gate.may(Facet.TRANSACTIONS, account.owners):
            return None
        return held_by_rows(h, account, None, day)

    def journal(
        self,
        narrowed: Filter,
        *,
        offset: int,
        limit: int,
        rulings: RulingStore | None = None,
        clock: Clock | None = None,
    ) -> Journal:
        """The entries the viewer may see that `narrowed` leaves, newest first, `limit` of them
        from `offset`. An account it names that the viewer may not see the transactions of is
        not there. Given the rulings on record, each entry on the viewer's own desk of entries
        to change says its id (`entry_desk`), and no other does."""
        h = self._household()
        account = None
        if narrowed.account is not None:
            account = next((a for a in self._read if a.id == narrowed.account), None)
            if account is None or not self._gate.may(Facet.TRANSACTIONS, account.owners):
                raise Concealed
        within = self._within(h, narrowed.within)
        changes: frozenset[str] = frozenset()
        if rulings is not None and h.books is not None:
            from hearth.review.desk import owners_of
            from hearth.review.entrydesk import on_desk

            mine, _ = on_desk(
                self._viewer.id, h.books.editable, owners_of(self._accounts), rulings, may_amend
            )
            changes = frozenset(mine)
        return journal(
            h,
            self._read,
            narrowed,
            offset=offset,
            limit=limit,
            account=account,
            within=within,
            changes=changes,
        )

    def _within(self, h: Household, within: Within | None) -> frozenset[str] | None:
        """The accounts a journal narrowed to `within` reads every side of an entry in: the
        viewer's statements', or the accounts the viewer is the one owner of. Either is decided
        here from the accounts the viewer may see, so a row of anyone else's is never kept."""
        match within:
            case None:
                return None
            case Within.STATEMENTS | Within.ACROSS:
                return statements.within(h)
            case Within.YOURS:
                me = frozenset({self._viewer.id})
                return frozenset(a.ledger_account for a in self._read if a.owners == me)

    def newest(self, narrowed: Filter) -> Iterator[Entry]:
        """The journal's transactions `narrowed` leaves, newest first, read lazily, on the same
        terms as `journal`: an account the viewer may not see the transactions of is not there.
        Never a statement's rows."""
        h = self._household()
        account = None
        if narrowed.account is not None:
            account = next((a for a in self._read if a.id == narrowed.account), None)
            if account is None or not self._gate.may(Facet.TRANSACTIONS, account.owners):
                raise Concealed
        if narrowed.within is not None:
            raise ValueError("some accounts' rows alone are read through `journal`")
        return newest(h, self._read, narrowed, account=account)

    def statement_summary(
        self, start: date | None, end: date | None, *, market: bool
    ) -> statements.Summary:
        """This period, this year so far unless told, against the same days a year before, over
        the parts the viewer may see in full (``hearth.disclosure.statements``)."""
        h = self._household()
        period = _period(h, start, end)
        found = statements.summary(h, period, market=market)
        # Of the openings' line of why net worth changed, the part that is the journal's
        # rows.
        narrowed = Filter(
            start=period.start,
            end=period.end,
            within=Within.STATEMENTS,
            show=Show.ADJUSTMENTS,
        )
        adjusted = self.journal(narrowed, offset=0, limit=1).sum
        # And of its moves across the statement's edge, the part that is rows.
        across = Filter(start=period.start, end=period.end, within=Within.ACROSS, market=market)
        crossed = self.journal(across, offset=0, limit=1).sum
        return replace(found, adjusted=adjusted, crossed=crossed)

    def income_statement(
        self,
        start: date | None,
        end: date | None,
        by: Columns,
        conn: sqlite3.Connection | None = None,
    ) -> statements.IncomeStatement:
        """The income statement of the period, its categories also by the household's groups,
        as `conn`'s acts on them say (``hearth.catalogue``)."""
        h = self._household()
        found = self.catalogue(conn) if conn is not None else None
        return statements.income_statement(h, _period(h, start, end), by, found)

    def balance_sheet(
        self, start: date | None, end: date | None, *, market: bool
    ) -> statements.BalanceSheet:
        h = self._household()
        return statements.balance_sheet(h, _period(h, start, end), market=market)

    def years(self, *, market: bool) -> statements.Years:
        return statements.years(self._household(), market=market)

    def spending(
        self, month: Month | None, conn: sqlite3.Connection | None = None
    ) -> spending_view.Spending:
        """A month of spending, the books' own month unless told, by category and against the
        usual month, over the parts the viewer may see in full, as their statements read them
        (``hearth.disclosure.spending``); its categories also by the household's groups, as
        `conn`'s acts on them say (``hearth.catalogue``)."""
        h = self._household()
        found = spending_view.spending(h, month)
        if conn is not None:
            names = [c.name for c in found.categories]
            spends = (grouping.Sections.SPENDING,)
            groups = grouping.placed(names, h.books.kind, self.catalogue(conn), spends)
            found = replace(found, groups=groups)
        # What moved between the accounts the statement reads: no line of any statement, as a
        # move nets to nothing, so it is the journal's own sum of those rows, as the openings'
        # rows are a summary's.
        period = found.period
        narrowed = Filter(
            start=period.start, end=period.end, within=Within.STATEMENTS, show=Show.MOVED
        )
        moved = self.journal(narrowed, offset=0, limit=1)
        return replace(found, moved=moved.sum, moves=moved.total, moved_left_out=moved.left_out)

    def categories(
        self,
        month: Month | None,
        conn: sqlite3.Connection | None = None,
    ) -> categories_view.Categories:
        """Every category the viewer may know of, in its section and group, labelled and
        ordered as members said in `conn`'s acts on them (``hearth.catalogue``),
        with the spending screen's figures of it over the month asked, the books' own unless
        told, and what the viewer has taught hearth to suggest as it
        (``hearth.disclosure.categories``)."""
        catalogue = self.catalogue(conn) if conn is not None else None
        found = self.spending(month)
        # Narrowed, the same categories as the whole view lists, hidden as unused by the same
        # rule, each with the narrowed figures (``docs/native.md``, "Whose money").
        whole = found if not self._chosen.narrows else self._whole().spending(month)
        used = frozenset(c.name for c in whole.every)
        return categories_view.categories(self._whole_household(), found, catalogue, used=used)

    def catalogue(self, conn: sqlite3.Connection) -> Catalogue:
        """Every act on how the household's categories read, read once for this view, which is
        one ask's (``hearth.catalogue``)."""
        if self._catalogue is None:
            self._catalogue = CatalogueStore(conn).read()
        return self._catalogue

    def told_accounts(self, conn: sqlite3.Connection) -> frozenset[str]:
        """Every account and category the viewer is told of, by the exact name the books keep:
        each category their statements or any member's act tells them of
        (``categories.told_of``), and each account of theirs, or one they may move a row to.
        A name a member gives is held to the rule for a new one unless it is among these
        (``names.check_named``), so no refusal tells them of any other."""
        categories = categories_view.told_of(self._whole_household(), self.catalogue(conn))
        accounts = {
            a.ledger_account
            for a in self._accounts
            if self._viewer.id in a.owners or self._gate.may_feed(a.owners)
        }
        return frozenset(categories | accounts)

    def hidden_categories(self, conn: sqlite3.Connection) -> frozenset[str]:
        """Every category hidden from the viewer's pickers and lists, as unused by them
        (``categories.hidden``)."""
        return categories_view.hidden(self._whole_household(), self.catalogue(conn))

    def labels(self, conn: sqlite3.Connection) -> Labels:
        """The label members gave each category that has one, by its ledger name, and each
        branch the viewer is shown as a group that members labelled.

        A category's label is told to every viewer alike: a category is labelled only by an
        act on it, and every act makes its category the household's, told to every member
        from then on (``categories.told_of``), so no label names a category its viewer is not
        told of. A branch's is told only to a viewer whose own categories are guessed into it
        (``categories.shown_branches``), as Categories shows a branch."""
        found = self.catalogue(conn)
        categories = {name: label for name in found.declared if (label := found.label(name))}
        labelled = {
            branch: label
            for (subject, branch, action), label in found.standing.items()
            if subject is Subject.GROUP and action is Action.LABEL and label and ":" in branch
        }
        if not labelled:
            # Nothing to tell of any branch: no need to ask which the viewer is shown.
            return Labels(categories)
        shown = categories_view.shown_branches(self._whole_household(), found)
        return Labels(categories, {b: label for b, label in labelled.items() if b in shown})

    def category_desk(self, conn: sqlite3.Connection, clock: Clock) -> categories_view.CategoryDesk:
        """Where the viewer changes how the household's categories read, which changes no
        figure and starts no recompute (``hearth.catalogue``)."""
        return categories_view.CategoryDesk(
            self._whole_household(),
            CatalogueStore(conn),
            clock,
            told=lambda: self.told_accounts(conn),
        )

    def starters(self, conn: sqlite3.Connection) -> categories_view.Starters:
        """How the household started its categories, and what each way to start would make,
        the categories the viewer is shown that a set would fold among it
        (``categories.starters``)."""
        return categories_view.starters(self._whole_household(), self.catalogue(conn))

    def made_categories(self, conn: sqlite3.Connection) -> frozenset[str]:
        """Every category members made that stands, the household's, which Review's chooser
        offers whatever books to it (``catalogue.Catalogue.made``)."""
        return self.catalogue(conn).made

    def statement_parts(self) -> frozenset[str]:
        """The names of the parts of the household the viewer's statements read in full
        (``statements.scope``), which a household figure leads to the balance sheet of only
        when it adds up those and no others."""
        h = self._household()
        return frozenset(part.name for part in statements.scope(h).refs)

    def statements_taxed(self) -> bool:
        """Whether the books the viewer's statements read hold any tax
        (``statements.taxed``)."""
        h = self._household()
        return statements.taxed(h, statements.scope(h))

    def _failed(self) -> tuple[str, Failed] | None:
        """The account whose balance check the latest recompute failed, when the viewer may be
        told so (`_failed_check`)."""
        failure = self.status.failure
        check = self._failed_check(failure) if failure is not None else None
        if not isinstance(check, FailedCheck):
            return None
        found = check.check
        return check.account, Failed(found.asserted, found.computed, check.as_of)

    def _unseen(self, h: Household, account: Account, rulings: RulingStore | None) -> UnseenAccount:
        """What the page of an account hearth does not see says beside its balance, which is
        never known: where it is, its ledger name to its owners, and what moved."""

        def moves() -> Moves:
            seen = lines(h.books, [account], date.min, h.books.as_of)
            others = [other_side(h, line) for line in seen]
            named = {found.name for found in others if found is not None}
            yours = all(found is not None for found in others)
            return Moves(
                net=sum((line.amount for line in seen), Decimal(0)),
                count=len(seen),
                since=Month.of(min(line.date for line in seen)) if seen else None,
                other=next(iter(named)) if yours and len(named) == 1 else None,
                yours=yours,
            )

        said: dict[str, datetime] = {}
        if rulings is not None:
            # The viewer's own rulings alone: when they said a row went here is theirs to know.
            decided = review_decisions(self._desk_pile()[0], self._accounts, rulings)
            for review_id, decision in decided.items():
                ruling = decision.ruling
                if (
                    ruling is not None
                    and account.ledger_account
                    in {decision.account, *(onto for onto, _ in decision.parts)}
                    and ruling.member_id == self._viewer.id
                ):
                    said[review_id] = ruling.at
        named = account.named
        return UnseenAccount(
            kind=named.kind.label if named else None,
            where=named.institution if named else None,
            mask=named.mask if named else None,
            ledger_account=(
                account.ledger_account if named and self._gate.may_feed(account.owners) else None
            ),
            takes_moves=named is not None,
            moves=self._gate.disclose(Facet.TRANSACTIONS, account.owners, moves),
            said=said,
        )

    def may_price(self, symbol: str) -> bool:
        """Whether the viewer may enter a price by hand for `symbol` (see ``access``)."""
        books = self._require_books()
        held_in = {
            p.holding.account for p in books.today.positions if p.holding.commodity == symbol
        }
        holders = [a.owners for a in self._accounts if a.ledger_account in held_in]
        return self._gate.may_enter_price(holders)

    def stale_symbols(self) -> list[str]:
        """Securities with an old price that the viewer holds, for a source refresh."""
        books = self._require_books()
        mine = {a.ledger_account for a in self._accounts if self._viewer.id in a.owners}
        return sorted(
            {
                p.holding.commodity
                for p in books.today.positions
                if p.holding.account in mine and p.freshness is not Freshness.CURRENT
            }
        )

    def connections(self, known: Connections) -> list[Connection]:
        """The viewer's own connections. Nobody else's are ever listed (see ``access``)."""
        return [c for c in known.all() if self._gate.may_use_connection(c.member)]

    def banks(self, known: Connections, answered: Mapping[str, Answered]) -> tuple[Bank, ...]:
        """How up to date each of the viewer's own connections is, and how each answered the
        last time this hearth asked it (`answered`, by Item, which holds every member's).
        Nobody else's connection is listed, nor anything it answered (see ``access``)."""
        return tuple(
            Bank(
                institution=c.institution,
                synced_at=c.synced_at,
                needs_sign_in=c.state is State.EXPIRED,
                answered=answered.get(c.item_id) if c.item_id is not None else None,
                accounts=tuple(
                    BankAccount(a.id, a.name)
                    for a in sorted(self._accounts, key=lambda a: (a.name, a.id))
                    if a.ledger_account in c.ledger_accounts and self._sees(a)
                ),
                item_id=c.item_id,
            )
            for c in self.connections(known)
        )

    def _sees(self, account: Account) -> bool:
        """Whether the viewer may see the account at all, as Accounts lists it
        (`balances.visible`), which needs no books."""
        return self._gate.may(Facet.ACCOUNT_BALANCES, account.owners) or self._gate.may(
            Facet.TRANSACTIONS, account.owners
        )

    def unheld(self) -> tuple[NotHeld, ...]:
        """Each `!` entry keyed for review that Review does not hold, on an account whose rows
        the viewer reviews (``access.may_review``), named by what the viewer may already see
        of it, its day, words, amount and account, and its ledger file's name, never its line,
        which moves with entries above it they may not see; and why, in words that say nothing
        of any entry they may not see. The rest are nobody's to be told of, as a row on another
        member's account is never on the viewer's desk."""
        books = self.books
        if books is None:
            return ()
        reviews = {a.ledger_account for a in self._read if self._gate.may_review(a.owners)}
        sees = {a.ledger_account for a in self._accounts if self._sees(a)}
        by_ledger = {a.ledger_account: a for a in self._accounts}
        return tuple(
            NotHeld(
                file=u.file,
                date=u.date,
                payee=u.payee,
                narration=u.narration,
                amount=u.amount,
                currency=u.currency,
                account=by_ledger[u.account],
                why=_unheld_why(u, u.twin in sees),
            )
            for u in books.unheld
            if u.account in reviews and u.account in by_ledger
        )

    def _desk_pile(self) -> tuple[tuple[PileItem, ...], dict[str, Decision]]:
        """The review rows of the viewer's desk's books, and each one's decision by its review
        id: of two rows that share an id on different members' desks, the viewer's own, as
        no desk holds both (`pile.held_pile`)."""
        books = self.books
        if books is None:
            return (), {}
        reviews = {a.ledger_account for a in self._accounts if self._gate.may_review(a.owners)}
        chosen: dict[str, PileItem] = {}
        for item in books.pile:
            current = chosen.get(item.review_id)
            if current is None or (current.account not in reviews and item.account in reviews):
                chosen[item.review_id] = item
        # Narrowed, only the rows of the chosen part's accounts (`narrowed`).
        read = {a.ledger_account for a in self._read}
        pile = tuple(i for i in books.pile if chosen[i.review_id] is i and i.account in read)
        decided = {
            i.review_id: d
            for i in pile
            if (d := books.decided_at.get((i.review_id, i.account))) is not None
        }
        return pile, decided

    @property
    def viewer_name(self) -> str:
        """What the viewer is called, as every page names them."""
        return self._viewer.display_name

    @property
    def viewer_is_admin(self) -> bool:
        """Whether the viewer manages the household's members, its Plaid account and its
        ledger (``access.may_administer``): their own standing, which nothing else says."""
        return may_administer(self._viewer)

    def members(self) -> tuple[MemberRef, ...]:
        """Every member as pages name and colour them, the viewer first: who the household is,
        which every page already names to every member. Nothing of anyone but their name: never
        whether they are an admin or may sign in yet, which is theirs and an admin's."""
        refs = [ref for m in self._members if (ref := self._ref_for(m.id)) is not None]
        own = self._ref_for(self._viewer.id)
        return tuple(r for r in [own, *(r for r in refs if r != own)] if r is not None)

    def named_by_hand(self) -> int:
        """How many accounts the viewer owns that a member named, which hearth does not see
        (``accounts.name_account``): kept by hand, or not kept at all. Their own alone."""
        return sum(1 for a in self._accounts if a.named is not None and self._viewer.id in a.owners)

    def add_member(
        self, conn: sqlite3.Connection, *, username: str, name: str, now: datetime
    ) -> None:
        """Add a member who cannot sign in yet, for an admin alone (``access.may_administer``),
        as ``/admin/members`` and ``hearth add-member`` add one: through ``auth.create_member``,
        with a one-time password that is let go here, so nobody is ever told it. Until an admin
        gives them a password of their own (``auth.reset_password``), nobody can sign in as
        them; they are a member to own accounts with all the same. Raises `Concealed` for
        anyone else, and ``MemberRejectedError`` for a name or username the rules refuse."""
        from hearth import auth

        if not may_administer(self._viewer):
            raise Concealed
        # The one-time password is never kept, said or logged: nobody knows it.
        auth.create_member(
            conn,
            actor=self._viewer,
            username=username,
            display_name=name,
            is_admin=False,
            now=now,
        )

    def latest(
        self, most: int, *, rulings: RulingStore | None = None, clock: Clock | None = None
    ) -> tuple[tuple[Entry, int], ...]:
        """The newest `most` rows of the viewer's journal, on the same terms as `journal`, each
        with its position in the journal of its own day, which is where it opens. Each is the
        row that journal tells there, the id of an entry on the viewer's own desk among it."""
        found = list(islice(self.newest(Filter(start=EARLIEST)), most))
        days: dict[date, list[Entry]] = {}
        placed: list[tuple[Entry, int]] = []
        for entry in found:
            if entry.date not in days:
                day = Filter(start=entry.date, end=entry.date)
                read = self.journal(day, offset=0, limit=MOST_A_DAY, rulings=rulings, clock=clock)
                days[entry.date] = list(read.window)
            taken = {(e.date, at) for e, at in placed}
            at = next(
                i
                for i, e in enumerate(days[entry.date])
                if (entry.date, i) not in taken
                and replace(e, entry=None) == replace(entry, entry=None)
            )
            placed.append((days[entry.date][at], at))
        return tuple(placed)

    def preview(self) -> PersonView:
        """The viewer's own page as anyone else in the household sees it, given their choices."""
        outsider = Household.of(
            Gate(OUTSIDER, self._choices), self._members, self._accounts, self._require_books()
        )
        return person_of(outsider, self._viewer)

    def history_from(self) -> Month | None:
        """The first month the books hold of any account the viewer owns, alone or jointly:
        how far back what they share month by month reaches, which the sharing page says so
        a member turning a facet on sees what they agree to (design/reporting.md, decision
        1). None before the books hold any of it."""
        if self.books is None:
            return None
        mine = {
            a.ledger_account
            for a in self._accounts
            if self._viewer.id in a.owners and a.ledger_account not in self.books.unseen
        }
        days = [c.spans[0].earliest for c in self.books.coverage if c.account in mine and c.spans]
        return Month.of(min(days)) if days else None

    def notice(self) -> FailureNotice | None:
        failure = self.status.failure
        if failure is None:
            return None
        return FailureNotice(
            at=failure.at,
            summary=failure.summary,
            showing_from=self.books.computed_at if self.books else None,
            detail=self._failed_check(failure),
        )

    def activity(self, events: Sequence[audit.AuditEvent]) -> list[ActivityLine]:
        return [
            ActivityLine(
                at=event.at,
                kind=event.kind,
                actor=self._ref_for(event.actor_id),
                subject=self._ref_for(event.subject_id),
                detail=event.detail,
            )
            for event in events
            if self._gate.may_read(event)
        ]

    def review_desk(self, rulings: RulingStore, clock: Clock) -> ReviewDesk:
        """The viewer's own review desk: the set-aside rows ``may_review`` gives them, which they
        may move to a category or to an account of their own that the books hold open."""
        from beancount.core.data import Balance, Close, Open

        from hearth.plaid.booking import moved
        from hearth.plaid.opening import PASSING, anchors
        from hearth.reports.statements import converted
        from hearth.review.desk import ReviewDesk

        books = self.books
        entries = books.entries if books else ()
        closes = {e.account: e.date for e in entries if isinstance(e, Close)}
        pile, decided = self._desk_pile()
        return ReviewDesk(
            self._viewer.id,
            pile=pile,
            accounts=self._accounts,
            rulings=rulings,
            may_review=may_review,
            may_amend=may_amend,
            entries=entries,
            decided=decided,
            opened={
                e.account: (e.date, closes.get(e.account)) for e in entries if isinstance(e, Open)
            },
            currencies={
                e.account: frozenset(e.currencies)
                for e in entries
                if isinstance(e, Open) and e.currencies
            },
            may_move_to=self._gate.may_feed,
            # A count's day and balance are told only with the account's balance history.
            may_see_counts=self._gate.may_see_balance_history,
            names={m.id: m.display_name for m in self._members},
            # A count's check is the member's own word, not a bank's: rows may still go there.
            banks={
                e.account
                for e in entries
                if isinstance(e, Balance) and anchors(e) and e.meta.get("balance") != "count"
            }
            | {a for a, why in (books.unknown if books else {}).items() if why in PASSING}
            # A carried account's balance is its bank's, as soon as its bank reports one.
            | set(books.carried if books else ())
            | set(books.held_back if books else ()),
            clock=clock,
            moves=moved,
            carried=books.carried if books else (),
            # What a row in another currency is worth in the books', as the journal converts.
            currency=books.currency if books else None,
            rates=(lambda c, day: converted(books.prices, c, day, books.currency)[0])
            if books
            else (lambda c, day: None),
            told=lambda: self.told_accounts(rulings.connection),
        )

    def entry_desk(self, rulings: RulingStore, clock: Clock) -> EntryDesk:
        """The viewer's own desk of entries to change: the entries of the household's own
        ledger, and the card payments hearth booked, that ``may_amend`` gives them, as the
        latest books hold them. Its history names each change's author to the entry's other
        owners, as they own it together."""
        from hearth.books import opens_of
        from hearth.review.entrydesk import EntryDesk

        books = self.books
        return EntryDesk(
            self._viewer.id,
            entries=books.entries if books else (),
            editable=books.editable if books else {},
            accounts=self._accounts,
            rulings=rulings,
            may_amend=may_amend,
            fixed=books.fixed if books else frozenset(),
            opens=opens_of(books.entries) if books else {},
            resolved=books.resolved if books else {},
            laid=books.amended if books else {},
            by_hand=books.by_hand if books else {},
            keeping=books.keeping if books else None,
            counts=books.counts if books else (),
            names={m.id: m.display_name for m in self._members},
            clock=clock,
            told=lambda: self.told_accounts(rulings.connection),
        )

    def connector(
        self,
        conn: sqlite3.Connection,
        *,
        database: Path,
        feed_path: Path,
        data_dir: Path,
        setup: PlaidSetup,
        clock: Clock,
        runner: Runner,
    ) -> Connector:
        """The viewer's own connections, and only theirs (see ``access``)."""
        from beancount.core.data import Open

        from hearth.plaid.connector import Connector

        books = self.books
        ledger = set(indexed(books).opened) if books else set()
        own = (
            {e.account for e in ownbooks.own(books.entries) if isinstance(e, Open)}
            if books
            else set()
        )
        return Connector(
            self._gate,
            household=self._members,
            accounts=self._accounts,
            ledger_accounts=ledger,
            conn=conn,
            database=database,
            feed_path=feed_path,
            data_dir=data_dir,
            setup=setup,
            clock=clock,
            runner=runner,
            inherited=ledger - own - set(books.carried if books else ()),
            unbalanced=books.unanchored if books else (),
            carried=books.carried.keys() if books else (),
            carried_rows=_carried_rows(books),
            moved_into=_moved_into(books),
        )

    def namer(self, conn: sqlite3.Connection) -> Namer:
        """The viewer's way to name an account hearth does not see, owned by them alone or with
        others they choose (see ``access.may_feed``)."""
        books = self.books
        return Namer(
            self._gate,
            household=self._members,
            accounts=self._accounts,
            ledger_accounts=set(indexed(books).opened) if books else set(),
            conn=conn,
        )

    def ledger_desk(self, settings: Settings, clock: Clock) -> LedgerDesk:
        """The household's own ledger, as the viewer may bring it in and match their own
        connected accounts to it (``hearth.disclosure.ledger``)."""
        from hearth.disclosure.ledger import LedgerDesk

        return LedgerDesk(
            self._gate,
            accounts=self._accounts,
            settings=settings,
            clock=clock,
            books=self.books,
            household=self._members,
        )

    def matched(self) -> int:
        """How many moves between the viewer's own connected accounts hearth matched by
        itself and counts once: card payments both banks sent (``hearth.plaid.pairing``)."""
        from beancount.core.data import Transaction

        books = self._require_books()
        mine = {a.ledger_account for a in self._accounts if may_review(self._viewer.id, a.owners)}
        return sum(
            1
            for entry in books.entries
            if isinstance(entry, Transaction)
            and entry.flag == "*"
            and "review-id" not in (entry.meta or {})
            and len(entry.postings) == 2
            and all(
                posting.account in mine and "source" in (posting.meta or {})
                for posting in entry.postings
            )
        )

    def _failed_check(self, failure: Failure) -> Disclosed[FailedCheck] | None:
        check = failure.disagreement
        if check is None:
            return None
        account = next((a for a in self._accounts if a.ledger_account == check.account), None)
        owners = account.owners if account else frozenset[MemberId]()
        # A bank's balance failing says when its connection last synced and what a review of
        # it did; only an owner can put it right, and only an owner is told.
        if failure.reported_by is not None and not self._gate.may_see_why_unknown(owners):
            return WITHHELD
        return self._gate.disclose(
            Facet.ACCOUNT_BALANCES,
            owners,
            lambda: FailedCheck(
                check.account,
                tuple(ref for m in self._members if m.id in owners if (ref := self._ref_for(m.id))),
                check,
                failure.location,
                failure.reported_by,
            ),
        )

    def _household(self) -> Household:
        """The household this view's figures are of: the whole of it as the viewer may see it,
        or, narrowed, with its parts cut to the one chosen (`narrowed`)."""
        whole = self._whole_household()
        owners = self._chosen.owners
        if owners is None:
            return whole
        return replace(whole, parts=tuple(p for p in whole.parts if p.owners == owners))

    def _whole_household(self) -> Household:
        return Household.of(self._gate, self._members, self._accounts, self._require_books())

    def _require_books(self) -> Books:
        if self.books is None:
            raise RuntimeError("no books yet: check Disclosure.books before asking for figures")
        return self.books

    def ref(self, member_id: MemberId | None) -> MemberRef | None:
        """A member as pages name and colour them."""
        return self._ref_for(member_id)

    def _ref_for(self, member_id: MemberId | None) -> MemberRef | None:
        index = next((i for i, m in enumerate(self._members) if m.id == member_id), None)
        if index is None:
            return None
        member = self._members[index]
        return MemberRef(member.username, member.display_name, index % IDENTITY_HUES + 1)


def _period(h: Household, start: date | None, end: date | None) -> statements.Period:
    """The days a statement is asked for, floored on what the viewer's statements read."""
    return statements.period_of(h, statements.scope(h), start, end)


def review_decisions(
    pile: Sequence[PileItem], accounts: Sequence[Account], rulings: RulingStore
) -> dict[str, Decision]:
    """Every review row's decision, for the books to lay over the ledger. Never rendered.

    A ruling counts only while ``may_review`` still lets its author review the row.
    """
    from hearth.review.desk import resolve

    return resolve(pile, accounts, rulings, may_review, may_amend)


def _carried_rows(books: Books | None) -> dict[str, frozenset[str]]:
    """Each carried account with the review ids of its review rows, its reconciling entry's
    among them: what a ruling fixing its match would be made on (``books.begun``)."""
    if books is None:
        return {}
    found: dict[str, set[str]] = {account: set() for account in books.carried}
    for item in books.pile:
        if item.account in found:
            found[item.account].add(item.review_id)
    return {account: frozenset(ids) for account, ids in found.items()}


def _moved_into(books: Books | None) -> frozenset[str]:
    """Every balance-sheet account a reviewed row is booked onto now, other than its own:
    no connection is filed into one, as it would hold the row beside its bank's own."""
    if books is None:
        return frozenset()
    from beancount.core.data import Transaction

    from hearth.reports.common import is_balance_sheet

    return frozenset(
        p.account
        for e in ownbooks.own(books.entries)
        if isinstance(e, Transaction) and e.flag == "*" and "review-id" in (e.meta or {})
        for p in e.postings[1:]
        if is_balance_sheet(p.account)
    )


def rulings_in(conn: sqlite3.Connection) -> Ruled:
    """How the rulings recorded in `conn` decide review rows and the entries members change,
    for a recompute of the books."""
    from hearth.review.rulings import RulingStore

    accounts, store = all_accounts(conn), RulingStore(conn)
    return Ruled(
        decide=lambda pile: review_decisions(pile, accounts, store),
        amend=lambda found: entry_decisions(found, accounts, store),
        hand=lambda: hand_decisions(accounts, store),
        reviewers=reviewers_of(accounts),
    )


def hand_decisions(accounts: Sequence[Account], rulings: RulingStore) -> Made:
    """Every entry made by hand and every count that stands, for the books to lay. Never
    rendered. Each counts only while ``may_amend`` still lets its author make it."""
    from hearth.review.desk import owners_of
    from hearth.review.hand import resolve

    return resolve(rulings.made(), owners_of(accounts), may_amend)


def entry_decisions(
    found: Mapping[str, Editable], accounts: Sequence[Account], rulings: RulingStore
) -> dict[str, Amended]:
    """How the rulings on record change every entry members may change, for the books to lay.
    Never rendered. A ruling counts only while ``may_amend`` still lets its author make it."""
    from hearth.review.desk import owners_of
    from hearth.review.entries import resolve

    return resolve(found, rulings, owners_of(accounts), may_amend)
