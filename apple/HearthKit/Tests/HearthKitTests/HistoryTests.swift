import Testing

@testable import HearthKit

struct HistoryTests {
    @Test func backAndForwardRetraceThePlacesVisited() {
        var history = History<String>()
        history.visit(from: "overview", to: "statements")
        history.visit(from: "statements", to: "transactions")
        #expect(history.goBack(from: "transactions") == "statements")
        #expect(history.goBack(from: "statements") == "overview")
        #expect(history.goBack(from: "overview") == nil)
        #expect(history.goForward(from: "overview") == "statements")
        #expect(history.goForward(from: "statements") == "transactions")
        #expect(history.goForward(from: "transactions") == nil)
    }

    @Test func aNewPlaceClearsWhatWasForward() {
        var history = History<String>()
        history.visit(from: "overview", to: "review")
        #expect(history.goBack(from: "review") == "overview")
        #expect(history.canGoForward)
        history.visit(from: "overview", to: "holdings")
        #expect(!history.canGoForward)
        #expect(history.goBack(from: "holdings") == "overview")
    }

    @Test func stayingPutRecordsNothing() {
        var history = History<String>()
        history.visit(from: "overview", to: "overview")
        #expect(!history.canGoBack)
    }

    @Test func itKeepsAtMostWhatItIsToldTo() {
        var history = History<Int>(most: 3)
        for place in 0..<10 { history.visit(from: place, to: place + 1) }
        #expect(history.back == [7, 8, 9])
    }
}
