"""Changing entries, for the native app: one entry on the viewer's own desk of entries to
change, what a new entry on one of their accounts kept by hand may say, those accounts and the
currency each is kept in, and the acts that change, make, put back and count, and name an
account hearth does not see.

Every screen here is written from the viewer's own desk (``Disclosure.entry_desk``), and every
act is one of the desk's own calls, with the viewer as the one who makes it: nothing here
decides who may change what. An entry, or an account, that is not on the viewer's desk is
answered exactly as one that does not exist, `missing`, before anything else is said of it; a
refusal is told only of what is the viewer's own.

Every act is bound to what the app showed, as a review decision is: an entry as it said then
(`says`) and the newest change on it then (`version`). One changed in between is left as it
is, and the app is told `changed`.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from beancount.core.amount import Amount
from beancount.core.data import Posting, Transaction

from hearth.amounts import places
from hearth.disclosure import Concealed, Disclosure
from hearth.disclosure.naming import Draft
from hearth.disclosure.naming import NotTheirs as NotTheirsToName
from hearth.names import SAID, NewName, Unlike, labelled
from hearth.native.common import (
    DAY,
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
    matches,
    moment,
    only,
    resolve,
    row_amount,
    text_in,
    token_in,
    told,
)
from hearth.plaid.mapping import UNLIKE
from hearth.review import hand
from hearth.review.desk import (
    LONGEST_WORDS,
    MOST_PARTS,
    BanksAccount,
    Changed,
    Checked,
    Fixed,
    ItemView,
    NotAnAmount,
    NotOpen,
    NotTheirs,
    ReviewDesk,
    State,
    TooLarge,
    TooManyParts,
    TooMuch,
)
from hearth.review.entries import HELD, Kind
from hearth.review.entrydesk import (
    CountChecked,
    EntryDesk,
    EntryView,
    Kept,
    NotKeptByHand,
    NotYet,
    OtherCurrency,
    Unbookable,
)
from hearth.review.history import Change, Said
from hearth.review.rulings import Facts, Part, Ruling

type Owned = Any
"""One of the viewer's own accounts, as their desk gives it (``EntryDesk.account``)."""

FROM = {Kind.BASE: "ledger", Kind.PAIR: "card", Kind.HAND: "hand"}
"""Where an entry came from, as the app names it: the household's own ledger, a card payment
hearth booked from both banks' rows, or a member's hand."""

LONGEST_AMOUNT = 40
"""The longest an amount may be written: longer than any a household's books hold."""


def _desk(view: Disclosure, around: Around) -> EntryDesk:
    return view.entry_desk(around.rulings, around.clock)


@dataclass(frozen=True, slots=True)
class Asked:
    """An entry by its id, or an account kept by hand by its id, for a new entry on it."""

    entry: str | None
    account: str | None


def read_entry(given: Given) -> Asked:
    """One entry, by its id, or one account, by its id: never both, never neither."""
    only(given, frozenset({"id", "account"}))
    entry = text_in(given, "id", LONGEST_ID)
    account = text_in(given, "account", LONGEST_ID)
    if (entry is None) == (account is None):
        raise Malformed
    return Asked(entry, account)


def entry_screen(view: Disclosure, asked: object, around: Around) -> Answer:
    """One entry on the viewer's desk, as the books hold it now and as it came, what of it may
    change, where its parts may go, and its history; or, asked of one of the viewer's accounts
    kept by hand, what a new entry on it may say."""
    assert isinstance(asked, Asked)  # noqa: S101 - read by `read_entry`
    desk = _desk(view, around)
    if asked.account is not None:
        account = desk.account(asked.account)
        if account is None:
            raise Concealed
        kept = _kept(desk, account)
        if kept is None:
            raise Concealed
        return {
            "entry": None,
            "new": kept,
            "choices": _choices(desk, [], desk.new_parts(account.ledger_account)),
        }
    assert asked.entry is not None  # noqa: S101 - one of the two, read by `read_entry`
    try:
        found = desk.entry(asked.entry)
    except Concealed:
        # Not an entry of the ledger's, a card payment or one made by hand: a bank's row on
        # the viewer's own review desk, or nothing of theirs at all.
        reviewing = _reviewing(view, around)
        row = reviewing.item(asked.entry)
        set_by = None
        if row.account is not None and row.item.group != hand.COUNTED:
            # The bank that set its day, amount and words, as Accounts names the account's: to
            # whoever may see the account, as only its reviewers have the row on their desk.
            set_by = view.standing(row.account.id, around.connections).institution
        return {
            "entry": {**_bank_entry(desk, reviewing, row, around), "set_by": set_by},
            "new": None,
            "choices": _choices(desk, [], reviewing.targets(asked.entry)),
        }
    # A part of an entry of the ledger's, or a card payment, goes to a category alone.
    choices = _choices(desk, desk.moves(asked.entry), [])
    return {"entry": _entry(desk, found, around), "new": None, "choices": choices}


