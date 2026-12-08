import Foundation

/// Bringing a list's chosen row into view, as Back returns a person to the row they left from,
/// far down a long list, and keeping it there while the list is still being laid out.
///
/// A list returned to is laid out over several passes: its rows are given, then opened as they
/// were left, then measured, while what holds it (a headline, a foot) takes its own height. A
/// row brought into view at one pass can be pushed out of it by the next. So the reveal is not
/// done once: it stands, and every change of the list's layout asks again, until the person
/// moves (scrolls, or chooses another row) or the list is returned to again. Nothing here
/// waits for time to pass: each ask follows the change that makes it possible.
public struct Revealing: Equatable, Sendable {
    /// The last time the list was returned to, as its owner counts them.
    public private(set) var token = 0
    /// The row asked for, by its key, while the reveal stands.
    public private(set) var chosen: String?
    /// Where that row is among the rows the list shows, once it is known.
    public private(set) var row: Int?

    public init() {}

    /// Whether a reveal stands.
    public var stands: Bool { chosen != nil }

    /// The list was returned to (`token` new) on `chosen`, at `row` among its rows, or what it
    /// shows changed. A new token sets the reveal up; the same one keeps it on its row, as
    /// that row's place changes, and ends it once another row is chosen: the person moved.
    public mutating func ask(token: Int, chosen: String?, row: Int?) {
        if token > self.token {
            self.token = token
            self.chosen = chosen
            self.row = chosen == nil ? nil : row
        } else if token == self.token, let standing = self.chosen {
            if chosen == standing {
                self.row = row
            } else {
                end()
            }
        }
    }

    /// The person scrolled: where the list stands is theirs now.
    public mutating func end() {
        chosen = nil
        row = nil
    }

    /// Whether the row, laid out from `rowTop` to `rowBottom`, is to be brought to the middle
    /// of what shows, from `shownTop` to `shownBottom` (in the same coordinates, top down): only
    /// while the reveal stands and the row is not wholly in view, so a row already in view is
    /// never moved.
    public func centres(rowTop: Double, rowBottom: Double, shownTop: Double, shownBottom: Double) -> Bool {
        guard stands, row != nil else { return false }
        return rowTop < shownTop || rowBottom > shownBottom
    }
}
