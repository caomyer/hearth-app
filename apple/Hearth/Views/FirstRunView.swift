import HearthKit
import SwiftUI

/// The first run, where no household is yet: one sheet of steps, the steps above, the step
/// itself, and Back and on below (the mock's `#start`). It is the window's own content, as the
/// start and signing in are, so the window can be closed and the app quit from any step.
///
/// What a person types is handed to the engine and kept by neither: a password or a secret
/// lives in this view's state only until it is handed over, and is cleared then, whatever the
/// engine says.
struct FirstRunView: View {
    let run: FirstRun

    @State private var name = DebugLaunch.firstRunFill.name
    @State private var username = DebugLaunch.firstRunFill.username
    @State private var password = DebugLaunch.firstRunFill.password
    @State private var addsPartner = DebugLaunch.firstRunFill.partnerName != nil
    @State private var partnerName = DebugLaunch.firstRunFill.partnerName ?? ""
    @State private var partnerUsername = DebugLaunch.firstRunFill.partnerUsername ?? ""
    @State private var clientID = DebugLaunch.firstRunFill.clientID
    @State private var secret = DebugLaunch.firstRunFill.secret
    @State private var environment: String?
    @State private var forHousehold = false

    var body: some View {
        VStack(spacing: 0) {
            Steps(current: run.step)
            ScrollView {
                content
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 40)
                    .padding(.top, 26)
                    .padding(.bottom, 24)
            }
            .scrollBounceBehavior(.basedOnSize)
            Foot(
                step: run.step, canGoBack: run.canGoBack, isBusy: run.isBusy, primary: primaryTitle,
                back: run.back, primaryAction: { Task { await primary() } })
        }
        .frame(maxWidth: 820, maxHeight: 640)
        .background(RoundedRectangle(cornerRadius: 14).fill(Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Palette.line, lineWidth: 1))
        .clipShape(RoundedRectangle(cornerRadius: 14))
        .shadow(color: .black.opacity(0.12), radius: 12, y: 6)
        .shadow(color: .black.opacity(0.08), radius: 1.5, y: 1)
        .padding(.horizontal, 28)
        .padding(.top, 8)
        .padding(.bottom, 28)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .font(.system(size: 13))
        .navigationTitle("Set up hearth")
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("firstRun")
        .task {
            // A debug build asked for a step presses its way there as a person would.
            for press in DebugLaunch.firstRunPresses {
                switch press {
                case .primary: await primary()
                case .back: run.back()
                }
            }
        }
    }

    @ViewBuilder private var content: some View {
        switch run.step {
        case .welcome: Welcome(run: run)
        case .household:
            HouseholdStep(
                run: run, name: $name, username: $username, password: $password, addsPartner: $addsPartner,
                partnerName: $partnerName, partnerUsername: $partnerUsername)
        case .banks:
            BanksStep(
                run: run, clientID: $clientID, secret: $secret,
                environment: Binding(
                    get: { environment ?? run.plaid?.environments.first ?? "" }, set: { environment = $0 }),
                forHousehold: $forHousehold)
        }
    }

    private var hasTypedKeys: Bool {
        !clientID.trimmingCharacters(in: .whitespaces).isEmpty || !secret.isEmpty
    }

    private var primaryTitle: String {
        switch run.step {
        case .welcome: "Continue"
        case .household: "Continue"
        case .banks:
            if run.household?.keys == true { "Continue" } else if hasTypedKeys { "Save keys" } else { "Skip for now" }
        }
    }

    private func primary() async {
        switch run.step {
        case .welcome:
            await run.begin()
        case .household:
            let typed = (name, username, password)
            let partner = addsPartner ? (name: partnerName, username: partnerUsername) : nil
            // Handed over once, and let go here whatever the engine says.
            password = ""
            await run.settleHousehold(name: typed.0, username: typed.1, password: typed.2, partner: partner)
        case .banks:
            if run.household?.keys != true, hasTypedKeys {
                let typed = (clientID, secret)
                secret = ""
                let chosen = environment ?? run.plaid?.environments.first ?? ""
                await run.saveKeys(clientID: typed.0, secret: typed.1, environment: chosen, household: forHousehold)
                if run.household?.keys == true { clientID = "" }
            } else {
                await run.next()
            }
        }
    }
}

// MARK: - The frame

