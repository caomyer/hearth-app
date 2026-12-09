import AppKit
import HearthKit
import SwiftUI

/// Every account the viewer may see: where the ledger keeps it, when it was last brought up to
/// date, its balance to the cent, and whether that agrees with its bank.
struct AccountsView: View {
    let model: ScreenModel<Accounts>

    var body: some View {
        ScreenFrame {
            // Balances are as of today, whatever period another screen is on.
            ScopeBar(
                whose: .narrows(model.content?.whose),
                say: model.content.map { "Balances as of \(Figures.day($0.asOf))" }
            ) {
                ScopeGreyed(symbol: "calendar", text: "As of today")
                    .help("Every balance here is as of today.")
                    .accessibilityIdentifier("scope.period")
            }
        } content: {
            content
                .footnote(sentences: model.content.map(Self.footnote) ?? [])
        }
    }

    /// When the balances are of, which may give way, then what the total leaves out, which
    /// never does.
    private static func footnote(_ accounts: Accounts) -> [FootnoteSentence] {
        var said = [
            FootnoteSentence(
                "Balances as of \(Figures.moment(accounts.computedAt)).", .asOf, identifier: "accounts.asOf", startsLine: true)
        ]
        if let left = AccountsWords.leavesOut(accounts.total) {
            said.append(FootnoteSentence(left, .caveat, identifier: "accounts.leavesOut", startsLine: true))
        }
        return said
    }

    @ViewBuilder
    private var content: some View {
        switch model.state {
        case .starting, .loading:
            Waiting(text: "Working out the books", identifier: "accounts.loading")
        case .signedOut:
            Color.clear
        case .failed(let summary):
            Unavailable(title: "The books could not be worked out", detail: summary)
        case .missing:
            Unavailable(title: "Nothing to show", detail: "There are no accounts for you here.")
        case .stopped:
            Unavailable(title: "Hearth's engine stopped", detail: "Quit hearth and open it again.")
        case .ready(let accounts):
            if accounts.groups.isEmpty {
                NoAccountsYet()
            } else {
                AccountList(accounts: accounts)
            }
        }
    }
}

/// No account in the books yet: where one comes from, a bank connected or an account kept by
/// hand, offered here as the head of the list offers them, so an empty household is no dead end.
private struct NoAccountsYet: View {
    @Environment(Navigator.self) private var navigator
    @Environment(Session.self) private var session

    var body: some View {
        VStack(spacing: 6) {
            Text("No accounts yet").font(.title3.weight(.semibold)).foregroundStyle(Palette.ink)
            Text("Accounts appear once one is in the books.").foregroundStyle(Palette.ink2)
            HStack(spacing: 8) {
                Button { navigator.byHand = .name } label: {
                    Label("Add an account by hand", systemImage: "plus")
                }
                .buttonStyle(SmallButtonStyle())
                .help("Add an account hearth does not see, such as cash or a loan between family, to keep by hand")
                .accessibilityIdentifier("accounts.name")
                ConnectButton(session: session, style: SmallPrimaryButtonStyle(), identifier: "accounts.connect")
            }
            .padding(.top, 12)
            if let claiming = navigator.desk.claiming {
                UnclaimedLine(claiming: claiming, gap: (.top, 20))
                    .frame(maxWidth: 620)
            }
        }
        .multilineTextAlignment(.center)
        .padding(40)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("unavailable")
    }
}

/// Every account the viewer may see, as the ledger nests them under the app's kinds, built for
/// a household of a hundred accounts and more: an outline, the Mac's own, whose groups and
/// parents open and close, each with what is beneath it where the engine says so; closed and
/// empty accounts left out until asked for; and a filter that narrows it as it is typed. Its
/// selection, its keys and what accessibility reads of it are the outline's (`ListKey`,
/// `SidebarKeys`): Right and Left open and close a row, and Left on a closed row at the top
/// gives the keyboard back to the sidebar.
private struct AccountList: View {
    let accounts: Accounts
    @Environment(Navigator.self) private var navigator
    @Environment(Session.self) private var session
    /// The row chosen, by its key (`AccountTree.key`), which Return opens.
    @State private var chosen: String?
    @State private var filter = ""
    @State private var showsQuiet = false
    @FocusState private var filtering: Bool
    /// Asks the outline to bring the chosen row into view, as Back returns to it.
    @State private var reveal = 0
    /// Whether the outline has been drawn once, closed, and so may be opened as asked
    /// (`openOnceDrawn`).
    @State private var drawn = false
    /// Whether its scroll bar takes room of its own (`ScrollerShown`).
    @State private var scrolls = false
    /// The rows the outline is saying it closed, in one pass (`close`).
    @State private var closing = Closing()

    private var tree: AccountTree {
        AccountTree(accounts: accounts, closed: closedPlaces, filter: filter, showsQuiet: showsQuiet)
    }

    /// The places closed, as remembered for the household; a debug build asked to open with
    /// every parent closed closes them all, and remembers none of it (`AccountsLaunch`).
    private var closedPlaces: Set<String> {
        guard AccountsLaunch.collapsed else { return navigator.desk.closedPlaces }
        func parents(_ nodes: [Accounts.Node], in group: String) -> [String] {
            nodes.flatMap { node in
                (node.children.isEmpty ? [] : [AccountTree.key(group: group, place: node.id)])
                    + parents(node.children, in: group)
            }
        }
        return Set(accounts.groups.flatMap { parents($0.tree, in: $0.name) })
    }

    private var narrowed: Bool { !filter.trimmingCharacters(in: .whitespaces).isEmpty }

