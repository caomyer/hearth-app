"""Whether a brokerage's activity explains how what it said it holds changed, told without a
figure from the feed: ``hearth plaid activity --explain``.

Booking a brokerage's trades rests on one assumption: between two of its reports, what it says
each account holds of a security moves by exactly the units its activity says moved. Hearth
never derives what is held from activity (``docs/books.md``, "What a brokerage holds"), so a
report is always the truth; this asks only how far activity explains the step from one report
to the next, and in what shapes the brokerage sends it, before anything is booked from it.

It reads the feed and nothing else, opened so nothing can be written, and makes no Plaid call.
What it prints is meant to leave the machine, so it says nothing of what anyone holds: no
symbol, name, id, quantity, price, amount or day. Accounts and securities are ordinals, sizes
are buckets, agreement is counted, and every number printed is a count, an ordinal or one of
this module's own fixed labels (`_count`). Plaid's types and subtypes are printed only as the
short lowercase words Plaid's lists use; anything else reads ``other``.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations, pairwise, product

from hearth.plaid.client import Activity, Security
from hearth.plaid.feed import Feed, Report

SHIFTS = (0, 1, -1, 2, -2, 3, -3)
"""Days an activity's own day may stand from the report it first shows in, tried in this order:
a trade is dated the day it was made, and a brokerage may report it a day or more either way."""

UNIT = Decimal("0.001")
"""Within this many units, a step and its activity agree only as rounding would leave them."""

CENT = Decimal("0.01")
"""Within this much money, a step in cash and its activity agree."""

WORD = re.compile(r"[a-z][a-z ]{0,39}")
"""What a Plaid type, subtype or security type looks like, so only such words are printed."""

PERCENTS = (1, 10, 50)
"""Where a disagreement's size, against the larger of what was held either side and what moved,
is cut into buckets."""

MONTHS = (6, 12, 18, 24)
"""Where how far back an account's history reaches is cut into buckets."""


def _bucket(value: Decimal | int, cuts: Sequence[int], unit: str, scale: int = 1) -> str:
    """The bucket `value` falls in, its bounds printed as counts."""
    low = None
    for cut in cuts:
        if value * scale < cut:
            if low is None:
                return f"under {_count(cut)}{unit}"
            return f"{_count(low)}{unit} to {_count(cut)}{unit}"
        low = cut
    return f"{_count(cuts[-1])}{unit} or more"


def _count(n: int) -> str:
    """Every digit this module prints passes through here: a count, an ordinal or one of its
    own bounds, never a figure the feed holds, which is always a `Decimal`."""
    if type(n) is not int:
        raise TypeError("only a count is ever printed")
    return str(n)


def _word(text: str | None) -> str:
    if text is None:
        return "none"
    return text if WORD.fullmatch(text) else "other"


@dataclass(frozen=True, slots=True)
class _Account:
    """One investment account's reports and activity, as the feed keeps them."""

    reports: tuple[Report, ...]
    activity: tuple[Activity, ...]
    covered: tuple[tuple[date, date], ...]
    """The days its activity was completely asked for."""
    bank_rows: int


def explain(feed: Feed) -> list[str]:
    """The lines ``hearth plaid activity --explain`` prints."""
    accounts = {a: _read(feed, a) for a in feed.invested()}
    known = feed.securities()
    cash_like = _cash_like(accounts.values(), known)
    ordinals = {
        s: i
        for i, s in enumerate(
            sorted(
                {a.security_id for k in accounts.values() for a in k.activity if a.security_id}
                | {p.security_id for k in accounts.values() for r in k.reports for p in r.positions}
            ),
            start=1,
        )
    }
    lines = [
        "Investment activity in the feed, against what each brokerage said it holds.",
        "Nothing here is a figure from the feed: every number is a count, an ordinal or a bound.",
        "",
    ]
    lines += _overview(accounts, known, feed)
    lines += _shapes([a for k in accounts.values() for a in k.activity], cash_like)
    lines += _holdings(accounts.values())
    lines += _odd(accounts.values(), known, cash_like)
    for ordinal, (_, account) in enumerate(sorted(accounts.items()), start=1):
        lines += _steps(f"account {_count(ordinal)}", account, cash_like, ordinals)
    return lines


def _read(feed: Feed, account_id: str) -> _Account:
    asks = [ask for item in sorted(feed.items_of(account_id)) for ask in feed.activity_asks(item)]
    return _Account(
        reports=tuple(feed.reports(account_id)),
        activity=tuple(feed.activity(account_id)),
        covered=tuple((start, end) for start, end, outcome in asks if outcome == "complete"),
        bank_rows=feed.held(account_id).transactions,
    )


def _cash_like(accounts: Iterable[_Account], known: dict[str, Security]) -> frozenset[str]:
    """Securities a report holds as cash, or Plaid calls cash: a sweep's fund among them."""
    found = {s for s, security in known.items() if security.type == "cash"}
    for account in accounts:
        found |= {p.security_id for r in account.reports for p in r.positions if p.cash}
    return frozenset(found)


