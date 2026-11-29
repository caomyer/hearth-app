import Foundation

/// Where the window has been, as a browser keeps it: every place left behind, newest last, and
/// every place gone back from, which a new place clears. One history for the window, so
/// whatever moves it, the sidebar, a click through a figure or a key, goes back the same way.
public struct History<Location: Equatable & Sendable>: Sendable {
    /// The places Back goes to, the nearest last.
    public private(set) var back: [Location] = []
    /// The places Forward goes to, the nearest last.
    public private(set) var forward: [Location] = []
    /// How many places it keeps each way.
    public let most: Int

    public init(most: Int = 100) {
        self.most = most
    }

    public var canGoBack: Bool { !back.isEmpty }
    public var canGoForward: Bool { !forward.isEmpty }

    /// The window moved from `current` to somewhere new: Back now returns to `current`, and
    /// nothing is forward any more. Staying where it is records nothing.
    public mutating func visit(from current: Location, to next: Location) {
        guard current != next else { return }
        back.append(current)
        if back.count > most { back.removeFirst(back.count - most) }
        forward.removeAll()
    }

    /// Where Back goes from `current`, which Forward then returns to; nil when there is nowhere.
    public mutating func goBack(from current: Location) -> Location? {
        guard let previous = back.popLast() else { return nil }
        forward.append(current)
        return previous
    }

    /// Where Forward goes from `current`, which Back then returns to; nil when there is nowhere.
    public mutating func goForward(from current: Location) -> Location? {
        guard let next = forward.popLast() else { return nil }
        back.append(current)
        return next
    }
}
