"""Reading the rows an import left for review.

Every imported transaction is in the ledger. One nobody has checked is a `!` entry, as
beancount_nextgen writes them, whose first posting is the bank's and whose second balances it
against the proposed account, or against `Equity:Review:Unresolved` when nothing could be
proposed (`Equity:Review:TransferPending` for one side of a transfer whose other side is
missing). Metadata carries the row's `review-id`, `review-group`, `model-confidence` and
`source`. Together they are the pile: every row a member may review, whether or not anyone has.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from beancount.core.amount import Amount
from beancount.core.data import Directive, Transaction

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


def read_pile(entries: Iterable[Directive]) -> list[PileItem]:
    """Every review row in `entries`, refusing one that cannot be ruled on durably."""
    items: list[PileItem] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Transaction) or entry.flag != "!":
            continue
        where = _location(entry)
        review_id = entry.meta.get("review-id")
        group = entry.meta.get("review-group")
        if not isinstance(review_id, str) or not review_id:
            raise ValueError(f"{where}: a set-aside entry has no review-id to key a ruling to")
        if not isinstance(group, str) or not group:
            raise ValueError(f"{where}: set-aside entry {review_id} has no review-group")
        if review_id in seen:
            raise ValueError(f"{where}: review id {review_id} appears twice in the pile")
        seen.add(review_id)
        if len(entry.postings) != 2:
            raise ValueError(f"{where}: set-aside entry {review_id} must have exactly two postings")
        bank, proposal = entry.postings
        units = bank.units
        if not isinstance(units, Amount) or not isinstance(units.number, Decimal):
            raise ValueError(f"{where}: set-aside entry {review_id} has no amount")
        confidence = entry.meta.get("model-confidence")
        source = entry.meta.get("source")
        items.append(
            PileItem(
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
                location=where,
                transfer=proposal.account == TRANSFER_PENDING,
                reason=reasons.read(entry.meta),
                bank=_text(entry.meta.get(BANK)),
                plain=_text(entry.meta.get(PLAIN)) or None,
                formerly=tuple((_text(entry.meta.get(FORMERLY)) or "").split()),
                alike=tuple((_text(entry.meta.get(ALIKE)) or "").split()),
                interchangeable=tuple((_text(entry.meta.get(INTERCHANGEABLE)) or "").split()),
            )
        )
    return items
