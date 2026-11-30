import Foundation
import Testing

@testable import HearthKit

@Suite("What a figure is made of, as the engine writes it beside the figure")
struct LeadTests {
    private func ready<Content: Decodable & Sendable>(_ name: String, as content: Content.Type) throws -> Content {
        let reply = try replyDecoder().decode(Reply<Content>.self, from: fixture(name))
        guard case .ready(let found) = reply.answer else { throw Failure.notReady }
        return found
    }

    private enum Failure: Error { case notReady }

    @Test("a row of the income statement leads to the very ask its rows are, over its days")
    func incomeStatementRow() throws {
        let statement = try ready("income_statement", as: IncomeStatement.self)
        let asks = try #require(statement.asks)
        let total = try #require(statement.expenses.leads?["total"])
        #expect(total == .rows(ask: 9, days: .period, negated: true))
        let asked = try #require(total.journal(asks: asks, period: statement.period))
        #expect(asked["category"] == .text("Expenses"))
        #expect(asked["within"] == .text("statements"))
        #expect(asked["from"] == .text("2026-08-01"))
        #expect(asked["to"] == .text("2026-10-15"))
        // A cell is the same rows over its own column's days.
        let cells = try #require(statement.expenses.leads?["cells"])
        let first = try #require(statement.columns.first)
        let cell = try #require(cells.journal(asks: asks, period: statement.period, column: (first.from, first.to)))
        #expect(cell["from"] == .text(first.from.iso))
        #expect(cell["to"] == .text(first.to.iso))
    }

    @Test("the journal sends a figure's ask as the lead names it, adding only the window")
    func journalSendsTheAsk() throws {
        let ask: Given = ["category": .text("Expenses:Bonsai"), "within": .text("statements")]
        let rows = JournalFilter.StatementRows(label: "Bonsai", categories: ["Expenses:Bonsai"], ask: ask)
        let filter = JournalFilter(
            period: .range(from: Day(year: 2026, month: 8, day: 1), to: Day(year: 2026, month: 8, day: 31)),
            statement: rows)
        let given = filter.given(offset: 0, limit: 100)
        #expect(given["category"] == .text("Expenses:Bonsai"))
        #expect(given["within"] == .text("statements"))
        // Never the categories the app would otherwise have named.
        #expect(given["categories"] == nil)
        #expect(given["from"] == .text("2026-08-01"))
    }

    @Test("a figure's rows say first what they are of, with their count and their sum")
    func rowsSayWhatTheyAreOf() {
        let locale = Locale(identifier: "en_US")
        let said = LeadWords.rows(
            of: "Groceries", from: Day(year: 2026, month: 3, day: 1), to: Day(year: 2026, month: 3, day: 31),
            total: 14, sum: money("-557.57"), locale: locale)
        #expect(said.hasPrefix("Groceries, "))
        #expect(said.contains(": 14 transactions, "))
        #expect(said.hasSuffix("557.57"))
        let one = LeadWords.rows(
            of: "Tax", from: Day(year: 2026, month: 3, day: 1), to: Day(year: 2026, month: 3, day: 31),
            total: 1, sum: nil, locale: locale)
        #expect(one.hasSuffix(": 1 transaction"))
    }

    @Test("a balance says first what it is, from what its account opened with")
    func balanceSaysWhatItIs() {
        let locale = Locale(identifier: "en_US")
        let opened = AccountPage.Opening(day: Day(year: 2026, month: 9, day: 24), value: money("1215.58"))
        let on = JournalFilter.BalanceOn(
            account: "Everyday checking", day: Day(year: 2026, month: 9, day: 30), figure: money("2835.00"),
            opening: opened)
        let said = LeadWords.balance(on, total: 14, currency: "USD", locale: locale)
        #expect(said == "Everyday checking on Sep 30, 2026: $2,835.00, from 14 transactions since its money stood at $1,215.58 on Sep 24, 2026")
        let changed = JournalFilter.BalanceOn(
            account: "Zq wallet", day: Day(year: 2026, month: 6, day: 30), figure: money("1074.00"),
            opening: AccountPage.Opening(day: Day(year: 2026, month: 1, day: 2), value: money("1000.00")),
            exchanged: money("2.00"))
        #expect(LeadWords.balance(changed, total: 3, currency: "USD", locale: locale) == "Zq wallet on Jun 30, 2026: $1,074.00, from 3 transactions since its money stood at $1,000.00 on Jan 2, 2026, and $2.00 from changing money, which no transaction holds")
        let counted = JournalFilter.BalanceOn(
            account: "Cash", day: Day(year: 2026, month: 10, day: 3), figure: money("90.00"),
            opening: AccountPage.Opening(day: Day(year: 2026, month: 9, day: 30), value: money("100.00"), since: "count"))
        #expect(LeadWords.balance(counted, total: 1, currency: "USD", locale: locale).hasSuffix(
            "from 1 transaction since it was first counted at $100.00 on Sep 30, 2026"))
    }

    @Test("a balance's days removed, its journal is no longer of the balance")
    func balanceGoesWithItsDays() {
        var filter = JournalFilter(period: .range(from: Day(year: 2026, month: 9, day: 24), to: Day(year: 2026, month: 9, day: 30)))
        filter.balance = JournalFilter.BalanceOn(
            account: "Everyday checking", day: Day(year: 2026, month: 9, day: 30), figure: money("2835.00"), opening: nil)
        let removed = filter.removing(.period(filter.period))
        #expect(removed.balance == nil)
        #expect(removed.period == .yearToDate)
    }

    @Test("every line of the summary the engine's fixture holds leads somewhere")
    func everyLineLeads() throws {
        let summary = try ready("statement_summary", as: StatementSummary.self)
        #expect(summary.asks?.isEmpty == false)
        #expect(summary.lines.allSatisfy { $0.leads?["now"] != nil || $0.now == nil })
    }
}
