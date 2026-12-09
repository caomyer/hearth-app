import HearthKit
import SwiftUI

// The pieces the first run and Accounts say whose each connected account is with, and the
// fields a household's own acts are typed into, drawn alike wherever they are asked.

/// The widest the whose step's columns are drawn, as the mock's.
let whoseWidth: CGFloat = 740

/// The whose step's three columns: the account, whose it is, and its names.
struct WhoseColumns<Account: View, Owners: View, Names: View>: View {
    @ViewBuilder let account: () -> Account
    @ViewBuilder let owners: () -> Owners
    @ViewBuilder let names: () -> Names

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 14) {
            account().frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            owners().frame(width: 262, alignment: .leading)
            names().frame(width: 270, alignment: .leading)
        }
        .padding(.horizontal, 4)
    }
}

/// The accounts found at the member's banks under the columns' heads, each whose it may be and
/// what it is called, then what cannot be taken back: the first run's Whose step, and the sheet
/// a bank connected after it asks whose its accounts are in. `ids` begins every identifier, so
/// each place is found apart.
struct WhoseTable: View {
    let claiming: Claiming
    let accounts: [WhoseAccounts.Account]
    let ids: String

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            WhoseColumns {
                Text("Found at your banks")
            } owners: {
                Text("Whose")
            } names: {
                Text("Nickname and ledger name")
            }
            .font(.system(size: 11.5, weight: .semibold))
            .foregroundStyle(Palette.ink3)
            .frame(minHeight: 26)
            ForEach(accounts) { account in
                WhoseRow(claiming: claiming, account: account, ids: ids)
                    .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
            }
        }
        .frame(maxWidth: whoseWidth, alignment: .leading)
    }
}

/// What cannot be taken back once whose an account is is said.
struct WhoseFixed: View {
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "lock")
                .foregroundStyle(Palette.privacy)
                .frame(width: 16)
                .accessibilityHidden(true)
            Text(ClaimWords.fixed)
                .fixedSize(horizontal: false, vertical: true)
        }
        .font(.system(size: 12.5))
        .foregroundStyle(Palette.ink3)
    }
}

/// One account found at the member's banks: whose it may be and what it is called, or, said
/// already, whose it is and what it is called.
struct WhoseRow: View {
    @Bindable var claiming: Claiming
    let account: WhoseAccounts.Account
    let ids: String

    var body: some View {
        WhoseColumns {
            VStack(alignment: .leading, spacing: 2) {
                Text(account.institution)
                    .fontWeight(.semibold)
                    .foregroundStyle(Palette.ink)
                    .lineLimit(1)
                // Its last digits, which tell two accounts of one kind apart, are never cut.
                Text(FirstRunWords.found(account))
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(Palette.ink3)
                    .lineLimit(2)
            }
        } owners: {
            if account.isSet {
                Text(account.owners ?? "")
                    .foregroundStyle(Palette.ink2)
                    .accessibilityIdentifier("\(ids).whose.owners.\(account.id)")
            } else {
                OwnerChoice(
                    choices: account.choices, chosen: claiming.owner(of: account) ?? "",
                    identifier: "\(ids).whose.owners.\(account.id)"
                ) { claiming.owners[account.id] = $0 }
            }
        } names: {
            if account.isSet {
                Text(account.called ?? "")
                    .foregroundStyle(Palette.ink)
                    .lineLimit(1)
                    .accessibilityIdentifier("\(ids).whose.called.\(account.id)")
            } else {
                VStack(alignment: .leading, spacing: 6) {
                    SetupField(
                        text: Binding(get: { claiming.called(account) }, set: { claiming.names[account.id] = $0 }),
                        identifier: "\(ids).whose.called.\(account.id)", label: "Nickname",
                        invalid: claiming.refused(.called(account.id)) != nil)
                    if let said = claiming.refused(.called(account.id)) {
                        SetupRefusedLine(said: said, identifier: "\(ids).refused.called.\(account.id)")
                    }
                    SetupField(
                        text: Binding(get: { claiming.ledger(of: account) }, set: { claiming.ledgers[account.id] = $0 }),
                        identifier: "\(ids).whose.ledger.\(account.id)", label: "Ledger name", mono: true,
                        invalid: claiming.refused(.ledger(account.id)) != nil)
                    if let said = claiming.refused(.ledger(account.id)) {
                        SetupRefusedLine(said: said, identifier: "\(ids).refused.ledger.\(account.id)")
                    }
                }
            }
        }
        .padding(.vertical, 12)
        .frame(minHeight: 56)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("\(ids).whose.\(account.id)")
    }
}

/// Whose an account may be, among the engine's choices, in its words: side by side as the mock
/// draws them where they fit, else as a menu.
struct OwnerChoice: View {
    let choices: [WhoseAccounts.Account.Choice]
    let chosen: String
    let identifier: String
    let choose: (String) -> Void

    var body: some View {
        ViewThatFits(in: .horizontal) {
            SetupChoice(options: choices.map { ($0.key, $0.label) }, chosen: chosen, identifier: identifier, choose: choose)
            Menu {
                ForEach(choices) { choice in
                    Button(choice.label) { choose(choice.key) }
                }
            } label: {
                Text(choices.first { $0.key == chosen }?.label ?? "")
            }
            .menuStyle(.button)
            .fixedSize()
            .accessibilityIdentifier(identifier)
        }
    }
}
/// The engine's sentence for a refusal about one field, under it.
struct SetupRefusedLine: View {
    let said: String
    let identifier: String

    var body: some View {
        Text(said)
            .font(.system(size: 12))
            .foregroundStyle(Palette.unfavourable)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier(identifier)
    }
}
struct SetupField: View {
    @Binding var text: String
    let identifier: String
    let label: String
    var secure = false
    /// Drawn as the books write names, as a ledger name is.
    var mono = false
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
        .font(mono ? .system(size: 11, design: .monospaced) : .system(size: 13))
        .focused($focused)
        .modifier(FieldStyle(focused: focused, invalid: invalid))
        .accessibilityLabel(label)
        .accessibilityIdentifier(identifier)
    }
}
/// A few ways to answer, one chosen.
struct SetupChoice: View {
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
struct SetupRefused: View {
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
