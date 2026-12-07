import Foundation
import Testing

@testable import HearthKit

/// Answers each screen from its own list, the last standing for every later ask, and saves
/// every act.
private actor ByScreen: Acting {
    private var answers: [String: [String]]
    private(set) var asked: [String] = []

    init(_ answers: [String: [String]]) {
        self.answers = answers
    }

    func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> Answer<Content> {
        asked.append(screen)
        guard var waiting = answers[screen], !waiting.isEmpty else { throw Engine.Failure.stopped }
        let answer = waiting.count > 1 ? waiting.removeFirst() : waiting[0]
        answers[screen] = waiting
        return try decode(answer)
    }

    func act(_ action: String, with given: Given) async throws -> ActResult {
        ActResult(outcome: .amended)
    }
}

/// One row booked as `label`, in books computed at one moment whatever the label.
private func journal(label: String) -> String {
    """
    {"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15",
     "currency":"USD","recomputing":false,"from":"2026-01-01","to":"2026-10-15","total":1,"sum":"-1.00","offset":0,
     "counts":{"everything":1,"unreviewed":0,"transfers":0,"balance_checks":0},
     "entries":[{"position":0,"kind":"transaction","date":"2026-10-15","payee":"Row","narration":"",
       "accounts":[{"id":"a","name":"Savings"}],"category":{"name":"Expenses:Food","label":"\(label)"},
       "unreviewed":false,"suggested":false,"waiting":null,"checked":null,"amount":"-1.00","sides":[]}]}
    """
}

@Suite("How a category reads, changed, on every screen at once")
@MainActor
struct RelabelTests {
    @Test("a journal reads a category's new label at once, though nothing it counts changed")
    func journalRelabelled() async {
        let engine = ByScreen(["transactions": [journal(label: "Groceries"), journal(label: "Food")]])
        let desk = Desk(engine: engine, pause: { _ in })
        await desk.transactions.reload()
        #expect(desk.transactions.entries.first?.category?.label == "Groceries")

        _ = await desk.categoryDesk.label("Expenses:Food", "Food")

        #expect(desk.transactions.entries.first?.category?.label == "Food")
        #expect(await engine.asked.filter { $0 == "transactions" }.count == 2)
    }
}
