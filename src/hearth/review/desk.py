"""One member's review desk: their unreviewed rows, grouped, and the rulings they make on them.

Who may review a row is not decided here. The desk is handed the household's access policy as
`may_review(member, owners)` and asks it about every row, for the member at the desk and for
the author of every ruling, so a ruling made by someone who has since stopped owning an account
no longer decides that account's rows. A row on an account nobody owns is reviewed by nobody.

A row the member may not review behaves exactly like a row that does not exist: both raise
`Concealed`, so the desk never reveals what is on anyone else's pile, not even a count.

A row may be moved to any spending or income category, but to a balance-sheet account only
when the books hold it open on the row's day and the policy, handed over as
`may_move_to(owners)` for the member at the desk, lets them feed it: one of their own. Anything
else, an equity account included, is refused with `NotTheirs`, which says the same whether the
account is someone else's or nobody's, so the desk cannot be used to learn another member's
account names.

An account a member named that hearth does not see (``hearth.accounts.name_account``) is open
on every row's day by construction (``hearth.ownbooks``), so it takes a moved row as soon as it
is named, before the books are next recomputed.

An account whose balance its bank reports is the bank's to fill, not a ruling's: the books
assert that balance (``hearth.plaid.opening``), so a row moved into it, or one of its own rows
ruled not a transaction, would leave the books disagreeing with the bank, and every member's
figures would wait on it. That holds as much while the assertion waits on a sync that can
clear it (``opening.PASSING``) as once it is in the books, since a ruling made meanwhile would
be there when it is. So such an account, one of `banks`, is never a move target
(`BanksAccount`), and its rows are never rejected (`BanksRow`); either refusal is about an
account of the member's own, so it names nothing they could not see. A transfer between two
connected accounts needs no ruling: pairing books it once. A brokerage account is one of
them, its cash what its brokerage reports. An account a household keeps by hand, or one whose
balance is never its bank's to assert, still takes a moved row.

Every accept is bound to what its author was shown. A page sends back each row it showed with
the account it proposed then, and the desk accepts a row only while it is still waiting and
still proposes that account, so a proposal that changed between the page and the click is never
accepted unseen. Accepting a group records, row by row, the account each row proposed then
(``hearth.review.decision``): a row whose proposal changes later is unreviewed again, and a row
the import had nothing to propose for is never covered.

A row whose other side hearth does not see (`ItemView.one_sided`) is settled by saying where
the money went, not by a category, and is answered a group at a time (``hearth.review.where``):
`move_group` moves every row a page showed onto one account, each bound to what it said then,
as a group accept is, and a row unlike the rest of its group is answered alone (`set_account`).
Where rows like one were said to have gone into an account of the member's own, the desk
proposes it for the next (`learned`).
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from functools import cached_property

from beancount.core.amount import Amount
from beancount.core.data import Directive, Posting, Transaction

from hearth import printed
from hearth.accounts import Account
from hearth.amounts import typed, written
from hearth.clock import Clock
from hearth.db import storable
from hearth.disclosure import Concealed
from hearth.members import MemberId
from hearth.names import check_named, labelled, last_part
from hearth.review.decision import (
    NOT_OPEN,
    SET_ASIDE_DECISION,
    UNMATCHED_DECISION,
    UNRULED,
    Decision,
    State,
    decide,
    guarded,
    postable,
    split,
)
from hearth.review.hand import COUNTED, DIFFERENCE
from hearth.review.history import BROUGHT_BACK, MOVED_AWAY, Change, Said, Value, changed
from hearth.review.leaves import Leave
from hearth.review.leaves import TakenBack as LeaveTakenBack
from hearth.review.overlay import reviewed
from hearth.review.pile import UNRESOLVED, Moved, PileItem
from hearth.review.proof import Checks
from hearth.review.reasons import WORDS as REASON_WORDS
from hearth.review.rulings import (
    BOOKING,
    FINEST,
    Action,
    Covered,
    Part,
    Ruling,
    RulingStore,
    Scope,
    Stale,
    TakenBack,
    Words,
    amount_of,
    check_account,
    standing,
)
from hearth.review.rulings import WORDS as WORD_FIELDS

__all__ = [
    "Acceptance",
    "BanksAccount",
    "BanksRow",
    "Decision",
    "GroupView",
    "ItemView",
    "Learned",
    "Left",
    "Moved",
    "NotOneDecision",
    "NotOpen",
    "NotShared",
    "NotTheirs",
    "ReviewDesk",
    "State",
    "Step",
    "Unanswered",
    "one_decision",
    "resolve",
]

type MayReview = Callable[[MemberId, Collection[MemberId]], bool]
"""The access policy's answer to: may this member review rows on an account these own?"""

type MayAmend = Callable[[MemberId, Collection[Collection[MemberId]]], bool]
"""The access policy's answer to: may this member change an entry whose accounts are owned by
each of these (``access.may_amend``)?"""

type MayMoveTo = Callable[[Collection[MemberId]], bool]
"""The access policy's answer to: may the member at the desk move a row into an account these
own?"""

FREE = frozenset({"Expenses", "Income"})
"""Where any member may put a row: a category says what it was, not whose money it is."""

HELD = frozenset({"Assets", "Liabilities"})
"""Where a row may go only into an account of the member's own."""

type Opened = Mapping[str, tuple[date, date | None]]
"""Each account the books open, with the day it opens and the day it closes, if it does."""

type Moves = Callable[[str], Moved | None]
"""What kind of move a review group's rows are, if they move money whose other side hearth
does not see (``hearth.plaid.booking.moved``)."""


def _nothing_moves(group: str) -> Moved | None:
    return None


type Rates = Callable[[str, date], Decimal | None]
"""The rate money in a currency converts into the books' currency at on a day, as the journal
converts it (``reports.statements.converted``), or None where nothing ever priced it."""


def _at_par(currency: str, day: date) -> Decimal | None:
    return Decimal(1)


@dataclass(frozen=True, slots=True)
class Summed:
    """What some rows add up to in the books' currency, each converted as the journal converts
    it: the signed sum, the money they move either way, and how many of them nothing converts,
    by the currency each is in, which neither sum holds and the screen names beside it."""

    total: Decimal = Decimal(0)
    moved: Decimal = Decimal(0)
    left_out: tuple[tuple[str, int], ...] = ()


def summed(views: Iterable[ItemView]) -> Summed:
    """`views` added up, exactly, in the books' currency (`ItemView.worth`); a row nothing
    converts is in neither sum, only counted in `left_out` (``docs/review.md``)."""
    total = moved = Decimal(0)
    apart: Counter[str] = Counter()
    for view in views:
        worth = view.worth
        if worth is None:
            apart[view.item.currency] += 1
            continue
        total += worth
        moved += abs(worth)
    return Summed(total, moved, tuple(sorted(apart.items())))


def not_counting(left_out: Sequence[tuple[str, int]]) -> str:
    """What a sum leaves out, in words beside it: "not counting 2 in EUR", "not counting 1 in
    EUR and 3 in GBP"; empty when it leaves out nothing."""
    each = [f"{rows:,} in {currency}" for currency, rows in left_out]
    if not each:
        return ""
    joined = each[0] if len(each) == 1 else ", ".join(each[:-1]) + " and " + each[-1]
    return f"not counting {joined}"


@dataclass(frozen=True, slots=True)
class ItemView:
    item: PileItem
    owners: frozenset[MemberId]
    decision: Decision
    account: Account | None
    """The household account the row is on; only ever one the member may review."""
    bank_counts: bool = False
    """Whether the row's bank counts it in the balance it reports, so it cannot be excluded
    (`BanksRow`)."""
    moved: Moved | None = None
    """What kind of move it is, when it moves money whose other side hearth does not see."""
    rate: Decimal | None = Decimal(1)
    """The rate its currency converts into the books' at on its day, as the journal converts
    it (`Rates`): 1 for a row in the books' currency, None where nothing ever priced it."""
    in_books: bool = True
    """Whether its amount is in the books' currency, so a page names its currency where not."""

    @property
    def worth(self) -> Decimal | None:
        """Its amount in the books' currency, exactly, or None where nothing converts it: what
        every sum of rows on the desk adds (`summed`). Converted, it is written as the journal
        writes the same row (``disclosure.journal``), without the places a rate brings."""
        if self.rate is None:
            return None
        if self.in_books:
            return self.item.amount
        return (self.item.amount * self.rate).normalize()

    @property
    def unreviewed(self) -> bool:
        return self.decision.state is State.UNREVIEWED

    @property
    def one_sided(self) -> bool:
        """Whether it is waiting to be told where its money went: one side of a card payment
        hearth could not match, or a transfer or loan payment whose other account the bank
        does not name, and nothing proposed for it. A category is no answer to "is this
        right?" for these, so they are asked where the money went instead, a group at a time,
        and counted apart from what is left (``hearth.review.where``)."""
        return self.unreviewed and (
            self.item.transfer or (self.moved is not None and self.item.proposed is None)
        )

    @property
    def actionable(self) -> bool:
        """Whether it is left for the member in the queue: unreviewed, and not one waiting to
        be told where its money went (`one_sided`)."""
        return self.unreviewed and not self.one_sided


