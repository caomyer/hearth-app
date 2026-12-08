"""Whose money a screen shows (``docs/native.md``, "Whose money"), every figure worked out here
from the invented books it is asked of, never by hearth.

Avery owns a checking and a savings account, and a joint account with Blake. Each month Avery
pays rent and groceries from checking, moves money into the joint account, and the joint
account pays the utilities. Beside them, in one household of a pair alone, Blake keeps a wallet
of Blake's own, Blake and Casey a joint account Avery is not in, Casey an account of Casey's
own, each with its rows, and Blake a connection: what Avery is offered, and every narrowed
answer, must be the same either way.
"""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from hearth import auth
from hearth.accounts import claim
from hearth.native.common import Acted
from hearth.native.doorway import SCREENS, Doorway
from hearth.plaid.fake import FakeAccount, FakeInstitution, FakeTransaction
from hearth.sharing import DEFAULT_SHARED, Facet
from tests.conftest import FakeClock, password_of
from tests.firstday import FirstDay, first_day
from tests.household import noon
from tests.work import work

D = Decimal
EVERYTHING = frozenset(Facet)
TODAY = date(2026, 10, 20)

HEAD = """\
option "operating_currency" "USD"
2026-01-01 open Assets:Avery:Zq:Checking USD
2026-01-01 open Assets:Avery:Zq:Savings USD
2026-01-01 open Assets:Joint:Zq:House USD
2026-01-01 open Income:Zq:Salary
2026-01-01 open Expenses:Zq:Home
2026-01-01 open Expenses:Zq:Food:Groceries
2026-01-01 open Expenses:Zq:Utilities
2026-01-01 open Equity:Zq:Opening
2026-01-01 * "Zq Opening" "Checking"
  Assets:Avery:Zq:Checking  20000.00 USD
  Equity:Zq:Opening
2026-01-01 * "Zq Opening" "House"
  Assets:Joint:Zq:House  3000.00 USD
  Equity:Zq:Opening
"""

MONTH = """\
2026-{m:02d}-01 * "Zq Landlord" ""
  Assets:Avery:Zq:Checking  -1000.00 USD
  Expenses:Zq:Home
2026-{m:02d}-05 * "Zq Grocer" ""
  Assets:Avery:Zq:Checking  -{groceries} USD
  Expenses:Zq:Food:Groceries
2026-{m:02d}-07 * "Zq Into the house" ""
  Assets:Avery:Zq:Checking  -400.00 USD
  Assets:Joint:Zq:House  400.00 USD
2026-{m:02d}-09 * "Zq Sweep" ""
  Assets:Avery:Zq:Checking  -250.00 USD
  Assets:Avery:Zq:Savings  250.00 USD
2026-{m:02d}-11 * "Zq Waterworks" ""
  Assets:Joint:Zq:House  -{water} USD
  Expenses:Zq:Utilities
2026-{m:02d}-15 * "Zq Payroll" ""
  Assets:Avery:Zq:Checking  3000.00 USD
  Income:Zq:Salary
"""

PRIVATE = """\
2026-01-01 open Assets:Blake:Zq:Wallet USD
2026-01-01 open Assets:BlakeCasey:Zq:Boat USD
2026-01-01 open Assets:Casey:Zq:Purse USD
2026-01-01 open Expenses:Zq:Falconry
2026-01-01 * "Zq Opening" "Wallet"
  Assets:Blake:Zq:Wallet  5000.00 USD
  Equity:Zq:Opening
2026-01-01 * "Zq Opening" "Boat"
  Assets:BlakeCasey:Zq:Boat  7000.00 USD
  Equity:Zq:Opening
2026-01-01 * "Zq Opening" "Purse"
  Assets:Casey:Zq:Purse  900.00 USD
  Equity:Zq:Opening
"""

PRIVATE_MONTH = """\
2026-{m:02d}-12 * "Zq Mews" ""
  Assets:Blake:Zq:Wallet  -{falconry} USD
  Expenses:Zq:Falconry
2026-{m:02d}-13 * "Zq Marina" ""
  Assets:BlakeCasey:Zq:Boat  -{falconry} USD
  Expenses:Zq:Falconry
2026-{m:02d}-14 * "Zq Purse moves" ""
  Assets:Casey:Zq:Purse  -10.00 USD
  Assets:Blake:Zq:Wallet  10.00 USD
"""