def _overview(accounts: dict[str, _Account], known: dict[str, Security], feed: Feed) -> list[str]:
    every = [a for k in accounts.values() for a in k.activity]
    asks = Counter(
        outcome
        for item in sorted({i for a in accounts for i in feed.items_of(a)})
        for _, _, outcome in feed.activity_asks(item)
    )
    types = Counter(_word(s.type) for s in known.values())
    lines = [
        f"Investment accounts: {_count(len(accounts))};"
        f" with activity: {_count(sum(1 for k in accounts.values() if k.activity))};"
        f" with holdings reports: {_count(sum(1 for k in accounts.values() if k.reports))};"
        f" with rows from a sync too: {_count(sum(1 for k in accounts.values() if k.bank_rows))}.",
        f"Activity rows: {_count(len(every))}; asks by outcome: "
        + ", ".join(f"{_word(o)} {_count(n)}" for o, n in sorted(asks.items())),
        f"Securities activity names: {_count(len(known))};"
        f" without a ticker: {_count(sum(1 for s in known.values() if not s.ticker))}; by type: "
        + ", ".join(f"{t} {_count(n)}" for t, n in sorted(types.items())),
    ]
    depth = Counter(_depth(k) for k in accounts.values() if k.activity and k.covered)
    lines.append(
        "History asked for reaches back, from the first ask to its earliest row: "
        + (", ".join(f"{d} {_count(n)}" for d, n in sorted(depth.items())) or "nothing asked")
    )
    seen = sum(
        1 for a in accounts for first, last in feed.activity_seen(a).values() if first != last
    )
    cancelling = [a for a in every if a.cancels]
    ids = {a.activity_id for a in every}
    lines += [
        f"Rows sent again on a later ask: {_count(seen)}.",
        f"Rows naming one they cancel: {_count(len(cancelling))};"
        f" of them naming one kept here: {_count(sum(1 for a in cancelling if a.cancels in ids))};"
        f" rows of type cancel: {_count(sum(1 for a in every if a.type == 'cancel'))}.",
        "",
    ]
    return lines


def _depth(account: _Account) -> str:
    first_ask = min(end for _, end in account.covered)
    earliest = min(a.day for a in account.activity)
    months = (first_ask - earliest).days // 30
    return _bucket(months, MONTHS, " months")


def _sign(number: Decimal | None) -> str:
    if number is None:
        return "none"
    return "zero" if number == 0 else "positive" if number > 0 else "negative"


def _shapes(every: Sequence[Activity], cash_like: frozenset[str]) -> list[str]:
    """Each type and subtype Plaid sent, with how its fields come: the shapes booking meets."""
    kinds: dict[str, Counter[str]] = defaultdict(Counter)
    for a in every:
        seen = kinds[f"{_word(a.type)}/{_word(a.subtype)}"]
        seen["rows"] += 1
        seen[f"quantity {_sign(a.quantity)}"] += 1
        if a.quantity is not None and a.quantity != a.quantity.to_integral_value():
            seen["quantity fractional"] += 1
        seen[f"amount {_sign(a.amount)}"] += 1
        seen[f"price {_sign(a.price)}"] += 1
        seen[f"fees {_sign(a.fees)}"] += 1
        security = (
            "no security"
            if a.security_id is None
            else "a cash security"
            if a.security_id in cash_like
            else "a security"
        )
        seen[security] += 1
        if a.currency is None:
            seen["no currency"] += 1
    lines = ["Shapes, by Plaid's type/subtype:"]
    for kind, seen in sorted(kinds.items()):
        rows = seen.pop("rows")
        lines.append(
            f"  {kind}: {_count(rows)} - "
            + ", ".join(f"{label} {_count(n)}" for label, n in sorted(seen.items()))
        )
    by_day: dict[tuple[str, str, date], set[str]] = defaultdict(set)
    for a in every:
        if a.security_id is not None:
            by_day[a.account_id, a.security_id, a.day].add(a.type)
    paired = sum(
        1
        for a in every
        if a.type == "cash"
        and a.subtype is not None
        and "dividend" in a.subtype
        and a.security_id is not None
        and "buy" in by_day[a.account_id, a.security_id, a.day]
    )
    lines += [
        "Rows whose subtype says reinvestment:"
        f" {_count(sum(1 for a in every if 'reinvest' in (a.subtype or '')))};"
        f" cash dividends sharing their day and security with a buy: {_count(paired)}.",
        "Rows trading a cash security, a sweep's:"
        f" {_count(sum(1 for a in every if a.security_id in cash_like))}.",
        "",
    ]
    return lines


