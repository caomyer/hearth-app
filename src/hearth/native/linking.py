"""Connecting one bank from the Mac app: ``hearth link``, a process for one click, and no more.

The bridge is never approved to link (``hearth.plaid.approval``). The app starts this process
instead, once per click on "Connect a bank", with ``--approve-plaid link --approve-plaid read``
and no other argument, so the click is the approval for that one connection and its argument
list holds no token, key or password (``docs/native.md``, "Connecting a bank from the app").

It speaks the bridge's wire (``hearth.native.stdio``) on its own standard input and output:

- It starts signed out, and takes exactly one ``sign_in``, through ``hearth.auth.sign_in`` as a
  bridge's does (``hearth.native.signing``). Any outcome but ``signed_in`` ends it.
- Then exactly one ``{"id": 2, "act": "connect"}``. It is told
  ``{"id": 2, "outcome": "opening", "url": "https://...", "resumed": false}`` once Plaid's Hosted
  Link is ready at that address for the app to open in the person's own browser, and then one
  final outcome under the same number: ``connected``, ``closed``, ``left``, ``failed`` or
  ``expired``; or, before anything is opened, ``no_keys`` or ``no_slot``. A ``failed`` or
  ``left`` carries Plaid's error ``code`` and its ``request`` id where Plaid gave them. Then
  the process revokes its session and exits.
- Or, instead of ``connect``, exactly one
  ``{"id": 2, "act": "sign_in_again", "with": {"bank": "<token>"}}``: Link's update mode for one
  of the member's own connections, named by the token the ``banks`` screen tells it as
  (``common.bank``), whose bank wants its member to sign in again. It is told the same
  ``opening`` and then ``connected``, the connection working again, or ``closed``, ``left``,
  ``failed`` or ``expired`` as ``connect`` is; or, before anything is opened, ``no_keys``. It
  makes no Item, exchanges nothing and uses no connection: the connection's own access token
  goes from the vault to Plaid to make the Link token, and nowhere else. Which act it is comes
  from the act alone: a name that is no connection of the member's own, another member's, a
  removed one, a forged one or none at all alike, is told ``missing`` before Plaid is asked
  anything; one of their own that wants no sign-in, ``not_needed``.
- The member has one session at a time, of either kind: while one waits of the other kind, or
  signing in another bank, the act is told ``busy`` before anything is opened, and never
  resumes it as itself.
- While a session the member started before waits, because the ``hearth link`` that started it
  ended before hearing how it ended, ``connect`` finishes that one rather than opening another
  (``Connector.start_hosted``): ``opening`` says ``"resumed": true`` with the same address while
  it is still open, and a session that already ended is told its final outcome at once. So a
  connection is never spent twice, and every process still takes one act.
- With hearth's stand-in for Plaid nothing is opened: ``opening`` carries
  ``"banks": [{"name": ..., "id": ...}]``, the invented banks, in place of ``url``, and the app
  says which the person chose with ``{"id": 3, "choose": "<id>"}``, or ``null`` for closing
  Link, told ``{"id": 3, "outcome": "chosen"}``. Its end is learned the very way a real
  session's is (``Connector.follow_hosted``).

It builds no ``Doorway``, answers no ask (``{"state": "missing"}`` signed in, ``signed_out``
before), and tells nothing of the household: it can only connect a bank, or sign one in again,
for the member signed in to it. Any other act is ``missing``; a second sign-in or act is
``not_allowed``; a ``sign_out`` ends it. When its standard input closes, it stops at once,
revokes its session and exits, leaving a session still open sealed for the next ``hearth link``
to finish.

It neither syncs nor recomputes: the serving bridge takes in the new connection, or the one
signed in again, through ``books.standing`` and syncs it through its own `Refresher` when it may
read (``Connector.finish_link``, ``Refresher.take_up``).
"""

import json
import logging
import queue
import sqlite3
import sys
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from hearth import db, runlog
from hearth.books import Status
from hearth.config import Settings
from hearth.connections import RegisteredConnections
from hearth.disclosure import Concealed, Disclosure
from hearth.members import Member
from hearth.native import signing
from hearth.native.common import MISSING, Acted, Answer, Viewer, bank_of
from hearth.native.signing import Outcome, Signed
from hearth.native.stdio import BAD_REQUEST, read_request
from hearth.plaid.connector import Ended, Followed, HostedStart, Refusal, Refused
from hearth.plaid.setup import PlaidSetup

