"""An architecture fitness check: the shape that keeps the boundary in one place.

This is erosion prevention, not proof. The behavioural crawl in ``tests/test_privacy_boundary.py``
is what enforces the privacy boundary: it attacks every route and checks every response. This
file answers a different question: whether someone has added a second place that decides, or
a page that reads the books directly, which the crawl only catches if its fixtures happen to
exercise the new path. That is how boundaries like this one actually erode.

The rules, for the package as it is now:

- ``hearth.access`` is imported by exactly one module, ``hearth.disclosure.gate``, and every
  call into it is made there.
- Only modules of the ``hearth.disclosure`` package turn the ledger into figures.
- Pages (``hearth.web``, and the native app's doorway ``hearth.native``) import no ledger
  reader and touch none of the books' raw data.
- Only ``hearth.disclosure`` builds a member's ``Connector``, the one way a page reaches
  connections, so every connection a page shows went past the gate.
- Only ``hearth.native.bridge`` builds the native app's ``Doorway``, so the app is answered
  only as the member signed in to the bridge.

What it cannot catch, so nobody mistakes it for proof: an alias or re-export of an ``access``
function, a ``getattr`` or ``importlib`` call, or any other dynamic import. It reads import
statements and attribute names, which are a proxy for the structure, not the behaviour.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

import hearth

PACKAGE = Path(hearth.__file__).parent
GATE = "hearth.disclosure.gate"
PAGES = ("hearth.web", "hearth.native")
"""Everything that shows household data to someone."""

LEDGER_READERS = (
    "hearth.figures",
    "hearth.reports",
    "hearth.accounts",
    "hearth.valuation.networth",
    "hearth.valuation.holdings",
    "hearth.review.pile",
    "hearth.plaid.feed",
    "hearth.plaid.registry",
    "hearth.plaid.pairing",
    "hearth.plaid.booking",
    "hearth.plaid.opening",
    "hearth.comparison",
    "hearth.ledger_import",
    "hearth.matching",
)
"""Modules that read household data. Pages get it only through hearth.disclosure."""

RAW_BOOKS = (
    "entries",
    "positions",
    "month_ends",
    "pile",
    "coverage",
    "account_ends",
    "account_reaches",
    "synced",
)
"""The books' raw contents. A page that names one of these is reading past disclosure."""


def modules() -> Iterator[tuple[str, ast.Module]]:
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(PACKAGE.parent).with_suffix("")
        name = ".".join(relative.parts).removesuffix(".__init__")
        yield name, ast.parse(path.read_text(), filename=str(path))


def imported_by(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{alias.name}" for alias in node.names}
    return found


def _imports(module: str, target: str) -> bool:
    return module == target or module.startswith(f"{target}.")


def importers_of(target: str) -> set[str]:
    return {
        name
        for name, tree in modules()
        if name != target and any(_imports(m, target) for m in imported_by(tree))
    }


def test_only_the_gate_consults_the_access_policy() -> None:
    assert importers_of("hearth.access") == {GATE}


def test_every_call_into_the_access_policy_is_made_by_the_gate() -> None:
    callers = {
        name
        for name, tree in modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "access"
    }
    assert callers == {GATE}


def test_only_disclosure_turns_the_ledger_into_figures() -> None:
    outside = {
        name for name in importers_of("hearth.figures") if not _imports(name, "hearth.disclosure")
    }
    assert outside == set()


def _is_page(name: str) -> bool:
    """Whether a module shows household data to someone: a web page, or the native app's
    doorway (``hearth.native``), which is held to everything a page is."""
    return any(_imports(name, package) for package in PAGES)


@pytest.mark.parametrize("reader", LEDGER_READERS)
def test_pages_import_no_ledger_reader(reader: str) -> None:
    pages = {name for name in importers_of(reader) if _is_page(name)}
    assert pages == set()


def test_pages_touch_none_of_the_books_raw_data() -> None:
    reaching = sorted(
        (name, node.attr)
        for name, tree in modules()
        if _is_page(name)
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr in RAW_BOOKS
    )
    assert reaching == []


def builders_of(cls: str) -> set[str]:
    """The modules that call `cls` by name, as a constructor is called."""
    return {
        name
        for name, tree in modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == cls)
            or (isinstance(node.func, ast.Attribute) and node.func.attr == cls)
        )
    }


def test_only_disclosure_builds_a_members_connector() -> None:
    assert builders_of("Connector") == {"hearth.disclosure"}


