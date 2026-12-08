import Testing

@testable import HearthKit

@Suite("Bringing the row returned to into view")
struct RevealingTests {
    @Test("a list returned to on a row brings it into view while it is out of view, and leaves it once in view")
    func returned() {
        var revealing = Revealing()
        revealing.ask(token: 1, chosen: "lot8", row: 140)
        #expect(revealing.stands)
        #expect(revealing.row == 140)
        // Far below what shows: brought to the middle.
        #expect(revealing.centres(rowTop: 3_500, rowBottom: 3_524, shownTop: 0, shownBottom: 300))
        // In view: left where it is.
        #expect(!revealing.centres(rowTop: 3_500, rowBottom: 3_524, shownTop: 3_350, shownBottom: 3_650))
        // Cut at the edge of what shows is not in view.
        #expect(revealing.centres(rowTop: 3_640, rowBottom: 3_664, shownTop: 3_350, shownBottom: 3_650))
    }

    @Test("the reveal stands while the list is laid out again, the row's place following it")
    func laidOutAgain() {
        var revealing = Revealing()
        revealing.ask(token: 1, chosen: "lot8", row: nil)
        // Not among the rows yet: nothing to bring into view.
        #expect(!revealing.centres(rowTop: 0, rowBottom: 24, shownTop: 100, shownBottom: 400))
        revealing.ask(token: 1, chosen: "lot8", row: 140)
        // In view once, then pushed out by what holds the list taking its height: asked again.
        #expect(!revealing.centres(rowTop: 3_500, rowBottom: 3_524, shownTop: 3_350, shownBottom: 3_650))
        #expect(revealing.centres(rowTop: 3_500, rowBottom: 3_524, shownTop: 3_350, shownBottom: 3_480))
        revealing.ask(token: 1, chosen: "lot8", row: 152)
        #expect(revealing.row == 152)
        #expect(revealing.stands)
    }

    @Test("the person moving ends it: another row chosen, or a scroll of their own")
    func personMoves() {
        var revealing = Revealing()
        revealing.ask(token: 1, chosen: "lot8", row: 140)
        revealing.ask(token: 1, chosen: "checking", row: 3)
        #expect(!revealing.stands)
        #expect(!revealing.centres(rowTop: 3_500, rowBottom: 3_524, shownTop: 0, shownBottom: 300))

        revealing.ask(token: 2, chosen: "lot8", row: 140)
        #expect(revealing.stands)
        revealing.end()
        #expect(!revealing.centres(rowTop: 3_500, rowBottom: 3_524, shownTop: 0, shownBottom: 300))
        // Nothing chosen once the reveal ended sets nothing up again until the list is returned to.
        revealing.ask(token: 2, chosen: "lot8", row: 140)
        #expect(!revealing.stands)
    }

    @Test("a list opened on nothing chosen reveals nothing, and an older ask changes nothing")
    func nothing() {
        var revealing = Revealing()
        revealing.ask(token: 1, chosen: nil, row: nil)
        #expect(!revealing.stands)
        revealing.ask(token: 3, chosen: "lot8", row: 140)
        revealing.ask(token: 2, chosen: "checking", row: 3)
        #expect(revealing.chosen == "lot8")
        #expect(revealing.token == 3)
    }
}
