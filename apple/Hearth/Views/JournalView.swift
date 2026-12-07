import AppKit
import HearthKit
import SwiftUI

/// How the journal lays its entries out: one line an entry with its date in a column, as
/// Fava's journal does, or a heading for each day with its entries under it. The owner's open
/// question 3 (`docs/experience.md`, "Decisions"): this is the one place to change the answer.
enum JournalLayout {
    case lines
    case days

    static let chosen = JournalLayout.lines
}

/// Fava's journal, natively: entries newest first, one line each until opened, when every side
/// shows. Balance checks sit in line, on the day they cover.
struct JournalView: View {
    let model: JournalModel
    /// The accounts the journal may be narrowed to, for the account menu; none on an account's
    /// own page, whose journal keeps to it.
    let accounts: Accounts?
    let identifier: String
    /// The words the journal is narrowed to, as typed: in the scope bar on Transactions
    /// (`JournalFilters`), above the list on an account's page.
    @Binding var text: String
    /// Whether its search, account and chips are the scope bar's, as on Transactions, so the
    /// list says above it only what else narrows it.
    var filtersInScope = false
    /// On a brokerage's own page, what an empty journal means: Hearth holds none of its trades
    /// yet, and what it holds is in Holdings.
    var invested = false
    /// On a brokerage's own page, what it holds, shown where its journal holds nothing.
    var held: Holdings.HeldAccount? = nil
    var currency = ""

    @Environment(Navigator.self) private var navigator
    @State private var selected: Int?
    /// The review the inspector is on: the one the entry waited on when it was chosen, kept
    /// once it is decided, so what was done and its Undo stay beside the journal until
    /// another entry is chosen.
    @State private var review: String?
    /// The row the editor is on: the chosen entry's own id (`Entry.entry`), whatever kind of
    /// row it is, while it is being edited.
    @State private var editing: String?
    /// Whether the inspector is shut for a moment, to be shown again at once (`SettlesInspector`).
    @State private var resting = false
    /// The editor a debug build was asked to open, once its entry is chosen (`StartScreen`).
    @State private var editStart = false
    @State private var openedStart = false

    /// A brokerage's journal that holds nothing at all: no filter to set, so none is shown, and
    /// the page says why under the account's head.
    private var bare: Bool {
        invested && model.state == .ready && model.entries.isEmpty && model.tokens.isEmpty
            && model.filter.show == .everything && model.filter.words.isEmpty
    }

    var body: some View {
        VStack(spacing: 0) {
            if bare, let held {
                AccountHeld(account: held, currency: currency)
            } else if bare {
                NoTrades()
                Spacer(minLength: 0)
            } else {
                journal
            }
        }
        .task(id: text) {
            // Asked once typing pauses, not at every key.
            guard text.trimmingCharacters(in: .whitespaces) != model.filter.words else { return }
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else { return }
            var filter = model.filter
            filter.text = text
            await model.apply(filter)
        }
        .onChange(of: model.filter.words) { _, words in
            if words != text.trimmingCharacters(in: .whitespaces) { text = words }
        }
        .task {
            if model.state == .starting { await model.reload() }
            await model.watch()
        }
        // An unreviewed row of the viewer's own opens its review beside the journal, decided
        // there as in Review.
        .modifier(SettlesInspector(resting: $resting, shown: review != nil || editing != nil))
        .inspector(isPresented: reviewing) {
            Group {
                if let id = editing {
                    EntryEditorView(
                        editor: navigator.desk.editor(id), categories: categories,
                        // An entry in a currency not the journal's is edited in its own.
                        currency: model.entries.first { $0.entry == id }?.currency
                            ?? model.header?.currency ?? "USD",
                        decisions: navigator.desk.decisions
                    ) {
                        editing = nil
                        if review == nil { selected = nil }
                    }
                    .id("edit:\(id)")
                } else if let id = review {
                    ReviewInspector(desk: navigator.desk, id: id, edit: editable) { openingInspector { editing = editable } }
                        .id(id)
                }
            }
            .background(Palette.surface)
            .inspectorColumnWidth(
                min: InspectorFit.journal.least, ideal: InspectorFit.journal.opens,
                max: InspectorFit.journal.most)
        }
        .background {
            // Command-E opens the chosen row's editor, whatever kind of row it is.
            Button("Edit Transaction") { openingInspector { editing = editable } }
                .keyboardShortcut("e", modifiers: .command)
                .disabled(editable == nil)
                .hidden()
        }
        .onChange(of: model.entries) { _, entries in
            openStart(entries)
        }
        .onChange(of: selected) { _, selected in
            openingInspector {
                review = selected.flatMap { id in model.entries.first { $0.id == id }?.review }
                // A row nobody has checked opens its review; any other row the person may change
                // opens its editor.
                editing = review == nil || editStart ? editable : nil
            }
            editStart = false
        }
    }

    /// The chosen entry's id in the editor, when the person may change it.
    private var editable: String? {
        selected.flatMap { id in model.entries.first { $0.id == id }?.entry }
    }

    /// The categories the journal's own rows use, to choose among in the editor.
    private var categories: [CategoryRef] {
        var seen = Set<String>()
        return model.entries.flatMap { $0.sides.compactMap(\.category) }
            .filter { seen.insert($0.name).inserted }
            .sorted { $0.label.localizedCaseInsensitiveCompare($1.label) == .orderedAscending }
    }

