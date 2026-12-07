"""A row of a journal narrowed to categories (``docs/native.md``, "A row of a narrowed
journal"): it is listed only for a side of it on one of them, and every part of it on them
is told, one in a currency nothing converts in its own currency with the leg that paid it,
counted once per row and currency in `left_out` and in no sum. Every other journal reads each
row as it always did. Every name and figure is invented."""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from hearth.native.common import Acted
from hearth.native.doorway import Doorway
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.native.test_click_through import Crawl
from tests.native.test_spending import kept_as

TODAY = date(2026, 6, 20)
CHK, WALLET, PURSE = "Assets:Avery:Zq:Checking", "Assets:Blake:Zq:Wallet", "Assets:Avery:Zq:Purse"
COINS = "Assets:Blake:Zq:Coins"
GIFTS, FOOD, YEN, HOBBY = (
    "Expenses:Zq:Gifts",
    "Expenses:Zq:Food",
    "Expenses:Zq:Yen",
    "Expenses:Zq:Hobby",
)
EUROS = "Expenses:Zq:Euros"

BASE = f"""\
option "operating_currency" "USD"
2026-01-01 open {CHK} USD
2026-01-01 open {WALLET} USD
2026-01-01 open {PURSE} EUR
2026-01-01 open {COINS} JPY
2026-01-01 open Equity:Zq:Opening
2026-01-01 open {GIFTS}
2026-01-01 open {FOOD}
2026-01-01 open {YEN}
2026-01-01 open {HOBBY}
2026-01-01 open {EUROS} EUR
2026-01-01 * "Zq Opening" ""
  {CHK}  5000.00 USD
  {WALLET}  500.00 USD
  Equity:Zq:Opening
2026-01-01 * "Zq Euro opening" ""
  {PURSE}  100.00 EUR
  Equity:Zq:Opening
2026-01-01 * "Zq Yen opening" ""
  {COINS}  10000 JPY
  Equity:Zq:Opening
""" + "".join(
    f'2026-{m:02d}-03 * "Zq Grocer" ""\n  {CHK}  -20.00 USD\n  {FOOD}\n'
    f'2026-{m:02d}-04 * "Zq Kites" ""\n  {WALLET}  -9.00 USD\n  {HOBBY}\n'
    for m in range(1, 7)
)

MIXED = f"""\
2026-03-10 * "Zq Mixed gift" ""
  {CHK}  -10.00 USD
  {GIFTS}  10.00 USD
  {PURSE}  -5.00 EUR
  {GIFTS}  5.00 EUR
2026-04-11 * "Zq Euro only" ""
  {PURSE}  -7.00 EUR
  {GIFTS}  7.00 EUR
2026-05-12 * "Zq Split euro" ""
  {CHK}  -4.00 USD
  {FOOD}  4.00 USD
  {PURSE}  -2.00 EUR
  {GIFTS}  2.00 EUR
"""
BLAKES = f"""\
2026-03-15 * "Zq Blake yen" ""
  {COINS}  -500 JPY
  {GIFTS}  500 JPY
2026-04-15 * "Zq Blake mixed" ""
  {WALLET}  -3.00 USD
  {GIFTS}  3.00 USD
  {COINS}  -200 JPY
  {GIFTS}  200 JPY
"""


def household(tmp_path: Path, text: str) -> FirstDay:
    from hearth.accounts import claim

    fresh = kept_as(tmp_path, FakeClock(noon(TODAY)), text, TODAY, (PURSE,))
    conn = fresh.connect()
    try:
        claim(
            conn,
            ledger_account=COINS,
            name="Coins",
            owners=[fresh.member_ids["blake"]],
            now=fresh.clock(),
        )
    finally:
        conn.close()
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None
    return fresh


def door(fresh: FirstDay, viewer: str = "avery") -> Any:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer, clock=fresh.clock)


def journal(fresh: FirstDay, viewer: str = "avery", **given: object) -> Any:
    found = door(fresh, viewer).answer("transactions", {"limit": 200, **given})
    assert found["state"] == "ready", found
    return found


