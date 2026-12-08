"""One member's connections to their institutions: what they see of them, and what they do.

The connector does not decide who may do what. It is built by ``hearth.disclosure`` with the
viewer's gate and asks it about every Item, credential set and target account, the way the
review desk is handed ``may_review``. An Item someone else holds behaves exactly like one
that does not exist: both raise `Concealed`.

Everything a live call would cost is checked before the call: whether the operation is
approved for this run, which Plaid account the member's next connection would use, and
whether that account has a connection left. A member out of connections is told so, with
what to do about it, before Plaid Link ever opens.
"""

import contextlib
import errno
import fcntl
import itertools
import logging
import os
import re
import secrets
import sqlite3
import stat
import threading
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from hearth import accounts as hearth_accounts
from hearth import db, runlog
from hearth.accounts import Account
from hearth.clock import Clock
from hearth.connections import Trouble
from hearth.disclosure import Concealed
from hearth.members import Member, MemberId
from hearth.plaid import credentials as sets
from hearth.plaid import mapping
from hearth.plaid.approval import ApprovalRequired, Operation
from hearth.plaid.client import (
    ITEM_NOT_FOUND,
    LOGIN_REQUIRED,
    BankAccount,
    Environment,
    Institution,
    LinkSession,
    PlaidClient,
    PlaidError,
    PlaidRejectedError,
    PlaidUnreachableError,
)
from hearth.plaid.credentials import Capacity, CredentialSet, CredentialStore
from hearth.plaid.feed import Balance, Coverage, Feed, Outcome, Run
from hearth.plaid.feed import Held as HeldRows
from hearth.plaid.holdings import price_holdings
from hearth.plaid.mapping import Problem
from hearth.plaid.owner import is_alive
from hearth.plaid.registry import (
    UNNAMED_INSTITUTION,
    History,
    Item,
    ItemState,
    LinkedAccount,
    Registry,
)
from hearth.plaid.setup import DAYS_REQUESTED, PlaidSetup
from hearth.plaid.sync import Failed, Skipped, SyncBusyError, Synced, check_waits, look, sync_item
from hearth.review.rulings import RulingStore
from hearth.vault.errors import TokenNotFoundError, VaultError
from hearth.vault.secret import Secret
from hearth.vault.tokens import TokenVault

_log = logging.getLogger(__name__)

STATEMENT_MAX_BYTES = 5 * 1024 * 1024
STATEMENTS_DIR = "statements"
MAX_INSTITUTION_NAME = 80
MAX_ACCOUNT_NAME = 80

LONGEST_KEY = 128
"""The longest client id or secret hearth keeps: far longer than any Plaid gives."""
_KEY = re.compile(rf"[\x21-\x7e]{{1,{LONGEST_KEY}}}")

NEW = "new"
"""The target a mapping sends for a new ledger account, whose name comes in its own field."""

type Runner = Callable[[Callable[[], None]], None]
"""Runs work after the response is sent: a thread in the app, at once in tests."""

_following: set[str] = set()
"""The Items this process is syncing in the background and asking again for history: at
most one follower each, so an Item is never asked more often than `check_waits` allows."""
_following_lock = threading.Lock()


class Policy(Protocol):
    """The viewer's answers from the access policy, as the disclosure gate gives them."""

    @property
    def viewer(self) -> Member: ...

    def may_use_connection(self, holder: MemberId) -> bool: ...

    def may_use_credentials(self, owner: MemberId | None) -> bool: ...

    def may_manage_household_credentials(self) -> bool: ...

    def may_feed(self, owners: Collection[MemberId]) -> bool: ...


class Refusal(StrEnum):
    """Why a step was not taken. Each is a fixed message; none carries anything sent."""

    NO_PLAID_ACCOUNT = "no-plaid-account"
    NO_SLOT = "no-slot"
    NOT_APPROVED = "not-approved"
    PLAID_FAILED = "plaid-failed"
    CREDENTIALS_INCOMPLETE = "credentials-incomplete"
    KEYS_MALFORMED = "keys-malformed"
    """A client id or a secret is not shaped like one: more than `LONGEST_KEY` characters, or
    any but printable ASCII, a space among them, as no key Plaid gives is."""
    CREDENTIALS_IN_USE = "credentials-in-use"
    NOT_UNDERSTOOD = "not-understood"
    TARGET_TAKEN = "target-taken"
    CARRIED = "carried"
    """The account is carried on from the imported ledger and a decision has been made in
    Review on its transactions there, so where it goes is fixed (``books.begun``)."""
    MOVED_INTO = "moved-into"
    """Rows were moved into the imported ledger's account in Review, so no connection feeds
    it: carried on, its balance could never agree with its bank's (``hearth.matching``)."""
    AMENDED = "amended"
    """A member changed the date, amount or account of an entry the imported ledger holds on
    the account, so no connection feeds it (``hearth.matching``, ``hearth.review.entries``)."""
    CARRY_BY_COMMAND = "carry-by-command"
    """An account hearth keeps itself is moved onto one of the imported ledger's only by
    ``hearth match-accounts``, which first checks the ledger holds every row it took in."""
    STATEMENT_UNREADABLE = "statement-unreadable"
    WRONG_ADDRESS = "wrong-address"
    """Opened from an address other than the one Plaid brings the member back to, where this
    browser holds no session and the tab holds no Link token."""
    CLAIM_LOCK = "claim-lock"
    """The member's Hosted Link claim lock could not be taken: something other than a plain
    file of this user's is at its path (`claim_lock`)."""
    BUSY = "busy"
    """A Hosted Link session of the member's of the other kind, or signing in another bank,
    waits to be finished: one session at a time, and one never resumed as another."""
    NOT_NEEDED = "not-needed"
    """The member's own connection that was to be signed in again does not want a sign-in."""


class Refused(Exception):  # noqa: N818 - it names an outcome, not a fault
    def __init__(
        self, reason: Refusal, plaid_code: str | None = None, plaid_request: str | None = None
    ) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.plaid_code = plaid_code
        """Plaid's own error code, when Plaid refused: safe to show, and what to look up."""
        self.plaid_request = plaid_request
        """Plaid's request id, when Plaid refused: what its support asks for."""


class Hold(StrEnum):
    """Why nothing on a mapping form was saved, though the member can put it right on the page."""

    PROBLEMS = "fix-marked"
    """A confirmed row names a new account that cannot be used, or a target another row has."""
    NEAR = "near-unseen"
    """What was chosen puts two targets a word apart that the page the member confirmed on did
    not name."""


class Held(Exception):  # noqa: N818 - it names an outcome, not a fault
    """Nothing was saved. `view` is the form as it was sent, with what needs another look."""

    def __init__(self, reason: Hold, view: MappingView) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.view = view


class Unadoptable(StrEnum):
    """Why an Item made outside hearth was not taken in. None carries the token."""

    NOT_A_TOKEN = "not-a-token"  # noqa: S105 - a reason's name, not a token
    """What was given is not a Plaid access token."""
    WRONG_ENVIRONMENT = "wrong-environment"
    """The token was made in another of Plaid's environments than the member's Plaid account's."""
    NOT_KNOWN = "not-known"
    """Plaid does not know the token under the member's Plaid account: another account made it,
    or its Item was removed."""
    ALREADY_HELD = "already-held"
    """hearth already holds this very Item, whoever's it is."""
    ALREADY_REACHED = "already-reached"
    """A connection hearth holds already reaches one of its accounts."""
    NOT_SHOWN = "not-shown"
    """The token is not for the Item the member was shown and chose."""


class NotAdopted(Exception):  # noqa: N818 - it names an outcome, not a fault
    def __init__(
        self,
        reason: Unadoptable,
        *,
        made_in: str | None = None,
        using: Environment | None = None,
        offer: Offer | None = None,
    ) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.made_in = made_in
        """The Plaid environment the token says it was made in, for `WRONG_ENVIRONMENT`."""
        self.using = using
        """The environment of the member's Plaid account."""
        self.offer = offer
        """What the Item offers, for `ALREADY_REACHED`: which of its accounts hearth reaches."""


TOKEN_ENVIRONMENTS = ("production", "sandbox", "development", "demo")
"""The environments a Plaid access token names after ``access-``: Plaid's, and the stand-in's."""


@dataclass(frozen=True, slots=True)
class Reached:
    """An account hearth already reaches through a connection it holds."""

    yours: bool
    """Whether that connection is the member's own. Only then is anything more said of it."""
    item_id: str | None
    held: HeldRows | None
    """What hearth holds of it, for the member's own connection only."""


@dataclass(frozen=True, slots=True)
class Offered:
    """One account an Item made outside hearth reaches, and the history Plaid has for it."""

    account: BankAccount
    held: HeldRows
    reached: Reached | None


@dataclass(frozen=True, slots=True)
class Offer:
    """What an Item made outside hearth would bring: seen, verified, and nothing written."""

    item_id: str
    institution: Institution
    created_at: datetime | None
    accounts: tuple[Offered, ...]
    complete: bool
    """Whether Plaid says the history it has is all it will send."""
    investments: bool
    """Whether its holdings may be read without linking again."""
    beyond: tuple[LinkedAccount, ...]
    """Accounts the member's own connections reaching any of its accounts reach and it does
    not. Nothing is said of another member's connections."""

    @property
    def name(self) -> str:
        return self.institution.name or UNNAMED_INSTITUTION

    @property
    def earliest(self) -> date | None:
        return min((a.held.earliest for a in self.accounts if a.held.earliest), default=None)

    @property
    def reached(self) -> tuple[Offered, ...]:
        return tuple(a for a in self.accounts if a.reached is not None)


@dataclass(frozen=True, slots=True)
class PlaidAccountView:
    """What may be shown about a Plaid account: never its keys."""

    scope: str
    is_household: bool
    environment: Environment
    registered_by: str
    saved_at: datetime
    capacity: Capacity


@dataclass(frozen=True, slots=True)
class AccountView:
    account_id: str
    name: str
    mask: str | None
    type: str
    subtype: str | None
    balance: Balance | None
    coverage: Coverage
    feeds: str | None
    """The ledger account its member confirmed this account feeds."""
    statements: int
    """Statement files uploaded for it, waiting for the import."""

    @property
    def is_credit(self) -> bool:
        return self.type in {"credit", "loan"}

    @property
    def is_investment(self) -> bool:
        return self.type == "investment"

    @property
    def kind(self) -> str:
        if self.is_credit:
            return "Credit card" if self.subtype == "credit card" else "Loan"
        return (self.subtype or self.type).capitalize()