__all__ = ["END", "Linked", "Linker", "stdin_lines"]

_log = logging.getLogger(__name__)

_KINDS = ("ask", "act", "sign_in", "sign_out", "found", "choose")
"""What a line may hold here: the bridge's five, and the stand-in's `choose`."""

CONNECT = "connect"
SIGN_IN_AGAIN = "sign_in_again"
ACTS = (CONNECT, SIGN_IN_AGAIN)
"""The one act a ``hearth link`` takes, either of them."""


class Linked(StrEnum):
    """What ``connect`` is told: `OPENING` first, then one of the rest."""

    OPENING = "opening"
    CONNECTED = "connected"
    CLOSED = "closed"
    LEFT = "left"
    FAILED = "failed"
    EXPIRED = "expired"
    NO_SLOT = "no_slot"
    NO_KEYS = "no_keys"
    BUSY = "busy"
    NOT_NEEDED = "not_needed"


CLAIM_LOCK_CODE = "HEARTH_CLAIM_LOCK"
"""`failed`'s code when the member's claim lock cannot be used: something other than a plain
file of this user's is where it is kept in the data directory (``Connector.start_hosted``)."""

CHOSEN = "chosen"
"""What a stand-in's `choose` is told once the invented bank is chosen, or Link closed."""

_ENDED: Final = {
    Ended.CONNECTED: Linked.CONNECTED,
    Ended.CLOSED: Linked.CLOSED,
    Ended.LEFT: Linked.LEFT,
    Ended.FAILED: Linked.FAILED,
    Ended.EXPIRED: Linked.EXPIRED,
}


class _End:
    """Standard input closed."""

    def __repr__(self) -> str:
        return "END"


END: Final = _End()

type Read = Callable[[float | None], str | _End | None]
"""The next line the app sent, waiting at most so many seconds (forever for None): None when
none came in that time, `END` once standard input has closed."""


def stdin_lines(lines: Iterable[str] | None = None) -> Read:
    """`Read` over `lines`, by default standard input, read on a thread of its own, so a wait
    can end when a line comes."""
    source = sys.stdin if lines is None else lines
    arrived: queue.Queue[str | _End] = queue.Queue()

    def pump() -> None:
        try:
            for line in source:
                arrived.put(line)
        finally:
            arrived.put(END)

    threading.Thread(target=pump, name="hearth-link-input", daemon=True).start()

    def read(timeout: float | None) -> str | _End | None:
        try:
            return arrived.get(timeout=timeout)
        except queue.Empty:
            return None

    return read


