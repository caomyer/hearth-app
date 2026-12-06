import Foundation

/// A key held down. Keys that decide wait their turn behind a decision under way, so a held key
/// would work through the queue, one row after another, faster than anyone reads them: a key
/// that decides acts only on a fresh press, never on the auto-repeat of one held. Keys that only
/// move or look (the arrows, J and K, the list) repeat as any key on the Mac does.
public enum HeldKey {
    public static func acts(decides: Bool, isARepeat: Bool) -> Bool {
        !(decides && isARepeat)
    }
}
