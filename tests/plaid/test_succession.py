"""Which rows a bank connected again sent are the rows it sent before (``booking._one_to_one``):
only the same day, amount, currency and description, each the other's only such row nearby."""

import random
import time
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from hearth.plaid import booking
from hearth.plaid.client import Transaction

DAY = date(2026, 1, 10)


def row(
    transaction_id: str,
    amount: str,
    day: date = DAY,
    name: str | None = "ZQ GROCER",
    merchant: str | None = None,
    currency: str = "USD",
) -> Transaction:
    return Transaction(
        transaction_id=transaction_id,
        account_id="acct",
        day=day,
        authorized_date=None,
        amount=Decimal(amount),
        currency=currency,
        name=name,
        merchant_name=merchant,
        original_description=None,
        category=None,
        pending=False,
        pending_transaction_id=None,
    )


def pairs(gone: list[Transaction], sent: list[Transaction]) -> list[tuple[str, str]]:
    held, _, _ = booking._one_to_one(gone, sent)
    return sorted((was.transaction_id, now.transaction_id) for was, now in held)


def test_the_same_transaction_sent_again_is_the_row_it_was() -> None:
    assert pairs([row("old", "40.00")], [row("new", "40.00")]) == [("old", "new")]


def test_another_companys_charge_of_the_same_amount_on_the_same_day_is_not_it() -> None:
    """The grocer's row is gone from the new connection, which has a bookshop's of the same
    amount that day: they are two transactions, so the bookshop inherits nothing of the
    grocer's, and is asked as any new row is."""
    gone = [row("grocer", "40.00", name="ZQ GROCER")]
    sent = [row("bookshop", "40.00", name="ZQ BOOKSHOP")]

    held, unsure, _ = booking._one_to_one(gone, sent)

    assert held == []
    assert unsure == {}


def test_a_row_with_words_and_one_without_are_not_told_to_be_one() -> None:
    assert pairs([row("old", "40.00")], [row("new", "40.00", name=None)]) == []
    assert pairs([row("old", "40.00", name=None)], [row("new", "40.00", name=None)]) == [
        ("old", "new")
    ]


def test_the_bank_tidying_its_words_is_still_the_one_transaction() -> None:
    """The same words, whatever their case or spacing."""
    gone = [row("a", "40.00", name="Zq  Kiosk"), row("b", "9.00", name="zq grocer", merchant="Zq")]
    sent = [row("c", "40.00", name="ZQ KIOSK"), row("d", "9.00", name="ZQ GROCER", merchant="zq")]

    assert pairs(gone, sent) == [("a", "c"), ("b", "d")]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("STARBUCKS #1234 SEATTLE WA", "STARBUCKS #5678 PORTLAND OR"),
        ("VENMO *ZQ ALDER", "VENMO *ZQ BIRCH"),
        ("ATM WITHDRAWAL 12 MAIN ST", "ATM WITHDRAWAL 9 ELM ST"),
        ("Starbucks Store 01234", "STARBUCKS #1234 SEATTLE WA"),
    ],
)
def test_two_transactions_one_merchant_names_alike_are_never_taken_for_one(
    first: str, second: str
) -> None:
    """Two stores of one chain, two payments through one app, two machines of one bank: the
    merchant ``hearth.merchants`` finds is the same, the transactions are not, so the bank's
    words whole tell them apart, and neither hands its decision to the other."""
    gone = [row("one", "20.00", name=first), row("two", "20.00", name=second)]
    sent = [row("new-two", "20.00", name=second)]

    assert pairs(gone, sent) == [("two", "new-two")]
    assert pairs([row("one", "20.00", name=first)], [row("new-two", "20.00", name=second)]) == []


def test_rows_without_a_merchant_whose_words_differ_stay_apart() -> None:
    """No merchant at all, and words that differ: two transactions, however alike in amount
    and day, each held only by its own row sent again."""
    gone = [row("a", "15.00", name="ZQ TRANSFER 4411"), row("b", "15.00", name="ZQ TRANSFER 9922")]
    sent = [row("c", "15.00", name="ZQ TRANSFER 9922"), row("d", "15.00", name="ZQ TRANSFER 4411")]

    assert pairs(gone, sent) == [("a", "d"), ("b", "c")]
    _, _, groups = booking._one_to_one(gone, sent)
    assert groups == {}


