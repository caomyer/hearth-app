import HearthKit
import SwiftUI

/// Whose each of the member's connected accounts nobody has claimed yet is, what the household
/// calls it and where the books keep it, after the first run: the first run's Whose step, its
/// columns and its rules, in a sheet (`HearthKit.Claiming`). One claim says all of them, or
/// none; a refusal about one account is said under its field, in the engine's words.
struct ClaimStep: View {
    @Bindable var claiming: Claiming
    /// Done once whose they are is said, or nothing waits.
    let done: () -> Void
    /// Leaves them nobody's, to be said from Accounts later.
    let notNow: () -> Void
    /// Said when the engine answered something nobody could act on.
    @State private var stopped = false

    /// The sheet's width: the whose step's columns, inside its margins.
    static let width: CGFloat = whoseWidth + 40

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text(ClaimWords.title)
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityIdentifier("claim.title")
                Text(ClaimWords.lede)
                    .foregroundStyle(Palette.ink2)
                    .lineSpacing(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let said = claiming.refused(.step) ?? (stopped ? ClaimStep.stoppedSaid : nil) {
                SetupRefused(said: said, identifier: "claim.refused.step")
            }
            let unsaid = claiming.unsaid
            if unsaid.count < 4 {
                WhoseTable(claiming: claiming, accounts: unsaid, ids: "claim")
            } else {
                // More than fit in the smallest window scroll, the sheet's foot staying in view.
                ScrollView { WhoseTable(claiming: claiming, accounts: unsaid, ids: "claim") }
                    .frame(maxHeight: 330)
            }
            WhoseFixed()
            HStack(spacing: 8) {
                Spacer()
                Button("Not Now") {
                    claiming.reset()
                    notNow()
                }
                .buttonStyle(SecondaryButtonStyle())
                .keyboardShortcut(.cancelAction)
                .disabled(claiming.isBusy)
                .help("Leave them nobody's for now: Accounts asks again")
                .accessibilityIdentifier("claim.notNow")
                Button {
                    Task { await save() }
                } label: {
                    HStack(spacing: 8) {
                        if claiming.isBusy { ProgressView().controlSize(.small) }
                        Text("Save")
                    }
                }
                .buttonStyle(PrimaryButtonStyle())
                .keyboardShortcut(.defaultAction)
                .disabled(claiming.isBusy || unsaid.isEmpty)
                .accessibilityIdentifier("claim.save")
            }
            .padding(.top, 8)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("claim.step")
    }

    private static let stoppedSaid = "Hearth could not say whose they are. Try again in a moment."

    private func save() async {
        stopped = false
        switch await claiming.claim() {
        case .claimed, .nothing: done()
        case .refused: break
        case .stopped: stopped = true
        }
    }
}

/// The sheet over the books Accounts' line opens.
struct ClaimSheet: View {
    let claiming: Claiming
    let close: () -> Void

    var body: some View {
        ClaimStep(claiming: claiming, done: close, notNow: close)
            .font(.system(size: 13))
            .foregroundStyle(Palette.ink)
            .padding(20)
            .frame(width: ClaimStep.width, alignment: .leading)
            .background(Palette.surface)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("claim.sheet")
            .task { await claiming.whose.refresh() }
    }
}

/// Accounts' one quiet line while some of the member's connected accounts are nobody's yet, as a
/// bank connected after the first run leaves them, or one whose accounts arrived since: how many,
/// at which banks, and the way to say whose they are. Never a sheet of its own on opening.
struct UnclaimedLine: View {
    let claiming: Claiming
    /// The room kept beside the line while it is shown, on the side given.
    var gap: (edges: Edge.Set, length: CGFloat) = (.bottom, 14)
    @Environment(Navigator.self) private var navigator

    var body: some View {
        let unsaid = claiming.unsaid
        VStack(spacing: 0) {
            if let said = ClaimWords.waiting(unsaid) {
                HStack(spacing: 10) {
                    Image(systemName: "building.columns")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .accessibilityHidden(true)
                    // Never held to its height at no width: a window's least size is worked out
                    // so, and the line would then ask for a window taller than any screen.
                    Text(said)
                        .font(.system(size: 12.5))
                        .foregroundStyle(Palette.ink2)
                        .lineLimit(2)
                        // Its own, wherever it is drawn, a centred empty screen's among them.
                        .multilineTextAlignment(.leading)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityIdentifier("accounts.unclaimed.said")
                    Button(ClaimWords.sayWhose(unsaid)) { navigator.claimShown = true }
                        .buttonStyle(SmallButtonStyle())
                        .accessibilityIdentifier("accounts.unclaimed.sayWhose")
                }
                .padding(.leading, 12)
                .padding(.trailing, 8)
                .padding(.vertical, 7)
                .background(RoundedRectangle(cornerRadius: 8).fill(Palette.sunk))
                .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Palette.line, lineWidth: 1))
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("accounts.unclaimed")
                .padding(gap.edges, gap.length)
            } else {
                // Nothing to say, but still here, so it keeps asking.
                Color.clear.frame(height: 0)
            }
        }
        // Kept current while Accounts is shown: a sync brings a new bank's accounts in.
        .task { await claiming.whose.watch() }
    }
}
