import HearthKit
import SwiftUI

/// What the window is asked to open over the books: a new transaction on an account kept by
/// hand, a count of one, or naming an account hearth does not see.
enum ByHandAsk: Identifiable, Equatable {
    /// A new transaction, on the account given when it is one kept by hand, else the first.
    case add(account: String?)
    /// A count of an account kept by hand, as of the household's day its page was shown on.
    case count(Kept, today: Day)
    case name

    var id: String {
        switch self {
        case .add(let account): "add:\(account ?? "")"
        case .count(let kept, _): "count:\(kept.id)"
        case .name: "name"
        }
    }
}

/// The sheet a `ByHandAsk` opens.
struct ByHandSheetView: View {
    let ask: ByHandAsk
    let desk: Desk
    let close: () -> Void

    var body: some View {
        switch ask {
        case .add(let account):
            NewTransactionSheet(desk: desk, account: account, close: close)
        case .count(let kept, let today):
            CountSheet(desk: desk, kept: kept, today: today, close: close)
        case .name:
            NameSheet(desk: desk, close: close)
        }
    }
}

/// File › New Transaction: the one editor, on a transaction not made yet, on one of the
/// person's accounts kept by hand.
private struct NewTransactionSheet: View {
    let desk: Desk
    let account: String?
    let close: () -> Void
    @Environment(Navigator.self) private var navigator
    @State private var editor: EntryEditor?

    var body: some View {
        Group {
            switch desk.kept.state {
            case .ready(let kept):
                if let editor {
                    EntryEditorView(
                        editor: editor, categories: categories, currency: kept.currency,
                        decisions: desk.decisions, close: close)
                    // Another editor, for another account, is another view.
                    .id(ObjectIdentifier(editor))
                } else if kept.accounts.isEmpty {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("No account is kept by hand yet")
                            .font(.system(size: 17, weight: .semibold))
                        Text("Transactions are added by hand to an account no bank reports, such as a cash wallet or a loan between family. Name one, then add to it here.")
                            .foregroundStyle(Palette.ink2)
                            .fixedSize(horizontal: false, vertical: true)
                        HStack(spacing: 8) {
                            Spacer()
                            Button("Cancel", action: close)
                                .buttonStyle(SecondaryButtonStyle())
                                .keyboardShortcut(.cancelAction)
                            Button("Name an Account…") { navigator.byHand = .name }
                                .buttonStyle(PrimaryButtonStyle())
                                .keyboardShortcut(.defaultAction)
                        }
                    }
                    .padding(24)
                } else {
                    Waiting(text: "Opening", identifier: "new.loading")
                }
            default:
                Waiting(text: "Opening", identifier: "new.loading")
            }
        }
        .frame(width: 460, height: 520)
        .background(Palette.surface)
        .task {
            await desk.kept.refresh()
            if desk.transactions.state != .ready { await desk.transactions.refresh() }
            guard case .ready(let kept) = desk.kept.state,
                let on = kept.accounts.first(where: { $0.id == account }) ?? kept.accounts.first
            else { return }
            editor = desk.newEntry(on: on, kept: kept.accounts, today: kept.asOf)
        }
    }

    /// The categories the journal's rows are booked under, to choose among.
    private var categories: [CategoryRef] {
        var seen = Set<String>()
        return desk.transactions.entries.flatMap { $0.sides.compactMap(\.category) }
            .filter { !$0.name.hasPrefix("Equity") && seen.insert($0.name).inserted }
            .sorted { $0.label.localizedCaseInsensitiveCompare($1.label) == .orderedAscending }
    }
}

/// Count Balance: what an account kept by hand holds at the end of a day.
private struct CountSheet: View {
    let desk: Desk
    let kept: Kept
    /// The household's day, which a count is of unless the person says another.
    let today: Day
    let close: () -> Void
    @State private var sheet: ByHandSheet?
    @State private var draft: CountDraft?
    @FocusState private var focus: Field?

