import Foundation
import Testing

@testable import HearthKit

@Suite("Investments, in the frame's words: an old price marked on its row and said once in the footnote")
struct InvestmentsWordsTests {
    private var utc: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }

    private func holdings() throws -> Holdings {
        let reply = try replyDecoder().decode(Reply<Holdings>.self, from: fixture("holdings"))
        guard case .ready(let holdings) = reply.answer else { throw Unready() }
        return holdings
    }

    private struct Unready: Error {}

    private func held(_ symbol: String) throws -> Holdings.Held {
        try #require(holdings().accounts[0].held.first { $0.symbol == symbol })
    }

    @Test("the headline says what its figure is valued at")
    func label() {
        #expect(InvestmentsWords.label(atCost: false) == "Investments you can see, at market value")
        #expect(InvestmentsWords.label(atCost: true) == "Investments you can see, at cost")
    }

    @Test("a row's price is the engine's to the cent, and the day it is of says its age only when old")
    func priceFrom() throws {
        let current = try held("ZQAA")
        #expect(InvestmentsWords.price(current, locale: unitedStates) == "1,234.56")
        #expect(InvestmentsWords.priceFrom(current, locale: unitedStates) == "Oct 14 close")
        #expect(InvestmentsWords.priceFrom(try held("ZQDD"), locale: unitedStates) == "Oct 5 close, 10 days old")
        #expect(InvestmentsWords.priceFrom(try held("ZQEE"), locale: unitedStates) == "Oct 14 close, by hand")
        let none = try held("ZQCC")
        #expect(InvestmentsWords.price(none) == nil)
        #expect(InvestmentsWords.priceFrom(none) == "No price")
        #expect(InvestmentsWords.priceFrom(try held("USD")) == "Held as cash")
    }

    @Test("a row's gain is signed, never one against a value or a cost not known")
    func rowGain() throws {
        #expect(InvestmentsWords.rowGain(try held("ZQAA"), locale: unitedStates) == "+1,172.80")
        #expect(InvestmentsWords.rowGain(try held("ZQCC")) == nil)
        #expect(InvestmentsWords.noGain(try held("ZQCC")) == "No price")
        #expect(InvestmentsWords.noGain(try held("ZQEE")) == "No cost")
        #expect(InvestmentsWords.rowGain(try held("USD")) == nil)
    }

    @Test("the inspector makes a value up from its units and its price")
    func madeOf() throws {
        #expect(
            InvestmentsWords.madeOf(try held("ZQAA"), currency: "USD", locale: unitedStates)
                == "15.000 units at $1,234.56, the Oct 14 close")
        #expect(InvestmentsWords.madeOf(try held("ZQCC"), currency: "USD") == nil)
        #expect(
            InvestmentsWords.source(try held("ZQDD"), currency: "USD", locale: unitedStates)
                == "EODHD: $25.00 for the Oct 5 close, and nothing since. Its value uses that price, 10 days old, so it may be off until a newer one arrives.")
    }

    @Test("the footnote says the prices' day, each holding marked once, what totals leave out, and where prices came from")
    func footnote() throws {
        let holdings = try holdings()
        let lines = InvestmentsWords.footnote(
            holdings, atCost: false, now: holdings.computedAt, calendar: utc, locale: unitedStates)
        #expect(lines.count == 2)
        #expect(lines[0] == "Prices as of the Oct 14 close, except where marked. Figures as of today, 12:00\u{202F}PM.")
        #expect(lines[1].hasPrefix("Zq Copper Miners has no price, so it is in no total. Zq Dune Index's price is 10 days old, so its value may be off."))
        #expect(lines[1].contains("Leaves out 1 holding with no price."))
        #expect(lines[1].hasSuffix("fetched today, 6:00\u{202F}AM."))
        // At cost no price values anything, so no day of one is said.
        let atCost = InvestmentsWords.footnote(
            holdings, atCost: true, now: holdings.computedAt, calendar: utc, locale: unitedStates)
        #expect(atCost[0] == "Figures as of today, 12:00\u{202F}PM.")
    }
}
