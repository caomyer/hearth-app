import Foundation

/// What the frame every screen shares says in words (`.lavish/hearth-whole.html`): the names of
/// the places, the scope bar's span, and the footnote's caveats, each a fact the engine told,
/// shortened to a line. Nothing here adds anything up.
public enum FrameWords {
    /// A change as the headline block says it, the word before the amount and no arrow, its
    /// colour said by the view: "Up $12,711", "Down $1,205", "No change".
    public static func change(_ money: Money, currency: String, locale: Locale = .current) -> String {
        let amount = Figures.total(Money(abs(money.amount)), currency: currency, locale: locale)
        switch Figures.direction(money) {
        case .none: return "No change"
        case .up: return "Up \(amount)"
        case .down: return "Down \(amount)"
        }
    }

    /// The days a month so far covers, as the scope bar says them: "Nov 1 to Nov 20, 2026".
    public static func monthSoFar(_ asOf: Day, locale: Locale = .current) -> String {
        Figures.span(from: Day(year: asOf.year, month: asOf.month, day: 1), to: asOf, locale: locale)
    }

    /// The first of the month a day is in, as a comparison says it: "Nov 1".
    public static func monthStart(_ asOf: Day, locale: Locale = .current) -> String {
        Figures.day(Day(year: asOf.year, month: asOf.month, day: 1), locale: locale)
    }

    /// The month a day is in, by its name: "November".
    public static func monthName(_ asOf: Day, locale: Locale = .current) -> String {
        Day(year: asOf.year, month: asOf.month, day: 1).date(in: Day.calendar)
            .formatted(Date.FormatStyle(locale: locale).month(.wide).utc)
    }

    /// What Home's net worth adds up, beside its heading: whose, the day, and what it takes in
    /// or leaves out, as its full label says (`Overview.NetWorth.label`): "Household, Nov 20,
    /// with Blake's and Casey's shared totals", "Nov 20, at least".
    public static func netWorthSub(_ worth: Overview.NetWorth, asOf: Day, locale: Locale = .current) -> String {
        netWorthSubs(worth, asOf: asOf, locale: locale)[0]
    }

    /// The same, then shorter, each without its last part, down to whose and the day:
    /// "Household, Nov 20, with Blake's shared total", "Household, Nov 20". The whole is the
    /// heading's help (`Overview.NetWorth.label`).
    public static func netWorthSubs(_ worth: Overview.NetWorth, asOf: Day, locale: Locale = .current) -> [String] {
        let said = netWorthParts(worth, asOf: asOf, locale: locale)
        // Never shorter than whose and the day.
        let least = worth.others.isEmpty ? 1 : 2
        return (least...said.count).reversed().map { said.prefix($0).joined(separator: ", ") }
    }

    private static func netWorthParts(_ worth: Overview.NetWorth, asOf: Day, locale: Locale) -> [String] {
        var said: [String] = []
        if !worth.others.isEmpty { said.append("Household") }
        said.append(Figures.day(asOf, locale: locale))
        if worth.isFloor { said.append("at least") }
        if !worth.others.isEmpty {
            let whose = worth.others.map { "\($0.name)'s" }.formatted(.list(type: .and).locale(locale))
            said.append("with \(whose) shared \(worth.others.count == 1 ? "total" : "totals")")
        }
        if worth.isPartial {
            said.append("without " + worth.without.formatted(.list(type: .and).locale(locale)))
        }
        return said
    }

    /// A footnote's line, then the line without its last sentence, and so on to its first:
    /// what the footnote draws, the first of them that fits whole, so a caveat is never cut
    /// mid-sentence.
    public static func shortened(_ text: String) -> [String] {
        var sentences: [String] = []
        var rest = Substring(text)
        while let end = rest.range(of: ". ") {
            sentences.append(String(rest[..<rest.index(after: end.lowerBound)]))
            rest = rest[end.upperBound...]
        }
        if !rest.isEmpty { sentences.append(String(rest)) }
        guard sentences.count > 1 else { return [text] }
        return (1...sentences.count).reversed().map { sentences.prefix($0).joined(separator: " ") }
    }

    /// When the figures on a screen were worked out: "Figures as of today, 12:00 PM."
    public static func asOf(
        _ computed: Date, now: Date = .now, calendar: Calendar = .current, locale: Locale = .current
    ) -> String {
        "Figures as of \(Figures.moment(computed, now: now, calendar: calendar, locale: locale))."
    }

