"""The household itself, for the native app: where its first run stands, its Plaid accounts,
whose each of the viewer's connected accounts is, what is ready once it is set up, and the
three acts a first run takes beside founding it, adding a member, saving a Plaid account's keys
and saying whose each connected account is.

Every screen here is written from the viewer's own view (``Disclosure``) and their own
connector (``Disclosure.connector``), and every act is the call the web pages make for it:
adding a member is ``auth.create_member``, as ``/admin/members`` and ``hearth add-member`` add
one, through ``Disclosure.add_member``; saving keys is ``Connector.save_credentials``, as
``/connect/credentials`` saves them; saying whose an account is is ``Connector.confirm``, as
``/connect/map`` confirms one, which claims each new account through ``accounts.claim_all``,
the one way any account comes to be owned. Nothing here decides who may do what: an act the
viewer may not take is `missing`, exactly like one that is not there.

What a first run shows next is said by `setup`, from what the household already holds, never a
step it was on: so quitting halfway, or a step that failed, resumes where the household stands.
"""

from collections.abc import Mapping, Sequence

from hearth import members
from hearth.disclosure import Concealed, Disclosure
from hearth.members import MemberRejectedError
from hearth.native.common import (
    LONGEST_TEXT,
    MOST_ROWS,
    Answer,
    Around,
    Given,
    Kept,
    Malformed,
    Settled,
    count_in,
    moment,
    only,
)
from hearth.plaid.connector import (
    NEW,
    Connector,
    Held,
    PlaidAccountView,
    Refusal,
    Refused,
    ToMap,
)
from hearth.plaid.connector import Mapping as Filed
from hearth.plaid.mapping import PROBLEM_SAID, Problem
from hearth.told import is_token, resolve_name, told_name
from hearth.vault.secret import Secret

__all__ = [
    "ACTS",
    "member_refusal",
    "plaid_screen",
    "ready_screen",
    "setup_screen",
    "whose_screen",
]


def connector_for(view: Disclosure, around: Around) -> Connector:
    settings = around.settings
    return view.connector(
        around.conn,
        database=settings.database,
        feed_path=settings.feed_database,
        data_dir=settings.data_dir,
        setup=around.plaid,
        clock=around.clock,
        # Neither screen nor act here starts anything in the background.
        runner=lambda work: work(),
    )


def setup_screen(view: Disclosure, _asked: object, around: Around) -> Answer:
    """What the household holds that a first run goes by, for the viewer alone: who they are,
    who else is in the household by name, whether their next connection has a Plaid account to
    go through, their own connections and how many of the accounts those reach are in the
    books, the accounts they named, whether the household's ledger is in and, for an admin, how
    many of its accounts nobody owns yet; whether a bank they connected from the app may be
    waiting to be taken in (`link_waiting`), which another ``hearth link`` finishes; then which
    of the first run's steps are done and what is next, in the engine's words (`STEPS`).
    Nothing of another member's connections, keys or standing."""
    mine = connector_for(view, around).overview()
    ledger = view.ledger_desk(around.settings, around.clock).standing()
    you, *others = view.members()
    named = view.named_by_hand()
    unclaimed = ledger.unclaimed or 0
    has_ledger = ledger.imported_on is not None or ledger.inherited
    banks = bool(mine.items) or has_ledger or named > 0
    waiting = (mine.accounts - mine.mapped) + unclaimed
    done = {"household": True, "banks": banks, "whose": banks and waiting == 0}
    upcoming = next((step for step in STEPS if not done[step]), READY)
    keys = mine.using is not None
    return {
        "you": {
            "username": you.username,
            "name": you.display_name,
            "hue": you.hue,
            "admin": view.viewer_is_admin,
        },
        "others": [{"name": m.display_name, "hue": m.hue} for m in others],
        "keys": keys,
        "connections": len(mine.items),
        "link_waiting": mine.waiting,
        "accounts": mine.accounts,
        "confirmed": mine.mapped,
        "named": named,
        "ledger": {
            "imported": ledger.imported_on is not None,
            "inherited": ledger.inherited,
            "unclaimed": ledger.unclaimed,
        },
        "steps": [{"step": step, "done": done[step]} for step in STEPS],
        "next": {"step": upcoming, "said": _next_said(upcoming, keys=keys, waiting=waiting)},
    }


