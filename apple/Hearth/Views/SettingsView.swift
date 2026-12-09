import AppKit
import HearthKit
import SwiftUI

/// Hearth's Settings window (`.lavish/hearth-whole.html`, `#settings/household`, `/banks`,
/// `/data`, `/appearance`): four panes, each saying only what the engine already answers, and
/// drawing nothing for what it does not.
struct SettingsView: View {
    let session: Session
    @Bindable private var route = SettingsRoute.shared

    init(session: Session) {
        self.session = session
    }

    var body: some View {
        TabView(selection: $route.pane) {
            HouseholdPane(session: session)
                .tabItem { Label("Household", systemImage: "person.2") }
                .tag(SettingsPane.household)
            BanksPane(session: session)
                .tabItem { Label("Banks", systemImage: "building.columns") }
                .tag(SettingsPane.banks)
            DataPane(session: session)
                .tabItem { Label("Data", systemImage: "cylinder.split.1x2") }
                .tag(SettingsPane.data)
            AppearancePane()
                .tabItem { Label("Appearance and keys", systemImage: "circle.lefthalf.filled") }
                .tag(SettingsPane.appearance)
        }
        .frame(width: SettingsMetrics.width, height: SettingsMetrics.height)
        // The tabs sit on the window's own ground, and a pane scrolled under them stops at
        // their foot: never drawn through the tabs and the title above them.
        .toolbarBackground(Palette.surface, for: .windowToolbar)
        .toolbarBackgroundVisibility(.visible, for: .windowToolbar)
        // As a click on its tab would, once the window is up.
        .onAppear { if let pane = StartScreen.settingsPane { route.pane = pane } }
    }
}

/// The panes of Settings.
enum SettingsPane: String, Hashable {
    case household, banks, data, appearance
}

/// Which pane Settings shows: whatever led there says which before opening it, so the Banks
/// item and a connected bank's "Open Settings" open Banks, and the sidebar's foot the household; Command-comma
/// opens it where it was last.
@MainActor
@Observable
final class SettingsRoute {
    static let shared = SettingsRoute()
    var pane = SettingsPane.household
    /// Whether Banks shows the form a Plaid account's keys are entered in, as a connection
    /// that found none leads there.
    var entersKeys = false
}

/// The window's measures, from the mock: 720 points wide, its panes scrolling inside it.
enum SettingsMetrics {
    static let width: CGFloat = 720
    static let height: CGFloat = 480
}

// MARK: - The pieces every pane is drawn with

/// A pane's content: scrolling, inside the mock's margins.
private struct PaneBody<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        ScrollViewReader { scroller in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    content
                    Color.clear.frame(height: 0).id(PaneBody.end)
                }
                .font(.system(size: 13))
                .padding(.horizontal, 26)
                .padding(.top, 18)
                .padding(.bottom, 22)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // Under the toolbar's foot, never through it.
            .clipped()
            .task {
                // A debug build asked to look at a pane scrolled to its end, as a person would.
                guard DebugLaunch.settingsScrolled else { return }
                Snapshot.waiting += 1
                try? await Task.sleep(for: .seconds(3))
                scroller.scrollTo(PaneBody.end, anchor: .bottom)
                try? await Task.sleep(for: .seconds(1))
                Snapshot.waiting -= 1
            }
        }
        .background(Palette.surface)
    }

    private static var end: String { "pane.end" }
}

/// A heading inside a pane, 13 points semibold, with room above it but for the first.
private struct PaneHeading: View {
    let title: String
    var first = false

    var body: some View {
        Text(title)
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(Palette.ink)
            .padding(.top, first ? 0 : 20)
            .padding(.bottom, 6)
            .accessibilityAddTraits(.isHeader)
    }
}

/// A quiet sentence under a pane's rows.
private struct PaneNote: View {
    let text: String

    var body: some View {
        Text(text.unorphaned)
            .font(.system(size: 12))
            .foregroundStyle(Palette.ink3)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, 8)
    }
}

/// One row of a pane: what it is in bold, a line or two under it, and what can be done at its
/// right, a hairline under it all.
private struct PaneRow<Trailing: View>: View {
    let title: String
    var detail: String?
    @ViewBuilder let trailing: Trailing

