"""A brokerage account's activity, read into entries: buys and sells with their lots, dividends,
reinvestments, interest, fees and money in and out, in memory, laid into no books yet.

What an account holds is always what its brokerage last reported (``docs/books.md``, "What a
brokerage holds"); this never decides it. It starts from what the account held on one day,
`Start`, the base's positions at its cut-over or the first report hearth kept, and reads the
activity after it into entries that would move the account from there, so that a later report
can be asserted against them. Whatever it cannot read exactly is left out and said, never
guessed: the difference a later report finds is then its own entry (phase 3).

A row left out never silently changes what later rows mean. Where leaving one out, or reading
one that may already be in the start, makes what is held of a security uncertain, that security
is marked so from that day (`Traded.uncertain`), and every later sell of it says its gain is not
known (`UNCERTAIN`), whatever lots it gives up.

The rules come from what brokerages were seen to send (``hearth plaid activity --explain``):

- One row per Plaid id, the last sent of it: a row sent again on a later ask, changed or not,
  is the same row.
- A report holds what activity moved through the day before it was made: hearth asks each
  morning, before that day's trades are in it. So activity dated the start's own day or later
  is read, and anything dated before it is in the start already (`Start.day`). A report made
  later in its day may hold that day's trades already, so a security traded on the start's own
  day is uncertain from then, as nothing yet tells which it was.
- A buy is a lot dated its day, costing all the money that left for it, its fees among them,
  never its price, since the cash is what left the account.
- A sell gives up lots oldest first, each at its own cost, as the household's ledger books
  them (``booking_method`` FIFO), every reduction naming its lot exactly, so beancount never
  meets a reduction it could book more than one way; what it brought over what they cost is a
  gain, and where a lot's cost is not known, so is the gain on it, and none is booked for it. A
  sell for nothing, or whose fees came to more than it brought, is a sell all the same: its
  units are given up, at what it brought.
- A dividend and a buy of the same security on the same day, for the same money, are one
  reinvestment: the dividend in, the lot bought with it, no money left over. Any other income
  is its money, whatever units Plaid writes beside it.
- A split restates every lot by one ratio, its units and, where known, its cost per unit, so
  what the lots cost in all is unchanged.
- A cash security, money as good as cash such as a sweep's fund, is money: trading it moves
  nothing, and what else names it moves money by its amount. Which securities are cash is one
  set, `cash_securities`, read from what the reports and Plaid say.
- Units are decimals as sent; fractional units are ordinary.
- Derivatives are held as reported and their activity is counted, never read, until their
  contracts are kept (multiplier, expiry, assignment).

What was paid for a lot is the truth, kept as a total to the cent (`Lot.paid`) and written on
each posting that brings a lot in or gives it up (`PAID`). A gain is what a sell brought less
what was paid for what it gave up: a whole lot's total, or, for the one lot a sell gives up in
part, its share, what was paid for what is left of it pro rata. That lot is given up whole and
comes back as what is left of it, of the same day, at what is left of what was paid, under a
carrier of its own; so what is left of what was paid stays between nothing and what was paid,
and the sell that takes the last of a lot gives up all that is left. The cost per unit in braces
is only beancount's carrier for a lot (`carrier`), within a hundred-thousandth of a cent of what
is left of what was paid, so an entry's weights stay within that of what it gave up, and no
rounding leg is ever needed. Every amount of money is written to its currency's places, and an
amount Plaid sends finer than that is rounded half to even before anything is read: the cash
leg and what was paid then agree, and what the rounding left is in neither, for a later
report's cash to find. A sell that gives up any unit whose cost is not known books no gain as
known (`UNCERTAIN`, on the entry and on its gain's leg): what its known lots gained is written,
so the entry balances, and told apart, never as the whole.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, Inexact, localcontext
from enum import StrEnum

from beancount.core.amount import Amount
from beancount.core.data import EMPTY_SET, Posting, Transaction, new_metadata
from beancount.core.position import Cost

from hearth import amounts
from hearth.connections import plaid_source
from hearth.plaid.client import Activity, Security
from hearth.plaid.feed import Report
from hearth.review.pile import TRANSFER_PENDING
from hearth.valuation.institution import commodity

FLAGGED = "!"
"""Every entry read here waits for its member, as every row the import books does."""

UNCERTAIN = "gain-not-known"
"""Metadata on a sell whose gain is not known: of a security whose lots are uncertain, as an
unread row before it may have made them the wrong ones, or one that gives up units whose cost
is not known. What it books in gains is what its known lots say, never the whole."""

PAID = "paid"
"""Posting metadata on a lot brought in, what was paid for it, and on a lot given up, what was
paid for the part given up: to the cent, the truth a lot's cost is read from (phase 3)."""


