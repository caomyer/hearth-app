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

    @Test("every line of the summary the engine's fixture holds leads somewhere")
    func everyLineLeads() throws {
        let summary = try ready("statement_summary", as: StatementSummary.self)
        #expect(summary.asks?.isEmpty == false)
        #expect(summary.lines.allSatisfy { $0.leads?["now"] != nil || $0.now == nil })
    }
}
