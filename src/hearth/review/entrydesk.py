"""The desk where a member changes an entry of the household's own ledger, or a card payment
hearth booked once (``hearth.review.entries``, ``docs/editing.md``).

An entry is on a member's desk only when they may change it: an owner of every balance-sheet
account it touches as the ledger has it (``access.may_amend``). Anyone else is told exactly
what they would be told of an entry that does not exist (`Concealed`), for every act. Every
act is bound to what the entry said when it was shown and to the newest ruling on it then
(`version`), checked again inside the transaction that records it, so of two saves from one
showing only one is kept.

A change of facts is proved before it is stored, over the latest books in memory, by the
function the recompute lays it with (``entries.lay``), given the one candidate; a sync or a
change recorded since cannot make the recompute fail, as whatever no longer holds then is set
aside there, saying why.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from functools import cached_property

from beancount.core.amount import Amount
from beancount.core.data import Directive, Transaction

from hearth.accounts import Account
from hearth.amounts import typed, written
from hearth.clock import Clock
from hearth.disclosure import Concealed
from hearth.members import MemberId
from hearth.names import check_named
from hearth.review.decision import NOT_OPEN, split
from hearth.review.desk import (
    MOST_PARTS,
    Changed,
    Checked,
    NotAnAmount,
    NotOpen,
    NotTheirs,
    TooManyParts,
    TooMuch,
    _words,
    bounded,
    owners_of,
)
from hearth.review.entries import (
    BOOKS,
    CATEGORIES,
    HELD,
    Amended,
    Editable,
    Kind,
    MayAmend,
    Opens,
    OwnersOf,
    booked_as,
    fits,
    held_currency,
    laid,
    posted,
    resolve,
    timeline,
    touched,
    with_facts,
)
from hearth.review.hand import (
    NOT_OPEN_THEN,
    Keeping,
    before_counts,
    count_days,
    counted,
    differences,
    made_entry,
)
from hearth.review.history import BROUGHT_BACK, MOVED_AWAY, Change, Said, Value, changed
from hearth.review.ids import count_review_id, hand_entry_id
from hearth.review.proof import Checks
from hearth.review.rulings import (
    WORDS,
    Action,
    Covered,
    Facts,
    Part,
    Ruling,
    RulingStore,
    Scope,
    Stale,
    TakenBack,
    Words,
    check_account,
    standing,
)


class Kept(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """An entry whose day and amount are its bank's: a card payment, or a base entry on an
    account whose balance a bank reports, connected, carried on, matched, postponed or a
    brokerage's, or one holding a security."""

    def __init__(self) -> None:
        super().__init__(
            "its date, amount and account are as the bank sent them, so they stay as they are"
        )


class CountChecked(Checked):
    """A count that would not stand: what it and the books disagree by would break a balance
    check the books hold, or would leave another count that stands no longer standing
    (``review.hand.counted``)."""

    def __init__(self) -> None:
        ValueError.__init__(
            self,
            "your ledger checks a balance this count would change, so it cannot be counted on"
            " that day",
        )


