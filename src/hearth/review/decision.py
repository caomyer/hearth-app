"""What the rulings on a row make of it: still unreviewed, reviewed against an account, or
rejected.

Precedence, as beancount_nextgen's: a ruling on the row itself wins over a ruling on its group,
and among rulings of the same kind the later one wins. An accept is bound to the proposal its
author saw: a row whose proposal has changed since is unreviewed again until someone looks.
A row ruling that leaves the row unreviewed, a reopen or an accept of a since-changed proposal,
wins only over earlier group rulings: a later group ruling decides the row.

Every ruling is bound to what its row said when it was made: which account, which day, how
much (``hearth.review.ids.says``). A bank revises a transaction it sent, and a member's decision
about the row as it was is not a decision about the row as it is: booking a charge against
Groceries says nothing about the same charge at three times the amount, and "this is not a
transaction" says nothing about one that has since moved a month. Keeping the ruling would book
the revised row as checked when nobody checked it, and dropping it would lose the decision
without a word, so neither is done: the ruling stops deciding the row, which is unreviewed again
and says why, and the member decides it afresh. The ruling stays on record, so the history of
what was decided is kept.

This module knows nothing of who may rule, so the books can apply decisions without reaching
the access policy; ``hearth.review.desk`` and ``hearth.disclosure`` decide whose rulings count.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from hearth.review.pile import PileItem
from hearth.review.rulings import BOOKING, Action, Covered, Part, Ruling, Scope, Words, standing


class State(StrEnum):
    UNREVIEWED = "unreviewed"
    """In the books at its proposed account, flagged `!`: nobody has checked it."""
    REVIEWED = "reviewed"
    """In the books at the account a member chose or accepted, flagged `*`."""
    REJECTED = "rejected"
    """Not a transaction: a member ruled that it books nothing."""


@dataclass(frozen=True, slots=True)
class Decision:
    state: State
    account: str | None
    """The account the row is reviewed against; `None` unless it is reviewed."""
    ruling: Ruling | None
    reason: str | None
    """Why an unreviewed row is unreviewed, in a sentence."""
    parts: tuple[tuple[str, Decimal], ...] = ()
    """For a row reviewed as a split, each part's account and its share of the row's amount,
    in the row's own sign, the rest worked out: they add up to the row's amount exactly."""
    words: Words | None = None
    """The words a member gave the row, its payee, description and note, each its text or
    None for the bank's or the ledger's own; None when nobody gave it any. Words are their own
    decision beside how the row is booked, and stand whether it is reviewed or not."""
    worded: Ruling | None = None
    """The ruling whose words those are."""

    def set_aside(self, reason: str) -> Decision:
        """This decision, with how it books the row set aside and the row unreviewed at its
        proposal, saying why; its words stand."""
        return replace(self, state=State.UNREVIEWED, account=None, parts=(), reason=reason)


UNRULED = Decision(State.UNREVIEWED, None, None, "nobody has ruled on it")
SET_ASIDE = "a decision on it was set aside: it moves money on an account that is not yours"
"""Why a row waits whose every ruling on record would change it otherwise than its author may
(``desk.may_change``): one recorded before that rule, or round the desk."""
SET_ASIDE_DECISION = Decision(State.UNREVIEWED, None, None, SET_ASIDE)
UNMATCHED = (
    "its bank was connected again, and it could not be told for sure from what was decided"
    " before, so it is asked afresh"
)
"""Why a row of a bank connected again waits that could be any of several rows decided
before (``booking.succession``): it keeps none of their decisions, rather than a guess."""
UNMATCHED_DECISION = Decision(State.UNREVIEWED, None, None, UNMATCHED)
PROPOSAL_CHANGED = "the import's proposal has changed since it was accepted"
REOPENED = "a decision on it was taken back"
REVISED = "its bank has changed it since it was reviewed"
REDESCRIBED = "its bank has changed how it describes it since it was accepted"
"""Why an accepted row is unreviewed again when the bank's category for it has changed: what
the member accepted may have rested on how the bank described it, whatever is suggested now."""


KEPT_OFF = "it was moved onto an account whose balance its bank decides now"
"""Why a row a ruling would move onto a carried account is unreviewed (`guarded`)."""

KEPT_IN = "it was excluded, but its bank counts it in the balance it reports now"
"""Why a row of a carried account that a ruling would leave out is unreviewed (`guarded`)."""


def guarded(item: PileItem, decision: Decision, carried: Collection[str]) -> Decision:
    """`decision`, unless it would put on an account carried on from the imported base a
    posting its bank never sent, or take one of its bank's rows away: then the row is
    unreviewed, at its proposal, and says why.

    A carried account's balance is asserted against exactly the rows its bank sent and its
    difference with the base, so no ruling may move another row onto it or reject one of its
    own. Review refuses both as they are asked for; this keeps it so for every ruling on
    record however it comes to decide, as one superseded that decides again once its bank
    revises the row, so no recompute fails because of carrying (``docs/books.md``)."""
    onto = {decision.account, *(account for account, _ in decision.parts)}
    moved = any(a in carried and a != item.account for a in onto if a is not None)
    if decision.state is State.REVIEWED and moved:
        return decision.set_aside(KEPT_OFF)
    if decision.state is State.REJECTED and item.account in carried:
        return decision.set_aside(KEPT_IN)
    return decision


def decide(item: PileItem, rulings: Iterable[Covered], formerly: Iterable[str] = ()) -> Decision:
    """The decision `rulings` (oldest first, all covering the row) make for `item`.

    `formerly` are the accounts the row's account was called before hearth carried it on from
    the base (``RulingStore.formerly``): a ruling made on the row as it was booked there is
    bound to the same row of the same bank account, so it holds as long as nothing else it
    said has changed.

    A ruling an undo withdrew decides nothing, and nor does the withdrawal itself
    (``rulings.standing``): whatever decided before the withdrawn ruling decides again, and a
    row no ruling decides any more waits, saying a decision on it was taken back."""
    said = item.said(formerly)
    kept, withdrawals = standing(rulings)
    decision = _decided(item, [c for c in kept if c.ruling.action in BOOKING], said)
    if decision is UNRULED and withdrawals:
        # Every decision on it was taken back: it waits, and says so.
        decision = Decision(State.UNREVIEWED, None, withdrawals[-1].ruling, REOPENED)
    worded = _worded(kept, said)
    if worded is None:
        return decision
    return replace(decision, words=worded.words, worded=worded.ruling)


def _worded(kept: Iterable[Covered], said: frozenset[str]) -> Covered | None:
    """The latest ruling still standing that sets the row's words, while the row says what it
    said when they were set: words about a row its bank has since revised are not words about
    it as it is, as no ruling is (rule 3)."""
    found = [c for c in kept if c.words is not None and c.ruling.scope is Scope.ROW]
    if not found:
        return None
    latest = found[-1]
    return latest if latest.says is None or latest.says in said else None


def _decided(item: PileItem, rulings: Iterable[Covered], said: frozenset[str]) -> Decision:
    """What the rulings that still stand on `item` decide, by the precedence above."""
    latest: dict[Scope, Covered] = {}
    for covered in rulings:
        latest[covered.ruling.scope] = covered
    row, group = latest.get(Scope.ROW), latest.get(Scope.GROUP)
    if row is not None:
        decision = _apply(item, row, said)
        if (
            decision.state is not State.UNREVIEWED
            or group is None
            or group.ruling.id < row.ruling.id
        ):
            return decision
    if group is None:
        return UNRULED
    return _apply(item, group, said)


def _apply(item: PileItem, covered: Covered, said: frozenset[str]) -> Decision:
    ruling, accepted = covered.ruling, covered.accepted
    if ruling.action is Action.REOPEN:
        return Decision(State.UNREVIEWED, None, ruling, REOPENED)
    if covered.says is not None and covered.says not in said:
        return Decision(State.UNREVIEWED, None, ruling, REVISED)
    if ruling.action is Action.REJECT:
        return Decision(State.REJECTED, None, ruling, None)
    if ruling.action is Action.ACCOUNT:
        return Decision(State.REVIEWED, ruling.account, ruling, None)
    if ruling.action is Action.SPLIT:
        parts = None if covered.damaged else split(item.amount, covered.parts, item.currency)
        if parts is None:
            return Decision(State.UNREVIEWED, None, ruling, NOT_SPLIT)
        return Decision(State.REVIEWED, None, ruling, None, parts=parts)
    if not _holds(item, covered):
        redescribed = item.bank is not None and covered.bank is not None
        return Decision(
            State.UNREVIEWED, None, ruling, REDESCRIBED if redescribed else PROPOSAL_CHANGED
        )
    return Decision(State.REVIEWED, accepted, ruling, None)


def _holds(item: PileItem, covered: Covered) -> bool:
    """Whether an accept still decides `item`, booking it where it was accepted.

    For a row hearth booked from a bank (`PileItem.bank`), while the bank's own inputs to it
    are what they were: what it says, which every ruling is bound to, and the bank's category,
    recorded with the accept. What hearth learned since, from the household's decisions, its
    ledger or who owns what, may change what the row would suggest now, never what a member
    decided for it. An accept recorded before the bank's category was kept holds while the
    bank's category alone still names the account it accepted, as it always did. For any other
    row, such as one an imported ledger set aside, while it still proposes the account."""
    if item.bank is not None:
        if covered.bank is not None:
            return covered.bank == item.bank
        return item.plain == covered.accepted
    return item.proposed == covered.accepted


NOT_SPLIT = "its parts no longer add up to its amount"
"""Why a split that cannot be laid as recorded is unreviewed (`split`)."""


CENTS = -2
"""The finest a share may always be written: to the cent, however a bank writes the row's own
amount, as a bank sends 2000 for 2000.00."""


def written(number: Decimal, places: int | None) -> Decimal:
    """`number` as the books write an amount of a currency written to `places`: padded to
    them where it was written more coarsely, as -1.1 is -1.10 of a two-place currency and
    -1E+1 is -10.00, so the books file never says less than its currency does; kept as it is
    where it is as fine or finer, and as it is where the currency's places are not known.
    The one rule both desks and the recompute write a member's amount by."""
    if places is None or places < 0:
        return number
    exponent = number.as_tuple().exponent
    if not isinstance(exponent, int) or exponent <= -places:
        return number
    return number.quantize(Decimal(1).scaleb(-places))


