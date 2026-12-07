import AppKit
import Foundation
import Testing

@testable import HearthKit

@Suite("A footnote gives way in its order and never cuts or drops what a figure rests on")
struct FootnoteTests {
    private struct Unready: Error {}

    /// The narrowest the footnote's words are: the least window, the widest sidebar and the
    /// narrowest inspector, inside the frame's margins (`InspectorFit`, `FrameMetrics.margin`).
    private static let narrowest = Double(
        InspectorFit.window - InspectorFit.sidebar - InspectorFit.journal.least - 2 * 28)

    /// The footnote's own font, as the app draws it (`Footnote.measure`).
    private static func measure(_ text: String) -> Double {
        Double(NSAttributedString(string: text, attributes: [.font: NSFont.systemFont(ofSize: 12)]).size().width) + 2
    }

    private func ready<Content: Decodable & Sendable>(_ name: String, as content: Content.Type) throws -> Content {
        let reply = try replyDecoder().decode(Reply<Content>.self, from: fixture(name))
        guard case .ready(let found) = reply.answer else { throw Unready() }
        return found
    }

    /// Every caveat said whole, in the lines drawn, none of them wider than the footnote.
    private func holdsEveryCaveat(_ sentences: [FootnoteSentence], width: Double) -> [FootnoteDrawn] {
        let drawn = FrameWords.footnoteLines(sentences, width: width, measure: Self.measure)
        let said = drawn.map(\.text).joined(separator: " ")
        for caveat in sentences where caveat.kind == .caveat {
            #expect(said.contains(caveat.text), "\(caveat.text) was not said")
        }
        for line in drawn {
            #expect(Self.measure(line.text) <= width, "\(line.text) is wider than the footnote")
        }
        return drawn
    }

    @Test("the moment gives way first, then what explains; a caveat never, taking another line")
    func order() {
        let sentences = [
            FootnoteSentence("Figures as of Nov 20, 12:00 PM.", .asOf),
            FootnoteSentence("Usual: 11 months.", .explains),
            FootnoteSentence("2 transactions not reviewed yet, $78 of this month's spending.", .caveat),
            FootnoteSentence("Without Blake's and Casey's accounts.", .caveat),
        ]
        let measure: (String) -> Double = { Double($0.count) }
        // Wide: everything, as given.
        #expect(FrameWords.footnoteLines(sentences, width: 400, measure: measure).count == 1)
        // Narrower: the moment goes before what explains, and both before a caveat.
        let narrow = FrameWords.footnoteLines(sentences, width: 99, measure: measure).map(\.text)
        #expect(!narrow.joined().contains("Figures as of"))
        #expect(narrow.joined().contains("Usual: 11 months."))
        #expect(narrow.joined(separator: " ").contains("2 transactions not reviewed yet, $78 of this month's spending."))
        // Narrowest: only the caveats, each whole, one to a line, never cut.
        let narrowest = FrameWords.footnoteLines(sentences, width: 64, measure: measure).map(\.text)
        #expect(narrowest == ["2 transactions not reviewed yet, $78 of this month's spending.", "Without Blake's and Casey's accounts."])
        // A caveat wider than a line goes on to the next, broken between words.
        let pieces = FrameWords.footnoteLines(sentences, width: 40, measure: measure).map(\.text)
        #expect(pieces.joined(separator: " ").contains("2 transactions not reviewed yet, $78 of this month's spending."))
        #expect(pieces.allSatisfy { $0.count <= 40 })
    }

    @Test("Home's footnote beside an inspector in the least window keeps every caveat")
    func home() throws {
        let overview = try ready("overview", as: Overview.self)
        let spending = try ready("spending", as: Spending.self)
        let sentences = FrameWords.homeFootnote(overview, withTax: false, spending: spending, locale: unitedStates)
        #expect(sentences.contains { $0.kind == .caveat && $0.text.contains("not reviewed yet") })
        let drawn = holdsEveryCaveat(sentences, width: Self.narrowest)
        #expect(drawn.map(\.text).joined(separator: " ").contains("2 transactions not reviewed yet, $12 of this month's spending."))
    }

    @Test("Spending's footnote beside an inspector in the least window keeps every caveat")
    func spending() throws {
        let spending = try ready("spending", as: Spending.self)
        let sentences = SpendingWords.footnote(spending, locale: unitedStates)
        #expect(sentences.map(\.kind) == [.asOf, .caveat, .caveat, .caveat])
        let drawn = holdsEveryCaveat(sentences, width: Self.narrowest)
        let said = drawn.map(\.text).joined(separator: " ")
        #expect(said.contains("Without Blake's accounts."))
        #expect(said.contains("not reviewed yet"))
    }

    @Test("Categories' footnote beside an inspector in the least window keeps what it leaves out")
    func categories() throws {
        let categories = try ready("categories", as: Categories.self)
        let sentences = CategoriesWords.footnote(categories, locale: unitedStates)
        #expect(sentences.map(\.kind) == [.asOf, .explains, .caveat])
        let drawn = holdsEveryCaveat(sentences, width: Self.narrowest)
        #expect(drawn.map(\.text).joined(separator: " ").contains("Without Blake's accounts."))
    }

    @Test("a screen that does not tag its sentences has each one kept as a caveat")
    func untagged() {
        let said = FrameWords.caveats("Figures as of today. Without Blake's accounts.", identifier: "x")
        #expect(said.map(\.text) == ["Figures as of today.", "Without Blake's accounts."])
        #expect(said.allSatisfy { $0.kind == .caveat })
        #expect(said.first?.identifier == "x")
    }
}
