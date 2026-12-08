import Foundation

/// The viewer's review queue (`hearth.native.review.queue_screen`): how much waits and how
/// much is done, as hearth's review desk counts it, then the groups in the order asked and
/// every row the filter leaves, in that order.
public struct ReviewQueue: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    /// Whose money it shows, and the choices offered (`Whose`); nil from an older engine.
    public var whose: WhoseTold? = nil
    public let order: ReviewOrder
    /// Every row waiting on the viewer, whatever the filter.
    public let remaining: Tally
    /// What the filter leaves.
    public let shown: Tally
    public let filtered: Bool
    public let reviewed: Int
    public let total: Int
    /// Where the viewer is in the whole queue: the row in front is the one after those done.
    public let progress: Progress?
    /// Groups with anything waiting, whatever the filter.
    public let groupsWaiting: Int
    public let oldest: Day?
    /// Rows that came back because their suggestion changed after they were accepted.
    public let changed: Int
    /// Rows that came back because their bank changed them after they were reviewed.
    public let revised: Int
    /// Rows that came back because their decision would change an account whose balance its
    /// bank decides now, which the books do not apply (`review.decision.guarded`).
    public let kept: Int
    /// Rows waiting to be told where their money went, counted apart.
    public let elsewhere: Tally
    /// How many rows were left for the viewer, and how many they left, in words.
    public let left: Lefts?
    public let accounts: [Choice]
    public let categories: [Choice]
    public let groups: [ReviewGroup]
    public let rows: [ReviewRow]
    /// Each row of the viewer's own ledger marked for review that Review cannot hold, and why:
    /// in the books as written, asking nothing; nil from an engine that does not say.
    public var notHeld: [NotHeld]? = nil

    /// A row of the viewer's own ledger marked for review that Review cannot hold: by its day,
    /// its words, its amount, its account and its ledger file's name, never its line, and the
    /// engine's reason in a sentence (`docs/review.md`). Each part may be missing, and then is
    /// left unsaid.
    public struct NotHeld: Decodable, Sendable, Equatable {
        public var file: String? = nil
        public var date: Day? = nil
        public var payee: String? = nil
        public var amount: Money? = nil
        public var currency: String? = nil
        public var account: AccountRef? = nil
        public var why: String? = nil

        public init(
            file: String? = nil, date: Day? = nil, payee: String? = nil, amount: Money? = nil,
            currency: String? = nil, account: AccountRef? = nil, why: String? = nil
        ) {
            self.file = file
            self.date = date
            self.payee = payee
            self.amount = amount
            self.currency = currency
            self.account = account
            self.why = why
        }
    }

    /// A count of rows and the money they move, either way.
    public struct Tally: Decodable, Sendable, Equatable {
        public let rows: Int
        /// What they move either way in the books' currency, each converted as the journal
        /// converts it.
        public let moved: Money
        /// The rows `moved` leaves out, by the currency each is in, which nothing converts into
        /// the books': said beside it in words (`Journal.LeftOut.words`). Absent from an older engine.
        public var leftOut: [Journal.LeftOut]? = nil
    }

    /// One value the queue can be narrowed to, and how many rows wait under it.
    public struct Choice: Decodable, Sendable, Hashable, Identifiable {
        public let value: String
        public let label: String
        public let rows: Int
        public var id: String { value }

        public init(value: String, label: String, rows: Int) {
            self.value = value
            self.label = label
            self.rows = rows
        }
    }

    /// How much of the whole queue is done (`progress`): rows decided of rows decided and
    /// waiting, so `of` less `reviewed` is what the sidebar and the queue's foot say wait.
    public struct Progress: Decodable, Sendable, Equatable {
        public let of: Int
        public let reviewed: Int

        public init(of: Int, reviewed: Int) {
            self.of = of
            self.reviewed = reviewed
        }
    }

    /// The rows left for the viewer by their joint owners, and those they left.
    public struct Lefts: Decodable, Sendable, Equatable {
        public let forYou: Int
        public let byYou: Int
        /// The queue's sentence for them, or nil for none.
        public let said: String?
    }

    /// A row on screen, by its id.
    public func row(_ id: String) -> ReviewRow? {
        rows.first { $0.id == id }
    }

    /// The group a row is in.
    public func group(of row: ReviewRow) -> ReviewGroup? {
        groups.first { $0.rows.contains(row.id) } ?? group(row.group)
    }

    public func group(_ name: String) -> ReviewGroup? {
        groups.first { $0.name == name }
    }
}