/// The steps of the first run this app has, each a bar and its name: the one shown, those done.
private struct Steps: View {
    let current: FirstRunStep

    var body: some View {
        HStack(spacing: 6) {
            ForEach(FirstRunStep.allCases, id: \.self) { step in
                VStack(alignment: .leading, spacing: 6) {
                    Capsule()
                        .fill(step <= current ? Palette.accent : Palette.line)
                        .opacity(step < current ? 0.45 : 1)
                        .frame(height: 4)
                    Text(step.title)
                        .font(.system(size: 11.5, weight: step == current ? .semibold : .regular))
                        .foregroundStyle(step == current ? Palette.ink : Palette.ink3)
                        .lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(step == current ? .isSelected : [])
                .accessibilityIdentifier("firstRun.step.\(step.rawValue)")
            }
        }
        .padding(.horizontal, 40)
        .padding(.top, 20)
    }
}

/// Where the first run is, Back, and the one thing to do next.
private struct Foot: View {
    let step: FirstRunStep
    let canGoBack: Bool
    let isBusy: Bool
    let primary: String
    let back: () -> Void
    let primaryAction: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            Text(FirstRunWords.place(of: step))
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .accessibilityIdentifier("firstRun.place")
            Spacer(minLength: 0)
            Button("Back", action: back)
                .buttonStyle(SecondaryButtonStyle())
                .disabled(!canGoBack || isBusy)
                .opacity(canGoBack ? 1 : 0.45)
                .accessibilityIdentifier("firstRun.back")
            Button(action: primaryAction) {
                HStack(spacing: 8) {
                    if isBusy {
                        ProgressView().controlSize(.small)
                    }
                    Text(primary)
                }
            }
            .buttonStyle(PrimaryButtonStyle())
            .keyboardShortcut(.defaultAction)
            .disabled(isBusy)
            .accessibilityIdentifier("firstRun.continue")
        }
        .padding(.leading, 40)
        .padding(.trailing, 24)
        .frame(height: 64)
        .background(Palette.surface)
        .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
    }
}

/// A step's heading and the line under it.
private struct Heading: View {
    let title: String
    let lede: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(.system(size: 24, weight: .semibold))
                .tracking(-0.36)
                .foregroundStyle(Palette.ink)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("firstRun.title")
            Text(lede)
                .font(.system(size: 13.5))
                .foregroundStyle(Palette.ink2)
                .lineSpacing(3)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: 520, alignment: .leading)
        }
    }
}

// MARK: - Welcome

private struct Welcome: View {
    @Bindable var run: FirstRun

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Heading(
                title: "Welcome to hearth",
                lede: "Your household's money in one place, kept as real books underneath. How would you like to begin?")
            VStack(spacing: 10) {
                Choice(
                    symbol: "building.columns", title: "Start with my banks",
                    detail: "Connect your banks, and hearth sorts what they send.",
                    chosen: run.way == .banks, identifier: "firstRun.choice.banks"
                ) { run.way = .banks }
                Choice(
                    symbol: "book.closed", title: "Bring my existing ledger",
                    detail: "Import a beancount ledger. hearth keeps it as it is and carries it on from today.",
                    chosen: run.way == .ledger, identifier: "firstRun.choice.ledger"
                ) { run.way = .ledger }
                Choice(
                    symbol: "sparkles", title: "Look around a sample household first",
                    detail: "Every name and figure is invented. Nothing is connected.",
                    chosen: run.way == .sample, identifier: "start.sample"
                ) { run.way = .sample }
            }
            .frame(maxWidth: 620)
            .padding(.top, 22)
        }
    }
}

/// One way to begin, chosen as a radio button is.
private struct Choice: View {
    let symbol: String
    let title: String
    let detail: String
    let chosen: Bool
    let identifier: String
    let choose: () -> Void

