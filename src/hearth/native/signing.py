"""Signing the native app in and out, for every process that answers it over its wire.

Signing in goes through ``hearth.auth.sign_in``, as the pages' sign-in does, with the same
throttling: a wrong password and an unknown username are one outcome, and neither says which it
was. A member signed in holds a session like a page's (``hearth.sessions``), checked on every
use, so a password reset or change that signs a member out everywhere signs the app out too.

The password is used once, to sign in, and never kept, logged or written anywhere.

`hearth.native.bridge` signs the app in for as long as it runs; ``hearth.native.linking`` for one
connection, and no longer.
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from hearth import auth, db, members, sessions
from hearth.config import Settings

CLIENT = "native app"
"""What the throttle counts the app's failed sign-ins against, as a page's are counted against
the address they came from."""


class Outcome(StrEnum):
    """What the app is told when it signs in or out."""

    SIGNED_IN = "signed_in"
    REJECTED = "rejected"
    """Wrong username or password. Which of the two is never said."""
    THROTTLED = "throttled"
    """Too many recent failures for this username, or from the app."""
    MUST_CHANGE_PASSWORD = "must_change_password"  # noqa: S105 - an outcome, not a password
    """The password is right, but it is a one-time password, which is changed in hearth's own
    pages. The app stays signed out."""
    SIGNED_OUT = "signed_out"


@dataclass(frozen=True, slots=True)
class Signed:
    """A member signed in, by their session."""

    member_id: members.MemberId
    token: str

    def __repr__(self) -> str:
        return f"Signed(member_id={self.member_id})"


def sign_in(
    settings: Settings, clock: Callable[[], datetime], username: str, password: str
) -> tuple[Outcome, Signed | None]:
    """Sign in as a member, and the session that holds them signed in when it worked."""
    conn = db.connect(settings.database)
    try:
        now = clock()
        match auth.sign_in(conn, username, password, client=CLIENT, now=now):
            case auth.SignedIn(member=member, token=token):
                if member.must_change_password:
                    auth.sign_out(conn, member, token, now=now)
                    return Outcome.MUST_CHANGE_PASSWORD, None
                return Outcome.SIGNED_IN, Signed(member.id, token)
            case auth.Throttled():
                return Outcome.THROTTLED, None
            case auth.Rejected():
                return Outcome.REJECTED, None
    finally:
        conn.close()


def sign_out(settings: Settings, clock: Callable[[], datetime], signed: Signed) -> None:
    """Revoke the session `signed` holds."""
    conn = db.connect(settings.database)
    try:
        member = members.get(conn, signed.member_id)
        if member is not None:
            auth.sign_out(conn, member, signed.token, now=clock())
    finally:
        conn.close()


def live(conn: sqlite3.Connection, signed: Signed, now: datetime) -> members.Member | None:
    """The member `signed` holds signed in, while their session lasts."""
    if sessions.resolve(conn, signed.token, now=now) != signed.member_id:
        return None
    return members.get(conn, signed.member_id)
