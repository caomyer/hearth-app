"""The privacy boundary, attacked from every route.

For each sharing scenario and each member as viewer, this crawls every page the
application serves, through every path parameter the viewer could try and a set
of tampered query parameters and headers, and asserts two things:

* no response carries a datum the contract says the viewer may not see, and
* every datum the viewer may see does turn up somewhere, so the crawl provably
  reached the data rather than passing because it saw nothing.

The one way into the household that is not a route, ``hearth plaid adopt``, is attacked the
same way: the crawl runs again once a member holds what it took in.

If a route is added that the crawl does not know how to reach, the build fails
until it is taught to, so no route can sit outside this suite.
"""

import hashlib
import importlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import partial
from html import unescape
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import pytest
from beancount.core.data import Open
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.routing import Mount

from hearth.plaid import cli as plaid_cli
from hearth.plaid.fake import FakeAccount, FakeInstitution
from hearth.review.ids import says
from hearth.review.rulings import Action, Part, RulingStore, Scope
from hearth.sharing import DEFAULT_SHARED, Facet
from hearth.web.routes import ROUTERS
from tests import household
from tests import learned as learned_household
from tests.conftest import FakeClock, World, build_world

EVERYTHING = frozenset(Facet)
NOTHING: frozenset[Facet] = frozenset()

SCENARIOS: dict[str, dict[str, frozenset[Facet]]] = {
    "defaults": {},
    "avery shares everything": {"avery": EVERYTHING},
    "blake shares everything": {"blake": EVERYTHING},
    "both joint owners share everything": {"avery": EVERYTHING, "blake": EVERYTHING},
    "everyone shares everything": dict.fromkeys(household.USERNAMES, EVERYTHING),
    "everyone shares nothing": dict.fromkeys(household.USERNAMES, NOTHING),
    "blake withdraws net worth": {"blake": DEFAULT_SHARED - {Facet.NET_WORTH_TOTAL}},
    # How a balance came to be goes with both, never with one alone.
    "everyone shares transactions but not balances": dict.fromkeys(
        household.USERNAMES, DEFAULT_SHARED | {Facet.TRANSACTIONS}
    ),
    "everyone shares balances but not transactions": dict.fromkeys(
        household.USERNAMES, DEFAULT_SHARED | {Facet.ACCOUNT_BALANCES}
    ),
    "blake shares detail but no totals": {
        "blake": frozenset({Facet.CATEGORY_BREAKDOWN, Facet.TRANSACTIONS, Facet.ACCOUNT_BALANCES})
    },
    "avery at defaults, blake shares balances, transactions and breakdown": {
        "blake": DEFAULT_SHARED
        | {Facet.ACCOUNT_BALANCES, Facet.TRANSACTIONS, Facet.CATEGORY_BREAKDOWN}
    },
    "avery keeps the joint line private, blake shares everything": {
        "avery": DEFAULT_SHARED - {Facet.NET_WORTH_TOTAL, Facet.MONTHLY_SPENDING_TOTAL},
        "blake": EVERYTHING,
    },
    "everyone also shares income": dict.fromkeys(
        household.USERNAMES, DEFAULT_SHARED | {Facet.MONTHLY_INCOME_TOTAL}
    ),
    "casey also shares income": {"casey": DEFAULT_SHARED | {Facet.MONTHLY_INCOME_TOTAL}},
    "everyone shares categories only": dict.fromkeys(
        household.USERNAMES, frozenset({Facet.CATEGORY_BREAKDOWN})
    ),
    # Last month's report: a member who shares nothing, one who shares only a spending total,
    # and one who shares categories, all at once.
    "casey shares nothing, avery only a spending total, blake categories too": {
        "casey": NOTHING,
        "avery": frozenset({Facet.MONTHLY_SPENDING_TOTAL}),
        "blake": DEFAULT_SHARED | {Facet.CATEGORY_BREAKDOWN},
    },
    "both joint owners share categories and income, casey shares nothing": {
        "avery": DEFAULT_SHARED | {Facet.CATEGORY_BREAKDOWN, Facet.MONTHLY_INCOME_TOTAL},
        "blake": DEFAULT_SHARED | {Facet.CATEGORY_BREAKDOWN, Facet.MONTHLY_INCOME_TOTAL},
        "casey": NOTHING,
    },
    "blake shares income but no spending total, casey only categories": {
        "blake": frozenset({Facet.NET_WORTH_TOTAL, Facet.MONTHLY_INCOME_TOTAL}),
        "casey": frozenset({Facet.CATEGORY_BREAKDOWN}),
    },
}

# Pages that change state are attacked in test_tampering; the crawl reads.
STATE_CHANGING_ROUTES = {
    ("POST", "/sign-in"),
    ("POST", "/sign-out"),
    ("POST", "/settings/password"),
    ("POST", "/settings/sharing/{facet}"),
    ("POST", "/admin/members"),
    ("POST", "/admin/members/{username}/reset-password"),
    ("POST", "/net-worth/recompute"),
    ("POST", "/net-worth/prices"),
    ("POST", "/net-worth/prices/refresh"),
    ("POST", "/review/groups/accept"),
    ("POST", "/review/rows/book"),
    ("POST", "/review/rows/reject"),
    ("POST", "/review/reminders"),
    ("POST", "/review/undo"),
    ("POST", "/review/where/move"),
    ("POST", "/review/where/row"),
    ("POST", "/review/where/undo"),
    ("POST", "/review/where/account"),
    ("POST", "/connect/credentials"),
    ("POST", "/connect/credentials/remove"),
    ("POST", "/connect/household"),
    ("POST", "/connect/link"),
    ("POST", "/connect/exchange"),
    ("POST", "/connect/reconnected"),
    ("POST", "/connect/exited"),
    ("POST", "/connect/items/{item_id}/sync"),
    ("POST", "/connect/items/{item_id}/remove"),
    ("POST", "/connect/accounts/{account_id}/statements"),
    ("POST", "/connect/map"),
}