def _holdings(accounts: Iterable[_Account]) -> list[str]:
    reports = [r for k in accounts for r in k.reports]
    positions = [p for r in reports for p in r.positions]
    held = [p for p in positions if not p.cash]
    return [
        f"Holdings reports: {_count(len(reports))};"
        f" holding nothing: {_count(sum(1 for r in reports if not r.positions))}.",
        f"Positions in securities: {_count(len(held))};"
        f" with a cost basis: {_count(sum(1 for p in held if p.cost_basis is not None))};"
        " with fractional units:"
        f" {_count(sum(1 for p in held if p.quantity != p.quantity.to_integral_value()))}.",
        f"Positions in cash: {_count(len(positions) - len(held))};"
        f" with no value: {_count(sum(1 for p in positions if p.cash and p.value is None))}.",
        "",
    ]


@dataclass(frozen=True, slots=True)
class _Way:
    """One reading of what activity moved: by how many days its days stand from the
    reports', whether a sell's quantity is taken as negative whatever its sign, and whether a
    cancellation and what it cancels are left out together."""

    shift: int = 0
    sells_negative: bool = False
    cancels_dropped: bool = False

    def label(self) -> str:
        said = []
        if self.shift:
            said.append(f"days shifted by {_count(abs(self.shift))}")
        if self.sells_negative:
            said.append("sells taken as negative")
        if self.cancels_dropped:
            said.append("cancellations dropped")
        return "agree with " + " and ".join(said) if said else "agree"


WAYS = tuple(
    _Way(shift, negative, dropped)
    for dropped in (False, True)
    for negative in (False, True)
    for shift in SHIFTS
)
"""Every reading tried, simplest first: the first that agrees is the one counted."""


def _steps(
    name: str, account: _Account, cash_like: frozenset[str], ordinals: dict[str, int]
) -> list[str]:
    """How each step between two of the account's reports, and the whole span from its first
    to its last, compares with its activity, each security and its cash apart."""
    reports = sorted(account.reports, key=lambda r: r.reported_at)
    lines = [
        f"{name}: reports {_count(len(reports))}; activity rows {_count(len(account.activity))};"
        f" rows from a sync {_count(account.bank_rows)}."
    ]
    if len(reports) < 2:
        lines += ["  Fewer than two reports, so no step to compare.", ""]
        return lines
    cancelled = {a.cancels for a in account.activity if a.cancels} | {
        a.activity_id for a in account.activity if a.cancels or a.type == "cancel"
    }
    steps = list(pairwise(reports))
    twice = _sent_twice(account.activity)
    for label, pairs in (("each step", steps), ("whole span", [(reports[0], reports[-1])])):
        units: Counter[str] = Counter()
        cash: Counter[str] = Counter()
        unasked = 0
        astray: dict[str, Counter[str]] = defaultdict(Counter)
        kinds: Counter[str] = Counter()
        readings: Counter[str] = Counter()
        misses: Counter[str] = Counter()
        for at, (before, after) in enumerate(pairs):
            lo, hi = _day(before), _day(after)
            if not _covered(account.covered, lo, hi):
                unasked += 1
                continue
            was, now = _units(before), _units(after)
            traded = {
                a.security_id
                for a in account.activity
                if a.security_id and a.security_id not in cash_like and lo < a.day <= hi
            }
            for security in sorted(set(was) | set(now) | traded):
                verdict = _security(
                    account.activity,
                    cancelled,
                    security,
                    lo,
                    hi,
                    was.get(security),
                    now.get(security),
                    twice,
                )
                units[verdict] += 1
                if not verdict.startswith("agree"):
                    astray[security][verdict] += 1
            verdict = _cash(account.activity, cancelled, cash_like, lo, hi, before, after)
            cash[verdict] += 1
            if verdict == "disagree":
                within = [a for a in account.activity if lo < a.day <= hi]
                kinds.update({_kind(a, cash_like) for a in within})
                agrees = _readings(within, cash_like, before, after)
                if at + 1 < len(pairs):
                    # A sale's money not yet in cash on the report's morning is in the next.
                    later = pairs[at + 1][1]
                    if _covered(account.covered, lo, _day(later)):
                        joined = _cash(
                            account.activity, cancelled, cash_like, lo, _day(later), before, later
                        )
                        if joined.startswith("agree"):
                            agrees = (agrees - {"none of these"}) | {"joined with the next step"}
                readings.update(agrees)
                if agrees == {"none of these"}:
                    misses.update(_missing(within, cash_like, before, after))
                    misses.update(
                        _beside(account.activity, within, cash_like, lo, hi, before, after)
                    )
                    misses.update(_by_position(within, cash_like, before, after, ordinals))
                    misses.update(_subsets(within, cash_like, before, after, lo, hi, ordinals))
        lines.append(
            f"  {label}: compared {_count(len(pairs) - unasked)}"
            + (
                f"; left out, as no complete ask covers their days, {_count(unasked)}"
                if unasked
                else ""
            )
        )
        lines.append("    securities: " + _tally(units))
        lines.append("    cash: " + _tally(cash))
        if kinds:
            lines.append("    where cash disagrees, steps with rows of: " + _tally(kinds))
            lines.append("    where cash disagrees, steps it agrees in: " + _tally(readings))
        if misses:
            lines.append("    where no reading agrees, what cash misses: " + _tally(misses))
        for security, verdicts in sorted(astray.items(), key=lambda s: ordinals[s[0]]):
            lines.append(f"    security {_count(ordinals[security])}: " + _tally(verdicts))
    lines.append("")
    return lines