    var body: some View {
        HStack(alignment: .center, spacing: 16) {
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                if let detail {
                    Text(detail.unorphaned)
                        .font(.system(size: 12.5))
                        .foregroundStyle(Palette.ink2)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            trailing
        }
        .padding(.vertical, 12)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
    }
}

/// A member's mark, as the sidebar's foot draws the viewer's.
private struct MemberMark: View {
    let name: String
    let place: Int

    var body: some View {
        Text(name.prefix(1).uppercased())
            .font(.system(size: 11.5, weight: .semibold))
            .foregroundStyle(.white)
            .frame(width: 24, height: 24)
            .background(Circle().fill(place % 2 == 0 ? Palette.who1 : Palette.who2))
            .accessibilityHidden(true)
    }
}

// MARK: - Household

/// The household's members and what the viewer sees of each part of it, from what the app is
/// already told: who the members are from net worth's parts and the parts withheld from the
/// viewer, and what the viewer sees of each from the accounts listed and withheld. What each
/// other member sees, who may change settings, when a member joined and on which Mac are not
/// answered by the engine, and are not drawn.
private struct HouseholdPane: View {
    let session: Session

    var body: some View {
        PaneBody {
            if let desk = session.desk, let accounts = desk.accounts.content {
                let parts = HouseholdParts(desk: desk, accounts: accounts)
                PaneHeading(title: "Members", first: true)
                ForEach(Array(parts.members.enumerated()), id: \.offset) { index, member in
                    HStack(spacing: 10) {
                        MemberMark(name: member, place: index)
                        Text(index == 0 ? "\(member) (you)" : member)
                            .foregroundStyle(Palette.ink)
                        Spacer(minLength: 0)
                    }
                    .frame(minHeight: 40)
                    .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("settings.member")
                }
                PaneHeading(title: "What you see")
                HStack(spacing: 10) {
                    Text("").frame(maxWidth: .infinity, alignment: .leading)
                    Text(parts.members.first ?? "You").frame(width: 150, alignment: .leading)
                }
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(Palette.ink3)
                .frame(minHeight: 28)
                .overlay(alignment: .bottom) { Rectangle().fill(Palette.lineStrong).frame(height: 1) }
                ForEach(parts.sees, id: \.part) { line in
                    HStack(spacing: 10) {
                        Text(line.part).frame(maxWidth: .infinity, alignment: .leading)
                        SeesCell(sees: line.sees).frame(width: 150, alignment: .leading)
                    }
                    .font(.system(size: 12.5))
                    .frame(minHeight: 34)
                    .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("settings.sees")
                }
                PaneNote(text: "Everything means accounts, transactions and categories. A total is one figure a day, nothing behind it.")
            } else if session.desk != nil {
                ProgressView().controlSize(.small)
            } else {
                PaneNote(text: "Open your books to see who is in the household.")
            }
        }
        .task {
            // Whose positions are withheld is told of everything the viewer may see, never of
            // a choice of whose money, which withholds nothing.
            if let desk = session.desk, desk.householdHoldings === desk.wholeHoldings {
                await desk.wholeHoldings.refresh()
            }
        }
    }
}

/// What the viewer sees of one part of the household.
private enum Sees: Equatable {
    case everything, balances, total, nothing
}

private struct SeesCell: View {
    let sees: Sees

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: symbol)
                .font(.system(size: 11))
                .foregroundStyle(colour)
                .accessibilityHidden(true)
            Text(words).foregroundStyle(Palette.ink2)
        }
    }

    private var symbol: String {
        switch sees {
        case .everything: "eye"
        case .balances: "eye"
        case .total, .nothing: "lock"
        }
    }

    private var colour: Color {
        switch sees {
        case .everything, .balances: Palette.favourable
        case .total, .nothing: Palette.privacy
        }
    }

    private var words: String {
        switch sees {
        case .everything: "Everything"
        case .balances: "Its balances"
        case .total: "Only its total"
        case .nothing: "Nothing"
        }
    }
}

/// The household as the app is told it: its members, the viewer first, and what the viewer
/// sees of each part, each from an answer the engine gave.
private struct HouseholdParts {
    let members: [String]
    let sees: [(part: String, sees: Sees)]

