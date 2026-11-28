"""Changing a row on the desk: booking it, splitting it and giving it words (docs/editing.md)."""

from decimal import Decimal

import pytest

from hearth.disclosure import Concealed
from hearth.members import MemberId
from hearth.review import desk as desk_module
from hearth.review.decision import REVISED, split
from hearth.review.desk import (
    MOST_PARTS,
    BanksAccount,
    Changed,
    NotTheirs,
    State,
    TooManyParts,
    TooMuch,
)
from hearth.review.overlay import AMENDED, NOTE, WAS_NARRATION, WAS_PAYEE, reviewed
from hearth.review.pile import PileItem, read_pile
from hearth.review.rulings import Action, Part, RulingStore
from tests.review.conftest import ALEX, BLAIR, PILE, DeskFactory

GIFTS, SHOPPING = "Expenses:Gifts", "Expenses:Shopping"


def shown(desk_for: DeskFactory, member: MemberId, review_id: str) -> tuple[int, str]:
    desk = desk_for(member)
    return desk.version(review_id), desk.item(review_id).item.says


def parts(*shares: tuple[str, str | None]) -> list[Part]:
    return [Part(a, None if n is None else Decimal(n), "USD") for a, n in shares]


def test_a_split_books_the_row_across_its_parts_and_the_rest(desk_for: DeskFactory) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")

    desk_for(ALEX).amend(
        "p2p0000001",
        version=version,
        says=says,
        parts=parts((GIFTS, "-15.00"), (SHOPPING, None)),
    )

    decision = desk_for(ALEX).item("p2p0000001").decision
    assert decision.state is State.REVIEWED
    assert decision.parts == ((GIFTS, Decimal("-15.00")), (SHOPPING, Decimal("-25.00")))
    assert sum(share for _, share in decision.parts) == Decimal("-40.00")


def test_the_books_lay_a_split_as_postings_that_add_up_to_the_banks_row(
    desk_for: DeskFactory, pile: list[PileItem]
) -> None:
    from beancount import loader
    from beancount.core.data import Transaction

    version, says = shown(desk_for, ALEX, "p2p0000001")
    desk_for(ALEX).amend(
        "p2p0000001",
        version=version,
        says=says,
        parts=parts((GIFTS, "-15.00"), (SHOPPING, None)),
        words={"payee": "Zq Sibling", "note": "Half a birthday present"},
    )
    decisions = {v.item.review_id: v.decision for v in desk_for(ALEX).items()}
    entries, _, _ = loader.load_string(PILE)

    laid = [
        e
        for e in reviewed(entries, decisions)
        if isinstance(e, Transaction) and e.meta.get("review-id") == "p2p0000001"
    ]

    (row,) = laid
    assert row.flag == "*"
    assert [(p.account, p.units and p.units.number) for p in row.postings] == [
        ("Assets:Alex:Checking", Decimal("-40.00")),
        (GIFTS, Decimal("15.00")),
        (SHOPPING, Decimal("25.00")),
    ]
    assert row.payee == "Zq Sibling"
    assert row.meta[WAS_PAYEE] == ""
    assert row.meta[NOTE] == "Half a birthday present"
    assert row.meta[AMENDED].isdigit()
    assert WAS_NARRATION not in row.meta


@pytest.mark.parametrize(
    "shares",
    [
        ((GIFTS, "-40.00"), (SHOPPING, None)),  # leaves nothing for the rest
        ((GIFTS, "-50.00"), (SHOPPING, None)),  # more than the row
        ((GIFTS, "5.00"), (SHOPPING, None)),  # the other way
        ((GIFTS, "0"), (SHOPPING, None)),  # nothing
    ],
)
def test_parts_that_do_not_leave_a_share_for_the_rest_are_refused(
    desk_for: DeskFactory, shares: tuple[tuple[str, str | None], ...]
) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")

    with pytest.raises(TooMuch):
        desk_for(ALEX).amend("p2p0000001", version=version, says=says, parts=parts(*shares))

    assert desk_for(ALEX).version("p2p0000001") == version


