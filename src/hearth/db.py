"""The app-state database: members, sessions, sharing, the audit log, prices, institution
tokens and credentials, the connections they open, and review rulings.

This database is deliberately separate from the ledger. The ledger is the source of
truth for the household's money, so no table here ever stores a balance, an amount or
any other figure about it. Market prices are kept here, each with its provenance,
because a price is a fact about the market on a day, not about the household.

Schema changes are append-only migrations keyed by SQLite's ``user_version``.
"""

import os
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from functools import cache
from pathlib import Path

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE members (
        id INTEGER PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        is_admin INTEGER NOT NULL CHECK (is_admin IN (0, 1)),
        must_change_password INTEGER NOT NULL CHECK (must_change_password IN (0, 1)),
        created_at TEXT NOT NULL
    ) STRICT;

    -- Only a hash of the session token is stored, so a copy of this database
    -- cannot be replayed as a cookie.
    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        revoked_at TEXT
    ) STRICT;
    CREATE INDEX sessions_by_member ON sessions (member_id);

    CREATE TABLE failed_sign_ins (
        id INTEGER PRIMARY KEY,
        username_hash TEXT NOT NULL,
        client TEXT NOT NULL,
        at TEXT NOT NULL
    ) STRICT;
    CREATE INDEX failed_sign_ins_by_username_hash ON failed_sign_ins (username_hash, at);
    CREATE INDEX failed_sign_ins_by_client ON failed_sign_ins (client, at);

    -- A row exists only once a member has made a choice; absent rows mean the
    -- default in hearth.sharing applies.
    CREATE TABLE sharing_preferences (
        member_id INTEGER NOT NULL REFERENCES members (id),
        facet TEXT NOT NULL,
        shared INTEGER NOT NULL CHECK (shared IN (0, 1)),
        updated_at TEXT NOT NULL,
        PRIMARY KEY (member_id, facet)
    ) STRICT;

    -- Ledger accounts the household has claimed. The opaque id is what appears
    -- in URLs; the ledger name never does.
    CREATE TABLE accounts (
        id TEXT PRIMARY KEY,
        ledger_account TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL
    ) STRICT;

    -- Many-to-many: a joint account has every one of its real owners here.
    CREATE TABLE account_owners (
        account_id TEXT NOT NULL REFERENCES accounts (id),
        member_id INTEGER NOT NULL REFERENCES members (id),
        PRIMARY KEY (account_id, member_id)
    ) STRICT;

    CREATE TABLE audit_events (
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        kind TEXT NOT NULL,
        actor_id INTEGER REFERENCES members (id),
        subject_id INTEGER REFERENCES members (id),
        detail TEXT NOT NULL
    ) STRICT;
    CREATE INDEX audit_events_by_subject ON audit_events (subject_id, at);
    """,
    """
    -- Raw closing prices, append-only: a source's correction for a day is a newer row,
    -- and the older one stays as the record of what was believed. See hearth.valuation.
    CREATE TABLE price (
        id INTEGER PRIMARY KEY,
        symbol TEXT NOT NULL,
        as_of TEXT NOT NULL,
        price TEXT NOT NULL,
        currency TEXT NOT NULL,
        source TEXT NOT NULL,
        source_ref TEXT NOT NULL,
        fetched_at TEXT NOT NULL
    ) STRICT;
    CREATE INDEX price_by_day ON price (symbol, source, as_of, id);

    -- Institution tokens, envelope-encrypted under a master key held in the Keychain.
    -- No plaintext column exists. See hearth.vault.
    -- Names this database's keys in the Keychain, so two hearth databases on one Mac
    -- (the demo and the real one, say) never share or rotate away each other's keys.
    CREATE TABLE vault_identity (
        id TEXT PRIMARY KEY
    ) STRICT;
    CREATE TABLE vault_master_key (
        version INTEGER PRIMARY KEY,
        created_at TEXT NOT NULL,
        retired_at TEXT
    ) STRICT;
    CREATE TABLE vault_token (
        member_id INTEGER NOT NULL REFERENCES members (id),
        item_id TEXT NOT NULL,
        key_version INTEGER NOT NULL REFERENCES vault_master_key (version),
        wrapped_key BLOB NOT NULL,
        ciphertext BLOB NOT NULL,
        stored_at TEXT NOT NULL,
        PRIMARY KEY (member_id, item_id)
    ) STRICT;

    -- Rulings on set-aside rows, append-only and keyed by content-derived review id.
    -- A group ruling lists the rows it covered, so it never reaches a later row.
    -- See hearth.review.
    CREATE TABLE review_rulings (
        id INTEGER PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        scope TEXT NOT NULL CHECK (scope IN ('row', 'group')),
        group_name TEXT,
        action TEXT NOT NULL CHECK (action IN ('accept', 'account', 'reject')),
        account TEXT,
        note TEXT,
        at TEXT NOT NULL,
        CHECK ((scope = 'group') = (group_name IS NOT NULL)),
        CHECK ((action = 'account') = (account IS NOT NULL))
    ) STRICT;
    CREATE TABLE review_ruling_rows (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings (id),
        review_id TEXT NOT NULL,
        account TEXT,
        PRIMARY KEY (ruling_id, review_id)
    ) STRICT;
    CREATE INDEX review_ruling_rows_by_row ON review_ruling_rows (review_id);
    """,
    """
    -- A ruling can now reopen rows, so a decision made at keyboard speed can be taken back.
    -- SQLite cannot change a CHECK, so both tables are rebuilt, child first, ids kept.
    CREATE TABLE review_rulings_v2 (
        id INTEGER PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        scope TEXT NOT NULL CHECK (scope IN ('row', 'group')),
        group_name TEXT,
        action TEXT NOT NULL CHECK (action IN ('accept', 'account', 'reject', 'reopen')),
        account TEXT,
        note TEXT,
        at TEXT NOT NULL,
        CHECK ((scope = 'group') = (group_name IS NOT NULL)),
        CHECK ((action = 'account') = (account IS NOT NULL))
    ) STRICT;
    CREATE TABLE review_ruling_rows_v2 (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings_v2 (id),
        review_id TEXT NOT NULL,
        account TEXT,
        PRIMARY KEY (ruling_id, review_id)
    ) STRICT;
    INSERT INTO review_rulings_v2 SELECT * FROM review_rulings;
    INSERT INTO review_ruling_rows_v2 SELECT * FROM review_ruling_rows;
    DROP TABLE review_ruling_rows;
    DROP TABLE review_rulings;
    ALTER TABLE review_rulings_v2 RENAME TO review_rulings;
    ALTER TABLE review_ruling_rows_v2 RENAME TO review_ruling_rows;
    CREATE INDEX review_ruling_rows_by_row ON review_ruling_rows (review_id);

    -- How often each member wants to be reminded to review; no row means the default
    -- in hearth.review.cadence. When they last reviewed is read off their rulings.
    CREATE TABLE review_cadence (
        member_id INTEGER PRIMARY KEY REFERENCES members (id),
        cadence TEXT NOT NULL CHECK (cadence IN ('off', 'daily', 'weekly', 'monthly')),
        updated_at TEXT NOT NULL
    ) STRICT;
    """,
    """
    -- Plaid credentials (client id and secret), sealed like tokens. See hearth.vault.
    CREATE TABLE vault_credential (
        scope TEXT NOT NULL,
        name TEXT NOT NULL,
        key_version INTEGER NOT NULL REFERENCES vault_master_key (version),
        wrapped_key BLOB NOT NULL,
        ciphertext BLOB NOT NULL,
        stored_at TEXT NOT NULL,
        PRIMARY KEY (scope, name)
    ) STRICT;

    -- A Plaid account hearth links through: a member's own, or the household's one.
    -- Its keys are in vault_credential; this is what may be shown about it. See hearth.plaid.
    CREATE TABLE plaid_credentials (
        scope TEXT PRIMARY KEY,
        member_id INTEGER REFERENCES members (id),
        registered_by INTEGER NOT NULL REFERENCES members (id),
        environment TEXT NOT NULL CHECK (environment IN ('production', 'sandbox', 'demo')),
        item_limit INTEGER NOT NULL CHECK (item_limit > 0),
        used_elsewhere INTEGER NOT NULL CHECK (used_elsewhere >= 0),
        saved_at TEXT NOT NULL,
        CHECK ((scope = 'household') = (member_id IS NULL))
    ) STRICT;

    -- Members without a Plaid account of their own who chose to link through the household's.
    CREATE TABLE plaid_household_users (
        member_id INTEGER PRIMARY KEY REFERENCES members (id),
        chosen_at TEXT NOT NULL
    ) STRICT;

    -- One login at one institution. A removed Item stays as the record that it existed.
    CREATE TABLE plaid_items (
        item_id TEXT PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        credentials TEXT NOT NULL,
        institution_id TEXT,
        institution_name TEXT NOT NULL,
        days_requested INTEGER NOT NULL,
        linked_at TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('working', 'login_required', 'removed')),
        history TEXT,
        last_synced_at TEXT,
        problem TEXT,
        removed_at TEXT,
        -- When hearth next asks Plaid for history still arriving, and which process will ask
        -- (``hearth.plaid.owner``); NULL when nothing is waiting.
        next_check_at TEXT,
        next_check_by TEXT
    ) STRICT;
    CREATE INDEX plaid_items_by_member ON plaid_items (member_id);

    -- Each account an Item reaches, and the ledger account its member confirmed it feeds.
    CREATE TABLE plaid_accounts (
        account_id TEXT PRIMARY KEY,
        item_id TEXT NOT NULL REFERENCES plaid_items (item_id),
        name TEXT NOT NULL,
        official_name TEXT,
        mask TEXT,
        type TEXT NOT NULL,
        subtype TEXT,
        hearth_account TEXT REFERENCES accounts (id),
        confirmed_at TEXT,
        confirmed_by INTEGER REFERENCES members (id),
        CHECK ((hearth_account IS NULL) = (confirmed_at IS NULL))
    ) STRICT;
    CREATE INDEX plaid_accounts_by_item ON plaid_accounts (item_id);

    -- Statement files a member uploaded to fill history a bank did not send. The file is in
    -- the data directory under `stored_as`; the import reads it from there.
    CREATE TABLE statement_uploads (
        id INTEGER PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        account_id TEXT NOT NULL REFERENCES plaid_accounts (account_id),
        original_name TEXT NOT NULL,
        stored_as TEXT NOT NULL UNIQUE,
        size_bytes INTEGER NOT NULL,
        uploaded_at TEXT NOT NULL
    ) STRICT;
    """,
    """
    -- What each row said when a ruling was made on it (hearth.review.ids.says), so a ruling
    -- on a row its bank has since revised does not pass for one on the row as it is now.
    -- A ruling made before this was recorded has none, and is bound to nothing more.
    ALTER TABLE review_ruling_rows ADD COLUMN says TEXT;
    """,
    """
    -- An account a member names that no connection feeds, such as savings at a bank nobody
    -- connected or a car loan: hearth sees only the money that moves between it and the
    -- household's connected accounts, so it never knows the account's balance. The account
    -- itself is in `accounts`, with its owners, like any other. See hearth.accounts.
    CREATE TABLE named_accounts (
        account_id TEXT PRIMARY KEY REFERENCES accounts (id),
        kind TEXT NOT NULL CHECK (kind IN ('bank', 'card', 'loan', 'owed', 'cash')),
        institution TEXT,
        mask TEXT,
        named_by INTEGER NOT NULL REFERENCES members (id),
        named_at TEXT NOT NULL
    ) STRICT;
    """,
    """
    -- An account hearth kept itself whose rows the imported ledger also held, moved onto the
    -- ledger's account so hearth carries the one bank account on from the ledger instead of
    -- counting it twice (hearth.matching). Rulings are bound to what a row said, account and
    -- all, so a ruling made on the row as it was booked on `before` still decides it on `after`.
    -- A name may be moved more than once, as when a newly filed account takes a name already
    -- moved, so each move is its own row.
    CREATE TABLE carried_over (
        id INTEGER PRIMARY KEY,
        before TEXT NOT NULL,
        after TEXT NOT NULL,
        at TEXT NOT NULL
    ) STRICT;
    """,
    """
    -- What kind of money an income or expense account is, where a person said so
    -- (hearth.categories). Every other account's kind is guessed from its name on every
    -- recompute and never stored, so only a person's word is kept.
    CREATE TABLE category_kinds (
        account TEXT PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN
            ('pay', 'investment-income', 'other-income', 'spending', 'tax', 'not-spending')),
        set_at TEXT NOT NULL
    ) STRICT;
    """,
    """
    -- What the bank said a row's category was when a member ruled on it, for a row hearth
    -- booked from a bank (hearth.review.decision): an accept holds while the bank still says
    -- so, whatever hearth has learned since. A ruling made before this was recorded has none,
    -- and its accept holds while the bank's category still names the account it accepted.
    ALTER TABLE review_ruling_rows ADD COLUMN bank TEXT;
    """,
    """
    -- An undo withdraws exactly one ruling (hearth.review.decision): the ruling that records
    -- it names the one it withdraws, after which whatever decided before decides again. A
    -- ruling is withdrawn once at most.
    ALTER TABLE review_rulings ADD COLUMN withdraws INTEGER REFERENCES review_rulings (id);
    CREATE UNIQUE INDEX review_rulings_withdrawn ON review_rulings (withdraws)
        WHERE withdraws IS NOT NULL;
    """,
    """
    -- A member changes an entry (docs/editing.md): a ruling may split a row across parts, or
    -- set its words, a payee, a description and a note, beside how it is booked. SQLite
    -- cannot change a CHECK, so both ruling tables are rebuilt, child first, ids kept.
    CREATE TABLE review_rulings_v3 (
        id INTEGER PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        scope TEXT NOT NULL CHECK (scope IN ('row', 'group')),
        group_name TEXT,
        action TEXT NOT NULL
            CHECK (action IN ('accept', 'account', 'reject', 'reopen', 'split', 'words')),
        account TEXT,
        note TEXT,
        at TEXT NOT NULL,
        withdraws INTEGER REFERENCES review_rulings_v3 (id),
        CHECK ((scope = 'group') = (group_name IS NOT NULL)),
        CHECK ((action = 'account') = (account IS NOT NULL))
    ) STRICT;
    CREATE TABLE review_ruling_rows_v3 (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings_v3 (id),
        review_id TEXT NOT NULL,
        account TEXT,
        says TEXT,
        bank TEXT,
        PRIMARY KEY (ruling_id, review_id)
    ) STRICT;
    INSERT INTO review_rulings_v3
        (id, member_id, scope, group_name, action, account, note, at, withdraws)
        SELECT id, member_id, scope, group_name, action, account, note, at, withdraws
        FROM review_rulings;
    INSERT INTO review_ruling_rows_v3 (ruling_id, review_id, account, says, bank)
        SELECT ruling_id, review_id, account, says, bank FROM review_ruling_rows;
    DROP TABLE review_ruling_rows;
    DROP TABLE review_rulings;
    ALTER TABLE review_rulings_v3 RENAME TO review_rulings;
    ALTER TABLE review_ruling_rows_v3 RENAME TO review_ruling_rows;
    CREATE INDEX review_ruling_rows_by_row ON review_ruling_rows (review_id);
    CREATE UNIQUE INDEX review_rulings_withdrawn ON review_rulings (withdraws)
        WHERE withdraws IS NOT NULL;

    -- What a ruling sets a row's words to: its payee, its description and a note, each a
    -- whole snapshot of that word, null for the bank's or the ledger's own (hearth.review).
    CREATE TABLE amendment_words (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings (id),
        field TEXT NOT NULL CHECK (field IN ('payee', 'narration', 'note')),
        text TEXT,
        PRIMARY KEY (ruling_id, field)
    ) STRICT;

    -- The parts a split books a row across, in order, each an account and an amount in the
    -- row's own sign, but the one that takes the rest, whose amount the books work out.
    CREATE TABLE amendment_parts (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings (id),
        n INTEGER NOT NULL,
        account TEXT NOT NULL,
        number TEXT,
        currency TEXT NOT NULL,
        PRIMARY KEY (ruling_id, n)
    ) STRICT;
    """,
    """
    -- An entry of the household's own ledger on an account no bank feeds may have its facts
    -- changed, its day, its amount or its account, or be left out (docs/editing.md). SQLite
    -- cannot change a CHECK, so the ruling table is rebuilt again, its rows' table with it.
    CREATE TABLE review_rulings_v4 (
        id INTEGER PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        scope TEXT NOT NULL CHECK (scope IN ('row', 'group')),
        group_name TEXT,
        action TEXT NOT NULL CHECK (
            action IN ('accept', 'account', 'reject', 'reopen', 'split', 'words', 'facts')
        ),
        account TEXT,
        note TEXT,
        at TEXT NOT NULL,
        withdraws INTEGER REFERENCES review_rulings_v4 (id),
        CHECK ((scope = 'group') = (group_name IS NOT NULL)),
        CHECK ((action = 'account') = (account IS NOT NULL))
    ) STRICT;
    CREATE TABLE review_ruling_rows_v4 (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings_v4 (id),
        review_id TEXT NOT NULL,
        account TEXT,
        says TEXT,
        bank TEXT,
        PRIMARY KEY (ruling_id, review_id)
    ) STRICT;
    CREATE TABLE amendment_words_v4 (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings_v4 (id),
        field TEXT NOT NULL CHECK (field IN ('payee', 'narration', 'note')),
        text TEXT,
        PRIMARY KEY (ruling_id, field)
    ) STRICT;
    CREATE TABLE amendment_parts_v4 (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings_v4 (id),
        n INTEGER NOT NULL,
        account TEXT NOT NULL,
        number TEXT,
        currency TEXT NOT NULL,
        PRIMARY KEY (ruling_id, n)
    ) STRICT;
    INSERT INTO review_rulings_v4
        (id, member_id, scope, group_name, action, account, note, at, withdraws)
        SELECT id, member_id, scope, group_name, action, account, note, at, withdraws
        FROM review_rulings;
    INSERT INTO review_ruling_rows_v4 (ruling_id, review_id, account, says, bank)
        SELECT ruling_id, review_id, account, says, bank FROM review_ruling_rows;
    INSERT INTO amendment_words_v4 SELECT ruling_id, field, text FROM amendment_words;
    INSERT INTO amendment_parts_v4 SELECT ruling_id, n, account, number, currency
        FROM amendment_parts;
    DROP TABLE amendment_parts;
    DROP TABLE amendment_words;
    DROP TABLE review_ruling_rows;
    DROP TABLE review_rulings;
    ALTER TABLE review_rulings_v4 RENAME TO review_rulings;
    ALTER TABLE review_ruling_rows_v4 RENAME TO review_ruling_rows;
    ALTER TABLE amendment_words_v4 RENAME TO amendment_words;
    ALTER TABLE amendment_parts_v4 RENAME TO amendment_parts;
    CREATE INDEX review_ruling_rows_by_row ON review_ruling_rows (review_id);
    CREATE UNIQUE INDEX review_rulings_withdrawn ON review_rulings (withdraws)
        WHERE withdraws IS NOT NULL;

    -- What a ruling sets an entry's facts to: its day, the account and amount of its one
    -- balance-sheet posting, each null where it keeps the ledger's own, or that it is left
    -- out of the books; and every balance-sheet account the entry touched as the ledger has
    -- it, one per line, so matching knows which accounts amended facts rest on.
    CREATE TABLE amendment_facts (
        ruling_id INTEGER PRIMARY KEY REFERENCES review_rulings (id),
        day TEXT,
        account TEXT,
        number TEXT,
        removed INTEGER NOT NULL DEFAULT 0 CHECK (removed IN (0, 1)),
        touches TEXT NOT NULL
    ) STRICT;
    """,
    """
    -- A member may make an entry by hand, and count what an account kept by hand holds
    -- (docs/editing.md): two more actions, so the ruling table is rebuilt once more, and every
    -- table that names its rulings with it, the facts a ruling sets among them.
    CREATE TABLE review_rulings_v5 (
        id INTEGER PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        scope TEXT NOT NULL CHECK (scope IN ('row', 'group')),
        group_name TEXT,
        action TEXT NOT NULL CHECK (
            action IN (
                'accept', 'account', 'reject', 'reopen', 'split', 'words', 'facts',
                'enter', 'count'
            )
        ),
        account TEXT,
        note TEXT,
        at TEXT NOT NULL,
        withdraws INTEGER REFERENCES review_rulings_v5 (id),
        CHECK ((scope = 'group') = (group_name IS NOT NULL)),
        CHECK ((action = 'account') = (account IS NOT NULL))
    ) STRICT;
    CREATE TABLE review_ruling_rows_v5 (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings_v5 (id),
        review_id TEXT NOT NULL,
        account TEXT,
        says TEXT,
        bank TEXT,
        PRIMARY KEY (ruling_id, review_id)
    ) STRICT;
    CREATE TABLE amendment_words_v5 (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings_v5 (id),
        field TEXT NOT NULL CHECK (field IN ('payee', 'narration', 'note')),
        text TEXT,
        PRIMARY KEY (ruling_id, field)
    ) STRICT;
    CREATE TABLE amendment_parts_v5 (
        ruling_id INTEGER NOT NULL REFERENCES review_rulings_v5 (id),
        n INTEGER NOT NULL,
        account TEXT NOT NULL,
        number TEXT,
        currency TEXT NOT NULL,
        PRIMARY KEY (ruling_id, n)
    ) STRICT;
    CREATE TABLE amendment_facts_v5 (
        ruling_id INTEGER PRIMARY KEY REFERENCES review_rulings_v5 (id),
        day TEXT,
        account TEXT,
        number TEXT,
        removed INTEGER NOT NULL DEFAULT 0 CHECK (removed IN (0, 1)),
        touches TEXT NOT NULL
    ) STRICT;
    INSERT INTO review_rulings_v5
        (id, member_id, scope, group_name, action, account, note, at, withdraws)
        SELECT id, member_id, scope, group_name, action, account, note, at, withdraws
        FROM review_rulings;
    INSERT INTO review_ruling_rows_v5 (ruling_id, review_id, account, says, bank)
        SELECT ruling_id, review_id, account, says, bank FROM review_ruling_rows;
    INSERT INTO amendment_words_v5 SELECT ruling_id, field, text FROM amendment_words;
    INSERT INTO amendment_parts_v5 SELECT ruling_id, n, account, number, currency
        FROM amendment_parts;
    INSERT INTO amendment_facts_v5 SELECT ruling_id, day, account, number, removed, touches
        FROM amendment_facts;
    DROP TABLE amendment_facts;
    DROP TABLE amendment_parts;
    DROP TABLE amendment_words;
    DROP TABLE review_ruling_rows;
    DROP TABLE review_rulings;
    ALTER TABLE review_rulings_v5 RENAME TO review_rulings;
    ALTER TABLE review_ruling_rows_v5 RENAME TO review_ruling_rows;
    ALTER TABLE amendment_words_v5 RENAME TO amendment_words;
    ALTER TABLE amendment_parts_v5 RENAME TO amendment_parts;
    ALTER TABLE amendment_facts_v5 RENAME TO amendment_facts;
    CREATE INDEX review_ruling_rows_by_row ON review_ruling_rows (review_id);
    CREATE UNIQUE INDEX review_rulings_withdrawn ON review_rulings (withdraws)
        WHERE withdraws IS NOT NULL;
    """,
    """
    -- A reviewer of a joint row may leave it for its other owners, with a note of its own
    -- (docs/review.md, "Leaving a row for the other owner"). A leave decides nothing, so it is
    -- kept apart from the rulings, which every recompute reads, in a table of its own, as is
    -- its note, which is never a row's note: a hearth from before this one reads the rulings
    -- exactly as it did, and never sees a leave. Append-only, as the rulings are: an undo is a
    -- leave of its own that withdraws exactly one, once.
    CREATE TABLE review_leaves (
        id INTEGER PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        review_id TEXT NOT NULL,
        says TEXT,
        after INTEGER NOT NULL,
        at TEXT NOT NULL,
        withdraws INTEGER REFERENCES review_leaves (id),
        CHECK ((withdraws IS NULL) = (says IS NOT NULL))
    ) STRICT;
    CREATE INDEX review_leaves_by_row ON review_leaves (review_id);
    CREATE UNIQUE INDEX review_leaves_withdrawn ON review_leaves (withdraws)
        WHERE withdraws IS NOT NULL;
    CREATE TABLE review_leave_notes (
        leave_id INTEGER PRIMARY KEY REFERENCES review_leaves (id),
        text TEXT NOT NULL CHECK (length(text) > 0)
    ) STRICT;
    """,
    """
    -- The household's own key, which every number of a household-wide sequence a member is
    -- told is told through (hearth.told), so none of them reveals how many decisions others
    -- made. 32 bytes from SQLite's randomness, which it draws from the operating system's, made
    -- once here; it never leaves the engine.
    CREATE TABLE household_key (
        one INTEGER PRIMARY KEY CHECK (one = 1),
        key BLOB NOT NULL CHECK (length(key) = 32)
    ) STRICT;
    INSERT INTO household_key (one, key) VALUES (1, randomblob(32));
    """,
    """
    -- How the household's categories read: a label, a group, a place in the list, hidden when
    -- unused (docs/categories.md). Display alone: no recompute reads it, nor books.standing.
    -- Append-only, as the rulings are: what stands is each category's or group's latest act of
    -- each kind not taken back, and an undo is an act of its own that withdraws exactly one,
    -- once, with every act recorded beside it in one batch. Written only by hearth.catalogue.
    CREATE TABLE category_acts (
        id INTEGER PRIMARY KEY,
        member_id INTEGER NOT NULL REFERENCES members (id),
        at TEXT NOT NULL,
        subject TEXT NOT NULL CHECK (subject IN ('category', 'group')),
        name TEXT NOT NULL,
        action TEXT NOT NULL CHECK (
            action IN ('declare', 'label', 'group', 'position', 'hide', 'section', 'undo')
        ),
        said TEXT,
        batch INTEGER REFERENCES category_acts (id),
        withdraws INTEGER REFERENCES category_acts (id),
        CHECK ((action = 'undo') = (withdraws IS NOT NULL))
    ) STRICT;
    CREATE UNIQUE INDEX category_acts_withdrawn ON category_acts (withdraws)
        WHERE withdraws IS NOT NULL;
    CREATE INDEX category_acts_by_name ON category_acts (subject, name);
    """,
    """
    -- Two acts on the household's categories change the books (docs/categories.md): a
    -- category's kind, and forgetting what a rule learned. The log takes them, and the kinds a
    -- person set move into it, each as an act by nobody, the command line's, so a kind has one
    -- home, one history and one Undo. An act by nobody is only ever a kind.
    CREATE TABLE category_acts_v2 (
        id INTEGER PRIMARY KEY,
        member_id INTEGER REFERENCES members (id),
        at TEXT NOT NULL,
        subject TEXT NOT NULL CHECK (subject IN ('category', 'group', 'rule')),
        name TEXT NOT NULL,
        action TEXT NOT NULL CHECK (
            action IN (
                'declare', 'label', 'group', 'position', 'hide', 'section', 'undo',
                'kind', 'forget'
            )
        ),
        said TEXT,
        batch INTEGER REFERENCES category_acts_v2 (id),
        withdraws INTEGER REFERENCES category_acts_v2 (id),
        CHECK ((action = 'undo') = (withdraws IS NOT NULL)),
        CHECK (member_id IS NOT NULL OR action = 'kind')
    ) STRICT;
    INSERT INTO category_acts_v2
        (id, member_id, at, subject, name, action, said, batch, withdraws)
        SELECT id, member_id, at, subject, name, action, said, batch, withdraws
        FROM category_acts ORDER BY id;
    INSERT INTO category_acts_v2 (member_id, at, subject, name, action, said)
        SELECT NULL, set_at, 'category', account, 'kind', kind
        FROM category_kinds ORDER BY account;
    DROP TABLE category_kinds;
    DROP TABLE category_acts;
    ALTER TABLE category_acts_v2 RENAME TO category_acts;
    CREATE UNIQUE INDEX category_acts_withdrawn ON category_acts (withdraws)
        WHERE withdraws IS NOT NULL;
    CREATE INDEX category_acts_by_name ON category_acts (subject, name);
    """,
    """
    -- A third act on the household's categories changes the books (docs/categories.md):
    -- merging one category into another, every posting on it laid on the other at each
    -- recompute, the ledger untouched. The log takes it beside kinds and forgets; every act on
    -- record stays as it was.
    CREATE TABLE category_acts_v3 (
        id INTEGER PRIMARY KEY,
        member_id INTEGER REFERENCES members (id),
        at TEXT NOT NULL,
        subject TEXT NOT NULL CHECK (subject IN ('category', 'group', 'rule')),
        name TEXT NOT NULL,
        action TEXT NOT NULL CHECK (
            action IN (
                'declare', 'label', 'group', 'position', 'hide', 'section', 'undo',
                'kind', 'forget', 'merge'
            )
        ),
        said TEXT,
        batch INTEGER REFERENCES category_acts_v3 (id),
        withdraws INTEGER REFERENCES category_acts_v3 (id),
        CHECK ((action = 'undo') = (withdraws IS NOT NULL)),
        CHECK (member_id IS NOT NULL OR action = 'kind')
    ) STRICT;
    INSERT INTO category_acts_v3
        (id, member_id, at, subject, name, action, said, batch, withdraws)
        SELECT id, member_id, at, subject, name, action, said, batch, withdraws
        FROM category_acts ORDER BY id;
    DROP TABLE category_acts;
    ALTER TABLE category_acts_v3 RENAME TO category_acts;
    CREATE UNIQUE INDEX category_acts_withdrawn ON category_acts (withdraws)
        WHERE withdraws IS NOT NULL;
    CREATE INDEX category_acts_by_name ON category_acts (subject, name);
    """,
    """
    -- Making a category before any row books to it, the household's map of the bank's own
    -- categories onto its categories, and how the household started its categories, a set
    -- chosen or its own ledger (docs/categories.md): the log takes them beside every act
    -- before, the first two of which change the books; every act on record stays as it was.
    CREATE TABLE category_acts_v4 (
        id INTEGER PRIMARY KEY,
        member_id INTEGER REFERENCES members (id),
        at TEXT NOT NULL,
        subject TEXT NOT NULL CHECK (
            subject IN ('category', 'group', 'rule', 'bank', 'household')
        ),
        name TEXT NOT NULL,
        action TEXT NOT NULL CHECK (
            action IN (
                'declare', 'label', 'group', 'position', 'hide', 'section', 'undo',
                'kind', 'forget', 'merge', 'make', 'map', 'start'
            )
        ),
        said TEXT,
        batch INTEGER REFERENCES category_acts_v4 (id),
        withdraws INTEGER REFERENCES category_acts_v4 (id),
        CHECK ((action = 'undo') = (withdraws IS NOT NULL)),
        CHECK (member_id IS NOT NULL OR action = 'kind')
    ) STRICT;
    INSERT INTO category_acts_v4
        (id, member_id, at, subject, name, action, said, batch, withdraws)
        SELECT id, member_id, at, subject, name, action, said, batch, withdraws
        FROM category_acts ORDER BY id;
    DROP TABLE category_acts;
    ALTER TABLE category_acts_v4 RENAME TO category_acts;
    CREATE UNIQUE INDEX category_acts_withdrawn ON category_acts (withdraws)
        WHERE withdraws IS NOT NULL;
    CREATE INDEX category_acts_by_name ON category_acts (subject, name);
    """,
    """
    -- A Hosted Link session a member started from the Mac app and hearth has not heard the end
    -- of yet (docs/native.md, "Connecting a bank from the app"): at most one per member, through
    -- the Plaid account it was started with. A row is claimed, by one process and its random
    -- `claim`, before Plaid is asked for the session, so two at once never make two; it is
    -- sealed, `expires_at` set, once the Link token and the address it opens are sealed in
    -- vault_token beside it under the claim, never here. Whether the process that claimed a
    -- row not yet sealed is alive is told by a lock it holds, never by a clock.
    CREATE TABLE hosted_links (
        member_id INTEGER PRIMARY KEY REFERENCES members (id),
        claim TEXT NOT NULL,
        credentials TEXT NOT NULL,
        started_at TEXT NOT NULL,
        expires_at TEXT
    ) STRICT;
    -- Each Item a Hosted Link session took in, written in the very transaction that records
    -- the Item, so whoever follows the session after it is forgotten knows whether it connected
    -- a bank by this alone.
    CREATE TABLE hosted_link_items (
        claim TEXT NOT NULL,
        member_id INTEGER NOT NULL REFERENCES members (id),
        item_id TEXT NOT NULL,
        PRIMARY KEY (claim, item_id)
    ) STRICT;
    """,
    """
    -- A Hosted Link session may sign one of the member's own Items in again (Link's update
    -- mode) rather than connect a new bank: `item_id` names that Item, NULL for a new one
    -- (docs/native.md, "Signing in to a bank again from the app"). Still one row per member,
    -- so one live session of either kind.
    ALTER TABLE hosted_links ADD COLUMN item_id TEXT REFERENCES plaid_items (item_id);
    -- When its member signed the Item in again, so a process that syncs takes it up
    -- (``Refresher.take_up``); cleared by the next sync that finishes (``Registry.synced``).
    ALTER TABLE plaid_items ADD COLUMN signed_in_at TEXT;
    """,
)


class Newer(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """The database was written by a hearth newer than this one, which knows migrations this
    one does not: it is refused whole, never read as if it were this one's."""

    def __init__(self, version: int, known: int) -> None:
        super().__init__(
            f"hearth: this household was last opened by a newer hearth (schema {version}, this"
            f" one knows {known}). Update this copy to open it; nothing was changed."
        )
        self.version = version


