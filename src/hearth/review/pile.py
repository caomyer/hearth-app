"""Reading the rows an import left for review.

Every imported transaction is in the ledger. One nobody has checked is a `!` entry, as
beancount_nextgen writes them, whose first posting is the bank's and whose second balances it
against the proposed account, or against `Equity:Review:Unresolved` when nothing could be
proposed (`Equity:Review:TransferPending` for one side of a transfer whose other side is
missing). Metadata carries the row's `review-id`, `review-group`, `model-confidence` and
`source`. Together they are the pile: every row a member may review, whether or not anyone has.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from beancount.core.amount import Amount
from beancount.core.data import Directive, Posting, Transaction

from hearth.review import ids, reasons
from hearth.review.reasons import Reason

UNRESOLVED = "Equity:Review:Unresolved"
"""Where a row sits when nothing could be proposed. Never an account anyone chose."""

TRANSFER_PENDING = "Equity:Review:TransferPending"
"""Where one side of a transfer sits while its other side is not in the books: a card payment
whose bank row, or card row, nothing pairs with (``hearth.plaid.pairing``). Never an account
anyone chose either, so accepting the row as proposed cannot settle it."""

WAITING = frozenset({UNRESOLVED, TRANSFER_PENDING})
"""The accounts a row balances against while it waits for a member to say where it belongs."""

LEDGER_BANK = "Equity:Ledger-Bank-Difference"
"""What a carried account's reconciling entry balances against: the difference between what
the imported ledger says the account held at its cut-over and what its bank's balance says it
held then (``hearth.plaid.opening.Carrying``). Not a category and not a place a row waits: a
member confirms the difference by accepting it, and it stays there, checked."""

RECONCILING = "Where the imported ledger and the bank disagree"
"""The review group of a carried account's reconciling entry: its own kind of row, one per
account, which a member confirms one at a time, never as a group (``desk.one_decision``)."""


class Moved(StrEnum):
    """What kind of move a row is whose other side hearth does not see: money that left or
    reached a connected account for another account, which the row does not name. What
    settles one is saying where it went, not what it was for."""

    CARD = "card"
    """One side of a card payment that nothing pairs with."""
    TRANSFER = "transfer"
    """A transfer the bank sent with no other side: to savings elsewhere, from a person."""
    LOAN = "loan"
    """A loan payment, or a loan paid out."""


@dataclass(frozen=True, slots=True)
class PileItem:
    """One review row, as the import proposed it."""

    review_id: str
    group: str
    date: date
    account: str
    amount: Decimal
    currency: str
    payee: str | None
    narration: str
    proposed: str | None
    confidence: Decimal | None
    source: str | None
    location: str
    transfer: bool = False
    """One side of a transfer whose other side is not in the books (`TRANSFER_PENDING`): what
    settles it is that other side arriving, not a category."""
    reason: Reason | None = None
    """Why it is suggested as it is, or why nothing is, in words (``hearth.proposals``)."""
    bank: str | None = None
    """For a row hearth booked from a bank, what the bank says its category is, "" for none:
    the bank's own input to its suggestion, which an accept is bound to (``review.decision``).
    None for a row anything else wrote."""
    plain: str | None = None
    """For a row hearth booked from a bank, the account the bank's category alone names
    (``booking.proposal``), which an accept recorded before `bank` was kept is bound to."""
    formerly: tuple[str, ...] = ()
    """For a row of a bank connected again, the review ids the same transaction was sent
    under before (``booking.succession``): the rulings on them decide it too."""
    alike: tuple[str, ...] = ()
    """For a row of a bank connected again that could be any of several rows sent before, and
    so is none of them, those rows' review ids."""
    interchangeable: tuple[str, ...] = ()
    """For a row held as one of several rows sent before that nothing tells apart, the same
    day, amount, currency and description, all of their review ids: it keeps what was decided
    only where they were all decided alike (``desk.resolve``)."""

    @property
    def says(self) -> str:
        """What the row says, as a ruling on it is bound to it (`ids.says`)."""
        return ids.says(self.account, self.date, self.amount, self.currency)

    def said(self, formerly: Iterable[str] = ()) -> frozenset[str]:
        """What the row says (`says`), and what it said on each account it was booked on
        before it was carried on from the base, `formerly`: the same row of the same bank
        account, as a ruling made then is bound to it (``RulingStore.formerly``)."""
        return frozenset(
            {
                self.says,
                *(ids.says(a, self.date, self.amount, self.currency) for a in formerly),
            }
        )

    @property
    def reconciling(self) -> bool:
        """Whether it is a carried account's reconciling entry (`LEDGER_BANK`)."""
        return self.proposed == LEDGER_BANK


