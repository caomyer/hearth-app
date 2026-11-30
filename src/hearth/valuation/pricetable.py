"""Every stored price a recompute values the books at, held compactly in memory.

The books keep it (``books.Books.prices``) so any day can be valued after the database is
closed: a statement's start and end, a year's close. It answers as ``books.stored_prices``
does, by the same rule: of every current price from the sources named, the latest day on or
before the one asked wins, then, on one day, any stored price over one the household's ledger
states (``valuation.ledgerprices``), then the one fetched last. Each symbol's prices are
arrays of plain numbers, looked up by bisection, so ten years of daily closes for forty
securities is a few megabytes, not a hundred and fifty thousand objects; a `Quote` is made
only when asked for.
"""

from array import array
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from hearth.valuation import ledgerprices
from hearth.valuation.pricestore import PriceStore
from hearth.valuation.quotes import Quote

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
WIDE = -128
"""The exponent that marks a price kept whole in `_Series.wide`."""
_MOST = 2**63
_MOST_EXPONENT = 127
_COLUMNS = ("days", "mantissas", "exponents", "currencies", "sources", "refs", "fetched")


@dataclass(slots=True)
class _Series:
    days: array[int] = field(default_factory=lambda: array("l"))
    """Each price's day, as an ordinal, ascending; within a day, the last fetched last."""
    mantissas: array[int] = field(default_factory=lambda: array("q"))
    exponents: array[int] = field(default_factory=lambda: array("b"))
    currencies: array[int] = field(default_factory=lambda: array("H"))
    sources: array[int] = field(default_factory=lambda: array("B"))
    refs: array[int] = field(default_factory=lambda: array("H"))
    fetched: array[int] = field(default_factory=lambda: array("q"))
    """When each was fetched, in microseconds since the epoch, in UTC."""
    ref_names: list[str] = field(default_factory=list)
    wide: list[Decimal] = field(default_factory=list)
    """Prices too long or too large to pack in `mantissas` and `exponents`, kept as they are:
    their mantissa is their place here, and their exponent `WIDE`."""