def _reviewing(view: Disclosure, around: Around) -> ReviewDesk:
    return view.review_desk(around.rulings, around.clock)


def _bank_entry(desk: EntryDesk, reviewing: ReviewDesk, row: ItemView, around: Around) -> Answer:
    """A bank's row on the viewer's review desk, in the shape of every other entry: its day,
    amount and account are the bank's, so only its booking and its words change."""
    item = row.item
    decision = row.decision
    words = decision.words or {}
    account = _account(desk, row.account) if row.account is not None else None
    side: Answer = {
        "account": account,
        "category": None,
        "amount": row_amount(item.amount, item.currency),
    }
    side["currency"] = item.currency
    booked: list[tuple[str, Decimal]]
    if decision.parts:
        booked = list(decision.parts)
    else:
        target = decision.account or item.proposed
        booked = [(target, item.amount)] if target is not None else []
    postings = [side] + [
        {
            **_target(desk, reviewing, name),
            "amount": row_amount(-share, item.currency),
            "currency": item.currency,
        }
        for name, share in booked
    ]
    proposed = (
        [
            {
                **_target(desk, reviewing, item.proposed),
                "amount": row_amount(-item.amount, item.currency),
                "currency": item.currency,
            }
        ]
        if item.proposed is not None
        else []
    )
    counted = item.group == hand.COUNTED
    # A row the viewer may not change now, one a joint owner moved wholly onto their own
    # account say, is told no version: what anyone does to it then moves its version, and the
    # viewer's history rightly tells them none of it; they could save nothing with it anyway.
    changeable = reviewing.may_change(item.review_id)
    return {
        "id": item.review_id,
        # What a count and the books disagree by is no bank's, but follows the two of them.
        "from": "count" if counted else "bank",
        "date": day(item.date),
        "removed": decision.state is State.REJECTED,
        "payee": words.get("payee") or item.payee or None,
        "narration": words.get("narration") or item.narration or None,
        "note": words.get("note"),
        "postings": postings,
        "original": {
            "date": day(item.date),
            "payee": item.payee or None,
            "narration": item.narration or None,
            "postings": [side, *proposed],
        },
        "says": item.says,
        "version": _told_version(reviewing.version(item.review_id), around) if changeable else None,
        "reviewed": not row.unreviewed,
        "may": {
            "booking": changeable and not item.reconciling,
            "payee": changeable,
            "words": changeable and not item.reconciling,
            "date": False,
            "removed": False,
            "amount": False,
            "account": False,
            # Only a row someone changed has anything to put back: reviewed, or given words.
            "put_back": changeable
            and not item.reconciling
            and (decision.state is not State.UNREVIEWED or any(words.values())),
        },
        "fixed": "count" if counted else "bank",
        "set_aside": [decision.reason] if row.unreviewed and decision.ruling else [],
        "history": history(reviewing.history(item.review_id), around.teller, desk),
    }


def _target(desk: EntryDesk, reviewing: ReviewDesk, name: str) -> Answer:
    """Where a bank's row is booked: a category, or one of the viewer's own accounts."""
    if name.split(":")[0] in HELD:
        own = desk.own(name)
        return {"account": _account(desk, own) if own is not None else None, "category": None}
    return {"account": None, "category": _category(name)}


def kept_screen(view: Disclosure, _asked: object, around: Around) -> Answer:
    """The viewer's own accounts kept by hand, each with the currency it is kept in and when it
    was last counted, and how they may name another one hearth does not see."""
    desk = _desk(view, around)
    accounts = [desk.own(ledger) for ledger in desk.kept_by_hand()]
    namer = view.namer(around.conn)
    return {
        "accounts": [_kept(desk, a) for a in accounts if a is not None],
        "set_aside": [
            {"id": made_id, "why": why} for made_id, why in sorted(desk.set_aside_by_hand().items())
        ],
        "naming": {
            "kinds": [kind.value for kind in namer.kinds()],
            "owners": [{"key": c.key, "label": c.label} for c in namer.owner_choices()],
        },
    }


def kept_of(view: Disclosure, account_id: str, around: Around) -> Answer | None:
    """Whether the viewer may make entries on one of their accounts and count it, in which
    currency, and when they last counted it; None for any other account."""
    desk = _desk(view, around)
    account = desk.account(account_id)
    return None if account is None else _kept(desk, account)


