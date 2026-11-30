"""How every amount of money is written: the one rule, for what leaves the engine and what
enters the books.

Two kinds of amount, never confused:

- A row's own amount, a bank's or a member's, and anything that is a sum of rows a person can
  see listed (a running balance, an account's balance, an opening, a difference): written as
  it is, padded to at least its currency's standard places and never cut (`written`). 2000 is
  2000.00; a bank's 1.005 stays 1.005.
- A household figure, a total over accounts or a statement's: made of leaves, each one
  account's holding of one commodity on one day or one account's money under one line over
  one period, rounded once to its currency's standard places, half to even, never "-0"
  (`leaf`), and summed as written, never rounded again (`written_sum`); so everything written
  under a total adds up to it. This is the only rounding of money anywhere.

A security's units, a price and a ratio are no money and are neither.

Nothing a member is told or refused depends on any other member's entries: the places are the
currency's own (`PLACES`), never the most any entry in the books happens to use. A member may
give an amount no more finely than those places (`typed`); the app database keeps what banks and
ledgers send to a hundred-millionth (`FINEST`).
"""

from collections.abc import Iterable
from decimal import ROUND_HALF_EVEN, Context, Decimal

PLACES = {
    # ISO 4217's minor units, for the currencies whose aren't two.
    "BIF": 0,
    "CLP": 0,
    "DJF": 0,
    "GNF": 0,
    "ISK": 0,
    "JPY": 0,
    "KMF": 0,
    "KRW": 0,
    "PYG": 0,
    "RWF": 0,
    "UGX": 0,
    "VND": 0,
    "VUV": 0,
    "XAF": 0,
    "XOF": 0,
    "XPF": 0,
    "BHD": 3,
    "IQD": 3,
    "JOD": 3,
    "KWD": 3,
    "LYD": 3,
    "OMR": 3,
    "TND": 3,
}
"""Each currency's standard places where they are not two."""

DEFAULT_PLACES = 2
"""The places of every other currency, a ledger's own commodity used as money among them."""

FINEST = -8
"""The finest an amount is ever written: a hundred-millionth, as finely as the app database
keeps an amount a member gives (``rulings.FINEST``)."""


def places(currency: str) -> int:
    """How many places `currency` is written to: its standard minor units."""
    return PLACES.get(currency, DEFAULT_PLACES)


def written(number: Decimal, currency: str) -> Decimal:
    """`number` as a row's amount is written: padded to at least `currency`'s places, as -1.1
    is -1.10 and -1E+1 is -10.00, and never cut, so 1.005 stays 1.005. Exact: the number is
    unchanged, only how it is written."""
    exponent = number.as_tuple().exponent
    wanted = -places(currency)
    if not isinstance(exponent, int) or exponent <= wanted:
        return number
    return number.quantize(Decimal(1).scaleb(wanted))


def money(amount: Decimal, currency: str) -> Decimal:
    """A total or a balance as a person reads it: to `currency`'s places, half to even, and
    nothing ever "-0"."""
    # Precise enough for any amount, however large, that a price typed by hand can make.
    precise = Context(prec=max(28, amount.adjusted() + places(currency) + 3))
    found = amount.quantize(Decimal(1).scaleb(-places(currency)), ROUND_HALF_EVEN, precise)
    return found if found != 0 else abs(found)


def leaf(amount: Decimal, currency: str) -> Decimal:
    """A leaf of a household figure, written once and never again: one account's holding of
    one commodity on one day, valued, or one account's money under one line over one period a
    statement tells. It is `money`; every household figure above it is `written_sum` of such
    leaves, so whatever groups them, the figures written under a total add up to it."""
    return money(amount, currency)


def written_sum(leaves: Iterable[Decimal], currency: str) -> Decimal:
    """What leaves add up to as they are written: each to its currency's places, then summed,
    exactly, and never rounded again. The one way a household figure is made of others."""
    return sum((leaf(each, currency) for each in leaves), Decimal(0))


def money_text(amount: Decimal, currency: str) -> str:
    """`money`, as text, never in exponent form."""
    return format(money(amount, currency), "f")


def typed(number: Decimal, currency: str) -> bool:
    """Whether `number` is an amount a member may give in `currency`: finite, and written no
    more finely than the currency's own places, two for dollars, none for yen. What a bank or a
    ledger states more finely is kept exact (`written`); what a member types never is, so no
    running balance or count of theirs ever steps by a fraction of the currency's unit. Its
    value decides, not how it is written: 1.500 dollars is 1.50."""
    if not number.is_finite():
        return False
    exponent = number.normalize().as_tuple().exponent
    return isinstance(exponent, int) and exponent >= -places(currency)


def kept(number: Decimal) -> bool:
    """Whether `number` is an amount a member may give: finite, and written no more finely
    than `FINEST`."""
    exponent = number.as_tuple().exponent
    return isinstance(exponent, int) and exponent >= FINEST