def test_a_split_has_one_part_that_takes_the_rest_and_at_most_twenty() -> None:
    assert split(Decimal("-40"), parts((GIFTS, "-10"), (SHOPPING, "-30"))) is None
    assert split(Decimal("-40"), parts((GIFTS, None), (SHOPPING, None))) is None
    assert split(Decimal("-40"), parts((GIFTS, "-10"), (SHOPPING, None))) == (
        (GIFTS, Decimal("-10")),
        (SHOPPING, Decimal("-30")),
    )


def test_a_split_of_too_many_parts_or_of_one_is_refused(desk_for: DeskFactory) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")
    many = parts(*[(GIFTS, "-0.01")] * MOST_PARTS, (SHOPPING, None))

    with pytest.raises(TooManyParts):
        desk_for(ALEX).amend("p2p0000001", version=version, says=says, parts=many)
    with pytest.raises(ValueError, match="two parts or more"):
        desk_for(ALEX).amend("p2p0000001", version=version, says=says, parts=parts((GIFTS, None)))


def test_a_part_goes_only_where_a_row_may_be_moved(desk_for: DeskFactory) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")
    for account in ("Liabilities:Blair:Card", "Assets:Unclaimed:Savings", "Equity:Zq:Anything"):
        with pytest.raises(NotTheirs):
            desk_for(ALEX).amend(
                "p2p0000001",
                version=version,
                says=says,
                parts=parts((GIFTS, "-1.00"), (account, None)),
            )
    assert desk_for(ALEX).version("p2p0000001") == version


def test_a_part_never_goes_into_an_account_whose_balance_its_bank_reports(
    desk_for: DeskFactory, pile: list[PileItem], rulings: RulingStore, clock: object
) -> None:
    from tests.review.conftest import ACCOUNTS, OPENED, owners_of_all, owners_only

    desk = desk_module.ReviewDesk(
        ALEX,
        pile=pile,
        accounts=ACCOUNTS,
        rulings=rulings,
        may_review=owners_only,
        opened=OPENED,
        may_move_to=lambda owners: ALEX in owners,
        clock=clock,  # type: ignore[arg-type]
        banks={"Assets:Joint:Checking"},
        may_amend=owners_of_all,
    )
    version, says = desk.version("p2p0000001"), desk.item("p2p0000001").item.says

    with pytest.raises(BanksAccount):
        desk.amend(
            "p2p0000001",
            version=version,
            says=says,
            parts=parts((GIFTS, "-1.00"), ("Assets:Joint:Checking", None)),
        )


def test_a_split_onto_an_account_carried_since_decides_nothing(
    desk_for: DeskFactory, pile: list[PileItem], rulings: RulingStore, clock: object
) -> None:
    """Recorded while the account took a moved row, then the account was carried on from the
    imported ledger: the books never lay the part there, and the row waits, saying why."""
    from hearth.review.decision import KEPT_OFF, guarded

    version, says = shown(desk_for, ALEX, "p2p0000001")
    desk_for(ALEX).amend(
        "p2p0000001",
        version=version,
        says=says,
        parts=parts((GIFTS, "-1.00"), ("Assets:Joint:Checking", None)),
        words={"note": "kept"},
    )
    view = desk_for(ALEX).item("p2p0000001")

    kept = guarded(view.item, view.decision, {"Assets:Joint:Checking"})

    assert (kept.state, kept.reason, kept.parts) == (State.UNREVIEWED, KEPT_OFF, ())
    assert kept.words == {"note": "kept"}


def test_a_bank_revising_the_row_unbinds_its_split_and_its_words(
    desk_for: DeskFactory, rulings: RulingStore
) -> None:
    from beancount import loader

    version, says = shown(desk_for, ALEX, "p2p0000001")
    desk_for(ALEX).amend(
        "p2p0000001",
        version=version,
        says=says,
        parts=parts((GIFTS, "-15.00"), (SHOPPING, None)),
        words={"payee": "Zq Sibling"},
    )
    revised = PILE.replace("Assets:Alex:Checking  -40.00 USD", "Assets:Alex:Checking  -45.00 USD")
    entries, errors, _ = loader.load_string(revised)
    assert errors == []

    decision = desk_for(ALEX, read_pile(entries)).item("p2p0000001").decision

    assert (decision.state, decision.reason, decision.parts) == (State.UNREVIEWED, REVISED, ())
    assert decision.words is None