def _kept(desk: EntryDesk, account: Owned) -> Answer | None:
    if account.ledger_account not in desk.kept_by_hand():
        return None
    return {
        **_account(desk, account),
        "currency": desk.currency_of(account.ledger_account),
        "counted_on": day(desk.counted_on(account.ledger_account)),
        "waiting": _waiting(
            desk.waiting_difference(account.ledger_account),
            desk.currency_of(account.ledger_account),
        ),
    }


def _waiting(found: tuple[date, Decimal] | None, currency: str) -> Answer | None:
    """What a count and the books disagree by while it waits in Review: the day, and what
    the difference moved the account by, below zero where the count found less; exact, as
    the row it is (``amounts.written``)."""
    if found is None:
        return None
    return {"date": day(found[0]), "amount": row_amount(found[1], currency)}


def _account(desk: EntryDesk, account: Owned) -> Answer:
    """One of the viewer's own accounts, and who else owns it, so the app can say, before an
    entry with a note goes onto it, that they will see the note."""
    return {"id": account.id, "name": account.name, "shared_with": desk.shared_with(account)}


def _note(entry: Transaction) -> str | None:
    note = (entry.meta or {}).get("note")
    return note if isinstance(note, str) else None


def _choices(desk: EntryDesk, accounts: Sequence[Owned], parts: Sequence[Owned]) -> Answer:
    """Where the entry may go: `accounts`, the viewer's own accounts `amend` would move it onto
    (`set.account`), and `parts`, those its booking or a part of it may go to besides a
    category. Each is the desk's own list of what its act accepts (`EntryDesk.moves`,
    `EntryDesk.new_parts`, `ReviewDesk.targets`), and each says who else owns it."""
    return {
        "accounts": [_account(desk, a) for a in accounts],
        "parts": [_account(desk, a) for a in parts],
    }


def _entry(desk: EntryDesk, found: EntryView, around: Around) -> Answer:
    editable = found.editable
    now = found.entry
    shown = now if now is not None else editable.entry
    entry_id = found.entry_id
    original: Answer = {
        "date": day(editable.entry.date),
        "payee": editable.entry.payee or None,
        "narration": editable.entry.narration or None,
        "postings": [_posting(desk, p) for p in editable.entry.postings],
    }
    postings = [_posting(desk, p) for p in shown.postings]
    held: Answer = {
        "date": day(shown.date),
        "payee": shown.payee or None,
        "narration": shown.narration or None,
        "postings": postings,
    }
    # Only an entry changed from the ledger's, or one made by hand, has anything to put back.
    changed = (
        editable.kind is Kind.HAND
        or now is None
        or held != original
        or _note(shown) != _note(editable.entry)
    )
    return {
        "id": entry_id,
        "from": FROM[editable.kind],
        "date": held["date"],
        "removed": now is None,
        "payee": held["payee"],
        "narration": held["narration"],
        "note": _note(shown),
        "postings": postings,
        "original": original,
        "says": editable.says,
        "version": _told_version(desk.version(entry_id), around),
        "reviewed": True,
        "may": {
            "booking": found.bookable,
            "payee": editable.kind is not Kind.PAIR,
            "words": True,
            "date": found.facts,
            "removed": found.facts,
            "amount": found.amount,
            "account": found.amount,
            "put_back": changed,
        },
        "fixed": None if found.facts else _fixed(editable.entry),
        # No one bank set an entry of the ledger's, a card payment or one made by hand.
        "set_by": None,
        "set_aside": list(found.amended.reasons),
        "history": history(desk.history(entry_id), around.teller, desk),
    }


def history(changes: Sequence[Change], viewer: Viewer, desk: EntryDesk) -> list[Answer]:
    """A row's or an entry's history, as both desks tell it: who made each change, "you" for
    the viewer, what it set, and each field it changed, as it was and as it is after it. A
    value is judged as of today: an account the viewer does not own today is "elsewhere",
    whatever it is (`_place`), so a later change in who owns what never tells an older one.
    A leave says who it was for, and its note."""
    return [
        {
            "ruling": told(
                Numbered.LEAVE if change.leave else Numbered.RULING,
                change.ruling_id,
                viewer,
                change.at,
            ),
            "by": "you" if change.mine else change.by,
            "at": moment(change.at),
            "set": list(change.sets),
            "standing": change.standing,
            "undoable": change.mine and change.standing and not change.leave,
            "values": [
                {
                    "field": value.field,
                    "was": _said(desk, value.field, value.was, change.currency),
                    "now": _said(desk, value.field, value.now, change.currency),
                }
                for value in change.values
            ],
            # Who a leave was for, as Review tells a leave: its author is told whom, anyone
            # it was for that it was for them.
            "left_for": (list(change.left_for) if change.mine else ["you"]) if change.leave else [],
            "said": change.said,
        }
        for change in changes
    ]


