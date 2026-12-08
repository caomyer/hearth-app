"""Command-line entry point: ``hearth serve``, ``hearth add-member``, ``hearth add-account``,
``hearth accounts``, ``hearth categories``, ``hearth import-ledger``, ``hearth match-accounts``,
``hearth plaid``, ``hearth compare``, ``hearth export``, ``hearth demo`` and ``hearth bridge``.

No command makes a live Plaid call unless it is approved on the command line: ``hearth serve
--approve-plaid OPERATION`` for the web pages, ``hearth bridge --approve-plaid OPERATION`` for
the native app, which starts it so from its own switches, and ``--approved`` for each ``hearth
plaid`` command that calls Plaid. Without it, they refuse before anything is sent.

``hearth serve``, ``hearth bridge`` and ``hearth plaid`` note what they ask of Plaid in
``hearth.log`` in the data directory (``hearth.runlog``).

``hearth bridge`` and ``hearth demo --bridge`` answer the native app over standard input and
output and open no port (``hearth.native``). They write nothing but replies to standard output.
``hearth bridge`` answers nothing about the household until the app signs in as a member over
that wire; ``hearth demo --bridge`` is signed in as the invented household's first member.
``hearth bridge --found`` starts only where no household is, answers as signed out, and founds
the household over that wire with its first member, who chose their password
(``hearth.native.founding``); ``hearth demo --bridge --from-zero`` does so in a throwaway
directory, with hearth's stand-in for Plaid.
"""

import argparse
import signal
import sqlite3
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from pathlib import Path

import uvicorn
from beancount.core.data import Open, Transaction

