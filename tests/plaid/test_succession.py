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
    held, _ = booking._one_to_one(gone, sent)
    return sorted((was.transaction_id, now.transaction_id) for was, now in held)


def test_the_same_transaction_sent_again_is_the_row_it_was() -> None:
    assert pairs([row("old", "40.00")], [row("new", "40.00")]) == [("old", "new")]


def test_another_companys_charge_of_the_same_amount_on_the_same_day_is_not_it() -> None:
    """The grocer's row is gone from the new connection, which has a bookshop's of the same
    amount that day: they are two transactions, so the bookshop inherits nothing of the
    grocer's, and is asked afresh."""
    gone = [row("grocer", "40.00", name="ZQ GROCER")]
    sent = [row("bookshop", "40.00", name="ZQ BOOKSHOP")]

    held, unsure = booking._one_to_one(gone, sent)

    assert held == []
    assert [(n.transaction_id, [b.transaction_id for b in c]) for n, c in unsure.items()] == [
        ("bookshop", ["grocer"])
    ]


def test_a_row_with_words_and_one_without_are_not_told_to_be_one() -> None:
    assert pairs([row("old", "40.00")], [row("new", "40.00", name=None)]) == []
    assert pairs([row("old", "40.00", name=None)], [row("new", "40.00", name=None)]) == [
        ("old", "new")
    ]


def test_the_bank_tidying_its_words_is_still_the_one_transaction() -> None:
    """The same merchant by ``hearth.merchants``, or the same words once tidied."""
    gone = [
        row("a", "40.00", name="STARBUCKS #1234 SEATTLE WA"),
        row("b", "9.00", name="Zq  Kiosk"),
    ]
    sent = [row("c", "40.00", name="Starbucks Store 01234"), row("d", "9.00", name="ZQ KIOSK")]

    assert pairs(gone, sent) == [("a", "c"), ("b", "d")]


def test_another_day_or_amount_or_currency_is_another_transaction() -> None:
    gone = [row("old", "40.00")]
    for sent in (
        row("new", "40.00", day=DAY + timedelta(days=1)),
        row("new", "40.01"),
        row("new", "40.00", currency="EUR"),
    ):
        assert pairs(gone, [sent]) == []


def test_two_alike_on_either_side_within_a_week_are_told_apart_by_nothing() -> None:
    """Two of one amount close in time, on the old side or the new: no guess pairs either."""
    old_two = [row("o1", "4.50"), row("o2", "4.50", day=DAY + timedelta(days=2))]
    assert pairs(old_two, [row("n1", "4.50")]) == []
    new_two = [row("n1", "4.50"), row("n2", "4.50", day=DAY + timedelta(days=2))]
    assert pairs([row("o1", "4.50")], new_two) == []
    # A month apart they are two rows, each its own.
    far = [row("o1", "4.50"), row("o2", "4.50", day=DAY + timedelta(days=30))]
    again = [row("n1", "4.50"), row("n2", "4.50", day=DAY + timedelta(days=30))]
    assert pairs(far, again) == [("o1", "n1"), ("o2", "n2")]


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

    held, _ = booking._one_to_one(gone, sent)

    used_old = [was.transaction_id for was, _ in held]
    used_new = [now.transaction_id for _, now in held]
    assert len(set(used_old)) == len(used_old)
    assert len(set(used_new)) == len(used_new)
    for was, now in held:
        assert (was.day, was.amount, was.currency) == (now.day, now.amount, now.currency)
        assert was.name == now.name


def test_twenty_thousand_rows_a_side_are_told_apart_in_time_in_proportion_to_them() -> None:
    """Succession runs on every recompute, so it must stay near-linear: 20,000 rows a side
    took 37 s when every row was held against every other. Measured at about 0.15 s on an
    Apple M4; the bound leaves room for slower machines."""
    rng = random.Random(20)  # noqa: S311 - invented rows, not a secret
    gone = [
        row(
            f"o{n}",
            f"{rng.randint(1, 30000) / 100:.2f}",
            DAY + timedelta(days=rng.randint(0, 730)),
            rng.choice(NAMES),
        )
        for n in range(20_000)
    ]
    sent = [row(f"n{n}", str(r.amount), r.day, r.name) for n, r in enumerate(gone) if n % 10] + [
        row(f"x{n}", "12.00", DAY + timedelta(days=n % 700)) for n in range(2_000)
    ]

    started = time.perf_counter()
    held, _ = booking._one_to_one(gone, sent)
    took = time.perf_counter() - started

    assert len(held) > 10_000
    print(f"20,000 a side: {took:.3f}s")
    assert took < 2.0, f"{took:.2f}s"


@pytest.mark.parametrize("currency", ["USD", None])
def test_a_row_with_no_currency_is_held_by_its_amount_and_day(currency: str | None) -> None:
    gone = [row("old", "40.00", currency=currency)]  # type: ignore[arg-type]
    assert pairs(gone, [row("new", "40.00", currency=currency)]) == [("old", "new")]  # type: ignore[arg-type]
