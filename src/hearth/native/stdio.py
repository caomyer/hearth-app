"""The bridge's wire: one JSON object a line, in and out.

Each request carries a number and exactly one of five things:

- ``{"id": 1, "sign_in": {"username": "...", "password": "..."}}``, told
  ``{"id": 1, "outcome": "signed_in"}``, or ``rejected``, ``throttled`` or
  ``must_change_password`` (``hearth.native.bridge.Outcome``).
- ``{"id": 2, "sign_out": true}``, told ``{"id": 2, "outcome": "signed_out"}``.
- ``{"id": 3, "ask": "<screen>"}``, told ``{"id": 3, "answer": {...}}``, the doorway's answer
  (``hearth.native.doorway``), or ``{"state": "signed_out"}`` while nobody is signed in. An ask
  may also carry ``"with": {...}``, what narrows it, which the doorway reads. A ``with`` that
  is not an object, or one beside anything but an ask or an act, makes the line not a
  request.
- ``{"id": 4, "act": "sync"}``, told ``{"id": 4, "outcome": "started"}``, or ``running``,
  ``not_allowed``, ``missing`` or ``signed_out`` (``hearth.native.bridge.Acted``): asking
  hearth to do something rather than to show something. An act may carry ``"with": {...}``
  too, what it is done to, as a review decision does; a decision's reply also says which
  ruling an Undo would take back, and how many rows it decided and left waiting
  (``hearth.native.common.Decided``).
- ``{"id": 5, "found": {"name": "...", "username": "...", "password": "..."}}``, told
  ``{"id": 5, "outcome": "signed_in"}``, or ``refused`` with why
  (``hearth.native.common.Settled``): founding the household, which only a bridge started
  ``--found`` where no household is does (``hearth.native.founding``); any other bridge tells
  it ``refused``, as a household is there, and writes nothing. It holds exactly those three,
  all text.

A line that is not such a request is answered ``{"id": null, "error": "bad request"}`` and the
bridge carries on: one malformed line must not take the engine down with the books in it. A
refusal never repeats the line, which may hold a password. An object that names a key twice is
not a request either, rather than one whose last word wins unseen.

A request that stops on an error hearth did not expect is answered as failed, an ask
``{"state": "failed", ...}`` and anything else ``"outcome": "failed"``, saying nothing of the
error, which is noted in ``hearth.log`` by its kind alone (``hearth.runlog``); and the bridge
carries on.

Nothing else may be written to the stream the replies go to, so everything hearth prints for a
person goes to standard error while a bridge runs.
"""

import json
import logging
from collections.abc import Callable, Iterable
from typing import Protocol

from hearth import db, runlog
from hearth.db import storable
from hearth.native.common import Acted, Answer, Done, Given, Settled
from hearth.native.signing import Outcome

_log = logging.getLogger(__name__)

BAD_REQUEST = {"id": None, "error": "bad request"}

_KINDS = ("ask", "act", "sign_in", "sign_out", "found")

_FOUND = frozenset({"name", "username", "password"})
"""What a `found` holds, and nothing else."""


class Front(Protocol):
    """What answers the wire: a bridge over a household (`Bridge`), or one that may found a
    household where none is yet (``hearth.native.founding.Founder``)."""

    def answer(self, ask: str, given: Given | None = None) -> Answer: ...

    def act(self, action: str, given: Given | None = None) -> Done: ...

    def sign_in(self, username: str, password: str) -> Outcome: ...

    def sign_out(self) -> Outcome: ...

    def found(self, name: str, username: str, password: str) -> Settled: ...


FAILED_ANSWER = {
    "state": "failed",
    "summary": "Hearth stopped on an error of its own. Quit Hearth and open it again.",
}
"""What an ask that stopped on an unexpected error is answered: nothing of the error."""


class _RepeatedKeyError(ValueError):
    """An object named a key twice."""


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise _RepeatedKeyError
    return found


