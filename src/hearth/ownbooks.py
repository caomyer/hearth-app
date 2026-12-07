"""The books hearth keeps itself, for a household that starts with nothing but a bank login.

A member connects a bank and says where each of its accounts goes (``hearth.plaid.mapping``);
those accounts are the household's chart of accounts. Hearth derives its own entries from
them in memory on every recompute, from the app database and the feed store, the way the
review overlay lays rulings over the ledger: what Plaid sent lives in the feed, what members
decided lives in the app database, and nothing is stored twice, so nothing can drift.

That is one ``open`` per mapped account, dated at the start of the history asked for, and
every posted transaction Plaid sent for those accounts, as the import books it
(``hearth.plaid.booking``): flagged until a member reviews it, against the account Plaid's
category proposes, and a bank's payment to a card once, as the transfer ``hearth.plaid.pairing``
pairs it into. Every other account those entries name, and every category a member has
reviewed a row as, is opened alongside, so the file loads as it stands.

An account a member names rather than connects (``hearth.accounts.name_account``) opens too,
marked `seen: "moves-only"`: hearth sees only the rows members move into it from their
connected accounts, so nothing in the books says what it holds (``books.unseen``).

An account the household claimed that no ledger and no connection holds, as one claimed from
a ledger hearth no longer inherits is, opens nowhere: nothing can say what it holds, and
nothing is moved into it, so a bank connected to it later counts nothing twice. It is one
hearth does not see all the same (``books.unseen``), as a named account is.

A brokerage account holds what its brokerage last said it holds, as of the day it said it
(``hearth.plaid.opening``), and each security held is declared with what it is called. Plaid
sends no trades, so no transaction ever moves a security: the books say what is held, never
how it came to be.

Every recompute also writes the books to a beancount file, so every figure traces to an
entry that exists, one a person can open in fava, query, diff and check against a statement.
The file is an output, never an input: hearth does not read it, and says so at its top. A
household with a ledger of its own imports it once, and hearth keeps it frozen in its data
directory (``hearth.base``), or, for now, inherits it where it is (``HEARTH_LEDGER``); hearth
reads either and never writes it. The file holds that ledger's entries too, as the books hold
them with every ruling laid over them, never an include of it, so the file alone is the whole
books as hearth computed them (`render`).
"""

import hashlib
import logging
import os
import sqlite3
import threading
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path

from beancount.core.data import Booking, Commodity, Directive, Open, Transaction, new_metadata
from beancount.parser import options

from hearth import printed
from hearth.accounts import Account, all_accounts
from hearth.base import Base
from hearth.carrying import Carry, Held
from hearth.merging import NOTHING, Merged
from hearth.plaid import booking, opening
from hearth.plaid.feed import Feed
from hearth.plaid.registry import Registry
from hearth.proposals import Forgets, MayLearn, Opens, Rule, learn_nothing
from hearth.reports.common import is_balance_sheet
from hearth.review.pile import FORMERLY, LEDGER_BANK, WAITING
from hearth.review.rulings import RulingStore

_log = logging.getLogger(__name__)

ORIGIN = "<hearth>"
"""The `filename` of every entry hearth derives, which tells them from an inherited ledger's."""

CURRENCY = "USD"
TITLE = "Household books"

HEADER = """\
; The household's books, as hearth keeps them.
;
; HEARTH WRITES THIS FILE. DO NOT EDIT IT: hearth never reads it back, so an edit changes
; nothing hearth shows, and the next recompute writes the file again without it. Change the
; books in hearth instead. A copy of this file found edited is kept beside it, renamed
; books.edited-<when>.beancount, before it is written again.
"""

_SIGNATURE = "; hearth wrote everything above; its sha256 is "


@dataclass(frozen=True, slots=True)
class Derived:
    """Hearth's own entries, each account whose opening balance could not be derived, with
    why, each account a brokerage account feeds (``hearth.plaid.opening``), and each account
    the household holds that no entry opens (`unfed`)."""

    entries: list[Directive]
    unknown: Mapping[str, opening.Unknown] = field(default_factory=dict)
    invested: frozenset[str] = frozenset()
    unfed: frozenset[str] = frozenset()
    """Accounts the household claimed that neither the inherited ledger nor hearth opens: no
    connection feeds them and nobody named them, so hearth is never told what they hold."""
    carried: Mapping[str, Carry] = field(default_factory=dict)
    """Each account of the base hearth carries on, and what carrying made of its bank's rows
    (``hearth.carrying``)."""
    unproved: Mapping[str, opening.Unknown] = field(default_factory=dict)
    """Each carried account whose bank's balance cannot prove it yet, with why."""
    postponed: Mapping[str, date] = field(default_factory=dict)
    """Each account of the base matched to a connection whose cut-over has not come yet,
    with it (``carrying.postponed``)."""
    fed: frozenset[str] = frozenset()
    """Each ledger account a confirmed connection feeds, whether hearth books its rows or
    leaves them to an inherited ledger: its balance is its bank's, so no entry on it has its
    facts changed (``hearth.review.entries``)."""
    learned: tuple[Rule, ...] = ()
    """What every set of owners has taught the suggestions (``booking.Booked.learned``)."""


