"""What the native app may ask, and what it is told.

Each ask names one screen, and may be given what narrows it: which account, which days. Its
answer is that screen's view from ``hearth.disclosure``, as a JSON object whose ``state`` says
what kind of answer it is:

- ``ready``: the screen's figures follow.
- ``loading``: the books have not been computed yet.
- ``failed``: the last recompute failed and there are no earlier books to show; ``summary`` is
  the one sentence anyone may read.
- ``missing``: there is no such screen, none this viewer may see, or the ask was given
  something it does not take. All three are one answer.

Every screen but ``banks`` is of the books, so it waits for them. ``banks`` says how fresh the
viewer's own connections are and how this engine's syncs stand, which needs no books.

What an ask is given is read here, strictly: a key it does not take, a value of another kind,
or one out of range is malformed, never guessed at. Whether the viewer may see what it names
is for ``hearth.disclosure`` to decide, which answers what they may not see as missing.

Money is written as a decimal string, never a float, so nothing is rounded on the way to the
screen. Days are ISO dates, and moments are UTC to the second (``2026-10-15T12:00:00Z``).
"""

import json
import sqlite3
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import cast

from hearth import amounts, db, members
from hearth.books import CURRENCY, Bookkeeper
from hearth.books import standing as standing_of
from hearth.clock import Clock, system_clock
from hearth.config import Settings
from hearth.connections import RegisteredConnections
from hearth.disclosure import (
    AccountGroup,
    AccountStanding,
    Bank,
    Concealed,
    Disclosure,
    Filter,
    Withheld,
    Worth,
)
from hearth.disclosure.balances import (
    AccountHistory,
    AccountNode,
    BalancePoint,
    OnReview,
    Standing,
    group_total,
    tree,
)
from hearth.disclosure.holdings import Held, HeldAccount, Price, Totals
from hearth.disclosure.household import Headline, HouseholdView
from hearth.disclosure.journal import Entry, Show, Side, Within
from hearth.members import Member
from hearth.names import is_category_or_root, labelled, labels_told
from hearth.native import (
    categories,
    editing,
    leads,
    ledger,
    narrowing,
    review,
    spending,
    statements,
)
from hearth.native.common import (
    DAY,
    LONGEST_ID,
    LONGEST_TEXT,
    MISSING,
    Acted,
    Answer,
    Around,
    Decided,
    Done,
    Given,
    Kept,
    Malformed,
    Screen,
    Viewer,
    count_in,
    text_in,
)
from hearth.native.common import bank as bank_token
from hearth.native.common import day as _day
from hearth.native.common import moment as _moment
from hearth.native.common import money as _money
from hearth.native.common import quantity as _quantity
from hearth.native.common import row_amount as _row
from hearth.native.household import ACTS as SETTLING
from hearth.native.household import (
    connector_for,
    plaid_screen,
    ready_screen,
    setup_screen,
    whose_screen,
)
from hearth.native.importer import Importer
from hearth.native.worker import Worker
from hearth.plaid.setup import PlaidSetup
from hearth.refresh import NOT_SYNCING, Syncing
from hearth.review import hand
from hearth.review.rulings import RulingStore

__all__ = ["SCREENS", "Acted", "Answer", "Decided", "Done", "Doorway", "Given"]

LOADING: Mapping[str, object] = {"state": "loading"}

PAGE = 100
"""How many entries of the journal an ask is answered with, unless it asks for fewer."""
MOST = 200
"""The most entries one ask is answered with: a window onto the journal, never all of it."""
FURTHEST = 1_000_000
"""The furthest into a journal an ask may start."""


