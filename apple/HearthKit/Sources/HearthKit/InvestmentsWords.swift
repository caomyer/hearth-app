import Foundation

/// What Investments says in the frame every screen shares (`.lavish/hearth-whole.html`,
/// `#investments`): its headline, each holding's price and its day on the holding's own row,
/// and every caveat shortened to a line of the footnote. Nothing here adds anything up: every
/// amount is the engine's own (`Holdings`).
public enum InvestmentsWords {
    /// What the headline's figure is: "Investments you can see, at market value".
    public static func label(atCost: Bool) -> String {
        "Investments you can see, at \(atCost ? "cost" : "market value")"
    }

    /// The headline's one comparison: what the holdings shown have gained and not realised,
    /// its sign and word together ("+$48,930 gain"), then what it is ("not yet realised").
    public static func gain(_ totals: Holdings.Totals, currency: String, locale: Locale = .current) -> (
        change: String, direction: Figures.Direction, against: String
    ) {
        let direction = Figures.gainDirection(totals.gain, whole: true)
        let amount = Figures.total(Money(abs(totals.gain.amount)), currency: currency, locale: locale)
        let against = totals.ungained > 0 ? "not yet realised, without some" : "not yet realised"
        switch direction {
        case .none: return ("No gain or loss", .none, against)
        case .up: return ("+\(amount) gain", .up, against)
        case .down: return ("\u{2212}\(amount) loss", .down, against)
        }
    }

    /// The price a holding is valued at, as its row's Price column writes it: to the cent,
    /// without the currency, "96.76"; nil where it has none.
    public static func price(_ held: Holdings.Held, locale: Locale = .current) -> String? {
        guard !held.isCash, let price = held.price else { return nil }
        return Figures.amount(price.value, signed: false, locale: locale)
    }

    /// Which day a holding's price is of, as its row's "Price from" says it: "Nov 19 close";
    /// an old one with its age, "Nov 13 close, 7 days old"; "Held as cash", "No price".
    public static func priceFrom(_ held: Holdings.Held, locale: Locale = .current) -> String {
        if held.isCash { return "Held as cash" }
        guard let price = held.price else {
            if let other = held.pricedIn { return "Priced only in \(other)" }
            return "No price"
        }
        var said = Figures.day(price.day, locale: locale) + (price.isLedgers ? " price" : " close")
        if held.freshness == .stale {
            said += ", " + (price.age == 1 ? "1 day old" : "\(price.age.formatted()) days old")
        } else if price.source == "hand" {
            said += ", by hand"
        }
        return said
    }

    /// What a holding has gained and not realised, as its row writes it: signed, to the cent,
    /// without the currency, "+12,358.71"; nil where it has no gain to say.
    public static func rowGain(_ held: Holdings.Held, locale: Locale = .current) -> String? {
        guard !held.isCash, let gain = held.gain else { return nil }
        return Figures.amount(gain, locale: locale)
    }

    /// Why a holding's row says no gain: no price to value it at, or no cost in the books.
    public static func noGain(_ held: Holdings.Held) -> String {
        held.isCash ? "" : held.value == nil ? "No price" : "No cost"
    }

    /// An account's gain, or the total's, as its line writes it: "+21,101.11".
    public static func gain(_ money: Money, locale: Locale = .current) -> String {
        Figures.amount(money, locale: locale)
    }

    /// A total at market value or at cost, to the cent as the list's lines are, and "at least"
    /// when it leaves a holding out: "$127,373.15".
    public static func total(_ totals: Holdings.Totals, atCost: Bool, currency: String, locale: Locale = .current) -> String {
        let text = Figures.cents(atCost ? totals.cost : totals.value, currency: currency, locale: locale)
        return (atCost ? totals.uncosted : totals.unpriced) > 0 ? "at least \(text)" : text
    }

    /// The holding's inspector, under its value: "640.000 units at $64.76, the Nov 13 close".
    public static func madeOf(_ held: Holdings.Held, currency: String, locale: Locale = .current) -> String? {
        guard !held.isCash, let price = held.price else { return nil }
        let units = Figures.units(held.units, locale: locale)
        let day = Figures.day(price.day, locale: locale) + (price.isLedgers ? " price" : " close")
        return "\(units) units at \(Figures.cents(price.value, currency: currency, locale: locale)), the \(day)"
    }

    /// Where a holding's price came from, said in a sentence, an old one saying it may be off:
    /// "Invented for the sample reported $64.76 for the Nov 13 close and nothing since. Its
    /// value uses that price, 7 days old, until a newer one arrives."
    public static func source(_ held: Holdings.Held, currency: String, locale: Locale = .current) -> String {
        guard let price = held.price else {
            if let other = held.pricedIn {
                return "Its only price is in \(other), which hearth does not convert, so it is left out of every total, which is then at least what it says."
            }
            return "It has no price at all, so it is left out of every total, which is then at least what it says."
        }
        let value = Figures.cents(price.value, currency: currency, locale: locale)
        let day = Figures.day(price.day, locale: locale)
        let age = price.age == 1 ? "1 day old" : "\(price.age.formatted()) days old"
        if price.isLedgers {
            let said = "Your ledger states \(value) for \(day)."
            return held.freshness == .stale
                ? "\(said) It states no newer price, so its value uses that one, \(age), and may be off."
                : said
        }
        let from = price.sourceText
        if held.freshness == .stale {
            return "\(from): \(value) for the \(day) close, and nothing since. Its value uses that price, \(age), so it may be off until a newer one arrives."
        }
        return "\(from): \(value) for the \(day) close."
    }

