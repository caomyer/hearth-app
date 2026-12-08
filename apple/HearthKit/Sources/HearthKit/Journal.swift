import Foundation

/// A window onto the viewer's journal: entries newest first, each with every side the viewer
/// may see (`hearth.native.doorway.transactions`).
public struct Journal: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    /// Whose money it shows, and the choices offered (`Whose`); nil from an older engine.
    public var whose: WhoseTold? = nil
    /// The period the journal covers, as the engine settled it.
    public let from: Day
    public let to: Day
    /// How many entries the whole filter leaves; `entries` are those from `offset`.
    public let total: Int
    /// What every entry the filter leaves moved in and out of the viewer's accounts, net: of a
    /// journal narrowed to categories, what their parts add up to.
    public let sum: Money
    public let offset: Int
    public let counts: Counts
    public let entries: [Entry]
    /// How many of the entries `sum` leaves out, by the currency each is in: money nothing
    /// converts into the journal's `currency`. Absent from an engine older than it.
    public var leftOut: [LeftOut]? = nil

    /// Entries in one currency that the sum leaves out.
    public struct LeftOut: Decodable, Sendable, Equatable {
        public let currency: String
        public let rows: Int

        public init(currency: String, rows: Int) {
            self.currency = currency
            self.rows = rows
        }

        /// What the sum leaves out, in words beside it: "not counting 1 entry in EUR", "not
        /// counting 2 entries in EUR and 1 in GBP"; nil when it leaves out nothing.
        /// `named: false` says only how many, as Review's sums of rows say it: "not counting
        /// 2 in EUR".
        public static func words(_ found: [LeftOut]?, named: Bool = true, locale: Locale = .current) -> String? {
            guard let found, !found.isEmpty else { return nil }
            let each = found.enumerated().map { index, one in
                let count = one.rows.formatted(.number.locale(locale))
                let noun = index > 0 || !named ? "" : (one.rows == 1 ? " entry" : " entries")
                return "\(count)\(noun) in \(one.currency)"
            }
            let joined = each.count == 1
                ? each[0] : each.dropLast().joined(separator: ", ") + " and " + each.last!
            return "not counting \(joined)"
        }
    }

    /// How many entries each chip would leave, under the other filters.
    public struct Counts: Decodable, Sendable, Equatable {
        public let everything: Int
        public let unreviewed: Int
        public let transfers: Int
        public let balanceChecks: Int

        public static let none = Counts(everything: 0, unreviewed: 0, transfers: 0, balanceChecks: 0)

        public func count(_ show: Show) -> Int {
            switch show {
            case .everything: everything
            case .unreviewed: unreviewed
            case .transfers: transfers
            case .balanceChecks: balanceChecks
            }
        }
    }
}

/// Which entries the journal is narrowed to: the chips over it.
public enum Show: String, Decodable, Sendable, CaseIterable, Hashable {
    case everything
    case unreviewed
    case transfers
    case balanceChecks = "balance_checks"

    /// The chips drawn over a journal: Everything, the one chosen, and each that would leave
    /// anything; none at all where that is Everything alone, as a row of one chip chooses
    /// nothing.
    public static func chips(_ counts: Journal.Counts, chosen: Show) -> [Show] {
        let offered = allCases.filter { $0 == .everything || $0 == chosen || counts.count($0) > 0 }
        return offered.count > 1 ? offered : []
    }

    public var label: String {
        switch self {
        case .everything: "Everything"
        case .unreviewed: "Unreviewed"
        case .transfers: "Transfers"
        case .balanceChecks: "Balance checks"
        }
    }
}

/// An account as an entry names it: enough to open it.
public struct AccountRef: Decodable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String

    public init(id: String, name: String) {
        self.id = id
        self.name = name
    }
}

/// A category by its ledger name, which narrows the journal to it, and as it reads.
public struct CategoryRef: Decodable, Sendable, Hashable {
    /// "Expenses:Food:Dining".
    public let name: String
    /// "Dining".
    public let label: String

    public init(name: String, label: String) {
        self.name = name
        self.label = label
    }
}

