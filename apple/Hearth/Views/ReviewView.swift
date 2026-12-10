import HearthKit
import SwiftUI

/// Review: one row in front, large, with its suggestion, the reason for it, and how its
/// merchant was booked before; the queue beside it as an ordering. Return accepts and the next
/// row comes in; a group that is one decision is offered from the row, showing every row first.
/// Every key is also a command in the Review menu (`ReviewCommands`).
struct ReviewView: View {
    let desk: Desk
    @State private var ui = ReviewUI()
    @State private var openedStart = false
    @FocusState private var focus: ReviewFocus?
    @Environment(Navigator.self) private var navigator

    private var review: ReviewModel { desk.review }

    var body: some View {
        ScreenFrame {
            // What Review holds is said of everything the viewer may decide; under a choice of
            // whose money, the menu says whose.
            ScopeBar(
                whose: .narrows(review.queue?.whose),
                say: review.queue?.whose?.current?.isEverything == false ? nil : "Only what you may decide: yours and joint"
            ) {
                ScopeGreyed(symbol: "calendar", text: "Everything waiting")
                    .help("Review holds everything waiting, whatever its day.")
                    .accessibilityIdentifier("scope.period")
            } extra: {
                // The queue and what this sitting decided, shown or hidden, in Review's own
                // bar rather than the window's toolbar, which is the same on every screen.
                Rectangle().fill(Palette.lineStrong).frame(width: 1, height: 18).padding(.horizontal, 4)
                ReviewPill(title: "Up next", symbol: "sidebar.left", on: ui.railShown && !ui.listing) {
                    ui.toggleRail()
                }
                .help("Show or hide the queue (\\)")
                .accessibilityIdentifier("review.upNext")
                ReviewPill(title: "History", symbol: "clock", on: ui.history) {
                    toggleHistory()
                }
                .help("What this sitting decided (H)")
                .accessibilityIdentifier("review.history")
            }
        } content: {
            content
        }
        .task { await review.watch() }
        // A notice said before Review came in is over no row of it: gone once a row comes in.
        .onAppear { ui.toast.said(at: review.selection, busy: review.isPlacing) }
        .task(id: ui.find) {
            // Asked once typing pauses, not at every key.
            guard ui.find != review.query.text else { return }
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else { return }
            var query = review.query
            query.text = ui.find
            await review.apply(query)
        }
        .focusedSceneValue(\.reviewCommands, commands)
        // The notice of what was just done stays over the row it brought in, and goes once the
        // person moves to another; Undo stays on its key and in the menus (`ToastLife`).
        .onChange(of: desk.decisions.answered) { ui.toast.said(at: review.selection, busy: review.isPlacing) }
        .onChange(of: desk.decisions.notice) { ui.toast.said(at: review.selection, busy: review.isPlacing) }
        .onChange(of: review.isPlacing) { _, placing in
            if !placing { ui.toast.settled(at: review.selection) }
        }
        .onChange(of: review.selection) { _, now in ui.toast.moved(to: now, busy: review.isPlacing) }
    }

    @ViewBuilder
    private var content: some View {
        switch review.state {
        case .starting, .loading:
            Waiting(text: "Working out the books", identifier: "review.loading")
        case .signedOut:
            Color.clear
        case .failed(let summary):
            Unavailable(title: "The books could not be worked out", detail: summary)
        case .missing:
            Unavailable(title: "Nothing to show", detail: "There is nothing for you to review here.")
        case .stopped:
            Unavailable(title: "Hearth's engine stopped", detail: "Quit hearth and open it again.")
        case .ready:
            if let queue = review.queue {
                GeometryReader { proxy in
                    let compact = proxy.size.height < ReviewLayout.compactBelow
                    let folds = proxy.size.width + Sidebar.width < ReviewLayout.railFoldsBelow
                    HStack(spacing: 0) {
                        if ui.railShown, !ui.listing, !folds {
                            rail
                        }
                        if ui.listing {
                            ReviewList(desk: desk, ui: ui, focus: $focus, queue: queue)
                        } else {
                            ReviewFocusPane(desk: desk, ui: ui, focus: $focus, queue: queue, compact: compact)
                        }
                    }
                    // A window too narrow for the queue beside the row has it over the row, as
                    // a drawer, when the person asks for it: the row keeps its own width.
                    .overlay(alignment: .leading) {
                        if ui.railShown, !ui.listing, folds {
                            rail
                                .background(Palette.surface)
                                .shadow(color: .black.opacity(0.16), radius: 16, x: 6)
                                .transition(.move(edge: .leading))
                        }
                    }
                    .onChange(of: folds, initial: true) { _, folded in ui.folded = folded }
                }
                .background(Palette.surface)
                .onAppear {
                    // The row has the keyboard once Review is in, unless the person is arrowing
                    // through the sidebar, which keeps it (`Navigator.keepsSidebar`).
                    if !navigator.keepsSidebar { focus = .flow }
                    // Again once the click that brought Review in is done with the keyboard.
                    DispatchQueue.main.async {
                        if !navigator.keepsSidebar, focus == nil { focus = .flow }
                    }
                    openStart()
                }
                .onChange(of: review.selection) {
                    // A new row in front keeps the keyboard on the row, whatever held it went.
                    if focus == nil, ui.open == nil, !navigator.keepsSidebar { focus = .flow }
                }
                .onChange(of: ui.findAsked) {
                    // Once the queue, which holds the field, is drawn.
                    DispatchQueue.main.async { focus = .find }
                }
                .onChange(of: ui.open) { _, open in
                    // Whatever closes, the row has the keyboard again, so the next key decides.
                    if open == nil, focus != .rail { focus = .flow }
                }
            }
        }
    }