    @ViewBuilder
    private var journal: some View {
        if filtersInScope {
            // The search, the account and the chips are the scope bar's; above the list, only
            // what else narrows it, each a token one click removes.
            if !JournalTokens.tokens(model, accounts: accounts).isEmpty {
                JournalTokens(model: model, accounts: accounts)
                    .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, JournalFit.margin)
                    .padding(.vertical, 10)
                Divider().overlay(Palette.line)
            }
        } else {
            JournalHead(
                model: model, accounts: accounts, text: $text, identifier: identifier
            )
            .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, JournalFit.margin)
            .padding(.top, 16)
            .padding(.bottom, 12)
        }
        if model.state == .ready, !model.entries.isEmpty {
            // The heads of the list's columns, on the page's margins as the rows' words are.
            ColumnHeads(model: model)
        }
        content
    }

    /// What a debug build was asked to open Transactions on: an entry by its payee, or the
    /// journal narrowed to words (`StartScreen`).
    private func openStart(_ entries: [Entry]) {
        guard identifier == "transactions", !openedStart, !entries.isEmpty else { return }
        openedStart = true
        if let words = StartScreen.transactionWords {
            text = words
        }
        if let payee = StartScreen.transaction ?? StartScreen.editing {
            editStart = StartScreen.editing != nil
            selected = entries.first { $0.payee == payee }?.id
        }
    }

    private var reviewing: Binding<Bool> {
        Binding(
            get: { !resting && (review != nil || editing != nil) },
            set: { shown in
                if !shown {
                    selected = nil
                    review = nil
                    editing = nil
                }
            })
    }

    @ViewBuilder
    private var content: some View {
        switch model.state {
        case .starting, .loading:
            Waiting(text: "Working out the books", identifier: "\(identifier).loading")
        case .signedOut:
            Color.clear
        case .failed(let summary):
            Unavailable(title: "The books could not be worked out", detail: summary)
        case .missing:
            Unavailable(title: "Nothing to show", detail: "These transactions are not shared with you.")
        case .stopped:
            Unavailable(title: "Hearth's engine stopped", detail: "Quit Hearth and open it again.")
        case .ready:
            if model.entries.isEmpty {
                empty
            } else {
                EntryList(model: model, selected: $selected, identifier: identifier) {
                    // Return opens the chosen row in its editor, whatever kind of row it is.
                    guard let editable else { return false }
                    openingInspector { editing = editable }
                    return true
                }
            }
        }
    }

    /// Why nothing is listed, and where to go from here: never "remove a filter" where none
    /// is set, and on a brokerage's page, where what it holds is.
    @ViewBuilder
    private var empty: some View {
        let narrowed = !model.tokens.isEmpty || model.filter.show != .everything
        if narrowed {
            Unavailable(title: "Nothing matches", detail: "Remove a filter to see more.", compact: true)
        } else {
            Unavailable(
                title: "No transactions in this period", detail: "Choose another period above.",
                compact: true)
        }
    }
}

/// A brokerage's page whose journal holds nothing: what Hearth holds of it instead, and the way
/// there, under the account's head.
private struct NoTrades: View {
    @Environment(Navigator.self) private var navigator

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("No trades in Hearth yet")
                .font(.headline)
                .foregroundStyle(Palette.ink)
            Text("Hearth holds what its brokerage reports this account holds, not its trades or dividends yet.")
                .foregroundStyle(Palette.ink2)
            Button("Show What It Holds") { navigator.place = .holdings }
                .padding(.top, 8)
                .accessibilityIdentifier("account.showHoldings")
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 28)
        .padding(.top, 18)
        .overlay(alignment: .top) { Divider().overlay(Palette.line) }
        .accessibilityIdentifier("account.noTrades")
    }
}

/// The entries asked for so far, newest first, and more asked for at the end. Back on a
/// journal scrolled a long way, the list is first drawn with a page of them (`FirstFill`).
///
/// A row is chosen by a click, or the arrow keys once the list has the keyboard, as in any list
/// on the Mac, and drawn on the accent's own pale ground with every word in its own colour
/// (`quietSelection`), so nothing in a chosen row goes unreadable on the system's blue.
private struct EntryList: View {
    let model: JournalModel
    @Binding var selected: Int?
    let identifier: String
    /// Opens the chosen row's editor, as Return does, when it may be changed; false when not,
    /// and Return then shows the row's sides, as Space does.
    var edit: () -> Bool = { false }
    @State private var filled = false
    /// Nothing until the window says: a list first drawn narrow never asks the window for more.
    @State private var width: CGFloat = 0
    /// The chosen entry, closed again with Space or Return: chosen, an entry opens.
    @State private var closed: Int?
    /// Whether the list shows a scroll bar that takes room (`ScrollerShown`).
    @State private var scrolls = false

    /// Whether the journal tells a running balance: an account's own, to whoever may see it.
    private var runs: Bool { model.entries.contains { $0.balance != nil } }

    /// The amount column, wide enough for every entry listed (`JournalFit.amount(for:)`).
    private var amountWidth: CGFloat { JournalFit.amount(for: model.entries) }

