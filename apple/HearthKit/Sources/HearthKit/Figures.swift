import Foundation

/// How figures are written for a person, by the rules of hearth's design system
/// (`design/system.html`, Numbers).
public enum Figures {
    /// A total, in whole units of its currency: "$846,684", "−$1,285".
    ///
    /// Totals are whole dollars; only what reconciles keeps cents. The minus is a true minus
    /// sign, never a hyphen. Halves round away from zero, as the pages round them.
    public static func total(_ money: Money, currency: String, locale: Locale = .current) -> String {
        let style = Decimal.FormatStyle.Currency(code: currency, locale: locale)
            .precision(.fractionLength(0))
            .rounded(rule: .toNearestOrAwayFromZero)
        return trueMinus(magnitude(money).formatted(style), negative: money.amount < 0)
    }

    /// A balance to the cent, as what reconciles is written: "$3,250.40", "−$612.15".
    ///
    /// Cents round half to even, as the pages round an amount, so a figure the books hold to
    /// more places is never nudged one way.
    public static func cents(_ money: Money, currency: String, locale: Locale = .current) -> String {
        let style = Decimal.FormatStyle.Currency(code: currency, locale: locale)
            .precision(.fractionLength(2))
            .rounded(rule: .toNearestOrEven)
        return trueMinus(magnitude(money).formatted(style), negative: money.amount < 0)
    }

    /// A transaction's amount, to the cent and without the currency, signed: "+3,299.60",
    /// "−84.12". `signed: false` writes what is neither in nor out, as what moved between two
    /// of one's own accounts or a balance checked, with no plus: "300.00", "−612.15".
    public static func amount(_ money: Money, signed: Bool = true, locale: Locale = .current) -> String {
        let style = Decimal.FormatStyle(locale: locale)
            .precision(.fractionLength(2))
            .rounded(rule: .toNearestOrEven)
            .grouping(.automatic)
        let text = magnitude(money).formatted(style)
        let isZero = !text.contains(where: { ("1"..."9").contains($0) })
        if isZero { return text }
        if money.amount < 0 { return "\u{2212}" + text }
        return signed ? "+" + text : text
    }

    /// A row's amount as `amount` writes it, and, for one in a currency not the journal's,
    /// that currency after it: "\u{2212}180.00 EUR".
    public static func amount(
        _ money: Money, in currency: String?, signed: Bool = true, locale: Locale = .current
    ) -> String {
        let text = amount(money, signed: signed, locale: locale)
        guard let currency else { return text }
        return "\(text) \(currency)"
    }

    /// A row's own amount, or a sum of rows listed with it, as the engine writes one
    /// (`docs/amounts.md`): exact, padded to its currency's places and never cut, with the
    /// currency: "$2,000.00", "−$1.005", "¥1,200".
    /// `signed` writes money in with a plus: "+$3,299.60".
    public static func exact(
        _ money: Money, currency: String, signed: Bool = false, locale: Locale = .current
    ) -> String {
        let style = Decimal.FormatStyle.Currency(code: currency, locale: locale)
            .precision(.fractionLength(places(of: money, currency: currency)))
        let text = trueMinus(magnitude(money).formatted(style), negative: money.amount < 0)
        return signed && money.amount > 0 ? "+" + text : text
    }

    /// A row's own amount as `exactAmount` writes it, in `books`' places, and, for one in
    /// another currency (`own`), in that currency's places with the currency after it:
    /// "\u{2212}180.00 EUR", as `amount(_:in:)` writes a journal's row.
    public static func exactAmount(
        _ money: Money, in own: String?, books: String = "USD", signed: Bool = true, locale: Locale = .current
    ) -> String {
        let text = exactAmount(money, currency: own ?? books, signed: signed, locale: locale)
        guard let own else { return text }
        return "\(text) \(own)"
    }

    /// A row's own amount written as `exact` writes it, without the currency and signed as
    /// `amount` signs one: "+2,000.00", "−1.005".
    public static func exactAmount(
        _ money: Money, currency: String = "USD", signed: Bool = true, locale: Locale = .current
    ) -> String {
        let style = Decimal.FormatStyle(locale: locale)
            .precision(.fractionLength(places(of: money, currency: currency)))
            .grouping(.automatic)
        let text = magnitude(money).formatted(style)
        let isZero = !text.contains(where: { ("1"..."9").contains($0) })
        if isZero { return text }
        if money.amount < 0 { return "\u{2212}" + text }
        return signed ? "+" + text : text
    }

    /// The places a currency writes (ISO 4217's minor units: none for yen, three for a
    /// Bahraini dinar, two for a dollar and for anything ISO does not name).
    public static func places(of currency: String) -> Int {
        let formatter = NumberFormatter()
        formatter.numberStyle = .currency
        formatter.currencyCode = currency
        return formatter.maximumFractionDigits
    }

    /// As many places as `money` holds, and never fewer than its currency's.
    private static func places(of money: Money, currency: String) -> Int {
        var places = places(of: currency)
        while places < 18 {
            var value = money.amount
            var cut = Decimal()
            NSDecimalRound(&cut, &value, places, .plain)
            if cut == money.amount { break }
            places += 1
        }
        return places
    }

    /// A day as a heading of the journal: "Saturday, Oct 3", with its year when it is not
    /// the year of `asOf`: "Saturday, Oct 3, 2025".
    public static func heading(_ day: Day, asOf: Day, locale: Locale = .current) -> String {
        var style = Date.FormatStyle(locale: locale).weekday(.wide).month(.abbreviated).day()
        if day.year != asOf.year { style = style.year() }
        return day.date(in: Day.calendar).formatted(style.utc)
    }

