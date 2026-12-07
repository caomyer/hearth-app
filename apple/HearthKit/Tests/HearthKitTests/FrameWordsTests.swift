import Foundation
import Testing

@testable import HearthKit

@Suite("The frame every screen shares, in words")
struct FrameWordsTests {
    private var utc: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }

    private func overview() throws -> Overview {
        let reply = try replyDecoder().decode(Reply<Overview>.self, from: fixture("overview"))
        guard case .ready(let overview) = reply.answer else { throw Unready() }
        return overview
    }

    private struct Unready: Error {}

    @Test("a change says its word before its amount, without an arrow, and a change too small to write is none")
    func change() {
        #expect(FrameWords.change(money("12710.74"), currency: "USD", locale: unitedStates) == "Up $12,711")
        #expect(FrameWords.change(money("-1204.50"), currency: "USD", locale: unitedStates) == "Down $1,205")
        #expect(FrameWords.change(money("0.40"), currency: "USD", locale: unitedStates) == "No change")
    }

    @Test("the month so far is its first day to the books' own")
    func monthSoFar() {
        let asOf = Day(year: 2026, month: 11, day: 20)
        #expect(FrameWords.monthSoFar(asOf, locale: unitedStates) == "Nov 1 to Nov 20, 2026")
        #expect(FrameWords.monthStart(asOf, locale: unitedStates) == "Nov 1")
        #expect(FrameWords.monthName(asOf, locale: unitedStates) == "November")
    }

    @Test("net worth beside its heading says whose, the day, and what it leaves out, as its label does")
    func netWorthSub() throws {
        let worth = try overview().netWorth
        #expect(
            FrameWords.netWorthSub(worth, asOf: Day(year: 2026, month: 10, day: 15), locale: unitedStates)
                == "Household, Oct 15, with Blake's shared total, without Joint accounts")
    }

    @Test("Home's footnote says when, the prices' age, what waits in Review, tax, and what no total holds, each the engine's own amount")
    func homeFootnote() throws {
        let overview = try overview()
        let said = FrameWords.homeFootnote(
            overview, withTax: false, now: overview.computedAt, calendar: utc, locale: unitedStates)
        #expect(said.map(\.text) == [
            "Figures as of today, 12:00\u{202F}PM, prices from Oct 14.",
            "One price is older.",
            "14 transactions not reviewed yet, $1,120 of October's spending in accounts you alone own.",
            "$910 of tax is not counted as spending, $300 of it not yet reviewed.",
            "3 transactions of $41 are in no spending total until placed in Review.",
            "$500 booked as not spending is not counted as spending.",
        ])
        // The moment may give way, and what only explains; what a figure rests on never.
        #expect(said.map(\.kind) == [.asOf, .caveat, .caveat, .caveat, .caveat, .explains])
        #expect(said.first?.identifier == "overview.freshness")
        // Counted as spending, tax is in the figure and said nowhere apart.
        let taxed = FrameWords.homeFootnote(
            overview, withTax: true, now: overview.computedAt, calendar: utc, locale: unitedStates)
        #expect(taxed[2].text == "14 transactions not reviewed yet, $1,420 of October's spending and tax in accounts you alone own.")
    }
}
