import Foundation

/// How the household starts its categories, as the engine's `starters` screen answers it
/// (`Disclosure.starters`, `docs/categories.md`, "Starting from a set"): which way it started,
/// if any, whether it keeps its own ledger, and each way to start, with what it makes and which
/// of the categories the viewer is shown its map folds into its own. The first run's "How you
/// think about spending" and Categories' "Start from a set" both draw it.
///
/// Read leniently: a field a newer engine adds is ignored.
public struct Starters: Screen {
    public let recomputing: Bool
    /// `simple`, `detailed` or `ledger` once someone chose; nil while nobody has.
    public let chosen: String?
    /// Whether the household keeps its own ledger.
    public let ledger: Bool
    /// Each way to start, in the engine's order.
    public let ways: [Way]

    /// One way to start: a set, or the household's own ledger.
    public struct Way: Decodable, Sendable, Equatable, Identifiable {
        /// What `start_categories` takes: `simple`, `detailed` or `ledger`.
        public let key: String
        public let label: String
        public let summary: String
        /// Whether it may be chosen now.
        public let offered: Bool
        /// Where it is not offered, why, in the very sentence choosing it is refused with.
        public var whyNot: String? = nil
        /// What it makes, by section; empty for the ledger, which makes nothing.
        public let sections: [Section]
        /// The categories the viewer is shown that its map folds into its own.
        public let folds: [Fold]

        public var id: String { key }
    }

    public struct Section: Decodable, Sendable, Equatable, Identifiable {
        /// `spending`, `income` or `not_spending`.
        public let key: String
        public let label: String
        public let groups: [Group]

        public var id: String { key }
    }

    /// A group a set makes, or, with no label, its categories in no group.
    public struct Group: Decodable, Sendable, Equatable {
        public let label: String?
        public let categories: [Category]
    }

    public struct Category: Decodable, Sendable, Equatable, Identifiable {
        public let name: String
        public let label: String
        public let kind: String
        public let kindLabel: String

        public var id: String { name }
    }

    /// A category the viewer is shown that the set's map folds into one of its own.
    public struct Fold: Decodable, Sendable, Equatable, Identifiable {
        public let name: String
        public let label: String
        public let into: Categories.Named

        public var id: String { name }
    }

    /// Whether the household may start from something now: nobody has chosen, and a way is
    /// offered.
    public var offersAStart: Bool { chosen == nil && ways.contains(where: \.offered) }

    public func way(_ key: String) -> Way? { ways.first { $0.key == key } }

    /// The way a chooser starts on: the one chosen, else the first offered.
    public var firstChoice: String? { chosen ?? ways.first(where: \.offered)?.key }
}