class Why(StrEnum):
    """Why an activity is not read into an entry."""

    BEFORE = "before"
    """It is dated before the start, which holds it already."""
    CANCELLED = "cancelled"
    """It cancels another, or another cancels it: together they did nothing."""
    CURRENCY = "currency"
    """It says no currency, so what it moved is in none hearth can name."""
    DERIVATIVE = "derivative"
    """It trades a derivative, whose contract is not kept yet."""
    INEXACT = "inexact"
    """A split by a ratio no decimal holds exactly: its lots could not be restated exactly."""
    IN_KIND = "in_kind"
    """Shares moved in or out with no money, a transfer in kind, which pairing reads later."""
    MORE_THAN_HELD = "more_than_held"
    """It gives up more units than the account holds: none of it is read, and its security is
    uncertain from then."""
    NO_AMOUNT = "no_amount"
    """It names money that must move, and says none."""
    NO_UNITS = "no_units"
    """It is a trade that moves no units, or whose units are on the wrong side."""
    NOTHING_HELD = "nothing_held"
    """A split of a security the account holds none of."""
    OTHER = "other"
    """A shape nothing here reads."""
    TOO_SMALL = "too_small"
    """It gives up, for nothing, units that were paid for less than a cent: no money says it."""


TOUCHES = frozenset(
    {
        Why.CURRENCY,
        Why.INEXACT,
        Why.IN_KIND,
        Why.MORE_THAN_HELD,
        Why.NO_AMOUNT,
        Why.NO_UNITS,
        Why.NOTHING_HELD,
        Why.OTHER,
        Why.TOO_SMALL,
    }
)
"""Reasons a row on a security, left out, leaves what is held of it uncertain."""


@dataclass(frozen=True, slots=True)
class Lot:
    """Units of one security bought on one day, at one cost per unit, or at a cost not known."""

    units: Decimal
    day: date
    cost: Decimal | None
    """Per unit, in `currency`, beancount's carrier for what was paid (`carrier`); None where
    nobody said what it cost."""
    currency: str
    paid: Decimal | None = None
    """What was paid for the units it still holds, to the cent; None where `cost` is."""


@dataclass(frozen=True, slots=True)
class Start:
    """What the account held as the day began: each security's lots, oldest first, and money."""

    day: date
    lots: Mapping[str, tuple[Lot, ...]] = field(default_factory=dict)
    """By commodity (`valuation.institution.commodity`)."""
    money: Mapping[str, Decimal] = field(default_factory=dict)


def cash_securities(
    reports: Iterable[Report], securities: Mapping[str, Security]
) -> frozenset[str]:
    """The securities held as money: those a report holds as cash, or Plaid calls cash, a
    sweep's fund among them. The one set a start and the activity after it are read by."""
    found = {s for s, security in securities.items() if security.type == "cash"}
    for report in reports:
        found |= {p.security_id for p in report.positions if p.cash}
    return frozenset(found)