    var body: some View {
        Button(action: choose) {
            HStack(spacing: 14) {
                Image(systemName: symbol)
                    .font(.system(size: 17))
                    .foregroundStyle(Palette.accent)
                    .frame(width: 40, height: 40)
                    .background(RoundedRectangle(cornerRadius: 10).fill(Palette.sunk))
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(Palette.ink)
                    Text(detail)
                        .font(.system(size: 12.5))
                        .foregroundStyle(Palette.ink2)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Radio(on: chosen)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
            .background(
                RoundedRectangle(cornerRadius: 12)
                    .fill(chosen ? Palette.accentBackground.opacity(0.55) : Palette.surface))
            .overlay(
                RoundedRectangle(cornerRadius: 12)
                    .strokeBorder(chosen ? Palette.accent : Palette.lineStrong, lineWidth: chosen ? 2 : 1))
            .contentShape(RoundedRectangle(cornerRadius: 12))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(chosen ? [.isButton, .isSelected] : .isButton)
        .accessibilityIdentifier(identifier)
    }
}

private struct Radio: View {
    let on: Bool

    var body: some View {
        ZStack {
            Circle()
                .fill(on ? Palette.accent : Color.clear)
                .overlay(Circle().strokeBorder(on ? Palette.accent : Palette.control, lineWidth: 1.5))
            if on {
                Circle().fill(Palette.onAccent).frame(width: 6, height: 6)
            }
        }
        .frame(width: 18, height: 18)
        .accessibilityHidden(true)
    }
}

// MARK: - The household

private struct HouseholdStep: View {
    let run: FirstRun
    @Binding var name: String
    @Binding var username: String
    @Binding var password: String
    @Binding var addsPartner: Bool
    @Binding var partnerName: String
    @Binding var partnerUsername: String

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Heading(title: "Your household", lede: "Who keeps money here. You can add a partner now or later.")
            if let said = run.refused(.step) {
                Refused(said: said, identifier: "firstRun.refused.step").padding(.top, 14)
            }
            VStack(alignment: .leading, spacing: 12) {
                if let you = run.household?.you {
                    Row(label: "You") { SettledField(text: "\(you.name), signed in as \(you.username)", identifier: "firstRun.founder") }
                } else {
                    Row(label: "Your name", refused: run.refused(.name), field: "name") {
                        TypedField(text: $name, identifier: "firstRun.name", label: "Your name", invalid: run.refused(.name) != nil)
                    }
                    Row(label: "Username", refused: run.refused(.username), field: "username") {
                        TypedField(text: $username, identifier: "firstRun.username", label: "Username", invalid: run.refused(.username) != nil)
                    }
                    Row(label: "Password", refused: run.refused(.password), field: "password") {
                        TypedField(
                            text: $password, identifier: "firstRun.password", label: "Password", secure: true,
                            invalid: run.refused(.password) != nil)
                    }
                }
                if let others = run.household?.others, !others.isEmpty {
                    Row(label: "A partner") {
                        SettledField(text: others.map(\.name).formatted(.list(type: .and)), identifier: "firstRun.partner.added")
                    }
                    if let said = run.partnerSaid {
                        Row(label: "") {
                            Text(said)
                                .font(.system(size: 12.5))
                                .foregroundStyle(Palette.ink2)
                                .lineSpacing(2)
                                .fixedSize(horizontal: false, vertical: true)
                                .accessibilityIdentifier("firstRun.partner.said")
                        }
                    }
                } else {
                    Row(label: "A partner") {
                        Segmented(
                            options: [("now", "Add now"), ("later", "Later")], chosen: addsPartner ? "now" : "later",
                            identifier: "firstRun.partner"
                        ) { addsPartner = $0 == "now" }
                    }
                    if addsPartner {
                        Row(label: "Their name", refused: run.refused(.partnerName), field: "partnerName") {
                            TypedField(
                                text: $partnerName, identifier: "firstRun.partnerName", label: "Their name",
                                invalid: run.refused(.partnerName) != nil)
                        }
                        Row(label: "Their username", refused: run.refused(.partnerUsername), field: "partnerUsername") {
                            TypedField(
                                text: $partnerUsername, identifier: "firstRun.partnerUsername", label: "Their username",
                                invalid: run.refused(.partnerUsername) != nil)
                        }
                    }
                }
            }
            .padding(.top, 20)
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Image(systemName: "lock")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Palette.privacy)
                    .accessibilityHidden(true)
                Text("Each person's own accounts are private to them, joint accounts are shared, and the household total includes everything.")
                    .foregroundStyle(Palette.ink2)
                    .lineSpacing(3)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: 560, alignment: .leading)
            .padding(.top, 22)
            if let partner = partnerShown {
                Whose(you: youShown, partner: partner).padding(.top, 14)
            }
        }
    }

    private var youShown: String {
        let typed = name.trimmingCharacters(in: .whitespaces)
        return run.household?.you.name ?? (typed.isEmpty ? "You" : typed)
    }

    /// The partner the three kinds of account are said for: the one added, or the one named.
    private var partnerShown: String? {
        if let added = run.household?.others.first?.name { return added }
        let typed = partnerName.trimmingCharacters(in: .whitespaces)
        return addsPartner && !typed.isEmpty ? typed : nil
    }
}

