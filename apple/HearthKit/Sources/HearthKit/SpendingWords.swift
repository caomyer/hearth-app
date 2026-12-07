import Foundation

/// How the Spending screen and Home's row of three say the engine's spending answer
/// (`Spending`): labels, the one comparison against the usual month, and the footnote. It
/// compares two of the engine's figures to say which is larger; it works no figure out.
public enum SpendingWords {
    /// What the headline figure is: "Spent, Oct 1 to Oct 20", or of a whole month "Spent in
    /// September 2026".
    public static func spent(_ spending: Spending, locale: Locale = .current) -> String {
        if spending.soFar {
            return "Spent, " + Figures.span(from: spending.period.from, to: spending.period.to, locale: locale)
                .replacingOccurrences(of: ", \(spending.period.to.year)", with: "")
        }
        return "Spent in \(monthYear(spending.period.from, locale: locale))"
    }

    /// The month a day is in, written out: "September 2026".
    public static func monthYear(_ day: Day, locale: Locale = .current) -> String {
        day.date(in: Day.calendar).formatted(Date.FormatStyle(locale: locale).month(.wide).year().utc)
    }

    /// A month by its short name, "Nov", for the twelve months' axis.
    public static func monthLetter(_ column: Spending.Column, locale: Locale = .current) -> String {
        column.from.date(in: Day.calendar).formatted(Date.FormatStyle(locale: locale).month(.abbreviated).utc)
    }

    /// The months the scope bar offers, newest first, by name: the month asked and the eleven
    /// before it, as the answer's columns are; the books' own month is "This month".
    public static func monthChoice(_ first: Day, asOf: Day, locale: Locale = .current) -> String {
        if first.year == asOf.year, first.month == asOf.month { return "This month" }
        return monthYear(first, locale: locale)
    }

    /// Which way the month stands against the usual: less, more or the same, against the
    /// usual by this day while it is not over and the usual month once it is. Nil while there
    /// is no usual month yet.
    public enum Against: Sendable, Equatable {
        case less, more, same
    }

    /// The usual the month is set against: by this day while it is not over, else the month.
    public static func usualAgainst(_ spending: Spending) -> Money? {
        spending.soFar ? spending.usual.byDay : spending.usual.month
    }

    public static func against(_ spending: Spending) -> Against? {
        guard let usual = usualAgainst(spending) else { return nil }
        let spent = whole(spending.spending)
        let then = whole(usual)
        if spent == then { return .same }
        return spent < then ? .less : .more
    }

    /// The comparison under the headline, its first words coloured by the view: "Less than
    /// usual" "by this day, usual $1,126"; or, with too little history, nothing to set it
    /// against, said as such.
    /// A figure as a total is written, to the whole unit: what is compared is what is read.
    private static func whole(_ money: Money) -> Decimal {
        var value = money.amount
        var result = Decimal()
        NSDecimalRound(&result, &value, 0, .plain)
        return result
    }

    public static func comparison(
        _ spending: Spending, locale: Locale = .current
    ) -> (change: String, against: String) {
        guard let usual = usualAgainst(spending), let way = against(spending) else {
            return ("", notEnoughHistory)
        }
        let money = Figures.total(usual, currency: spending.currency, locale: locale)
        let words: String
        switch way {
        case .less: words = "Less than usual"
        case .more: words = "More than usual"
        case .same: words = "As usual"
        }
        let when = spending.soFar ? "by this day" : "for a month"
        return (words, "\(when), usual \(money)")
    }

    /// Said wherever a usual figure would be, while the books hold fewer than three full months.
    public static let notEnoughHistory = "Not enough history yet for a usual month"

    /// The usual by this day, beside the pace: "Usual by Oct 20: $1,126".
    public static func usualByDay(_ spending: Spending, locale: Locale = .current) -> String? {
        guard spending.soFar, let byDay = spending.usual.byDay else { return nil }
        return "Usual by \(Figures.day(spending.period.to, locale: locale)): \(Figures.total(byDay, currency: spending.currency, locale: locale))"
    }

    /// The usual month, beside the pace: "Usual month: $1,166", and how many months it is of.
    public static func usualMonth(_ spending: Spending, locale: Locale = .current) -> String? {
        guard let month = spending.usual.month else { return nil }
        return "Usual month: \(Figures.total(month, currency: spending.currency, locale: locale))"
    }

    /// A share of spending, in whole percent: "4%", "under 1%".
    public static func share(_ share: Money?, locale: Locale = .current) -> String {
        guard let share else { return "" }
        let percent = share.amount * 100
        if percent > 0, percent < Decimal(string: "0.5")! { return "under 1%" }
        return percent.formatted(.number.precision(.fractionLength(0)).locale(locale)) + "%"
    }

    /// What saved is, under its figure: pay, never all income, is what it is of.
    public static let savedOf = "Pay less tax and spending"

    /// What income is, under its figure.
    public static let incomeOf = "Everything that came in"

