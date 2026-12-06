import Foundation

/// Where a chart over time labels its axis, and what each label says: at the first day it holds
/// of a month, every few months from the first, never more labels than it has room for; and the
/// year on the first label and on every January, so a line across a new year never reads as one
/// year.
public enum ChartTicks {
    /// Of `days`, oldest first, the first of each month, every `step`th of them from the first,
    /// with `step` the fewest months that keep the labels to `most`.
    public static func pick(_ days: [Day], most: Int) -> [Day] {
        var months: [Day] = []
        for day in days where months.last.map({ $0.year != day.year || $0.month != day.month }) ?? true {
            months.append(day)
        }
        guard most > 0, !months.isEmpty else { return [] }
        let step = max(1, Int((Double(months.count) / Double(most)).rounded(.up)))
        return stride(from: 0, to: months.count, by: step).map { months[$0] }
    }

    /// As `pick`, with as many labels as `width` points hold without any two touching: the most
    /// of up to `most` whose labels, each `measure` wide and at least `gap` apart, fit where they
    /// fall. The first label starts at the axis's start and every other is centred on its day,
    /// as the charts draw them, and none may run past the axis's end. At least the first.
    public static func spaced(
        _ days: [Day], most: Int, width: CGFloat, gap: CGFloat = 8,
        measure: (_ label: String) -> CGFloat, locale: Locale = .current
    ) -> [Day] {
        guard let first = days.first, let last = days.last, width > 0 else { return pick(days, most: most) }
        let span = CGFloat(last.date().timeIntervalSince(first.date()))
        func fits(_ ticks: [Day]) -> Bool {
            var end = -CGFloat.infinity
            for (index, day) in ticks.enumerated() {
                let label = measure(Self.label(day, isFirst: index == 0, locale: locale))
                let at = span > 0 ? width * CGFloat(day.date().timeIntervalSince(first.date())) / span : 0
                let start = index == 0 ? at : at - label / 2
                guard start >= end + (index == 0 ? 0 : gap), start + label <= width else { return false }
                end = start + label
            }
            return true
        }
        for count in stride(from: most, through: 1, by: -1) {
            let ticks = pick(days, most: count)
            if fits(ticks) { return ticks }
        }
        return Array(pick(days, most: 1).prefix(1))
    }

    /// "Nov 2025" for the first label and for January, "Feb" for any other month.
    public static func label(_ day: Day, isFirst: Bool, locale: Locale = .current) -> String {
        var style = Date.FormatStyle(locale: locale).month(.abbreviated)
        if isFirst || day.month == 1 { style = style.year() }
        return day.date(in: Day.calendar).formatted(style.utc)
    }
}
