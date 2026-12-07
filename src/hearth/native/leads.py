"""What each figure the doorway sends is made of: its lead, which the app opens in one ask.

A figure's lead is written beside it, in the `leads` of the object that holds it, under the
figure's own key, and is one of:

- `rows`: the journal ask that makes it up, whose `sum` is the figure (or, where `negated` is
  true, the figure with its sign turned: money spent, which the journal says as money out), and
  whose `total` is a figure that counts rows; a household figure is that sum to its
  currency's places, any other exactly (``hearth.amounts``).
  The ask is the answer's `asks` entry the lead names, which holds
  everything a `transactions` ask takes but its days, with the days `days` says: the answer's
  `period` (when it says none), its `against`, the `column` the figure is in (a row of cells:
  column `i` for cell `i`), or the days it gives. An answer names each ask once, however many
  figures it leads.
- `parts`: the accounts a balance adds up, on a day: each account's `opening` and the journal's
  rows on it from then through that day.
- `sheet`: the balance sheet a net worth is, asked with `sheet`, at its `start`, its `end`, or
  its `change` between them; `without` the accounts it shows with no start, by id, when it
  is a start that claims nothing for them.
- `of`: the figures, in the same answer and named by their JSON pointer, it is made of, and how:
  their `sum` (when it says no `by`), the `difference` of the first and the rest, a `ratio`
  of them, or their `mean`, written to the currency's places (the usual month of its months).
  A pointer that starts with a number is relative to the object the lead is in (`relative`).
- `why`: none of these, and why, the one reason true of the figure (`Why`).

Every lead is built from what the answer already says (its days, its categories, its accounts'
ids), from `Disclosure`'s views alone, so following it tells the viewer nothing the answer did
not; whether the rows it asks for are theirs to see is for the journal to decide, as always.
"""

import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from hearth.native.common import Answer
from hearth.native.common import day as _day

STATEMENTS = "statements"
"""A journal narrowed to the rows the viewer's statements read (`doorway.WITHIN`)."""
YOURS = "yours"
"""A journal narrowed to the rows of the accounts the viewer alone owns (`doorway.WITHIN`)."""


class Why(StrEnum):
    """Why a figure leads to no rows, no parts and no other figure."""

    PRICES = "prices"
    """A value prices make: what was held, at what it was worth, never a sum of rows."""
    SHARED_TOTAL = "shared_total"
    """A total another part of the household shares without its transactions."""
    NOT_KNOWN = "not_known"
    FIRST_VALUED = "first_valued"
    """What accounts first valued inside a period held at the end of that day, by their
    brokerage's first report or their first count, which no row and no start is."""
    LEDGER = "ledger"
    """What a carried account's imported ledger held before its cut-over: the ledger's own
    figure, from its own opening, which the journal's rows of it do not start from."""
    FAILED_CHECK = "failed_check"
    """What a balance check asserted, and what the recompute it failed worked out: neither is in
    the books shown, which are the last that held (`books.Bookkeeper`)."""
    DIFFERENCE = "difference"
    """What a carried account's imported ledger and its bank disagree by as of its cut-over,
    which its member confirms in Review: one row of the journal of every account."""
    ROUNDING = "rounding"
    """What entries leave over within the tolerance beancount balances them to, and what
    writing every line of a change to the cent leaves: no row's."""
    EXCHANGED = "exchanged"
    """An account's balance, on a day it holds its own money alone, after it held other money
    the journal could not weigh: its opening and rows, and what that money gained or lost as it
    changed hands, which no row holds and nothing here can put exactly (`journal.exchanged`)."""
    OPENING = "opening"
    """What an account opened with: its bank's balance less the rows it reported, or what its
    imported ledger held, which no row of the journal is (`journal.opening`)."""


PERIOD = "period"
AGAINST = "against"
COLUMN = "column"
USUAL = "usual"
"""The days of the usual month a figure of a row of them is in: month `i` of the answer's
`usual.months` for item `i`."""
Days = str | Mapping[str, str]
"""Which days a `rows` lead's ask is over: the answer's `PERIOD` or `AGAINST`, the `COLUMN`
the figure is in, or days of its own (`days`)."""


_WHOSE: ContextVar[str | None] = ContextVar("whose", default=None)
"""The token of whose money the answer being written is narrowed to, if it is narrowed
(``docs/native.md``, "Whose money"), which every `rows` and `sheet` lead it gives carries."""