def derive(
    conn: sqlite3.Connection,
    feed: Feed,
    *,
    opened: Collection[str] = (),
    declared: Collection[str] = (),
    since: date | None = None,
    base: Held | None = None,
    today: date | None = None,
    learns: MayLearn = learn_nothing,
    opens: Opens | None = None,
    made_on: Mapping[str, date] | None = None,
    currency: str = CURRENCY,
    forgets: Forgets | None = None,
    merges: Merged | None = None,
    made: Collection[str] = (),
) -> Derived:
    """Hearth's own entries: an `open` for each ledger account a confirmed mapping feeds,
    every transaction the import books for them (``hearth.plaid.booking``), and each one's
    opening balance with the balance its bank reported (``hearth.plaid.opening``), or for a
    brokerage account, what it holds as its brokerage reported it, with a `commodity` for
    each security held that `declared`, the inherited ledger's, does not already declare.

    Each is dated at the start of the history its connection asked for, or at the earliest
    transaction Plaid sent for it if that is earlier, or on its opening balance if that is
    earlier still, so every entry it could ever hold is on or after the day it opens. A ledger
    account fed by more than one connection opens at the earliest of them. Accounts in
    `opened`, which an inherited ledger opens already, are left to it, with their transactions,
    except each account of `base`, the imported base as carrying reads it, that hearth carries
    on (``hearth.carrying``) by `today`, the household's own day: the base opens it and holds
    its history up to its cut-over, and hearth books the rows from then on that the base does
    not hold, with no opening and with the balance its bank reports asserted, and reconciled
    where the two disagree
    (``opening.Carrying``).

    Every other account an entry names, every category a member has reviewed a row as, and
    every category in `made`, which members made before any row books to it
    (``catalogue.Catalogue.made``), opens on the first of those days, or on `since`, the
    inherited ledger's first day, when
    hearth opens none of its own. Every account a member named (`Unseen`) opens on the
    earliest of the first row ruled onto it and the household's first day of history, so a
    ruling is never refused for a day before it opened. Every other account the household
    holds opens nowhere (`Derived.unfed`). Raises ``booking.Refused`` when the feed cannot be
    booked.

    `learns` and `opens` say what each row's suggestion may learn from
    (``booking.book``); by default nothing, for a reader of the books that shows no suggestion.
    `currency` is the books' own, in which what was learned is read where nothing says what
    currency an owner's rows come in (``booking.Booked.learned``).
    """
    registry = Registry(conn)
    named = {account.id: account for account in all_accounts(conn)}
    found: dict[str, Opened] = {}
    fed: set[str] = set()
    for linked in registry.confirmed():
        account = named.get(linked.hearth_account or "")
        item = registry.item(linked.item_id)
        if account is not None:
            fed.add(account.ledger_account)
        if account is None or item is None or account.ledger_account in opened:
            continue
        day = item.requested_from
        earliest = feed.held(linked.account_id).earliest
        if earliest is not None and earliest < day:
            day = earliest
        start = Opened(account.ledger_account, day, account.name, item.institution, linked.mask)
        known = found.get(start.account)
        if known is None or start.day < known.day:
            found[start.account] = start
    if base is not None and today is None:
        raise ValueError("carrying on from a base needs the household's own day")
    booked = booking.book(
        conn,
        feed,
        opened=opened,
        base=base,
        today=today or date.max,
        learns=learns,
        opens=opens,
        currency=currency,
        forgets=forgets or {},
        merges=merges or NOTHING,
    )
    openings = opening.derive(registry, feed, booked)
    proved = opening.carried(registry, feed, booked)
    for anchor in openings.anchors:
        if anchor.day < found[anchor.account].day:
            found[anchor.account] = replace(found[anchor.account], day=anchor.day)
    first = min((o.day for o in found.values()), default=since)
    if booked.carried and since is not None and (first is None or since < first):
        # A carried account's rows are dated from its cut-over, whatever day hearth's own
        # accounts open, so what they name opens from the base's first day.
        first = since
    unseen = _unseen(
        conn, named.values(), booked, set(opened) | found.keys(), first, since, made_on or {}
    )
    equity = {opening.EQUITY} if openings.anchors else set()
    if any(proof.difference for proof in proved.proofs):
        equity.add(LEDGER_BANK)
    extra = (
        (booked.accounts | equity | _ruled(conn) | set(made))
        - set(opened)
        - found.keys()
        - unseen.keys()
    )
    ordered = sorted(found.values(), key=lambda o: (o.day, o.account))
    entries: list[Directive] = [o.entry(0) for o in ordered]
    named_first = sorted(unseen.values(), key=lambda u: (u.day, u.ledger_account))
    entries += [u.entry(0) for u in named_first]
    # A category or an equity account is nobody's: it opens by the first day of the household's
    # history, or of an entry made by hand or a count that stands, whichever is earlier, so
    # every row or entry that books to it is on or after the day it opens.
    categories_from = min((d for d in (first, *(made_on or {}).values()) if d), default=None)
    if categories_from is not None:
        entries += [
            Open(new_metadata(ORIGIN, 0), categories_from, a, [], None) for a in sorted(extra)
        ]
    entries += _securities(openings, declared)
    entries += [entry for anchor in openings.anchors for entry in anchor.entries()]
    entries += [entry for proof in proved.proofs for entry in proof.entries()]
    entries += booked.entries
    filed = [_filed(entry, lineno) for lineno, entry in enumerate(entries, start=1)]
    held = set(opened) | {e.account for e in entries if isinstance(e, Open)}
    unfed = frozenset(a.ledger_account for a in named.values() if a.ledger_account not in held)
    carried = {account: kept.carry for account, kept in booked.carried.items()}
    return Derived(
        filed,
        openings.unknown,
        openings.invested,
        unfed,
        carried,
        dict(proved.unknown),
        dict(booked.postponed),
        frozenset(fed),
        booked.learned,
    )