STEPS = ("household", "banks", "whose")
"""The first run's steps the household's own holdings say are done, in order: it is founded;
some account is in it, connected, named by hand or the household's ledger's; and every account
the viewer's connections reach, and, for an admin, every account of the ledger, has its
owners. A step is never done by being shown, only by what it writes."""

READY = "ready"
"""What is next once every step is done: the books, as `ready` says them."""


def _next_said(step: str, *, keys: bool, waiting: int) -> str:
    """What is next, in the app's words."""
    match step:
        case "banks" if keys:
            return "Connect a bank, add an account you keep by hand, or bring in your ledger."
        case "banks":
            return (
                "Enter your Plaid account's keys to connect a bank, or add an account you keep"
                " by hand, or bring in your ledger."
            )
        case "whose" if waiting == 1:
            return "Say whose your new account is."
        case "whose":
            return f"Say whose each of your {waiting} new accounts is."
        case _:
            return "Your books are set up: see what waits for you."


def whose_screen(view: Disclosure, _asked: object, around: Around) -> Answer:
    """Each of the viewer's own connected accounts, whose it is if that is said, and if not,
    whom it may be: the viewer's alone, or joint with any other members, as ``/connect/map``
    offers it, each choice told as a token of the viewer's own (``hearth.told``), never by
    member. The name the household will call it is proposed, and so is where the books will keep
    it (`ledger`), as ``/connect/map`` proposes it from the accounts the viewer may see alone, so
    it tells nothing. Nothing of another member's connections."""
    found = connector_for(view, around).mapping()
    return {
        "accounts": [_whose(row, around) for row in found.rows],
        "waiting": sum(1 for row in found.rows if not row.confirmed),
    }


_OWNERS = "owners"
"""The kind of name an owner choice's token is told as (``told.told_name``)."""


def _whose(row: ToMap, around: Around) -> Answer:
    account = row.account
    told: Answer = {
        "id": account.account_id,
        "institution": row.institution,
        "name": account.name,
        "mask": account.mask,
        "kind": account.kind,
        "set": row.confirmed,
    }
    if row.confirmed:
        filed = row.chosen.account
        told["called"] = filed.name if filed is not None else None
        told["owners"] = row.owner_choices[0].label
        return told
    told["called"] = row.default_name
    told["ledger"] = row.chosen.ledger_account
    told["choices"] = [
        {"key": told_name(_OWNERS, choice.key, around.teller), "label": choice.label}
        for choice in row.owner_choices
    ]
    return told


CLAIM_REFUSALS: Mapping[str, str] = {
    "not_ready": "Your books are still being worked out. Try again in a moment.",
    "set": "Whose that account is was said already. It stays as it is.",
    "changed": "Something changed since this was shown. Look again and choose once more.",
    "name": "That name is too long, or is not one the household's books can hold.",
}
"""Why no account's owners were said, by the engine's word and in the app's words."""

LEDGER_REFUSALS: Mapping[str, str] = {
    problem.value.replace("-", "_"): PROBLEM_SAID[problem]
    for problem in Problem
    if problem not in {Problem.NAME_TOO_LONG, Problem.NAME_NOT_NEW}
}
"""Why the ledger name given for one account cannot be kept, by the engine's word and in the
mapping page's own words (``mapping.PROBLEM_SAID``): one rule, the page's. A name in use is
`in_use`, one answer wherever the account in the way sits and whoever owns it."""


