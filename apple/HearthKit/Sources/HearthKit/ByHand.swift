import Foundation
import Observation

/// One of the viewer's own accounts kept by hand, as the engine tells it
/// (`hearth.native.editing.kept_of`): one no bank reports, so they may add transactions to it
/// and count what it holds.
public struct Kept: Decodable, Sendable, Equatable, Identifiable {
    public let id: String
    public let name: String
    /// Who else owns it, by name, and so sees what is put on it.
    public let sharedWith: [String]
    /// The one currency it is kept in, which a new transaction and a count are in.
    public let currency: String
    /// The day it was last counted; nil before its first count.
    public let countedOn: Day?
    /// The latest difference between a count and the books still waiting in Review.
    public let waiting: Waiting?

    public struct Waiting: Decodable, Sendable, Equatable {
        public let date: Day
        /// What the difference moved the account by: below zero where the count found less
        /// than the books held.
        public let amount: Money
    }

    public init(
        id: String, name: String, sharedWith: [String] = [], currency: String = "USD",
        countedOn: Day? = nil, waiting: Waiting? = nil
    ) {
        self.id = id
        self.name = name
        self.sharedWith = sharedWith
        self.currency = currency
        self.countedOn = countedOn
        self.waiting = waiting
    }

    /// As an account the editor names among the viewer's own.
    public var owned: OwnedAccount { OwnedAccount(id: id, name: name, sharedWith: sharedWith) }
}

/// Every account the viewer keeps by hand, and how they may name another one hearth does not
/// see (`hearth.native.editing.kept_screen`).
public struct KeptScreen: Screen {
    public let computedAt: Date
    public let asOf: Day
    public let currency: String
    public let recomputing: Bool
    public let accounts: [Kept]
    public let naming: Naming

    public struct Naming: Decodable, Sendable, Equatable {
        /// The kinds of account the viewer may name, in the engine's words.
        public let kinds: [String]
        /// Who may own it: the viewer alone, or with the members they may share with.
        public let owners: [Owners]
    }

    public struct Owners: Decodable, Sendable, Equatable, Identifiable, Hashable {
        public let key: String
        public let label: String
        public var id: String { key }
    }
}

/// What the app says of counting an account kept by hand, and of naming one.
public enum ByHandWords {
    /// Said before the first count of an account.
    public static let beforeFirstCount =
        "Hearth will keep this account's balance from what you count and the transactions you add. Months before your first count are not shown as known."

    /// The account's standing, where it is kept by hand: counted, or not yet.
    public static func standing(_ kept: Kept, counting: Bool) -> String? {
        if counting { return "Not checked: your count and the books disagree, in Review" }
        guard let day = kept.countedOn else {
            return "Not counted yet"
        }
        return "As you counted it on \(Figures.day(day))"
    }

    /// The latest difference with a count still waiting in Review, in plain words.
    public static func difference(_ waiting: Kept.Waiting, currency: String) -> String {
        // Exact, as the row it is, in its currency's own places at least (`amounts.written`).
        let size = abs(waiting.amount.amount)
        let given = max(Currencies.places(currency), max(0, -size.exponent))
        let amount = size.formatted(.currency(code: currency).precision(.fractionLength(given)))
        let more = waiting.amount.amount < 0 ? "less" : "more"
        return "You counted \(amount) \(more) than the books held on \(Figures.day(waiting.date)). The difference waits in Review, where you can say what it was or confirm it."
    }

    /// A kind of account, as the naming form offers it, with a line saying what it is for
    /// (`hearth.accounts.KINDS`).
    public static func kind(_ kind: String) -> (label: String, hint: String) {
        switch kind {
        case "bank": ("Bank account", "Checking or savings")
        case "card": ("Card", "A credit card you pay off")
        case "loan": ("Loan", "Money you owe: a car, a mortgage, family")
        case "owed": ("Money owed to you", "You lent it, and expect it back")
        case "cash": ("Cash", "Only if you keep track of a cash float")
        default: (kind.capitalized, "")
        }
    }
}

/// A count as the person is writing it: the day it says the account held what at the end of.
public struct CountDraft: Sendable, Equatable {
    public let account: Kept
    public var dayText: String
    public var balanceText: String
    /// The day to read a day typed without its year in.
    public let today: Day

    public init(account: Kept, today: Day) {
        self.account = account
        self.today = today
        dayText = Figures.date(today)
        balanceText = ""
    }

    /// How many places the account's currency is written to.
    public var places: Int { Currencies.places(account.currency) }

    public var typedDay: Day? { Figures.readDay(dayText, near: today) }
    public var typedBalance: Decimal? { EntryDraft.readAmount(balanceText, places: places) }

    /// Whether it may be sent: a day, and a balance, which may be nothing. A day that has not
    /// come yet is the engine's to refuse, in its own words, said where the person is.
    public var canSave: Bool {
        typedDay != nil && typedBalance != nil
    }