    var body: some View {
        List(selection: $selected) {
            switch JournalLayout.chosen {
            case .lines:
                ForEach(filled ? model.entries : Array(model.entries.prefix(FirstFill.rows))) { entry in
                    row(entry, dated: true)
                }
            case .days:
                ForEach(filled ? model.days : model.firstDays(fitting: FirstFill.rows)) { day in
                    Section {
                        ForEach(day.entries) { entry in row(entry, dated: false) }
                    } header: {
                        Text(Figures.heading(day.day, asOf: model.header?.asOf ?? day.day))
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(Palette.ink2)
                            .accessibilityAddTraits(.isHeader)
                    }
                }
            }
            if model.hasMore || model.isLoadingMore {
                HStack {
                    Spacer()
                    ProgressView().controlSize(.small)
                    Spacer()
                }
                .listRowSeparator(.hidden)
            }
        }
        // Plain: every row's insets are its own (`JournalFit.margin`), none the style's.
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Palette.surface)
        .quietSelection()
        .accessibilityIdentifier("\(identifier).list")
        .task { filled = true }
        // Return opens the chosen entry in its editor, where it may be changed; Space, and
        // Return on an entry nobody may change, shows its sides or hides them again, while the
        // list has the keyboard (`ListKey`).
        .background(
            ListKey(keys: [ListKey.space, ListKey.returnKey], active: selected != nil, first: chooseFirst) { key, _ in
                if key == ListKey.returnKey, edit() { return }
                toggle()
            })
        .background(ScrollerShown(shown: $scrolls))
        .onChange(of: selected) { _, _ in closed = nil }
        .environment(
            \.journalFit,
            JournalFit(width: width, pinned: model.pinned != nil, runs: runs, amount: amountWidth)
        )
        .environment(\.journalRuns, runs)
        .environment(\.journalAmount, amountWidth)
        // The width the window gives the list, never what the list would like to be.
        .frame(minWidth: 0, idealWidth: JournalFit.narrowest, maxWidth: .infinity)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
    }

    /// The first entry drawn, chosen.
    private func chooseFirst() {
        let first = JournalLayout.chosen == .days ? model.days.first?.entries.first : model.entries.first
        selected = first?.id
    }

    private func toggle() {
        guard let selected else { return }
        closed = closed == selected ? nil : selected
    }

    private func row(_ entry: Entry, dated: Bool) -> some View {
        let chosen = selected == entry.id
        return EntryRow(
            entry: entry, open: chosen && closed != entry.id, dated: dated, asOf: model.header?.asOf ?? entry.date,
            pinned: model.pinned
        ) {
            selected = entry.id
        }
        .tag(entry.id)
        // Its words on the page's own margins, as the head above them is; the chosen ground
        // reaches past them.
        .listRowInsets(JournalFit.rowInsets(scrolls: scrolls))
        .listRowBackground(
            RoundedRectangle(cornerRadius: 6)
                .fill(chosen ? Palette.accentBackground : Color.clear)
                .padding(JournalFit.groundInsets)
        )
        .listRowSeparator(.hidden)
        .accessibilityAddTraits(chosen ? .isSelected : [])
        .onAppear {
            if entry.id == model.entries.last?.id {
                Task { await model.loadMore() }
            }
        }
    }
}

/// How many of the journal's columns its list is wide enough for. Narrower, the accounts go
/// under each entry's payee first, then its category too; the date and the amount always keep
/// their columns, as the eye runs down both. Nothing is ever dropped.
enum JournalFit {
    case narrow, medium, wide

    static let marker: CGFloat = 8
    static let spacing: CGFloat = 12
    /// The date column, wide enough for a day of another year: "Nov 19, 2025".
    static let date: CGFloat = 74
    /// The narrowest a payee is given before the columns beside it give way.
    static let payee: CGFloat = 160
    static let category: CGFloat = 170
    static let amount: CGFloat = 104
    /// An account's running balance, beside its amount: as wide, for the same figures.
    static let balance: CGFloat = 104
    /// The page's own margin, which every row's words keep to, as the page's head does.
    static let margin: CGFloat = 28
    /// How far a chosen row's ground reaches past the margin.
    static let bleed: CGFloat = 12
    /// What a plain list keeps inside each side of its rows, beyond their own insets.
    private static let listMargin: CGFloat = 8

    /// A row's insets that put its words on the page's margins: less what the list keeps on
    /// each side, and on the trailing side less a scroller that takes its own room, as one
    /// does where scroll bars always show and the list is longer than the window
    /// (`ScrollerShown`); a short list's words end on the margin all the same.
    @MainActor static func rowInsets(scrolls: Bool) -> EdgeInsets {
        let scroller = scrolls ? NSScroller.scrollerWidth(for: .regular, scrollerStyle: .legacy) : 0
        return EdgeInsets(
            top: 0, leading: margin - listMargin, bottom: 0,
            trailing: max(0, margin - listMargin - scroller))
    }

    /// Where a chosen row's ground stops inside its row: `bleed` past its words on both sides,
    /// so on the trailing side, as its words are, less a scroller that takes its own room.
    @MainActor static var groundInsets: EdgeInsets {
        EdgeInsets(
            top: 0, leading: margin - bleed, bottom: 0,
            trailing: max(0, margin - bleed - scroller))
    }

    /// The room a scroller takes from the rows, where scroll bars always show; none where
    /// they float over the rows.
    @MainActor private static var scroller: CGFloat {
        NSScroller.preferredScrollerStyle == .legacy
            ? NSScroller.scrollerWidth(for: .regular, scrollerStyle: .legacy) : 0
    }
    /// A list row's own insets, both sides together.
    static let insets: CGFloat = 2 * margin

    /// The accounts column; an account's own page has none, as a transfer's other side is
    /// said where its category would be.
    static func accounts(pinned: Bool) -> CGFloat { pinned ? 0 : 220 }

    /// The narrowest the list is drawn: a date, a payee beside its amount.
    static let narrowest: CGFloat = {
        let narrowest = date + spacing + marker + spacing + payee + spacing + amount + insets
        // Beside its editor at the least window, with the sidebar at its widest.
        assert(InspectorFit.fits(narrowest, beside: InspectorFit.journal))
        return narrowest
    }()

