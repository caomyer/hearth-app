"""Whose money a screen shows: the choices a viewer is offered, and what each narrows to.

A viewer is offered everything they may see, and each part of the household their statements
read in full (`statements.scope`, decided by ``access.may_read_statements`` through the gate):
their own accounts, each joint set, and another member's only where that member shares every
facet. A part seen only in total, or through some facets alone, is never a choice. So every
choice is made from what the viewer's statements already tell them, and nothing anyone keeps
private changes them (``docs/native.md``, "Whose money").

A choice other than everything is one part, and a narrowed view is the viewer's view with its
household's parts cut to that part before any figure is worked out (`Disclosure.narrowed`, the
one place a narrowing is made).
"""

from dataclasses import dataclass
from enum import StrEnum

from hearth.disclosure.common import Household, PartRef
from hearth.disclosure.statements import scope
from hearth.figures import Part
from hearth.members import MemberId

ALL = "all"
"""The key of the choice that narrows nothing."""

EVERYTHING = "Everything I can see"
MINE = "Mine"
JOINT = "Joint"


class Kind(StrEnum):
    ALL = "all"
    YOURS = "yours"
    JOINT = "joint"
    MEMBER = "member"


@dataclass(frozen=True, slots=True)
class Choice:
    """One choice of whose money to show. `key` is what it is told by, as a token of the
    viewer's own (``hearth.told``): `ALL`, or its part's owners, never told as they are."""

    key: str
    label: str
    kind: Kind
    owners: frozenset[MemberId] | None
    """The part it narrows to; None for everything."""

    @property
    def narrows(self) -> bool:
        return self.owners is not None


EVERY = Choice(ALL, EVERYTHING, Kind.ALL, None)


def choices(h: Household) -> tuple[Choice, ...]:
    """The viewer's choices, `h` being the whole household as they may see it: everything,
    then their own part, the joint sets they are in, and each other part they read in full,
    each in household order. Only parts with accounts, as the statements read them."""
    viewer = h.viewer.id
    parts = scope(h).parts
    own = [p for p in parts if p.owners == frozenset({viewer})]
    theirs = [p for p in parts if p.is_joint and viewer in p.owners]
    others = [p for p in parts if viewer not in p.owners and not p.is_joint]
    apart = [p for p in parts if viewer not in p.owners and p.is_joint]
    found = [EVERY]
    found += [_choice(p, MINE, Kind.YOURS) for p in own]
    found += [_choice(p, _joint(h, p, len(theirs) > 1), Kind.JOINT) for p in theirs]
    found += [_choice(p, _theirs(h.part_ref(p)), Kind.MEMBER) for p in others]
    found += [_choice(p, _apart(h.part_ref(p)), Kind.JOINT) for p in apart]
    return tuple(found)


def _choice(part: Part, label: str, kind: Kind) -> Choice:
    key = ",".join(str(int(m)) for m in sorted(part.owners))
    return Choice(key, label, kind, part.owners)


def _joint(h: Household, part: Part, several: bool) -> str:
    if not several:
        return JOINT
    others = [o.display_name for o in h.part_ref(part).owners if o.username != h.viewer.username]
    return f"{JOINT} with {_names(others)}"


def _theirs(ref: PartRef) -> str:
    return f"{ref.owners[0].display_name}\N{RIGHT SINGLE QUOTATION MARK}s"


def _apart(ref: PartRef) -> str:
    return f"{ref.owner_names}, joint"


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
