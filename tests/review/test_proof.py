"""Which changes stand, proved against the books' balance checks (``hearth.review.proof``):
the act is the unit, acts meeting no common checked account are proved apart, and within a
group of acts all stand when together they keep every check. Every value is invented."""

from datetime import date
from decimal import Decimal

from beancount.core.amount import Amount
from beancount.core.data import EMPTY_SET, Balance, Posting, Transaction
from hypothesis import given, settings
from hypothesis import strategies as st

from hearth.review.proof import Checks, standing

CHECKED = date(2025, 4, 1)


def check(account: str, currency: str = "USD") -> Balance:
    return Balance({}, CHECKED, account, Amount(Decimal(0), currency), None, None)


def row(account: str, number: str | None, day: date = date(2025, 3, 1)) -> Transaction:
    units = None if number is None else Amount(Decimal(number), "USD")
    other = None if number is None else Amount(-Decimal(number), "USD")
    return Transaction(
        {},
        day,
        "*",
        None,
        "",
        EMPTY_SET,
        EMPTY_SET,
        [
            Posting(account, units, None, None, None, None),
            Posting("Expenses:Zq:Spent", other, None, None, None, None),
        ],
    )


type Change = list[tuple[Transaction | None, Transaction | None]]


def moved(account: str, number: str | None) -> Change:
    """An act that adds `number` to `account` before the check."""
    return [(None, row(account, number))]


CHECKS = Checks([check("Assets:Zq:Wallet"), check("Assets:Zq:Jar")])


def test_acts_that_keep_a_check_only_together_all_stand() -> None:
    acts = [
        ("in", moved("Assets:Zq:Wallet", "10.00")),
        ("out", moved("Assets:Zq:Wallet", "-10.00")),
    ]
    assert standing(CHECKS, acts) == {"in", "out"}


def test_an_act_that_breaks_a_check_by_a_cent_does_not_stand_beside_another_that_breaks_it() -> (
    None
):
    """The group fails together, so each is proved in turn: a cent is a break."""
    acts = [
        ("cent", moved("Assets:Zq:Wallet", "0.01")),
        ("five", moved("Assets:Zq:Wallet", "5.00")),
    ]
    assert standing(CHECKS, acts) == set()


def test_an_act_with_a_posting_that_is_no_amount_never_stands() -> None:
    acts = [("nothing", moved("Assets:Zq:Wallet", None))]
    assert standing(CHECKS, acts) == set()
    acts = [
        ("nothing", moved("Assets:Zq:Wallet", None)),
        (
            "kept",
            [(None, row("Assets:Zq:Wallet", "1.00")), (None, row("Assets:Zq:Wallet", "-1.00"))],
        ),
    ]
    assert standing(CHECKS, acts) == {"kept"}


def test_a_group_that_fails_together_keeps_each_act_that_keeps_the_checks() -> None:
    """A balanced act stands, in whatever order, while one that breaks the check does not;
    one that breaks it and one that mends it, together, are judged in the order made."""
    keeps: Change = [
        (None, row("Assets:Zq:Wallet", "3.00")),
        (None, row("Assets:Zq:Wallet", "-3.00")),
    ]
    acts: list[tuple[str, Change]] = [
        ("breaks", moved("Assets:Zq:Wallet", "7.00")),
        ("keeps", keeps),
    ]
    assert standing(CHECKS, acts) == {"keeps"}
    assert standing(CHECKS, list(reversed(acts))) == {"keeps"}


def test_a_failure_on_one_account_never_unsettles_acts_on_another() -> None:
    pair = [
        ("in", moved("Assets:Zq:Wallet", "10.00")),
        ("out", moved("Assets:Zq:Wallet", "-10.00")),
    ]
    bad = [("bad", moved("Assets:Zq:Jar", "5.00"))]
    assert standing(CHECKS, [*pair, *bad]) == {"in", "out"}
    assert standing(CHECKS, [*bad, *pair]) == {"in", "out"}


def test_an_account_above_joins_the_acts_below_it() -> None:
    checks = Checks([check("Assets:Zq")])
    acts = [
        ("wallet", moved("Assets:Zq:Wallet", "10.00")),
        ("jar", moved("Assets:Zq:Jar", "-10.00")),
        ("bad", moved("Assets:Zq:Jar", "1.00")),
    ]
    assert standing(checks, acts) == set()
    assert standing(checks, acts[:2]) == {"wallet", "jar"}


numbers = st.decimals(min_value=-50, max_value=50, places=2, allow_nan=False, allow_infinity=False)


@settings(max_examples=200, deadline=None)
@given(
    mine=st.lists(numbers, max_size=6),
    theirs=st.lists(numbers, max_size=6),
    extra=st.lists(numbers, max_size=4),
)
def test_rulings_on_accounts_sharing_no_check_never_change_what_stands_of_a_members(
    mine: list[Decimal], theirs: list[Decimal], extra: list[Decimal]
) -> None:
    """Adding, removing or breaking any act on accounts that share no checked account with a
    member's acts never changes which of the member's acts stand."""
    averys = [(f"a{n}", moved("Assets:Zq:Wallet", str(x))) for n, x in enumerate(mine)]
    blakes = [(f"b{n}", moved("Assets:Zq:Jar", str(x))) for n, x in enumerate(theirs)]
    more = [(f"c{n}", moved("Assets:Zq:Jar", str(x))) for n, x in enumerate(extra)]
    alone = standing(CHECKS, averys)
    for others in (blakes, [*blakes, *more], more, []):
        found = standing(CHECKS, [*others, *averys])
        assert {k for k in found if k.startswith("a")} == alone
        found = standing(CHECKS, [*averys, *others])
        assert {k for k in found if k.startswith("a")} == alone