    private enum Field { case day, balance }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("What does it hold?")
                .font(.system(size: 20, weight: .semibold))
                .foregroundStyle(Palette.ink)
            Text(kept.name)
                .foregroundStyle(Palette.ink3)
                .padding(.top, -10)
            if kept.countedOn == nil {
                Text(ByHandWords.beforeFirstCount)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink2)
                    .fixedSize(horizontal: false, vertical: true)
            } else if let counted = kept.countedOn {
                Text("Last counted on \(Figures.date(counted)).")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink2)
            }
            if let draft {
                HStack(alignment: .top, spacing: 8) {
                    field("Balance at the end of") {
                        TextField("", text: binding(\.dayText))
                            .modifier(FieldStyle(focused: focus == .day, invalid: draft.typedDay == nil))
                            .focused($focus, equals: .day)
                            .onSubmit { tidyDay() }
                            .plainTyping()
                            .accessibilityIdentifier("count.date")
                    }
                    .frame(width: 180)
                    field("Balance (\(kept.currency))") {
                        TextField("0.00", text: binding(\.balanceText))
                            .modifier(FieldStyle(focused: focus == .balance, invalid: !draft.balanceText.isEmpty && draft.typedBalance == nil))
                            .focused($focus, equals: .balance)
                            .monospacedDigit()
                            .multilineTextAlignment(.trailing)
                            .plainTyping()
                            .accessibilityIdentifier("count.balance")
                    }
                }
                if let refusal = sheet?.refusal {
                    Label(refusal, systemImage: "exclamationmark.circle.fill")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink)
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: 6).fill(Palette.warningBackground))
                        .accessibilityIdentifier("count.refusal")
                }
                Text("If it differs from what the books hold, the difference waits in Review, where you say what it was.")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 8) {
                    Spacer()
                    Button("Cancel", action: close)
                        .buttonStyle(SecondaryButtonStyle())
                        .keyboardShortcut(.cancelAction)
                    Button("Count") { Task { await sheet?.count(draft) } }
                        .buttonStyle(PrimaryButtonStyle())
                        .keyboardShortcut(.defaultAction)
                        .disabled(!(sheet?.ready(draft) ?? false))
                        .accessibilityIdentifier("count.save")
                }
            }
        }
        .padding(24)
        .frame(width: 440, alignment: .topLeading)
        .fixedSize(horizontal: false, vertical: true)
        .background(Palette.surface)
        .onAppear {
            sheet = desk.byHand()
            draft = CountDraft(account: kept, today: today)
            focus = .balance
            if StartScreen.countState == "typed" { draft?.balanceText = "61.60" }
            // A debug build asked to see what a count leads to counts.
            if StartScreen.countState == "counted", let sheet, var counted = draft {
                counted.balanceText = "20.00"
                draft = counted
                Task { await sheet.count(counted) }
            }
            if StartScreen.countState == "future", let sheet, var ahead = draft {
                // A day after today, sent: the engine refuses it, and says so in place.
                let next = Calendar(identifier: .gregorian).date(byAdding: .day, value: 2, to: today.date()) ?? Date()
                let parts = Calendar(identifier: .gregorian).dateComponents([.year, .month, .day], from: next)
                ahead.dayText = Figures.date(Day(year: parts.year ?? 2026, month: parts.month ?? 1, day: parts.day ?? 1))
                ahead.balanceText = "61.60"
                draft = ahead
                Task { await sheet.count(ahead) }
            }
        }
        .onChange(of: sheet?.counted) { _, counted in if counted == true { close() } }
    }

    private func binding(_ path: WritableKeyPath<CountDraft, String>) -> Binding<String> {
        Binding(get: { draft?[keyPath: path] ?? "" }, set: { draft?[keyPath: path] = $0 })
    }

    private func tidyDay() {
        if let day = draft?.typedDay { draft?.dayText = Figures.date(day) }
    }

    private func field<Content: View>(_ title: String, @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(Palette.ink3)
            content()
        }
    }
}

/// Naming an account hearth does not see, as the browser's page does: what kind it is, where,
/// what the household calls it, and whose it is. No balance is asked for.
private struct NameSheet: View {
    let desk: Desk
    let close: () -> Void
    @Environment(Navigator.self) private var navigator
    @State private var sheet: ByHandSheet?
    @State private var draft: NameDraft?
    @FocusState private var focus: Field?

