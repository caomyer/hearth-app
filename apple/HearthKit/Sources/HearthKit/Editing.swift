import Foundation
import Observation

/// One row a person may change, as the engine tells it (`hearth.native.editing`): a bank's,
/// an entry of the household's own ledger, a card payment or one made by hand, all in one
/// shape, so the app never tells them apart.
public struct EntryScreen: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    /// The row, or nil when a new entry was asked for.
    public let entry: EditableEntry?
    /// The account kept by hand a new entry was asked for on; nil for a row.
    public let new: Kept?
    /// Where it may go: exactly the accounts the engine's act takes, each saying who else owns
    /// it.
    public let choices: Choices

    public struct Choices: Decodable, Sendable, Equatable {
        /// The viewer's own accounts the entry may move onto, its account changed.
        public let accounts: [OwnedAccount]
        /// The viewer's own accounts its booking, or a part of it, may go to besides a category.
        public let parts: [OwnedAccount]
    }
}

/// One of the viewer's own accounts, and who else owns it, by name.
public struct OwnedAccount: Decodable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    /// Who else sees what is put on it.
    public let sharedWith: [String]

    public init(id: String, name: String, sharedWith: [String] = []) {
        self.id = id
        self.name = name
        self.sharedWith = sharedWith
    }

    public var ref: AccountRef { AccountRef(id: id, name: name) }
}

public struct EditableEntry: Decodable, Sendable, Equatable {
    public let id: String
    public let from: From
    public let date: Day
    public let removed: Bool
    public let payee: String?
    public let narration: String?
    public let note: String?
    public let postings: [Posting]
    public let original: Original
    /// What an act on it is bound to: what it said, and the newest change on it, when shown.
    public let says: String
    /// The newest change on it, as the viewer is told it: an opaque token, sent back as it came;
    /// nil for a row the viewer may not change now, which is told none.
    public let version: String?
    /// Whether it is reviewed: saving one that is not also reviews it.
    public let reviewed: Bool
    public let may: May
    /// Why its date and amount stay as they are, when they do.
    public let fixed: Fixed?
    /// What of it the books set aside, in the engine's words.
    public let setAside: [String]
    public let history: [Change]
    /// The bank that set a bank's row's day, amount and words, as Accounts names its account's,
    /// told only to the row's reviewers; nil on every other entry, and from an engine that does
    /// not say.
    public var setBy: String? = nil

    public enum From: String, Decodable, Sendable {
        /// A bank's row; a card payment hearth booked from both banks' rows; an entry of the
        /// household's own ledger; one made by hand; or what a count and the books disagree by.
        case bank, card, ledger, hand, count
    }

    public enum Fixed: String, Decodable, Sendable {
        case bank, security, count
    }

    public struct Posting: Decodable, Sendable, Equatable {
        public let account: OwnedAccount?
        public let category: CategoryRef?
        public let amount: Money?
        public let currency: String?
        /// How many places its amount is written to, as the books write its currency: what
        /// `amount` alone forgets of "142.10".
        public let places: Int

        init(account: OwnedAccount?, category: CategoryRef?, amount: Money?, currency: String?, places: Int) {
            self.account = account
            self.category = category
            self.amount = amount
            self.currency = currency
            self.places = places
        }

        private enum CodingKeys: String, CodingKey {
            case account, category, amount, currency
        }

        public init(from decoder: any Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            account = try container.decodeIfPresent(OwnedAccount.self, forKey: .account)
            category = try container.decodeIfPresent(CategoryRef.self, forKey: .category)
            amount = try container.decodeIfPresent(Money.self, forKey: .amount)
            currency = try container.decodeIfPresent(String.self, forKey: .currency)
            let written = try container.decodeIfPresent(String.self, forKey: .amount) ?? ""
            places = written.firstIndex(of: ".").map { written.distance(from: written.index(after: $0), to: written.endIndex) } ?? 0
        }
    }

    public struct Original: Decodable, Sendable, Equatable {
        public let date: Day
        public let payee: String?
        public let narration: String?
        public let postings: [Posting]
    }

    public struct May: Decodable, Sendable, Equatable {
        public let booking: Bool
        public let payee: Bool
        public let words: Bool
        public let date: Bool
        public let removed: Bool
        public let amount: Bool
        public let account: Bool
        public let putBack: Bool
    }