@dataclass(frozen=True, slots=True)
class ItemView:
    item_id: str
    institution: str
    state: ItemState
    linked_at: datetime
    last_synced_at: datetime | None
    problem: str | None
    history_complete: bool
    accounts: tuple[AccountView, ...]
    last_run: Run | None
    same_bank_as_another: bool
    """Another of the member's connections reaches the same institution: one of them may be a
    leftover from connecting again, still using a slot."""
    following: bool
    """A background sync is running for it, or waiting to ask again for history arriving."""
    next_check_at: datetime | None
    """When that follower next asks Plaid; None while it is asking, or when none follows."""

    @property
    def needs_login(self) -> bool:
        return self.state is ItemState.LOGIN_REQUIRED

    @property
    def short_name(self) -> str:
        """The institution's first word, as a list of its accounts names it."""
        return self.institution.partition(" ")[0]

    @property
    def short(self) -> tuple[AccountView, ...]:
        return tuple(a for a in self.accounts if a.coverage.is_short)


@dataclass(frozen=True, slots=True)
class Abilities:
    """Which live steps this run of hearth may take for the viewer's Plaid account."""

    link: bool
    sync: bool
    remove: bool


@dataclass(frozen=True, slots=True)
class ConnectView:
    own: PlaidAccountView | None
    household: PlaidAccountView | None
    chose_household: bool
    using: PlaidAccountView | None
    may_manage_household: bool
    environments: tuple[Environment, ...]
    abilities: Abilities
    items: tuple[ItemView, ...]
    days_requested: int
    today: date
    waiting: bool = False
    """A Hosted Link session the member started from the app may have connected a bank that
    hearth has not taken in yet: another ``hearth link`` finishes it."""

    @property
    def remaining(self) -> int | None:
        return self.using.capacity.remaining if self.using else None

    @property
    def accounts(self) -> int:
        return sum(len(item.accounts) for item in self.items)

    @property
    def mapped(self) -> int:
        return sum(1 for item in self.items for a in item.accounts if a.feeds)

    @property
    def syncing(self) -> bool:
        """Whether a connection is bringing in an update now, or will ask again shortly."""
        return any(
            item.last_run is None or item.last_run.outcome is Outcome.RUNNING or item.following
            for item in self.items
        )

    @property
    def requested_from(self) -> date:
        return self.today - timedelta(days=self.days_requested - 1)


@dataclass(frozen=True, slots=True)
class LinkStart:
    """What Plaid Link opens with, or, on the stand-in, the invented banks to choose from."""

    link_token: str
    environment: Environment
    item_id: str | None
    """Set when signing an existing connection in again, which uses no new slot."""
    stand_in: tuple[tuple[str, str], ...]
    """(institution name, public token) for each invented bank, on the stand-in only."""
    expires: datetime | None = None
    """When Plaid stops accepting the Link token, so a tab never carries on with a stale one."""


@dataclass(frozen=True, slots=True)
class HostedStart:
    """A Hosted Link session for a new connection: the address Plaid hosts Link at, or, on the
    stand-in, the invented banks to choose from instead of any address."""

    link_token: Secret
    url: Secret
    environment: Environment
    expires: datetime
    resumed: bool
    """A session started before, by another ``hearth link`` that ended before hearing how it
    ended, rather than one started now."""
    stand_in: tuple[tuple[str, str], ...]
    """(institution name, institution id) for each invented bank, on the stand-in only."""
    scope: str
    """The Plaid account the Link token was made through."""
    started: datetime
    claim: str
    """Which claim of the member's one `hosted_links` row is this session's, so a process
    forgets only its own session, never one started after it."""
    item_id: str | None = None
    """The member's own Item the session signs in again (Link's update mode), or None for a
    session connecting a new bank."""


@dataclass(frozen=True, slots=True)
class _Row:
    """The member's one `hosted_links` row, as it stands."""

    claim: str
    scope: str
    """The Plaid account the session was, or is being, made through."""
    started: datetime
    expires: datetime | None
    """None while the process that claimed it has not sealed it yet."""
    item_id: str | None
    """The Item the session signs in again, or None for a new connection."""


class Ended(StrEnum):
    """How a Hosted Link session ended, by the word the app is told it with."""

    CONNECTED = "connected"
    CLOSED = "closed"
    """Link closed before the member signed in anywhere: nothing was made, nothing used."""
    LEFT = "left"
    """Link closed after a bank's own sign-in opened, or at a later step, so an Item may exist
    at Plaid that hearth never received."""
    FAILED = "failed"
    """Link, or Plaid when asked, stopped on an error; an Item may exist at Plaid."""
    EXPIRED = "expired"
    """The address expired before any session of it ended."""
    STOPPED = "stopped"
    """Whoever asked went away before the session ended: it stays sealed, to be finished by
    the next ``hearth link`` the member starts."""


@dataclass(frozen=True, slots=True)
class Followed:
    """How following a Hosted Link session ended, with Plaid's code and request id when Plaid
    gave them, and the Item it made when it connected one."""

    ended: Ended
    item_id: str | None = None
    code: str | None = None
    request_id: str | None = None


HOSTED_POLL_SECONDS = 3.0
"""How long `follow_hosted` waits between asking Plaid how a session stands."""

PUBLIC_TOKEN_LIFE = timedelta(minutes=30)
"""How long Plaid accepts a public token after Link made it: a session's last public token is
made by the time its Link token expires, so past that and this, nothing of it can be taken in."""

CLAIM_POLL_SECONDS = 0.5
"""How long `start_hosted` waits between looks at a session another process has claimed and not
yet sealed."""

HOSTED_LOCKS = "hosted-links"
"""The folder in the data directory of each member's claim lock (`claim_lock`)."""

_SPENT = frozenset({"INVALID_PUBLIC_TOKEN"})
"""Plaid's codes for a public token it will never exchange: expired, unknown, or already
exchanged."""


def claim_lock(data_dir: Path, member_id: MemberId) -> Path:
    """The file whose lock the process claiming `member_id`'s Hosted Link session holds from its
    claim until the session is sealed or given up: the system lets it go when the process ends,
    however it ends, so whether a claim's process lives is asked of the lock, never a clock."""
    return data_dir / HOSTED_LOCKS / f"{member_id}.lock"


def _sealed(claim: str) -> tuple[str, str]:
    """What the Link token and address of the session of `claim` are sealed under in the vault,
    beside the member's Items, whose ids never hold a colon: by claim, so two sessions' seals
    are never one another's."""
    return f"{_SEALED_PREFIX}{claim}:token", f"{_SEALED_PREFIX}{claim}:url"


_SEALED_PREFIX = "hosted-link:"

SIGNING_IN = "signing-in"
"""On the stand-in, the bank a session signing an Item in again offers when Plaid named no
institution for it."""


_EARLY = frozenset({"requires_credentials", "institution_not_found", "institution_not_supported"})
"""Where Link can stop before the member has signed in anywhere, so before any Item exists."""


@dataclass(frozen=True, slots=True)
class OwnerChoice:
    key: str
    label: str
    owners: frozenset[MemberId]


@dataclass(frozen=True, slots=True)
class Target:
    ledger_account: str
    account: Account | None
    """The hearth account it already is, or None for a new ledger account."""
    taken: bool = False
    """Another connection already feeds it. Only that: never whose, nor from where."""

    @property
    def is_new(self) -> bool:
        return self.account is None


@dataclass(frozen=True, slots=True)
class ToMap:
    account: AccountView
    institution: str
    targets: tuple[Target, ...]
    """What it may go to: first a new ledger account, unless it is filed already, then the
    member's own accounts of its kind."""
    chosen: Target
    owner_choices: tuple[OwnerChoice, ...]
    """Who may own a new ledger account, or the fixed owners of the account it is filed in."""
    chosen_owners: str
    confirmed: bool
    near: bool
    """Its target is one word away from another target on the page."""
    name: str
    """What the household calls a new ledger account, as `hearth add-account --name` sets it."""
    default_name: str
    """The name a new ledger account is given when the member leaves it empty: what the
    institution and the bank call it, with its last digits when another account here would
    be called the same."""
    problem: Problem | None = None

    @property
    def offers_new(self) -> bool:
        return self.targets[0].is_new

    @property
    def path_problem(self) -> Problem | None:
        return None if self.problem in _NAME_PROBLEMS else self.problem

    @property
    def name_problem(self) -> Problem | None:
        return self.problem if self.problem in _NAME_PROBLEMS else None

    def owners(self) -> frozenset[MemberId] | None:
        """Who owns what it is going to, or None when the form named nobody it offered."""
        if self.chosen.account is not None:
            return self.chosen.account.owners
        return next((c.owners for c in self.owner_choices if c.key == self.chosen_owners), None)


@dataclass(frozen=True, slots=True)
class MappingView:
    rows: tuple[ToMap, ...]
    near: tuple[tuple[str, str], ...]
    existing: frozenset[str] = frozenset()
    """The ledger accounts the page offers that the books already have."""

    @property
    def near_are_new(self) -> bool:
        """Whether every name a word apart is a new account, none of them already real."""
        return not any(name in self.existing for pair in self.near for name in pair)

    @property
    def confirmed(self) -> int:
        return sum(1 for row in self.rows if row.confirmed)


@dataclass(frozen=True, slots=True)
class ImportItem:
    item: ItemView
    runs: tuple[Run, ...]

    @property
    def total(self) -> int:
        return sum(a.coverage.held.transactions for a in self.item.accounts)


@dataclass(frozen=True, slots=True)
class ImportView:
    items: tuple[ImportItem, ...]
    started_at: datetime | None
    unmapped: int
    inherited: int = 0
    """Accounts that feed an account the household's own ledger holds, which keeps their
    transactions (``hearth.plaid.booking``)."""
    unbalanced: int = 0
    """Accounts feeding an account whose balance hearth does not know (``books.unanchored``):
    each one's own page says why."""

    @property
    def total(self) -> int:
        return sum(item.total for item in self.items)

    @property
    def running(self) -> bool:
        return any(r.outcome is Outcome.RUNNING for i in self.items for r in i.runs[:1])

    @property
    def history_complete(self) -> bool:
        return all(i.item.history_complete for i in self.items)

    @property
    def following(self) -> bool:
        """Whether hearth is still syncing, or will ask again, for any of these connections."""
        return any(i.item.following for i in self.items)

    @property
    def next_check_at(self) -> datetime | None:
        """When hearth next asks for history still arriving, if it is still asking."""
        return min((i.item.next_check_at for i in self.items if i.item.next_check_at), default=None)

    @property
    def alike(self) -> set[tuple[str, str]]:
        """The (bank, kind) labels more than one account here would share, such as a bank's
        several cards, which are told apart by their last digits."""
        return _twice((i.item.short_name, a.kind) for i in self.items for a in i.item.accounts)