/// Who sees an account of each kind: one's own, a joint one, and the partner's.
private struct Whose: View {
    let you: String
    let partner: String

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            box(owners: [you], title: "Mine", says: "\(first(you)) sees in full")
            box(owners: [you, partner], title: "Joint", says: "Both see in full")
            box(owners: [partner], title: "\(first(partner))'s", says: "\(first(you)) sees only its total")
        }
        .frame(maxWidth: 620)
        .accessibilityIdentifier("firstRun.whose")
    }

    private func first(_ name: String) -> String {
        name.split(separator: " ").first.map(String.init) ?? name
    }

    private func box(owners: [String], title: String, says: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                HStack(spacing: -5) {
                    ForEach(Array(owners.enumerated()), id: \.offset) { _, owner in
                        Circle()
                            .fill(owner == you ? Palette.who1 : Palette.who2)
                            .frame(width: 12, height: 12)
                            .overlay(Circle().strokeBorder(Palette.surface, lineWidth: 1.5))
                    }
                }
                Text(title).fontWeight(.semibold).foregroundStyle(Palette.ink)
            }
            Text(says).foregroundStyle(Palette.ink2)
        }
        .font(.system(size: 12.5))
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.line, lineWidth: 1))
        .accessibilityElement(children: .combine)
    }
}

// MARK: - The banks

private struct BanksStep: View {
    let run: FirstRun
    @Binding var clientID: String
    @Binding var secret: String
    @Binding var environment: String
    @Binding var forHousehold: Bool

    /// Whether the founder's next connection has a Plaid account to go through.
    private var saved: Bool { run.household?.keys == true && run.plaid?.used != nil }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Heading(
                title: "Your Plaid account",
                lede: saved
                    ? "hearth reaches your banks through this Plaid account."
                    : "hearth reaches your banks through a Plaid account of your own. Enter its keys, from Plaid's dashboard, or skip this for now.")
            if let plaid = run.plaid, let account = plaid.used, saved {
                HStack(spacing: 12) {
                    Image(systemName: "key")
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(Palette.accent)
                        .frame(width: 32, height: 32)
                        .background(RoundedRectangle(cornerRadius: 8).fill(Palette.accentBackground))
                    VStack(alignment: .leading, spacing: 2) {
                        Text(FirstRunWords.whose(plaid.using)).fontWeight(.semibold).foregroundStyle(Palette.ink)
                        Text(FirstRunWords.plaid(account))
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink3)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Label("Saved", systemImage: "checkmark")
                        .font(.system(size: 12.5, weight: .medium))
                        .foregroundStyle(Palette.favourable)
                }
                .padding(.horizontal, 14)
                .frame(minHeight: 54)
                .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.line, lineWidth: 1))
                .frame(maxWidth: 620)
                .padding(.top, 18)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("firstRun.keysSaved")
                // Connecting each bank, and the accounts each reaches, follow here.
            } else {
                if let said = run.refused(.keys) {
                    Refused(said: said, identifier: "firstRun.refused.keys")
                        .frame(maxWidth: 620, alignment: .leading)
                        .padding(.top, 14)
                }
                VStack(alignment: .leading, spacing: 12) {
                    Row(label: "Client ID") {
                        TypedField(
                            text: $clientID, identifier: "firstRun.clientID", label: "Client ID",
                            invalid: run.refused(.keys) != nil)
                    }
                    Row(label: "Secret") {
                        TypedField(
                            text: $secret, identifier: "firstRun.secret", label: "Secret", secure: true,
                            invalid: run.refused(.keys) != nil)
                    }
                    if let plaid = run.plaid, plaid.environments.count > 1 {
                        Row(label: "Environment") {
                            Segmented(
                                options: FirstRunWords.environments(plaid), chosen: environment,
                                identifier: "firstRun.environment"
                            ) { environment = $0 }
                        }
                    }
                    if run.plaid?.maySetHousehold == true {
                        Row(label: "Whose") {
                            Segmented(
                                options: [("own", "Mine"), ("household", "The household's")],
                                chosen: forHousehold ? "household" : "own", identifier: "firstRun.scope"
                            ) { forHousehold = $0 == "household" }
                        }
                    }
                }
                .padding(.top, 20)
            }
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: "checkmark.shield")
                    .accessibilityHidden(true)
                Text("hearth asks a bank only when you allow it: each morning, and when you press Update. You choose what it may ask for in Settings.")
                    .fixedSize(horizontal: false, vertical: true)
            }
            .font(.system(size: 12.5))
            .foregroundStyle(Palette.ink3)
            .frame(maxWidth: 620, alignment: .leading)
            .padding(.top, 16)
        }
    }
}