    @MainActor
    init(desk: Desk, accounts: Accounts) {
        let withheld = (accounts.withheld ?? []) + (desk.householdHoldings.content?.withheld ?? [])
        var members = desk.members
        for part in withheld where !part.joint && !members.contains(part.name) {
            members.append(part.name)
        }
        for group in accounts.groups where !group.yours {
            for owner in group.accounts.flatMap(\.owners) where !members.contains(owner) {
                members.append(owner)
            }
        }
        self.members = members

        let listed = accounts.groups.flatMap(\.accounts)
        var sees: [(String, Sees)] = [("Your own accounts", .everything)]
        if listed.contains(where: { $0.yours && $0.owners.count > 1 }) {
            sees.append(("Joint accounts", .everything))
        }
        for member in members.dropFirst() {
            let theirs = listed.filter { !$0.yours && $0.owners == [member] }
            let seen: Sees
            if theirs.contains(where: \.transactions) {
                seen = .everything
            } else if theirs.contains(where: { $0.known != nil }) {
                seen = .balances
            } else if let part = withheld.first(where: { !$0.joint && $0.name == member }) {
                seen = part.inTotal ? .total : .nothing
            } else if desk.overview.content?.netWorth.others.contains(where: { $0.name == member }) == true {
                seen = .total
            } else {
                continue
            }
            sees.append(("\(member)\u{2019}s own accounts", seen))
        }
        self.sees = sees
    }
}

// MARK: - Banks

/// The viewer's own connections, how each stands and what Hearth asks it for, then what Hearth
/// may ask the banks at all, switch by switch, each off until the person turns it on. Each is
/// an approval the engine is started with and enforces itself: changing one starts the engine
/// again, approved for what is now on, and nothing is ever approved any other way.
private struct BanksPane: View {
    let session: Session

    var body: some View {
        PaneBody {
            if let books = session.books {
                PaneHeading(title: "Connections", first: true)
                connections
                PaneHeading(title: "What hearth may ask your banks")
                switches
                PaneNote(
                    text: books == .sample
                        ? "For the sample household. Its banks are invented and nothing reaches Plaid, so no bank can be connected to it or signed in to again. Removing a connection is done with hearth plaid remove in Terminal."
                        : "A bank that needs you to sign in again is signed in to from its row above, in your browser. Removing a connection is done with hearth plaid remove in Terminal.")
                HStack(spacing: 8) {
                    ConnectButton(session: session, style: SmallButtonStyle(), identifier: "settings.connect")
                    if let sync = session.desk?.sync, sync.mayAsk {
                        Button("Update Now") { Task { await sync.syncNow() } }
                            .buttonStyle(SmallButtonStyle())
                            .disabled(!sync.canSyncNow)
                            .help("Ask your banks for anything new")
                            .accessibilityIdentifier("settings.updateNow")
                    }
                }
                .padding(.top, 12)
                // Under what hearth may ask, which is what is changed most; brought into view
                // when the form opens, as a connection that found no keys leads here.
                if books == .own, let keys = session.desk?.keys {
                    ScrollViewReader { scroller in
                        VStack(alignment: .leading, spacing: 0) {
                            PaneHeading(title: "Plaid account")
                            PlaidAccountRows(keys: keys)
                        }
                        .id(PlaidAccountRows.place)
                        .onChange(of: SettingsRoute.shared.entersKeys, initial: true) { _, entering in
                            guard entering else { return }
                            DispatchQueue.main.async {
                                withAnimation { scroller.scrollTo(PlaidAccountRows.place, anchor: .bottom) }
                            }
                        }
                    }
                }
            } else {
                PaneNote(text: "Open your books to choose what hearth may ask your banks.")
            }
        }
    }

    @ViewBuilder
    private var connections: some View {
        if let banks = session.desk?.sync.banks {
            if banks.banks.isEmpty {
                PaneNote(text: "No banks are connected yet.")
            } else {
                VStack(spacing: 10) {
                    ForEach(Array(banks.banks.enumerated()), id: \.element.id) { index, bank in
                        ConnectionCard(
                            session: session, bank: bank, index: index, asking: banks.asking,
                            brokerage: isBrokerage(bank))
                    }
                }
            }
        } else {
            PaneNote(text: "How your banks stand is not known yet.")
        }
    }

