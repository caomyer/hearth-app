import Testing

@testable import HearthKit

/// Return in Review's chooser books only what the card proposed or what the person chose.
struct ChooserTests {
    /// The most used first, as the engine offers them.
    private let paths = ["Expenses:Coffee", "Expenses:Dining", "Expenses:Gifts", "Expenses:Pets", ""]

    @Test("on a row with a suggestion, the suggestion leads and is chosen, so Return books it")
    func suggestionChosen() {
        let order = Chooser.arranged(paths, suggested: "Expenses:Pets", typed: "")
        #expect(order == [3, 0, 1, 2, 4])
        let first = Chooser.leadsWithSuggestion(paths, suggested: "Expenses:Pets", typed: "")
        #expect(first)
        let chosen = Chooser.chosen(picked: nil, count: paths.count, typed: "", suggestionFirst: first)
        #expect(chosen.map { paths[order[$0]] } == "Expenses:Pets")
    }

    @Test("on a row with no suggestion, nothing is chosen until the person types or moves")
    func nothingChosen() {
        #expect(Chooser.arranged(paths, suggested: nil, typed: "") == [0, 1, 2, 3, 4])
        let first = Chooser.leadsWithSuggestion(paths, suggested: nil, typed: "")
        #expect(!first)
        #expect(Chooser.chosen(picked: nil, count: paths.count, typed: "", suggestionFirst: first) == nil)
        // A suggestion the list does not hold, an account say, chooses nothing either.
        #expect(!Chooser.leadsWithSuggestion(paths, suggested: "Assets:Joint:Checking", typed: ""))
        // An arrow from nothing chooses the first line, then moves within the list.
        #expect(Chooser.moved(from: nil, by: 1, count: 5) == 0)
        #expect(Chooser.moved(from: nil, by: -1, count: 5) == 0)
        #expect(Chooser.moved(from: 0, by: 1, count: 5) == 1)
        #expect(Chooser.moved(from: 4, by: 1, count: 5) == 4)
        #expect(Chooser.moved(from: 0, by: -1, count: 5) == 0)
        #expect(Chooser.moved(from: nil, by: 1, count: 0) == nil)
    }

    @Test("words typed choose the best match, with or without a suggestion, and nothing where none matches")
    func typing() {
        // Typed, the suggestion no longer leads: the list is as the words rank it.
        #expect(Chooser.arranged(paths, suggested: "Expenses:Pets", typed: "pe") == [0, 1, 2, 3, 4])
        #expect(!Chooser.leadsWithSuggestion(paths, suggested: "Expenses:Pets", typed: "pe"))
        #expect(Chooser.chosen(picked: nil, count: 1, typed: "pets", suggestionFirst: false) == 0)
        #expect(Chooser.chosen(picked: nil, count: 0, typed: "zz", suggestionFirst: false) == nil)
        // Where the person moved wins over the default.
        #expect(Chooser.chosen(picked: 2, count: 3, typed: "e", suggestionFirst: false) == 2)
        #expect(Chooser.chosen(picked: 5, count: 3, typed: "e", suggestionFirst: false) == 0)
    }
}
