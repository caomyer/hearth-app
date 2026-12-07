"""Changing how the household's categories read (``docs/categories.md``, "Labels, groups, order
and hiding"): display alone, in the append-only `category_acts`, written by
``hearth.catalogue`` and nothing else.

The household is the spending screen's (``tests/native/test_spending.py``): Avery's books, and
Blake's falconry, from a wallet of Blake's own, which Avery is never told of.
"""

import json
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from hearth import books
from hearth.native.common import Acted
from hearth.native.doorway import Doorway
from hearth.sharing import DEFAULT_SHARED, Facet
from tests.conftest import FakeClock
from tests.firstday import FirstDay
from tests.household import noon
from tests.native.test_spending import HEAD, household, kept_as
from tests.native.test_spending import TODAY as TODAY_SPENT
from tests.native.untold import untold

GROCERIES = "Expenses:Zq:Food:Groceries"
DINING = "Expenses:Zq:Food:Dining"
HOME = "Expenses:Zq:Home"
TAXES = "Expenses:Zq:Taxes"
SALARY = "Income:Zq:Salary"
FALCONRY = "Expenses:Zq:Falconry"
NOWHERE = "Expenses:Zq:Nowhere"
"""A category no row of anyone's names."""


def door(fresh: FirstDay, viewer: str) -> Doorway:
    return Doorway(fresh.settings, fresh.bookkeeper, viewer, clock=fresh.clock)


def act(fresh: FirstDay, viewer: str, action: str, **given: object) -> Any:
    """What the app is told of `action`, as the bridge writes it."""
    done = door(fresh, viewer).act(action, given)
    return done.value if isinstance(done, Acted) else done.wire()


def ask(fresh: FirstDay, viewer: str, **given: object) -> Any:
    return door(fresh, viewer).answer("categories", given)


def listed(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        c["name"]: {**c, "section": s["key"], "group": g["name"], "group_label": g["label"]}
        for s in answer["sections"]
        for g in s["groups"]
        for c in g["categories"]
    }


def groups(answer: dict[str, Any], key: str) -> list[tuple[str | None, str | None, list[str]]]:
    (found,) = [s for s in answer["sections"] if s["key"] == key]
    return [(g["name"], g["label"], [c["name"] for c in g["categories"]]) for g in found["groups"]]


def acts(fresh: FirstDay) -> list[tuple[object, ...]]:
    conn = fresh.connect()
    try:
        return [tuple(row) for row in conn.execute("SELECT * FROM category_acts ORDER BY id")]
    finally:
        conn.close()


@pytest.fixture
def fresh(tmp_path: Path, clock: FakeClock) -> FirstDay:
    return household(tmp_path, clock)


def test_a_label_is_what_the_category_reads_and_undo_takes_it_back(fresh: FirstDay) -> None:
    done = act(fresh, "avery", "label_category", category=GROCERIES, label="  Food   shop ")

    assert done["outcome"] == "amended"
    assert set(done) == {"outcome", "ruling", "rows", "changed", "act"}
    groceries = listed(ask(fresh, "avery"))[GROCERIES]
    assert (groceries["label"], groceries["guessed_label"]) == ("Food shop", "Groceries")
    (told,) = groceries["history"]
    assert (told["by"], told["says"], told["undone"], told["act"]) == (
        "Avery",
        "Renamed it Food shop",
        False,
        done["act"],
    )
    # Blake is told the label, and who set it, but has no Undo of Avery's act.
    blakes = listed(ask(fresh, "blake"))[GROCERIES]
    assert blakes["label"] == "Food shop"
    assert [(t["by"], t["act"]) for t in blakes["history"]] == [("Avery", None)]
    assert act(fresh, "blake", "undo_category", act=done["act"]) == "missing"

    assert act(fresh, "avery", "undo_category", act=done["act"])["outcome"] == "undone"

    groceries = listed(ask(fresh, "avery"))[GROCERIES]
    assert groceries["label"] == "Groceries"
    assert [(t["says"], t["undone"], t["act"]) for t in groceries["history"]] == [
        ("Renamed it Food shop", True, None),
        ("Took back: renamed it Food shop", False, None),
    ]
    # Once, and never an undo of the undo.
    assert act(fresh, "avery", "undo_category", act=done["act"]) == "missing"


def test_going_back_to_the_books_name_is_a_label_of_nothing(fresh: FirstDay) -> None:
    act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
    act(fresh, "blake", "label_category", category=GROCERIES, label=None)

    groceries = listed(ask(fresh, "avery"))[GROCERIES]
    assert groceries["label"] == "Groceries"
    assert [t["says"] for t in groceries["history"]] == [
        "Renamed it Food shop",
        "Named it as the books do again",
    ]


@pytest.mark.parametrize(
    ("label", "why"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("x" * 61, "long"),
        ("Food\nshop", "unreadable"),
        ("Food" + chr(0x200B) + "shop", "unreadable"),
        ("Gr" + chr(0x43E) + "ceries", "mixed"),
        ("dining", "taken"),
        ("  DINING ", "taken"),
        (chr(0xFF24) + "ining", "taken"),
        ("Home", "taken"),
    ],
    ids=[
        "empty",
        "spaces",
        "long",
        "a line break",
        "a zero-width space",
        "a Cyrillic letter among Latin",
        "another category's, in other case",
        "another's, spaced",
        "another's, in full-width letters",
        "another's",
    ],
)
def test_a_label_no_label_may_be_is_refused_in_words_and_saved_nowhere(
    fresh: FirstDay, label: str, why: str
) -> None:
    done = act(fresh, "avery", "label_category", category=GROCERIES, label=label)

    assert done["outcome"] == "refused"
    assert done["refused"]["why"] == why
    assert done["refused"]["said"]
    assert acts(fresh) == []


