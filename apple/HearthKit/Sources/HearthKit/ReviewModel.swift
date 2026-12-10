import Foundation
import Observation

/// What the queue is narrowed to and what it puts first, as `hearth.review.queue` offers it.
public struct ReviewQuery: Sendable, Equatable {
    public var order: ReviewOrder = .size
    public var account: ReviewQueue.Choice?
    public var category: ReviewQueue.Choice?
    public var group: String?
    public var text = ""
    /// A row whose merchant alone the queue shows (M), by its id.
    public var merchantOf: String?

    public init() {}

    /// Whether anything narrows the queue.
    public var narrows: Bool {
        account != nil || category != nil || group != nil || !words.isEmpty || merchantOf != nil
    }

    var words: String { text.split(whereSeparator: \.isWhitespace).joined(separator: " ") }

    /// What the engine is asked with: the rows "Where did it go?" asks always among the rest,
    /// in queue order, and only what differs from the whole queue, largest group first.
    public var given: Given {
        var given: Given = ["elsewhere": .flag(true)]
        if order != .size { given["order"] = .text(order.rawValue) }
        if let account { given["account"] = .text(account.value) }
        if let category { given["category"] = .text(category.value) }
        if let group { given["group"] = .text(group) }
        if !words.isEmpty { given["text"] = .text(String(words.prefix(200))) }
        if let merchantOf { given["merchant_of"] = .text(merchantOf) }
        return given
    }
}

/// Something in the queue a person can be on: a group, or one row. Review puts one row in
/// front; a group is what a row may offer to settle with it.
public enum ReviewItem: Sendable, Hashable {
    case group(String)
    case row(String)
}

/// The Review screen: the viewer's queue, the row in front, and their decisions on it.
///
/// It decides nothing. The queue, its order, its groups and its counts are the engine's, from
/// the member's own review desk; every decision goes to the engine through `Decisions`, which
/// says what came of it. What is kept here is where the person is: the row in front, the rows
/// they skipped for later this sitting, and, after a decision, the next row in the queue as it
/// was.
@MainActor
@Observable
public final class ReviewModel {
    public enum State: Equatable, Sendable {
        case starting
        /// The books are being computed, and nothing is on screen yet.
        case loading
        case ready
        case failed(String)
        case missing
        case signedOut
        case stopped
    }

    public private(set) var state: State = .starting
    public private(set) var queue: ReviewQueue?
    public private(set) var query: ReviewQuery
    /// The row in front, by its id.
    public var selection: ReviewItem? {
        didSet {
            if case .row(let id) = selection, id != oldValue.flatMap(Self.id(of:)) {
                refusal = nil
                if changedUnder?.id != id { changedUnder = nil }
            }
        }
    }
    /// Rows skipped for later this sitting, in the order skipped: they wait at the end.
    public private(set) var skipped: [String] = []
    /// Whether the rows the viewer left for their joint owners are in the flow: they are out
    /// of it, waiting for the others, until the person asks to see them.
    public private(set) var showsLeft = false
    /// What the desk said, in place, of the last decision on the row in front, when it saved
    /// nothing: the row stays in front, unchanged.
    public private(set) var refusal: String?
    /// A row a joint owner decided since it was shown, kept in front as it is now until the
    /// person moves on (`changed`).
    public private(set) var changedUnder: ReviewRow?
    /// Where the row in front is to go: its suggestion, until they choose another, which holds
    /// only while they stay on that row. Transactions' detail chooses through it too.
    public var chosen: Destination? {
        get {
            if let picked, picked.item == selection { return picked.destination }
            return selectedRow?.suggested.map(Destination.category)
        }
        set {
            picked = selection.map { ($0, newValue) }
        }
    }
    private var picked: (item: ReviewItem, destination: Destination?)?
    /// Counts the times the queue was answered after a decision, so a detail on screen asks
    /// again for the row it shows.
    public private(set) var revision = 0
    public let decisions: Decisions
    /// How many decisions and Undos are under way here, the row they bring in front included:
    /// a row put in front while any is, is theirs, never the person moving on.
    public private(set) var placing = 0
    /// Whether a decision or an Undo is under way, here or anywhere the decisions are made.
    public var isPlacing: Bool { placing > 0 || decisions.isDeciding }
    /// This sitting: what the viewer decided in Review since the app started, which Undo steps
    /// back through.
    public let sitting: Sitting