// MARK: - Fields

/// A label and what goes beside it, and under it the engine's sentence when it refused it.
private struct Row<Control: View>: View {
    let label: String
    var refused: String? = nil
    var field: String? = nil
    @ViewBuilder let control: () -> Control

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(label)
                .foregroundStyle(Palette.ink2)
                .frame(width: 140, alignment: .leading)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 6) {
                control()
                if let refused {
                    Text(refused)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.unfavourable)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("firstRun.refused.\(field ?? label)")
                }
            }
            .frame(maxWidth: 320, alignment: .leading)
        }
    }
}

private struct TypedField: View {
    @Binding var text: String
    let identifier: String
    let label: String
    var secure = false
    var invalid = false
    @FocusState private var focused: Bool

    var body: some View {
        Group {
            if secure {
                SecureField("", text: $text).textContentType(.newPassword)
            } else {
                TextField("", text: $text).autocorrectionDisabled()
            }
        }
        .focused($focused)
        .modifier(FieldStyle(focused: focused, invalid: invalid))
        .accessibilityLabel(label)
        .accessibilityIdentifier(identifier)
    }
}

/// What is settled already, as a field that cannot be typed in.
private struct SettledField: View {
    let text: String
    let identifier: String

    var body: some View {
        Text(text)
            .foregroundStyle(Palette.ink2)
            .lineLimit(1)
            .truncationMode(.middle)
            .padding(.horizontal, 10)
            .frame(maxWidth: .infinity, minHeight: 30, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 6).fill(Palette.sunk))
            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Palette.line, lineWidth: 1))
            .accessibilityIdentifier(identifier)
    }
}

/// A few ways to answer, one chosen.
private struct Segmented: View {
    let options: [(value: String, title: String)]
    let chosen: String
    let identifier: String
    let choose: (String) -> Void

    var body: some View {
        HStack(spacing: 0) {
            ForEach(options, id: \.value) { option in
                let on = option.value == chosen
                Button { choose(option.value) } label: {
                    Text(option.title)
                        .font(.system(size: 12.5, weight: on ? .medium : .regular))
                        .foregroundStyle(on ? Palette.ink : Palette.ink2)
                        .lineLimit(1)
                        .padding(.horizontal, 10)
                        .frame(height: 20)
                        .background(
                            RoundedRectangle(cornerRadius: 5)
                                .fill(on ? Palette.surface : Color.clear)
                                .shadow(color: .black.opacity(on ? 0.1 : 0), radius: 1, y: 1))
                        .overlay(
                            RoundedRectangle(cornerRadius: 5).strokeBorder(on ? Palette.lineStrong : Color.clear, lineWidth: 0.5))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(on ? [.isButton, .isSelected] : .isButton)
                .accessibilityIdentifier("\(identifier).\(option.value)")
            }
        }
        .padding(1)
        .background(RoundedRectangle(cornerRadius: 7).fill(Palette.sunk))
        .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Palette.line, lineWidth: 1))
        .fixedSize()
    }
}

/// The engine's sentence for a refusal that is about no one field.
private struct Refused: View {
    let said: String
    let identifier: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: "xmark.circle").foregroundStyle(Palette.unfavourable)
            Text(said)
                .foregroundStyle(Palette.ink)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 10)
        .padding(.leading, 12)
        .padding(.trailing, 16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Palette.errorBackground)
        .overlay(alignment: .leading) { Rectangle().fill(Palette.unfavourable).frame(width: 3) }
        .clipShape(RoundedRectangle(cornerRadius: 6))
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(identifier)
    }
}
