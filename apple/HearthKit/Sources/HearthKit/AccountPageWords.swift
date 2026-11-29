import Foundation

/// What an account's own page says of its balance over time: where its running balance
/// starts, and how much of its balance rests on rows nobody has reviewed yet.
extension AccountPage {
    /// Where a carried account's running balance starts, so its first balance is never a
    /// number from nowhere: "Running balance from the imported ledger's balance on Sep 2,
    /// 2026". Nil when it runs from the account's first entry.
    public func runningStart(locale: Locale = .current) -> String? {
        guard let day = runsFrom else { return nil }
        return "Running balance from the imported ledger's balance on \(Figures.day(day, asOf: Day(year: 0, month: 1, day: 1), locale: locale))"
    }

    /// How much of the balance rests on rows nobody has reviewed yet: "3 rows not reviewed
    /// yet moved −61.30 of it". Nil when none do, or the viewer is not told.
    public func reviewNote(locale: Locale = .current) -> String? {
        guard let onReview, onReview.rows > 0 else { return nil }
        let rows = onReview.rows == 1 ? "1 row" : "\(onReview.rows.formatted(.number.locale(locale))) rows"
        return "\(rows) not reviewed yet moved \(Figures.amount(onReview.moved, signed: false, locale: locale)) of it"
    }

    /// Whether the page has a line over time to draw: two points or more.
    public var hasLine: Bool { (balances?.count ?? 0) >= 2 }

    /// Whether any point leaves out a holding with no price, so the line is at least that.
    public var lineIsFloor: Bool { balances?.contains(where: \.isFloor) ?? false }
}