/// What the queue puts first, each in the one direction useful for review.
public enum ReviewOrder: String, Decodable, Sendable, CaseIterable, Hashable {
    case size, oldest, date, amount, confidence, sure, account, category

    /// As the review page names it.
    public var label: String {
        switch self {
        case .size: "Group size"
        case .oldest: "Oldest"
        case .confidence: "Lowest confidence"
        case .sure: "Most sure"
        case .amount: "Largest amount"
        case .date: "Newest"
        case .account: "Account"
        case .category: "Category"
        }
    }

    /// As the queue beside the row names it.
    public var title: String {
        switch self {
        case .size: "By group, largest first"
        case .oldest: "Oldest first"
        case .date: "Newest first"
        case .amount: "Largest first"
        case .confidence: "Least sure first"
        case .sure: "Most sure first"
        case .account: "By account"
        case .category: "By category"
        }
    }

    /// The orders the Review flow offers (O), in the order it offers them.
    public static let offered: [ReviewOrder] = [.size, .oldest, .date, .amount, .confidence, .sure]
}

/// Rows of one kind: what one decision may settle, when it is one decision.
extension ReviewQueue.Tally {
    /// What `moved` leaves out, in words beside it: "not counting 2 in EUR"; nil for nothing.
    public var notCounting: String? { Journal.LeftOut.words(leftOut, named: false) }
}

extension ReviewGroup {
    /// What `total` and `moved` leave out, in words beside them; nil for nothing.
    public var notCounting: String? { Journal.LeftOut.words(leftOut, named: false) }
}

public struct ReviewGroup: Decodable, Sendable, Equatable, Identifiable {
    /// What it is asked by, which binds a group's accept to it.
    public let name: String
    /// How it reads to a person, as the engine names it: a group an import made of what it
    /// could not place reads "Set aside by the import", never "Unsure".
    public let title: String
    /// All its rows waiting, whatever the filter.
    public let size: Int
    public let total: Money
    public let moved: Money
    /// The rows `moved` leaves out, by the currency each is in, which nothing converts into
    /// the books': said beside it in words (`Journal.LeftOut.words`). Absent from an older engine.
    public var leftOut: [Journal.LeftOut]? = nil
    public let suggested: [CategoryRef]
    /// Whether accepting it is one decision about one kind of transaction (`desk.one_decision`).
    public let oneDecision: Bool
    /// Why the least sure of its rows is suggested as it is, in words: "Dining twice before",
    /// "Bank says Restaurant", "Low confidence". Never a percentage.
    public let leastSure: String
    /// Its rows the filter leaves, by id, in the queue's order.
    public let rows: [String]
    /// For a group "Where did it go?" asks: what it asks and what may answer it, answered as
    /// one (`move_group`) and never accepted.
    public let `where`: WhereAsk?

    public var id: String { name }
}

/// What one group of "Where did it go?" asks, and what may answer it
/// (`hearth.native.review._asks`).
public struct WhereAsk: Decodable, Sendable, Equatable {
    public let key: String
    public let title: String
    public let question: WhereGroup.Question
    public let total: Money
    public let moved: Money
    /// The rows `moved` leaves out, by the currency each is in, which nothing converts into
    /// the books': said beside it in words (`Journal.LeftOut.words`). Absent from an older engine.
    public var leftOut: [Journal.LeftOut]? = nil
    public let since: Day
    public let mask: String?
    public let describedOnce: Bool
    /// What the viewer said rows like these went into before.
    public let learned: WhereGroup.Learned?
    /// The viewer's own accounts hearth does not see, which may answer it.
    public let accounts: [AccountRef]
    public let categories: [CategoryRef]
    /// The account chosen to begin with, or `WhereGroup.new`.
    public let chosen: String
    /// Whether an account, rather than a category, is the answer to begin with.
    public let byAccount: Bool
}

