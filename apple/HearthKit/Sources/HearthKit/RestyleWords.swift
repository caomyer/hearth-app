import Foundation

/// What the restyled screens say of the answers the engine gave them last (`docs/native.md`):
/// the accounts' headline and whose accounts are withheld, an account's change since the month
/// began, the holdings by class of asset and a holding's lots, and the rows Review cannot
/// hold. Nothing here adds anything up: every amount is the engine's own, and a figure it did
/// not send is left unsaid, never written as zero.
extension AccountsWords {
    /// Whose accounts the list adds up, as its headline and its total line say: the viewer's
    /// own alone, theirs and joint ones, or every account they may see, where another member's
    /// balance is listed too.
    public enum Whose: Sendable, Equatable {
        case yours, yoursAndJoint, everything

        public init(_ accounts: Accounts) {
            let listed = accounts.groups.flatMap(\.accounts)
            if listed.contains(where: { !$0.yours && $0.known != nil }) {
                self = .everything
            } else if listed.contains(where: { $0.yours && $0.owners.count > 1 }) {
                self = .yoursAndJoint
            } else {
                self = .yours
            }
        }

        /// Above the headline's figure: "Your accounts and joint ones".
        public var headline: String {
            switch self {
            case .yours: "Your accounts"
            case .yoursAndJoint: "Your accounts and joint ones"
            case .everything: "Every account you can see"
            }
        }

        /// The total line under the list: "Yours and joint".
        public var total: String {
            switch self {
            case .yours: "Yours"
            case .yoursAndJoint: "Yours and joint"
            case .everything: "Every account you can see"
            }
        }
    }

    /// Whether any balance the total adds up leaves out a holding with no price, so the total
    /// is at least what it says.
    public static func isFloor(_ accounts: Accounts) -> Bool {
        accounts.groups.flatMap(\.accounts).contains { $0.known != nil && $0.balance?.isFloor == true }
    }

    /// The headline's label: whose, the day, and "at least" where it leaves a holding out:
    /// "Your accounts and joint ones, Nov 20".
    public static func headline(_ accounts: Accounts, locale: Locale = .current) -> String {
        var said = "\(Whose(accounts).headline), \(Figures.day(accounts.asOf, locale: locale))"
        if isFloor(accounts) { said += ", at least" }
        return said
    }

    /// The headline's figure, in whole units, as every headline's is; nil where the engine
    /// says no balance listed is one it could add.
    public static func headlineFigure(_ accounts: Accounts, locale: Locale = .current) -> String? {
        guard let value = accounts.total?.value else { return nil }
        return Figures.total(value, currency: accounts.currency, locale: locale)
    }

    /// The total line's figure, to the cent as the list's balances are, and "at least" where
    /// it leaves a holding out.
    public static func totalFigure(_ accounts: Accounts, locale: Locale = .current) -> String? {
        guard let value = accounts.total?.value else { return nil }
        let text = Figures.cents(value, currency: accounts.currency, locale: locale)
        return isFloor(accounts) ? "at least \(text)" : text
    }

    /// What the total leaves out, for the footnote: "The total adds up 3 of the 4 accounts
    /// listed: the rest have no balance it can add." Nil where it adds up every one.
    public static func leavesOut(_ total: Accounts.Total?, locale: Locale = .current) -> String? {
        guard let total, let counted = total.counted, let listed = total.listed, counted < listed else { return nil }
        let rest = listed - counted == 1 ? "the other has" : "the rest have"
        return "The total adds up \(counted.formatted(.number.locale(locale))) of the \(listed.formatted(.number.locale(locale))) accounts listed: \(rest) no balance it can add."
    }

    /// A change since the month began, to the cent as an account's balance is: "Up $318.42",
    /// "Down $1,205.00", "No change".
    public static func change(_ money: Money, currency: String, locale: Locale = .current) -> String {
        let amount = Figures.cents(Money(abs(money.amount)), currency: currency, locale: locale)
        switch Figures.direction(money) {
        case .none: return "No change"
        case .up: return "Up \(amount)"
        case .down: return "Down \(amount)"
        }
    }
}

extension Holdings.Withheld {
    /// One locked line of Accounts, as Investments words its own: "Blake’s own accounts are
    /// private to Blake. Their total is inside the household’s net worth."
    public var accountsSentence: String {
        let whose =
            joint
            ? "The joint accounts of \(owners.formatted(.list(type: .and))) are private to their owners."
            : "\(name)\u{2019}s own accounts are private to \(name)."
        return inTotal ? "\(whose) Their total is inside the household\u{2019}s net worth." : whose
    }
}