def test_another_day_or_amount_or_currency_is_another_transaction() -> None:
    gone = [row("old", "40.00")]
    for sent in (
        row("new", "40.00", day=DAY + timedelta(days=1)),
        row("new", "40.01"),
        row("new", "40.00", currency="EUR"),
    ):
        assert pairs(gone, [sent]) == []


def test_rows_nothing_tells_apart_are_held_together_and_only_as_many_as_each_side_has() -> None:
    """Two kiosk charges of one amount on one day, sent again as two: each is held as one of
    the other's, returned with both, as which is which nobody could tell. Sent again as one,
    or three, none is held, and each waits to be asked afresh."""
    two = [row("o1", "4.50"), row("o2", "4.50")]
    held, unsure, groups = booking._one_to_one(two, [row("n1", "4.50"), row("n2", "4.50")])
    assert sorted((w.transaction_id, n.transaction_id) for w, n in held) == [
        ("o1", "n1"),
        ("o2", "n2"),
    ]
    assert {n.transaction_id: [w.transaction_id for w in g] for n, g in groups.items()} == {
        "n1": ["o1", "o2"],
        "n2": ["o1", "o2"],
    }
    assert unsure == {}
    for sent in ([row("n1", "4.50")], [row(f"n{n}", "4.50") for n in range(3)]):
        held, unsure, _ = booking._one_to_one(two, sent)
        assert held == []
        assert len(unsure) == len(sent)


def test_a_row_of_the_same_amount_on_another_day_or_from_another_company_is_no_rival() -> None:
    """A coffee of one amount four mornings a week, and a car wash and a lunch of one amount
    on one day: each is its own transaction, held as itself."""
    gone = [row(f"o{n}", "4.50", DAY + timedelta(days=n), "ZQ COFFEE") for n in range(4)]
    gone += [row("wash", "12.00", name="ZQ CAR WASH"), row("lunch", "12.00", name="ZQ LUNCH")]
    sent = [row(f"n{n}", "4.50", DAY + timedelta(days=n), "ZQ COFFEE") for n in range(4)]
    sent += [row("wash2", "12.00", name="ZQ CAR WASH"), row("lunch2", "12.00", name="ZQ LUNCH")]

    assert pairs(gone, sent) == [
        ("lunch", "lunch2"),
        *[(f"o{n}", f"n{n}") for n in range(4)],
        ("wash", "wash2"),
    ]


def test_a_row_the_bank_dates_a_day_later_is_asked_afresh() -> None:
    """A known limit: sent again a day later, a row is not certainly the one decided before,
    so it inherits nothing and is asked afresh, with the row it could be."""
    held, unsure, _ = booking._one_to_one(
        [row("old", "40.00")], [row("new", "40.00", day=DAY + timedelta(days=1))]
    )

    assert held == []
    assert [[w.transaction_id for w in c] for c in unsure.values()] == [["old"]]


NAMES = ["ZQ GROCER", "ZQ BOOKSHOP", "ZQ KIOSK", "ZQ TRANSIT", None]


@st.composite
def feeds(draw: st.DrawFn) -> tuple[list[Transaction], list[Transaction]]:
    """A bank's rows before and after it was connected again: some sent again as they were,
    some gone, some new, and some new ones of an old one's amount and day from someone else."""
    count = draw(st.integers(1, 30))
    gone: list[Transaction] = []
    sent: list[Transaction] = []
    for n in range(count):
        day = DAY + timedelta(days=draw(st.integers(0, 40)))
        amount = draw(st.sampled_from(["4.50", "40.00", "12.00", "9.99"]))
        name = draw(st.sampled_from(NAMES))
        old = row(f"o{n}", amount, day, name)
        gone.append(old)
        fate = draw(st.sampled_from(["again", "gone", "other", "again"]))
        if fate == "again":
            sent.append(row(f"n{n}", amount, day, name))
        elif fate == "other":
            other = draw(st.sampled_from([x for x in NAMES if x != name]))
            sent.append(row(f"n{n}", amount, day, other))
    return gone, sent