def _tally(found: Counter[str]) -> str:
    return "; ".join(f"{label} {_count(n)}" for label, n in sorted(found.items())) or "none"


def _day(report: Report) -> date:
    return report.reported_at.astimezone().date()


def _covered(covered: Sequence[tuple[date, date]], lo: date, hi: date) -> bool:
    """Whether every day after `lo` through `hi` was completely asked for."""
    day = lo + timedelta(days=1)
    for start, end in sorted(covered):
        if start <= day <= end:
            day = end + timedelta(days=1)
    return day > hi


def _units(report: Report) -> dict[str, Decimal]:
    """Units of each security the report holds, cash with a value left out, as the books hold
    it as money (``hearth.plaid.opening``)."""
    found: dict[str, Decimal] = defaultdict(Decimal)
    for p in report.positions:
        if not (p.cash and p.value is not None):
            found[p.security_id] += p.quantity
    return found


def _moved(
    activity: Sequence[Activity], cancelled: set[str], security: str, lo: date, hi: date, way: _Way
) -> Decimal:
    shift = timedelta(days=way.shift)
    total = Decimal(0)
    for a in activity:
        if a.security_id != security or not lo < a.day + shift <= hi or a.quantity is None:
            continue
        if way.cancels_dropped and a.activity_id in cancelled:
            continue
        quantity = a.quantity
        if way.sells_negative and a.type == "sell":
            quantity = -abs(quantity)
        elif way.sells_negative and a.type == "buy":
            quantity = abs(quantity)
        total += quantity
    return total


def _security(
    activity: Sequence[Activity],
    cancelled: set[str],
    security: str,
    lo: date,
    hi: date,
    was: Decimal | None,
    now: Decimal | None,
    twice: frozenset[str] = frozenset(),
) -> str:
    """How one security's step compares with its activity, as a fixed label: and, where no
    reading agrees, whether one does with each row alike another but for its id counted once
    (`_sent_twice`)."""
    step = (now or Decimal(0)) - (was or Decimal(0))
    moved = {way: _moved(activity, cancelled, security, lo, hi, way) for way in WAYS}
    for way in WAYS:
        if moved[way] == step:
            return way.label()
    for way in WAYS:
        if abs(moved[way] - step) <= UNIT:
            return way.label() + " within a thousandth of a unit"
    once = [a for a in activity if a.activity_id not in twice]
    if twice and _moved(once, cancelled, security, lo, hi, WAYS[0]) == step:
        return "agree with rows alike but for their id counted once"
    if not was or not now:
        return "disagree, the security came or went entirely"
    ratio = max(abs(now), abs(was)) / min(abs(now), abs(was))
    if ratio >= 2 and ratio == ratio.to_integral_value() and moved[WAYS[0]] == 0:
        return "disagree, units changed by a whole multiple with no activity"
    off = abs(moved[WAYS[0]] - step) / max(abs(was), abs(now), abs(moved[WAYS[0]]))
    return "disagree, " + _bucket(off, PERCENTS, "%", scale=100)


def _cash(
    activity: Sequence[Activity],
    cancelled: set[str],
    cash_like: frozenset[str],
    lo: date,
    hi: date,
    before: Report,
    after: Report,
) -> str:
    """How the step in cash compares with the money activity moved, a sweep's trades left out
    as cash to cash: the amount as sent, then with its fees added, then with them taken off."""
    was, now = _money(before), _money(after)
    if was is None or now is None:
        return "not compared, a cash holding has no value"
    step = now - was
    for fees in (0, 1, -1):
        for way in WAYS:
            if way.sells_negative:
                continue
            shift = timedelta(days=way.shift)
            moved = Decimal(0)
            for a in activity:
                if not lo < a.day + shift <= hi or a.amount is None:
                    continue
                if a.security_id in cash_like:
                    continue
                if way.cancels_dropped and a.activity_id in cancelled:
                    continue
                moved -= a.amount + fees * (a.fees or Decimal(0))
            if abs(moved - step) <= CENT:
                return way.label() + FEES[fees]
    return "disagree"


FEES = {0: "", 1: " (fees added to the amount)", -1: " (fees taken from the amount)"}
"""How a step in cash agreed with the money activity moved, beside its reading (`_Way`)."""


def _money(report: Report) -> Decimal | None:
    total = Decimal(0)
    for p in report.positions:
        if p.cash:
            if p.value is None:
                return None
            total += p.value
    return total


def _kind(a: Activity, cash_like: frozenset[str]) -> str:
    """A row's type and subtype, and whether it names a cash security, as a fixed label."""
    on = (
        ""
        if a.security_id is None
        else " on cash"
        if a.security_id in cash_like
        else " on a security"
    )
    return f"{_word(a.type)}/{_word(a.subtype)}{on}"