class NotKeptByHand(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """One of the member's own accounts that is not kept by hand, though no bank reports it:
    one above others, holding a security, or kept in more than one currency
    (``review.hand.keeping``)."""

    def __init__(self, why: str) -> None:
        super().__init__(why.removeprefix("it was set aside: ").replace("it is on ", "", 1))


class NotYet(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """An entry made by hand, or a count, dated after today: the books hold what has
    happened."""

    def __init__(self) -> None:
        super().__init__("that day has not come yet")


class OtherCurrency(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """An entry or a part in another currency than an account it is on is kept in
    (``hand.keeping``)."""

    def __init__(self) -> None:
        super().__init__("an entry is in the currency each account it is on is kept in")


class Unbookable(ValueError):  # noqa: N818 - it names a refusal, as Concealed does
    """An entry whose categories cannot be booked again: a card payment, which has none to
    guess, or an entry with none, or with a cost or a price on one."""

    def __init__(self) -> None:
        super().__init__("this entry has no category to change")


@dataclass(frozen=True, slots=True)
class EntryView:
    """An entry on the member's desk: as the ledger has it, as the books hold it now, and
    what may change of it."""

    editable: Editable
    entry: Transaction | None
    """As the books hold it now, every change laid; None while one leaves it out."""
    amended: Amended
    bookable: bool
    facts: bool
    """Whether its day may change, and it may be left out."""
    amount: bool
    """Whether its amount and account may change too."""

    @property
    def entry_id(self) -> str:
        return self.editable.entry_id


@dataclass(frozen=True, slots=True)
class MovedAway:
    """An entry of one of the member's accounts that another owner moved onto an account the
    member does not own: what the member could see of it before, the day and amount it moved
    their account by, which account, and who moved it, by name, and when; nothing of where it
    went, or of anything it says now. They no longer change it: only the owner of the account
    it went to may move it back."""

    account: str
    day: date
    amount: Decimal
    currency: str
    by: str
    at: datetime


class EntryDesk:
    def __init__(
        self,
        member: MemberId,
        *,
        entries: Sequence[Directive],
        editable: Mapping[str, Editable],
        accounts: Sequence[Account],
        rulings: RulingStore,
        may_amend: MayAmend,
        fixed: Collection[str],
        opens: Opens,
        names: Mapping[MemberId, str],
        clock: Clock,
        resolved: Mapping[str, Amended] | None = None,
        laid: Mapping[str, Amended] | None = None,
        by_hand: Mapping[str, str] | None = None,
        keeping: Keeping | None = None,
        counts: Sequence[Covered] = (),
        told: Callable[[], Collection[str]] | None = None,
    ) -> None:
        # Every account the member is told of, asked only when a name they gave is checked
        # (``names.check_named``); without one, every account the books open.
        self._told = told
        self._by_hand = dict(by_hand or {})
        named_now = {a.ledger_account for a in accounts if a.named is not None}
        self._keeping = (keeping or Keeping()).with_named(named_now - set(opens))
        self._counts = tuple(counts)
        self._resolved = dict(resolved or {})
        self._laid = dict(laid or {})
        self._member = member
        self._entries = tuple(entries)
        self._owners = owners_of(accounts)
        self._may_amend = may_amend
        self._rulings = rulings
        self._fixed = frozenset(fixed)
        self._opens = opens
        self._names = names
        self._clock = clock
        self._held = {a.ledger_account for a in accounts}
        self._by_id = {a.id: a for a in accounts}
        self._by_ledger = {a.ledger_account: a for a in accounts}
        self._named = {a.ledger_account for a in accounts if a.named is not None}
        self._editable_ids = frozenset(editable)
        self._made: set[str] = set()
        self._mine, standing = on_desk(member, editable, self._owners, rulings, may_amend)
        self._away = [
            self._moved(found, standing[entry_id])
            for entry_id, found in editable.items()
            if entry_id not in self._mine
            and entry_id in standing
            and any(member in self._owners(a) for a in found.held)
        ]

    # What reads every entry of the books is worked out only when an act or a view needs it,
    # so a desk asked only which entries are the member's (`ids`) reads none of them.

    @cached_property
    def _taken(self) -> set[str]:
        return (
            set(self._editable_ids)
            | {
                str(e.meta["entry-id"])
                for e in self._entries
                if isinstance(e, Transaction) and "entry-id" in (e.meta or {})
            }
            | self._made
        )

    @cached_property
    def _checks(self) -> Checks:
        return Checks(self._entries)

    @cached_property
    def _told_accounts(self) -> frozenset[str]:
        return frozenset(self._told() if self._told is not None else self._opens)

    def _named_by_member(self, account: str) -> None:
        """Refuse `account` as a name the member gave, by the one test of one
        (``names.check_named``), as an account's name the books may keep (`check_account`)."""
        check_named(account, self._told_accounts)
        check_account(account)

    @cached_property
    def _now(self) -> dict[str, Transaction]:
        found: dict[str, Transaction] = {}
        for entry in self._entries:
            entry_id = (
                (entry.meta or {}).get("entry-id") if isinstance(entry, Transaction) else None
            )
            if isinstance(entry_id, str) and entry_id in self._mine:
                assert isinstance(entry, Transaction)  # noqa: S101 - only transactions are named
                found[entry_id] = entry
        return found

    def moved_away(self) -> list[MovedAway]:
        """Every entry of the member's own accounts another owner moved onto an account the
        member does not own, as `MovedAway` tells it, oldest first."""
        return sorted(
            (m for m in self._away if m is not None), key=lambda m: (m.day, m.account, m.at)
        )

    def _moved(self, found: Editable, now: Amended) -> MovedAway | None:
        # The ruling that took it off the member's accounts, last time it left them: what is
        # done to it since, on an account that is not theirs, never moves when it left.
        steps = timeline(found, self._covering(found), self._owners, self._may_amend)
        left = [
            s.covered
            for s in steps
            if self._owned(found, s.before) and not self._owned(found, s.after)
        ]
        if not left or now.facts is None:
            return None
        covered = left[-1]
        mine = [
            p
            for p in found.entry.postings
            if self._member in self._owners(p.account) and p.account not in posted(now)
        ]
        if len(mine) != 1:
            return None
        (posting,) = mine
        units = posting.units
        if not isinstance(units, Amount) or not isinstance(units.number, Decimal):
            return None
        return MovedAway(
            posting.account,
            found.entry.date,
            units.number,
            str(units.currency),
            self._names.get(covered.ruling.member_id, ""),
            covered.ruling.at,
        )

    def entries(self) -> list[EntryView]:
        """Every entry on the member's desk, in the order the books hold them."""
        return [self.entry(entry_id) for entry_id in sorted(self._mine, key=self._order)]

    def _order(self, entry_id: str) -> tuple[date, str]:
        return self._mine[entry_id].entry.date, entry_id

    def entry(self, entry_id: str) -> EntryView:
        found = self._found(entry_id)
        amended = self._amended(found)
        free = not found.facts_kept(self._fixed)
        return EntryView(
            found,
            self._now.get(entry_id),
            amended,
            bookable=found.bookable is not None,
            facts=free,
            amount=free and found.shaped,
        )

    def own_rulings(self) -> list[tuple[int, datetime]]:
        """Every ruling the member recorded, newest first: the only ones a token they send may
        name (``hearth.told``)."""
        return self._rulings.ids_of(self._member)

    def version(self, entry_id: str) -> int:
        """The newest ruling recorded on the entry, of any kind, an undo's included, or 0."""
        found = self._found(entry_id)
        return max((c.ruling.id for c in self._covering(found)), default=0)

    def history(self, entry_id: str) -> list[Change]:
        """Every change that counted on the entry, oldest first: by whom, by name, which the
        other owners of its accounts may be told, as they own it together. A change is told
        if the member owned the entry just before it or just after it, as the rulings up to
        it decide its layers by the very rule the books decide them by (`timeline`, `layers`):
        a move onto another member's own account is told, and the move back, each as that
        alone (`MOVED_AWAY`, `BROUGHT_BACK`); nothing made while it was wholly out of their
        accounts is. A ruling
        that decided nothing, its author not entitled to make it, is told to nobody. What
        stands is what the books hold: a layer they set aside does not stand.

        A change told whole carries each field it changed, as it was just before and just
        after (`Value`), and an entry made by hand is told as added, with what it was made
        as; which of those values the member is shown is the doorway's to judge."""
        found = self._found(entry_id)
        steps = [
            step
            for step in timeline(found, self._covering(found), self._owners, self._may_amend)
            if step.counts
        ]
        kept, _ = standing([step.covered for step in steps])
        stands = {c.ruling.id for c in kept}
        # What the books set aside of the layers the rulings decide (a check one would break)
        # stands no more: the entry as the desk shows it, the books' own layers while they
        # laid these very rulings (`_amended`).
        ours = steps[-1].after if steps else Amended()
        books = self._amended(found)
        for mine, theirs in (
            (ours.booking, books.booking),
            (ours.words, books.words),
            (ours.facts, books.facts),
        ):
            if mine is not None and (theirs is None or theirs.ruling.id != mine.ruling.id):
                stands.discard(mine.ruling.id)
        told: list[Change] = []
        for step in steps:
            before, after = self._owned(found, step.before), self._owned(found, step.after)
            if not (before or after):
                continue
            ruling = step.covered.ruling
            values: tuple[Value, ...] = ()
            if before and after:
                now = self._state(found, step.after)
                if ruling.action is Action.ENTER:
                    values = tuple(v for v in changed({}, now) if v.field != "excluded")
                else:
                    values = changed(self._state(found, step.before), now)
            told.append(
                Change(
                    ruling.id,
                    self._names.get(ruling.member_id, ""),
                    ruling.member_id == self._member,
                    ruling.at,
                    _told(step.covered, before, after),
                    ruling.id in stands,
                    values,
                    held_currency(found),
                )
            )
        return told

    def _state(self, found: Editable, layered: Amended) -> dict[str, Said]:
        """The entry as `layered` make it, as a history tells it: its category or split, its
        words, its day, the account and amount of its one balance-sheet posting, and whether
        it is left out of the books."""
        excluded = (
            layered.facts is not None
            and layered.facts.facts is not None
            and (layered.facts.facts.removed)
        )
        if excluded:
            layered = replace(layered, facts=None)
        entry, _ = laid(found, layered, self._opens)
        if entry is None:
            entry = found.entry
        categories = [p for p in entry.postings if p.account.split(":")[0] in CATEGORIES]
        held = [p for p in entry.postings if p.account.split(":")[0] in HELD]
        category: Said = None
        if len(categories) == 1:
            category = categories[0].account
        elif categories:
            # Each part in the sign of the entry's balance-sheet side, as the editor takes and
            # shows a split: what a person typed is what its history says.
            category = tuple(
                (p.account, -p.units.number)
                for p in categories
                if isinstance(p.units, Amount) and p.units.number is not None
            )
        one = held[0] if len(held) == 1 else None
        number = one.units.number if one is not None and isinstance(one.units, Amount) else None
        note = (entry.meta or {}).get("note")
        return {
            "category": category,
            "payee": entry.payee or None,
            "description": entry.narration or None,
            "note": note if isinstance(note, str) else None,
            "date": entry.date,
            "account": one.account if one is not None else None,
            "amount": number,
            "excluded": excluded,
        }

    def _owned(self, found: Editable, layered: Amended) -> bool:
        """Whether the member owns `found` as `layered` make it: every account it posts to as
        the ledger has it, and every one its facts move it onto."""
        return self._may_amend(self._member, touched(found, self._owners, posted(layered)))

    def amend(
        self,
        entry_id: str,
        *,
        version: int,
        says: str,
        category: str | None = None,
        parts: Sequence[Part] | None = None,
        words: Words | None = None,
        facts: Facts | None = None,
    ) -> Ruling:
        """Change one entry on the member's desk, as it was shown (`version`, `says`): book its
        categories against one category or split them across `parts`, give it `words`, and,
        on an entry no bank reports any account of, set its `facts`, the whole layer, each
        None for the ledger's own; any of them in one ruling, which one Undo takes back whole.

        Raises `Concealed` for an entry not on the desk, `Changed` for one changed since it
        was shown, `Unbookable`, `Kept`, `Checked`, `NotTheirs` for an account that is not the
        member's, `NotOpen`, `TooMuch` and `TooManyParts`."""
        found, action, category, parts, words, facts = self._amending(
            entry_id, version, says, category, parts, words, facts
        )
        return self._record(
            found,
            action,
            category,
            parts=parts or (),
            words=words,
            facts=facts,
            shown=version,
        )

    def moves(self, entry_id: str) -> list[Account]:
        """The member's own accounts `amend` would move the entry onto, a change of its
        account alone, as it is now: the very checks `amend` makes, so what the app offers is
        exactly what it takes."""
        found = self._found(entry_id)
        version = self.version(entry_id)
        accepted = []
        for account in sorted(self._by_ledger.values(), key=lambda a: (a.name, a.id)):
            if self.account(account.id) is None:
                continue
            try:
                self._amending(
                    entry_id,
                    version,
                    found.says,
                    None,
                    None,
                    None,
                    Facts(account=account.ledger_account),
                )
            except Concealed, ValueError:
                continue
            accepted.append(account)
        return accepted

    def _amending(
        self,
        entry_id: str,
        version: int,
        says: str,
        category: str | None,
        parts: Sequence[Part] | None,
        words: Words | None,
        facts: Facts | None,
    ) -> tuple[Editable, Action, str | None, Sequence[Part] | None, Words | None, Facts | None]:
        """Every check `amend` makes, raising as it does, and what it would record."""
        found = self._found(entry_id)
        if found.says != says or self.version(entry_id) != version:
            raise Changed
        if category is not None and parts is not None:
            raise ValueError("an entry is booked against one category or split, not both")
        words = _words(words)
        if parts is not None:
            parts = [self._written(part) for part in parts]
        if words is not None and found.kind is Kind.PAIR and words.get("payee") is not None:
            raise ValueError("a card payment's payee says it is one, on both accounts")
        now = self._amended(found)
        if facts is not None:
            facts = self._facts(found, facts, now)
        target = facts.account if facts is not None else None
        if not self._may_amend(self._member, touched(found, self._owners, [target, *posted(now)])):
            raise NotTheirs
        shaped = self._shaped(found, facts, now)
        if category is not None or parts is not None:
            self._booking(found, shaped, category, parts)
        elif shaped is not None and now.booking is not None:
            # The booking standing now must still hold on the entry as its new facts make it.
            booked, _ = booked_as(found, shaped, now.booking, self._opens)
            if booked is None:
                raise TooMuch
        if category is None and parts is None and words is None and facts is None:
            raise ValueError("an amendment changes something")
        action = (
            Action.ACCOUNT
            if category is not None
            else Action.SPLIT
            if parts is not None
            else Action.FACTS
            if facts is not None
            else Action.WORDS
        )
        self._prove(found, now, action, category, parts or (), words, facts)
        return found, action, category, parts, words, facts

    def put_back(self, entry_id: str, *, version: int, says: str) -> Ruling:
        """Put one entry back as the ledger had it, or a card payment as hearth booked it:
        its categories, its words and its facts the ledger's own, in one ruling, which Undo
        takes back. Raises as `amend` does."""
        found = self._found(entry_id)
        if found.says != says or self.version(entry_id) != version:
            raise Changed
        now = self._amended(found)
        if not self._may_amend(self._member, touched(found, self._owners, posted(now))):
            raise NotTheirs
        facts = None
        if found.kind is Kind.HAND:
            # An entry made by hand has no original: putting it back takes it out.
            facts = Facts(removed=True, touches=found.held)
        elif found.kind is Kind.BASE and not found.facts_kept(self._fixed):
            facts = Facts(touches=found.held)
        words = dict.fromkeys(field for field in WORDS if _says(found, field))
        self._prove(found, now, Action.REOPEN, None, (), words, facts)
        return self._record(found, Action.REOPEN, None, words=words, facts=facts, shown=version)

    def _not_kept(self, account: str) -> ValueError:
        """Why the member may make no entry or count on `account`: only of one of their own is
        it told why it is not kept by hand, so of an account of anyone else's, or of none, the
        answer is always the same."""
        if account in self._held and self._may_amend(self._member, [self._owners(account)]):
            if account in self._fixed:
                return Kept()
            why = self._keeping.why_not.get(account)
            if why is not None:
                return NotKeptByHand(why)
        return NotTheirs()

    def set_aside_by_hand(self) -> dict[str, str]:
        """Each of the member's own entries made by hand, and counts, that the books lay
        nowhere, with why (``Books.by_hand``): what the desk tells of them is what the books
        made of them."""
        mine = {
            c.review_id
            for c in self._rulings.made()
            if c.ruling.member_id == self._member and c.ruling.withdraws is None
        }
        return {made_id: why for made_id, why in self._by_hand.items() if made_id in mine}

    @property
    def _today(self) -> date:
        """The household's own day, as the clock reads it where hearth runs."""
        return self._clock().astimezone().date()

    def _new_part(self, account: str, currency: str, mine: Collection[str]) -> None:
        """Refuse a part of an entry made by hand onto `account`, as `enter` refuses one: a
        category, or one of the member's accounts kept by hand in the entry's currency."""
        root = account.split(":")[0]
        if root in HELD and account not in mine:
            raise NotTheirs
        if root in HELD and self._keeping.currencies[account] != currency:
            raise OtherCurrency
        if root not in HELD | CATEGORIES:
            raise NotTheirs

    def new_parts(self, account: str) -> list[Account]:
        """The member's own accounts a part of a new entry on `account` may go to: the very
        check `enter` makes of each part, so what the app offers is exactly what it takes."""
        currency = self.currency_of(account)
        mine = self.kept_by_hand()
        accepted = []
        for ledger in mine:
            try:
                self._new_part(ledger, currency, mine)
            except ValueError:
                continue
            found = self.own(ledger)
            if found is not None:
                accepted.append(found)
        return accepted

    def ids(self) -> frozenset[str]:
        """The id of every entry on the member's desk: an entry's id is told only to whoever
        may change it."""
        return frozenset(self._mine)

    def account(self, account_id: str) -> Account | None:
        """One of the member's own accounts, by its id; None for anyone else's, or none."""
        found = self._by_id.get(account_id)
        if found is None or not self._may_amend(self._member, [found.owners]):
            return None
        return found

    def own(self, ledger_account: str) -> Account | None:
        """One of the member's own accounts, by its ledger name; None for anyone else's."""
        found = self._by_ledger.get(ledger_account)
        if found is None or not self._may_amend(self._member, [found.owners]):
            return None
        return found

    def shared_with(self, account: Account) -> list[str]:
        """Who else owns `account`, one of the member's own, by name: whom anything put on it
        is shown to, as they own it too."""
        return sorted(self._names.get(m, "") for m in account.owners if m != self._member)

    def counted_on(self, ledger_account: str) -> date | None:
        """The day the member's account kept by hand was last counted, as the books hold its
        counts; None for one never counted."""
        return max(
            (day for account, day in count_days(self._entries) if account == ledger_account),
            default=None,
        )

    def waiting_difference(self, ledger_account: str) -> tuple[date, Decimal] | None:
        """The latest difference between a count of an account kept by hand and the books that
        still waits in Review, placed or confirmed by nobody, as Review holds it: its day, and
        what it moved the account by. Once it is placed or confirmed, an earlier one still
        waiting is the one told. None when nothing waits on the account."""
        waiting = [
            (e.date, p.units.number)
            for e in differences(self._entries)
            if e.flag == "!"
            for p in e.postings
            if p.account == ledger_account
            and isinstance(p.units, Amount)
            and p.units.number is not None
        ]
        return max(waiting, default=None)

    def kept_by_hand(self) -> list[str]:
        """The member's own accounts kept by hand, which entries may be made on and counted:
        each balance-sheet account they own that the books keep by hand (``Books.keeping``):
        no bank reports its balance, it holds no security, has no account beneath it, and is
        kept in one currency."""
        return sorted(
            account
            for account in self._held
            if account in self._keeping.currencies
            and self._may_amend(self._member, [self._owners(account)])
        )

    def currency_of(self, account: str) -> str:
        """The currency an entry or count on `account`, one of the member's accounts kept by
        hand, is in; raises as making an entry on it does otherwise."""
        if account not in self.kept_by_hand():
            raise self._not_kept(account)
        return self._keeping.currencies[account]

    def enter(
        self,
        account: str,
        *,
        day: date,
        number: Decimal,
        currency: str,
        category: str | None = None,
        parts: Sequence[Part] | None = None,
        words: Words | None = None,
    ) -> tuple[Ruling, str]:
        """Make an entry by hand on one of the member's accounts kept by hand: `number` on
        `account` on `day`, in its own sign, the money going to one `category` or across
        `parts`, each a category or another of the member's accounts kept by hand, one of them
        taking the rest; with its `words`. Returns the ruling, which Undo takes back, and the
        entry's id, which every later change names.

        Raises `NotTheirs` for an account that is not the member's, `Kept` for one whose
        balance a bank reports, `NotOpen`, `Checked`, `TooLarge`, `TooMuch` and
        `TooManyParts`."""
        mine = self.kept_by_hand()
        if currency != self.currency_of(account):
            raise OtherCurrency
        if day > self._today:
            raise NotYet
        found = bounded(number, currency)
        if found is None or found == 0 or not typed(found, currency):
            raise NotAnAmount(currency)
        found = written(found, currency)
        if (category is None) == (parts is None):
            raise ValueError("an entry made by hand goes to one category, or is split")
        if category is not None:
            self._named_by_member(category)
            if category.split(":")[0] not in CATEGORIES:
                raise NotTheirs
            parts = [Part(category, None, currency)]
        assert parts is not None  # noqa: S101 - a category or parts, refused otherwise
        parts = [self._written(part) for part in parts]
        if len(parts) > MOST_PARTS:
            raise TooManyParts
        if any(part.currency != currency for part in parts):
            raise OtherCurrency
        for part in parts:
            self._named_by_member(part.account)
            self._new_part(part.account, currency, mine)
            self._open(part.account, day, currency)
        if account not in self._named:
            self._open(account, day, currency)
        if any(p.number is not None and not typed(p.number, currency) for p in parts):
            raise NotAnAmount(currency)
        if split(found, parts, currency) is None:
            raise TooMuch
        words = _words(words)
        entry_id = hand_entry_id(self._taken)
        facts = Facts(day, account, found, touches=(account,))
        covered = Covered(
            entry_id,
            _proposed(self._member, Action.ENTER, self._clock()),
            None,
            None,
            None,
            tuple(parts),
            words,
            False,
            facts,
        )
        entry = made_entry(covered)
        if entry is None:
            raise TooMuch
        if not self._checks.keeps(None, entry):
            raise Checked
        made = Editable(entry_id, entry, Kind.HAND)
        ruling = self._rulings.record(
            member_id=self._member,
            scope=Scope.ROW,
            group=None,
            action=Action.ENTER,
            account=None,
            note=None,
            rows={entry_id: None},
            says={entry_id: made.says},
            at=self._clock(),
            parts=parts,
            words=words,
            facts=facts,
        )
        self._taken.add(entry_id)
        self._made.add(entry_id)
        return ruling, entry_id

    def count(self, account: str, *, day: date, number: Decimal) -> Ruling:
        """Say what one of the member's accounts kept by hand holds at the end of `day`. The
        books are checked against it from then on; on an account the member named, the first
        count says what it held, and after it, what the books and each count disagree by waits
        in Review. A count on the same account and day again replaces it.

        Raises `NotTheirs`, `Kept`, `NotKeptByHand`, `NotOpen` for a day the account is not
        open to the day after, `CountChecked` for a count that would not stand, and
        `TooLarge`."""
        currency = self.currency_of(account)
        if day > self._today:
            raise NotYet
        found = bounded(number, currency)
        if found is None or not typed(found, currency):
            raise NotAnAmount(currency)
        # A count of nothing is of nothing, never of "-0".
        found = written(abs(found) if found == 0 else found, currency)
        count_id = count_review_id(account, day)
        facts = Facts(day, account, found, touches=(account,))
        self._stands(
            Covered(
                count_id,
                _proposed(self._member, Action.COUNT, self._clock()),
                None,
                None,
                None,
                (),
                None,
                False,
                facts,
            )
        )
        return self._rulings.record(
            member_id=self._member,
            scope=Scope.ROW,
            group=None,
            action=Action.COUNT,
            account=None,
            note=None,
            rows={count_id: None},
            says={count_id: count_id},
            at=self._clock(),
            facts=facts,
        )

    def _stands(self, proposed: Covered) -> None:
        """Refuse a count unless it stands beside every count on record, as the recompute
        derives them over the books (``review.hand.counted``), and leaves every count that
        stands now standing."""
        base = before_counts(self._entries)
        others = [c for c in self._counts if c.review_id != proposed.review_id]
        before = counted(base, others, self._keeping)
        after = counted(base, [*others, proposed], self._keeping)
        why = after.reasons.get(proposed.review_id)
        if why == NOT_OPEN_THEN:
            raise NotOpen
        if why is not None or not set(after.reasons) - {proposed.review_id} <= set(before.reasons):
            raise CountChecked

    def undo(self, ruling_id: int) -> Ruling:
        """Take back one of the member's own changes to an entry on their desk, once: whatever
        it changed is as it was before it. A later change that leaned on its facts is set
        aside at the recompute, saying why. Anyone else's, one taken back already, an undo
        itself, or none, is concealed like a missing one."""
        found = self._rulings.get(ruling_id)
        if found is None:
            raise Concealed
        ruling, covered = found
        if ruling.action in (Action.ENTER, Action.COUNT):
            return self._take_back_made(ruling, covered)
        mine = [entry_id for entry_id in covered if entry_id in self._mine]
        mine += [
            entry_id
            for entry_id, entry in self._mine.items()
            if entry_id not in mine and set(entry.formerly) & set(covered)
        ]
        if (
            ruling.member_id != self._member
            or ruling.withdraws is not None
            or len(mine) != 1
            or self._rulings.withdrawn(ruling_id)
        ):
            raise Concealed
        (entry_id,) = mine
        try:
            return self._record(self._mine[entry_id], Action.REOPEN, None, withdraws=ruling.id)
        except TakenBack:
            raise Concealed from None

    def _written(self, part: Part) -> Part:
        """`part` as it is recorded: within the bound, and written as its currency is."""
        number = bounded(part.number, part.currency)
        return replace(part, number=None if number is None else written(number, part.currency))

    def _take_back_made(self, ruling: Ruling, covered: Sequence[str]) -> Ruling:
        """Take back one of the member's own entries made by hand, or counts, whether or not
        the books hold it yet: on an account kept by hand that is still theirs."""
        facts = self._rulings.facts(ruling.id)
        if (
            ruling.member_id != self._member
            or len(covered) != 1
            or facts is None
            or facts.account not in self.kept_by_hand()
            or self._rulings.withdrawn(ruling.id)
        ):
            raise Concealed
        (made_id,) = covered
        try:
            return self._rulings.record(
                member_id=self._member,
                scope=Scope.ROW,
                group=None,
                action=Action.REOPEN,
                account=None,
                note=None,
                rows={made_id: None},
                says={made_id: made_id},
                at=self._clock(),
                withdraws=ruling.id,
            )
        except TakenBack:
            raise Concealed from None

    def _found(self, entry_id: str) -> Editable:
        found = self._mine.get(entry_id)
        if found is None:
            raise Concealed
        return found

    def _covering(self, found: Editable) -> list[Covered]:
        lineage = {found.entry_id: found.formerly} if found.formerly else {}
        return list(self._rulings.covering([found.entry_id], lineage))

    def _amended(self, found: Editable) -> Amended:
        """The entry's layers as the rulings on record decide them, or as the books laid and
        proved them while no ruling has been recorded on it since they were computed: one
        source, so the desk and the books never disagree about what is decided."""
        decided = resolve({found.entry_id: found}, self._rulings, self._owners, self._may_amend)
        now = decided.get(found.entry_id, Amended())
        if self._resolved.get(found.entry_id, Amended()) == now:
            return self._laid.get(found.entry_id, now)
        return now

    def _facts(self, found: Editable, facts: Facts, now: Amended) -> Facts:
        """`facts` as they are recorded, the entry's accounts beside them, or a refusal."""
        if found.facts_kept(self._fixed):
            raise Kept
        if facts.account is not None:
            self._named_by_member(facts.account)
            if facts.account.split(":")[0] not in HELD or facts.account not in self._held:
                raise NotTheirs
            if facts.account in self._fixed:
                raise Kept
        currency = held_currency(found)
        number = bounded(facts.number, currency)
        facts = replace(
            facts,
            number=None if number is None or currency is None else written(number, currency),
        )
        if (facts.account is not None or facts.number is not None) and not found.shaped:
            raise ValueError("only an entry of one amount on one account changes either")
        if facts.number is not None and (
            facts.number == 0 or currency is None or not typed(facts.number, currency)
        ):
            raise NotAnAmount(currency)
        recorded = replace(facts, touches=found.held)
        why = fits(found, recorded, self._fixed, self._opens)
        if why == NOT_OPEN:
            raise NotOpen
        if why is not None:
            raise Kept
        return recorded

    def _shaped(self, found: Editable, facts: Facts | None, now: Amended) -> Transaction | None:
        """The entry as its facts will be once this change is laid, or None for one left out;
        as the ledger has it when the change sets no facts and none stand."""
        if facts is not None:
            return with_facts(found, facts)
        standing = now.facts.facts if now.facts is not None else None
        if standing is not None and fits(found, standing, self._fixed, self._opens) is None:
            return with_facts(found, standing)
        return found.entry

    def _booking(
        self,
        found: Editable,
        entry: Transaction | None,
        category: str | None,
        parts: Sequence[Part] | None,
    ) -> None:
        if found.bookable is None:
            raise Unbookable
        if entry is None:
            raise ValueError("an entry left out of the books has nothing to book")
        now = replace(found, entry=entry)
        bookable = now.bookable
        if bookable is None:
            raise Unbookable
        amount, currency = bookable
        if category is not None:
            self._named_by_member(category)
            if category.split(":")[0] not in CATEGORIES:
                raise NotTheirs
            self._open(category, entry.date, currency)
            return
        assert parts is not None  # noqa: S101 - a booking is a category or parts
        if len(parts) > MOST_PARTS:
            raise TooManyParts
        if len(parts) < 2 or any(part.currency != currency for part in parts):
            raise ValueError("a split is of two parts or more, in the entry's currency")
        for part in parts:
            self._named_by_member(part.account)
            if part.account.split(":")[0] not in CATEGORIES:
                raise NotTheirs
            self._open(part.account, entry.date, currency)
        if any(p.number is not None and not typed(p.number, currency) for p in parts):
            raise NotAnAmount(currency)
        if split(amount, parts, currency) is None:
            raise TooMuch

    def _open(self, account: str, day: date, currency: str) -> None:
        """Refuse a category the books hold but not open on `day` in `currency`; one they do
        not open yet opens with the ruling, as every category a ruling names does."""
        found = self._opens.get(account)
        if found is None:
            return
        opened, closed, currencies = found
        if not (
            opened <= day
            and (closed is None or day <= closed)
            and (currencies is None or currency in currencies)
        ):
            raise NotOpen

    def _prove(
        self,
        found: Editable,
        now: Amended,
        action: Action,
        category: str | None,
        parts: Sequence[Part],
        words: Words | None,
        facts: Facts | None,
    ) -> None:
        """Refuse a change unless the books, with the entry as it would make it in place of
        how they hold it now, keep every balance check on every account either touches, a
        category's as much as a bank account's, and every account above them: proved as the
        recompute proves it (``review.proof``), so nothing the desk takes fails a recompute."""
        ruling = Ruling(0, self._member, Scope.ROW, None, action, category, None, self._clock())
        change = Covered(
            found.entry_id, ruling, None, found.says, None, tuple(parts), words, False, facts
        )
        layered = replace(
            now,
            booking=change if action in BOOKS else now.booking,
            words=change if words is not None else now.words,
            facts=change if facts is not None else now.facts,
        )
        standing = layered.facts.facts if layered.facts is not None else None
        if standing is not None and fits(found, standing, self._fixed, self._opens) is not None:
            # As the recompute lays it: facts that no longer fit decide nothing.
            layered = replace(layered, facts=None)
        # A category the books do not open yet opens with the ruling (``ownbooks._ruled``).
        named = [*([category] if category else []), *(part.account for part in parts)]
        opens = {
            **{a: (date.min, None, None) for a in named if a not in self._opens},
            **self._opens,
        }
        entry, _ = laid(found, layered, opens)
        if not self._checks.keeps(self._now.get(found.entry_id), entry):
            raise Checked

    def _record(
        self,
        found: Editable,
        action: Action,
        account: str | None,
        *,
        parts: Sequence[Part] = (),
        words: Words | None = None,
        facts: Facts | None = None,
        shown: int | None = None,
        withdraws: int | None = None,
    ) -> Ruling:
        ids = [found.entry_id, *found.formerly]
        try:
            return self._rulings.record(
                member_id=self._member,
                scope=Scope.ROW,
                group=None,
                action=action,
                account=account,
                note=None,
                rows={found.entry_id: None},
                says={found.entry_id: found.says},
                at=self._clock(),
                withdraws=withdraws,
                parts=parts,
                words=words,
                shown=(shown, ids) if shown is not None else None,
                facts=facts,
            )
        except Stale:
            raise Changed from None


def on_desk(
    member: MemberId,
    editable: Mapping[str, Editable],
    owners: OwnersOf,
    rulings: RulingStore,
    may_amend: MayAmend,
) -> tuple[dict[str, Editable], dict[str, Amended]]:
    """Every entry on `member`'s desk, and what the rulings on record make of every entry they
    own as the ledger has it. An entry as it stands is the member's to see and change only
    while they own every account it posts to now, as well as every one it posted to as the
    ledger has it. Reads no entry of the books but those `editable` holds."""
    owned = {
        entry_id: found
        for entry_id, found in editable.items()
        if may_amend(member, touched(found, owners))
    }
    standing = resolve(owned, rulings, owners, may_amend)
    mine = {
        entry_id: found
        for entry_id, found in owned.items()
        if entry_id not in standing
        or may_amend(member, touched(found, owners, posted(standing[entry_id])))
    }
    return mine, standing


def _proposed(member: MemberId, action: Action, at: datetime) -> Ruling:
    """A ruling as it would be recorded, to lay what it makes before recording it."""
    return Ruling(0, member, Scope.ROW, None, action, None, None, at)


def _says(found: Editable, field: str) -> bool:
    """Whether putting `found` back names `field`: every word, but a card payment's payee,
    which nobody gives it."""
    return not (found.kind is Kind.PAIR and field == "payee")


def _sets(covered: Covered) -> tuple[str, ...]:
    """What one change set, in words for its history."""
    ruling = covered.ruling
    if ruling.withdraws is not None:
        return ("taken back",)
    if ruling.action is Action.REOPEN:
        return ("put back",)
    if ruling.action is Action.ENTER:
        return ("added",)
    found: list[str] = []
    if ruling.action is Action.ACCOUNT:
        found.append("category")
    if ruling.action is Action.SPLIT:
        found.append("split")
    named = {"payee": "payee", "narration": "description", "note": "note"}
    found += [named[k] for k, v in (covered.words or {}).items() if k in named]
    facts = covered.facts
    if facts is not None:
        if facts.removed:
            found.append("left out")
        found += [
            name
            for name, value in (
                ("date", facts.day),
                ("account", facts.account),
                ("amount", facts.number),
            )
            if value is not None
        ]
    return tuple(found)


def _told(covered: Covered, before: bool, after: bool) -> tuple[str, ...]:
    """What a change is told as to a member who owned the entry before it, after it, or both:
    whole while it was theirs throughout; else only that it took the entry out of their
    accounts, or brought it back into them, never what else it set."""
    if before and after:
        return _sets(covered)
    return (MOVED_AWAY,) if before else (BROUGHT_BACK,)