    /// The amount column for `entries`: `amount`, or wider where an entry in a currency not
    /// the journal's says that currency after its figure ("\u{2212}12,345.67 EUR"), so the
    /// widest of them is drawn whole, never cut.
    @MainActor static func amount(for entries: [Entry]) -> CGFloat {
        let font = NSFont.monospacedDigitSystemFont(ofSize: 13, weight: .regular)
        let widest = entries.filter { $0.currency != nil }.map { entry in
            let text = Figures.amount(entry.part ?? entry.amount, in: entry.currency)
            return (text as NSString).size(withAttributes: [.font: font]).width
        }.max() ?? 0
        return max(amount, (widest + 4).rounded(.up))
    }

    init(width: CGFloat, pinned: Bool, runs: Bool = false, amount: CGFloat = Self.amount) {
        // A running balance keeps its column, as the amount does, and the others give way; so
        // does an amount column widened for a currency not the journal's.
        let width = width - (runs ? Self.spacing + Self.balance : 0) - (amount - Self.amount)
        let category = Self.narrowest + Self.spacing + Self.category
        let accounts = pinned ? 0 : Self.spacing + Self.accounts(pinned: false)
        if width >= category + accounts {
            self = .wide
        } else if width >= category {
            self = .medium
        } else {
            self = .narrow
        }
    }

    var accountsColumn: Bool { self == .wide }
    var categoryColumn: Bool { self != .narrow }
}

extension EnvironmentValues {
    /// How many columns the journal's list is wide enough for.
    @Entry var journalFit = JournalFit.wide
    /// Whether the journal's list has a running balance column.
    @Entry var journalRuns = false
    /// How wide the journal's amount column is (`JournalFit.amount(for:)`).
    @Entry var journalAmount = JournalFit.amount
}

/// The heads of the journal's columns, as wide as the list's own (`JournalFit`), over an
/// account's journal that tells its running balance the Balance beside the Amount: what each
/// entry moved, and what the account held after it.
private struct ColumnHeads: View {
    let model: JournalModel
    /// Nothing until the window says: heads first drawn narrow never ask the window for more.
    @State private var width: CGFloat = 0

    private var runs: Bool { model.entries.contains { $0.balance != nil } }
    private var pinned: Bool { model.pinned != nil }
    private var amount: CGFloat { JournalFit.amount(for: model.entries) }

    var body: some View {
        // As wide as the list under it, so the same columns as its rows (`EntryList`).
        let fit = JournalFit(width: width, pinned: pinned, runs: runs, amount: amount)
        HStack(spacing: JournalFit.spacing) {
            if JournalLayout.chosen == .lines {
                Text("Date").frame(width: JournalFit.date, alignment: .leading)
            }
            Color.clear.frame(width: JournalFit.marker, height: 1)
            Text("Payee").frame(maxWidth: .infinity, alignment: .leading)
            if fit.accountsColumn, !pinned {
                Text("Account").frame(width: JournalFit.accounts(pinned: false), alignment: .leading)
            }
            if fit.categoryColumn {
                Text("Category").frame(width: JournalFit.category, alignment: .leading)
            }
            Text("Amount").frame(width: amount, alignment: .trailing)
            if runs {
                Text("Balance").frame(width: JournalFit.balance, alignment: .trailing)
            }
        }
        .font(.system(size: 11.5, weight: .semibold))
        .foregroundStyle(Palette.ink3)
        .lineLimit(1)
        .padding(.horizontal, JournalFit.margin)
        .frame(minWidth: 0, maxWidth: .infinity, minHeight: 26, alignment: .leading)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Palette.lineStrong).frame(height: 1)
                .padding(.horizontal, JournalFit.margin - JournalFit.bleed)
        }
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(runs ? "journal.runningHeads" : "journal.heads")
    }
}

/// What the journal is narrowed to: its period, account and words, the chips, any other
/// filter as a token, and how many entries over which days that leaves and what they moved.
/// Every control of the journal is here, above its list, never in the window's toolbar, so the
/// toolbar is the same on every screen.
private struct JournalHead: View {
    let model: JournalModel
    let accounts: Accounts?
    @Binding var text: String
    let identifier: String

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            // On one row where it fits, the search under the menus where it does not, so the
            // journal never asks for more room than the window gives it beside an inspector.
            // The menus always say in words what they are set to: a filter a person cannot read
            // is no filter.
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) {
                    menus(compact: false)
                    search
                }
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: 8) { menus(compact: false) }
                    search
                }
            }
            // As many to a line as fit, never one cut short. A chip that would leave nothing
            // is not offered, unless it is the one chosen, and a row of Everything alone is
            // not drawn (`Show.chips`).
            let chips = Show.chips(model.counts, chosen: model.filter.show)
            if !chips.isEmpty {
                FlowChips(spacing: 6) {
                    ForEach(chips, id: \.self) { show in
                        Chip(
                            label: show.label, count: show == .everything ? nil : model.counts.count(show),
                            on: model.filter.show == show
                        ) {
                            var filter = model.filter
                            filter.show = show
                            Task { await model.apply(filter) }
                        }
                        .accessibilityIdentifier("journal.show.\(show.rawValue)")
                    }
                }
            }
            JournalTokens(model: model, accounts: accounts)
        }
    }

    @ViewBuilder
    private func menus(compact: Bool) -> some View {
        // The period is the scope bar's, over every screen (`PeriodMenu`).
        if let accounts, model.pinned == nil {
            AccountMenu(model: model, accounts: accounts, compact: compact)
                .fixedSize()
        }
    }

    private var search: some View {
        SearchBox(text: $text, prompt: "Payee or description", identifier: "journal.search")
            .frame(minWidth: 160, idealWidth: 240, maxWidth: 280)
    }
}

