import AppKit
import HearthKit
import SwiftUI

/// The toolbar's one Banks status item, on every screen of the books: when the banks were last
/// updated, or, in amber, that a bank needs the person; it opens how each of them stands, what
/// needs the person first, and the control that asks them again now (`BanksPanel`, which the
/// books' window draws under the toolbar, its trailing edge on the window's).
///
/// With asking switched off it says so plainly, as the person's own choice, and its popover
/// leads to Settings, where it is switched on: nothing here looks like a sync that does not
/// happen. Only what needs the person, a bank to sign in to again or an update that went
/// wrong, is drawn as a warning.
struct SyncControl: View {
    let model: SyncModel
    /// The sample's banks are invented, and said to be.
    let isSample: Bool
    /// Whether the popover is open: the window's, so the Needs you list on Home opens it too,
    /// and the item drawn anew as it changes keeps it open.
    @Binding var shown: Bool
    /// When a click elsewhere last closed the panel, which a click on this item may have been.
    var closedAt: () -> Date? = { nil }


    private var label: String { model.label(sample: isSample) }
    private var attention: Bool { model.needsAttention(sample: isSample) }

    var body: some View {
        if model.banks != nil {
            HStack(spacing: 0) {
                Button {
                    // The click that just closed the panel, landing here, closes it and no more.
                    if !shown, let closed = closedAt(), Date.now.timeIntervalSince(closed) < 0.4 { return }
                    shown.toggle()
                    // The toolbar takes a click in a window behind another, the panel under it
                    // does not: the window comes to the front, so the panel's first click acts.
                    if shown {
                        NSApp.activate()
                        (NSApp.mainWindow ?? NSApp.windows.first { $0.isVisible && $0.canBecomeMain })?
                            .makeKeyAndOrderFront(nil)
                    }
                } label: {
                    BanksPill(label: label, attention: attention, syncing: model.isSyncing, quiet: !model.mayAsk)
                }
                .buttonStyle(.plain)
                .help("How your banks stand")
                // A button in the toolbar is read as one element: its words are the control's.
                .accessibilityLabel(label)
                .accessibilityValue(attention ? "Needs you" : "")
                .accessibilityIdentifier("sync.status")
                // A toolbar item keeps the accessibility of the view it first showed, so what it
                // says is a new view each time it changes: VoiceOver, and the tests, then read
                // what is on screen.
                .id(Appearance(label: label, attention: attention, syncing: model.isSyncing, mayAsk: model.mayAsk))
            }
            .onAppear {
                // A debug build asked to show how the banks stand shows it once they are known.
                if DebugLaunch.showSync { shown = true }
            }
            .onChange(of: model.answered) {
                // The person asked; what came of it is said where they asked.
                shown = true
            }
        }
    }
}

/// Everything the item says, which is its identity.
private struct Appearance: Hashable {
    let label: String
    let attention: Bool
    let syncing: Bool
    let mayAsk: Bool
}

/// The item's face: a dot, green while the banks are current, amber when one needs the
/// person, grey when Hearth is not asking them; and its one line.
private struct BanksPill: View {
    let label: String
    let attention: Bool
    let syncing: Bool
    let quiet: Bool

    var body: some View {
        HStack(spacing: 7) {
            if syncing {
                ProgressView()
                    .controlSize(.mini)
                    .frame(width: 10, height: 10)
                    .accessibilityIdentifier("sync.progress")
            } else {
                Circle()
                    .fill(attention ? Palette.warningLine : quiet ? Palette.ink3 : Palette.favourable)
                    .frame(width: 7, height: 7)
            }
            Text(label)
                .font(.system(size: 12.5))
                .foregroundStyle(attention ? Palette.warning : Palette.ink2)
                .monospacedDigit()
                .lineLimit(1)
        }
        .padding(.leading, attention ? 10 : 4)
        .padding(.trailing, attention ? 12 : 6)
        .frame(height: 28)
        // On the toolbar's capsule; amber of its own when a bank needs the person, in place of
        // the toolbar's (`BanksItem`). Its edge is a capsule of the edge's colour under the
        // ground's, a point smaller: a stroked capsule drew a second sliver of edge at each end
        // here, as the toolbar draws its items.
        .background {
            if attention {
                Capsule().fill(Palette.warningLine.opacity(0.7))
                    .overlay(Capsule().fill(Palette.warningBackground).padding(1))
            }
        }
        .contentShape(Capsule())
        .fixedSize()
    }
}

