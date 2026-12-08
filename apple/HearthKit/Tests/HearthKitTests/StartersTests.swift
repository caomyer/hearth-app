import Foundation
import Testing

@testable import HearthKit

@Suite("Starting from a set, as the engine's starters screen answers it")
struct StartersTests {
    private struct Unready: Error {}

    private func answer(_ change: (inout [String: Any]) -> Void = { _ in }) throws -> Starters {
        let object = try JSONSerialization.jsonObject(with: fixture("starters")) as? [String: Any] ?? [:]
        var answer = object["answer"] as? [String: Any] ?? [:]
        change(&answer)
        // The fixture carries no request's id, as `tests/native/test_starters.py` reads it.
        let found = try replyDecoder().decode(Answer<Starters>.self, from: JSONSerialization.data(withJSONObject: answer))
        guard case .ready(let starters) = found else { throw Unready() }
        return starters
    }

    @Test("the fixture the engine's own tests check is the one the app reads, in its order")
    func fixtureShape() throws {
        let starters = try answer()
        #expect(starters.chosen == nil)
        #expect(starters.ledger == false)
        #expect(starters.ways.map(\.key) == ["simple", "detailed", "ledger"])
        #expect(starters.ways.map(\.offered) == [true, true, false])
        let simple = try #require(starters.way("simple"))
        #expect(simple.label == "Simple")
        #expect(simple.summary == "8 categories, no groups")
        #expect(simple.sections.map(\.key) == ["spending", "income", "not_spending"])
        #expect(simple.sections.first?.groups.map(\.label) == [nil])
        #expect(simple.sections.last?.groups.first?.categories.map(\.kindLabel) == ["Tax", "Not spending"])
        #expect(simple.folds.map(\.label) == ["Groceries", "Restaurant"])
        #expect(simple.folds.last?.into.label == "Eating out")
        let detailed = try #require(starters.way("detailed"))
        #expect(detailed.sections.first?.groups.map(\.label) == ["Essentials", "Lifestyle"])
        // The ledger makes nothing household-wide, so it lists nothing.
        let ledger = try #require(starters.way("ledger"))
        #expect(ledger.sections.isEmpty && ledger.folds.isEmpty)
        // A way not offered says why in the engine's own sentence; one offered says nothing.
        #expect(simple.whyNot == nil && detailed.whyNot == nil)
        #expect(ledger.whyNot == "Your household keeps no ledger of its own to start from.")
    }

    @Test("a start is offered only while nobody has chosen and a way may be chosen")
    func offered() throws {
        let fresh = try answer()
        #expect(fresh.offersAStart)
        #expect(fresh.firstChoice == "simple")
        let chosen = try answer { $0["chosen"] = "detailed" }
        #expect(!chosen.offersAStart)
        #expect(chosen.firstChoice == "detailed")
        let none = try answer { answer in
            answer["ways"] = (answer["ways"] as? [[String: Any]] ?? []).map { way in
                var way = way
                way["offered"] = false
                return way
            }
        }
        #expect(!none.offersAStart)
        #expect(none.firstChoice == nil)
        #expect(CategoriesWords.started(try #require(fresh.way("simple"))) == "Started from Simple")
    }
}