class PriceTable:
    """Every current price of the symbols it was built for, from the sources named.

    Each symbol's prices are kept apart by the currency they are in, and a price is only ever
    looked for among those in the currency asked: the newest day wins, and on one day a stored
    price over the ledger's, only between prices in one currency. A price in another currency
    is never one in the currency asked, however new; it is told only of a symbol with no price
    at all in it by the day asked, so that symbol is said to be priced in that other currency
    (``networth``) rather than not priced at all.
    """

    def __init__(self, currency: str | None = None) -> None:
        self.currency = currency
        """The currency a symbol is valued in when no currency is asked (`__call__`): the
        books'. None for a table that prefers none."""
        self._series: dict[tuple[str, str], _Series] = {}
        self._in: dict[str, list[str]] = {}
        """Each symbol's currencies, as it first had a price in each."""
        self._currencies: list[str] = []
        self._sources: list[str] = []

    @classmethod
    def read(
        cls,
        store: PriceStore,
        symbols: Iterable[str],
        sources: Sequence[str],
        currency: str | None = None,
    ) -> PriceTable:
        """Every current price of `symbols` from `sources`, in one pass over the store."""
        table = cls(currency)
        wanted = set(symbols)
        for symbol, as_of, price, priced_in, source, ref, fetched in store.current(sources):
            if symbol in wanted:
                table._add(
                    symbol,
                    date.fromisoformat(as_of),
                    price,
                    priced_in,
                    source,
                    ref,
                    datetime.fromisoformat(fetched),
                )
        table._order()
        return table

    @classmethod
    def of(cls, quotes: Iterable[Quote], currency: str | None = None) -> PriceTable:
        """A table of the quotes given, for tests and for prices held anywhere but a store."""
        table = cls(currency)
        for quote in quotes:
            table.add(quote)
        table._order()
        return table

    def stating(self, quotes: Iterable[Quote]) -> PriceTable:
        """This table with `quotes` too, as a new table: this one is left as it is."""
        table = PriceTable(self.currency)
        table._currencies = list(self._currencies)
        table._sources = list(self._sources)
        table._in = {symbol: list(found) for symbol, found in self._in.items()}
        for key, series in self._series.items():
            copied = _Series(ref_names=list(series.ref_names), wide=list(series.wide))
            for name in _COLUMNS:
                getattr(copied, name).extend(getattr(series, name))
            table._series[key] = copied
        for quote in quotes:
            table.add(quote)
        table._order()
        return table

    def add(self, quote: Quote) -> None:
        self._add(
            quote.symbol,
            quote.as_of,
            str(quote.price),
            quote.currency,
            quote.source,
            quote.source_ref,
            quote.fetched_at,
        )

    def _add(
        self,
        symbol: str,
        as_of: date,
        price: str,
        currency: str,
        source: str,
        ref: str,
        fetched: datetime,
    ) -> None:
        key = (symbol, currency)
        series = self._series.get(key)
        if series is None:
            series = self._series[key] = _Series()
            self._in.setdefault(symbol, []).append(currency)
        mantissa, exponent = _digits(price)
        if not (-_MOST < mantissa < _MOST and WIDE < exponent <= _MOST_EXPONENT):
            # Never rounded: a price that does not pack is kept whole.
            series.wide.append(Decimal(price))
            mantissa, exponent = len(series.wide) - 1, WIDE
        series.days.append(as_of.toordinal())
        series.mantissas.append(mantissa)
        series.exponents.append(exponent)
        series.currencies.append(_index(self._currencies, currency))
        series.sources.append(_index(self._sources, source))
        series.refs.append(_index(series.ref_names, ref))
        series.fetched.append((fetched - _EPOCH) // timedelta(microseconds=1))

    def _order(self) -> None:
        # Sorted stably, so of two prices alike the one added last stays last.
        stated = _index(self._sources, ledgerprices.SOURCE)
        for key, series in self._series.items():
            order = sorted(
                range(len(series.days)),
                key=lambda i: (
                    series.days[i],
                    series.sources[i] != stated,
                    series.fetched[i] if series.sources[i] != stated else 0,
                ),
            )
            if order == list(range(len(order))):
                continue
            ordered = _Series(ref_names=series.ref_names, wide=series.wide)
            for name in _COLUMNS:
                old, new = getattr(series, name), getattr(ordered, name)
                new.extend(old[i] for i in order)
            self._series[key] = ordered

    def _at(self, symbol: str, day: date, currency: str) -> tuple[_Series, int] | None:
        series = self._series.get((symbol, currency))
        if series is None:
            return None
        index = bisect_right(series.days, day.toordinal())
        return (series, index - 1) if index else None

    def __call__(self, symbol: str, on_or_before: date) -> Quote | None:
        """The price of `symbol` on or before the day in the table's currency, as
        `books.stored_prices` would give it; with none in it by then, the newest it has in any
        other, which says what it is priced in."""
        if self.currency is not None:
            found = self._at(symbol, on_or_before, self.currency)
            if found is not None:
                return self._quote(symbol, *found)
        newest: tuple[_Series, int] | None = None
        for currency in self._in.get(symbol, ()):
            found = self._at(symbol, on_or_before, currency)
            if found is not None and (
                newest is None or found[0].days[found[1]] > newest[0].days[newest[1]]
            ):
                newest = found
        return self._quote(symbol, *newest) if newest is not None else None

    def _quote(self, symbol: str, series: _Series, i: int) -> Quote:
        return Quote(
            symbol=symbol,
            as_of=date.fromordinal(series.days[i]),
            price=_price(series, i),
            currency=self._currencies[series.currencies[i]],
            source=self._sources[series.sources[i]],
            source_ref=series.ref_names[series.refs[i]],
            fetched_at=_EPOCH + timedelta(microseconds=series.fetched[i]),
        )

    def price(self, symbol: str, on_or_before: date, currency: str) -> Decimal | None:
        """Just the price, in `currency`, or None: what valuing needs, with no `Quote` made."""
        found = self._at(symbol, on_or_before, currency)
        return _price(*found) if found is not None else None

    def closes(self, symbol: str, through: date, currency: str) -> tuple[Quote, ...]:
        """The price of `symbol` in `currency` each day it has one, through `through`, oldest
        first: on each, the one a valuation of that day takes."""
        series = self._series.get((symbol, currency))
        if series is None:
            return ()
        last = bisect_right(series.days, through.toordinal())
        return tuple(
            self._quote(symbol, series, i)
            for i in range(last)
            # A later price of the same day stands for it.
            if i + 1 == last or series.days[i + 1] != series.days[i]
        )

    def day(self, symbol: str, on_or_before: date, currency: str) -> date | None:
        """The day of the price `price` would give."""
        found = self._at(symbol, on_or_before, currency)
        return date.fromordinal(found[0].days[found[1]]) if found is not None else None

    def first(self, symbol: str, currency: str) -> date | None:
        """The first day `symbol` has a price in `currency` on: before it, nothing says what it
        was worth in it."""
        series = self._series.get((symbol, currency))
        return date.fromordinal(series.days[0]) if series is not None and series.days else None

    def __len__(self) -> int:
        return sum(len(series.days) for series in self._series.values())


def _digits(price: str) -> tuple[int, int]:
    """A price, as stored text, as its digits and where its point is: exactly, never through a
    float. "101.2345" is (1012345, -4)."""
    whole, point, fraction = price.partition(".")
    if point and "E" not in price.upper():
        return int(whole + fraction), -len(fraction)
    sign, digits, exponent = Decimal(price).as_tuple()
    assert isinstance(exponent, int)  # noqa: S101 - a stored price is finite
    return int("".join(map(str, digits)) or "0") * (-1 if sign else 1), exponent


def _price(series: _Series, i: int) -> Decimal:
    if series.exponents[i] == WIDE:
        return series.wide[series.mantissas[i]]
    return Decimal(series.mantissas[i]).scaleb(series.exponents[i])


def _index(names: list[str], name: str) -> int:
    try:
        return names.index(name)
    except ValueError:
        names.append(name)
        return len(names) - 1


def none() -> PriceTable:
    """A table with no prices at all."""
    return PriceTable()