@dataclass(frozen=True, slots=True)
class Doorway:
    """Answers one viewer's asks from the latest books. `viewer` is a username."""

    settings: Settings
    bookkeeper: Bookkeeper
    viewer: str
    syncing: Callable[[], Syncing] = lambda: NOT_SYNCING
    """Where this engine's syncs stand (`hearth.refresh.Refresher.status`)."""
    clock: Clock = system_clock
    importer: Importer | None = None
    """How this engine brings a ledger in, or None for one that never does."""
    worker: Worker | None = None
    """Where this engine works out a slow answer off the wire, or None to work it out at once."""
    plaid: PlaidSetup = field(default_factory=PlaidSetup)
    """How this engine reaches Plaid, and the vault's master keys a Plaid account's keys are
    sealed under (``hearth.native.household``)."""

    def answer(self, ask: str, given: Given | None = None) -> Answer:
        screen = SCREENS.get(ask)
        if screen is None:
            return dict(MISSING)
        given = given or {}
        whose: str | None = None
        try:
            # Read apart from the rest, so a screen's own reader never sees it; the worker's
            # key below is of all it was given, `whose` with it.
            rest, whose = narrowing.read(given) if screen.narrows else (given, None)
            asked = screen.read(rest)
        except Malformed:
            return dict(MISSING)
        if screen.slow and self.worker is not None:
            if screen.admits is not None and not self._admits(screen):
                # Told at once what an ask that does not exist is told, never `loading` first.
                return dict(MISSING)
            found = self.worker.answer(
                self._key(screen, ask, given),
                lambda: self._answer_now(screen, asked, whose),
                (self.viewer, ask),
            )
            return dict(LOADING) if found is None else found
        return self._answer_now(screen, asked, whose)

    def _admits(self, screen: Screen) -> bool:
        """Whether the viewer may be answered `screen` at all, asked of their own view."""
        assert screen.admits is not None  # noqa: S101 - asked only of a screen that says
        conn = db.connect(self.settings.database)
        try:
            member = members.find(conn, self.viewer)
            if member is None:
                return False
            view = Disclosure.load(conn, member, self.bookkeeper.status)
            return screen.admits(view, self._around(conn, member))
        finally:
            conn.close()

    def _key(self, screen: Screen, ask: str, given: Given | None) -> Hashable:
        """What makes a slow answer the same one: the viewer and whether they are an admin, as
        things stand on their own day, and the ask itself. Where things stand is what the
        screen is worked out from (`Screen.stands`), by default everything a recompute reads
        (``books.standing``). An answer worked out under anything else is never handed out."""
        conn = db.connect(self.settings.database)
        try:
            member = members.find(conn, self.viewer)
        finally:
            conn.close()
        admin = member.is_admin if member is not None else None
        today = self.clock().astimezone().date()
        standing = (screen.stands or standing_of)(self.settings)
        return (self.viewer, admin, standing, today, ask, json.dumps(given or {}, sort_keys=True))

    def _answer_now(self, screen: Screen, asked: object, whose: str | None = None) -> Answer:
        conn = db.connect(self.settings.database)
        try:
            return self._answer(conn, screen, asked, whose)
        finally:
            conn.close()

    def _answer(
        self, conn: sqlite3.Connection, screen: Screen, asked: object, whose: str | None
    ) -> Answer:
        member = members.find(conn, self.viewer)
        if member is None:
            # A viewer who is no longer a member is told what anyone else would be: nothing.
            return dict(MISSING)
        view = Disclosure.load(conn, member, self.bookkeeper.status)
        around = self._around(conn, member)
        # Every category the answer tells reads as members labelled it (``names.labelled``),
        # from the household's acts read once for this ask.
        with labels_told(view.labels(conn)):
            if not screen.of_books:
                try:
                    return {"state": "ready", **screen.write(view, asked, around)}
                except Concealed:
                    return dict(MISSING)
            if view.books is None:
                notice = view.notice()
                if notice is None:
                    return dict(LOADING)
                return {"state": "failed", "summary": notice.summary}
            try:
                if not screen.narrows:
                    return {"state": "ready", **_books(view), **screen.write(view, asked, around)}
                # Narrowed by `hearth.disclosure` alone; every lead asks the same narrowing.
                view, choices = narrowing.narrow(view, whose, around.teller)
                with leads.under(whose if view.chosen.narrows else None):
                    found = screen.write(view, asked, around)
                return {"state": "ready", **_books(view), **found, "whose": choices}
            except Concealed:
                return dict(MISSING)

    def _around(self, conn: sqlite3.Connection, member: Member) -> Around:
        return Around(
            RegisteredConnections(self.settings.database),
            self.syncing(),
            RulingStore(conn),
            self.clock,
            self.settings,
            self.importer,
            self.viewer,
            conn,
            Viewer.of(conn, member.id),
            self.plaid,
        )

    def act(self, action: str, given: Given | None = None) -> Done:
        """Make one of the viewer's review decisions (``hearth.native.review``), through their
        own desk and nothing else, then recompute the books behind it, as a page's decision
        does; or one of the ledger's actions (``hearth.native.ledger``). Anything it names that
        is not on the viewer's desk is missing, like an action that is not there."""
        if self.worker is not None:
            # Whatever the viewer asked before this is not as things will stand after it.
            self.worker.forget(self.viewer)
        if action in LEDGER_ACTIONS:
            return self._ledger(action, given or {})
        if action in SETTLING:
            return self._settle(action, given or {})
        if action in editing.ACTS:
            return self._edit(action, given or {})
        if action in categories.ACTS:
            return self._shape(action, given or {})
        decision = review.DECISIONS.get(action)
        if decision is None:
            return Acted.MISSING
        whose: str | None = None
        try:
            given = given or {}
            if action in review.NARROWING:
                given, whose = narrowing.read(given)
            asked = decision.read(given)
        except Malformed:
            return Acted.MISSING
        conn = db.connect(self.settings.database)
        try:
            member = members.find(conn, self.viewer)
            if member is None:
                return Acted.MISSING
            view = Disclosure.load(conn, member, self.bookkeeper.status)
            try:
                teller = Viewer.of(conn, member.id)
                if action in review.NARROWING:
                    # Decided on the desk of the queue it was offered on, narrowed alike.
                    view, _ = narrowing.narrow(view, whose, teller)
                desk = view.review_desk(RulingStore(conn), self.clock)
                done = decision.make(desk, asked, teller)
            except Concealed:
                if action != "undo":
                    return Acted.MISSING
                # Not a review decision of the viewer's: one of their changes to an entry, or
                # nothing of theirs at all.
                try:
                    assert isinstance(asked, str)  # noqa: S101 - read by `review._read_undo`
                    done = editing.undo(view, asked, self._around(conn, member))
                except Concealed:
                    return Acted.MISSING
        finally:
            conn.close()
        if done.rows:
            # A ruling changes the books, so they are recomputed, behind the app.
            self.bookkeeper.recompute_in_background()
        return done

    def _edit(self, action: str, given: Given) -> Done:
        """Change, make, put back or count an entry, or name an account, as the viewer, through
        their own desk of entries and nothing else; then recompute the books behind it."""
        act = editing.ACTS[action]
        try:
            asked = act.read(given)
        except Malformed:
            return Acted.MISSING
        conn = db.connect(self.settings.database)
        try:
            member = members.find(conn, self.viewer)
            if member is None:
                return Acted.MISSING
            view = Disclosure.load(conn, member, self.bookkeeper.status)
            if view.books is None:
                # Proved over the latest books, so none is taken before there are any.
                return editing.refused("not_ready")
            try:
                done = act.make(view, asked, self._around(conn, member))
            except Malformed, Concealed:
                return Acted.MISSING
        finally:
            conn.close()
        if done.ruling is not None or done.outcome is Acted.NAMED:
            self.bookkeeper.recompute_in_background()
        return done

    def _shape(self, action: str, given: Given) -> Done:
        """Change how a category or a group reads, its kind, or forget a rule, as the viewer,
        through their own desk of categories and nothing else (``hearth.native.categories``).
        Only an act that changes the books, which `books.standing` says, is recomputed behind."""
        conn = db.connect(self.settings.database)
        try:
            member = members.find(conn, self.viewer)
            if member is None:
                return Acted.MISSING
            view = Disclosure.load(conn, member, self.bookkeeper.status)
            if view.books is None:
                # What a member is told of is the books', so nothing is acted on before them.
                return Acted.MISSING
            before = standing_of(self.settings)
            done = categories.shape(view, action, given, self._around(conn, member))
        finally:
            conn.close()
        if standing_of(self.settings) != before:
            # A kind, a forget, or an Undo of one: the books change, so they are recomputed
            # behind the app. A display act leaves `books.standing` as it was, and starts none.
            self.bookkeeper.recompute_in_background()
        return done

    def _settle(self, action: str, given: Given) -> Done:
        """Add a member, save a Plaid account's keys, or say whose connected accounts are, as
        the viewer, through their own view and their own connector and nothing else
        (``hearth.native.household``). Saying whose an account is changes what the books are
        computed from, so it recomputes them behind the app; the others change nothing the
        books read."""
        conn = db.connect(self.settings.database)
        try:
            member = members.find(conn, self.viewer)
            if member is None:
                return Acted.MISSING
            view = Disclosure.load(conn, member, self.bookkeeper.status)
            try:
                done = SETTLING[action](view, given, self._around(conn, member))
            except Malformed, Concealed:
                return Acted.MISSING
        finally:
            conn.close()
        if done.outcome is Kept.CLAIMED:
            self.bookkeeper.recompute_in_background()
        return done

    def _ledger(self, action: str, given: Given) -> Acted:
        """Bring a ledger in, or match an account to it, as the viewer, through their own view
        of the household's ledger and nothing else."""
        conn = db.connect(self.settings.database)
        try:
            member = members.find(conn, self.viewer)
            if member is None:
                return Acted.MISSING
            view = Disclosure.load(conn, member, self.bookkeeper.status)
            try:
                done = LEDGER_ACTIONS[action](view, given, self._around(conn, member))
            except Malformed, Concealed:
                return Acted.MISSING
        finally:
            conn.close()
        if done in (Acted.MATCHED, Acted.ASSIGNED):
            # A match changes what the books carry on, and an account's owners who sees it, so
            # they are recomputed, behind the app.
            self.bookkeeper.recompute_in_background()
        return done


LEDGER_ACTIONS: Mapping[str, Callable[[Disclosure, Given, Around], Acted]] = {
    "bring_in_ledger": ledger.bring_in,
    "match_accounts": ledger.match,
    "assign_owners": ledger.assign,
}
"""What the app may ask done to the household's ledger, by the name it asks with."""


def _books(view: Disclosure) -> Answer:
    """What every answer says of the books it was worked out from."""
    books = view.books
    assert books is not None  # noqa: S101 - the doorway asks a screen only once there are books
    return {
        "computed_at": _moment(books.computed_at),
        "as_of": _day(books.as_of),
        "currency": books.currency,
        "recomputing": view.status.recomputing,
    }


def _nothing(given: Given) -> None:
    """A screen that takes nothing to narrow it."""
    if given:
        raise Malformed


