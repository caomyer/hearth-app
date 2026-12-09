import AppKit
import HearthKit
import SwiftUI

/// "Connect a bank", wherever it is offered: on Accounts, in Settings' Banks and on the first
/// run's Banks step, one button for one flow (`HearthKit.ConnectFlow`). It reads "Finish
/// connecting" while a connection begun before waits, which it then finishes rather than begin
/// another, so no connection is ever spent twice.
struct ConnectButton<Style: ButtonStyle>: View {
    let session: Session
    let style: Style
    var identifier = "connect.button"

    var body: some View {
        let flow = session.connect!
        Button {
            ConnectHost.showBooks()
            Task { await flow.begin() }
        } label: {
            Label(flow.buttonTitle, systemImage: flow.waiting ? "arrow.clockwise" : "plus")
        }
        .buttonStyle(style)
        .disabled(flow.isRunning || session.isRestarting)
        .help(
            flow.waiting
                ? "Finish the connection you began in your browser"
                : "Sign in to your bank in your browser, through Plaid, to connect it")
        .accessibilityIdentifier(identifier)
        .task(id: session.desk.map(ObjectIdentifier.init)) { await flow.refresh() }
    }
}

/// Where connecting a bank is drawn: the native confirmation the first time, and the sheet
/// over the window while a connection is under way and once it has ended. Closing the window
/// ends a connection under way; quitting ends it too (`LinkProcess`).
struct ConnectHost: ViewModifier {
    let session: Session

    func body(content: Content) -> some View {
        let flow = session.connect!
        content
            .alert(
                "Connect a bank?",
                isPresented: Binding(
                    get: { if case .confirming = flow.phase { true } else { false } },
                    set: { shown in if !shown, case .confirming = flow.phase { flow.cancel() } }),
                presenting: confirming(flow)
            ) { _ in
                Button("Connect") { flow.confirm() }
                    .keyboardShortcut(.defaultAction)
                Button("Cancel", role: .cancel) { flow.cancel() }
            } message: { account in
                Text(ConnectWords.confirmation(account))
            }
            .sheet(
                isPresented: Binding(
                    get: { flow.isPresented && confirming(flow) == nil },
                    set: { shown in if !shown { flow.isRunning ? flow.cancel() : flow.dismiss() } })
            ) {
                ConnectSheet(session: session, flow: flow)
                    .interactiveDismissDisabled(flow.isRunning)
            }
            .onDisappear { flow.cancel() }
            .task { await ConnectLaunch.run(session) }
            .task { await ClaimLaunch.run(session) }
    }

    private func confirming(_ flow: ConnectFlow) -> PlaidAccounts.Account? {
        if case .confirming(let account) = flow.phase { account } else { nil }
    }

    /// The window of the books, in front, where the sheet opens, as from Settings.
    @MainActor
    static func showBooks() {
        NSApplication.shared.windows
            .first {
                $0.styleMask.contains(.resizable) && $0.isVisible
                    && !($0.identifier?.rawValue.contains("Settings") ?? false) && $0.title != "Settings"
            }?
            .makeKeyAndOrderFront(nil)
    }
}