MONTHS = range(1, 11)


def books_text(*, private: bool, rows: int = 1) -> str:
    text = HEAD + (PRIVATE if private else "")
    for m in MONTHS:
        text += MONTH.format(m=m, groceries=D("90.25") + m, water=D("60.10") + m)
        if private:
            for n in range(rows):
                text += PRIVATE_MONTH.format(m=m, falconry=D("73.19") + m + n)
    return text


OWNERS = {
    "Assets:Avery:Zq:Checking": ("avery",),
    "Assets:Avery:Zq:Savings": ("avery",),
    "Assets:Joint:Zq:House": ("avery", "blake"),
}
PRIVATE_OWNERS = {
    "Assets:Blake:Zq:Wallet": ("blake",),
    "Assets:BlakeCasey:Zq:Boat": ("blake", "casey"),
    "Assets:Casey:Zq:Purse": ("casey",),
}


def household(
    tmp_path: Path, *, private: bool, key: bytes | None = None, rows: int = 1
) -> FirstDay:
    """Avery's household, with Blake's and Casey's private accounts and rows where `private`,
    and its key `key` where given, so a pair tells each member the same tokens."""
    clock = FakeClock(noon(TODAY))
    ledger = tmp_path / "ledger" / "main.beancount"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(books_text(private=private, rows=rows))
    fresh = first_day(tmp_path, clock, inherits=ledger)
    conn = fresh.connect()
    try:
        casey, _ = auth.create_member(
            conn,
            actor=None,
            username="casey",
            display_name="Casey",
            is_admin=False,
            password=password_of("casey"),
            now=clock(),
        )
        fresh.member_ids["casey"] = casey.id
        if key is not None:
            conn.execute("UPDATE household_key SET key = ?", (key,))
            conn.commit()
        owned = {**OWNERS, **(PRIVATE_OWNERS if private else {})}
        for name, owners in owned.items():
            claim(
                conn,
                ledger_account=name,
                name=name.rsplit(":", 1)[1],
                owners=[fresh.member_ids[o] for o in owners],
                now=clock(),
            )
    finally:
        conn.close()
    if private:
        fresh.link("blake", "ins_willowmere")
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
    return fresh


def key_of(fresh: FirstDay) -> bytes:
    conn = fresh.connect()
    try:
        (found,) = conn.execute("SELECT key FROM household_key").fetchone()
        assert isinstance(found, bytes)
        return found
    finally:
        conn.close()


def choose(fresh: FirstDay, username: str, shared: frozenset[Facet]) -> None:
    conn = fresh.connect()
    try:
        for facet in Facet:
            conn.execute(
                "INSERT INTO sharing_preferences (member_id, facet, shared, updated_at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (member_id, facet)"
                " DO UPDATE SET shared = excluded.shared",
                (fresh.member_ids[username], facet.value, facet in shared, "2026-01-01"),
            )
        conn.commit()
    finally:
        conn.close()


def door(fresh: FirstDay, viewer: str = "avery") -> Doorway:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer)


def ask(fresh: FirstDay, screen: str, viewer: str = "avery", /, **given: object) -> dict[str, Any]:
    found: dict[str, Any] = door(fresh, viewer).answer(screen, given)
    return found


def choices(fresh: FirstDay, viewer: str = "avery") -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = ask(fresh, "overview", viewer)["whose"]["choices"]
    return found


def token(fresh: FirstDay, kind: str, viewer: str = "avery") -> str:
    found: str = next(c["key"] for c in choices(fresh, viewer) if c["kind"] == kind)
    return found


def bare(answer: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in answer.items() if k != "computed_at"}


NARROWING = tuple(name for name, screen in SCREENS.items() if screen.narrows)

