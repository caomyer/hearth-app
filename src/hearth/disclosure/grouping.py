"""How categories are grouped wherever a screen groups them: in three sections by their
root and kind, and within each in the groups members made or, failing that, guessed from the
ledger's tree, in the order members put them (``hearth.catalogue``). Display alone: one
reading, shared by Categories, Spending and the income statement, so a group is the same
group, of the same categories, on every screen."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum

from hearth.catalogue import FAR, GROUP_ID, Catalogue, Subject
from hearth.categories import Kind
from hearth.names import readable

__all__ = ["SECTION_OF", "Placed", "Sections", "group_label", "group_of", "placed", "placed_in"]


class Sections(StrEnum):
    """The three fixed sections every category is in, by its root and kind, never stored."""

    SPENDING = "spending"
    INCOME = "income"
    NOT_SPENDING = "not_spending"
    """Expenses of kind tax and of kind not spending: money out that is not spending."""

    @property
    def label(self) -> str:
        return LABELS[self]


LABELS = {
    Sections.SPENDING: "Spending",
    Sections.INCOME: "Income",
    Sections.NOT_SPENDING: "Not counted as spending",
}

SECTION_OF = {
    Kind.SPENDING: Sections.SPENDING,
    Kind.PAY: Sections.INCOME,
    Kind.INVESTMENT_INCOME: Sections.INCOME,
    Kind.OTHER_INCOME: Sections.INCOME,
    Kind.TAX: Sections.NOT_SPENDING,
    Kind.NOT_SPENDING: Sections.NOT_SPENDING,
}


def group_of(name: str, among: Iterable[str]) -> str | None:
    """The group `name` is guessed to be in: the first part of its name below its root, its
    branch, where the name goes deeper than that or another of `among` is beneath it;
    otherwise none. "Expenses:Food:Dining" is in "Expenses:Food", and so is "Expenses:Food"
    when "Expenses:Food:Dining" is among them; "Expenses:Groceries" alone is in none."""
    parts = name.split(":")
    if len(parts) > 2:
        return ":".join(parts[:2])
    if len(parts) == 2 and any(other.startswith(f"{name}:") for other in among):
        return name
    return None


def placed_in(
    name: str, section: Sections, among: Iterable[str], catalogue: Catalogue
) -> str | None:
    """The group `name` is in: the made group of its section a member put it in; none where
    a member said none; and otherwise its guess (`group_of`). A branch of the ledger's tree is
    only ever a guess, so a group a viewer is shown is one their own categories are in."""
    chosen = catalogue.group(name)
    if chosen == "":
        return None
    if chosen in catalogue.made_groups and catalogue.section(chosen) == section.value:
        return chosen
    return group_of(name, among)


def group_label(key: str | None, catalogue: Catalogue) -> str | None:
    if key is None:
        return None
    return catalogue.group_label(key) or readable(key.split(":", 1)[-1])


@dataclass(frozen=True, slots=True)
class Placed:
    """One group of a section, its categories in order: a made group's id, a branch, or no
    name for none."""

    section: Sections
    key: str | None
    label: str | None
    made: bool
    names: tuple[str, ...]


def placed(
    names: Iterable[str],
    kind: Callable[[str], Kind],
    catalogue: Catalogue,
    sections: Iterable[Sections] = tuple(Sections),
) -> tuple[Placed, ...]:
    """`names` in `sections`, each in its group, groups and categories in the order members
    put them, then in the order of their first category and by ledger name; a group members
    made of a section is there, empty or not."""
    by_section: dict[Sections, list[str]] = {section: [] for section in sections}
    for name in sorted(set(names)):
        section = SECTION_OF[kind(name)]
        if section in by_section:
            by_section[section].append(name)
    found: list[Placed] = []
    for section, among in by_section.items():
        grouped: dict[str | None, list[str]] = {}
        for name in among:
            grouped.setdefault(placed_in(name, section, among, catalogue), []).append(name)
        for made in catalogue.made_groups:
            if catalogue.section(made) == section.value:
                grouped.setdefault(made, [])
        first = {key: i for i, key in enumerate(grouped)}

        def order(key: str | None, first: dict[str | None, int] = first) -> tuple[int, int, str]:
            at = catalogue.position(Subject.GROUP, key) if key is not None else None
            return (FAR + 1 if at is None else at, first[key], key or "")

        def inside(name: str) -> tuple[int, str]:
            at = catalogue.position(Subject.CATEGORY, name)
            return (FAR + 1 if at is None else at, name)

        found += [
            Placed(
                section,
                key,
                group_label(key, catalogue),
                key is not None and GROUP_ID.fullmatch(key) is not None,
                tuple(sorted(grouped[key], key=inside)),
            )
            for key in sorted(grouped, key=order)
        ]
    return tuple(found)