/// What else narrows the journal than its period, account, words and chips, each a token one
/// click removes: a category, or a figure of Reports it was opened from.
private struct JournalTokens: View {
    let model: JournalModel
    let accounts: Accounts?

    var body: some View {
        if !tokens.isEmpty {
            FlowChips(spacing: 6) {
                ForEach(tokens) { token in
                    TokenView(label: label(token)) {
                        Task { await model.remove(token) }
                    }
                }
            }
        }
    }

    private var tokens: [JournalFilter.Token] { Self.tokens(model, accounts: accounts) }

    /// The filters the head does not show already: the period and the account are its menus,
    /// and the words its search box.
    static func tokens(_ model: JournalModel, accounts: Accounts?) -> [JournalFilter.Token] {
        model.tokens.filter { token in
            switch token {
            case .period, .text: false
            case .account: accounts == nil
            default: true
            }
        }
    }

    private func label(_ token: JournalFilter.Token) -> String {
        switch token {
        case .period(let period): period.label(asOf: model.header?.asOf ?? Day(Date()))
        case .account(let account): account.name
        case .category(let category): category.label
        case .text(let words): "\u{201C}\(words)\u{201D}"
        case .statement(let rows): "\(rows.label), in Reports"
        }
    }
}

/// What a journal shows, in a line at the foot of its screen: how many entries over which
/// days and what they moved, or, opened from a figure, that figure made up again.
@MainActor
enum JournalSummary {
    static func text(_ model: JournalModel) -> String? {
        guard let header = model.header, model.state == .ready else { return nil }
        if let balance = model.filter.balance {
            // Opened from a balance: the balance made up again, from its opening and its rows.
            return LeadWords.balance(balance, total: model.total, currency: header.currency)
        }
        if let rows = model.filter.statement {
            // Opened from a figure: the figure made up again, its rows' count and their sum.
            let made = LeadWords.rows(
                of: rows.label, from: header.from, to: header.to, total: model.total, sum: model.sum)
            return Journal.LeftOut.words(model.leftOut).map { "\(made), \($0)" } ?? made
        }
        let count = model.total == 1 ? "1 entry" : "\(model.total.formatted()) entries"
        let span = Figures.span(from: header.from, to: header.to)
        let whose = model.filter.account?.name ?? "all accounts"
        guard let sum = model.sum else { return "\(count) · \(span) · \(whose)" }
        // Narrowed to a category, the sum is of what was booked to it, never the accounts' net.
        let what = model.filter.category.map { "in \($0.label)" } ?? "net"
        let net = Journal.LeftOut.words(model.leftOut).map { "\(what), \($0)" } ?? what
        return "\(count) · \(Figures.amount(sum)) \(net) · \(span) · \(whose)"
    }

    /// The summary as the footnote's line, known to accessibility as the journal's summary.
    static func footnote(_ model: JournalModel) -> [FootnoteLine] {
        text(model).map { [FootnoteLine(text: $0, identifier: "journal.summary")] } ?? []
    }
}

/// Words to find, in a field of the page rather than the window's toolbar.
struct SearchBox: View {
    @Binding var text: String
    let prompt: String
    let identifier: String
    /// As tall as the scope bar's other slots, where it is one of them.
    var compact = false

    var body: some View {
        HStack(spacing: 5) {
            Image(systemName: "magnifyingglass")
                .font(.system(size: compact ? 11 : 13))
                .foregroundStyle(Palette.ink3)
                .accessibilityHidden(true)
            TextField(prompt, text: $text)
                .textFieldStyle(.plain)
                .accessibilityIdentifier(identifier)
                .plainTyping()
            if !text.isEmpty {
                Button {
                    text = ""
                } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(Palette.ink3)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Clear the words")
            }
        }
        .font(.system(size: compact ? 12.5 : 13))
        .padding(.horizontal, 8)
        .frame(height: compact ? 24 : 26)
        .background(RoundedRectangle(cornerRadius: 6).fill(Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(compact ? Palette.lineStrong : Palette.control, lineWidth: 1))
    }
}

/// One chip over the journal, on or off, with how many entries it leaves.
private struct Chip: View {
    let label: String
    let count: Int?
    let on: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Text(label)
                if let count {
                    Text(count.formatted())
                        .monospacedDigit()
                        .foregroundStyle(on ? Palette.accent : Palette.ink3)
                }
            }
            .font(.system(size: 12, weight: on ? .semibold : .regular))
            .foregroundStyle(on ? Palette.accent : Palette.ink2)
            .padding(.horizontal, 10)
            .frame(height: 24)
            .background(Pill().fill(on ? Palette.accentBackground : Color.clear))
            .overlay(Pill().strokeBorder(on ? Palette.accent : Palette.lineStrong, lineWidth: 1))
            .contentShape(Pill())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// A filter, which one click removes.
private struct TokenView: View {
    let label: String
    let remove: () -> Void

    var body: some View {
        HStack(spacing: 4) {
            Text(label)
                .lineLimit(1)
            Button(action: remove) {
                Image(systemName: "xmark")
                    .font(.system(size: 9, weight: .bold))
                    .frame(width: 14, height: 14)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Remove \(label)")
        }
        .font(.system(size: 12))
        .foregroundStyle(Palette.ink)
        .padding(.leading, 9)
        .padding(.trailing, 5)
        .frame(height: 22)
        .background(RoundedRectangle(cornerRadius: 5).fill(Palette.sunk))
        .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Palette.line, lineWidth: 1))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("journal.token")
    }
}