def _said(desk: EntryDesk, field: str, said: Said, currency: str | None) -> Any:
    """One value of a field, as the viewer may be told it today: a place, a split of places
    and amounts, a text, a day, an amount in the row's own currency, exact (`row_amount`), or
    whether it is left out."""
    if said is None:
        return None
    if field in ("category", "account"):
        if isinstance(said, tuple):
            return {
                "parts": [
                    {**_place(desk, account), "amount": _exact(number, currency)}
                    for account, number in said
                ]
            }
        return _place(desk, str(said))
    if field in ("amount", "balance") and isinstance(said, Decimal):
        return _exact(said, currency)
    if field == "date" and isinstance(said, date):
        return day(said)
    if isinstance(said, bool):
        return said
    return str(said)


def _exact(number: Decimal, currency: str | None) -> str | None:
    """An amount of the row's own, exact, in its own currency where it has one."""
    return row_amount(number, currency) if currency is not None else row_amount(number)


ELSEWHERE: Answer = {"elsewhere": True}
"""Where a value is that the viewer may not be told: one of an account they do not own today,
whether another member's, a joint one they left, or one named by hand, all said alike."""


def _place(desk: EntryDesk, name: str) -> Answer:
    """Where a value puts a row or a part of it: a category, or one of the viewer's own
    accounts as they own it today; anything else is `ELSEWHERE`, never named."""
    if name.split(":")[0] in HELD:
        own = desk.own(name)
        return {"account": _account(desk, own)} if own is not None else dict(ELSEWHERE)
    return {"category": _category(name)}


def _fixed(entry: Transaction) -> str:
    """Why an entry's facts stay as they are: it holds a security, or a bank reports the
    balance of an account it is on. Which bank is never said."""
    return "security" if any(p.cost is not None for p in entry.postings) else "bank"


def _posting(desk: EntryDesk, posting: Posting) -> Answer:
    units = posting.units
    amount = units.number if isinstance(units, Amount) else None
    currency = str(units.currency) if isinstance(units, Amount) else None
    if posting.account.split(":")[0] in HELD:
        # Every balance-sheet account an entry on the viewer's desk posts to is their own.
        account = desk.own(posting.account)
        side: Answer = {
            "account": _account(desk, account) if account is not None else None,
            "category": None,
        }
    else:
        side = {"account": None, "category": _category(posting.account)}
    shown = row_amount(amount, currency) if currency is not None else row_amount(amount)
    return {**side, "amount": shown, "currency": currency}


def _category(name: str) -> Answer:
    return {"name": name, "label": labelled(name)}


# Acts.


REFUSALS: Mapping[str, str] = {
    "bank_fact": (
        "The date, amount and account are as the bank sent them, so they stay as they are."
    ),
    "security": "Hearth does not change entries that buy or sell holdings yet.",
    "checked": "That would change a balance your ledger checks, so it was not saved.",
    "count_checked": (
        "What your count and the books disagree by would change a balance your ledger checks,"
        " so it was not saved. Count it on another day."
    ),
    "not_yours": (
        "A part can go to a spending or income category, or to one of your own accounts that"
        " Hearth does not see."
    ),
    "not_open": (
        "Your books do not hold that account open on that day, or keep it for another"
        " currency. Choose a day it is open."
    ),
    "not_an_account": "Enter a full category name, like Expenses:Groceries.",
    "other_currency": "An entry is in the currency of the account it is on.",
    "not_an_amount": "Enter an amount other than nothing.",
    "too_large": "That amount is too large for Hearth to keep.",
    "too_much": "The parts come to more than the transaction, so nothing is left for the rest.",
    "too_many_parts": f"A transaction splits into at most {MOST_PARTS} parts.",
    "unbookable": "This entry has no category to change.",
    "banks_account": (
        "Hearth keeps this account's balance from its bank, so nothing is added to it."
    ),
    "not_kept": "Hearth does not keep this account by hand yet.",
    "name": "Give the account a name.",
    "name-too-long": "Give the account a shorter name.",
    "where-too-long": "Say where it is in fewer words.",
    "mask": "The last digits are two to four digits.",
    "ledger_name": "That ledger name cannot be used. Choose another.",
    "not_yet": "That day has not come yet. Hearth keeps what has happened, up to today.",
    "not_ready": (
        "Hearth is still working out your books, so that was not saved. Try again in a moment."
    ),
    **{f"new_name_{why.value}": said for why, said in SAID.items()},
}
"""Every refusal an act may be told, by the engine's word, with a sentence in the app's words,
naming no path, command or setting."""


