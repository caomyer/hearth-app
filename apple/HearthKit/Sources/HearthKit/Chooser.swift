import Foundation

/// Which line of Review's chooser under the decision is chosen, so Return never books what the
/// person did not mean: with nothing typed, the row's own suggestion, first and chosen, so
/// Return books what the card proposed; with no suggestion, no line until the person types or
/// moves with the arrows, and Return then does nothing. The most used categories are listed,
/// but never chosen for the person.
public enum Chooser {
    /// The order the lines are listed in, as indices of `paths` (each line's ledger name, or
    /// none for an account): as they come, but with nothing typed the suggestion first, where
    /// it is among them.
    public static func arranged(_ paths: [String], suggested: String?, typed: String) -> [Int] {
        let all = Array(paths.indices)
        guard typed.trimmingCharacters(in: .whitespaces).isEmpty, let suggested,
            let at = paths.firstIndex(of: suggested)
        else { return all }
        return [at] + all.filter { $0 != at }
    }

    /// Whether the first line, as `arranged` lists them, is the row's suggestion.
    public static func leadsWithSuggestion(_ paths: [String], suggested: String?, typed: String) -> Bool {
        guard typed.trimmingCharacters(in: .whitespaces).isEmpty, let suggested else { return false }
        return paths.contains(suggested)
    }

    /// The line chosen of `count`: the one the person moved to, if they did; else, with words
    /// typed, the best match, the first; with nothing typed, the suggestion where it leads the
    /// list, and otherwise none.
    public static func chosen(picked: Int?, count: Int, typed: String, suggestionFirst: Bool) -> Int? {
        if let picked, (0..<count).contains(picked) { return picked }
        guard count > 0 else { return nil }
        if !typed.trimmingCharacters(in: .whitespaces).isEmpty { return 0 }
        return suggestionFirst ? 0 : nil
    }

    /// The line an arrow key moves to from `from`, `by` one down or up, within `count` lines:
    /// from none, the first.
    public static func moved(from: Int?, by: Int, count: Int) -> Int? {
        guard count > 0 else { return nil }
        guard let from else { return 0 }
        return min(max(from + by, 0), count - 1)
    }
}
