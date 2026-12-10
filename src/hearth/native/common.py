"""What the doorway's screens and actions share: how what the app sends is read, how money,
days and moments are written back, and what an action is told.

What the app sends is read strictly: a key a request does not take, a value of another kind,
or one out of range is `Malformed`, never guessed at, and answered as missing.
"""

import re
import sqlite3
from collections.abc import Callable, Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum

from hearth import amounts
from hearth.books import CURRENCY
from hearth.clock import Clock
from hearth.config import Settings
from hearth.connections import Connections
from hearth.disclosure import Disclosure
from hearth.native.importer import Importer
from hearth.plaid.setup import PlaidSetup
from hearth.refresh import Syncing
from hearth.review.rulings import RulingStore
from hearth.told import Numbered as Numbered
from hearth.told import Viewer as Viewer
from hearth.told import is_token, resolve_name, told_name
from hearth.told import matches as matches
from hearth.told import resolve as resolve
from hearth.told import told as told

BANK = "bank"
"""The kind of name one of the viewer's own connections is told as (`bank`)."""


def bank(item_id: str, viewer: Viewer) -> str:
    """The token `viewer` is told for their own connection of Plaid Item `item_id`, which the
    app is never told: the same while the connection is theirs, and different for anyone else
    (``told.told_name``)."""
    return told_name(BANK, item_id, viewer)


def bank_of(token: object, item_ids: Iterable[str], viewer: Viewer) -> str | None:
    """The one of `item_ids`, the viewer's own connections, that `token` tells `viewer`, or
    None: a forged token, another member's, one of a removed connection, or anything that is no
    token at all names nothing, alike."""
    if not is_token(token):
        return None
    assert isinstance(token, str)  # noqa: S101 - `is_token` holds only a string
    return resolve_name(token, BANK, item_ids, viewer)


type Answer = dict[str, object]
type Given = Mapping[str, object]
"""What an ask or an action was given: the ``with`` of its request, as the wire carried it."""

MISSING: Mapping[str, object] = {"state": "missing"}

LONGEST_TEXT = 200
LONGEST_ID = 64
LONGEST_PATH = 1024
"""The longest path to a file the app may name: longer than any the Mac's own panels give."""
MOST_ROWS = 5000
"""The most rows one decision may name: more than any first import's largest group."""


class Malformed(Exception):  # noqa: N818 - it names an outcome, not a fault
    """What a request was given is not something it takes. Answered as missing."""


@dataclass(frozen=True, slots=True)
class Around:
    """What a screen is written from beside the viewer's view: the connections hearth holds,
    every member's, which only disclosure narrows to the viewer's, where this engine's syncs
    stand, the rulings the viewer's review desk is built over, the household's settings, which
    say where its ledger is kept, and where this engine's imports of a ledger stand."""

    connections: Connections
    syncing: Syncing
    rulings: RulingStore
    clock: Clock
    settings: Settings
    importer: Importer | None
    viewer: str
    """The username of the member signed in."""
    conn: sqlite3.Connection
    """The household's database, as the viewer's view was loaded from it."""
    teller: Viewer
    """Who every number of a household-wide sequence is told to (``hearth.told``)."""
    plaid: PlaidSetup = field(default_factory=PlaidSetup)
    """How this engine reaches Plaid, and where it keeps the vault's master keys: what a
    Plaid account's keys are sealed under, and which of Plaid's environments one may be in."""