BANK = "review-bank"
"""Where a row hearth booked from a bank keeps the bank's category, "" for none."""
FORMERLY = "review-formerly"
"""Where a row of a bank connected again keeps the review ids it was sent under before."""
ALIKE = "review-alike"
"""Where it keeps those it could be, but is not told apart from."""
INTERCHANGEABLE = "review-interchangeable"
"""Where a row held as one of several rows nothing tells apart keeps all of them."""
PLAIN = "review-plain"
"""Where it keeps the account the bank's category alone names, "" for none."""


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _location(entry: Transaction) -> str:
    return f"{entry.meta.get('filename', '?')}:{entry.meta.get('lineno', '?')}"


def _file(entry: Transaction) -> str:
    """The name of the ledger file an entry is in, never its folder nor its line: a line moves
    with entries above it that the person told of it may not see."""
    return str(entry.meta.get("filename", "?")).replace("\\", "/").rsplit("/", 1)[-1]


class Cause(StrEnum):
    """Why Review cannot hold a `!` entry keyed for review."""

    NO_GROUP = "no_group"
    TWICE = "twice"
    POSTINGS = "postings"
    NO_AMOUNT = "no_amount"
    NO_MONEY = "no_money"


class Unreadable(ValueError):  # noqa: N818 - it names what a row is, as `Concealed` does
    """A `!` entry keyed for review that cannot be ruled on durably, and why."""

    def __init__(self, message: str, cause: Cause) -> None:
        super().__init__(message)
        self.cause = cause


@dataclass(frozen=True, slots=True)
class Unheld:
    """A `!` entry of the household's own ledger keyed for review that Review does not hold:
    it stays in the books as it is written, not reviewed, and its reviewers are told why, by
    what they can see of it, never its line (`hearth.disclosure`)."""

    file: str
    """Its ledger file's name alone."""
    date: date
    payee: str | None
    narration: str
    amount: Decimal | None
    """Its first posting's, as a review row's is its bank's; None where it has none."""
    currency: str | None
    account: str | None
    """The account of its first posting: whose it is, and who is told of it."""
    cause: Cause
    postings: int
    twin: str | None = None
    """For `Cause.TWICE`, the account of the entry Review holds by the same review id."""
    ruled: bool = False
    """Whether a decision on record about it is no longer applied, as Review cannot hold it."""


def read_pile(entries: Iterable[Directive]) -> list[PileItem]:
    """Every review row in `entries`, refusing one that cannot be ruled on durably."""
    items: list[PileItem] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Transaction) or entry.flag != "!":
            continue
        item = _item(entry)
        if item.review_id in seen:
            raise Unreadable(
                f"{_location(entry)}: review id {item.review_id} appears twice in the pile",
                Cause.TWICE,
            )
        seen.add(item.review_id)
        items.append(item)
    return items


EVERYONE = frozenset({"*"})
"""Who reviews an account when nobody says: everyone, so two entries with one review id are
always one too many."""