public struct Entry: Decodable, Sendable, Equatable, Identifiable {
    /// Where it is in the journal the filter leaves, counting from the newest.
    public let position: Int
    public let kind: Kind
    public let date: Day
    public let payee: String
    public let narration: String
    /// The viewer's accounts it moved, money out first: a transfer's from and to.
    public let accounts: [AccountRef]
    /// Its one category, when it has exactly one.
    public let category: CategoryRef?
    /// Nobody has checked it yet.
    public let unreviewed: Bool
    /// Its category is one hearth suggested, which nobody has checked yet.
    public let suggested: Bool
    public let waiting: Waiting?
    public let checked: Checked?
    /// Why an unreviewed entry is suggested as it is, or why nothing is, in words: "Dining
    /// twice before", "As your ledger books it", "Bank says Restaurant", "New merchant". Only
    /// ever for an entry the viewer reviews, and absent from an engine older than it.
    public let reason: String?
    /// What it did to the accounts it names; for a transfer between two of them, what moved.
    public let amount: Money
    public let sides: [Side]
    /// The review it waits on, when it is one of the viewer's own rows nobody has checked:
    /// decided from here as from Review.
    public let review: String?
    /// The row as the editor opens it, when the viewer may change it: a bank's, an entry of
    /// the ledger's, a card payment or one made by hand, by one id. Absent from an engine
    /// older than the editor.
    public var entry: String? = nil
    /// Narrowed to a statement's categories, the part of `amount` booked to them, in its sign:
    /// of a row split across categories, only what the line that opened it adds up.
    public var part: Money? = nil
    /// Narrowed to one account whose running balance the viewer may be told, what it held
    /// after this entry; a balance check's is the balance it checks.
    public var balance: Money? = nil
    /// What its amounts are in, where that is not the journal's: money in a currency nothing
    /// converts into it, which no sum of the journal holds. Absent from an older engine.
    public var currency: String? = nil

    public var id: Int { position }

    public enum Kind: String, Decodable, Sendable {
        case transaction
        /// Money moved between accounts and nowhere else.
        case transfer
        /// A balance check, on the last day it covers.
        case balance
    }

    /// What an unreviewed entry with no category is waiting to be told.
    public enum Waiting: String, Decodable, Sendable {
        /// Where its money went.
        case category
        /// The other side of a card payment, not found yet.
        case transfer
        /// A carried account's difference with its bank, which its member confirms in Review.
        case difference
    }

    /// What a balance check checked the books against.
    public enum Checked: String, Decodable, Sendable {
        case bank
        case brokerage
        case books
        /// What a member counted an account kept by hand held: their word, not a bank's.
        case count
    }

    /// Whether the entry moved money between two of the viewer's own accounts, shown once.
    public var isOwnTransfer: Bool { kind == .transfer && accounts.count > 1 }

    /// Whether it moved any money: a balance check, or a count, moves nothing, so its Amount
    /// is left empty, and what it found is a balance, said where a balance is.
    public var movesMoney: Bool { kind != .balance }

    /// What a balance check or a count says where a category would be: which it is, and,
    /// where no Balance column beside it says what it found, that balance too ("Balance check,
    /// 3,250.40"). Nil for an entry that moves money.
    public func checkWords(balanceShown: Bool, locale: Locale = .current) -> String? {
        guard kind == .balance else { return nil }
        let words = checked == .count ? "Count" : "Balance check"
        if balanceShown { return words }
        return "\(words), \(Figures.amount(balance ?? amount, in: currency, signed: false, locale: locale))"
    }

    /// What it moved one account by, in the ledger's signs: on that account's own page, a
    /// transfer between two of the viewer's accounts is money out of it or into it, as its
    /// running balance steps. Nil when it moved nothing there.
    public func moved(on account: AccountRef) -> Money? {
        let mine = sides.filter { $0.account?.id == account.id }
        guard !mine.isEmpty else { return nil }
        return Money(mine.reduce(Decimal(0)) { $0 + $1.amount.amount })
    }
}

/// One side of an entry: one of the viewer's accounts, a category, money still waiting to be
/// told where it went, or another account the viewer does not see into.
public struct Side: Decodable, Sendable, Equatable {
    /// In the ledger's signs.
    public let amount: Money
    /// Which way the money went, and how much, as the engine says it.
    public let way: Way
    public let moved: Money
    public let account: AccountRef?
    public let category: CategoryRef?
    public let waiting: Bool
    public let elsewhere: Bool
}

extension Side {
    public enum Way: String, Decodable, Sendable {
        case from, to
    }
}

/// How an opened entry's sides read: which way the money went, "From Salary 7,200.00", or the
/// ledger's own signs. The owner's open question 4 (`docs/experience.md`, "Decisions"): this is
/// the one place to change the answer.
public enum SideWording: Sendable {
    case direction
    case ledger

    public static let chosen = SideWording.direction
}
