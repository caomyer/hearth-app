"""An invented household on disk with a wallet kept in euros, which nothing prices: what the
Mac app's snapshots of a row in another currency are drawn on, in the household's journal,
left out of its sum and saying so, and on the wallet's own page, in euros.

    HEARTH_FIXTURE_PASSWORD=... uv run python -m tests.native.abroad <data-dir>

Avery keeps dollars in checking and euros in a wallet, and paid a long hotel stay and a
boat in euros.
Every value is invented.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from hearth import accounts, auth, books, db, ledger_import, members
from hearth.clock import system_clock
from hearth.config import Settings
from hearth.disclosure import may_learn, rulings_in
from hearth.plaid import feed

USERNAMES = ("avery", "blake")
CHECKING, EUROS = "Assets:Zq:Checking", "Assets:Zq:Euros"


def ledger(now: datetime) -> str:
    """The household's own ledger, its days this year's, its newest a few days before `now`."""
    year = now.year
    shop, boat, hotel = (now - timedelta(days=d) for d in (6, 5, 3))
    return f"""option "operating_currency" "USD"
{year}-01-01 open {CHECKING} USD
{year}-01-01 open {EUROS} EUR
{year}-01-01 open Expenses:Zq:Travel
{year}-01-01 open Expenses:Zq:Groceries
{year}-01-01 open Equity:Opening
{year}-01-02 * "Opening" "Dollars"
  {CHECKING}  5000.00 USD
  Equity:Opening
{year}-01-02 * "Opening" "Euros"
  {EUROS}  200000.00 EUR
  Equity:Opening
{shop:%Y-%m-%d} * "Corner Shop Zq" "Weekly shop"
  {CHECKING}  -42.10 USD
  Expenses:Zq:Groceries
{boat:%Y-%m-%d} * "Harbour Boats Zq" "A small sailing boat"
  {EUROS}  -123456.78 EUR
  Expenses:Zq:Travel
{hotel:%Y-%m-%d} * "Grand Hotel Zq" "Two weeks by the sea"
  {EUROS}  -12345.67 EUR
  Expenses:Zq:Travel
"""


def build(data_dir: Path, password: str, *, now: datetime) -> Settings:
    settings = Settings.in_directory(data_dir)
    db.initialise(settings.database)
    feed.initialise(settings.feed_database)
    conn = db.connect(settings.database)
    try:
        for username in USERNAMES:
            auth.create_member(
                conn,
                actor=None,
                username=username,
                display_name=username.title(),
                is_admin=username == "avery",
                password=password,
                now=now,
            )
    finally:
        conn.close()
    with tempfile.TemporaryDirectory() as kept:
        source = Path(kept) / "main.beancount"
        source.write_text(ledger(now))
        ledger_import.import_ledger(settings, source, now=now)
    conn = db.connect(settings.database)
    try:
        ids = {m.username: m.id for m in members.all_members(conn)}
        for ledger_account, name in ((CHECKING, "Checking"), (EUROS, "Euros")):
            accounts.claim(
                conn, ledger_account=ledger_account, name=name, owners=[ids["avery"]], now=now
            )
    finally:
        conn.close()
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), lambda: now
    )
    keeper.recompute(wait=True)
    assert keeper.status.failure is None, keeper.status.failure
    return settings


if __name__ == "__main__":
    build(Path(sys.argv[1]), os.environ["HEARTH_FIXTURE_PASSWORD"], now=system_clock())
