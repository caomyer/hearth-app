"""Review ids: what names a row for as long as a ruling on it must hold.

The contract is beancount_nextgen's (`bcng.csvimport.triage.review_ids`), and ids made here
are the same as ids made there, so rulings carry across both. An id is a hash of the row's
account, date, amount and whitespace-normalised description, never its position in a file.
Rows that say exactly the same thing are told apart by their order among themselves, the only
thing that differs, so which of two identical rows carries which id cannot change what either
books.

A row Plaid sent is named by Plaid's own transaction id instead (`plaid_review_id`), which
Plaid keeps when it revises the row. A ruling therefore follows the transaction through a
revision, and is bound to what the row said when it was made (`says`), so a ruling on a row the
bank has since changed is not silently kept (``hearth.review.decision``).
"""

import hashlib
import secrets
from collections import Counter
from collections.abc import Collection, Iterable
from datetime import date
from decimal import Decimal

ID_LENGTH = 10


def review_id(account: str, day: date, amount: Decimal, description: str, nth: int = 0) -> str:
    content = (account, day.isoformat(), str(amount), " ".join(description.split()), str(nth))
    return hashlib.sha256("\x1f".join(content).encode()).hexdigest()[:ID_LENGTH]


def review_ids(rows: Iterable[tuple[str, date, Decimal, str]]) -> list[str]:
    """Ids for rows in file order, each (account, date, amount, description)."""
    seen: Counter[tuple[str, date, Decimal, str]] = Counter()
    ids: list[str] = []
    for account, day, amount, description in rows:
        content = (account, day, amount, " ".join(description.split()))
        ids.append(review_id(account, day, amount, description, seen[content]))
        seen[content] += 1
    if len(set(ids)) != len(ids):
        raise ValueError("two different rows share a review id; lengthen the id")
    return ids


def plaid_review_id(transaction_id: str) -> str:
    """The review id of the row Plaid sent as `transaction_id`, whatever it says now."""
    if not transaction_id:
        raise ValueError("a Plaid row needs its transaction id")
    content = ("plaid", transaction_id)
    return hashlib.sha256("\x1f".join(content).encode()).hexdigest()[:ID_LENGTH]


def reconciling_review_id(account: str, cut_over: date) -> str:
    """The review id of the entry that reconciles `account`, carried on from the base from
    `cut_over`, with its bank (``hearth.plaid.opening.Carrying``): one per account and day, so
    the entry derived afresh on every recompute is always the same row, whatever it says."""
    content = ("reconciling", account, cut_over.isoformat())
    return hashlib.sha256("\x1f".join(content).encode()).hexdigest()[:ID_LENGTH]


def says(account: str, day: date, amount: Decimal, currency: str) -> str:
    """What a row says, as a ruling is bound to it: which account, which day, how much.

    Kept with a ruling in place of the row's figures, which the app database never holds, as a
    review id made from them is. A description Plaid tidies, or a category it refines, changes
    none of it: those change the proposal, which binds an accept already.
    """
    content = (account, day.isoformat(), f"{amount.normalize():f}", currency)
    return hashlib.sha256("\x1f".join(content).encode()).hexdigest()[:ID_LENGTH]


def base_entry_id(digest: str, path: str, line: int) -> str:
    """The id of the entry of the imported base at `line` of the file at `path` within it,
    the base being `digest` (``hearth.base``): a place that lasts, as the base can no longer
    change once anything rests on it, and two entries that say the same are still two."""
    content = ("base", digest, path, str(line))
    return hashlib.sha256("\x1f".join(content).encode()).hexdigest()[:ID_LENGTH]


def pair_entry_id(bank: str, card: str) -> str:
    """The id of the card payment hearth booked once from a bank's row and a card's
    (``hearth.plaid.pairing``), named by both rows' review ids, each Plaid's transaction's."""
    content = ("pair", bank, card)
    return hashlib.sha256("\x1f".join(content).encode()).hexdigest()[:ID_LENGTH]


def hand_entry_id(taken: Collection[str] = ()) -> str:
    """A new id for an entry a member makes by hand: random, as it has no place and no bank
    row to be named by, and drawn again should it match any id the books hold (`taken`)."""
    while True:
        found = secrets.token_hex(ID_LENGTH // 2)
        if found not in taken:
            return found


def count_review_id(account: str, day: date) -> str:
    """The review id of what a count of `account` at the end of `day` and the books disagree
    by (``hearth.review.hand``): one per account and day, so the difference derived afresh on
    every recompute is always the same row, whatever it says."""
    content = ("count", account, day.isoformat())
    return hashlib.sha256("\x1f".join(content).encode()).hexdigest()[:ID_LENGTH]