    /// What `count` is given.
    public var given: Given {
        [
            "account": .text(account.id),
            "date": .text(typedDay?.iso ?? ""),
            "balance": .text(EntryDraft.written(typedBalance ?? 0, places: places)),
        ]
    }
}

/// An account hearth does not see, as the person is naming it.
public struct NameDraft: Sendable, Equatable {
    public var kind: String
    public var place: String
    public var name: String
    public var mask: String
    public var owners: String

    public init(naming: KeptScreen.Naming) {
        kind = naming.kinds.first ?? "bank"
        place = ""
        name = ""
        mask = ""
        owners = naming.owners.first?.key ?? ""
    }

    /// Whether it may be sent: a name, last digits of two to four digits or none; the engine
    /// checks the rest and says why it refuses.
    public var canSave: Bool {
        let digits = mask.trimmingCharacters(in: .whitespaces)
        return !name.trimmingCharacters(in: .whitespaces).isEmpty && !owners.isEmpty
            && (digits.isEmpty || (digits.allSatisfy(\.isNumber) && (2...4).contains(digits.count)))
    }

    /// What `name_account` is given: where it is and its last digits only when said, as the
    /// engine reads an empty word as no word at all; its ledger name is the one the engine
    /// proposes.
    public var given: Given {
        var given: Given = [
            "kind": .text(kind),
            "name": .text(name.trimmingCharacters(in: .whitespaces)),
            "owners": .text(owners),
        ]
        let place = self.place.trimmingCharacters(in: .whitespaces)
        let digits = mask.trimmingCharacters(in: .whitespaces)
        if !place.isEmpty { given["where"] = .text(place) }
        if !digits.isEmpty { given["mask"] = .text(digits) }
        return given
    }
}

/// How many places a currency is written to, as Foundation knows it: 2 for most, 0 for yen.
enum Currencies {
    static func places(_ code: String) -> Int {
        let formatter = NumberFormatter()
        formatter.numberStyle = .currency
        formatter.currencyCode = code
        return formatter.maximumFractionDigits
    }
}

/// Counting one account kept by hand, or naming one hearth does not see: what was typed, and
/// what came of sending it, said where the person is.
@MainActor
@Observable
public final class ByHandSheet {
    /// Why the last send was not made, in the engine's words.
    public private(set) var refusal: String?
    public private(set) var isSaving = false
    /// What a send made: the account named, by its id; or true once a count is saved.
    public private(set) var named: String?
    public private(set) var counted = false
    /// What was sent when the engine refused it: sending it again would only be refused again.
    private var refusedFor: Given?

    private let decisions: Decisions

    public init(decisions: Decisions) {
        self.decisions = decisions
    }

    /// Whether a count may be sent: one that can be, not on its way, and not what was just refused.
    public func ready(_ draft: CountDraft) -> Bool {
        draft.canSave && !isSaving && draft.given != refusedFor
    }

    /// Whether an account may be named: as `ready` for a count.
    public func ready(_ draft: NameDraft) -> Bool {
        draft.canSave && !isSaving && draft.given != refusedFor
    }

    /// Says what an account holds at the end of a day, as one decision with the one Undo.
    public func count(_ draft: CountDraft) async {
        guard ready(draft) else { return }
        isSaving = true
        defer { isSaving = false }
        refusal = nil
        refusedFor = nil
        let result = await decisions.act("count", draft.given) { result in
            guard result.outcome == .counted else { return nil }
            return Notice(
                text: "Counted. Where it differs from the books waits in Review.", tone: .done,
                ruling: result.ruling, rows: result.rows, undoes: "Count",
                takenBack: "Taken back. The count is as it was before.")
        }
        settle(result, sent: draft.given) { counted = $0.outcome == .counted }
    }

    /// Names an account hearth does not see. Nothing is taken back by Undo: an account named
    /// is kept as any other, and is there for the next transaction or count at once.
    public func name(_ draft: NameDraft) async {
        guard ready(draft) else { return }
        isSaving = true
        defer { isSaving = false }
        refusal = nil
        refusedFor = nil
        let result = await decisions.act("name_account", draft.given) { result in
            guard result.outcome == .named else { return nil }
            return Notice(text: "Named \(draft.name). Hearth keeps it by hand: add what moves in and out of it, or count it.", tone: .done)
        }
        settle(result, sent: draft.given) { if $0.outcome == .named { named = $0.account } }
    }

    private func settle(_ result: ActResult?, sent: Given, _ done: (ActResult) -> Void) {
        guard let result else { return }
        if let refused = result.refused {
            refusal = refused.said
            refusedFor = sent
            return
        }
        switch result.outcome {
        case .counted, .named:
            done(result)
        case .missing:
            refusal = "That account is not yours to change."
            refusedFor = sent
        default:
            refusal = EntryWords.unknown
        }
    }
}
