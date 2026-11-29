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
}