@contextmanager
def under(whose: str | None) -> Iterator[None]:
    """Every lead written within is asked `whose`, the token the answer was narrowed by, so a
    figure opens onto the rows and the sheet of the same narrowing; None for none."""
    reset = _WHOSE.set(whose)
    try:
        yield
    finally:
        _WHOSE.reset(reset)


def _narrowed(asked: Mapping[str, object]) -> dict[str, object]:
    whose = _WHOSE.get()
    return {**asked, "whose": whose} if whose is not None else dict(asked)


@dataclass
class Asks:
    """The journal asks an answer's figures lead to, each once, by its place in `found`."""

    found: list[Answer] = field(default_factory=list)
    _at: dict[str, int] = field(default_factory=dict)

    def rows(
        self,
        asked: Mapping[str, object],
        *,
        days: Days,
        negated: bool = False,
    ) -> Answer:
        """A lead to the rows `asked` picks out, over `days`: everything a `transactions` ask
        takes but its days, which are the lead's, and the `whose` the answer is narrowed by."""
        asked = _narrowed(asked)
        key = json.dumps(asked, sort_keys=True)
        if key not in self._at:
            self._at[key] = len(self.found)
            self.found.append(dict(asked))
        found: Answer = {"rows": self._at[key]}
        if days != PERIOD:
            found["days"] = days if isinstance(days, str) else dict(days)
        if negated:
            found["negated"] = True
        return found


def days(start: date, end: date) -> dict[str, str]:
    """The days of a journal ask."""
    return {"from": start.isoformat(), "to": end.isoformat()}


def parts(accounts: Sequence[str], on: date, *, exchanged: str | None = None) -> Answer:
    """A balance: what each of `accounts` held at the end of `on`, added up, and `exchanged`,
    what changing other money for its own moved one account by that no row holds
    (`journal.exchanged`), written as a row is, where it is anything."""
    found: dict[str, object] = {"accounts": list(accounts), "on": _day(on)}
    if exchanged is not None:
        found["exchanged"] = exchanged
    return {"parts": found}


def balance(
    account: str,
    on: date,
    exchanged: Sequence[tuple[date, Decimal | None]],
    written: Callable[[Decimal], str | None],
) -> Answer:
    """What one account held at the end of `on`, a day it held its own money alone, from its
    opening on: its opening and rows, and what changing other money for its own moved it by,
    from `exchanged` (`journal.exchanged`), `written` as a row is, where that is anything;
    where its rows hold money
    the journal cannot weigh, nothing adds up to it exactly, and why."""
    moved = next((e for day, e in reversed(exchanged) if day <= on), Decimal(0))
    if moved is None:
        return why(Why.EXCHANGED)
    if not moved:
        return parts([account], on)
    return parts([account], on, exchanged=written(moved))


def sheet(
    start: date,
    end: date,
    *,
    market: bool,
    at: str,
    without: Sequence[str] = (),
    group: str | None = None,
) -> Answer:
    """A net worth: the balance sheet of `start` through `end`, at its start, end or change;
    `without` the accounts it shows with no start, which the figure claims nothing for, as the
    sheet's own rows of the others add up to it. With `group`, not its net worth but the
    group of accounts it names by its label ("Cash", "Credit", ...), at its start or end."""
    asked = _narrowed({**days(start, end), "valuation": "market" if market else "cost"})
    found: Answer = {"sheet": asked, "at": at}
    if without:
        found["without"] = list(without)
    if group is not None:
        found["group"] = group
    return found


def of(*pointers: str, by: str = "sum") -> Answer:
    """A figure made of others in the same answer, by their JSON pointers."""
    return {"of": list(pointers)} if by == "sum" else {"of": list(pointers), "by": by}


def told(figures: Mapping[str, object]) -> Answer:
    """An object's `leads`, written only where it has a figure to lead."""
    return {"leads": dict(figures)} if figures else {}


def why(reason: Why) -> Answer:
    return {"why": reason.value}


def pointer(*steps: str | int) -> str:
    """A JSON pointer into an answer (RFC 6901)."""
    return "".join(f"/{str(step).replace('~', '~0').replace('/', '~1')}" for step in steps)


def relative(up: int, *steps: str | int) -> str:
    """A pointer from the object whose `leads` it is in: `up` objects above it, then `steps`
    (a relative JSON pointer), so a part an answer repeats, as an account's page repeats its
    holdings, leads the same wherever it is."""
    return f"{up}{pointer(*steps)}"