@dataclass(frozen=True, slots=True)
class Mapping:
    """One row of the mapping form, as submitted."""

    account_id: str
    target: str
    """An account the row offered, by its ledger name, or `NEW` for the one named in `path`."""
    owners: str
    confirm: bool
    path: str = ""
    name: str = ""


class Connector:
    """The viewer's connections, as the access policy lets them see and use them."""

    def __init__(
        self,
        policy: Policy,
        *,
        household: Sequence[Member],
        accounts: Sequence[Account],
        ledger_accounts: Collection[str],
        conn: sqlite3.Connection,
        database: Path,
        feed_path: Path,
        data_dir: Path,
        setup: PlaidSetup,
        clock: Clock,
        runner: Runner,
        inherited: Collection[str] = (),
        unbalanced: Collection[str] = (),
        carried: Collection[str] = (),
        carried_rows: dict[str, frozenset[str]] | None = None,
        moved_into: Collection[str] = (),
    ) -> None:
        self._policy = policy
        self._viewer = policy.viewer
        self._members = list(household)
        self._accounts = list(accounts)
        self._ledger_accounts = frozenset(ledger_accounts)
        self._inherited = frozenset(inherited)
        self._unbalanced = frozenset(unbalanced)
        self._carried = frozenset(carried)
        """Accounts of the imported base hearth carries on (``hearth.carrying``)."""
        self._carried_rows = {a: frozenset(ids) for a, ids in (carried_rows or {}).items()}
        """Each carried account's review ids: a ruling on any of them, asked of the rulings
        as they stand when the form is sent, fixes its match (``books.begun``)."""
        self._moved_into = frozenset(moved_into)
        """Accounts a reviewed row is booked onto now, other than its own."""
        self._db = conn
        self._database = database
        self._feed_path = feed_path
        self._data_dir = data_dir
        self._setup = setup
        self._clock = clock
        self._runner = runner
        self._registry = Registry(conn)

    def __repr__(self) -> str:
        return "Connector()"

    # What the viewer sees.

    def overview(self) -> ConnectView:
        # What may be shown never needs a key, so the vault's master keys are not even opened.
        store = CredentialStore(self._db, None)
        own = self._plaid_account(store, sets.personal(self._viewer.id))
        household = self._plaid_account(store, sets.HOUSEHOLD)
        scope = store.scope_for(self._viewer.id)
        using = own if scope == sets.personal(self._viewer.id) else household if scope else None
        with Feed.open(self._feed_path) as feed:
            items = tuple(self._item_view(item, feed) for item in self._items())
        return ConnectView(
            own=own,
            household=household,
            chose_household=store.chose_household(self._viewer.id),
            using=using,
            may_manage_household=self._policy.may_manage_household_credentials(),
            environments=self._setup.environments,
            abilities=self._abilities(using),
            items=items,
            days_requested=DAYS_REQUESTED,
            today=self._today(),
            waiting=(row := self._waiting_row()) is not None
            and row.item_id is None
            and self._can_succeed(row),
        )

    def signing_in(self) -> str | None:
        """The member's own Item a Hosted Link session they started from the app is signing in
        again and hearth has not heard the end of, if one is and it can still succeed
        (`_can_succeed`): another ``hearth link`` finishes it."""
        row = self._waiting_row()
        if row is None or row.item_id is None or not self._can_succeed(row):
            return None
        return row.item_id

    def item(self, item_id: str) -> ItemView:
        found = self._own_item(item_id)
        with Feed.open(self._feed_path) as feed:
            return self._item_view(found, feed)

    def mapping(self, drafts: Sequence[Mapping] = ()) -> MappingView:
        """The mapping form, as hearth proposes it or, given `drafts`, as the member sent it.

        A drafted row whose target the row did not offer keeps what hearth proposed: `confirm`
        refuses such a form before it is drafted.
        """
        with Feed.open(self._feed_path) as feed:
            items = [(item, self._item_view(item, feed)) for item in self._items()]
        drafted = {draft.account_id: draft for draft in drafts}
        proposals: list[str] = []
        rows: list[ToMap] = []
        for item, view in items:
            # A bank's accounts that would be proposed the same name, such as several cards it
            # calls alike, are each proposed with their last digits from the start.
            alike = _twice(self._proposal(item, account) for account in view.accounts)
            called = _twice(_called(item.institution, account) for account in view.accounts)
            for account in view.accounts:
                row = self._to_map(item, account, proposals, alike, called)
                draft = drafted.get(account.account_id)
                rows.append(self._drafted(row, draft) if draft else row)
        confirmed = [row for row in rows if row.confirmed]
        crowded = {
            row.account.account_id
            for row in confirmed
            for other in confirmed
            if other is not row
            and (
                other.chosen.ledger_account == row.chosen.ledger_account
                or (
                    row.chosen.is_new
                    and other.chosen.is_new
                    and mapping.in_use(row.chosen.ledger_account, [other.chosen.ledger_account])
                )
            )
        }
        rows = [
            replace(row, problem=row.problem or Problem.TWICE)
            if row.account.account_id in crowded
            else row
            for row in rows
        ]
        offered = {t.ledger_account for row in rows for t in row.targets if not t.is_new}
        near = mapping.near_pairs([row.chosen.ledger_account for row in rows], offered)
        flagged = {name for pair in near for name in pair}
        return MappingView(
            rows=tuple(replace(row, near=row.chosen.ledger_account in flagged) for row in rows),
            near=tuple(near),
            existing=frozenset(offered),
        )

    def import_view(self) -> ImportView:
        with Feed.open(self._feed_path) as feed:
            found = [
                ImportItem(
                    self._item_view(item, feed), tuple(feed.runs(item.item_id, now=self._clock()))
                )
                for item in self._items()
            ]
        starts = [run.started_at for i in found for run in i.runs]
        return ImportView(
            items=tuple(found),
            started_at=min(starts, default=None),
            unmapped=sum(1 for i in found for a in i.item.accounts if not a.feeds),
            inherited=sum(1 for i in found for a in i.item.accounts if a.feeds in self._inherited),
            unbalanced=sum(
                1 for i in found for a in i.item.accounts if a.feeds in self._unbalanced
            ),
        )

    # What the viewer does.

    def save_credentials(
        self,
        *,
        household: bool,
        client_id: Secret | None,
        secret: Secret | None,
        environment: str,
        item_limit: str,
        used_elsewhere: str,
    ) -> None:
        if household and not self._policy.may_manage_household_credentials():
            raise Concealed
        if client_id is None or secret is None:
            raise Refused(Refusal.CREDENTIALS_INCOMPLETE)
        # In shape only: whether Plaid knows them is learned at the first call it is asked,
        # which needs that call approved; saving them asks Plaid nothing.
        if not (_KEY.fullmatch(client_id.reveal()) and _KEY.fullmatch(secret.reveal())):
            raise Refused(Refusal.KEYS_MALFORMED)
        try:
            chosen = Environment(environment)
            limit, used = int(item_limit), int(used_elsewhere)
        except ValueError:
            raise Refused(Refusal.NOT_UNDERSTOOD) from None
        if chosen not in self._setup.environments or not 1 <= limit <= 1000 or not used >= 0:
            raise Refused(Refusal.NOT_UNDERSTOOD)
        try:
            self._store().save(
                sets.HOUSEHOLD if household else sets.personal(self._viewer.id),
                owner=None if household else self._viewer.id,
                registered_by=self._viewer.id,
                client_id=client_id,
                secret=secret,
                environment=chosen,
                item_limit=limit,
                used_elsewhere=used,
                now=self._clock(),
            )
        except sets.CredentialsInUseError:
            raise Refused(Refusal.CREDENTIALS_IN_USE) from None

    def remove_credentials(self, *, household: bool) -> None:
        if household and not self._policy.may_manage_household_credentials():
            raise Concealed
        scope = sets.HOUSEHOLD if household else sets.personal(self._viewer.id)
        try:
            self._store().remove(scope)
        except sets.CredentialsInUseError:
            raise Refused(Refusal.CREDENTIALS_IN_USE) from None

    def choose_household(self, chosen: bool) -> None:
        if not self._policy.may_use_credentials(None):
            raise Concealed
        self._store().choose_household(self._viewer.id, chosen=chosen, now=self._clock())

    def start_link(self, *, served_at: str) -> LinkStart:
        """Everything is checked before Plaid is asked for anything: approval, which Plaid
        account, and that it has a connection left. When Link can bring the member back from a
        bank that signs in on its own page, it opens only at the address it brings them back
        to, so `served_at`, the address of the page asking, must be that one."""
        store = self._store()
        scope = self._usable_scope(store)
        capacity = store.capacity(scope)
        if capacity is None or capacity.remaining < 1:
            raise Refused(Refusal.NO_SLOT)
        credentials = store.credentials(scope)
        if not self._setup.allows(credentials.environment, Operation.LINK, Operation.READ):
            raise Refused(Refusal.NOT_APPROVED)
        self._check_return(credentials.environment, served_at)
        client = self._setup.client(credentials)
        token = self._plaid(
            lambda: client.create_link_token(
                user=self._client_user(),
                days_requested=DAYS_REQUESTED,
                redirect_uri=self._setup.link_return(credentials.environment),
            )
        )
        return LinkStart(
            token.token, credentials.environment, None, self._stand_in(token.token), token.expires
        )

    def finish_link(
        self,
        public_token: Secret,
        institution_hint: str,
        *,
        first_sync: bool = True,
        through: str | None = None,
        hosted_claim: str | None = None,
    ) -> str:
        """Exchange what Link returned, record the new Item, and start its first sync.

        Without `first_sync`, the Item is recorded and nothing more: ``hearth link``, which is
        approved to link and never syncs, leaves it to the serving bridge, which sees it through
        ``books.standing`` and syncs it through its own `Refresher`, when it is approved to read.
        `through` names the Plaid account the Link token was made with, when that may no longer
        be the one the member's next connection would use, as for a session resumed later.
        `hosted_claim` names the Hosted Link session it came from, recorded with the Item in one
        transaction (`_settled`)."""
        store = self._store()
        scope = self._usable_scope(store) if through is None else self._own_scope(store, through)
        credentials = store.credentials(scope)
        if not self._setup.allows(credentials.environment, Operation.LINK, Operation.READ):
            raise Refused(Refusal.NOT_APPROVED)
        client = self._setup.client(credentials)
        exchanged = self._plaid(lambda: client.exchange(public_token))
        # The Item exists at Plaid from here on, holding a slot: keep its token and record it
        # before Plaid is asked anything else, so whatever fails next, it is counted, listed,
        # and can still be synced or removed rather than leaked.
        self._vault().put(self._viewer.id, exchanged.item_id, exchanged.access_token)
        item = self._registry.add(
            exchanged.item_id,
            member=self._viewer.id,
            credentials=scope,
            institution=Institution(None, None),
            fallback_name=_institution_name(institution_hint),
            days_requested=DAYS_REQUESTED,
            now=self._clock(),
            hosted_claim=hosted_claim,
        )
        named = item.institution
        with contextlib.suppress(Refused):
            institution = self._plaid(lambda: client.institution(exchanged.access_token))
            self._registry.name_institution(item.item_id, institution)
            named = institution.name or named
        _log.info(
            "member %s connected %s as item %s", self._viewer.id, runlog.name(named), item.item_id
        )
        if first_sync:
            self._sync_later(item.item_id)
        return item.item_id

    def start_hosted(
        self,
        *,
        item_id: str | None = None,
        wait: Callable[[float], bool] = lambda _seconds: False,
    ) -> HostedStart | None:
        """A Hosted Link session for a new connection, or, given `item_id`, to sign that Item
        of the member's own in again (update mode), opened in the member's own browser.

        Every check `start_link` makes is made first, before Plaid is asked anything: which
        Plaid account (`NO_PLAID_ACCOUNT` while the member has none), that it has a connection
        left (`NO_SLOT`), and that linking is approved. Signing in again uses no connection, and
        goes through the Plaid account the Item was made with, as `start_reconnect` does; an Item
        that is not the member's own, removed or unknown, is `Concealed`, as missing. The
        member's claim lock is held (`claim_lock`) and their one `hosted_links` row claimed
        before Plaid is asked for a session, and the Link token and the address are sealed in the
        vault before the address is handed out, so a session whose end nobody heard can still be
        finished (`follow_hosted`).

        While a session the member started before waits, it is that one, `resumed`, and Plaid is
        asked nothing here: never a second session, and so never a second connection spent,
        while the first may hold one already. A session waiting of the other kind, or signing in
        another Item, is never resumed as this one: it is `BUSY` while it can still succeed, and
        forgotten once it cannot. While another process holds the claim lock, it is waited for
        however long Plaid takes, `wait` saying whether to carry on (None once it says not); a
        claim nobody holds the lock of is one whose process died, and is taken over at once."""
        item = None if item_id is None else self._own_item(item_id)
        if item is not None and item.state is not ItemState.LOGIN_REQUIRED:
            # Only once it is known to be the member's own, so nothing else is told by it.
            raise Refused(Refusal.NOT_NEEDED)
        while True:
            row = self._hosted_row()
            if row is not None and row.expires is not None:
                if row.item_id != item_id:
                    if self._can_succeed(row):
                        raise Refused(Refusal.BUSY)
                    self._abandon(row.claim)
                    continue
                resumed = self._waiting(row)
                if resumed is not None:
                    return resumed
                continue
            with self._claiming() as held:
                if held:
                    row = self._hosted_row()
                    self._sweep_seals(None if row is None else row.claim)
                    if row is None or row.expires is None:
                        if row is not None:
                            # Claimed and never sealed by a process that has gone: its lock
                            # went with it.
                            self._abandon(row.claim)
                        opened = self._open_hosted(item)
                        if opened is not None:
                            return opened
                    continue
            if not wait(CLAIM_POLL_SECONDS):
                return None

    def _can_succeed(self, row: _Row) -> bool:
        """Whether the sealed session of `row` may yet end in a bank connected or signed in:
        before its address and a public token's life have passed, while its Plaid account is
        still the member's, and, signing an Item in again, while that Item is still theirs and
        still wants a sign-in. Asked of what may be shown, so no key is ever opened for it."""
        assert row.expires is not None  # noqa: S101 - only a sealed row is asked
        if self._clock() >= row.expires + PUBLIC_TOKEN_LIFE:
            return False
        found = CredentialStore(self._db, None).get(row.scope)
        if found is None or not self._policy.may_use_credentials(found.owner):
            return False
        if row.item_id is None:
            return True
        item = self._registry.item(row.item_id)
        return (
            item is not None
            and item.state is ItemState.LOGIN_REQUIRED
            and self._policy.may_use_connection(item.member)
        )

    @contextlib.contextmanager
    def _claiming(self) -> Iterator[bool]:
        """Hold the member's claim lock while the block runs, if no other process holds it;
        whether it is held."""
        path = claim_lock(self._data_dir, self._viewer.id)
        try:
            path.parent.mkdir(mode=0o700, exist_ok=True)
            folder = path.parent.lstat()
            if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != os.getuid():
                raise NotADirectoryError(errno.ENOTDIR, "not a folder of this user's")
            # Never through a link planted at its path, and never left open in a child.
            descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                os.close(descriptor)
                raise IsADirectoryError(errno.EISDIR, "not a plain file")
        except OSError as error:
            # By its error's name alone: the path names the member's folder.
            _log.warning(
                "member %s: the Hosted Link claim lock cannot be used: %s",
                self._viewer.id,
                errno.errorcode.get(error.errno or 0, "unknown"),
            )
            raise Refused(Refusal.CLAIM_LOCK) from None
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held = False
            else:
                held = True
            yield held
        finally:
            os.close(descriptor)

    def _open_hosted(self, item: Item | None) -> HostedStart | None:
        """Claim the member's row, holding the claim lock, then ask Plaid for a session and seal
        it, for a new connection or to sign `item` in again; None when the row turned out not to
        be this claim's, so nothing of it is handed out and the caller looks again."""
        store = self._store()
        if item is None:
            scope = self._usable_scope(store)
            capacity = store.capacity(scope)
            if capacity is None or capacity.remaining < 1:
                raise Refused(Refusal.NO_SLOT)
        else:
            # Asked again, holding the lock: it may have been removed, or signed in another way,
            # while this waited.
            item = self._own_item(item.item_id)
            if item.state is not ItemState.LOGIN_REQUIRED:
                raise Refused(Refusal.NOT_NEEDED)
            scope = self._own_scope(store, item.credentials)
        credentials = store.credentials(scope)
        if credentials.environment not in self._setup.environments or not self._setup.allows(
            credentials.environment, Operation.LINK, Operation.READ
        ):
            # The stand-in's environment is reached only where the stand-in runs.
            raise Refused(Refusal.NOT_APPROVED)
        claim = secrets.token_hex(16)
        now = self._clock()
        try:
            self._db.execute(
                "INSERT INTO hosted_links (member_id, claim, credentials, started_at, item_id)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    self._viewer.id,
                    claim,
                    scope,
                    now.isoformat(),
                    None if item is None else item.item_id,
                ),
            )
        except sqlite3.IntegrityError:
            return None
        token_name, url_name = _sealed(claim)
        try:
            client = self._setup.client(credentials)
            # The Item's access token goes from the vault to Plaid and nowhere else.
            access = None if item is None else self._vault().get(self._viewer.id, item.item_id)
            hosted = self._plaid(
                lambda: client.create_hosted_link(
                    user=self._client_user(), days_requested=DAYS_REQUESTED, access_token=access
                )
            )
            expires = hosted.expires or now + timedelta(minutes=30)
            vault = self._vault()
            vault.put(self._viewer.id, token_name, hosted.token)
            vault.put(self._viewer.id, url_name, hosted.url)
            sealed = self._db.execute(
                "UPDATE hosted_links SET expires_at = ? WHERE member_id = ? AND claim = ?",
                (expires.isoformat(), self._viewer.id, claim),
            )
        except BaseException:
            self._abandon(claim)
            raise
        if sealed.rowcount != 1:
            # The row is no longer this claim's: its session is never handed out, and the
            # caller follows whichever session the row now holds.
            self._abandon(claim)
            _log.warning("member %s lost a Hosted Link claim before sealing it", self._viewer.id)
            return None
        if item is None:
            _log.info("member %s opened Hosted Link for a new connection", self._viewer.id)
        else:
            _log.info(
                "member %s opened Hosted Link to sign item %s in again",
                self._viewer.id,
                item.item_id,
            )
        return HostedStart(
            hosted.token,
            hosted.url,
            credentials.environment,
            expires,
            resumed=False,
            stand_in=self._hosted_stand_in(credentials.environment, item),
            scope=scope,
            started=now,
            claim=claim,
            item_id=None if item is None else item.item_id,
        )

    def follow_hosted(
        self,
        start: HostedStart,
        *,
        wait: Callable[[float], bool],
        unfinished: Callable[[], None] = lambda: None,
    ) -> Followed:
        """Ask Plaid how the session stands (``/link/token/get``) every `HOSTED_POLL_SECONDS`,
        until it ends or its address expires, and take in every bank it connected through
        `finish_link`, recording each Item without syncing it.

        `wait` waits so many seconds and says whether to carry on: false when whoever asked has
        gone, which ends this `STOPPED` with the session still sealed. `unfinished` is told the
        first time Plaid says the session has not ended. A session is forgotten no later than
        the moment it can no longer succeed: when it ended, when its address expired unfinished,
        when what it connected can never be exchanged, and, whatever else, once its address
        and the public tokens made by then have expired (`PUBLIC_TOKEN_LIFE`). Until then one
        Plaid could not be asked about, or whose exchange failed for a while, stays sealed to
        be asked again. Every way it ends says how: a session another process finished
        meanwhile is `CONNECTED` if a bank of it is recorded, else `CLOSED`.

        A session signing an Item in again (`HostedStart.item_id`) exchanges nothing and makes
        no Item: once it finishes holding a public token, or holding no exit at all, the Item is
        working again (`_signed_in_again`), and `CONNECTED` names it; any public token of it is
        dropped unexchanged, as Plaid's update mode needs none exchanged."""
        row = self._hosted_row()
        if row is None or row.claim != start.claim:
            return self._settled(start, Ended.CLOSED)
        if self._clock() >= start.expires + PUBLIC_TOKEN_LIFE:
            self._forget_hosted(start)
            return self._settled(start, Ended.EXPIRED)
        try:
            credentials = self._store().credentials(start.scope)
        except LookupError:
            # Its Plaid account was forgotten: nothing can ask Plaid about it any more.
            self._forget_hosted(start)
            raise Refused(Refusal.NO_PLAID_ACCOUNT) from None
        if credentials.environment not in self._setup.environments:
            raise Refused(Refusal.NOT_APPROVED)
        client = self._setup.client(credentials)
        told = False
        while True:
            try:
                session = client.link_session(start.link_token)
            except PlaidUnreachableError:
                session = None
            except ApprovalRequired:
                _log.warning("a Plaid call was not sent: this run is not approved for it")
                return Followed(Ended.FAILED)
            except PlaidRejectedError as error:
                if error.error_code == "INVALID_LINK_TOKEN":
                    self._forget_hosted(start)
                    return self._settled(start, Ended.EXPIRED)
                return self._ended(Ended.FAILED, error.error_code, error.request_id)
            except PlaidError:
                return self._ended(Ended.FAILED)
            if session is not None and start.item_id is not None and session.added:
                return self._signed_in_again(start, start.item_id, session)
            if (
                session is not None
                and start.item_id is not None
                and session.finished
                and not session.exited
            ):
                return self._settle_unsaid(start, start.item_id, session, client)
            if session is not None and session.added and start.item_id is None:
                return self._take_in(start, session)
            if session is not None and session.finished:
                self._forget_hosted(start)
                return self._exited(session)
            if self._clock() >= (session.expires if session and session.expires else start.expires):
                self._forget_hosted(start)
                return self._settled(start, Ended.EXPIRED)
            if session is not None and not told:
                told = True
                unfinished()
            if not wait(HOSTED_POLL_SECONDS):
                return self._ended(Ended.STOPPED)

    def choose_stand_in(self, start: HostedStart, institution_id: str | None) -> bool:
        """On the stand-in alone, what a member does in Hosted Link: sign in at one of the
        invented banks it offers, or, given none, close Link before signing in anywhere. Says
        whether it was done: never for a real Plaid account, nor a bank it does not offer."""
        fake = self._setup.stand_in
        if fake is None or start.environment is not Environment.DEMO:
            return False
        if institution_id is not None and institution_id not in {i for _, i in start.stand_in}:
            return False
        try:
            if institution_id is None:
                # Closed before signing in anywhere: before choosing a bank, or, signing in
                # again, before giving the bank anything.
                fake.hosted_exit(
                    start.link_token.reveal(),
                    status="institution_not_found"
                    if start.item_id is None
                    else "requires_credentials",
                )
            elif start.item_id is None:
                fake.hosted_connect(start.link_token.reveal(), institution_id)
            else:
                fake.hosted_sign_in_again(start.link_token.reveal())
        except KeyError:
            return False
        return True

    def _signed_in_again(self, start: HostedStart, item_id: str, session: LinkSession) -> Followed:
        """The member signed `item_id` in again in the session of `start`: it works from here
        on, recorded with the session's claim, in the one transaction that forgets the session
        and only while the member's row still holds its claim, so a process that follows the
        session after another took its end changes nothing and is told how it ended
        (`_settled`). An Item removed meanwhile is signed in to nothing, told `CLOSED`."""
        signed = self._registry.signed_in_again(
            item_id, at=self._clock(), hosted=(self._viewer.id, start.claim)
        )
        # Its seals alone: its row is gone, or another's, by now.
        self._abandon(start.claim)
        if signed is None:
            return self._settled(start, Ended.CLOSED)
        if not signed:
            return self._ended(Ended.CLOSED, session=session)
        return self._ended(Ended.CONNECTED, item_id=item_id, session=session)

    def _settle_unsaid(
        self, start: HostedStart, item_id: str, session: LinkSession, client: PlaidClient
    ) -> Followed:
        """A session signing `item_id` in again that finished holding neither a public token nor
        Link's exit, which says nothing of how it went: Plaid is asked how the Item itself
        stands (``/item/get``, under `read`), and it is working again only if it carries no
        error. Still wanting a sign-in, it is `CLOSED`, the session forgotten; any other answer,
        or none, is `FAILED` with what Plaid said, changing nothing and keeping the session
        sealed to be asked again while it can succeed."""
        item = self._registry.item(item_id)
        if item is None or not item.active:
            self._forget_hosted(start)
            return self._settled(start, Ended.CLOSED)
        code: str | None
        try:
            details = client.item(self._vault().get(self._viewer.id, item_id))
        except ApprovalRequired:
            _log.warning("a Plaid call was not sent: this run is not approved for it")
            return self._ended(Ended.FAILED, session=session)
        except PlaidRejectedError as error:
            code, request_id = error.error_code, error.request_id
        except PlaidError, VaultError:
            # Plaid out of reach or unreadable, or the Item's token not to be opened now.
            return self._ended(Ended.FAILED, session=session)
        else:
            code, request_id = details.error_code, None
            if code is None:
                return self._signed_in_again(start, item_id, session)
        if code == LOGIN_REQUIRED:
            self._forget_hosted(start)
            return self._ended(Ended.CLOSED, session=session)
        return self._ended(Ended.FAILED, code, request_id, session=session)

    def _take_in(self, start: HostedStart, session: LinkSession) -> Followed:
        """Take in every bank the session connected, each through `finish_link`: the first
        whatever it costs, as its slot was checked when the session opened and its Item exists
        at Plaid regardless, each after it only while a connection is left. A public token
        Plaid will never exchange is passed over; one it failed to for a while keeps the session
        sealed to be tried again, until nothing of it can succeed."""
        taken: list[str] = []
        spent = False
        held: Refused | None = None
        for n, added in enumerate(session.added):
            # Counted, not reserved: another connection through a shared Plaid account may
            # take the last slot between this and the exchange. Plaid holds the real limit.
            if n and not self._slot_left(start.scope):
                _log.warning(
                    "member %s: Hosted Link connected one more bank than is left: %s",
                    self._viewer.id,
                    runlog.code(Refusal.NO_SLOT.name),
                )
                continue
            name = added.institution.name if added.institution else None
            try:
                taken.append(
                    self.finish_link(
                        added.public_token,
                        name or "",
                        first_sync=False,
                        through=start.scope,
                        hosted_claim=start.claim,
                    )
                )
            except Refused as refused:
                if refused.plaid_code in _SPENT:
                    spent = True
                else:
                    held = held or refused
        if held is not None and self._clock() < start.expires + PUBLIC_TOKEN_LIFE:
            # Still sealed: the next ``hearth link`` may exchange it yet.
            if taken:
                return self._ended(Ended.CONNECTED, item_id=taken[0], session=session)
            return self._ended(Ended.FAILED, held.plaid_code, held.plaid_request)
        self._forget_hosted(start)
        if taken:
            return self._ended(Ended.CONNECTED, item_id=taken[0], session=session)
        if spent or held is not None:
            # Already exchanged, by a process that ended before saying so, or never to be.
            return self._settled(start, Ended.EXPIRED)
        return self._settled(start, Ended.CLOSED)

    def _settled(self, start: HostedStart, otherwise: Ended) -> Followed:
        """How a session nothing more can be learned of ended: `CONNECTED` if hearth recorded a
        bank it connected, by its claim (`hosted_link_items`, written with the Item), else
        `otherwise`. An Item Plaid made that hearth never recorded is not counted."""
        found = self._db.execute(
            "SELECT item_id FROM hosted_link_items WHERE claim = ? AND member_id = ?"
            " ORDER BY item_id",
            (start.claim, self._viewer.id),
        ).fetchone()
        if found is not None:
            return self._ended(Ended.CONNECTED, item_id=found[0])
        return self._ended(otherwise)

    def _slot_left(self, scope: str) -> bool:
        capacity = self._store().capacity(scope)
        return capacity is not None and capacity.remaining >= 1

    def _exited(self, session: LinkSession) -> Followed:
        if session.error_code is not None:
            ended = Ended.FAILED
        elif (session.status is None or session.status in _EARLY) and not session.at_bank:
            ended = Ended.CLOSED
        else:
            ended = Ended.LEFT
        return self._ended(ended, session.error_code, session.request_id, session=session)

    def _ended(
        self,
        ended: Ended,
        code: str | None = None,
        request_id: str | None = None,
        *,
        item_id: str | None = None,
        session: LinkSession | None = None,
    ) -> Followed:
        """How a session ended, noted in the runtime log by Plaid's codes and identifiers alone:
        never the Link token, its address or anything Link said in words."""
        _log.info(
            "member %s: Hosted Link %s: error=%s/%s status=%s institution=%s request_id=%s"
            " link_session_id=%s",
            self._viewer.id,
            ended.value,
            session.error_type if session else None,
            runlog.code(code),
            session.status if session else None,
            session.institution.id if session and session.institution else None,
            runlog.identifier(request_id),
            session.link_session_id if session else None,
        )
        return Followed(ended, item_id, runlog.code(code), runlog.identifier(request_id))

    def _hosted_row(self) -> _Row | None:
        """The member's Hosted Link row, if one is."""
        row = self._db.execute(
            "SELECT claim, credentials, started_at, expires_at, item_id FROM hosted_links"
            " WHERE member_id = ?",
            (self._viewer.id,),
        ).fetchone()
        if row is None:
            return None
        expires = None if row[3] is None else datetime.fromisoformat(row[3])
        return _Row(row[0], row[1], datetime.fromisoformat(row[2]), expires, row[4])

    def _waiting_row(self) -> _Row | None:
        """The member's row of a session they left waiting, sealed, if one is."""
        row = self._hosted_row()
        return None if row is None or row.expires is None else row

    def _waiting(self, row: _Row) -> HostedStart | None:
        assert row.expires is not None  # noqa: S101 - only a sealed row waits
        found = self._store().get(row.scope)
        item = None if row.item_id is None else self._registry.item(row.item_id)
        token_name, url_name = _sealed(row.claim)
        vault = self._vault()
        try:
            if found is None or not self._policy.may_use_credentials(found.owner):
                # Its Plaid account is gone or no longer the member's: nothing can finish it.
                raise TokenNotFoundError
            if row.item_id is not None and (
                item is None or not item.active or not self._policy.may_use_connection(item.member)
            ):
                # The Item it signs in again was removed: there is nothing left to sign in.
                raise TokenNotFoundError
            token = vault.get(self._viewer.id, token_name)
            url = vault.get(self._viewer.id, url_name)
        except TokenNotFoundError:
            self._abandon(row.claim)
            return None
        return HostedStart(
            token,
            url,
            found.environment,
            row.expires,
            resumed=True,
            stand_in=self._hosted_stand_in(found.environment, item),
            scope=row.scope,
            started=row.started,
            claim=row.claim,
            item_id=row.item_id,
        )

    def _unclaim(self, claim: str) -> bool:
        """Delete the member's row if it is still `claim`'s; whether it was."""
        gone = self._db.execute(
            "DELETE FROM hosted_links WHERE member_id = ? AND claim = ?",
            (self._viewer.id, claim),
        )
        return gone.rowcount == 1

    def _abandon(self, claim: str) -> None:
        """Forget the session of `claim`, its seals, which are its own alone, and then its row
        if the row is still its own: a process killed between leaves a row naming no seal, which
        the next to find it forgets, never seals no row names."""
        vault = self._vault()
        for name in _sealed(claim):
            vault.delete(self._viewer.id, name)
        self._unclaim(claim)

    def _sweep_seals(self, kept: str | None) -> None:
        """Take away every Hosted Link seal of the member's but `kept`'s, the claim the row
        names: what a process killed while forgetting a session left. Only while the claim lock
        is held, so no claim is being sealed meanwhile."""
        vault = self._vault()
        keep = set(_sealed(kept)) if kept is not None else set()
        for name in vault.item_ids(self._viewer.id):
            if name.startswith(_SEALED_PREFIX) and name not in keep:
                vault.delete(self._viewer.id, name)

    def _forget_hosted(self, start: HostedStart) -> None:
        """Forget `start`'s session, and only it: a session another process started since is
        left as it is, its seal with it."""
        self._abandon(start.claim)

    def _hosted_stand_in(
        self, environment: Environment, item: Item | None
    ) -> tuple[tuple[str, str], ...]:
        """The invented banks a stand-in's session offers: every one for a new connection, and
        only the Item's own, by its name and institution, for signing it in again."""
        fake = self._setup.stand_in
        if fake is None or environment is not Environment.DEMO:
            return ()
        if item is None:
            return fake.hosted_banks()
        return ((item.institution, item.institution_id or SIGNING_IN),)

    def _own_scope(self, store: CredentialStore, scope: str) -> str:
        """`scope`, a Plaid account the member may connect through, or `NO_PLAID_ACCOUNT`."""
        found = store.get(scope)
        if found is None or not self._policy.may_use_credentials(found.owner):
            raise Refused(Refusal.NO_PLAID_ACCOUNT)
        return scope

    def start_reconnect(self, item_id: str, *, served_at: str) -> LinkStart:
        """Sign an expired connection in again. The Item stays the same, so no slot is used."""
        item = self._own_item(item_id)
        credentials = self._store().credentials(item.credentials)
        if not self._setup.allows(credentials.environment, Operation.LINK, Operation.READ):
            raise Refused(Refusal.NOT_APPROVED)
        self._check_return(credentials.environment, served_at)
        client = self._setup.client(credentials)
        token = self._vault().get(self._viewer.id, item.item_id)
        link = self._plaid(
            lambda: client.create_link_token(
                user=self._client_user(),
                days_requested=item.days_requested,
                access_token=token,
                redirect_uri=self._setup.link_return(credentials.environment),
            )
        )
        stand_in = (
            (("Sign in again", self._setup.stand_in.update_token(link.token)),)
            if self._setup.stand_in is not None and link.token.startswith("link-demo-")
            else ()
        )
        return LinkStart(link.token, credentials.environment, item.item_id, stand_in, link.expires)

    def finish_reconnect(self, item_id: str, public_token: Secret | None) -> None:
        item = self._own_item(item_id)
        credentials = self._store().credentials(item.credentials)
        self._setup.signed_in_again(credentials.environment, public_token)
        self._registry.signed_in_again(item.item_id, at=self._clock())
        self._sync_later(item.item_id)

    def resync(self, item_id: str) -> None:
        item = self._own_item(item_id)
        credentials = self._store().credentials(item.credentials)
        if not self._setup.allows(credentials.environment, Operation.READ):
            raise Refused(Refusal.NOT_APPROVED)
        self._sync_later(item.item_id)

    def remove(self, item_id: str) -> None:
        """End the connection at Plaid, which frees its slot, then forget its token."""
        item = self._own_item(item_id)
        credentials = self._store().credentials(item.credentials)
        if not self._setup.allows(credentials.environment, Operation.REMOVE):
            raise Refused(Refusal.NOT_APPROVED)
        client = self._setup.client(credentials)
        token = self._vault().get(self._viewer.id, item.item_id)
        self._plaid(lambda: client.remove(token))
        self._vault().delete(self._viewer.id, item.item_id)
        self._registry.remove(item.item_id, at=self._clock())

    def offer(self, access_token: Secret) -> Offer:
        """What an Item made outside hearth offers, verified against Plaid through the Plaid
        account the member's next connection would use: its institution, its accounts, and the
        history Plaid has for each. Only reads; nothing is stored, and no slot is used.

        Refused before anything is sent when the token was made in another environment than
        that Plaid account's, or the read is not approved. An Item hearth already holds is
        refused alike whoever holds it, before its accounts or history are asked for."""
        scope = self._usable_scope(self._store())
        credentials = self._store().credentials(scope)
        made_in = next(
            (e for e in TOKEN_ENVIRONMENTS if access_token.reveal().startswith(f"access-{e}-")),
            None,
        )
        if made_in is None:
            raise NotAdopted(Unadoptable.NOT_A_TOKEN)
        if made_in != credentials.environment.value:
            raise NotAdopted(
                Unadoptable.WRONG_ENVIRONMENT, made_in=made_in, using=credentials.environment
            )
        if not self._setup.allows(credentials.environment, Operation.READ):
            raise Refused(Refusal.NOT_APPROVED)
        client = self._setup.client(credentials)
        try:
            details = self._plaid(lambda: client.item(access_token))
        except Refused as refused:
            if refused.plaid_code in {"INVALID_ACCESS_TOKEN", ITEM_NOT_FOUND}:
                raise NotAdopted(Unadoptable.NOT_KNOWN, using=credentials.environment) from None
            raise
        if self._registry.item(details.item_id) is not None:
            raise NotAdopted(Unadoptable.ALREADY_HELD)
        accounts = self._plaid(lambda: client.accounts(access_token))
        looked = self._plaid(lambda: look(client, access_token))
        with Feed.open(self._feed_path) as feed:
            offered = tuple(
                Offered(
                    account,
                    looked.held.get(
                        account.account_id, HeldRows(account.account_id, 0, None, None)
                    ),
                    self._reached(details.institution, account, feed),
                )
                for account in accounts
            )
        mine = [a.reached for a in offered if a.reached is not None and a.reached.yours]
        reached = {r.held.account_id for r in mine if r.held}
        beyond = tuple(
            linked
            for item_id in sorted({r.item_id for r in mine if r.item_id})
            for linked in self._registry.accounts_of(item_id)
            if linked.account_id not in reached
        )
        return Offer(
            item_id=details.item_id,
            institution=details.institution,
            created_at=details.created_at,
            accounts=offered,
            complete=looked.update_status == History.COMPLETE.value,
            investments="investments" in details.products,
            beyond=beyond,
        )

    def adopt(self, access_token: Secret, item_id: str) -> Synced | Skipped:
        """Hold an Item made outside hearth as the member's own connection, as if they had just
        linked it through the Plaid account their next connection would use, and bring it up to
        date. `item_id` is the Item the member was shown by `offer` and chose; everything is
        verified again first. Returns the first sync, or why it did not run.

        No new Item is made, so no slot is used: the one it held outside hearth is counted in
        hearth from now on. A connection hearth already reaches any of its accounts through is
        refused, since every transaction would come twice and hearth's own may reach further.
        Nothing is left written when holding it fails part way."""
        offer = self.offer(access_token)
        if offer.item_id != item_id:
            raise NotAdopted(Unadoptable.NOT_SHOWN)
        if offer.reached:
            raise NotAdopted(Unadoptable.ALREADY_REACHED, offer=offer)
        store = self._store()
        scope = self._usable_scope(store)
        item = self._registry.add(
            offer.item_id,
            member=self._viewer.id,
            credentials=scope,
            institution=offer.institution,
            fallback_name="",
            days_requested=DAYS_REQUESTED,
            now=self._clock(),
        )
        try:
            self._vault().put(self._viewer.id, item.item_id, access_token)
            self._registry.record_accounts(item.item_id, [a.account for a in offer.accounts])
            store.brought_in(scope)
        except BaseException:
            self._vault().delete(self._viewer.id, item.item_id)
            self._registry.forget(item.item_id)
            raise
        # Beside Link's "connected", so the log tells every way an Item came to be held.
        _log.info(
            "member %s adopted %s as item %s, made outside hearth",
            self._viewer.id,
            runlog.name(offer.institution.name or ""),
            item.item_id,
        )
        try:
            synced = _sync(self._db, self._feed_path, self._setup, self._clock, item)
        except SyncBusyError:
            return Skipped(item.item_id, "another sync of it is running; it brings it up to date")
        except VaultError as error:
            return Skipped(item.item_id, str(error))
        self._setup.synced()
        return synced

    def confirm(
        self, submitted: Sequence[Mapping], *, near_seen: Collection[tuple[str, str]] = ()
    ) -> int:
        """Record each mapping the member confirmed. Returns how many were recorded.

        A target must be one the page offered: a new ledger account, named by the member and
        owned by them and the co-owners they chose, or an account the member already owns,
        whose owners stay as they are. A typed name is only ever a new account; one the books
        have, whoever owns it, is refused (``hearth.plaid.mapping``). One ledger account is fed
        by one connection at most, or every transaction would be imported twice.

        Nothing is saved while a confirmed row needs another look, or while what was chosen
        puts two targets a word apart that are not among `near_seen`, the pairs the page the
        member confirmed on named. Either raises `Held` with the form as it was sent.
        """
        rows = {row.account.account_id: row for row in self.mapping().rows}
        for entry in submitted:
            row = rows.get(entry.account_id)
            if row is None:
                raise Concealed
            if entry.confirm and not _understood(row, entry):
                raise Refused(Refusal.NOT_UNDERSTOOD)
        view = self.mapping(submitted)
        sent = {entry.account_id for entry in submitted if entry.confirm}
        chosen = [row for row in view.rows if row.account.account_id in sent]
        seen = {frozenset(pair) for pair in near_seen}
        unseen = {name for pair in view.near if frozenset(pair) not in seen for name in pair}
        # Each row a new warning touches is confirmed again, with the warning in view, whatever
        # else holds the form.
        again = replace(
            view,
            rows=tuple(
                replace(row, confirmed=False)
                if row.confirmed and row.chosen.ledger_account in unseen
                else row
                for row in view.rows
            ),
        )
        if any(row.problem for row in chosen):
            raise Held(Hold.PROBLEMS, again)
        if any(row.chosen.ledger_account in unseen for row in chosen):
            raise Held(Hold.NEAR, again)
        if any(row.chosen.taken for row in chosen):
            raise Refused(Refusal.TARGET_TAKEN)
        by_id = {a.id: a.ledger_account for a in self._accounts}
        base = self._inherited | self._carried
        rulings = RulingStore(self._db)
        amended = rulings.amended_facts()
        for row in chosen:
            linked = self._registry.account(row.account.account_id)
            current = by_id.get(linked.hearth_account or "") if linked is not None else None
            chosen_at = row.chosen.ledger_account
            if chosen_at in base and chosen_at != current and chosen_at in self._moved_into:
                raise Refused(Refusal.MOVED_INTO)
            if chosen_at in base and chosen_at != current and chosen_at in amended:
                raise Refused(Refusal.AMENDED)
            if current is None or current == chosen_at:
                continue
            ids = self._carried_rows.get(current, ())
            if ids and next(iter(rulings.covering(ids)), None) is not None:
                raise Refused(Refusal.CARRIED)
            if current not in base and row.chosen.ledger_account in base:
                raise Refused(Refusal.CARRY_BY_COMMAND)
        owned: list[tuple[ToMap, frozenset[MemberId]]] = []
        for row in chosen:
            owners = row.owners()
            if owners is None or not self._policy.may_feed(owners):
                raise Refused(Refusal.NOT_UNDERSTOOD)
            owned.append((row, owners))
        # A new account comes to be owned the one way any does (``accounts.claim_all``), and
        # every Plaid account is filed with it in the claim's one transaction, so a failure of
        # any row leaves nothing: never an account owned that nothing feeds, which, as owners
        # are never changed, could not be undone. Filing is not audited: an admin reads the
        # whole log, and a line there would tell one who shares nothing with its owners that
        # the account exists (``docs/privacy-boundary.md``). One claimed meanwhile is a
        # target taken.
        new = [(row, owners) for row, owners in owned if row.chosen.account is None]
        now = self._clock()

        def file(claimed: list[hearth_accounts.Account]) -> None:
            made = {
                row.account.account_id: account
                for (row, _), account in zip(new, claimed, strict=True)
            }
            for row, _owners in owned:
                account = row.chosen.account or made[row.account.account_id]
                self._registry.confirm_within(
                    row.account.account_id, account.id, by=self._viewer.id, now=now
                )

        try:
            hearth_accounts.claim_all(
                self._db,
                [
                    hearth_accounts.Claim(
                        row.chosen.ledger_account,
                        _account_name(row.name) or row.default_name,
                        owners,
                    )
                    for row, owners in new
                ],
                now=now,
                audited=False,
                by=self._viewer.id,
                along=file,
            )
        except hearth_accounts.AccountRejectedError as error:
            raise Refused(Refusal.TARGET_TAKEN) from error
        return len(owned)

    def upload_statement(self, account_id: str, filename: str, data: bytes) -> None:
        """Keep a statement file for the import, to fill history a bank did not send."""
        account = self._registry.account(account_id)
        if account is None:
            raise Concealed
        self._own_item(account.item_id)
        if not data or len(data) > STATEMENT_MAX_BYTES:
            raise Refused(Refusal.STATEMENT_UNREADABLE)
        try:
            data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise Refused(Refusal.STATEMENT_UNREADABLE) from None
        folder = self._data_dir / STATEMENTS_DIR / str(self._viewer.id)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        stored = f"{secrets.token_hex(12)}.csv"
        path = folder / stored
        path.touch(mode=0o600, exist_ok=False)
        path.write_bytes(data)
        self._db.execute(
            "INSERT INTO statement_uploads (member_id, account_id, original_name, stored_as,"
            " size_bytes, uploaded_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                self._viewer.id,
                account_id,
                _institution_name(filename) or "statement.csv",
                f"{STATEMENTS_DIR}/{self._viewer.id}/{stored}",
                len(data),
                self._clock().isoformat(),
            ),
        )

    # How.

    def _store(self) -> CredentialStore:
        return CredentialStore(self._db, self._vault())

    def _vault(self) -> TokenVault:
        return TokenVault(self._db, self._setup.keys())

    def _usable_scope(self, store: CredentialStore) -> str:
        scope = store.scope_for(self._viewer.id)
        if scope is None:
            raise Refused(Refusal.NO_PLAID_ACCOUNT)
        owner = store.get(scope)
        if owner is None or not self._policy.may_use_credentials(owner.owner):
            raise Refused(Refusal.NO_PLAID_ACCOUNT)
        return scope

    def _plaid_account(self, store: CredentialStore, scope: str) -> PlaidAccountView | None:
        found = store.get(scope)
        if found is None or not self._policy.may_use_credentials(found.owner):
            return None
        capacity = store.capacity(scope)
        assert capacity is not None  # noqa: S101 - the set was found just above
        return PlaidAccountView(
            scope=scope,
            is_household=found.is_household,
            environment=found.environment,
            registered_by=self._name(found),
            saved_at=found.saved_at,
            capacity=capacity,
        )

    def _name(self, found: CredentialSet) -> str:
        member = next((m for m in self._members if m.id == found.registered_by), None)
        return member.display_name if member else "a former member"

    def _abilities(self, using: PlaidAccountView | None) -> Abilities:
        environment = using.environment if using else Environment.PRODUCTION
        return Abilities(
            link=self._setup.allows(environment, Operation.LINK, Operation.READ),
            sync=self._setup.allows(environment, Operation.READ),
            remove=self._setup.allows(environment, Operation.REMOVE),
        )

    def _check_return(self, environment: Environment, served_at: str) -> None:
        """Refuse to open Link anywhere but at the address it would bring the member back to."""
        uri = self._setup.link_return(environment)
        if uri is not None and address_of(uri) != served_at:
            raise Refused(Refusal.WRONG_ADDRESS)

    def _items(self) -> list[Item]:
        return [
            item
            for item in self._registry.items_of(self._viewer.id)
            if item.active and self._policy.may_use_connection(item.member)
        ]

    def _own_item(self, item_id: str) -> Item:
        item = self._registry.item(item_id)
        if item is None or not item.active or not self._policy.may_use_connection(item.member):
            raise Concealed
        return item

    def _reached(
        self, institution: Institution, account: BankAccount, feed: Feed
    ) -> Reached | None:
        """Whether a connection hearth holds already reaches `account`. Of another member's,
        only that it does: never whose, nor what it holds."""
        if account.mask is None:
            return None
        found = self._registry.reaching(institution.id, account.mask)
        if not found:
            return None
        mine = next(
            (
                linked
                for linked, holder in found
                if holder == self._viewer.id and self._policy.may_use_connection(holder)
            ),
            None,
        )
        if mine is None:
            return Reached(yours=False, item_id=None, held=None)
        return Reached(yours=True, item_id=mine.item_id, held=feed.held(mine.account_id))

    def _item_view(self, item: Item, feed: Feed) -> ItemView:
        requested_from = item.requested_from
        complete = item.history is History.COMPLETE
        uploads = dict(
            self._db.execute(
                "SELECT account_id, count(*) FROM statement_uploads WHERE member_id = ?"
                " GROUP BY account_id",
                (self._viewer.id,),
            ).fetchall()
        )
        ledger = {a.id: a.ledger_account for a in self._accounts}
        accounts = tuple(
            AccountView(
                account_id=a.account_id,
                name=a.name,
                mask=a.mask,
                type=a.type,
                subtype=a.subtype,
                balance=feed.balance(a.account_id),
                coverage=Coverage(a.account_id, requested_from, feed.held(a.account_id), complete),
                feeds=ledger.get(a.hearth_account) if a.hearth_account else None,
                statements=uploads.get(a.account_id, 0),
            )
            for a in self._registry.accounts_of(item.item_id)
        )
        runs = feed.runs(item.item_id, now=self._clock())
        with _following_lock:
            following = item.item_id in _following
        others = [
            i
            for i in self._registry.items_of(item.member)
            if i.active and i.item_id != item.item_id
        ]
        return ItemView(
            item_id=item.item_id,
            institution=item.institution,
            state=item.state,
            linked_at=item.linked_at,
            last_synced_at=item.last_synced_at,
            problem=item.problem,
            history_complete=complete,
            accounts=accounts,
            last_run=runs[0] if runs else None,
            same_bank_as_another=any(
                (i.institution_id or i.institution) == (item.institution_id or item.institution)
                for i in others
            ),
            following=following,
            next_check_at=item.next_check_at if following else None,
        )

    def _to_map(
        self,
        item: Item,
        account: AccountView,
        proposals: list[str],
        alike: Collection[str],
        called: Collection[str],
    ) -> ToMap:
        linked = self._registry.account(account.account_id)
        assert linked is not None  # noqa: S101 - the view was built from this account
        root = "Liabilities" if account.is_credit else "Assets"
        # An account a member named is not offered: what members moved into it would count a
        # second time beside its bank's own rows, until its earlier answers can be checked
        # against them when it is connected.
        mine = [
            a
            for a in self._accounts
            if self._policy.may_feed(a.owners)
            and a.ledger_account.split(":")[0] == root
            and a.named is None
        ]
        current = next((a for a in self._accounts if a.id == linked.hearth_account), None)
        existing = [
            Target(
                a.ledger_account,
                a,
                taken=any(
                    fed.account_id != linked.account_id for fed in self._registry.feeding(a.id)
                ),
            )
            for a in mine
        ]
        if linked.confirmed_at is not None and any(t.account == current for t in existing):
            # Already filed: the choices are the accounts that exist, starting with its own.
            targets = sorted(existing, key=lambda t: t.account != current)
        else:
            taken = {
                *(a.ledger_account for a in self._accounts if self._policy.may_feed(a.owners)),
                *proposals,
            }
            proposal = self._proposal(item, account)
            if proposal in alike and account.mask:
                proposal += mapping.component(account.mask)
            fresh = mapping.unused(proposal, taken, account.mask)
            proposals.append(fresh)
            targets = [Target(fresh, None), *existing]
        # Connected again after it was removed: where it went before, if that is still one of
        # the member's own accounts and nothing else feeds it, so its history stays in one.
        before = (
            next(
                (
                    t
                    for fed in self._registry.fed_before(linked.account_id)
                    for t in existing
                    if t.account is not None and t.account.id == fed.hearth_account and not t.taken
                ),
                None,
            )
            if targets[0].is_new
            else None
        )
        chosen = before or targets[0]
        choices = self._owner_choices(targets[0])
        name = _called(item.institution, account)
        if name in called and account.mask:
            name += f" {account.mask}"
        return ToMap(
            account=account,
            institution=item.institution,
            targets=tuple(targets),
            chosen=chosen,
            owner_choices=choices,
            chosen_owners=choices[0].key,
            confirmed=linked.confirmed_at is not None,
            near=False,
            name=name,
            default_name=name,
        )

    def _proposal(self, item: Item, account: AccountView) -> str:
        return mapping.proposed(
            credit=account.is_credit,
            member=self._viewer.display_name,
            institution=item.institution,
            name=account.name,
            subtype=account.subtype,
        )

    def _drafted(self, row: ToMap, draft: Mapping) -> ToMap:
        """`row` as the member sent it, with what is wrong with it if they confirmed it."""
        if draft.target == NEW and row.offers_new:
            path = draft.path.strip()
            new = Target(path, None)
            problem = mapping.check_new(
                path,
                credit=row.account.is_credit,
                existing={*self._ledger_accounts, *(a.ledger_account for a in self._accounts)},
                told={a.ledger_account for a in self._accounts if self._viewer.id in a.owners},
            )
            drafted = replace(
                row,
                targets=(new, *row.targets[1:]),
                chosen=new,
                chosen_owners=draft.owners
                if any(c.key == draft.owners for c in row.owner_choices)
                else row.chosen_owners,
                name=draft.name,
                problem=problem,
            )
            if drafted.problem is None and len(_account_name(draft.name)) > MAX_ACCOUNT_NAME:
                drafted = replace(drafted, problem=Problem.NAME_TOO_LONG)
        else:
            target = next(
                (t for t in row.targets if not t.is_new and t.ledger_account == draft.target),
                row.chosen,
            )
            typed = _account_name(draft.name)
            drafted = replace(
                row,
                chosen=target,
                name=draft.name or row.name,
                problem=Problem.NAME_NOT_NEW
                if draft.confirm and typed and typed != row.default_name
                else None,
            )
        return replace(drafted, confirmed=draft.confirm)

    def _owner_choices(self, target: Target) -> tuple[OwnerChoice, ...]:
        """Who owns the target: fixed for an account that exists, any set including the
        member for a new one."""
        if target.account is not None:
            return (self._choice(target.account.owners),)
        others = [m for m in self._members if m.id != self._viewer.id]
        combos = [
            frozenset({self._viewer.id, *(m.id for m in group)})
            for size in range(len(others) + 1)
            for group in itertools.combinations(others, size)
        ]
        return tuple(self._choice(owners) for owners in combos)

    def _choice(self, owners: frozenset[MemberId]) -> OwnerChoice:
        others = [
            m.display_name for m in self._members if m.id in owners and m.id != self._viewer.id
        ]
        if not others:
            label = f"Just {self._viewer.display_name}" if self._viewer.id in owners else "Others"
        elif len(others) == 1:
            label = f"Joint with {others[0]}"
        else:
            label = f"Joint with {', '.join(others[:-1])} and {others[-1]}"
        return OwnerChoice(",".join(str(o) for o in sorted(owners)), label, owners)

    def _stand_in(self, link_token: str) -> tuple[tuple[str, str], ...]:
        fake = self._setup.stand_in
        if fake is None or not link_token.startswith("link-demo-"):
            return ()
        return tuple(
            (institution.name, fake.public_token(link_token, institution.id))
            for institution in fake.institutions.values()
        )

    def _client_user(self) -> str:
        """Plaid's name for the member: stable, and nothing that identifies them."""
        return f"hearth-member-{self._viewer.id}"

    def _sync_later(self, item_id: str) -> None:
        """Sync the Item in the background, then keep asking while its history arrives
        (``hearth.plaid.sync`` says why hearth asks rather than being told). An Item already
        followed is left to its follower, which keeps its own waits."""
        with _following_lock:
            if item_id in _following:
                return
            _following.add(item_id)
        database, feed_path, setup, clock = (
            self._database,
            self._feed_path,
            self._setup,
            self._clock,
        )

        def work() -> None:
            conn = db.connect(database)
            try:
                _follow(conn, feed_path, setup, clock, item_id)
            except Exception:
                _log.exception("a background sync stopped")
            finally:
                conn.close()
                _stop_following(item_id)

        try:
            self._runner(work)
        except BaseException:
            _stop_following(item_id)
            raise

    def _plaid[T](self, call: Callable[[], T]) -> T:
        """Make a Plaid call, turning its failure into a `Refused` raised outside the handler,
        so nothing of the call's own frames travels with it."""
        code: str | None = None
        request_id: str | None = None
        try:
            return call()
        except ApprovalRequired:
            reason = Refusal.NOT_APPROVED
            _log.warning("a Plaid call was not sent: this run is not approved for it")
        except PlaidError as error:
            # The client has logged the call, its error code and Plaid's request id.
            reason = Refusal.PLAID_FAILED
            if isinstance(error, PlaidRejectedError):
                code, request_id = error.error_code, error.request_id
        raise Refused(reason, code, request_id)

    def _today(self) -> date:
        return self._clock().astimezone().date()


