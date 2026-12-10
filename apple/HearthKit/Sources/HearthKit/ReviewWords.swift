import Foundation

/// What Review says of a decision, in the review pages' own words where they have them
/// (`hearth.web.routes.review.OUTCOMES`).
public enum ReviewWords {
    /// A carried account's difference with its bank in the engine's words, every day in it
    /// said by the app's one rule for days (`Figures.day`), its year only outside the year the
    /// books stand on, as its sibling, a count's difference, says its day. The engine writes
    /// each day with its year ("Sep 2, 2026"), as the sentence is also the entry's narration in
    /// the books, where a day stands alone.
    public static func carriedDifference(_ narration: String, asOf: Day?, locale: Locale = .current) -> String {
        guard let asOf else { return narration }
        // The engine names a month as `%b` does: in English, whatever the Mac's language.
        var calendar = Calendar(identifier: .gregorian)
        calendar.locale = Locale(identifier: "en_US_POSIX")
        let months = calendar.shortMonthSymbols
        return narration.replacing(#/([A-Z][a-z]{2}) (\d{1,2}), (\d{4})/#) { found in
            guard let month = months.firstIndex(of: String(found.output.1)),
                let day = Int(found.output.2), let year = Int(found.output.3)
            else { return String(found.output.0) }
            return Figures.day(Day(year: year, month: month + 1, day: day), asOf: asOf, locale: locale)
        }
    }

    static let stopped = "Hearth's engine stopped, so that was not saved. Quit hearth and open it again."
    /// Hearth's own words for a household this copy refuses to open (`hearth.db.NEWER_SAID`).
    public static let newer = "This household was last opened by a newer Hearth. Update this copy to open it."
    /// Hearth's own words for a household whose key is missing (`hearth.db.NO_KEY_SAID`).
    public static let noKey = "This household's key is missing. Restore the household from a backup to open it."
    /// Hearth's own words for a folder whose database is no household (`hearth.db.NOT_HOUSEHOLD_SAID`).
    public static let notHousehold = "This is not a Hearth household. Choose the folder a household is kept in."

    /// What a row nothing could be suggested for is booked against while it waits
    /// (`hearth.review.pile.UNRESOLVED`).
    public static let unresolved = "Equity:Review:Unresolved"

    /// A row a joint owner decided since it was shown: nothing of the person's was kept.
    /// A decision asked for while Hearth cannot yet say where this sitting begins, as just
    /// after it opens, while it works out the books: made in no sitting, Undo could not take
    /// it back, so it is not made.
    public static let notYet = "Hearth is still working out your books. Try that again in a moment."

    public static func changedUnder(by name: String?) -> String {
        guard let name, name != "you" else {
            return "This changed since hearth showed it, so nothing of yours was saved. Here it is as it is now."
        }
        return "\(name) decided this since hearth showed it, so nothing of yours was saved. Here it is as it is now."
    }

    /// A category the books close on the row's day, chosen: refused in place, before asking.
    public static func closedCategory(_ label: String, on day: String) -> String {
        "\(label) is not open on \(day) in your ledger, so the row stays as it was. Choose another category."
    }

    /// What kind of account "Where did it go?" asks about, as its answer says it.
    public static func unseenAccount(_ asks: WhereAsk) -> String {
        switch asks.question {
        case .paidTo, .paidFrom: "a card of yours hearth does not see"
        case .loan: "a loan of yours hearth does not see"
        case .went, .came: "an account of yours hearth does not see"
        }
    }

    /// Nobody else reviews the row, so there is nobody to leave it for.
    public static let notShared = "Nobody else reviews this transaction, so there is nobody to leave it for."
    /// Undo, with nothing of this sitting's to take back.
    public static let nothingToTakeBack = "Nothing to take back in this sitting."

    /// A skip, taken back.
    public static func unskipped(_ title: String) -> String {
        "\(title) is back where it was."
    }

    /// What leaving a row for its other owners did.
    public static func left(_ result: ActResult, row: ReviewRow, for names: [String]) -> Notice? {
        switch result.outcome {
        case .left:
            let whom = names.isEmpty ? "the other owner" : names.formatted(.list(type: .and))
            return Notice(text: "Left \(row.title) for \(whom). Either of you can still decide it.", tone: .done)
        case .notShared:
            return Notice(text: notShared, tone: .problem)
        case .changed:
            return Notice(
                text: "That transaction changed since hearth showed it, so it was not left. Here it is as it is now.",
                tone: .problem)
        case .missing:
            return Notice(text: "That is no longer waiting for you. Here is what is waiting now.", tone: .problem)
        default:
            return Notice(text: "Hearth could not say what became of that. Here is what is waiting now.", tone: .problem)
        }
    }

