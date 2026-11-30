import Foundation

/// What a screen opened from a figure says first: what it is of, with its count and sum, so a
/// person sees the figure they clicked made up again (`docs/experience.md`, "Click-through").
public enum LeadWords {
    /// A figure's rows: "Groceries, Mar 1 to 31, 2026: 14 transactions, -557.57".
    public static func rows(
        of label: String, from: Day, to: Day, total: Int, sum: Money?, locale: Locale = .current
    ) -> String {
        let count = total == 1 ? "1 transaction" : "\(total.formatted(.number.locale(locale))) transactions"
        let span = Figures.span(from: from, to: to, locale: locale)
        guard let sum else { return "\(label), \(span): \(count)" }
        return "\(label), \(span): \(count), \(Figures.amount(sum, locale: locale))"
    }

    /// A balance made up again, from its account's opening and its rows through its day:
    /// "Everyday checking on Sep 30, 2026: $2,835.00, from 14 transactions since its money stood
    /// at $1,215.58 on Sep 24, 2026". The opening is its money alone, whatever else it held, so
    /// it never reads as an account that opened with nothing; and what changing other money
    /// for its own moved it by, which no transaction holds, is said where it is anything.
    public static func balance(
        _ on: JournalFilter.BalanceOn, total: Int, currency: String, locale: Locale = .current
    ) -> String {
        func day(_ day: Day) -> String { Figures.day(day, asOf: Day(year: 0, month: 1, day: 1), locale: locale) }
        let head = "\(on.account) on \(day(on.day)): \(Figures.cents(on.figure, currency: currency, locale: locale))"
        let count = total == 1 ? "1 transaction" : "\(total.formatted(.number.locale(locale))) transactions"
        let exchanged = on.exchanged.map {
            ", and \(Figures.cents($0, currency: currency, locale: locale)) from changing money, which no transaction holds"
        } ?? ""
        guard let opening = on.opening else { return "\(head), from \(count)\(exchanged)" }
        let value = Figures.cents(opening.value, currency: currency, locale: locale)
        let since: String
        switch opening.since {
        case "count": since = "since it was first counted at \(value) on \(day(opening.day))"
        case "difference":
            since = "since its imported ledger's \(value) on \(day(opening.day)), its difference with its bank in it"
        default: since = "since its money stood at \(value) on \(day(opening.day))"
        }
        return "\(head), from \(count) \(since)\(exchanged)"
    }
}