    /// Investments' footnote, each line one or two facts: the day the prices are of and when
    /// the figures were worked out; each holding valued at an old price, and each with none,
    /// once whichever accounts hold it; what a total leaves out; where the prices came from.
    public static func footnote(
        _ holdings: Holdings, atCost: Bool, now: Date = .now, calendar: Calendar = .current,
        locale: Locale = .current
    ) -> [String] {
        var lines: [String] = []
        var first: [String] = []
        if !atCost, let day = holdings.pricedOn {
            let stale = holdings.accounts.flatMap(\.held).contains { $0.freshness != .current && !$0.isCash }
            first.append("Prices as of the \(Figures.day(day, locale: locale)) close\(stale ? ", except where marked" : "").")
        }
        first.append(FrameWords.asOf(holdings.computedAt, now: now, calendar: calendar, locale: locale))
        lines.append(first.joined(separator: " "))

        var marked: [String] = []
        var said = Set<String>()
        for held in holdings.accounts.flatMap(\.held) where !held.isCash && held.freshness != .current {
            guard said.insert(held.symbol).inserted else { continue }
            let name = held.title
            if let price = held.price {
                let age = price.age == 1 ? "1 day old" : "\(price.age.formatted()) days old"
                marked.append("\(name)'s price is \(age), so its value may be off.")
            } else if let other = held.pricedIn {
                marked.append("\(name) is priced only in \(other), so it is in no total.")
            } else {
                marked.append("\(name) has no price, so it is in no total.")
            }
        }
        marked += Holdings.leavesOut(holdings.totals, atCost: atCost)
        if let prices = provenance(holdings, now: now, calendar: calendar, locale: locale) {
            marked.append(prices)
        }
        if !marked.isEmpty { lines.append(marked.joined(separator: " ")) }
        return lines
    }

    /// The footnote's sentences, each told what it is (`FootnoteSentence.Kind`): the day the
    /// prices are of explains, and when the figures were worked out may give way; each holding
    /// at an old price or none, and what a total leaves out, never do; where the prices came
    /// from explains. As `footnote` words them, on its two lines.
    public static func footnoteSentences(
        _ holdings: Holdings, atCost: Bool, now: Date = .now, calendar: Calendar = .current,
        locale: Locale = .current
    ) -> [FootnoteSentence] {
        var said: [FootnoteSentence] = []
        if !atCost, let day = holdings.pricedOn {
            let stale = holdings.accounts.flatMap(\.held).contains { $0.freshness != .current && !$0.isCash }
            said.append(FootnoteSentence(
                "Prices as of the \(Figures.day(day, locale: locale)) close\(stale ? ", except where marked" : "").", .explains,
                identifier: "holdings.priced", startsLine: true))
        }
        said.append(FootnoteSentence(
            FrameWords.asOf(holdings.computedAt, now: now, calendar: calendar, locale: locale), .asOf,
            identifier: "holdings.priced", startsLine: said.isEmpty))
        var second: [FootnoteSentence] = []
        func add(_ text: String, _ kind: FootnoteSentence.Kind) {
            second.append(FootnoteSentence(text, kind, identifier: "holdings.provenance", startsLine: second.isEmpty))
        }
        var told = Set<String>()
        for held in holdings.accounts.flatMap(\.held) where !held.isCash && held.freshness != .current {
            guard told.insert(held.symbol).inserted else { continue }
            if let price = held.price {
                let age = price.age == 1 ? "1 day old" : "\(price.age.formatted()) days old"
                add("\(held.title)'s price is \(age), so its value may be off.", .caveat)
            } else if let other = held.pricedIn {
                add("\(held.title) is priced only in \(other), so it is in no total.", .caveat)
            } else {
                add("\(held.title) has no price, so it is in no total.", .caveat)
            }
        }
        for line in Holdings.leavesOut(holdings.totals, atCost: atCost) { add(line, .caveat) }
        if let prices = provenance(holdings, now: now, calendar: calendar, locale: locale) { add(prices, .explains) }
        return said + second
    }

    /// Where the prices came from and when they were fetched, each holding's in full in its
    /// inspector: "Prices from Invented for the sample, fetched Nov 20, 6:00 AM."
    public static func provenance(
        _ holdings: Holdings, now: Date = .now, calendar: Calendar = .current, locale: Locale = .current
    ) -> String? {
        let prices = holdings.accounts.flatMap(\.held).compactMap(\.price)
        guard let fetched = prices.filter({ !$0.isLedgers }).map(\.fetchedAt).max() ?? prices.map(\.fetchedAt).max() else {
            return nil
        }
        let sources = Set(prices.map(\.source)).sorted().map(Holdings.source)
        let named = sources.formatted(.list(type: .and).locale(locale))
        let moment = Figures.moment(fetched, now: now, calendar: calendar, locale: locale)
        return "Prices from \(named), fetched \(moment)."
    }
}