def refused(why: str) -> Decided:
    return Decided(Acted.REFUSED, refused=(why, REFUSALS[why]))


def new_name(why: Unlike) -> Decided:
    """The refusal of a name the books do not hold that hearth does not take as a new one
    (``names.check_named``), saying why in words a person can act on."""
    return refused(f"new_name_{why.value}")


UNLIKE_PROBLEMS = {problem: why for why, problem in UNLIKE.items()}
"""Each mapping form problem that is a refusal of a newly typed name, by its reason."""


def not_an_amount(currency: str | None) -> str:
    """The refusal of an amount of nothing, or one finer than `currency` is written, said from
    the currency's own places (``amounts.places``): whole yen, dollars to two places, a
    Bahraini dinar to three."""
    said = REFUSALS["not_an_amount"]
    if currency is None:
        return said
    found = places(currency)
    if found == 0:
        return f"{said[:-1]}, in whole {currency}: {currency} has no smaller unit."
    unit = "place" if found == 1 else "places"
    return f"{said[:-1]}, to at most {found} decimal {unit}, as {currency} is written."


def _refusal(error: Exception) -> Decided:
    """What a refusal of the desk's is told, every one of them of the viewer's own."""
    match error:
        case Changed():
            return Decided(Acted.CHANGED, changed=1)
        case CountChecked():
            return refused("count_checked")
        case Checked():
            return refused("checked")
        case Kept():
            return refused("bank_fact")
        case NotKeptByHand():
            return refused("not_kept")
        case NotOpen():
            return refused("not_open")
        case OtherCurrency():
            return refused("other_currency")
        case NotYet():
            return refused("not_yet")
        case NotAnAmount():
            return Decided(Acted.REFUSED, refused=("not_an_amount", not_an_amount(error.currency)))
        case TooLarge():
            return refused("too_large")
        case TooMuch():
            return refused("too_much")
        case TooManyParts():
            return refused("too_many_parts")
        case Unbookable():
            return refused("unbookable")
        case NotTheirs():
            return refused("not_yours")
        case NewName():
            return new_name(error.why)
    raise error


REFUSED = (
    Changed,
    NotYet,
    Checked,
    Kept,
    NotKeptByHand,
    NotOpen,
    OtherCurrency,
    NotAnAmount,
    TooLarge,
    TooMuch,
    TooManyParts,
    Unbookable,
    NotTheirs,
    NewName,
)


PLAIN = re.compile(r"-?[0-9]+(\.[0-9]+)?")
"""An amount as money crosses the wire: an optional minus, ASCII digits, and an optional point
and more of them. Never spaces, underscores, other digits, an exponent, or no number at all."""


def _amount(given: Given, key: str) -> Decimal | None:
    """A decimal string, as money crosses the wire; never a float or a number. Text that is not
    a plain decimal reads as no amount at all (NaN), which the desk refuses as `not_an_amount`
    once it has said whether what it names is the viewer's, never before."""
    text = text_in(given, key, LONGEST_AMOUNT)
    if text is None:
        return None
    return Decimal(text) if PLAIN.fullmatch(text) else Decimal("NaN")


def _day(given: Given, key: str) -> date | None:
    value = text_in(given, key, LONGEST_TEXT)
    if value is None:
        return None
    if not DAY.fullmatch(value):
        raise Malformed
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Malformed from None


def _version(given: Given) -> str:
    """The newest change on an entry as it was shown, which an act is bound to, as the viewer
    was told it (``hearth.told``)."""
    return token_in(given, "version")


STALE = -1
"""The version a save is bound to when the one it was shown with is not the entry's version
now: none is, so the desk refuses it as changed."""


def _told_version(now: int, around: Around) -> str:
    """The newest change on an entry, as the viewer is told it: its number and moment."""
    return told(Numbered.VERSION, now, around.teller, around.rulings.at(now))


def _shown(token: str, now: int, around: Around) -> int:
    """The version a save from what was shown is bound to: the entry's own now, if `token` is
    what the viewer is told of it, compared token to token and never decoded; else `STALE`, so
    a version from before a change, a database restored from a backup or nowhere is changed."""
    at = around.rulings.at(now)
    return now if matches(token, Numbered.VERSION, now, around.teller, at) else STALE