extension InvestmentsWords {
    /// A class's share of the holdings, as its legend says it: "98.9%".
    public static func share(_ share: Money, locale: Locale = .current) -> String {
        (share.amount).formatted(.percent.precision(.fractionLength(1)).locale(locale))
    }

    /// Under the allocation, the holdings it leaves out: "1 holding with no price is in no
    /// class." Nil where there is none.
    public static func unclassed(_ allocation: Holdings.Allocation, locale: Locale = .current) -> String? {
        guard let unpriced = allocation.unpriced, unpriced > 0 else { return nil }
        return unpriced == 1
            ? "1 holding with no price is in no class."
            : "\(unpriced.formatted(.number.locale(locale))) holdings with no price are in no class."
    }

    /// Whether a class is the one the engine names for holdings nothing says the class of.
    public static func isUnclassified(_ label: String) -> Bool { label == "Unclassified" }

    /// Why an account's lots are not told: "Lots not known".
    public static let lotsNotKnown = "Lots not known"

    /// What a holding's lots not being known means, said under it.
    public static let lotsNotKnownWhy =
        "Some of it was booked with no lot, as a brokerage reports it, so what each lot cost is not known.".unorphaned
}

extension ReviewWords {
    /// What heads the rows Review cannot hold, under the queue.
    public static let notHeldTitle = "Review cannot ask about these"

    /// What the heading says when the pointer rests on it.
    public static let notHeldHelp =
        "Your ledger marks these transactions to check, but Review cannot ask about them. Each still counts in your figures, exactly as your ledger has it."

    /// A row Review cannot hold, by its words; "No words" where it has none.
    public static func notHeldTitle(_ row: ReviewQueue.NotHeld) -> String {
        row.payee.flatMap { $0.isEmpty ? nil : $0 } ?? "No words"
    }

    /// Its day and account, as a row of the queue says its day: "Oct 8 · Rewards card".
    public static func notHeldWhere(_ row: ReviewQueue.NotHeld, asOf: Day?, locale: Locale = .current) -> String? {
        let parts = [row.date.map { Figures.day($0, asOf: asOf, locale: locale) }, row.account?.name].compactMap(\.self)
        return parts.isEmpty ? nil : parts.joined(separator: " \u{00B7} ")
    }

    /// Its amount, exact as a row's own is, its currency after it where it is not the books';
    /// nil where the engine sends none.
    public static func notHeldAmount(_ row: ReviewQueue.NotHeld, books: String, locale: Locale = .current) -> String? {
        guard let amount = row.amount else { return nil }
        let own = row.currency.flatMap { $0 == books ? nil : $0 }
        return Figures.exactAmount(amount, in: own, books: books, locale: locale)
    }

    /// The end of Review when only rows it cannot hold are left: never that everything is done.
    public static let nothingToAsk = "Nothing Review can ask about"

    /// What the end says of them: "One transaction in your ledger is marked to check, but
    /// Review cannot ask about it. It still counts, exactly as your ledger has it, and is
    /// listed below."
    public static func notHeldSaid(_ count: Int, listedBelow: Bool, locale: Locale = .current) -> String {
        let rows = count == 1
            ? "One transaction in your ledger is"
            : "\(count.formatted(.number.locale(locale))) transactions in your ledger are"
        let it = count == 1 ? "it" : "them"
        let counts = count == 1 ? "It still counts" : "They still count"
        let listed = count == 1 ? "is" : "are"
        return "\(rows) marked to check, but Review cannot ask about \(it). \(counts), exactly as your ledger has \(it), and \(listed) listed \(listedBelow ? "below" : "under the queue")."
    }
}

extension StatementWords {
    /// Why a figure leads nowhere, in a sentence, from the engine's reason (`Lead.why`), for a
    /// part read only as a total its owners share: "Blake shares this total with you, not its
    /// transactions, so nothing behind it is shown."
    public static func leadsNowhere(_ why: String?, name: String) -> String {
        switch why {
        case "shared_total":
            return "\(name) shares this total with you, not its transactions, so nothing behind it is shown."
        case "not_known":
            return "Not known over this period, so nothing behind it is shown."
        default:
            return "Nothing behind this figure is yours to see."
        }
    }

    /// A part of the household read only as its total, as why net worth changed names it:
    /// "Blake's own accounts, a total Blake shares".
    public static func sharedLine(_ name: String) -> String {
        "\(name)\u{2019}s own accounts, a total \(name) shares"
    }
}