class NotHousehold(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """Where a household's database should be is a file that is no SQLite database at all:
    refused in words, and left as it is."""

    def __init__(self, path: Path) -> None:
        super().__init__(f"hearth: {path} is not a Hearth household; nothing was changed.")


class KeyMissing(Exception):  # noqa: N818 - it names an outcome, as `Concealed` does
    """The household's key, which every number a member is told is told through
    (``hearth.told``), is not there: refused whole, in words, never made again, as a new key
    would read every token anyone holds as nothing, and say nothing of why."""

    def __init__(self) -> None:
        super().__init__(
            "hearth: this household's key is missing from its database, so Hearth cannot read"
            " back anything it told its members. Restore the household from a backup; nothing"
            " was changed."
        )


NO_KEY_SAID = "This household's key is missing. Restore the household from a backup to open it."
"""What the Mac app is told, in its own words, of a household whose key is missing."""

KEY_TABLE = "household_key"
"""Where the household's key is kept (``hearth.told``)."""


def require_key(conn: sqlite3.Connection) -> None:
    """Refuse a household whose key is missing (`KeyMissing`): one whose database has the
    table the key is kept in, as every one this hearth migrated does, but not exactly one
    key in it. Never makes one."""
    (tables,) = conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = ?", (KEY_TABLE,)
    ).fetchone()
    if not tables:
        return
    (keys,) = conn.execute(f"SELECT count(*) FROM {KEY_TABLE}").fetchone()  # noqa: S608 - a literal
    if keys != 1:
        raise KeyMissing


