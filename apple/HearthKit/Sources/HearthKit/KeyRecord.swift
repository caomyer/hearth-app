import Foundation
import Observation

/// What Review's keys and its Undo did, and how the journals asked again, one line each,
/// newest last: which path a key took, where the keyboard was, what the sitting held, what the
/// engine answered, and each journal's reloads and what they showed. Off unless a debug build
/// turns it on (`-recordKeys YES`), for a UI test that waited in vain to say why a key had no
/// effect, or a row did not go, rather than leave it to be guessed.
@MainActor
@Observable
public final class KeyRecord {
    public static let shared = KeyRecord()

    public init() {}

    /// Whether anything is recorded.
    public var on = false
    /// The latest lines, at most `kept` of them.
    public private(set) var lines: [String] = []
    private let kept = 120

    /// Notes `line`, when recording.
    public func note(_ line: @autoclosure () -> String) {
        guard on else { return }
        lines.append(line())
        if lines.count > kept { lines.removeFirst(lines.count - kept) }
    }

    /// Every line, oldest first, as a test reads it.
    public var said: String { lines.joined(separator: "\n") }
}