@dataclass(frozen=True, slots=True)
class Learned:
    """What the member has said rows like one went into: an account of theirs hearth does not
    see, and how many such rows they have moved there. A proposal, never a decision."""

    account: Account
    like: int


@dataclass(frozen=True, slots=True)
class GroupView:
    name: str
    items: tuple[ItemView, ...]

    @property
    def pending(self) -> int:
        """Rows waiting on the member; a row that needs its other side is counted apart."""
        return sum(1 for view in self.items if view.actionable)


UNCERTAIN_GROUPS = frozenset(
    {"unsure", "unknown", "unknown-type", "uncategorized", "uncategorised", "other", "misc"}
)
"""Group names an import gives rows it could not place: groups defined by being unsure."""


class NotTheirs(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """An account a member may not move a row to: not theirs, not open, or not a category.

    One refusal for all of these, naming nobody."""

    def __init__(self) -> None:
        super().__init__("a row moves only to a category or one of the member's own accounts")


class BanksAccount(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """An account of the member's own whose balance its bank reports: a row moved into it would
    count money there the bank says is not."""

    def __init__(self) -> None:
        super().__init__("an account whose balance its bank reports takes only its bank's rows")


class BanksRow(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """A row on an account whose balance its bank reports: the bank counts it, so leaving it
    out would make the books disagree with the bank."""

    def __init__(self) -> None:
        super().__init__("its bank counts this row in the balance it reports")


class NotOpen(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """A category the books hold, but not open on the row's day, or not in its currency: a
    ruling booking the row there could not be laid in the books (``decision.postable``)."""

    def __init__(self) -> None:
        super().__init__(NOT_OPEN)


class Changed(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """The row says something else now than when it was shown, or someone has decided it
    since, its other owner on a joint account included: nothing is saved, and it is shown
    again as it is."""

    def __init__(self) -> None:
        super().__init__("the row changed since it was shown")


class TooMuch(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """A split whose parts come to the row's amount or more, or include one of nothing or of
    the other sign, so the part that takes the rest would take nothing, or the wrong way."""

    def __init__(self) -> None:
        super().__init__(
            "the parts come to more than the transaction, leaving nothing for the rest"
        )


class TooManyParts(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """A split of more parts than `MOST_PARTS`."""

    def __init__(self) -> None:
        super().__init__(f"a transaction splits into at most {MOST_PARTS} parts")


class Fixed(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """A row nothing may change but its own decision: a carried account's difference with its
    bank, which is confirmed in Review and nowhere else."""

    def __init__(self) -> None:
        super().__init__("this row is confirmed in Review, and changed nowhere else")


class Checked(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """A change that would break a balance check the books hold: one the household's ledger
    checks, on a category or an account, or on an account above it (``review.proof``)."""

    def __init__(self) -> None:
        super().__init__(
            "your ledger checks this account's balance, so a change must keep every check it holds"
        )


class TooLarge(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """An amount beyond any household's: a trillion or more (``rulings.LARGEST``)."""

    def __init__(self) -> None:
        super().__init__("an amount is less than a trillion")


class NotAnAmount(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """An amount of nothing where an entry's must be something, one that is no finite amount,
    one finer than its `currency` is written (``amounts.typed``), or one written more finely
    than the app database ever reads one (``rulings.FINEST``). `currency` is the amount's,
    where it is known, so the refusal can say how finely it is written."""

    def __init__(self, currency: str | None = None) -> None:
        super().__init__("an amount other than zero, written as its currency is")
        self.currency = currency


def bounded(number: Decimal | None, currency: str | None = None) -> Decimal | None:
    """`number` as it is recorded, written out in full; raises `TooLarge` for an amount of a
    trillion or more, and a plain refusal for one that is no finite amount or is written
    more finely than the app database ever reads one (``rulings.FINEST``), one bound shared
    with the reader, so the desk never takes what the recompute would refuse."""
    if number is None:
        return None
    if not number.is_finite():
        raise NotAnAmount(currency)
    found = amount_of(number)
    if found is None:
        raise TooLarge
    exponent = found.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < FINEST:
        raise NotAnAmount(currency)
    return found


MOST_PARTS = 20
"""The most parts a row splits into: enough for any household's split, and a bound on what one
act may carry (``docs/editing.md``, technical decision 10)."""

LONGEST_WORDS = {"payee": 200, "narration": 200, "note": 1000}
"""The longest each of a row's words may be."""

SAVING_REVIEWS = True
"""Whether saving a row's words alone, on a row nobody has reviewed yet, also accepts what it
suggests, so the row is reviewed as it was shown.

This is the owner's open question 1 (``docs/editing.md``, "Open questions"), decided here as
its recommendation until the owner answers: saving the editor books the row as shown and marks
it reviewed. Flipping it to False makes words alone review nothing; a booking or a split
always reviews its row either way. It is read in one place, `ReviewDesk.amend`."""


TOLD_META = ("note", REASON_WORDS)
"""The metadata of a row's entry its reviewer is told with it (`ReviewDesk.booked_text`): its
note, which its owners wrote and every owner is shown on the row already, and why it is
suggested as it is, in the words Review gives it beside the row, which is told to whoever
reviews the row. Nothing else: not its review id, group or score, its bank's `source`, the
ruling that `amended` it, nor the `was-` words a member replaced."""


class NotShared(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """Nobody else reviews the row and owns every account it is on, so there is nobody to
    leave it for."""

    def __init__(self) -> None:
        super().__init__("Nobody else reviews this transaction, so it cannot be left for them.")


@dataclass(frozen=True, slots=True)
class Left:
    """A leave a row stands under, as one of its reviewers is told it."""

    leave_id: int
    mine: bool
    by: str
    """Who left it, by name."""
    left_for: tuple[str, ...]
    """Who it was left for, by name, but the member told it."""
    at: datetime
    note: str | None


@dataclass(frozen=True, slots=True)
class Step:
    """One decision of a sitting (`ReviewDesk.sitting`): a ruling or a leave, by its id, what
    it did in words, how many rows of the member's desk it covers, when, and whether Undo
    still takes it back."""

    ruling: int | None
    leave: int | None
    said: str
    rows: int
    at: datetime
    undoable: bool


def _called(item: PileItem) -> str:
    """A row as a sitting names it: its merchant's name as the bank gave it."""
    return item.payee or item.narration or "a transaction"


def _label(account: str) -> str:
    return labelled(account, last_part)


def _listed(names: Sequence[str]) -> str:
    if len(names) <= 1:
        return names[0] if names else "the other owner"
    return ", ".join(names[:-1]) + " and " + names[-1]


class NotOneDecision(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """A group that is no one kind of transaction, so no single accept may settle it."""

    def __init__(self, group: str) -> None:
        super().__init__(f"{group!r} is not one kind of transaction; review it row by row")


class Unanswered(NotOneDecision):
    """A group a row of which has nothing proposed, or waits to be told where its money went:
    an accept would apply no answer to it, so it is refused rather than settle nothing. Such a
    group is answered, the answer given once (``ReviewDesk.move_group``), never accepted."""

    def __init__(self, group: str) -> None:
        super().__init__(group)
        self.args = (f"{group!r} has no answer to accept; say what it is first",)


def unanswered(waiting: Collection[PileItem]) -> bool:
    """Whether a row waiting in a group has nothing proposed, so no accept may settle it."""
    return any(item.proposed is None for item in waiting)


def one_decision(group: str, waiting: Collection[PileItem]) -> bool:
    """Whether accepting `group` is one decision about one kind of transaction.

    Only when every row waiting in it has the same suggestion, and the group is not one an
    import made of what it could not place. A group of guesses, of mixed suggestions, or with
    a row nothing was suggested for, is reviewed row by row, however the accept is asked for.
    """
    if group.strip().casefold() in UNCERTAIN_GROUPS:
        return False
    # Each carried account's difference with its bank is its own question, with its own cause.
    if any(item.reconciling for item in waiting):
        return False
    suggestions = {item.proposed for item in waiting}
    return len(suggestions) == 1 and None not in suggestions


@dataclass(frozen=True, slots=True)
class Acceptance:
    """What an accept recorded, and how many of the rows it was shown it left as they are."""

    ruling: Ruling | None
    accepted: int
    changed: int
    """Rows shown with a proposal they no longer have, or no longer waiting for this member,
    and those left waiting because of a check (`checked`)."""
    checked: int = 0
    """Of those, the rows left waiting because the decision would break a balance check the
    household's ledger holds, with the others or alone (``desk.Checked``)."""


type Likeness = Callable[[PileItem], str]
"""What makes two rows alike enough that the answer for one is a proposal for the other: the
same account, the same direction, and the same description, as ``hearth.review.where`` keys
them."""


def resolve(
    pile: Sequence[PileItem],
    accounts: Sequence[Account],
    rulings: RulingStore,
    may_review: MayReview,
    may_amend: MayAmend,
) -> dict[str, Decision]:
    """Every row's decision, for the books to lay over the ledger. Not for display to anyone.

    A ruling counts only while its author may review the row, and, for one that does more
    than accept it as proposed, only while they may change it (`may_change`): one recorded
    before that rule, or since its accounts changed hands, decides nothing."""
    owners = _owners(accounts)
    of = owners_of(accounts)
    applicable: defaultdict[str, list[Covered]] = defaultdict(list)
    by_id = {item.review_id: item for item in pile}
    formerly = rulings.formerly()
    set_aside: set[str] = set()
    undecided = _told_apart_by_nothing(pile, rulings)
    trusted = {k: v for k, v in lineage(pile).items() if k not in undecided}
    for covered in rulings.covering(by_id, trusted):
        item = by_id[covered.review_id]
        counts = applies(
            item,
            covered,
            applicable[covered.review_id],
            formerly.get(item.account, ()),
            owners=owners,
            of=of,
            may_review=may_review,
            may_amend=may_amend,
        )
        if counts is None:
            continue
        if not counts:
            set_aside.add(covered.review_id)
            continue
        applicable[covered.review_id].append(covered)
    decided = {
        item.review_id: decide(item, applicable[item.review_id], formerly.get(item.account, ()))
        for item in pile
    }
    # A row a ruling on record would have decided, but for the rule, says so to whoever
    # reviews it, rather than that nobody has ruled on it.
    for review_id in set_aside:
        if decided[review_id] is UNRULED:
            decided[review_id] = SET_ASIDE_DECISION
    # A row of a bank connected again that could be any of several rows decided before keeps
    # none of their decisions, and says why, to whoever reviews it.
    alike: defaultdict[str, list[PileItem]] = defaultdict(list)
    for item in pile:
        for before in (*item.alike, *(item.interchangeable if item.review_id in undecided else ())):
            alike[before].append(item)
    told: set[str] = set()
    for covered in rulings.covering(alike):
        for item in alike[covered.review_id]:
            if may_review(covered.ruling.member_id, owners(item)):
                told.add(item.review_id)
    for review_id in told:
        if decided[review_id] is UNRULED:
            decided[review_id] = UNMATCHED_DECISION
    return decided


def applies(
    item: PileItem,
    covered: Covered,
    before: Sequence[Covered],
    formerly: Iterable[str],
    *,
    owners: Callable[[PileItem], frozenset[MemberId]],
    of: Callable[[str], frozenset[MemberId]],
    may_review: MayReview,
    may_amend: MayAmend,
) -> bool | None:
    """Whether one ruling on `item` counts, given the rulings on it before it that do
    (`before`, in the order they were made): None when its author does not review the row at
    all, False when it is set aside as its author may not make it, True when it counts. The
    one rule `resolve` decides every row by, and a row's history is told by."""
    author = covered.ruling.member_id
    if not may_review(author, owners(item)):
        return None
    if _changes(covered) and not may_change(author, item, _targets(covered), of, may_amend):
        return False
    if _replaces(covered):
        # Nobody replaces how a row is booked now unless they own where it is booked:
        # a split that put part of a joint row on one owner's own account stays until
        # that owner changes it, whatever the other owner records. Read in the order the
        # rulings were made, so the same rulings always decide the same way.
        standing = posted(decide(item, before, formerly))
        if _accepts(covered):
            return may_accept(author, item, standing, of, may_amend)
        return may_change(author, item, standing, of, may_amend)
    return True


def _told_apart_by_nothing(pile: Sequence[PileItem], rulings: RulingStore) -> set[str]:
    """The rows held as one of several rows sent before that nothing tells apart whose rows
    were not all decided alike: which of them is which is nothing anyone could tell, so none
    keeps any decision, and each is asked afresh."""
    groups = {item.review_id: item.interchangeable for item in pile if item.interchangeable}
    if not groups:
        return set()
    decided: defaultdict[str, list[Covered]] = defaultdict(list)
    for covered in rulings.covering({before for group in groups.values() for before in group}):
        decided[covered.review_id].append(covered)
    return {
        review_id
        for review_id, group in groups.items()
        if len({_decided_as(decided[before]) for before in group}) > 1
    }


def _decided_as(covering: Iterable[Covered]) -> tuple[object, ...]:
    """What the rulings still standing on a row decide it as, whoever made them and whenever:
    two rows decided alike give the same."""
    return tuple(
        sorted(
            (
                str(c.ruling.scope),
                str(c.ruling.action),
                c.ruling.account or "",
                c.accepted or "",
                str(c.parts),
                str(sorted((c.words or {}).items())),
            )
            for c in standing(covering)[0]
        )
    )


def lineage(pile: Iterable[PileItem]) -> dict[str, tuple[str, ...]]:
    """Each row of a bank connected again with the review ids it was sent under before."""
    return {item.review_id: item.formerly for item in pile if item.formerly}


def _open_for(item: PileItem, opens: tuple[date, date | None, frozenset[str] | None]) -> bool:
    opened, closed, currencies = opens
    return opened <= item.date <= (closed or date.max) and (
        currencies is None or item.currency in currencies
    )


type OwnersOf = Callable[[str], frozenset[MemberId]]
"""Who owns a ledger account, nobody for one nobody claimed."""


def owners_of(accounts: Sequence[Account]) -> OwnersOf:
    by_ledger_account = {account.ledger_account: account.owners for account in accounts}
    return lambda ledger_account: frozenset(by_ledger_account.get(ledger_account, frozenset()))


def touched(
    item: PileItem, owners: OwnersOf, targets: Iterable[str] = ()
) -> list[frozenset[MemberId]]:
    """The owners of every balance-sheet account a change to `item` touches: those the row
    posts to as it was imported, its bank's side and a proposal on such an account, and
    every one of `targets`, where the change would post it."""
    accounts = [item.account]
    if item.proposed is not None and item.proposed.split(":")[0] in HELD:
        accounts.append(item.proposed)
    accounts += [t for t in targets if t is not None and t.split(":")[0] in HELD]
    return [owners(account) for account in dict.fromkeys(accounts)]


def may_change(
    member: MemberId,
    item: PileItem,
    targets: Iterable[str],
    owners: OwnersOf,
    may_amend: MayAmend,
) -> bool:
    """Whether `member` may book `item` otherwise than as proposed, split it, give it words,
    rule it not a transaction or put it back: only an owner of every balance-sheet account it
    touches as imported and every one the change would post to (``access.may_amend``), so no
    member moves a posting off, or onto, another member's account, nor gives words to a row
    of theirs. Accepting a row exactly as proposed moves nothing off anyone's account, and is
    its bank side's owner's to do."""
    return may_amend(member, touched(item, owners, targets))


def may_accept(
    member: MemberId,
    item: PileItem,
    standing: Iterable[str],
    owners: OwnersOf,
    may_amend: MayAmend,
) -> bool:
    """Whether `member` may accept `item` as proposed, leaving it posted exactly as its own
    proposal: its bank side's owner may, whoever owns the proposal's account, as nothing moves
    off anyone's account; unless the decision standing now books it elsewhere, onto an account
    `member` does not own, which accepting would take its part off (`posted`)."""
    accounts = [item.account, *(a for a in standing if a != item.proposed)]
    found = [
        owners(a) for a in dict.fromkeys(accounts) if a == item.account or a.split(":")[0] in HELD
    ]
    return may_amend(member, found)


def _accepts(covered: Covered) -> bool:
    """Whether a ruling leaves its row posted exactly as its own proposal, and no more."""
    return (
        covered.ruling.action is Action.ACCEPT
        and covered.words is None
        and covered.ruling.withdraws is None
    )


def _changes(covered: Covered) -> bool:
    """Whether a ruling does more than accept a row as proposed or take a decision back."""
    action = covered.ruling.action
    if covered.words is not None:
        return True
    if action is Action.ACCEPT or covered.ruling.withdraws is not None:
        return False
    return action is not Action.REOPEN


def posted(decision: Decision) -> list[str]:
    """Every account a decision books its row to beyond its bank's side: its one account, or
    each of a split's parts."""
    return [
        *([decision.account] if decision.account is not None else []),
        *(account for account, _ in decision.parts),
    ]


def _replaces(covered: Covered) -> bool:
    """Whether a ruling would replace how its row is booked now: any ruling on how a row is
    booked but an undo, which takes back only its author's own and so moves nothing of anyone
    else's."""
    return covered.ruling.action in BOOKING and covered.ruling.withdraws is None


def _targets(covered: Covered) -> list[str]:
    account = covered.ruling.account
    return [*([account] if account is not None else []), *(p.account for p in covered.parts)]


def _owners(accounts: Sequence[Account]) -> Callable[[PileItem], frozenset[MemberId]]:
    by_ledger_account = {account.ledger_account: account.owners for account in accounts}
    return lambda item: by_ledger_account.get(item.account, frozenset())


def _account(accounts: Sequence[Account]) -> Callable[[PileItem], Account | None]:
    by_ledger_account = {account.ledger_account: account for account in accounts}
    return lambda item: by_ledger_account.get(item.account)


class ReviewDesk:
    def __init__(
        self,
        member: MemberId,
        *,
        pile: Sequence[PileItem],
        accounts: Sequence[Account],
        rulings: RulingStore,
        may_review: MayReview,
        opened: Opened,
        may_move_to: MayMoveTo,
        clock: Clock,
        banks: Collection[str] = (),
        moves: Moves = _nothing_moves,
        carried: Collection[str] = (),
        currencies: Mapping[str, frozenset[str]] | None = None,
        may_amend: MayAmend,
        entries: Sequence[Directive] = (),
        decided: Mapping[str, Decision] | None = None,
        names: Mapping[MemberId, str] | None = None,
        currency: str | None = None,
        rates: Rates = _at_par,
        may_see_counts: Callable[[Collection[MemberId]], bool] | None = None,
        told: Callable[[], Collection[str]] | None = None,
    ) -> None:
        self._member = member
        # Every account the member is told of, asked only when a name they gave is checked
        # (``names.check_named``); without one, every account the books open, as a desk
        # built outside the doorway and the pages, which pass the viewer's own, knows no
        # viewer to hide any from.
        self._told = told
        # Whether the member may be told an account's counts, as its balance history tells
        # them (``access.may_see_balance_history``): none, unless the policy says they may.
        self._may_see_counts = may_see_counts
        # The books' currency, and what money in any other converts into it at (`summed`).
        self._currency = currency
        self._rates = rates
        self._names = dict(names or {})
        self._decided = dict(decided or {})
        # The books as the latest recompute laid them, which every ruling is proved over
        # before it is recorded, as the recompute proves it again (``books._proved``).
        self._checks = Checks(entries)
        # A difference between a count and the books is decided after the count's check is
        # derived, so a decision on one is proved against it too (``review.hand``).
        self._counted = Checks(entries, counts=True)
        self._booked = {
            str(e.meta["review-id"]): e
            for e in entries
            if isinstance(e, Transaction) and isinstance((e.meta or {}).get("review-id"), str)
        }
        self._may_amend = may_amend
        self._banks = frozenset(banks)
        self._carried = frozenset(carried)
        self._moves = moves
        # An account a member named opens on every row's day (``hearth.ownbooks``), so it is
        # open here from the moment it is named, before the books are next recomputed.
        self._movable = {
            account.ledger_account: (
                (date.min, None) if account.named else opened[account.ledger_account]
            )
            for account in accounts
            if account.ledger_account.split(":")[0] in HELD
            and (account.named is not None or account.ledger_account in opened)
            and may_move_to(account.owners)
        }
        self._owners = _owners(accounts)
        self._owners_of = owners_of(accounts)
        taken = currencies or {}
        self._opens = {a: (o, c, taken.get(a)) for a, (o, c) in {**opened, **self._movable}.items()}
        self._accounts = list(accounts)
        self._rulings = rulings
        self._may_review = may_review
        self._clock = clock
        self._mine = {
            item.review_id: item for item in pile if may_review(member, self._owners(item))
        }

    def items(self) -> list[ItemView]:
        """Every row on the member's pile, decided or not, in a stable order."""
        views = self._views(self._mine.values())
        return sorted(views, key=lambda v: (v.item.group, v.item.date, v.item.review_id))

    def groups(self) -> list[GroupView]:
        """The member's rows by group, groups and rows in a stable order."""
        by_group: defaultdict[str, list[ItemView]] = defaultdict(list)
        for view in self.items():
            by_group[view.item.group].append(view)
        return [GroupView(name, tuple(rows)) for name, rows in sorted(by_group.items())]

    def item(self, review_id: str) -> ItemView:
        (view,) = self._views([self._row(review_id)])
        return view

    def last_reviewed(self) -> datetime | None:
        """When the member last reviewed, or `None` if they never have; an undo does not count."""
        return self._rulings.latest_by(self._member)

    def accept(self, review_id: str, shown: str, note: str | None = None) -> Acceptance:
        """Accept one row's proposal, if it is still waiting and still proposes `shown`."""
        item = self._row(review_id)
        return self._accept(Scope.ROW, None, [item], {review_id: shown}, note)

    def accept_group(
        self, group: str, shown: Mapping[str, str], note: str | None = None
    ) -> Acceptance:
        """Accept every row of `group` in `shown`, each bound to the account it was shown with.

        Rows of the group that were not shown are left alone, and so is a row that is no longer
        waiting or now proposes something else: it is counted as changed and stays as it is. A
        group a waiting row of which has nothing proposed is refused (`Unanswered`): an accept
        would apply no answer to it, so it never succeeds at nothing.
        """
        rows = [item for item in self._mine.values() if item.group == group]
        if not rows:
            raise Concealed
        waiting = [view.item for view in self._views(rows) if view.unreviewed]
        if unanswered(waiting):
            raise Unanswered(group)
        if not one_decision(group, waiting):
            raise NotOneDecision(group)
        return self._accept(Scope.GROUP, group, rows, shown, note)

    def ruling(self, ruling_id: int) -> tuple[Ruling, int] | None:
        """One of the member's own rulings and how many rows of their pile it covers, for
        saying what an undo would take back; `None` for anyone else's, or none."""
        found = self._rulings.get(ruling_id)
        if found is None or found[0].member_id != self._member:
            return None
        if found[0].withdraws is None and self._rulings.withdrawn(ruling_id):
            return None
        ruling, covered = found
        return ruling, len(self._on_desk(covered))

    def _on_desk(self, review_ids: Iterable[str]) -> list[str]:
        """The rows on the member's desk that `review_ids` name, a row of a bank connected
        again named by any id it was sent under before."""
        now = {before: item.review_id for item in self._mine.values() for before in item.formerly}
        found = {now.get(review_id, review_id) for review_id in review_ids}
        return sorted(review_id for review_id in found if review_id in self._mine)

    def undo(self, ruling_id: int) -> Ruling:
        """Take back one of the member's own rulings by withdrawing it: the rows it covered on
        their pile are as they were before it, decided by whatever decided them then, or
        unreviewed again if nothing did (``review.decision``). A ruling is taken back once;
        anyone else's, one taken back already, a withdrawal itself, or none, is concealed like
        a missing one."""
        found = self._rulings.get(ruling_id)
        if found is None:
            raise Concealed
        ruling, covered = found
        rows = self._on_desk(covered)
        if (
            ruling.member_id != self._member
            or ruling.withdraws is not None
            # A reopen recorded before undo withdrew was itself an undo; putting a row back
            # is a reopen that also gives it its own words again, and is taken back as any.
            or (ruling.action is Action.REOPEN and self._rulings.words(ruling_id) is None)
            or not rows
            or self._rulings.withdrawn(ruling_id)
        ):
            raise Concealed
        try:
            return self._record(
                ruling.scope,
                ruling.group,
                Action.REOPEN,
                None,
                None,
                dict.fromkeys(rows),
                withdraws=ruling.id,
            )
        except TakenBack:
            # Another undo of it was recorded since it was asked about: as taken back already.
            raise Concealed from None

    def set_account(self, review_id: str, account: str, note: str | None = None) -> Ruling:
        """Review one row against `account`, whatever its group was given: a category, or one
        of the member's own accounts the books hold open on the row's day (`NotTheirs`
        otherwise) and whose balance no bank reports (`BanksAccount` otherwise)."""
        item = self._row(review_id)
        self._check_target(account, [item])
        return self._record(Scope.ROW, None, Action.ACCOUNT, account, note, {review_id: None})

    def move_group(
        self, group: str, account: str, shown: Mapping[str, str], note: str | None = None
    ) -> Acceptance:
        """Review every row in `shown` against `account`, as one decision called `group`: the
        rows a page showed together, each with what it said then (``PileItem.says``).

        The account is checked as `set_account` checks it, for every row. A row that is no
        longer waiting, or says something else now, is left as it is and counted as changed,
        so the decision covers exactly the rows the member saw as they saw them. A row that is
        not on the member's desk at all is concealed, like one that does not exist.
        """
        rows = [self._row(review_id) for review_id in shown]
        if not rows:
            raise Concealed
        self._check_target(account, rows)
        waiting = {v.item.review_id for v in self._views(rows) if v.unreviewed}
        found: dict[str, str | None] = {
            item.review_id: None
            for item in rows
            if item.review_id in waiting and shown[item.review_id] == item.says
        }
        bound = self._holding(Action.ACCOUNT, account, found)
        changed = len(rows) - len(bound)
        checked = len(found) - len(bound)
        if not bound:
            return Acceptance(None, 0, changed, checked)
        ruling = self._record(Scope.GROUP, group, Action.ACCOUNT, account, note, bound)
        return Acceptance(ruling, len(bound), changed, checked)

    def book_shown(self, review_id: str, says: str, account: str) -> Ruling | None:
        """`set_account`, bound to what the row said when it was shown (``PileItem.says``):
        `None`, leaving the row as it is, once it is no longer waiting or says something else
        now, so a decision about a row as it was is never recorded about it as it is."""
        view = self.item(review_id)
        if not view.unreviewed or view.item.says != says:
            return None
        return self.set_account(review_id, account)

    def answer_shown(self, review_id: str, says: str, account: str) -> Ruling | None:
        """`book_shown` for a row waiting to be told where its money went, answered alone
        (``hearth.review.where``): `None` once it is not one of those, or says something else."""
        view = self.item(review_id)
        if not view.one_sided or view.item.says != says:
            return None
        return self.set_account(review_id, account)

    def reject_shown(self, review_id: str, says: str) -> Ruling | None:
        """`reject`, bound to what the row said when it was shown, as `book_shown` is."""
        view = self.item(review_id)
        if not view.unreviewed or view.item.says != says:
            return None
        return self.reject(review_id)

    def own_rulings(self) -> list[tuple[int, datetime]]:
        """Every ruling the member recorded, newest first: the only ones a token they send may
        name (``hearth.told``), whatever else is on record."""
        return self._rulings.ids_of(self._member)

    def own_leaves(self) -> list[tuple[int, datetime]]:
        """Every leave the member recorded, newest first, as `own_rulings`."""
        return self._rulings.leaves().ids_of(self._member)

    def sitting_starts(self) -> tuple[tuple[int, datetime | None], tuple[int, datetime | None]]:
        """Where a sitting beginning now begins: the member's own newest ruling and newest
        leave, or 0 for none, never anyone else's, so it tells nothing of what others did; each
        with the moment it was recorded, which its token binds (``hearth.told``)."""
        store = self._rulings.leaves()
        ruling = self._rulings.newest_of(self._member)
        leave = store.newest_of(self._member)
        return (ruling, self._rulings.at(ruling)), (leave, store.at(leave))

    def sitting(self, since: int, since_leave: int) -> list[Step]:
        """What the member decided in Review since the ruling `since` and the leave
        `since_leave` were the newest on record, newest first: each decision on rows of their
        desk, in words, and whether Undo still takes it back, so Undo steps back through them
        one decision at a time. A take-back is no step of its own: the step it took back says
        it no longer stands."""
        steps: list[Step] = []
        for ruling, covered in self._rulings.by(self._member, since):
            rows = self._on_desk(covered)
            if ruling.withdraws is not None or not rows:
                continue
            if ruling.action in (Action.FACTS, Action.ENTER, Action.COUNT):
                continue
            undoable = self.ruling(ruling.id) is not None and not (
                ruling.action is Action.REOPEN and self._rulings.words(ruling.id) is None
            )
            steps.append(
                Step(ruling.id, None, self._said(ruling, rows), len(rows), ruling.at, undoable)
            )
        store = self._rulings.leaves()
        withdrawn = store.withdrawn()
        for leave in store.by(self._member, since_leave):
            if leave.withdraws is not None or leave.review_id not in self._mine:
                continue
            item = self._mine[leave.review_id]
            for_whom = [
                self._names.get(m, "")
                for m in sorted(self._owners(item))
                if m != self._member and self._may_review(m, self._owners(item))
            ]
            said = f"Left {_called(item)} for {_listed(for_whom)}"
            steps.append(Step(None, leave.id, said, 1, leave.at, leave.id not in withdrawn))
        return sorted(steps, key=lambda s: (s.at, s.ruling or 0, s.leave or 0), reverse=True)

    def _said(self, ruling: Ruling, rows: Sequence[str]) -> str:
        """One decision of the member's, in words, as a sitting lists it."""
        first = self._mine[rows[0]]
        what = _called(first) if len(rows) == 1 else f"{len(rows)} transactions"
        match ruling.action:
            case Action.ACCEPT:
                accepted = {
                    c.accepted
                    for c in self._rulings.covering(rows)
                    if c.ruling.id == ruling.id and c.accepted is not None
                }
                if len(accepted) == 1:
                    return f"Accepted {what} as {_label(accepted.pop())}"
                return f"Accepted {what} as suggested"
            case Action.ACCOUNT if ruling.account is not None:
                if ruling.account.split(":")[0] in FREE:
                    return f"Booked {what} as {_label(ruling.account)}"
                own = next((a for a in self._accounts if a.ledger_account == ruling.account), None)
                return f"Moved {what} to {own.name if own is not None else 'another account'}"
            case Action.REJECT:
                return f"Said {what} is not a transaction"
            case Action.SPLIT:
                return f"Split {what}"
            case Action.WORDS:
                return f"Changed the words of {what}"
            case Action.REOPEN:
                return f"Put {what} back"
        return f"Changed {what}"

    def name_of(self, member_id: MemberId) -> str:
        """A member as the member at the desk is told of them: "you", or their name, as a
        joint account's owners are told each other's."""
        return "you" if member_id == self._member else self._names.get(member_id, "")

    def alike(self, review_id: str) -> list[Account]:
        """The accounts with exactly the row's owners: those whose rows its suggestions learn
        from (``access.may_learn``), and its merchant's history is read on."""
        owners = self._owners(self._row(review_id))
        return [a for a in self._accounts if owners and a.owners == owners]

    def open_for(self, review_id: str, account: str) -> tuple[bool, date | None]:
        """Whether `account` may take the row on its day, as the desk would book it
        (`NotOpen`), and the day the books close it, if they do."""
        opens = self._opens.get(account)
        if opens is None:
            return True, None
        return _open_for(self._row(review_id), opens), opens[1]

    def booked_text(self, review_id: str) -> str | None:
        """The row as the latest books hold it, as a person reads an entry in a ledger: its
        flag, day, payee, description and postings, and only the metadata that is the member's
        to read (`TOLD_META`), written by the very printer the books file is written with
        (``hearth.printed``, as ``ownbooks.render`` writes it), so each line is a line of the
        books file. For reading, never read back. hearth's own ids (the row's review id, its
        bank's transaction, the ruling that changed it) and the bank's words a member replaced
        are left out: a ruling's id there can be one the member's history rightly does not
        tell. None when the books hold it on an account the member does not own, as a part
        split onto another owner's account is, whose name is that owner's alone; or hold it
        not at all, as an excluded row."""
        item = self._row(review_id)
        entry = self._booked.get(item.review_id)
        if entry is None:
            return None
        held = [p.account for p in entry.postings if p.account.split(":")[0] in HELD]
        if not self._owns(item, held):
            return None
        meta = entry.meta or {}
        told = entry._replace(
            meta={key: meta[key] for key in TOLD_META if key in meta},
            postings=[p._replace(meta=None) for p in entry.postings],
        )
        return printed.entry(told)

    def movable(self) -> list[Account]:
        """The member's own accounts a row may be moved onto: open in the books, or named, and
        not one whose balance its bank reports."""
        return [
            account
            for account in self._accounts
            if account.ledger_account in self._movable and account.ledger_account not in self._banks
        ]

    def targets(self, review_id: str) -> list[Account]:
        """The member's own accounts `amend` would book the row, or a part of it, onto: the
        very checks it makes of each target, so what the app offers is exactly what it takes."""
        item = self._row(review_id)
        if item.reconciling:
            return []
        accepted = []
        for account in self.movable():
            try:
                self._changeable(item, booking=True)
                self._check_target(account.ledger_account, [item])
            except ValueError:
                continue
            accepted.append(account)
        return accepted

    def own(self, account_id: str, *, unseen: bool = False) -> Account | None:
        """One of `movable`, by its id, or with `unseen` only one the member named, which hearth
        does not see; `None` for anything else, whoever's it is."""
        return next(
            (
                account
                for account in self.movable()
                if account.id == account_id and (account.named is not None or not unseen)
            ),
            None,
        )

    def learned(self, alike: Likeness) -> dict[str, Learned]:
        """For each row waiting to be told where its money went, what the rows like it on the
        member's desk (`alike`) were said to have gone into, when that is one of the member's
        own accounts hearth does not see: the account most of them went to, and how many did.

        Only an account the member may move a row to counts, so a proposal never names an
        account that is not theirs: a co-owner's answer on a joint account's row onto their
        own private account proposes nothing to the other owner.
        """
        views = self._views(self._mine.values())
        targets = {a.ledger_account: a for a in self.movable() if a.named is not None}
        said: defaultdict[str, Counter[str]] = defaultdict(Counter)
        for view in views:
            decision = view.decision
            if decision.state is State.REVIEWED and decision.account in targets:
                said[alike(view.item)][decision.account] += 1
        found: dict[str, Learned] = {}
        for view in views:
            if not view.one_sided or (counts := said.get(alike(view.item))) is None:
                continue
            account, like = counts.most_common(1)[0]
            found[view.item.review_id] = Learned(targets[account], like)
        return found

    def may_change(self, review_id: str) -> bool:
        """Whether the member may change the row now, its booking as a split would: not one a
        joint owner moved wholly onto an account of their own, say. Only to a member who may is its
        version told (``native.editing``), as what anyone does to it while they may not is
        nothing their history tells them."""
        try:
            self._changeable(self._row(review_id))
        except NotTheirs:
            return False
        return True

    def _changeable(
        self, item: PileItem, targets: Iterable[str] = (), *, booking: bool = True
    ) -> None:
        """Refuse a change to `item` the member may not make (`may_change`), as a target that
        is not theirs is refused, naming nobody: for a change to how it is `booking`, the
        accounts its standing decision books it to count too (`posted`), so a member never
        moves a part off an account that is not theirs."""
        standing = posted(self.item(item.review_id).decision) if booking else []
        if not may_change(
            self._member, item, [*targets, *standing], self._owners_of, self._may_amend
        ):
            raise NotTheirs

    @cached_property
    def _told_accounts(self) -> frozenset[str]:
        return frozenset(self._told() if self._told is not None else self._opens)

    def _check_target(self, account: str, rows: Sequence[PileItem]) -> None:
        # One test of a name a member gives, by whether they are told of it, never by the act:
        # a new one must also be one hearth takes as new (``names.NewName``).
        check_named(account, self._told_accounts)
        check_account(account)
        for item in rows:
            self._changeable(item, [account])
        if account.split(":")[0] in FREE:
            # A category the books do not open yet opens with the ruling; one they hold must be
            # open on every row's day, in its currency, as the books would refuse it otherwise.
            found = self._opens.get(account)
            if found is not None and not all(_open_for(item, found) for item in rows):
                raise NotOpen
            return
        opens, closes = self._movable.get(account, (date.max, None))
        if not all(opens <= item.date <= (closes or date.max) for item in rows):
            raise NotTheirs
        if account in self._banks:
            raise BanksAccount

    def history(self, review_id: str) -> list[Change]:
        """Every change that counted on the row, oldest first: by whom, by name, as the owners
        of a joint account own its rows together, and what it set. A change is told if the
        member owned every account the row was on just before it or just after it, as the
        rulings up to it decide the row by the very rule the books decide it by (`applies`,
        `decide`, and a carried account's guard), never by replaying what each ruling did: a
        move onto another member's own account is told, and the move back, each as that alone
        (`MOVED_AWAY`, `BROUGHT_BACK`), never what else it set; nothing made while the row was
        wholly out of their accounts is. A ruling that decided nothing, its author not
        entitled to make it, is told to nobody. What stands is what the books hold: a ruling
        they set aside does not stand.

        A change told whole carries each field it changed, as it was just before and just
        after (`Value`); which of those values the member is shown is the doorway's to judge,
        by what they may see today. A count of the account on the row's day, for what a count
        and the books disagree by, is told as who counted what; a leave, and its undo, as who
        left it for whom, with its note, to whoever owned the row when it was left."""
        item = self._row(review_id)
        formerly = self._rulings.formerly().get(item.account, ())
        steps = self._counting(item, formerly)
        applied = [step.covered for step in steps]
        kept, _ = standing(applied)
        stands = {c.ruling.id for c in kept}
        # What the books set aside of what the rulings decide (a carried account it would
        # land on, a day its account is not open, a check it would break) stands no more,
        # whatever the rulings say: the row as the desk shows it, the books' own decision
        # while they laid these very rulings (`_as_laid`).
        ours = decide(item, applied, formerly)
        shown = self._as_laid(
            postable(item, guarded(item, ours, self._carried), self._opens, unknown_is_open=True),
            item,
        )
        if ours.ruling is not None and _booked_as(shown) != _booked_as(ours):
            stands.discard(ours.ruling.id)
        if ours.worded is not None and (shown.worded is None or shown.worded.id != ours.worded.id):
            stands.discard(ours.worded.id)
        told: list[tuple[int, Change]] = []
        # A count covers what it and the books disagree by, but decides nothing of it: it is
        # told as a count, by what the member may see of the account's balance (`_counts_told`).
        counts = {s.covered.ruling.id for s in steps if s.covered.ruling.action is Action.COUNT}
        for step in steps:
            ruling = step.covered.ruling
            if ruling.id in counts or ruling.withdraws in counts:
                continue
            if not (step.before or step.after):
                continue
            whole = step.before and step.after
            alone = (MOVED_AWAY,) if step.before else (BROUGHT_BACK,)
            told.append(
                (
                    ruling.id,
                    Change(
                        ruling.id,
                        self._names.get(ruling.member_id, ""),
                        ruling.member_id == self._member,
                        ruling.at,
                        _sets(step.covered) if whole else alone,
                        ruling.id in stands,
                        changed(self._state(item, step.was), self._state(item, step.now))
                        if whole
                        else (),
                        item.currency,
                    ),
                )
            )
        if (
            item.group == COUNTED
            and self._may_see_counts is not None
            and self._may_see_counts(self._owners_of(item.account))
        ):
            told += self._counts_told(item)
        told += self._leaves_told(item, steps)
        # A leave is placed after the newest ruling on record when it was made, a count by its
        # own ruling: one order, by ruling, a leave after the ruling it followed.
        return [change for _, change in sorted(told, key=lambda t: (t[0], t[1].leave))]

    def _state(self, item: PileItem, decision: Decision) -> dict[str, Said]:
        """The row as `decision` makes it, as a history tells it: where it is booked, a
        category or an account or a split, each part in the row's own sign as the editor takes
        and shows it, its words, and whether it is left out of the books."""
        decision = guarded(item, decision, self._carried)
        words = decision.words or {}
        category: Said = (
            tuple(decision.parts) if decision.parts else decision.account or item.proposed
        )
        return {
            "category": category,
            "payee": words.get("payee") or item.payee or None,
            "description": words.get("narration") or item.narration or None,
            "note": words.get("note"),
            "excluded": decision.state is State.REJECTED,
        }

    def _counts_told(self, item: PileItem) -> list[tuple[int, Change]]:
        """Each count of the row's account on its day, for what a count and the books
        disagree by, and each undo of one: who counted, and the balance counted before and
        after it, as the books take the latest count of a day that stands (``hand.counted``)."""
        made = self._rulings.made()
        counts = {
            c.ruling.id
            for c in made
            if c.ruling.action is Action.COUNT
            and c.facts is not None
            and c.facts.account == item.account
            and c.facts.day == item.date
        }
        ours = sorted(
            (c for c in made if c.ruling.id in counts or c.ruling.withdraws in counts),
            key=lambda c: c.ruling.id,
        )
        final, _ = standing(ours)
        stands = {c.ruling.id for c in final}
        told: list[tuple[int, Change]] = []
        for at, covered in enumerate(ours):
            ruling = covered.ruling
            was, now = _counted_balance(ours[:at]), _counted_balance(ours[: at + 1])
            told.append(
                (
                    ruling.id,
                    Change(
                        ruling.id,
                        self._names.get(ruling.member_id, ""),
                        ruling.member_id == self._member,
                        ruling.at,
                        ("taken back",) if ruling.withdraws is not None else ("counted",),
                        ruling.id in stands,
                        (Value("balance", was, now),) if was != now else (),
                        item.currency,
                    ),
                )
            )
        return told

    def _leaves_told(self, item: PileItem, steps: Sequence[_Counted]) -> list[tuple[int, Change]]:
        """Each leave on the row, and each undo of one, told to whoever reviewed the row and
        owned every account it was on when it was made, as the rulings before it decide the
        row: by whom, for whom, and its note."""
        found = self._rulings.leaves().on([item.review_id])
        if not found:
            return []
        owners = self._owners(item)
        withdrawn = {leave.withdraws for leave in found if leave.withdraws is not None}
        by_id = {leave.id: leave for leave in found}
        told: list[tuple[int, Change]] = []
        for leave in found:
            before = [s for s in steps if s.covered.ruling.id <= leave.after]
            decision = before[-1].now if before else decide(item, [], ())
            sides = self._other_side(item, decision)
            if not (self._may_review(self._member, owners) and self._owns(item, sides)):
                continue
            left = by_id.get(leave.withdraws) if leave.withdraws is not None else leave
            author = left.member_id if left is not None else leave.member_id
            told.append(
                (
                    leave.after,
                    Change(
                        leave.id,
                        self._names.get(leave.member_id, ""),
                        leave.member_id == self._member,
                        leave.at,
                        ("leave taken back",) if leave.withdraws is not None else ("left",),
                        leave.withdraws is None and leave.id not in withdrawn,
                        (),
                        item.currency,
                        tuple(
                            self._names.get(m, "")
                            for m in sorted(owners)
                            if m != author
                            and self._may_review(m, owners)
                            and self._owns(item, sides, m)
                        ),
                        # A leave taken back tells nobody its note any more: only that it was
                        # left, and taken back.
                        leave.note
                        if leave.withdraws is None and leave.id not in withdrawn
                        else None,
                        leave=True,
                    ),
                )
            )
        return told

    def _other_side(self, item: PileItem, decision: Decision) -> list[str]:
        """The balance-sheet accounts `decision` books the row to beyond its bank's side, as
        the books would hold it: a decision that would land it on a carried account leaves it
        where its proposal does; a row nobody decided is where its proposal is."""
        decision = guarded(item, decision, self._carried)
        booked = posted(decision)
        if not booked and item.proposed is not None:
            booked = [item.proposed]
        return [a for a in booked if a.split(":")[0] in HELD]

    def _owns(
        self, item: PileItem, accounts: Sequence[str], member: MemberId | None = None
    ) -> bool:
        """Whether the member, or `member`, owns every account the row is on with `accounts`
        its other side."""
        return self._may_amend(
            self._member if member is None else member,
            [self._owners_of(a) for a in dict.fromkeys([item.account, *accounts])],
        )

    def _counting(self, item: PileItem, formerly: Iterable[str]) -> list[_Counted]:
        """Every ruling that counted on the row, oldest first, by the very rule the books
        decide it by (`applies`), each with how the row was decided just before it and just
        after, and whether the member owned every account the row was on then."""
        undecided = _told_apart_by_nothing([item], self._rulings)
        trusted = {k: v for k, v in lineage([item]).items() if k not in undecided}
        covering = sorted(
            self._rulings.covering([item.review_id], trusted), key=lambda c: c.ruling.id
        )
        formerly = tuple(formerly)
        applied: list[Covered] = []
        found: list[_Counted] = []
        for covered in covering:
            was = decide(item, applied, formerly)
            counts = applies(
                item,
                covered,
                applied,
                formerly,
                owners=self._owners,
                of=self._owners_of,
                may_review=self._may_review,
                may_amend=self._may_amend,
            )
            if not counts:
                continue
            applied.append(covered)
            now = decide(item, applied, formerly)
            found.append(
                _Counted(
                    covered,
                    was,
                    now,
                    self._owns(item, self._other_side(item, was)),
                    self._owns(item, self._other_side(item, now)),
                )
            )
        return found

    def may_leave(self, view: ItemView) -> bool:
        """Whether the member may leave the row for its other owners (`leave`), by the very
        rule `leave` refuses by."""
        return bool(self._left_for(view, self._member))

    def _left_for(self, view: ItemView, author: MemberId) -> tuple[MemberId, ...]:
        """Who a leave by `author` would be for, now: the row waits, `author` reviews it and
        owns every account it is on as the books hold it, and so does each of them; nobody
        when the row is decided, or wholly one member's (docs/review.md, "Leaving a row for
        the other owner")."""
        item = view.item
        owners = self._owners(item)
        if not view.unreviewed or not self._may_review(author, owners):
            return ()
        sides = self._other_side(item, view.decision)
        if not self._owns(item, sides, author):
            return ()
        return tuple(
            sorted(
                m
                for m in owners
                if m != author and self._may_review(m, owners) and self._owns(item, sides, m)
            )
        )

    def leave(self, review_id: str, says: str, note: str | None = None) -> Leave | None:
        """Leave one row for its other owners, with a note of its own, while it waits and
        still says `says`: None when it changed since it was shown, `NotShared` when nobody
        else could be told. It decides nothing."""
        view = self.item(review_id)
        formerly = self._rulings.formerly().get(view.item.account, ())
        if says not in view.item.said(formerly) or not view.unreviewed:
            return None
        if not self._left_for(view, self._member):
            raise NotShared
        return self._rulings.leaves().record(
            member_id=self._member,
            review_id=view.item.review_id,
            says=view.item.says,
            note=note,
            at=self._clock(),
        )

    def left(self, review_id: str) -> Left | None:
        """The leave the row stands under, as the member is told it, or None (`_left`)."""
        return self._left(self.item(review_id))

    def _left(self, view: ItemView, found: Sequence[Leave] | None = None) -> Left | None:
        """The newest leave on the row not taken back, while the row still waits, says what it
        said when it was left, and no ruling that counts on it and says how it is booked came
        after it; and while its author and the member both still review it and own every
        account it is on as the books hold it now. So a decision ends it, taking that decision
        back brings it back, as an undo brings back whatever stood before, and a row moved
        onto one owner's own account takes it, note and all, from the other, until it comes
        back. Told only to its author and those it is for."""
        item = view.item
        if not view.unreviewed:
            return None
        if found is None:
            found = self._rulings.leaves().on([item.review_id])
        withdrawn = {leave.withdraws for leave in found if leave.withdraws is not None}
        kept_leaves = [
            leave
            for leave in found
            if leave.review_id == item.review_id
            and leave.withdraws is None
            and leave.id not in withdrawn
        ]
        if not kept_leaves:
            return None
        latest = kept_leaves[-1]
        formerly = self._rulings.formerly().get(item.account, ())
        if latest.says not in item.said(formerly):
            return None
        kept, _ = standing([step.covered for step in self._counting(item, formerly)])
        if any(c.ruling.action in BOOKING and c.ruling.id > latest.after for c in kept):
            return None
        told = self._left_for(view, latest.member_id)
        mine = latest.member_id == self._member
        if not told or not (mine or self._member in told):
            return None
        return Left(
            latest.id,
            mine,
            self._names.get(latest.member_id, ""),
            tuple(self._names.get(m, "") for m in told if m != self._member),
            latest.at,
            latest.note,
        )

    def lefts(self) -> dict[str, Left]:
        """Every row on the member's desk that stands under a leave, as they are told it."""
        leaves = self._rulings.leaves().on(self._mine)
        if not leaves:
            return {}
        by_row: defaultdict[str, list[Leave]] = defaultdict(list)
        for leave in leaves:
            by_row[leave.review_id].append(leave)
        found = {}
        for view in self._views(self._mine[r] for r in by_row):
            told = self._left(view, by_row[view.item.review_id])
            if told is not None:
                found[view.item.review_id] = told
        return found

    def undo_leave(self, leave_id: int) -> Leave:
        """Take back one of the member's own leaves: from then on it tells nobody anything.
        Anyone else's, one taken back already, an undo itself, or one not on the member's
        desk, is concealed like a missing one."""
        store = self._rulings.leaves()
        found = store.get(leave_id)
        if (
            found is None
            or found.member_id != self._member
            or found.withdraws is not None
            or found.review_id not in self._mine
            or found.id in store.withdrawn()
        ):
            raise Concealed
        try:
            return store.withdraw(found, member_id=self._member, at=self._clock())
        except LeaveTakenBack:
            raise Concealed from None

    def version(self, review_id: str) -> int:
        """The newest ruling recorded on the row, of any kind, an undo's included, or 0 for
        none: what an amendment is bound to, so a save made from a row as it was shown never
        overwrites what anyone recorded on it since. For a member who may not change the row
        now (`may_change`), who could save nothing with it, it stays at the newest ruling their
        history tells them, so it never moves at what a joint owner does to the row while it is
        wholly theirs."""
        found = self._row(review_id)
        if not self.may_change(review_id):
            return max((c.ruling_id for c in self.history(review_id) if not c.leave), default=0)
        covering = self._rulings.covering([found.review_id], lineage([found]))
        return max((c.ruling.id for c in covering), default=0)

    def amend(
        self,
        review_id: str,
        *,
        version: int,
        says: str,
        category: str | None = None,
        parts: Sequence[Part] | None = None,
        words: Words | None = None,
    ) -> Ruling:
        """Change one row on the member's desk, as it was shown (`version`, `says`): book it
        against a category or one of the member's own accounts, split it across `parts`, or
        give it `words`, any of them in one ruling, which one Undo takes back whole.

        A booking or a split reviews the row. Words alone review nothing, unless
        `SAVING_REVIEWS`, when saving them on a row waiting at a suggestion accepts it as
        shown. Every account is checked as `set_account` checks one; a part is in the row's
        own sign, and exactly one part takes the rest (`decision.split`). Raises `Concealed`
        for a row not on the desk or one the member may not change, `Changed` for one that
        changed since it was shown, the refusals `set_account` raises, `TooMuch`,
        `TooManyParts`, and `NotAnAmount` for a share finer than the row's currency is
        written."""
        item = self._row(review_id)
        if item.reconciling:
            raise Fixed
        if item.says != says or self.version(review_id) != version:
            raise Changed
        # Words alone move nothing; a row nobody has decided books to nobody's account yet.
        self._changeable(item, booking=category is not None or parts is not None)
        if category is not None and parts is not None:
            raise ValueError("a row is booked against one category or split, not both")
        words = _words(words)
        if parts is not None:
            if len(parts) > MOST_PARTS:
                raise TooManyParts
            if len(parts) < 2 or any(part.currency != item.currency for part in parts):
                raise ValueError("a split is of two parts or more, in the row's currency")
            for part in parts:
                self._check_target(part.account, [item])
            parts = [
                replace(
                    part,
                    number=None
                    if (number := bounded(part.number, part.currency)) is None
                    else written(number, part.currency),
                )
                for part in parts
            ]
            if any(p.number is not None and not typed(p.number, p.currency) for p in parts):
                raise NotAnAmount(item.currency)
            if split(item.amount, parts, item.currency) is None:
                raise TooMuch
            return self._record(
                Scope.ROW,
                None,
                Action.SPLIT,
                None,
                None,
                {review_id: None},
                parts=parts,
                words=words,
                shown=version,
            )
        if category is not None:
            self._check_target(category, [item])
            return self._record(
                Scope.ROW,
                None,
                Action.ACCOUNT,
                category,
                None,
                {review_id: None},
                words=words,
                shown=version,
            )
        if not words:
            raise ValueError("an amendment changes something")
        view = self.item(review_id)
        if SAVING_REVIEWS and view.actionable and item.proposed is not None:
            return self._record(
                Scope.ROW,
                None,
                Action.ACCEPT,
                None,
                None,
                {review_id: item.proposed},
                words=words,
                shown=version,
            )
        return self._record(
            Scope.ROW, None, Action.WORDS, None, None, {review_id: None}, words=words, shown=version
        )

    def put_back(self, review_id: str, *, version: int, says: str) -> Ruling:
        """Put one row back as its bank sent it and hearth suggested it, or as the ledger holds
        it: unreviewed at its suggestion, with the words its bank or ledger gave it, in one
        ruling, which Undo takes back. Raises as `amend` does."""
        item = self._row(review_id)
        if item.reconciling:
            raise Fixed
        if item.says != says or self.version(review_id) != version:
            raise Changed
        self._changeable(item)
        return self._record(
            Scope.ROW,
            None,
            Action.REOPEN,
            None,
            None,
            {review_id: None},
            words=dict.fromkeys(WORD_FIELDS),
            shown=version,
        )

    def reject(self, review_id: str, note: str | None = None) -> Ruling:
        """One row is not a transaction: book nothing for it; never a row its bank counts in
        the balance it reports (`BanksRow`)."""
        if self._row(review_id).account in self._banks:
            raise BanksRow
        self._changeable(self._row(review_id))
        return self._record(Scope.ROW, None, Action.REJECT, None, note, {review_id: None})

    def _accept(
        self,
        scope: Scope,
        group: str | None,
        rows: Sequence[PileItem],
        shown: Mapping[str, str],
        note: str | None,
    ) -> Acceptance:
        waiting = {
            view.item.review_id: view.item.proposed
            for view in self._views(rows)
            if view.unreviewed and view.item.proposed is not None
        }
        found = {rid: account for rid, account in shown.items() if waiting.get(rid) == account}
        bound = self._holding(Action.ACCEPT, None, found)
        changed = len(set(shown) - set(bound))
        checked = len(found) - len(bound)
        if not bound:
            return Acceptance(None, 0, changed, checked)
        ruling = self._record(scope, group, Action.ACCEPT, None, note, dict(bound))
        return Acceptance(ruling, len(bound), changed, checked)

    def _row(self, review_id: str) -> PileItem:
        item = self._mine.get(review_id)
        if item is None:
            raise Concealed
        return item

    def _record(
        self,
        scope: Scope,
        group: str | None,
        action: Action,
        account: str | None,
        note: str | None,
        rows: Mapping[str, str | None],
        *,
        withdraws: int | None = None,
        parts: Sequence[Part] = (),
        words: Words | None = None,
        shown: int | None = None,
    ) -> Ruling:
        bound = None
        if shown is not None:
            bound = (shown, [i for r in rows for i in (r, *self._mine[r].formerly)])
        if withdraws is None and not self._keeps(action, account, parts, rows):
            raise Checked
        try:
            return self._store(
                scope, group, action, account, note, rows, withdraws, parts, words, bound
            )
        except Stale:
            # Another save was recorded on the row since it was shown, in the very moment
            # between asking and recording: as any save of a row changed since.
            raise Changed from None

    def _change(
        self,
        action: Action,
        account: str | None,
        parts: Sequence[Part],
        review_id: str,
        accepted: str | None,
    ) -> tuple[Transaction, Transaction | None] | None:
        """One row as the books hold it now and as a ruling would book it, or None for a
        ruling that books nothing anew: taking a decision back, or putting a row back, leaves
        it as imported, which every check passes with."""
        item = self._mine[review_id]
        if action is Action.ACCEPT:
            decision = Decision(State.REVIEWED, accepted, None, None)
        elif action is Action.ACCOUNT:
            decision = Decision(State.REVIEWED, account, None, None)
        elif action is Action.SPLIT:
            shares = split(item.amount, parts, item.currency)
            if shares is None:
                return None
            decision = Decision(State.REVIEWED, None, None, None, parts=shares)
        elif action is Action.REJECT:
            decision = Decision(State.REJECTED, None, None, None)
        else:
            return None
        booked = self._booked.get(review_id)
        if booked is None:
            return None
        # As the import wrote it: the ruling replaces whatever books its proposal now, a split
        # on record or another decision, and leaves its bank's posting as it is.
        after = next(iter(reviewed([_imported(item)], {review_id: decision})), None)
        return booked, after if isinstance(after, Transaction) else None

    def _keeps(
        self,
        action: Action,
        account: str | None,
        parts: Sequence[Part],
        rows: Mapping[str, str | None],
    ) -> bool:
        """Whether every balance check the books hold still passes with every one of `rows`
        booked as the ruling books them, proved together as one change (``review.proof``), as
        the recompute proves what was decided: so rows that keep a check only together may be
        decided together."""
        changes = [
            (review_id, *change)
            for review_id, accepted in rows.items()
            if (change := self._change(action, account, parts, review_id, accepted)) is not None
        ]
        together: dict[object, Decimal] = {}
        for review_id, before, after in changes:
            checks = self._counted if self._mine[review_id].proposed == DIFFERENCE else self._checks
            moves = checks.moves(before, after)
            if moves is None:
                return False
            for check, number in moves.items():
                together[check] = together.get(check, Decimal(0)) + number
        return not any(together.values())

    def _holding(
        self, action: Action, account: str | None, rows: Mapping[str, str | None]
    ) -> dict[str, str | None]:
        """The rows of a decision on several that may be recorded: all of them when together
        they keep every check; otherwise those that keep every check on their own, when
        together they do too; none when not even those do."""
        if self._keeps(action, account, (), rows):
            return dict(rows)
        alone = {r: a for r, a in rows.items() if self._keeps(action, account, (), {r: a})}
        return alone if self._keeps(action, account, (), alone) else {}

    def _store(
        self,
        scope: Scope,
        group: str | None,
        action: Action,
        account: str | None,
        note: str | None,
        rows: Mapping[str, str | None],
        withdraws: int | None,
        parts: Sequence[Part],
        words: Words | None,
        shown: tuple[int, Collection[str]] | None,
    ) -> Ruling:
        return self._rulings.record(
            member_id=self._member,
            scope=scope,
            group=group,
            action=action,
            account=account,
            note=note,
            rows=rows,
            says={review_id: self._mine[review_id].says for review_id in rows},
            banks={review_id: self._mine[review_id].bank for review_id in rows},
            at=self._clock(),
            withdraws=withdraws,
            parts=parts,
            words=words,
            shown=shown,
        )

    def _as_laid(self, decision: Decision, item: PileItem) -> Decision:
        """`decision`, or what the books made of it when they laid it: the same rulings decide
        the row as when they were last computed, so the books' own proof of it, which may have
        set it aside, is what the row shows, and the desk and the books never disagree about
        what is decided. A ruling recorded on it since was proved as it was recorded."""
        laid = self._decided.get(item.review_id)
        if laid is not None and _ruling_ids(laid) == _ruling_ids(decision):
            return laid
        return decision

    def _views(self, items: Iterable[PileItem]) -> list[ItemView]:
        rows = list(items)
        decisions = resolve(rows, self._accounts, self._rulings, self._may_review, self._may_amend)
        account = _account(self._accounts)
        return [
            ItemView(
                item,
                self._owners(item),
                self._as_laid(
                    postable(
                        item,
                        guarded(item, decisions[item.review_id], self._carried),
                        self._opens,
                        unknown_is_open=True,
                    ),
                    item,
                ),
                account(item),
                bank_counts=item.account in self._banks,
                moved=Moved.CARD if item.transfer else self._moves(item.group),
                rate=self._rate(item),
                in_books=self._currency is None or item.currency == self._currency,
            )
            for item in rows
        ]

    def _rate(self, item: PileItem) -> Decimal | None:
        if self._currency is None or item.currency == self._currency:
            return Decimal(1)
        return self._rates(item.currency, item.date)


def _booked_as(decision: Decision) -> tuple[object, ...]:
    """How a decision books its row, apart from which ruling made it."""
    return (decision.state, decision.account, decision.parts)


def _ruling_ids(decision: Decision) -> tuple[int | None, int | None]:
    return (
        decision.ruling.id if decision.ruling is not None else None,
        decision.worded.id if decision.worded is not None else None,
    )


def _imported(item: PileItem) -> Transaction:
    """The row as the import wrote it, its bank's posting and a proposal a ruling replaces."""
    units = Amount(item.amount, item.currency)
    return Transaction(
        {"review-id": item.review_id},
        item.date,
        "!",
        item.payee,
        item.narration,
        frozenset(),
        frozenset(),
        [
            Posting(item.account, units, None, None, None, None),
            Posting(item.proposed or UNRESOLVED, -units, None, None, None, None),
        ],
    )


@dataclass(frozen=True, slots=True)
class _Counted:
    """One ruling that counted on a row: how the row was decided just before it and just
    after, and whether the member owned every account it was on then."""

    covered: Covered
    was: Decision
    now: Decision
    before: bool
    after: bool


def _counted_balance(counts: Sequence[Covered]) -> Said:
    """The balance the latest of `counts` that stands says, or None for none."""
    kept, _ = standing(counts)
    facts = kept[-1].facts if kept else None
    return facts.number if facts is not None else None


def _sets(covered: Covered) -> tuple[str, ...]:
    """What one ruling on a row set, in words for its history."""
    ruling = covered.ruling
    if ruling.withdraws is not None:
        return ("taken back",)
    if ruling.action is Action.REOPEN:
        return ("put back",)
    found = {
        Action.ACCEPT: ["accepted"],
        Action.ACCOUNT: ["category"],
        Action.SPLIT: ["split"],
        Action.REJECT: ["excluded"],
    }.get(ruling.action, [])
    named = {"payee": "payee", "narration": "description", "note": "note"}
    found += [named[k] for k in (covered.words or {}) if k in named]
    return tuple(found)


def _words(words: Words | None) -> Words | None:
    """`words` as a ruling keeps them: each of the row's words named, its text, or None for
    the bank's or the ledger's own, an empty text being none; None when none is named."""
    if not words:
        return None
    if set(words) - set(WORD_FIELDS):
        raise ValueError(f"a row's words are {', '.join(WORD_FIELDS)}")
    kept: dict[str, str | None] = {}
    for field, text in words.items():
        if text is not None and (len(text) > LONGEST_WORDS[field] or "\x00" in text):
            raise ValueError(f"a {field} is text of at most {LONGEST_WORDS[field]} characters")
        if text is not None and not storable(text):
            raise ValueError(f"a {field} is text UTF-8 can hold")
        kept[field] = text or None
    return kept
