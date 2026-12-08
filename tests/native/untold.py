"""Answers of two households compared without the tokens each tells by a key of its own."""

from typing import Any


def untold(answer: Any) -> Any:
    """`answer` with whose money it shows told by what the app shows of it, not by token: the
    choices by label and kind, the one chosen by its label, and a lead's `whose` as a token.
    Two households however alike tell their choices by keys each makes its own
    (``hearth.told``), so a comparison of their answers reads them as the app draws them."""
    if isinstance(answer, list):
        return [untold(item) for item in answer]
    if not isinstance(answer, dict):
        return answer
    found: dict[str, Any] = {}
    for k, v in answer.items():
        if k == "whose" and isinstance(v, dict):
            labels = {c["key"]: c["label"] for c in v["choices"]}
            found[k] = {
                "chosen": labels.get(v["chosen"], "?"),
                "choices": [(c["label"], c["kind"]) for c in v["choices"]],
            }
        elif k == "whose" and isinstance(v, str):
            found[k] = "token"
        else:
            found[k] = untold(v)
    return found