def _required(given: Given, key: str, longest: int) -> str:
    found = text_in(given, key, longest)
    if found is None:
        raise Malformed
    return found


WORDS = ("payee", "narration", "note")


def _words(given: Given) -> dict[str, str | None] | None:
    """Each word named, its text, or null for the original's own."""
    found: dict[str, str | None] = {}
    for field in WORDS:
        if field not in given:
            continue
        value = given[field]
        if value is not None and not (
            isinstance(value, str) and len(value) <= LONGEST_WORDS[field]
        ):
            raise Malformed
        found[field] = value
    return found or None


@dataclass(frozen=True, slots=True)
class Shared:
    """A part as the app sent it: a category by its name or one of the viewer's own accounts by
    its id, and its amount, or none for the one that takes the rest."""

    category: str | None
    account: str | None
    number: Decimal | None


def _parts(given: Given) -> list[Shared] | None:
    if "parts" not in given:
        return None
    value = given["parts"]
    if not isinstance(value, list) or not 2 <= len(value) <= MOST_PARTS:
        raise Malformed
    found: list[Shared] = []
    for part in value:
        if not isinstance(part, dict):
            raise Malformed
        only(part, frozenset({"category", "account", "amount", "rest"}))
        category = text_in(part, "category", LONGEST_TEXT)
        account = text_in(part, "account", LONGEST_ID)
        if (category is None) == (account is None):
            raise Malformed
        rest = part.get("rest", False)
        if not isinstance(rest, bool):
            raise Malformed
        number = _amount(part, "amount")
        if rest == (number is not None):
            raise Malformed
        found.append(Shared(category, account, number))
    return found


def _as_parts(desk: EntryDesk, shared: Sequence[Shared], currency: str) -> list[Part] | None:
    """The parts as the desk takes them, each account by its ledger name; None when one names
    an account that is not the viewer's, which the desk would refuse as `not_yours`."""
    parts = []
    for part in shared:
        if part.account is not None:
            account = desk.account(part.account)
            if account is None:
                return None
            parts.append(Part(account.ledger_account, part.number, currency))
        else:
            assert part.category is not None  # noqa: S101 - one of the two, read by `_parts`
            parts.append(Part(part.category, part.number, currency))
    return parts


@dataclass(frozen=True, slots=True)
class Amending:
    entry: str
    version: str
    says: str
    set: Given


_SET = frozenset({"category", "parts", *WORDS, "date", "amount", "account", "removed"})


def read_amend(given: Given) -> Amending:
    only(given, frozenset({"entry", "version", "says", "set"}))
    change = given.get("set")
    if not isinstance(change, dict) or not change:
        raise Malformed
    only(change, _SET)
    if "category" in change and "parts" in change:
        raise Malformed
    return Amending(
        _required(given, "entry", LONGEST_ID),
        _version(given),
        _required(given, "says", LONGEST_ID),
        change,
    )


def amend(view: Disclosure, asked: object, around: Around) -> Decided:
    """Change one entry on the viewer's desk, as it was shown: an entry of the ledger's, a card
    payment or one made by hand through their desk of entries, a bank's row through their
    review desk, behind one act."""
    assert isinstance(asked, Amending)  # noqa: S101 - read by `read_amend`
    desk = _desk(view, around)
    try:
        found = desk.entry(asked.entry)
    except Concealed:
        return _amend_bank(desk, _reviewing(view, around), asked, around)
    change = asked.set
    currency = _currency(found)
    category = text_in(change, "category", LONGEST_TEXT)
    shared = _parts(change)
    parts = None
    if shared is not None:
        if currency is None:
            return refused("unbookable")
        parts = _as_parts(desk, shared, currency)
        if parts is None:
            return refused("not_yours")
    facts = _facts(desk, change)
    if isinstance(facts, Decided):
        return facts
    try:
        ruling = desk.amend(
            asked.entry,
            version=_shown(asked.version, desk.version(asked.entry), around),
            says=asked.says,
            category=category,
            parts=parts,
            words=_words(change),
            facts=facts,
        )
    except REFUSED as error:
        return _refusal(error)
    except ValueError:
        return refused("not_an_account")
    return _done(Acted.AMENDED, ruling, asked.entry, around.teller)