def overview(view: Disclosure, _asked: object, around: Around) -> Answer:
    """The household's net worth and its history, as the viewer may see them, and what waits
    for the viewer in Review."""
    household = view.household()
    headline = household.headline
    figures = _Worth.of(view, household)
    asks = leads.Asks()
    return {
        # What the viewer is called, as every page names them.
        "you": view.viewer_name,
        "connected": household.connected,
        "net_worth": {
            # What it is made of, for Home's inspector: null while it is not known.
            "made_of": _made_of(view, headline),
            **leads.told(figures.headline(headline)),
            "value": _money(headline.value),
            "is_known": headline.is_known,
            "is_partial": headline.is_partial,
            "is_floor": headline.is_floor,
            "without": [part.name for part in headline.without],
            # Whose net worth it adds up: the viewer's own and the joint accounts', or another
            # member's shared total too, so the figure says which it is (`docs/experience.md`).
            "parts": [
                {"name": part.in_prose, "yours": part.is_viewers, "joint": part.is_joint}
                for part in headline.parts
            ],
            # A change is the difference of the figures written, each to the cent, as a
            # statement's is, so what it leads to adds up as written (``amounts``).
            "since_month_start": _change(headline.value, headline.since_month_start),
            "over_year": _change(headline.value, headline.over_year),
            "priced_on": _day(headline.priced_on),
            "stale_prices": headline.stale,
        },
        "history": [
            {
                "day": _day(point.day),
                "value": _money(point.value),
                "is_floor": point.is_floor,
                **leads.told(figures.on(point.day)),
            }
            for point in household.history
        ],
        "review": review.waiting(view, around, asks),
        # Each stale price by the holding it values, of holdings the viewer may see.
        "stale": _stale(view, headline),
        # The newest rows of the viewer's journal, each where it opens.
        "latest": _latest(view, around),
        # Whether the viewer's statements hold any tax, so counting it as spending changes
        # anything: judged on what their statements read, and nothing else.
        "taxed": view.statements_taxed(),
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.found,
    }


LATEST = 5
"""How many of the newest rows Home lists."""


def _latest(view: Disclosure, around: Around) -> list[Answer]:
    """The newest rows of the viewer's journal, as the journal tells them, each at its own
    `position` of the journal of its own day (`date`), which opens it there."""
    found = view.latest(LATEST, rulings=around.rulings, clock=around.clock)
    why = review.reasons(view, around, {e.review for e, _ in found if e.review is not None})
    currency = view.books.currency if view.books is not None else CURRENCY
    return [
        _entry(at, e, why.get(e.review) if e.review is not None else None, currency)
        for e, at in found
    ]


def _stale(view: Disclosure, headline: Headline) -> list[Answer]:
    """Each holding behind net worth valued at a stale price, of the investment accounts the
    viewer may see the holdings of (`Disclosure.holdings`): its account, what it is, and the
    day and age of its price. They are exactly what `stale_prices` counts: holdings of the
    parts net worth adds up whose balances the viewer may see."""
    behind = {part.name for part in headline.parts}
    return [
        {
            "account": {"id": account.id, "name": account.name},
            "symbol": held.commodity,
            "ticker": held.ticker,
            "name": held.name,
            "day": _day(held.price.day),
            "age": held.price.age,
        }
        for account in view.holdings().accounts
        if account.part.name in behind
        for held in account.held
        if held.is_stale and held.price is not None
    ]


def _made_of(view: Disclosure, headline: Headline) -> Answer | None:
    """What the household's net worth is made of: the groups of accounts of the parts the
    viewer's statements read in full, as their balance sheet of the day groups them (Cash,
    Investments, Credit and the rest), and each other part whose net worth is shared with
    them as one figure of no parts. Every figure is a sum of leaves as written, and they add
    up to net worth exactly; nothing here is told that Overview and Accounts do not."""
    books = view.books
    if books is None or not headline.is_known:
        return None
    whole = view.statement_parts()
    inside = [value for part, value in headline.worths if part.name in whole]
    shared = [(part, value) for part, value in headline.worths if part.name not in whole]
    groups: list[tuple[str, Decimal, bool]] = []
    if inside:
        sheet = view.balance_sheet(books.as_of, books.as_of, market=True)
        for side in (sheet.assets, sheet.liabilities):
            for group in side.children:
                if group.end is None:
                    return None
                groups.append((group.label, group.end.value(True), group.end.is_floor(True)))
        if sum((v for _, v, _ in groups), Decimal(0)) != sum(inside, Decimal(0)):
            return None
    at = [leads.pointer("net_worth", "made_of", "groups", i, "value") for i in range(len(groups))]
    at += [leads.pointer("net_worth", "made_of", "shared", i, "value") for i in range(len(shared))]
    total = sum((v for _, v, _ in groups), Decimal(0)) + sum((v for _, v in shared), Decimal(0))
    return {
        "leads": {"total": leads.of(*at)},
        "groups": [
            {
                "leads": {
                    "value": leads.sheet(
                        books.as_of, books.as_of, market=True, at="end", group=label
                    )
                },
                "label": label,
                "value": _money(value),
                "is_floor": floor,
            }
            for label, value, floor in groups
        ],
        "shared": [
            {
                "leads": {"value": leads.why(leads.Why.SHARED_TOTAL)},
                "name": part.name,
                "value": _money(value),
            }
            for part, value in shared
        ],
        "total": _money(total),
    }


@dataclass(frozen=True, slots=True)
class _Worth:
    """What the household's net worth leads to: the balance sheet of the day, where it adds up
    exactly the parts the viewer's statements read in full; a total another member shares
    without its transactions otherwise. Its change since a day is the history's point of that
    day where the history has one, and the balance sheet's change since then where not."""

    as_of: date
    known: bool
    whole: bool
    days: tuple[date, ...]
    """The day of each point of the history, in its order."""

    @classmethod
    def of(cls, view: Disclosure, found: HouseholdView) -> _Worth:
        headline = found.headline
        books = view.books
        assert books is not None  # noqa: S101 - asked only once there are books
        named = {part.name for part in headline.parts}
        whole = not headline.without and named == view.statement_parts()
        days = tuple(p.day for p in found.history)
        return cls(books.as_of, headline.is_known, whole, days)

    def on(self, day: date) -> Answer:
        if not self.known:
            return {"value": leads.why(leads.Why.NOT_KNOWN)}
        if not self.whole:
            return {"value": leads.why(leads.Why.SHARED_TOTAL)}
        return {"value": leads.sheet(day, day, market=True, at="end")}

    def since(self, day: date) -> Answer:
        """Net worth's change since the end of `day`."""
        if day in self.days:
            at = leads.pointer("history", self.days.index(day), "value")
            return leads.of("/net_worth/value", at, by="difference")
        if not self.known:
            return leads.why(leads.Why.NOT_KNOWN)
        if not self.whole:
            return leads.why(leads.Why.SHARED_TOTAL)
        return leads.sheet(day + timedelta(days=1), self.as_of, market=True, at="change")

    def headline(self, found: Headline) -> Answer:
        told = self.on(self.as_of)
        if found.since_month_start is not None and found.month_start is not None:
            told["since_month_start"] = self.since(found.month_start)
        if found.over_year is not None and found.year_before is not None:
            told["over_year"] = self.since(found.year_before)
        return told