def start_of(report: Report, cash_like: frozenset[str], *, basis: bool = False) -> Start:
    """What the account held as the day its brokerage reported began, by that report: each
    security one lot dated that day, at what the brokerage says it cost where `basis` takes
    its word (Plaid's ``cost_basis``, one figure for the whole position), else at a cost not
    known; and money, the securities of `cash_like` with a worth, at what the brokerage says
    it is worth. A cash holding with no worth is held as a security, as the books hold it."""
    day = report.reported_at.astimezone().date()
    lots: dict[str, tuple[Lot, ...]] = {}
    money: dict[str, Decimal] = {}
    for p in report.positions:
        if p.security_id in cash_like and p.value is not None and p.currency:
            money[p.currency] = money.get(p.currency, Decimal(0)) + p.value
            continue
        if not p.quantity:
            continue
        held = commodity(p.security_id, p.ticker)
        if basis and p.cost_basis is not None and p.currency is not None and p.quantity > 0:
            paid = cents(p.cost_basis, p.currency)
            lot = Lot(p.quantity, day, carrier(paid, p.quantity, p.currency), p.currency, paid)
        else:
            # A cost in no currency anyone said is no cost: the lot is held at one not known.
            lot = Lot(p.quantity, day, None, p.currency or "")
        lots[held] = (*lots.get(held, ()), lot)
    return Start(day, lots, money)


def cents(number: Decimal, currency: str) -> Decimal:
    """`number` to `currency`'s places, half to even."""
    return number.quantize(Decimal(1).scaleb(-amounts.places(currency)), ROUND_HALF_EVEN)


CLOSE = Decimal("0.0000001")
"""How near to what was paid a lot's carrier makes it: a hundred-thousandth of a cent."""


def carrier(paid: Decimal, units: Decimal, currency: str) -> Decimal:
    """A lot's cost per unit, as beancount carries it: the fewest places from `currency`'s own
    that bring its units times it within `CLOSE` of what was paid. Only a carrier: what was
    paid is the lot's `paid`, never this times its units."""
    exact = paid / units
    for places in range(amounts.places(currency), 17):
        found = exact.quantize(Decimal(1).scaleb(-places), ROUND_HALF_EVEN)
        if abs(found * units - paid) <= CLOSE:
            return found
    return exact.quantize(Decimal(1).scaleb(-16), ROUND_HALF_EVEN)


def per_unit(total: Decimal, units: Decimal, currency: str) -> Decimal:
    """A price per unit with the fewest places from the currency's own that make `units`
    times it `total` to within half a cent: what a sell's units at no known cost are given up
    at."""
    target = Decimal(1).scaleb(-amounts.places(currency)) / 2
    exact = total / units
    for places in range(amounts.places(currency), 40):
        found = exact.quantize(Decimal(1).scaleb(-places), ROUND_HALF_EVEN)
        if abs(found * units - total) < target:
            return found
    return exact


@dataclass(frozen=True, slots=True)
class Accounts:
    """Where what activity moves goes, beside the brokerage account itself."""

    dividends: str = "Income:Investments:Dividends"
    interest: str = "Income:Investments:Interest"
    gains: str = "Income:Investments:Gains"
    fees: str = "Expenses:Investments:Fees"
    taxes: str = "Expenses:Taxes:Withheld"
    transfers: str = TRANSFER_PENDING
    """The other side of money in or out, until pairing finds the account it came from."""


@dataclass(frozen=True, slots=True)
class Unread:
    """An activity read into no entry, and why."""

    activity_id: str
    why: Why


@dataclass(frozen=True, slots=True)
class Traded:
    """What an account's activity reads into: its entries, oldest first; what it did not read;
    what the account holds after them, to assert a later report against; and each security
    whose lots are uncertain, from the day they became so."""

    entries: tuple[Transaction, ...]
    unread: tuple[Unread, ...]
    lots: Mapping[str, tuple[Lot, ...]]
    money: Mapping[str, Decimal]
    uncertain: Mapping[str, date] = field(default_factory=dict)


INCOME = {
    "dividend": "dividends",
    "qualified dividend": "dividends",
    "non-qualified dividend": "dividends",
    "long-term capital gain": "dividends",
    "short-term capital gain": "dividends",
    "distribution": "dividends",
    "interest": "interest",
}
"""Plaid's cash subtypes that are income, and which of `Accounts` each goes to."""