    /// Home's footnote, one fact or two to a line: when the figures were worked out and how old
    /// their prices are; what waits in Review and how much of this month's own spending rests
    /// on it, with this month's tax, which no spending figure counts; and what no total holds
    /// yet. Every amount is the engine's own (`Overview.Waiting`).
    public static func homeFootnote(
        _ overview: Overview, withTax: Bool, spending: Spending? = nil, now: Date = .now,
        calendar: Calendar = .current,
        locale: Locale = .current
    ) -> [String] {
        let currency = overview.currency
        let month = monthName(overview.asOf, locale: locale)
        var lines: [String] = []

        var first = "Figures as of \(Figures.moment(overview.computedAt, now: now, calendar: calendar, locale: locale))"
        if let priced = overview.netWorth.pricedOn {
            first += ", prices from \(Figures.day(priced, asOf: overview.asOf, locale: locale))"
        }
        first += "."
        let stale = overview.netWorth.stalePrices
        if stale > 0 {
            first += stale == 1 ? " One price is older." : " \(stale.formatted()) prices are older."
        }
        lines.append(first)

        let waiting = overview.review
        var review: [String] = []
        if let spending {
            // The month's own figure, as Spending says it, never a second one.
            if let line = SpendingWords.unreviewed(spending, locale: locale) { review.append(line) }
        } else if waiting.waiting > 0 {
            var line = "\(ReviewWords.transactions(waiting.waiting)) not reviewed yet"
            let (amount, what) =
                withTax ? (waiting.spendingWithTax, "spending and tax") : (waiting.spending, "spending")
            if let amount {
                line += ", \(Figures.total(amount, currency: currency, locale: locale)) of \(month)'s \(what) in accounts you alone own"
            }
            review.append(line + ".")
        }
        if let tax = ReviewWords.tax(waiting, withTax: withTax, currency: currency, locale: locale) {
            review.append(tax)
        }
        if !review.isEmpty { lines.append(review.joined(separator: " ")) }

        var apart: [String] = []
        if let spending, let line = SpendingWords.unplaced(spending, locale: locale) {
            apart.append(line)
        }
        for (found, total) in [(waiting.unplacedSpending, "spending"), (waiting.unplacedIncome, "income")] {
            // Spending's own rows with no category yet are said as Spending says them.
            if spending != nil, total == "spending" { continue }
            guard let found, found.rows > 0 else { continue }
            let money = Figures.total(found.moved, currency: currency, locale: locale)
            let one = found.rows == 1
            apart.append(
                "\(ReviewWords.transactions(found.rows)) of \(money) \(one ? "is" : "are") in no \(total) total until placed in Review.")
        }
        if let kept = waiting.notSpending {
            apart.append("\(Figures.total(kept, currency: currency, locale: locale)) booked as not spending is not counted as spending.")
        }
        if !apart.isEmpty { lines.append(apart.joined(separator: " ")) }
        return lines
    }

    /// Where the prices Investments shows came from and when they were fetched, as its
    /// footnote says it: "Prices from Yahoo Finance, fetched today, 12:00 PM, except where marked."
    public static func prices(
        _ holdings: Holdings, now: Date = .now, calendar: Calendar = .current, locale: Locale = .current
    ) -> String? {
        let prices = holdings.accounts.flatMap(\.held).compactMap(\.price)
        guard let fetched = prices.map(\.fetchedAt).max() else { return nil }
        let sources = Set(prices.map(\.source)).sorted().map(Holdings.source)
        let named = sources.formatted(.list(type: .and).locale(locale))
        let moment = Figures.moment(fetched, now: now, calendar: calendar, locale: locale)
        return "Each price is kept with its source and time: \(named), fetched \(moment)."
    }

    /// A holding's price that is older than its source should lag, as a line of Needs you
    /// says it: "International Index price is 7 days old".
    public static func stale(_ held: Holdings.Held) -> String? {
        guard held.freshness == .stale, let price = held.price else { return nil }
        let name = held.name ?? held.ticker ?? held.symbol
        let age = price.age == 1 ? "1 day old" : "\(price.age.formatted()) days old"
        return "\(name) price is \(age)"
    }
}