def _storable(value: object) -> bool:
    """Whether every text in `value`, keys included, is text UTF-8 can hold: a lone
    surrogate, which JSON can spell, is no text hearth keeps or writes, so a line holding one
    anywhere is not a request."""
    if isinstance(value, str):
        return storable(value)
    if isinstance(value, dict):
        return all(_storable(k) and _storable(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_storable(v) for v in value)
    return True


def serve(bridge: Front, lines: Iterable[str], write: Callable[[str], object]) -> None:
    """Answer each line of `lines` with one line to `write`, until `lines` ends."""
    for line in lines:
        if not line.strip():
            continue
        write(json.dumps(reply(bridge, line), separators=(",", ":")) + "\n")


NEWER = "newer"
"""The state and the outcome every request is told while the household is one a newer hearth
wrote (``db.Newer``)."""

NOT_HOUSEHOLD = "not_household"
"""The state and the outcome every request is told while the data folder's database is no
database at all (``db.NotHousehold``)."""

NO_KEY = "no_key"
"""The state and the outcome every request is told while the household's key is missing
(``db.KeyMissing``)."""

REFUSED = (NEWER, NOT_HOUSEHOLD, NO_KEY)
"""Every state a bridge over a household this hearth refuses to open is told, which is also
the outcome of anything it is asked to do or to sign in."""


def serve_refused(
    lines: Iterable[str], write: Callable[[str], object], state: str, said: str
) -> None:
    """Answer each line as a bridge over a household this hearth refuses to open: every ask
    with `state` and what to do, `said`, in the app's words, and every act, sign-in and
    sign-out with the outcome `state`; nothing is opened, read beyond its header, or written."""
    for line in lines:
        if not line.strip():
            continue
        found = read_request(line)
        if found is None:
            told: dict[str, object] = dict(BAD_REQUEST)
        elif found[1] == "ask":
            told = {"id": found[0], "answer": {"state": state, "summary": said}}
        else:
            told = {"id": found[0], "outcome": state, "summary": said}
        write(json.dumps(told, separators=(",", ":")) + "\n")


def read_request(
    line: str, kinds: tuple[str, ...] = _KINDS
) -> tuple[int, str, dict[str, object]] | None:
    """The line's number, its one kind of `kinds` and the request, or None for a line that is
    no request."""
    try:
        request = json.loads(line, object_pairs_hook=_unique)
    except ValueError:
        # Not JSON (`JSONDecodeError` is a `ValueError`), or a key named twice.
        return None
    if not isinstance(request, dict) or not _storable(request):
        return None
    identity = request.get("id")
    # bool is an int in Python, and no request is numbered true.
    if not isinstance(identity, int) or isinstance(identity, bool):
        return None
    named = [kind for kind in kinds if kind in request]
    if len(named) != 1 or ("with" in request and named[0] not in {"ask", "act"}):
        return None
    return identity, named[0], request


def reply(bridge: Front, line: str) -> dict[str, object]:
    found = read_request(line)
    if found is None:
        return dict(BAD_REQUEST)
    identity, kind, request = found
    kinds = [kind]
    try:
        return _answered(bridge, identity, kinds[0], request)
    except db.KeyMissing:
        # Gone while the bridge ran: said in words, as when it is gone at start-up.
        if kinds[0] == "ask":
            return {"id": identity, "answer": {"state": NO_KEY, "summary": db.NO_KEY_SAID}}
        return {"id": identity, "outcome": NO_KEY, "summary": db.NO_KEY_SAID}
    except Exception as error:
        # Never the error's words, which may hold a figure or a name: its kind alone, as the
        # log takes an identifier, and what was asked, by its name if it is one.
        asked = request[kinds[0]] if kinds[0] in ("ask", "act") else kinds[0]
        # Not `exception`: a traceback would carry values.
        _log.error(
            "a request stopped on an unexpected error: %s, %s",
            runlog.identifier(type(error).__name__) or "unknown",
            runlog.identifier(asked) or "unnamed",
        )
        if kinds[0] == "ask":
            return {"id": identity, "answer": dict(FAILED_ANSWER)}
        return {"id": identity, "outcome": Acted.FAILED.value}


def _answered(
    bridge: Front, identity: int, kind: str, request: dict[str, object]
) -> dict[str, object]:
    match kind, request[kind], request.get("with", {}):
        case "ask", str(ask), dict(given):
            return {"id": identity, "answer": bridge.answer(ask, given)}
        case "act", str(action), dict(given):
            done = bridge.act(action, given)
            if isinstance(done, Acted):
                return {"id": identity, "outcome": done.value}
            return {"id": identity, **done.wire()}
        case "sign_in", {"username": str(username), "password": str(password)}, _:
            return {"id": identity, "outcome": bridge.sign_in(username, password).value}
        case "sign_out", True, _:
            return {"id": identity, "outcome": bridge.sign_out().value}
        case "found", dict(found), _ if found.keys() == _FOUND:
            match found:
                case {"name": str(name), "username": str(username), "password": str(password)}:
                    return {"id": identity, **bridge.found(name, username, password).wire()}
    return dict(BAD_REQUEST)