FEES = frozenset(
    {
        "account fee",
        "fund fee",
        "legal fee",
        "management fee",
        "margin expense",
        "miscellaneous fee",
        "transfer fee",
        "trust fee",
    }
)
TAXES = frozenset({"tax", "tax withheld", "non-resident tax"})
MONEY_IN_OUT = frozenset({"deposit", "withdrawal", "contribution"})

ORDER = {"buy": 0, "cash": 1, "fee": 2, "transfer": 3, "sell": 4}
"""Within a day, buys before sells, so a sell can give up what was bought that morning."""


def trade(
    account: str,
    item_id: str,
    start: Start,
    activity: Sequence[Activity],
    securities: Mapping[str, Security],
    cash_like: frozenset[str],
    accounts: Accounts | None = None,
) -> Traded:
    """`activity` of one brokerage account, read into entries on `account` from `start` on.

    `securities` names each security activity names, and `cash_like` those held as money
    (`cash_securities`). The entries are what beancount books exactly as they stand, every lot
    they reduce named."""
    to = accounts or Accounts()
    rows = _once(activity)
    unread: list[Unread] = []
    cancelled = {a.cancels for a in rows if a.cancels} | {
        a.activity_id for a in rows if a.cancels or a.type == "cancel"
    }
    kept: list[Activity] = []
    for a in rows:
        if a.activity_id in cancelled:
            unread.append(Unread(a.activity_id, Why.CANCELLED))
        elif a.day < start.day:
            unread.append(Unread(a.activity_id, Why.BEFORE))
        else:
            kept.append(a)
    kept.sort(key=lambda a: (a.day, ORDER.get(a.type, 5), a.activity_id))
    reader = _Reader(account, item_id, start, securities, cash_like, to)
    for a in kept:
        if a.day == start.day and a.security_id is not None and a.security_id not in cash_like:
            # A report made later in its day may hold this already.
            reader.doubt(a, a.day)
    reinvested = _reinvestments(kept, cash_like)
    for a in kept:
        if a.activity_id in reinvested.values():
            continue  # read with the dividend it reinvests
        bought = next((b for b in kept if b.activity_id == reinvested.get(a.activity_id)), None)
        why = reader.read(a, bought)
        if why is not None:
            for row in (a, *([bought] if bought is not None else [])):
                unread.append(Unread(row.activity_id, why))
                if why in TOUCHES:
                    reader.doubt(row, row.day)
    return Traded(
        tuple(reader.entries),
        tuple(unread),
        {k: tuple(v) for k, v in reader.lots.items() if v},
        dict(reader.money),
        dict(reader.uncertain),
    )


def _once(activity: Sequence[Activity]) -> list[Activity]:
    """Each activity once, by Plaid's id, the last sent of it."""
    return list({a.activity_id: a for a in activity}.values())


def _reinvestments(kept: Sequence[Activity], cash_like: frozenset[str]) -> dict[str, str]:
    """Each dividend that a buy of its own security on its own day spends exactly, by its id,
    with the buy's: one reinvestment. A buy pairs with one dividend at most."""
    found: dict[str, str] = {}
    taken: set[str] = set()
    for a in kept:
        if a.type != "cash" or INCOME.get(a.subtype or "") is None or a.security_id is None:
            continue
        if a.security_id in cash_like or a.amount is None or a.amount >= 0:
            continue
        for b in kept:
            if (
                b.type == "buy"
                and b.activity_id not in taken
                and b.security_id == a.security_id
                and b.day == a.day
                and b.amount == -a.amount
                and b.quantity
                and b.quantity > 0
            ):
                found[a.activity_id] = b.activity_id
                taken.add(b.activity_id)
                break
    return found