@dataclass(frozen=True, slots=True)
class Screen:
    """One screen: how to read what an ask of it was given, and how to write its answer."""

    read: Callable[[Given], object]
    write: Callable[[Disclosure, object, Around], Answer]
    of_books: bool = True
    """Whether it is written from the books, so waits for them and says which they are."""
    slow: bool = False
    """Whether it may take seconds, so it is worked out off the wire (``hearth.native.worker``)
    and asked again until it is there."""
    admits: Callable[[Disclosure, Around], bool] | None = None
    """For a slow screen only some may be answered at all, whether the viewer may: asked before
    it is worked out off the wire, so anyone else is told at once what an ask that does not
    exist is told, rather than `loading` first."""
    stands: Callable[[Settings], Hashable] | None = None
    """For a slow screen, where what its answer is worked out from stands, when that is less
    than everything a recompute reads (``books.standing``, the default): an answer worked out
    under anything else is never handed out."""
    narrows: bool = False
    """Whether it takes `whose`, whose money to show (``hearth.native.narrowing``): its answer
    is then of the view narrowed to the choice, and says the choices."""


class Acted(StrEnum):
    """What the app is told when it asks hearth to do something."""

    STARTED = "started"
    RUNNING = "running"
    """It was already being done: a sync was running, and what it brings is what was asked."""
    NOT_ALLOWED = "not_allowed"
    """This bridge was started approved for nothing the action asks of Plaid."""
    MISSING = "missing"
    """There is no such action, it was given something it does not take, or what it names is
    not there for this viewer. All three are one outcome."""
    SIGNED_OUT = "signed_out"
    """Nobody is signed in, so nothing is done and nothing is said of what could be."""
    ACCEPTED = "accepted"
    """Every row shown was accepted as suggested."""
    BOOKED = "booked"
    """Saved under the category chosen."""
    MOVED = "moved"
    """Moved to the account of the viewer's own they chose."""
    EXCLUDED = "excluded"
    """Not a transaction: it books nothing."""
    UNDONE = "undone"
    """The decision was taken back: its rows are as they were before it."""
    CHANGED = "changed"
    """Some of what was shown changed since, so it was left waiting; the rest, if any, was
    decided."""
    NOT_ONE_DECISION = "not_one_decision"
    """The group is not one kind of transaction, so it cannot be accepted all at once."""
    UNANSWERED = "unanswered"
    """A row of the group has nothing suggested, or waits to be told where its money went, so
    an accept would apply no answer: nothing is saved. Such a group is answered once, its
    answer given (`move_group`), never accepted (``desk.Unanswered``)."""
    NOT_AN_ACCOUNT = "not_an_account"
    """The name given is not a full account name."""
    NOT_YOURS = "not_yours"
    """A row goes only to a category or one of the viewer's own accounts; which of the two
    rules the account broke is never said."""
    BANKS_ACCOUNT = "banks_account"
    """That account's balance is the one its bank reports, so only the bank's rows go in it."""
    BANKS_ROW = "banks_row"
    """Its bank counts the row in the balance it reports, so it cannot be left out."""
    NOT_OPEN = "not_open"
    """The books hold that category, but close it before a row's day or keep it for another
    currency, so no row may be booked there (``desk.NotOpen``)."""
    CHECKED = "checked"
    """The household's ledger checks the balance of an account the decision would change,
    so it was not saved and the row waits (``desk.Checked``)."""
    MATCHED = "matched"
    """The connected account is matched to the imported ledger's account chosen."""
    REFUSED = "refused"
    """The match, or whose an account is, was refused since it was offered, as things changed:
    ask again. Or a change to an entry, an entry made, a count or an account named was not
    saved, for the reason its `refused` says (``hearth.native.editing.REFUSALS``)."""
    ASSIGNED = "assigned"
    """Each of the ledger's accounts named is now owned by the members said."""
    AMENDED = "amended"
    """The entry is changed as asked; or how a category or a group reads is, where `act` says
    what Undo takes back, and `group` the id of a group the act made."""
    ENTERED = "entered"
    """The entry is made; `entry` is its id."""
    PUT_BACK = "put_back"
    """The entry is back as the ledger or the bank had it, or, made by hand, taken away."""
    COUNTED = "counted"
    """The count is saved; where it and the books disagree waits in Review."""
    NAMED = "named"
    """The account is named; `account` is its id."""
    LEFT = "left"
    """The row is left for its other owners, waiting for them all; `leave` is the leave, which
    an Undo takes back. It decided nothing."""
    NOT_SHARED = "not_shared"
    """Nobody else reviews the row, so there is nobody to leave it for (``desk.NotShared``)."""
    FAILED = "failed"
    """It stopped on an error hearth did not expect; nothing of the error is said
    (``hearth.native.stdio``)."""