def sides(row: Any) -> set[tuple[str | None, str | None, str, str | None]]:
    return {
        (
            (s["account"] or {}).get("name"),
            (s["category"] or {}).get("name"),
            s["amount"],
            s.get("currency"),
        )
        for s in row["sides"]
    }


def test_a_row_listed_for_a_part_in_another_currency_says_that_part(tmp_path: Path) -> None:
    """The reviewer's case: 4 dollars from checking to Food and 2 euros from Avery's purse to
    Gifts, the euros nothing converts. Narrowed to Gifts, the row says its 2 euros on Gifts
    and the purse that paid them, in euros; its part is nothing in dollars, and the journal
    counts it as a row in euros left out of its sum."""
    fresh = household(tmp_path, BASE + MIXED)
    may = journal(fresh, category=GIFTS, **{"from": "2026-05-01", "to": "2026-05-31"})
    (row,) = may["entries"]
    assert row["payee"] == "Zq Split euro"
    told = sides(row)
    assert (None, GIFTS, "2.00", "EUR") in told
    assert ("Purse", None, "-2.00", "EUR") in told
    assert row["part"] == "0.00"
    assert (may["total"], may["sum"], may["left_out"]) == (
        1,
        "0.00",
        [{"currency": "EUR", "rows": 1}],
    )


TOYS = "Expenses:Zq:Toys"
BOTH = f"""\
2026-01-01 open {TOYS}
2026-03-11 * "Zq Both" ""
  {CHK}  -1.00 USD
  {FOOD}  1.00 USD
  {PURSE}  -2.00 EUR
  {GIFTS}  1.00 EUR
  {TOYS}  1.00 EUR
"""


def test_a_row_split_across_two_categories_in_euros_adds_up_in_euros(tmp_path: Path) -> None:
    """The reviewer's case, "Zq Both": a dollar to Food, and 2 euros from the purse split
    between Gifts and Toys. Narrowed to Gifts, the row tells the purse's 2 euros, Gifts' euro
    and Toys' euro too, so its euros add up to nothing as its dollars do; Toys' euro is in no
    `part` and the row is counted once in euros, as before."""
    fresh = household(tmp_path, BASE + BOTH)
    found = journal(fresh, category=GIFTS, **{"from": "2026-03-01", "to": "2026-03-31"})
    (row,) = found["entries"]
    assert row["payee"] == "Zq Both"
    euros = {s for s in sides(row) if s[3] == "EUR"}
    assert euros == {
        ("Purse", None, "-2.00", "EUR"),
        (None, GIFTS, "1.00", "EUR"),
        (None, TOYS, "1.00", "EUR"),
    }
    assert row["part"] == "0.00"
    assert found["left_out"] == [{"currency": "EUR", "rows": 1}]
    both = journal(fresh, categories=[GIFTS, TOYS], **{"from": "2026-03-01", "to": "2026-03-31"})
    (row,) = both["entries"]
    assert {s for s in sides(row) if s[3] == "EUR"} == euros
    assert both["left_out"] == [{"currency": "EUR", "rows": 1}]
    crawl = Crawl(door(fresh))
    for screen in ("categories", "spending"):
        assert crawl.crawl(screen, {"month": "2026-03"}) > 0, screen


def test_a_row_on_one_category_in_two_currencies_is_one_row_in_euros_left_out(
    tmp_path: Path,
) -> None:
    """ "Zq Mixed gift", 10 dollars and 5 euros to Gifts in one row, and "Zq Euro only", 7 euros
    to Gifts: narrowed to Gifts, the first tells both parts and the second is wholly in euros;
    the journal says two rows in euros are left out of its sum, and its sum is the dollars."""
    fresh = household(tmp_path, BASE + MIXED)
    found = journal(fresh, category=GIFTS, **{"from": "2026-03-01", "to": "2026-04-30"})
    by = {row["payee"]: row for row in found["entries"]}
    assert {(None, GIFTS, "5.00", "EUR"), ("Purse", None, "-5.00", "EUR")} <= sides(
        by["Zq Mixed gift"]
    )
    assert by["Zq Mixed gift"]["part"] == "-10.00"
    assert found["left_out"] == [{"currency": "EUR", "rows": 2}]
    assert found["sum"] == "-10.00"