def finest(amount: Decimal, places: int | None = None) -> int:
    """The exponent of the finest share a row of `amount` splits into: to the cent, or as
    finely as the bank wrote the amount itself where that is finer, and never finer than
    that, so no share is written to more places than the row could ever hold."""
    if places is not None:
        # As finely as the books write the currency, which may be coarser than a cent.
        return -places
    exponent = amount.as_tuple().exponent
    return min(exponent, CENTS) if isinstance(exponent, int) else CENTS


def split(
    amount: Decimal, parts: Sequence[Part], currency: str, places: int | None = None
) -> tuple[tuple[str, Decimal], ...] | None:
    """Each of `parts` with its share of `amount`, in `currency`, the one that takes the rest
    worked out as what the others leave; None unless there is exactly one such part, every
    part is in `currency` with a finite share no finer than `finest` allows,
    every share is of the same sign as `amount` and none is zero, so the shares add up to
    `amount` exactly and each is part of it, written as the row's own amount is."""
    if sum(1 for part in parts if part.number is None) != 1 or amount == 0:
        return None
    finest_places = finest(amount, places)
    for part in parts:
        if part.currency != currency:
            return None
        number = part.number
        if number is None:
            continue
        exponent = number.as_tuple().exponent
        if not number.is_finite() or not isinstance(exponent, int):
            return None
        if exponent < finest_places:
            return None
    rest = amount - sum((p.number for p in parts if p.number is not None), Decimal(0))
    shares = tuple((p.account, rest if p.number is None else p.number) for p in parts)
    if any(share == 0 or (share > 0) != (amount > 0) for _, share in shares):
        return None
    return shares


