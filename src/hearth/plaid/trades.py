"""A brokerage account's activity, read into entries: buys and sells with their lots, dividends,
reinvestments, interest, fees and money in and out, in memory, laid into no books yet.

What an account holds is always what its brokerage last reported (``docs/books.md``, "What a
brokerage holds"); this never decides it. It starts from what the account held on one day,
`Start`, the base's positions at its cut-over or the first report hearth kept, and reads the
activity after it into entries that would move the account from there, so that a later report
can be asserted against them. Whatever it cannot read exactly is left out and said, never
guessed: the difference a later report finds is then its own entry (phase 3).

The rules come from what brokerages were seen to send (``hearth plaid activity --explain``):

- One row per Plaid id, its latest as sent: a row sent again on a later ask is the same row.
- A report holds what activity moved through the day before it was made: hearth asks each
  morning, before that day's trades are in it. So activity dated the start's own day or later
  is read, and anything dated before it is in the start already (`Start.day`).
- A buy is a lot dated its day, costing all the money that left for it, its fees among them:
  its amount over its units, never its price, since the cash is what left the account.
- A sell gives up lots oldest first, each at its own cost, as the household's ledger books
  them (``booking_method`` FIFO), every reduction naming its lot exactly, so beancount never
  meets a reduction it could book more than one way; what it brought over what they cost is a
  gain, and where a lot's cost is not known, so is the gain on it, and none is booked for it.
- A dividend and a buy of the same security on the same day, for the same money, are one
  reinvestment: the dividend in, the lot bought with it, no money left over.
- A cash security, money as good as cash such as a sweep's fund, is money: trading it moves
  nothing, and what else names it moves money by its amount.
- Units are decimals as sent; fractional units are ordinary.
- Derivatives are held as reported and their activity is counted, never read, until their
  contracts are kept (multiplier, expiry, assignment).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from beancount.core.amount import Amount
from beancount.core.data import EMPTY_SET, Posting, Transaction, new_metadata
from beancount.core.position import Cost

from hearth.connections import plaid_source
from hearth.plaid.client import Activity, Security
from hearth.plaid.feed import Report
from hearth.review.pile import TRANSFER_PENDING
from hearth.valuation.institution import commodity

FLAGGED = "!"
"""Every entry read here waits for its member, as every row the import books does."""

TRADES = "plaid-trades"
"""The source metadata's kind of row: what a brokerage's activity says it did."""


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
    """A split by a ratio no decimal holds exactly: its lots could not be restated to the cent
    of what they cost."""
    IN_KIND = "in_kind"
    """Shares moved in or out with no money, a transfer in kind, which pairing reads later."""
    MORE_THAN_HELD = "more_than_held"
    """It gives up more units than the account holds, so only what it holds is read."""
    NO_AMOUNT = "no_amount"
    """It moves units, or names a security, with no money where money must move."""
    NO_UNITS = "no_units"
    """It is a trade that moves no units, or whose units are on the wrong side."""
    NOTHING_HELD = "nothing_held"
    """A split of a security the account holds none of."""
    OTHER = "other"
    """A shape nothing here reads."""


@dataclass(frozen=True, slots=True)
class Lot:
    """Units of one security bought on one day, at one cost per unit, or at a cost not known."""

    units: Decimal
    day: date
    cost: Decimal | None
    """Per unit, in `currency`; None where nobody said what it cost."""
    currency: str


@dataclass(frozen=True, slots=True)
class Start:
    """What the account held as the day began: each security's lots, oldest first, and money."""

    day: date
    lots: Mapping[str, tuple[Lot, ...]] = field(default_factory=dict)
    """By commodity (`valuation.institution.commodity`)."""
    money: Mapping[str, Decimal] = field(default_factory=dict)