def _securities(openings: opening.Openings, declared: Collection[str]) -> list[Commodity]:
    """A `commodity` for each security a brokerage account holds, saying what it is called,
    on the first day one is held; one the inherited ledger declares is left to it."""
    days: dict[str, date] = {}
    for anchor in openings.anchors:
        for amount in anchor.opening:
            if amount.currency in openings.securities:
                days[amount.currency] = min(anchor.day, days.get(amount.currency, anchor.day))
    found = []
    for security, day in sorted(days.items()):
        if security in declared:
            continue
        meta = new_metadata(ORIGIN, 0)
        meta["name"] = openings.securities[security]
        found.append(Commodity(meta, day, security))
    return found


def _ruled(conn: sqlite3.Connection) -> set[str]:
    """The categories members have reviewed rows as: what a ruling books a row against, once
    the books lay it over the row. A balance-sheet account is one the household names itself,
    and opens as an account of its own; hearth does not open one because a ruling named it."""
    return {
        account
        for account in RulingStore(conn).accounts()
        if not is_balance_sheet(account) and account not in WAITING
    }


def _unseen(
    conn: sqlite3.Connection,
    accounts: Iterable[Account],
    booked: booking.Booked,
    taken: Collection[str],
    first: date | None,
    since: date | None,
    made_on: Mapping[str, date],
) -> dict[str, Unseen]:
    """An `open` for each account a member named, that no ledger and no connection holds.

    It opens on the earliest of the first row any ruling moved onto it and the household's
    first day of history (`first`, or `since` over an inherited ledger), or on the day it was
    named while there is no history at all, so every row a member could move into it is on
    or after the day it opens.
    """
    store = RulingStore(conn)
    ruled = store.ruled_onto()
    days = {
        str(entry.meta["review-id"]): entry.date
        for entry in booked.entries
        if isinstance(entry.meta, dict) and "review-id" in entry.meta
    }
    # A row of a bank connected again is moved by what moved the row it was before.
    days |= {
        before: entry.date
        for entry in booked.entries
        if isinstance(entry.meta, dict)
        for before in str(entry.meta.get(FORMERLY, "")).split()
    }
    found: dict[str, Unseen] = {}
    for account in accounts:
        if account.named is None or account.ledger_account in taken:
            continue
        moved = [days[r] for r in ruled.get(account.ledger_account, ()) if r in days]
        moved += [made_on[account.ledger_account]] if account.ledger_account in made_on else []
        candidates = [d for d in (first, since, min(moved, default=None)) if d is not None]
        day = min(candidates, default=account.named.named_at.astimezone().date())
        found[account.ledger_account] = Unseen(account, day)
    return found