ASKED: list[tuple[str, dict[str, object]]] = [
    *((screen, {}) for screen in NARROWING),
    ("transactions", {"from": "2026-01-01", "limit": 200}),
    ("transactions", {"within": "statements", "from": "2026-01-01", "limit": 200}),
    ("transactions", {"within": "across", "from": "2026-01-01", "limit": 200}),
    ("transactions", {"show": "transfers", "from": "2026-01-01", "limit": 200}),
    ("statement_summary", {"from": "2026-01-01", "to": "2026-09-30", "valuation": "cost"}),
    ("income_statement", {"from": "2026-07-01", "to": "2026-09-30", "columns": "month"}),
    ("balance_sheet", {"from": "2026-07-01", "to": "2026-09-30"}),
    ("spending", {"month": "2026-09"}),
    ("categories", {"month": "2026-09"}),
]


@dataclass(frozen=True)
class Pair:
    plain: FirstDay
    private: FirstDay

    def choose(self, username: str, shared: frozenset[Facet]) -> None:
        choose(self.plain, username, shared)
        choose(self.private, username, shared)


@pytest.fixture
def pair(tmp_path: Path) -> Pair:
    plain = household(tmp_path / "plain", private=False)
    return Pair(plain, household(tmp_path / "private", private=True, key=key_of(plain)))


def test_a_viewer_is_offered_everything_their_own_and_each_joint_set(tmp_path: Path) -> None:
    fresh = household(tmp_path, private=True)

    offered = choices(fresh)

    assert [(c["label"], c["kind"]) for c in offered] == [
        ("Everything I can see", "all"),
        ("Mine", "yours"),
        ("Joint", "joint"),
    ]
    assert len({c["key"] for c in offered}) == len(offered)
    # Asked plainly, a screen is everything, and says so.
    assert ask(fresh, "overview")["whose"]["chosen"] == offered[0]["key"]
    # Casey is offered Casey's own part and the joint set with Blake, never Avery's.
    assert [(c["label"], c["kind"]) for c in choices(fresh, "casey")] == [
        ("Everything I can see", "all"),
        ("Mine", "yours"),
        ("Joint", "joint"),
    ]


def test_a_part_shared_in_full_is_a_choice_and_one_shared_less_is_not(tmp_path: Path) -> None:
    fresh = household(tmp_path, private=True)
    for facet in Facet:
        choose(fresh, "blake", EVERYTHING - {facet})
        assert [c["label"] for c in choices(fresh)] == ["Everything I can see", "Mine", "Joint"]
    choose(fresh, "blake", EVERYTHING)
    assert [c["label"] for c in choices(fresh)] == [
        "Everything I can see",
        "Mine",
        "Joint",
        "Blake\N{RIGHT SINGLE QUOTATION MARK}s",
    ]
    # A joint set Avery is not in is a choice once every owner of it shares everything.
    choose(fresh, "casey", EVERYTHING)
    assert [c["label"] for c in choices(fresh)][4:] == [
        "Casey\N{RIGHT SINGLE QUOTATION MARK}s",
        "Blake and Casey, joint",
    ]
    # Blake is in two joint sets, each named by its other owners, and sees Casey's own.
    assert [c["label"] for c in choices(fresh, "blake")] == [
        "Everything I can see",
        "Mine",
        "Joint with Avery",
        "Joint with Casey",
        "Casey\N{RIGHT SINGLE QUOTATION MARK}s",
    ]


def test_a_viewers_choices_and_every_narrowed_answer_are_the_same_whatever_others_keep(
    pair: Pair,
) -> None:
    """Blake and Casey share the default: whatever they own, apart and together, whatever
    their rows and Blake's connection, Avery is offered the same choices, told by the same
    tokens, and every answer under a narrowing is the same, byte for byte."""
    for shared in (frozenset(), DEFAULT_SHARED, *(EVERYTHING - {f} for f in Facet)):
        pair.choose("blake", shared)
        pair.choose("casey", shared)
        plain = choices(pair.plain)
        assert json.dumps(plain) == json.dumps(choices(pair.private))
        for choice in plain[1:]:
            for screen, given in ASKED:
                asked = {**given, "whose": choice["key"]}
                one = ask(pair.plain, screen, **asked)
                other = ask(pair.private, screen, **asked)
                assert one["state"] == "ready", (choice["label"], screen, given, one)
                told = told_alike(pair.private, other)
                assert told_alike(pair.plain, one) == told, (screen, given)
                assert "Falconry" not in told
                assert "Boat" not in told