def test_a_category_reviews_the_row_and_keeps_its_words(desk_for: DeskFactory) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")

    ruling = desk_for(ALEX).amend(
        "p2p0000001", version=version, says=says, category=SHOPPING, words={"note": "a gift"}
    )

    decision = desk_for(ALEX).item("p2p0000001").decision
    assert (decision.state, decision.account) == (State.REVIEWED, SHOPPING)
    assert (decision.words, decision.worded) == ({"note": "a gift"}, ruling)


def test_saving_words_alone_accepts_the_row_as_shown_while_that_is_the_rule(
    desk_for: DeskFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")

    ruling = desk_for(ALEX).amend(
        "p2p0000001", version=version, says=says, words={"narration": "Zq present"}
    )

    assert ruling.action is Action.ACCEPT
    decision = desk_for(ALEX).item("p2p0000001").decision
    assert (decision.state, decision.account) == (State.REVIEWED, GIFTS)
    # The owner's open question 1, flipped: words alone then review nothing.
    monkeypatch.setattr(desk_module, "SAVING_REVIEWS", False)
    version, says = shown(desk_for, ALEX, "pay0000001")
    ruling = desk_for(ALEX).amend("pay0000001", version=version, says=says, words={"note": "x"})
    assert ruling.action is Action.WORDS
    decision = desk_for(ALEX).item("pay0000001").decision
    assert decision.state is State.UNREVIEWED
    assert decision.words == {"note": "x"}


def test_words_teach_nothing_and_review_nothing_on_a_reviewed_row(
    desk_for: DeskFactory,
) -> None:
    desk_for(ALEX).set_account("p2p0000001", SHOPPING)
    version, says = shown(desk_for, ALEX, "p2p0000001")

    desk_for(ALEX).amend("p2p0000001", version=version, says=says, words={"payee": "Zq Shop"})

    decision = desk_for(ALEX).item("p2p0000001").decision
    assert (decision.state, decision.account) == (State.REVIEWED, SHOPPING)
    assert decision.words == {"payee": "Zq Shop"}


def test_a_save_made_from_a_row_as_it_was_shown_is_refused_once_it_changed(
    desk_for: DeskFactory,
) -> None:
    """Alex and Blair both open the joint row; Blair saves first, so Alex's save is of a row
    no longer as Alex saw it, and nothing of it is kept."""
    version, says = shown(desk_for, ALEX, "p2p0000002")
    desk_for(BLAIR).amend("p2p0000002", version=version, says=says, category=SHOPPING)

    with pytest.raises(Changed):
        desk_for(ALEX).amend("p2p0000002", version=version, says=says, category=GIFTS)
    with pytest.raises(Changed):
        desk_for(ALEX).amend("p2p0000002", version=version + 1, says="0" * 10, category=GIFTS)

    for member in (ALEX, BLAIR):
        decision = desk_for(member).item("p2p0000002").decision
        assert decision.account == SHOPPING
    # Shown again, as it now is, Alex's save holds for both.
    version, says = shown(desk_for, ALEX, "p2p0000002")
    desk_for(ALEX).amend("p2p0000002", version=version, says=says, category=GIFTS)
    assert desk_for(BLAIR).item("p2p0000002").decision.account == GIFTS


def test_another_members_row_or_none_is_concealed_for_every_change(
    desk_for: DeskFactory,
) -> None:
    for review_id in ("p2p0000003", "orp0000001", "nothing000"):
        for change in (
            {"category": GIFTS},
            {"parts": parts((GIFTS, "-1.00"), (SHOPPING, None))},
            {"words": {"note": "x"}},
        ):
            with pytest.raises(Concealed):
                desk_for(ALEX).amend(review_id, version=0, says="x", **change)
        with pytest.raises(Concealed):
            desk_for(ALEX).put_back(review_id, version=0, says="x")


def test_putting_a_row_back_returns_it_to_its_suggestion_and_its_own_words(
    desk_for: DeskFactory,
) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")
    desk_for(ALEX).amend(
        "p2p0000001",
        version=version,
        says=says,
        parts=parts((GIFTS, "-15.00"), (SHOPPING, None)),
        words={"payee": "Zq Sibling"},
    )
    version, says = shown(desk_for, ALEX, "p2p0000001")

    back = desk_for(ALEX).put_back("p2p0000001", version=version, says=says)

    decision = desk_for(ALEX).item("p2p0000001").decision
    assert (decision.state, decision.parts) == (State.UNREVIEWED, ())
    assert decision.words == {"payee": None, "narration": None, "note": None}
    # And Undo takes the putting back back, to the split as it was.
    desk_for(ALEX).undo(back.id)
    decision = desk_for(ALEX).item("p2p0000001").decision
    assert decision.parts == ((GIFTS, Decimal("-15.00")), (SHOPPING, Decimal("-25.00")))


def test_undo_takes_a_whole_amendment_back(desk_for: DeskFactory) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")
    ruling = desk_for(ALEX).amend(
        "p2p0000001",
        version=version,
        says=says,
        parts=parts((GIFTS, "-15.00"), (SHOPPING, None)),
        words={"payee": "Zq Sibling"},
    )

    desk_for(ALEX).undo(ruling.id)

    decision = desk_for(ALEX).item("p2p0000001").decision
    assert (decision.state, decision.parts, decision.words) == (State.UNREVIEWED, (), None)


def test_words_are_kept_as_given_and_an_empty_one_is_none(desk_for: DeskFactory) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")
    with pytest.raises(ValueError, match="at most"):
        desk_for(ALEX).amend("p2p0000001", version=version, says=says, words={"payee": "x" * 201})
    with pytest.raises(ValueError, match="words are"):
        desk_for(ALEX).amend("p2p0000001", version=version, says=says, words={"amount": "1"})

    desk_for(ALEX).amend(
        "p2p0000001", version=version, says=says, category=GIFTS, words={"payee": "", "note": "n"}
    )

    assert desk_for(ALEX).item("p2p0000001").decision.words == {"payee": None, "note": "n"}


def test_a_part_onto_a_category_the_books_close_before_its_day_is_set_aside(
    desk_for: DeskFactory,
) -> None:
    """A ledger imported since closes one part's category: the books never lay the split,
    which would fail the recompute, and the row waits, its words standing."""
    from hearth.review.decision import NOT_OPEN, postable
    from tests.review.conftest import OPENED

    version, says = shown(desk_for, ALEX, "p2p0000001")
    desk_for(ALEX).amend(
        "p2p0000001",
        version=version,
        says=says,
        parts=parts((GIFTS, "-15.00"), (SHOPPING, None)),
        words={"note": "kept"},
    )
    view = desk_for(ALEX).item("p2p0000001")
    opens = {a: (opened, None, None) for a, (opened, _) in OPENED.items()}
    closing = {**opens, SHOPPING: (OPENED[SHOPPING][0], view.item.date.replace(day=1), None)}

    assert postable(view.item, view.decision, opens) == view.decision
    kept = postable(view.item, view.decision, closing)
    assert (kept.state, kept.reason, kept.parts, kept.words) == (
        State.UNREVIEWED,
        NOT_OPEN,
        (),
        {"note": "kept"},
    )


def test_words_on_a_row_nobody_reviewed_are_in_the_books_and_it_stays_flagged(
    desk_for: DeskFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from beancount import loader
    from beancount.core.data import Transaction

    monkeypatch.setattr(desk_module, "SAVING_REVIEWS", False)
    version, says = shown(desk_for, ALEX, "p2p0000001")
    desk_for(ALEX).amend(
        "p2p0000001", version=version, says=says, words={"narration": "Zq present"}
    )
    decisions = {v.item.review_id: v.decision for v in desk_for(ALEX).items()}
    entries, _, _ = loader.load_string(PILE)

    (row,) = [
        e
        for e in reviewed(entries, decisions)
        if isinstance(e, Transaction) and e.meta.get("review-id") == "p2p0000001"
    ]

    assert (row.flag, row.narration, row.meta[WAS_NARRATION]) == ("!", "Zq present", "P2P TRANSFER")
    assert [p.account for p in row.postings] == ["Assets:Alex:Checking", GIFTS]