/// One entry, a line until it is opened, then every side of it.
private struct EntryRow: View {
    let entry: Entry
    let open: Bool
    /// Whether the date has its own column, as it does one line an entry.
    let dated: Bool
    let asOf: Day
    let pinned: AccountRef?
    let choose: () -> Void
    @Environment(\.journalFit) private var fit
    @Environment(\.journalRuns) private var runs
    @Environment(\.journalAmount) private var amountWidth

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            line
            if open, !entry.sides.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(Array(entry.sides.enumerated()), id: \.offset) { _, side in
                        SideLine(
                            side: side, confirming: entry.waiting == .difference,
                            currency: entry.currency)
                    }
                }
                .padding(.leading, (dated ? JournalFit.date + JournalFit.spacing : 0) + 20)
                .padding(.top, 6)
            }
        }
        // The one row style's height and hairline, the hairline as wide as the column heads'.
        .padding(.vertical, 7)
        .frame(minHeight: 32)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Palette.line).frame(height: 1).padding(.horizontal, -JournalFit.bleed)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("journal.entry")
    }

    private var line: some View {
        HStack(alignment: .firstTextBaseline, spacing: JournalFit.spacing) {
            if dated {
                Text(Figures.day(entry.date, asOf: asOf))
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink2)
                    .monospacedDigit()
                    .lineLimit(1)
                    .frame(width: JournalFit.date, alignment: .leading)
                    .accessibilityIdentifier("journal.date")
            }
            marker
                .frame(width: JournalFit.marker)
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(title)
                        .foregroundStyle(entry.kind == .balance ? Palette.favourable : Palette.ink)
                        .lineLimit(1)
                        .layoutPriority(1)
                        .accessibilityIdentifier("journal.payee")
                    if !entry.narration.isEmpty {
                        Text(entry.narration)
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink3)
                            .lineLimit(1)
                    }
                }
                // What the columns would say, under the payee where the list is too narrow;
                // opened, the sides below say it.
                if !open {
                    if !fit.accountsColumn, showsAccounts {
                        AccountsCell(accounts: entry.accounts, pinned: pinned)
                            .font(.system(size: 12))
                    }
                    if !fit.categoryColumn {
                        CategoryCell(entry: entry, pinned: pinned, open: choose)
                            .font(.system(size: 12))
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if fit.accountsColumn, pinned == nil, entry.isOwnTransfer, fit.categoryColumn {
                AccountsCell(accounts: entry.accounts, pinned: pinned)
                    .frame(
                        width: JournalFit.accounts(pinned: false) + JournalFit.spacing + JournalFit.category,
                        alignment: .leading)
                    .help("A transfer between your own accounts")
            } else {
                if fit.accountsColumn, pinned == nil {
                    AccountsCell(accounts: entry.accounts, pinned: pinned)
                        .frame(width: JournalFit.accounts(pinned: false), alignment: .leading)
                }
                if fit.categoryColumn {
                    CategoryCell(entry: entry, pinned: pinned, open: choose)
                        .frame(width: JournalFit.category, alignment: .leading)
                }
            }
            Text(amount)
                .monospacedDigit()
                .foregroundStyle(amountColour)
                .frame(width: amountWidth, alignment: .trailing)
                .accessibilityIdentifier("journal.amount")
            if runs {
                // Blank on a day nobody holds, or before a carried account's running balance
                // starts, never a figure made up for it; a check's is always what it found.
                Text(shownBalance.map { Figures.amount($0, signed: false) } ?? "")
                    .monospacedDigit()
                    .foregroundStyle(Palette.ink2)
                    .frame(width: JournalFit.balance, alignment: .trailing)
                    .help("What the account held after this")
                    .accessibilityLabel(shownBalance.map { "Balance \(Figures.amount($0, signed: false))" } ?? "No balance told")
                    .accessibilityIdentifier("journal.balance")
            }
        }
        .font(.system(size: 13))
    }

    /// What the account held after this: for a check, the balance it found, which is its
    /// figure, as it moves nothing.
    private var shownBalance: Money? {
        entry.balance ?? (entry.movesMoney ? nil : entry.amount)
    }

    /// Whether the accounts cell says anything: on an account's own page, never, as a
    /// transfer's other side is said where its category would be.
    private var showsAccounts: Bool {
        pinned == nil && !entry.accounts.isEmpty
    }

    @ViewBuilder
    private var marker: some View {
        if entry.unreviewed {
            Circle()
                .fill(Palette.warning)
                .frame(width: 7, height: 7)
                .help("Not reviewed yet")
                .accessibilityLabel("Not reviewed yet")
        } else if entry.kind == .balance {
            Image(systemName: "checkmark")
                .font(.system(size: 10, weight: .bold))
                .foregroundStyle(Palette.favourable)
                .accessibilityHidden(true)
        } else {
            Color.clear.frame(width: 7, height: 7)
        }
    }

    private var title: String {
        guard entry.kind == .balance else { return entry.payee }
        switch entry.checked {
        case .bank: return "Balance matches bank"
        case .brokerage: return "Holdings match brokerage"
        case .books, nil: return "Balance check passed"
        // A member's word of what it held; who counted it is not told.
        case .count: return "Counted"
        }
    }

    private var amount: String {
        // On an account's own page, a transfer between two of the viewer's accounts is money
        // out of this one or into it, as its running balance steps.
        if let pinned, entry.isOwnTransfer, let moved = entry.moved(on: pinned) {
            return Figures.amount(moved, in: entry.currency)
        }
        return switch entry.kind {
        // A check moves nothing: what it found is a balance, in the Balance column, or said
        // where its category would be.
        case .balance: ""
        case .transfer where entry.isOwnTransfer:
            Figures.amount(entry.amount, in: entry.currency, signed: false)
        // Opened from a statement's line, the part of a split row that line adds up.
        default: Figures.amount(entry.part ?? entry.amount, in: entry.currency)
        }
    }

    /// Money in is favourable. On an account's own page every row is money into that account
    /// or out of it, a move between one's own accounts too, so each is coloured by which; on the
    /// whole journal, such a move is neither, and a check never is.
    private var amountColour: Color {
        if entry.kind == .balance { return Palette.ink2 }
        if let pinned {
            let moved = entry.moved(on: pinned) ?? entry.amount
            return moved.amount > 0 ? Palette.favourable : Palette.ink
        }
        if entry.isOwnTransfer { return Palette.ink2 }
        return entry.amount.amount > 0 ? Palette.favourable : Palette.ink
    }
}

