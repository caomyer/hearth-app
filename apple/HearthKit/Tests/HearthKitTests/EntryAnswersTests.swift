import Foundation
import Testing

@testable import HearthKit

/// Every shape of `entry` answer the engine gives on the invented households, written by
/// `tests/native/every_entry.py` and held to the engine by `tests/native/test_every_entry.py`,
/// is one the app reads: none leaves the editor with nothing to show.
@Suite("Every entry the engine tells")
struct EntryAnswersTests {
    @Test("every shape of entry the engine answers on the invented households is one the app reads")
    func everyShape() throws {
        let replies = try replyDecoder().decode([Reply<EntryScreen>].self, from: fixture("entries"))
        #expect(replies.count > 20, "one of each shape, from four households")
        for reply in replies {
            guard case .ready(let screen) = reply.answer, let entry = screen.entry else {
                Issue.record("a ready answer with an entry")
                continue
            }
            // Every step of its history reads as words, its values among them.
            for change in entry.history {
                #expect(!EntryWords.change(change).isEmpty)
                _ = HistoryWords.lines(change)
            }
        }
    }

    @Test("the edited household's joint dinner, as the engine answered it, is one the app reads")
    func editedDinner() throws {
        let found = try replyDecoder().decode(Reply<EntryScreen>.self, from: fixture("entry_edited")).answer
        guard case .ready(let screen) = found, let entry = screen.entry else {
            Issue.record("a ready answer with an entry")
            return
        }
        #expect(entry.history.map(\.set) == [["note"], ["category"]])
        #expect(HistoryWords.lines(entry.history[0]) == ["Note: \u{201C}Zq birthday dinner, ours\u{201D}"])
        #expect(HistoryWords.lines(entry.history[1]) == ["Category: Groceries \u{2192} Garden"])
    }
}