    /// What taking a leave back did.
    public static func leaveUndone(_ result: ActResult) -> Notice? {
        switch result.outcome {
        case .undone:
            return Notice(text: "Taken back. It waits for you alone again.", tone: .done)
        case .missing:
            return Notice(text: "That can no longer be taken back.", tone: .problem)
        default:
            return nil
        }
    }

    /// What a decision did, as the notice under the queue says it.
    public static func notice(for decision: Decision, _ result: ActResult) -> Notice? {
        let label = destination(of: decision)
        switch result.outcome {
        case .accepted:
            if case .accept(let row) = decision, row.isReconciling {
                return Notice(
                    text: "Confirmed. The difference stays booked as it is.",
                    tone: .done, ruling: result.ruling, rows: result.rows)
            }
            let text =
                decision.count == 1 && result.rows == 1
                ? "Accepted \(subject(of: decision))as \(label)." : "Accepted \(result.rows.formatted()) as \(label)."
            return Notice(text: text, tone: .done, ruling: result.ruling, rows: result.rows)
        case .booked:
            let text: String
            if let row = decision.row {
                text = "Booked \(row.title) as \(label)."
            } else {
                text = "\(done(decision, result.rows))."
            }
            return Notice(text: text, tone: .done, ruling: result.ruling, rows: result.rows)
        case .moved:
            let them = result.rows == 1 ? "It moved" : "They moved"
            let moved = decision.row.map { "Moved \($0.title) to \(label)." } ?? "\(done(decision, result.rows))."
            let text =
                "\(moved) \(them) between your accounts, so \(result.rows == 1 ? "it is" : "they are") neither spending nor income."
            return Notice(text: text, tone: .done, ruling: result.ruling, rows: result.rows)
        case .checked where decision.row == nil:
            // A decision of several: what it decided, and how many it left waiting, and why.
            return Notice(text: left(result, of: decision), tone: .problem, ruling: result.ruling, rows: result.rows)
        case .unanswered:
            return Notice(text: unanswered, tone: .problem)
        case .excluded:
            return Notice(
                text: "Marked as not a transaction. It books nothing.", tone: .done, ruling: result.ruling,
                rows: result.rows)
        case .changed:
            return Notice(text: changed(result, of: decision), tone: .problem, ruling: result.ruling, rows: result.rows)
        case .notOneDecision:
            return Notice(
                text:
                    "That group is not one kind of transaction, so it cannot be accepted all at once. Its transactions are waiting for a look one by one.",
                tone: .problem)
        case .notAnAccount:
            return Notice(
                text: "That transaction is still waiting. Enter a full category name, like Expenses:Groceries.",
                tone: .problem)
        case .notYours:
            return Notice(
                text:
                    "That transaction is still waiting. It can go to a spending or income category, like Expenses:Groceries, or move to one of your own accounts in hearth. If the money went to an account hearth does not see, such as savings at a bank you have not connected or a car loan, name that account in hearth in the browser.",
                tone: .problem)
        case .banksAccount:
            return Notice(
                text:
                    "That transaction is still waiting. That account's balance is the one its bank reports, so only the bank's own transactions go in it: moving this one there would count money the bank says is not there.",
                tone: .problem)
        case .banksRow:
            return Notice(
                text:
                    "That transaction is still waiting. Its bank counts it in the balance it reports for this account, so hearth cannot leave it out without disagreeing with the bank. Here it can go to any spending or income category.",
                tone: .problem)
        case .checked:
            return Notice(
                text:
                    "That transaction is still waiting. Your ledger checks the balance of an account booking it there would change, so it was not saved: choose another category.",
                tone: .problem)
        case .notOpen:
            if case .moveGroup = decision {
                return Notice(
                    text:
                        "That was not saved. Your books close that category before the day of a transaction here, or keep it for another currency. Choose a category that is open then.",
                    tone: .problem)
            }
            return Notice(
                text:
                    "That transaction is still waiting. Your books close that category before the day of this transaction, or keep it for another currency, so it cannot be booked there. Choose a category that is open on its day.",
                tone: .problem)
        case .missing:
            return Notice(
                text: "That is no longer waiting for you. Here is what is waiting now.", tone: .problem)
        case .newer:
            return Notice(text: newer, tone: .problem)
        case .notHousehold:
            return Notice(text: notHousehold, tone: .problem)
        case .noKey:
            return Notice(text: noKey, tone: .problem)
        case .unknown, .failed:
            return Notice(
                text: "Hearth could not say what became of that. Here is what is waiting now.", tone: .problem)
        case .undone, .started, .running, .notAllowed, .signedOut, .matched, .refused, .assigned,
            .amended, .entered, .putBack, .counted, .named, .left, .notShared:
            // Not a review decision's outcome: an entry's or an account's, told by its own words.
            return nil
        }
    }