def test_a_label_of_the_longest_and_its_own_name_in_other_case_are_saved(
    fresh: FirstDay,
) -> None:
    assert act(fresh, "avery", "label_category", category=GROCERIES, label="x" * 60)["act"]
    assert act(fresh, "avery", "label_category", category=GROCERIES, label="GROCERIES")["act"]
    assert listed(ask(fresh, "avery"))[GROCERIES]["label"] == "GROCERIES"


def test_a_group_made_is_the_households_and_may_be_left_empty(fresh: FirstDay) -> None:
    made = act(fresh, "avery", "new_group", section="spending", label="Essentials")
    group = made["group"]

    assert len(group) == 10
    assert ("Expenses:Zq", "Zq", [DINING, GROCERIES, HOME]) in groups(
        ask(fresh, "avery"), "spending"
    )
    assert (group, "Essentials", []) in groups(ask(fresh, "blake"), "spending")

    assert act(fresh, "avery", "group_category", category=HOME, group=group)["act"]
    # Blake is told of Avery's groceries only once an act made them the household's.
    assert act(fresh, "blake", "group_category", category=GROCERIES, group=group) == "missing"
    act(fresh, "avery", "label_category", category=GROCERIES, label="Groceries")
    assert act(fresh, "blake", "group_category", category=GROCERIES, group=group)["act"]
    found = groups(ask(fresh, "avery"), "spending")
    assert (group, "Essentials", [GROCERIES, HOME]) in found
    assert ("Expenses:Zq", "Zq", [DINING]) in found

    # A group of one section takes no category of another, which is a change of kind.
    refused = act(fresh, "avery", "group_category", category=TAXES, group=group)
    assert refused["refused"]["why"] == "other_section"
    # A branch of the ledger's tree is no group to put a category in: only its guess is.
    assert act(fresh, "avery", "group_category", category=SALARY, group="Expenses:Zq") == (
        "missing"
    )
    assert act(fresh, "avery", "group_category", category=HOME, group="Expenses:Zq") == "missing"

    # Out of every group, then its guess again.
    act(fresh, "avery", "group_category", category=HOME, group="")
    act(fresh, "avery", "group_category", category=GROCERIES, group=None)
    found = groups(ask(fresh, "avery"), "spending")
    assert (group, "Essentials", []) in found
    assert (None, None, [HOME]) in found
    assert ("Expenses:Zq", "Zq", [DINING, GROCERIES]) in found
    # Undo of the group made takes it, and nothing else, away.
    assert act(fresh, "avery", "undo_category", act=made["act"])["outcome"] == "undone"
    assert group not in {g[0] for g in groups(ask(fresh, "avery"), "spending")}


def test_a_group_and_the_categories_in_it_are_ordered_as_said(fresh: FirstDay) -> None:
    made = act(fresh, "avery", "new_group", section="spending", label="Essentials")["group"]

    act(fresh, "avery", "order_categories", categories=[HOME, GROCERIES, DINING])
    act(fresh, "blake", "order_groups", groups=[made, "Expenses:Zq"])
    act(fresh, "blake", "label_group", group="Expenses:Zq", label="Everyday")

    assert groups(ask(fresh, "avery"), "spending") == [
        (made, "Essentials", []),
        ("Expenses:Zq", "Everyday", [HOME, GROCERIES, DINING]),
    ]
    assert listed(ask(fresh, "avery"))[HOME]["history"][-1]["says"] == "Moved it in the list"


def test_two_groups_of_a_section_may_not_read_alike(fresh: FirstDay) -> None:
    act(fresh, "avery", "new_group", section="spending", label="Essentials")

    again = act(fresh, "blake", "new_group", section="spending", label="ESSENTIALS")
    branch = act(fresh, "blake", "label_group", group="Expenses:Zq", label="Essentials")

    assert again["refused"]["why"] == branch["refused"]["why"] == "taken"
    # Another section's is no group of this one's.
    assert act(fresh, "blake", "new_group", section="income", label="Essentials")["act"]


