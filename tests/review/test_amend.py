"""Changing a row on the desk: booking it, splitting it and giving it words (docs/editing.md)."""

from decimal import Decimal

import pytest

from hearth.disclosure import Concealed
from hearth.members import MemberId
from hearth.review import desk as desk_module
from hearth.review.decision import REVISED, SET_ASIDE, split
from hearth.review.desk import (
    MOST_PARTS,
    BanksAccount,
    Changed,
    NotAnAmount,
    NotTheirs,
    State,
    TooManyParts,
    TooMuch,
)
from hearth.review.overlay import AMENDED, NOTE, WAS_NARRATION, WAS_PAYEE, reviewed
from hearth.review.pile import PileItem, read_pile
from hearth.review.queue import Confidence, explain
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
    assert split(Decimal("-40"), parts((GIFTS, "-10"), (SHOPPING, "-30")), "USD") is None
    assert split(Decimal("-40"), parts((GIFTS, None), (SHOPPING, None)), "USD") is None
    assert split(Decimal("-40"), parts((GIFTS, "-10"), (SHOPPING, None)), "USD") == (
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


CROSS = """
2026-01-01 open Assets:Alex:Checking
2026-01-01 open Liabilities:Blair:Card
2026-01-01 open Expenses:Gifts
2026-01-25 ! "ALEX PAYS BLAIR'S CARD"
  review-id: "crs0000001"
  review-group: "transfers"
  Assets:Alex:Checking  -50.00 USD
  Liabilities:Blair:Card
"""
"""A row the ledger set aside whose other side is another member's account: Alex's checking
paying Blair's card."""


@pytest.fixture
def cross(desk_for: DeskFactory) -> desk_module.ReviewDesk:
    from beancount import loader

    entries, errors, _ = loader.load_string(CROSS)
    assert errors == []
    return desk_for(ALEX, read_pile(entries))


def test_a_row_whose_other_side_is_another_members_is_changed_by_nobody_but_both(
    cross: desk_module.ReviewDesk,
) -> None:
    """Alex owns the checking side alone: booking the row elsewhere, splitting it, giving it
    words, ruling it out or putting it back would move a posting off Blair's card, or put
    Alex's words on Blair's row, so each is refused as an account not Alex's is."""
    view = cross.item("crs0000001")
    version, says = cross.version("crs0000001"), view.item.says
    for change in (
        {"category": GIFTS},
        {"parts": parts((GIFTS, "-10.00"), (SHOPPING, None))},
        {"words": {"payee": "Zq renamed", "note": "mine"}},
    ):
        with pytest.raises(NotTheirs):
            cross.amend("crs0000001", version=version, says=says, **change)
    with pytest.raises(NotTheirs):
        cross.set_account("crs0000001", GIFTS)
    with pytest.raises(NotTheirs):
        cross.reject("crs0000001")
    with pytest.raises(NotTheirs):
        cross.put_back("crs0000001", version=version, says=says)
    assert cross.version("crs0000001") == version
    # Accepting it exactly as proposed moves nothing off anyone's account.
    accepted = cross.accept("crs0000001", "Liabilities:Blair:Card")
    assert accepted.ruling is not None


def test_a_ruling_on_record_that_would_change_another_members_side_decides_nothing(
    cross: desk_module.ReviewDesk, rulings: RulingStore, clock: object
) -> None:
    """Recorded before the rule, or by any way round the desk: the books never lay it."""
    from datetime import UTC, datetime

    from hearth.review.rulings import Scope

    item = cross.item("crs0000001").item
    for action, account, words in (
        (Action.ACCOUNT, GIFTS, None),
        (Action.WORDS, None, {"note": "Alex's words on Blair's row"}),
        (Action.REJECT, None, None),
    ):
        rulings.record(
            member_id=ALEX,
            scope=Scope.ROW,
            group=None,
            action=action,
            account=account,
            note=None,
            rows={item.review_id: None},
            says={item.review_id: item.says},
            at=datetime(2026, 2, 1, tzinfo=UTC),
            words=words,
        )
        decision = cross.item("crs0000001").decision
        assert decision.state is State.UNREVIEWED
        assert decision.words is None
        # Its reviewer is told why it waits, in Review's words, not that nobody ruled.
        assert decision.reason == SET_ASIDE
        assert explain(cross.item("crs0000001")) == Confidence.SET_ASIDE.value


def test_a_carried_accounts_difference_with_its_bank_is_confirmed_and_changed_nowhere(
    desk_for: DeskFactory,
) -> None:
    """The reconciling entry is the bank's balance less what the books hold: no booking,
    split, words or putting back changes it, only a confirmation of it in Review."""
    from beancount import loader

    from hearth.review.desk import Fixed

    entries, errors, _ = loader.load_string(
        """
2026-01-01 open Assets:Alex:Checking
2026-01-01 open Equity:Ledger-Bank-Difference
2026-01-10 ! "The imported ledger and Zq Bank disagree"
  review-id: "rec0000001"
  review-group: "Where the imported ledger and the bank disagree"
  Assets:Alex:Checking  -8.00 USD
  Equity:Ledger-Bank-Difference
"""
    )
    assert errors == []
    desk = desk_for(ALEX, read_pile(entries))
    version, says = desk.version("rec0000001"), desk.item("rec0000001").item.says
    for change in (
        {"category": GIFTS},
        {"parts": parts((GIFTS, "-1.00"), (SHOPPING, None))},
        {"words": {"note": "why"}},
    ):
        with pytest.raises(Fixed):
            desk.amend("rec0000001", version=version, says=says, **change)
    with pytest.raises(Fixed):
        desk.put_back("rec0000001", version=version, says=says)
    assert desk.version("rec0000001") == version


def test_words_no_file_can_hold_are_refused_and_nothing_is_recorded(
    desk_for: DeskFactory, rulings: RulingStore
) -> None:
    version, says = shown(desk_for, ALEX, "p2p0000001")
    for words in ({"payee": "Zq \ud800"}, {"note": "\udfff"}):
        with pytest.raises(ValueError, match="UTF-8"):
            desk_for(ALEX).amend("p2p0000001", version=version, says=says, words=words)
    with pytest.raises(ValueError, match="at most"):
        desk_for(ALEX).amend(
            "p2p0000001", version=version, says=says, words={"narration": "a\x00b"}
        )
    with pytest.raises(ValueError, match="UTF-8"):
        desk_for(ALEX).set_account("p2p0000001", GIFTS, note="\ud800")
    assert desk_for(ALEX).version("p2p0000001") == version


def test_a_share_is_given_to_the_cent_and_the_rest_takes_what_the_bank_wrote(
    desk_for: DeskFactory,
) -> None:
    """A bank sends 40 for 40.00: the share that takes the rest is exactly what the row leaves,
    so a bank's 1.005 splits into 0.50 and 0.505, never cut to the cent. A share on record is
    laid as it was given, 15.505 among them, so no household loses a decision to an upgrade;
    a new one a member gives is to the cent and no finer (``amounts.typed``), refused at the
    desk as `NotAnAmount`, in the row's currency."""
    assert split(Decimal("-40"), parts((GIFTS, "-15.50"), (SHOPPING, None)), "USD") == (
        (GIFTS, Decimal("-15.50")),
        (SHOPPING, Decimal("-24.50")),
    )
    assert split(Decimal("-40"), parts((GIFTS, "-15.505"), (SHOPPING, None)), "USD") == (
        (GIFTS, Decimal("-15.505")),
        (SHOPPING, Decimal("-24.495")),
    )
    assert split(Decimal("-1.005"), parts((GIFTS, "-0.50"), (SHOPPING, None)), "USD") == (
        (GIFTS, Decimal("-0.50")),
        (SHOPPING, Decimal("-0.505")),
    )
    version, says = shown(desk_for, ALEX, JOINT_ROW)
    for finer in ("-15.505", "-0.00000001", "-1E-9"):
        with pytest.raises(NotAnAmount) as refused:
            desk_for(ALEX).amend(
                JOINT_ROW, version=version, says=says, parts=parts((GIFTS, finer), (SHOPPING, None))
            )
        assert refused.value.currency == "USD"
    assert desk_for(ALEX).version(JOINT_ROW) == version
    # Its value decides, not how it is written: 15.500 is 15.50.
    desk_for(ALEX).amend(
        JOINT_ROW, version=version, says=says, parts=parts((GIFTS, "-15.500"), (SHOPPING, None))
    )


JOINT_ROW = "p2p0000002"
"""-60.00 on the joint checking Alex and Blair own together."""


def split_onto_alexs_own(desk_for: DeskFactory) -> None:
    version, says = shown(desk_for, ALEX, JOINT_ROW)
    desk_for(ALEX).amend(
        JOINT_ROW,
        version=version,
        says=says,
        parts=parts((GIFTS, "-20.00"), ("Assets:Alex:Checking", None)),
    )


def test_a_part_on_one_owners_own_account_is_moved_by_nobody_but_that_owner(
    desk_for: DeskFactory,
) -> None:
    """Alex splits the joint row, part of it to Alex's own checking. Blair owns the joint
    account, not Alex's: booking it elsewhere, splitting it again, ruling it out or putting
    it back would take the part off Alex's account, so each is refused as an account not
    Blair's is. Blair may still give it words, which move nothing."""
    split_onto_alexs_own(desk_for)
    version, says = shown(desk_for, BLAIR, JOINT_ROW)
    blair = desk_for(BLAIR)
    for change in ({"category": SHOPPING}, {"parts": parts((GIFTS, "-1.00"), (SHOPPING, None))}):
        with pytest.raises(NotTheirs):
            blair.amend(JOINT_ROW, version=version, says=says, **change)
    with pytest.raises(NotTheirs):
        blair.set_account(JOINT_ROW, SHOPPING)
    with pytest.raises(NotTheirs):
        blair.reject(JOINT_ROW)
    with pytest.raises(NotTheirs):
        blair.put_back(JOINT_ROW, version=version, says=says)
    blair.amend(JOINT_ROW, version=version, says=says, words={"note": "Blair's note"})
    decision = desk_for(BLAIR).item(JOINT_ROW).decision
    assert [a for a, _ in decision.parts] == [GIFTS, "Assets:Alex:Checking"]
    # Alex, whose part it is, may always change it; then Blair may again.
    version, says = shown(desk_for, ALEX, JOINT_ROW)
    desk_for(ALEX).amend(JOINT_ROW, version=version, says=says, category=GIFTS)
    desk_for(BLAIR).set_account(JOINT_ROW, SHOPPING)
    assert desk_for(ALEX).item(JOINT_ROW).decision.account == SHOPPING


def test_a_part_put_on_ones_own_account_after_the_other_owner_decided_holds_too(
    desk_for: DeskFactory,
) -> None:
    """The other order: Blair books the joint row first, then Alex splits part of it onto
    Alex's own account, which Alex may, owning every account it touches. Then Blair may not
    book it away again."""
    desk_for(BLAIR).set_account(JOINT_ROW, SHOPPING)
    split_onto_alexs_own(desk_for)

    with pytest.raises(NotTheirs):
        desk_for(BLAIR).set_account(JOINT_ROW, GIFTS)
    assert [a for a, _ in desk_for(BLAIR).item(JOINT_ROW).decision.parts] == [
        GIFTS,
        "Assets:Alex:Checking",
    ]


@pytest.mark.parametrize(
    "later", ["account", "reject", "split", "put back", "group accept", "row accept"]
)
def test_a_later_ruling_that_would_move_another_owners_part_decides_nothing(
    desk_for: DeskFactory, rulings: RulingStore, later: str
) -> None:
    """Recorded round the desk, or before this rule: the recompute reads the rulings in the
    order they were made, and one that would replace a decision booking part of the row onto
    an account its author does not own decides nothing; the earlier one stands."""
    from datetime import UTC, datetime

    from hearth.review.rulings import Scope

    split_onto_alexs_own(desk_for)
    item = desk_for(BLAIR).item(JOINT_ROW).item
    kinds = {
        "account": (Scope.ROW, None, Action.ACCOUNT, SHOPPING, (), None, None),
        "reject": (Scope.ROW, None, Action.REJECT, None, (), None, None),
        "split": (
            Scope.ROW,
            None,
            Action.SPLIT,
            None,
            tuple(parts((GIFTS, "-1.00"), (SHOPPING, None))),
            None,
            None,
        ),
        "put back": (
            Scope.ROW,
            None,
            Action.REOPEN,
            None,
            (),
            dict.fromkeys(("payee", "narration", "note")),
            None,
        ),
        "group accept": (Scope.GROUP, item.group, Action.ACCEPT, None, (), None, item.proposed),
        "row accept": (Scope.ROW, None, Action.ACCEPT, None, (), None, item.proposed),
    }
    scope, group, action, account, split_parts, words, accepted = kinds[later]
    rulings.record(
        member_id=BLAIR,
        scope=scope,
        group=group,
        action=action,
        account=account,
        note=None,
        rows={JOINT_ROW: accepted},
        says={JOINT_ROW: item.says},
        at=datetime(2026, 3, 1, tzinfo=UTC),
        parts=split_parts,
        words=words,
    )

    for member in (ALEX, BLAIR):
        decision = desk_for(member).item(JOINT_ROW).decision
        assert decision.state is State.REVIEWED
        assert [a for a, _ in decision.parts] == [GIFTS, "Assets:Alex:Checking"]


def test_a_row_moved_whole_onto_one_owners_own_account_is_moved_back_by_that_owner_alone(
    desk_for: DeskFactory,
) -> None:
    desk_for(ALEX).set_account(JOINT_ROW, "Assets:Alex:Checking")

    with pytest.raises(NotTheirs):
        desk_for(BLAIR).set_account(JOINT_ROW, SHOPPING)
    desk_for(ALEX).set_account(JOINT_ROW, SHOPPING)
    desk_for(BLAIR).set_account(JOINT_ROW, GIFTS)
    assert desk_for(ALEX).item(JOINT_ROW).decision.account == GIFTS


def test_each_owner_takes_back_their_own_and_nobody_is_left_stuck(
    desk_for: DeskFactory,
) -> None:
    """Blair books the joint row, Alex splits part onto Alex's own, Blair takes back Blair's
    booking and Alex takes back the split: each undo is its author's own, needs nothing of
    anyone else's, and the row ends waiting, decided by neither. No admin has any say."""
    blairs = desk_for(BLAIR).set_account(JOINT_ROW, SHOPPING)
    split_onto_alexs_own(desk_for)
    alexs = desk_for(ALEX).item(JOINT_ROW).decision.ruling
    assert alexs is not None

    desk_for(BLAIR).undo(blairs.id)
    assert [a for a, _ in desk_for(BLAIR).item(JOINT_ROW).decision.parts] == [
        GIFTS,
        "Assets:Alex:Checking",
    ]
    desk_for(ALEX).undo(alexs.id)

    decision = desk_for(BLAIR).item(JOINT_ROW).decision
    assert (decision.state, decision.parts) == (State.UNREVIEWED, ())


def test_accepting_a_row_as_proposed_needs_only_its_bank_sides_owner(
    cross: desk_module.ReviewDesk,
) -> None:
    """Alex's row onto Blair's card, accepted as proposed: it moves nothing off Blair's
    account, so it decides the row, at the desk and at the recompute alike."""
    accepted = cross.accept("crs0000001", "Liabilities:Blair:Card")

    assert accepted.ruling is not None
    decision = cross.item("crs0000001").decision
    assert (decision.state, decision.account) == (State.REVIEWED, "Liabilities:Blair:Card")