    var body: some View {
        let tree = tree
        let outline = tree.outline
        VStack(alignment: .leading, spacing: 0) {
            head(tree)
                .padding(.horizontal, FrameMetrics.margin)
                .padding(.top, FrameMetrics.top)
            if outline.isEmpty {
                Text(filter.isEmpty ? "Every account is closed or holds nothing." : "No account matches \u{201C}\(filter)\u{201D}.")
                    .foregroundStyle(Palette.ink3)
                    .padding(.horizontal, 28)
                    .padding(.vertical, 16)
                    .accessibilityIdentifier("accounts.none")
                Spacer(minLength: 0)
            } else {
                table(tree, outline)
            }
            // Its figure ends where the tree's balances do, a few points inside the margin, the
            // outline keeping its cells' own inset there.
            AccountsFoot(accounts: accounts, narrowed: narrowed)
                .padding(.leading, FrameMetrics.margin)
                .padding(.trailing, FrameMetrics.margin - 2)
        }
        .font(.system(size: 13))
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .onAppear {
            if let words = AccountsLaunch.filter { filter = words }
            if AccountsLaunch.showsQuiet { showsQuiet = true }
            // Back on Accounts, on the row it left from, brought into view once it is drawn.
            chosen = navigator.desk.accountsChosen
            openOnceDrawn()
        }
        .onChange(of: chosen) { _, chosen in navigator.desk.accountsChosen = chosen }
    }

