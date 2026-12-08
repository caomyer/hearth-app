import Foundation

/// Every account the viewer may see, grouped: theirs by kind, then those hearth does not see,
/// then other members' they may see into, by whose they are (`hearth.native.doorway.accounts`).
public struct Accounts: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    /// Whose money it shows, and the choices offered (`Whose`); nil from an older engine.
    public var whose: WhoseTold? = nil
    public let groups: [Group]
    /// What the balances listed in the books' currency add up to, and what that changed by
    /// since the month began; nil from an engine that does not say.
    public var total: Total? = nil
    /// Each part of the household none of whose accounts the viewer may see, by name, and
    /// whether its total is inside the household's net worth, as Holdings names them; nil
    /// from an engine that does not say.
    public var withheld: [Holdings.Withheld]? = nil

    /// What the balances listed add up to, the engine's own sum: each a leaf written to the
    /// cent, added as it is listed.
    public struct Total: Decodable, Sendable, Equatable {
        /// Nil where no balance listed is one the viewer is told: never zero.
        public var value: Money? = nil
        /// How many balances it adds up, of the accounts listed.
        public var counted: Int? = nil
        public var listed: Int? = nil
        /// What it changed by since the end of the month before; nil where any account's
        /// change is not told.
        public var sinceMonthStart: Money? = nil

        public init(value: Money? = nil, counted: Int? = nil, listed: Int? = nil, sinceMonthStart: Money? = nil) {
            self.value = value
            self.counted = counted
            self.listed = listed
            self.sinceMonthStart = sinceMonthStart
        }
    }

    public struct Group: Decodable, Sendable, Equatable, Identifiable {
        public let name: String
        /// Whether these are the viewer's own accounts, alone or jointly.
        public let yours: Bool
        public let accounts: [Account]
        /// Its accounts as the ledger nests them, under the kind the group already says.
        public let tree: [Node]
        /// What all of them add up to; nil where any balance is not told, or not known.
        public let total: Subtotal?

        public var id: String { name }
    }

    /// One place in a group's tree: an account, a parent of some, or both.
    public struct Node: Decodable, Sendable, Equatable, Identifiable {
        /// The household's own name for the account, else the last part of `path`.
        public let name: String
        /// Where the ledger keeps it, in full; nil for an account of another member's, whose
        /// ledger's names are theirs.
        public let path: String?
        /// The account kept here, by its id; nil for a parent only.
        public let account: String?
        /// For a parent, what everything beneath it adds up to; nil for an account with
        /// nothing beneath it, and wherever any balance beneath it is not told or not known.
        public let total: Subtotal?
        public let children: [Node]

        /// The place, by its path, or by its account where the viewer is told no path.
        public var id: String { path ?? "account \(account ?? name)" }
    }

    /// What accounts add up to, the engine's sum.
    public struct Subtotal: Decodable, Sendable, Equatable {
        public let value: Money
        /// It leaves out a holding with no price, so it is at least `value`.
        public let isFloor: Bool
    }

    /// The account with this id, wherever it is listed.
    public func account(_ id: String) -> Account? {
        groups.lazy.flatMap(\.accounts).first { $0.id == id }
    }
}

/// One account's own page: the account as it is listed, and how far its history reaches.
public struct AccountPage: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    public let account: Account
    /// Each source of its history, and the days it covers. Empty when its transactions are not
    /// the viewer's to see.
    public let history: [Span]
    /// The days of a carried account's history that neither its imported ledger nor its bank
    /// holds, told with its transactions.
    public let unseen: Days?
    /// For an account its imported ledger holds back, how far its data reaches until the day
    /// its bank's transactions are brought in from, told with its transactions.
    public let heldBack: HeldBack?
    /// What it held at the end of each month the books know it on, then today, the last being
    /// its balance; nil when its balance is not the viewer's to see, empty when no day of it is
    /// known.
    public var balances: [Point]? = nil
    /// What it holds, exactly as Holdings lists it; nil for an account Holdings does not list.
    public var held: Holdings.HeldAccount? = nil
    /// How many of the rows its running balance runs through nobody has reviewed yet, and what
    /// they moved it by; nil wherever the journal tells it no running balance.
    public var onReview: OnReview? = nil
    /// The day of a carried account's last difference with its bank, which its running balance
    /// starts after, from the imported ledger's balance then; nil when it runs from its first
    /// entry, or is not told.
    public var runsFrom: Day? = nil
    /// What it held before the first entry its running balance runs through, and the day it
    /// came to hold it: its balance on any day since is this and its rows from then; nil
    /// wherever the running balance is not told.
    public var opening: Opening? = nil

    public struct Opening: Decodable, Sendable, Hashable {
        public let day: Day
        public let value: Money
        /// What its running balance starts again from, where it does not run from the
        /// account's first entry: `difference`, a carried account's imported ledger with its
        /// difference with its bank in it, or `count`, its first count.
        public var since: String? = nil
        /// For `difference`, what the imported ledger and the bank disagree by.
        public var difference: Money? = nil

        public init(day: Day, value: Money, since: String? = nil, difference: Money? = nil) {
            self.day = day
            self.value = value
            self.since = since
            self.difference = difference
        }
    }

    /// Whether the viewer keeps it by hand, so may add transactions to it and count it: in
    /// which currency, when they last counted it, and what a count and the books disagree by.
    public var kept: Kept? = nil
    /// What its balance changed by since the month began, and since a period's start where
    /// one was asked; nil from an engine that does not say.
    public var changes: Changes? = nil

    /// Each its balance less its balance listed on that day, the engine's own; nil where its
    /// page lists no balance on that day.
    public struct Changes: Decodable, Sendable, Equatable {
        /// Since the end of the month before.
        public var sinceMonthStart: Money? = nil
        /// Since the day before the period asked starts.
        public var sinceFrom: Money? = nil

        public init(sinceMonthStart: Money? = nil, sinceFrom: Money? = nil) {
            self.sinceMonthStart = sinceMonthStart
            self.sinceFrom = sinceFrom
        }
    }

    /// What the account held at the end of one day, at market value.
    public struct Point: Decodable, Sendable, Equatable {
        /// Nil to a viewer who may not see when the account last moved: the lone point they
        /// are told is its balance, without the day its data is known through.
        public let day: Day?
        public let value: Money
        /// The newest price day behind `value`, for an account holding anything priced.
        public let priced: Day?
        /// It leaves out a holding with no price, so it is at least `value`.
        public let isFloor: Bool
        /// A carried account's point before its cut-over: the imported ledger's own figure,
        /// which its bank's balance has not been met against.
        public let ledger: Bool
        /// From a carried account's cut-over on, while its difference with its bank waits in
        /// Review: it folds in that difference, which nobody has confirmed.
        public let reconciling: Bool
    }

    public struct OnReview: Decodable, Sendable, Equatable {
        public let rows: Int
        public let moved: Money
    }

    public struct Span: Decodable, Sendable, Equatable {
        public let origin: String
        public let from: Day
        public let to: Day
    }

    public struct Days: Decodable, Sendable, Equatable {
        public let from: Day
        public let to: Day
    }

    public struct HeldBack: Decodable, Sendable, Equatable {
        /// The last day its data is known through.
        public let through: Day
        /// The day ahead its ledger holds an entry on, from which its bank's are brought in.
        public let from: Day
    }
}