@settings(max_examples=500, deadline=None)
@given(feed=feeds())
def test_no_row_sent_again_inherits_from_a_row_the_bank_describes_otherwise(
    feed: tuple[list[Transaction], list[Transaction]],
) -> None:
    gone, sent = feed

    held, _, _ = booking._one_to_one(gone, sent)

    used_old = [was.transaction_id for was, _ in held]
    used_new = [now.transaction_id for _, now in held]
    assert len(set(used_old)) == len(used_old)
    assert len(set(used_new)) == len(used_new)
    for was, now in held:
        assert (was.day, was.amount, was.currency) == (now.day, now.amount, now.currency)
        assert was.name == now.name


def rows_a_side(n: int) -> tuple[list[Transaction], list[Transaction]]:
    """`n` rows a bank sent before and about as many sent again, nine in ten of them alike."""
    rng = random.Random(n)  # noqa: S311 - invented rows, not a secret
    gone = [
        row(
            f"o{k}",
            f"{rng.randint(1, 30000) / 100:.2f}",
            DAY + timedelta(days=rng.randint(0, 730)),
            rng.choice(NAMES),
        )
        for k in range(n)
    ]
    sent = [row(f"n{k}", str(r.amount), r.day, r.name) for k, r in enumerate(gone) if k % 10] + [
        row(f"x{k}", "12.00", DAY + timedelta(days=k % 700)) for k in range(n // 10)
    ]
    return gone, sent


def told_apart_in(n: int) -> float:
    """The processor time `n` rows a side take to tell apart, the least of three tries: the
    time this process spent, which a loaded machine's other work does not add to."""
    gone, sent = rows_a_side(n)
    took = []
    for _ in range(3):
        started = time.process_time()
        held, _, _ = booking._one_to_one(gone, sent)
        took.append(time.process_time() - started)
        assert len(held) > n // 2
    return min(took)


def test_twenty_thousand_rows_a_side_are_told_apart_in_time_in_proportion_to_them() -> None:
    """Succession runs on every recompute, so it must stay near-linear: 20,000 rows a side
    took 37 s when every row was held against every other. Ten times the rows may take about
    ten times as long, never the hundred times holding every row against every other takes:
    a bound on growth, measured in this process's own time, so no machine's speed or load
    decides it."""
    small, large = told_apart_in(2_000), told_apart_in(20_000)

    print(f"2,000 a side: {small:.3f}s, 20,000 a side: {large:.3f}s")
    assert large < 40 * max(small, 0.001), f"{large / max(small, 0.001):.0f} times as long"


@pytest.mark.parametrize("currency", ["USD", None])
def test_a_row_with_no_currency_is_held_by_its_amount_and_day(currency: str | None) -> None:
    gone = [row("old", "40.00", currency=currency)]  # type: ignore[arg-type]
    assert pairs(gone, [row("new", "40.00", currency=currency)]) == [("old", "new")]  # type: ignore[arg-type]


def test_a_card_payment_keeps_its_former_names_only_through_rows_told_apart() -> None:
    """A card payment sent again keeps the names it was booked under before, every pair of
    the ids its two sides were sent under; but a side held as one of several rows nothing
    tells apart passes nothing on, as the payment may not have been the one that side was."""
    from hearth.plaid import pairing
    from hearth.review.ids import pair_entry_id, plaid_review_id

    bank, card = row("bank-now", "300.00"), row("card-now", "-300.00")
    found = pairing.Pair(bank, card)
    now_bank, now_card = plaid_review_id("bank-now"), plaid_review_id("card-now")
    was_bank, was_card = plaid_review_id("bank-was"), plaid_review_id("card-was")
    told = booking.Succession(formerly={now_bank: (was_bank,), now_card: (was_card,)})

    assert set(booking._paired_before(found, told)) == {
        pair_entry_id(was_bank, was_card),
        pair_entry_id(was_bank, now_card),
        pair_entry_id(now_bank, was_card),
    }

    alike = booking.Succession(
        formerly={now_bank: (was_bank,), now_card: (was_card,)},
        interchangeable={now_card: (was_card, plaid_review_id("card-other"))},
    )
    assert booking._paired_before(found, alike) == (pair_entry_id(was_bank, now_card),)