def told_alike(fresh: FirstDay, answer: dict[str, Any]) -> str:
    """An answer as text, without the moment its books were computed at, each account's id,
    which each household makes at random, written as its name."""
    text = json.dumps(bare(answer))
    for group in ask(fresh, "accounts")["groups"]:
        for account in group["accounts"]:
            text = text.replace(account["id"], f"<{account['name']}>")
    return text


def test_a_move_between_two_choices_is_spending_in_neither(tmp_path: Path) -> None:
    """Avery moves 400.00 into the joint account each month: under Mine it is money out,
    under Joint money in, and spending in neither; spent by both adds up to spent by all."""
    fresh = household(tmp_path, private=False)
    mine, joint = token(fresh, "yours"), token(fresh, "joint")
    asked = {"month": "2026-09"}

    whole = ask(fresh, "spending", **asked)
    alone = ask(fresh, "spending", whose=mine, **asked)
    shared = ask(fresh, "spending", whose=joint, **asked)

    def spent(answer: dict[str, Any]) -> Decimal:
        return D(answer["spending"])

    assert spent(alone) == D("1000.00") + D("90.25") + 9
    assert spent(shared) == D("60.10") + 9
    assert spent(alone) + spent(shared) == spent(whole)
    # The move is a move across each, and nothing of the whole.
    period = {"from": "2026-09-01", "to": "2026-09-30", "limit": 200}
    crossing = [
        ask(fresh, "transactions", within="across", whose=w, **period) for w in (mine, joint)
    ]
    assert [D(c["sum"]) for c in crossing] == [D("-400.00"), D("400.00")]
    assert ask(fresh, "transactions", within="across", **period)["total"] == 0


def test_a_move_between_two_choices_reads_as_money_in_or_out_of_each(tmp_path: Path) -> None:
    fresh = household(tmp_path, private=False)
    days = {"from": "2026-09-07", "to": "2026-09-07"}

    whole = ask(fresh, "transactions", **days)
    alone = ask(fresh, "transactions", whose=token(fresh, "yours"), **days)
    shared = ask(fresh, "transactions", whose=token(fresh, "joint"), **days)

    assert [e["kind"] for e in whole["entries"]] == ["transfer"]
    assert D(whole["sum"]) == 0
    assert whole["counts"]["transfers"] == 1
    for answer, moved in ((alone, "-400.00"), (shared, "400.00")):
        (entry,) = answer["entries"]
        # Told as a move to an account the answer does not read, by the amount it moved.
        assert [a["name"] for a in entry["accounts"]] == [
            "Checking" if answer is alone else "House"
        ]
        assert D(answer["sum"]) == D(moved)
        assert [s["elsewhere"] for s in entry["sides"]] == [False, True]
    assert "House" not in json.dumps(alone)
    assert "Checking" not in json.dumps(shared)


def test_the_choices_add_up_to_everything_read_in_full(tmp_path: Path) -> None:
    fresh = household(tmp_path, private=True)
    choose(fresh, "blake", EVERYTHING)
    offered = choices(fresh)
    narrowed = [c["key"] for c in offered[1:]]

    def figure(screen: str, path: tuple[str, ...], **given: object) -> list[Decimal]:
        found = []
        for whose in [None, *narrowed]:
            answer = ask(fresh, screen, **given, **({"whose": whose} if whose else {}))
            for step in path:
                answer = answer[step]
            found.append(D(str(answer)))
        return found

    for screen, path, given in [
        ("balance_sheet", ("net_worth", "end", "value"), {}),
        ("statement_summary", ("net_worth", "now"), {"from": "2026-07-01", "to": "2026-09-30"}),
        ("spending", ("spending",), {"month": "2026-09"}),
        ("spending", ("income",), {"month": "2026-09"}),
        ("accounts", ("total", "value"), {}),
    ]:
        whole, *parts = figure(screen, path, **given)
        assert sum(parts, D(0)) == whole, (screen, whole, parts)


