import Foundation
import Testing

@testable import HearthKit

@Suite("A row in a currency nothing converts, and the sum that leaves it out")
struct LeftOutTests {
    @Test("a row in its own currency says which, and one in the journal's says nothing more")
    func amountInItsCurrency() {
        #expect(Figures.amount(money("-180.00"), in: "EUR", locale: unitedStates) == "\u{2212}180.00 EUR")
        #expect(Figures.amount(money("12.50"), in: nil, locale: unitedStates) == "+12.50")
        #expect(Figures.amount(money("12.50"), in: "EUR", signed: false, locale: unitedStates) == "12.50 EUR")
    }

    @Test("what the sum leaves out is said in words, never left out silently")
    func words() {
        #expect(Journal.LeftOut.words(nil) == nil)
        #expect(Journal.LeftOut.words([]) == nil)
        #expect(
            Journal.LeftOut.words([.init(currency: "EUR", rows: 1)], locale: unitedStates)
                == "not counting 1 entry in EUR")
        #expect(
            Journal.LeftOut.words(
                [.init(currency: "EUR", rows: 2), .init(currency: "GBP", rows: 1)], locale: unitedStates)
                == "not counting 2 entries in EUR and 1 in GBP")
    }

    @Test("Review's sums say what they leave out by how many, as the engine counts them")
    func reviewSums() throws {
        let tally = try replyDecoder().decode(
            ReviewQueue.Tally.self,
            from: Data(#"{"rows":3,"moved":"40.00","left_out":[{"currency":"EUR","rows":2}]}"#.utf8))
        #expect(tally.moved == money("40.00"))
        #expect(tally.leftOut == [.init(currency: "EUR", rows: 2)])
        #expect(tally.notCounting == "not counting 2 in EUR")
        let older = try replyDecoder().decode(ReviewQueue.Tally.self, from: Data(#"{"rows":3,"moved":"40.00"}"#.utf8))
        #expect(older.notCounting == nil)
        #expect(
            Journal.LeftOut.words(
                [.init(currency: "EUR", rows: 1), .init(currency: "GBP", rows: 3)], named: false, locale: unitedStates)
                == "not counting 1 in EUR and 3 in GBP")
    }

    @Test("the journal decodes what its sum leaves out, and an entry's own currency")
    func decodes() throws {
        let reply = try replyDecoder().decode(Reply<Journal>.self, from: fixture("transactions"))
        guard case .ready(let journal) = reply.answer else {
            Issue.record("the fixture is a ready answer")
            return
        }
        #expect(journal.leftOut == [.init(currency: "EUR", rows: 1)])
        #expect(journal.entries.allSatisfy { $0.currency == nil })
        let json = """
            {"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD",
             "recomputing":false,"from":"2026-01-01","to":"2026-10-15","total":1,"sum":"0.00",
             "left_out":[{"currency":"EUR","rows":1}],"offset":0,
             "counts":{"everything":1,"unreviewed":1,"transfers":0,"balance_checks":0},
             "entries":[{"position":0,"kind":"transaction","date":"2026-09-12","payee":"Zq Hotel",
              "narration":"","accounts":[{"id":"a","name":"Euros"}],"category":null,"unreviewed":true,
              "suggested":false,"waiting":null,"checked":null,"reason":null,"currency":"EUR",
              "amount":"-180.00","sides":[],"review":null,"entry":null,"part":null,"balance":null}]}
            """
        guard case .ready(let one) = try decode(json, as: Journal.self) else {
            Issue.record("a ready answer")
            return
        }
        #expect(one.entries.first?.currency == "EUR")
        #expect(one.sum == money("0.00"))
    }
}
