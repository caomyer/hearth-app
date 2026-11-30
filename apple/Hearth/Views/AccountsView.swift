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

/// Every account the viewer may see: where it is, when it was last brought up to date, its
/// balance to the cent, and whether that agrees with its bank.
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

private struct AccountList: View {
    let accounts: Accounts
    @Environment(Navigator.self) private var navigator
    /// The account the arrow keys have chosen, which Return opens.
    @State private var chosen: String?
    @FocusState private var focused: Bool

    /// Every account, in the order the page lists them.
    private var listed: [Account] { accounts.groups.flatMap(\.accounts) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                HStack(alignment: .center) {
                    Text("Accounts")
                        .font(.system(size: 22, weight: .semibold))
                        .foregroundStyle(Palette.ink)
                    Spacer(minLength: 16)
                    Button("Name an Account…") { navigator.byHand = .name }
                        .buttonStyle(SecondaryButtonStyle())
                        .help("Name an account Hearth does not see, such as cash or a loan between family")
                        .accessibilityIdentifier("accounts.name")
                }
                .padding(.bottom, 4)
                Text("Each account says when it was last updated and whether its balance agrees with its bank.")
                    .foregroundStyle(Palette.ink2)
                    .padding(.bottom, 16)
                ColumnHeads()
                ForEach(accounts.groups) { group in
                    Text(group.name.uppercased())
                        .font(.system(size: 11, weight: .semibold))
                        .tracking(0.6)
                        .foregroundStyle(Palette.ink3)
                        .padding(.top, 16)
                        .padding(.bottom, 6)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(group.accounts) { account in
                        Button {
                            navigator.open(AccountRef(id: account.id, name: account.name))
                        } label: {
                            AccountLine(account: account, asOf: accounts.asOf, currency: accounts.currency)
                        }
                        .buttonStyle(RowButtonStyle(chosen: focused && chosen == account.id))
                        .help("Open \(account.name)")
                        Divider().overlay(Palette.line)
                    }
                }
            }
            .font(.system(size: 13))
            .frame(maxWidth: 880, alignment: .leading)
            .padding(.horizontal, 28)
            .padding(.vertical, 24)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        // The arrows choose an account and Return opens it, as in any list on the Mac.
        .focusable()
        .focused($focused)
        .focusEffectDisabled()
        // The list has the keyboard once it is in, as a list on the Mac does, unless the
        // person is arrowing through the sidebar, which keeps it (`Navigator.keepsSidebar`).
        .onAppear {
            if !navigator.keepsSidebar { focused = true }
            navigator.shown(screenList)
        }
        .onChange(of: listed.map(\.id)) { navigator.shown(screenList) }
        .onDisappear { navigator.gone(Self.owner) }
        .onKeyPress(.downArrow) { move(by: 1) }
        .onKeyPress(.upArrow) { move(by: -1) }
        // Left, or Shift-Tab, gives the keyboard back to the sidebar.
        .onKeyPress(.leftArrow) { toSidebar() }
        .onKeyPress(keys: [.tab]) { press in press.modifiers == .shift ? toSidebar() : .ignored }
        .onKeyPress(.return) {
            guard let account = listed.first(where: { $0.id == chosen }) else { return .ignored }
            navigator.open(AccountRef(id: account.id, name: account.name))
            return .handled
        }
    }

    private static let owner = "accounts"

    /// The list as the sidebar's keys reach it: moved into, it has the keyboard on the chosen
    /// account, or the first. It reads its own Left and Shift-Tab, so it is held by nothing.
    private var screenList: ScreenList {
        ScreenList(
            owner: Self.owner,
            enter: { [listed] in
                focused = true
                if chosen == nil { chosen = listed.first?.id }
            },
            holds: { _ in false })
    }

    private func toSidebar() -> KeyPress.Result {
        navigator.focusSidebar()
        return .handled
    }

    private func move(by step: Int) -> KeyPress.Result {
        let ids = listed.map(\.id)
        guard !ids.isEmpty else { return .ignored }
        let at = chosen.flatMap { ids.firstIndex(of: $0) }
        chosen = ids[at.map { min(max($0 + step, 0), ids.count - 1) } ?? (step > 0 ? 0 : ids.count - 1)]
        return .handled
    }
}

/// The "Last updated" column: wide enough for a date with its year on one line, and for the
/// sign-in hint on two.
private enum LastUpdated {
    static let width: CGFloat = 160
}

