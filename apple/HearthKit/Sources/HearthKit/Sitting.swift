import Foundation
import Observation

/// This sitting in Review: what the viewer decided since the app started, newest first, as the
/// engine keeps it (`review_sitting`), which Undo steps back through one decision at a time,
/// and History lists.
///
/// The engine says where a sitting begins, as tokens the app keeps for as long as it runs; a
/// sitting ends when the app quits. Skipping a row for later is the app's alone, so the skips of
/// this sitting are kept here, and Undo takes the newest of them back first.
@MainActor
@Observable
public final class Sitting {
    /// What an Undo took back, for the screen to bring back in front.
    public enum Taken: Equatable, Sendable {
        /// A row skipped for later, by its id.
        case skipped(String, title: String)
        /// A decision or a leave, and the row it was about when the app made it.
        case row(String?)
    }

    /// One step this app took, newest last, to know which row an Undo is about.
    enum Mark: Equatable, Sendable {
        case skipped(String, title: String)
        case ruled(String, row: String?)
        case left(String, row: String)
    }

    /// Where this sitting began, as the engine told it.
    public private(set) var starts: ReviewSitting.Starts?
    /// What this sitting decided, newest first, as the engine said last.
    public private(set) var steps: [ReviewSitting.Step] = []
    private var marks: [Mark] = []
    /// The ask of where the sitting begins, while it is with the engine.
    private var beginning: Task<Bool, Never>?

    private let engine: any Acting
    private let decisions: Decisions
    private let signedOut: @MainActor () -> Void

    init(engine: any Acting, decisions: Decisions, signedOut: @escaping @MainActor () -> Void) {
        self.engine = engine
        self.decisions = decisions
        self.signedOut = signedOut
    }

    /// How many transactions this sitting decided that still stand.
    public var decided: Int {
        steps.filter { $0.ruling != nil && $0.undoable }.reduce(0) { $0 + $1.rows }
    }

    /// Whether Undo has anything of this sitting's to take back.
    public var canUndo: Bool { !marks.isEmpty || steps.contains(where: \.undoable) }

    /// Asks where a sitting beginning now begins, once it is answered: the first time Review
    /// is open, and again before a decision for as long as the engine has not answered, as it
    /// does not while it works out the books. A sitting begun after a decision would leave that
    /// decision out, and Undo with nothing to take back.
    ///
    /// One ask at a time: a caller while one is with the engine waits for its answer, so a
    /// decision made as the sitting begins waits for it. Whether the sitting has begun.
    @discardableResult
    func begin() async -> Bool {
        if starts != nil { return true }
        if let beginning { return await beginning.value }
        let asking = Task { @MainActor () -> Bool in
            guard let found = await self.ask(nil) else {
                KeyRecord.shared.note("sitting: not begun, the engine had no answer yet")
                return false
            }
            self.starts = found.starts
            KeyRecord.shared.note("sitting: begun")
            return true
        }
        beginning = asking
        let begun = await asking.value
        beginning = nil
        return begun
    }

    /// Asks again what this sitting decided.
    public func refresh() async {
        if starts == nil { await begin() }
        guard let starts, let found = await ask(starts) else {
            KeyRecord.shared.note("sitting: refresh had no answer (begun: \(starts != nil))")
            return
        }
        steps = found.steps
    }

    func note(_ mark: Mark) {
        marks.append(mark)
    }

    /// Takes back this sitting's newest step Undo still takes back: the newest skip, if it is
    /// newer than any decision this app made, else the engine's newest undoable decision or
    /// leave. Says so when there is none.
    func undo() async -> Taken? {
        KeyRecord.shared.note("sitting: undo, \(marks.count) marks, last \(marks.last.map { "\($0)" } ?? "none")")
        if case .skipped(let id, let title) = marks.last {
            marks.removeLast()
            decisions.say(Notice(text: ReviewWords.unskipped(title), tone: .done))
            return .skipped(id, title: title)
        }
        await refresh()
        KeyRecord.shared.note(
            "sitting: \(steps.count) steps, \(steps.filter(\.undoable).count) undoable, newest \(steps.first.map { "\($0.said), undoable \($0.undoable)" } ?? "none")")
        guard let step = steps.first(where: \.undoable) else {
            decisions.say(Notice(text: ReviewWords.nothingToTakeBack, tone: .problem))
            return nil
        }
        let row = row(of: step)
        let result: ActResult?
        if let ruling = step.ruling {
            result = await decisions.undo(ruling: ruling, rows: step.rows)
        } else if let leave = step.leave {
            result = await decisions.undoLeave(leave)
        } else {
            return nil
        }
        await refresh()
        KeyRecord.shared.note("sitting: the engine answered \(result.map { "\($0.outcome)" } ?? "nothing")")
        guard result?.outcome == .undone else { return nil }
        return .row(row)
    }

    /// The row this app made `step` about, forgetting it, or nil for one made elsewhere.
    private func row(of step: ReviewSitting.Step) -> String? {
        guard
            let index = marks.lastIndex(where: { mark in
                switch mark {
                case .ruled(let token, _): token == step.ruling
                case .left(let token, _): token == step.leave
                case .skipped: false
                }
            })
        else { return nil }
        let mark = marks.remove(at: index)
        switch mark {
        case .ruled(_, let row): return row
        case .left(_, let row): return row
        case .skipped: return nil
        }
    }

    private func ask(_ starts: ReviewSitting.Starts?) async -> ReviewSitting? {
        do {
            switch try await engine.ask("review_sitting", with: starts?.given ?? [:], as: ReviewSitting.self) {
            case .ready(let found): return found
            case .signedOut:
                signedOut()
                return nil
            case .loading, .failed, .missing: return nil
            }
        } catch {
            return nil
        }
    }
}