    /// Whether any account the connection feeds is one Accounts lists as an investment
    /// account, so its holdings and trades are things to ask it for; nil while not known.
    private func isBrokerage(_ bank: Bank) -> Bool? {
        guard !bank.accounts.isEmpty, let accounts = session.desk?.accounts.content else { return nil }
        return bank.accounts.contains { accounts.account($0.id)?.kind == "Investments" }
    }

    private var switches: some View {
        VStack(spacing: 0) {
            SwitchRow(
                title: "Ask your banks for new transactions",
                detail: "When hearth opens, every morning while it is open, and when you press Update now. Balances come with them.",
                isOn: binding(\.transactions), identifier: "settings.transactions")
            SwitchRow(
                title: "Read what your brokerages hold",
                detail: "Starts a new Plaid charge. The first time, Plaid adds its Investments product to each brokerage's connection and bills for it from then on, until the connection is removed.",
                isOn: binding(\.holdings), identifier: "settings.holdings")
            SwitchRow(
                title: "Read your brokerages' trades and dividends",
                detail: "Starts another Plaid charge. The first time, Plaid adds its Investments Transactions subscription to each brokerage's connection, billed apart from holdings for as long as the connection lasts.",
                isOn: binding(\.activity), identifier: "settings.activity")
        }
    }

    /// One switch of the consent for the books open. Changing it starts their engine again,
    /// approved for what is now on.
    private func binding(_ key: WritableKeyPath<Consent, Bool>) -> Binding<Bool> {
        Binding(
            get: { session.consent[keyPath: key] },
            set: { on in
                var consent = session.consent
                consent[keyPath: key] = on
                Task { await session.allow(consent) }
            })
    }
}

/// The Plaid accounts the member may connect through, as the engine's `plaid` screen says them:
/// each one's environment, the connections it has left and who entered it, and the way to
/// enter keys, or replace them, through the very act the first run's Banks step enters them
/// with (`HearthKit.KeyEntry`). Keys are secrets: the secret is typed into a secure field, held
/// only until it is handed to the engine, cleared then whatever the engine says, and the
/// client ID once they are saved; the engine never tells either back.
private struct PlaidAccountRows: View {
    /// Where the pane scrolls to when the form opens.
    static let place = "settings.plaid"
    let keys: KeyEntry
    @Bindable private var route = SettingsRoute.shared
    @State private var clientID = ""
    @State private var secret = ""
    @State private var environment: String?
    @State private var forHousehold = false