def refuse_keyless(path: Path) -> None:
    """Refuse the database at `path` if its key is missing (`KeyMissing`), read as the file
    stands (`as_it_stands`), so the refusal itself writes nothing beside it and copies nothing;
    one not there yet, or empty, passes. A key taken out since the log was last written back is
    refused when the database is opened (`initialise`). One SQLite cannot read for damage is no
    household this hearth can open (`NotHousehold`)."""
    try:
        with as_it_stands(path) as conn:
            if conn is not None:
                require_key(conn)
    except sqlite3.DatabaseError as error:
        raise NotHousehold(path) from error


NEWER_SAID = "This household was last opened by a newer Hearth. Update this copy to open it."
"""What the Mac app is told, in its own words, of a household a newer hearth wrote."""

NOT_HOUSEHOLD_SAID = "This is not a Hearth household. Choose the folder a household is kept in."
"""What the Mac app is told, in its own words, of a data folder whose database is no database."""

SQLITE = b"SQLite format 3\x00"
"""How every SQLite database file begins."""


BUSY_FOR = 5.0
"""How long a statement waits for another connection to let go, as `busy_timeout` says."""


def storable(text: str) -> bool:
    """Whether `text` can be kept as SQLite keeps text, in UTF-8: not a lone surrogate, which
    a JSON request may spell (``"\\ud800"``) and nothing can encode, so it is refused as any
    malformed request is rather than fail on its way in."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, autocommit=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {int(BUSY_FOR * 1000)}")
    return conn


def holds_household(path: Path) -> bool:
    """Whether the app database at `path` holds a household: one member at least.

    A data directory with no app database, an empty one, or one with no member yet holds no
    household, whatever else is in it: nobody can sign in to it, and nothing in it is anyone's.
    Read as the next process to open it will find it, a member a crash left only in the
    write-ahead log included, and writing nothing at or beside it: from the file as it stands
    where a member is in it (`as_it_stands`), and only otherwise from a copy (`snapshot`)."""
    if member_as_it_stands(path):
        return True
    with snapshot(path) as conn:
        return conn is not None and has_member(conn)


def opened_with_member(path: Path) -> bool:
    """Whether the app database at `path`, opened as hearth opens it, its log and any journal
    recovered, has a member: what a bridge goes by once it is started, whatever ``hearth bridge
    --which`` read beforehand (``datadir.start_for``). It opens the household itself, as the
    bridge is about to, so it is for a start that goes on to open it, never for `--which`."""
    if not path.is_file():
        return False
    conn = connect(path)
    try:
        return has_member(conn)
    finally:
        conn.close()


def member_as_it_stands(path: Path) -> bool:
    """Whether the database file at `path`, as it stands, has a member, read without its log
    or journal (`as_it_stands`). A household's members are written back into its file within
    moments of being added, and never all taken out, so a household any process has closed
    is found here without copying it; False says only that a copy must be read to know."""
    with as_it_stands(path) as conn:
        return conn is not None and has_member(conn)


@contextmanager
def as_it_stands(path: Path) -> Iterator[sqlite3.Connection | None]:
    """A connection to the database file at `path` as it stands, opened `immutable`, so SQLite
    writes nothing at or beside it, not even a shared-memory file, and reads neither its log nor
    its journal; None where no database is (none there, or an empty file) or where a journal
    beside it means the file may hold a transaction half written, which only a recovery reads
    rightly (`snapshot`)."""
    journal = path.with_name(f"{path.name}-journal")
    if not path.is_file() or path.stat().st_size == 0 or journal.exists():
        yield None
        return
    conn = sqlite3.connect(f"{path.as_uri()}?immutable=1", uri=True, autocommit=True)
    try:
        yield conn
    finally:
        conn.close()


def has_member(conn: sqlite3.Connection) -> bool:
    """Whether the database on `conn` has a member: its members table, and a row in it."""
    (tables,) = conn.execute(
        "SELECT count(*) FROM sqlite_schema WHERE type = 'table' AND name = 'members'"
    ).fetchone()
    if not tables:
        return False
    (found,) = conn.execute("SELECT EXISTS (SELECT 1 FROM members)").fetchone()
    return bool(found)


@contextmanager
def snapshot(path: Path) -> Iterator[sqlite3.Connection | None]:
    """A connection to what the database at `path` holds as the next process to open it will
    find it, or None where no database is (none there, or an empty file).

    It reads a copy, made in a folder of its own outside the household's: SQLite opening the
    database itself, even read only, may make its shared-memory file, write back its
    write-ahead log and delete it on closing, or roll back a transaction a crash left undone,
    while a copy of the database, its log and its journal is recovered as the next opening
    would recover the database, and nothing at or beside `path` changes, not a byte and not a
    file. The copy is of one moment (`_copy_whole`): made again until no file changed while it
    was made, so a process writing its log back as it closes, as one that founded a household a
    moment ago does, never leaves half of each in it.

    It is only for a database with no member in its file (`member_as_it_stands`): one nobody
    has used, or one founded a moment ago, which holds nothing of anyone's money yet. The copy
    is in a folder only its owner may open (0700, as ``tempfile`` makes one), removed on every
    way out of the block, an error included."""
    if not path.is_file() or path.stat().st_size == 0:
        yield None
        return
    with tempfile.TemporaryDirectory(prefix="hearth-read-") as folder:
        copy = Path(folder) / path.name
        _copy_whole(path, copy)
        conn = sqlite3.connect(copy, autocommit=True)
        try:
            yield conn
        finally:
            conn.close()


COPY_TRIES = 50
"""How many times a copy is made again while the database changes under it (`_copy_whole`)."""


def _copy_whole(path: Path, copy: Path) -> None:
    """Copy the database at `path`, its log and its journal, to `copy`, as one moment holds
    them: made again until no file changed while it was copied, as a process closing the
    database it founded a moment ago changes them, writing its log back into the file and
    deleting it. A copy taken halfway through that would hold the file from before and no log,
    so a household just founded would read as a database nobody has used, or as somebody's.
    Raises `sqlite3.DatabaseError` if the files never stay still for a whole copy."""
    sources = [path.with_name(path.name + suffix) for suffix in ("", "-wal", "-journal")]
    for _ in range(COPY_TRIES):
        before = [_stamp(source) for source in sources]
        for source in sources:
            target = copy.with_name(copy.name + source.name.removeprefix(path.name))
            target.unlink(missing_ok=True)
            if before[sources.index(source)] is not None:
                with suppress(FileNotFoundError):
                    shutil.copyfile(source, target)
        if [_stamp(source) for source in sources] == before:
            return
        # Whatever was changing it, writing its log back for one, takes moments.
        time.sleep(0.01)
    raise sqlite3.DatabaseError(f"{path.name} kept changing while it was read")


def _stamp(path: Path) -> tuple[int, int, int] | None:
    """What says a file changed: its inode, size and last change, or None if it is not there."""
    try:
        found = path.stat()
    except FileNotFoundError:
        return None
    return (found.st_ino, found.st_size, found.st_mtime_ns)


FILLED_BY_SCHEMA = {KEY_TABLE: 1}
"""The most rows each table the schema fills by itself may hold in an app database nobody used:
the household's key, made by the migration that adds its table. Every other table is filled
only by a household's use, so a row in any of them is something a founder must not inherit."""