    /// One change recorded on it: who made it, by name, "you" for the viewer, what it set, and
    /// each field it changed, as it was and as it is after it, as far as the viewer may be told.
    public struct Change: Decodable, Sendable, Equatable, Identifiable {
        /// The change, as the viewer is told it: an opaque token, never a count.
        public let ruling: String
        public let by: String
        public let at: Date
        public let set: [String]
        public let standing: Bool
        public let undoable: Bool
        /// Each field it changed; none for one told only as moved away or brought back.
        public let values: [HistoryValue]
        /// For a leave, who it was left for: by name to its author, "you" to whoever it is for.
        public let leftFor: [String]
        /// For a leave, the note left with it.
        public let said: String?
        public var id: String { ruling }

        public init(
            ruling: String, by: String, at: Date, set: [String], standing: Bool, undoable: Bool,
            values: [HistoryValue] = [], leftFor: [String] = [], said: String? = nil
        ) {
            self.ruling = ruling
            self.by = by
            self.at = at
            self.set = set
            self.standing = standing
            self.undoable = undoable
            self.values = values
            self.leftFor = leftFor
            self.said = said
        }

        private enum CodingKeys: String, CodingKey {
            case ruling, by, at, set, standing, undoable, values, leftFor, said
        }

        public init(from decoder: any Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            ruling = try container.decode(String.self, forKey: .ruling)
            by = try container.decode(String.self, forKey: .by)
            at = try container.decode(Date.self, forKey: .at)
            set = try container.decode([String].self, forKey: .set)
            standing = try container.decode(Bool.self, forKey: .standing)
            undoable = try container.decode(Bool.self, forKey: .undoable)
            values = try container.decodeIfPresent([HistoryValue].self, forKey: .values) ?? []
            leftFor = try container.decodeIfPresent([String].self, forKey: .leftFor) ?? []
            said = try container.decodeIfPresent(String.self, forKey: .said)
        }
    }

    /// A transaction not made yet, on one of the viewer's accounts kept by hand, dated `day`:
    /// what the editor starts a new one from. Its account is the one it is made on, its day
    /// and amount are the person's, and it has no history.
    public static func blank(on kept: Kept, day: Day) -> EditableEntry {
        let side = Posting(account: kept.owned, category: nil, amount: nil, currency: kept.currency, places: Currencies.places(kept.currency))
        return EditableEntry(
            id: "", from: .hand, date: day, removed: false, payee: nil, narration: nil, note: nil,
            postings: [side], original: Original(date: day, payee: nil, narration: nil, postings: [side]),
            says: "", version: nil, reviewed: true,
            may: May(booking: true, payee: true, words: true, date: true, removed: false, amount: true, account: true, putBack: false),
            fixed: nil, setAside: [], history: [])
    }

    /// Whether it is not made yet.
    public var isNew: Bool { id.isEmpty }

    /// The viewer's own account it is on: the first account among its postings.
    public var account: OwnedAccount? { postings.first { $0.account != nil }?.account }

    /// What it did to that account, in the ledger's signs.
    public var amount: Money? { postings.first { $0.account != nil }?.amount }

    /// Where its money went: every posting but the account's own.
    public var booking: [Posting] {
        guard let first = postings.firstIndex(where: { $0.account != nil }) else { return postings }
        return postings.enumerated().filter { $0.offset != first }.map(\.element)
    }
}

/// Where one part of a row's money goes: a category by its full name, or one of the viewer's
/// own accounts.
public enum PartTarget: Sendable, Hashable {
    case category(CategoryRef)
    case account(OwnedAccount)

    public var label: String {
        switch self {
        case .category(let category): category.label
        case .account(let account): account.name
        }
    }

    var given: Given {
        switch self {
        case .category(let category): ["category": .text(category.name)]
        case .account(let account): ["account": .text(account.id)]
        }
    }

    /// Who else sees what is put here: nobody for a category.
    var sharedWith: [String] {
        if case .account(let account) = self { return account.sharedWith }
        return []
    }
}

/// One part of a split as the person is writing it: where it goes and its share, as typed.
public struct DraftPart: Sendable, Hashable, Identifiable {
    public let id: UUID
    public var target: PartTarget?
    /// As typed, in the row's own sign as a person reads it: what of the row's amount this
    /// part takes.
    public var share: String

    public init(id: UUID = UUID(), target: PartTarget? = nil, share: String = "") {
        self.id = id
        self.target = target
        self.share = share
    }
}

