import CoreGraphics
import HearthKit
import Testing

@Suite("The balance sheet's columns in the width they have")
struct SheetFitTests {
    /// Five figure columns of 100 points, each 10 from the one before.
    let widths: [(column: SheetColumn, width: CGFloat)] = [
        (.start, 100), (.end, 100), (.change, 100), (.cost, 100), (.gain, 100),
    ]

    @Test("every column, when they all fit beside the names at their narrowest")
    func everyColumnFits() {
        let drawn = SheetFit.drawn(widths, available: 730, names: 180, spacing: 10)
        #expect(drawn.columns == [.start, .end, .change, .cost, .gain])
        #expect(drawn.names == 180)
        #expect(!drawn.hidesChange)
    }

    @Test("without Change, and only Change, when they do not")
    func withoutChange() {
        let drawn = SheetFit.drawn(widths, available: 729, names: 180, spacing: 10)
        #expect(drawn.columns == [.start, .end, .cost, .gain])
        #expect(drawn.names == 180)
        #expect(drawn.hidesChange)
    }

    @Test("Change comes back the moment the width is enough")
    func changeComesBack() {
        #expect(SheetFit.drawn(widths, available: 729, names: 180, spacing: 10).hidesChange)
        #expect(!SheetFit.drawn(widths, available: 730, names: 180, spacing: 10).hidesChange)
    }

    @Test("still too narrow without Change, the names give way, never a figure")
    func namesGiveWay() {
        let drawn = SheetFit.drawn(widths, available: 540, names: 180, spacing: 10)
        #expect(drawn.columns == [.start, .end, .cost, .gain])
        // Every figure column keeps its whole width; the names have what is left.
        #expect(drawn.names == 100, "names \(drawn.names)")
    }

    @Test("a sheet without cost has its three columns, and loses Change the same way")
    func withoutCost() {
        let three = Array(widths.prefix(3))
        #expect(SheetFit.drawn(three, available: 510, names: 180, spacing: 10).columns == [.start, .end, .change])
        #expect(SheetFit.drawn(three, available: 509, names: 180, spacing: 10).columns == [.start, .end])
    }

    @Test("an income statement draws whole periods only, newest first, never one cut at the edge")
    func incomePeriods() {
        // Names 180, total 100, each month 90, spacing 10: 290 before any month.
        let months: [CGFloat] = Array(repeating: 90, count: 11)
        #expect(SheetFit.periods(total: 100, periods: months, available: 1390, names: 180, spacing: 10) == 11)
        #expect(SheetFit.periods(total: 100, periods: months, available: 690, names: 180, spacing: 10) == 4)
        // One point short of a fifth month leaves it out whole.
        #expect(SheetFit.periods(total: 100, periods: months, available: 789, names: 180, spacing: 10) == 4)
        #expect(SheetFit.periods(total: 100, periods: months, available: 790, names: 180, spacing: 10) == 5)
        #expect(SheetFit.periods(total: 100, periods: months, available: 300, names: 180, spacing: 10) == 0)
    }
}
