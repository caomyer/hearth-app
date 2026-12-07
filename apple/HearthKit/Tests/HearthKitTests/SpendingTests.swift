import Foundation
import Testing

@testable import HearthKit

@Suite("Spending, as the engine answers it and the screen says it")
struct SpendingTests {
    private var utc: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }

    private struct Unready: Error {}

    private func answer() throws -> Spending {
        let reply = try replyDecoder().decode(Reply<Spending>.self, from: fixture("spending"))
        guard case .ready(let spending) = reply.answer else { throw Unready() }
        return spending
    }

    @Test("the fixture the engine's own tests check is the one the app reads")
    func fixtureShape() throws {
        let spending = try answer()
        #expect(spending.month == "2026-10")
        #expect(spending.soFar)
        #expect(spending.through == 20)
        #expect(spending.spending == money("1248.09"))
        #expect(spending.saved == money("2551.91"))
        #expect(spending.payLabel == "Pay before tax")
        #expect(spending.usual.months == 9)
        #expect(spending.usual.byDay == money("1125.75"))
        #expect(spending.categories.map(\.label) == ["Dining", "Groceries", "Home"])
        #expect(spending.categories.map(\.depth) == [2, 2, 1])
        #expect(spending.columns.count == 12)
        #expect(spending.columns.last?.partial == true)
        #expect(spending.notCounted.map(\.key) == ["tax", "not_spending", "moved", "unplaced"])
        #expect(spending.scope.without == ["Blake"])
        // Every lead names an ask the answer holds.
        let dining = try #require(spending.categories.first)
        let ask = try #require(spending.journal(dining.leads?["amount"]))
        #expect(ask["from"] == .text("2026-10-01"))
        #expect(ask["to"] == .text("2026-10-20"))
    }

    @Test("the month is set against the usual by this day, and a month with no usual says so")
    func comparison() throws {
        let spending = try answer()
        let said = SpendingWords.comparison(spending, locale: unitedStates)
        #expect(said.change == "More than usual")
        #expect(said.against == "by this day, usual $1,126")
        #expect(SpendingWords.usualByDay(spending, locale: unitedStates) == "Usual by Oct 20: $1,126")
        #expect(SpendingWords.spent(spending, locale: unitedStates) == "Spent, Oct 1 to Oct 20")
    }

    @Test("a share is a whole percent, and a line not counted says its rows and what it leaves out")
    func lines() throws {
        let spending = try answer()
        #expect(SpendingWords.share(spending.categories[0].share, locale: unitedStates) == "4%")
        let moved = try #require(spending.notCounted.first { $0.key == "moved" })
        #expect(SpendingWords.rows(moved) == "2 moved")
        #expect(SpendingWords.leftOut(moved) == "1 in EUR not counted")
        #expect(
            SpendingWords.categorySub(spending.categories[0], currency: "USD", locale: unitedStates)
                == "2 transactions \u{00B7} usual month $31")
    }

    @Test("the footnote says when, what waits in Review, whose accounts it is without and what no total holds")
    func footnote() throws {
        let spending = try answer()
        let said = SpendingWords.footnote(spending, now: spending.computedAt, calendar: utc, locale: unitedStates)
        #expect(said.map(\.text) == [
            "Figures as of today, 7:00\u{202F}PM.",
            "2 transactions not reviewed yet, $12 of this month's spending.",
            "Without Blake's accounts.",
            "1 transaction with no category yet, $23, in no total until placed.",
        ])
        #expect(said.map(\.kind) == [.asOf, .caveat, .caveat, .caveat])
    }
}