def held_pile(
    entries: Iterable[Directive],
    reviewers: Callable[[str], frozenset[str]] | None = None,
) -> tuple[list[tuple[PileItem, Transaction]], list[tuple[Unheld, Transaction]]]:
    """Every review row in `entries` Review can hold, with its entry, and every one it cannot,
    with why. None stops anything: an entry Review cannot hold is in the books as written.

    One review id names one row on any member's desk. Two entries with one id are both held
    where nobody reviews both (`reviewers` of their first postings' accounts), as each is on
    its own reviewers' desk alone and a ruling counts only while its author may review the row
    (``review.desk.resolve``); so no entry of another member's can take a row off anyone's
    desk. Where somebody reviews both, the one more people review is held, then the earlier,
    and the other is not."""
    review = reviewers or (lambda _: EVERYONE)
    found: list[tuple[PileItem, Transaction]] = []
    unheld: list[tuple[Unheld, Transaction]] = []
    for entry in entries:
        if not isinstance(entry, Transaction) or entry.flag != "!":
            continue
        try:
            found.append((_item(entry), entry))
        except Unreadable as refused:
            unheld.append((unheld_of(entry, refused.cause), entry))
    by_id: dict[str, list[int]] = {}
    for at, (item, _) in enumerate(found):
        by_id.setdefault(item.review_id, []).append(at)

    def who(item: PileItem) -> frozenset[str]:
        return review(item.account) or frozenset({f"nobody:{item.account}"})

    dropped: set[int] = set()
    for places in by_id.values():
        if len(places) == 1:
            continue
        order = sorted(places, key=lambda at: (-len(who(found[at][0])), at))
        kept: list[int] = []
        for at in order:
            twin = next((k for k in kept if who(found[k][0]) & who(found[at][0])), None)
            if twin is None:
                kept.append(at)
                continue
            dropped.add(at)
            item, entry = found[at]
            unheld.append((unheld_of(entry, Cause.TWICE, twin=found[twin][0].account), entry))
    return [pair for at, pair in enumerate(found) if at not in dropped], unheld


def unheld_of(
    entry: Transaction, cause: Cause, *, twin: str | None = None, ruled: bool = False
) -> Unheld:
    first = entry.postings[0] if entry.postings else None
    units = first.units if first is not None else None
    number = units.number if isinstance(units, Amount) else None
    return Unheld(
        file=_file(entry),
        date=entry.date,
        payee=entry.payee,
        narration=entry.narration or "",
        amount=number if isinstance(number, Decimal) else None,
        currency=units.currency if isinstance(units, Amount) else None,
        account=first.account if first is not None else None,
        cause=cause,
        postings=len(entry.postings),
        twin=twin,
        ruled=ruled,
    )


def loose(entry: Transaction) -> PileItem | None:
    """What `entry` would be as a review row, read as loosely as a ruling on it could be found
    by: its review id, its first posting as its bank's and its second as where it went, for
    asking whether a decision on record named it; None where it has no review id or amount."""
    review_id = entry.meta.get("review-id")
    if not isinstance(review_id, str) or not review_id or not entry.postings:
        return None
    bank = entry.postings[0]
    units = bank.units
    if not isinstance(units, Amount) or not isinstance(units.number, Decimal):
        return None
    proposal = entry.postings[1] if len(entry.postings) > 1 else bank
    group = entry.meta.get("review-group")
    return _made(entry, review_id, group if isinstance(group, str) else "", bank, proposal)


def _item(entry: Transaction) -> PileItem:
    """The review row `entry` is, or why it cannot be one."""
    where = _location(entry)
    review_id = entry.meta.get("review-id")
    group = entry.meta.get("review-group")
    if not isinstance(review_id, str) or not review_id:
        raise Unreadable(
            f"{where}: a set-aside entry has no review-id to key a ruling to", Cause.NO_GROUP
        )
    if not isinstance(group, str) or not group:
        raise Unreadable(
            f"{where}: set-aside entry {review_id} has no review-group", Cause.NO_GROUP
        )
    if len(entry.postings) != 2:
        raise Unreadable(
            f"{where}: set-aside entry {review_id} must have exactly two postings",
            Cause.POSTINGS,
        )
    bank, proposal = entry.postings
    units = bank.units
    if not isinstance(units, Amount) or not isinstance(units.number, Decimal):
        raise Unreadable(f"{where}: set-aside entry {review_id} has no amount", Cause.NO_AMOUNT)
    return _made(entry, review_id, group, bank, proposal)


