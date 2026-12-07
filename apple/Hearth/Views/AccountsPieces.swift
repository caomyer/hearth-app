import HearthKit
import SwiftUI

/// Accounts' headline (`.lavish/hearth-whole.html`, `#accounts`): whose accounts and the day,
/// what their balances add up to, and what that changed by since the month began, each the
/// engine's own; nothing where it sent nothing.
struct AccountsHeadline: View {
    let accounts: Accounts
    @Environment(Navigator.self) private var navigator

    var body: some View {
        if let figure = AccountsWords.headlineFigure(accounts) {
            Headline(label: AccountsWords.headline(accounts), comparison: comparison) {
                // It is the balance sheet of today, which leads on.
                Button { navigator.show(.balanceSheet) } label: {
                    HeadlineFigure(text: figure)
                }
                .buttonStyle(.plain)
                .help("The balance sheet it is")
                .accessibilityIdentifier("accounts.total")
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("accounts.headline")
        }
    }

    /// One comparison, as every headline has at most: since the month began.
    private var comparison: HeadlineComparison? {
        guard let since = accounts.total?.sinceMonthStart else { return nil }
        return HeadlineComparison(
            change: FrameWords.change(since, currency: accounts.currency), tone: .of(since),
            against: "since \(FrameWords.monthStart(accounts.asOf))")
    }
}

extension HeadlineComparison.Tone {
    /// A change in what the household holds: up is good for it, down is not.
    static func of(_ change: Money) -> Self {
        switch Figures.direction(change) {
        case .up: .favourable
        case .down: .unfavourable
        case .none: .neither
        }
    }
}

/// Under the accounts: what every balance listed adds up to, ruled above as a total is, then
/// one locked line for each part of the household none of whose accounts the viewer may see.
struct AccountsFoot: View {
    let accounts: Accounts
    /// While the tree is narrowed, the total is of more than is shown, and drawn quieter.
    let narrowed: Bool

    var body: some View {
        let withheld = accounts.withheld ?? []
        if accounts.total?.value != nil || !withheld.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                if let total = AccountsWords.totalFigure(accounts) {
                    HStack(spacing: 12) {
                        Text(AccountsWords.Whose(accounts).total)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Text(total)
                            .monospacedDigit()
                            .foregroundStyle(narrowed ? Palette.ink3 : Palette.ink)
                    }
                    .rowStyle(.total)
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("accounts.totalLine")
                }
                ForEach(withheld) { part in
                    LockedLine(text: part.accountsSentence, identifier: "accounts.withheld")
                }
            }
            .padding(.bottom, 8)
        }
    }
}

/// What is private to another member, said on one line behind a lock, as the mock's `.lock`
/// lines are: quiet words, the lock in the privacy colour, a hairline under it. It wraps rather
/// than cut, as what a total is without is never left to a help.
struct LockedLine: View {
    let text: String
    let identifier: String
    /// What it says on hovering, where that is more than its words.
    var help: String? = nil

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "lock")
                .font(.system(size: 11))
                .foregroundStyle(Palette.privacy)
                .accessibilityHidden(true)
            // Never cut: what it says the totals are without is said whole, on a second line
            // where the width asks for one.
            Text(text.unorphaned)
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink3)
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.vertical, 7)
        }
        .rowStyle(.row)
        .help(help ?? text)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(identifier)
    }
}