def _amend_bank(desk: EntryDesk, reviewing: ReviewDesk, asked: Amending, around: Around) -> Decided:
    """Change a bank's row on the viewer's review desk: its booking and its words. Its day,
    amount and account are its bank's."""
    row = reviewing.item(asked.entry)
    change = asked.set
    if {"date", "amount", "account", "removed"} & change.keys():
        return refused("bank_fact")
    category = text_in(change, "category", LONGEST_TEXT)
    shared = _parts(change)
    parts = None
    if shared is not None:
        parts = []
        for part in shared:
            if part.account is not None:
                own = reviewing.own(part.account, unseen=True) or reviewing.own(part.account)
                if own is None:
                    return refused("not_yours")
                parts.append(Part(own.ledger_account, part.number, row.item.currency))
            else:
                assert part.category is not None  # noqa: S101 - one of the two
                parts.append(Part(part.category, part.number, row.item.currency))
    try:
        ruling = reviewing.amend(
            asked.entry,
            version=_shown(asked.version, reviewing.version(asked.entry), around),
            says=asked.says,
            category=category,
            parts=parts,
            words=_words(change),
        )
    except BanksAccount:
        return refused("banks_account")
    except Fixed:
        return refused("bank_fact")
    except REFUSED as error:
        return _refusal(error)
    except ValueError:
        return refused("not_an_account")
    return _done(Acted.AMENDED, ruling, asked.entry, around.teller)


def _currency(found: EntryView) -> str | None:
    bookable = found.editable.bookable
    return bookable[1] if bookable is not None else None


def _facts(desk: EntryDesk, change: Given) -> Facts | Decided | None:
    """The facts a change sets, or None where it sets none: a day, an amount, one of the
    viewer's own accounts by its id, or that the entry is left out."""
    keys = {"date", "amount", "account", "removed"} & change.keys()
    if not keys:
        return None
    removed = change.get("removed", False)
    if not isinstance(removed, bool):
        raise Malformed
    account = None
    if "account" in change:
        own = desk.account(_required(change, "account", LONGEST_ID))
        if own is None:
            return refused("not_yours")
        account = own.ledger_account
    return Facts(
        day=_day(change, "date"),
        account=account,
        number=_amount(change, "amount"),
        removed=removed,
    )


@dataclass(frozen=True, slots=True)
class Entering:
    account: str
    day: date
    number: Decimal
    category: str | None
    parts: list[Shared] | None
    words: dict[str, str | None] | None


def read_enter(given: Given) -> Entering:
    only(given, frozenset({"account", "date", "amount", "category", "parts", *WORDS}))
    category = text_in(given, "category", LONGEST_TEXT)
    parts = _parts(given)
    if (category is None) == (parts is None):
        raise Malformed
    found_day = _day(given, "date")
    number = _amount(given, "amount")
    if found_day is None or number is None:
        raise Malformed
    return Entering(
        _required(given, "account", LONGEST_ID), found_day, number, category, parts, _words(given)
    )


def enter(view: Disclosure, asked: object, around: Around) -> Decided:
    """Make an entry by hand on one of the viewer's accounts kept by hand, in its currency."""
    assert isinstance(asked, Entering)  # noqa: S101 - read by `read_enter`
    desk = _desk(view, around)
    account = desk.account(asked.account)
    if account is None:
        raise Concealed
    try:
        currency = desk.currency_of(account.ledger_account)
        parts = None
        if asked.parts is not None:
            parts = _as_parts(desk, asked.parts, currency)
            if parts is None:
                return refused("not_yours")
        ruling, entry_id = desk.enter(
            account.ledger_account,
            day=asked.day,
            number=asked.number,
            currency=currency,
            category=asked.category,
            parts=parts,
            words=asked.words,
        )
    except Kept:
        return refused("banks_account")
    except REFUSED as error:
        return _refusal(error)
    except ValueError:
        return refused("not_an_account")
    return _done(Acted.ENTERED, ruling, entry_id, around.teller)


@dataclass(frozen=True, slots=True)
class PuttingBack:
    entry: str
    version: str
    says: str


def read_put_back(given: Given) -> PuttingBack:
    only(given, frozenset({"entry", "version", "says"}))
    return PuttingBack(
        _required(given, "entry", LONGEST_ID),
        _version(given),
        _required(given, "says", LONGEST_ID),
    )


