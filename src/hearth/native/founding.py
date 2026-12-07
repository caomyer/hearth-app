"""Founding a household from the native app, over the bridge's own wire.

``hearth bridge --found`` starts only on a data directory that holds no household
(``db.holds_household``: no app database, or one with no member yet), and answers the app as
any bridge does while nobody is signed in: every ask ``signed_out``, every act ``signed_out``,
and a ``sign_in`` ``rejected``, as there is nobody to sign in as. Until it founds, it writes
nothing at all, not even the data directory.

It takes one request more than a bridge, ``{"found": {"name", "username", "password"}}``: the
founder's name, the username they sign in with and the password they chose. Founding is
``auth.create_member`` making them the household's first member and an admin, with that
password and not a one-time one, then ``auth.sign_in`` signing them in exactly as ``sign_in``
does; the reply is ``signed_in``, and from then on the bridge is a bridge over the household.

Founding is whole or nothing. Every write before the one transaction that adds the founder (the
data directory, 0700, and the app database's schema, 0600) leaves a directory with no member,
which holds no household, so the next ``--found`` takes it up where it stopped; that
transaction asks that no member exists before it adds one (``create_member``, ``first``), so
of two bridges founding one directory at once exactly one does, and the other is told the
household is there; and every write after it is a sign-in, which signing in again does again.

The password is checked by the rules every password is (``passwords.check_acceptable``), used
once to make the founder and once to sign them in, and never kept, logged or told back; a
founding the rules refuse writes nothing and says why in words.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from hearth import auth, datadir, db, passwords
from hearth.clock import Clock
from hearth.config import DATABASE_FILE, Settings
from hearth.native.bridge import SIGNED_OUT, Bridge, Outcome
from hearth.native.common import HOUSEHOLD, Acted, Answer, Done, Given, Kept, Settled
from hearth.native.household import member_refusal
from hearth.passwords import PasswordRejectedError

__all__ = ["FOUND_REFUSALS", "Founder"]

FOUND_REFUSALS = ("household", "username", "name", "password", "not_empty", "not_ours")
"""Why a household was not founded, by the engine's word: one is there already; the
username, the name or the password is one the rules refuse; the folder holds hearth data
but no household, more than an interrupted founding leaves (``datadir.foundable``); or it
belongs to another user of the Mac."""

NOT_EMPTY = Settled(Kept.REFUSED, ("not_empty", datadir.NOT_EMPTY_SAID))
NOT_OURS = Settled(Kept.REFUSED, ("not_ours", datadir.NOT_OURS_SAID))

_SIGNED = {Outcome.SIGNED_IN: Kept.SIGNED_IN, Outcome.THROTTLED: Kept.THROTTLED}


@dataclass(slots=True)
class Founder:
    """The app's way in where no household is yet: signed out, until it founds one."""

    data_dir: Path
    settings: Callable[[], Settings]
    """The household's settings, which make its data directory: asked only once founding."""
    open_bridge: Callable[[Settings], Bridge]
    """A bridge over the household in `settings`, recomputing and syncing as any does."""
    clock: Clock
    _bridge: Bridge | None = field(default=None, init=False)

    def found(self, name: str, username: str, password: str) -> Settled:
        """Found the household with its first member, or say in words why not."""
        if self._bridge is not None:
            return self._bridge.found(name, username, password)
        refusal = member_refusal(name, username)
        if refusal is None:
            try:
                passwords.check_acceptable(password)
            except PasswordRejectedError as error:
                refusal = ("password", str(error))
        if refusal is not None:
            return Settled(Kept.REFUSED, refusal)
        database = self.data_dir / DATABASE_FILE
        if not datadir.foundable(self.data_dir):
            if not db.holds_household(database):
                # Somebody's hearth data, but no household: never a founder's to inherit.
                return NOT_EMPTY
            return self._founded_by_another()
        # Nothing but the app database is written before the transaction that founds, so an
        # interrupted founding leaves no more than the next one takes up (`foundable`).
        self.data_dir.mkdir(mode=datadir.PRIVATE_DIRECTORY, parents=True, exist_ok=True)
        try:
            datadir.keep_private(self.data_dir)
        except datadir.NotOurs:
            return NOT_OURS
        db.initialise(database)
        conn = db.connect(database)
        try:
            auth.create_member(
                conn,
                actor=None,
                username=username,
                display_name=name,
                is_admin=True,
                password=password,
                now=self.clock(),
                first=True,
            )
        except auth.HouseholdExists:
            return self._founded_by_another()
        finally:
            conn.close()
        # Founded: only now its settings, which write its signing key, and a bridge over it.
        self._bridge = self.open_bridge(self.settings())
        # The founder was made with this very password a moment ago, so the one thing that can
        # keep them out is the throttle, which a sign-in then waits out.
        signed = self._bridge.sign_in(username, password)
        return Settled(_SIGNED.get(signed, Kept.THROTTLED))

    def _founded_by_another(self) -> Settled:
        """Another founded it first: this is a bridge over their household now, which the app
        signs in to as to any other."""
        self._bridge = self.open_bridge(self.settings())
        return HOUSEHOLD

    def sign_in(self, username: str, password: str) -> Outcome:
        if self._bridge is None and db.holds_household(self.data_dir / DATABASE_FILE):
            # Founded meanwhile, by another: a bridge over it, signed in to as any is.
            self._bridge = self.open_bridge(self.settings())
        if self._bridge is not None:
            return self._bridge.sign_in(username, password)
        # Nobody is a member yet: rejected, after as long as a wrong password takes.
        passwords.verify_nothing(password)
        return Outcome.REJECTED

    def sign_out(self) -> Outcome:
        return self._bridge.sign_out() if self._bridge is not None else Outcome.SIGNED_OUT

    def answer(self, ask: str, given: Given | None = None) -> Answer:
        if self._bridge is None:
            return dict(SIGNED_OUT)
        return self._bridge.answer(ask, given)

    def act(self, action: str, given: Given | None = None) -> Done:
        if self._bridge is None:
            return Acted.SIGNED_OUT
        return self._bridge.act(action, given)