@cache
def schema() -> tuple[tuple[str, str, str, str | None], ...]:
    """Every object this hearth's schema makes, each by its kind, name, table and the SQL that
    made it, built afresh in memory by the same migrations every database is."""
    conn = sqlite3.connect(":memory:", autocommit=True)
    try:
        migrate(conn)
        return schema_of(conn)
    finally:
        conn.close()


def schema_of(conn: sqlite3.Connection) -> tuple[tuple[str, str, str, str | None], ...]:
    """Every object in the database on `conn`: its kind, name, table and SQL, in order."""
    rows = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema").fetchall()
    return tuple(sorted((tuple(row) for row in rows), key=lambda row: (row[0], row[1])))


def unused(conn: sqlite3.Connection) -> bool:
    """Whether the database on `conn` is one nobody has used, so a founder may take it up:
    nothing in it at all, as founding leaves it before its one transaction, or exactly what this
    hearth's schema makes (`schema`), every table, column, index, view and trigger, holding no
    row but its key (`FILLED_BY_SCHEMA`). Anything else is somebody's, never a founder's to
    inherit: an older schema, anything the schema does not make, a row, a damaged page or a
    broken reference."""
    if {row[1] for row in conn.execute("PRAGMA database_list")} - {"main", "temp"}:
        return False
    if conn.execute("PRAGMA application_id").fetchone()[0] != 0:
        return False
    if [tuple(row) for row in conn.execute("PRAGMA integrity_check")] != [("ok",)]:
        return False
    if conn.execute("PRAGMA foreign_key_check").fetchall():
        return False
    found = schema_of(conn)
    (version,) = conn.execute("PRAGMA user_version").fetchone()
    if not found:
        return int(version) == 0
    if version != len(MIGRATIONS) or found != schema():
        return False
    for kind, name, _table, _sql in found:
        if kind != "table":
            continue
        quoted = name.replace('"', '""')
        (rows,) = conn.execute(f'SELECT count(*) FROM "{quoted}"').fetchone()  # noqa: S608
        if rows > FILLED_BY_SCHEMA.get(name, 0):
            return False
    return True