/// One row waiting for review.
public struct ReviewRow: Decodable, Sendable, Equatable, Identifiable {
    public let id: String
    public let kind: Kind
    public let group: String
    /// Its group as it reads to a person (`ReviewGroup.title`).
    public let groupTitle: String
    public let date: Day
    /// The merchant, cleaned up, when the bank or the import names one.
    public let payee: String?
    /// The bank's own words for it.
    public let narration: String
    public let account: AccountRef?
    public let amount: Money
    /// What `amount` is in: its bank's, or its ledger's, currency, never converted; nil from
    /// an older engine, whose rows are all in the books' currency.
    public let currency: String?
    public let suggested: CategoryRef?
    /// Why it is suggested, or how sure the suggestion is, in words: never a percentage.
    public let reason: String
    /// Whether it may be excluded: not when its bank counts it in the balance it reports.
    public let excludable: Bool
    /// What it says, which binds a decision to the row as it was shown.
    public private(set) var says: String
    /// Whether it waits to be told where its money went (the queue asked with `elsewhere`).
    public let elsewhere: Bool
    /// The leave it stands under: a joint owner left it for the viewer, or the viewer left it.
    public let left: Left?
    /// What else the viewer's desk would do with it; nil where the engine does not say.
    public let may: May?

    /// A row left for its other owners (`hearth.native.review._left`).
    public struct Left: Decodable, Sendable, Equatable {
        /// The leave, as the viewer is told it: an opaque token, which `undo_leave` takes.
        public let leave: String
        /// Who left it: "you", or the other owner by name.
        public let by: String
        /// Whom it was left for, by name, or "you".
        public let `for`: [String]
        public let at: Date
        /// The leave's own note, never the row's.
        public let note: String?
        /// Whether the viewer may take it back: it is theirs.
        public let undoable: Bool
    }

    /// What the viewer's desk would do with the row.
    public struct May: Decodable, Sendable, Equatable {
        /// Whether it may be left for its other owners: a joint row.
        public let leave: Bool
        /// Whether its merchant can narrow the queue (M).
        public let scope: Bool
    }

    private enum CodingKeys: String, CodingKey {
        case id, kind, group, groupTitle, date, payee, narration, account, amount, currency, suggested, reason
        case excludable, says, elsewhere, left, may
    }

    public init(from decoder: any Decoder) throws {
        let found = try decoder.container(keyedBy: CodingKeys.self)
        id = try found.decode(String.self, forKey: .id)
        kind = try found.decode(Kind.self, forKey: .kind)
        group = try found.decode(String.self, forKey: .group)
        groupTitle = try found.decode(String.self, forKey: .groupTitle)
        date = try found.decode(Day.self, forKey: .date)
        payee = try found.decodeIfPresent(String.self, forKey: .payee)
        narration = try found.decode(String.self, forKey: .narration)
        account = try found.decodeIfPresent(AccountRef.self, forKey: .account)
        amount = try found.decode(Money.self, forKey: .amount)
        currency = try found.decodeIfPresent(String.self, forKey: .currency)
        suggested = try found.decodeIfPresent(CategoryRef.self, forKey: .suggested)
        reason = try found.decode(String.self, forKey: .reason)
        excludable = try found.decode(Bool.self, forKey: .excludable)
        says = try found.decode(String.self, forKey: .says)
        // A row of "Where did it go?"'s own list, or an older engine's, does not say these.
        elsewhere = try found.decodeIfPresent(Bool.self, forKey: .elsewhere) ?? false
        left = try found.decodeIfPresent(Left.self, forKey: .left)
        may = try found.decodeIfPresent(May.self, forKey: .may)
    }

    /// The row as a screen shown before showed it, saying `says`: a decision made from it is
    /// one the engine answers as changed since it was shown, as when a joint owner decided the
    /// row meanwhile. For a debug build to draw what that reads (`-reviewState changed`).
    public func shown(saying says: String) -> ReviewRow {
        var before = self
        before.says = says
        return before
    }