    /// What taking a decision back did.
    public static func undone(_ result: ActResult) -> Notice? {
        switch result.outcome {
        case .undone:
            let text =
                result.rows == 1
                ? "Taken back. That transaction is waiting for review again."
                : "Taken back. \(result.rows.formatted()) transactions are waiting for review again."
            return Notice(text: text, tone: .done)
        case .missing:
            return Notice(text: "That decision can no longer be taken back.", tone: .problem)
        default:
            return nil
        }
    }

    /// What an Undo would take back, for the person to read before they press it.
    public static func undoHelp(_ notice: Notice) -> String {
        notice.rows == 1
            ? "Take back exactly this decision: the transaction will wait for review again."
            : "Take back exactly this decision: \(notice.rows.formatted()) transactions will wait for review again."
    }

    private static func changed(_ result: ActResult, of decision: Decision) -> String {
        let left = result.changed
        guard result.rows > 0 else {
            return left == 1 && decision.count == 1
                ? "That transaction changed since hearth showed it, so it was left waiting. Here it is as it is now."
                : "Those changed since hearth showed them, so they were left waiting. Here they are as they are now."
        }
        return Self.left(result, of: decision)
    }

    /// A group's accept refused, as it has no answer to apply: nothing is saved.
    public static let unanswered =
        "Nothing was saved: a transaction of that group has nothing suggested, so there is no answer to accept. Say what it is, or where its money went, first."

    /// What a decision of several did, and each row it left waiting, counted by why: changed
    /// since hearth showed it, or held back by a balance check of the household's ledger.
    static func left(_ result: ActResult, of decision: Decision) -> String {
        let checked = min(result.checked, result.changed)
        let changed = result.changed - checked
        let decided = result.rows > 0 ? "\(done(decision, result.rows)). " : "Nothing was saved. "
        var why: [String] = []
        if changed > 0 {
            why.append("\(changed.formatted()) changed since hearth showed \(changed == 1 ? "it" : "them")")
        }
        if checked > 0 {
            why.append("\(checked.formatted()) would change an account whose balance your ledger checks")
        }
        let waiting = result.changed
        switch why.count {
        case 0:
            return decided.trimmingCharacters(in: .whitespaces)
        case 1 where changed > 0:
            return decided + "\(why[0].prefix(1).uppercased() + why[0].dropFirst()), so \(changed == 1 ? "it was" : "they were") left waiting."
        case 1:
            return decided + "\(checked == 1 ? "1 was" : "\(checked.formatted()) were") left waiting, as \(checked == 1 ? "it" : "they") would change an account whose balance your ledger checks."
        default:
            return decided + "\(waiting.formatted()) were left waiting: \(why.joined(separator: ", and "))."
        }
    }

    /// What a decision of several did to `rows` of them, as a notice begins: "Accepted 3 as
    /// Groceries", "Booked 25 as Wages", "Moved 25 to Savings".
    static func done(_ decision: Decision, _ rows: Int) -> String {
        let count = rows.formatted()
        switch decision {
        case .moveGroup(_, .account(let account)): return "Moved \(count) to \(account.name)"
        case .moveGroup(_, let to): return "Booked \(count) as \(to.label)"
        case .acceptGroup: return "Accepted \(count) as \(destination(of: decision))"
        default: return "\(count) decided"
        }
    }