def accounts(view: Disclosure, _asked: object, around: Around) -> Answer:
    """Every account the viewer may see, grouped, each with its balance and what it rests on;
    what the balances listed add up to, and what that changed by since the month began; and
    each part of the household none of whose accounts the viewer may see, named."""
    groups = view.accounts(around.connections)
    books = view.books
    assert books is not None  # noqa: S101 - asked only once there are books
    listed = [found for group in groups for found in group.accounts]
    counted: list[Decimal] = []
    changes: list[Decimal | None] = []
    for found in listed:
        balance = _account(found)["balance"]
        if (found.currency or books.currency) != books.currency or not isinstance(balance, dict):
            continue
        if balance.get("value") is None:
            continue
        # Each account's balance a leaf, written to the cent once, as a group's total adds it.
        now = amounts.money(Decimal(str(balance["value"])), books.currency)
        counted.append(now)
        change = _change_since(view.history(found.id), balance, month_began(view), books.currency)
        # Its change the difference of its balance and its balance then, each so written.
        changes.append(
            None
            if change is None
            else now - amounts.money(Decimal(str(balance["value"])) - change[0], books.currency)
        )
    return {
        "groups": [_group(group) for group in groups],
        # The balances listed in the books' currency, added up as each is listed, and what that
        # changed by since the end of the month before, the sum of each account's change as
        # its own page says it: null where any of them is not told. `counted` says how many
        # it adds up, of those listed.
        "total": {
            "value": _money(sum(counted, Decimal(0))) if counted else None,
            "counted": len(counted),
            "listed": len(listed),
            "since_month_start": (
                _money(sum((c for c in changes if c is not None), Decimal(0)))
                if changes and None not in changes
                else None
            ),
        },
        # Each part of the household none of whose accounts the viewer may see, by name, and
        # whether its total is in the household's net worth they are shown, as Holdings says.
        "withheld": [
            {
                "name": withheld.part.name,
                "owners": [owner.display_name for owner in withheld.part.owners],
                "joint": withheld.part.is_joint,
                "in_total": withheld.total_shared,
            }
            for withheld in view.accounts_withheld()
        ],
    }


@dataclass(frozen=True, slots=True)
class AccountAsked:
    """An account, by its id, and the day a period asked starts on, if one is."""

    id: str
    start: date | None = None


def _account_asked(given: Given) -> AccountAsked:
    """An account, by its id, and optionally `from`, the first day of a period asked, which its
    change since then is told for."""
    if not given.keys() <= {"id", "from"}:
        raise Malformed
    identity = _one({"id": given["id"]}) if "id" in given else None
    if identity is None:
        raise Malformed
    return AccountAsked(identity, _day_in(given, "from"))


def _one(given: Given) -> str:
    """An account, by its id."""
    match dict(given):
        # A mapping pattern takes keys besides those it names, so they are refused apart.
        case {"id": str(identity)} if given.keys() == {"id"} and 0 < len(identity) <= LONGEST_ID:
            return identity
    raise Malformed


def account(view: Disclosure, asked: object, around: Around) -> Answer:
    """One account the viewer may see, as it is listed, with how far its history reaches."""
    assert isinstance(asked, AccountAsked)  # noqa: S101 - read by `_account_asked`
    start = asked.start
    asked = asked.id
    found = view.standing(asked, around.connections)
    history = view.history(asked)
    spans = () if isinstance(found.spans, Withheld) else found.spans
    unseen = None if isinstance(found.unseen_between, Withheld) else found.unseen_between
    held = None if isinstance(found.held_back, Withheld) else found.held_back
    told = _account(found)
    books = view.books
    assert books is not None  # noqa: S101 - asked only once there are books
    asks = leads.Asks()
    first = min((s.earliest for s in spans), default=books.as_of)
    figures = _Balance(
        found.id, books.as_of, history, asks, bool(told["transactions"]), first, books.currency
    )
    balance = told["balance"]
    if isinstance(balance, dict):
        balance["leads"] = figures.balance(balance["value"] is not None)
        # Holding a security today, prices make its balance, never its opening and rows.
        balance["securities"] = history.holds_other
    return {
        # Its own figures are in its own currency (``books.kept_in``), never converted.
        "currency": found.currency or books.currency,
        "account": told,
        "history": [
            {"origin": s.origin, "from": _day(s.earliest), "to": _day(s.latest)} for s in spans
        ],
        # Days of a carried account's history neither its imported ledger nor its bank holds.
        "unseen": None if unseen is None else {"from": _day(unseen[0]), "to": _day(unseen[1])},
        # An account its imported ledger holds back: its data ends on `through`, and its
        # bank's transactions are brought in only from `from`, the ledger's entry ahead.
        "held_back": None if held is None else {"through": _day(held[0]), "from": _day(held[1])},
        **_account_history(history, figures, found.currency or books.currency),
        # Whether the viewer keeps it by hand, so may make entries on it and count it, in
        # which currency, and when they last counted it.
        "kept": _kept(editing.kept_of(view, asked, around), found.id, asks),
        # What its balance changed by since the end of the month before this one, and since
        # the day before a period asked starts: each the difference of its balance and its
        # balance on that day as the page lists it, null where the page lists none then.
        "changes": _changes(view, history, told, start, found.currency or books.currency),
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.found,
    }


def held_on(history: AccountHistory, day: date) -> int | None:
    """Which of an account's listed balances is what it held at the end of `day`: the one dated
    that day, as a month end is; None where the page lists none that day."""
    if isinstance(history.points, Withheld):
        return None
    return next(
        (
            i
            for i, p in enumerate(history.points)
            if not isinstance(p.day, Withheld) and p.day == day
        ),
        None,
    )


def _change_since(
    history: AccountHistory, balance: object, day: date, currency: str
) -> tuple[Decimal, int] | None:
    """What an account's balance changed by since the end of `day`, as the difference of its
    balance and its balance listed on that day, each as written, and which that one is."""
    at = held_on(history, day)
    if at is None or not isinstance(balance, dict) or balance.get("value") is None:
        return None
    points = history.points
    assert not isinstance(points, Withheld)  # noqa: S101 - `held_on` found one
    then = _point(points[at], currency)["value"]
    return Decimal(str(balance["value"])) - Decimal(str(then)), at


def month_began(view: Disclosure) -> date:
    """The last day of the month before the books' own."""
    books = view.books
    assert books is not None  # noqa: S101 - asked only once there are books
    return books.as_of.replace(day=1) - timedelta(days=1)


def _changes(
    view: Disclosure, history: AccountHistory, told: Answer, start: date | None, currency: str
) -> Answer:
    balance = told["balance"]
    figures: Answer = {}
    found: Answer = {"since_month_start": None, "since_from": None}
    for key, day in (
        ("since_month_start", month_began(view)),
        ("since_from", None if start is None else start - timedelta(days=1)),
    ):
        if day is None:
            continue
        change = _change_since(history, balance, day, currency)
        if change is None:
            continue
        value, at = change
        found[key] = _row(value, currency)
        figures[key] = leads.of(
            "/account/balance/value", leads.pointer("balances", at, "value"), by="difference"
        )
    return {**leads.told(figures), **found}


def _kept(kept: Answer | None, account: str, asks: leads.Asks) -> Answer | None:
    """An account kept by hand, its waiting difference leading to the one row of its journal
    that is that difference: its account's row of that day, waiting, called so."""
    told = None if kept is None else kept.get("waiting")
    if kept is None or not isinstance(told, dict):
        return kept
    waiting: Answer = dict(told)
    day = date.fromisoformat(str(waiting["date"]))
    asked = {"account": account, "show": "unreviewed", "text": hand.DIFFERENCE_WORDS}
    days = {"from": day.isoformat(), "to": day.isoformat()}
    waiting["leads"] = {"amount": asks.rows(asked, days=days)}
    return {**kept, "waiting": waiting}