    /// The queue, and the line between it and the row.
    private var rail: some View {
        HStack(spacing: 0) {
            ReviewRail(review: review, ui: ui, focus: $focus)
                .frame(width: ReviewLayout.railWidth)
            Rectangle().fill(Palette.line).frame(width: 1)
        }
    }

    private func toggleHistory() {
        ui.history.toggle()
        if ui.history { Task { await review.sitting.refresh() } }
    }

    /// What a debug build was asked to open Review on (`StartScreen`).
    private func openStart() {
        guard !openedStart else { return }
        openedStart = true
        StartScreen.openReview(review: review, ui: ui, desk: desk, navigator: navigator)
    }

    /// The Review menu's commands, while the row or the queue has the keyboard: never while a
    /// field does, the search's among them, so a letter typed there is only ever a letter.
    private var commands: ReviewCommands? {
        // Review's keys are live unless a field of its own is being typed in, or the person is
        // arrowing through the sidebar, which keeps the keyboard (`Navigator.keepsSidebar`).
        let typing = focus != nil && focus != .flow && focus != .rail
        // Live while a decision is with the engine too: its keys then wait for it.
        guard !typing, focus != nil || !navigator.keepsSidebar, review.state == .ready else {
            return nil
        }
        let row = review.selectedRow
        let isOpen = ui.open != nil
        if ui.open == .sheet {
            return ReviewCommands(review: review, ui: ui, row: row, closing: true) { _ in }
        }
        return ReviewCommands(review: review, ui: ui, row: row, closing: isOpen) { command in
            ReviewActions(desk: desk, ui: ui).run(command)
        }
    }
}

/// Where the keyboard is in Review: on the row in front, on the queue beside it, or in one of
/// the fields a key opened.
enum ReviewFocus: Hashable {
    case flow
    case rail
    case search
    case note
    case find
    case split
}

/// What Review's window shows besides the row: what is open over it, the queue beside it or the
/// list instead of the row. Kept for as long as Review is on screen.
@MainActor
@Observable
final class ReviewUI {
    /// What a key opened over the row, which Escape closes; never more than one.
    enum Open: Equatable {
        /// The category search, under the decision: categories, or the viewer's own accounts.
        case search(Search)
        case note
        /// The note a leave for the other owner carries, if any: Return leaves it (F).
        case leaving
        case split
        /// The row's payee and description, in the editor Transactions opens (E).
        case edit
        /// Every row a group's accept, or its one answer, would settle, before it does.
        case sheet
        case help
    }

    /// What the search offers.
    enum Search: Equatable {
        case categories
        case accounts
        /// Where a row "Where did it go?" asks went: one of the viewer's accounts, or spending.
        case elsewhere(accounts: Bool)
        /// Where all of a group "Where did it go?" asks went, given once for every row of it:
        /// one of the viewer's accounts, or, where the question allows it, a category. What is
        /// chosen opens the sheet of the rows it will answer (`groupAnswer`), never decides.
        case group
    }

    var open: Open?
    /// The answer chosen for every row of a group "Where did it go?" asks, which the sheet of
    /// its rows applies once confirmed; gone as the sheet closes.
    var groupAnswer: Destination?
    /// How long the notice of what was just done stays over the row (`ToastLife`).
    var toast = ToastLife()
    /// What the search is narrowed to, and the option the person moved to in it, if any; what
    /// is chosen while they have not is `Chooser.chosen`'s.
    var typed = ""
    var highlighted: Int?
    /// Whether the search has a line chosen, which Return books; the legend at the window's
    /// foot says what Return does as the list's own hint does.
    var searchChosen = true
    /// What Return does in the search with nothing chosen, said by the list and the legend alike.
    static let chooseFirst = "Type or choose one first"
    var note = ""
    /// The queue beside the row as the person chose it, or nil for as the window has it:
    /// shown, unless the window is too narrow, when it folds away by itself.
    var railChosen: Bool?
    /// Whether the queue is beside the row.
    var railShown: Bool { railChosen ?? !folded }
    /// The field that finds a merchant asked for the keyboard (Command-F).
    var findAsked = 0
    /// Whether the window is too narrow for the queue beside the row, which then folds away.
    var folded = false
    /// The queue widened into a list instead of the row (L).
    var listing = false
    /// What this sitting decided, over the toolbar (H).
    var history = false
    /// The entry as the books hold it, under the row (B).
    var entryShown = false
    /// The words the queue is narrowed to (Command-F).
    var find = ""
    /// Each row's own detail and editor, as the row in front asks for them.
    var fronts: [String: ReviewFront] = [:]