    /// Whose money the queue holds: the rows of the chosen part's accounts alone.
    public let whose: Whose?

    private let engine: any Asking
    private let pause: @Sendable (Duration) async throws -> Void
    private let signedOut: @MainActor () -> Void
    private let remember: @MainActor (ReviewOrder) -> Void
    /// Bumped by every change of what is asked, so an answer to an earlier ask is let go.
    @ObservationIgnored private var generation = 0

    public static let whileLoading: Duration = .milliseconds(300)
    public static let whileReady: Duration = .seconds(15)

    /// `order` is the order the person chose last, which `remember` keeps when they choose
    /// another.
    public init(
        engine: any Acting,
        decisions: Decisions,
        order: ReviewOrder = .size,
        remember: @escaping @MainActor (ReviewOrder) -> Void = { _ in },
        whose: Whose? = nil,
        pause: @escaping @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) },
        signedOut: @escaping @MainActor () -> Void = {}
    ) {
        self.engine = engine
        self.decisions = decisions
        self.pause = pause
        self.signedOut = signedOut
        self.remember = remember
        self.whose = whose
        var query = ReviewQuery()
        query.order = order
        self.query = query
        sitting = Sitting(engine: engine, decisions: decisions, signedOut: signedOut)
        // Every decision, wherever it is made, is made in this sitting, so Undo takes it back.
        decisions.beforeDeciding = { [sitting] in await sitting.begin() }
        // After every decision, wherever it was made, the queue as the desk has it now.
        decisions.whenDecided { [weak self] in await self?.reload() }
    }

    private static func id(of item: ReviewItem) -> String? {
        if case .row(let id) = item { return id }
        return nil
    }

    // What is on screen

    /// Every row of the flow, in the queue's order, the rows skipped for later at the end.
    public var flow: [ReviewRow] {
        guard let queue else { return [] }
        return ahead + skipped.compactMap(queue.row)
    }

    /// The rows not skipped, in the queue's order; not those the viewer left for their joint
    /// owners, unless they asked to see them.
    public var ahead: [ReviewRow] {
        let later = Set(skipped)
        return (queue?.rows ?? []).filter { !later.contains($0.id) && (showsLeft || !Self.leftByViewer($0)) }
    }

    /// The rows the viewer left for their joint owners, which wait for them.
    public var leftForOthers: [ReviewRow] {
        (queue?.rows ?? []).filter(Self.leftByViewer)
    }

    private static func leftByViewer(_ row: ReviewRow) -> Bool { row.left?.by == "you" }

    /// The rows the viewer left for others, back in the flow, the first of them in front.
    public func showLeft() {
        showsLeft = true
        selection = leftForOthers.first.map { .row($0.id) } ?? selection
    }

    /// The rows skipped for later that still wait.
    public var later: [ReviewRow] { skipped.compactMap { queue?.row($0) } }

    /// Every row of the flow, as items: what the list and the keys move through.
    public var items: [ReviewItem] { flow.map { .row($0.id) } }

    /// The row in front: the one chosen, or the one a joint owner decided under the person.
    public var selectedRow: ReviewRow? {
        guard case .row(let id) = selection else { return nil }
        if let changedUnder, changedUnder.id == id { return changedUnder }
        return queue?.row(id)
    }

    /// The group whose accept the row in front offers.
    public var selectedGroup: ReviewGroup? {
        guard let row = selectedRow else { return nil }
        return queue?.group(of: row)
    }

    /// The rows a group shows, which its accept is bound to.
    public func rows(of group: ReviewGroup) -> [ReviewRow] {
        group.rows.compactMap { queue?.row($0) }
    }

    /// What the row in front offers to settle with it: its group, when that is one decision
    /// of more than one row, or for a row "Where did it go?" asks, more than one row of its
    /// group. Never a group of guesses.
    public var offer: ReviewGroup? {
        guard let row = selectedRow, changedUnder == nil, let group = selectedGroup else { return nil }
        guard group.rows.count > 1, group.rows.contains(row.id) else { return nil }
        if row.elsewhere { return group.where != nil ? group : nil }
        return group.oneDecision ? group : nil
    }

    /// How many rows of the whole queue are decided, of how many decided and waiting, as the
    /// desk counts them.
    public var progress: ReviewQueue.Progress? { queue?.progress }

    // Asking

    /// Narrows the queue, or orders it, and asks for it again. An order chosen is remembered.
    public func apply(_ query: ReviewQuery) async {
        guard query != self.query || state != .ready else { return }
        if query.order != self.query.order { remember(query.order) }
        self.query = query
        await reload()
    }

    /// Only the row in front's merchant, or, when the queue already is, all of it again (M).
    public func scopeToMerchant() async {
        var query = query
        if query.merchantOf != nil {
            query.merchantOf = nil
        } else if let row = selectedRow, row.may?.scope ?? false {
            query.merchantOf = row.id
        } else {
            return
        }
        await apply(query)
    }

    /// Asks for the queue under what it is narrowed to, keeping the person's place.
    @discardableResult
    public func reload() async -> Duration? {
        generation += 1
        let mine = generation
        let before = flow.map(\.id)
        do {
            let (answer, under) =
                if let whose {
                    try await whose.ask(engine, "review", with: query.given, as: ReviewQueue.self)
                } else {
                    (try await engine.ask("review", with: query.given, as: ReviewQueue.self), nil)
                }
            guard mine == generation else { return Self.whileReady }
            // Worked out before another choice of whose money: asked under it at once.
            guard under == whose?.chosen else { return await reload() }
            switch answer {
            case .ready(let found):
                queue = found
                state = .ready
                settle(previous: before)
                return found.recomputing ? Self.whileLoading : Self.whileReady
            case .loading:
                if state != .ready { state = .loading }
                return Self.whileLoading
            case .failed(let summary):
                state = .failed(summary)
                return Self.whileReady
            case .missing:
                if query.merchantOf != nil {
                    // The row the queue was narrowed by is decided: the whole queue again.
                    query.merchantOf = nil
                    return await reload()
                }
                queue = nil
                state = .missing
                return nil
            case .signedOut:
                queue = nil
                state = .signedOut
                signedOut()
                return nil
            }
        } catch {
            guard mine == generation else { return nil }
            state = .stopped
            return nil
        }
    }

    /// Keeps the queue current until the task is cancelled or the engine stops.
    public func watch() async {
        await sitting.begin()
        while !Task.isCancelled, let wait = await reload() {
            // The engine says nothing of a sitting while it works out the books, as it does
            // just after Hearth opens: asked again as soon as the queue is in, so the sitting
            // begins before anything the person decides, never after.
            await sitting.begin()
            do {
                try await pause(wait)
            } catch {
                return
            }
        }
    }

    // Moving through it

    /// The next row, or with a negative step the one before, deciding nothing; the first when
    /// nothing is in front. It stops at either end.
    public func move(_ step: Int) {
        let shown = items
        guard !shown.isEmpty else { return }
        guard let selection, let index = shown.firstIndex(of: selection) else {
            if changedUnder != nil, step > 0 {
                // Past a row decided under the person: the one the queue holds next.
                self.selection = shown.first
                return
            }
            self.selection = step < 0 ? shown.last : shown.first
            return
        }
        self.selection = shown[min(max(index + step, 0), shown.count - 1)]
    }

    /// Leaves the row in front waiting, for later, and moves on: it waits at the end. Undo
    /// brings it back where it was.
    public func skip() {
        guard let row = selectedRow, changedUnder == nil, !skipped.contains(row.id) else {
            move(1)
            return
        }
        let order = flow.map(\.id)
        let next = order.drop(while: { $0 != row.id }).dropFirst().first { !skipped.contains($0) }
        skipped.append(row.id)
        sitting.note(.skipped(row.id, title: row.title))
        selection = (next ?? ahead.first?.id).map(ReviewItem.row)
    }

    /// The rows skipped for later, back in the queue's order, the first of them in front.
    public func reviewSkipped() {
        let first = skipped.first
        skipped = []
        selection = first.map(ReviewItem.row) ?? items.first
    }

    // Deciding

    /// What Return does on the row in front: accept it as suggested, or as chosen; confirm a
    /// difference; for a row decided under the person, go on. A row with nothing suggested is
    /// never accepted: the screen opens the search instead (`needsChoosing`).
    public func acceptSelected() async {
        // The row in front once the decision under way is in, never the one it just decided.
        await decisions.settled()
        if changedUnder != nil {
            changedUnder = nil
            move(1)
            return
        }
        guard let row = selectedRow else { return }
        if row.isReconciling {
            // A difference with a bank is only ever confirmed as it is.
            await accept(row)
        } else if let chosen {
            await book(row, to: chosen)
        }
    }

    /// Whether Return on the row in front would open the search rather than decide anything:
    /// nothing is suggested for it and nothing chosen.
    public var needsChoosing: Bool {
        guard let row = selectedRow, changedUnder == nil else { return false }
        return !row.isReconciling && !row.elsewhere && chosen == nil
    }

    /// Whether the row in front may be excluded: a row its bank does not count, and never a
    /// difference with a bank.
    public var canExcludeSelected: Bool {
        guard let row = selectedRow, changedUnder == nil else { return false }
        return row.excludable && !row.isReconciling
    }

    /// Whether the row in front may be given another category: any row but a difference with
    /// a bank, which is only confirmed.
    public var canChooseForSelected: Bool {
        guard let row = selectedRow, changedUnder == nil else { return false }
        return !row.isReconciling
    }

    public func accept(_ row: ReviewRow) async {
        guard row.suggested != nil else { return }
        await decide(.accept(row), on: row)
    }

    /// Accepts the rows the group shows, when it is one decision; no other group is offered it.
    /// It is decided on the desk of the choice of whose money the queue was shown under, the
    /// one its answer says, as a group may be one decision on one part's rows alone.
    public func accept(_ group: ReviewGroup) async {
        guard case .accept = GroupAct.of(group, answer: nil) else {
            // Nothing to accept it as: never sent, and never silent either.
            refusal = ReviewWords.unanswered
            return
        }
        await decide(.acceptGroup(name: group.name, rows: rows(of: group), whose: queue?.whose?.chosen), on: nil)
    }

    /// Answers every row a group of "Where did it go?" shows with one place.
    public func answer(_ group: ReviewGroup, to destination: Destination) async {
        guard let asks = group.where else { return }
        let rows = rows(of: group)
        await decide(.moveGroup(asks.whereGroup(rows: rows), to: destination), on: nil)
    }

    /// Settles every row `group` shows as `act` says: accepts them as their one suggestion, or
    /// answers them all with the place the person gave once. One decision, which one Undo takes
    /// back.
    public func settle(_ group: ReviewGroup, as act: GroupAct) async {
        switch act {
        case .accept: await accept(group)
        case .answer(let destination): await answer(group, to: destination)
        }
    }

    /// Settles one row against a place: accepts it where that is its suggestion; for a row
    /// "Where did it go?" asks, says where its money went.
    public func book(_ row: ReviewRow, to destination: Destination) async {
        guard !row.isReconciling else { return await accept(row) }
        if row.elsewhere {
            await decide(.moveRow(row, to: destination), on: row)
            return
        }
        await decide(.settling(row, to: destination), on: row)
    }

    public func exclude(_ row: ReviewRow) async {
        guard row.excludable, !row.isReconciling else { return }
        await decide(.exclude(row), on: row)
    }

    /// Says why a choice saved nothing, in place on the row in front, as the desk would.
    public func say(refusal said: String) {
        refusal = said
    }

    /// Leaves a joint row for its other owners, with a note of the leave's own: it decides
    /// nothing, and it waits for them all.
    public func leave(_ row: ReviewRow, note: String? = nil, for names: [String] = []) async {
        guard row.may?.leave ?? false else { return }
        let result = await decisions.leave(row, note: note, for: names)
        if result?.outcome == .notShared {
            refusal = ReviewWords.notShared
        } else if let leave = result?.leave {
            sitting.note(.left(leave, row: row.id))
            await sitting.refresh()
        }
    }

    /// Takes back this sitting's newest decision Undo still takes back, wherever it was made:
    /// a skip, a leave or a ruling. The row it was about comes back in front.
    public func undo() async {
        // After the decision under way, so the step it takes back is the newest there is.
        await decisions.settled()
        placing += 1
        defer { placing -= 1 }
        KeyRecord.shared.note("review: undo asked, \(queue?.remaining.rows ?? -1) waiting")
        guard let taken = await sitting.undo() else { return }
        KeyRecord.shared.note("review: took back \(taken)")
        switch taken {
        case .skipped(let id, _):
            skipped.removeAll { $0 == id }
            selection = .row(id)
        case .row(let id):
            await reload()
            if let id, queue?.row(id) != nil { selection = .row(id) }
        }
    }

    private func decide(_ decision: Decision, on row: ReviewRow?) async {
        placing += 1
        defer { placing -= 1 }
        // A group's decision is about the row it was made from: Undo brings that row back.
        let from = row?.id ?? selection.flatMap(Self.id(of:))
        let result = await decisions.make(decision)
        guard let result else { return }
        if let ruling = result.ruling { sitting.note(.ruled(ruling, row: from)) }
        await sitting.refresh()
        guard let row else { return }
        switch result.outcome {
        case .changed where decision.count == 1:
            // Decided by a joint owner since it was shown, or changed by its bank: shown as it
            // is now, nothing of the person's kept, until they go on.
            changedUnder = row
            selection = .row(row.id)
        case _ where result.refused != nil || decisions.notice?.tone == .problem:
            if result.rows == 0, queue?.row(row.id) != nil {
                refusal = decisions.notice?.text
                selection = .row(row.id)
            }
        default:
            break
        }
    }

    /// After the queue changed: the same row when it is still there; else the next one after
    /// it in the flow as it was, or the one before when it was the last; else the first.
    private func settle(previous: [String]) {
        revision += 1
        let present = Set(queue?.rows.map(\.id) ?? [])
        skipped.removeAll { !present.contains($0) }
        let shown = flow.map(\.id)
        guard let current = selection.flatMap(Self.id(of:)) else {
            selection = ahead.first.map { .row($0.id) }
            return
        }
        if shown.contains(current) || changedUnder?.id == current { return }
        if let index = previous.firstIndex(of: current) {
            let after = previous[(index + 1)...].first { present.contains($0) && !skipped.contains($0) }
            if let next = after {
                selection = .row(next)
                return
            }
            if let before = previous[..<index].last(where: { present.contains($0) && !skipped.contains($0) }) {
                selection = .row(before)
                return
            }
        }
        selection = ahead.first.map { .row($0.id) }
    }
}

extension WhereAsk {
    /// The group "Where did it go?" answers, of the rows shown, as `move_group` is told it.
    func whereGroup(rows: [ReviewRow]) -> WhereGroup {
        WhereGroup(
            key: key, title: title, question: question, total: total, moved: moved, since: since,
            mask: mask, describedOnce: describedOnce, learned: learned, accounts: accounts,
            categories: categories, chosen: chosen, byAccount: byAccount, rows: rows)
    }
}
