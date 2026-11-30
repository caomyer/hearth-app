"""Jinja rendering, with the number and date formatting every page shares.

The rules follow the design system (``design/system.html``, Numbers): aggregates in whole
dollars, line items to the cent, a true minus sign everywhere, and the dollar sign set small
on hero figures.
"""

import functools
import hashlib
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup, escape

from hearth import amounts
from hearth.books import CURRENCY
from hearth.connections import PLAID
from hearth.disclosure import Withheld, left_out
from hearth.months import Month
from hearth.names import readable
from hearth.review.desk import not_counting

_DOLLAR = Decimal(1)
MINUS = "\N{MINUS SIGN}"


def _sign(amount: Decimal) -> str:
    return MINUS if amount < 0 else ""


def money(amount: Decimal) -> str:
    """Dollars to the cent, negatives with a true minus: "$820.45"."""
    rounded = amounts.money(amount, CURRENCY)
    return f"{_sign(rounded)}${abs(rounded):,.2f}"


def dollars(amount: Decimal) -> str:
    """Whole dollars, for aggregates: "$611,295"."""
    rounded = amount.quantize(_DOLLAR, rounding=ROUND_HALF_UP)
    return f"{_sign(rounded)}${abs(rounded):,.0f}"


def hero(amount: Decimal) -> Markup:
    """A hero figure in whole dollars with the currency sign set small, as the design draws it."""
    rounded = amount.quantize(_DOLLAR, rounding=ROUND_HALF_UP)
    return Markup('{}<span class="cur">$</span>{}').format(_sign(rounded), f"{abs(rounded):,.0f}")


def amount(value: Decimal) -> str:
    """A transaction's amount, signed, without the currency: "+3,299.60". A row's own amount,
    so written as the doorway writes it, exact and padded, never rounded (``amounts.written``):
    a bank's 1.005 reads "+1.005" on both."""
    shown = amounts.written(value, CURRENCY)
    sign = MINUS if shown < 0 else "+" if shown > 0 else ""
    return f"{sign}{abs(shown):,f}"


def compact(value: Decimal) -> str:
    """A short label: "$8.2K", "$1.3M"."""
    size = abs(value)
    for limit, suffix in ((Decimal(1_000_000), "M"), (Decimal(1_000), "K")):
        if size >= limit:
            return f"{_sign(value)}${size / limit:.1f}{suffix}"
    return dollars(value)


def units(value: Decimal) -> str:
    """Security units to three decimals: "1,284.301"."""
    return f"{_sign(value)}{abs(value):,.3f}"


def percent(value: Decimal) -> str:
    return f"{(value * 100).quantize(_DOLLAR, rounding=ROUND_HALF_UP):,.0f}"


def day(value: date) -> str:
    """ "Oct 17"."""
    return f"{value:%b} {value.day}"


def full_day(value: date) -> str:
    """ "Saturday, Oct 17"."""
    return f"{value:%A}, {value:%b} {value.day}"


def year_day(value: date) -> str:
    """ "Oct 18, 2024"."""
    return f"{value:%b} {value.day}, {value.year}"


def month_year(value: date | Month) -> str:
    """ "Oct 2024"."""
    return f"{date(value.year, value.month, 1):%b %Y}"


def clock_time(value: datetime) -> str:
    """ "6:00 AM", in the household machine's own time zone."""
    local = value.astimezone()
    return f"{local:%I:%M %p}".lstrip("0")


def when(value: datetime, today: date) -> str:
    """ "today, 6:00 AM", "yesterday, Oct 17, 6:00 AM" or "Oct 12, 6:00 AM"."""
    local = value.astimezone()
    days = (today - local.date()).days
    if days == 0:
        return f"today, {clock_time(value)}"
    if days == 1:
        return f"yesterday, {day(local.date())}, {clock_time(value)}"
    return f"{day(local.date())}, {clock_time(value)}"