/// The accounts an entry moved: one, or a transfer's from and to.
private struct AccountsCell: View {
    let accounts: [AccountRef]
    let pinned: AccountRef?

    var body: some View {
        HStack(spacing: 4) {
            ForEach(Array(accounts.enumerated()), id: \.element.id) { index, account in
                if index > 0 {
                    Text("→").foregroundStyle(Palette.ink3).accessibilityLabel("to")
                }
                AccountLink(account: account)
            }
        }
        .lineLimit(1)
    }
}

/// An entry's category, which opens the journal narrowed to it, or what it is instead: on an
/// account's own page, a transfer's other side; for a split, how many categories, which opens
/// its sides.
private struct CategoryCell: View {
    let entry: Entry
    let pinned: AccountRef?
    let open: () -> Void
    /// Whether a Balance column beside it says what a check found.
    @Environment(\.journalRuns) private var runs

    var body: some View {
        HStack(spacing: 4) {
            if let category = entry.category {
                CategoryLink(category: category, chip: true)
                if entry.suggested {
                    // Why it is suggested so, as Review says it, for the member who reviews it.
                    Text("suggested")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.warning)
                        .help(entry.reason ?? "Suggested by Hearth, not reviewed yet")
                }
            } else if let other {
                Text(other.from ? "From" : "To").foregroundStyle(Palette.ink3)
                AccountLink(account: other.account)
            } else if entry.kind == .transaction, entry.waiting == nil {
                ClickThrough(text: split, action: open)
                    .help("Show its sides")
            } else {
                Text(words)
                    .foregroundStyle(entry.waiting != nil ? Palette.warning : Palette.ink2)
            }
        }
        .lineLimit(1)
    }

    /// On an account's own page, the other account a transfer moved money from or to.
    private var other: (account: AccountRef, from: Bool)? {
        guard let pinned, entry.accounts.count > 1,
            let index = entry.accounts.firstIndex(where: { $0.id != pinned.id })
        else { return nil }
        return (entry.accounts[index], index == 0)
    }

    private var split: String {
        let parts = entry.sides.filter { $0.category != nil }.count
        // An entry with no category at all, as a pad's balance adjustment is, splits nothing.
        return parts == 0 ? "Adjustment" : "Split across \(parts)"
    }

    private var words: String {
        if let check = entry.checkWords(balanceShown: runs) { return check }
        return switch (entry.kind, entry.waiting) {
        case (.balance, _): ""
        case (_, .difference): "To confirm in Review"
        case (_, .category): "Uncategorized"
        case (_, .transfer): "Transfer, other side not found"
        case (.transfer, nil): "Transfer"
        case (.transaction, nil): split
        }
    }
}

/// One side of an opened entry: which way its money went, "From Salary 7,200.00", or in the
/// ledger's signs, as `SideWording.chosen` says.
private struct SideLine: View {
    let side: Side
    /// Whether the entry is what a balance and the books disagree by, whose waiting side is
    /// confirmed in Review rather than placed in a category.
    var confirming = false
    /// Its entry's own currency, where that is not the journal's (`Entry.currency`).
    var currency: String? = nil
    @Environment(\.journalRuns) private var runs
    @Environment(\.journalAmount) private var amountWidth

    var body: some View {
        HStack(spacing: 8) {
            if SideWording.chosen == .direction {
                Text(side.way == .from ? "From" : "To")
                    .foregroundStyle(Palette.ink3)
                    .frame(width: 34, alignment: .leading)
            }
            Group {
                if let account = side.account {
                    AccountLink(account: account)
                } else if let category = side.category {
                    CategoryLink(category: category)
                } else if side.waiting {
                    Text(confirming ? "To confirm in Review" : "Uncategorized").foregroundStyle(Palette.warning)
                } else {
                    Text("Another account").foregroundStyle(Palette.ink2)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Text(
                SideWording.chosen == .direction
                    ? Figures.amount(side.moved, in: currency, signed: false)
                    : Figures.amount(side.amount, in: currency))
                .monospacedDigit()
                .foregroundStyle(Palette.ink2)
                .frame(width: amountWidth, alignment: .trailing)
        }
        .font(.system(size: 12))
        // Its amount under the entry's, never under the running balance beside it.
        .padding(.trailing, runs ? JournalFit.spacing + JournalFit.balance : 0)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("journal.side")
    }
}

/// An account's name, which opens the account.
struct AccountLink: View {
    let account: AccountRef
    @Environment(Navigator.self) private var navigator

    var body: some View {
        ClickThrough(text: account.name) { navigator.open(account) }
            .accessibilityIdentifier("link.account.\(account.name)")
    }
}

/// A category's name, which opens the journal narrowed to it; in a list's row, drawn as the one
/// category chip (`CategoryChip`).
struct CategoryLink: View {
    let category: CategoryRef
    var chip = false
    @Environment(Navigator.self) private var navigator

    var body: some View {
        Group {
            if chip {
                ClickThrough(text: category.label) { navigator.show(category) }
                    .font(.system(size: 12))
                    .padding(.horizontal, 8)
                    .frame(height: 20)
                    .background(RoundedRectangle(cornerRadius: 5).fill(Palette.sunk))
            } else {
                ClickThrough(text: category.label) { navigator.show(category) }
            }
        }
        // Its own name, never where the ledger keeps it.
        .help("Show every row in \(category.label)")
        .accessibilityIdentifier("link.category.\(category.label)")
    }
}

/// Text that takes you somewhere: quiet until the pointer is over it, then the accent, as
/// blue is kept for what can be acted on.
struct ClickThrough: View {
    let text: String
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            Text(text)
                .underline(hovering)
                .foregroundStyle(hovering ? Palette.accent : Palette.ink2)
                .lineLimit(1)
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .pointerStyle(.link)
    }
}

/// The period the journal covers: this year so far, a year, a month, or any range.
struct PeriodMenu: View {
    let model: JournalModel
    @State private var choosingRange = false