    /// The row a decision of one row is about, as a notice names it, with its space; nothing
    /// for a decision of many.
    private static func subject(of decision: Decision) -> String {
        decision.row.map { "\($0.title) " } ?? ""
    }

    private static func destination(of decision: Decision) -> String {
        switch decision {
        case .accept(let row): row.suggested?.label ?? ""
        case .acceptGroup(_, let rows, _): rows.first?.suggested?.label ?? ""
        case .book(_, let to), .moveGroup(_, let to), .moveRow(_, let to): to.label
        case .exclude: ""
        }
    }

    /// What this month's own totals leave out as nobody has said what it was yet, one sentence
    /// for money out and one for money in, as the person's own page says it.
    public static func unplaced(
        _ waiting: Overview.Waiting, month: String, currency: String, locale: Locale = .current
    ) -> [String] {
        func said(_ found: Overview.Unplaced?, _ total: String) -> String? {
            guard let found, found.rows > 0 else { return nil }
            let one = found.rows == 1
            let money = Figures.total(found.moved, currency: currency, locale: locale)
            return "\(month)'s \(total) leaves out \(transactions(found.rows)) of \(money) nobody has said what \(one ? "it was" : "they were") yet, which \(one ? "is" : "are") in no total until placed in Review."
        }
        return [said(waiting.unplacedSpending, "spending"), said(waiting.unplacedIncome, "income")].compactMap { $0 }
    }

    /// How much of this month's own spending waits in Review, as the person counts tax: "$1,120
    /// of November's spending in the accounts you alone own is not reviewed yet.", or with tax
    /// counted as spending, "$1,420 of November's spending and tax in the accounts you alone own
    /// is not reviewed yet". It says whose accounts, as a statement's figure of the same kind
    /// takes in the joint ones too. Each figure is the engine's own.
    public static func unreviewedSpending(
        _ waiting: Overview.Waiting, withTax: Bool, month: String, currency: String,
        locale: Locale = .current
    ) -> String? {
        let (amount, what) = withTax
            ? (waiting.spendingWithTax, "spending and tax") : (waiting.spending, "spending")
        guard let amount else { return nil }
        return "\(Figures.total(amount, currency: currency, locale: locale)) of \(month)'s \(what) in the accounts you alone own is not reviewed yet."
    }

    /// This month's own tax, which no spending figure counts, as the person's own page says it:
    /// "$910 of tax is not counted as spending, $300 of it not yet reviewed.", or of a month
    /// with more refunded than paid, "A tax refund of $300 is not counted as spending."
    /// Nothing when tax is counted as spending, as the figure above it then holds it.
    public static func tax(
        _ waiting: Overview.Waiting, withTax: Bool, currency: String, locale: Locale = .current
    ) -> String? {
        guard !withTax, let tax = waiting.tax else { return nil }
        let amount = Figures.total(Money(abs(tax.amount)), currency: currency, locale: locale)
        var text = tax.amount < 0
            ? "A tax refund of \(amount) is not counted as spending"
            : "\(amount) of tax is not counted as spending"
        if let waits = waiting.taxUnreviewed {
            let unchecked = Figures.total(Money(abs(waits.amount)), currency: currency, locale: locale)
            text += ", \(unchecked) of it not yet reviewed"
        }
        return text + "."
    }

    /// A count of transactions: "1 transaction", "1,144 transactions".
    public static func transactions(_ count: Int) -> String {
        count == 1 ? "1 transaction" : "\(count.formatted()) transactions"
    }

    /// What a group's question asks, as the "Where did it go?" page asks it.
    public static func question(_ question: WhereGroup.Question) -> String {
        switch question {
        case .paidFrom: "Paid from?"
        case .paidTo: "Which card did it pay?"
        case .loan: "What is it paying?"
        case .came: "Where did it come from?"
        case .went: "Where did it go?"
        }
    }

    /// The answer that names one of the viewer's own accounts hearth does not see.
    public static func mine(_ question: WhereGroup.Question) -> String {
        switch question {
        case .loan: "A loan of mine that hearth does not see"
        case .paidTo: "A card of mine that hearth does not see"
        case .paidFrom, .went, .came: "An account of mine that hearth does not see"
        }
    }

    /// The answer that names a category.
    public static func other(_ question: WhereGroup.Question) -> String {
        question == .loan ? "A bill" : "Someone else"
    }
}