def _readings(
    within: Sequence[Activity], cash_like: frozenset[str], before: Report, after: Report
) -> set[str]:
    """Each other reading under which a step's cash agrees with its rows, as sent and on their
    own days: a cash security's rows counted by their amount, as a sweep's are not; their units
    counted as money, either way; or one kind of row left out. Asked only of a step whose cash
    disagrees under every reading `_cash` tries."""
    was, now = _money(before), _money(after)
    if was is None or now is None:
        return set()
    step = now - was
    found: set[str] = set()

    def moved(row_of: Callable[[Activity], Decimal | None]) -> Decimal | None:
        total = Decimal(0)
        for a in within:
            counted = row_of(a)
            if counted is not None:
                total += counted
        return total

    def plain(a: Activity) -> Decimal | None:
        if a.amount is None or a.security_id in cash_like:
            return None
        return -a.amount

    tried: dict[str, Callable[[Activity], Decimal | None]] = {
        "with cash securities' rows counted by amount": lambda a: (
            None if a.amount is None else -a.amount
        ),
        "with cash securities' units counted as money": lambda a: (
            a.quantity if a.security_id in cash_like and a.quantity is not None else plain(a)
        ),
        "with cash securities' units counted as money, sign turned": lambda a: (
            -a.quantity if a.security_id in cash_like and a.quantity is not None else plain(a)
        ),
    }
    for kind in sorted({_kind(a, cash_like) for a in within}):
        tried[f"without {kind}"] = _without(kind, cash_like, plain)
    for label, row_of in tried.items():
        total = moved(row_of)
        if total is not None and abs(total - step) <= CENT:
            found.add(label)
    if found:
        return found
    return {"none of these"}


def _missing(
    within: Sequence[Activity], cash_like: frozenset[str], before: Report, after: Report
) -> set[str]:
    """What a step's cash misses its rows by, as `_cash` reads them on their own days."""
    was, now = _money(before), _money(after)
    if was is None or now is None:
        return set()
    moved = sum(
        (-a.amount for a in within if a.amount is not None and a.security_id not in cash_like),
        Decimal(0),
    )
    return _miss(within, cash_like, now - was - moved)


def _beside(
    activity: Sequence[Activity],
    within: Sequence[Activity],
    cash_like: frozenset[str],
    lo: date,
    hi: date,
    before: Report,
    after: Report,
) -> set[str]:
    """What else a step's cash miss is like, where no reading explains it: the step's sells
    together, with or without their fees; its size against them; one row's amount from up to
    five days either side of the step; the change in one position's worth across it; whether
    either report holds more than one cash position; and whether the units its sells gave up
    left as the reports say."""
    was, now = _money(before), _money(after)
    if was is None or now is None:
        return set()
    moved = sum(
        (-a.amount for a in within if a.amount is not None and a.security_id not in cash_like),
        Decimal(0),
    )
    miss = now - was - moved
    found: set[str] = set()
    sells = [a for a in within if a.type == "sell" and a.amount is not None]
    brought = sum((-(a.amount or Decimal(0)) for a in sells), Decimal(0))
    fees = sum((a.fees or Decimal(0) for a in sells), Decimal(0))
    if sells and brought:
        if abs(miss) == abs(brought):
            found.add("missing the step's sells together")
        if fees and abs(miss) in {abs(brought - fees), abs(brought + fees)}:
            found.add("missing the step's sells together, their fees aside")
        found.add(f"missing, against the step's sells, {_against(abs(miss), abs(brought))}")
    near = [
        a
        for a in activity
        if a not in within
        and lo - timedelta(days=5) < a.day <= hi + timedelta(days=5)
        and a.amount
        and abs(a.amount) == abs(miss)
    ]
    for a in near:
        found.add(f"missing one row's amount from beside the step: {_kind(a, cash_like)}")
    then = {p.security_id: p for p in before.positions}
    for p in after.positions:
        earlier = then.get(p.security_id)
        if p.value is None or earlier is None or earlier.value is None:
            continue
        if p.value != earlier.value and abs(p.value - earlier.value) == abs(miss):
            kind = "cash" if p.cash else "a security"
            found.add(f"missing the change in one position's worth: {kind}")
    if max(sum(1 for p in r.positions if p.cash) for r in (before, after)) > 1:
        found.add("a report holds more than one cash position")
    for a in sells:
        if a.security_id is None or a.quantity is None:
            continue
        left = _units(before).get(a.security_id, Decimal(0)) - _units(after).get(
            a.security_id, Decimal(0)
        )
        given = sum(
            (abs(o.quantity or Decimal(0)) for o in sells if o.security_id == a.security_id),
            Decimal(0),
        )
        found.add(
            "its sells' units left as the reports say"
            if left == given
            else "its sells' units did not leave as the reports say"
        )
    return found


