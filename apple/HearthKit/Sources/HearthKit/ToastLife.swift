import Foundation

/// How long the notice of what was just done stays over Review's row: over the row the
/// decision brought in front, and gone once the person moves to another row by any way there
/// is (a key, the queue beside the row, a skip), so it never sits over a later row saying what
/// was done to an earlier one. Only the notice goes: Undo still takes the decision back from
/// its key, Command-Z and the Review menu, which step back through the sitting.
public struct ToastLife: Sendable, Equatable {
    /// Whether the notice has gone from over the row.
    public private(set) var gone = false
    /// The row it is said over, once the decision or Undo that said it has put a row in front.
    private var anchor: ReviewItem?
    private var anchored = false

    public init() {}

    /// A notice is said, with `selection` in front; `busy` while the decision or Undo that
    /// said it may still put another row in front, which is then the one it is said over.
    public mutating func said(at selection: ReviewItem?, busy: Bool) {
        gone = false
        anchor = selection
        anchored = !busy
    }

    /// The decision or Undo is done, with `selection` in front: the row the notice is over.
    public mutating func settled(at selection: ReviewItem?) {
        guard !anchored else { return }
        anchor = selection
        anchored = true
    }

    /// Another row came in front: the person moved on, unless a decision or Undo put it there.
    public mutating func moved(to selection: ReviewItem?, busy: Bool) {
        guard anchored, !busy, selection != anchor else { return }
        gone = true
    }
}