    init(keys: KeyEntry) {
        self.keys = keys
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let plaid = keys.plaid {
                if plaid.own == nil, plaid.household == nil {
                    PaneRow(title: "No Plaid account yet", detail: KeyWords.none) {
                        enter(household: false, replacing: false)
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityIdentifier("settings.plaid.none")
                }
                if let own = plaid.own {
                    PaneRow(title: KeyWords.title(household: false), detail: KeyWords.detail(own, using: plaid.using == "own")) {
                        enter(household: false, replacing: true)
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityIdentifier("settings.plaid.own")
                }
                if let household = plaid.household {
                    PaneRow(
                        title: KeyWords.title(household: true),
                        detail: KeyWords.detail(household, using: plaid.using == "household")
                    ) {
                        if plaid.maySetHousehold { enter(household: true, replacing: true) }
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityIdentifier("settings.plaid.household")
                }
                if route.entersKeys {
                    form(plaid)
                }
            } else {
                PaneNote(text: "What your Plaid account allows is not known yet.")
            }
        }
        .task(id: ObjectIdentifier(keys)) { await keys.refresh() }
    }

    /// The button that opens the form, for the member's own account or the household's.
    private func enter(household: Bool, replacing: Bool) -> some View {
        Button(KeyWords.enter(replacing: replacing)) {
            keys.forgetRefusal()
            forHousehold = household
            route.entersKeys = true
        }
        .buttonStyle(SmallButtonStyle())
        .disabled(route.entersKeys)
        .accessibilityIdentifier(household ? "settings.plaid.enterHousehold" : "settings.plaid.enter")
    }

    private func form(_ plaid: PlaidAccounts) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if let said = keys.refusal {
                SetupRefused(said: said, identifier: "settings.plaid.refused")
            }
            KeyRow(label: "Client ID") {
                SetupField(text: $clientID, identifier: "settings.plaid.clientID", label: "Client ID", invalid: keys.refusal != nil)
            }
            KeyRow(label: "Secret") {
                SetupField(
                    text: $secret, identifier: "settings.plaid.secret", label: "Secret", secure: true,
                    invalid: keys.refusal != nil)
            }
            if plaid.environments.count > 1 {
                KeyRow(label: "Environment") {
                    SetupChoice(
                        options: FirstRunWords.environments(plaid), chosen: chosen(plaid),
                        identifier: "settings.plaid.environment"
                    ) { environment = $0 }
                }
            }
            if plaid.maySetHousehold {
                KeyRow(label: "Whose") {
                    SetupChoice(
                        options: [("own", "Mine"), ("household", "The household's")],
                        chosen: forHousehold ? "household" : "own", identifier: "settings.plaid.scope"
                    ) { forHousehold = $0 == "household" }
                }
            }
            HStack(spacing: 8) {
                Spacer()
                Button("Cancel") {
                    clientID = ""
                    secret = ""
                    keys.forgetRefusal()
                    route.entersKeys = false
                }
                .buttonStyle(SmallButtonStyle())
                .keyboardShortcut(.cancelAction)
                .accessibilityIdentifier("settings.plaid.cancel")
                Button {
                    Task { await save(plaid) }
                } label: {
                    HStack(spacing: 6) {
                        if keys.isBusy { ProgressView().controlSize(.mini) }
                        Text("Save Keys")
                    }
                }
                .buttonStyle(SmallPrimaryButtonStyle())
                .keyboardShortcut(.defaultAction)
                .disabled(keys.isBusy || clientID.trimmingCharacters(in: .whitespaces).isEmpty || secret.isEmpty)
                .accessibilityIdentifier("settings.plaid.save")
            }
            .padding(.top, 4)
            Text("Hearth seals the keys under this Mac's keychain and never shows them again.")
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 12)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("settings.plaid.form")
    }

    private func chosen(_ plaid: PlaidAccounts) -> String {
        environment ?? plaid.environments.first ?? ""
    }

    /// Handed over once, and the secret let go here whatever the engine says.
    private func save(_ plaid: PlaidAccounts) async {
        let typed = (clientID, secret)
        secret = ""
        let saved = await keys.save(
            clientID: typed.0, secret: typed.1, environment: chosen(plaid), household: forHousehold)
        if saved {
            clientID = ""
            route.entersKeys = false
        }
    }
}

/// A label and its field, in the Plaid account's form.
private struct KeyRow<Control: View>: View {
    let label: String
    @ViewBuilder let control: () -> Control

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(label)
                .foregroundStyle(Palette.ink2)
                .frame(width: 112, alignment: .leading)
                .accessibilityHidden(true)
            control()
                .frame(maxWidth: 320, alignment: .leading)
            Spacer(minLength: 0)
        }
    }
}

/// A switch, with what it does under its name: a row of the pane.
private struct SwitchRow: View {
    let title: String
    let detail: String
    @Binding var isOn: Bool
    let identifier: String

    var body: some View {
        HStack(alignment: .center, spacing: 16) {
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .foregroundStyle(Palette.ink)
                Text(detail.unorphaned)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Toggle(title, isOn: $isOn)
                .toggleStyle(.switch)
                .labelsHidden()
                .controlSize(.small)
                .accessibilityLabel(title)
                .accessibilityIdentifier(identifier)
        }
        .padding(.vertical, 10)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
    }
}

