import Testing

@testable import HearthKit

@Suite("Centring a row: in the middle of what shows, as near as the rows allow")
struct CentringTests {
    // A list of 131 rows 24 points tall, under 28 points of column heads, in a view 500 tall:
    // 472 points of rows show at once.
    private let rows = 131.0 * 24
    private let view = 500.0
    private let heads = 28.0

    private func offset(row: Int) -> Double {
        Centring.offset(
            rowMidY: Double(row) * 24 + 12, rowsHeight: rows, viewHeight: view, insetTop: heads)
    }

    @Test("a row far down is in the middle of what shows")
    func middle() {
        let found = offset(row: 56)
        // What shows runs from the offset, below the heads, for 472 points.
        let top = found + heads
        #expect(top + 236 == 56 * 24 + 12)
    }

    @Test("a row near the top leaves the list at its top, under the heads")
    func nearTheTop() {
        #expect(offset(row: 2) == -heads)
        #expect(offset(row: 0) == -heads)
    }

    @Test("a row near the bottom leaves the list at its end, never past it")
    func nearTheBottom() {
        let end = rows - view
        #expect(offset(row: 130) == end)
        #expect(offset(row: 128) == end)
    }

    @Test("a list shorter than its view does not scroll")
    func short() {
        let found = Centring.offset(rowMidY: 4 * 24 + 12, rowsHeight: 10 * 24, viewHeight: view, insetTop: heads)
        #expect(found == -heads)
    }
}