@dataclass
class Linker:
    """One ``hearth link``: one sign-in, one connection, then gone."""

    settings: Settings
    plaid: PlaidSetup
    """Approved for ``link`` and ``read``, by how the process was started, and nothing more."""
    clock: Callable[[], datetime]
    read: Read
    write: Callable[[str], object]
    _signed: Signed | None = field(default=None, init=False)

    def run(self) -> None:
        """Answer the app until its one connection has ended, or it goes; whichever way it
        ends, the session it signed in with is revoked."""
        try:
            self._serve()
        finally:
            signed, self._signed = self._signed, None
            if signed is not None:
                signing.sign_out(self.settings, self.clock, signed)

    def _serve(self) -> None:
        while True:
            line = self.read(None)
            if isinstance(line, _End):
                return
            if line is None or not line.strip():
                continue
            found = read_request(line, _KINDS)
            if found is None:
                self._send(dict(BAD_REQUEST))
                continue
            identity, kind, request = found
            if self._signed is None:
                if not self._signed_out(identity, kind, request):
                    return
            elif kind == "act" and request["act"] == CONNECT and not request.get("with"):
                self._connect(identity, again=False, given=None)
                return
            elif kind == "act" and request["act"] == SIGN_IN_AGAIN:
                # Whatever it names: one act per process, so even a name that is nobody's ends
                # it, told as missing. Which act it is comes from the act alone, never from the
                # shape of what it was given.
                self._connect(identity, again=True, given=request.get("with"))
                return
            elif not self._refused(identity, kind):
                return

    def _signed_out(self, identity: int, kind: str, request: dict[str, object]) -> bool:
        """Answer a request made before anyone signed in; whether to carry on."""
        match kind, request[kind]:
            case "sign_in", {"username": str(username), "password": str(password)}:
                outcome, self._signed = signing.sign_in(
                    self.settings, self.clock, username, password
                )
                self._send({"id": identity, "outcome": outcome.value})
                # Exactly one sign-in: any outcome but signing in ends the process.
                return outcome is Outcome.SIGNED_IN
            case "sign_in", _:
                self._send(dict(BAD_REQUEST))
            case "ask", _:
                self._send({"id": identity, "answer": {"state": Outcome.SIGNED_OUT.value}})
            case "sign_out", _:
                self._send({"id": identity, "outcome": Outcome.SIGNED_OUT.value})
                return False
            case _:
                self._send({"id": identity, "outcome": Acted.SIGNED_OUT.value})
        return True

    def _refused(self, identity: int, kind: str) -> bool:
        """Answer anything but the one act, signed in; whether to carry on."""
        match kind:
            case "ask":
                self._send({"id": identity, "answer": dict(MISSING)})
            case "sign_in":
                self._send({"id": identity, "outcome": Acted.NOT_ALLOWED.value})
            case "sign_out":
                self._send({"id": identity, "outcome": Outcome.SIGNED_OUT.value})
                return False
            case _:
                self._send({"id": identity, "outcome": Acted.MISSING.value})
        return True

    def _connect(self, identity: int, *, again: bool, given: object) -> None:
        """Connect a bank, or, `again`, sign in again the one of the member's own connections
        `given`, what ``sign_in_again`` was given, names."""
        conn = db.connect(self.settings.database)
        try:
            member = self._live(conn)
            if member is None:
                self._send({"id": identity, "outcome": Acted.SIGNED_OUT.value})
                return
            view = Disclosure.load(
                conn, member, Status(books=None, failure=None, recomputing=False)
            )
            item_id: str | None = None
            if again:
                item_id = self._named(conn, view, member, given)
                if item_id is None:
                    # Before Plaid is asked anything, alike whoever's it is or whether it is.
                    self._send({"id": identity, "outcome": Acted.MISSING.value})
                    return
            connector = view.connector(
                conn,
                database=self.settings.database,
                feed_path=self.settings.feed_database,
                data_dir=self.settings.data_dir,
                setup=self.plaid,
                clock=self.clock,
                runner=_never,
            )

            def claimed(seconds: float) -> bool:
                # Another ``hearth link`` of the member's is asking Plaid for a session: wait
                # for it to seal it, then follow that one.
                return self._idle(seconds, conn, identity, lambda _chosen: False)

            try:
                start = connector.start_hosted(item_id=item_id, wait=claimed)
            except Concealed:
                self._send({"id": identity, "outcome": Acted.MISSING.value})
                return
            except Refused as refused:
                self._send(_refusal(identity, refused))
                return
            if start is None:
                return
            opened = False

            def opening() -> None:
                nonlocal opened
                if not opened:
                    opened = True
                    self._send(_opening(identity, start))

            if not start.resumed:
                opening()

            def chose(institution_id: str | None) -> bool:
                return connector.choose_stand_in(start, institution_id)

            def wait(seconds: float) -> bool:
                return self._idle(seconds, conn, identity, chose)

            try:
                followed = connector.follow_hosted(start, wait=wait, unfinished=opening)
            except Refused as refused:
                self._send(_refusal(identity, refused))
                return
            if followed.ended is not Ended.STOPPED:
                self._send(_final(identity, followed))
        finally:
            conn.close()

    def _named(
        self, conn: sqlite3.Connection, view: Disclosure, member: Member, given: object
    ) -> str | None:
        """The Item of the viewer's own connection `given` names, as ``{"bank": token}``, or
        None. Resolved only against their own connections hearth holds, removed ones never
        among them (``Disclosure.connections``), and never decoded."""
        match given:
            case {"bank": token} if isinstance(given, dict) and len(given) == 1:
                own = [
                    c.item_id
                    for c in view.connections(RegisteredConnections(self.settings.database))
                    if c.item_id is not None
                ]
                return bank_of(token, own, Viewer.of(conn, member.id))
        return None

    def _idle(
        self,
        seconds: float,
        conn: sqlite3.Connection,
        identity: int,
        chose: Callable[[str | None], bool],
    ) -> bool:
        """Wait `seconds` for Plaid's next answer, answering what the app sends meanwhile;
        whether to carry on following. The wait runs to a deadline no line moves, ended early
        only by a stand-in's choice: nothing the app sends asks Plaid more often or less often,
        or puts off noticing that the member was signed out everywhere."""
        deadline = self.clock() + timedelta(seconds=seconds)
        while True:
            left = (deadline - self.clock()).total_seconds()
            line = self.read(left) if left > 0 else None
            if isinstance(line, _End):
                _log.info("the app closed its end while Link was open: it stays sealed")
                return False
            if line is None:
                if self._live(conn) is None:
                    # Signed out everywhere meanwhile, as by a password change.
                    self._send({"id": identity, "outcome": Acted.SIGNED_OUT.value})
                    return False
                return True
            if not line.strip():
                continue
            found = read_request(line, _KINDS)
            if found is None:
                self._send(dict(BAD_REQUEST))
                continue
            number, kind, request = found
            if kind == "choose":
                chosen = request["choose"]
                if (chosen is None or isinstance(chosen, str)) and chose(chosen):
                    self._send({"id": number, "outcome": CHOSEN})
                    return True
                self._send({"id": number, "outcome": Acted.MISSING.value})
            elif kind == "act" and request["act"] in ACTS:
                self._send({"id": number, "outcome": Acted.NOT_ALLOWED.value})
            elif not self._refused(number, kind):
                return False

    def _live(self, conn: sqlite3.Connection) -> Member | None:
        if self._signed is None:
            return None
        return signing.live(conn, self._signed, self.clock())

    def _send(self, told: Answer) -> None:
        self.write(json.dumps(told, separators=(",", ":")) + "\n")


