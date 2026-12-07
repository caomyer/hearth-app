import Foundation

/// What the row in front says of itself in plain words (`.lavish/hearth-whole.html`, `#review`):
/// what it waits as, the reason under its suggestion, and the bank's own words. Every sentence
/// is built from what the review answer tells, never a fact of its own.
extension ReviewWords {
    /// A row with nothing suggested for it, as the row in front, the queue and Transactions say.
    public static let noSuggestion = "No suggestion yet"

    /// What the row waits as, at the right of its head: its suggestion, "No suggestion yet",
    /// "Where did it go?", or for a difference, "To confirm".
    public static func waitsAs(_ row: ReviewRow, difference: Bool) -> String {
        if row.elsewhere { return "Where did it go?" }
        if difference { return "To confirm" }
        return row.suggested?.label ?? noSuggestion
    }

    /// The reason under the suggestion, as one sentence: how the row's merchant was booked
    /// before, where the books hold any of it ("Greenleaf Market was decided as Groceries 7
    /// times, split once."); else the engine's own reason ("Dining twice before."); nil for a
    /// row with nothing suggested and no earlier booking, whose head says so already. The
    /// engine's reason stays the line's help (`reasonHelp`).
    public static func reason(_ row: ReviewRow, before: ReviewDetail.Before?) -> String? {
        if let said = before?.said?.trimmingCharacters(in: .whitespaces), !said.isEmpty, !(before?.ways.isEmpty ?? true) {
            return "\(row.title) was \(lowercasedFirst(said))."
        }
        guard row.suggested != nil else { return nil }
        return sentence(row.reason)
    }

    /// The engine's own reason, as the reason line's help: "Low confidence".
    public static func reasonHelp(_ row: ReviewRow) -> String {
        row.suggested == nil ? noSuggestion : row.reason
    }

    /// The bank's own words for the row, where they say more than its title, as its head says
    /// them under it: "GREENLEAF MKT #0412 PORTLAND OR".
    public static func bankSent(_ row: ReviewRow, heading: String) -> String? {
        let words = row.narration.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty, words.caseInsensitiveCompare(heading) != .orderedSame else { return nil }
        return words
    }

    /// How an earlier row of the merchant was booked, as its line says it: the engine's words,
    /// one still waiting with nothing suggested said as every other is ("No suggestion yet").
    public static func booked(_ earlier: ReviewDetail.Before.Row) -> String {
        earlier.booked == "Nothing suggested" ? noSuggestion : earlier.booked
    }

    private static func sentence(_ words: String) -> String {
        let trimmed = words.trimmingCharacters(in: .whitespaces)
        return trimmed.hasSuffix(".") ? trimmed : trimmed + "."
    }

    private static func lowercasedFirst(_ words: String) -> String {
        guard let first = words.first else { return words }
        return first.lowercased() + words.dropFirst()
    }
}
