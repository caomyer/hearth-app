import Foundation

/// What the editor of a row says, in the voice of `ReviewWords`: why what may not change stays
/// as it is, its history, and what each save did.
public enum EntryWords {
    /// Why a row's date, amount and account stay as they are, in one line beside them.
    public static func fixed(_ entry: EditableEntry) -> String? {
        switch entry.fixed {
        case .bank?:
            "The date, amount and account are as the bank sent them, so they stay as they are."
        case .security?:
            "Hearth does not change entries that buy or sell holdings yet."
        case .count?:
            "What your count and the books disagree by follows them both, so its date and amount stay as they are."
        case nil:
            nil
        }
    }

    /// One change in a row's history, as a sentence about whoever made it: "Blake changed
    /// the note · Nov 29", "You accepted it · Nov 3", naming the joint account's other owner
    /// who made it, as they own it together.
    public static func change(_ change: EditableEntry.Change, calendar: Calendar = .current) -> String {
        let day = DateComponentsFormatterDay.day(change.at, calendar: calendar)
        let who = change.by == "you" ? "You" : change.by.isEmpty ? "Someone" : change.by
        let done = change.set == ["left"] && !change.leftFor.isEmpty
            ? "left it for \(joined(change.leftFor))" : did(change.set)
        let said = "\(who) \(done) · \(day)"
        // An undo, or the row brought back into the person's accounts, is an event, never itself
        // taken back; anything else not standing was taken back, or set aside.
        let events: Set<String> = ["taken back", "brought back", "moved away", "leave taken back"]
        if change.standing || !events.isDisjoint(with: change.set) { return said }
        return "\(said) · no longer stands"
    }

    /// What a change did, from what the engine says it set: "changed the category and the
    /// note", "split it".
    static func did(_ set: [String]) -> String {
        let acts = [
            "accepted": "accepted it", "excluded": "excluded it", "split": "split it",
            "left out": "left it out", "put back": "put it back", "taken back": "took back a change",
            "brought back": "brought it back", "moved away": "moved it away",
            "added": "added it", "counted": "counted it", "left": "left it",
            "leave taken back": "took back leaving it",
        ]
        var done = set.compactMap { acts[$0] }
        let fields = set.filter { acts[$0] == nil }.map { "the \($0)" }
        if !fields.isEmpty { done.append("changed \(joined(fields))") }
        return done.isEmpty ? "changed it" : joined(done)
    }

    /// "a", "a and b", "a, b and c".
    private static func joined(_ words: [String]) -> String {
        guard words.count > 1, let last = words.last else { return words.first ?? "" }
        return "\(words.dropLast().joined(separator: ", ")) and \(last)"
    }

    /// What Save did.
    public static func notice(after draft: EntryDraft, _ result: ActResult) -> Notice? {
        guard result.outcome == .amended else { return nil }
        let text: String
        if draft.splitting {
            text = "Saved, split across \(draft.parts.count) parts."
        } else if !draft.entry.reviewed, draft.category != nil {
            text = "Saved and reviewed."
        } else if let category = draft.category, draft.changes["category"] != nil {
            text = "Saved under \(category.label)."
        } else {
            text = "Saved."
        }
        let undoes = draft.splitting ? "Split" : draft.changes["category"] != nil ? "Category Change" : "Edit"
        return Notice(
            text: text, tone: .done, ruling: result.ruling, rows: result.rows, undoes: undoes,
            takenBack: "Taken back. It is as it was before that change.")
    }

    /// What Put Back did.
    public static func notice(putBack entry: EditableEntry, _ result: ActResult) -> Notice? {
        guard result.outcome == .putBack else { return nil }
        let text =
            switch entry.from {
            case .bank: "Put back as the bank sent it."
            case .ledger: "Put back as your ledger had it."
            case .card: "Put back as hearth booked it."
            case .hand: "Taken away. It was made by hand, so there is nothing to put it back to."
            case .count: "Put back to wait in Review."
            }
        return Notice(
            text: text, tone: .done, ruling: result.ruling, rows: result.rows, undoes: "Put Back",
            takenBack: "Taken back. It is as it was before it was put back.")
    }

    /// The row changed since it was shown, here or by its other owner.
    public static let changed =
        "That transaction changed since hearth showed it, so nothing was saved. Here it is as it is now."

    /// The engine said something this app does not know.
    public static let unknown = "Hearth could not say what became of that. Here it is as it is now."

    /// What a split still has to come to, said under its parts.
    public static func remainder(_ draft: EntryDraft, currency: String) -> String {
        let left = draft.remainder
        if left == 0 { return "The parts come to the whole transaction." }
        let amount = Figures.cents(Money(abs(left)), currency: currency)
        return left > 0 ? "\(amount) is left to place." : "The parts come to \(amount) more than the transaction."
    }

    /// Before an entry with a note goes onto an account others own.
    public static func newReaders(_ names: [String]) -> String? {
        guard !names.isEmpty else { return nil }
        let who = ListFormatter.localizedString(byJoining: names)
        return "\(who) will see this note, as they own an account it goes to."
    }
}

/// A moment as the day it fell on, as the history says it: "Nov 3".
enum DateComponentsFormatterDay {
    static func day(_ moment: Date, calendar: Calendar) -> String {
        let parts = calendar.dateComponents([.year, .month, .day], from: moment)
        let day = Day(year: parts.year ?? 2000, month: parts.month ?? 1, day: parts.day ?? 1)
        return Figures.day(day)
    }
}
