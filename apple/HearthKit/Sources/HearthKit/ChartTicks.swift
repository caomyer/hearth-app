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

    /// "Nov 2025" for the first label and for January, "Feb" for any other month.
    public static func label(_ day: Day, isFirst: Bool, locale: Locale = .current) -> String {
        var style = Date.FormatStyle(locale: locale).month(.abbreviated)
        if isFirst || day.month == 1 { style = style.year() }
        return day.date(in: Day.calendar).formatted(style.utc)
    }
}
