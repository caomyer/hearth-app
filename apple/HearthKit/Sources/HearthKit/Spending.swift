import Foundation

/// The Spending screen, and Home's row of three: what a month cost, by category, against the
/// usual month, beside twelve months of spending and income and the money out that is not
/// spending (`hearth.native.spending`, `docs/spending.md`). Every figure is the engine's own.
///
/// Read leniently: a field a newer engine adds is ignored, and one an older engine leaves
/// out reads as not known, never as nothing.
public struct Spending: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    /// Whose money it shows, and the choices offered (`Whose`); nil from an older engine.
    public var whose: WhoseTold? = nil
    /// The month asked, `YYYY-MM`.
    public let month: String
    /// Its days: so far while it is not over, else the whole month.
    public let period: StatementPeriod
    /// Whether the month is not over yet.
    public let soFar: Bool
    /// The day of the month it has reached while it is not over.
    public let through: Int?
    /// Whether the books hold the whole month for every part read.
    public let covered: Bool
    public let scope: StatementScope
    /// What the statements call pay: "Pay before tax".
    public let payLabel: String?
    public let spending: Money
    public let income: Money
    public let pay: Money?
    public let tax: Money?
    /// Pay less tax and spending (`Flows.saved`).
    public let saved: Money?
    /// Amounts booked before anything priced them, at the first price there was.
    public let later: Int
    public let usual: Usual
    public let categories: [Category]
    /// The household's groups, in its order, each with its categories (`docs/categories.md`,
    /// "Where a label is read"); nil from an older engine.
    public var groups: [Group]? = nil
    public let notCounted: [NotCounted]
    /// The eleven months before the one asked, and the month asked, oldest first.
    public let columns: [Column]
    public let unreviewed: StatementUnreviewed?
    /// What the figures lead to (`Lead`).
    public let leads: [String: Lead]?
    /// The journal asks the figures' `rows` leads name (`Lead.journal`).
    public let asks: [Given]?

    /// The usual month: the mean of the full months among the eleven before. Not known while
    /// fewer than three are: then every figure here is nil and `months` is 0.
    public struct Usual: Decodable, Sendable, Equatable {
        public let months: Int
        public let month: Money?
        /// Through the same day of the month, while the month asked is not over.
        public let byDay: Money?
        public let leads: [String: Lead]?
    }

    /// One spending category: its money over the month, against its usual month.
    public struct Category: Decodable, Sendable, Equatable, Identifiable {
        public let name: String
        public let label: String
        public let parent: String?
        /// How far down the books' tree it is, to indent it by.
        public let depth: Int
        public let amount: Money
        /// Its money over spending, a ratio; nil while spending is not more than nothing.
        public let share: Money?
        public let usual: Money?
        /// The rows that book to it.
        public let rows: Int
        /// Its money in each of the twelve months, the last the month asked.
        public let months: [Money]?
        public let unreviewed: Waiting?
        public let leads: [String: Lead]?

        public var id: String { name }
    }

    /// What of a figure rests on rows nobody has reviewed yet.
    public struct Waiting: Decodable, Sendable, Equatable {
        public let amount: Money
        public let rows: Int
    }

    /// Money out of the month that is not spending: tax, saving and investing, what moved
    /// between the viewer's accounts, and what nobody has placed yet.
    public struct NotCounted: Decodable, Sendable, Equatable, Identifiable {
        public let key: String
        public let label: String
        public let amount: Money
        public let rows: Int
        /// Moves in a currency nothing converts, left out of `amount`, by currency.
        public let leftOut: [LeftOut]?
        public let leads: [String: Lead]?

        public var id: String { key }
    }

    public struct LeftOut: Decodable, Sendable, Equatable {
        public let currency: String
        public let rows: Int
    }

    /// One of the twelve months.
    public struct Column: Decodable, Sendable, Equatable, Identifiable {
        public let month: String
        public let from: Day
        public let to: Day
        /// The month asked, its days so far.
        public let partial: Bool
        /// Whether the books hold it in full.
        public let covered: Bool
        /// Whether the usual month is a mean of it among others.
        public let usual: Bool
        public let spending: Money
        public let income: Money
        public let byDay: Money?
        public let later: Int?
        public let unreviewed: StatementUnreviewed?
        public let leads: [String: Lead]?

        public var id: String { month }
    }

    /// One of the household's groups of spending: a group a member made, a branch of the
    /// ledger's tree, or the categories in no group, whose name and label are null. Its money,
    /// months and usual month are its categories', added up as written.
    public struct Group: Decodable, Sendable, Equatable, Identifiable {
        public let name: String?
        public let label: String?
        public let made: Bool
        public let amount: Money
        public let usual: Money?
        public let months: [Money]?
        /// Its categories, by ledger name, in the household's order.
        public let categories: [String]
        public let leads: [String: Lead]?

        public var id: String { name ?? "" }
    }

    /// The categories by the household's groups, in its order, each group with its categories
    /// as `categories` tells them; any category no group names after them, as no group. One
    /// group of them all from an engine that sends none.
    public var grouped: [(group: Group?, categories: [Category])] {
        guard let groups, !groups.isEmpty else { return [(nil, categories)] }
        let byName = Dictionary(categories.map { ($0.name, $0) }, uniquingKeysWith: { first, _ in first })
        var listed: [(group: Group?, categories: [Category])] = groups.map { group in
            (group, group.categories.compactMap { byName[$0] })
        }
        let placed = Set(groups.flatMap(\.categories))
        let rest = categories.filter { !placed.contains($0.name) }
        if !rest.isEmpty { listed.append((nil, rest)) }
        return listed
    }

    /// The first day of the month asked.
    public var first: Day { period.from }

    /// The journal a figure leads to, by its lead's key, over the month asked or a column's days.
    public func journal(_ lead: Lead?, column: Column? = nil) -> Given? {
        lead?.journal(asks: asks ?? [], period: period, column: column.map { ($0.from, $0.to) })
    }
}
