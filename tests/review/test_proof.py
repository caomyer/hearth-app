"""Which changes stand, proved against the books' balance checks (``hearth.review.proof``):
the act is the unit, acts meeting no common checked account are proved apart, and within a
group of acts all stand when together they keep every check. Every value is invented."""

from datetime import date, timedelta
from decimal import Decimal

from beancount.core.amount import Amount
from beancount.core.data import EMPTY_SET, Balance, Directive, Open, Posting, Transaction
from hypothesis import given, settings
from hypothesis import strategies as st

from hearth import ownbooks
from hearth.members import MemberId
from hearth.review import hand
from hearth.review.entries import ENTRY_ID
from hearth.review.hand import Made
from hearth.review.ids import count_review_id
from hearth.review.proof import Checks, standing
from hearth.review.rulings import Action, Covered, Facts, Part, Ruling, Scope
from tests.household import noon

CHECKED = date(2025, 4, 1)
NOW = noon(date(2025, 10, 1))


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


UNDER_CHECKS = """
option "operating_currency" "USD"
2025-01-01 open Assets:Zq
2025-01-01 open Assets:Zq:Wallet USD
2025-01-01 open Assets:Zq:Jar USD
2025-01-01 open Assets:Zq:Named
  seen: "moves-only"
2025-01-01 open Equity:Opening
2025-01-01 open Equity:Count-Difference
2025-01-01 open Equity:Opening-Balances
2025-01-01 open Expenses:Zq:Spent
2025-01-02 * "Opening"
  Assets:Zq:Wallet  100.00 USD
  Assets:Zq:Jar  50.00 USD
  Equity:Opening
2025-02-01 * "Spent"
  Assets:Zq:Wallet  -10.00 USD
  Expenses:Zq:Spent
2025-03-01 balance Assets:Zq:Wallet  90.00 USD
2025-05-01 balance Assets:Zq  140.00 USD
2025-06-01 balance Equity:Count-Difference  0.00 USD
2025-07-01 balance Equity:Opening-Balances  0.00 USD
"""
"""Accounts kept by hand under checks of every kind a count or an entry by hand can meet: on
the account itself, on the account above it, on the equity a difference posts to, and on the
opening balances a first count of an account a member named posts to."""


def named(entry: Directive) -> Directive:
    """`entry`, the named account's open as hearth derives one (``ownbooks.own``)."""
    if isinstance(entry, Open) and entry.account == "Assets:Zq:Named":
        return entry._replace(meta={**entry.meta, "filename": ownbooks.ORIGIN})
    return entry


KEPT = ("Assets:Zq:Wallet", "Assets:Zq:Jar", "Assets:Zq:Named", "Assets:Zq")
days = st.dates(min_value=date(2024, 12, 1), max_value=date(2025, 9, 30))
amounts = st.decimals(
    min_value=-200, max_value=200, places=2, allow_nan=False, allow_infinity=False
)
acts = st.lists(
    st.tuples(st.sampled_from(("enter", "count")), st.sampled_from(KEPT), days, amounts),
    max_size=8,
)


def _covered(n: int, act: str, account: str, day: date, number: Decimal) -> Covered:
    action = Action.ENTER if act == "enter" else Action.COUNT
    ruling = Ruling(n + 1, MemberId(1), Scope.ROW, None, action, None, None, NOW)
    parts = (Part("Expenses:Zq:Spent", None, "USD"),) if act == "enter" else ()
    made_id = f"zq{n:08d}" if act == "enter" else count_review_id(account, day)
    facts = Facts(day, account, number, touches=(account,))
    return Covered(made_id, ruling, None, None, None, parts, None, False, facts)


@settings(max_examples=150, deadline=None)
@given(made=acts)
def test_no_entry_by_hand_or_count_ever_fails_a_recompute(
    made: list[tuple[str, str, date, Decimal]],
) -> None:
    """Whatever entries made by hand and counts are on record, on any account kept by hand
    or above one, on any day, of any amount, under a check on the account, on the account
    above it, on the equity a difference posts to and on the opening balances: the books
    are computed, every check passing, and each that decides nothing says why."""
    from beancount import loader
    from beancount.ops import validation

    from hearth import books
    from hearth.valuation import pricetable

    ledger, errors, options = loader.load_string(UNDER_CHECKS)
    assert not errors
    ledger = [named(e) for e in ledger]
    covered = [_covered(n, *m) for n, m in enumerate(made)]
    on_record = Made(
        tuple(c for c in covered if c.ruling.action is Action.ENTER),
        tuple(c for c in covered if c.ruling.action is Action.COUNT),
    )
    found = books.compute(
        ledger, pricetable.none(), now=NOW, decide=lambda pile: {}, hand=lambda: on_record
    )
    assert not validation.validate(list(found.entries), options)  # type: ignore[no-untyped-call]
    laid = {str(e.meta.get(ENTRY_ID)) for e in found.entries if isinstance(e, Transaction)}
    for c in on_record.entries:
        assert (c.review_id in laid) != (c.review_id in found.by_hand), c
    checks = {
        (e.account, e.date)
        for e in found.entries
        if isinstance(e, Balance) and (e.meta or {}).get(hand.BASIS) == hand.COUNT
    }
    latest = {c.review_id: c for c in on_record.counts}
    for c in latest.values():
        assert c.facts is not None
        assert c.facts.day is not None
        stands = (c.facts.account, c.facts.day + timedelta(days=1)) in checks
        assert stands != (c.review_id in found.by_hand), c