def test_every_other_journal_reads_each_row_as_before(tmp_path: Path) -> None:
    """The whole journal and an account's own tell no side in another currency: the mixed
    rows read as they did before a narrowed journal told such parts."""
    fresh = household(tmp_path, BASE + MIXED)
    whole = journal(fresh, **{"from": "2026-01-01"})
    assert not any(s.get("currency") for row in whole["entries"] for s in row["sides"])
    by = {row["payee"]: row for row in whole["entries"]}
    assert sides(by["Zq Split euro"]) == {
        ("Checking", None, "-4.00", None),
        (None, FOOD, "4.00", None),
    }


def test_another_members_private_rows_in_another_currency_change_nothing(
    tmp_path: Path,
) -> None:
    """Blake's private rows on Gifts in yen, one mixed with dollars: Avery's Gifts journal,
    and every journal of hers, is what it is without them; Blake's own tells his yen."""
    plain = household(tmp_path / "plain", BASE + MIXED)
    private = household(tmp_path / "private", BASE + MIXED + BLAKES)
    from tests.native.test_kinds_and_forget import scrub

    for given in ({"category": GIFTS, "from": "2026-01-01"}, {"from": "2026-01-01"}):
        mine, alike = journal(private, **given), journal(plain, **given)
        assert scrub(mine) == scrub(alike), given
    blakes = journal(private, "blake", category=GIFTS, **{"from": "2026-01-01"})
    by = {row["payee"]: row for row in blakes["entries"]}
    assert ("Coins", None, "-200", "JPY") in sides(by["Zq Blake mixed"])
    assert {"currency": "JPY", "rows": 2} in blakes["left_out"]


def test_every_screen_leads_to_narrowed_journals_that_tell_their_rows(tmp_path: Path) -> None:
    """The click-through crawl over the mixed household: every narrowed journal it follows
    lists only rows with a side on its categories, and counts its rows in other currencies."""
    fresh = household(tmp_path, BASE + MIXED + BLAKES)
    for viewer in ("avery", "blake"):
        crawl = Crawl(door(fresh, viewer))
        for screen, given in (
            ("spending", {}),
            ("spending", {"month": "2026-03"}),
            ("spending", {"month": "2026-05"}),
            ("categories", {}),
            ("statement_summary", {}),
            ("income_statement", {"columns": "month"}),
        ):
            assert crawl.crawl(screen, given) > 0, (viewer, screen, given)


def test_a_merge_into_a_category_in_euros_moves_the_euro_part_and_it_is_told(
    tmp_path: Path,
) -> None:
    """Gifts merged into Euros, kept in euros: of "Zq Mixed gift" its 5 euros move to Euros,
    its 10 dollars stay on Gifts. Narrowed to Euros, the row says its 5 euros and the purse
    that paid them; narrowed to Gifts, its 10 dollars; every screen foots and leads."""
    # Euros is told of once a row of Avery's books to it.
    bakery = f'2026-02-02 * "Zq Bakery" ""\n  {PURSE}  -1.00 EUR\n  {EUROS}\n'
    fresh = household(tmp_path, BASE + MIXED + bakery)
    done = door(fresh).act("merge_category", {"category": GIFTS, "into": EUROS})
    assert not isinstance(done, Acted), done
    fresh.clock.advance(timedelta(seconds=1))
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None
    euros = journal(fresh, category=EUROS, **{"from": "2026-03-01", "to": "2026-03-31"})
    (row,) = euros["entries"]
    assert {(None, EUROS, "5.00", "EUR"), ("Purse", None, "-5.00", "EUR")} <= sides(row)
    gifts = journal(fresh, category=GIFTS, **{"from": "2026-03-01", "to": "2026-03-31"})
    (row,) = gifts["entries"]
    assert row["part"] == "-10.00"
    assert not any(s.get("currency") for s in row["sides"])
    crawl = Crawl(door(fresh))
    for screen in ("categories", "spending", "statement_summary"):
        assert crawl.crawl(screen, {}) > 0, screen