def start_of(report: Report, *, basis: bool = False) -> Start:
    """What the account held as the day its brokerage reported began, by that report: each
    security one lot dated that day, at what the brokerage says it cost where `basis` takes
    its word (Plaid's ``cost_basis``, one figure for the whole position), else at a cost not
    known; and money, cash and money as good as cash, at what the brokerage says it is worth.

    The report is the morning's, so it holds what activity moved through the day before:
    activity from its own day on is read after it (`Start.day`). One that cannot be valued, a
    cash holding with no worth, is held as a security, as the books hold it."""
    day = report.reported_at.astimezone().date()
    lots: dict[str, tuple[Lot, ...]] = {}
    money: dict[str, Decimal] = {}
    for p in report.positions:
        if p.cash and p.value is not None and p.currency:
            money[p.currency] = money.get(p.currency, Decimal(0)) + p.value
            continue
        if not p.quantity:
            continue
        known = basis and p.cost_basis is not None and p.currency is not None
        cost = p.cost_basis / p.quantity if known and p.cost_basis is not None else None
        held = commodity(p.security_id, p.ticker)
        # A cost in no currency anyone said is no cost: the lot is held at one not known.
        lots[held] = (*lots.get(held, ()), Lot(p.quantity, day, cost, p.currency or ""))
    return Start(day, lots, money)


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
    and what the account holds after them, to assert a later report against."""

    entries: tuple[Transaction, ...]
    unread: tuple[Unread, ...]
    lots: Mapping[str, tuple[Lot, ...]]
    money: Mapping[str, Decimal]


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
MONEY_IN_OUT = frozenset({"deposit", "withdrawal", "contribution", "distribution"})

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

    `securities` names each security activity names, and `cash_like` those held as money. The
    entries are what beancount books exactly as they stand, every lot they reduce named."""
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
    reinvested = _reinvestments(kept, cash_like)
    for a in kept:
        if a.activity_id in reinvested.values():
            continue  # read with the dividend it reinvests
        bought = next((b for b in kept if b.activity_id == reinvested.get(a.activity_id)), None)
        why = reader.read(a, bought)
        if why is not None:
            unread.append(Unread(a.activity_id, why))
            if bought is not None:
                unread.append(Unread(bought.activity_id, why))
    return Traded(
        tuple(reader.entries),
        tuple(unread),
        {k: tuple(v) for k, v in reader.lots.items() if v},
        dict(reader.money),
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
            return self._split(a)
        if a.type in {"cash", "fee", "transfer"}:
            if a.quantity and not on_cash:
                return Why.IN_KIND
            if not a.amount:
                return Why.NO_AMOUNT
            return self._money(a, currency, bought)
        return Why.OTHER

    def _post(
        self, a: Activity, narration: str, postings: list[Posting], also: Sequence[Activity] = ()
    ) -> None:
        meta = new_metadata("<plaid-trades>", 0)
        meta["source"] = plaid_source(self.item_id, a.activity_id)
        if also:
            meta["also"] = ",".join(b.activity_id for b in also)
        self.entries.append(
            Transaction(meta, a.day, FLAGGED, None, narration, EMPTY_SET, EMPTY_SET, postings)
        )

    def _commodity(self, a: Activity) -> str:
        assert a.security_id is not None  # noqa: S101 - asked only of a row on a security
        security = self.securities.get(a.security_id)
        return commodity(a.security_id, security.ticker if security else None)

    def _cash(self, currency: str, number: Decimal) -> Posting:
        self.money[currency] = self.money.get(currency, Decimal(0)) + number
        return Posting(self.account, Amount(number, currency), None, None, None, None)

    def _buy(self, a: Activity, currency: str) -> Why | None:
        if not a.quantity or a.quantity < 0:
            return Why.NO_UNITS
        if a.amount is None or a.amount <= 0:
            return Why.NO_AMOUNT
        held = self._commodity(a)
        lot = Lot(a.quantity, a.day, a.amount / a.quantity, currency)
        self.lots.setdefault(held, []).append(lot)
        self._post(
            a,
            a.name,
            [
                Posting(self.account, Amount(a.quantity, held), _cost(lot), None, None, None),
                self._cash(currency, -a.amount),
            ],
        )
        return None

    def _sell(self, a: Activity, currency: str) -> Why | None:
        if not a.quantity:
            return Why.NO_UNITS
        if a.amount is None or a.amount >= 0:
            return Why.NO_AMOUNT
        held = self._commodity(a)
        units = abs(a.quantity)
        lots = self.lots.get(held, [])
        have = sum((lot.units for lot in lots), Decimal(0))
        if have < units:
            return Why.MORE_THAN_HELD
        proceeds = -a.amount
        price = proceeds / units
        postings: list[Posting] = []
        cost_of_known = Decimal(0)
        proceeds_of_known = Decimal(0)
        left = units
        while left:
            lot = lots[0]
            taken = min(lot.units, left)
            left -= taken
            if taken == lot.units:
                lots.pop(0)
            else:
                lots[0] = replace(lot, units=lot.units - taken)
            postings.append(
                Posting(
                    self.account,
                    Amount(-taken, held),
                    _cost(lot),
                    Amount(price, currency),
                    None,
                    None,
                )
            )
            if lot.cost is not None:
                cost_of_known += taken * lot.cost
                proceeds_of_known += taken * price
        postings.append(self._cash(currency, proceeds))
        gain = proceeds_of_known - cost_of_known
        if gain:
            postings.append(Posting(self.to.gains, Amount(-gain, currency), None, None, None, None))
        self._post(a, a.name, postings)
        return None

    def _split(self, a: Activity) -> Why | None:
        """More units of what is held, at the same cost in all: each lot restated by the same
        ratio, its cost per unit divided by it."""
        if not a.quantity or a.amount:
            return Why.NO_UNITS
        held = self._commodity(a)
        lots = self.lots.get(held, [])
        have = sum((lot.units for lot in lots), Decimal(0))
        if not have or have + a.quantity <= 0:
            return Why.NOTHING_HELD
        if any(lot.cost is None for lot in lots):
            # Units held at no known cost change in number with nothing to weigh them against.
            return Why.OTHER
        ratio = (have + a.quantity) / have
        restated = [
            replace(
                lot,
                units=lot.units * ratio,
                cost=None if lot.cost is None else lot.cost / ratio,
            )
            for lot in lots
        ]
        if have * ratio != have + a.quantity or any(
            now.units * (now.cost or 0) != was.units * (was.cost or 0)
            for was, now in zip(lots, restated, strict=True)
        ):
            return Why.INEXACT
        postings: list[Posting] = []
        for was, now in zip(lots, restated, strict=True):
            postings.append(
                Posting(self.account, Amount(-was.units, held), _cost(was), None, None, None)
            )
            postings.append(
                Posting(self.account, Amount(now.units, held), _cost(now), None, None, None)
            )
        self.lots[held] = restated
        self._post(a, a.name, postings)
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
        also: list[Activity] = []
        if bought is None:
            postings = [
                self._cash(currency, -a.amount),
                Posting(other, Amount(a.amount, currency), None, None, None, None),
            ]
        else:
            assert bought.quantity is not None  # noqa: S101 - paired only with units
            assert bought.amount is not None  # noqa: S101 - and money
            held = self._commodity(bought)
            lot = Lot(bought.quantity, bought.day, bought.amount / bought.quantity, currency)
            self.lots.setdefault(held, []).append(lot)
            postings = [
                Posting(self.account, Amount(bought.quantity, held), _cost(lot), None, None, None),
                Posting(other, Amount(a.amount, currency), None, None, None, None),
            ]
            also.append(bought)
        self._post(a, a.name, postings, also)
        return None


def _cost(lot: Lot) -> Cost | None:
    return None if lot.cost is None else Cost(lot.cost, lot.currency, lot.day, None)