def _by_position(
    within: Sequence[Activity],
    cash_like: frozenset[str],
    before: Report,
    after: Report,
    ordinals: Mapping[str, int],
) -> set[str]:
    """Where a step's cash holds more than one position, which of them its miss is about: does
    cash agree with one position alone taken as the account's cash, or with one left out; is
    the miss one position's whole worth in either report; do the step's rows on a cash
    security name one of its cash positions; and did the number of cash positions change."""

    def worth(report: Report) -> dict[str, Decimal]:
        found: dict[str, Decimal] = defaultdict(Decimal)
        for p in report.positions:
            if p.cash and p.value is not None:
                found[p.security_id] += p.value
        return found

    was, now = worth(before), worth(after)
    if not was and not now:
        return set()
    moved = sum(
        (-a.amount for a in within if a.amount is not None and a.security_id not in cash_like),
        Decimal(0),
    )
    miss = sum(now.values(), Decimal(0)) - sum(was.values(), Decimal(0)) - moved
    found: set[str] = set()
    held = sorted(set(was) | set(now), key=lambda s: ordinals.get(s, 0))
    for security in held:
        name = f"cash position {_count(ordinals.get(security, 0))}"
        alone = now.get(security, Decimal(0)) - was.get(security, Decimal(0))
        if abs(alone - moved) <= CENT:
            found.add(f"agrees with {name} alone as the cash")
        rest = sum((v for k, v in now.items() if k != security), Decimal(0)) - sum(
            (v for k, v in was.items() if k != security), Decimal(0)
        )
        if len(held) > 1 and abs(rest - moved) <= CENT:
            found.add(f"agrees with {name} left out")
        if len(held) > 1 and abs(abs(rest) - abs(miss)) <= CENT:
            found.add(f"missing the change in all cash but {name}")
        if any(
            abs(abs(v) - abs(miss)) <= CENT for v in (was.get(security), now.get(security)) if v
        ):
            found.add(f"missing {name}'s whole worth")
    on_cash = {a.security_id for a in within if a.security_id in cash_like}
    if on_cash:
        named = on_cash & set(held)
        found.add(
            "its rows on a cash security name one of its cash positions"
            if named
            else "its rows on a cash security name none of its cash positions"
        )
    if len(was) != len(now):
        found.add("the number of cash positions changed across it")
    return found


SUBSET = 3
"""The most rows a subset explaining a miss may hold, so the search never fits noise."""

SEARCHED = 40
"""The most rows of a step searched for such a subset."""

TAKEN = {1: "as sent", -1: "sign turned", 2: "twice, as a sign read wrongly", -2: "twice, turned"}
"""How a row may be taken in a subset: once either way, or twice, as a row whose sign was read
the wrong way moves a total by twice its amount."""


def _subsets(
    within: Sequence[Activity],
    cash_like: frozenset[str],
    before: Report,
    after: Report,
    lo: date,
    hi: date,
    ordinals: Mapping[str, int],
) -> set[str]:
    """Whether a miss is the sum of a few of the step's rows' amounts, each taken once either
    way or twice, as a row with its sign read wrongly would be: the smallest such subset's kinds
    of row, and whether it is the only one of its size, as several prove nothing; with rows on
    cash securities and without, and with the step's fees on top or taken off. Up to `SUBSET`
    rows of at most `SEARCHED`, so the search never fits noise."""
    was, now = _money(before), _money(after)
    if was is None or now is None:
        return set()
    moved = sum(
        (-a.amount for a in within if a.amount is not None and a.security_id not in cash_like),
        Decimal(0),
    )
    miss = now - was - moved
    fees = sum((a.fees or Decimal(0) for a in within), Decimal(0))
    found: set[str] = set()
    for cash, rows in (
        ("with rows on cash securities", [a for a in within if a.amount]),
        (
            "without rows on cash securities",
            [a for a in within if a.amount and a.security_id not in cash_like],
        ),
    ):
        if len(rows) > SEARCHED:
            found.add(f"too many rows to search {cash}")
            continue
        for aside, target in (
            ("", miss),
            (", fees added", miss + fees),
            (", fees taken off", miss - fees),
        ):
            if aside and not fees:
                continue
            fit = _fit(rows, target, cash_like)
            if fit is None:
                continue
            size, kinds, alone, members = fit
            said = "; ".join(sorted(kinds))
            only = "the only one of its size" if alone else "one of several of its size"
            if alone:
                found |= _where(members, before, after, cash_like, lo, hi, ordinals)
            found.add(
                f"a subset of the step's rows, {_count(size)} in it, {cash}{aside}, {only}: {said}"
            )
    if not found:
        found.add("no subset of the step's rows explains it")
    return found