@dataclass(frozen=True, slots=True)
class _Balance:
    """What an account's balances lead to, each by the one reason that is true of it: its rows
    from its opening, where its running balance is told; what prices make it worth, for what
    it holds; a total its owner shares without its transactions, for a viewer who may see its
    balance alone; what its imported ledger held, before a carried account's cut-over."""

    id: str
    as_of: date
    history: AccountHistory
    asks: leads.Asks
    rows: bool
    """Whether the viewer may see its transactions (`AccountRow.transactions`)."""
    first: date
    """The first day of its history, from which every row on it is in its journal."""
    currency: str = CURRENCY
    """The books' currency, which what changing other money moved it by is in."""

    def on(
        self,
        day: date | None,
        *,
        ledger: bool = False,
        securities: bool = False,
        held: Decimal | None = None,
    ) -> Answer:
        opening = self.history.opening
        if (
            securities
            and day is not None
            and self.rows
            and not isinstance(self.history.points, Withheld)
        ):
            # A day it held a security, or money in another currency: what prices make of what
            # it held, never its opening and its rows in money.
            return leads.why(leads.Why.PRICES)
        if opening is not None and day is not None and day >= opening.day:
            return leads.balance(
                self.id, day, self.history.exchanged, lambda n: _row(n, self.currency)
            )
        if day is None or isinstance(self.history.points, Withheld) or not self.rows:
            return leads.why(leads.Why.SHARED_TOTAL)
        if ledger:
            return leads.why(leads.Why.LEDGER)
        if opening is not None and opening.since is None and day < opening.day:
            # Before its opening the books hold nothing of it but earlier openings, as no row
            # comes before them (`journal.opening`): nothing at all, as a statement's row
            # says, or what they opened it with, which no row is.
            return leads.of() if held == 0 else leads.why(leads.Why.OPENING)
        if self.history.held is not None:
            return leads.why(leads.Why.PRICES)
        return leads.why(leads.Why.NOT_KNOWN)

    def balance(self, known: bool) -> Answer:
        return {"value": self.on(self.as_of, securities=self.history.holds_other)} if known else {}

    def point(self, point: BalancePoint) -> Answer:
        day = None if isinstance(point.day, Withheld) else point.day
        return {
            "value": self.on(
                day, ledger=point.ledger, securities=point.securities, held=point.value
            )
        }

    def on_review(self) -> Answer:
        opening = self.history.opening
        start = opening.day if opening is not None else self.first
        days = {"from": start.isoformat(), "to": self.as_of.isoformat()}
        lead = self.asks.rows({"account": self.id, "show": "unreviewed"}, days=days)
        return {"rows": lead, "moved": lead}


def _account_history(found: AccountHistory, figures: _Balance, currency: str = CURRENCY) -> Answer:
    """What an account held over time, what it holds, and what of its balance rests on review:
    each null where the viewer may not see it (`Disclosure.history`)."""
    points = None if isinstance(found.points, Withheld) else found.points
    # What it holds first, so its figures name the journal asks in the order Holdings does, and
    # the two tell one holding alike, whatever else the page leads to.
    held = None if found.held is None else _held_account(found.held, figures.asks)
    on_review = _on_review(found.on_review, currency)
    if on_review is not None:
        on_review["leads"] = figures.on_review()
    return {
        "balances": (
            None
            if points is None
            else [
                {
                    **_point(point, currency),
                    "securities": point.securities,
                    **leads.told(figures.point(point)),
                }
                for point in points
            ]
        ),
        "held": held,
        "on_review": on_review,
        "runs_from": _day(found.runs_from) if found.runs_from is not None else None,
        # What it held before the first entry its running balance runs through, so its balance
        # on any day is this and its entries since (`journal.opening`): exact, as they are.
        # `since` says what it starts again from where it does not run from its first entry:
        # a carried account's imported ledger at its last `difference` with its bank, that
        # difference in it and waiting in Review, or an account a member named at its first
        # `count`.
        "opening": (
            None
            if found.opening is None
            else {
                "day": _day(found.opening.day),
                "value": _row(found.opening.value, currency),
                "since": None if found.opening.since is None else found.opening.since.value,
                "difference": _row(found.opening.difference, currency),
                "leads": {
                    "value": leads.why(leads.Why.OPENING),
                    **(
                        {"difference": leads.why(leads.Why.DIFFERENCE)}
                        if found.opening.difference is not None
                        else {}
                    ),
                },
            }
        ),
    }


def _change(now: Decimal | None, change: Decimal | None) -> str | None:
    """A change in a household figure, `now` less what it was, written as the difference of
    the two figures as they are written, each to the cent (``amounts.money``)."""
    if now is None or change is None:
        return None
    return _money(amounts.money(now, CURRENCY) - amounts.money(now - change, CURRENCY))


def _point(point: BalancePoint, currency: str = CURRENCY) -> Answer:
    return {
        # Null to a viewer who may not see when the account last moved (`BalancePoint.day`).
        "day": None if isinstance(point.day, Withheld) else _day(point.day),
        # What its rows add up to, exactly, as its running balance is; at a price, money.
        "value": (_money(point.value) if point.priced is not None else _row(point.value, currency)),
        "is_floor": point.is_floor,
        # The newest price day behind the value, for an account holding anything priced.
        "priced": None if point.priced is None else _day(point.priced),
        # A carried account's point before its cut-over: the imported ledger's own figure.
        "ledger": point.ledger,
        # From its cut-over on, while its difference with its bank is unconfirmed.
        "reconciling": point.reconciling,
    }


def _on_review(found: OnReview | None, currency: str = CURRENCY) -> Answer | None:
    if found is None:
        return None
    # What rows a person can see listed add up to: exactly, never rounded.
    return {"rows": found.rows, "moved": _row(found.moved, currency)}


_TRANSACTIONS = frozenset(
    {
        "from",
        "to",
        "account",
        "category",
        "categories",
        "text",
        "show",
        "within",
        "security",
        "cost",
        "valuation",
        "offset",
        "limit",
        "merchant_of",
    }
)

MOST_CATEGORIES = 500
"""The most categories one ask of the journal may name: more than any household books to."""

WITHIN = frozenset(w.value for w in Within)
"""What a journal may be narrowed to the rows of: the viewer's statements, or their own
accounts (`journal.Within`)."""


@dataclass(frozen=True, slots=True)
class Window:
    """What the journal was asked for: what narrows it, and which entries of what is left."""

    narrowed: Filter
    offset: int
    limit: int
    merchant_of: str | None = None
    """A row on the viewer's review desk whose merchant alone to show, on the accounts its
    suggestions learn from, as its merchant's history in Review counts them."""