@dataclass(frozen=True, slots=True)
class Decided:
    """What a decision did: its outcome, the ruling an Undo would take back, how many rows it
    decided, and how many of those shown it left waiting because they changed."""

    outcome: Acted
    ruling: str | None = None
    """The ruling an Undo would take back, as the viewer is told it (``hearth.told``)."""
    rows: int = 0
    changed: int = 0
    entry: str | None = None
    """The entry an act made or changed, by its id."""
    account: str | None = None
    """The account an act named, by its id."""
    refused: tuple[str, str] | None = None
    """Why it was not saved: the engine's word, and a sentence in the app's words."""
    leave: str | None = None
    """The leave an act made, as the viewer is told it, which `undo_leave` takes back."""
    act: str | None = None
    """An act on how a category reads, as the viewer is told it, which `undo_category` takes
    back (``hearth.told``)."""
    group: str | None = None
    """The id of a group an act made."""
    checked: int = 0
    """Of `changed`, the rows of a decision of several left waiting because deciding them
    would break a balance check the household's ledger holds (``desk.Checked``); told only
    when there are any."""

    def wire(self) -> Answer:
        told: Answer = {
            "outcome": self.outcome.value,
            "ruling": self.ruling,
            "rows": self.rows,
            "changed": self.changed,
        }
        if self.checked:
            told["checked"] = self.checked
        if self.entry is not None:
            told["entry"] = self.entry
        if self.account is not None:
            told["account"] = self.account
        if self.leave is not None:
            told["leave"] = self.leave
        if self.act is not None:
            told["act"] = self.act
        if self.group is not None:
            told["group"] = self.group
        if self.refused is not None:
            told["refused"] = {"why": self.refused[0], "said": self.refused[1]}
        return told


class Kept(StrEnum):
    """What the app is told of an act on the household itself: adding a member and saving a
    Plaid account's keys (``hearth.native.household``), and founding it
    (``hearth.native.founding``). Listed apart from `Acted`, with what each refusal is, in
    ``tests/native/fixtures/first_run.json``."""

    ADDED = "added"
    """The member is added. Nobody can sign in as them yet: nobody was told a password."""
    SAVED = "saved"
    """The Plaid account's keys are sealed in the vault; they are never told again."""
    CLAIMED = "claimed"
    """Whose each connected account named is, and what the household calls it, is said."""
    SIGNED_IN = "signed_in"
    """The household is founded and its founder signed in, as a `sign_in` signs in."""
    THROTTLED = "throttled"
    """The household is founded, but its founder could not be signed in yet: sign in."""
    REFUSED = "refused"
    """Nothing was written, for the reason its `refused` says: `{"why", "said"}`, the engine's
    word and a sentence in the app's words."""


@dataclass(frozen=True, slots=True)
class Settled:
    """What an act on the household did: its outcome, why nothing was written if not, and
    what the person must know of what was done, in the app's words, where there is something."""

    outcome: Kept
    refused: tuple[str, str] | None = None
    about: tuple[str, ...] = ()
    """The ids of what the refusal is about, as the app gave them, where it is some of
    several the act was given: every one the words are true of, so the app puts them beside
    each field they are about, the one the person just changed among them."""
    said: str | None = None

    def wire(self) -> Answer:
        told: Answer = {"outcome": self.outcome.value}
        if self.refused is not None:
            refused: Answer = {"why": self.refused[0], "said": self.refused[1]}
            if self.about:
                refused["accounts"] = list(self.about)
            told["refused"] = refused
        if self.said is not None:
            told["said"] = self.said
        return told


HOUSEHOLD_SAID = "This folder holds a household already. Sign in to it instead."
"""Why a household is not founded where one is: in the app's words, naming no folder."""