def put_back(view: Disclosure, asked: object, around: Around) -> Decided:
    """Put one entry back as the ledger had it, or a card payment as hearth booked it; an entry
    made by hand, which has no original, is taken away."""
    assert isinstance(asked, PuttingBack)  # noqa: S101 - read by `read_put_back`
    desk = _desk(view, around)
    try:
        desk.entry(asked.entry)
    except Concealed:
        # A bank's row on the viewer's review desk: back as its bank sent it, at its suggestion.
        reviewing = _reviewing(view, around)
        reviewing.item(asked.entry)
        try:
            shown = _shown(asked.version, reviewing.version(asked.entry), around)
            ruling = reviewing.put_back(asked.entry, version=shown, says=asked.says)
        except Fixed:
            return refused("bank_fact")
        except REFUSED as error:
            return _refusal(error)
        return _done(Acted.PUT_BACK, ruling, asked.entry, around.teller)
    try:
        shown = _shown(asked.version, desk.version(asked.entry), around)
        ruling = desk.put_back(asked.entry, version=shown, says=asked.says)
    except REFUSED as error:
        return _refusal(error)
    return _done(Acted.PUT_BACK, ruling, asked.entry, around.teller)


@dataclass(frozen=True, slots=True)
class Counting:
    account: str
    day: date
    number: Decimal


def read_count(given: Given) -> Counting:
    only(given, frozenset({"account", "date", "balance"}))
    found_day = _day(given, "date")
    number = _amount(given, "balance")
    if found_day is None or number is None:
        raise Malformed
    return Counting(_required(given, "account", LONGEST_ID), found_day, number)


def count(view: Disclosure, asked: object, around: Around) -> Decided:
    """Say what one of the viewer's accounts kept by hand holds at the end of a day."""
    assert isinstance(asked, Counting)  # noqa: S101 - read by `read_count`
    desk = _desk(view, around)
    account = desk.account(asked.account)
    if account is None:
        raise Concealed
    try:
        ruling = desk.count(account.ledger_account, day=asked.day, number=asked.number)
    except Kept:
        return refused("banks_account")
    except REFUSED as error:
        return _refusal(error)
    return _done(Acted.COUNTED, ruling, None, around.teller)


_NAMING = frozenset({"kind", "name", "where", "mask", "owners", "ledger_account"})


def read_name(given: Given) -> Draft:
    only(given, _NAMING)
    try:
        return Draft.of(
            _required(given, "kind", LONGEST_TEXT),
            text_in(given, "where", LONGEST_TEXT) or "",
            _required(given, "name", LONGEST_TEXT),
            text_in(given, "mask", LONGEST_TEXT) or "",
            _required(given, "owners", LONGEST_TEXT),
            text_in(given, "ledger_account", LONGEST_TEXT) or "",
        )
    except ValueError:
        # A kind of account no naming form offers.
        raise Malformed from None


def name(view: Disclosure, asked: object, around: Around) -> Decided:
    """Name an account hearth does not see, owned by the viewer alone or with the others they
    choose, as the naming page does (``disclosure.naming``)."""
    assert isinstance(asked, Draft)  # noqa: S101 - read by `read_name`
    namer = view.namer(around.conn)
    # Owners the naming page would not offer are no one's to name for: missing, before
    # anything is said of the name.
    if asked.owners not in {choice.key for choice in namer.owner_choices()}:
        raise Concealed
    checked = namer.check(asked)
    if checked.wrong is not None:
        return refused(checked.wrong.value)
    if checked.problem in UNLIKE_PROBLEMS:
        return new_name(UNLIKE_PROBLEMS[checked.problem])
    if checked.problem is not None:
        return refused("ledger_name")
    try:
        named = namer.name(checked, now=around.clock())
    except NotTheirsToName:
        raise Concealed from None
    return Decided(Acted.NAMED, account=named.id)


def _done(outcome: Acted, ruling: Ruling, entry: str | None, viewer: Viewer) -> Decided:
    return Decided(outcome, told(Numbered.RULING, ruling.id, viewer, ruling.at), 1, entry=entry)


@dataclass(frozen=True, slots=True)
class Act:
    """One act the app may make on an entry: how to read what it was given, and how to make it
    through the viewer's own desk."""

    read: Callable[[Given], object]
    make: Callable[[Disclosure, object, Around], Decided]
    changes_books: bool = True


ACTS: Mapping[str, Act] = {
    "amend": Act(read_amend, amend),
    "enter": Act(read_enter, enter),
    "put_back": Act(read_put_back, put_back),
    "count": Act(read_count, count),
    "name_account": Act(read_name, name),
}
"""Every act the app may make on an entry or an account kept by hand, by the name it asks
with."""


def undo(view: Disclosure, token: str, around: Around) -> Decided:
    """Take back one of the viewer's own changes to an entry on their desk, named by the token
    they were told of it, resolved against their own rulings alone."""
    desk = _desk(view, around)
    ruling = resolve(token, Numbered.RULING, desk.own_rulings(), around.teller)
    if ruling is None:
        raise Concealed
    desk.undo(ruling)
    return Decided(Acted.UNDONE, rows=1)