def _claimed(given: Given) -> list[tuple[str, str, str, str | None]]:
    """`accounts`: each connected account by its id, the token of the owner choice offered for
    it, the name the household will call it, empty for the one proposed, and, if the member
    gives one, the ledger name the books will keep it under (`ledger`); one row each."""
    only(given, frozenset({"accounts"}))
    rows = given.get("accounts")
    if not isinstance(rows, list) or not 0 < len(rows) <= MOST_ROWS:
        raise Malformed
    found: list[tuple[str, str, str, str | None]] = []
    for row in rows:
        if not isinstance(row, dict) or not {"id", "owners", "name"} <= row.keys() <= _CLAIM_KEYS:
            raise Malformed
        account, owners, name = row["id"], row["owners"], row["name"]
        if not (isinstance(account, str) and 0 < len(account) <= LONGEST_TEXT):
            raise Malformed
        if not is_token(owners) or not (isinstance(name, str) and len(name) <= LONGEST_TEXT):
            raise Malformed
        ledger = row.get("ledger")
        if ledger is not None and not (isinstance(ledger, str) and len(ledger) <= LONGEST_TEXT):
            raise Malformed
        found.append((account, str(owners), name, ledger))
    if len({account for account, *_ in found}) != len(found):
        raise Malformed
    return found


_CLAIM_KEYS = frozenset({"id", "owners", "name", "ledger"})


def claim_accounts(view: Disclosure, given: Given, around: Around) -> Settled:
    """Say whose each of the viewer's connected accounts named is, and what the household
    calls it, all at once or none: through ``Connector.confirm``, as ``/connect/map`` says it,
    so each becomes a new account of the household's claimed through ``accounts.claim_all``,
    owned by the viewer and whoever else the choice offered names. An account whose owners
    were said already is never said again: owners are never changed.

    Where the books keep each is the ledger name `whose` proposed, or the one the member gives,
    held to the mapping page's one rule (``Connector.confirm``, ``mapping.check_new``): one it
    cannot keep, a name in use among them, is refused for that account in the page's words,
    and nothing is written."""
    chosen = _claimed(given)
    connector = connector_for(view, around)
    rows = {row.account.account_id: row for row in connector.mapping().rows}
    if any(account not in rows for account, *_ in chosen):
        raise Concealed
    if view.books is None:
        return _claim_refused("not_ready")
    filed: list[Filed] = []
    for account, token, name, ledger in chosen:
        row = rows[account]
        if row.confirmed:
            return _claim_refused("set")
        key = resolve_name(token, _OWNERS, [c.key for c in row.owner_choices], around.teller)
        if key is None:
            return _claim_refused("changed")
        target = row.chosen
        new = ledger is not None or target.is_new
        filed.append(
            Filed(
                account_id=account,
                target=NEW if new else target.ledger_account,
                owners=key,
                confirm=True,
                path=(ledger if ledger is not None else target.ledger_account) if new else "",
                name=name.strip() if new else "",
            )
        )
    proposed = connector.mapping(filed)
    try:
        connector.confirm(filed, near_seen=proposed.near)
    except Held as held:
        return _held_refused([account for account, *_ in chosen], held.view.rows)
    except Refused:
        return _claim_refused("changed")
    return Settled(Kept.CLAIMED)


def _held_refused(asked: list[str], rows: Sequence[ToMap]) -> Settled:
    """Why the first account, in the order the app gave them, whose ledger name or household
    name cannot be kept, is refused, said of every account given that is refused for the same
    reason: two given one ledger name are both `twice`, and the sentence sits under each, the
    one the person just typed among them. Only ids the app gave are named. Any other hold is
    something that changed."""
    by_id = {row.account.account_id: row for row in rows if row.confirmed}
    held = [(account, by_id[account]) for account in asked if account in by_id]
    for _, row in held:
        if row.problem is None:
            continue
        if row.path_problem is not None:
            why = row.path_problem.value.replace("-", "_")
            alike = tuple(a for a, other in held if other.path_problem is row.path_problem)
            return Settled(Kept.REFUSED, (why, LEDGER_REFUSALS[why]), about=alike)
        alike = tuple(a for a, other in held if other.name_problem is not None)
        return Settled(Kept.REFUSED, ("name", CLAIM_REFUSALS["name"]), about=alike)
    return _claim_refused("changed")


def _claim_refused(why: str) -> Settled:
    return Settled(Kept.REFUSED, (why, CLAIM_REFUSALS[why]))


