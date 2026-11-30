"""The prices a household's own ledger states, as quotes the books are valued at.

A `price` directive in the ledger hearth reads, the base it imported or one inherited at
``HEARTH_LEDGER``, is the household's own word for what a commodity was worth on a day, so it
is a price: a holding is unpriced only when no source has any price for it, the ledger
included (``docs/valuation.md``, "The ledger's own prices"). They are derived from the books'
entries on every recompute and held in memory beside the stored prices, under source
`SOURCE`; never written to the app database's `price` table, whose rows are what hearth
fetched or was told.

They are read exactly as beancount's own price map reads them (`prices.build_price_map`), so
the ledger is valued at the prices beancount itself would value it at: a price of the
currency in a commodity is that commodity's inverse, a direction with fewer prices is folded
into the other, and of two prices one day the last stands. A price of nothing, which a
worthless option or a fund wound up is written as, is a price of nothing, never passed over
for an older one.

Each is taken in the currency the books are valued in. A commodity nothing prices in that
currency, the ledger or a stored price, keeps the prices the ledger gives it in others, so it
is valued as what it is, priced in a currency hearth does not convert, and says so
(``networth``), rather than as a commodity with no price. Two hops, a commodity priced in a
currency that is priced in the books' own, are never multiplied together: a price so made
has no one day it is the price of.
"""

from collections.abc import Callable, Iterable
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from beancount.core import prices
from beancount.core.data import Directive, Price

from hearth.valuation.quotes import STATED, Quote

SOURCE = STATED
"""What a price the ledger states is kept under, beside ``books.PRICE_SOURCES``."""


def quotes(
    entries: Iterable[Directive],
    currency: str,
    read_at: datetime,
    *,
    priced_elsewhere: Callable[[str], bool] = lambda _symbol: False,
) -> tuple[Quote, ...]:
    """Every price `entries` state, as quotes read at `read_at`: each commodity's in
    `currency`, and, for one that neither they nor anything `priced_elsewhere` says prices in
    `currency`, its prices in other currencies. Each quote's `source_ref` is the name of the
    file that states it."""
    stated = [entry for entry in entries if isinstance(entry, Price)]
    files: dict[tuple[str, str, date], str] = {}
    for entry in stated:
        name = _file(entry)
        files[(entry.currency, entry.amount.currency, entry.date)] = name
        files.setdefault((entry.amount.currency, entry.currency, entry.date), name)
    mapped: dict[tuple[str, str], list[tuple[date, Decimal]]] = prices.build_price_map(  # type: ignore[no-untyped-call]
        stated
    )
    found: list[Quote] = []
    other: list[Quote] = []
    for (priced, unit), points in mapped.items():
        if priced in (unit, currency):
            continue
        for day, number in points:
            if not isinstance(number, Decimal) or not number.is_finite() or number < 0:
                continue
            ref = files.get((priced, unit, day), "")
            quote = Quote(priced, day, number, unit, SOURCE, ref, read_at)
            (found if unit == currency else other).append(quote)
    priced_here = {quote.symbol for quote in found}
    return (
        *found,
        *(
            quote
            for quote in other
            if quote.symbol not in priced_here and not priced_elsewhere(quote.symbol)
        ),
    )


def _file(entry: Price) -> str:
    filename = (entry.meta or {}).get("filename")
    return Path(filename).name if isinstance(filename, str) else ""