/// An account the viewer may see, and what its balance rests on.
public struct Account: Decodable, Sendable, Equatable, Identifiable {
    public let id: String
    public let name: String
    public let owners: [String]
    /// Whether the viewer is one of its owners.
    public let yours: Bool
    /// "Cash", "Credit" or "Investments"; nil when its balance is not shared with the viewer.
    public let kind: String?
    /// Nil when there is no balance to show: not shared, or one hearth never sees.
    public let balance: Balance?
    public let standing: Standing
    /// Why the balance is not known, told to its owners alone (`hearth.plaid.opening.Unknown`).
    public let why: String?
    /// The last day its bank's balance, or the books' latest check of it, covers.
    public let checked: Day?
    public let failed: Failed?
    /// The last day its data is known through.
    public let updated: Day?
    /// Whether that day is long enough ago to say so.
    public let behind: Bool
    /// The day of the newest price a brokerage account's holdings are valued at.
    public let priced: Day?
    /// Whether the viewer may see its transactions.
    public let transactions: Bool
    /// Its bank, when the viewer holds the connection to it or named it themself.
    public let institution: String?
    public let mask: String?
    /// Whether the viewer's own connection that feeds it has to be signed in to again.
    public let attention: Bool
    /// What kind of account its owner said one hearth does not see is: "Loan".
    public let unseenKind: String?
    /// Whether its bank's balance meets the books only by a difference between the imported
    /// ledger and the bank that nobody has confirmed in Review yet.
    public let reconciling: Bool
    /// Whether a difference between one of its counts and the books waits in Review, so its
    /// balance is not checked by that count yet.
    public let counting: Bool
    /// Where the ledger keeps it, in full: `Assets:Avery:Checking`; told to its owners alone.
    public let ledger: String?
    /// Whether the books close it. Told with its balance; to anyone else it is never closed.
    public let closed: Bool

    /// Whether the Check column has anything to say of it: a balance some bank, brokerage or
    /// count checks, one that differs or waits to be confirmed, and every absence. One kept in
    /// a ledger alone, which nothing checks, has nothing to say there; its page says so.
    public var hasStanding: Bool {
        standing != .unchecked || reconciling || counting
    }

    public struct Balance: Decodable, Sendable, Equatable {
        /// Nil while it is not known, which is never the same as zero.
        public let value: Money?
        public let isKnown: Bool
        /// True when a holding has no price, so the balance is at least this much.
        public let isFloor: Bool
        public let unpriced: [String]
    }

    public struct Failed: Decodable, Sendable, Equatable {
        /// What the bank, or a statement, says it held.
        public let asserted: Money
        /// What the books say it held.
        public let computed: Money
        public let asOf: Day
    }

    /// What a balance rests on, as far as the viewer may be told. Every absence is its own.
    public enum Standing: String, Decodable, Sendable, CaseIterable {
        /// It agrees with the balance its bank last reported.
        case matches
        /// It is what its brokerage last said the account holds.
        case holdings
        /// It agrees with the books' own latest check of it, such as a statement's.
        case checked
        /// It is what the books hold; nothing checks it against a bank.
        case unchecked
        /// Not known yet: not zero.
        case notKnown = "not_known"
        /// Being brought in now.
        case arriving
        /// Hearth does not see the account, and is never told its balance.
        case unseen
        /// The latest recompute found it disagrees with its bank.
        case failed
        /// Its balance is not shared with the viewer.
        case withheld
    }

    /// The balance, when there is one to write.
    public var known: Money? {
        guard let balance, balance.isKnown else { return nil }
        return balance.value
    }
}
