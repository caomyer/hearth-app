import Foundation

/// The Categories screen: every category the viewer's statements book to, in its section and
/// group, with the Spending screen's figures of it over a month, what hearth has learned to
/// suggest as it, and how members have said it reads (`hearth.native.categories`,
/// `docs/categories.md`). Every figure, label, group and order is the engine's own.
///
/// Read leniently: a field a newer engine adds is ignored.
public struct Categories: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    /// Whose money it shows, and the choices offered (`Whose`); nil from an older engine.
    public var whose: WhoseTold? = nil
    /// The month asked, `YYYY-MM`.
    public let month: String
    public let period: StatementPeriod
    public let soFar: Bool
    public let covered: Bool
    public let scope: StatementScope
    public let usual: Usual
    /// The eleven months before the one asked, and the month asked, oldest first.
    public let columns: [Column]
    /// Spending, income and not counted as spending, in that order.
    public let sections: [Section]
    /// The journal asks the figures' `rows` leads name (`Lead.journal`).
    public let asks: [Given]?
    /// The kinds each root's categories may be, `Expenses` and `Income`, in their order.
    public var kinds: [String: [KindChoice]]? = nil
    /// The rules of the viewer's own owner sets hearth was told to forget.
    public var forgotten: [Forgotten]? = nil
    /// What a member is told before a merge, in the engine's words: what it declares.
    public var mergeNotice: String? = nil

    /// How many full months the usual month is the mean of; under three, none is known.
    public struct Usual: Decodable, Sendable, Equatable {
        public let months: Int
    }

    public struct Column: Decodable, Sendable, Equatable, Identifiable {
        public let month: String
        public let from: Day
        public let to: Day
        public let partial: Bool
        public var id: String { month }
    }

    /// One of the three sections a category is in, decided by its kind and never stored.
    public struct Section: Decodable, Sendable, Equatable, Identifiable {
        /// `spending`, `income` or `not_spending`.
        public let key: String
        public let label: String
        public let amount: Money
        public let usual: Money?
        public let months: [Money]
        public let groups: [Group]
        /// What moved between the statement's own accounts: no category, and only in the not
        /// counted section.
        public let moved: Moved?
        public let leads: [String: Lead]?
        /// The root its every category is under, which a name made in it starts with:
        /// `Expenses` or `Income`. The new category form leads its name field with it.
        public var root: String? = nil

        public var id: String { key }

        /// Every category of the section, in its order.
        public var categories: [Category] { groups.flatMap(\.categories) }
    }

    /// A group of a section: one a member made, a branch of the ledger's tree, or the
    /// categories in no group, whose name and label are null.
    public struct Group: Decodable, Sendable, Equatable, Identifiable {
        /// A made group's random id, or a branch's ledger name; null for no group.
        public let name: String?
        public let label: String?
        /// Whether a member made it.
        public let made: Bool
        public let amount: Money
        public let usual: Money?
        public let months: [Money]
        public let categories: [Category]
        public let leads: [String: Lead]?

        public var id: String { name ?? "" }
        /// A branch of the ledger's tree, which a category is only ever guessed into.
        public var isBranch: Bool { name != nil && !made }
    }

    public struct Category: Decodable, Sendable, Equatable, Identifiable {
        /// Its ledger name, its identity everywhere.
        public let name: String
        public let label: String
        /// How its name reads with no label given.
        public let guessedLabel: String
        /// A member said to hide it when unused.
        public let hides: Bool
        /// It hides when unused, and none of the viewer's twelve months books to it.
        public let hidden: Bool
        public let kind: String
        public let kindLabel: String
        /// Whether a person set its kind, rather than its name saying it; nil from an older engine.
        public var kindSet: Bool? = nil
        public let amount: Money
        public let usual: Money?
        public let rows: Int
        public let months: [Money]
        public let rules: [Rule]
        public let history: [Act]
        public let leads: [String: Lead]?
        /// Whether it is the household's already, by an act on it.
        public var declared: Bool? = nil
        /// The category it was merged into, where that merge stands.
        public var mergedInto: Named? = nil
        /// What of its rows stay on it, as the one it was merged into cannot take them.
        public var stays: Stays? = nil
        /// Each category merged into it that the viewer is told of: their rows are its own.
        public var mergedFrom: [Named]? = nil
        /// Its own merge on record that the books set aside, changing nothing.
        public var mergeAside: MergeAside? = nil
        /// Whether a member made it, and it stands made, so it may be removed while nothing of
        /// the viewer's books to it; nil from an older engine.
        public var made: Bool? = nil
        /// Each of the bank's own categories the household's map sends to it, in the engine's
        /// words.
        public var bank: [BankCategory]? = nil

        public var id: String { name }
    }

    /// One of the bank's own categories whose rows land in a category, by the household's map:
    /// its name at the bank, and what the engine says of it.
    public struct BankCategory: Decodable, Sendable, Equatable {
        public let category: String
        public let says: String
    }

    /// A category named beside its label.
    public struct Named: Decodable, Sendable, Equatable {
        public let name: String
        public let label: String
    }

    /// What of a merged category's rows the one it went into cannot take, by that one's own
    /// directives alone: rows before the day it opens, after the day it closes, and in any
    /// currency but those it takes. Each nil where nothing stays for that reason.
    public struct Stays: Decodable, Sendable, Equatable {
        public let before: Day?
        public let after: Day?
        public let onlyIn: [String]?

        public init(before: Day? = nil, after: Day? = nil, onlyIn: [String]? = nil) {
            self.before = before
            self.after = after
            self.onlyIn = onlyIn
        }
    }

    /// A merge on record the books set aside: where it would have gone, and why, in words.
    public struct MergeAside: Decodable, Sendable, Equatable {
        public let into: Named?
        public let says: String
    }

    /// What hearth has learned to suggest as a category, in the engine's own words.
    /// Not `Identifiable`: two rules may say the same; a list keys them by place.
    public struct Rule: Decodable, Sendable, Equatable {
        /// `decisions`, `ledger` or `bank`.
        public let source: String
        public let merchant: String?
        /// Whether it suggests anything: a merchant booked more than one way suggests nothing.
        public let suggested: Bool
        public let latest: Int?
        public let agree: Int?
        public let inAll: Int?
        /// The accounts it learned on.
        public let on: [AccountRef]
        public let says: String
        /// The token `forget_rule` takes, where the viewer may have hearth forget it.
        public var forget: String? = nil
    }

    /// A kind a category of a root may be, by its word and as it reads.
    public struct KindChoice: Decodable, Sendable, Equatable {
        public let kind: String
        public let label: String
    }

    /// A rule hearth was told to forget, of the viewer's own owner sets: by whom and when,
    /// and the token Undo takes where the viewer did it.
    public struct Forgotten: Decodable, Sendable, Equatable {
        public let source: String
        public let merchant: String?
        public let on: [AccountRef]
        public let by: String?
        public let at: Date?
        public let act: String?
    }

    /// One act on a category, as its history says it.
    /// Not `Identifiable`: two acts may be told alike in every word; a list keys them by place.
    public struct Act: Decodable, Sendable, Equatable {
        public let by: String
        public let at: Date
        public let says: String
        /// Taken back since.
        public let undone: Bool
        /// The token Undo takes back: only on the viewer's own acts that stand.
        public let act: String?
    }

    /// What moved between the statement's own accounts, "Between your accounts".
    public struct Moved: Decodable, Sendable, Equatable {
        public let label: String
        public let amount: Money
        public let rows: Int
        public let leftOut: [Spending.LeftOut]?
        public let leads: [String: Lead]?
    }

    /// The section a category is in, and the group within it.
    public func place(of category: String) -> (section: Section, group: Group)? {
        for section in sections {
            for group in section.groups where group.categories.contains(where: { $0.name == category }) {
                return (section, group)
            }
        }
        return nil
    }

    /// The kinds `category` may be, by its root.
    public func kinds(for category: String) -> [KindChoice] {
        let root = String(category.split(separator: ":").first ?? "")
        return kinds?[root] ?? []
    }

    /// What `category` may be merged into, by section: every other category under its root,
    /// those of its own section first, but one merged away already and one merged into it,
    /// which would close a loop.
    public func mergeTargets(for category: String) -> [(section: Section, categories: [Category])] {
        let root = category.split(separator: ":").first
        let into = self.category(category)?.mergedFrom?.map(\.name) ?? []
        let own = place(of: category)?.section.key
        let found = sections.map { section in
            (
                section: section,
                categories: section.categories.filter {
                    $0.name != category && $0.name.split(separator: ":").first == root && $0.mergedInto == nil
                        && !into.contains($0.name)
                }
            )
        }
        .filter { !$0.categories.isEmpty }
        return found.filter { $0.section.key == own } + found.filter { $0.section.key != own }
    }

    public func category(_ name: String) -> Category? {
        sections.lazy.flatMap(\.categories).first { $0.name == name }
    }

    /// A group by its name, in whichever section it is.
    public func group(_ name: String) -> (section: Section, group: Group)? {
        for section in sections {
            if let group = section.groups.first(where: { $0.name == name }) { return (section, group) }
        }
        return nil
    }

    /// The journal a figure leads to, by its lead's key, over the month asked.
    public func journal(_ lead: Lead?) -> Given? {
        lead?.journal(asks: asks ?? [], period: period, column: nil)
    }
}
