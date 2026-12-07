"""The ledger as its members have reviewed it.

Every transaction is in the ledger from the moment it is imported. One nobody has checked is
flagged `!` and balanced against the account the import proposed; the ledger file stays as the
import wrote it, and the rulings live in the app database. Each recompute lays the rulings
over the entries: a reviewed row becomes `*` against the account it was reviewed as, a
rejected row books nothing, and an unreviewed row stays exactly as imported, flag and all, so
every figure can say how much of it rests on rows nobody has looked at.
"""

from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping
from typing import Any

from beancount.core.amount import Amount
from beancount.core.data import Directive, Transaction

from hearth.review.decision import Decision, State
from hearth.review.rulings import Ruling, Words

REVIEWED_FLAG = "*"


Key = Callable[[Transaction], Hashable | None]
"""Which decision of a mapping an entry takes, if any: by default its review id."""


def reviewed(
    entries: Iterable[Directive], decisions: Mapping[Any, Decision], key: Key | None = None
) -> Iterator[Directive]:
    """`entries` with every decided review row as its decision makes it, each by `key`: by
    its review id unless told, or by what the books hold the row by (``hearth.books``)."""
    for entry in entries:
        decision = _decision(entry, decisions, key) if isinstance(entry, Transaction) else None
        if decision is None:
            yield entry
            continue
        assert isinstance(entry, Transaction)  # noqa: S101 - only transactions are decided
        if decision.state is State.UNREVIEWED:
            yield _worded(entry, decision)
        elif decision.state is State.REVIEWED:
            yield _worded(_booked(entry, decision), decision)
        # A rejected row is not a transaction, so nothing of it is yielded.


def _decision(
    entry: Transaction, decisions: Mapping[Any, Decision], key: Key | None = None
) -> Decision | None:
    if entry.flag != "!":
        return None
    if key is not None:
        found = key(entry)
        return None if found is None else decisions.get(found)
    review_id = entry.meta.get("review-id") if isinstance(entry.meta, dict) else None
    return decisions.get(review_id) if isinstance(review_id, str) else None


def _booked(entry: Transaction, decision: Decision) -> Transaction:
    """The row flagged reviewed, its proposal replaced by the account it was reviewed as.

    `read_pile` has already refused a review row that is not exactly the bank's posting and
    the proposal, so the second posting is the one a ruling decides.
    """
    bank, proposal = entry.postings
    if decision.parts:
        units = proposal.units
        assert isinstance(units, Amount)  # noqa: S101 - `read_pile` refuses a row without one
        # Each part balances its share of the bank's posting, in the books' own sign.
        parts = [
            proposal._replace(account=account, units=Amount(-share, units.currency))
            for account, share in decision.parts
        ]
        return entry._replace(flag=REVIEWED_FLAG, postings=[bank, *parts])
    account = decision.account or proposal.account
    return entry._replace(flag=REVIEWED_FLAG, postings=[bank, proposal._replace(account=account)])


WAS_PAYEE = "was-payee"
WAS_NARRATION = "was-narration"
NOTE = "note"
WAS_NOTE = "was-note"
AMENDED = "amended"
"""The metadata a row a member gave words to carries: the bank's or the ledger's own payee and
description, where the member changed them, the member's note, and the ruling that gave them,
which names no member, so the books file traces every change (``docs/editing.md``)."""


def _worded(entry: Transaction, decision: Decision) -> Transaction:
    """The row with the words its decision gives it, its own kept beside them; as it is when
    nobody gave it any."""
    words, ruling = decision.words, decision.worded
    if not words or ruling is None:
        return entry
    return lay_words(entry, words, ruling)


def lay_words(entry: Transaction, words: Words, ruling: Ruling) -> Transaction:
    """`entry` with the `words` `ruling` gives it, its own kept beside them."""
    meta = dict(entry.meta or {})
    payee, narration = entry.payee, entry.narration
    if words.get("payee") is not None and words["payee"] != entry.payee:
        meta[WAS_PAYEE] = entry.payee or ""
        payee = words["payee"]
    if words.get("narration") is not None and words["narration"] != entry.narration:
        meta[WAS_NARRATION] = entry.narration or ""
        narration = words["narration"]
    note = words.get("note")
    if note is not None and note != meta.get(NOTE):
        if isinstance(meta.get(NOTE), str):
            meta[WAS_NOTE] = meta[NOTE]
        meta[NOTE] = note
    if meta == entry.meta and (payee, narration) == (entry.payee, entry.narration):
        return entry
    meta[AMENDED] = str(ruling.id)
    return entry._replace(meta=meta, payee=payee, narration=narration)