# All an anonymous visitor may be served; everything else sends them to sign in.
PUBLIC_PAGES = {"/sign-in", "/healthz"}

CASEY_GROUP = "move|Assets:Zq:CaseyChecking|out|says:payee jerboa transfer"
"""What `hearth.review.where.alike` keys Casey's set-aside transfer by."""

TAMPERED_QUERIES: tuple[dict[str, str], ...] = (
    {},
    {"month": "2026-10"},
    {"month": "2026-09"},
    {"month": "not-a-month"},
    {"outcome": "price-recorded", "saved": "transactions"},
    {"outcome": "link-failed", "code": "INSTITUTION_DOWN", "request": "Zq7RequestSynthetic"},
    {"outcome": "wrong-address", "oauth_state_id": "0f0f0f0f-synthetic"},
    {"month": "2026-13"},
    {"view": "rows", "order": "confidence", "group": "Unsure", "category": "-", "page": "2"},
    {"order": "amount", "outcome": "changed", "focus": "casey-row-1"},
    {"group": "0123456789ab", "outcome": "moved", "undo": "1", "focus": "0123456789ab"},
    # Casey's own group of money whose other side hearth does not see, tried by everyone.
    {"group": hashlib.sha256(CASEY_GROUP.encode()).hexdigest()[:12]},
    {
        "viewer": "blake",
        "as": "blake",
        "username": "blake",
        "owner": "blake",
        "member": "blake",
        "member_id": "2",
        "admin": "1",
        "debug": "1",
        "all": "true",
    },
)


def path_values(world: World) -> dict[str, list[str]]:
    """Everything a curious member might put into each path parameter."""
    ids = list(world.account_ids.values())
    return {
        "username": [
            *household.USERNAMES,
            "nobody",
            "BLAKE",
            " blake",
            "blake%2F",
            "..%2Fblake",
            "blake%00",
        ],
        "item_id": [
            *world.item_ids.values(),
            "nonexistent",
            "item-demo-000000000000",
            next(iter(world.item_ids.values())).upper(),
        ],
        "account_id": [
            *ids,
            "nonexistent",
            "1",
            quote(household.ACCOUNTS[0].ledger_account, safe=""),
            ids[0].upper(),
            ids[0][:-1],
            "%2E%2E",
        ],
    }


@dataclass(frozen=True)
class Probe:
    path: str
    query: dict[str, str]
    headers: dict[str, str]

    @property
    def url(self) -> str:
        return f"{self.path}?{urlencode(self.query)}" if self.query else self.path


def served_routes() -> Iterator[APIRoute]:
    for router in ROUTERS:
        for route in router.routes:
            assert isinstance(route, APIRoute), route
            yield route


def methods(route: APIRoute) -> set[str]:
    return route.methods or set()


def readable_routes() -> Iterator[APIRoute]:
    return (route for route in served_routes() if "GET" in methods(route))


def probes(world: World) -> Iterator[Probe]:
    return probes_of(path_values(world))


def probes_of(values: dict[str, list[str]]) -> Iterator[Probe]:
    """Every way into every readable route, with `values` in its path parameters."""
    for route in readable_routes():
        paths = [route.path]
        for name in route.param_convertors:
            paths = [path.replace(f"{{{name}}}", value) for path in paths for value in values[name]]
        for path in paths:
            for query in TAMPERED_QUERIES:
                yield Probe(path, query, {})
            yield Probe(path, {}, {"HX-Request": "true", "HX-Boosted": "true"})
    # Static files must serve nothing but static files.
    for path in ("/static/../hearth.sqlite3", "/static/%2e%2e/%2e%2e/signing.key"):
        yield Probe(path, {}, {})


def everything_seen(world: World, client: TestClient) -> household.Seen:
    """Every byte the client can make the application send back, joined up."""
    return seen_through(probes(world), client)


def seen_through(found: Iterator[Probe], client: TestClient) -> household.Seen:
    """Every byte the client is sent back for each of `found`, joined up."""
    seen: list[str] = []
    for probe in found:
        response = client.get(probe.url, headers=probe.headers)
        seen.extend(f"{name}: {value}" for name, value in response.headers.items())
        seen.append(response.text)
    return household.Seen("\n".join(seen))


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_a_member_sees_exactly_what_the_contract_allows(
    world: World, scenario: str, viewer: str
) -> None:
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)

    seen = everything_seen(world, world.signed_in(viewer))

    leaked, missing = [], []
    for secret in household.secrets(world.account_ids):
        visible = secret.visible(viewer, choices)
        present = [text for text in secret.texts if text in seen]
        if present and not visible:
            leaked.append(f"{secret.what}: {present!r}")
        if visible and not present:
            missing.append(f"{secret.what}: {secret.texts!r}")
    assert not leaked, f"{viewer} could see private data: {leaked}"
    assert not missing, f"{viewer} could not see data shared with them: {missing}"


TAX_SCENARIOS = [
    "defaults",
    "blake shares everything",
    "blake shares detail but no totals",
    "everyone also shares income",
    "everyone shares categories only",
    "casey shares nothing, avery only a spending total, blake categories too",
    "both joint owners share categories and income, casey shares nothing",
    "blake shares income but no spending total, casey only categories",
]
"""Every way Blake's spending and income totals, categories and transactions can be shared,
alone and together, for the crawl of Blake's tax."""


def book_blakes_tax(world: World) -> None:
    with world.ledger.open("a") as ledger:
        ledger.write("\n" + household.tax_text())
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure


def share(world: World, scenario: str) -> dict[str, frozenset[Facet]]:
    choices = dict.fromkeys(household.USERNAMES, DEFAULT_SHARED)
    choices.update(SCENARIOS[scenario])
    for username, shared in choices.items():
        world.choose(username, shared)
    return choices