    /// What its amount is in, where that is not `books`, the currency the queue is in: said
    /// beside the amount, as a journal says an entry's own; nil where it is the books'.
    public func currency(apartFrom books: String) -> String? {
        guard let currency, currency != books else { return nil }
        return currency
    }

    /// What its amount is in: its own currency, else the books'.
    public func currency(or books: String) -> String {
        currency ?? books
    }

    /// What the row is called on screen.
    public var title: String {
        if let payee, !payee.isEmpty { return payee }
        return narration.isEmpty ? "No description" : narration
    }

    /// Whether it is a carried account's difference with its bank, which is only confirmed.
    public var isReconciling: Bool { kind == .reconciling }

    /// What kind of row it is.
    public enum Kind: String, Sendable, Equatable {
        /// A transaction its bank or the import sent.
        case transaction
        /// The imported ledger and an account's bank disagree by this much as of a day: it is
        /// confirmed as it is, never booked elsewhere, excluded or accepted with its group.
        case reconciling
    }
}

extension ReviewRow.Kind: Decodable {
    /// A kind this app does not know yet is read as a transaction, whose decisions the engine
    /// still decides by its desk's rules, rather than failing the whole queue.
    public init(from decoder: any Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = Self(rawValue: raw) ?? .transaction
    }
}

/// One row's detail (`hearth.native.review.row_screen`): where it stands, what it may be
/// booked against, and the rows from the same merchant before it.
public struct ReviewDetail: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    public let row: ReviewRow
    public let decision: Standing
    /// What a reviewed row is booked against.
    public let booked: CategoryRef?
    /// The categories the viewer's own rows are or were suggested or booked as, the most used
    /// first, each saying whether the desk would book this row there.
    public let categories: [Offered]
    /// The viewer's own accounts it may be moved to.
    public let accounts: [AccountRef]
    public let earlier: [Earlier]
    /// How the row's merchant was booked before, from the books; nil from an older engine.
    public let before: Before?
    /// The entry exactly as the books file holds it, for reading; nil where it touches an
    /// account that is not the viewer's.
    public let entry: String?
    /// Who changed it, by name, oldest first.
    public let history: [EditableEntry.Change]

    /// A category the row may be booked against.
    public struct Offered: Decodable, Sendable, Equatable, Identifiable {
        public let name: String
        public let label: String
        /// How many of the viewer's rows are booked there.
        public let used: Int
        /// Whether the books hold it open on the row's day, in its currency.
        public let open: Bool
        /// The day the books close it, if they do.
        public let closes: Day?

        public var id: String { name }
        public var ref: CategoryRef { CategoryRef(name: name, label: label) }

        public init(name: String, label: String, used: Int, open: Bool, closes: Day? = nil) {
            self.name = name
            self.label = label
            self.used = used
            self.open = open
            self.closes = closes
        }
    }

    /// How the row's merchant was booked before (`hearth.native.review.merchant_history`).
    public struct Before: Decodable, Sendable, Equatable {
        /// The newest of them, the row itself aside.
        public let rows: [Row]
        /// How many there are in all.
        public let count: Int
        /// How the decided ones were booked, in words: "Decided as Groceries 7 times, split once", or nil while none is.
        public let said: String?
        /// The categories they were booked to most that the desk would book this row to: the
        /// row's own answers, 1 and 2.
        public let ways: [CategoryRef]

        public struct Row: Decodable, Sendable, Equatable {
            public let date: Day
            public let amount: Money
            /// What its amount is in where nothing converts it into the books' currency, as
            /// the journal tells an entry's own; nil for every other row.
            public var currency: String? = nil
            /// How it was booked, in words: a category, or "Split across 2".
            public let booked: String
            public let category: CategoryRef?
            /// Who decided it: "you", a member by name, or "your ledger".
            public let by: String?
        }
    }

    private enum CodingKeys: String, CodingKey {
        case computedAt, asOf, currency, recomputing, row, decision, booked, categories, accounts
        case earlier, before, entry, history
    }

    public init(from decoder: any Decoder) throws {
        let found = try decoder.container(keyedBy: CodingKeys.self)
        computedAt = try found.decode(Date.self, forKey: .computedAt)
        asOf = try found.decode(Day.self, forKey: .asOf)
        currency = try found.decode(String.self, forKey: .currency)
        recomputing = try found.decode(Bool.self, forKey: .recomputing)
        row = try found.decode(ReviewRow.self, forKey: .row)
        decision = try found.decode(Standing.self, forKey: .decision)
        booked = try found.decodeIfPresent(CategoryRef.self, forKey: .booked)
        categories = try found.decode([Offered].self, forKey: .categories)
        accounts = try found.decode([AccountRef].self, forKey: .accounts)
        earlier = try found.decode([Earlier].self, forKey: .earlier)
        before = try found.decodeIfPresent(Before.self, forKey: .before)
        entry = try found.decodeIfPresent(String.self, forKey: .entry)
        history = try found.decodeIfPresent([EditableEntry.Change].self, forKey: .history) ?? []
    }

    public enum Standing: String, Decodable, Sendable {
        case waiting
        /// Waiting to be told where its money went, which is asked under Where did it go?
        case elsewhere
        case reviewed
        case excluded
    }

    /// An earlier row from the same merchant, and how it stands.
    public struct Earlier: Decodable, Sendable, Equatable {
        public let date: Day
        public let amount: Money
        public let decision: Standing
        /// What it is booked as, or for one still waiting, suggested as.
        public let category: CategoryRef?
    }
}

