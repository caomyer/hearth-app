import Foundation

/// The Accounts screen's tree as it is drawn: which of the engine's places show, by what is
/// open, what the filter says, and whether closed and empty accounts show. It decides what is
/// on screen and nothing else; every figure in it is the engine's.
public struct AccountTree: Sendable, Equatable {
    /// One line of the tree: a place, how deep it is, and whether it is open.
    public struct Row: Sendable, Equatable, Identifiable {
        public let group: String
        /// The place the row stands for: where a chain of places with one place beneath each
        /// is folded into one row, the last of them.
        public let node: Accounts.Node
        /// What the row is called: its place's name, or the folded chain's ("Avery : Banks :
        /// Alder"); an account at the end of a chain goes by its own name alone, and a place every
        /// account beneath which is at one bank the member is told of by that bank's name.
        public let title: String
        /// The account kept here; nil for a parent only.
        public let account: Account?
        /// 0 for a place at the top of its group.
        public let depth: Int
        /// The row this one is beneath, by its id; nil at the top of its group.
        public let parent: String?
        /// Whether anything beneath it is shown when it is open.
        public let hasChildren: Bool
        public let isOpen: Bool
        /// The bank the row's place, or a place it is beneath, is called by (`bank(beneath:)`),
        /// so an account under it need not say its bank again.
        public let bank: String?

        public var id: String { AccountTree.key(group: group, place: node.id) }
    }

    /// One group, as it is drawn: its name and total, and its rows.
    public struct Section: Sendable, Equatable, Identifiable {
        public let group: Accounts.Group
        public let rows: [Row]

        public var id: String { group.name }
    }

    public let accounts: Accounts
    /// The places closed by the person, by `key`: everything else is open.
    public var closed: Set<String>
    /// What the person typed to narrow the tree; empty narrows nothing.
    public var filter: String
    /// Whether closed accounts and accounts holding nothing show.
    public var showsQuiet: Bool

    public init(accounts: Accounts, closed: Set<String> = [], filter: String = "", showsQuiet: Bool = false) {
        self.accounts = accounts
        self.closed = closed
        self.filter = filter
        self.showsQuiet = showsQuiet
    }

    /// A place's key: its group and its id (`Accounts.Node.id`), so two groups' places of one
    /// path are apart.
    public static func key(group: String, place: String) -> String { "\(group)\u{1F}\(place)" }

    /// Whether an account is one shown only on asking: closed, or holding exactly nothing
    /// by a balance the viewer is told. One whose balance is not told, or not known, is never
    /// quiet: nothing says it holds nothing.
    public static func isQuiet(_ account: Account) -> Bool {
        if account.closed { return true }
        guard let value = account.known, account.balance?.isFloor != true else { return false }
        return value.amount == 0
    }

    /// How many accounts the tree leaves out because they are closed or hold nothing.
    public var quietCount: Int {
        accounts.groups.flatMap(\.accounts).filter(Self.isQuiet).count
    }

    /// Every group with rows to show, in the engine's order.
    public var sections: [Section] {
        accounts.groups.compactMap { group in
            let rows = rows(of: group)
            return rows.isEmpty ? nil : Section(group: group, rows: rows)
        }
    }

    /// Every row shown, top to bottom.
    public var rows: [Row] { sections.flatMap(\.rows) }

    private var words: String { filter.trimmingCharacters(in: .whitespaces) }

    private func rows(of group: Accounts.Group) -> [Row] {
        let byId = Dictionary(uniqueKeysWithValues: group.accounts.map { ($0.id, $0) })
        var out: [Row] = []
        for node in group.tree {
            append(node, group: group.name, accounts: byId, depth: 0, parent: nil, bank: nil, matched: false, into: &out)
        }
        return out
    }

    /// Whether the place shows at all: it, or something beneath it, is an account that is not
    /// left out and, while the tree is narrowed, is or is beneath a place the words match.
    private func shows(_ node: Accounts.Node, accounts: [String: Account], matched: Bool) -> Bool {
        let matched = matched || matches(node)
        if matched, let id = node.account, let account = accounts[id], showsQuiet || !Self.isQuiet(account) {
            return true
        }
        return node.children.contains { shows($0, accounts: accounts, matched: matched) }
    }

    private func matches(_ node: Accounts.Node) -> Bool {
        let words = words
        guard !words.isEmpty else { return true }
        return node.name.localizedStandardContains(words)
            || node.path?.localizedStandardContains(words) == true
    }

    /// The bank every account beneath a parent is at, as the engine names it to the member
    /// whose connection feeds them (`Account.institution`): what a person calls the place, where
    /// the ledger's own name for it is a part of a path, such as the member and the bank's first
    /// word a household set up from nothing keeps them under (`Assets:AveryQuill:Lakeside`).
    /// Nil for an account itself, or where any account beneath it is at another bank or at
    /// none the member is told of.
    private static func bank(beneath node: Accounts.Node, accounts: [String: Account]) -> String? {
        guard node.account == nil else { return nil }
        var banks = Set<String>()
        func gather(_ place: Accounts.Node) -> Bool {
            if let id = place.account {
                guard let bank = accounts[id]?.institution, !bank.isEmpty else { return false }
                banks.insert(bank)
            }
            return place.children.allSatisfy(gather)
        }
        guard gather(node), banks.count == 1 else { return nil }
        return banks.first
    }

