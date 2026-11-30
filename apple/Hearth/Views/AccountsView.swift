import AppKit
import HearthKit
import SwiftUI

/// The Transactions screen: the whole journal, as the viewer may see it.
struct TransactionsView: View {
    let model: JournalModel
    let accounts: Accounts?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Transactions")
                .font(.system(size: 22, weight: .semibold))
                .foregroundStyle(Palette.ink)
                .padding(.horizontal, 28)
                .padding(.top, 24)
            JournalView(model: model, accounts: accounts, identifier: "transactions")
        }
    }
}

/// Every account the viewer may see: where the ledger keeps it, when it was last brought up to
/// date, its balance to the cent, and whether that agrees with its bank.
struct AccountsView: View {
    let model: ScreenModel<Accounts>

    var body: some View {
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
            Unavailable(title: "Hearth's engine stopped", detail: "Quit Hearth and open it again.")
        case .ready(let accounts):
            if accounts.groups.isEmpty {
                Unavailable(title: "No accounts yet", detail: "Accounts appear once one is in the books.")
            } else {
                AccountList(accounts: accounts)
            }
        }
    }
}

/// Every account the viewer may see, as the ledger nests them under the app's kinds, built for
/// a household of a hundred accounts and more: parents that open and close, each with what is
/// beneath it where the engine says so; closed and empty accounts left out until asked for; a
/// filter that narrows the tree as it is typed; and the keys of an outline on the Mac.
private struct AccountList: View {
    let accounts: Accounts
    @Environment(Navigator.self) private var navigator
    /// The row the keys have chosen, by its key (`AccountTree.key`), which Return opens.
    @State private var chosen: String?
    @State private var filter = ""
    @State private var showsQuiet = false
    @FocusState private var focused: Bool
    @FocusState private var filtering: Bool
    /// Whether the tree is longer than the window, so a scroll bar may take its own room.
    @State private var scrolls = false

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

    var body: some View {
        let tree = tree
        ScrollViewReader { scroller in
            ScrollView {
                // The heading and the filter scroll away; the column heads stay over the
                // columns as the tree scrolls under them. Heading, heads and rows share one
                // width, the page's between its margins, whatever the rows hold.
                LazyVStack(alignment: .leading, spacing: 0, pinnedViews: [.sectionHeaders]) {
                    head(tree)
                    Section {
                        lines(tree)
                    } header: {
                        ColumnHeads().background(Palette.surface)
                    }
                }
                .padding(.leading, 28)
                .padding(.trailing, scrolls ? Self.beside : 28)
                .padding(.top, 24)
                .padding(.bottom, 24)
            }
            // A scroll bar that takes its own room, where scroll bars always show, is there only
            // while the tree is longer than the window; the margin gives it its room then, so
            // the table's right edge stays where it is whether the tree scrolls or not.
            .onScrollGeometryChange(for: Bool.self) { geometry in
                geometry.contentSize.height > geometry.containerSize.height + 0.5
            } action: { _, scrolls in
                self.scrolls = scrolls
            }
            .onChange(of: chosen) { _, chosen in
                navigator.desk.accountsChosen = chosen
                guard let chosen else { return }
                scroller.scrollTo(chosen)
            }
            .task {
                // Back on Accounts, on the row it left from, scrolled to as it was left.
                guard let left = navigator.desk.accountsChosen else { return }
                chosen = left
                try? await Task.sleep(for: .milliseconds(50))
                scroller.scrollTo(left, anchor: .center)
            }
        }
        .font(.system(size: 13))
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        // The list has the keyboard once it is in, as a list on the Mac does, unless the
        // person is arrowing through the sidebar, which keeps it (`Navigator.keepsSidebar`).
        .onAppear {
            if let words = AccountsLaunch.filter { filter = words }
            if AccountsLaunch.showsQuiet { showsQuiet = true }
            if !navigator.keepsSidebar { focused = true }
            navigator.shown(screenList)
        }
        .onChange(of: tree.rows.map(\.id)) { _, ids in
            if let chosen, !ids.contains(chosen) { self.chosen = nil }
            navigator.shown(screenList)
        }
        .onDisappear { navigator.gone(Self.owner) }
    }