NOT_OPEN = "the account it was booked to is not open on its day in the books"
"""Why a row decided onto an account the books cannot post it to is unreviewed (`postable`)."""

type Opens = Mapping[str, tuple[date, date | None, frozenset[str] | None]]


def postable(
    item: PileItem, decision: Decision, opens: Opens, *, unknown_is_open: bool = False
) -> Decision:
    """`decision`, unless it books the row to an account the books do not hold open on the
    row's day in its currency: then the row is unreviewed, at its proposal, and says why.

    An accept holds through whatever hearth learns, and a ledger imported since may close or
    restrict the account it booked; laying it there anyway would fail the recompute, so the row
    is asked again instead (``docs/books.md``). With `unknown_is_open`, an account `opens` does
    not name is taken to be open, as for a desk whose books have not yet opened a category a
    member has just named."""
    if decision.state is not State.REVIEWED:
        return decision
    booked = [decision.account] if decision.account is not None else []
    booked += [account for account, _ in decision.parts]
    for account in booked:
        if account == item.proposed:
            continue
        found = opens.get(account)
        if found is None:
            if unknown_is_open:
                continue
            return decision.set_aside(NOT_OPEN)
        opened, closed, currencies = found
        if not (
            opened <= item.date
            and (closed is None or item.date <= closed)
            and (currencies is None or item.currency in currencies)
        ):
            return decision.set_aside(NOT_OPEN)
    return decision