@pytest.mark.parametrize(
    "forged",
    ["AAAAAAAAAAAAAAAA", "not a token", 7, None, ""],
)
def test_a_forged_token_is_missing_on_every_screen(tmp_path: Path, forged: object) -> None:
    fresh = household(tmp_path, private=False)
    for screen in NARROWING:
        assert door(fresh).answer(screen, {"whose": forged}) == {"state": "missing"}


def test_another_members_token_is_missing_and_so_is_a_stale_one(tmp_path: Path) -> None:
    fresh = household(tmp_path, private=True)
    choose(fresh, "blake", EVERYTHING)
    choose(fresh, "avery", EVERYTHING)
    blakes = {c["kind"]: c["key"] for c in choices(fresh, "blake")}
    theirs = token(fresh, "member")
    # Blake's token for the joint set names it for Blake alone.
    for screen in NARROWING:
        assert ask(fresh, screen, whose=blakes["joint"]) == {"state": "missing"}
        assert ask(fresh, screen, "blake", whose=blakes["joint"])["state"] == "ready"
    assert ask(fresh, "overview", whose=theirs)["state"] == "ready"
    # Blake stops sharing everything: the token Avery holds for Blake's part names nothing.
    choose(fresh, "blake", DEFAULT_SHARED)
    for screen in NARROWING:
        assert ask(fresh, screen, whose=theirs) == {"state": "missing"}


def test_a_screen_that_takes_no_choice_is_missing_with_one(tmp_path: Path) -> None:
    fresh = household(tmp_path, private=False)
    every = token(fresh, "all")
    for screen in sorted(set(SCREENS) - set(NARROWING)):
        assert door(fresh).answer(screen, {"whose": every}) == {"state": "missing"}, screen


def test_an_account_outside_the_choice_is_missing_under_it(tmp_path: Path) -> None:
    fresh = household(tmp_path, private=False)
    ids = {a["name"]: a["id"] for g in ask(fresh, "accounts")["groups"] for a in g["accounts"]}
    joint = token(fresh, "joint")
    assert ask(fresh, "transactions", account=ids["House"], whose=joint)["state"] == "ready"
    assert ask(fresh, "transactions", account=ids["Checking"], whose=joint) == {"state": "missing"}
    assert ask(fresh, "review", account=ids["Checking"], whose=joint)["state"] == "ready"


def test_under_joint_home_tells_no_figure_of_the_viewers_own_month(tmp_path: Path) -> None:
    fresh = household(tmp_path, private=False)
    under = {c["kind"]: ask(fresh, "overview", whose=c["key"])["review"] for c in choices(fresh)}

    assert under["all"]["own_month"] is True
    assert under["all"]["own_month_said"] is None
    assert under["yours"]["own_month"] is True
    joint = under["joint"]
    assert joint["own_month"] is False
    assert joint["own_month_said"]
    for key in ("spending", "unplaced_spending", "unplaced_income", "not_spending", "tax"):
        assert joint[key] is None, key


def test_every_lead_of_a_narrowed_answer_asks_the_same_narrowing(tmp_path: Path) -> None:
    fresh = household(tmp_path, private=False)
    for choice in choices(fresh)[1:]:
        for screen, given in ASKED:
            answer = ask(fresh, screen, **given, whose=choice["key"])
            for asked in answer.get("asks", []):
                assert asked.get("whose") == choice["key"], (screen, asked)
            text = json.dumps(answer)
            sheets = text.count('"sheet": {')
            assert text.count(f'"whose": "{choice["key"]}"') >= sheets + len(answer.get("asks", []))