HOUSEHOLD = Settled(Kept.REFUSED, ("household", HOUSEHOLD_SAID))
"""What `found` is told wherever a household is already, signed in or not, changing nothing."""


type Done = Acted | Decided | Settled
"""What an action did: an outcome alone, for a decision what it decided, or for an act on the
household itself what it settled."""


def text_in(given: Given, key: str, longest: int) -> str | None:
    if key not in given:
        return None
    value = given[key]
    if not isinstance(value, str) or not 0 < len(value) <= longest:
        raise Malformed
    return value


def token_in(given: Given, key: str) -> str:
    """A token the viewer was told (``hearth.told``), which must be there and shaped as one;
    whether it names anything is for the act to resolve, never to decode."""
    if key not in given:
        raise Malformed
    value = given[key]
    if not is_token(value):
        raise Malformed
    assert isinstance(value, str)  # noqa: S101 - `is_token` says so
    return value


def count_in(given: Given, key: str, least: int, most: int, *, default: int) -> int:
    if key not in given:
        return default
    value = given[key]
    # bool is an int in Python, and no window is true entries long.
    if not isinstance(value, int) or isinstance(value, bool) or not least <= value <= most:
        raise Malformed
    return value


def table_in(given: Given, key: str) -> dict[str, str]:
    """An object of ids to text, as a decision names the rows it showed: never empty, never
    more than `MOST_ROWS`, every key an id and every value text."""
    value = given.get(key)
    if not isinstance(value, dict) or not 0 < len(value) <= MOST_ROWS:
        raise Malformed
    found: dict[str, str] = {}
    for name, said in value.items():
        if not (isinstance(name, str) and 0 < len(name) <= LONGEST_ID):
            raise Malformed
        if not (isinstance(said, str) and 0 < len(said) <= LONGEST_TEXT):
            raise Malformed
        found[name] = said
    return found


def path_in(given: Given, key: str) -> str:
    """An absolute path to a file, as the Mac's open panel gives one: never relative, which
    would be read against wherever the engine was started, and never with a NUL in it."""
    value = text_in(given, key, LONGEST_PATH)
    if value is None or not value.startswith("/") or "\0" in value:
        raise Malformed
    return value


def only(given: Given, keys: frozenset[str]) -> None:
    if not given.keys() <= keys:
        raise Malformed


DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def money(value: Decimal | None, currency: str = CURRENCY) -> str | None:
    """A total or a balance, to its currency's places (``amounts.money``)."""
    return None if value is None else amounts.money_text(value, currency)


def row_amount(value: Decimal | None, currency: str = CURRENCY) -> str | None:
    """A row's own amount, a share of it, or a sum of rows the viewer sees listed (a running
    balance, a journal's or a review group's sum): as it is, padded to at least its
    currency's places and never cut (``amounts.written``)."""
    return None if value is None else format(amounts.written(value, currency), "f")


def quantity(value: Decimal | None) -> str | None:
    """A security's units, a price or a ratio: no money, written with every place it has."""
    return None if value is None else format(value, "f")


def day(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def moment(value: datetime) -> str:
    """To the second, in UTC, always in one shape: ``2026-10-15T12:00:00Z``. The app shows it in
    the Mac's own time zone.

    Never fails on a time kept anywhere: one that reads in no year a calendar has once in
    UTC, as the first day of year 1 in a zone ahead of it, is the first moment there is, and
    the last day of 9999 behind it the last."""
    try:
        found = value.astimezone(UTC)
    except OverflowError, ValueError:
        edge = datetime.min if value.year < MIDDLE else datetime.max
        found = edge.replace(tzinfo=UTC, microsecond=0)
    # Written whole, its year in four figures on every platform, as strftime does not.
    return found.replace(microsecond=0, tzinfo=None).isoformat() + "Z"


MIDDLE = 5000
"""A year between the first and the last a calendar has, telling which edge a time is past."""