    private func table(_ tree: AccountTree, _ outline: [AccountTree.Line]) -> some View {
        let open = Opening(tree: tree, drawn: drawn)
        let shown = open.shown(outline)
        let first = (shown.first { $0.row?.account != nil } ?? shown.first)?.id
        return Table(of: AccountTree.Line.self, selection: $chosen) {
            TableColumn("Account") { line in
                NameCell(line: line, open: { self.open(line) })
            }
            .width(min: 200)
            TableColumn("Whose") { line in
                if let owners = line.row?.account?.owners, !owners.isEmpty {
                    OwnerPill(owners: owners, members: navigator.desk.members)
                }
            }
            .width(Column.whose)
            // When each account was last brought up to date, or in its place what is wrong:
            // a state only where something is.
            TableColumn("Last updated") { line in
                UpdatedCell(line: line, asOf: accounts.asOf, currency: accounts.currency)
            }
            .width(Column.updated)
            TableColumn("Balance") { line in
                BalanceCell(line: line, currency: accounts.currency, narrowed: narrowed)
            }
            .width(Column.balance)
            .alignment(.trailing)
        } rows: {
            ForEach(outline) { line in
                OutlineRows(line: line, isOpen: { key in isOpen(key, open) })
            }
        }
        .alternatingRowBackgrounds(.disabled)
        .quietTableSelection()
        // Return opens the chosen account, or opens or closes the chosen parent; the outline's
        // own Right and Left open and close, and Left from a closed row at the top goes back
        // to the sidebar.
        .background(ListKey(
            keys: [ListKey.returnKey], active: chosen != nil, first: { chosen = first },
            outline: true
        ) { _, row in
            if let row, shown.indices.contains(row) { chosen = shown[row].id }
            if let line = shown.first(where: { $0.id == chosen }) { self.open(line) }
        })
        .background(Reveal(token: reveal, chosen: chosen, row: shown.firstIndex { $0.id == chosen }))
        .background(ScrollerShown(shown: $scrolls))
        .contextMenu(forSelectionType: String.self) { _ in
        } primaryAction: { keys in
            // A double click opens it, as Return does.
            if let key = keys.first, let line = shown.first(where: { $0.id == key }) { self.open(line) }
        }
        // Drawn only once it is open as asked, so no one sees it open.
        .opacity(drawn ? 1 : 0)
        // Its columns end on one margin whether or not a scroll bar takes room beside them,
        // as the journals' do: the table is wider by the bar's room only while it shows.
        .padding(.leading, 8)
        .padding(.trailing, Self.scrollerRoom - (scrolls ? Self.scrollerRoom : 0))
        .frame(minWidth: 320, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
        .accessibilityIdentifier("accounts.tree")
    }

    /// The room a scroll bar takes beside the rows, where scroll bars always show; none where
    /// they float over the rows.
    private static var scrollerRoom: CGFloat {
        NSScroller.preferredScrollerStyle == .legacy
            ? NSScroller.scrollerWidth(for: .regular, scrollerStyle: .legacy) : 0
    }

    /// Which lines the outline shows open: those the tree has open, once it is drawn
    /// (`openOnceDrawn`).
    private struct Opening {
        let tree: AccountTree
        let drawn: Bool
        /// The line each line is beneath, by key; none for a kind.
        let parents: [String: String]

        init(tree: AccountTree, drawn: Bool) {
            self.tree = tree
            self.drawn = drawn
            var parents: [String: String] = [:]
            func walk(_ lines: [AccountTree.Line], under parent: String?) {
                for line in lines {
                    parents[line.id] = parent
                    walk(line.children, under: line.id)
                }
            }
            walk(tree.outline, under: nil)
            self.parents = parents
        }

        func isOpen(_ key: String) -> Bool { drawn && tree.isOpen(key) }

        /// Every line `key` is beneath, nearest first.
        func above(_ key: String) -> [String] {
            var found: [String] = []
            var at = parents[key]
            while let parent = at {
                found.append(parent)
                at = parents[parent]
            }
            return found
        }

        /// Every line it shows, top to bottom: beneath an open one, what it holds.
        func shown(_ lines: [AccountTree.Line]) -> [AccountTree.Line] {
            lines.flatMap { line in [line] + (isOpen(line.id) ? shown(line.children) : []) }
        }
    }

    /// Draws the outline closed, then, in the next pass, open as asked, and brings the chosen
    /// row into view in the pass after: an outline given rows already open as it first draws
    /// them opens some and leaves others closed (Cash and Credit's Avery in the large sample),
    /// where one told to open them once it is drawn opens every one.
    private func openOnceDrawn() {
        drawn = false
        DispatchQueue.main.async {
            drawn = true
            DispatchQueue.main.async { reveal += 1 }
        }
    }

    /// Whether a line is open, as the outline asks and tells: remembered for the household,
    /// and every one open while the tree is narrowed, which opening or closing does not change.
    ///
    /// Opening rows makes AppKit log, once: "Application performed a reentrant operation in its
    /// NSTableView delegate. This warning will become an assert in the future." It is SwiftUI's
    /// Table, not this code: rows added to a Table once it is drawn are measured from within its
    /// own update (`AppKitOutlineTableCoordinator.update` > `NSTableView endUpdates` >
    /// `NSTableRowHeightData _cacheRowSpansInRange:heightProvider:` > `NSLog`), a disclosure
    /// row's children or a flat table's new rows alike, so a statement's tree logs it too once
    /// a row of it is opened. Seen on macOS 27.2.1 (26B131) with Xcode 27.2 (27B52). To check it
    /// again on each update, run this alone as an app and watch what it prints:
    ///
    ///     struct Item: Identifiable { let id: Int }
    ///     struct Repro: View {
    ///         @State private var open = false
    ///         var items: [Item] {
    ///             (0..<8).flatMap { n in [Item(id: n * 10)] + (open ? (1..<5).map { Item(id: n * 10 + $0) } : []) }
    ///         }
    ///         var body: some View {
    ///             Table(items) { TableColumn("Item") { Text("\($0.id)") } }
    ///                 .onAppear { DispatchQueue.main.async { open = true } }
    ///         }
    ///     }
    private func isOpen(_ key: String, _ open: Opening) -> Binding<Bool> {
        Binding(
            get: { open.isOpen(key) },
            set: { opened in
                guard !narrowed, !AccountsLaunch.collapsed else { return }
                if opened {
                    navigator.desk.closedPlaces.remove(key)
                } else {
                    close(key, open)
                }
            })
    }

    /// Closes `key`, as the outline says, once the outline is done saying what it closed: closing
    /// a row, the outline says first that everything open beneath it closed too, which would
    /// forget what was open there. Only the rows closed that no row closed with them is beneath
    /// are remembered closed, so a row opened again shows what was open beneath it, as Finder's.
    private func close(_ key: String, _ open: Opening) {
        let first = closing.keys.isEmpty
        closing.keys.insert(key)
        guard first else { return }
        DispatchQueue.main.async {
            let closed = closing.keys
            closing.keys = []
            for each in closed where !open.above(each).contains(where: closed.contains) {
                navigator.desk.closedPlaces.insert(each)
            }
        }
    }

    private func head(_ tree: AccountTree) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            // The headline, what the balances listed add up to, with what can be done here at
            // its right, as the mock heads the screen.
            HStack(alignment: .top, spacing: 12) {
                AccountsHeadline(accounts: accounts)
                Spacer(minLength: 0)
                HStack(spacing: 8) {
                    Button { navigator.byHand = .name } label: {
                        Label("Add an account by hand", systemImage: "plus")
                    }
                    .buttonStyle(SmallButtonStyle())
                    .help("Add an account hearth does not see, such as cash or a loan between family, to keep by hand")
                    .accessibilityIdentifier("accounts.name")
                    ConnectButton(session: session, style: SmallPrimaryButtonStyle(), identifier: "accounts.connect")
                }
                .padding(.top, 18)
            }
            .padding(.bottom, 18)
            if let claiming = navigator.desk.claiming {
                UnclaimedLine(claiming: claiming)
            }
            HStack(spacing: 12) {
                FilterField(text: $filter, focused: $filtering) {
                    // Down, from the filter, into the outline, on its first account, which
                    // narrowed is open to it.
                    let lines = tree.outline
                    let all = Opening(tree: tree, drawn: true).shown(lines)
                    chosen = (all.first { $0.row?.account != nil } ?? all.first)?.id
                    navigator.list?.enter()
                } leave: {
                    filter = ""
                    navigator.list?.enter()
                }
                .frame(minWidth: 120, idealWidth: 220, maxWidth: 220)
                Spacer(minLength: 0)
                QuietToggle(count: tree.quietCount, shows: $showsQuiet)
            }
            if narrowed {
                Text("Totals are of everything, not only what is shown.")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .padding(.top, 6)
                    .accessibilityIdentifier("accounts.filterNote")
            }
            // Command-F puts the keyboard in the filter, wherever it is on the screen.
            Button("Filter accounts") { filtering = true }
                .keyboardShortcut("f", modifiers: .command)
                .opacity(0)
                .frame(width: 0, height: 0)
                .accessibilityHidden(true)
            Color.clear.frame(height: 10)
        }
    }

    /// The account kept at the line, or, for a group or a parent only, it opened or closed.
    private func open(_ line: AccountTree.Line) {
        if let account = line.row?.account {
            navigator.open(AccountRef(id: account.id, name: account.name))
            return
        }
        guard !line.children.isEmpty, !narrowed, !AccountsLaunch.collapsed else { return }
        if navigator.desk.closedPlaces.contains(line.id) {
            navigator.desk.closedPlaces.remove(line.id)
        } else {
            navigator.desk.closedPlaces.insert(line.id)
        }
    }
}