/// How each of the viewer's banks stands: what needs them first, then every bank and when it
/// was last updated, what the last sync brought, and the way to ask again; a bank of the
/// person's own to sign in to again is signed in to from its line, the panel closing as the
/// sheet opens over the window.
struct BanksPanel: View {
    let model: SyncModel
    let isSample: Bool
    let session: Session
    /// Closes the panel.
    let close: () -> Void
    let openSettings: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Text(isSample ? "The sample's banks" : "Banks")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                action
            }
            .padding(.horizontal, 14)
            .frame(height: 46)
            if let banks = model.banks {
                ForEach(banks.notes(sample: isSample), id: \.self) { note in
                    rule
                    NoteLine(note: note, session: session, close: close)
                }
                if banks.banks.isEmpty {
                    rule
                    Text(
                        isSample
                            ? "The sample has no bank connected."
                            : "You have no bank connected. Connect one from Accounts, or in Settings, Banks.")
                        .font(.system(size: 13))
                        .foregroundStyle(Palette.ink2)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(14)
                }
                ForEach(banks.banks) { bank in
                    rule
                    BankLine(bank: bank, isSample: isSample)
                }
                // Each bank says what it brought; with several, so does the whole.
                if !model.isSyncing, banks.banks.count > 1, let arrived = banks.arrived {
                    rule
                    Text(arrived)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink2)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .accessibilityIdentifier("sync.arrived")
                }
            }
            rule
            footer
        }
        .frame(width: 372, alignment: .leading)
        .background(Palette.surface)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.lineStrong, lineWidth: 1))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("sync.panel")
    }

    private var rule: some View {
        Rectangle().fill(Palette.line).frame(height: 1)
    }

    @ViewBuilder
    private var action: some View {
        if model.mayAsk {
            if model.isSyncing {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.mini)
                    Text("Updating\u{2026}")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink2)
                }
            }
            Button("Update now") { Task { await model.syncNow() } }
                .buttonStyle(SmallButtonStyle())
                .disabled(!model.canSyncNow)
                .keyboardShortcut(.defaultAction)
                .help("Ask your banks for anything new")
                .accessibilityIdentifier("sync.now")
        } else {
            // Not a sync that will not happen: the way to where asking is switched on.
            Button("Open Settings", action: openSettings)
                .buttonStyle(SmallButtonStyle())
                .keyboardShortcut(.defaultAction)
                .help("Hearth is not asking your banks. You can let it in Settings.")
                .accessibilityLabel("Open Settings to let hearth ask your banks")
                .accessibilityIdentifier("sync.settings")
        }
    }

    private var footer: some View {
        HStack(alignment: .firstTextBaseline, spacing: 4) {
            Text(explained)
                .fixedSize(horizontal: false, vertical: true)
        }
        .font(.system(size: 12))
        .foregroundStyle(Palette.ink2)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(Palette.sunk)
        .accessibilityIdentifier("sync.explained")
    }

    /// What Hearth asks the banks and when, in a sentence: the person's own choice, said as one.
    private var explained: String {
        if isSample {
            return model.mayAsk
                ? "They are invented, and nothing reaches Plaid."
                : "They are invented, and nothing reaches Plaid. Hearth asks them nothing until you let it in Settings."
        }
        return model.mayAsk
            ? "Hearth asks as it opens, each morning and when you press Update now, only for what Settings allows."
            : "Hearth is not asking your banks for anything. You can let it in Settings."
    }
}

/// One thing the banks say: amber when it needs the person, quiet when it only tells; a bank of
/// the person's own to sign in to again with the button that does it.
private struct NoteLine: View {
    let note: Banks.Note
    let session: Session
    let close: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Circle()
                .fill(note.needsYou ? Palette.warningLine : Palette.ink3)
                .frame(width: 8, height: 8)
                .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 4 }
                .accessibilityHidden(true)
            Text(note.text)
                .font(.system(size: 13))
                .foregroundStyle(note.needsYou ? Palette.ink : Palette.ink2)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("sync.trouble.text")
            if let bank = note.signIn {
                SignInAgainButton(
                    session: session, bank: bank, style: SmallButtonStyle(), identifier: "sync.signIn", then: close)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
        // With a button, its words and the button each are elements, so the button can be pressed.
        .accessibilityElement(children: note.signIn == nil ? .combine : .contain)
        .accessibilityIdentifier("sync.trouble")
    }
}

private struct BankLine: View {
    let bank: Bank
    let isSample: Bool

    /// Its own bank's sign-in is the one thing that leaves it behind; the sample's is invented.
    private var behind: Bool { !isSample && (bank.needsSignIn || bank.trouble == .signIn) }

    var body: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 2) {
                Text(bank.institution)
                    .font(.system(size: 13))
                    .foregroundStyle(Palette.ink)
                    .lineLimit(2)
                // The viewer's accounts it feeds, by name.
                if !bank.accounts.isEmpty {
                    Text(bank.accounts.map(\.name).formatted(.list(type: .and)))
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 12)
            VStack(alignment: .trailing, spacing: 2) {
                Text(bank.freshness())
                    .font(.system(size: 12))
                    .foregroundStyle(behind ? Palette.warning : Palette.ink2)
                    .monospacedDigit()
                    .fixedSize()
                if let added = bank.added {
                    Text(Banks.count(added))
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .fixedSize()
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .frame(minHeight: 50)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("sync.bank.\(bank.institution)")
    }
}