    var body: some View {
        ScopeMenu(symbol: "calendar", text: model.filter.period.label(asOf: asOf), identifier: "journal.period") {
            Button("This year so far") { choose(.yearToDate) }
            Section("Year") {
                ForEach(0..<3, id: \.self) { back in
                    Button(String(asOf.year - back)) { choose(.year(asOf.year - back)) }
                }
            }
            Section("Month") {
                ForEach(months, id: \.self) { month in
                    Button(JournalFilter.Period.month(year: month.year, month: month.month).label(asOf: asOf)) {
                        choose(.month(year: month.year, month: month.month))
                    }
                }
            }
            Divider()
            Button("Custom Range…") { choosingRange = true }
        }
        .help("Period: \(model.filter.period.label(asOf: asOf))")
        .popover(isPresented: $choosingRange, arrowEdge: .bottom) {
            RangePicker(asOf: asOf) { from, to in
                choosingRange = false
                choose(.range(from: from, to: to))
            }
        }
    }

    private var asOf: Day { model.header?.asOf ?? Day(Date()) }

    /// The last twelve months, newest first.
    private var months: [Day] {
        (0..<12).map { back in
            let index = asOf.year * 12 + (asOf.month - 1) - back
            return Day(year: index / 12, month: index % 12 + 1, day: 1)
        }
    }

    private func choose(_ period: JournalFilter.Period) {
        var filter = model.filter
        filter.period = period
        Task { await model.apply(filter) }
    }
}

/// Two days, both included.
private struct RangePicker: View {
    let asOf: Day
    let pick: (Day, Day) -> Void
    @State private var from = Date()
    @State private var to = Date()

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            DatePicker("From", selection: $from, displayedComponents: .date)
            DatePicker("To", selection: $to, displayedComponents: .date)
            HStack {
                Spacer()
                Button("Show") { pick(Day(from), Day(to)) }
                    .buttonStyle(PrimaryButtonStyle())
                    .keyboardShortcut(.defaultAction)
            }
        }
        .datePickerStyle(.field)
        .font(.system(size: 13))
        .padding(16)
        .frame(width: 260)
        .onAppear {
            to = asOf.date()
            from = Day(year: asOf.year, month: asOf.month, day: 1).date()
        }
    }
}

/// The account the journal is narrowed to, or all of them.
private struct AccountMenu: View {
    let model: JournalModel
    let accounts: Accounts
    /// Its icon alone, where the window is narrow.
    var compact = false

    var body: some View {
        Menu {
            Button("All Accounts") { choose(nil) }
            ForEach(accounts.groups) { group in
                let open = group.accounts.filter(\.transactions)
                if !open.isEmpty {
                    Section(group.name) {
                        ForEach(open) { account in
                            Button(account.name) { choose(AccountRef(id: account.id, name: account.name)) }
                        }
                    }
                }
            }
        } label: {
            if compact {
                Label(model.filter.account?.name ?? "All accounts", systemImage: "building.columns")
                    .labelStyle(.iconOnly)
            } else {
                Label(model.filter.account?.name ?? "All accounts", systemImage: "building.columns")
                    .labelStyle(.titleAndIcon)
            }
        }
        .help("Account: \(model.filter.account?.name ?? "All accounts")")
        .accessibilityIdentifier("journal.account")
    }

    private func choose(_ account: AccountRef?) {
        var filter = model.filter
        filter.account = account
        Task { await model.apply(filter) }
    }
}

/// A row of the journal nobody has checked, as Review shows it, decided from here, and its
/// words and split changed in the editor (Command-E).
private struct ReviewInspector: View {
    let desk: Desk
    let id: String
    /// The row's id in the editor, when the person may change it.
    let edit: String?
    let open: () -> Void
    @State private var chosen: Destination?
    @State private var choosing = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if edit != nil {
                HStack {
                    Spacer()
                    Button("Edit Details…", action: open)
                        .buttonStyle(QuietButtonStyle())
                        .help("Change its words, or split it (Command-E)")
                        .accessibilityIdentifier("review.edit")
                }
                .padding(.horizontal, 20)
                .padding(.top, 14)
            }
            RowDetail(desk: desk, id: id, shown: nil, chosen: $chosen, choosing: $choosing, inQueue: false)
        }
        .background(Palette.surface)
    }
}