/// The rows an outline is saying it closed, held across its calls in one pass and never
/// drawn from.
private final class Closing {
    var keys: Set<String> = []
}

/// A line of the outline, and, beneath it, what it holds: one the outline opens and closes,
/// where anything is beneath it.
private struct OutlineRows: TableRowContent {
    let line: AccountTree.Line
    let isOpen: (String) -> Binding<Bool>

    @TableRowBuilder<AccountTree.Line>
    var tableRowBody: some TableRowContent<AccountTree.Line> {
        // One or the other: a table's rows have no `else`.
        if line.children.isEmpty {
            TableRow(line)
        }
        if !line.children.isEmpty {
            DisclosureTableRow(line, isExpanded: isOpen(line.id)) {
                ForEach(line.children) { child in
                    OutlineRows(line: child, isOpen: isOpen)
                }
            }
        }
    }
}

/// Brings the outline's chosen row into view whenever `token` changes, as Back returns to the
/// row it left from, far down a long tree, and keeps it in view while the outline is laid out
/// (`Revealing`): each change of the outline's rows or of the room it has asks again, until the
/// person scrolls or chooses another row.
private struct Reveal: NSViewRepresentable {
    /// Asks once for each time it is new.
    let token: Int
    /// The chosen row's key, which the reveal stands on.
    let chosen: String?
    /// The chosen row's place among the rows the outline shows, worked out from the tree, not
    /// from the outline's own selection, which it may not have taken yet.
    let row: Int?

    /// Scrolls `table` so `row` is in the middle of what shows, or as near it as the rows
    /// allow: well inside the view, never cut at its edge, as Back returns a person to it.
    @MainActor
    static func center(_ row: Int, of table: NSTableView) {
        guard let clip = table.enclosingScrollView?.contentView else {
            table.scrollRowToVisible(row)
            return
        }
        let y = Centring.offset(
            rowMidY: table.rect(ofRow: row).midY, rowsHeight: table.frame.height,
            viewHeight: clip.bounds.height, insetTop: clip.contentInsets.top,
            insetBottom: clip.contentInsets.bottom)
        clip.scroll(to: NSPoint(x: clip.bounds.origin.x, y: y))
        table.enclosingScrollView?.reflectScrolledClipView(clip)
    }

    func makeNSView(context: Context) -> RevealView { RevealView() }

    func updateNSView(_ view: RevealView, context: Context) {
        view.ask(token: token, chosen: chosen, row: row)
    }

    static func dismantleNSView(_ view: RevealView, coordinator: ()) {
        view.stopWatching()
    }
}

/// What `Reveal` draws: nothing, behind the outline, watching it. It asks to bring the row
/// into view whenever something that could make that possible, or undo it, happens: the ask
/// itself, this view placed beside the outline, the outline's rows changing its height, the
/// room it is shown in changing, or its being scrolled; never after a wait.
final class RevealView: NSView {
    private var revealing = Revealing()
    private weak var table: NSTableView?
    private var watching: [NSObjectProtocol] = []
    /// Where this view last scrolled the outline to, how tall its rows were then and how much
    /// of them showed: a scroll anywhere else, over the same rows in the same room, is the
    /// person's own.
    private var scrolled: (to: NSPoint, rowsHeight: CGFloat, shown: NSSize)?
    /// True while this view scrolls the outline itself.
    private var isScrolling = false

    func ask(token: Int, chosen: String?, row: Int?) {
        let asked = revealing.token
        revealing.ask(token: token, chosen: chosen, row: row)
        if revealing.token != asked { scrolled = nil }
        bringIntoView()
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        if window == nil { stopWatching() } else { bringIntoView() }
    }

    override func setFrameSize(_ size: NSSize) {
        super.setFrameSize(size)
        bringIntoView()
    }

    override func setFrameOrigin(_ origin: NSPoint) {
        super.setFrameOrigin(origin)
        bringIntoView()
    }

    func stopWatching() {
        watching.forEach(NotificationCenter.default.removeObserver)
        watching = []
        table = nil
    }

    /// Finds the outline drawn here and watches its rows' height, the room it has, and where
    /// it is scrolled to.
    private func watch() {
        guard window != nil, let found = tableDrawnHere(), found !== table,
            let scroll = found.enclosingScrollView
        else { return }
        stopWatching()
        table = found
        let clip = scroll.contentView
        found.postsFrameChangedNotifications = true
        clip.postsFrameChangedNotifications = true
        clip.postsBoundsChangedNotifications = true
        let center = NotificationCenter.default
        let laidOut: @Sendable (Notification) -> Void = { [weak self] _ in
            MainActor.assumeIsolated { self?.bringIntoView() }
        }
        watching = [
            center.addObserver(forName: NSView.frameDidChangeNotification, object: found, queue: .main, using: laidOut),
            center.addObserver(forName: NSView.frameDidChangeNotification, object: clip, queue: .main, using: laidOut),
            center.addObserver(forName: NSView.boundsDidChangeNotification, object: clip, queue: .main) {
                [weak self] _ in
                MainActor.assumeIsolated { self?.moved() }
            },
            center.addObserver(forName: NSScrollView.willStartLiveScrollNotification, object: scroll, queue: .main) {
                [weak self] _ in
                MainActor.assumeIsolated { self?.revealing.end() }
            },
        ]
    }