def _sync(
    conn: sqlite3.Connection, feed_path: Path, setup: PlaidSetup, clock: Clock, item: Item
) -> Synced:
    store = CredentialStore(conn, TokenVault(conn, setup.keys()))
    credentials = store.credentials(item.credentials)
    vault = TokenVault(conn, setup.keys())
    with Feed.open(feed_path) as feed:
        return sync_item(
            item,
            client=setup.client(credentials),
            access_token=vault.get(item.member, item.item_id),
            registry=Registry(conn),
            feed=feed,
            clock=clock,
        )


def _stop_following(item_id: str) -> None:
    with _following_lock:
        _following.discard(item_id)


def _follow(
    conn: sqlite3.Connection, feed_path: Path, setup: PlaidSetup, clock: Clock, item_id: str
) -> None:
    """Sync a working Item, and again after each of `check_waits` while Plaid has not sent all
    its history, telling `setup.synced` after each sync. Each sync is a read like any other,
    refused unless approved.

    After its first sync, an Item reaching a brokerage account is asked for its holdings too,
    when reading holdings is approved, so what the account holds is in the figures that sync
    brings rather than waiting for the morning's ask (``hearth.plaid.holdings``)."""
    registry = Registry(conn)
    waits = check_waits()
    asked = False
    while True:
        item = registry.item(item_id)
        if item is None or item.state is not ItemState.WORKING:
            return
        registry.next_check(item_id, None)
        with contextlib.suppress(SyncBusyError):
            _sync(conn, feed_path, setup, clock, item)
        if not asked:
            asked = True
            price_holdings(conn, feed_path, setup, clock, only={item_id})
        setup.synced()
        item = registry.item(item_id)
        if item is None or item.state is not ItemState.WORKING:
            return
        if item.history is History.COMPLETE:
            return
        wait = next(waits, None)
        if wait is None:
            _log.info("history is still arriving; the daily sync will collect the rest")
            return
        registry.next_check(item_id, clock() + wait)
        setup.wait(wait.total_seconds())