/// An entry as the person is changing it, and everything the editor says of it: what is
/// fixed and why, the split's live remainder, whether it may be saved, and what Save says.
/// It computes nothing of the books: the engine checks every change and says why one is
/// refused.
public struct EntryDraft: Sendable, Equatable {
    public let entry: EditableEntry
    public var payee: String
    public var narration: String
    public var note: String
    /// Its day and amount as typed, where its facts are its owner's to change: an entry of the
    /// ledger's or one made by hand, never a bank's. Each is shown as the app writes them
    /// everywhere else, "Mar 5, 2026" and "−40.00", and read as a person types them.
    public var dayText: String
    public var amountText: String
    /// The viewer's own account it is on, which may change where its facts may.
    public var account: OwnedAccount?
    /// One category for the whole row, or a split across `parts`.
    public var category: PartTarget?
    public var parts: [DraftPart]
    public var splitting: Bool
    /// For a new transaction, whether its money left the account, as most do; its amount is
    /// typed without a sign.
    public var outgoing = true
    /// The parts whose share the person typed: any other of a split takes what is left.
    public private(set) var typed: Set<UUID> = []

    public init(_ entry: EditableEntry) {
        self.entry = entry
        payee = entry.payee ?? ""
        narration = entry.narration ?? ""
        note = entry.note ?? ""
        dayText = Figures.date(entry.date)
        let own = entry.postings.first { $0.account != nil }
        amountText = own?.amount.map { Self.shown($0.amount, places: own?.places ?? 2) } ?? ""
        if entry.isNew { dayText = Figures.date(entry.date) }
        account = entry.account
        let booked = entry.booking
        let targets = booked.map(Self.target)
        if booked.count > 1 {
            splitting = true
            category = nil
            parts = zip(booked, targets).map { posting, target in
                DraftPart(
                    target: target,
                    share: posting.amount.map { Self.written($0.amount, places: posting.places) } ?? "")
            }
        } else {
            splitting = false
            category = targets.first ?? nil
            parts = []
        }
    }

    private static func target(_ posting: EditableEntry.Posting) -> PartTarget? {
        if let account = posting.account { return .account(account) }
        if let category = posting.category { return .category(category) }
        return nil
    }

    /// An amount written to `places`, as the books write its currency: "-12.50", "1200".
    public static func written(_ amount: Decimal, places: Int) -> String {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.numberStyle = .decimal
        formatter.usesGroupingSeparator = false
        formatter.minimumFractionDigits = places
        formatter.maximumFractionDigits = places
        return formatter.string(from: NSDecimalNumber(decimal: amount)) ?? "\(amount)"
    }

    /// An amount as the editor shows it, as the app writes amounts everywhere else: its true
    /// minus, grouped, to the row's places: "−1,200.00".
    public static func shown(_ amount: Decimal, places: Int) -> String {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.numberStyle = .decimal
        formatter.usesGroupingSeparator = true
        formatter.groupingSeparator = ","
        formatter.groupingSize = 3
        formatter.minimumFractionDigits = places
        formatter.maximumFractionDigits = places
        let text = formatter.string(from: NSDecimalNumber(decimal: abs(amount))) ?? "\(abs(amount))"
        return amount < 0 ? "\u{2212}\(text)" : text
    }

    /// An amount as a person types it: with a hyphen or a true minus, or a plus, a currency's
    /// sign, grouping or none. Nil for what is no amount, or one written more finely than
    /// `places`.
    public static func readAmount(_ text: String, places: Int) -> Decimal? {
        var plain = text.filter { !$0.isWhitespace && $0 != "," && !"$€£¥".contains($0) }
        plain = plain.replacingOccurrences(of: "\u{2212}", with: "-")
        if plain.hasPrefix("+") { plain.removeFirst() }
        guard plain.wholeMatch(of: /-?(\d+(\.\d*)?|\.\d+)/) != nil,
            let value = Decimal(string: plain, locale: Locale(identifier: "en_US_POSIX"))
        else { return nil }
        if let dot = plain.firstIndex(of: "."), plain.distance(from: plain.index(after: dot), to: plain.endIndex) > places {
            return nil
        }
        return value
    }

    /// The day as typed, read as `Figures.readDay` reads one; nil for one it cannot read.
    public var typedDay: Day? { Figures.readDay(dayText, near: entry.date) }

    /// The amount as typed; nil for one that is no amount in the row's places.
    public var typedAmount: Decimal? {
        guard let read = Self.readAmount(amountText, places: places) else { return nil }
        // A new one's amount is typed as a person says it, and its way is said beside it.
        guard entry.isNew else { return read }
        return outgoing ? -abs(read) : abs(read)
    }