    /// The outline was scrolled: by this view, by the outline settling its rows or its room,
    /// or by the person, whose scroll ends the reveal.
    private func moved() {
        guard !isScrolling, revealing.stands, let table, let clip = table.enclosingScrollView?.contentView else {
            return
        }
        if let scrolled, clip.bounds.origin != scrolled.to, table.frame.height == scrolled.rowsHeight,
            clip.bounds.size == scrolled.shown
        {
            revealing.end()
            return
        }
        bringIntoView()
    }

    private func bringIntoView() {
        guard revealing.stands, !isScrolling else { return }
        watch()
        guard let row = revealing.row, let table, row < table.numberOfRows,
            let clip = table.enclosingScrollView?.contentView
        else { return }
        let rect = table.convert(table.rect(ofRow: row), to: clip)
        let shown = clip.bounds
        guard
            revealing.centres(
                rowTop: rect.minY, rowBottom: rect.maxY, shownTop: shown.minY + clip.contentInsets.top,
                shownBottom: shown.maxY - clip.contentInsets.bottom)
        else { return }
        isScrolling = true
        Reveal.center(row, of: table)
        isScrolling = false
        scrolled = (clip.bounds.origin, table.frame.height, clip.bounds.size)
    }
}

/// The columns' widths, as at the snapshots accepted for the tree.
private enum Column {
    static let whose: CGFloat = 96
    static let updated: CGFloat = 140
    static let balance: CGFloat = 120
}

private enum Subtotal {
    static func text(_ total: Accounts.Subtotal, currency: String) -> String {
        let text = Figures.cents(total.value, currency: currency)
        return total.isFloor ? "at least \(text)" : text
    }
}

/// A line's name: a group's, as a kind of account is headed; a parent's, folded where one
/// place holds one other; an account's, with whose it is and where, which opens it.
private struct NameCell: View {
    let line: AccountTree.Line
    let open: () -> Void

    var body: some View {
        switch line.kind {
        case .group(let group):
            Text(group.name)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(Palette.ink)
                .lineLimit(1)
                .accessibilityIdentifier("accounts.group.\(group.name)")
        case .place(let row):
            if let account = row.account {
                Button(action: open) { name(row) }
                    .buttonStyle(.plain)
                    .help(row.node.path ?? row.title)
                    .accessibilityIdentifier("accounts.row.\(account.name)")
            } else {
                name(row)
                    .help(row.node.path ?? row.title)
                    .accessibilityElement(children: .combine)
                    // By its kind as well as its place: a place of one path may be in two kinds.
                    .accessibilityIdentifier("accounts.parent.\(row.group):\(row.node.id)")
            }
        }
    }

    private func name(_ row: AccountTree.Row) -> some View {
        // Where the ledger keeps it, and the rest, beside the name where it fits whole enough
        // to read, and in the row's help wherever it does not.
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 6) {
                title(row)
                if let second = second(row) {
                    Text(second)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        // Judged by the room for a word of it, then given whatever is left.
                        .frame(minWidth: 48, idealWidth: 48, maxWidth: .infinity, alignment: .leading)
                }
            }
            title(row)
        }
    }

    private func title(_ row: AccountTree.Row) -> some View {
        Text(row.title)
            .font(.system(size: 13, weight: row.account == nil ? .medium : .regular))
            .foregroundStyle(row.account?.closed == true ? Palette.ink3 : Palette.ink)
            .lineLimit(1)
            .layoutPriority(1)
    }

    /// What the line says beside the name: where it is. Whose it is is the owner pill's, and
    /// where the ledger keeps it its help, the tree being its hierarchy already.
    private func second(_ row: AccountTree.Row) -> String? {
        row.account.flatMap { AccountsWords.aside($0, under: row.bank) }
    }
}

/// When an account was last brought up to date, or in its place what is wrong with it: a bank
/// to sign in to again, a balance that does not match its bank, one waiting to be confirmed or
/// not known yet; or that it is closed, which is not behind: nothing more is coming.
private struct UpdatedCell: View {
    let line: AccountTree.Line
    let asOf: Day
    let currency: String

    var body: some View {
        if let account = line.row?.account {
            let said = AccountsWords.updated(account, asOf: asOf, currency: currency)
            HStack(spacing: 6) {
                if said.tone == .warning || said.tone == .problem {
                    Circle()
                        .fill(said.tone == .problem ? Palette.unfavourable : Palette.warningLine)
                        .frame(width: 7, height: 7)
                        .accessibilityHidden(true)
                }
                Text(said.text)
                    .foregroundStyle(colour(said.tone))
                    .fontWeight(said.tone == .warning || said.tone == .problem ? .medium : .regular)
                    .lineLimit(1)
            }
            .help(said.help ?? "")
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("accounts.updated")
        }
    }

    private func colour(_ tone: AccountsWords.Tone) -> Color {
        switch tone {
        case .quiet: Palette.ink3
        case .plain: Palette.ink2
        case .warning: Palette.warning
        case .problem: Palette.unfavourable
        }
    }
}

/// An account's balance, or what everything beneath a group or a parent adds up to, as the
/// engine says it; a dash where not every balance beneath is one the viewer is told.
private struct BalanceCell: View {
    let line: AccountTree.Line
    let currency: String
    /// While the tree is narrowed, a total is of more than is shown, and drawn quieter.
    let narrowed: Bool

