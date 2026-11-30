import Foundation
import Observation

/// What Review's keys and its Undo did, one line each, newest last: which path a key took,
/// where the keyboard was, what the sitting held and what the engine answered. Off unless a
/// debug build turns it on (`-recordKeys YES`), for a UI test that waited in vain to say why a
/// key had no effect rather than leave it to be guessed.
@MainActor
@Observable
public final class KeyRecord {
    public static let shared = KeyRecord()

    public init() {}

    /// Whether anything is recorded.
    public var on = false
    /// The latest lines, at most `kept` of them.
    public private(set) var lines: [String] = []
    private let kept = 40

    /// Notes `line`, when recording.
    public func note(_ line: @autoclosure () -> String) {
        guard on else { return }
        lines.append(line())
        if lines.count > kept { lines.removeFirst(lines.count - kept) }
    }

    /// Every line, oldest first, as a test reads it.
    public var said: String { lines.joined(separator: "\n") }
}