class _Reader:
    """Reads one account's activity in order, holding what it holds as it goes."""

    def __init__(
        self,
        account: str,
        item_id: str,
        start: Start,
        securities: Mapping[str, Security],
        cash_like: frozenset[str],
        to: Accounts,
    ) -> None:
        self.account = account
        self.item_id = item_id
        self.securities = securities
        self.cash_like = cash_like
        self.to = to
        self.lots: dict[str, list[Lot]] = {k: list(v) for k, v in start.lots.items()}
        self.money: dict[str, Decimal] = dict(start.money)
        self.entries: list[Transaction] = []
        self.uncertain: dict[str, date] = {}

    def doubt(self, a: Activity, day: date) -> None:
        """Mark what is held of `a`'s security uncertain from `day`, where it is a security."""
        if a.security_id is None or a.security_id in self.cash_like:
            return
        held = self._commodity(a)
        self.uncertain.setdefault(held, day)

    def read(self, a: Activity, bought: Activity | None) -> Why | None:
        if a.currency is None:
            return Why.CURRENCY
        currency = a.currency
        security = self.securities.get(a.security_id) if a.security_id else None
        if security is not None and security.type == "derivative":
            return Why.DERIVATIVE
        on_cash = a.security_id is None or a.security_id in self.cash_like
        if a.type in {"buy", "sell"} and on_cash:
            # Money for money as good as it, a sweep's: nothing moves.
            return None if a.amount is not None else Why.NO_AMOUNT
        if a.type == "buy":
            return self._buy(a, currency)
        if a.type == "sell":
            return self._sell(a, currency)
        if a.type == "transfer" and a.subtype == "split":
            return self._split(a, currency)
        if a.type in {"cash", "fee", "transfer"}:
            income = a.type == "cash" and (a.subtype or "") in INCOME
            if a.quantity and not on_cash and not income:
                return Why.IN_KIND
            if not a.amount:
                return Why.NO_AMOUNT
            if income and a.quantity and bought is None and not on_cash:
                # Its money is read; the units beside it, which no buy spends, are not, so what
                # is held of its security is uncertain from now.
                self.doubt(a, a.day)
            return self._money(a, currency, bought)
        return Why.OTHER

    def _post(
        self,
        a: Activity,
        postings: list[Posting],
        also: Sequence[Activity] = (),
        doubted: bool = False,
    ) -> None:
        meta = new_metadata("<plaid-trades>", 0)
        meta["source"] = plaid_source(self.item_id, a.activity_id)
        if also:
            meta["also"] = ",".join(b.activity_id for b in also)
        if doubted:
            meta[UNCERTAIN] = True
        self.entries.append(
            Transaction(meta, a.day, FLAGGED, None, a.name, EMPTY_SET, EMPTY_SET, postings)
        )

    def _commodity(self, a: Activity) -> str:
        assert a.security_id is not None  # noqa: S101 - asked only of a row on a security
        security = self.securities.get(a.security_id)
        return commodity(a.security_id, security.ticker if security else None)

    def _cash(self, currency: str, number: Decimal) -> Posting:
        written = cents(number, currency)
        self.money[currency] = self.money.get(currency, Decimal(0)) + written
        return Posting(self.account, Amount(written, currency), None, None, None, None)

    def _lot(self, a: Activity, units: Decimal, paid: Decimal, currency: str) -> Posting:
        """A lot of `units` bought on `a`'s day for `paid`, held, and the posting that brings
        it in, saying what was paid."""
        held = self._commodity(a)
        lot = Lot(units, a.day, carrier(paid, units, currency), currency, paid)
        self.lots.setdefault(held, []).append(lot)
        return Posting(
            self.account,
            Amount(units, held),
            _cost(lot),
            None,
            None,
            {PAID: _written(paid, currency)},
        )

    def _buy(self, a: Activity, currency: str) -> Why | None:
        if not a.quantity or a.quantity < 0:
            return Why.NO_UNITS
        if a.amount is None or a.amount <= 0:
            return Why.NO_AMOUNT
        paid = cents(a.amount, currency)
        self._post(a, [self._lot(a, a.quantity, paid, currency), self._cash(currency, -paid)])
        return None

    def _sell(self, a: Activity, currency: str) -> Why | None:
        """Lots given up oldest first for what the sell brought: nothing, for a sell at no
        price, or less than nothing, where its fees came to more than it brought. Its gain is
        what it brought less what was paid for what it gave up; where it gives up any unit
        whose cost is not known, that gain is not known, and what its known lots say is
        written, told apart (`UNCERTAIN`)."""
        if not a.quantity:
            return Why.NO_UNITS
        if a.amount is None:
            return Why.NO_AMOUNT
        held = self._commodity(a)
        units = abs(a.quantity)
        lots = self.lots.get(held, [])
        if sum((lot.units for lot in lots), Decimal(0)) < units:
            return Why.MORE_THAN_HELD
        proceeds = cents(-a.amount, currency)
        price = per_unit(proceeds, units, currency) if proceeds > 0 else Decimal(0)
        given: list[tuple[Lot, Decimal]] = []
        left = units
        for lot in lots:
            if not left:
                break
            taken = min(lot.units, left)
            left -= taken
            given.append((lot, taken))
        rest: Lot | None = None
        weighed = Decimal(0)
        postings: list[Posting] = []
        paid_given = Decimal(0)
        bare = Decimal(0)
        for lot, taken in given:
            if lot.cost is None:
                # At no known cost: given up at what the sell brought for each unit.
                if taken != lot.units:
                    rest = replace(lot, units=lot.units - taken)
                bare += taken
                at = Amount(price, currency)
                postings.append(Posting(self.account, Amount(-taken, held), None, at, None, None))
                continue
            assert lot.paid is not None  # noqa: S101 - a lot at cost knows what was paid
            assert lot.cost is not None  # noqa: S101 - as above
            sold_at = Amount(price, currency) if price > 0 else None
            # The whole lot is given up, at what was paid for it, so its carrier weighs it
            # within a hundred-thousandth of a cent of that.
            postings.append(
                Posting(
                    self.account,
                    Amount(-lot.units, held),
                    _cost(lot),
                    sold_at,
                    None,
                    {PAID: _written(lot.paid, currency)},
                )
            )
            weighed += lot.units * lot.cost
            if taken == lot.units:
                paid_given += lot.paid
                continue
            # The one lot a sell gives up in part: its share is what was paid for what is left
            # of it, pro rata, to the cent, and the rest comes back as the same lot, of the same
            # day, at what is left of what was paid, under a carrier of its own; so what is left
            # is never more than what was paid nor less than nothing, and the sell that takes the
            # last of it gives up all that is left.
            share = cents(lot.paid * taken / lot.units, currency)
            units_left, paid_left = lot.units - taken, lot.paid - share
            rest = Lot(
                units_left, lot.day, carrier(paid_left, units_left, currency), currency, paid_left
            )
            postings.append(
                Posting(
                    self.account,
                    Amount(units_left, held),
                    _cost(rest),
                    None,
                    None,
                    {PAID: _written(paid_left, currency)},
                )
            )
            weighed -= units_left * (rest.cost or Decimal(0))
            paid_given += share
        if proceeds:
            postings.append(self._cash(currency, proceeds))
        known = not bare and held not in self.uncertain
        # What it brought less what was paid for what it gave up; where units at no known cost
        # are among them, what balances it against what everything was weighed at, rounded
        # once, which is not a gain anyone knows.
        gain = cents(proceeds - bare * price - weighed, currency) if bare else proceeds - paid_given
        if gain:
            # Marked on the leg itself where it is not known, so no reader sums it as known.
            mark = None if known else {UNCERTAIN: True}
            postings.append(Posting(self.to.gains, Amount(-gain, currency), None, None, None, mark))
        if not proceeds and not gain and proceeds - bare * price - weighed - gain:
            # Given up for nothing, with no leg of money: beancount then weighs what they cost
            # to the last place, which only an amount of money could round in.
            return Why.TOO_SMALL
        del lots[: len(given)]
        if rest is not None:
            lots.insert(0, rest)
        self._post(a, postings, doubted=not known)
        return None

    def _split(self, a: Activity, currency: str) -> Why | None:
        """More units of what is held, at what was paid for them: each lot restated by one
        ratio, its carrier divided by it, where its cost is known, which needs the ratio exact;
        units at no known cost restated alone, which needs none."""
        if not a.quantity or a.amount:
            return Why.NO_UNITS
        held = self._commodity(a)
        lots = self.lots.get(held, [])
        have = sum((lot.units for lot in lots), Decimal(0))
        if not have or have + a.quantity <= 0:
            return Why.NOTHING_HELD
        restated = _restated(lots, have, have + a.quantity)
        if restated is None:
            return Why.INEXACT
        postings: list[Posting] = []
        more = Decimal(0)
        for was, now in zip(lots, restated, strict=True):
            if was.cost is None:
                more += now.units - was.units
                continue
            postings.append(
                Posting(self.account, Amount(-was.units, held), _cost(was), None, None, None)
            )
            postings.append(
                Posting(self.account, Amount(now.units, held), _cost(now), None, None, None)
            )
        if more:
            # Units at no known cost, more of them at nothing more: weighed at no price.
            postings.append(
                Posting(
                    self.account, Amount(more, held), None, Amount(Decimal(0), currency), None, None
                )
            )
        self.lots[held] = restated
        self._post(a, postings)
        return None

    def _money(self, a: Activity, currency: str, bought: Activity | None) -> Why | None:
        assert a.amount is not None  # noqa: S101 - asked only of a row with an amount
        subtype = a.subtype or ""
        if a.type == "fee" or subtype in FEES:
            other = self.to.fees
        elif subtype in TAXES:
            other = self.to.taxes
        elif subtype in INCOME:
            other = getattr(self.to, INCOME[subtype])
        elif subtype in MONEY_IN_OUT or a.type == "transfer":
            other = self.to.transfers
        else:
            return Why.OTHER
        money = cents(a.amount, currency)
        also: list[Activity] = []
        if bought is None:
            postings = [
                self._cash(currency, -money),
                Posting(other, Amount(money, currency), None, None, None, None),
            ]
        else:
            assert bought.quantity is not None  # noqa: S101 - paired only with units
            postings = [
                self._lot(bought, bought.quantity, -money, currency),
                Posting(other, Amount(money, currency), None, None, None, None),
            ]
            also.append(bought)
        self._post(a, postings, also)
        return None