    var body: some View {
        switch line.kind {
        case .group(let group):
            if let total = group.total {
                Text(Subtotal.text(total, currency: currency))
                    .font(.system(size: 13, weight: .semibold))
                    .monospacedDigit()
                    .foregroundStyle(narrowed ? Palette.ink3 : Palette.ink)
                    .lineLimit(1)
            }
        case .place(let row):
            if let account = row.account, !row.hasChildren {
                Text(account.balanceText(currency: currency) ?? "")
                    .monospacedDigit()
                    .foregroundStyle(account.closed ? Palette.ink3 : Palette.ink)
                    .lineLimit(1)
            } else if let total = row.node.total {
                // A parent: what everything beneath it adds up to, its own account's included.
                Text(Subtotal.text(total, currency: currency))
                    .font(.system(size: 13, weight: .medium))
                    .monospacedDigit()
                    .foregroundStyle(narrowed ? Palette.ink3 : Palette.ink2)
                    .lineLimit(1)
                    .help("What every account beneath \(row.title) holds, together")
            } else if row.hasChildren {
                Text("\u{2013}")
                    .foregroundStyle(Palette.ink3)
                    .help("Not every balance beneath \(row.title) is one you are told, so there is no total")
            }
        }
    }
}

/// The filter over the tree: it narrows as it is typed. Down moves into the tree, Escape
/// clears it and gives the tree the keyboard.
private struct FilterField: View {
    @Binding var text: String
    var focused: FocusState<Bool>.Binding
    let down: () -> Void
    let leave: () -> Void

    var body: some View {
        HStack(spacing: 5) {
            Image(systemName: "line.3.horizontal.decrease")
                .foregroundStyle(Palette.ink3)
                .accessibilityHidden(true)
            TextField("Filter accounts", text: $text)
                .textFieldStyle(.plain)
                .focused(focused)
                .onKeyPress(.downArrow) {
                    down()
                    return .handled
                }
                .onKeyPress(.escape) {
                    leave()
                    return .handled
                }
                .accessibilityIdentifier("accounts.filter")
                // A name or a path is looked for as it is typed, nothing completed or corrected.
                .plainTyping()
            if !text.isEmpty {
                Button {
                    text = ""
                } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(Palette.ink3)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Clear the filter")
            }
        }
        .font(.system(size: 13))
        .padding(.horizontal, 8)
        .frame(height: 26)
        .background(RoundedRectangle(cornerRadius: 6).fill(Palette.surface))
        .overlay(
            RoundedRectangle(cornerRadius: 6)
                .strokeBorder(focused.wrappedValue ? Palette.accent : Palette.control, lineWidth: focused.wrappedValue ? 2 : 1))
        .help("Narrow the accounts to those whose name or ledger path has these words (\u{2318}F)")
    }
}

/// Closed accounts and accounts holding nothing: how many the tree leaves out, and shown on
/// asking.
private struct QuietToggle: View {
    let count: Int
    @Binding var shows: Bool

    var body: some View {
        if count > 0 {
            Toggle(isOn: $shows) {
                Text(count == 1 ? "Show 1 closed or empty" : "Show \(count) closed and empty")
                    .lineLimit(1)
            }
            .toggleStyle(.checkbox)
            .fixedSize()
            .foregroundStyle(Palette.ink2)
            .accessibilityIdentifier("accounts.showQuiet")
        }
    }
}

/// What a balance rests on: glyph, words, and colour last.
struct StandingLine: View {
    let account: Account
    let asOf: Day
    let currency: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 5) {
            Image(systemName: StandingMark.symbol(account.standing))
                .foregroundStyle(StandingMark.colour(account.standing))
                .accessibilityHidden(true)
            Text(account.status(asOf: asOf, currency: currency))
                .foregroundStyle(account.standing == .failed ? Palette.unfavourable : Palette.ink2)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }
}

/// One account's own page: its balance, what that rests on, and its transactions.
struct AccountView: View {
    let screen: AccountScreen
    /// The words its journal is narrowed to, as typed on the scope bar.
    @State private var words = ""

    /// Whether its transactions are the viewer's to see, so its journal is shown.
    private var transactions: Bool { screen.account.content?.account.transactions == true }
    /// Whether it is a brokerage, whose journal may hold nothing but what it holds.
    private var invested: Bool { screen.account.content?.account.kind == "Investments" }
    /// How tall the page is given: where its line over time would have to go under its head
    /// and leave its journal no room, it is left out, so the page never asks the window for
    /// more height than it has.
    @State private var height: CGFloat = .infinity

    var body: some View {
        ScreenFrame {
            // One account already, which no choice of whose money narrows; the engine does
            // not say which choice holds it, and no label is the app's to make up.
            ScopeBar(whose: .fixed(nil)) {
                // The period is its journal's, where its transactions are shown.
                if transactions {
                    PeriodMenu(model: screen.journal)
                } else {
                    ScopeGreyed(symbol: "calendar", text: "As of today")
                        .accessibilityIdentifier("scope.period")
                }
            } extra: {
                // Its journal's search and chips, where Transactions has them and as it has
                // them; none where its journal holds nothing to narrow.
                if transactions, !JournalView.bare(screen.journal, invested: invested) {
                    JournalFilters(model: screen.journal, accounts: nil, text: $words)
                }
            }
        } content: {
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
                .footnote(
                    sentences: (screen.account.content.map(AccountNotes.sentences) ?? [])
                        + (screen.account.content?.account.transactions == true
                            ? JournalSummary.footnote(screen.journal).flatMap {
                                FrameWords.caveats($0.text, identifier: $0.identifier)
                            } : []))
        }
        .task { await screen.account.watch() }
    }