    /// A day in a line of text: "Oct 3", with its year when it is not the year of `asOf`.
    public static func day(_ day: Day, asOf: Day? = nil, locale: Locale = .current) -> String {
        var style = Date.FormatStyle(locale: locale).month(.abbreviated).day()
        if let asOf, day.year != asOf.year { style = style.year() }
        return day.date(in: Day.calendar).formatted(style.utc)
    }

    /// A day with its year, as a field of it shows it: "Mar 5, 2026".
    public static func date(_ day: Day, locale: Locale = .current) -> String {
        day.date(in: Day.calendar).formatted(Date.FormatStyle(locale: locale).month(.abbreviated).day().year().utc)
    }

    /// The day a person typed: "Mar 5, 2026", "March 5 2026", "3/5/2026", "2026-03-05", or a
    /// day without its year, "Mar 5", taken in the year of `near`. Nil for what names no day.
    public static func readDay(_ text: String, near: Day, locale: Locale = .current) -> Day? {
        let typed = text.trimmingCharacters(in: .whitespaces)
        if let day = Day(typed) { return day }
        let withYear = ["MMM d, yyyy", "MMMM d, yyyy", "MMM d yyyy", "MMMM d yyyy", "d MMM yyyy", "M/d/yyyy", "yyyy/M/d", "M/d/yy"]
        let withoutYear = ["MMM d", "MMMM d", "d MMM", "M/d"]
        let formatter = DateFormatter()
        formatter.calendar = Day.calendar
        formatter.timeZone = Day.calendar.timeZone
        formatter.isLenient = false
        for reading in [locale, Locale(identifier: "en_US_POSIX")] {
            formatter.locale = reading
            for (formats, dated) in [(withYear, true), (withoutYear, false)] {
                for format in formats {
                    formatter.dateFormat = format
                    guard let moment = formatter.date(from: typed) else { continue }
                    let parts = Day.calendar.dateComponents([.year, .month, .day], from: moment)
                    guard let month = parts.month, let day = parts.day else { continue }
                    return Day(year: dated ? parts.year ?? near.year : near.year, month: month, day: day)
                }
            }
        }
        return nil
    }

    /// A day with its weekday, as one transaction's detail heads it: "Sat, Oct 3", with its
    /// year when it is not the year of `asOf`: "Fri, Oct 3, 2025".
    public static func weekday(_ day: Day, asOf: Day, locale: Locale = .current) -> String {
        var style = Date.FormatStyle(locale: locale).weekday(.abbreviated).month(.abbreviated).day()
        if day.year != asOf.year { style = style.year() }
        return day.date(in: Day.calendar).formatted(style.utc)
    }

    /// The month a day is in, with its year: "Sep 2026".
    public static func month(_ day: Day, locale: Locale = .current) -> String {
        day.date(in: Day.calendar).formatted(Date.FormatStyle(locale: locale).month(.abbreviated).year().utc)
    }

    /// Two days as a span: "Jan 1 to Oct 15, 2026", "Dec 3, 2025 to Jan 2, 2026".
    public static func span(from: Day, to: Day, locale: Locale = .current) -> String {
        let end = Date.FormatStyle(locale: locale).month(.abbreviated).day().year()
        var start = Date.FormatStyle(locale: locale).month(.abbreviated).day()
        if from.year != to.year { start = start.year() }
        let first = from.date(in: Day.calendar).formatted(start.utc)
        return "\(first) to \(to.date(in: Day.calendar).formatted(end.utc))"
    }

    /// A change, said four ways as the design asks: arrow, word, amount, and the colour its
    /// caller gives it. "▲ Up $12,960", "▼ Down $1,205", "No change".
    public static func change(_ money: Money, currency: String, locale: Locale = .current) -> String {
        let amount = total(Money(abs(money.amount)), currency: currency, locale: locale)
        if rounded(money) == 0 { return "No change" }
        return money.amount > 0 ? "▲ Up \(amount)" : "▼ Down \(amount)"
    }

    /// Which way a change went once written in whole units: a change of forty cents is none.
    public static func direction(_ money: Money) -> Direction {
        let whole = rounded(money)
        if whole == 0 { return .none }
        return whole > 0 ? .up : .down
    }

    /// When something happened, as a person says it: "today, 6:00 AM", "yesterday, 6:00 AM",
    /// "Nov 14, 6:00 AM". Never "3 seconds ago": a moment that reads differently each time it
    /// is looked at tells nobody when the books were computed.
    public static func moment(
        _ date: Date, now: Date = .now, calendar: Calendar = .current, locale: Locale = .current
    ) -> String {
        var time = Date.FormatStyle(date: .omitted, time: .shortened)
        time.calendar = calendar
        time.timeZone = calendar.timeZone
        time.locale = locale
        let day: String
        if calendar.isDate(date, inSameDayAs: now) {
            day = "today"
        } else if let yesterday = calendar.date(byAdding: .day, value: -1, to: now),
            calendar.isDate(date, inSameDayAs: yesterday)
        {
            day = "yesterday"
        } else {
            var style = Date.FormatStyle.dateTime.month(.abbreviated).day()
            style.calendar = calendar
            style.timeZone = calendar.timeZone
            style.locale = locale
            day = date.formatted(style)
        }
        return "\(day), \(date.formatted(time))"
    }

    public enum Direction: Sendable {
        case up, down, none
    }

    private static func magnitude(_ money: Money) -> Decimal {
        abs(money.amount)
    }

    private static func rounded(_ money: Money) -> Decimal {
        var value = money.amount
        var result = Decimal()
        NSDecimalRound(&result, &value, 0, .plain)
        return result
    }

    private static func trueMinus(_ text: String, negative: Bool) -> String {
        // A total that rounds to zero is not written as minus zero.
        let isZero = !text.contains(where: { ("1"..."9").contains($0) })
        return negative && !isZero ? "\u{2212}\(text)" : text
    }
}