/// One of the viewer's own connections: its bank, the accounts it feeds, when it was last
/// updated or that it needs its member, with the way to sign in to it again, and what hearth
/// asks it for, as the engine was started approved to ask.
private struct ConnectionCard: View {
    let session: Session
    let bank: Bank
    let index: Int
    /// What the engine was started approved to ask, by hearth's names.
    let asking: [String]
    /// Whether it feeds an investment account; nil while not known.
    let brokerage: Bool?

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Text(bank.institution.prefix(1).uppercased())
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(.white)
                    .frame(width: 28, height: 28)
                    .background(RoundedRectangle(cornerRadius: 7).fill(mark))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(bank.institution)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Palette.ink)
                        .lineLimit(1)
                    if !bank.accounts.isEmpty {
                        let fed = bank.accounts
                        Text(fed.map(\.name).joined(separator: ", "))
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink3)
                            .lineLimit(1)
                            .truncationMode(.tail)
                            .help(fed.map(\.name).formatted(.list(type: .and)))
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                standing
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            Rectangle().fill(Palette.line).frame(height: 1)
            HStack(spacing: 0) {
                asked("Transactions", operation: "read", offered: true)
                Rectangle().fill(Palette.line).frame(width: 1)
                asked("Holdings", operation: "holdings", offered: brokerage)
                Rectangle().fill(Palette.line).frame(width: 1)
                asked("Trades", operation: "activity", offered: brokerage)
            }
            .frame(height: 34)
        }
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.line, lineWidth: 1))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("settings.bank.\(bank.institution)")
    }

    /// The bank's mark: a colour of the design's series, its light one in either appearance,
    /// so the white letter on it reads in the dark too.
    private var mark: Color {
        let hex = Tokens.series[index % Tokens.series.count].light
        return Color(
            red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255,
            blue: Double(hex & 0xFF) / 255)
    }

    @ViewBuilder
    private var standing: some View {
        if bank.wantsSignIn {
            HStack(spacing: 10) {
                HStack(spacing: 6) {
                    Circle().fill(Palette.warningLine).frame(width: 7, height: 7)
                    Text("Needs you to sign in again")
                        .font(.system(size: 12.5, weight: .medium))
                        .foregroundStyle(Palette.warning)
                        .lineLimit(1)
                        .fixedSize()
                }
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("settings.bank.signInNeeded")
                if let signing = SigningIn(bank) {
                    SignInAgainButton(
                        session: session, bank: signing, style: SmallButtonStyle(), identifier: "settings.signIn")
                }
            }
        } else {
            Text(bank.freshness())
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .lineLimit(1)
        }
    }

    /// Whether hearth asks it for one thing: what the engine is approved for, and only of a
    /// bank it is offered by; nothing said while that is not known.
    private func asked(_ name: String, operation: String, offered: Bool?) -> some View {
        HStack(spacing: 6) {
            Text(name).foregroundStyle(Palette.ink)
            Spacer(minLength: 4)
            switch offered {
            case false?:
                Text("Not offered").foregroundStyle(Palette.ink3)
            case true?:
                if asking.contains(operation) {
                    Label("Asked", systemImage: "checkmark")
                        .labelStyle(.titleAndIcon)
                        .foregroundStyle(Palette.favourable)
                } else {
                    Text("Not asked").foregroundStyle(Palette.ink3)
                }
            case nil:
                EmptyView()
            }
        }
        .font(.system(size: 12.5))
        .padding(.horizontal, 12)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
    }
}

// MARK: - Data

/// The household's own ledger: where it stands, bringing one in, once, and matching connected
/// accounts to it, each done in a sheet over the books (`LedgerSheet`).
private struct DataPane: View {
    let session: Session

