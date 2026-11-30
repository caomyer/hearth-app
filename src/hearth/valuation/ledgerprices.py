"""The prices a household's own ledger states, as quotes the books are valued at.

A `price` directive in the ledger hearth reads, the base it imported or one inherited at
``HEARTH_LEDGER``, is the household's own word for what a commodity was worth on a day, so it
is a price: a holding is unpriced only when no source has any price for it, the ledger
included (``docs/valuation.md``, "The ledger's own prices"). They are derived from the books'
entries on every recompute and held in memory beside the stored prices, under source
`SOURCE`; never written to the app database's `price` table, whose rows are what hearth
fetched or was told.

Each is taken in the currency the books are valued in, `currency`: a price of a commodity in
it as stated, and a price of it in a commodity as its inverse, as beancount's own price map
reads one. A commodity with no price in `currency` at all, directly or inversely, keeps the
prices it has in other currencies, so it is valued as what it is, priced in a currency hearth
does not convert, and says so (``networth``), rather than as a commodity with no price. Two
hops, a commodity priced in a currency that is priced in `currency`, are never multiplied
together: a price so made has no one day it is the price of.
"""

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from beancount.core.data import Directive, Price

from hearth.valuation.quotes import Quote

SOURCE = "ledger"
"""What a price the ledger states is kept under, beside ``books.PRICE_SOURCES``."""


def quotes(entries: Iterable[Directive], currency: str, read_at: datetime) -> tuple[Quote, ...]:
    """Every price `entries` state of a commodity in `currency`, as quotes read at `read_at`.

    Within a day, a price stated directly comes after one read as an inverse, and of two
    stated alike the later line comes last, so a price table ordered stably by day takes the
    direct one, and the last, as beancount does. Each quote's `source_ref` is the name of the
    file that states it."""
    direct: list[Quote] = []
    inverse: list[Quote] = []
    other: dict[str, list[Quote]] = {}
    for entry in entries:
        if not isinstance(entry, Price):
            continue
        number = entry.amount.number
        if not isinstance(number, Decimal) or not number.is_finite() or number <= 0:
            continue
        priced, unit = entry.currency, entry.amount.currency
        if priced == unit:
            continue
        ref = _file(entry)
        if unit == currency:
            direct.append(Quote(priced, entry.date, number, currency, SOURCE, ref, read_at))
        elif priced == currency:
            inverse.append(Quote(unit, entry.date, 1 / number, currency, SOURCE, ref, read_at))
        else:
            other.setdefault(priced, []).append(
                Quote(priced, entry.date, number, unit, SOURCE, ref, read_at)
            )
    priced_in = {q.symbol for q in direct} | {q.symbol for q in inverse}
    return (
        *inverse,
        *direct,
        *(q for symbol, found in other.items() if symbol not in priced_in for q in found),
    )


def _file(entry: Price) -> str:
    filename = (entry.meta or {}).get("filename")
    return Path(filename).name if isinstance(filename, str) else ""