    /// The one member every account beneath a place above more than one bank is owned by, as
    /// the engine names owners (`Account.owners`): what a person calls the place a household set
    /// up from nothing keeps each member's banks under (`Assets:AveryQuill`). Nil where any
    /// account beneath it is at no bank the member is told of, is joint, or is another
    /// member's, or where all of them are at one bank, which `bank(beneath:)` names.
    private static func owner(aboveBanks node: Accounts.Node, accounts: [String: Account]) -> String? {
        guard node.account == nil else { return nil }
        var banks = Set<String>()
        var owners = Set<String>()
        func gather(_ place: Accounts.Node) -> Bool {
            if let id = place.account {
                guard let account = accounts[id], let bank = account.institution, !bank.isEmpty,
                    account.owners.count == 1
                else { return false }
                banks.insert(bank)
                owners.insert(account.owners[0])
            }
            return place.children.allSatisfy(gather)
        }
        guard gather(node), banks.count > 1, owners.count == 1 else { return nil }
        return owners.first
    }

    private func append(
        _ top: Accounts.Node, group: String, accounts: [String: Account], depth: Int, parent: String?,
        bank above: String?, matched: Bool, into out: inout [Row]
    ) {
        guard shows(top, accounts: accounts, matched: matched) else { return }
        var node = top
        var matched = matched || matches(top)
        var names = [top.name]
        var beneath = node.children.filter { shows($0, accounts: accounts, matched: matched) }
        // A place that is no account and has one place beneath it shown is folded into that
        // one, as a file tree folds a chain of folders: one row, not a row for each.
        while node.account == nil, beneath.count == 1 {
            node = beneath[0]
            matched = matched || matches(node)
            names.append(node.name)
            beneath = node.children.filter { shows($0, accounts: accounts, matched: matched) }
        }
        let isAccount = node.account != nil && beneath.isEmpty
        let named = isAccount ? nil : Self.bank(beneath: node, accounts: accounts)
        let title =
            isAccount
            ? node.name
            : named ?? Self.owner(aboveBanks: node, accounts: accounts) ?? names.joined(separator: " : ")
        let bank = named ?? above
        let key = Self.key(group: group, place: node.id)
        // Narrowed, every place on the way to what matches is open, whatever was closed.
        let isOpen = !words.isEmpty || !closed.contains(key)
        out.append(
            Row(
                group: group, node: node, title: title, account: node.account.flatMap { accounts[$0] },
                depth: depth, parent: parent, hasChildren: !beneath.isEmpty, isOpen: isOpen, bank: bank))
        guard isOpen else { return }
        for child in beneath {
            append(
                child, group: group, accounts: accounts, depth: depth + 1, parent: key, bank: bank, matched: matched,
                into: &out)
        }
    }
}

extension AccountTree {
    /// One line of the tree as an outline draws it: a group at the top, with what it adds up
    /// to, or a place in it, each with the lines beneath it whether or not it is open, so the
    /// outline knows what may be opened. Which are open is the outline's to ask (`isOpen`).
    public struct Line: Sendable, Equatable, Identifiable {
        public enum Kind: Sendable, Equatable {
            case group(Accounts.Group)
            case place(Row)
        }

        public let id: String
        public let kind: Kind
        public let children: [Line]

        /// The row, for a place; nil for a group.
        public var row: Row? {
            if case .place(let row) = kind { return row }
            return nil
        }
    }

    /// A group's key, as a place's is (`key`), so it opens and closes, and is remembered, as
    /// any parent is.
    public static func groupKey(_ group: String) -> String { key(group: group, place: "") }

    /// Every group with anything to show, each with its places as `rows` folds and narrows
    /// them, open or not.
    public var outline: [Line] {
        var whole = self
        whole.closed = []
        return whole.sections.map { section in
            Line(
                id: Self.groupKey(section.group.name), kind: .group(section.group),
                children: nest(section.rows, under: nil))
        }
    }

    private func nest(_ rows: [Row], under parent: String?) -> [Line] {
        rows.filter { $0.parent == parent }.map { row in
            let shown = Row(
                group: row.group, node: row.node, title: row.title, account: row.account, depth: row.depth,
                parent: row.parent, hasChildren: row.hasChildren, isOpen: isOpen(row.id), bank: row.bank)
            return Line(id: row.id, kind: .place(shown), children: nest(rows, under: row.id))
        }
    }

    /// Whether the line of `key`, a group's or a place's, is open: every one is, until it is
    /// closed, and every one is while the tree is narrowed.
    public func isOpen(_ key: String) -> Bool { !words.isEmpty || !closed.contains(key) }

    /// Every line's key, top to bottom, as an outline open everywhere lists them.
    public var keys: [String] {
        func all(_ lines: [Line]) -> [String] { lines.flatMap { [$0.id] + all($0.children) } }
        return all(outline)
    }
}