def _filed(entry: Directive, lineno: int) -> Directive:
    """`entry` as one of the entries hearth derives, at its place among them."""
    return entry._replace(meta={**entry.meta, "filename": ORIGIN, "lineno": lineno})


@dataclass(frozen=True, slots=True)
class Opened:
    account: str
    day: date
    name: str
    institution: str
    mask: str | None

    def entry(self, lineno: int) -> Open:
        """The `open`, with what a person reading the file needs to know which account it is.

        Who owns it is never written here: ownership decides who may see what, so it lives in
        the app database, where the ledger's readers cannot change it.
        """
        meta = new_metadata(ORIGIN, lineno)
        meta["name"] = self.name
        meta["institution"] = self.institution
        if self.mask:
            meta["mask"] = self.mask
        return Open(meta, self.day, self.account, [], None)


SEEN = "seen"
MOVES_ONLY = "moves-only"
"""The `seen` metadata of an account hearth sees only the moves into and out of."""


@dataclass(frozen=True, slots=True)
class Unseen:
    """An account a member named, which hearth sees only the moves into and out of."""

    account: Account
    day: date

    @property
    def ledger_account(self) -> str:
        return self.account.ledger_account

    def entry(self, lineno: int) -> Open:
        """The `open`, saying what the account is and that hearth does not see it, so a person
        reading the file knows no figure on it is a balance."""
        named = self.account.named
        assert named is not None  # noqa: S101 - only a named account is unseen
        meta = new_metadata(ORIGIN, lineno)
        meta["name"] = self.account.name
        if named.institution:
            meta["institution"] = named.institution
        if named.mask:
            meta["mask"] = named.mask
        meta[SEEN] = MOVES_ONLY
        return Open(meta, self.day, self.account.ledger_account, [], None)


def moves_only(entry: Directive) -> bool:
    """Whether `entry` opens an account hearth sees only the moves into and out of."""
    return isinstance(entry, Open) and (entry.meta or {}).get(SEEN) == MOVES_ONLY


def own(entries: Iterable[Directive]) -> list[Directive]:
    """The entries among `entries` that hearth derived, as the books hold them."""
    return [e for e in entries if isinstance(e.meta, dict) and e.meta.get("filename") == ORIGIN]


CARRIED_OPTIONS = (
    "booking_method",
    "inferred_tolerance_default",
    "inferred_tolerance_multiplier",
    "infer_tolerance_from_cost",
    "tolerance_multiplier",
    "account_rounding",
    "name_assets",
    "name_liabilities",
    "name_equity",
    "name_income",
    "name_expenses",
)
"""The options of the household's own ledger that decide what its entries mean when they are
read again: how lots are booked, how far an amount may round, and what each root is called.
Each is written only where the ledger sets it otherwise than beancount's default."""

RAN = "beancount.ops.balance"
"""The one plugin the books file names. Every other plugin the books ran, beancount's own
`pad` and `implicit_prices` among them, has already made its entries, which the file holds as
they are: run again, `pad` would fill its gap afresh from entries rulings have changed, and
the file would no longer be the books hearth computed. The balance check makes a reader of the
file check every assertion again, as the recompute did."""