def lay_schema(conn: sqlite3.Connection) -> None:
    """In the transaction open on `conn`, over a database nobody has used (`unused`), lay this
    hearth's whole schema and give it a key of its own, whatever key was there: so a household
    is founded with its schema in the one transaction that adds its founder, and nobody who
    could read the folder before it was founded knows the key every token is told through."""
    (version,) = conn.execute("PRAGMA user_version").fetchone()
    for script in MIGRATIONS[version:]:
        conn.executescript(script)
    conn.execute(f"PRAGMA user_version = {len(MIGRATIONS)}")
    conn.execute(f"DELETE FROM {KEY_TABLE}")  # noqa: S608 - a literal
    conn.execute(f"INSERT INTO {KEY_TABLE} (one, key) VALUES (1, randomblob(32))")  # noqa: S608


def create_private(path: Path) -> None:
    """Make an empty file for a database at `path`, readable and writable by its owner alone,
    unless one is there: SQLite makes its log and shared-memory files beside a database with
    the database's own permissions, so they are the owner's alone too."""
    with suppress(FileExistsError):
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))


def initialise(path: Path) -> None:
    """Create the database if needed, its owner's alone, and bring its schema up to date."""
    create_private(path)
    conn = connect(path)
    try:
        use_wal(conn)
        migrate(conn)
        require_key(conn)
    finally:
        conn.close()


