"""The household itself, for the native app: where its first run stands, its Plaid accounts,
and the two acts a first run takes beside founding it, adding a member and saving a Plaid
account's keys.

Every screen here is written from the viewer's own view (``Disclosure``) and their own
connector (``Disclosure.connector``), and every act is the call the web pages make for it:
adding a member is ``auth.create_member``, as ``/admin/members`` and ``hearth add-member`` add
one, through ``Disclosure.add_member``; saving keys is ``Connector.save_credentials``, as
``/connect/credentials`` saves them. Nothing here decides who may do what: an act the viewer
may not take is `missing`, exactly like one that is not there.

What a first run shows next is worked out by the app from `setup`, which answers only what the
household already holds, never a step it was on: so quitting halfway, or a step that failed,
resumes where the household stands.
"""

from collections.abc import Mapping

from hearth import members
from hearth.disclosure import Concealed, Disclosure
from hearth.members import MemberRejectedError
from hearth.native.common import (
    LONGEST_TEXT,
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
from hearth.plaid.connector import Connector, PlaidAccountView, Refusal, Refused
from hearth.vault.secret import Secret

__all__ = ["ACTS", "member_refusal", "plaid_screen", "setup_screen"]


def _connector(view: Disclosure, around: Around) -> Connector:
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
    books, and whether the household's ledger is in. Nothing of another member's connections,
    keys or standing."""
    mine = _connector(view, around).overview()
    ledger = view.ledger_desk(around.settings, around.clock).standing()
    you, *others = view.members()
    return {
        "you": {
            "username": you.username,
            "name": you.display_name,
            "hue": you.hue,
            "admin": view.viewer_is_admin,
        },
        "others": [{"name": m.display_name, "hue": m.hue} for m in others],
        "keys": mine.using is not None,
        "connections": len(mine.items),
        "accounts": mine.accounts,
        "confirmed": mine.mapped,
        "ledger": {"imported": ledger.imported_on is not None, "inherited": ledger.inherited},
    }


def plaid_screen(view: Disclosure, _asked: object, around: Around) -> Answer:
    """The Plaid accounts the viewer may connect through, as ``/connect`` shows them: their
    own, and the household's, which every member may choose; which one their next connection
    would use; whether they may enter the household's; and the environments a Plaid account
    may be in. Never a key, and never whose connections use the household's."""
    found = _connector(view, around).overview()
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
        _connector(view, around).save_credentials(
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


ACTS = {"add_member": add_member, "plaid_keys": plaid_keys}
"""The acts on the household itself the app may ask, by the name it asks with."""