    private enum Field { case place, name, mask }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Name an Account Hearth Does Not See")
                .font(.system(size: 20, weight: .semibold))
                .foregroundStyle(Palette.ink)
            Text("A cash wallet, a loan between family, or a bank nobody connected. Hearth keeps it by hand: you add what moves in and out of it, and count what it holds when you like.")
                .foregroundStyle(Palette.ink2)
                .fixedSize(horizontal: false, vertical: true)
            if case .ready(let kept) = desk.kept.state, let draft {
                field("What kind of account") {
                    Picker("Kind", selection: binding(\.kind)) {
                        ForEach(kept.naming.kinds, id: \.self) { kind in
                            let said = ByHandWords.kind(kind)
                            Text("\(said.label)  ").font(.system(size: 13)) + Text(said.hint).font(.system(size: 12)).foregroundColor(Palette.ink3)
                        }
                    }
                    .pickerStyle(.radioGroup)
                    .labelsHidden()
                    .accessibilityIdentifier("name.kind")
                }
                HStack(alignment: .top, spacing: 8) {
                    field("Name") {
                        TextField("What the household calls it", text: binding(\.name))
                            .modifier(FieldStyle(focused: focus == .name, invalid: false))
                            .focused($focus, equals: .name)
                            .accessibilityIdentifier("name.name")
                    }
                    field("Last digits") {
                        TextField("Optional", text: binding(\.mask))
                            .modifier(FieldStyle(focused: focus == .mask, invalid: !draft.mask.isEmpty && !draft.canSave && !draft.name.isEmpty))
                            .focused($focus, equals: .mask)
                            .monospacedDigit()
                            .plainTyping()
                            .accessibilityIdentifier("name.mask")
                    }
                    .frame(width: 100)
                }
                field("Where it is") {
                    TextField("The bank's name, or the person's for a private loan", text: binding(\.place))
                        .modifier(FieldStyle(focused: focus == .place, invalid: false))
                        .focused($focus, equals: .place)
                        .accessibilityIdentifier("name.where")
                }
                field("Owner") {
                    Picker("Owner", selection: binding(\.owners)) {
                        ForEach(kept.naming.owners) { owners in
                            Text(owners.label).tag(owners.key)
                        }
                    }
                    .labelsHidden()
                    .fixedSize()
                    .accessibilityIdentifier("name.owners")
                }
                if let refusal = sheet?.refusal {
                    Label(refusal, systemImage: "exclamationmark.circle.fill")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink)
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: 6).fill(Palette.warningBackground))
                        .accessibilityIdentifier("name.refusal")
                }
                Text("No balance is asked for: count it once it is named, and Hearth keeps it from then on.")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 8) {
                    Spacer()
                    Button("Cancel", action: close)
                        .buttonStyle(SecondaryButtonStyle())
                        .keyboardShortcut(.cancelAction)
                    Button("Name Account") { Task { await sheet?.name(draft) } }
                        .buttonStyle(PrimaryButtonStyle())
                        .keyboardShortcut(.defaultAction)
                        .disabled(!(sheet?.ready(draft) ?? false))
                        .accessibilityIdentifier("name.save")
                }
            } else {
                Waiting(text: "Opening", identifier: "name.loading")
            }
        }
        .padding(24)
        .frame(width: 480, alignment: .topLeading)
        .fixedSize(horizontal: false, vertical: true)
        .background(Palette.surface)
        .task {
            sheet = desk.byHand()
            await desk.kept.refresh()
            if case .ready(let kept) = desk.kept.state {
                draft = NameDraft(naming: kept.naming)
                if StartScreen.countState == "typed" || StartScreen.countState == "named" {
                    draft?.kind = "cash"
                    draft?.name = "Holiday jar"
                }
                // A debug build asked to see what naming leads to names it.
                if StartScreen.countState == "named", let sheet, let draft {
                    await sheet.name(draft)
                }
            }
            focus = .name
        }
        .onChange(of: sheet?.named) { _, named in
            // Named, the account opens, where it may be counted and added to, once the books
            // worked out since list it: asked before, its page would find no such account.
            guard let named else { return }
            let desk = desk
            let navigator = navigator
            close()
            Task {
                for _ in 0..<100 where desk.accounts.content?.account(named) == nil {
                    await desk.accounts.refresh()
                    if desk.accounts.content?.account(named) != nil { break }
                    try? await Task.sleep(for: .milliseconds(300))
                }
                navigator.place = .account(named)
            }
        }
    }

    private func binding(_ path: WritableKeyPath<NameDraft, String>) -> Binding<String> {
        Binding(get: { draft?[keyPath: path] ?? "" }, set: { draft?[keyPath: path] = $0 })
    }

    private func field<Content: View>(_ title: String, @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(Palette.ink3)
            content()
        }
    }
}