    @ViewBuilder
    private var content: some View {
        switch screen.account.state {
        case .starting, .loading:
            Waiting(text: "Working out the books", identifier: "account.loading")
        case .signedOut:
            Color.clear
        case .failed(let summary):
            Unavailable(title: "The books could not be worked out", detail: summary)
        case .missing:
            Unavailable(title: "Nothing to show", detail: "There is no such account for you here.")
        case .stopped:
            Unavailable(title: "Hearth's engine stopped", detail: "Quit hearth and open it again.")
        case .ready(let page):
            VStack(alignment: .leading, spacing: 0) {
                AccountTop(page: page, short: height < AccountTop.roomForAChartUnder)
                    .padding(.horizontal, FrameMetrics.margin)
                    .padding(.top, FrameMetrics.top)
                    .padding(.bottom, 6)
                if page.account.transactions {
                    JournalView(
                        model: screen.journal, accounts: nil, identifier: "account.journal", text: $words,
                        invested: invested, held: page.held,
                        currency: page.currency)
                } else if let held = page.held {
                    // What a brokerage holds is told with its balance, its trades with its
                    // transactions: a viewer may be shown the one without the other.
                    AccountHeld(account: held, currency: page.currency)
                } else {
                    Divider().overlay(Palette.line).padding(.top, 12)
                    Unavailable(title: "Transactions not shared", detail: "Its transactions are not shared with you.")
                }
            }
        }
    }
}

/// The account's head and, where the books know its balance on more than one day, its line
/// over time: beside the head where the page is wide enough for both, under it where not.
private struct AccountTop: View {
    let page: AccountPage
    /// Whether the page is too short for the line to go under the head.
    var short = false

    /// The least height a page needs for its head, its line under it and some of its journal.
    static let roomForAChartUnder: CGFloat = 620
    /// Nothing until the page says: a head first drawn narrow never asks for more.
    @State private var width: CGFloat = 0

    /// The narrowest the head is given beside the chart, and the chart beside the head.
    private static let head: CGFloat = 300
    private static let chart: CGFloat = 320
    private static let spacing: CGFloat = 32

    var body: some View {
        Group {
            if page.hasLine, let points = page.balances {
                if width >= Self.head + Self.spacing + Self.chart {
                    HStack(alignment: .top, spacing: Self.spacing) {
                        AccountHead(page: page)
                            .frame(minWidth: Self.head, maxWidth: .infinity, alignment: .leading)
                        chart(points, height: 140)
                            .frame(minWidth: Self.chart, maxWidth: 480)
                    }
                } else if short {
                    AccountHead(page: page)
                } else {
                    VStack(alignment: .leading, spacing: 14) {
                        AccountHead(page: page)
                        chart(points, height: 100)
                    }
                }
            } else {
                // As wide as beside a chart at least: measured narrower, its wrapped lines
                // would ask the window for more height than it has.
                AccountHead(page: page)
                    .frame(minWidth: Self.head, maxWidth: .infinity, alignment: .leading)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
    }

    private func chart(_ points: [AccountPage.Point], height: CGFloat) -> some View {
        BalanceChart(points: points, currency: page.currency, asOf: page.asOf, height: height)
    }
}

private struct AccountHead: View {
    let page: AccountPage
    @Environment(Navigator.self) private var navigator
    @Environment(Session.self) private var session

    private var account: Account { page.account }

    /// The bank of the member's own that feeds it and wants a sign-in, where the app can start
    /// one: never the sample's, whose banks are invented.
    private var signingIn: SigningIn? {
        guard session.books == .own, let bank = navigator.desk.sync.banks?.bank(feeding: account.id),
            bank.wantsSignIn
        else { return nil }
        return SigningIn(bank)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Its name, where it is and whose, over its balance, as the mock heads it; where
            // the ledger keeps it is never shown, only offered to its owners to copy.
            HStack(alignment: .center, spacing: 8) {
                Text(account.name)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                    .lineLimit(1)
                    .help(account.ledger.map { "\(account.name), kept in your ledger as \($0)" } ?? account.name)
                    .contextMenu {
                        if let ledger = account.ledger {
                            Button("Copy Its Ledger Name") {
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.setString(ledger, forType: .string)
                            }
                        }
                    }
                    .accessibilityIdentifier("account.name")
                if let about = AccountsWords.eyebrow(account, kept: page.kept != nil) {
                    Text(about)
                        .font(.system(size: 13))
                        .foregroundStyle(Palette.ink2)
                        .lineLimit(1)
                }
                if !account.owners.isEmpty {
                    OwnerPill(owners: account.owners, members: navigator.desk.members)
                }
            }
            Group {
                if let balance = account.balanceText(currency: page.currency) {
                    HeadlineFigure(text: balance)
                        .textSelection(.enabled)
                } else {
                    Text(absence)
                        .font(.system(size: 24, weight: .semibold))
                        .foregroundStyle(Palette.ink2)
                }
            }
            .padding(.top, 2)
            .accessibilityIdentifier("account.balance")
            // Its one comparison, the engine's: what its balance changed by since the month
            // began; nothing where it sends none.
            if account.known != nil, let since = page.changes?.sinceMonthStart {
                let tone = HeadlineComparison.Tone.of(since)
                HStack(spacing: 6) {
                    Text(AccountsWords.change(since, currency: page.currency))
                        .fontWeight(.semibold)
                        .foregroundStyle(tone.colour)
                        .monospacedDigit()
                    Text("since \(FrameWords.monthStart(page.asOf))")
                        .foregroundStyle(Palette.ink2)
                }
                .font(.system(size: 13))
                .padding(.top, 2)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("account.change")
            }
            // What its balance rests on, where a headline says its one comparison.
            Group {
                if let kept = page.kept, let said = ByHandWords.standing(kept, counting: account.counting) {
                    // An account kept by hand stands on what its owner counted.
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Image(systemName: account.counting ? "exclamationmark.circle" : kept.countedOn == nil ? "minus.circle" : "checkmark.circle")
                            .foregroundStyle(account.counting ? Palette.warning : kept.countedOn == nil ? Palette.ink3 : Palette.favourable)
                            .accessibilityHidden(true)
                        Text(said)
                            .foregroundStyle(Palette.ink2)
                            .lineLimit(2)
                            .help(said)
                    }
                    .accessibilityElement(children: .combine)
                } else {
                    StandingLine(account: account, asOf: page.asOf, currency: page.currency)
                }
            }
            .font(.system(size: 13))
            .padding(.top, 2)
            .accessibilityIdentifier("account.standing")
            // What is wrong, on the page it is wrong on: a difference with a count, why a
            // balance is not known or waits to be confirmed, a bank to sign in to again.
            if let kept = page.kept, let waiting = kept.waiting {
                Warning(text: ByHandWords.difference(waiting, currency: kept.currency), identifier: "account.difference")
            }
            if let reason = account.reason {
                Warning(text: reason, identifier: "account.reason")
            }
            if account.closed {
                // A closed account is not behind: nothing more is coming.
                Text("Closed").font(.system(size: 12)).foregroundStyle(Palette.ink3).padding(.top, 4)
            } else if let attention = account.attentionText {
                // Its bank to sign in to again, from here, as from the bank's row in Settings.
                HStack(alignment: .center, spacing: 10) {
                    Warning(text: attention, identifier: "account.attention")
                    if let bank = signingIn {
                        SignInAgainButton(
                            session: session, bank: bank, style: SmallButtonStyle(), identifier: "account.signIn"
                        )
                        .padding(.top, 4)
                    }
                }
            }
            if let kept = page.kept {
                // An account kept by hand is counted and added to here.
                HStack(spacing: 8) {
                    Button("Count it") { navigator.byHand = .count(kept, today: page.asOf) }
                        .buttonStyle(SmallPrimaryButtonStyle())
                        .help("Say what it holds at the end of a day")
                        .accessibilityIdentifier("account.count")
                    Button("Add a transaction") { navigator.byHand = .add(account: kept.id) }
                        .buttonStyle(SmallButtonStyle())
                        .help("Add a transaction to it by hand (Command-N)")
                        .accessibilityIdentifier("account.add")
                }
                .padding(.top, 12)
            }
        }
    }

