"""A joint row of the invented household, and a leave on it with a note of its own, for the
crawls to hold to the rule that a leave is told to the row's reviewers alone and changes no
figure anywhere (docs/review.md, "Leaving a row for the other owner")."""

from datetime import date
from decimal import Decimal

from hearth.native.bridge import Bridge
from hearth.native.common import Decided
from hearth.review.ids import says
from tests.conftest import World, password_of

JOINT_ROW = "joint-leave-1"
JOINT_PAYEE = "Payee Zq Ocelot Joint"
LEAVE_NOTE = "Note Zq Ocelot left for you"
"""The leave's own note: told to Avery and Blake on their desks, and to nobody else at all."""

REVIEWERS = frozenset({"avery", "blake"})
SAID = says("Assets:Zq:Joint", date(2026, 10, 4), Decimal("-61.37"), "USD")


def add_joint_row(world: World) -> None:
    """One unreviewed row on the account Avery and Blake hold together, suggested a category."""
    text = world.ledger.read_text()
    text += (
        f'\n2026-10-04 ! "{JOINT_PAYEE}" ""\n  review-id: "{JOINT_ROW}"\n'
        '  review-group: "Ocelots"\n  model-confidence: 0.5\n'
        "  Assets:Zq:Joint  -61.37 USD\n  Expenses:Jointery\n"
    )
    world.ledger.write_text(text)
    world.recompute()


def leave_it(world: World, by: str = "avery", door: Bridge | None = None) -> str:
    """`by` leaves the joint row for the other owner, with `LEAVE_NOTE`, as the app asks:
    through `door`, a bridge they signed in to already, or a new one. The leave, as `by` is
    told it."""
    if door is None:
        door = Bridge(world.settings, world.bookkeeper, world.clock)
        door.sign_in(by, password_of(by))
    done = door.act("leave", {"row": JOINT_ROW, "says": SAID, "note": LEAVE_NOTE})
    assert isinstance(done, Decided), done
    assert done.outcome.value == "left", done
    assert done.leave is not None
    return done.leave