from hearth import (
    accounts,
    auth,
    base,
    books,
    categories,
    comparison,
    datadir,
    db,
    demo,
    ledger_import,
    matching,
    members,
    runlog,
)
from hearth.accounts import AccountRejectedError
from hearth.app import create_app
from hearth.clock import Clock, system_clock
from hearth.config import DATABASE_FILE, FEED_FILE, Settings, data_dir_from_environment
from hearth.datadir import Start
from hearth.disclosure import may_learn, rulings_in
from hearth.members import MemberRejectedError, normalise_username
from hearth.native import stdio
from hearth.native.bridge import Bridge, Outcome
from hearth.native.founding import Founder
from hearth.native.importer import Importer
from hearth.native.linking import Linker, stdin_lines
from hearth.plaid import booking, export, feed
from hearth.plaid import cli as plaid_cli
from hearth.plaid.approval import DESCRIPTIONS, Approval, Operation
from hearth.plaid.setup import PlaidSetup
from hearth.refresh import ASKING, Refresher
from hearth.reports.common import is_balance_sheet
from hearth.valuation import pricetable


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="hearth", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="serve the household on this machine")
    _add_address(serve)
    serve.add_argument(
        "--approve-plaid",
        action="append",
        default=[],
        choices=[operation.value for operation in Operation],
        metavar="OPERATION",
        help="approve one kind of live Plaid call for this run: "
        + "; ".join(f"{op.value}: {DESCRIPTIONS[op]}" for op in Operation),
    )
    serve.add_argument(
        "--tls-cert",
        type=Path,
        metavar="PEM",
        help="serve over HTTPS with this certificate for localhost, with --tls-key, which also"
        " lets Plaid bring a member back from a bank that signs in on its own page",
    )
    serve.add_argument("--tls-key", type=Path, metavar="PEM", help="the certificate's key")

    plaid = commands.add_parser("plaid", help="the household's Plaid connections")
    plaid_commands = plaid.add_subparsers(dest="plaid_command", required=True)
    plaid_commands.add_parser(
        "items", help="list every connection and each Plaid account's allowance (no live call)"
    )
    sync = plaid_commands.add_parser("sync", help="bring every connection up to date (a live call)")
    sync.add_argument("--approved", action="store_true", help="the captain approved this live call")
    held = plaid_commands.add_parser(
        "holdings",
        help="store today's price of every connected brokerage's holdings (a live call; the"
        " first adds Plaid's Investments product to the brokerage's Item)",
    )
    held.add_argument("--approved", action="store_true", help="the captain approved this live call")
    activity = plaid_commands.add_parser(
        "activity",
        help="keep every connected brokerage's trades, dividends and other activity (a live"
        " call; the first adds Plaid's Investments Transactions subscription to the Item)",
    )
    activity.add_argument(
        "--approved", action="store_true", help="the captain approved this live call"
    )
    activity.add_argument(
        "--explain",
        action="store_true",
        help="say, in counts alone, how far the activity kept explains each step between what"
        " a brokerage said it holds (no live call; reads the feed and writes nothing)",
    )
    remove = plaid_commands.add_parser(
        "remove", help="remove one connection at Plaid, freeing its slot (live and irreversible)"
    )
    remove.add_argument("item_id")
    remove.add_argument("--approved", action="store_true", help="the captain approved this call")
    adopt = plaid_commands.add_parser(
        "adopt",
        help="say what a Plaid Item made outside hearth offers and, with --confirm, hold it as a"
        " member's connection without using a slot (live reads)",
    )
    adopt.add_argument("--member", required=True, metavar="USERNAME", help="whose it becomes")
    adopt.add_argument(
        "--token-file",
        required=True,
        metavar="PATH",
        help="a file holding the Item's access token, or - to read it from standard input;"
        " never the token itself, which the shell's history would keep",
    )
    adopt.add_argument(
        "--confirm",
        metavar="ITEM_ID",
        help="adopt the Item a run without it showed; without it nothing is written",
    )
    adopt.add_argument("--approved", action="store_true", help="the captain approved these reads")

    add = commands.add_parser("add-member", help="add a member and print their one-time password")
    add.add_argument("username")
    add.add_argument("--name", required=True, help="the name the household sees")
    add.add_argument(
        "--admin", action="store_true", help="let them add members and reset passwords"
    )

    claim = commands.add_parser(
        "add-account",
        help="say who owns one of an inherited ledger's accounts; nobody sees it until then",
    )
    claim.add_argument("ledger_account", help="as the ledger names it, e.g. Assets:Bank:Checking")
    claim.add_argument("--name", required=True, help="the name the household sees")
    claim.add_argument(
        "--owner",
        action="append",
        required=True,
        metavar="USERNAME",
        help="a member who owns it; give it once per owner for a joint account",
    )
    commands.add_parser(
        "accounts", help="list the books' accounts and who owns each (never writes a ledger)"
    )
    kinds = commands.add_parser(
        "categories",
        help="list the books' income and expense accounts and what kind of money each is, as"
        " guessed from its name or as set; with --kind or --guess, change one first",
    )
    kinds.add_argument(
        "--kind",
        action="append",
        default=[],
        metavar="ACCOUNT=KIND",
        help="say what kind an account is: pay, investment-income or other-income under"
        " Income; spending, tax or not-spending under Expenses; give it once per account",
    )
    kinds.add_argument(
        "--guess",
        action="append",
        default=[],
        metavar="ACCOUNT",
        help="forget the kind set for an account, and guess it from its name again",
    )

    bring = commands.add_parser(
        "import-ledger",
        help="import a beancount ledger kept before hearth, once: hearth keeps a frozen copy of"
        " it in the data directory and reads that from then on (never writes the ledger)",
    )
    bring.add_argument("ledger", type=Path, help="the file the ledger is opened from")

    match = commands.add_parser(
        "match-accounts",
        help="say which of the imported ledger's accounts each connected account is, with the"
        " evidence, and with --confirm record it (no live call; books nothing differently)",
    )
    match.add_argument(
        "--confirm",
        action="append",
        default=[],
        metavar="PLAID_ACCOUNT[=LEDGER_ACCOUNT]",
        help="match a connected account to the account proposed for it, or to the imported"
        " ledger's account named; give it once per account",
    )
    match.add_argument(
        "--claim",
        action="store_true",
        help="move an account hearth keeps itself onto an account of the imported ledger nobody"
        " has claimed even where the ledger does not record that it is that account, giving"
        " its owners the account's whole history",
    )

    against = commands.add_parser(
        "compare",
        help="hold hearth's own books against a ledger the household kept before, account by"
        " account (reads only, prints only)",
    )
    against.add_argument("ledger", type=Path, help="the ledger to compare with, read only")
    against.add_argument(
        "--cycles",
        type=Path,
        metavar="RUN_JSON",
        help="a beancount_nextgen import's run.json: compare at the close of every statement"
        " cycle it reconciled, and the day before each opens",
    )
    against.add_argument(
        "--monthly",
        action="store_true",
        help="compare at every month end both books reach (the default without --cycles)",
    )
    against.add_argument(
        "--account",
        action="append",
        default=[],
        metavar="ACCOUNT",
        help="narrow to an account under investigation, once a full run shows where the books"
        " differ; give it once per account",
    )

    handover = commands.add_parser(
        "export",
        help="write one member's accounts and posted rows to a file a ledger kept outside hearth"
        " can import from (no live call; reads no ledger)",
    )
    handover.add_argument("--member", required=True, metavar="USERNAME")
    handover.add_argument(
        "--out",
        type=Path,
        metavar="PATH",
        help="where to write it; by default export.json in the data directory",
    )

    try_it = commands.add_parser(
        "demo", help="serve an invented household from a throwaway directory"
    )
    _add_address(try_it)
    try_it.add_argument(
        "--first-review",
        action="store_true",
        help="two years of history, none of it reviewed yet, as on the day of a first import",
    )
    try_it.add_argument(
        "--many-accounts",
        action="store_true",
        help="a hundred and more accounts more, nested as a long-kept ledger nests them",
    )
    try_it.add_argument(
        "--from-zero",
        action="store_true",
        help="a household on its first day: members only, no ledger, banks to connect; with"
        " --bridge, not even a member yet: the app founds it over the wire",
    )
    try_it.add_argument(
        "--connected",
        action="store_true",
        help="with --bridge --from-zero, connect the founder's invented banks through the"
        " stand-in once the household is founded, whose each account is not yet said, so the"
        " first run's later steps can be tried",
    )
    try_it.add_argument(
        "--needs-sign-in",
        action="store_true",
        help="with --connected, the last of the founder's invented banks then wants its member"
        " to sign in again, so the app's Sign in again can be tried through --link",
    )
    try_it.add_argument(
        "--as-of",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="the invented household as it stood on that day, so what waits for review is the"
        " same whichever day it runs, as the Mac app's tests need",
    )
    try_it.add_argument(
        "--set-aside",
        type=_days_set_aside,
        default=None,
        metavar="DAYS",
        help="leave the last DAYS days waiting for review instead of the last week, as a"
        " demonstration of Review wants (1 to 365)",
    )

    try_it.add_argument(
        "--bridge",
        action="store_true",
        help="answer the native app over standard input and output, as its first member,"
        " and open no port",
    )
    try_it.add_argument(
        "--link",
        action="store_true",
        help="with --dir, connect one invented bank for the member the native app signs in"
        " as, as hearth link does for a real household, in the household --bridge --from-zero"
        " --dir founded there, then exit",
    )
    try_it.add_argument(
        "--dir",
        type=Path,
        metavar="DIRECTORY",
        help="with --bridge --from-zero, found the household in this empty directory, which"
        " is left for whoever made it to remove, rather than in one of the demo's own; with"
        " --link, the directory such a demo was started with",
    )

    try_it.add_argument(
        "--as",
        dest="viewer",
        metavar="USERNAME",
        help="with --bridge, answer as this member of the invented household instead of its"
        " first, to see it as another member does",
    )

    _add_asking(
        try_it,
        "with --bridge, let the app sync the invented household's banks, every one of them"
        " hearth's stand-in for Plaid: ",
    )

    bridge = commands.add_parser(
        "bridge",
        help="answer the native app over standard input and output, once it signs in as a"
        " member, and open no port",
    )
    _add_asking(bridge, "approve one kind of live Plaid call the app's syncs may make: ")
    bridge.add_argument(
        "--found",
        action="store_true",
        help="where no household is yet, answer as signed out until the app founds one over the"
        " wire with its first member, an admin with the password they chose; refused where a"
        " household is",
    )
    bridge.add_argument(
        "--which",
        action="store_true",
        help="say which start the data directory needs and start none: found, sign-in, or"
        " refused and why (not_ours, not_empty, newer, not_household, no_key)",
    )

    link = commands.add_parser(
        "link",
        help="connect one bank, or sign one of their connections in again, for the member the"
        " native app signs in as, through Plaid's Hosted Link in their own browser, then exit;"
        " started by the app for one click on Connect a bank or Sign in again, approved for"
        " exactly that: --approve-plaid link --approve-plaid read",
    )
    link.add_argument(
        "--approve-plaid",
        action="append",
        default=[],
        choices=sorted(op.value for op in LINKING),
        metavar="OPERATION",
        help="approve one kind of live Plaid call; both are needed: "
        + "; ".join(f"{op.value}: {DESCRIPTIONS[op]}" for op in sorted(LINKING)),
    )

    arguments = parser.parse_args(argv)
    if arguments.command == "bridge" and arguments.which:
        if arguments.found or arguments.approve_plaid:
            parser.error("--which goes with nothing else")
        # Asked before anything is opened: which start the folder needs, and nothing more.
        start, why = datadir.start_for(data_dir_from_environment())
        print(start.value if why is None else f"{start.value} {why}", flush=True)
        return
    try:
        if arguments.command != "demo":
            # A household a newer hearth wrote is refused whole, in words, before anything is
            # written beside it; the Mac app's bridge tells the app so instead.
            try:
                _refuse_what_is_not_ours(data_dir_from_environment())
            except db.Newer:
                if arguments.command not in _APP:
                    raise
                stdio.serve_refused(sys.stdin, _write_reply, stdio.NEWER, db.NEWER_SAID)
                return
            except db.NotHousehold:
                if arguments.command not in _APP:
                    raise
                stdio.serve_refused(
                    sys.stdin, _write_reply, stdio.NOT_HOUSEHOLD, db.NOT_HOUSEHOLD_SAID
                )
                return
            except db.KeyMissing:
                if arguments.command not in _APP:
                    raise
                stdio.serve_refused(sys.stdin, _write_reply, stdio.NO_KEY, db.NO_KEY_SAID)
                return
        try:
            _command(parser, arguments)
        except db.KeyMissing:
            # Found as the household's database is opened; the bridge tells the app so.
            if arguments.command not in _APP:
                raise
            stdio.serve_refused(sys.stdin, _write_reply, stdio.NO_KEY, db.NO_KEY_SAID)
    except (db.Newer, db.NotHousehold, db.KeyMissing, datadir.NotOurs) as refused:
        sys.exit(str(refused))