def window(given: Given) -> Window:
    """Read what the journal was asked for. Anything else, or anything of another shape, is
    malformed: the doorway takes what it knows and guesses at nothing."""
    if not given.keys() <= _TRANSACTIONS:
        raise Malformed
    start, end = _day_in(given, "from"), _day_in(given, "to")
    if start is not None and end is not None and start > end:
        raise Malformed
    category = text_in(given, "category", LONGEST_TEXT)
    if category is not None and not is_category_or_root(category):
        raise Malformed
    show = text_in(given, "show", LONGEST_TEXT)
    if show is not None and show not in {s.value for s in Show}:
        raise Malformed
    text = text_in(given, "text", LONGEST_TEXT)
    within = text_in(given, "within", LONGEST_TEXT)
    if within is not None and within not in WITHIN:
        raise Malformed
    # A security is of one account's journal: what it holds of it.
    security = text_in(given, "security", LONGEST_ID)
    cost = given.get("cost", False)
    if cost is not False and cost is not True:
        raise Malformed
    if (security is not None or cost) and ("account" not in given or within is not None):
        raise Malformed
    # How the moves across a statement's edge are valued, as the statement asked: at market
    # value unless told, as a statement is, and of no other journal.
    valuation = text_in(given, "valuation", 16)
    if valuation is not None and (
        valuation not in statements.VALUATIONS or within != Within.ACROSS.value
    ):
        raise Malformed
    return Window(
        Filter(
            start=start,
            end=end,
            account=text_in(given, "account", LONGEST_ID),
            category=category,
            text=(text.strip() or None) if text is not None else None,
            show=Show(show) if show is not None else Show.EVERYTHING,
            categories=_categories(given),
            within=Within(within) if within is not None else None,
            security=security,
            cost=cost,
            market=valuation != "cost",
        ),
        offset=count_in(given, "offset", 0, FURTHEST, default=0),
        limit=count_in(given, "limit", 1, MOST, default=PAGE),
        merchant_of=text_in(given, "merchant_of", LONGEST_ID),
    )


def _categories(given: Given) -> tuple[str, ...]:
    """A list of categories by their ledger names, never empty when given."""
    if "categories" not in given:
        return ()
    value = given["categories"]
    if not isinstance(value, list) or not 0 < len(value) <= MOST_CATEGORIES:
        raise Malformed
    for name in value:
        if not isinstance(name, str) or len(name) > LONGEST_TEXT or not is_category_or_root(name):
            raise Malformed
    return tuple(value)


def _day_in(given: Given, key: str) -> date | None:
    if key not in given:
        return None
    value = given[key]
    if not isinstance(value, str) or not DAY.fullmatch(value):
        raise Malformed
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Malformed from None


def transactions(view: Disclosure, asked: object, around: Around) -> Answer:
    """A window onto the viewer's journal, newest first, as `window` read it.

    An entry waiting on the viewer's own review says why it is suggested as it is, in the
    words Review gives it (``review.reasons``): only those, which the journal marks with their
    review id, as a reason says what their owners decided before."""
    assert isinstance(asked, Window)  # noqa: S101 - read by `window`
    narrowed = asked.narrowed
    if asked.merchant_of is not None:
        key, among = review.merchant_scope(view, around, asked.merchant_of)
        narrowed = replace(narrowed, merchant=key, among=among)
    found = view.journal(
        narrowed,
        offset=asked.offset,
        limit=asked.limit,
        rulings=around.rulings,
        clock=around.clock,
    )
    why = review.reasons(view, around, {e.review for e in found.window if e.review is not None})
    counts = found.counts
    return {
        # One account's own journal is in the account's own currency (``books.kept_in``).
        "currency": found.currency,
        "from": _day(found.start),
        "to": _day(found.end),
        "total": found.total,
        # What every entry the filter leaves moved in and out of the viewer's accounts, net: of
        # a journal narrowed to categories, what their parts add up to.
        # Exactly what the rows listed add up to, so it is their sum to the last digit.
        "sum": _row(found.sum, found.currency),
        # How many of them `sum` leaves out, by the currency each is in, which nothing
        # converts into the journal's: said beside the sum, never left out silently.
        "left_out": [{"currency": c, "rows": n} for c, n in found.left_out],
        "offset": found.offset,
        "counts": {
            "everything": counts.everything,
            "unreviewed": counts.unreviewed,
            "transfers": counts.transfers,
            "balance_checks": counts.balance_checks,
        },
        "entries": [
            _entry(
                found.offset + i,
                e,
                why.get(e.review) if e.review is not None else None,
                found.currency,
            )
            for i, e in enumerate(found.window)
        ],
    }


def banks(view: Disclosure, _asked: object, around: Around) -> Answer:
    """How fresh the viewer's own connections are, and where this engine's syncs stand: what
    it may ask, whether it is asking now, and how its last sync went for each of them."""
    syncing = around.syncing
    stopped = syncing.last.stopped if syncing.last is not None else None
    # The viewer's own connection a sign-in started from the app is waiting on, if any.
    signing = connector_for(view, around).signing_in()
    return {
        "asking": sorted(operation.value for operation in syncing.asking),
        "running": syncing.running,
        "finished_at": _moment(syncing.finished_at) if syncing.finished_at else None,
        "stopped": stopped.value if stopped is not None else None,
        "banks": [
            _bank(bank, around.teller, signing)
            for bank in view.banks(around.connections, syncing.answered)
        ],
    }


def holdings(view: Disclosure, _asked: object, _around: Around) -> Answer:
    """What the investment accounts the viewer may see hold, each holding with its price,
    value, cost and gain, and whose positions are withheld from them."""
    found = view.holdings()
    asks = leads.Asks()
    return {
        "priced_on": _day(found.priced_on),
        "accounts": (accounts := [_held_account(account, asks) for account in found.accounts]),
        "totals": _totals(
            found.totals,
            [
                (("accounts", i, "totals"), cast(Answer, a["totals"]))
                for i, a in enumerate(accounts)
            ],
        ),
        # What the holdings listed are worth by class of asset, at market value.
        "allocation": _allocation(found.accounts),
        "withheld": [
            {
                "name": withheld.part.name,
                "owners": [owner.display_name for owner in withheld.part.owners],
                "joint": withheld.part.is_joint,
                # Their value is inside the household's total only where their total is shared.
                "in_total": withheld.total_shared,
            }
            for withheld in found.withheld
        ],
        # The journal asks its figures lead to, each once (`leads.Asks`).
        "asks": asks.found,
    }


def _symbol(given: Given) -> str:
    """A security, by the symbol the books hold it as."""
    match dict(given):
        case {"symbol": str(symbol)} if (
            given.keys() == {"symbol"} and 0 < len(symbol) <= LONGEST_ID
        ):
            return symbol
    raise Malformed


def price_history(view: Disclosure, asked: object, around: Around) -> Answer:
    """Where a security's price comes from and every price hearth holds of it, for a security
    the viewer may see a holding of."""
    assert isinstance(asked, str)  # noqa: S101 - read by `_symbol`
    found = view.price_history(asked)
    return {
        "symbol": found.commodity,
        "ticker": found.ticker,
        "name": found.name,
        "freshness": found.freshness.value,
        "price": _price(found.price),
        "closes": [
            {"day": _day(close.day), "price": _quantity(close.price), "source": close.source}
            for close in found.closes
        ],
        # Each account the viewer may see a holding of it in, lot by lot where the books hold
        # its lots (`known`): the day each was bought, its units, what one cost and all of it.
        "lots": [
            {
                "account": {"id": held.id, "name": held.name},
                "known": held.known,
                "lots": [
                    {
                        "day": _day(lot.day),
                        "units": _quantity(lot.units),
                        "cost": _quantity(lot.cost),
                        "total": _money(lot.units * lot.cost),
                    }
                    for lot in held.lots
                ],
            }
            for held in found.lots
        ],
    }