def tax_told(
    world: World, viewer: str, choices: dict[str, frozenset[Facet]]
) -> tuple[list[str], list[str]]:
    """What of Blake's tax every page `viewer` can reach holds though they may not see it, and
    what they may see that no page holds, in every form a page renders it."""
    seen = everything_seen(world, world.signed_in(viewer))
    leaked, missing = [], []
    for secret in household.tax_secrets():
        present = [text for text in secret.texts if text in seen]
        if not secret.visible(viewer, choices) and present:
            leaked.append(f"{secret.what}: {present!r}")
        if secret.visible(viewer, choices) and not present:
            missing.append(f"{secret.what}: {secret.texts!r}")
    return leaked, missing


@pytest.mark.parametrize("scenario", TAX_SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_a_members_tax_is_its_own_figure_only_to_whoever_may_see_their_categories(
    world: World, scenario: str, viewer: str
) -> None:
    """Blake pays tax in a month that is over and in this one. It is its own figure, beside
    spending and in what was left over, only to Blake and whoever may see Blake's categories or
    transactions; to anyone else it stays inside Blake's money out, and no page holds it, in
    cents or in whole dollars, whatever else Blake shares."""
    book_blakes_tax(world)
    choices = share(world, scenario)

    leaked, missing = tax_told(world, viewer, choices)

    assert not leaked, f"{viewer} could see Blake's tax: {leaked}"
    if viewer == "blake":
        # Blake is told it on their own pages: the crawl reaches it.
        assert not missing, missing


def amend_rows(world: World) -> None:
    """Casey splits Casey's own row across a new category and Casey's loan, and gives it a
    payee and a note; Avery gives the row Avery moved into the joint account a payee and a
    note. Recorded as each member's desk records them."""
    conn = world.connect()
    try:
        rulings = RulingStore(conn)
        for by, review_id, on, day, amount, action, parts, words in (
            (
                "casey",
                "casey-row-1",
                "Assets:Zq:CaseyChecking",
                household.OCT,
                "-23.45",
                Action.SPLIT,
                (
                    Part(household.AMENDED_PART, Decimal("-20.00"), "USD"),
                    Part("Liabilities:Zq:CaseyLoan", None, "USD"),
                ),
                {"payee": household.AMENDED_PAYEE, "note": household.AMENDED_NOTE},
            ),
            (
                "avery",
                "avery-moved-1",
                "Assets:Zq:AverySolo",
                household.OCT,
                "-777.31",
                Action.WORDS,
                (),
                {"payee": household.AMENDED_MOVED_PAYEE, "note": household.AMENDED_MOVED_NOTE},
            ),
        ):
            rulings.record(
                member_id=world.member_ids[by],
                scope=Scope.ROW,
                group=None,
                action=action,
                account=None,
                note=None,
                rows={review_id: None},
                says={review_id: says(on, day, Decimal(amount), "USD")},
                at=household.NOW,
                parts=parts,
                words=words,
            )
    finally:
        conn.close()
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_what_a_member_changed_on_a_row_is_seen_exactly_as_the_row_is(
    world: World, scenario: str, viewer: str
) -> None:
    """A row's words and a split's parts are its transaction detail: told to whoever may see
    its account's transactions, a part's category as spending detail, and a row moved into a
    joint account hearth does not see keeps its words to its mover's side. A note is shown
    nowhere yet."""
    amend_rows(world)
    choices = share(world, scenario)

    seen = everything_seen(world, world.signed_in(viewer))

    leaked, missing = [], []
    for secret in household.amendment_secrets():
        present = [text for text in secret.texts if text in seen]
        if not secret.visible(viewer, choices) and present:
            leaked.append(f"{secret.what}: {present!r}")
        if secret.visible(viewer, choices) and not present:
            missing.append(f"{secret.what}: {secret.texts!r}")
    assert not leaked, f"{viewer} could see: {leaked}"
    assert not missing, f"{viewer} was never shown: {missing}"


@pytest.fixture
def based_world(tmp_path: Path, clock: FakeClock) -> World:
    """The invented household with its ledger imported as its base, two entries between
    Avery's own account and the joint one added, each Avery's alone to change."""
    return build_world(tmp_path, clock, imported=True, extra=household.BASE_MOVES)


def amend_base(world: World) -> None:
    """Blake gives the joint account's September entry a payee and a note and splits a
    category off it; Avery gives an entry moving money from the joint account to Avery's own
    a payee and a note and moves its day; Casey gives Casey's own September entry a payee,
    a category and a note. Each through the member's own desk, as the app would."""
    from hearth.disclosure import Disclosure
    from hearth.members import find
    from hearth.review.rulings import Facts

    def change(username: str, payee: str, **amendment: Any) -> None:
        conn = world.connect()
        try:
            viewer = find(conn, username)
            assert viewer is not None
            desk = Disclosure.load(conn, viewer, world.bookkeeper.status).entry_desk(
                RulingStore(conn), world.clock
            )
            (view,) = [v for v in desk.entries() if v.editable.entry.payee == payee]
            desk.amend(
                view.entry_id,
                version=desk.version(view.entry_id),
                says=view.editable.says,
                **amendment,
            )
        finally:
            conn.close()

    change(
        "blake",
        "Payee Juniper Joint",
        parts=[
            Part(household.BASE_JOINT_PART, Decimal("-68.35"), "USD"),
            Part("Expenses:Junipers", None, "USD"),
        ],
        words={"payee": household.BASE_JOINT_PAYEE, "note": household.BASE_NOTES[0]},
    )
    change(
        "avery",
        "Payee Zq Moving Over",
        words={"payee": household.BASE_MOVE_PAYEE, "note": household.BASE_NOTES[1]},
        facts=Facts(day=household.OCT.replace(day=1)),
    )
    change(
        "casey",
        "Payee Cormorant Coast",
        category=household.BASE_CASEY_CATEGORY,
        words={"payee": household.BASE_CASEY_PAYEE, "note": household.BASE_NOTES[2]},
    )
    # Avery moves the joint account's October charge onto Avery's own account, and gives it
    # words there: Blake, who owned it on the joint account, is told only that it left.
    change(
        "avery",
        "Payee Zq Tern Out",
        facts=Facts(account="Assets:Zq:AverySolo"),
        words={"payee": household.BASE_MOVED_AWAY_PAYEE, "note": household.BASE_NOTES[3]},
    )
    # Avery names a tin of cash of Avery's own, and one Avery and Blake keep together, each
    # kept by hand.
    from hearth import accounts

    conn = world.connect()
    try:
        avery, blake = find(conn, "avery"), find(conn, "blake")
        assert avery is not None
        assert blake is not None
        for ledger_account, name, owners in (
            (household.TIN, household.TIN_NAME, [avery.id]),
            (household.JOINT_TIN, household.JOINT_TIN_NAME, [avery.id, blake.id]),
        ):
            accounts.name_account(
                conn,
                ledger_account=ledger_account,
                name=name,
                kind=accounts.Kind.CASH,
                institution=None,
                mask=None,
                owners=owners,
                by=avery.id,
                now=world.clock(),
            )
    finally:
        conn.close()
    world.recompute()

    def by_hand(username: str) -> Any:
        conn = world.connect()
        member = find(conn, username)
        assert member is not None
        return conn, Disclosure.load(conn, member, world.bookkeeper.status).entry_desk(
            RulingStore(conn), world.clock
        )

    # Casey counts the loan Casey named, enters its interest by hand and counts it again,
    # disagreeing with the books. Avery and Blake count their tins empty; Blake makes an
    # entry on the joint one and Avery moves cash into it from Avery's own; Blake counts the
    # joint tin empty again, disagreeing with both entries.
    conn, desk = by_hand("casey")
    try:
        desk.count("Liabilities:Zq:CaseyLoan", day=household.OPENED, number=Decimal("-500.00"))
        desk.enter(
            "Liabilities:Zq:CaseyLoan",
            day=household.OCT,
            number=Decimal("-4.00"),
            currency="USD",
            category=household.HAND_CATEGORY,
            words={"payee": household.HAND_PAYEE, "note": household.HAND_NOTE},
        )
    finally:
        conn.close()
    conn, desk = by_hand("avery")
    try:
        desk.count(household.TIN, day=household.OPENED, number=Decimal(0))
    finally:
        conn.close()
    conn, desk = by_hand("blake")
    try:
        desk.count(household.JOINT_TIN, day=household.OPENED, number=Decimal(0))
    finally:
        conn.close()
    world.recompute()
    conn, desk = by_hand("casey")
    try:
        desk.count(
            "Liabilities:Zq:CaseyLoan",
            day=household.COUNT_DAY,
            number=Decimal(household.COUNT_AMOUNT),
        )
    finally:
        conn.close()
    conn, desk = by_hand("blake")
    try:
        desk.enter(
            household.JOINT_TIN,
            day=household.OCT,
            number=-Decimal(household.JOINT_HAND_AMOUNT),
            currency="USD",
            category=household.JOINT_HAND_CATEGORY,
            words={"payee": household.JOINT_HAND_PAYEE},
        )
    finally:
        conn.close()
    conn, desk = by_hand("avery")
    try:
        desk.enter(
            household.TIN,
            day=household.OCT,
            number=-Decimal(household.BETWEEN_AMOUNT),
            currency="USD",
            parts=[Part(household.JOINT_TIN, None, "USD")],
            words={"payee": household.BETWEEN_PAYEE},
        )
    finally:
        conn.close()
    world.recompute()
    conn, desk = by_hand("blake")
    try:
        desk.count(household.JOINT_TIN, day=household.COUNT_DAY, number=Decimal(0))
    finally:
        conn.close()
    world.recompute()
    assert world.bookkeeper.status.failure is None, world.bookkeeper.status.failure


def desk_seen(world: World, viewer: str) -> tuple[str, list[str]]:
    """Everything `viewer`'s entry desk tells them: every entry on it, as it stands, its
    history and what may change of it, every entry moved off their accounts, and what every
    act on every entry the books hold, and on every ruling, answers; with what each act on an
    entry not on their desk answered, to hold against an entry that does not exist."""
    from hearth.disclosure import Disclosure
    from hearth.members import find
    from hearth.review.rulings import Facts

    conn = world.connect()
    try:
        member = find(conn, viewer)
        assert member is not None
        desk = Disclosure.load(conn, member, world.bookkeeper.status).entry_desk(
            RulingStore(conn), world.clock
        )
        told: list[str] = [repr(desk.entries()), repr(desk.moved_away())]
        books_now = world.bookkeeper.status.books
        assert books_now is not None
        mine = {v.entry_id for v in desk.entries()}
        newest = RulingStore(conn).newest()
        refusals: list[str] = []

        def answer(act: Any) -> str:
            try:
                return repr(act())
            except Exception as error:
                return f"{type(error).__qualname__}{error.args!r}"

        acts = {
            "entry": lambda i: desk.entry(i),
            "history": lambda i: desk.history(i),
            "version": lambda i: desk.version(i),
            "amend": lambda i: desk.amend(i, version=0, says="", words={"note": "Zq forged"}),
            "facts": lambda i: desk.amend(i, version=0, says="", facts=Facts(removed=True)),
            "put back": lambda i: desk.put_back(i, version=0, says=""),
        }
        for entry_id in [*books_now.editable, "0000000000"]:
            for name, act in acts.items():
                said = answer(lambda act=act, entry_id=entry_id: act(entry_id))
                told.append(said)
                if entry_id not in mine:
                    missing = answer(lambda act=act: act("0000000000"))
                    if said != missing:
                        refusals.append(f"{name} on {entry_id}: {said} against {missing}")
        for ruling_id in range(1, newest + 2):
            told.append(answer(lambda ruling_id=ruling_id: desk.undo(ruling_id)))
        # Every account kept by hand the desk names, every entry made by hand or count it
        # says the books set aside, and an entry made and a count asked on every account the
        # household holds: on one not the viewer's, exactly what an account of nobody's gets.
        # Each with no amount, so nothing is recorded whatever the account.
        told += [repr(desk.kept_by_hand()), repr(desk.set_aside_by_hand())]
        before_made = RulingStore(conn).newest()
        from hearth.accounts import all_accounts

        # Of the viewer's own accounts the desk may say why one is not kept by hand.
        own = {a.ledger_account for a in all_accounts(conn) if member.id in a.owners}
        nowhere = "Assets:Zq:Nowhere"
        made = {
            "enter": lambda a: desk.enter(
                a, day=household.OCT, number=Decimal(0), currency="USD", category="Expenses:Zq:X"
            ),
            "count": lambda a: desk.count(a, day=household.OCT, number=Decimal("1E-20")),
        }
        opened = {e.account for e in books_now.entries if isinstance(e, Open)}
        for account in sorted(opened):
            for name, act in made.items():
                said = answer(lambda act=act, account=account: act(account))
                told.append(said)
                if account not in own:
                    missing = answer(lambda act=act: act(nowhere))
                    if said != missing:
                        refusals.append(f"{name} on {account}: {said} against {missing}")
        assert RulingStore(conn).newest() == before_made, "an act asked of an account recorded"
        if not mine:
            assert RulingStore(conn).newest() == newest, "an act off the desk recorded something"
    finally:
        conn.close()
    return "\n".join(told), refusals


DESK_OWNERS = {
    household.BASE_JOINT_PAYEE: {"avery", "blake"},
    "Hornbills": {"avery", "blake"},
    household.BASE_NOTES[0]: {"avery", "blake"},
    household.BASE_MOVE_PAYEE: {"avery"},
    household.BASE_NOTES[1]: {"avery"},
    household.BASE_CASEY_PAYEE: {"casey"},
    "Petrels": {"casey"},
    household.BASE_NOTES[2]: {"casey"},
    household.BASE_MOVED_AWAY_PAYEE: {"avery"},
    household.BASE_NOTES[3]: {"avery"},
    "AverySolo": {"avery"},
    household.HAND_PAYEE: {"casey"},
    household.HAND_NOTE: {"casey"},
    "Gavials": {"casey"},
    household.JOINT_HAND_PAYEE: {"avery", "blake"},
    "Quetzals": {"avery", "blake"},
    household.BETWEEN_PAYEE: {"avery"},
    "AveryTin": {"avery"},
    "JointTin": {"avery", "blake"},
}
"""Who may be told each word of a change on their entry desk: the owners of every account
the entry stands on now, whoever shares what; the account a joint entry was moved onto among
them, which Blake, who owned it on the joint account, is never told."""


@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_an_entry_desk_tells_each_member_only_their_own_entries_as_they_stand(
    based_world: World, viewer: str
) -> None:
    """Every entry desk, every entry, every act, by every member, after Avery moved a joint
    entry onto Avery's own account: nothing of an entry a member may not change now reaches
    them, an act on one answers exactly as one on an entry that does not exist, and nothing
    is recorded by it."""
    world = based_world
    amend_base(world)

    told, refusals = desk_seen(world, viewer)

    assert not refusals, refusals
    leaked = [t for t, owners in DESK_OWNERS.items() if t in told and viewer not in owners]
    missing = [t for t, owners in DESK_OWNERS.items() if viewer in owners and t not in told]
    assert not leaked, f"{viewer}'s desk told them {leaked}"
    assert not missing, f"{viewer}'s desk never told them {missing}"
    if viewer == "blake":
        assert "'Assets:Zq:Joint'" in told, "Blake is told the entry left the joint account"


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_what_a_member_changed_on_a_ledger_entry_is_seen_exactly_as_the_entry_is(
    based_world: World, scenario: str, viewer: str
) -> None:
    """The ledger's own entries, changed by their owners, are seen exactly as entries are: a
    payee by whoever may see the transactions of an account the entry is on, a category as
    spending detail, a note by nobody yet; and an entry another member sees only one side of,
    or only the totals of, tells them nothing more for being changed. Nothing else the
    household holds leaks for being imported rather than inherited."""
    world = based_world
    amend_base(world)
    choices = share(world, scenario)

    seen = everything_seen(world, world.signed_in(viewer))

    leaked, missing = [], []
    for secret in [*household.secrets(world.account_ids), *household.base_amendment_secrets()]:
        present = [text for text in secret.texts if text in seen]
        if not secret.visible(viewer, choices) and present:
            leaked.append(f"{secret.what}: {present!r}")
    for secret in household.base_amendment_secrets():
        present = [text for text in secret.texts if text in seen]
        if secret.must_show(viewer, choices) and not present:
            missing.append(f"{secret.what}: {secret.texts!r}")
    assert not leaked, f"{viewer} could see: {leaked}"
    assert not missing, f"{viewer} was never shown: {missing}"


class SaysYes:
    """A gate that lets anyone see every part's categories, and is the viewer's own otherwise:
    what a slip in asking it would amount to."""

    def __init__(self, gate: object) -> None:
        self._gate = gate

    def may(self, facet: Facet, owners: object) -> bool:
        return facet is Facet.CATEGORY_BREAKDOWN or self._gate.may(facet, owners)  # type: ignore[attr-defined]

    def disclose(self, facet: Facet, owners: object, compute: Any) -> Any:
        if facet is Facet.CATEGORY_BREAKDOWN:
            return compute()
        return self._gate.disclose(facet, owners, compute)  # type: ignore[attr-defined]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._gate, name)


@pytest.mark.parametrize("slip", ["left over", "every spending total"])
def test_the_tax_crawl_finds_tax_told_without_asking(
    world: World, slip: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The crawl has teeth: tax added up for the left-over panel without asking the gate, or
    told beside every spending total whoever may see its categories, is found on Avery's
    pages, in whole dollars where that is how a page shows it."""
    from hearth.disclosure import common, people

    panels = importlib.import_module("hearth.disclosure.household")

    book_blakes_tax(world)
    choices = share(world, "everyone also shares income")
    assert not any(tax_told(world, "avery", choices)[0])
    if slip == "left over":
        told = panels._told_tax
        monkeypatch.setattr(
            panels,
            "_told_tax",
            lambda h, parts, flows: told(replace(h, gate=SaysYes(h.gate)), parts, flows),
        )
    else:
        unreviewed = common.unreviewed
        for module in (panels, people):
            monkeypatch.setattr(
                module,
                "unreviewed",
                lambda gate, *rest: unreviewed(SaysYes(gate), *rest),  # type: ignore[arg-type]
            )

    leaked, _ = tax_told(world, "avery", choices)

    assert leaked, slip


def test_the_tax_crawl_finds_whose_tax_waits_in_review(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Blake shares categories and income, not transactions: Avery is told Blake's tax, but
    not how much of it waits in Blake's review, which is Blake's review state. A slip that
    says it beside Blake's tax, for every part whose tax is told whatever the viewer may know
    of its review, is found on Avery's pages."""
    from hearth.disclosure import common, people

    panels = importlib.import_module("hearth.disclosure.household")
    scenario = "both joint owners share categories and income, casey shares nothing"
    book_blakes_tax(world)
    choices = share(world, scenario)
    assert not any(tax_told(world, "avery", choices)[0])
    unreviewed = common.unreviewed

    def slipped(gate: Any, parts: Any, *rest: Any) -> Any:
        found = unreviewed(gate, parts, *rest)
        taxed = rest[5] if len(rest) > 5 else None
        if taxed is None:
            return found
        told = [p for p in parts if gate.may(Facet.CATEGORY_BREAKDOWN, p.owners)]
        return replace(found, tax_unreviewed=sum((taxed(p)[1] for p in told), Decimal(0)))

    for module in (panels, people):
        monkeypatch.setattr(module, "unreviewed", slipped)

    leaked, _ = tax_told(world, "avery", choices)

    assert any("waiting in review" in found for found in leaked), leaked


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_what_was_left_over_is_the_same_whoever_looks(world: World, scenario: str) -> None:
    """With Blake's tax in the books: for every part, every month's money in, money out and
    what was left over, as the left-over panel adds them up, are the same for every viewer who
    is shown that part there, whether they are told its tax apart or not."""
    from hearth.figures import month_flows, past_months
    from tests.test_disclosure import disclosure_for

    panels = importlib.import_module("hearth.disclosure.household")
    book_blakes_tax(world)
    share(world, scenario)
    told: dict[frozenset[str], set[tuple[object, ...]]] = {}
    for viewer in household.USERNAMES:
        h = disclosure_for(world, viewer)._household()
        full = {m: month_flows(h.books, h.ownership, m) for m in past_months(h.books.month, 12)}
        shown = panels._left_over(h, [p for p in h.parts if p.accounts], full)
        whole = tuple((m.month, m.money_in - m.money_out - m.tax, m.covered) for m in shown.months)
        assert whole == tuple((m.month, m.left_over, m.covered) for m in shown.months)
        for part in h.parts:
            if h.part_ref(part) not in shown.parts:
                continue
            alone = panels._left_over(h, [part], full)
            owners = frozenset(m.username for m in h.members if m.id in part.owners)
            told.setdefault(owners, set()).add(
                tuple((m.month, m.money_in, m.money_out + m.tax, m.left_over) for m in alone.months)
            )
    assert all(len(ways) == 1 for ways in told.values()), told


def test_an_anonymous_visitor_sees_nothing_at_all(world: World) -> None:
    seen = everything_seen(world, world.anonymous())

    # The redirect to sign in carries the visitor's own URL back to them, so an
    # account id they typed in is not news to them; nothing else may appear.
    leaked = [
        s.what
        for s in household.secrets(world.account_ids)
        if any(text in seen for text in s.texts) and not s.what.endswith(" id")
    ]
    assert not leaked
    client = world.anonymous()
    for probe in probes(world):
        response = client.get(probe.url, headers=probe.headers)
        public = probe.path in PUBLIC_PAGES
        assert response.status_code in ({200} if public else {303, 404}), probe.url
        assert not any(name.title() in response.text for name in household.USERNAMES)


def test_the_crawl_reaches_every_route_the_application_serves(world: World) -> None:
    mounts = [route for route in world.app.routes if isinstance(route, Mount)]
    assert [mount.path for mount in mounts] == ["/static"]
    assert len(world.app.routes) == len(mounts) + len(ROUTERS), "a route is served from elsewhere"

    served = {(method, route.path) for route in served_routes() for method in methods(route)}
    crawled = {("GET", route.path) for route in readable_routes()}
    assert served <= crawled | STATE_CHANGING_ROUTES, "teach this suite to attack the new route"
    for route in readable_routes():
        assert set(route.param_convertors) <= set(path_values(world)), route.path


KITE = "Expenses:Kites"


def decide_on_pages(world: World, username: str) -> list[str]:
    """`username` decides on the review pages as a member does: books a row, accepts a group,
    excludes a row and answers "Where did it go?", undoing each through the form it was given;
    the pages it lands on, and every location it was sent to, as text."""
    client = world.signed_in(username)
    seen: list[str] = []

    def post(path: str, **form: str | list[str]) -> None:
        response = client.post(path, data={"csrf": world.csrf(client), **form})
        assert response.status_code == 303, (path, response.text)
        location = response.headers["location"]
        page = client.get(location).text
        seen.extend([location, page])
        undo = re.search(
            r'action="(/review(?:/where)?/undo)".*?name="ruling" value="([^"]+)"', page, re.S
        )
        if undo is not None and "outcome=undone" not in location:
            back = client.post(undo[1], data={"csrf": world.csrf(client), "ruling": undo[2]})
            assert back.status_code == 303, back.text
            seen.extend([back.headers["location"], client.get(back.headers["location"]).text])

    for review_id, _, _, _ in [r for r in KITE_ROWS if r[0].startswith(username)]:
        post("/review/rows/book", review_id=review_id, account=KITE, shown=KITE)
        post("/review/rows/reject", review_id=review_id)
    shown = [f"{r[0]} {KITE}" for r in KITE_ROWS if r[0].startswith(username)]
    if shown:
        post("/review/groups/accept", group="Kites", rows=shown)
    where = client.get("/review/where").text
    seen.append(where)
    form = re.search(
        r'<form class="mt-6" method="post" action="/review/where/move">.*?</form>', where, re.S
    )
    if form is not None:
        data: dict[str, list[str]] = {}
        for name, value in re.findall(
            r'<input type="hidden" name="([^"]+)" value="([^"]*)">', form[0]
        ):
            data.setdefault(unescape(name), []).append(unescape(value))
        data |= {"answer": ["category"], "category": ["Expenses:Gifts"]}
        response = client.post("/review/where/move", data=data)
        assert response.status_code == 303, response.text
        seen += [response.headers["location"], client.get(response.headers["location"]).text]
    return seen


KITE_ROWS = (
    ("casey-kite-1", "Kites", "-10.00", KITE),
    ("casey-kite-2", "Kites", "-11.00", KITE),
)


@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_no_page_tells_a_number_of_a_household_wide_sequence(world: World, viewer: str) -> None:
    """Every ruling a page names, in a form, a link or a redirect, it names as a token of the
    viewer's own (``hearth.told``): no number of the household's rulings reaches any page, so
    nobody can count by them what anyone else decided."""
    from tests.sequences import bare, number_from
    from tests.test_review_web import add_rows

    number_from(world)
    add_rows(world, *KITE_ROWS)
    seen = []
    for username in household.USERNAMES:
        seen += decide_on_pages(world, username)
    # Decided and taken back, every way the pages offer, so there was something to tell.
    assert sum("outcome=undone" in text for text in seen) >= 4
    assert any("outcome=booked" in text for text in seen)
    seen.append(everything_seen(world, world.signed_in(viewer)).text)
    assert bare(world, "\n".join(seen)) == []


def amounts(page: str) -> set[Decimal]:
    return {Decimal(text.replace(",", "")) for text in re.findall(r"\d[\d,]*\.\d\d", page)}


def test_a_joint_account_cannot_be_recovered_from_what_one_owner_shares(world: World) -> None:
    """Blake shares everything; Avery keeps the joint line's totals. Nothing Casey is sent,
    nor any difference or doubling of what Casey is sent, is the joint balance or spending."""
    scenario = "avery keeps the joint line private, blake shares everything"
    for username, shared in SCENARIOS[scenario].items():
        world.choose(username, shared)
    client = world.signed_in("casey")

    shown: set[Decimal] = set()
    for path in ("/", "/members/blake", "/members/avery", "/net-worth"):
        shown |= amounts(client.get(path).text)

    assert Decimal(household.NET_WORTH["blake"].replace(",", "")) in shown
    derivable = shown | {a - b for a in shown for b in shown}
    derivable |= {2 * a for a in derivable}
    assert Decimal(household.JOINT_NET_WORTH.replace(",", "")) not in derivable
    assert Decimal(household.JOINT_SPENDING.replace(",", "")) not in derivable


ADOPTED = FakeInstitution(
    "ins_hollowmere",
    "Hollowmere Brokerage",
    (
        FakeAccount(
            "brk", "Wrenfield Growth Account", "6161", "investment", "brokerage", Decimal("1.00")
        ),
        FakeAccount("chk", "Thistlecombe Cash", "6262", "depository", "checking", Decimal("1.00")),
    ),
)


def test_an_adopted_connection_is_its_members_alone(world: World, tmp_path: Path) -> None:
    """``hearth plaid adopt`` takes an Item made outside hearth in as one member's own
    connection. Every route is attacked again with it held, its id among those tried: nobody
    else is shown anything of it, and its member is, so the crawl reached it."""
    world.plaid.institutions[ADOPTED.id] = ADOPTED
    item_id, token = world.plaid.made_elsewhere(
        "client-avery", ADOPTED.id, days=120, linked=household.TODAY
    )
    path = tmp_path / "token"
    path.write_text(token)
    adopt = partial(plaid_cli.adopt, world.settings, world.setup, world.clock, token_file=str(path))
    assert adopt(username="avery", confirm=item_id) == 0
    world.item_ids["avery-adopted"] = item_id
    texts = (ADOPTED.name, *(account.name for account in ADOPTED.accounts))

    assert all(text in everything_seen(world, world.signed_in("avery")) for text in texts)
    for other in ("blake", "casey"):
        seen = everything_seen(world, world.signed_in(other))
        assert not [text for text in texts if text in seen], other


# Suggestions: no member's category reaches anyone else through what hearth suggests.

LEARNED_SCENARIOS: dict[str, dict[str, frozenset[Facet]]] = {
    "defaults": {},
    "everyone shares nothing": dict.fromkeys(learned_household.USERNAMES, NOTHING),
    "avery shares transactions, blake nothing": {
        "avery": DEFAULT_SHARED | {Facet.TRANSACTIONS},
        "blake": NOTHING,
    },
    "avery shares categories, blake nothing": {
        "avery": DEFAULT_SHARED | {Facet.CATEGORY_BREAKDOWN},
        "blake": NOTHING,
    },
    "blake shares transactions, avery nothing": {
        "avery": NOTHING,
        "blake": DEFAULT_SHARED | {Facet.TRANSACTIONS},
    },
    "avery shares everything": {"avery": EVERYTHING, "blake": NOTHING},
    "blake shares everything": {"avery": NOTHING, "blake": EVERYTHING},
    "both share everything": dict.fromkeys(("avery", "blake"), EVERYTHING),
    "everyone shares everything": dict.fromkeys(learned_household.USERNAMES, EVERYTHING),
    "both share totals only": dict.fromkeys(
        ("avery", "blake"),
        frozenset(
            {Facet.MONTHLY_SPENDING_TOTAL, Facet.MONTHLY_INCOME_TOTAL, Facet.NET_WORTH_TOTAL}
        ),
    ),
    "both share balances only": dict.fromkeys(
        ("avery", "blake"), frozenset({Facet.ACCOUNT_BALANCES})
    ),
}
"""Every way the members of ``tests/learned.py`` can share what their categories are, or not:
through their transactions, their category breakdown, everything, or only figures; one joint
owner sharing while the other does not, as is the point of a third member who owns nothing."""


def test_no_suggestion_carries_one_members_category_to_another(
    learned: learned_household.Learned,
) -> None:
    """Every row of the other's merchant, the joint account's included, is suggested only from
    what its own owners decided and its owners' own ledger entries, while each member's own
    rows learn from both."""
    lh = learned_household

    def said(account: str, name: str, amount: str) -> tuple[str | None, str | None]:
        item = learned.row(account, name, amount)
        return item.proposed, item.reason.words if item.reason else None

    ledger_says = "As your ledger books it"
    assert said(lh.AVERY_CHK, lh.DELI, "13.00") == ("Expenses:Zq:Marzipan", ledger_says)
    assert said(lh.AVERY_CHK, lh.DELI, "17.00") == ("Expenses:Zq:Marzipan", ledger_says)
    assert said(lh.AVERY_CHK, lh.GROCER, "22.00") == (lh.PANTRY, "Pantry once before")
    assert said(lh.BLAKE_CHK, lh.GROCER, "33.00") == ("Expenses:Zq:Falconry", ledger_says)
    assert said(lh.BLAKE_CHK, lh.GROCER, "23.50") == ("Expenses:Zq:Falconry", ledger_says)
    assert said(lh.JOINT, lh.MARKET, "21.00") == ("Expenses:Zq:Hearthstone", ledger_says)
    # A joint account's rows learn from its own decisions, either owner's.
    assert said(lh.JOINT, lh.DELI, "18.00") == (lh.JOINTLY, "Jointly once before")
    # A merchant only the joint account ever booked teaches a member's own row nothing.
    for account, name, amount in (
        (lh.AVERY_CHK, lh.GROCER, "14.00"),
        (lh.AVERY_CHK, lh.MARKET, "24.00"),
        (lh.BLAKE_CHK, lh.DELI, "16.00"),
        (lh.JOINT, lh.DELI, "15.00"),
        (lh.JOINT, lh.GROCER, "19.00"),
    ):
        assert said(account, name, amount) == (None, "New merchant"), (account, amount)


@pytest.mark.parametrize("scenario", LEARNED_SCENARIOS)
@pytest.mark.parametrize("viewer", learned_household.USERNAMES)
def test_no_page_shows_a_category_a_suggestion_could_have_carried(
    learned: learned_household.Learned, scenario: str, viewer: str
) -> None:
    choices = dict.fromkeys(learned_household.USERNAMES, DEFAULT_SHARED)
    choices.update(LEARNED_SCENARIOS[scenario])
    for username, shared in choices.items():
        learned.choose(username, shared)

    seen = seen_through(probes_of(learned.path_values()), learned.fresh.signed_in(viewer))

    leaked = [
        word
        for word, owner in learned_household.SECRETS.items()
        if word in seen and not learned_household.may_see(viewer, owner, choices)
    ]
    assert not leaked, f"{viewer} could see another member's categories: {leaked}"
    # The crawl reached the suggestions: each member's own reasons are on their Review page.
    mine = {"avery": "Pantry once before", "blake": "As your ledger books it"}
    if viewer in mine:
        assert mine[viewer] in seen
        assert "New merchant" in seen
    # What reaches Casey, who owns nothing, is only what every owner of it shares.
    if viewer == "casey" and Facet.TRANSACTIONS in choices["avery"]:
        assert "Marzipan" in seen


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("viewer", household.USERNAMES)
def test_a_difference_waiting_on_a_count_is_told_only_with_the_balance(
    based_world: World, scenario: str, viewer: str
) -> None:
    """Casey's loan, counted again and disagreeing with the books, waits on that difference:
    told as `counting` to whoever may see its balance, and to nobody else."""
    from hearth.connections import RegisteredConnections
    from hearth.disclosure import Concealed, Disclosure
    from hearth.members import find

    world = based_world
    amend_base(world)
    choices = share(world, scenario)
    conn = world.connect()
    try:
        member = find(conn, viewer)
        assert member is not None
        view = Disclosure.load(conn, member, world.bookkeeper.status)
        try:
            found = view.standing(
                world.account_ids["casey_named"], RegisteredConnections(world.settings.database)
            )
            counting = found.counting
        except Concealed:
            counting = False
    finally:
        conn.close()
    sees = household.shared(Facet.ACCOUNT_BALANCES, frozenset({"casey"}))(viewer, choices)
    assert counting == sees
