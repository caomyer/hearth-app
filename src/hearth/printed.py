"""Entries as beancount text that beancount reads back exactly, for the books file.

Beancount's own printer (``beancount.parser.printer``) is trusted for what it writes of
numbers, amounts, costs, prices, accounts, flags, tags and links, but not for text. It writes
a note's comment, a document's filename, an event's type and description, a query's name and
text and a custom directive's strings between quotes as they are, so a quote inside one ends
the string and the rest is an invalid token; and where it does escape, a payee, a narration or
a metadata value, it leaves a newline, a tab or a carriage return raw, and drops a payee that
is the empty string. A ledger may hold any of these, and the books file must read back as the
books it was written from (``ownbooks.render``).

So every string is written here, by one rule (`literal`), the one beancount's lexer reads
back: a backslash, a quote, a newline, a tab and a carriage return each as its escape, and
every other character as itself.
"""

import datetime
import enum
import io
from decimal import Decimal

from beancount.core import account, amount
from beancount.core.data import (
    EMPTY_SET,
    Custom,
    Directive,
    Document,
    Event,
    Note,
    Query,
    Transaction,
)
from beancount.parser import printer

ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}
"""What each character beancount's lexer reads an escape for is written as."""


def literal(text: str) -> str:
    """`text` as a beancount string, quotes and all, which reads back as exactly `text`."""
    return '"' + "".join(ESCAPES.get(character, character) for character in text) + '"'


def entry(directive: Directive) -> str:
    """`directive` as beancount text, as `printer.format_entry` writes it but for its strings,
    each written by `literal`."""
    written: str = _PRINTER(directive)
    return written


class _Printer(printer.EntryPrinter):
    """Beancount's printer, every string of it written by `literal`."""

    def write_metadata(
        self, meta: dict[str, object] | None, oss: io.StringIO, prefix: str | None = None
    ) -> None:
        if meta is None:
            return
        indent = self.prefix if prefix is None else prefix
        for key, value in meta.items():
            if key in self.META_IGNORE or key.startswith("__"):
                continue
            if isinstance(value, str):
                written = literal(value)
            elif isinstance(value, bool):
                written = "TRUE" if value else "FALSE"
            elif isinstance(value, Decimal | int | datetime.date | amount.Amount | enum.Enum):
                written = str(value)
            elif value is None:
                written = ""
            else:
                raise ValueError(f"metadata {key!r} holds a {type(value).__name__}")
            oss.write(f"{indent}{key}: {written}\n")

    def Transaction(self, entry: Transaction, oss: io.StringIO) -> None:  # noqa: N802
        # Beancount's own writes the postings, aligned as it aligns them, after a first line
        # that holds no string at all; that line is written here instead.
        plain = io.StringIO()
        super().Transaction(  # type: ignore[no-untyped-call]
            entry._replace(payee=None, narration="", tags=EMPTY_SET, links=EMPTY_SET), plain
        )
        _, _, rest = plain.getvalue().partition("\n")
        strings = [literal(entry.payee)] if entry.payee is not None else []
        strings.append(literal(entry.narration or ""))
        strings += [f"#{tag}" for tag in sorted(entry.tags or ())]
        strings += [f"^{link}" for link in sorted(entry.links or ())]
        oss.write(f"{entry.date} {printer.render_flag(entry.flag)} {' '.join(strings)}\n")
        oss.write(rest)

    def Note(self, entry: Note, oss: io.StringIO) -> None:  # noqa: N802
        oss.write(f"{entry.date} note {entry.account} {literal(entry.comment)}")
        _tags_and_links(entry.tags, entry.links, oss)
        self.write_metadata(entry.meta, oss)

    def Document(self, entry: Document, oss: io.StringIO) -> None:  # noqa: N802
        oss.write(f"{entry.date} document {entry.account} {literal(entry.filename)}")
        _tags_and_links(entry.tags, entry.links, oss)
        self.write_metadata(entry.meta, oss)

    def Event(self, entry: Event, oss: io.StringIO) -> None:  # noqa: N802
        oss.write(f"{entry.date} event {literal(entry.type)} {literal(entry.description)}\n")
        self.write_metadata(entry.meta, oss)

    def Query(self, entry: Query, oss: io.StringIO) -> None:  # noqa: N802
        oss.write(f"{entry.date} query {literal(entry.name)} {literal(entry.query_string)}\n")
        self.write_metadata(entry.meta, oss)

    def Custom(self, entry: Custom, oss: io.StringIO) -> None:  # noqa: N802
        values = []
        for value, kind in entry.values:
            if kind is account.TYPE:
                values.append(str(value))
            elif isinstance(value, str):
                values.append(literal(value))
            elif isinstance(value, bool):
                values.append("TRUE" if value else "FALSE")
            elif isinstance(value, datetime.date):
                values.append(value.isoformat())
            elif isinstance(value, amount.Amount):
                values.append(value.to_string())
            else:
                values.append(str(value))
        oss.write(f"{entry.date} custom {literal(entry.type)} {' '.join(values)}\n")
        self.write_metadata(entry.meta, oss)


def _tags_and_links(
    tags: frozenset[str] | None, links: frozenset[str] | None, oss: io.StringIO
) -> None:
    for tag in sorted(tags or ()):
        oss.write(f" #{tag}")
    for link in sorted(links or ()):
        oss.write(f" ^{link}")
    oss.write("\n")


_PRINTER = _Printer()  # type: ignore[no-untyped-call]
