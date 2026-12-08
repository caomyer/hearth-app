"""What the restyled screens are told beyond what they were: holdings by class of asset, the
accounts' headline and whose accounts are withheld, an account's change, a holding's lots,
which bank set a row, saved and the usual month on the statements, each part of the
household a statement is without, and the review rows Review cannot hold.

Figures are worked out here from the invented books each test writes, never by hearth. What
leaks of one member's to another is the pair tests' to say: a household asked, then changed
only in what the viewer may not see, then asked again.
"""

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hearth.disclosure import AS_WRITTEN, UNHELD_RULED, UNHELD_SAID
from hearth.native.doorway import Doorway
from hearth.review.pile import Cause
from hearth.sharing import DEFAULT_SHARED, Facet
from tests.conftest import FakeClock, World
from tests.firstday import FirstDay
from tests.household import noon
from tests.native.test_click_through import Crawl, foots
from tests.native.test_screens import kept  # noqa: F401 - a fixture
from tests.native.test_spending import HEAD, kept_as
from tests.native.test_spending import household as months_of_spending
from tests.native.untold import untold

D = Decimal
EVERYTHING = frozenset(Facet)
NOTHING: frozenset[Facet] = frozenset()
JUNE = date(2026, 6, 20)


def told(door: Doorway, screen: str, given: Mapping[str, object] | None = None) -> Any:
    """What `door` answers, as the app reads it."""
    return door.answer(screen, given or {})


def door_of(fresh: FirstDay | World, viewer: str) -> Doorway:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer)


def bare(answer: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in untold(answer).items() if k != "computed_at"}


# Holdings by class of asset


BROKER = """\
2026-01-01 open Assets:Avery:Zq:Broker
2026-01-01 open Assets:Blake:Zq:Broker
2026-01-01 commodity ZQUS
  asset-class: "US stocks"
2026-01-01 commodity ZQBD
  asset-class: "Bonds"
2026-01-01 commodity ZQXX
2026-01-01 price ZQUS 100.00 USD
2026-01-01 price ZQBD 50.00 USD
2026-01-01 price ZQXX 20.00 USD
2026-01-02 * "Zq Opening" "Broker"
  Assets:Avery:Zq:Broker  10 ZQUS {90.00 USD}
  Assets:Avery:Zq:Broker  4 ZQBD {55.00 USD}
  Assets:Avery:Zq:Broker  3 ZQXX
  Assets:Avery:Zq:Broker  125.50 USD
  Equity:Zq:Opening
2026-03-03 * "Zq Broker" "More US stocks"
  Assets:Avery:Zq:Checking  -500.00 USD
  Assets:Avery:Zq:Broker  5 ZQUS {100.00 USD}
2026-01-02 * "Zq Opening" "Blake's broker"
  Assets:Blake:Zq:Broker  7 ZQBD {50.00 USD}
  Equity:Zq:Opening
"""
"""Avery's brokerage: stocks and bonds its ledger names the class of, one security it says
nothing of, and cash. Blake's: bonds of Blake's own."""

BROKERS = ("Assets:Avery:Zq:Broker",)


def brokers(tmp_path: Path, clock: FakeClock) -> FirstDay:
    fresh = kept_as(tmp_path, clock, HEAD + BROKER, JUNE, BROKERS)
    conn = fresh.connect()
    try:
        from hearth.accounts import claim

        claim(
            conn,
            ledger_account="Assets:Blake:Zq:Broker",
            name="Broker",
            owners=[fresh.member_ids["blake"]],
            now=clock(),
        )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure
    return fresh


def classes(answer: dict[str, Any]) -> list[tuple[str, Decimal, int]]:
    return [(c["label"], D(c["value"]), c["holdings"]) for c in answer["allocation"]["classes"]]