    var body: some View {
        PaneBody {
            PaneHeading(title: "Your ledger", first: true)
            if let desk = session.desk, session.books == .own {
                let flow = desk.ledger
                if let standing = flow.standing {
                    PaneRow(title: title(standing), detail: detail(standing)) {
                        VStack(alignment: .trailing, spacing: 6) {
                            if standing.mayBringIn {
                                Button("Bring In a Ledger\u{2026}") {
                                    showBooks()
                                    chooseFile(flow)
                                }
                                .accessibilityIdentifier("settings.bringIn")
                            }
                            if standing.imported != nil {
                                Button("Match Accounts\u{2026}") {
                                    showBooks()
                                    Task { await flow.openMatching() }
                                }
                                .help("Say which of your ledger's accounts each connected account is, such as one connected since.")
                                .accessibilityIdentifier("settings.match")
                            }
                        }
                        .buttonStyle(SmallButtonStyle())
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityIdentifier("settings.ledger")
                }
                if let unclaimed = LedgerWords.unclaimed(flow.standing) {
                    PaneRow(title: "Accounts nobody owns", detail: unclaimed) {
                        Button(LedgerWords.sayWhose(flow.standing)) {
                            showBooks()
                            Task { await flow.openOwners() }
                        }
                        .buttonStyle(SmallButtonStyle())
                        .accessibilityIdentifier("settings.sayWhose")
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityIdentifier("settings.unclaimed")
                }
            } else {
                PaneNote(text: "Open your books and sign in to bring in a ledger.")
            }
        }
        // On the pane, which is always drawn: where the ledger stands is asked whenever it is
        // shown with a household's books open.
        .task(id: session.desk != nil && session.books == .own) {
            await session.desk?.ledger.refresh()
        }
    }

    private func title(_ standing: LedgerStanding) -> String {
        if standing.imported != nil { return "Brought in" }
        if standing.inherited { return "Read where it is" }
        if standing.importing { return "Being brought in" }
        return "No ledger"
    }

    /// Where it stands, then why it may not be brought in, where that is said.
    private func detail(_ standing: LedgerStanding) -> String {
        var said = LedgerWords.standing(standing)
        if let whyNot = standing.whyNot, standing.imported == nil {
            said += " " + whyNot.said
        }
        return said
    }

    /// The window of the books, in front, where the sheet opens.
    private func showBooks() {
        NSApplication.shared.windows
            .first { $0.styleMask.contains(.resizable) && $0.isVisible && !($0.identifier?.rawValue.contains("Settings") ?? false) }?
            .makeKeyAndOrderFront(nil)
    }
}

// MARK: - Appearance and keys

/// How hearth draws itself, and the keys that matter most, with every key a click away.
private struct AppearancePane: View {
    @AppStorage(Theme.key) private var theme = Theme.mac.rawValue
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        PaneBody {
            PaneHeading(title: "Appearance", first: true)
            HStack(spacing: 12) {
                Text("Theme")
                    .foregroundStyle(Palette.ink2)
                    .frame(width: 112, alignment: .leading)
                Picker("Theme", selection: $theme) {
                    ForEach(Theme.allCases, id: \.rawValue) { choice in
                        Text(choice.title).tag(choice.rawValue)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .fixedSize()
                .accessibilityIdentifier("settings.theme")
                Spacer(minLength: 0)
            }
            .frame(minHeight: 30)
            .onChange(of: theme) { _, chosen in Theme(rawValue: chosen)?.apply() }
            PaneHeading(title: "Keys")
            Grid(alignment: .leading, horizontalSpacing: 24, verticalSpacing: 0) {
                ForEach(Array(stride(from: 0, to: KeysWindow.essentials.count, by: 2)), id: \.self) { index in
                    GridRow {
                        key(KeysWindow.essentials[index])
                        if index + 1 < KeysWindow.essentials.count {
                            key(KeysWindow.essentials[index + 1])
                        } else {
                            Color.clear.frame(height: 1)
                        }
                    }
                }
            }
            Button("Show Every Key") { openWindow(id: KeysWindow.id) }
                .buttonStyle(SmallButtonStyle())
                .padding(.top, 14)
                .accessibilityIdentifier("settings.keys")
        }
    }

    private func key(_ key: (keys: String, does: String)) -> some View {
        HStack(spacing: 8) {
            Keycap(key.keys)
                .frame(width: 90, alignment: .leading)
            Text(key.does)
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
            Spacer(minLength: 0)
        }
        .frame(minHeight: 30)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
        .accessibilityElement(children: .combine)
    }
}

/// How hearth draws itself: as the Mac is set, or always light or dark. Kept for the app, not
/// for a set of books.
enum Theme: String, CaseIterable {
    case mac, light, dark

    static let key = "theme"

    var title: String {
        switch self {
        case .mac: "Match the Mac"
        case .light: "Light"
        case .dark: "Dark"
        }
    }

    /// Draws the app so.
    @MainActor
    func apply() {
        switch self {
        case .mac: NSApplication.shared.appearance = nil
        case .light: NSApplication.shared.appearance = NSAppearance(named: .aqua)
        case .dark: NSApplication.shared.appearance = NSAppearance(named: .darkAqua)
        }
    }

    /// The theme chosen, drawn as the app starts.
    @MainActor
    static func applySaved() {
        (UserDefaults.standard.string(forKey: key).flatMap(Theme.init(rawValue:)) ?? .mac).apply()
    }
}