def _made(
    entry: Transaction, review_id: str, group: str, bank: Posting, proposal: Posting
) -> PileItem:
    units = bank.units
    assert isinstance(units, Amount)  # noqa: S101 - read by `_item` or `loose`
    assert isinstance(units.number, Decimal)  # noqa: S101 - so
    confidence = entry.meta.get("model-confidence")
    source = entry.meta.get("source")
    return PileItem(
        review_id=review_id,
        group=group,
        date=entry.date,
        account=bank.account,
        amount=units.number,
        currency=units.currency,
        payee=entry.payee,
        narration=entry.narration or "",
        proposed=None if proposal.account in WAITING else proposal.account,
        confidence=confidence if isinstance(confidence, Decimal) else None,
        source=source if isinstance(source, str) else None,
        location=_location(entry),
        transfer=proposal.account == TRANSFER_PENDING,
        reason=reasons.read(entry.meta),
        bank=_text(entry.meta.get(BANK)),
        plain=_text(entry.meta.get(PLAIN)) or None,
        formerly=tuple((_text(entry.meta.get(FORMERLY)) or "").split()),
        alike=tuple((_text(entry.meta.get(ALIKE)) or "").split()),
        interchangeable=tuple((_text(entry.meta.get(INTERCHANGEABLE)) or "").split()),
    )


def asked_pile(
    entries: Iterable[Directive],
    decide: Callable[[Sequence[PileItem]], Mapping[str, Any]],
    a_row: Callable[[Transaction], bool],
    reviewers: Callable[[str], frozenset[str]] | None = None,
    *,
    stands: Callable[[Any], bool] | None = None,
) -> tuple[list[PileItem], list[Unheld], dict[tuple[str, str], Any]]:
    """The one definition of the review rows Review holds and asks about, used wherever the
    pile is read for the books (``hearth.books``) or for what rulings rest on
    (``hearth.matching``): every row `held_pile` holds, each with its decision (`decide`),
    keyed by its review id and its bank's account, as two rows may share an id on different
    reviewers' desks; but a row that moves no money a row can say (`a_row`), which no screen
    shows, only while a decision on record stands on it, as Review then holds it as before:
    nobody's decision stops applying. Every other row is not held, with why; one Review
    cannot hold any more that a decision on record named says that decision is no longer
    applied. `stands` says whether a decision rests on anything a member recorded (`_stands`
    unless told, for a decision; a caller that asks only what rulings cover says its own)."""
    rests = stands or _stands
    pairs, unheld = held_pile(entries, reviewers)
    decided: dict[tuple[str, str], Any] = {}
    # One review id names one row a call, so rows that share one are decided apart.
    layers: list[list[PileItem]] = []
    for item, _ in pairs:
        layer = next((x for x in layers if all(i.review_id != item.review_id for i in x)), None)
        if layer is None:
            layers.append(layer := [])
        layer.append(item)
    for layer in layers:
        found = decide(layer)
        for item in layer:
            if item.review_id in found:
                decided[item.review_id, item.account] = found[item.review_id]
    held: list[PileItem] = []
    for item, entry in pairs:
        decision = decided.get((item.review_id, item.account))
        if a_row(entry) or rests(decision):
            held.append(item)
        else:
            decided.pop((item.review_id, item.account), None)
            unheld.append((unheld_of(entry, Cause.NO_MONEY), entry))
    # Whether a decision on record named a row Review cannot hold any more: then the person
    # is told it no longer applies, and why.
    told: list[Unheld] = []
    for gone, entry in unheld:
        named = loose(entry) if gone.cause is not Cause.TWICE else None
        ruled = named is not None and rests(decide([named]).get(named.review_id))
        told.append(replace(gone, ruled=ruled))
    return held, told, decided


def _stands(decision: Any) -> bool:
    """Whether a decision rests on anything a member recorded: a ruling, or their words."""
    return decision is not None and (
        getattr(decision, "ruling", None) is not None
        or getattr(decision, "worded", None) is not None
    )