def render(
    entries: Sequence[Directive],
    *,
    inherits: Path | Base | None,
    options: Mapping[str, object] | None = None,
) -> str:
    """The books file: what it is, every entry of the books exactly as the recompute laid the
    rulings over them, and nothing it would have to work out again.

    The ledger hearth goes on top of, the base it imported (``hearth.base``) or the
    household's own, is never included by path: its entries are written as the books hold
    them, so a ruling on one of its rows is in the file as it is in every figure. `options`
    are that ledger's, of which those in `CARRIED_OPTIONS` are kept. Plugins are not run again
    (`RAN`), so the file loads to exactly these entries."""
    parts = [HEADER, f'\noption "title" "{TITLE}"\n', *_options(options or {})]
    parts.append(f'option "plugin_processing_mode" "raw"\nplugin "{RAN}"\n')
    hearths = own(entries)
    derived = {id(e) for e in hearths}
    theirs = [e for e in entries if id(e) not in derived]
    if isinstance(inherits, Base):
        parts.append(
            f"\n; Imported: the household's ledger as it was imported, frozen in hearth's data"
            f"\n; directory (digest {inherits.digest}), which hearth reads and never writes"
            "\n; again, with every review ruling laid over it.\n"
        )
    elif inherits is not None:
        parts.append(
            f"\n; Inherited: the household's own ledger at {inherits.resolve()}, which hearth"
            "\n; reads and never writes, with every review ruling laid over it.\n"
        )
    parts.extend(f"\n{printed.entry(entry)}" for entry in theirs)
    anchors = [entry for entry in hearths if opening.anchors(entry)]
    opens = [e for e in hearths if not isinstance(e, Transaction) and not opening.anchors(e)]
    booked = [e for e in hearths if isinstance(e, Transaction) and not opening.anchors(e)]
    if opens:
        parts.append(
            "\n; One account for each bank account a member connected, opened on the first day"
            "\n; of the history asked for, each account a member named that hearth does not see"
            '\n; (seen: "moves-only": what it holds is not known, only what moved in and out),'
            "\n; each category the transactions below name, and each security a brokerage holds.\n"
        )
        parts.extend(f"\n{printed.entry(entry)}" for entry in opens)
    if anchors:
        parts.append(
            "\n; What each account held before the first transaction below, worked out from the"
            "\n; balance its bank reported less every transaction it sent, and that balance, which"
            "\n; beancount checks the transactions add up to. A brokerage account holds what its"
            '\n; brokerage said it held on the day it said it (balance: "holdings"), and nothing'
            "\n; says what it held before: no trades are brought in. An account carried on from"
            "\n; the imported ledger has no opening, as the ledger says what it held; its bank's"
            "\n; balance is checked against the ledger and the transactions since, and where they"
            '\n; disagree, one entry marked ! (balance: "difference") says by how much, on the'
            "\n; day carrying it on begins, until a member confirms it in Review.\n"
        )
        parts.extend(f"\n{printed.entry(entry)}" for entry in anchors)
    if booked:
        parts.append(
            "\n; Every transaction the banks sent. One marked ! is as hearth proposed it, and"
            "\n; nobody has reviewed it yet; one marked * a member reviewed, or is a payment"
            "\n; from a bank account to a card, which both of them sent.\n"
        )
        parts.extend(f"\n{printed.entry(entry)}" for entry in booked)
    return "".join(parts)


def _options(given: Mapping[str, object]) -> list[str]:
    """The option lines of the books file: hearth's operating currency and the ledger's own,
    then each of `CARRIED_OPTIONS` the ledger sets otherwise than beancount's default."""
    found = given.get("operating_currency")
    currencies = (
        [CURRENCY, *(c for c in found if c != CURRENCY)] if isinstance(found, list) else [CURRENCY]
    )
    lines = [f'option "operating_currency" {_quoted(c)}\n' for c in currencies]
    for name in CARRIED_OPTIONS:
        value = given.get(name)
        if name not in given or value == options.OPTIONS_DEFAULTS.get(name):
            continue
        if isinstance(value, dict):
            lines += [f'option "{name}" {_quoted(f"{k}:{v}")}\n' for k, v in sorted(value.items())]
        elif isinstance(value, bool):
            lines.append(f'option "{name}" "{"TRUE" if value else "FALSE"}"\n')
        elif isinstance(value, Booking):
            lines.append(f'option "{name}" "{value.name}"\n')
        elif value is not None:
            lines.append(f'option "{name}" {_quoted(str(value))}\n')
    return lines


def _quoted(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def write(path: Path, text: str, *, now: datetime) -> Path | None:
    """Write `text` to `path` whole, readable by its owner alone.

    A file hearth did not write as it stands, because someone edited it, is first renamed
    beside it rather than lost, and that copy is returned. A file already exactly `text` is
    left alone, so a viewer watching it reloads only when the books change.
    """
    text = text if text.endswith("\n") else f"{text}\n"
    signed = f"{text}{_SIGNATURE}{_digest(text)}\n"
    kept = None
    if path.exists():
        current = path.read_text(encoding="utf-8", errors="replace")
        if current == signed:
            return None
        if _edited(current):
            kept = _keep(path, now)
    # Named for this process and thread: `hearth plaid sync` recomputes beside a serving
    # hearth, and two bookkeepers of one process, as a test holds, may write at once.
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.writing")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(signed)
    temporary.replace(path)
    return kept


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _edited(current: str) -> bool:
    """Whether the file is not exactly as hearth last wrote it."""
    body, _, signature = current.removesuffix("\n").rpartition("\n")
    body += "\n"
    return signature != f"{_SIGNATURE}{_digest(body)}"


def _keep(path: Path, now: datetime) -> Path:
    stamp = now.astimezone().strftime("%Y%m%dT%H%M%S")
    kept, n = path.with_name(f"{path.stem}.edited-{stamp}{path.suffix}"), 2
    while kept.exists():
        kept, n = path.with_name(f"{path.stem}.edited-{stamp}-{n}{path.suffix}"), n + 1
    path.replace(kept)
    _log.warning("%s was edited by hand; hearth kept the edited copy as %s", path, kept.name)
    return kept