private struct ColumnHeads: View {
    var body: some View {
        HStack(spacing: 16) {
            Text("Account").frame(maxWidth: .infinity, alignment: .leading)
            Text("Last updated").frame(width: LastUpdated.width, alignment: .leading)
            Text("Balance").frame(width: 120, alignment: .trailing)
            Text("Bank balance").frame(width: 200, alignment: .leading)
            // Where each row's chevron is, so the headings stand over their columns.
            Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).hidden()
        }
        .font(.system(size: 12, weight: .medium))
        .foregroundStyle(Palette.ink3)
        .padding(.bottom, 6)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.lineStrong).frame(height: 1) }
    }
}

/// One account in the list.
private struct AccountLine: View {
    let account: Account
    let asOf: Day
    let currency: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 16) {
            VStack(alignment: .leading, spacing: 2) {
                Text(account.name).foregroundStyle(Palette.ink)
                if let second {
                    Text(second).font(.system(size: 12)).foregroundStyle(Palette.ink3)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            VStack(alignment: .leading, spacing: 2) {
                Text(account.lastUpdated(asOf: asOf) ?? "")
                    .foregroundStyle(account.behind ? Palette.warning : Palette.ink2)
                    .lineLimit(1)
                if let attention = account.attentionText {
                    Text(attention).font(.system(size: 12)).foregroundStyle(Palette.warning)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(width: LastUpdated.width, alignment: .leading)
            Text(account.balanceText(currency: currency) ?? "")
                .monospacedDigit()
                .foregroundStyle(Palette.ink)
                .frame(width: 120, alignment: .trailing)
            StandingLine(account: account, asOf: asOf, currency: currency)
                .frame(width: 200, alignment: .leading)
            // Every row opens its account, and says so.
            Image(systemName: "chevron.right")
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(Palette.ink3)
                .accessibilityHidden(true)
        }
        // Two lines high whether it has a second line or not, so the rows run evenly.
        .frame(minHeight: 36, alignment: .top)
        .padding(.vertical, 9)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("accounts.row.\(account.name)")
    }

    private var second: String? {
        let parts = [account.whereAbouts, account.unseenKind, account.whose].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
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
    /// How tall the page is given: where its line over time would have to go under its head
    /// and leave its journal no room, it is left out, so the page never asks the window for
    /// more height than it has.
    @State private var height: CGFloat = .infinity

    var body: some View {
        content
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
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
            Unavailable(title: "Hearth's engine stopped", detail: "Quit Hearth and open it again.")
        case .ready(let page):
            VStack(alignment: .leading, spacing: 0) {
                AccountTop(page: page, short: height < AccountTop.roomForAChartUnder)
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

    private var account: Account { page.account }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(account.name)
                .font(.system(size: 22, weight: .semibold))
                .foregroundStyle(Palette.ink)
                .accessibilityIdentifier("account.name")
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
            Group {
                if let kept = page.kept, let said = ByHandWords.standing(kept, counting: account.counting == true) {
                    // An account kept by hand stands on what its owner counted.
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Image(systemName: account.counting == true ? "exclamationmark.circle" : kept.countedOn == nil ? "minus.circle" : "checkmark.circle")
                            .foregroundStyle(account.counting == true ? Palette.warning : kept.countedOn == nil ? Palette.ink3 : Palette.favourable)
                            .accessibilityHidden(true)
                        Text(said)
                            .foregroundStyle(Palette.ink2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .accessibilityElement(children: .combine)
                } else {
                    StandingLine(account: account, asOf: page.asOf, currency: page.currency)
                }
            }
            .padding(.top, 6)
            .accessibilityIdentifier("account.standing")
            if let kept = page.kept, let waiting = kept.waiting {
                Text(ByHandWords.difference(waiting, currency: kept.currency))
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink2)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 4)
                    .accessibilityIdentifier("account.difference")
            }
            ForEach(notes, id: \.self) { note in
                Text(note)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 4)
            }
            if let attention = account.attentionText {
                Text(attention)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.warning)
                    .padding(.top, 4)
            }
            if let kept = page.kept {
                // An account kept by hand is added to and counted here.
                HStack(spacing: 8) {
                    Button("Add Transaction…") { navigator.byHand = .add(account: kept.id) }
                        .buttonStyle(SecondaryButtonStyle())
                        .help("Add a transaction to it by hand (Command-N)")
                        .accessibilityIdentifier("account.add")
                    Button("Count Balance…") { navigator.byHand = .count(kept, today: page.asOf) }
                        .buttonStyle(SecondaryButtonStyle())
                        .help("Say what it holds at the end of a day")
                        .accessibilityIdentifier("account.count")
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
