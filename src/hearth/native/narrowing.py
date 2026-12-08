"""Whose money an ask is answered for: the token the app sends, read back to a choice.

The choices, and what each narrows a view to, are ``hearth.disclosure``'s
(`Disclosure.choices`, `Disclosure.narrowed`); this only tells each as a token of the viewer's
own (``hearth.told``) and resolves what the app sends back against the choices offered now,
never decoding it. A token that names none of them, forged, another member's or one for a part
no longer offered, is not there (``docs/native.md``, "Whose money").
"""

from hearth.disclosure import Concealed, Disclosure
from hearth.disclosure.whose import Choice
from hearth.native.common import Answer, Given, Malformed
from hearth.told import Viewer, is_token, resolve_name, told_name

KEY = "whose"
"""What an ask names the choice by, beside what else narrows it."""

KIND = "whose"
"""The kind of name a choice's token is told as (`told.told_name`)."""


def read(given: Given) -> tuple[Given, str | None]:
    """What an ask that takes `whose` was given beside it, and the token, if one was sent."""
    if KEY not in given:
        return given, None
    token = given[KEY]
    if not is_token(token):
        raise Malformed
    assert isinstance(token, str)  # noqa: S101 - `is_token` says it is text
    return {k: v for k, v in given.items() if k != KEY}, token


def narrow(view: Disclosure, token: str | None, teller: Viewer) -> tuple[Disclosure, Answer]:
    """`view` narrowed to the choice `token` names, everything for none, and what the answer
    says of it: the token it was asked under and every choice offered, in order. A token that
    names no choice offered now is concealed, as a screen that is not there is."""
    offered = view.choices()
    if token is None:
        chosen = offered[0]
    else:
        key = resolve_name(token, KIND, [c.key for c in offered], teller)
        if key is None:
            raise Concealed
        chosen = next(c for c in offered if c.key == key)
    told: Answer = {
        "chosen": _token(chosen, teller),
        "choices": [
            {"key": _token(c, teller), "label": c.label, "kind": c.kind.value} for c in offered
        ],
    }
    return view.narrowed(chosen), told


def _token(choice: Choice, teller: Viewer) -> str:
    return told_name(KIND, choice.key, teller)