def ready_screen(view: Disclosure, _asked: object, around: Around) -> Answer:
    """What the books hold for the viewer once they are set up, as the first run's last step
    says it: of the rows on their own desk, how many have a suggestion and how many none, both
    waiting for them, as nothing is accepted until a person accepts it; how many wait to be
    told where their money went; how many are decided; and whether their own connections'
    history is still arriving. Nothing of another member's queue or connections."""
    items = view.review_desk(around.rulings, around.clock).items()
    suggested = sum(1 for i in items if i.actionable and i.item.proposed is not None)
    unsuggested = sum(1 for i in items if i.actionable and i.item.proposed is None)
    where = sum(1 for i in items if i.one_sided)
    reviewed = sum(1 for i in items if not i.unreviewed)
    arriving = connector_for(view, around).import_view()
    return {
        "rows": {
            "suggested": suggested,
            "unsuggested": unsuggested,
            "where": where,
            "reviewed": reviewed,
            "total": len(items),
        },
        "connections": len(arriving.items),
        "arriving": bool(arriving.items) and not arriving.history_complete,
        "said": _ready_said(suggested, unsuggested, where),
    }


def _ready_said(suggested: int, unsuggested: int, where: int) -> str:
    """What the books hold, in the app's words: never that anything is decided."""
    waiting = suggested + unsuggested + where
    if waiting == 0:
        return "Nothing waits for you yet."
    parts = []
    if suggested:
        parts.append(f"{suggested} {'has' if suggested == 1 else 'have'} a suggestion")
    if unsuggested:
        parts.append(f"{unsuggested} {'has' if unsuggested == 1 else 'have'} none")
    if where:
        need = "needs" if where == 1 else "need"
        parts.append(f"{where} {need} to be told where the money went")
    said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    rows = "transaction waits" if waiting == 1 else "transactions wait"
    return f"{waiting} {rows} for you: {said}."


def plaid_screen(view: Disclosure, _asked: object, around: Around) -> Answer:
    """The Plaid accounts the viewer may connect through, as ``/connect`` shows them: their
    own, and the household's, which every member may choose; which one their next connection
    would use; whether they may enter the household's; and the environments a Plaid account
    may be in. Never a key, and never whose connections use the household's."""
    found = connector_for(view, around).overview()
    return {
        "own": _plaid_account(found.own),
        "household": _plaid_account(found.household),
        "chose_household": found.chose_household,
        "using": (
            None if found.using is None else "household" if found.using.is_household else "own"
        ),
        "may_set_household": found.may_manage_household,
        "environments": [environment.value for environment in found.environments],
    }


def _plaid_account(account: PlaidAccountView | None) -> Answer | None:
    if account is None:
        return None
    capacity = account.capacity
    return {
        "environment": account.environment.value,
        "allowance": capacity.limit,
        "used_elsewhere": capacity.used_elsewhere,
        "in_hearth": capacity.in_hearth,
        "remaining": capacity.remaining,
        "registered_by": account.registered_by,
        "saved_at": moment(account.saved_at),
    }


MEMBER_REFUSALS = ("username", "name", "taken")
"""Why a member was not added, by the engine's word: a username or a name the rules refuse
(``members.check_username``, ``members.check_display_name``), or a username taken."""


def member_refusal(name: str, username: str) -> tuple[str, str] | None:
    """Why a member of `name` and `username` would not be added, by the rules every way in
    holds them to, in the words those rules say it with; None where they would be."""
    try:
        members.check_username(members.normalise_username(username))
    except MemberRejectedError as error:
        return ("username", str(error))
    try:
        members.check_display_name(name.strip())
    except MemberRejectedError as error:
        return ("name", str(error))
    return None


def _read_member(given: Given) -> tuple[str, str]:
    if given.keys() != {"name", "username"}:
        raise Malformed
    name, username = given["name"], given["username"]
    if not (isinstance(name, str) and isinstance(username, str)):
        raise Malformed
    if not (0 < len(name) <= LONGEST_TEXT and 0 < len(username) <= LONGEST_TEXT):
        raise Malformed
    return name, username