_APP = ("bridge", "link")
"""The commands the native app starts, which tell it over their wire why a household is
refused rather than exiting with words it never reads."""


def _refuse_what_is_not_ours(data_dir: Path) -> None:
    """Refuse a household either of whose databases a newer hearth wrote, the app's or the
    feed's, each by its own migrations, one that is no database at all, or one whose key is
    missing, reading only."""
    db.refuse_newer(data_dir / DATABASE_FILE)
    db.refuse_newer(data_dir / FEED_FILE, feed.MIGRATIONS)
    db.refuse_keyless(data_dir / DATABASE_FILE)


def _command(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> None:
    match arguments.command:
        case "serve":
            if (arguments.tls_cert is None) != (arguments.tls_key is None):
                parser.error("--tls-cert and --tls-key go together")
            tls = (arguments.tls_cert, arguments.tls_key) if arguments.tls_cert else None
            _serve(arguments.host, arguments.port, Approval.of(arguments.approve_plaid), tls)
        case "plaid":
            settings = Settings.from_environment()
            runlog.configure(settings.data_dir)
            try:
                code = plaid_cli.run(arguments, settings)
            finally:
                runlog.stop(settings.data_dir)
            sys.exit(code)
        case "add-member":
            _add_member(arguments.username, arguments.name, is_admin=arguments.admin)
        case "add-account":
            _add_account(arguments.ledger_account, arguments.name, arguments.owner)
        case "accounts":
            _list_accounts()
        case "categories":
            _categories(arguments.kind, arguments.guess)
        case "import-ledger":
            _import_ledger(arguments.ledger)
        case "match-accounts":
            _match_accounts(arguments.confirm, claim=arguments.claim)
        case "compare":
            _compare(
                arguments.ledger,
                arguments.cycles,
                monthly=arguments.monthly or arguments.cycles is None,
                accounts=arguments.account,
            )
        case "export":
            _export(arguments.member, arguments.out)
        case "demo":
            if arguments.link:
                if arguments.dir is None or _other_demo_options(arguments, "link", "dir"):
                    parser.error("--link goes with --dir and nothing else")
                _demo_link(arguments.dir)
                return
            if arguments.dir is not None and not (arguments.bridge and arguments.from_zero):
                parser.error("--dir goes with --bridge --from-zero, or with --link")
            if arguments.viewer and arguments.from_zero:
                parser.error("--as does not go with --from-zero: the household has no member yet")
            if arguments.as_of and arguments.from_zero:
                parser.error("--as-of does not go with --from-zero")
            if arguments.approve_plaid and not arguments.bridge:
                parser.error("--approve-plaid goes with --bridge")
            if arguments.viewer and not arguments.bridge:
                parser.error("--as goes with --bridge")
            if arguments.set_aside is not None and (arguments.first_review or arguments.from_zero):
                parser.error("--set-aside goes with neither --first-review nor --from-zero")
            set_aside = demo.SET_ASIDE_DAYS if arguments.set_aside is None else arguments.set_aside
            if arguments.connected and not (arguments.from_zero and arguments.bridge):
                parser.error("--connected goes with --bridge --from-zero")
            if arguments.needs_sign_in and not arguments.connected:
                parser.error("--needs-sign-in goes with --bridge --from-zero --connected")
            if arguments.from_zero and arguments.bridge:
                _demo_founding(
                    Approval.of(arguments.approve_plaid),
                    connected=arguments.connected,
                    needs_sign_in=arguments.needs_sign_in,
                    directory=arguments.dir,
                )
            elif arguments.from_zero:
                _demo_from_zero(arguments.host, arguments.port)
            elif arguments.bridge:
                approval = Approval.of(arguments.approve_plaid)
                _demo_bridge(
                    approval,
                    first_review=arguments.first_review,
                    many=arguments.many_accounts,
                    as_of=arguments.as_of,
                    viewer=arguments.viewer,
                    set_aside=set_aside,
                )
            else:
                _demo(
                    arguments.host,
                    arguments.port,
                    first_review=arguments.first_review,
                    many=arguments.many_accounts,
                    as_of=arguments.as_of,
                    set_aside=set_aside,
                )
        case "bridge":
            _bridge(Approval.of(arguments.approve_plaid), found=arguments.found)
        case "link":
            approval = Approval.of(arguments.approve_plaid)
            if approval.operations != LINKING:
                parser.error("hearth link is started --approve-plaid link --approve-plaid read")
            _link(approval)


LINKING = frozenset({Operation.LINK, Operation.READ})
"""What ``hearth link`` is approved for, exactly: making one Item and reading its institution."""


def _other_demo_options(arguments: argparse.Namespace, *allowed: str) -> bool:
    """Whether `hearth demo` was given any option but `allowed`."""
    given = {
        "bridge": arguments.bridge,
        "link": arguments.link,
        "dir": arguments.dir is not None,
        "from_zero": arguments.from_zero,
        "first_review": arguments.first_review,
        "many_accounts": arguments.many_accounts,
        "connected": arguments.connected,
        "needs_sign_in": arguments.needs_sign_in,
        "as_of": arguments.as_of is not None,
        "set_aside": arguments.set_aside is not None,
        "viewer": arguments.viewer is not None,
        "approve_plaid": bool(arguments.approve_plaid),
    }
    return any(on for name, on in given.items() if name not in allowed)


def _days_set_aside(text: str) -> int:
    """How many of the invented household's last days wait for review: a whole number of 1 to
    365, or the command line refuses it."""
    try:
        days = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is no number of days") from None
    if not 1 <= days <= 365:
        raise argparse.ArgumentTypeError("--set-aside is 1 to 365 days")
    return days


def _add_address(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)


def _add_asking(parser: argparse.ArgumentParser, what: str) -> None:
    """``--approve-plaid`` for the native app's bridge: only what a sync asks, never linking a
    bank or removing a connection, which the app does not do."""
    parser.add_argument(
        "--approve-plaid",
        action="append",
        default=[],
        choices=sorted(operation.value for operation in ASKING),
        metavar="OPERATION",
        help=what + "; ".join(f"{op.value}: {DESCRIPTIONS[op]}" for op in sorted(ASKING)),
    )


type Tls = tuple[Path, Path]
"""A certificate and its key, both PEM files."""


def redirect_uri(port: int) -> str:
    """Where Plaid brings a member back after a bank's own sign-in, exactly as it must be
    allowed in the Plaid dashboard. Always ``localhost``, so the address to register never
    depends on how a page was reached. Port 443 is left out, as a browser leaves it out of the
    address it reports."""
    address = "localhost" if port == 443 else f"localhost:{port}"
    return f"https://{address}/connect/oauth"


def _serve(host: str, port: int, approval: Approval, tls: Tls | None = None) -> None:
    settings = Settings.from_environment()
    if tls is not None:
        settings = replace(settings, secure_cookies=True)
    # What an import or a check that died left behind, which nothing names.
    base.sweep_at_start(settings.data_dir, settings.ledger_base)
    approved = ", ".join(sorted(op.value for op in approval.operations)) or "none"
    print(f"Live Plaid calls approved for this run: {approved}.", flush=True)
    # Plaid's production returns only to an https address, so only HTTPS offers a way back.
    uri = redirect_uri(port) if tls is not None else None
    setup = PlaidSetup(approval=approval, redirect_uri=uri)
    if uri is not None:
        print(
            f"Open Hearth at {uri.removesuffix('/connect/oauth')}. Plaid brings members back from"
            f" a bank's own sign-in to {uri}, which must be one of the Plaid account's allowed"
            " redirect URIs.",
            flush=True,
        )
    else:
        print(
            "Not served over HTTPS: Plaid opens each bank's own sign-in in a window of its own"
            " and offers no way back to a bank that takes over the tab. --tls-cert and --tls-key"
            " offer one (docs/connections.md).",
            flush=True,
        )
    _run(
        settings,
        books.from_household(settings, rulings=rulings_in, learns=may_learn),
        host,
        port,
        setup,
        tls,
    )


def _run(
    settings: Settings,
    establish: books.Establish,
    host: str,
    port: int,
    plaid: PlaidSetup,
    tls: Tls | None = None,
) -> None:
    """Serve, recomputing at start-up and then every morning (decision 6), and whenever what
    the books are computed from changes without this process, as when `hearth plaid sync` is
    run by hand (`books.Bookkeeper.recompute_on_change`).

    The app is created first, as that brings both databases up to date, so the first
    recompute and the first sync never find a database part way through being created.
    """
    log = runlog.configure(settings.data_dir)
    print(f"Hearth notes what it asks of Plaid in {log}", flush=True)
    try:
        bookkeeper = books.Bookkeeper(
            establish,
            system_clock,
            standing=lambda: books.standing(settings),
            syncing=lambda now: books.syncing(settings, now),
        )
        app = create_app(settings, bookkeeper, plaid=plaid)
        bookkeeper.recompute_daily()
        bookkeeper.recompute_on_change()
        # At start-up and every morning, only when this run was approved to read banks, their
        # holdings or their activity (`hearth.refresh.Refresher`).
        Refresher(settings, plaid, bookkeeper, system_clock).daily()
        cert, key = tls if tls is not None else (None, None)
        uvicorn.run(app, host=host, port=port, ssl_certfile=cert, ssl_keyfile=key)
    finally:
        runlog.stop(settings.data_dir)


def _add_member(username: str, name: str, *, is_admin: bool) -> None:
    settings = Settings.from_environment()
    db.initialise(settings.database)
    conn = db.connect(settings.database)
    try:
        member, password = auth.create_member(
            conn,
            actor=None,
            username=username,
            display_name=name,
            is_admin=is_admin,
            now=system_clock(),
        )
    except MemberRejectedError as error:
        sys.exit(f"hearth: {error}")
    finally:
        conn.close()
    print(f"Added {member.display_name}. One-time password for {member.username}: {password}")


def _ledger_accounts(settings: Settings) -> list[str]:
    """The books' balance-sheet accounts: hearth's own, and an inherited ledger's, read
    through the same read-only path as serving."""
    db.initialise(settings.database)
    feed.initialise(settings.feed_database)
    try:
        entries = books.household_entries(settings).entries
    except books.LedgerError as error:
        sys.exit(f"hearth: {error.summary}")
    return sorted(
        entry.account
        for entry in entries
        if isinstance(entry, Open) and is_balance_sheet(entry.account)
    )


def _add_account(ledger_account: str, name: str, usernames: list[str]) -> None:
    settings = Settings.from_environment()
    if ledger_account not in _ledger_accounts(settings):
        sys.exit(f"hearth: the books open no Assets or Liabilities account {ledger_account}.")
    db.initialise(settings.database)
    conn = db.connect(settings.database)
    try:
        owners = []
        for username in usernames:
            member = members.find(conn, members.normalise_username(username))
            if member is None:
                sys.exit(f"hearth: there is no member {username}.")
            if member not in owners:
                owners.append(member)
        accounts.claim(
            conn,
            ledger_account=ledger_account,
            name=name,
            owners=[member.id for member in owners],
            now=system_clock(),
        )
    except AccountRejectedError as error:
        sys.exit(f"hearth: {error}")
    finally:
        conn.close()
    print(f"{name} is {' and '.join(m.display_name for m in owners)}'s.")


def _list_accounts() -> None:
    settings = Settings.from_environment()
    in_ledger = _ledger_accounts(settings)
    db.initialise(settings.database)
    conn = db.connect(settings.database)
    try:
        names = {m.id: m.username for m in members.all_members(conn)}
        claimed = {a.ledger_account: a for a in accounts.all_accounts(conn)}
    finally:
        conn.close()
    for ledger_account in in_ledger:
        account = claimed.get(ledger_account)
        owners = ", ".join(sorted(names[o] for o in account.owners)) if account else ""
        print(f"{ledger_account}  {account.name if account else '-'}  {owners or 'unclaimed'}")


def _categories(chosen: list[str], guessed: list[str]) -> None:
    """Print every income and expense account the books name with its kind, and whether a
    person set it or it is guessed from the name (``hearth.categories``), after setting each
    kind `chosen` names and forgetting each one `guessed` names. Refuses an account the books
    do not name, and a kind its root does not take, changing nothing."""
    settings = Settings.from_environment()
    db.initialise(settings.database)
    feed.initialise(settings.feed_database)
    try:
        entries = books.household_entries(settings).entries
    except books.LedgerError as error:
        sys.exit(f"hearth: {error.summary}")
    named = sorted(
        {e.account for e in entries if isinstance(e, Open)}
        | {p.account for e in entries if isinstance(e, Transaction) for p in e.postings}
    )
    known = {a for a in named if categories.root(a) is not None}
    wanted: list[tuple[str, categories.Kind]] = []
    for given in chosen:
        account, _, kind = given.partition("=")
        account, kind = account.strip(), kind.strip()
        if account not in known:
            sys.exit(f"hearth: the books name no income or expense account {account}.")
        try:
            wanted.append((account, categories.Kind(kind)))
        except ValueError:
            sys.exit(f"hearth: {kind!r} is not a kind of category.")
    for account in guessed:
        if account.strip() not in known:
            sys.exit(f"hearth: the books name no income or expense account {account.strip()}.")
    conn = db.connect(settings.database)
    try:
        for account, kind in wanted:
            if kind not in categories.KINDS[categories.root(account) or ""]:
                allowed = ", ".join(
                    k.value for k in categories.KINDS[categories.root(account) or ""]
                )
                sys.exit(f"hearth: {account} is one of: {allowed}. Nothing was changed.")
        for account, kind in wanted:
            try:
                categories.set_kind(conn, account, kind, now=system_clock())
            except ValueError:
                sys.exit(
                    f"hearth: {account} is no name of a category hearth can keep a kind for."
                    " Nothing more was changed."
                )
        for account in guessed:
            categories.forget(conn, account.strip(), now=system_clock())
        stored = categories.stored(conn)
        unread = categories.unread(conn)
    finally:
        conn.close()
    for account, kind in categories.kinds(known, stored).items():
        how = "set" if account in stored else "guessed"
        print(f"{account}  {kind.value}  {how}")
    for account, said in unread:
        # Kept, never dropped: a kind on record of a name no account of the books can have.
        print(f"{account}  {said}  kept, but beancount reads no account so named: decides nothing")


def _import_ledger(ledger: Path) -> None:
    """Import `ledger` as the household's base and print the check a person needs before
    trusting it (``hearth.ledger_import``), or say why nothing was imported."""
    settings = Settings.from_environment()
    try:
        outcome = ledger_import.import_ledger(settings, ledger, now=system_clock())
    except ledger_import.ImportRefused as refused:
        sys.exit(f"hearth: {refused} Nothing was imported.")
    for line in ledger_import.describe(outcome):
        print(line)


def _match_accounts(confirmations: list[str], *, claim: bool = False) -> None:
    """Print which of the imported ledger's accounts each connected account is, recording
    each match `confirmations` names first (``hearth.matching``), or say why nothing was
    matched."""
    settings = Settings.from_environment()
    wanted = []
    for given in confirmations:
        account_id, _, ledger_account = given.partition("=")
        wanted.append((account_id.strip(), ledger_account.strip() or None))
    try:
        if wanted:
            matching.confirm(settings, wanted, now=system_clock(), claim=claim)
        found = matching.survey(settings, system_clock().astimezone().date())
    except matching.MatchRefused as refused:
        sys.exit(f"hearth: {refused} Nothing was matched." if wanted else f"hearth: {refused}")
    for line in matching.describe(found):
        print(line)


def _export(username: str, out: Path | None) -> None:
    """Write `username`'s accounts and posted rows for a ledger kept outside hearth, and say
    where (``hearth.plaid.export``)."""
    settings = Settings.from_environment()
    path = out or export.default_path(settings.data_dir)
    db.initialise(settings.database)
    feed.initialise(settings.feed_database)
    conn = db.connect(settings.database)
    try:
        found = members.find(conn, normalise_username(username))
        if found is None:
            sys.exit(f"hearth: no member called {username}.")
        with feed.Feed.open(settings.feed_database) as held:
            document = export.export(conn, held, found.id, now=system_clock())
    except booking.Refused as refused:
        sys.exit(f"hearth: {refused}")
    finally:
        conn.close()
    export.write(path, document)
    print(path)


def _compare(ledger: Path, cycles: Path | None, *, monthly: bool, accounts: list[str]) -> None:
    """Print how hearth's own books, as they would be with no ledger to inherit, compare with
    `ledger` (``hearth.comparison``).

    Nothing of the household's is written: the books are computed from a copy of its two
    databases in a throwaway directory, the ledger is read through the read-only path, and
    the books file is not written.
    """
    data_dir = data_dir_from_environment()
    try:
        steps = comparison.statement_cycles(cycles) if cycles else []
        # Beancount reports a ledger it cannot open as an error in it, which names no cause.
        ledger.open("rb").close()
        theirs = books.load_entries(ledger)
    except comparison.ComparisonError as error:
        sys.exit(f"hearth: {error}")
    except books.LedgerError as error:
        sys.exit(f"hearth: {ledger}: {error.summary}")
    except OSError as error:
        sys.exit(f"hearth: {ledger} cannot be read: {error.strerror}.")
    with tempfile.TemporaryDirectory(prefix="hearth-compare-") as directory:
        snapshot = _snapshot(data_dir, Path(directory))
        try:
            now = system_clock()
            # The snapshot holds the databases alone, never the base, so nothing in it is
            # carried on; what carrying would say is passed all the same.
            household = books.household_entries(snapshot, now.astimezone().date())
            conn = db.connect(snapshot.database)
            try:
                ours = books.compute(
                    household.entries,
                    pricetable.none(),
                    now=now,
                    decide=rulings_in(conn).decide,
                    unknown=household.unknown,
                    carried=household.carried,
                    unproved=household.unproved,
                    held_back=household.held_back,
                )
            finally:
                conn.close()
        except books.LedgerError as error:
            sys.exit(f"hearth: hearth's own books cannot be computed: {error.summary}")
    try:
        found = comparison.compare(
            ours.entries,
            theirs,
            through=ours.as_of,
            cycles=steps,
            monthly=monthly,
            accounts=accounts,
        )
    except comparison.ComparisonError as error:
        sys.exit(f"hearth: {error}")
    for line in comparison.describe(found, str(ledger)):
        print(line)


def _snapshot(data_dir: Path, directory: Path) -> Settings:
    """Settings over a copy of the household's two databases in `data_dir` in `directory`,
    with no ledger to inherit: what the household's own books are made of, opened read-only
    and copied, so that nothing done with them can change the household's, nor anything be
    made in `data_dir` where there is no household."""
    snapshot = Settings.in_directory(directory)
    copies = (snapshot.database, snapshot.feed_database)
    for copy in copies:
        if not (data_dir / copy.name).exists():
            sys.exit(f"hearth: there is no household in {data_dir}: {copy.name} is missing.")
    for copy in copies:
        source = sqlite3.connect(f"{(data_dir / copy.name).as_uri()}?mode=ro", uri=True)
        target = sqlite3.connect(copy)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
    db.initialise(snapshot.database)
    feed.initialise(snapshot.feed_database)
    return snapshot


@dataclass(frozen=True, slots=True)
class _DemoHousehold:
    settings: Settings
    establish: books.Establish
    plaid: PlaidSetup
    passwords: dict[str, str]
    """Each invented member's password, by username, the admin first."""
    clock: Clock = system_clock
    """The household's own clock: the day it stands on, with `--as-of`, whatever the day it
    is opened on, so its books are as of that day and every screen says so."""


@contextmanager
def _demo_household(
    *,
    first_review: bool,
    as_of: date | None,
    many: bool = False,
    set_aside: int = demo.SET_ASIDE_DAYS,
) -> Iterator[_DemoHousehold]:
    """An invented household in a throwaway directory, gone when the block ends: as it stands
    today, or as it stood on `as_of`, its history and its banks both ending that day."""
    with tempfile.TemporaryDirectory(prefix="hearth-demo-") as directory:
        ledger = Path(directory) / "household.beancount"
        settings = Settings.in_directory(Path(directory), ledger=ledger)
        db.initialise(settings.database)
        conn = db.connect(settings.database)
        try:
            now = (
                system_clock() if as_of is None else datetime.combine(as_of, time(12)).astimezone()
            )
            passwords = demo.seed(
                conn, ledger, now=now, first_review=first_review, many=many, set_aside=set_aside
            )
        finally:
            conn.close()
        setup = demo.plaid(lambda: as_of or system_clock().astimezone().date(), ledger)
        feed.initialise(settings.feed_database)
        demo.connect(settings, setup, now=now)
        establish = books.from_household(
            settings, rulings=rulings_in, learns=may_learn, sources=(demo.PRICE_SOURCE,)
        )
        yield _DemoHousehold(
            settings, establish, setup, passwords, system_clock if as_of is None else lambda: now
        )


def _demo(
    host: str,
    port: int,
    *,
    first_review: bool = False,
    as_of: date | None = None,
    many: bool = False,
    set_aside: int = demo.SET_ASIDE_DAYS,
) -> None:
    with _demo_household(
        first_review=first_review, as_of=as_of, many=many, set_aside=set_aside
    ) as household:
        print("An invented household. Sign in as any of them:")
        for username, password in household.passwords.items():
            print(f"  {username:<8} {password}", flush=True)
        _run(household.settings, household.establish, host, port, household.plaid)


def _demo_bridge(
    approval: Approval,
    *,
    first_review: bool = False,
    as_of: date | None = None,
    viewer: str | None = None,
    many: bool = False,
    set_aside: int = demo.SET_ASIDE_DAYS,
) -> None:
    """The demo's bridge, signed in as its first member or as `viewer`. Its connections are all
    to hearth's stand-in for Plaid, which reaches no bank; `approval` decides only whether the
    app's syncs ask it, as it would for a real household's banks."""
    with _demo_household(
        first_review=first_review, as_of=as_of, many=many, set_aside=set_aside
    ) as household:
        if viewer is not None and viewer not in household.passwords:
            sys.exit(f"hearth: the invented household has no member {viewer}.")
        username = viewer or next(iter(household.passwords))
        password = household.passwords[username]
        _answer_the_app(
            household.settings,
            household.establish,
            replace(household.plaid, approval=approval),
            (username, password),
            household.clock,
        )


def _bridge(approval: Approval, *, found: bool = False) -> None:
    """The Mac app's engine over the household in the data directory, signed out until the app
    signs in; or, with `found`, where there is no household yet, until the app founds one.

    At most one of the two starts on any data directory, the one ``hearth bridge --which``
    names (``datadir.start_for``): a bridge only where a household is, one that founds only
    where a household may be founded."""
    data_dir = data_dir_from_environment()
    start, why = datadir.start_for(data_dir)
    plaid = PlaidSetup(approval=approval)
    if why == "not_ours":
        raise datadir.NotOurs(data_dir)
    if found:
        if start is Start.SIGN_IN:
            # Founding where a household is would make a second founder of it.
            sys.exit(f"hearth: there is a household in {data_dir} already; sign in to it.")
        if why == "not_empty":
            sys.exit(f"hearth: {data_dir} already holds hearth data but no household.")
        _found_and_answer(data_dir, Settings.from_environment, plaid)
        return
    # Signing in to a household that is not there must not make an empty one. `start_for` read
    # the file as it stands; the household opened as the bridge opens it, its log included,
    # is the authority, so a stale view of one whose members are gone is refused in words.
    if start is not Start.SIGN_IN or not db.opened_with_member(data_dir / DATABASE_FILE):
        sys.exit(f"hearth: there is no household in {data_dir}.")
    settings = Settings.from_environment()
    _answer_the_app(settings, _establish(settings), plaid)


def _establish(settings: Settings) -> books.Establish:
    return books.from_household(settings, rulings=rulings_in, learns=may_learn)


def _answer_the_app(
    settings: Settings,
    establish: books.Establish,
    plaid: PlaidSetup,
    signed_in_as: tuple[str, str] | None = None,
    clock: Clock = system_clock,
) -> None:
    """Answer the native app until it closes its end, recomputing as ``hearth serve`` does: at
    start-up, every morning, and whenever another process changes what the books are computed
    from. The first recompute runs in the background, so the app is told the books are loading
    instead of waiting on a silent process.

    It syncs as ``hearth serve`` does too, at start-up and every morning, and whenever the app
    asks, only when `plaid` approves something a sync asks (``hearth.refresh.Refresher``).

    The bridge is signed out until the app signs in over the wire, unless `signed_in_as` names
    a member and their password, which the demo's bridge does for its invented household."""
    _approved(plaid)
    with ExitStack() as running:
        bridge = _open_bridge(settings, establish, plaid, clock, running)
        if signed_in_as is not None and bridge.sign_in(*signed_in_as) is not Outcome.SIGNED_IN:
            sys.exit("hearth: the demo household's first member could not sign in.")
        stdio.serve(bridge, sys.stdin, _write_reply)


def _found_and_answer(
    data_dir: Path,
    settings: Callable[[], Settings],
    plaid: PlaidSetup,
    clock: Clock = system_clock,
    founded: Callable[[Settings], None] | None = None,
) -> None:
    """Answer the native app where no household is yet: as signed out, writing nothing, until
    it founds one over the wire, and from then on as a bridge over it (``native.founding``).
    `founded`, the demo's alone, is done to the household once founded, before its bridge
    opens."""
    _approved(plaid)

    def open_bridge(household: Settings) -> Bridge:
        if founded is not None:
            founded(household)
        return _open_bridge(household, _establish(household), plaid, clock, running)

    with ExitStack() as running:
        founder = Founder(data_dir, settings, open_bridge, clock)
        stdio.serve(founder, sys.stdin, _write_reply)


def _approved(plaid: PlaidSetup) -> None:
    approved = ", ".join(sorted(op.value for op in plaid.approval.operations)) or "none"
    print(f"Live Plaid calls approved for this run: {approved}.", file=sys.stderr, flush=True)


def _open_bridge(
    settings: Settings,
    establish: books.Establish,
    plaid: PlaidSetup,
    clock: Clock,
    running: ExitStack,
) -> Bridge:
    """A bridge over the household in `settings`, its books recomputing and its banks syncing
    as `_answer_the_app` says, every part of it stopped, and its session ended, as `running`
    closes."""
    db.initialise(settings.database)
    feed.initialise(settings.feed_database)
    runlog.configure(settings.data_dir)
    running.callback(runlog.stop, settings.data_dir)
    # What an import or a check that died left behind, which nothing names.
    base.sweep_at_start(settings.data_dir, settings.ledger_base)
    bookkeeper = books.Bookkeeper(
        establish,
        clock,
        standing=lambda: books.standing(settings),
        syncing=lambda now: books.syncing(settings, now),
    )
    bookkeeper.recompute_daily()
    running.callback(bookkeeper.recompute_on_change().set)
    refresher = Refresher(settings, plaid, bookkeeper, clock)
    bridge = Bridge(
        settings, bookkeeper, clock, refresher, Importer(bookkeeper, clock), plaid=plaid
    )
    running.callback(bridge.sign_out)
    running.callback(refresher.daily().set)
    # What ``hearth link`` connects is recorded there and synced here.
    running.callback(refresher.follow_new().set)
    return bridge


def _write_reply(line: str) -> None:
    try:
        sys.stdout.write(line)
        sys.stdout.flush()
    except BrokenPipeError:
        # The app has gone, and reads nothing more.
        pass


def _demo_from_zero(host: str, port: int) -> None:
    with tempfile.TemporaryDirectory(prefix="hearth-demo-") as directory:
        settings = Settings.in_directory(Path(directory))
        db.initialise(settings.database)
        conn = db.connect(settings.database)
        try:
            passwords = demo.seed_from_zero(conn, now=system_clock())
        finally:
            conn.close()
        setup = demo.plaid_from_zero(lambda: system_clock().astimezone().date())
        print("A household on its first day: no ledger, nothing connected. Sign in as:")
        for username, password in passwords.items():
            print(f"  {username:<8} {password}", flush=True)
        print(f"Hearth writes its books to {settings.books_file}", flush=True)
        # Nothing is priced until a brokerage connected through the stand-in gives its prices.
        establish = books.from_household(settings, rulings=rulings_in, learns=may_learn)
        _run(settings, establish, host, port, setup)


def _demo_founding(
    approval: Approval,
    *,
    connected: bool = False,
    needs_sign_in: bool = False,
    directory: Path | None = None,
) -> None:
    """A founding bridge over a throwaway directory where no household is yet, with hearth's
    stand-in for Plaid and only the invented banks to connect: the whole of a first run, from
    founding on, against invented data and nobody's bank (``hearth.native.founding``). With
    `connected`, the founder's invented banks are connected once it is founded, before its
    bridge opens (``demo.connect_founder``), the last of them wanting its member to sign in
    again with `needs_sign_in`.

    Given a `directory`, which must be empty, the household is founded there, with the demo's
    vault keys kept beside it (``demo.DemoKeys``), so ``hearth demo --link --dir`` can connect
    an invented bank to it from a process of its own, as ``hearth link`` does for a real
    household; whoever made the directory removes it. A directory such a demo was started in
    before is opened again rather than founded anew, its household as it was left, so the app
    can start its engine again, approved for what the person allowed since, as it does a
    household's own; `connected` is then done to nothing, as nothing is founded."""
    with ExitStack() as kept:
        if directory is None:
            home = Path(kept.enter_context(tempfile.TemporaryDirectory(prefix="hearth-demo-")))
            keys = demo.DemoKeys()
        else:
            home = directory
            again = (home / demo.DEMO_KEYS).is_file()
            if not home.is_dir() or (not again and any(home.iterdir())):
                sys.exit(f"hearth: {home} is not an empty directory.")
            keys = demo.DemoKeys(home / demo.DEMO_KEYS)
            connected = connected and not again
        data_dir = home / demo.DEMO_HOUSEHOLD
        setup = replace(
            demo.plaid_from_zero(lambda: system_clock().astimezone().date(), keys),
            approval=approval,
        )

        def connect(household: Settings) -> None:
            demo.connect_founder(household, setup, now=system_clock(), needs_sign_in=needs_sign_in)

        _found_and_answer(
            data_dir,
            lambda: Settings.in_directory(data_dir),
            setup,
            founded=connect if connected else None,
        )


def _demo_link(directory: Path) -> None:
    """``hearth link`` for the household ``hearth demo --bridge --from-zero --dir`` founded in
    `directory`: through a stand-in for Plaid of its own, which offers the invented banks and
    opens no browser; the demo's bridge, whose own stand-in takes up the Item it makes, syncs
    it. A directory that is no such demo's is refused, so a real household is never opened."""
    if not (directory / demo.DEMO_KEYS).is_file():
        sys.exit(f"hearth: {directory} is not a directory hearth demo --dir started in.")
    settings = Settings.in_directory(directory / demo.DEMO_HOUSEHOLD)
    if not db.opened_with_member(settings.database):
        sys.exit(f"hearth: no household was founded in {directory} yet.")
    setup = demo.plaid_from_zero(
        lambda: system_clock().astimezone().date(), demo.DemoKeys(directory / demo.DEMO_KEYS)
    )
    _answer_one_link(settings, setup)


def _link(approval: Approval) -> None:
    """The Mac app's ``hearth link`` over the household in the data directory: one sign-in,
    one connection through Hosted Link, then gone (``hearth.native.linking``)."""
    data_dir = data_dir_from_environment()
    start, why = datadir.start_for(data_dir)
    if why == "not_ours":
        raise datadir.NotOurs(data_dir)
    if start is not Start.SIGN_IN or not db.opened_with_member(data_dir / DATABASE_FILE):
        sys.exit(f"hearth: there is no household in {data_dir}.")
    _answer_one_link(Settings.from_environment(), PlaidSetup(approval=approval))


def _answer_one_link(settings: Settings, plaid: PlaidSetup) -> None:
    _approved(plaid)
    db.initialise(settings.database)
    feed.initialise(settings.feed_database)
    runlog.configure(settings.data_dir)
    # Quitting the app ends this process by a signal: its session is revoked all the same.
    previous = signal.signal(signal.SIGTERM, _stop)
    try:
        Linker(settings, plaid, system_clock, stdin_lines(), _write_reply).run()
    finally:
        signal.signal(signal.SIGTERM, previous)
        runlog.stop(settings.data_dir)


def _stop(_signal: int, _frame: object) -> None:
    raise SystemExit(0)