/// The sheet: what is happening now, in one plain sentence, and what can be done.
struct ConnectSheet: View {
    let session: Session
    let flow: ConnectFlow
    @Environment(\.openSettings) private var openSettings

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            switch flow.phase {
            case .idle, .confirming:
                EmptyView()
            case .starting:
                ConnectWorking(title: "Starting a connection", detail: "Asking Plaid for your bank's sign-in.")
                ConnectFoot {
                    Spacer()
                    cancel
                }
            case .opening(let opening) where opening.isStandIn:
                StandInBanks(flow: flow, opening: opening) { cancel }
            case .opening(let opening):
                InBrowser(opening: opening, flow: flow) { cancel }
            case .choosing(_, let bank):
                ConnectWorking(
                    title: bank == nil ? "Closing Link" : "Connecting your bank",
                    detail: "Waiting for Plaid to say how it went.")
                ConnectFoot {
                    Spacer()
                    cancel
                }
            case .ended(.connected) where claiming != nil:
                // Its accounts arrived, nobody's yet: whose they are follows on, in this sheet.
                ClaimStep(claiming: claiming!, done: flow.dismiss, notNow: flow.dismiss)
            case .ended(let outcome):
                ended(ConnectWords.ended(outcome, asks: session.consent.transactions, firstRun: session.screen == .firstRun),
                      outcome: outcome)
                if outcome == .connected, session.screen != .firstRun, session.consent.transactions,
                    session.desk?.bringingIn == true
                {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text(ClaimWords.arriving)
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink3)
                    }
                    .padding(.leading, 44)
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("connect.arriving")
                }
            case .notSignedIn(let outcome):
                ended(ConnectWords.notSignedIn(outcome), outcome: nil)
            case .stopped:
                ended(ConnectWords.stopped(waiting: flow.waiting), outcome: nil)
            case .sample:
                ended(ConnectWords.sample, outcome: nil)
            }
        }
        .font(.system(size: 13))
        .foregroundStyle(Palette.ink)
        .padding(20)
        .frame(width: claiming == nil ? 440 : ClaimStep.width, alignment: .leading)
        .background(Palette.surface)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connect.sheet")
    }

    /// Once a bank is connected after the first run and hearth may ask the banks, the member's
    /// accounts nobody has claimed yet, its own among them, once the bridge has brought them in:
    /// whose they are is asked next, in this sheet.
    private var claiming: Claiming? {
        guard case .ended(.connected) = flow.phase, session.screen != .firstRun, session.consent.transactions,
            let desk = session.desk, !desk.bringingIn, let claiming = desk.claiming, !claiming.unsaid.isEmpty
        else { return nil }
        return claiming
    }

    private var cancel: some View {
        Button("Cancel") { flow.cancel() }
            .buttonStyle(SecondaryButtonStyle())
            .keyboardShortcut(.cancelAction)
            .accessibilityIdentifier("connect.cancel")
    }

    @ViewBuilder
    private func ended(_ said: ConnectWords.Said, outcome: LinkOutcome?) -> some View {
        HStack(alignment: .top, spacing: 12) {
            ConnectMark(good: outcome == .connected)
            VStack(alignment: .leading, spacing: 4) {
                ConnectHeading(text: said.title)
                ConnectSaid(text: said.sentence)
            }
        }
        ConnectFoot {
            Spacer()
            switch said.next {
            case .done:
                Button("Done") { flow.dismiss() }
                    .buttonStyle(PrimaryButtonStyle())
                    .keyboardShortcut(.defaultAction)
                    .accessibilityIdentifier("connect.done")
            case .again:
                Button("Close") { flow.dismiss() }
                    .buttonStyle(SecondaryButtonStyle())
                    .keyboardShortcut(.cancelAction)
                    .accessibilityIdentifier("connect.done")
                Button(flow.waiting ? "Finish Connecting" : "Try Again") { Task { await flow.begin() } }
                    .buttonStyle(PrimaryButtonStyle())
                    .keyboardShortcut(.defaultAction)
                    .accessibilityIdentifier("connect.again")
            case .settings:
                Button("Done") { flow.dismiss() }
                    .buttonStyle(SecondaryButtonStyle())
                    .keyboardShortcut(.cancelAction)
                    .accessibilityIdentifier("connect.done")
                Button("Open Settings") {
                    flow.dismiss()
                    SettingsRoute.shared.pane = .banks
                    openSettings()
                }
                .buttonStyle(PrimaryButtonStyle())
                .keyboardShortcut(.defaultAction)
                .accessibilityIdentifier("connect.settings")
            case .keys:
                Button("Close") { flow.dismiss() }
                    .buttonStyle(SecondaryButtonStyle())
                    .keyboardShortcut(.cancelAction)
                    .accessibilityIdentifier("connect.done")
                Button(KeyWords.enter(replacing: false)) {
                    flow.dismiss()
                    SettingsRoute.shared.pane = .banks
                    SettingsRoute.shared.entersKeys = true
                    openSettings()
                }
                .buttonStyle(PrimaryButtonStyle())
                .keyboardShortcut(.defaultAction)
                .accessibilityIdentifier("connect.keys")
            }
        }
    }
}