def add_member(view: Disclosure, given: Given, around: Around) -> Settled:
    """Add a member by name and username, for an admin alone: one nobody can sign in as until
    an admin gives them a password, enough for an account to be theirs and the viewer's."""
    name, username = _read_member(given)
    if not view.viewer_is_admin:
        # Before anything is said of what was asked, as a missing act is told.
        raise Concealed
    refusal = member_refusal(name, username)
    if refusal is not None:
        return Settled(Kept.REFUSED, refusal)
    try:
        view.add_member(around.conn, username=username, name=name, now=around.clock())
    except MemberRejectedError:
        # The rules passed above, so the one left is that the username is taken.
        return Settled(Kept.REFUSED, ("taken", "That username is taken."))
    return ADDED


ADDED_SAID = (
    "Nobody can sign in as them yet. An admin gives them a password with Reset password,"
    " under Members in hearth's web pages."
)
"""What the admin who added a member is told of it: that nobody can sign in as them, and the
one way a password reaches them (`docs/native.md`), in the app's words."""

ADDED = Settled(Kept.ADDED, said=ADDED_SAID)
"""What `add_member` is told once the member is added."""


KEYS_REFUSALS: Mapping[Refusal, tuple[str, str]] = {
    Refusal.CREDENTIALS_INCOMPLETE: ("incomplete", "Enter both the client ID and the secret."),
    Refusal.KEYS_MALFORMED: (
        "malformed",
        "That is not a Plaid client ID and secret: each is letters, digits and punctuation"
        " with no spaces, as Plaid's dashboard shows them.",
    ),
    Refusal.NOT_UNDERSTOOD: (
        "not_understood",
        "Choose one of the environments offered, and an allowance of 1 to 1,000 connections.",
    ),
    Refusal.CREDENTIALS_IN_USE: (
        "in_use",
        "This Plaid account still has connections, so its client ID and environment stay as"
        " they are. Remove its connections first.",
    ),
}
"""Why a Plaid account's keys were not saved, by the engine's word and in the app's words:
the very refusals of ``Connector.save_credentials`` that ``/connect/credentials`` shows."""

SCOPES = {"own": False, "household": True}
"""Whose Plaid account the keys are for, as ``/connect/credentials`` names it: the viewer's own,
or the household's, which an admin enters."""

_KEYS = frozenset({"client_id", "secret", "environment", "scope", "allowance", "used_elsewhere"})


def _secret(given: Given, key: str) -> Secret | None:
    """A key read straight into `Secret`, as the web form reads one, stripped; None for one of
    blanks, which is refused as incomplete."""
    value = given.get(key)
    if not isinstance(value, str):
        raise Malformed
    value = value.strip()
    return Secret(value) if value else None


def plaid_keys(view: Disclosure, given: Given, around: Around) -> Settled:
    """Seal a Plaid account's client id and secret in the vault, exactly as the web's form
    does: the viewer's own account's, or the household's for an admin. Checked in shape only;
    Plaid is asked nothing, so no approval is needed, and the keys are never told back."""
    only(given, _KEYS)
    if not {"client_id", "secret", "environment"} <= given.keys():
        raise Malformed
    scope = given.get("scope", "own")
    environment = given["environment"]
    if scope not in SCOPES or not isinstance(environment, str):
        raise Malformed
    allowance = count_in(given, "allowance", 0, 1_000_000, default=10)
    used = count_in(given, "used_elsewhere", 0, 1_000_000, default=0)
    client_id, secret = _secret(given, "client_id"), _secret(given, "secret")
    try:
        connector_for(view, around).save_credentials(
            household=SCOPES[str(scope)],
            client_id=client_id,
            secret=secret,
            environment=environment,
            item_limit=str(allowance),
            used_elsewhere=str(used),
        )
    except Refused as refused:
        return Settled(Kept.REFUSED, KEYS_REFUSALS[refused.reason])
    return Settled(Kept.SAVED)


ACTS = {"add_member": add_member, "plaid_keys": plaid_keys, "claim_accounts": claim_accounts}
"""The acts on the household itself the app may ask, by the name it asks with."""