    /// Whether what was typed as its day or its amount is not one, where they may change:
    /// Save waits until it is.
    public var factsInvalid: Bool {
        (entry.may.date && typedDay == nil) || (entry.may.amount && typedAmount == nil)
    }

    /// How many places the row's own amount is written to: its currency's, as the books keep
    /// it, which every share is written to as well.
    public var places: Int {
        entry.postings.first { $0.account != nil }?.places ?? 2
    }

    // MARK: Splitting

    /// A share as typed, read in the row's own places; nil for one that is no amount, or is
    /// written more finely than the row.
    public func share(_ part: DraftPart) -> Decimal? {
        Self.readAmount(part.share, places: places)
    }

    /// What the row's amount comes to, as a person reads it: what left the account, or came
    /// into it, as one number, which the parts must add up to.
    public var total: Decimal {
        -((entry.may.amount ? typedAmount : nil) ?? entry.amount?.amount ?? 0)
    }

    /// What the parts leave of the row, live: zero once they add up to it exactly.
    public var remainder: Decimal {
        total - parts.compactMap(share).reduce(Decimal(0), +)
    }

    /// Whether every part names where it goes and an amount in the row's own places, none of
    /// them nothing, and together they come to the row exactly.
    public var splitReady: Bool {
        parts.count >= 2 && parts.count <= Self.mostParts
            && parts.allSatisfy { $0.target != nil && share($0).map { $0 != 0 } == true }
            && remainder == 0
    }

    public static let mostParts = 20

    /// Splits the row in two: the whole of it where it is booked now, and a part to share.
    public mutating func split() {
        splitting = true
        typed = []
        parts = [DraftPart(target: category, share: Self.written(total, places: places)), DraftPart()]
    }

    /// Writes one part's share as the person typed it. While exactly one part is left that they
    /// have not typed in, it holds what the others leave, so nobody does the subtraction.
    public mutating func setShare(_ id: UUID, _ text: String) {
        guard let index = parts.firstIndex(where: { $0.id == id }) else { return }
        parts[index].share = text
        typed.insert(id)
        fillRest()
    }

    /// A new part, holding what is left to place.
    public mutating func addPart() {
        guard parts.count < Self.mostParts else { return }
        let left = remainder
        parts.append(DraftPart(share: left == 0 ? "" : Self.written(left, places: places)))
    }

    public mutating func removePart(_ id: UUID) {
        guard parts.count > 2 else { return }
        parts.removeAll { $0.id == id }
        typed.remove(id)
        fillRest()
    }

    private mutating func fillRest() {
        let open = parts.indices.filter { !typed.contains(parts[$0].id) }
        guard open.count == 1, let rest = open.first else { return }
        let others = parts.indices.filter { $0 != rest }.compactMap { share(parts[$0]) }.reduce(Decimal(0), +)
        parts[rest].share = Self.written(total - others, places: places)
    }

    // MARK: What changes

    private var bookingChanged: Bool {
        if splitting { return parts.map(\.target) != Self(entry).parts.map(\.target) || sharesChanged }
        return category != Self(entry).category
    }

    private var sharesChanged: Bool {
        parts.map { share($0) } != Self(entry).parts.map { share($0) }
    }

    private func word(_ now: String, _ was: String?) -> Asked? {
        let typed = now.trimmingCharacters(in: .whitespacesAndNewlines)
        guard typed != (was ?? "") else { return nil }
        // Emptied, a word goes back to the row's own.
        return typed.isEmpty ? .nothing : .text(typed)
    }

    /// Everything the person changed, as `amend`'s `set` takes it; empty when nothing did.
    public var changes: Given {
        var set: Given = [:]
        if let payee = word(payee, entry.payee), entry.may.payee { set["payee"] = payee }
        if let narration = word(narration, entry.narration) { set["narration"] = narration }
        if let note = word(note, entry.note) { set["note"] = note }
        if entry.may.date, let day = typedDay, day != entry.date { set["date"] = .text(day.iso) }
        if entry.may.amount, let amount = typedAmount, amount != entry.amount?.amount {
            set["amount"] = .text(Self.written(amount, places: places))
        }
        if entry.may.account, let account, account.id != entry.account?.id { set["account"] = .text(account.id) }
        if entry.may.booking, bookingChanged || (!entry.reviewed && !splitting && category != nil) {
            if let booking { set[splitting ? "parts" : "category"] = booking }
        }
        return set
    }