def close(price_day: date, today: date, source: str = "") -> str:
    """Which close a price is: "Fri close" within the last week, "Oct 13 close" before. A price
    the household's own ledger states is no close: "Oct 13 price"."""
    word = "price" if source == "ledger" else "close"
    if 0 <= (today - price_day).days < 7:
        return f"{price_day:%a} {word}"
    return f"{day(price_day)} {word}"


def category(ledger_account: str | None) -> str:
    """What a transaction was, as the design labels it.

    Spending reads as its most specific category ("Expenses:Food:Dining" is "Dining"), money
    earned as "Income", and a move between balance-sheet accounts as "Transfer".
    """
    if not ledger_account:
        return "Transfer"
    if ledger_account.startswith("Income:"):
        return "Income"
    return readable(ledger_account.rsplit(":", 1)[-1])


def origin(value: str) -> str:
    """Where a span of an account's history came from: "bank feed" for rows booked from a
    connection, otherwise its origin as words ("bank-feed" is "bank feed")."""
    return "bank feed" if value == PLAID else value.replace("-", " ")


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    return f"{count} {singular if count == 1 else plural_form or singular + 's'}"


def names(items: Any, attribute: str = "display_name") -> Markup:
    """ "Alex", "Alex and Sam", "Alex, Sam and Jo", escaped."""
    words = [str(escape(getattr(item, attribute))) for item in items]
    if len(words) < 3:
        return Markup(" and ".join(words))  # noqa: S704 - every part was escaped above
    return Markup(", ".join(words[:-1]) + " and " + words[-1])  # noqa: S704 - escaped above


PRICE_SOURCES = {
    "plaid": "each brokerage's own price, through Plaid",
    "eodhd": "EODHD",
    "hand": "entered by hand",
    "ledger": "your own ledger",
    "demo": "invented for the demo",
}
"""What a page calls each source a price is stored under (``books.PRICE_SOURCES``)."""


def price_source(source: str) -> str:
    return PRICE_SOURCES.get(source, source)


def capitalize_first(text: str) -> Markup:
    """The first letter in capitals and nothing else changed: "the joint accounts and Avery"
    reads "The joint accounts and Avery". Text that is not markup yet is escaped."""
    escaped = escape(text)
    return Markup(escaped[:1].upper() + escaped[1:])  # noqa: S704 - escaped above


NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def number_word(count: int) -> str:
    """ "two", "nine", and "10" from ten on, as prose writes small counts."""
    return NUMBER_WORDS[count] if 0 <= count < len(NUMBER_WORDS) else f"{count:,}"


STATIC = Path(__file__).parent.parent / "static"


@functools.cache
def asset(name: str) -> str:
    """A static file's address, carrying a digest of its contents, so a browser that cached
    an earlier hearth's stylesheet or script fetches the new one rather than drawing today's
    pages with yesterday's styles. The digest is read once per process, as files under
    ``static`` only change with hearth itself."""
    digest = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:12]
    return f"/static/{name}?v={digest}"


def _is_withheld(value: object) -> bool:
    return isinstance(value, Withheld)


environment = Environment(
    loader=FileSystemLoader(Path(__file__).parent.parent / "templates"),
    autoescape=select_autoescape(default=True, default_for_string=True),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)
environment.filters.update(
    money=money,
    dollars=dollars,
    hero=hero,
    amount=amount,
    compact=compact,
    units=units,
    percent=percent,
    day=day,
    full_day=full_day,
    year_day=year_day,
    month_year=month_year,
    clock_time=clock_time,
    category=category,
    origin=origin,
    names=names,
    capitalize_first=capitalize_first,
    number_word=number_word,
    left_out=left_out,
    price_source=price_source,
)
environment.globals.update(
    when=when, close=close, plural=plural, MINUS=MINUS, asset=asset, not_counting=not_counting
)
environment.tests["withheld"] = _is_withheld


def render(
    request: Request, template: str, *, status_code: int = 200, **context: Any
) -> HTMLResponse:
    context.setdefault("session", None)
    body = environment.get_template(template).render(request=request, **context)
    return HTMLResponse(body, status_code=status_code)
