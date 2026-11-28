"""The books file's printer: every entry beancount reads back is the entry it was written from,
whatever its strings hold (``hearth.printed``)."""

import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from beancount.core import account
from beancount.core.amount import Amount
from beancount.core.data import (
    EMPTY_SET,
    Balance,
    Close,
    Commodity,
    Custom,
    Directive,
    Document,
    Event,
    Note,
    Open,
    Pad,
    Posting,
    Price,
    Query,
    Transaction,
)
from beancount.parser import parser
from hypothesis import given, settings
from hypothesis import strategies as st

from hearth import printed
from tests.books_file import same_entries

DAY = datetime.date(2026, 3, 4)

TEXT = st.text(st.characters(codec="utf-8"), max_size=40)
"""Any text a ledger's file can hold: every character UTF-8 writes, control characters,
quotes, backslashes, newlines and tabs among them."""

AWKWARD = [
    "",
    'a "quoted" note',
    '"',
    "\\",
    "ends in a backslash\\",
    'a backslash before a quote \\"',
    "two\nlines",
    "a\ttab",
    "a\rreturn",
    "\x00nul",
    "Ünïcödé, 寿司 and an emoji 🥐",
    "\\n is not a newline",
    "line\n" * 80,
    "; not a comment",
    "#not-a-tag ^not-a-link",
]
"""Strings a person or a bank has put in a ledger, each once."""


def meta(**values: object) -> dict[str, object]:
    return {"filename": "<test>", "lineno": 0, **values}


def read_back(text: str, tmp_path: Path) -> list[Directive]:
    """`text` as beancount parses it from a file, as the books file is read, refusing any
    error."""
    path = tmp_path / "printed.beancount"
    path.write_text(text, encoding="utf-8")
    entries, errors, _ = parser.parse_file(str(path))
    assert [error.message for error in errors] == []
    return list(entries)


def every_kind(text: str, other: str) -> list[Directive]:
    """One directive of every kind beancount has, every string in it `text` or `other`."""
    cash = "Assets:Zq:Cash"
    usd = Amount(Decimal("12.50"), "USD")
    return [
        Open(meta(name=text), DAY, cash, ["USD"], None),
        Commodity(meta(name=text, kept=other), DAY, "ZQX"),
        Transaction(
            meta(note=text, **{"was-payee": other}),
            DAY,
            "*",
            text,
            other,
            frozenset({"tag-one"}),
            frozenset({"link-1"}),
            [
                Posting(cash, usd, None, None, None, meta(source=text)),
                Posting("Expenses:Zq:Food", -usd, None, None, "!", None),
            ],
        ),
        Transaction(meta(), DAY, "!", None, text, EMPTY_SET, EMPTY_SET, []),
        Note(meta(), DAY, cash, text, frozenset({"tag-one"}), frozenset({"link-1"})),
        Document(meta(), DAY, cash, "/" + text, frozenset({"tag-one"}), EMPTY_SET),
        Event(meta(), DAY, text, other),
        Query(meta(), DAY, text, other),
        Custom(
            meta(),
            DAY,
            text,
            [
                (other, str),
                (cash, account.TYPE),
                (Decimal("3.25"), Decimal),
                (DAY, datetime.date),
                (True, bool),
                (usd, Amount),
            ],
        ),
        Price(meta(source=text), DAY, "ZQX", usd),
        Balance(meta(note=text), DAY, cash, usd, None, None),
        Pad(meta(note=text), DAY, cash, "Equity:Zq:Opening"),
        Close(meta(note=text), DAY, cash),
    ]


def held_back(entries: list[Directive], tmp_path: Path) -> list[Directive]:
    return read_back("\n".join(printed.entry(e) for e in entries), tmp_path)


@pytest.mark.parametrize("text", AWKWARD)
def test_every_kind_of_entry_reads_back_as_it_was_written(text: str, tmp_path: Path) -> None:
    written = every_kind(text, text[::-1])

    found = held_back(written, tmp_path)

    assert same_entries(found, written)


@settings(max_examples=400, deadline=None)
@given(text=TEXT, other=TEXT)
def test_any_text_reads_back_as_it_was_written(
    text: str, other: str, tmp_path_factory: pytest.TempPathFactory
) -> None:
    written = every_kind(text, other)

    found = held_back(written, tmp_path_factory.mktemp("printed"))

    assert same_entries(found, written)


def test_a_payee_that_is_empty_stays_empty_and_one_not_there_stays_not_there(
    tmp_path: Path,
) -> None:
    """Beancount's own printer drops an empty payee, which then reads back as none."""
    empty = Transaction(meta(), DAY, "*", "", "Bread", EMPTY_SET, EMPTY_SET, [])
    none = empty._replace(payee=None)

    found = held_back([empty, none], tmp_path)

    assert [e.payee for e in found if isinstance(e, Transaction)] == ["", None]


def test_a_string_is_written_by_one_rule() -> None:
    assert printed.literal('a "b" \\ c\nd\te\rf') == '"a \\"b\\" \\\\ c\\nd\\te\\rf"'