    /// Where its money goes, as `amend` and `enter` take it: a split's parts, the last taking
    /// what the others leave, worked out by the engine; or one category.
    private var booking: Asked? {
        if splitting {
            let last = parts.count - 1
            return .objects(
                parts.enumerated().map { index, part in
                    var given = part.target?.given ?? [:]
                    if index == last {
                        given["rest"] = .flag(true)
                    } else if let share = share(part) {
                        given["amount"] = .text(Self.written(-share, places: places))
                    }
                    return given
                })
        }
        if case .category(let category) = category { return .text(category.name) }
        return nil
    }

    /// Whether Save does anything, and may: something changed, its day and amount are ones,
    /// and a split adds up.
    public var canSave: Bool {
        if entry.isNew {
            // One whole transaction goes to a category; to another account only as a part.
            var categorised = false
            if case .category? = category { categorised = true }
            return account != nil && !factsInvalid && typedAmount != 0
                && (splitting ? splitReady : categorised)
        }
        return entry.version != nil && !changes.isEmpty && !factsInvalid && (!splitting || splitReady)
    }

    /// What Save says: on a row nobody has reviewed, saving reviews it too.
    public var saveLabel: String {
        entry.isNew ? "Add Transaction" : entry.reviewed ? "Save" : "Save and Review"
    }

    /// What `enter` is given for a new one: where, when, how much, where it went, and any
    /// words the person gave it.
    public var entering: Given {
        var given: Given = [
            "account": .text(account?.id ?? ""),
            "date": .text(typedDay?.iso ?? ""),
            "amount": .text(Self.written(typedAmount ?? 0, places: places)),
        ]
        if splitting, case .objects(let parts)? = booking {
            given["parts"] = .objects(parts)
        } else if case .category(let category)? = category {
            given["category"] = .text(category.name)
        }
        for (key, text) in [("payee", payee), ("narration", narration), ("note", note)] {
            let typed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            if !typed.isEmpty { given[key] = .text(typed) }
        }
        return given
    }

    /// What `amend` is given: the entry as it was shown, and what changed.
    public var given: Given {
        [
            "entry": .text(entry.id),
            "version": .text(entry.version ?? ""),
            "says": .text(entry.says),
            "set": .object(changes),
        ]
    }

    // MARK: Who will see it

    /// Who would come to see this entry's note who does not now: the other owners of an
    /// account a part moves it onto that none of the accounts it is on shares with them. Said
    /// before it is saved, so nobody's note reaches anyone by surprise.
    public var newReaders: [String] {
        let note = self.note.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !note.isEmpty else { return [] }
        let now = Set(entry.postings.compactMap(\.account).flatMap(\.sharedWith))
        let targets = splitting ? parts.compactMap(\.target) : [category].compactMap { $0 }
        let then = Set(targets.flatMap(\.sharedWith))
        return then.subtracting(now).sorted()
    }
}

/// The editor of one row: what the engine says of it, the draft the person is writing, and what
/// came of the last save, said where the person is, never in an alert that loses their typing.
@MainActor
@Observable
public final class EntryEditor {
    public enum State: Equatable, Sendable {
        case opening
        case ready
        /// It is not on the viewer's desk any more, or never was.
        case missing
        case stopped
        /// The engine answered in a shape this app cannot read: the app and its engine are out
        /// of step, which the person is told rather than shown an empty pane.
        case unreadable
    }

    public private(set) var state: State = .opening
    public private(set) var screen: EntryScreen?
    public var draft: EntryDraft?
    /// Why the last save was not made, in the engine's words for the person.
    public private(set) var refusal: String?
    public private(set) var isSaving = false

    public let id: String
    private let engine: any Acting
    private let decisions: Decisions

    /// The account a new transaction is made on, while it is one not made yet.
    public private(set) var newOn: Kept?
    /// Every account kept by hand a new transaction may be made on, to choose among.
    public let keptAccounts: [Kept]
    /// The day a new transaction starts on: the household's today.
    private let today: Day?
    /// Whether the transaction a new one was is made, so its sheet may close.
    public private(set) var made = false

    public init(id: String, engine: any Acting, decisions: Decisions) {
        self.id = id
        self.engine = engine
        self.decisions = decisions
        keptAccounts = []
        today = nil
    }

    /// The editor of a transaction not made yet, on `account`, one of `kept`, dated `today`.
    public init(newOn account: Kept, kept: [Kept], today: Day, engine: any Acting, decisions: Decisions) {
        id = ""
        newOn = account
        keptAccounts = kept
        self.today = today
        self.engine = engine
        self.decisions = decisions
    }