def sync_all(
    conn: sqlite3.Connection, feed_path: Path, setup: PlaidSetup, clock: Clock
) -> list[Synced | Skipped | Failed]:
    """Sync every working connection in the household, for the daily run and the command line.

    A connection already being followed for its history, here or in a `hearth serve` waiting
    to ask again, is left to its follower; one another sync is running is left to that sync.
    One connection that cannot be synced, say because its key is missing, stops only itself, and
    is said to have failed.
    A connection is not asked unless reading is approved for its environment in this run, so a
    run that approved only reading holdings sends nothing here and records no sync.
    """
    store = CredentialStore(conn, TokenVault(conn, setup.keys()))
    done: list[Synced | Skipped | Failed] = []
    for item in Registry(conn).all_items():
        if item.state is not ItemState.WORKING:
            continue
        saved = store.get(item.credentials)
        if saved is not None and not setup.allows(saved.environment, Operation.READ):
            continue
        with _following_lock:
            followed = item.item_id in _following
        if followed or (
            item.next_check_at is not None
            and item.next_check_at > clock()
            and is_alive(item.next_check_by)
        ):
            done.append(Skipped(item.item_id, "history is being followed"))
            continue
        try:
            done.append(_sync(conn, feed_path, setup, clock, item))
        except SyncBusyError:
            done.append(Skipped(item.item_id, "another sync is running"))
        except VaultError, LookupError:
            _log.exception("could not open a connection's access token or its Plaid keys")
            done.append(Failed(item.item_id, Trouble.KEYS))
        except Exception:
            _log.exception("could not sync a connection")
            done.append(Failed(item.item_id))
    return done