    /// The tree's lines, which hold the keyboard: the filter above them is apart from them, so
    /// a key typed in it is the field's alone.
    private func lines(_ tree: AccountTree) -> some View {
        let narrowed = !filter.trimmingCharacters(in: .whitespaces).isEmpty
        return VStack(alignment: .leading, spacing: 0) {
            ForEach(tree.sections) { section in
                GroupHead(group: section.group, currency: accounts.currency, narrowed: narrowed)
                ForEach(section.rows) { row in
                    TreeLine(
                        row: row, asOf: accounts.asOf, currency: accounts.currency,
                        chosen: focused && chosen == row.id, narrowed: narrowed,
                        toggle: { toggle(row) }, open: { open(row) }
                    )
                    .id(row.id)
                }
            }
            if tree.sections.isEmpty {
                Text(filter.isEmpty ? "Every account is closed or holds nothing." : "No account matches \u{201C}\(filter)\u{201D}.")
                    .foregroundStyle(Palette.ink3)
                    .padding(.vertical, 16)
                    .accessibilityIdentifier("accounts.none")
            }
        }
        // The arrows choose a row, Right and Left open and close a parent, and Return opens
        // the account, as in an outline on the Mac.
        .focusable()
        .focused($focused)
        .focusEffectDisabled()
        .onKeyPress(.downArrow) { choose(tree.step(1, from: chosen)) }
        .onKeyPress(.upArrow) { choose(tree.step(-1, from: chosen)) }
        .onKeyPress(.rightArrow) { act(tree.right(from: chosen)) }
        // Left closes the chosen parent, then goes up to its parent, and from the top of a
        // group gives the keyboard back to the sidebar.
        .onKeyPress(.leftArrow) { act(tree.left(from: chosen)) }
        .onKeyPress(keys: [.tab]) { press in press.modifiers == .shift ? toSidebar() : .ignored }
        .onKeyPress(.return) {
            guard let row = tree.rows.first(where: { $0.id == chosen }) else { return .ignored }
            open(row)
            return .handled
        }
        .onKeyPress(keys: ["f"]) { press in
            guard press.modifiers == .command else { return .ignored }
            filtering = true
            return .handled
        }
        // No identifier here: one on a container that is no accessibility element of its own
        // is every element's within it, and would take the place of each row's.
    }

    private func head(_ tree: AccountTree) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Accounts")
                .font(.system(size: 22, weight: .semibold))
                .foregroundStyle(Palette.ink)
                .padding(.bottom, 4)
            Text("Each account says when it was last updated and whether its balance agrees with its bank.")
                .foregroundStyle(Palette.ink2)
                .padding(.bottom, 14)
            HStack(spacing: 12) {
                FilterField(text: $filter, focused: $filtering) {
                    // Down, from the filter, into the tree, on its first row.
                    focused = true
                    chosen = tree.rows.first?.id
                } leave: {
                    filter = ""
                    focused = true
                }
                .frame(width: 260)
                Spacer(minLength: 0)
                QuietToggle(count: tree.quietCount, shows: $showsQuiet)
            }
            if !filter.trimmingCharacters(in: .whitespaces).isEmpty {
                Text("Totals are of everything, not only what is shown.")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .padding(.top, 6)
                    .accessibilityIdentifier("accounts.filterNote")
            }
            Color.clear.frame(height: 14)
        }
    }

    private static let owner = "accounts"

    /// The page's margin on the trailing side, less a scroll bar that takes its own room.
    private static var beside: CGFloat {
        let scroller = NSScroller.preferredScrollerStyle == .legacy
            ? NSScroller.scrollerWidth(for: .regular, scrollerStyle: .legacy) : 0
        return max(0, 28 - scroller)
    }

    /// The tree as the sidebar's keys reach it: moved into, it has the keyboard on the chosen
    /// row, or the first. It reads its own Left and Shift-Tab, so it is held by nothing.
    private var screenList: ScreenList {
        let first = tree.rows.first?.id
        return ScreenList(
            owner: Self.owner,
            enter: {
                focused = true
                if chosen == nil { chosen = first }
            },
            holds: { _ in false })
    }

    private func choose(_ id: String?) -> KeyPress.Result {
        guard let id else { return .ignored }
        chosen = id
        return .handled
    }

    private func act(_ move: AccountTree.Move) -> KeyPress.Result {
        switch move {
        case .choose(let id): chosen = id
        case .open(let id): navigator.desk.closedPlaces.remove(id)
        case .close(let id): navigator.desk.closedPlaces.insert(id)
        case .toSidebar: return toSidebar()
        case .nothing: return .ignored
        }
        return .handled
    }

    private func toggle(_ row: AccountTree.Row) {
        chosen = row.id
        guard row.hasChildren, filter.trimmingCharacters(in: .whitespaces).isEmpty else { return }
        if row.isOpen {
            navigator.desk.closedPlaces.insert(row.id)
        } else {
            navigator.desk.closedPlaces.remove(row.id)
        }
    }

    /// The account kept at the row, or, for a parent only, it opened or closed.
    private func open(_ row: AccountTree.Row) {
        if let account = row.account {
            navigator.open(AccountRef(id: account.id, name: account.name))
        } else {
            toggle(row)
        }
    }

    private func toSidebar() -> KeyPress.Result {
        navigator.focusSidebar()
        return .handled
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
            }
            .toggleStyle(.checkbox)
            .foregroundStyle(Palette.ink2)
            .accessibilityIdentifier("accounts.showQuiet")
        }
    }
}