def test_every_member_is_made_by_one_function() -> None:
    """``hearth add-member``, the pages' ``/admin/members``, the app's founding and its
    ``add_member`` all make a member through ``auth.create_member``, which alone writes one
    (``members.insert``) and records it in the audit log in the same transaction: a second
    way in could make a member nothing audits, or a founder of a household that has one."""
    writers = {
        name
        for name, tree in modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr == "insert"
        and isinstance(node.value, ast.Name)
        and node.value.id == "members"
    }
    assert writers == {"hearth.auth"}


def test_only_the_bridge_opens_the_native_doorway() -> None:
    """The doorway answers as whichever member it is handed. Only the bridge, which hands it
    the member signed in to a live session, may hand it one: a second place that built a
    doorway could answer the app as someone nobody signed in as."""
    assert builders_of("Doorway") == {"hearth.native.bridge"}
    assert importers_of("hearth.native.doorway") == {"hearth.native.bridge"}


LINKING = ("start_link", "start_hosted", "follow_hosted", "finish_link")
"""The calls that open Plaid Link or take in what it made, each of which may spend one of the
household's connections."""


def test_only_the_two_ways_in_link_a_bank() -> None:
    """A bank is linked only from the web's ``/connect`` pages or the app's ``hearth link``
    (``docs/native.md``, "Connecting a bank from the app"), each approved for that by how its
    process started. The demo's seeding links its invented banks through the stand-in alone,
    and the connector's own `follow_hosted` finishes through `finish_link`."""
    callers = {
        name
        for name, tree in modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr in LINKING
    }
    assert callers == {
        "hearth.native.linking",
        "hearth.web.routes.connect",
        "hearth.plaid.connector",
        "hearth.demo",
    }
    assert {
        name
        for name, tree in modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr in {"start_hosted", "follow_hosted"}
    } == {"hearth.native.linking"}
    assert importers_of("hearth.native.linking") == {"hearth.cli"}


def test_what_a_figure_leads_to_is_made_of_what_its_answer_says() -> None:
    """A lead is built from the answer's own days, categories and accounts' ids, never from
    the books: `hearth.native.leads` imports nothing of hearth but the doorway's own common
    shapes, so it cannot reach past what disclosure told the answer it is written into."""
    (tree,) = [tree for name, tree in modules() if name == "hearth.native.leads"]
    found = {m for m in imported_by(tree) if _imports(m, "hearth")}
    assert found <= {"hearth.native.common", "hearth.native.common.Answer"} | {
        "hearth.native.common.day"
    }, found


def test_a_view_is_narrowed_in_one_place() -> None:
    """Whose money a screen shows is one definition (`Disclosure.narrowed` over
    `hearth.disclosure.whose`), taken by every narrowing screen through the doorway's one
    reader, `hearth.native.narrowing`: no screen asks for the choices or narrows a view itself,
    and no page or disclosure module but disclosure's own view cuts a household's parts, so
    two screens can never mean different things by the same choice."""
    callers = {
        name: {_called(node) for node in ast.walk(tree) if isinstance(node, ast.Call)}
        for name, tree in modules()
    }
    assert {n for n, called in callers.items() if "narrowed" in called} == {
        "hearth.native.narrowing"
    }
    assert {n for n, called in callers.items() if "choices" in called} <= {
        "hearth.disclosure",
        "hearth.native.narrowing",
    }
    cutting = {
        name
        for name, tree in modules()
        if any(_imports(name, p) for p in (*PAGES, "hearth.disclosure"))
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _called(node) == "replace"
        and any(k.arg == "parts" for k in node.keywords)
    }
    assert cutting == {"hearth.disclosure"}
    assert importers_of("hearth.disclosure.whose") <= {
        "hearth.disclosure",
        "hearth.native.narrowing",
        "hearth.native.review",
    }
    assert importers_of("hearth.native.narrowing") == {"hearth.native.doorway"}


def test_only_the_review_desk_reads_a_leave() -> None:
    """A leave decides nothing, and its note is the row's reviewers' alone: only the desk,
    which tells it to its author and those it is for, asks the rulings for the leaves; no
    recompute, proposal, export or page does."""
    callers = {
        name
        for name, tree in modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr == "leaves"
    }
    assert callers == {"hearth.review.desk"}
    # Nor does any page ask the desk of one: a leave is told on the app's desk alone, so no
    # page differs for one, whatever anyone shares (`test_review_flow.py` compares pages).
    asks = {"lefts", "left", "may_leave", "leave", "undo_leave", "sitting", "sitting_starts"}
    paging = sorted(
        (name, node.func.attr)
        for name, tree in modules()
        if _imports(name, "hearth.web")
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in asks
    )
    assert paging == []
    # The doorway takes from it only how long a note may be.
    assert importers_of("hearth.review.leaves") == {
        "hearth.review.rulings",
        "hearth.review.desk",
        "hearth.native.review",
    }


