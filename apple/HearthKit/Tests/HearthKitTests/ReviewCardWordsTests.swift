import Foundation
import Testing

@testable import HearthKit

@Suite("The row in front, in plain words built from what the review answer tells")
struct ReviewCardWordsTests {
    private func detail() throws -> ReviewDetail {
        guard case .ready(let found) = try replyDecoder().decode(Reply<ReviewDetail>.self, from: fixture("review_row")).answer
        else { throw Unready() }
        return found
    }

    private func queue() throws -> ReviewQueue {
        guard case .ready(let found) = try replyDecoder().decode(Reply<ReviewQueue>.self, from: fixture("review")).answer
        else { throw Unready() }
        return found
    }

    private struct Unready: Error {}

    @Test("the reason is how the merchant was booked before, where the books hold it, the engine's own reason its help")
    func reasonFromBefore() throws {
        let detail = try detail()
        #expect(
            ReviewWords.reason(detail.row, before: detail.before)
                == "Cobble Street Market was decided as Groceries 7 times, split once.")
        #expect(ReviewWords.reasonHelp(detail.row) == "Suggested by a rule")
    }

    @Test("without an earlier booking, the engine's own reason, as a sentence; nothing for a row with no suggestion")
    func reasonAlone() throws {
        let rows = try queue().rows
        let suggested = try #require(rows.first { $0.suggested != nil })
        #expect(ReviewWords.reason(suggested, before: nil) == "\(suggested.reason).")
        let none = try #require(rows.first { $0.suggested == nil })
        #expect(ReviewWords.reason(none, before: nil) == nil)
        #expect(ReviewWords.waitsAs(none, difference: false) == "No suggestion yet")
        #expect(ReviewWords.waitsAs(suggested, difference: false) == suggested.suggested?.label)
    }

    @Test("the bank's own words are said only where they say more than the title")
    func bankSent() throws {
        let row = try detail().row
        #expect(ReviewWords.bankSent(row, heading: row.title) == "COBBLE ST MKT 0412")
        #expect(ReviewWords.bankSent(row, heading: "cobble st mkt 0412") == nil)
    }
}
