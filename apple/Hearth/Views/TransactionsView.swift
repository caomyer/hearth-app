import HearthKit
import SwiftUI

/// The Transactions screen (`.lavish/hearth-whole.html`, `#transactions`): the whole journal,
/// as the viewer may see it, its search, account and chips on the scope bar's row, beside the
/// period every screen has there.
struct TransactionsView: View {
    let model: JournalModel
    let accounts: Accounts?
    /// The words typed, which the journal narrows to once typing pauses.
    @State private var text = ""

    var body: some View {
        ScreenFrame {
            ScopeBar(whose: .narrows(model.told)) {
                PeriodMenu(model: model)
            } extra: {
                JournalFilters(model: model, accounts: accounts, text: $text)
            }
        } content: {
            JournalView(model: model, accounts: accounts, identifier: "transactions", text: $text)
                .footnote(sentences: JournalSummary.sentences(model))
        }
    }
}

/// The journal's search, its account and its chips, on the scope bar's row: as many of them as
/// the row has room for beside the period, the search always, so the bar never asks the window
/// for more room than it has beside an inspector. A chip on narrows the journal to it; on
/// again, it shows everything. Transactions and an account's own page share it, so both say
/// the same in the same place.
struct JournalFilters: View {
    let model: JournalModel
    let accounts: Accounts?
    @Binding var text: String

    var body: some View {
        // The field is one view whatever else fits beside it: were it drawn anew as the chips
        // come and go with what the words leave, it would lose the keyboard mid-word.
        HStack(spacing: 8) {
            Rectangle().fill(Palette.lineStrong).frame(width: 1, height: 18).padding(.horizontal, 4)
            SearchBox(text: $text, prompt: "Payee or bank text", identifier: "journal.search", compact: true)
                .frame(width: 170)
            ViewThatFits(in: .horizontal) {
                others(account: true, chips: true)
                others(account: false, chips: true)
                Color.clear.frame(width: 0, height: 0)
            }
        }
    }

    private func others(account: Bool, chips: Bool) -> some View {
        HStack(spacing: 8) {
            // Drawn from the first, whether or not the accounts are in yet: one that appeared
            // as they arrived would push the chips along, out from under a click on its way.
            if account, model.pinned == nil {
                AccountPill(model: model, accounts: accounts)
            }
            if chips {
                ForEach(Show.chips(model.counts, chosen: model.filter.show).filter { $0 != .everything }, id: \.self) { show in
                    ScopeChip(show: show, count: model.counts.count(show), on: model.filter.show == show) {
                        var filter = model.filter
                        filter.show = model.filter.show == show ? .everything : show
                        Task { await model.apply(filter) }
                    }
                    .accessibilityIdentifier("journal.show.\(show.rawValue)")
                }
            }
        }
        .fixedSize()
    }
}

/// The account the journal is narrowed to, or all of them, as a pop-up of the scope bar.
private struct AccountPill: View {
    let model: JournalModel
    /// Every account to narrow to, once they are in; until then, all of them alone.
    let accounts: Accounts?

    var body: some View {
        ScopeMenu(symbol: "building.columns", text: model.filter.account?.name ?? "All accounts", identifier: "journal.account") {
            Button("All Accounts") { choose(nil) }
            ForEach(accounts?.groups ?? []) { group in
                let open = group.accounts.filter(\.transactions)
                if !open.isEmpty {
                    Section(group.name) {
                        ForEach(open) { account in
                            Button(account.name) { choose(AccountRef(id: account.id, name: account.name)) }
                        }
                    }
                }
            }
        }
        .help("Account: \(model.filter.account?.name ?? "All accounts")")
    }

    private func choose(_ account: AccountRef?) {
        var filter = model.filter
        filter.account = account
        Task { await model.apply(filter) }
    }
}

/// One of the journal's chips on the scope bar: what it narrows to and how many rows it
/// leaves, an amber dot before what waits for review.
private struct ScopeChip: View {
    let show: Show
    let count: Int
    let on: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                if show == .unreviewed {
                    Circle().fill(Palette.warningLine).frame(width: 6, height: 6).accessibilityHidden(true)
                }
                Text(show == .unreviewed ? "Not reviewed" : show.label)
                    .foregroundStyle(on ? Palette.accent : Palette.ink)
                Text(count.formatted())
                    .monospacedDigit()
                    .foregroundStyle(on ? Palette.accent : Palette.ink3)
            }
            .font(.system(size: 12, weight: on ? .semibold : .regular))
            .lineLimit(1)
            .padding(.horizontal, 8)
            .frame(height: 24)
            .background(RoundedRectangle(cornerRadius: 6).fill(on ? Palette.accentBackground : Palette.surface))
            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(on ? Palette.accent : Palette.lineStrong, lineWidth: 1))
            .contentShape(RoundedRectangle(cornerRadius: 6))
        }
        .buttonStyle(.plain)
        .fixedSize()
        .help(on ? "Show everything again" : "Show only these")
        .accessibilityLabel(show.label)
        .accessibilityValue(count.formatted())
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}