    /// Makes the new transaction on another of the accounts kept by hand, keeping what was
    /// typed but where its money went, which that account may not take.
    public func choose(_ account: Kept) async {
        guard newOn != nil, account != newOn else { return }
        let kept = draft
        newOn = account
        await open()
        guard var fresh = draft, let kept else { return }
        fresh.payee = kept.payee
        fresh.narration = kept.narration
        fresh.note = kept.note
        fresh.dayText = kept.dayText
        fresh.amountText = kept.amountText
        fresh.outgoing = kept.outgoing
        if case .category = kept.category { fresh.category = kept.category }
        draft = fresh
    }

    /// Asks for the row as it is now, and starts the draft from it, keeping nothing typed.
    public func open() async {
        do {
            let asked: Given = newOn.map { ["account": .text($0.id)] } ?? ["id": .text(id)]
            var answer = try await engine.ask("entry", with: asked, as: EntryScreen.self)
            // While the books are worked out the engine has no entry to give: asked again once
            // a second has passed, for as long as the editor is open, never left waiting.
            while case .loading = answer, !Task.isCancelled {
                try await Task.sleep(for: .seconds(1))
                answer = try await engine.ask("entry", with: asked, as: EntryScreen.self)
            }
            switch answer {
            case .ready(let found):
                screen = found
                if let kept = found.new {
                    draft = EntryDraft(.blank(on: kept, day: today ?? found.asOf))
                    state = .ready
                } else if let entry = found.entry {
                    draft = EntryDraft(entry)
                    state = .ready
                } else {
                    state = .missing
                }
            case .loading:
                state = .opening
            case .missing, .failed, .signedOut:
                state = .missing
            }
        } catch is DecodingError {
            state = .unreadable
        } catch is CancellationError {
            return
        } catch {
            state = .stopped
        }
    }

    /// The viewer's own accounts the row, or a part of it, may go to besides a category:
    /// exactly those the engine takes.
    public var accounts: [OwnedAccount] { screen?.choices.parts ?? [] }

    /// The viewer's own accounts the row may move onto, its own first: exactly those the
    /// engine's `amend` takes as its account.
    public var movesTo: [OwnedAccount] {
        if newOn != nil { return keptAccounts.map(\.owned) }
        let own = screen?.entry?.account.map { [$0] } ?? []
        return own + (screen?.choices.accounts ?? []).filter { $0.id != own.first?.id }
    }

    /// Saves what changed. A refusal is said in place and the draft kept as typed; a row that
    /// changed since it was shown is opened again as it is now, and said so.
    public func save() async {
        guard let draft, draft.canSave, !isSaving else { return }
        isSaving = true
        defer { isSaving = false }
        refusal = nil
        if draft.entry.isNew {
            let on = newOn?.name ?? ""
            let result = await decisions.act("enter", draft.entering) { result in
                guard result.outcome == .entered else { return nil }
                return Notice(
                    text: "Added to \(on).", tone: .done, ruling: result.ruling, rows: result.rows,
                    undoes: "New Transaction", takenBack: "Taken back. It is as it was before it was added.")
            }
            if result?.outcome == .entered {
                made = true
            } else {
                await settle(result)
            }
            return
        }
        let result = await decisions.act("amend", draft.given) { EntryWords.notice(after: draft, $0) }
        await settle(result)
    }

    /// Puts the row back as its bank or its ledger had it, or takes away one made by hand.
    public func putBack() async {
        guard let entry = draft?.entry, entry.may.putBack, !isSaving else { return }
        isSaving = true
        defer { isSaving = false }
        refusal = nil
        guard let version = entry.version else { return }
        let given: Given = ["entry": .text(entry.id), "version": .text(version), "says": .text(entry.says)]
        let result = await decisions.act("put_back", given) { EntryWords.notice(putBack: entry, $0) }
        await settle(result)
    }

    /// Says `refusal` where a refusal is said, keeping the draft: for a look at that state
    /// without asking the engine for one.
    public func say(_ refusal: String) {
        self.refusal = refusal
    }

    /// Takes the draft back to the row as it is, losing what was typed.
    public func cancel() {
        refusal = nil
        if let entry = screen?.entry { draft = EntryDraft(entry) }
    }

    private func settle(_ result: ActResult?) async {
        guard let result else { return }
        if let refused = result.refused {
            refusal = refused.said
            return
        }
        switch result.outcome {
        case .changed:
            refusal = EntryWords.changed
            await open()
        case .amended, .putBack:
            await open()
        case .missing:
            state = .missing
        default:
            refusal = EntryWords.unknown
        }
    }
}