def test_a_narrowed_journal_reads_no_more_of_the_books_than_its_own_part(
    tmp_path: Path,
) -> None:
    """Under Mine, the journal costs what Avery's own rows do: ten times as many of anyone
    else's rows add next to nothing to it. And no narrowed answer costs much more than the
    whole one."""
    few = household(tmp_path / "few", private=True, rows=1)
    many = household(tmp_path / "many", private=True, rows=10)
    asked = {"from": "2026-01-01", "limit": 200}

    def cost(fresh: FirstDay, **given: object) -> int:
        found, ran = work(lambda: door(fresh).answer("transactions", {**asked, **given}))
        assert found["state"] == "ready"
        return ran

    small, large = cost(few, whose=token(few, "yours")), cost(many, whose=token(many, "yours"))
    assert large < small * 1.2, (small, large)
    for screen, given in ASKED:
        whole = work(partial(door(few).answer, screen, given))[1]
        for choice in choices(few)[1:]:
            narrowed, ran = work(
                partial(door(few).answer, screen, {**given, "whose": choice["key"]})
            )
            assert narrowed["state"] == "ready"
            assert ran < whole * 2.5, (screen, given, choice["label"], whole, ran)


GROCERIES = "FOOD_AND_DRINK_GROCERIES"
OWN_WAY = "Expenses:DiningOut"
JOINT_WAY = "Expenses:Dining-Out"
"""Two categories whose names read alike, so their rows share one review group, "Dining out"
(``proposals.group_of``)."""

TWO_PARTS = FakeInstitution(
    "ins_zq_two_parts",
    "Zq Two Parts Bank",
    (
        FakeAccount(
            "own",
            "ZQ OWN",
            "0101",
            "depository",
            "checking",
            D("2000.00"),
            transactions=tuple(
                FakeTransaction("Zq Kiosk", D(f"1{n}.00"), date(2026, 10, n), GROCERIES)
                for n in (2, 3)
            ),
        ),
        FakeAccount(
            "joint",
            "ZQ JOINT",
            "0303",
            "depository",
            "checking",
            D("900.00"),
            transactions=tuple(
                FakeTransaction("Zq Kiosk", D(f"2{n}.00"), date(2026, 10, n), GROCERIES)
                for n in (2, 3)
            ),
        ),
    ),
)
"""One bank: Avery's own checking and a checking Avery holds with Blake, the kiosk's rows on
both."""

LATER = (("own", "15.00", 15), ("own", "16.00", 16), ("joint", "24.00", 14))
"""The kiosk's rows that arrive after Avery decided: two on the own checking, one joint."""


def recomputed(fresh: FirstDay) -> None:
    fresh.clock.advance(timedelta(seconds=1))
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def act(fresh: FirstDay, action: str, **given: object) -> Any:
    # On the household's own clock, so a ruling is made when the rows say it was.
    done = Doorway(fresh.settings, fresh.bookkeeper, "avery", clock=fresh.clock).act(action, given)
    return done.value if isinstance(done, Acted) else done.wire()


def two_parts(tmp_path: Path) -> FirstDay:
    """Avery claims the own checking alone and the other with Blake, books the kiosk's rows
    on the own checking to `OWN_WAY` and those on the joint one to `JOINT_WAY`, and then more
    of the kiosk's rows arrive. What is learned is learned per exact owners (``may_learn``),
    so each new row suggests what was decided on its own part's accounts: one review group,
    "Dining out", holding two suggestions (``docs/review.md``, "Suggestions, and why")."""
    fresh = first_day(tmp_path, FakeClock(noon(TODAY)), institutions=(TWO_PARTS,))
    fresh.link("avery", TWO_PARTS.id)
    recomputed(fresh)
    given = []
    for found in ask(fresh, "whose")["accounts"]:
        label = "Just Avery" if found["mask"] == "0101" else "Joint with Blake"
        (key,) = [c["key"] for c in found["choices"] if c["label"] == label]
        given.append({"id": found["id"], "owners": key, "name": ""})
    act(fresh, "claim_accounts", accounts=given)
    recomputed(fresh)
    first = [r for r in ask(fresh, "review")["rows"] if r["payee"] == "Zq Kiosk"]
    assert len(first) == 4, first
    for row in first:
        way = OWN_WAY if row["amount"] in ("-12.00", "-13.00") else JOINT_WAY
        booked = act(fresh, "book", row=row["id"], says=row["says"], category=way)
        assert booked["outcome"] == "booked", booked
        recomputed(fresh)
    fresh.clock.advance(timedelta(hours=1))
    (item,) = fresh.plaid.items()
    for account, amount, day in LATER:
        later = FakeTransaction("Zq Kiosk", D(amount), date(2026, 10, day), GROCERIES)
        fresh.plaid.change(item, "added", later, account)
    client = fresh.signed_in("avery")
    synced = client.post(f"/connect/items/{item}/sync", data={"csrf": fresh.csrf(client)})
    assert synced.status_code == 303
    recomputed(fresh)
    return fresh