/// The columns of a row, as wide at every row and over the heads.
private enum Column {
    static let updated: CGFloat = 156
    static let balance: CGFloat = 112
    static let standing: CGFloat = 200
    static let spacing: CGFloat = 12
    /// How far each level is set in from the one above.
    static let indent: CGFloat = 14
    /// The disclosure triangle's place, kept on every row so names line up by level.
    static let disclosure: CGFloat = 14
}

private struct ColumnHeads: View {
    var body: some View {
        HStack(spacing: Column.spacing) {
            Text("Account").frame(maxWidth: .infinity, alignment: .leading)
            Text("Last updated").frame(width: Column.updated, alignment: .leading)
            Text("Balance").frame(width: Column.balance, alignment: .trailing)
            Text("Bank balance").frame(width: Column.standing, alignment: .leading)
            // Where each row's chevron is, so the headings stand over their columns.
            Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).hidden()
        }
        .font(.system(size: 12, weight: .medium))
        .foregroundStyle(Palette.ink3)
        .padding(.bottom, 6)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.lineStrong).frame(height: 1) }
    }
}

/// A kind of account, as its accounts are grouped: its name and, where the engine gives one,
/// what all of them add up to.
private struct GroupHead: View {
    let group: Accounts.Group
    let currency: String
    /// While the tree is narrowed, a total is of more than is shown, and drawn quieter.
    let narrowed: Bool

    var body: some View {
        HStack(spacing: Column.spacing) {
            Text(group.name.uppercased())
                .font(.system(size: 11, weight: .semibold))
                .tracking(0.6)
                .foregroundStyle(Palette.ink3)
                .frame(maxWidth: .infinity, alignment: .leading)
            Color.clear.frame(width: Column.updated, height: 1)
            Group {
                if let total = group.total {
                    Text(Subtotal.text(total, currency: currency))
                        .font(.system(size: 12, weight: .semibold))
                        .monospacedDigit()
                        .foregroundStyle(narrowed ? Palette.ink3 : Palette.ink2)
                }
            }
            .frame(width: Column.balance, alignment: .trailing)
            Color.clear.frame(width: Column.standing, height: 1)
            Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).hidden()
        }
        .padding(.top, 18)
        .padding(.bottom, 6)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
        .accessibilityIdentifier("accounts.group.\(group.name)")
    }
}

private enum Subtotal {
    static func text(_ total: Accounts.Subtotal, currency: String) -> String {
        let text = Figures.cents(total.value, currency: currency)
        return total.isFloor ? "at least \(text)" : text
    }
}