def test_hidden_when_unused_is_judged_over_what_the_viewer_sees(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery bought kites in January 2026, and asks in February 2027: unused in Avery's twelve
    months, so hidden, once said to hide when unused; groceries, used, show either way."""
    text = (
        HEAD
        + "2026-01-01 open Expenses:Zq:Kites\n"
        + '2026-01-07 * "Zq Kite Shop" ""\n  Assets:Avery:Zq:Checking  -42.00 USD\n'
        "  Expenses:Zq:Kites\n"
        + '2027-02-03 * "Zq Grocer" ""\n  Assets:Avery:Zq:Checking  -10.00 USD\n'
        f"  {GROCERIES}\n"
    )
    fresh = kept_as(tmp_path, clock, text, date(2027, 2, 10))

    act(fresh, "avery", "hide_category", category="Expenses:Zq:Kites", hide=True)
    act(fresh, "avery", "hide_category", category=GROCERIES, hide=True)

    found = listed(ask(fresh, "avery"))
    assert (found["Expenses:Zq:Kites"]["hides"], found["Expenses:Zq:Kites"]["hidden"]) == (
        True,
        True,
    )
    assert (found[GROCERIES]["hides"], found[GROCERIES]["hidden"]) == (True, False)


@pytest.mark.parametrize(
    ("action", "given"),
    [
        ("label_category", {"category": FALCONRY, "label": "Birds"}),
        ("label_category", {"category": NOWHERE, "label": "Birds"}),
        ("label_category", {"category": "Assets:Avery:Zq:Checking", "label": "Birds"}),
        ("group_category", {"category": FALCONRY, "group": ""}),
        ("hide_category", {"category": FALCONRY, "hide": True}),
        ("order_categories", {"categories": [GROCERIES, FALCONRY]}),
        ("order_categories", {"categories": [GROCERIES, GROCERIES]}),
        ("group_category", {"category": GROCERIES, "group": "0123456789"}),
        ("group_category", {"category": GROCERIES, "group": "Expenses:Falconry"}),
        ("label_group", {"group": "0123456789", "label": "Birds"}),
        ("label_group", {"group": "Expenses:Falconry", "label": "Birds"}),
        ("order_groups", {"groups": ["Expenses:Zq", "Expenses:Falconry"]}),
        ("new_group", {"section": "everything", "label": "Birds"}),
        ("label_category", {"category": GROCERIES}),
        ("label_category", {"category": GROCERIES, "label": "Birds", "by": "blake"}),
        ("hide_category", {"category": GROCERIES, "hide": "yes"}),
        ("undo_category", {"act": "AAAAAAAAAAAAAAAA"}),
        ("undo_category", {"act": "1"}),
    ],
)
def test_an_act_on_what_the_viewer_is_not_told_of_is_missing_and_saves_nothing(
    fresh: FirstDay, action: str, given: dict[str, object]
) -> None:
    """Blake's falconry, which only Blake's own rows name, is a category Avery is not told
    of: acting on it is what acting on one nobody has is, a group none of Avery's categories
    is in is one that is not there, and nothing is saved."""
    assert act(fresh, "avery", action, **given) == "missing"
    assert acts(fresh) == []


def test_an_act_starts_no_recompute_and_changes_nothing_a_recompute_reads(
    fresh: FirstDay,
) -> None:
    before = fresh.bookkeeper.status.books
    assert before is not None
    standing = books.standing(fresh.settings)

    made = act(fresh, "avery", "new_group", section="spending", label="Essentials")
    act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
    act(fresh, "avery", "group_category", category=GROCERIES, group=made["group"])
    act(fresh, "avery", "order_categories", categories=[HOME, GROCERIES])
    act(fresh, "avery", "hide_category", category=HOME, hide=True)

    assert books.standing(fresh.settings) == standing
    assert fresh.bookkeeper.status.books is before
    assert not fresh.bookkeeper.status.recomputing
    fresh.bookkeeper.recompute(wait=True)
    after = fresh.bookkeeper.status.books
    assert after is not None
    assert fresh.bookkeeper.status.failure is None
    assert after.entries == before.entries


def test_two_members_acting_at_once_each_save_and_the_later_stands(
    fresh: FirstDay,
) -> None:
    """Avery and Blake label groceries over and over at the same moment, each through their
    own engine's connection: every act is saved, once, and what stands is the last saved."""
    told: dict[str, list[Any]] = {"avery": [], "blake": []}
    # The household's, so Blake is told of it too.
    act(fresh, "avery", "hide_category", category=GROCERIES, hide=False)

    def label(viewer: str) -> None:
        for n in range(15):
            told[viewer].append(
                act(fresh, viewer, "label_category", category=GROCERIES, label=f"{viewer} {n}")
            )

    threads = [threading.Thread(target=label, args=(v,)) for v in told]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert all(t["outcome"] == "amended" for found in told.values() for t in found)
    saved = [row for row in acts(fresh) if row[5] == "label"]
    assert len(saved) == 30
    last = saved[-1][6]
    assert listed(ask(fresh, "avery"))[GROCERIES]["label"] == last


def test_one_act_taken_back_twice_at_once_is_taken_back_once(fresh: FirstDay) -> None:
    done = act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
    told: list[Any] = []
    start = threading.Barrier(4)

    def undo() -> None:
        start.wait()
        told.append(act(fresh, "avery", "undo_category", act=done["act"]))

    threads = [threading.Thread(target=undo) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    outcomes = sorted(t if isinstance(t, str) else t["outcome"] for t in told)
    assert outcomes == ["missing", "missing", "missing", "undone"]
    assert sum(1 for row in acts(fresh) if row[5] == "undo") == 1


FIRST_ACT = 7_360_000
"""Where acts are numbered from here: beyond any count, day or amount an answer holds."""


def test_no_answer_or_reply_tells_the_number_of_an_act(fresh: FirstDay) -> None:
    conn = fresh.connect()
    try:
        conn.execute(
            "INSERT INTO category_acts (id, member_id, at, subject, name, action, said)"
            " VALUES (?, ?, '2000-01-01T00:00:00+00:00', 'category', ?, 'position', '0')",
            (FIRST_ACT, fresh.member_ids["blake"], NOWHERE),
        )
    finally:
        conn.close()
    replies = [
        act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop"),
        act(fresh, "avery", "new_group", section="spending", label="Essentials"),
    ]
    replies.append(act(fresh, "avery", "undo_category", act=replies[0]["act"]))
    answers = [ask(fresh, viewer) for viewer in ("avery", "blake")]

    text = json.dumps([replies, answers])
    numbers = [int(str(row[0])) for row in acts(fresh)]
    assert min(numbers) == FIRST_ACT
    assert [n for n in numbers if str(n) in text] == []


TAMPERED = {
    "a group a branch of the tree": (
        "UPDATE category_acts SET action = 'group', said = 'Expenses:Zq'"
    ),
    "a label no label may be": "UPDATE category_acts SET said = 'Food' || char(10) || 'shop'",
    "a label too long": "UPDATE category_acts SET said = printf('%.80c', 'x')",
    "a category that is no category": (
        "UPDATE category_acts SET name = 'Assets:Avery:Zq:Checking'"
    ),
    "a moment of no zone": "UPDATE category_acts SET at = '2026-10-20T12:00:00'",
    "a moment of nothing": "UPDATE category_acts SET at = 'soon'",
    "an action of another subject": "UPDATE category_acts SET action = 'section'",
    "a batch headed later": "UPDATE category_acts SET batch = id + 5",
    "a place that is no place": ("UPDATE category_acts SET action = 'position', said = '-3'"),
    "a hide that is neither": "UPDATE category_acts SET action = 'hide', said = 'maybe'",
}
"""Each way the log of a label could be changed outside hearth."""


@pytest.mark.parametrize("tamper", TAMPERED)
def test_nothing_changed_in_the_log_by_hand_is_trusted(fresh: FirstDay, tamper: str) -> None:
    """Avery labels groceries; then the act is changed in the database by hand. What no act
    could have said decides nothing: groceries read as the books name them, and every answer
    is there."""
    act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
    conn = fresh.connect()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(TAMPERED[tamper])
    finally:
        conn.close()

    for viewer in ("avery", "blake"):
        answer = ask(fresh, viewer)
        assert answer["state"] == "ready", (viewer, answer)
        found = listed(answer)
        assert "Assets:Avery:Zq:Checking" not in found
        # No act stands, so groceries are not the household's: Blake is not told of them.
        assert (GROCERIES in found) == (viewer == "avery"), (tamper, viewer)
    groceries = listed(ask(fresh, "avery"))[GROCERIES]
    assert (groceries["label"], groceries["history"]) == ("Groceries", []), tamper


UNDONE_BY_HAND = {
    "an undo of another member's act": "UPDATE category_acts SET member_id = ? WHERE id = 2",
    "an undo of an undo": (
        "INSERT INTO category_acts (member_id, at, subject, name, action, withdraws)"
        " SELECT member_id, at, subject, name, 'undo', 2 FROM category_acts WHERE id = 2"
    ),
    "an undo of an act in a batch, not its head": (
        "UPDATE category_acts SET withdraws = 99 WHERE id = 2"
    ),
}


@pytest.mark.parametrize("tamper", UNDONE_BY_HAND)
def test_an_undo_no_undo_could_be_is_no_undo(fresh: FirstDay, tamper: str) -> None:
    """Avery labels groceries and takes it back; then the undo is changed by hand. One no
    member could have made takes nothing back, and its act stands."""
    done = act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
    act(fresh, "avery", "undo_category", act=done["act"])
    conn = fresh.connect()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        if tamper == "an undo of another member's act":
            conn.execute(UNDONE_BY_HAND[tamper], (fresh.member_ids["blake"],))
        elif tamper == "an undo of an undo":
            conn.execute(UNDONE_BY_HAND[tamper])
        else:
            conn.execute(UNDONE_BY_HAND[tamper])
    finally:
        conn.close()

    found = listed(ask(fresh, "avery"))[GROCERIES]
    expected = "Groceries" if tamper == "an undo of an undo" else "Food shop"
    assert found["label"] == expected, tamper


# Pairs: what one member does tells another nothing of anyone's private activity.


def kites(blake: bool) -> str:
    """Avery's books, Avery's kites in January 2026, asked in February 2027, and Blake's first
    falcon, bought from Blake's own wallet that January; and, in one of the pair, Blake's own
    kites and falconry from that wallet every month since."""
    text = (
        HEAD
        + "2026-01-01 open Expenses:Zq:Kites\n"
        + '2026-01-07 * "Zq Kite Shop" ""\n  Assets:Avery:Zq:Checking  -42.00 USD\n'
        "  Expenses:Zq:Kites\n"
        + "".join(
            f'{2026 + m // 12}-{m % 12 + 1:02d}-03 * "Zq Grocer" ""\n'
            f"  Assets:Avery:Zq:Checking  -10.00 USD\n  {GROCERIES}\n"
            for m in range(0, 14)
        )
    )
    text += f'2026-01-05 * "Zq Mews" ""\n  Assets:Blake:Zq:Wallet  -300.00 USD\n  {FALCONRY}\n'
    if blake:
        text += "".join(
            f'{2026 + m // 12}-{m % 12 + 1:02d}-04 * "Zq Kite Shop" ""\n'
            f"  Assets:Blake:Zq:Wallet  -7.00 USD\n  Expenses:Zq:Kites\n"
            f'{2026 + m // 12}-{m % 12 + 1:02d}-05 * "Zq Mews" ""\n'
            f"  Assets:Blake:Zq:Wallet  -9.00 USD\n  {FALCONRY}\n"
            for m in range(1, 14)
        )
    return text


def paired(path: Path, blake: bool) -> FirstDay:
    return kept_as(path, FakeClock(noon(date(2027, 2, 10))), kites(blake), date(2027, 2, 10))


def share(fresh: FirstDay, username: str, shared: frozenset[Facet]) -> None:
    conn = fresh.connect()
    try:
        for facet in Facet:
            conn.execute(
                "INSERT INTO sharing_preferences (member_id, facet, shared, updated_at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (member_id, facet)"
                " DO UPDATE SET shared = excluded.shared",
                (fresh.member_ids[username], facet.value, facet in shared, "2026-01-01"),
            )
    finally:
        conn.close()


def unnamed(answer: Any) -> Any:
    """An answer without what differs between two households however alike: when it was
    worked out, and each act's token, which is told by a key each household makes its own."""
    if isinstance(answer, list):
        return [unnamed(item) for item in answer]
    if isinstance(answer, dict):
        return {
            k: ("token" if k == "act" and v else unnamed(v))
            for k, v in answer.items()
            if k != "computed_at"
        }
    return answer


EVERYTHING = frozenset(Facet)


@pytest.mark.parametrize(
    "shared",
    [frozenset(), DEFAULT_SHARED, *(EVERYTHING - {facet} for facet in Facet)],
    ids=["nothing", "the default", *(f"all but {facet.value}" for facet in Facet)],
)
def test_what_members_do_to_categories_tells_nobody_anyone_elses_activity(
    tmp_path: Path, shared: frozenset[Facet]
) -> None:
    """Two households, alike but that in one Blake buys kites and keeps falcons from Blake's
    own wallet every month. In both, Avery hides kites when unused and labels groceries, and
    Blake labels the falconry, which tells everyone its name, as acting on a category says it
    will. Whatever Blake shares short of everything, Avery is told the same of both, every
    field: falconry by its name and at nothing, kites hidden, as Avery's own twelve months use
    them not at all; and Avery's acts on Blake's falconry before Blake labelled it were
    missing in both."""
    pair = [paired(tmp_path / "spent", True), paired(tmp_path / "not-spent", False)]
    told = []
    for fresh in pair:
        share(fresh, "blake", shared)
        before = act(fresh, "avery", "label_category", category=FALCONRY, label="Birds")
        act(fresh, "avery", "hide_category", category="Expenses:Zq:Kites", hide=True)
        act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
        blakes = act(fresh, "blake", "label_category", category=FALCONRY, label="Hawks")
        told.append(
            (
                before,
                blakes,
                unnamed(untold(ask(fresh, "avery"))),
                unnamed(untold(ask(fresh, "avery", month="2026-06"))),
            )
        )

    (spent, alone) = told
    assert spent[0] == alone[0] == "missing"
    assert spent[1]["outcome"] == alone[1]["outcome"] == "amended"
    assert spent[2:] == alone[2:]
    falconry = listed(spent[2])[FALCONRY]
    assert (falconry["label"], falconry["amount"], falconry["rows"]) == ("Hawks", "0.00", 0)
    kites_told = listed(spent[2])["Expenses:Zq:Kites"]
    assert (kites_told["hides"], kites_told["hidden"]) == (True, True)


def test_the_fixtures_shape_is_what_the_acts_reply(fresh: FirstDay) -> None:
    """``category_acts.json`` is the app's example of every reply an act on a category has."""
    from tests.native.test_doorway import FIXTURES, differences

    example = json.loads((FIXTURES / "category_acts.json").read_text())
    made = act(fresh, "avery", "new_group", section="income", label="Work")
    told = {
        "label_category": act(fresh, "avery", "label_category", category=DINING, label="Out"),
        "new_group": made,
        "refused": act(fresh, "avery", "label_category", category=DINING, label=""),
        "missing": act(fresh, "avery", "label_category", category=FALCONRY, label="Birds"),
    }
    told["undo_category"] = act(fresh, "avery", "undo_category", act=told["label_category"]["act"])
    told["set_kind"] = act(fresh, "avery", "set_kind", category=DINING, kind="tax")
    # A forget replies as every act does; `tests/native/test_kinds_and_forget.py` makes one.
    told["forget_rule"] = example["forget_rule"]
    # Making, removing and starting from a set reply as every act does, and a name refused as
    # every refusal does; `tests/native/test_starters.py` makes each.
    for key in ("new_category", "remove_category", "start_categories", "refused_name"):
        told[key] = example[key]

    assert differences(told, example) == []


EVERY_ACT: dict[str, dict[str, object]] = {
    "label_category": {"category": GROCERIES, "label": "Food shop"},
    "group_category": {"category": GROCERIES, "group": ""},
    "hide_category": {"category": HOME, "hide": True},
    "order_categories": {"categories": [HOME, DINING, GROCERIES]},
    "new_group": {"section": "spending", "label": "Essentials"},
    "label_group": {"group": "Expenses:Zq", "label": "Everyday"},
    "order_groups": {"groups": ["Expenses:Zq"]},
}


@pytest.mark.parametrize("action", EVERY_ACT)
def test_every_act_is_taken_back_whole_by_its_maker_alone_and_once(
    fresh: FirstDay, action: str
) -> None:
    """Undo of any act gives back exactly what everyone was told before it; another member's
    Undo of it, or a second one, is missing, and changes nothing."""
    before = {viewer: ask(fresh, viewer) for viewer in ("avery", "blake")}
    done = act(fresh, "avery", action, **EVERY_ACT[action])
    assert done["outcome"] == "amended", done

    assert act(fresh, "blake", "undo_category", act=done["act"]) == "missing"
    assert act(fresh, "avery", "undo_category", act=done["act"])["outcome"] == "undone"
    assert act(fresh, "avery", "undo_category", act=done["act"]) == "missing"

    def shown(answer: Any) -> Any:
        """An answer without the history, which now holds the act and its undo, and without
        whether each category is declared, which an act makes it from then on, Undo or not."""
        found = json.loads(json.dumps(answer))
        for section in found["sections"]:
            for group in section["groups"]:
                for category in group["categories"]:
                    category["history"] = []
                    category.pop("declared", None)
        return found

    for viewer, answer in before.items():
        after = ask(fresh, viewer)
        if action == "new_group" or viewer == "avery":
            assert shown(after) == shown(answer), (viewer, action)


def test_a_row_batched_under_an_act_that_heads_no_batch_decides_nothing(
    fresh: FirstDay,
) -> None:
    """A label recorded by hand into Avery's order of two categories, under its second act
    rather than its head, at the same moment: it is no act's, so it is never shown, and the
    order taken back leaves nothing of it."""
    done = act(fresh, "avery", "order_categories", categories=[HOME, GROCERIES])
    conn = fresh.connect()
    try:
        second, at = conn.execute(
            "SELECT id, at FROM category_acts ORDER BY id DESC LIMIT 1"
        ).fetchone()
        conn.execute(
            "INSERT INTO category_acts (member_id, at, subject, name, action, said, batch)"
            " VALUES (?, ?, 'category', ?, 'label', 'Chained', ?)",
            (fresh.member_ids["avery"], at, HOME, second),
        )
    finally:
        conn.close()

    assert listed(ask(fresh, "avery"))[HOME]["label"] == "Home"
    assert act(fresh, "avery", "undo_category", act=done["act"])["outcome"] == "undone"
    assert "Chained" not in json.dumps(ask(fresh, "avery"))


def test_a_first_act_put_in_by_hand_is_trusted_as_the_stated_limit(fresh: FirstDay) -> None:
    """The limit of what the log's reader can know, stated: whether a member was told of a
    category is asked once, at the desk, when the act is made, never again. A first act on
    Blake's private falconry put in by hand under Avery's name is shaped as an act, so it is
    read as one, and makes the falconry the household's, told to Avery too. Whoever can write
    the database can do worse; the desk alone refuses Avery the act."""
    assert act(fresh, "avery", "label_category", category=FALCONRY, label="Birds") == "missing"
    conn = fresh.connect()
    try:
        conn.execute(
            "INSERT INTO category_acts (member_id, at, subject, name, action, said)"
            " VALUES (?, ?, 'category', ?, 'label', 'Birds')",
            (fresh.member_ids["avery"], fresh.clock().isoformat(), FALCONRY),
        )
    finally:
        conn.close()

    told = listed(ask(fresh, "avery"))[FALCONRY]
    assert (told["label"], told["amount"], told["rows"]) == ("Birds", "0.00", 0)
    assert [t["by"] for t in told["history"]] == ["Avery"]


@pytest.mark.parametrize(
    "at",
    ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00", "2000-01-01T00:00:00+00:00"],
    ids=["the first day, in a zone far ahead", "the last day, far behind", "before anyone"],
)
def test_an_acts_moment_is_only_shown_and_any_readable_one_is_shown(
    fresh: FirstDay, at: str
) -> None:
    """An act's moment decides nothing; one at the edge of the calendar, or before anyone
    joined, is shown at the first or last moment a clock reads, and the screen is there."""
    act(fresh, "avery", "label_category", category=GROCERIES, label="Food shop")
    conn = fresh.connect()
    try:
        conn.execute("UPDATE category_acts SET at = ?", (at,))
    finally:
        conn.close()

    for viewer in ("avery", "blake"):
        answer = ask(fresh, viewer)
        assert answer["state"] == "ready", viewer
        groceries = listed(answer)[GROCERIES]
        assert groceries["label"] == "Food shop"
        assert groceries["history"][0]["at"][:4] in {"0001", "9999", "2000"}


def test_the_latest_act_is_the_logs_last_whatever_the_clock_said(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Avery's clock runs backwards between acts, as a machine's may: what stands is the
    last act made, each Undo takes back its own act, and every act made while the clock was
    ahead is there to take back."""
    fresh = household(tmp_path, clock)
    clock.advance(timedelta(days=400))
    first = act(fresh, "avery", "label_category", category=GROCERIES, label="Ahead")
    clock.advance(timedelta(days=-800))
    second = act(fresh, "avery", "label_category", category=GROCERIES, label="Behind")
    hidden = act(fresh, "avery", "hide_category", category=GROCERIES, hide=True)
    clock.advance(timedelta(days=400))

    assert listed(ask(fresh, "avery"))[GROCERIES]["label"] == "Behind"
    assert act(fresh, "avery", "undo_category", act=second["act"])["outcome"] == "undone"
    assert listed(ask(fresh, "avery"))[GROCERIES]["label"] == "Ahead"
    assert listed(ask(fresh, "avery"))[GROCERIES]["hides"] is True
    assert act(fresh, "avery", "undo_category", act=hidden["act"])["outcome"] == "undone"
    assert act(fresh, "avery", "undo_category", act=first["act"])["outcome"] == "undone"
    found = listed(ask(fresh, "avery"))[GROCERIES]
    assert (found["label"], found["hides"]) == ("Groceries", False)


def test_the_acts_of_one_no_longer_a_member_stand_by_nobody_named(fresh: FirstDay) -> None:
    """No member is ever removed: the household's database keeps every member any act names
    (its foreign key). Were one gone, as the rulings stand of a member no longer there, so do
    their acts: what they labelled reads so, by nobody named, and nobody may take it back."""
    done = act(fresh, "blake", "label_category", category=FALCONRY, label="Hawks")
    conn = fresh.connect()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("UPDATE category_acts SET member_id = 999")
    finally:
        conn.close()

    falconry = listed(ask(fresh, "avery"))[FALCONRY]
    assert falconry["label"] == "Hawks"
    assert [(t["by"], t["act"]) for t in falconry["history"]] == [(None, None)]
    assert act(fresh, "blake", "undo_category", act=done["act"]) == "missing"


@pytest.mark.parametrize(
    "later",
    ["booked elsewhere", "booked back", "deleted", "shared otherwise"],
)
def test_once_declared_nothing_its_member_does_privately_changes_what_another_is_told(
    tmp_path: Path, clock: FakeClock, later: str
) -> None:
    """Blake labels Blake's falconry, which makes it the household's. From then on, whatever
    Blake does privately, booking its one row to home, booking it back, taking the row away,
    or sharing otherwise short of everything, Avery's categories are the same, every field."""
    falcon = f'2026-10-12 * "Zq Mews" ""\n  Assets:Blake:Zq:Wallet  -73.19 USD\n  {FALCONRY}\n'
    fresh = kept_as(tmp_path, clock, HEAD + falcon, TODAY_SPENT)
    share(fresh, "blake", frozenset())
    assert act(fresh, "blake", "label_category", category=FALCONRY, label="Hawks")["act"]
    before = unnamed(ask(fresh, "avery"))
    assert listed(before)[FALCONRY]["label"] == "Hawks"

    ledger = fresh.settings.ledger
    assert ledger is not None
    match later:
        case "booked elsewhere":
            ledger.write_text(HEAD + falcon.replace(FALCONRY, HOME))
        case "booked back":
            ledger.write_text(HEAD + falcon.replace(FALCONRY, HOME))
            fresh.bookkeeper.recompute(wait=True)
            ledger.write_text(HEAD + falcon)
        case "deleted":
            ledger.write_text(HEAD)
        case "shared otherwise":
            share(fresh, "blake", DEFAULT_SHARED | {Facet.TRANSACTIONS})
    fresh.bookkeeper.recompute(wait=True)
    assert fresh.bookkeeper.status.failure is None

    assert unnamed(ask(fresh, "avery")) == before


def test_a_category_reads_apart_from_the_groups_of_its_section_too(fresh: FirstDay) -> None:
    """A label is taken by a group of the same section as much as by a category: home may not
    read as the group its section shows, "Zq", nor as a group made there; a group made may not
    read as a category there; another section's names take nothing."""
    made = act(fresh, "avery", "new_group", section="spending", label="Essentials")["group"]

    assert act(fresh, "avery", "label_category", category=HOME, label="zq")["refused"]["why"] == (
        "taken"
    )
    assert act(fresh, "avery", "label_category", category=HOME, label="Essentials")["refused"][
        "why"
    ] == ("taken")
    assert act(fresh, "avery", "new_group", section="spending", label="Dining")["refused"][
        "why"
    ] == ("taken")
    assert act(fresh, "avery", "label_group", group=made, label="Home")["refused"]["why"] == (
        "taken"
    )
    # Taxes are counted apart from spending: a group of spending's name is theirs to take.
    assert act(fresh, "avery", "label_category", category=TAXES, label="Essentials")["act"]
    assert act(fresh, "avery", "new_group", section="income", label="Dining")["act"]


@pytest.mark.parametrize(
    "label",
    [
        "".join(map(chr, (0x41D, 0x41E, 0x41C, 0x415))),
        "".join(map(chr, (0x397, 0x39F, 0x39C, 0x395))),
    ],
    ids=["Cyrillic letters reading HOME", "Greek letters reading HOME"],
)
def test_a_label_in_another_script_that_looks_alike_is_no_label_taken(
    fresh: FirstDay, label: str
) -> None:
    """The limit of the rule, stated: a label is taken only when it is the same as another
    once tidied, its case folded and its widths made one. Letters all of another script that
    look like another category's are not the same, and are saved; only letters of scripts that
    look alike mixed in one label are refused."""
    assert act(fresh, "avery", "label_category", category=GROCERIES, label=label)["act"]


def test_a_time_kept_at_the_edge_of_the_calendar_is_written_never_failed() -> None:
    from datetime import UTC, datetime

    from hearth.native.common import moment

    assert moment(datetime.fromisoformat("0001-01-01T00:00:00+14:00")) == "0001-01-01T00:00:00Z"
    assert moment(datetime.fromisoformat("9999-12-31T23:59:59-14:00")) == "9999-12-31T23:59:59Z"
    assert moment(datetime(1, 1, 1, 9, tzinfo=UTC)) == "0001-01-01T09:00:00Z"
    assert moment(datetime.fromisoformat("2026-10-15T17:30:07.25+05:30")) == (
        "2026-10-15T12:00:07Z"
    )


def read_of_log(fresh: FirstDay) -> int:
    """How much of the log the categories screen reads, asked once: every row read, and every
    act a category's history or a batch is looked up for, each lookup at least one."""
    from hearth import catalogue

    count = [0]
    read, of, batch = catalogue.Catalogue.read, catalogue.Catalogue.of, catalogue.Catalogue.batch

    def counting_read(cls: Any, rows: Any, *a: Any, **k: Any) -> Any:
        found = list(rows)
        count[0] += len(found)
        return read.__func__(cls, found, *a, **k)  # type: ignore[attr-defined]

    def counting_of(self: Any, name: str) -> Any:
        got = of(self, name)
        count[0] += len(got) + 1
        return got

    def counting_batch(self: Any, head: int) -> Any:
        got = batch(self, head)
        count[0] += len(got) + 1
        return got

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(catalogue.Catalogue, "read", classmethod(counting_read))
        patched.setattr(catalogue.Catalogue, "of", counting_of)
        patched.setattr(catalogue.Catalogue, "batch", counting_batch)
        assert ask(fresh, "avery")["state"] == "ready"
    return count[0]


def test_what_an_ask_reads_of_the_log_grows_as_the_log_does(
    tmp_path: Path, clock: FakeClock
) -> None:
    """Every act on one category, and the categories screen asked once: what it reads of the
    log grows as the acts do, never as their square."""
    found: dict[int, int] = {}
    for n in (25, 50, 100):
        fresh = household(tmp_path / str(n), FakeClock(clock()))
        for i in range(n):
            fresh.clock.advance(timedelta(seconds=1))
            assert act(fresh, "avery", "label_category", category=HOME, label=f"Home {i}")["act"]
        found[n] = read_of_log(fresh)

    assert found[100] <= 2.5 * found[50], found
    assert found[50] <= 2.5 * found[25], found


def private_branch(blake: bool) -> str:
    """Avery's and Blake's home, which they both pay, and, in one of the pair, Blake's own
    falconry under a branch of the tree only Blake's categories are in."""
    text = (
        HEAD
        + "2026-01-01 open Expenses:Hobby:Falconry\n"
        + '2026-02-03 * "Zq Landlord" ""\n  Assets:Avery:Zq:Checking  -1000.00 USD\n'
        f"  {HOME}\n" + '2026-02-04 * "Zq Landlord" ""\n  Assets:Blake:Zq:Wallet  -10.00 USD\n'
        f"  {HOME}\n"
    )
    if blake:
        text += (
            '2026-02-05 * "Zq Mews" ""\n  Assets:Blake:Zq:Wallet  -70.00 USD\n'
            "  Expenses:Hobby:Falconry\n"
        )
    return text


@pytest.mark.parametrize(
    "shared",
    [frozenset(), DEFAULT_SHARED, *(EVERYTHING - {facet} for facet in Facet)],
    ids=["nothing", "the default", *(f"all but {facet.value}" for facet in Facet)],
)
def test_a_branch_only_another_members_categories_are_in_never_reaches_a_member(
    tmp_path: Path, shared: frozenset[Facet]
) -> None:
    """Blake's falconry is under `Expenses:Hobby`, which only Blake's private categories are
    in. Blake tries every act on that branch and on the home both pay: putting the home in it,
    labelling it, ordering it. Whatever Blake shares short of everything, Avery is told the
    same, every field, as when Blake has no such branch at all, and never its name."""
    told = []
    for blake in (True, False):
        fresh = kept_as(
            tmp_path / str(blake),
            FakeClock(noon(date(2026, 6, 20))),
            private_branch(blake),
            date(2026, 6, 20),
        )
        share(fresh, "blake", shared)
        moved = act(fresh, "blake", "group_category", category=HOME, group="Expenses:Hobby")
        act(fresh, "blake", "label_group", group="Expenses:Hobby", label="Secret birds")
        act(fresh, "blake", "order_groups", groups=["Expenses:Hobby"])
        act(fresh, "blake", "label_category", category=HOME, label="Rent")
        act(fresh, "blake", "group_category", category=HOME, group=None)
        answers = [ask(fresh, "avery"), ask(fresh, "avery", month="2026-02")]
        told.append((moved, unnamed(untold(answers))))
        text = json.dumps(answers)
        assert "Hobby" not in text
        assert "Secret birds" not in text

    (private, none) = told
    assert private[0] == none[0] == "missing"
    assert private[1] == none[1]