def test_a_group_one_decision_under_a_narrowing_is_accepted_and_decides_only_its_rows(
    tmp_path: Path,
) -> None:
    """The group "Dining out" holds rows of two parts suggested two ways. Under everything it
    is no one decision and offers no accept, and an accept of all of it is refused. Under Mine
    and under Joint it is one, so the app offers an accept of the rows it shows: the accept
    succeeds, and decides exactly those rows, never one outside the part."""
    fresh = two_parts(tmp_path)
    whole = ask(fresh, "review")
    (group,) = [g for g in whole["groups"] if g["name"] == "Dining out"]
    assert group["one_decision"] is False
    suggested: dict[str, str] = {r["id"]: r["suggested"]["name"] for r in whole["rows"]}
    assert sorted(suggested[i] for i in group["rows"]) == [JOINT_WAY, OWN_WAY, OWN_WAY]
    everything = {i: suggested[i] for i in group["rows"]}
    assert act(fresh, "accept_group", group="Dining out", rows=everything)["outcome"] == (
        "not_one_decision"
    )
    offered = {c["kind"]: c["key"] for c in choices(fresh)}
    decided: set[str] = set()
    for kind, way in (("yours", OWN_WAY), ("joint", JOINT_WAY)):
        narrowed = ask(fresh, "review", whose=offered[kind])
        (part,) = [g for g in narrowed["groups"] if g["name"] == "Dining out"]
        assert part["one_decision"] is True, (kind, part)
        shown = {i: suggested[i] for i in part["rows"]}
        assert set(shown.values()) == {way}
        # The app sends the choice it was shown the group under.
        accepted = act(fresh, "accept_group", group="Dining out", rows=shown, whose=offered[kind])
        assert accepted["outcome"] == "accepted", (kind, accepted)
        assert accepted["rows"] == len(shown)
        recomputed(fresh)
        # Exactly the rows shown left the queue; nothing outside the part was decided.
        waiting = {r["id"] for r in ask(fresh, "review")["rows"]}
        assert not set(shown) & waiting
        assert set(group["rows"]) - decided - set(shown) <= waiting
        decided |= set(shown)
    assert decided == set(group["rows"])


def test_a_group_accepted_under_a_choice_decides_nothing_outside_it(tmp_path: Path) -> None:
    """Asked of everything, a group's accept is decided over the whole group, whatever rows it
    names, as it always was: rows of one part of a group of two suggestions are refused. Asked
    under a choice, a row it names outside the chosen part is left as it is and counted as
    changed, as a row no longer shown is; and a choice that is no longer the viewer's, or never
    was, is missing."""
    fresh = two_parts(tmp_path)
    whole = ask(fresh, "review")
    (group,) = [g for g in whole["groups"] if g["name"] == "Dining out"]
    suggested: dict[str, str] = {r["id"]: r["suggested"]["name"] for r in whole["rows"]}
    own = {i: suggested[i] for i in group["rows"] if suggested[i] == OWN_WAY}
    (joint,) = [i for i in group["rows"] if suggested[i] == JOINT_WAY]
    assert act(fresh, "accept_group", group="Dining out", rows=own)["outcome"] == (
        "not_one_decision"
    )
    mine = token(fresh, "yours")
    for forged in ("AAAAAAAAAAAAAAAA", "not a token"):
        asked = {"group": "Dining out", "rows": own, "whose": forged}
        assert act(fresh, "accept_group", **asked) == "missing"
    accepted = act(
        fresh, "accept_group", group="Dining out", rows={**own, joint: JOINT_WAY}, whose=mine
    )
    assert (accepted["outcome"], accepted["rows"], accepted["changed"]) == ("changed", 2, 1)
    recomputed(fresh)
    waiting = {r["id"] for r in ask(fresh, "review")["rows"]}
    assert joint in waiting
    assert not set(own) & waiting
