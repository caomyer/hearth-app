"""An invented household on disk whose own ledger hearth brought in, with entries of it changed
by both members: what the Mac app's snapshots of an entry with a history are drawn on, as the
sample, an inherited ledger, has no entry anyone may change.

    HEARTH_FIXTURE_PASSWORD=... uv run python -m tests.native.edited <data-dir>

Avery and Blake keep a joint account; Blake gives its dinner a note, and Avery books it under
another category, so its history names them both. Avery counts her wallet, kept by hand, and
finds less in it than the books hold, so the difference waits in Review. Every value is
invented.
"""

import os
import sqlite3
import sys
import tempfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from hearth import accounts, auth, books, db, ledger_import, members
from hearth.clock import system_clock
from hearth.config import Settings
from hearth.disclosure import Disclosure, may_learn, rulings_in
from hearth.plaid import feed
from hearth.review.entrydesk import EntryDesk
from hearth.review.rulings import RulingStore
from tests.test_base_entries import BASE, OWNERS, WALLET

USERNAMES = ("avery", "blake")
DINNER = "Joint dinner Zq"
"""The joint account's entry both members changed."""

COUNTED = Decimal("41.60")
"""What Avery counts in her wallet today: less than the books hold."""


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
    # The ledger's year is this one, so what was changed is in the journal as it opens.
    ledger = BASE.replace("2025-", f"{now.year}-")
    with tempfile.TemporaryDirectory() as kept:
        source = Path(kept) / "main.beancount"
        source.write_text(ledger)
        ledger_import.import_ledger(settings, source, now=now)
    conn = db.connect(settings.database)
    try:
        ids = {m.username: m.id for m in members.all_members(conn)}
        for ledger_account, who in OWNERS.items():
            accounts.claim(
                conn,
                ledger_account=ledger_account,
                name=ledger_account.rsplit(":", 1)[1],
                owners=[ids[o] for o in who],
                now=now,
            )
    finally:
        conn.close()
    keeper = books.Bookkeeper(
        books.from_household(settings, rulings=rulings_in, learns=may_learn), lambda: now
    )
    keeper.recompute(wait=True)

    def desk_of(conn: sqlite3.Connection, username: str) -> EntryDesk:
        member = members.find(conn, username)
        assert member is not None
        return Disclosure.load(conn, member, keeper.status).entry_desk(
            RulingStore(conn), lambda: now
        )

    def change(username: str, **amendment: object) -> None:
        conn = db.connect(settings.database)
        try:
            desk = desk_of(conn, username)
            (view,) = [
                v
                for v in desk.entries()
                if (v.editable.entry.payee or v.editable.entry.narration) == DINNER
            ]
            desk.amend(
                view.entry_id,
                version=desk.version(view.entry_id),
                says=view.editable.says,
                **amendment,  # type: ignore[arg-type]
            )
        finally:
            conn.close()
        keeper.recompute(wait=True)

    change("blake", words={"note": "Zq birthday dinner, ours"})
    change("avery", category="Expenses:Zq:Garden")
    conn = db.connect(settings.database)
    try:
        desk_of(conn, "avery").count(WALLET, day=now.astimezone().date(), number=COUNTED)
    finally:
        conn.close()
    keeper.recompute(wait=True)
    return settings


if __name__ == "__main__":
    build(Path(sys.argv[1]), os.environ["HEARTH_FIXTURE_PASSWORD"], now=system_clock())
