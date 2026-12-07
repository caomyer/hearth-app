"""How a ledger account's name reads to someone who has never seen a ledger."""

import re

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def readable(component: str) -> str:
    """One part of a ledger account's name as words: "GasAndElectricity" reads as "Gas and
    electricity", "Groceries" as itself, and an abbreviation such as "ATM" keeps its capitals.

    Hearth files a category Plaid names under a name joined up the way beancount requires, so
    without this a member would read the joined-up word.
    """
    words = _WORDS.findall(component)
    if not words or "".join(words) != component.replace("-", ""):
        return component
    first, *rest = words
    return " ".join([first, *(w if w.isupper() and len(w) > 1 else w.lower() for w in rest)])


def category_label(name: str) -> str:
    """A category as the app names it, by its ledger name.

    Spending reads as its most specific part, in words ("Expenses:Food:Dining" reads
    "Dining"). Income reads as all of its parts, as its most specific part is often whose it
    is ("Income:Salary:Avery" reads "Salary: Avery")."""
    root, _, rest = name.partition(":")
    if root == "Income" and rest:
        return ": ".join(readable(part) for part in rest.split(":"))
    return readable(name.rsplit(":", 1)[-1])


def household_name(account: str) -> str:
    """The name the household sees one of the ledger's accounts by, once it is owned: its name
    in the ledger without its kind, each part a word, so `Assets:Harbor:Joint-Checking` is
    `Harbor Joint Checking`. The command line takes the name a person gives."""
    parts = account.split(":")[1:] or [account]
    return " ".join(part.replace("-", " ").replace("_", " ") for part in parts)