    /// How many rows a line of money not counted as spending is: "1 transaction", "2 moved".
    public static func rows(_ line: Spending.NotCounted) -> String {
        if line.key == "moved" { return "\(line.rows.formatted()) moved" }
        return ReviewWords.transactions(line.rows)
    }

    /// What a line leaves out, beside its figure: "1 in EUR not counted".
    public static func leftOut(_ line: Spending.NotCounted) -> String? {
        guard let left = line.leftOut, !left.isEmpty else { return nil }
        return left.map { "\($0.rows.formatted()) in \($0.currency)" }.formatted(.list(type: .and)) + " not counted"
    }

    /// A category's rows and its usual month, under its name in the inspector:
    /// "2 transactions · usual month $31", or "Not enough history yet".
    public static func categorySub(_ category: Spending.Category, currency: String, locale: Locale = .current) -> String {
        var said = ReviewWords.transactions(category.rows)
        if let usual = category.usual {
            said += " \u{00B7} usual month \(Figures.total(usual, currency: currency, locale: locale))"
        } else {
            said += " \u{00B7} not enough history yet for a usual month"
        }
        return said
    }

    /// What of a category rests on rows nobody has reviewed: "1 of these is not reviewed yet,
    /// $12, counted at what Hearth suggests."
    public static func categoryWaiting(_ category: Spending.Category, currency: String, locale: Locale = .current) -> String? {
        guard let waiting = category.unreviewed, waiting.rows > 0 else { return nil }
        let money = Figures.total(waiting.amount, currency: currency, locale: locale)
        let verb = waiting.rows == 1 ? "is" : "are"
        return "\(waiting.rows.formatted()) of these \(verb) not reviewed yet, \(money), counted at what hearth suggests."
    }

    /// What of the month's spending rests on rows nobody has reviewed, from the answer's own
    /// `unreviewed` block (`rows`, and `spending`, without tax): "2 transactions not reviewed
    /// yet, $12 of this month's spending." Home and Spending both say exactly this.
    public static func unreviewed(_ spending: Spending, locale: Locale = .current) -> String? {
        guard let waiting = spending.unreviewed, waiting.rows > 0 else { return nil }
        var said = "\(ReviewWords.transactions(waiting.rows)) not reviewed yet"
        if waiting.spending.amount != 0 {
            let month = spending.soFar ? "this month's" : "\(FrameWords.monthName(spending.period.from, locale: locale))'s"
            said += ", \(Figures.total(waiting.spending, currency: spending.currency, locale: locale)) of \(month) spending"
        }
        return said + "."
    }

    /// The month's rows nobody has said what they were yet, from the same block (`unplaced`,
    /// `unplaced_out`): "1 transaction with no category yet, $23, in no total until placed."
    public static func unplaced(_ spending: Spending, locale: Locale = .current) -> String? {
        guard let waiting = spending.unreviewed, waiting.unplaced > 0 else { return nil }
        let money = Figures.total(waiting.unplacedOut, currency: spending.currency, locale: locale)
        return "\(ReviewWords.transactions(waiting.unplaced)) with no category yet, \(money), in no total until placed."
    }

    /// Whose accounts a statement's figures are without: "Without Blake's and Casey's accounts."
    public static func without(_ scope: StatementScope, locale: Locale = .current) -> String? {
        guard !scope.without.isEmpty else { return nil }
        let members = scope.without.filter { $0 != "Joint accounts" }.map { "\($0)'s" }
        var left: [String] = []
        if !members.isEmpty { left.append(members.formatted(.list(type: .and).locale(locale)) + " accounts") }
        if scope.without.contains("Joint accounts") { left.append("the joint accounts") }
        return "Without " + left.formatted(.list(type: .and).locale(locale)) + "."
    }

    /// The footnote's sentences: when the figures were worked out, which may give way, then
    /// what rests on rows nobody has reviewed, whose accounts it is without, what nothing has
    /// placed yet, what was priced late and whether the books hold the whole month, none of
    /// which ever gives way (`FrameWords.footnoteLines`).
    public static func footnote(
        _ spending: Spending, now: Date = .now, calendar: Calendar = .current, locale: Locale = .current
    ) -> [FootnoteSentence] {
        var said = [
            FootnoteSentence(
                FrameWords.asOf(spending.computedAt, now: now, calendar: calendar, locale: locale), .asOf,
                identifier: "spending.asOf")
        ]
        let caveats = [
            spending.recomputing ? CategoriesWords.recomputing : nil,
            unreviewed(spending, locale: locale),
            without(spending.scope, locale: locale),
            spending.scope.leavesOut.map { "Without \($0)." },
            unplaced(spending, locale: locale),
            StatementWords.later(spending.later),
            spending.covered ? nil : "The books do not hold all of this month.",
        ]
        said += caveats.compactMap { $0 }.map { FootnoteSentence($0, .caveat, identifier: "spending.footnote") }
        return said
    }
}