def test_holdings_are_told_by_the_class_the_ledger_says_or_unclassified(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Each class is what its holdings are worth at market value, largest first; a security
    the ledger names no class of is unclassified, never guessed; cash is cash; and the classes
    add up to the holdings' total."""
    fresh = brokers(tmp_path, clock)
    door = door_of(fresh, "avery")
    answer = told(door, "holdings")

    assert classes(answer) == [
        ("US stocks", D("1500.00"), 1),
        ("Bonds", D("200.00"), 1),
        ("Cash", D("125.50"), 1),
        ("Unclassified", D("60.00"), 1),
    ]
    allocation = answer["allocation"]
    assert (allocation["total"], allocation["unpriced"]) == ("1885.50", 0)
    assert D(allocation["classes"][0]["share"]) == D("1500.00") / D("1885.50")
    Crawl(door).crawl("holdings")


@pytest.mark.parametrize("shared", [NOTHING, DEFAULT_SHARED], ids=["nothing", "the default"])
def test_no_class_holds_a_holding_its_viewer_may_not_see(
    tmp_path: Path, clock: FakeClock, shared: frozenset[Facet]
) -> None:
    """Blake shares less than balances: Avery's allocation is Avery's alone; once Blake shares
    them, Blake's bonds are in it."""
    fresh = brokers(tmp_path, clock)
    share(fresh, "blake", shared)
    assert classes(told(door_of(fresh, "avery"), "holdings"))[1] == ("Bonds", D("200.00"), 1)

    share(fresh, "blake", EVERYTHING)

    assert ("Bonds", D("550.00"), 2) in classes(told(door_of(fresh, "avery"), "holdings"))


def share(fresh: FirstDay, username: str, shared: frozenset[Facet]) -> None:
    conn = fresh.connect()
    try:
        for facet in Facet:
            conn.execute(
                "INSERT INTO sharing_preferences (member_id, facet, shared, updated_at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (member_id, facet)"
                " DO UPDATE SET shared = excluded.shared",
                (fresh.member_ids[username], facet.value, facet in shared, "2026-01-01"),
            )
    finally:
        conn.close()


# A holding's lots


def test_a_holdings_lots_are_told_where_the_books_hold_them(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = brokers(tmp_path, clock)
    door = door_of(fresh, "avery")

    (us,) = told(door, "price_history", {"symbol": "ZQUS"})["lots"]
    assert (us["account"]["name"], us["known"]) == ("Broker", True)
    assert [(lot["day"], lot["units"], lot["cost"], lot["total"]) for lot in us["lots"]] == [
        ("2026-01-02", "10", "90.00", "900.00"),
        ("2026-03-03", "5", "100.00", "500.00"),
    ]
    # Held with no lot, as a brokerage reports: what each unit cost is not known.
    (xx,) = told(door, "price_history", {"symbol": "ZQXX"})["lots"]
    assert (xx["known"], xx["lots"]) == (False, [])
    # Blake's bonds are no lots of Avery's to be told.
    (bonds,) = told(door, "price_history", {"symbol": "ZQBD"})["lots"]
    assert [lot["units"] for lot in bonds["lots"]] == ["4"]


# The accounts' headline, and whose accounts are withheld


def test_the_accounts_headline_is_the_balances_listed_and_whose_are_withheld(
    world: World,
) -> None:
    door = door_of(world, "avery")
    answer = told(door, "accounts")
    listed = [a for g in answer["groups"] for a in g["accounts"]]
    values = [D(a["balance"]["value"]) for a in listed if a["balance"] and a["balance"]["value"]]

    total = answer["total"]
    assert D(total["value"]) == sum(values, D(0))
    assert (total["counted"], total["listed"]) == (len(values), len(listed))
    pages = [told(door, "account", {"id": a["id"]}) for a in listed if a["balance"]]
    changes = [p["changes"]["since_month_start"] for p in pages if p["account"]["balance"]]
    if None not in changes:
        assert D(total["since_month_start"]) == sum((D(c) for c in changes), D(0))
    # Blake and Casey share their totals but no account: named, in the household's total.
    assert [(w["name"], w["in_total"]) for w in answer["withheld"]] == [
        ("Blake", True),
        ("Casey", True),
    ]
    foots("accounts", answer)


def test_a_part_sharing_nothing_is_withheld_and_out_of_the_total(world: World) -> None:
    world.choose("casey", NOTHING)
    world.choose("blake", frozenset({Facet.ACCOUNT_BALANCES}))

    answer = told(door_of(world, "avery"), "accounts")

    assert [(w["name"], w["in_total"]) for w in answer["withheld"]] == [("Casey", False)]


def test_another_members_accounts_change_nothing_in_a_headline_they_are_not_in(
    world: World,
) -> None:
    """Casey shares nothing: whatever Casey's accounts do, Avery's accounts headline is what
    it was."""
    world.choose("casey", NOTHING)
    before = told(door_of(world, "avery"), "accounts")

    with world.ledger.open("a") as ledger:
        ledger.write(
            '\n2026-10-14 * "Payee Hidden Heron" ""\n'
            "  Assets:Zq:CaseyChecking  -654.32 USD\n  Expenses:Cartography\n"
        )
    world.recompute()

    after = told(door_of(world, "avery"), "accounts")
    assert (after["total"], after["withheld"]) == (before["total"], before["withheld"])


# An account's change


def test_an_accounts_change_is_its_balance_less_its_balance_then(world: World) -> None:
    door = door_of(world, "avery")
    page = told(door, "account", {"id": world.account_ids["avery_solo"], "from": "2026-09-01"})
    points = {p["day"]: D(p["value"]) for p in page["balances"]}
    now = D(page["account"]["balance"]["value"])

    changes = page["changes"]
    assert D(changes["since_month_start"]) == now - points["2026-09-30"]
    assert D(changes["since_from"]) == now - points["2026-08-31"]
    crawl = Crawl(door)
    crawl.crawl("account", {"id": world.account_ids["avery_solo"], "from": "2026-09-01"})
    # A period that starts on no day the page lists a balance for has no change told.
    mid = told(door, "account", {"id": world.account_ids["avery_solo"], "from": "2026-09-15"})
    assert mid["changes"]["since_from"] is None


@pytest.mark.parametrize("given", [{"from": "2026-13-01"}, {"to": "2026-10-01"}])
def test_an_account_asked_with_anything_else_is_missing(
    world: World, given: dict[str, object]
) -> None:
    asked = {"id": world.account_ids["avery_solo"], **given}
    assert told(door_of(world, "avery"), "account", asked) == {"state": "missing"}


# Which bank set a row


def test_a_banks_row_says_which_bank_set_it_to_whoever_reviews_it(
    kept: Doorway,  # noqa: F811
) -> None:
    institutions = {
        a["id"]: a["institution"] for g in told(kept, "accounts")["groups"] for a in g["accounts"]
    }
    rows = told(kept, "review")["rows"]
    assert rows
    for row in rows[:3]:
        entry = told(kept, "entry", {"id": row["id"]})["entry"]
        account = entry["postings"][0]["account"]["id"]
        assert entry["set_by"] == institutions[account]
        assert entry["set_by"]
    blake = Doorway(kept.settings, kept.bookkeeper, "blake")
    assert told(blake, "entry", {"id": rows[0]["id"]}) == {"state": "missing"}


# Saved, the usual month on the income statement, and each part a statement is without


def test_the_summary_says_saved_from_work_as_its_line_does(world: World) -> None:
    summary = told(door_of(world, "avery"), "statement_summary")
    (line,) = [line for line in summary["lines"] if line["key"] == "saved"]

    assert summary["saved"]["now"] == line["now"]


def test_the_income_statements_usual_month_is_the_spending_screens(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Each row's usual month is its own account's mean over the months the spending screen's
    usual month is of, written once, and a branch's is its accounts' added up."""
    fresh = months_of_spending(tmp_path, clock)
    door = door_of(fresh, "avery")
    given = {"from": "2026-10-01", "to": "2026-10-20"}
    income = told(door, "income_statement", given)
    spending = told(door, "spending")

    usual = [(m["from"], m["to"]) for m in income["usual"]["months"]]
    assert usual == [(c["from"], c["to"]) for c in spending["columns"] if c["usual"]]

    def node(at: dict[str, Any], name: str) -> dict[str, Any]:
        if at["name"] == name:
            return at
        return next(f for c in at["children"] if (f := node_or_none(c, name)) is not None)

    def node_or_none(at: dict[str, Any], name: str) -> dict[str, Any] | None:
        try:
            return node(at, name)
        except StopIteration:
            return None

    for category in spending["categories"]:
        row = node(income["expenses"], category["name"])
        assert row["own_usual"] == category["usual"], category["name"]
    Crawl(door).crawl("income_statement", given)


def test_a_part_a_statement_is_without_is_its_shared_total_and_leads_nowhere(
    world: World,
) -> None:
    """Avery's statements are without Blake and Casey, who share their totals: each is one
    figure, what its total changed by since the month began, which Casey's own statement of
    the same days says of Casey; over a period that does not end today it is not known."""
    given = {"from": "2026-10-01", "to": "2026-10-15"}
    avery = told(door_of(world, "avery"), "statement_summary", given)
    casey = told(door_of(world, "casey"), "statement_summary", given)

    shared = {s["name"]: s for s in avery["shared"]}
    assert set(shared) == {"Blake", "Casey"}
    assert shared["Casey"]["change"] == casey["net_worth"]["change"]
    assert shared["Casey"]["leads"]["change"] == {"why": "shared_total"}
    earlier = told(
        door_of(world, "avery"), "statement_summary", {"from": "2026-10-01", "to": "2026-10-10"}
    )
    assert all(s["change"] is None for s in earlier["shared"])
    Crawl(door_of(world, "avery")).crawl("statement_summary", given)
    # Sharing nothing, a part is in none of them.
    world.choose("casey", NOTHING)
    names = [s["name"] for s in told(door_of(world, "avery"), "statement_summary")["shared"]]
    assert names == ["Blake"]


# The rows Review cannot hold


UNHELD = """\
2026-01-01 open Assets:Avery:Zq:BrokerA
2026-01-01 open Assets:Avery:Zq:BrokerB
2026-01-02 * "Zq Opening" "Broker"
  Assets:Avery:Zq:BrokerA  10 ZQSTK {90.00 USD}
  Equity:Zq:Opening  -900.00 USD
2026-06-08 ! "Zq Grocer" ""
  review-id: "avery-nogroup-1"
  Assets:Avery:Zq:Checking  -41.25 USD
  Expenses:Zq:Food:Groceries
2026-06-10 ! "Zq Move" "In kind"
  review-id: "avery-inkind-1"
  review-group: "Transfers"
  Assets:Avery:Zq:BrokerA  -4 ZQSTK {90.00 USD}
  Assets:Avery:Zq:BrokerB  4 ZQSTK {90.00 USD}
"""
"""A row marked for review with no group, and a security moved in kind marked for review."""


BROKERS_AB = ("Assets:Avery:Zq:BrokerA", "Assets:Avery:Zq:BrokerB")
JUNE_DAYS: dict[str, object] = {"from": "2026-06-01", "to": "2026-06-20"}


def not_held(door: Doorway) -> dict[str, dict[str, Any]]:
    return {n["payee"]: n for n in told(door, "review")["not_held"]}


def test_a_row_review_cannot_hold_never_stops_the_books_and_its_owner_is_told_why(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Neither row stops a recompute (`kept_as` would fail on one that did). Each is in the
    books as written; neither is in Review's queue; Avery, whose rows they are, is told each
    by its day, words, amount, account and file, never its line, and why in words; Blake is
    told nothing of them. The row of money is a row nobody has checked, which the journal and
    the statements count alike; the move in kind, which nobody ruled on, is a row of neither."""
    fresh = kept_as(tmp_path, clock, HEAD + UNHELD, JUNE, BROKERS_AB)
    door = door_of(fresh, "avery")

    assert told(door, "review")["total"] == 0
    found = not_held(door)
    assert set(found) == {"Zq Grocer", "Zq Move"}
    grocer = found["Zq Grocer"]
    assert (grocer["file"], grocer["date"], grocer["amount"], grocer["account"]["name"]) == (
        "main.beancount",
        "2026-06-08",
        "-41.25",
        "Checking",
    )
    assert grocer["why"] == f"{UNHELD_SAID[Cause.NO_GROUP]} {AS_WRITTEN}"
    assert found["Zq Move"]["why"] == f"{UNHELD_SAID[Cause.NO_MONEY]} {AS_WRITTEN}"
    assert told(door_of(fresh, "blake"), "review")["not_held"] == []
    journal = told(door, "transactions", {**JUNE_DAYS, "show": "unreviewed"})
    assert [(e["payee"], e["review"]) for e in journal["entries"]] == [("Zq Grocer", None)]
    assert told(door, "statement_summary", JUNE_DAYS)["unreviewed"]["rows"] == 1
    Crawl(door).crawl("statement_summary", JUNE_DAYS)


# A decision on record never stops applying because Review would not ask about the row now.

MONEY_ROW = """\
2026-06-10 ! "Zq Shop" ""
  review-id: "zq-row-1"
  review-group: "Zq Shop"
  Assets:Avery:Zq:Checking  -40.00 USD
  Expenses:Zq:Home
"""

KIND_ROW = """\
2026-06-10 ! "Zq Shop" ""
  review-id: "zq-row-1"
  review-group: "Zq Shop"
  Assets:Avery:Zq:BrokerA  -4 ZQSTK {90.00 USD}
  Assets:Avery:Zq:BrokerB  4 ZQSTK {90.00 USD}
"""

THREE = """\
2026-06-10 ! "Zq Shop" ""
  review-id: "zq-row-1"
  review-group: "Zq Shop"
  Assets:Avery:Zq:Checking  -40.00 USD
  Expenses:Zq:Home  30.00 USD
  Expenses:Zq:Food:Dining  10.00 USD
"""

BOOKS = (
    HEAD
    + """\
2026-01-01 open Assets:Avery:Zq:BrokerA
2026-01-01 open Assets:Avery:Zq:BrokerB
2026-01-01 price ZQSTK 100.00 USD
2026-01-02 * "Zq Opening" "Broker"
  Assets:Avery:Zq:BrokerA  10 ZQSTK {90.00 USD}
  Equity:Zq:Opening  -900.00 USD
2026-06-03 * "Zq Landlord" ""
  Assets:Avery:Zq:Checking  -1000.00 USD
  Expenses:Zq:Home
"""
)


def book_it(fresh: FirstDay, category: str) -> None:
    door = door_of(fresh, "avery")
    (row,) = told(door, "review")["rows"]
    done = door.act("book", {"row": row["id"], "says": row["says"], "category": category})
    assert getattr(done, "rows", 0), done
    fresh.bookkeeper.recompute(wait=True)


def rewrite(fresh: FirstDay, text: str) -> None:
    assert fresh.settings.ledger is not None
    fresh.settings.ledger.write_text(text)
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None, fresh.bookkeeper.status.failure


def spending_line(fresh: FirstDay) -> str:
    summary = told(door_of(fresh, "avery"), "statement_summary", JUNE_DAYS)
    return str(next(line["now"] for line in summary["lines"] if line["key"] == "spending"))


def test_a_ruling_on_a_move_in_kind_made_before_still_applies(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The upgrade: on main a move in kind marked for review was in Review, and Avery booked
    it to Dining. Recomputed now, her ruling is laid over exactly as it was: the row is still
    hers in Review, decided, and the books spend what they spent; only a row nobody ruled on is
    one Review does not ask about."""
    from hearth.reports import statements as engine

    with monkeypatch.context() as before:
        # As main read its review rows: every one Review could hold, money or not.
        before.setattr(engine, "a_row", lambda *_: True)
        fresh = kept_as(tmp_path, clock, BOOKS + KIND_ROW, JUNE, BROKERS_AB)
        book_it(fresh, "Expenses:Zq:Food:Dining")
        then = spending_line(fresh)
    fresh.bookkeeper.recompute(wait=True)
    door = door_of(fresh, "avery")

    assert spending_line(fresh) == then == "1360.00"
    review = told(door, "review")
    assert (review["reviewed"], review["not_held"]) == (1, [])


def test_a_ruling_on_a_row_changed_so_review_cannot_hold_it_says_so(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery books a row, then her own ledger gives it a third posting: Review cannot hold it,
    so her decision no longer applies, and she is told so in words. The books hold it as it is
    written, a row nobody has checked, which the journal, the statements and Review all say."""
    fresh = kept_as(tmp_path, clock, BOOKS + MONEY_ROW, JUNE, BROKERS_AB)
    book_it(fresh, "Expenses:Zq:Food:Dining")

    rewrite(fresh, BOOKS + THREE)

    door = door_of(fresh, "avery")
    review = told(door, "review")
    (row,) = review["not_held"]
    said = UNHELD_SAID[Cause.POSTINGS].format(sides=3)
    assert row["why"] == f"{said} {UNHELD_RULED} {AS_WRITTEN}"
    assert review["total"] == 0
    assert spending_line(fresh) == "1040.00"
    journal = told(door, "transactions", {**JUNE_DAYS, "show": "unreviewed"})
    assert [(e["payee"], e["review"]) for e in journal["entries"]] == [("Zq Shop", None)]
    assert told(door, "statement_summary", JUNE_DAYS)["unreviewed"]["rows"] == 1
    Crawl(door).crawl("statement_summary", JUNE_DAYS)


# What Avery is told of her own rows never depends on Blake's.


def masked(door: Doorway, answer: dict[str, Any]) -> str:
    """`answer`, each account's id, made afresh in each household, read as its name."""
    text = json.dumps(answer, sort_keys=True)
    for group in told(door, "accounts")["groups"]:
        for account in group["accounts"]:
            text = text.replace(account["id"], f"<{account['name']}>")
    return text


BLAKES = "".join(
    f'2026-05-{d:02d} * "Zq Mews" ""\n  Assets:Blake:Zq:Wallet  -{d}.00 USD\n'
    "  Expenses:Zq:Falconry\n"
    for d in range(1, 8)
)
SAME_ID = """\
2026-06-01 ! "Zq Secret" ""
  review-id: "zq-row-1"
  review-group: "Zq Secret"
  Assets:Blake:Zq:Wallet  -70.00 USD
  Expenses:Zq:Falconry
2026-06-02 ! "Zq Secret" ""
  review-id: "zq-row-1"
  Assets:Blake:Zq:Wallet  -80.00 USD
  Expenses:Zq:Falconry
"""
"""Blake's private rows marked for review: one with Avery's own review id, before hers, and
one with no group."""


@pytest.mark.parametrize("blakes", [BLAKES, SAME_ID, BLAKES + SAME_ID], ids=["rows", "ids", "both"])
def test_nothing_of_another_members_ledger_entries_reaches_a_review_answer(
    tmp_path: Path, clock: FakeClock, blakes: str
) -> None:
    """Avery's review answer, her own rows marked for review among it, is the same whatever
    Blake's private entries above them are, any number, with any review id, Avery's own
    among them; and Avery's decision never decides Blake's row."""
    answers = []
    for name, text in (("without", ""), ("with", blakes)):
        fresh = kept_as(
            tmp_path / name,
            FakeClock(noon(JUNE)),
            BOOKS + text + MONEY_ROW + THREE.replace("zq-row-1", "zq-row-2"),
            JUNE,
            BROKERS_AB,
        )
        share(fresh, "blake", DEFAULT_SHARED)
        door = door_of(fresh, "avery")
        (row,) = told(door, "review")["rows"]
        done = door.act(
            "book", {"row": row["id"], "says": row["says"], "category": "Expenses:Zq:Food:Dining"}
        )
        assert getattr(done, "rows", 0), done
        fresh.bookkeeper.recompute(wait=True)
        answers.append(masked(door, bare(told(door, "review"))))
        if "Zq Secret" in text:
            journal = told(door_of(fresh, "blake"), "transactions", {"from": "2026-06-01"})
            secret = [e for e in journal["entries"] if e["payee"] == "Zq Secret"]
            assert all(
                (e["category"] or {}).get("name") != "Expenses:Zq:Food:Dining" for e in secret
            )
    assert answers[0] == answers[1]
    assert "Secret" not in str(answers[1])


def test_a_review_id_another_member_also_uses_is_told_by_cause_only_where_seen(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Two of Avery's own rows share a review id: the later is not held, and as she may see
    the other, she is told so plainly."""
    twice = MONEY_ROW + MONEY_ROW.replace("2026-06-10", "2026-06-11").replace("-40.00", "-41.00")
    fresh = kept_as(tmp_path, clock, BOOKS + twice, JUNE, BROKERS_AB)

    (row,) = told(door_of(fresh, "avery"), "review")["not_held"]

    assert row["why"] == f"{UNHELD_SAID[Cause.TWICE]} {AS_WRITTEN}"


# The asks every figure of the income statement names keep their places.


def test_the_usual_month_asks_come_after_every_other_figures(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked with no usual month to tell, the income statement is what it was before it told
    one: every figure's lead names the same ask; told one, its own asks come after them all."""
    from hearth.disclosure import statements as view

    fresh = months_of_spending(tmp_path, clock)
    door = door_of(fresh, "avery")
    given = {"from": "2026-10-01", "to": "2026-10-20"}
    told_now = told(door, "income_statement", given)
    with monkeypatch.context() as without:
        without.setattr(view, "usual_months", lambda *_: ())
        before = told(door, "income_statement", given)

    count = len(before["asks"])
    assert told_now["asks"][:count] == before["asks"]
    assert len(told_now["asks"]) > count

    def strip(node: Any) -> Any:
        if isinstance(node, list):
            return [strip(n) for n in node]
        if not isinstance(node, dict):
            return node
        gone = {"usual", "own_usual", "own_months"}
        found = {k: strip(v) for k, v in node.items() if k not in gone}
        if "leads" in node and isinstance(node["leads"], dict):
            found["leads"] = {k: v for k, v in node["leads"].items() if k not in gone}
        return found

    assert strip({**bare(told_now), "asks": []}) == strip({**bare(before), "asks": []})


# The page says what the app says.


def test_the_review_page_says_what_review_cannot_hold_as_the_app_does(
    tmp_path: Path, clock: FakeClock
) -> None:
    fresh = kept_as(tmp_path, clock, HEAD + UNHELD, JUNE, BROKERS_AB)

    page = fresh.signed_in("avery").get("/review").text

    assert "All caught up" not in page
    assert "Nothing Review can ask about" in page
    assert "Zq Grocer" in page
    assert UNHELD_SAID[Cause.NO_GROUP] in page
    assert "Zq Grocer" not in fresh.signed_in("blake").get("/review").text
