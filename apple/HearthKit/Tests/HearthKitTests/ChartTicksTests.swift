import Foundation
import Testing

@testable import HearthKit

struct ChartTicksTests {
    private let english = Locale(identifier: "en_US")

    private func monthEnds(from first: Int, count: Int) -> [Day] {
        (0..<count).map { offset in
            let index = first + offset
            let (year, month) = (index / 12, index % 12 + 1)
            return Day(year: year, month: month, day: Day.days(inMonth: month, of: year))
        }
    }

    /// Thirteen month ends from Nov 2025, four labels: the first says its year, and so does
    /// January, so the line is never read as one year, and the first point is labelled.
    @Test func aYearAcrossTheNewYearSaysBothYears() {
        let points = monthEnds(from: 2025 * 12 + 10, count: 13)
        let ticks = ChartTicks.pick(points, most: 4)
        #expect(ticks.first == points.first)
        #expect(ticks.map(\.month) == [11, 3, 7, 11])
        let labels = ticks.enumerated().map { ChartTicks.label($1, isFirst: $0 == 0, locale: english) }
        #expect(labels == ["Nov 2025", "Mar", "Jul", "Nov"])
        #expect(ChartTicks.label(Day(year: 2026, month: 1, day: 31), isFirst: false, locale: english) == "Jan 2026")
    }

    /// A close a day for fourteen months is labelled at the first close of a month.
    @Test func neverMoreLabelsThanThereIsRoomFor() {
        var days: [Day] = []
        for index in (2025 * 12 + 8)...(2026 * 12 + 10) {
            let (year, month) = (index / 12, index % 12 + 1)
            for day in 1...Day.days(inMonth: month, of: year) { days.append(Day(year: year, month: month, day: day)) }
        }
        for most in 1...6 {
            let ticks = ChartTicks.pick(days, most: most)
            #expect(ticks.count <= most)
            #expect(ticks.allSatisfy { $0.day == 1 })
        }
    }

    /// The price chart beside a holding is narrow: a long first label and the next must not
    /// touch, so it draws fewer labels there than a wide chart over the same days.
    @Test func labelsNeverTouch() {
        var days: [Day] = []
        for index in (2025 * 12 + 8)...(2026 * 12 + 10) {
            let (year, month) = (index / 12, index % 12 + 1)
            for day in 1...Day.days(inMonth: month, of: year) { days.append(Day(year: year, month: month, day: day)) }
        }
        let measure: (String) -> CGFloat = { CGFloat($0.count) * 7 }
        let narrow = ChartTicks.spaced(days, most: 3, width: 175, measure: measure, locale: english)
        #expect(narrow.count == 2)
        #expect(ChartTicks.pick(days, most: 3).count == 3, "three would have been drawn before")
        let wide = ChartTicks.spaced(days, most: 3, width: 600, measure: measure, locale: english)
        #expect(wide.count == 3)
        #expect(ChartTicks.spaced(days, most: 3, width: 40, measure: measure, locale: english).count == 1)
    }
}