def _where(
    members: Sequence[Activity],
    before: Report,
    after: Report,
    cash_like: frozenset[str],
    lo: date,
    hi: date,
    ordinals: Mapping[str, int],
) -> set[str]:
    """Of the rows the only subset that fits holds: how many are dated the step's first day
    or its last, where the morning rule may place them on the other side; over how many days
    they fall; and, for each that names a security, whether it is one of the reports' cash
    positions, a cash security, or held as a security, by its ordinal."""
    first = lo + timedelta(days=1)
    on_first = sum(1 for a in members if a.day == first)
    on_last = sum(1 for a in members if a.day == hi)
    days = len({a.day for a in members})
    found = {
        f"in the only subset, rows dated the step's first day: {_count(on_first)}",
        f"in the only subset, rows dated its last day: {_count(on_last)}",
        f"in the only subset, days its rows fall on: {_count(days)}",
    }
    positions = {p.security_id for r in (before, after) for p in r.positions if p.cash}
    for a in members:
        if a.security_id is None:
            continue
        where = (
            "a cash position"
            if a.security_id in positions
            else "a cash security"
            if a.security_id in cash_like
            else "held as a security"
        )
        number = _count(ordinals.get(a.security_id, 0))
        kind = f"{_word(a.type)}/{_word(a.subtype)}"
        found.add(f"in the only subset, {kind} names security {number}, {where}")
    return found


def _fit(
    rows: Sequence[Activity], target: Decimal, cash_like: frozenset[str]
) -> tuple[int, list[str], bool, list[Activity]] | None:
    """The smallest subset of `rows` whose amounts, each taken as `TAKEN` says, make `target`
    to the cent: its size, its rows' kinds and how each was taken, and whether no other of its
    size fits too."""
    for size in range(1, SUBSET + 1):
        fits: list[tuple[tuple[int, int], ...]] = []
        for chosen in combinations(range(len(rows)), size):
            for ways in product(TAKEN, repeat=size):
                total = sum(
                    (
                        -(rows[i].amount or Decimal(0)) * w
                        for i, w in zip(chosen, ways, strict=True)
                    ),
                    Decimal(0),
                )
                if abs(total - target) <= CENT:
                    fits.append(tuple(zip(chosen, ways, strict=True)))
                    if len(fits) > 1:
                        break
            if len(fits) > 1:
                break
        if fits:
            kinds = [f"{_kind(rows[i], cash_like)} {TAKEN[w]}" for i, w in fits[0]]
            return size, kinds, len(fits) == 1, [rows[i] for i, _ in fits[0]]
    return None


QUARTERS = (
    (Decimal("0.25"), "under a quarter"),
    (Decimal("0.5"), "a quarter to a half"),
    (Decimal(1), "a half to all"),
)


def _against(miss: Decimal, sells: Decimal) -> str:
    """How big a miss is beside what the step's sells brought, in words alone."""
    if miss == sells:
        return "all"
    if miss > sells:
        return "more than all"
    share = miss / sells
    return next(label for cut, label in QUARTERS if share < cut)


MONEY = (1, 10, 100, 1000)
"""Where what a step's cash misses by is cut into buckets of whole units of money."""


def _miss(within: Sequence[Activity], cash_like: frozenset[str], miss: Decimal) -> set[str]:
    """What a step's cash misses by, where no reading explains it, told by what it is like and
    never by its size: whether it is one row's amount, either way, which kind of row that is,
    one row's fees or all the step's fees; whether it has the sign of the step's sells; and
    which bucket its size falls in."""
    found = {f"missing by {_bucket(abs(miss), MONEY, '')} in money"}
    for a in within:
        if a.amount is not None and a.amount and abs(a.amount) == abs(miss):
            turned = "" if -a.amount == miss else ", sign turned"
            found.add(f"missing one row's amount{turned}: {_kind(a, cash_like)}")
        if a.fees and abs(a.fees) == abs(miss):
            found.add(f"missing one row's fees: {_kind(a, cash_like)}")
    fees = sum((a.fees or Decimal(0) for a in within), Decimal(0))
    if fees and abs(fees) == abs(miss):
        found.add("missing the step's fees together")
    sells = [a.amount for a in within if a.type == "sell" and a.amount]
    if sells:
        alike = all((-amount > 0) == (miss > 0) for amount in sells)
        found.add("missing with the sign of its sells" if alike else "missing against its sells")
    return found


def _without(
    kind: str, cash_like: frozenset[str], plain: Callable[[Activity], Decimal | None]
) -> Callable[[Activity], Decimal | None]:
    """Money as `_cash` reads it, with one kind of row (`_kind`) left out."""

    def row_of(a: Activity) -> Decimal | None:
        return None if _kind(a, cash_like) == kind else plain(a)

    return row_of


ODD: dict[str, Callable[[Activity], bool]] = {
    "cash/withdrawal naming a security with no amount": lambda a: (
        a.type == "cash"
        and a.subtype == "withdrawal"
        and a.security_id is not None
        and not a.amount
        and bool(a.quantity)
    ),
    "cash/withdrawal naming a security with an amount and no units": lambda a: (
        a.type == "cash"
        and a.subtype == "withdrawal"
        and a.security_id is not None
        and bool(a.amount)
        and not a.quantity
    ),
    "a dividend with units below zero": lambda a: (
        "dividend" in (a.subtype or "") and a.quantity is not None and a.quantity < 0
    ),
    "a sell at no price": lambda a: a.type == "sell" and not a.price,
    "transfer/transfer": lambda a: a.type == "transfer" and a.subtype == "transfer",
    "transfer/split": lambda a: a.type == "transfer" and a.subtype == "split",
}
"""Shapes booking cannot read at sight, each told by what sits around it."""