TELLERS = frozenset({"told", "resolve", "matches", "_shown", "_told_version"})
"""Every call a number of a household-wide sequence is told or read back through
(``hearth.told``), directly or by the doorway's two helpers over it."""

SEQUENCED = frozenset({"ruling_id", "leave_id"})
"""Attributes that hold such a number outright."""


def _called(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else None


def test_only_hearth_told_reads_the_households_key() -> None:
    """The migration makes it; `hearth.told` alone reads it, and nothing else names it."""
    naming = {
        ".".join(path.relative_to(PACKAGE.parent).with_suffix("").parts)
        for path in PACKAGE.rglob("*.py")
        if "household_key" in path.read_text()
    }
    assert naming == {"hearth.told", "hearth.db"}


def test_a_page_tells_a_sequences_number_only_through_hearth_told() -> None:
    """In a page, a ruling's or leave's number held outright, or a row's or entry's version,
    is only ever the argument of a call that tells it or reads a token back against it: never
    written into an answer, a form or a link as it is. The crawls prove the behaviour
    (``tests/native/test_doorway.py``, `told_bare`); this keeps a second way from appearing."""
    loose: list[str] = []
    for name, tree in modules():
        if not _is_page(name):
            continue
        inside: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _called(node) in TELLERS:
                inside |= {id(n) for arg in [*node.args, *node.keywords] for n in ast.walk(arg)}
        for node in ast.walk(tree):
            numbered = (isinstance(node, ast.Attribute) and node.attr in SEQUENCED) or (
                isinstance(node, ast.Call) and _called(node) == "version"
            )
            if numbered and id(node) not in inside:
                loose.append(f"{name}:{getattr(node, 'lineno', 0)}")
    assert loose == []


def test_the_doorway_tells_a_decision_as_a_token() -> None:
    from typing import get_type_hints

    from hearth.native.common import Decided

    hints = get_type_hints(Decided)
    assert hints["ruling"] == hints["leave"] == str | None


def _told_tree() -> ast.Module:
    return ast.parse((PACKAGE / "told.py").read_text())


def test_hearth_told_compares_tokens_only_in_constant_time() -> None:
    """No `==` or `!=` anywhere in `hearth.told`, so a token is only ever compared by
    `hmac.compare_digest`, whose time says nothing of how much of it matched."""
    tree = _told_tree()
    equal = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        and any(isinstance(op, (ast.Eq, ast.NotEq)) for op in node.ops)
    ]
    assert equal == []
    digests = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "compare_digest"
    ]
    assert digests, "nothing compares a token"


def test_resolving_a_token_compares_every_candidate() -> None:
    """`resolve` never leaves its loop early, so how long it takes says nothing of which of the
    viewer's own numbers a token named, or whether it named one."""
    (resolve,) = [
        node
        for node in ast.walk(_told_tree())
        if isinstance(node, ast.FunctionDef) and node.name == "resolve"
    ]
    loops = [node for node in ast.walk(resolve) if isinstance(node, (ast.For, ast.While))]
    assert len(loops) == 1
    leaving = [
        node.lineno
        for node in ast.walk(loops[0])
        if isinstance(node, (ast.Break, ast.Return, ast.Raise, ast.Continue))
    ]
    assert leaving == []


def test_only_the_catalogue_writes_how_categories_read_and_only_disclosure_reads_it() -> None:
    """`category_acts` is named by the migration that makes it and by ``hearth.catalogue``,
    its one writer and reader, alone; and only ``hearth.disclosure`` imports the catalogue,
    so the doorway and the pages reach it through what a viewer is told, never around it."""
    naming = {
        ".".join(path.relative_to(PACKAGE.parent).with_suffix("").parts)
        for path in PACKAGE.rglob("*.py")
        if "category_acts" in path.read_text()
    }
    assert naming == {"hearth.catalogue", "hearth.db"}
    readers = importers_of("hearth.catalogue")
    assert readers, readers
    # The recompute reads the acts that change the books (kinds and forgotten rules), and the
    # command line sets a kind, through the catalogue too; no page and no doorway does.
    books = {"hearth.books", "hearth.categories"}
    assert all(
        r == "hearth.disclosure" or r.startswith("hearth.disclosure.") or r in books
        for r in readers
    ), readers
    assert builders_of("CatalogueStore") <= {
        "hearth.disclosure",
        "hearth.categories",
        "hearth.books",
    }
