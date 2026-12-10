import AppKit
import HearthKit
import SwiftUI

/// Everything a key does in Review, by name: the Review menu's commands, and the keys of the
/// approved design's keyboard map.
enum ReviewCommand: Equatable {
    /// Whether it reads the queue, the row in front or the sitting: such a key, pressed while a
    /// decision is with the engine or being followed up, waits for it (`ReviewActions.run`).
    var readsTheQueue: Bool {
        switch self {
        case .escape, .help, .list, .rail, .history, .entry, .find: false
        default: true
        }
    }

    /// Whether it decides, or takes a decision back: such a key acts only on a fresh press,
    /// never as a held key repeats (`HeldKey`).
    var decides: Bool {
        switch self {
        case .accept, .answer, .group, .exclude, .leave, .undo: true
        default: false
        }
    }

    /// Return: accept as suggested, or do what the row's Return says.
    case accept
    /// C: type a category.
    case category
    /// 1, 2, 3: one of the row's own answers.
    case answer(Int)
    /// A: the group, after seeing its rows.
    case group
    /// Shift-S.
    case split
    /// T: between my own accounts.
    case between
    /// X: not a transaction, where its bank allows it.
    case exclude
    /// N: a note; saving it accepts as shown.
    case note
    /// E: payee and description.
    case edit
    case next
    case previous
    /// S: skip for later.
    case skip
    /// F: leave for the other owner.
    case leave
    /// U, Command-Z.
    case undo
    /// H: what this sitting decided.
    case history
    /// M: only this merchant, and back.
    case merchant
    /// O: the queue's order.
    case order(ReviewOrder)
    /// Command-F.
    case find
    /// L: the row or the list.
    case list
    /// Backslash: the queue beside the row.
    case rail
    /// B: the entry as the books hold it.
    case entry
    /// ?: every key.
    case help
    /// Escape: close what is open, never undo.
    case escape
}

/// The Review menu's commands, offered while the row or the queue has the keyboard: what each
/// would do now, and whether it may.
struct ReviewCommands {
    let run: (ReviewCommand) -> Void
    /// Something is open over the row: the keys that decide wait until it closes.
    let closing: Bool
    let hasRow: Bool
    let canChoose: Bool
    let canExclude: Bool
    let canSplit: Bool
    let canLeave: Bool
    let canGroup: Bool
    let canScope: Bool
    let answers: Int
    let acceptTitle: String
    /// The Review menu's A: a group is accepted, or a group "Where did it go?" asks answered.
    let groupTitle: String
    let order: ReviewOrder
    let listing: Bool
    let railShown: Bool
    /// Edit > Undo's title: the decision it takes back, as its notice names it, else this
    /// sitting's last decision.
    let undoTitle: String

    @MainActor
    init(
        review: ReviewModel, ui: ReviewUI, row: ReviewRow?, closing: Bool,
        run: @escaping (ReviewCommand) -> Void
    ) {
        self.run = run
        self.closing = closing
        let live = row != nil && review.changedUnder == nil
        hasRow = row != nil
        canChoose = live && review.canChooseForSelected && !(row?.elsewhere ?? false)
        canExclude = live && review.canExcludeSelected
        canSplit = live && !(row?.isReconciling ?? true) && !(row?.elsewhere ?? false) && !ReviewKind.isCount(row)
        canLeave = live && (row?.may?.leave ?? false)
        canGroup = live && review.offer != nil
        canScope = (row?.may?.scope ?? false) || review.query.merchantOf != nil
        answers = row.map { ReviewAnswers.count(for: $0, review: review, ui: ui) } ?? 0
        acceptTitle = row.map { ReviewSays.returnSays(for: $0, review: review) } ?? "Accept"
        groupTitle = row?.elsewhere ?? false ? "Answer the Group\u{2026}" : "Accept the Group\u{2026}"
        order = review.query.order
        listing = ui.listing
        railShown = ui.railShown
        let notice = review.decisions.notice
        undoTitle = notice?.undoes != nil ? notice?.undoTitle ?? "Undo" : "Undo Review Decision"
    }
}

extension FocusedValues {
    @Entry var reviewCommands: ReviewCommands?
}

/// What the kinds of row in Review are, beyond what the engine names: a count's difference is
/// a transaction of the books' own, in the group the engine puts every one in.
enum ReviewKind {
    /// The group in Review every difference between a count and the books waits in
    /// (`hearth.review.hand.COUNTED`).
    static let counted = "Where your count and the books disagree"

    static func isCount(_ row: ReviewRow?) -> Bool { row?.group == counted }

    /// Whether the row is a difference, of a count or with a bank: decided alone, confirmed.
    static func isDifference(_ row: ReviewRow) -> Bool { row.isReconciling || isCount(row) }
}

/// The row's own answers, 1, 2 and 3: the ways its merchant was booked before, for a row with
/// nothing suggested; for a row "Where did it go?" asks, where it went.
enum ReviewAnswers {
    @MainActor
    static func count(for row: ReviewRow, review: ReviewModel, ui: ReviewUI) -> Int {
        if row.elsewhere { return elsewhere(row, review: review).count }
        guard row.suggested == nil, let before = ui.fronts[row.id]?.detail.content?.before else { return 0 }
        return min(before.ways.count, 3)
    }

    /// One answer to "Where did it go?".
    enum Elsewhere: Equatable {
        /// Where rows like it went before, or the account the engine chose to begin with.
        case account(AccountRef, like: Int?)
        /// Another account of the viewer's own.
        case another
        /// Someone else: it was spending, under a category.
        case someoneElse
    }