def use_wal(conn: sqlite3.Connection) -> None:
    """Put the database in write-ahead logging, waiting while another connection holds it.

    Switching needs the database to itself, and SQLite answers "locked" at once rather than
    wait as it does for other statements, so two processes starting on a new database would
    otherwise fail one of them.
    """
    deadline = time.monotonic() + BUSY_FOR
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError as error:
            if "locked" not in str(error) or time.monotonic() > deadline:
                raise
            time.sleep(0.01)
        else:
            return


def refuse_newer(path: Path, migrations: Sequence[str] = MIGRATIONS) -> None:
    """Refuse the database at `path` if a newer hearth wrote it, one past `migrations`
    (`Newer`), or if it is no SQLite database at all (`NotHousehold`), read only, so the
    refusal itself writes nothing. A database not there yet, an empty file, which SQLite takes
    as a new database, and one of this hearth's pass; so does a damaged one, whose header no
    version can be read from, which SQLite then refuses in its own words."""
    if not path.is_file():
        return
    # Read from SQLite's file header without opening the database, which in write-ahead
    # logging would make its shared-memory file. One a newer hearth is writing this moment,
    # its version still in its log, `migrate` refuses too.
    with path.open("rb") as file:
        header = file.read(100)
    if not header:
        return
    if not header.startswith(SQLITE):
        raise NotHousehold(path)
    if len(header) < 100 or not _whole(header):
        return
    found = int.from_bytes(header[60:64], "big")
    if found > len(migrations):
        raise Newer(found, len(migrations))


def _whole(header: bytes) -> bool:
    """Whether an SQLite header reads as one: its page size a power of two from 512 to 65536
    (1 standing for 65536), and the three payload fractions SQLite fixes at 64, 32 and 32."""
    size = int.from_bytes(header[16:18], "big")
    size = 65536 if size == 1 else size
    return 512 <= size <= 65536 and size & (size - 1) == 0 and header[21:24] == b"\x40\x20\x20"


def migrate(conn: sqlite3.Connection, migrations: Sequence[str] = MIGRATIONS) -> None:
    """Apply each migration the database has not had, one transaction apiece.

    The version is read inside each migration's transaction, so a process starting up beside
    another, the server and a command run at the same moment, never applies one twice.
    """
    (found,) = conn.execute("PRAGMA user_version").fetchone()
    if found > len(migrations):
        raise Newer(found, len(migrations))
    for number, script in enumerate(migrations, start=1):
        with transaction(conn):
            (version,) = conn.execute("PRAGMA user_version").fetchone()
            if version >= number:
                continue
            conn.executescript(script)
            conn.execute(f"PRAGMA user_version = {number}")


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Group statements atomically on an autocommit connection."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