def _never(_work: Callable[[], None]) -> None:
    raise AssertionError("hearth link starts nothing in the background")


def _opening(identity: int, start: HostedStart) -> Answer:
    told: Answer = {"id": identity, "outcome": Linked.OPENING.value, "resumed": start.resumed}
    if start.stand_in:
        told["banks"] = [{"name": name, "id": bank} for name, bank in start.stand_in]
    else:
        # The one place the address, and the Link token in it, ever leaves the engine.
        told["url"] = start.url.reveal()
    return told


def _final(identity: int, followed: Followed) -> Answer:
    told: Answer = {"id": identity, "outcome": _ENDED[followed.ended].value}
    if followed.ended in {Ended.FAILED, Ended.LEFT}:
        told["code"] = followed.code
        told["request"] = followed.request_id
    return told


def _refusal(identity: int, refused: Refused) -> Answer:
    match refused.reason:
        case Refusal.NO_PLAID_ACCOUNT:
            return {"id": identity, "outcome": Linked.NO_KEYS.value}
        case Refusal.NO_SLOT:
            return {"id": identity, "outcome": Linked.NO_SLOT.value}
        case Refusal.BUSY:
            return {"id": identity, "outcome": Linked.BUSY.value}
        case Refusal.NOT_NEEDED:
            return {"id": identity, "outcome": Linked.NOT_NEEDED.value}
        case Refusal.CLAIM_LOCK:
            # A code of hearth's own, as Plaid was never asked.
            return {
                "id": identity,
                "outcome": Linked.FAILED.value,
                "code": CLAIM_LOCK_CODE,
                "request": None,
            }
        case _:
            _log.warning("hearth link was refused: %s", runlog.code(refused.reason.name))
            return {
                "id": identity,
                "outcome": Linked.FAILED.value,
                "code": runlog.code(refused.plaid_code),
                "request": runlog.identifier(refused.plaid_request),
            }