/// One line of the tree: an account, a parent of some, or both, on one line whatever it holds,
/// so a hundred rows read as one list.
private struct TreeLine: View {
    let row: AccountTree.Row
    let asOf: Day
    let currency: String
    let chosen: Bool
    /// While the tree is narrowed, a parent's total is of more than is shown, and drawn quieter.
    let narrowed: Bool
    let toggle: () -> Void
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack(alignment: .center, spacing: Column.spacing) {
                name.frame(maxWidth: .infinity, alignment: .leading)
                // Each column holds its place whether or not the row has anything in it.
                ZStack(alignment: .leading) { updated }.frame(width: Column.updated, alignment: .leading)
                ZStack(alignment: .trailing) { balance }.frame(width: Column.balance, alignment: .trailing)
                ZStack(alignment: .leading) { standing }.frame(width: Column.standing, alignment: .leading)
                Image(systemName: "chevron.right")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Palette.ink3)
                    .opacity(row.account == nil ? 0 : 1)
                    .accessibilityHidden(true)
            }
            .frame(height: 30)
            .contentShape(Rectangle())
        }
        .buttonStyle(RowButtonStyle(chosen: chosen))
        // Where the ledger keeps it, in full, where the viewer is told.
        .help(row.node.path ?? row.title)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(row.account.map { "accounts.row.\($0.name)" } ?? "accounts.parent.\(row.node.id)")
        .accessibilityAddTraits(row.hasChildren ? .isButton : [])
        // The chosen row says so, as a chosen row of a list on the Mac does.
        .accessibilityAddTraits(chosen ? .isSelected : [])
        .accessibilityValue(row.hasChildren ? (row.isOpen ? "open" : "closed") : "")
    }

    private var name: some View {
        HStack(spacing: 4) {
            Color.clear.frame(width: CGFloat(row.depth) * Column.indent, height: 1)
            Group {
                if row.hasChildren {
                    Button(action: toggle) {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 10, weight: .bold))
                            .foregroundStyle(Palette.ink3)
                            .rotationEffect(.degrees(row.isOpen ? 90 : 0))
                            .frame(width: Column.disclosure, height: 20)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(row.isOpen ? "Close \(row.title)" : "Open \(row.title)")
                } else {
                    Color.clear.frame(width: Column.disclosure, height: 1)
                }
            }
            // Where the ledger keeps it, and the rest, beside the name where it fits whole
            // enough to read, and in the row's help wherever it does not.
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 6) {
                    title
                    if let second {
                        Text(second)
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink3)
                            .lineLimit(1)
                            .truncationMode(.middle)
                            // Judged by the room for a word of it, then given whatever is left.
                            .frame(minWidth: 48, idealWidth: 48, maxWidth: .infinity, alignment: .leading)
                    }
                }
                title
            }
        }
    }

    private var title: some View {
        Text(row.title)
            .font(.system(size: 13, weight: row.account == nil ? .medium : .regular))
            .foregroundStyle(isClosed ? Palette.ink3 : Palette.ink)
            .lineLimit(1)
            .layoutPriority(1)
    }

    private var isClosed: Bool { row.account?.closed == true }

    /// What the line says beside the name: whose it is, then where. Where the ledger keeps it is
    /// its help, and its page's, the tree being its hierarchy already.
    private var second: String? {
        guard let account = row.account else { return nil }
        let parts = [account.whose, account.whereAbouts, account.unseenKind].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    @ViewBuilder
    private var updated: some View {
        if let account = row.account {
            if account.closed {
                // A closed account is not behind: nothing more is coming.
                Text("Closed").foregroundStyle(Palette.ink3).lineLimit(1)
            } else if let attention = account.attentionText {
                Label("Sign in again", systemImage: "exclamationmark.circle.fill")
                    .foregroundStyle(Palette.warning)
                    .lineLimit(1)
                    .help(attention)
            } else {
                Text(account.lastUpdated(asOf: asOf) ?? "")
                    .foregroundStyle(account.behind ? Palette.warning : Palette.ink2)
                    .lineLimit(1)
            }
        }
    }

    @ViewBuilder
    private var balance: some View {
        if let account = row.account, !row.hasChildren {
            Text(account.balanceText(currency: currency) ?? "")
                .monospacedDigit()
                .foregroundStyle(isClosed ? Palette.ink3 : Palette.ink)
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

    /// What the balance rests on, in full where it fits on the line, else in a word or two
    /// with the full line as its help.
    @ViewBuilder
    private var standing: some View {
        // Words for an exception alone: an account nothing checks, kept in a ledger or by hand,
        // has nothing to say here, and its page says why.
        if let account = row.account, account.hasStanding {
            let full = account.status(asOf: asOf, currency: currency)
            ViewThatFits(in: .horizontal) {
                StandingWords(account: account, words: full)
                StandingWords(account: account, words: account.shortStatus)
                    .help(full)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(full)
        }
    }
}

/// What a balance rests on, on one line: glyph, words, and colour last.
private struct StandingWords: View {
    let account: Account
    let words: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 5) {
            Image(systemName: StandingMark.symbol(account.standing))
                .foregroundStyle(StandingMark.colour(account.standing))
            Text(words)
                .foregroundStyle(account.standing == .failed ? Palette.unfavourable : Palette.ink2)
                .lineLimit(1)
                .fixedSize()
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

    var body: some View {
        content.task { await screen.account.watch() }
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
            Unavailable(title: "Hearth's engine stopped", detail: "Quit Hearth and open it again.")
        case .ready(let page):
            VStack(alignment: .leading, spacing: 0) {
                AccountTop(page: page)
                    .padding(.horizontal, 28)
                    .padding(.top, 24)
                    .padding(.bottom, 6)
                if page.account.transactions {
                    JournalView(
                        model: screen.journal, accounts: nil, identifier: "account.journal",
                        invested: page.account.kind == "Investments", held: page.held,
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
                } else {
                    VStack(alignment: .leading, spacing: 14) {
                        AccountHead(page: page)
                        chart(points, height: 100)
                    }
                }
            } else {
                AccountHead(page: page)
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

    private var account: Account { page.account }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(account.name)
                .font(.system(size: 22, weight: .semibold))
                .foregroundStyle(Palette.ink)
                .accessibilityIdentifier("account.name")
            if let ledger = account.ledger {
                // Where the ledger keeps it, told to its owners alone, to copy from.
                Text(ledger)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(Palette.ink3)
                    .textSelection(.enabled)
                    .padding(.top, 2)
                    .accessibilityIdentifier("account.ledger")
            }
            if let about {
                Text(about)
                    .foregroundStyle(Palette.ink3)
                    .padding(.top, 2)
            }
            Group {
                if let balance = account.balanceText(currency: page.currency) {
                    Text(balance)
                        .font(.system(size: 34, weight: .semibold))
                        .tracking(-0.5)
                        .monospacedDigit()
                        .foregroundStyle(Palette.ink)
                        .textSelection(.enabled)
                } else {
                    Text(absence)
                        .font(.system(size: 26, weight: .semibold))
                        .foregroundStyle(Palette.ink2)
                }
            }
            .padding(.top, 16)
            .accessibilityIdentifier("account.balance")
            StandingLine(account: account, asOf: page.asOf, currency: page.currency)
                .padding(.top, 6)
                .accessibilityIdentifier("account.standing")
            ForEach(notes, id: \.self) { note in
                Text(note)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 4)
            }
            if account.closed {
                // A closed account is not behind: nothing more is coming.
                Text("Closed").foregroundStyle(Palette.ink3).lineLimit(1)
            } else if let attention = account.attentionText {
                Text(attention)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.warning)
                    .padding(.top, 4)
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

    private var about: String? {
        let parts = [account.unseenKind ?? account.kind, account.whereAbouts, account.whose].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    private var notes: [String] {
        var notes = [account.reason, account.freshness(asOf: page.asOf), page.reviewNote()].compactMap { $0 }
        // Days always with their year, as the account's page in the browser writes them.
        func day(_ day: Day) -> String { Figures.day(day, asOf: Day(year: 0, month: 1, day: 1)) }
        if let first = page.history.first?.from {
            notes.append("History since \(day(first))")
        }
        if let held = page.heldBack {
            notes.append(
                "Its imported ledger holds an entry on it dated ahead, on \(day(held.from)), so Hearth brings in its bank's transactions only from then. Until then its data ends on \(day(held.through)), and the months since read as incomplete."
            )
        }
        if let start = page.runningStart() {
            notes.append(start)
        }
        if let unseen = page.unseen {
            notes.append(
                "Neither the imported ledger nor its bank holds what moved from \(day(unseen.from)) to \(day(unseen.to)), so those months read as incomplete, and what moved then is part of its difference with its bank."
            )
        }
        return notes
    }
}

/// A row of a list that opens something: the list's own surface, tinted under the pointer, and
/// on the accent's pale ground while the keyboard has chosen it.
struct RowButtonStyle: ButtonStyle {
    var chosen = false

    func makeBody(configuration: Configuration) -> some View {
        Hovered(configuration: configuration, chosen: chosen)
    }

    private struct Hovered: View {
        let configuration: ButtonStyleConfiguration
        let chosen: Bool
        @State private var hovering = false

        var body: some View {
            configuration.label
                .padding(.horizontal, 8)
                .background(
                    RoundedRectangle(cornerRadius: 6)
                        .fill(
                            chosen
                                ? Palette.accentBackground
                                : hovering || configuration.isPressed ? Palette.sunk : Color.clear)
                )
                .padding(.horizontal, -8)
                .contentShape(Rectangle())
                .onHover { hovering = $0 }
        }
    }
}