def _understood(row: ToMap, entry: Mapping) -> bool:
    """Whether a confirmed row names something its row offered: a new ledger account with an
    owner choice the row offered, or one of the accounts listed for it."""
    if entry.target == NEW:
        return row.offers_new and any(c.key == entry.owners for c in row.owner_choices)
    return any(not t.is_new and t.ledger_account == entry.target for t in row.targets)


_NAME_PROBLEMS = frozenset({Problem.NAME_TOO_LONG, Problem.NAME_NOT_NEW})
"""What is wrong with the name a row was given, rather than with where it goes."""


def _twice[T](names: Iterable[T]) -> set[T]:
    """The names that come more than once."""
    return {name for name, count in Counter(names).items() if count > 1}


def _called(institution: str, account: AccountView) -> str:
    """What the institution and the bank call an account, together."""
    return f"{institution} {account.name}"


def _account_name(text: str) -> str:
    """What a member typed to call an account: printable and trimmed."""
    return "".join(ch for ch in text if ch.isprintable()).strip()


def address_of(url: str) -> str:
    """A URL's scheme, host and port: what a browser keeps a session and a tab's storage under."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _institution_name(text: str) -> str:
    """A name a page may show: printable, trimmed, and not too long."""
    cleaned = "".join(ch for ch in text if ch.isprintable()).strip()
    return cleaned[:MAX_INSTITUTION_NAME]