def _restated(lots: Sequence[Lot], have: Decimal, now: Decimal) -> list[Lot] | None:
    """Each lot restated so they hold `now` in all: one at cost by the ratio `now` holds to
    `have`, its carrier divided by it and what was paid for it the same, or None where that is
    not exact, as an entry restating lots at cost holds no money it could round in; units at no
    known cost by the same ratio to their own places, the last of them holding what that leaves,
    as nothing is weighed against them."""
    known = [lot for lot in lots if lot.cost is not None]
    with localcontext() as exact:
        exact.traps[Inexact] = True
        try:
            ratio = now / have
            at_cost = {
                id(lot): replace(lot, units=lot.units * ratio, cost=lot.cost / ratio)  # type: ignore[operator]
                for lot in known
            }
        except Inexact:
            if known:
                return None
            at_cost = {}
    ratio = now / have
    bare = [lot for lot in lots if lot.cost is None]
    found: dict[int, Lot] = dict(at_cost)
    if bare:
        target = now - sum((lot.units for lot in at_cost.values()), Decimal(0))
        given = Decimal(0)
        for lot in bare[:-1]:
            places = Decimal(1).scaleb(min(lot.units.as_tuple().exponent, -6))  # type: ignore[arg-type]
            units = (lot.units * ratio).quantize(places, ROUND_HALF_EVEN)
            found[id(lot)] = replace(lot, units=units)
            given += units
        found[id(bare[-1])] = replace(bare[-1], units=target - given)
    return [found[id(lot)] for lot in lots]


def _written(number: Decimal, currency: str) -> str:
    return format(amounts.written(number, currency), "f")


def _cost(lot: Lot) -> Cost | None:
    return None if lot.cost is None else Cost(lot.cost, lot.currency, lot.day, None)