def _odd(
    accounts: Iterable[_Account], known: dict[str, Security], cash_like: frozenset[str]
) -> list[str]:
    """What sits around each row of a shape booking cannot read at sight (`ODD`): the type of
    the security it names; the rows of its account on its day, by kind; whether one of them
    moves the opposite units of the same security, the same units of another, or money equal
    to its units, as a sweep's fund at one dollar would; and, where its security is not cash,
    whether the step between reports it falls in agrees with it as sent, only without it, or
    only with its units turned."""
    lines = ["Shapes booking cannot read at sight, by what sits around each row:"]
    for name, odd in ODD.items():
        seen: Counter[str] = Counter()
        rows = 0
        for account in accounts:
            for a in account.activity:
                if not odd(a):
                    continue
                rows += 1
                seen.update(_around(a, account, known, cash_like))
        if rows:
            lines.append(f"  {name}: {_count(rows)} - " + _tally(seen))
    if len(lines) == 1:
        lines.append("  none.")
    lines.append("")
    return lines


def _around(
    a: Activity, account: _Account, known: dict[str, Security], cash_like: frozenset[str]
) -> set[str]:
    security = known.get(a.security_id) if a.security_id else None
    found = {
        "a cash security"
        if a.security_id in cash_like
        else f"a security of type {_word(security.type if security else None)}"
    }
    near = [o for o in account.activity if o is not a and abs((o.day - a.day).days) <= 3]
    same_day = [o for o in near if o.day == a.day]
    for o in same_day:
        which = (
            "its security"
            if o.security_id == a.security_id
            else "another security"
            if o.security_id
            else "no security"
        )
        found.add(f"same day, another row: {_word(o.type)}/{_word(o.subtype)} on {which}")
        if _alike(o, a):
            found.add("same day, another row: alike in every field but its id")
    if a.quantity:
        if any(o.security_id == a.security_id and o.quantity == -a.quantity for o in same_day):
            found.add("same day, another row: the opposite units of its security")
        elif any(o.security_id == a.security_id and o.quantity == -a.quantity for o in near):
            found.add("within three days, another row: the opposite units of its security")
        if any(o.security_id != a.security_id and o.quantity == a.quantity for o in same_day):
            found.add("same day, another row: the same units of another security")
        if any(o.amount is not None and abs(o.amount) == abs(a.quantity) for o in same_day):
            found.add("same day, another row: money equal to its units")
    if a.amount and any(o.amount == -a.amount for o in same_day):
        found.add("same day, another row: the opposite amount")
    if a.security_id and a.security_id not in cash_like and a.quantity is not None:
        found.add(_against_step(a, account))
    return found


def _sent_twice(activity: Sequence[Activity]) -> frozenset[str]:
    """Each row alike an earlier one in every field but its id (`_alike`), the earlier by id:
    the same activity sent twice, perhaps, or two equal trades, which only a report can tell."""
    found: set[str] = set()
    seen: list[Activity] = []
    for a in sorted(activity, key=lambda a: a.activity_id):
        if any(_alike(a, o) for o in seen):
            found.add(a.activity_id)
        seen.append(a)
    return frozenset(found)


def _alike(one: Activity, other: Activity) -> bool:
    """Whether two rows say the same in every field but their id: one sent twice, perhaps."""
    return (
        one.security_id,
        one.day,
        one.type,
        one.subtype,
        one.quantity,
        one.price,
        one.amount,
        one.fees,
    ) == (
        other.security_id,
        other.day,
        other.type,
        other.subtype,
        other.quantity,
        other.price,
        other.amount,
        other.fees,
    )


def _against_step(a: Activity, account: _Account) -> str:
    """Whether the step between reports `a` falls in agrees for its security with `a` as sent,
    only without it, or only with its units turned."""
    reports = sorted(account.reports, key=lambda r: r.reported_at)
    for before, after in pairwise(reports):
        lo, hi = _day(before), _day(after)
        if not lo < a.day <= hi or not _covered(account.covered, lo, hi):
            continue
        assert a.security_id is not None  # noqa: S101 - asked only of a row on a security
        assert a.quantity is not None  # noqa: S101 - as above
        step = _units(after).get(a.security_id, Decimal(0)) - _units(before).get(
            a.security_id, Decimal(0)
        )
        moved = _moved(account.activity, set(), a.security_id, lo, hi, WAYS[0])
        if moved == step:
            return "its step agrees with it as sent"
        if moved - a.quantity == step:
            return "its step agrees only without it"
        if moved - 2 * a.quantity == step:
            return "its step agrees only with its units turned"
        return "its step disagrees either way"
    return "in no step two reports bound"