SCREENS: Mapping[str, Screen] = {
    "overview": Screen(_nothing, overview, narrows=True),
    "accounts": Screen(_nothing, accounts, narrows=True),
    "account": Screen(_account_asked, account),
    "transactions": Screen(window, transactions, narrows=True),
    "banks": Screen(_nothing, banks, of_books=False),
    "review": Screen(review.read_queue, review.queue_screen, narrows=True),
    "review_row": Screen(_one, review.row_screen),
    "where": Screen(_nothing, review.where_screen),
    "review_sitting": Screen(review.read_sitting, review.sitting_screen),
    "statement_summary": Screen(statements.read_valued, statements.summary_screen, narrows=True),
    "income_statement": Screen(
        statements.read_columns, statements.income_statement_screen, narrows=True
    ),
    "balance_sheet": Screen(statements.read_valued, statements.balance_sheet_screen, narrows=True),
    "year_by_year": Screen(statements.read_years, statements.years_screen, narrows=True),
    "spending": Screen(spending.read_month, spending.spending_screen, narrows=True),
    "categories": Screen(spending.read_month, categories.categories_screen, narrows=True),
    "starters": Screen(_nothing, categories.starters_screen),
    "holdings": Screen(_nothing, holdings, narrows=True),
    "entry": Screen(editing.read_entry, editing.entry_screen),
    "kept": Screen(_nothing, editing.kept_screen),
    "price_history": Screen(_symbol, price_history),
    "ledger": Screen(_nothing, ledger.ledger_screen, of_books=False),
    "ledger_check": Screen(
        ledger.read_path,
        ledger.check_screen,
        of_books=False,
        slow=True,
        stands=ledger.check_stands,
        admits=ledger.may_check,
    ),
    "matching": Screen(_nothing, ledger.matching_screen, of_books=False, slow=True),
    "ledger_owners": Screen(_nothing, ledger.owners_screen, of_books=False),
    "setup": Screen(_nothing, setup_screen, of_books=False),
    "whose": Screen(_nothing, whose_screen),
    "ready": Screen(_nothing, ready_screen),
    "plaid": Screen(_nothing, plaid_screen, of_books=False),
}
"""Every screen the app may ask for, by the name it asks with."""


def _group(group: AccountGroup) -> Answer:
    return {
        "name": group.name,
        "yours": group.yours,
        "accounts": [_account(found) for found in group.accounts],
        "tree": [_node(node) for node in tree(group)],
        "total": _subtotal(group_total(group)),
    }


def _node(node: AccountNode) -> Answer:
    return {
        "name": node.name,
        "path": node.path,
        "account": node.account.id if node.account is not None else None,
        "total": _subtotal(node.total),
        "children": [_node(child) for child in node.children],
    }


def _subtotal(total: Worth | None) -> Answer | None:
    """What the accounts beneath a place add up to, or nothing where any of them is not told."""
    if total is None:
        return None
    return {"value": _money(total.value), "is_floor": total.is_floor}


def _account(found: AccountStanding) -> Answer:
    balance = found.balance
    return {
        "id": found.id,
        "name": found.name,
        "owners": [owner.display_name for owner in found.owners],
        "yours": found.part.is_viewers,
        "kind": None if isinstance(found.kind, Withheld) else found.kind,
        "balance": (
            None
            if isinstance(balance, Withheld) or found.standing is Standing.UNSEEN
            else {
                # A balance not known is not one of zero, so none is written.
                # What its rows add up to, exactly, as its running balance steps to it; an
                # account valued at prices is money, to its currency's places.
                "value": (
                    (
                        _money(balance.value)
                        if found.priced is not None
                        else _row(balance.value, found.currency or CURRENCY)
                    )
                    if balance.is_known
                    else None
                ),
                "is_known": balance.is_known,
                "is_floor": balance.is_floor,
                "unpriced": list(balance.unpriced),
            }
        ),
        "standing": found.standing.value,
        "why": found.why,
        "checked": None if isinstance(found.checked, Withheld) else _day(found.checked),
        "failed": (
            None
            if found.failed is None
            else {
                "asserted": _row(found.failed.asserted),
                "computed": _row(found.failed.computed),
                "as_of": _day(found.failed.as_of),
                "leads": {
                    "asserted": leads.why(leads.Why.FAILED_CHECK),
                    "computed": leads.why(leads.Why.FAILED_CHECK),
                },
            }
        ),
        "updated": None if isinstance(found.updated, Withheld) else _day(found.updated),
        "behind": found.behind is True,
        "priced": _day(found.priced),
        "transactions": found.transactions,
        "institution": found.institution,
        "mask": found.mask,
        "attention": found.attention,
        "unseen_kind": found.unseen_kind,
        # Its bank's balance meets the books only by a difference nobody has confirmed yet.
        "reconciling": found.reconciling,
        # A difference between one of its counts and the books waits in Review, unconfirmed.
        "counting": found.counting,
        # Its ledger's name, to its owners alone.
        "ledger": found.ledger_account,
        # Told with its balance, which a close says is nothing.
        "closed": found.closed,
    }


def _held_account(account: HeldAccount, asks: leads.Asks) -> Answer:
    """An account's holdings: each worth what prices make it, its units what it opened with and
    its rows moved, its totals what its holdings add up to, each lead relative to it, so they
    read the same on Holdings and the account's page."""
    return {
        "id": account.id,
        "name": account.name,
        "owners": [owner.display_name for owner in account.owners],
        "yours": account.part.is_viewers,
        "known": account.known,
        "why": account.why,
        "held": (held := [_held(each, account.id, asks) for each in account.held]),
        "totals": _totals(account.totals, [(("held", i), each) for i, each in enumerate(held)]),
    }


def _held(held: Held, account: str, asks: leads.Asks) -> Answer:
    rows = held.rows
    figures: Answer = {}
    if rows is None:
        # Its owner shares what it holds without the transactions that made it.
        figures["units"] = leads.why(leads.Why.SHARED_TOTAL)
    else:
        figures["units"] = leads.of(*(leads.relative(0, at, "units") for at in WAYS))
    if held.cost is not None:
        if held.is_cash:
            # Money costs what it is.
            figures["cost"] = leads.of(leads.relative(0, "units"))
        elif rows is None:
            figures["cost"] = leads.why(leads.Why.SHARED_TOTAL)
        else:
            figures["cost"] = leads.of(*(leads.relative(0, at, "cost") for at in WAYS))
    if held.value is not None:
        # Cash is worth what it is; anything else, what its price makes it.
        figures["value"] = (
            leads.of(leads.relative(0, "units")) if held.is_cash else leads.why(leads.Why.PRICES)
        )
    if held.gain is not None:
        figures["gain"] = leads.of(
            leads.relative(0, "value"), leads.relative(0, "cost"), by="difference"
        )
    return {
        **leads.told(figures),
        "symbol": held.commodity,
        "ticker": held.ticker,
        "name": held.name,
        "is_cash": held.is_cash,
        "units": _quantity(held.units),
        # Of its units and its cost, what the account opened with, which no row is, and what
        # its rows moved since, from the entries that bought its lots: null where its owner
        # shares what it holds without its transactions.
        **_ways(held, account, asks),
        "freshness": held.freshness.value,
        "price": _price(held.price),
        "priced_in": held.priced_in,
        # Not known is never zero: a value, a cost or a gain the books do not hold is null.
        # Each to the cent, and the gain the difference of the two as written (``amounts``).
        "value": _money(held.value),
        "cost": _money(held.cost),
        "gain": (
            None
            if held.gain is None or held.value is None or held.cost is None
            else _money(amounts.money(held.value, CURRENCY) - amounts.money(held.cost, CURRENCY))
        ),
    }


UNCLASSIFIED = "Unclassified"
"""The line of holdings nothing says the class of: never a guess."""