/// The rows whose other side hearth does not see (`hearth.native.review.where_screen`),
/// grouped so that one answer settles each group.
public struct WherePage: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    public let rows: Int
    public let moved: Money
    /// The rows `moved` leaves out, by the currency each is in, which nothing converts into
    /// the books': said beside it in words (`Journal.LeftOut.words`). Absent from an older engine.
    public var leftOut: [Journal.LeftOut]? = nil
    public let groups: [WhereGroup]
}

public struct WhereGroup: Decodable, Sendable, Equatable, Identifiable {
    public let key: String
    public let title: String
    public let question: Question
    public let total: Money
    public let moved: Money
    public let since: Day
    /// The last digits the bank's words name for the other side.
    public let mask: String?
    public let describedOnce: Bool
    /// What the viewer said rows like these went into before.
    public let learned: Learned?
    /// The viewer's own accounts hearth does not see, which may answer it.
    public let accounts: [AccountRef]
    public let categories: [CategoryRef]
    /// The account chosen to begin with, or `WhereGroup.new`.
    public let chosen: String
    /// Whether an account, rather than a category, is the answer to begin with.
    public let byAccount: Bool
    public let rows: [ReviewRow]

    public var id: String { key }

    /// What `chosen` is when no account is chosen to begin with.
    public static let new = "new"

    public enum Question: String, Decodable, Sendable {
        /// Money arrived at a card from an account hearth does not see.
        case paidFrom = "paid-from"
        /// Money left a bank account for a card hearth does not see.
        case paidTo = "paid-to"
        case went
        case came
        case loan
    }

    public struct Learned: Decodable, Sendable, Equatable {
        public let account: AccountRef
        public let like: Int
    }

    public var outgoing: Bool { total.amount < 0 }
}

/// What the viewer decided in Review since a sitting began, newest first
/// (`hearth.native.review.sitting_screen`), and where a sitting beginning now begins.
public struct ReviewSitting: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    public let starts: Starts
    public let steps: [Step]

    /// Where a sitting begins, as the viewer is told it: opaque tokens, sent back as they came.
    public struct Starts: Decodable, Sendable, Equatable {
        public let since: String
        public let sinceLeave: String

        public init(since: String, sinceLeave: String) {
            self.since = since
            self.sinceLeave = sinceLeave
        }

        var given: Given { ["since": .text(since), "since_leave": .text(sinceLeave)] }
    }

    /// One decision of the sitting, in words.
    public struct Step: Decodable, Sendable, Equatable, Identifiable {
        /// The ruling an Undo takes back, or nil for a leave.
        public let ruling: String?
        /// The leave an Undo takes back, or nil for a ruling.
        public let leave: String?
        public let said: String
        public let rows: Int
        public let at: Date
        /// Whether Undo still takes it back.
        public let undoable: Bool

        public var id: String { ruling ?? leave ?? said }
    }
}