    /// The big line where a balance is not there to write: what it is instead.
    private var absence: String {
        switch account.standing {
        case .unseen: "Not seen by hearth"
        case .withheld: "Not shared with you"
        case .arriving: "Being brought in"
        default: "Not known yet"
        }
    }
}

/// A line of what is wrong with an account, under its balance: two lines at most, its whole in
/// its help, so the page never asks the window for more height than it has.
private struct Warning: View {
    let text: String
    let identifier: String

    var body: some View {
        Text(text)
            .font(.system(size: 12))
            .foregroundStyle(Palette.warning)
            .lineLimit(2)
            .help(text)
            .padding(.top, 4)
            .accessibilityIdentifier(identifier)
    }
}

/// What an account's page says of its history in its footnote, each one fact or two to a
/// line: when it was last updated, what of its running balance rests on rows nobody has
/// reviewed, how far its history reaches; then what its history cannot say.
enum AccountNotes {
    /// The notes as sentences, each told what it is (`FootnoteSentence.Kind`): when it was
    /// last updated gives way first, then how far its history reaches and where its running
    /// balance starts; what rests on rows nobody reviewed and what its history cannot say never
    /// do. Each line's sentences share its identifier, so the line is known by it whichever
    /// gives way.
    static func sentences(_ page: AccountPage) -> [FootnoteSentence] {
        let account = page.account
        func day(_ day: Day) -> String { Figures.day(day, asOf: Day(year: 0, month: 1, day: 1)) }
        var first: [(String, FootnoteSentence.Kind)] = []
        if let fresh = account.freshness(asOf: page.asOf) { first.append((sentence(fresh), .asOf)) }
        if let review = page.reviewNote() { first.append((sentence(review), .caveat)) }
        if let from = page.history.first?.from { first.append(("History since \(day(from)).", .explains)) }
        var second: [(String, FootnoteSentence.Kind)] = []
        if let held = page.heldBack {
            second.append((
                "Its imported ledger holds an entry on it dated ahead, on \(day(held.from)), so hearth brings in its bank's transactions only from then. Until then its data ends on \(day(held.through)), and the months since read as incomplete.",
                .caveat))
        }
        if let start = page.runningStart() { second.append((sentence(start), .explains)) }
        if let unseen = page.unseen {
            second.append((
                "Neither the imported ledger nor its bank holds what moved from \(day(unseen.from)) to \(day(unseen.to)), so those months read as incomplete, and what moved then is part of its difference with its bank.",
                .caveat))
        }
        func line(_ said: [(String, FootnoteSentence.Kind)], _ identifier: String) -> [FootnoteSentence] {
            said.enumerated().map { index, part in
                FootnoteSentence(part.0, part.1, identifier: identifier, startsLine: index == 0)
            }
        }
        return line(first, "account.notes") + line(second, "account.history.notes")
    }

    /// A note as a sentence, ending in its full stop.
    private static func sentence(_ note: String) -> String {
        note.hasSuffix(".") ? note : note + "."
    }
}