    /// The queue shown if it is hidden, hidden if it is shown, whatever the window's width.
    func toggleRail() {
        railChosen = !railShown
    }

    func close() {
        open = nil
        groupAnswer = nil
        typed = ""
        highlighted = nil
        note = ""
    }

    func openSearch(_ search: Search) {
        open = .search(search)
        typed = ""
        highlighted = nil
    }

    /// The detail and editor of the row `id`, asked for once and kept while Review is open.
    func front(_ id: String, desk: Desk) -> ReviewFront {
        if let found = fronts[id] { return found }
        let made = ReviewFront(detail: desk.reviewRow(id), editor: desk.editor(id))
        fronts[id] = made
        return made
    }
}

/// One row's own answers, as the row in front shows them: its detail (`review_row`) and its
/// editor (`entry`), which a split and a note are saved through.
@MainActor
final class ReviewFront {
    let detail: ScreenModel<ReviewDetail>
    let editor: EntryEditor

    init(detail: ScreenModel<ReviewDetail>, editor: EntryEditor) {
        self.detail = detail
        self.editor = editor
    }

    /// Asks for both, as the row is now.
    func load() async {
        async let asked: Duration? = detail.refresh()
        await editor.open()
        _ = await asked
    }
}

/// The measures of Review's window, from the approved design: the queue's width, and the
/// window sizes below which the queue folds away and the row shows less of its history.
enum ReviewLayout {
    static let railWidth: CGFloat = 272
    /// The queue folds away by itself below this width of window.
    static let railFoldsBelow: CGFloat = 1100
    /// Below this height of the row's pane, the row shows its merchant's two latest rows.
    static let compactBelow: CGFloat = 600
    static let cardWidth: CGFloat = 640
    static let legendHeight: CGFloat = 34
    /// What the toast of what was just done takes at the foot of the row while it shows, its gap
    /// above the legend and below the row included.
    static let toastRoom: CGFloat = 60
    /// The toast's gap to the legend under it and to the row above it.
    static let toastGap: CGFloat = 12
}

/// A button of Review's scope bar, drawn as its slots are, accent when what it shows is shown.
private struct ReviewPill: View {
    let title: String
    let symbol: String
    let on: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Image(systemName: symbol)
                    .font(.system(size: 11))
                Text(title)
                    .font(.system(size: 12.5))
            }
            .foregroundStyle(on ? Palette.accent : Palette.ink)
            .padding(.horizontal, 8)
            .frame(height: 24)
            .background(RoundedRectangle(cornerRadius: 6).fill(on ? Palette.accentBackground : Palette.surface))
            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(on ? Palette.accent : Palette.lineStrong, lineWidth: 1))
            .contentShape(RoundedRectangle(cornerRadius: 6))
            .fixedSize()
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// A box with a heading, as the pages' panels are.
struct Panel<Content: View>: View {
    let title: String
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.ink2)
                .accessibilityAddTraits(.isHeader)
            content
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.sunk))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.line, lineWidth: 1))
    }
}

/// The keys that work here, said quietly.
struct KeyHint: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 11))
            .foregroundStyle(Palette.ink3)
            .lineLimit(1)
            .accessibilityHidden(true)
    }
}

/// A key, as the design draws one: a small cap with a deeper bottom edge.
struct Keycap: View {
    let text: String
    /// Drawn on the accent, as inside the primary button.
    var onAccent = false
    /// Drawn on the ink, as inside the notice.
    var onInk = false

    init(_ text: String, onAccent: Bool = false, onInk: Bool = false) {
        self.text = text
        self.onAccent = onAccent
        self.onInk = onInk
    }

    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .medium))
            .foregroundStyle(onAccent ? Palette.onAccent : onInk ? Palette.surface : Palette.ink2)
            .lineLimit(1)
            .fixedSize()
            .padding(.horizontal, 4)
            .frame(minWidth: 18, minHeight: 16)
            .padding(.top, 1)
            .padding(.bottom, 2)
            .background {
                ZStack {
                    RoundedRectangle(cornerRadius: 5).fill(edge)
                    RoundedRectangle(cornerRadius: 4)
                        .fill(face)
                        .padding(.horizontal, 1)
                        .padding(.top, 1)
                        .padding(.bottom, 2)
                }
            }
            .accessibilityHidden(true)
    }

    private var face: Color {
        if onAccent { return Palette.accent }
        if onInk { return Palette.ink }
        return Palette.surface
    }

    private var edge: Color {
        if onAccent { return Palette.onAccent.opacity(0.45) }
        if onInk { return Palette.surface.opacity(0.4) }
        return Palette.lineStrong
    }
}
