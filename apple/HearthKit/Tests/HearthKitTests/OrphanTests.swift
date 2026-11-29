import Foundation
import Testing

@testable import HearthKit

/// A sentence that wraps never leaves its last word alone on a line: its last two words are
/// held together by a no-break space.
struct OrphanTests {
    private func heldTogether(_ text: String) -> Bool {
        guard let last = text.lastIndex(where: { $0 == " " || $0 == "\u{00A0}" }) else { return true }
        return text[last] == "\u{00A0}"
    }

    @Test func theLastTwoWordsAreHeldTogether() {
        #expect("so this one will not pass as current.".unorphaned == "so this one will not pass as\u{00A0}current.")
        #expect("one".unorphaned == "one")
    }

    @Test func everyNamedSentenceOfHoldingsIsHeldTogether() {
        let named = [
            HoldingsText.about,
            HoldingsText.stale(close: "$64.76", age: "7\u{00A0}days\u{00A0}old"),
            HoldingsText.noNewerClose(age: "7\u{00A0}days\u{00A0}old"),
            HoldingsText.chartTitle("INTX"),
            Holdings.source("demo").unorphaned,
        ]
        for text in named {
            #expect(heldTogether(text), "\(text)")
        }
    }
}