    /// The answers a row "Where did it go?" asks offers, in order: where rows like it went
    /// before, when the engine says; another account of the viewer's own; and, unless it is a
    /// card's payment, someone else.
    @MainActor
    static func elsewhere(_ row: ReviewRow, review: ReviewModel) -> [Elsewhere] {
        let asks = review.queue?.group(of: row)?.where
        var found: [Elsewhere] = []
        if let learned = asks?.learned {
            found.append(.account(learned.account, like: learned.like))
        } else if let asks, asks.byAccount, let chosen = asks.accounts.first(where: { $0.id == asks.chosen }) {
            found.append(.account(chosen, like: nil))
        }
        found.append(.another)
        if let question = asks?.question, question == .paidTo || question == .paidFrom {
            return found
        }
        found.append(.someoneElse)
        return found
    }
}

/// What each command does, on the row in front, through the desk.
@MainActor
struct ReviewActions {
    let desk: Desk
    let ui: ReviewUI

    private var review: ReviewModel { desk.review }

    func run(_ command: ReviewCommand, isARepeat: Bool? = nil) {
        // A held key never works through the queue: one that decides acts on a fresh press only.
        let repeating = isARepeat ?? (NSApp.currentEvent.map { $0.type == .keyDown && $0.isARepeat } ?? false)
        guard HeldKey.acts(decides: command.decides, isARepeat: repeating) else {
            KeyRecord.shared.note("review keys: \(command) held, so not again")
            return
        }
        // A key that reads the queue waits for the decision under way and what follows it, then
        // acts on the row then in front: never on a queue about to change, and never dropped.
        if command.readsTheQueue, desk.decisions.isDeciding {
            KeyRecord.shared.note("review keys: \(command) waits for the decision under way")
            Task {
                await desk.decisions.settled()
                run(command, isARepeat: false)
            }
            return
        }
        let row = review.selectedRow
        switch command {
        case .escape:
            if ui.open != nil {
                ui.close()
            } else if ui.history {
                ui.history = false
            } else if ui.entryShown {
                ui.entryShown = false
            }
        case .help:
            ui.open = ui.open == .help ? nil : .help
        case .list:
            ui.listing.toggle()
        case .rail:
            ui.toggleRail()
        case .history:
            ui.history.toggle()
            if ui.history { Task { await review.sitting.refresh() } }
        case .entry:
            ui.entryShown.toggle()
        case .find:
            ui.close()
            if !ui.listing { ui.railChosen = true }
            ui.findAsked += 1
        case .order(let order):
            var query = review.query
            query.order = order
            Task { await review.apply(query) }
        case .merchant:
            Task { await review.scopeToMerchant() }
        case .undo:
            KeyRecord.shared.note("review keys: Undo, \(ui.open.map { "\($0)" } ?? "nothing") open")
            ui.close()
            Task { await review.undo() }
        case .next:
            ui.close()
            desk.decisions.dismiss()
            review.move(1)
        case .previous:
            ui.close()
            desk.decisions.dismiss()
            review.move(-1)
        case .skip:
            ui.close()
            review.skip()
        case .accept:
            accept(row)
        case .category:
            guard let row, review.canChooseForSelected, !row.elsewhere else { return }
            ui.openSearch(.categories)
        case .between:
            guard let row, !ReviewKind.isDifference(row) else { return }
            ui.openSearch(row.elsewhere ? .elsewhere(accounts: true) : .accounts)
        case .answer(let number):
            answer(number, row)
        case .group:
            guard review.offer != nil else { return }
            if row?.elsewhere ?? false {
                // Nothing to apply yet: the answer is given once, on the row, then the sheet
                // shows every row it will answer before anything is decided.
                ui.listing = false
                ui.openSearch(.group)
            } else {
                ui.open = .sheet
            }
        case .split:
            guard let row, !ReviewKind.isDifference(row), !row.elsewhere else { return }
            ui.open = .split
            if let editor = ui.fronts[row.id]?.editor, editor.draft?.splitting == false {
                editor.draft?.split()
            }
        case .note:
            guard row != nil else { return }
            ui.note = ui.fronts[row!.id]?.editor.draft?.note ?? ""
            ui.open = .note
        case .edit:
            guard row != nil else { return }
            ui.open = .edit
        case .exclude:
            guard let row, review.canExcludeSelected else { return }
            Task { await review.exclude(row) }
        case .leave:
            // The note is the leave's own, and optional: Return with nothing typed leaves it.
            guard row?.may?.leave ?? false else { return }
            ui.note = ""
            ui.open = .leaving
        }
    }

    /// Return: what the row says it does. A row with nothing suggested opens the search, its
    /// earlier ways as 1 and 2, so Return never does nothing and never accepts a guess.
    private func accept(_ row: ReviewRow?) {
        if review.changedUnder != nil {
            Task { await review.acceptSelected() }
            return
        }
        guard let row else {
            if !review.later.isEmpty { review.reviewSkipped() }
            return
        }
        if row.elsewhere {
            answer(1, row)
            return
        }
        if review.needsChoosing {
            ui.openSearch(.categories)
            return
        }
        Task { await review.acceptSelected() }
    }

    private func answer(_ number: Int, _ row: ReviewRow?) {
        guard let row, number >= 1 else { return }
        if row.elsewhere {
            let answers = ReviewAnswers.elsewhere(row, review: review)
            guard number <= answers.count else { return }
            switch answers[number - 1] {
            case .account(let account, _):
                Task { await review.book(row, to: .account(account)) }
            case .another:
                ui.openSearch(.elsewhere(accounts: true))
            case .someoneElse:
                ui.openSearch(.elsewhere(accounts: false))
            }
            return
        }
        guard row.suggested == nil, let ways = ui.fronts[row.id]?.detail.content?.before?.ways,
            number <= ways.count
        else { return }
        Task { await review.book(row, to: .category(ways[number - 1])) }
    }
}
