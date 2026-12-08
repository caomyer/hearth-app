import Foundation

/// The Overview screen: the household's net worth and how it got here, as the viewer may see
/// it (`hearth.native.doorway.overview`).
public struct Overview: Decodable, Sendable, Equatable {
    /// When the books behind these figures were computed.
    public let computedAt: Date
    /// The day the figures are as of.
    public let asOf: Day
    public let currency: String
    /// Whether newer books are being computed right now.
    public let recomputing: Bool
    /// Whose money it shows, and the choices offered (`Whose`); nil from an older engine.
    public var whose: WhoseTold? = nil
    /// Whether anyone in the household has an account in the books yet. Until someone does,
    /// there is no figure to show: a total over nothing is not a total of zero.
    public let connected: Bool
    public let netWorth: NetWorth
    /// Net worth at the end of each month, oldest first, ending with today.
    public let history: [Point]
    /// What waits for the viewer in Review.
    public let review: Waiting
    /// Whether the viewer's statements hold any tax, so counting it as spending changes
    /// anything: the switch to count it so is offered, and applies here, only then.
    public let taxed: Bool
    /// What the viewer is called, as every page names them; nil from an older engine.
    public var you: String? = nil
    /// The newest five rows of the viewer's journal, balance checks aside, each as the journal
    /// tells it, opening at its `position` of the journal of its own day.
    public var latest: [Entry]? = nil

    /// What waits for the viewer in Review: their own rows nobody has checked, and how much of
    /// their own spending this month rests on them, when any does. Each figure is absent when
    /// there is none, the viewer may not know it, or the engine is older than it.
    public struct Waiting: Decodable, Sendable, Equatable {
        public let waiting: Int
        /// This month's own spending resting on unreviewed rows, at their suggested category,
        /// without tax, which is never spending.
        public let spending: Money?
        /// The same with the tax resting on unreviewed rows counted in it, worked out by the
        /// engine, for whoever counts tax as spending.
        public let spendingWithTax: Money?
        /// This month's own tax, which no spending figure counts.
        public let tax: Money?
        /// Of `tax`, what rests on unreviewed rows.
        public let taxUnreviewed: Money?
        /// This month's rows taking money out that nobody has said what they were yet, such as
        /// a new merchant's: in no spending total until placed in Review.
        public let unplacedSpending: Unplaced?
        /// The same, of rows bringing money in: in no income total until placed.
        public let unplacedIncome: Unplaced?
        /// What this month was booked to expense categories that are not spending, such as a
        /// retirement contribution, which no spending figure counts.
        public let notSpending: Money?
        /// Whether the figures above are of the viewer's own month: false under a choice of
        /// whose money that does not hold it whole, where every one of them is null; nil from
        /// an older engine.
        public var ownMonth: Bool? = nil
        /// Where they are not, why, in the engine's words, drawn where they would be.
        public var ownMonthSaid: String? = nil

        public init(
            waiting: Int, spending: Money? = nil, unplacedSpending: Unplaced? = nil,
            unplacedIncome: Unplaced? = nil, notSpending: Money? = nil,
            spendingWithTax: Money? = nil, tax: Money? = nil, taxUnreviewed: Money? = nil,
            ownMonth: Bool? = nil, ownMonthSaid: String? = nil
        ) {
            self.ownMonth = ownMonth
            self.ownMonthSaid = ownMonthSaid
            self.waiting = waiting
            self.spending = spending
            self.spendingWithTax = spendingWithTax
            self.tax = tax
            self.taxUnreviewed = taxUnreviewed
            self.unplacedSpending = unplacedSpending
            self.unplacedIncome = unplacedIncome
            self.notSpending = notSpending
        }
    }

    /// Rows a total leaves out as nobody has said what they were yet: how many, and how much
    /// money they moved its way.
    public struct Unplaced: Decodable, Sendable, Equatable {
        public let rows: Int
        public let moved: Money
    }

    public struct NetWorth: Decodable, Sendable, Equatable {
        public let value: Money
        /// False while a connected account's balance has not arrived: the total is not known.
        public let isKnown: Bool
        /// True when the total leaves out a part of the household, named in `without`.
        public let isPartial: Bool
        /// True when a holding has no price, so the total is at least this much.
        public let isFloor: Bool
        public let without: [String]
        /// Whose net worth it adds up, each a part the viewer may see the total of.
        public let parts: [Part]
        public let sinceMonthStart: Money?
        public let overYear: Money?
        /// What each of its figures is made of (`Lead`): the balance sheet of the day, or a
        /// total shared without its transactions; nil from an engine that does not say.
        public var leads: [String: Lead]? = nil
        /// The day the prices behind the total are from.
        public let pricedOn: Day?
        public let stalePrices: Int
        /// What it is made of, nil while it is not known or from an older engine.
        public var madeOf: MadeOf? = nil

        /// Net worth by the balance sheet's groups of the parts read in full, and each other
        /// part whose total its owners share, adding up to `total`, which is net worth exactly.
        public struct MadeOf: Decodable, Sendable, Equatable {
            public let groups: [Line]
            public let shared: [Line]
            public let total: Money
            public var leads: [String: Lead]? = nil

            public struct Line: Decodable, Sendable, Equatable, Identifiable {
                /// A group's label, as the balance sheet names it.
                public var label: String? = nil
                /// A member whose total is shared, by name.
                public var name: String? = nil
                public let value: Money
                public var isFloor: Bool? = nil
                public var leads: [String: Lead]? = nil

                public var id: String { label ?? name ?? "" }
                public var title: String { label ?? name ?? "" }
            }
        }

        /// A part of the household the total adds up: the viewer's own accounts, the joint
        /// accounts, or another member's, whose total they share.
        public struct Part: Decodable, Sendable, Equatable {
            /// As it reads in a sentence: "Avery", "the joint accounts".
            public let name: String
            public let yours: Bool
            public let joint: Bool
        }

        /// The parts of other members, whose shared totals are in the figure.
        public var others: [Part] { parts.filter { !$0.yours && !$0.joint } }

        /// What the figure is, in its own label: whose it adds up, so it is never mistaken for
        /// Statements' net worth of the viewer's own and joint accounts alone, and what it
        /// leaves out. "Household net worth, with Blake's and Casey's shared totals".
        public func label(locale: Locale = .current) -> String {
            var label = others.isEmpty ? "Net worth" : "Household net worth"
            if isFloor { label += ", at least" }
            if !others.isEmpty {
                let whose = others.map { "\($0.name)'s" }.formatted(.list(type: .and).locale(locale))
                label += ", with \(whose) shared \(others.count == 1 ? "total" : "totals")"
            }
            if isPartial {
                label += ", without " + without.formatted(.list(type: .and).locale(locale))
            }
            return label
        }
    }

    public struct Point: Decodable, Sendable, Equatable {
        public let day: Day
        public let value: Money
        public let isFloor: Bool
    }
}