def _allocation(found: Sequence[HeldAccount]) -> Answer:
    """What the holdings listed are worth by class of asset at market value, each class the
    holdings' values as written added up, leading to them, so the classes add up to the
    holdings' total value exactly. A holding with no class the household's ledger says, other
    than cash, is "Unclassified"; one with no value is in no class, and counted apart."""
    at: dict[str, list[tuple[int, int]]] = {}
    values: dict[str, Decimal] = {}
    unpriced = 0
    for i, account in enumerate(found):
        for j, held in enumerate(account.held):
            if held.value is None:
                unpriced += 1
                continue
            label = held.asset_class or UNCLASSIFIED
            at.setdefault(label, []).append((i, j))
            # Each holding's value a leaf, written once, as Holdings writes it.
            values[label] = values.get(label, Decimal(0)) + amounts.money(held.value, CURRENCY)
    total = sum(values.values(), Decimal(0))
    order = sorted(values, key=lambda c: (c == UNCLASSIFIED, -values[c], c))
    classes = []
    for label in order:
        figures: Answer = {
            "value": leads.of(
                *(leads.pointer("accounts", i, "held", j, "value") for i, j in at[label])
            )
        }
        if total > 0:
            figures["share"] = leads.of(leads.relative(0, "value"), "/allocation/total", by="ratio")
        classes.append(
            {
                **leads.told(figures),
                "label": label,
                "value": _money(values[label]),
                "share": _quantity(values[label] / total) if total > 0 else None,
                "holdings": len(at[label]),
            }
        )
    return {
        "leads": {
            "total": leads.of(
                *(leads.pointer("allocation", "classes", k, "value") for k in range(len(order)))
            )
        },
        "classes": classes,
        "total": _money(total),
        "unpriced": unpriced,
    }


WAYS = ("opened", "moved")
"""How a holding came to be held: what its account opened with, and what its rows moved."""


def _ways(held: Held, account: str, asks: leads.Asks) -> Answer:
    rows = held.rows
    if rows is None:
        return dict.fromkeys(WAYS)
    days = leads.days(rows.since, rows.until)
    costed = held.cost is not None
    asked = {"account": account, "security": held.commodity}
    moved: Answer = {"units": asks.rows(asked, days=days)}
    if costed:
        moved["cost"] = asks.rows({**asked, "cost": True}, days=days)
    opened = {"units": leads.why(leads.Why.OPENING)}
    if costed:
        opened["cost"] = leads.why(leads.Why.OPENING)
    # What its rows moved at cost to the cent from its own figure, and what it opened with the
    # cost as written less that, so the two always add up to the cost beside them as written
    # (``amounts``); the crawl judges the opening against its own exact figure.
    moved_cost = amounts.money(rows.moved_cost, CURRENCY) if costed else None
    opened_cost = (
        amounts.money(held.cost, CURRENCY) - moved_cost
        if held.cost is not None and moved_cost is not None
        else None
    )
    return {
        "opened": {
            "leads": opened,
            "units": _quantity(rows.opened),
            "cost": _money(opened_cost),
        },
        "moved": {
            "leads": moved,
            "units": _quantity(rows.moved),
            "cost": _money(moved_cost),
        },
    }


def _price(price: Price | None) -> Answer | None:
    if price is None:
        return None
    return {
        "leads": {"value": leads.why(leads.Why.PRICES)},
        "value": _quantity(price.value),
        "day": _day(price.day),
        "source": price.source,
        "fetched_at": _moment(price.fetched_at),
        "age": price.age,
    }


def _totals(totals: Totals, made: Sequence[tuple[tuple[str | int, ...], Answer]]) -> Answer:
    """Totals that add up each of `made` that has the figure, as it is written, by where it is
    beside them: an account's holdings, or every account's totals. A total is the sum of the
    figures written beside it, each to the cent, so it adds up as written (``amounts``)."""
    figures: Answer = {}
    for key in ("value", "cost", "gain"):
        if getattr(totals, key) is not None:
            told = (at for at, each in made if each[key] is not None)
            figures[key] = leads.of(*(leads.relative(1, *at, key) for at in told))

    def written(key: str) -> str | None:
        if getattr(totals, key) is None:
            return None
        return _money(
            sum((Decimal(str(e[key])) for _, e in made if e[key] is not None), Decimal(0))
        )

    return {
        **leads.told(figures),
        "value": written("value"),
        "unpriced": totals.unpriced,
        "cost": written("cost"),
        "uncosted": totals.uncosted,
        "gain": written("gain"),
        "ungained": totals.ungained,
        "waiting": totals.waiting,
    }


def _bank(bank: Bank, teller: Viewer, signing: str | None) -> Answer:
    answered = bank.answered
    return {
        # The viewer's own token for it, which ``hearth link``'s `sign_in_again` takes; null for
        # a connection hearth holds no Plaid Item of, which nothing can sign in again.
        "id": bank_token(bank.item_id, teller) if bank.item_id is not None else None,
        "institution": bank.institution,
        "synced_at": _moment(bank.synced_at) if bank.synced_at else None,
        "needs_sign_in": bank.needs_sign_in,
        # A sign-in started from the app waits to be finished: `sign_in_again` resumes it.
        "sign_in_waiting": bank.item_id is not None and bank.item_id == signing,
        "added": answered.added if answered is not None else None,
        "trouble": answered.trouble.value if answered and answered.trouble else None,
        # The accounts it feeds that the viewer may see, by name, as Accounts lists them.
        "accounts": [{"id": a.id, "name": a.name} for a in bank.accounts],
    }


def _entry(position: int, entry: Entry, reason: str | None, currency: str = CURRENCY) -> Answer:
    currency = entry.currency or currency

    def row(value: Decimal | None) -> str | None:
        return _row(value, currency)

    return {
        "position": position,
        # What its amounts are in, where that is not the journal's: money nothing converts.
        "currency": entry.currency,
        "kind": entry.kind.value,
        "date": _day(entry.date),
        "payee": entry.payee,
        "narration": entry.narration,
        "accounts": [{"id": a.id, "name": a.name} for a in entry.accounts],
        "category": _category(entry.category),
        "unreviewed": entry.unreviewed,
        "suggested": entry.suggested,
        "waiting": entry.waiting.value if entry.waiting else None,
        "checked": entry.checked.value if entry.checked else None,
        "reason": reason,
        "amount": row(entry.amount),
        "sides": [_side(side, currency) for side in entry.sides],
        "review": entry.review,
        # An entry on the viewer's own desk of entries to change, which changes it from here.
        "entry": entry.entry,
        # Narrowed to categories, the part of it that is theirs: what a statement's line adds.
        "part": row(entry.part),
        # Narrowed to an account whose running balance may be told, what it held after this.
        # Every step of it is its row's amount, exactly.
        "balance": row(entry.balance),
    }


def _side(side: Side, currency: str = CURRENCY) -> Answer:
    # A side told in a currency nothing converts is written by that currency's own places.
    currency = side.currency or currency
    return {
        "amount": _row(side.amount, currency),
        # Which way the money went, and how much, so a side reads "From Salary 7,200.00"
        # rather than in the ledger's signs (`docs/experience.md`, "Decisions").
        "way": "from" if side.amount < 0 else "to",
        "moved": _row(abs(side.amount), currency),
        "account": {"id": side.account.id, "name": side.account.name} if side.account else None,
        "category": _category(side.category),
        "waiting": side.waiting,
        "elsewhere": side.elsewhere,
        # A part in a currency nothing converts, told in its own and in no sum: only ever on
        # a row of a journal narrowed to its category.
        **({"currency": side.currency} if side.currency is not None else {}),
    }


def _category(name: str | None) -> Answer | None:
    """A category by its ledger name, which narrows the journal to it, and as it reads
    (``names.category_label``)."""
    if name is None:
        return None
    return {"name": name, "label": labelled(name)}