/// Link open in the person's own browser: a calm wait, the page a click away again, and Cancel.
private struct InBrowser<Cancel: View>: View {
    let opening: LinkOpening
    let flow: ConnectFlow
    @ViewBuilder let cancel: Cancel

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: "safari")
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(Palette.accent)
                .frame(width: 32, height: 32)
                .background(RoundedRectangle(cornerRadius: 8).fill(Palette.accentBackground))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                ConnectHeading(text: "Finish in your browser")
                ConnectSaid(text: ConnectWords.browser(resumed: opening.resumed))
            }
        }
        HStack(spacing: 8) {
            ProgressView().controlSize(.small)
            Text("Waiting for your bank")
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
        }
        .padding(.leading, 44)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("connect.waiting")
        ConnectFoot {
            Button("Open the Page Again") { flow.reopen() }
                .buttonStyle(SecondaryButtonStyle())
                .accessibilityIdentifier("connect.reopen")
            Spacer()
            cancel
        }
    }
}

/// The stand-in for Plaid: its invented banks, one click each, or Link closed in it.
private struct StandInBanks<Cancel: View>: View {
    let flow: ConnectFlow
    let opening: LinkOpening
    @ViewBuilder let cancel: Cancel

    var body: some View {
        ConnectHeading(text: "Choose a bank")
        ConnectSaid(text: ConnectWords.standIn)
        VStack(spacing: 0) {
            ForEach(Array(opening.banks.enumerated()), id: \.element.id) { index, bank in
                Button { flow.choose(bank.id) } label: {
                    HStack(spacing: 12) {
                        Text(String(bank.name.prefix(1)))
                            .font(.system(size: 13, weight: .bold))
                            .foregroundStyle(Palette.accent)
                            .frame(width: 30, height: 30)
                            .background(RoundedRectangle(cornerRadius: 8).fill(Palette.accentBackground))
                            .accessibilityHidden(true)
                        Text(bank.name).fontWeight(.medium).foregroundStyle(Palette.ink)
                        Spacer(minLength: 0)
                        Image(systemName: "chevron.right")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(Palette.ink3)
                            .accessibilityHidden(true)
                    }
                    .padding(.horizontal, 12)
                    .frame(minHeight: 46)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .overlay(alignment: .top) {
                    if index > 0 { Rectangle().fill(Palette.line).frame(height: 1) }
                }
                .accessibilityLabel(bank.name)
                .accessibilityIdentifier("connect.bank.\(bank.id)")
            }
        }
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.line, lineWidth: 1))
        .padding(.top, 2)
        ConnectFoot {
            Button("Close Without Choosing") { flow.choose(nil) }
                .buttonStyle(QuietButtonStyle())
                .accessibilityIdentifier("connect.closeLink")
            Spacer()
            cancel
        }
    }
}

/// How it ended: a check where a bank was connected, else a quiet mark.
private struct ConnectMark: View {
    let good: Bool

    var body: some View {
        Image(systemName: good ? "checkmark" : "building.columns")
            .font(.system(size: 14, weight: .semibold))
            .foregroundStyle(good ? Palette.favourable : Palette.ink2)
            .frame(width: 32, height: 32)
            .background(RoundedRectangle(cornerRadius: 8).fill(good ? Palette.favourable.opacity(0.12) : Palette.sunk))
            .accessibilityHidden(true)
    }
}

private struct ConnectHeading: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 17, weight: .semibold))
            .foregroundStyle(Palette.ink)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("connect.title")
    }
}

private struct ConnectSaid: View {
    let text: String

    var body: some View {
        Text(text)
            .foregroundStyle(Palette.ink2)
            .lineSpacing(2)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier("connect.said")
    }
}

private struct ConnectFoot<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        HStack(spacing: 8) { content }
            .padding(.top, 8)
    }
}

private struct ConnectWorking: View {
    let title: String
    let detail: String

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            ProgressView().controlSize(.small).frame(width: 32, height: 32)
            VStack(alignment: .leading, spacing: 4) {
                ConnectHeading(text: title)
                ConnectSaid(text: detail)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("connect.working")
    }
}
