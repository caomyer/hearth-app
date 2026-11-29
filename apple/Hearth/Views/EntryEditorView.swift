import HearthKit
import SwiftUI

/// The one editor for any row a person may change: a bank's, an entry of the household's own
/// ledger, a card payment or one made by hand, which it never has to tell apart. What may not
/// change is shown as it is, with one line saying why; a refusal is said in place, and what
/// was typed stays.
struct EntryEditorView: View {
    let editor: EntryEditor
    /// The categories the person's own rows use, to choose among.
    let categories: [CategoryRef]
    let currency: String
    let decisions: Decisions
    /// Closes the editor, as Escape does.
    let close: () -> Void

    @FocusState private var focus: Field?

    enum Field: Hashable {
        case payee, narration, note, day, amount
        case share(UUID)
    }

    var body: some View {
        Group {
            switch editor.state {
            case .opening:
                Waiting(text: "Opening the transaction", identifier: "editor.loading")
            case .missing:
                Unavailable(title: "Nothing to change", detail: "This transaction is not yours to change.")
            case .stopped:
                Unavailable(title: "Hearth's engine stopped", detail: "Quit Hearth and open it again.")
            case .ready:
                if let draft = editor.draft {
                    form(draft)
                }
            }
        }
        .task {
            if editor.state == .opening { await editor.open() }
            arrangeForSnapshot()
        }
        .accessibilityIdentifier("editor")
    }

    /// What a debug build was asked to open the editor in (`StartScreen.editState`).
    private func arrangeForSnapshot() {
        guard let draft = editor.draft, let state = StartScreen.editState else { return }
        switch state {
        case "split":
            startSplit(draft)
            if let second = editor.draft?.parts[1].id {
                editor.draft?.parts[1].target = categories.first.map(PartTarget.category)
                editor.draft?.setShare(second, "20.00")
            }
        case "warning":
            editor.draft?.note = "For the vet, half is Blake's"
            if let shared = editor.accounts.first(where: { !$0.sharedWith.isEmpty && !$0.name.contains("brokerage") }) ?? editor.accounts.first(where: { !$0.sharedWith.isEmpty }) {
                editor.draft?.category = .account(shared)
            }
        case "refused":
            editor.draft?.note = "A note typed before the refusal"
            editor.say("That would change a balance your ledger checks, so it was not saved.")
        default:
            break
        }
    }

    private var bound: Binding<EntryDraft> {
        Binding(
            get: { editor.draft ?? EntryDraft(editor.screen!.entry!) },
            set: { editor.draft = $0 })
    }

    private func form(_ draft: EntryDraft) -> some View {
        VStack(spacing: 0) {
            ScrollView {
                fields(draft)
            }
            Divider().overlay(Palette.line)
            // Always in view, whatever the window's height: the fields scroll under it.
            actions(draft)
                .padding(.horizontal, 20)
                .padding(.vertical, 12)
                .background(Palette.surface)
        }
        .onExitCommand(perform: cancel)
    }

    private func fields(_ draft: EntryDraft) -> some View {
            VStack(alignment: .leading, spacing: 14) {
                head(draft)
                words
                booking(draft)
                if let readers = EntryWords.newReaders(draft.newReaders) {
                    Line(text: readers, tone: .warning, identifier: "editor.readers")
                }
                if let refusal = editor.refusal {
                    Line(text: refusal, tone: .problem, identifier: "editor.refusal")
                }
                if let notice = decisions.notice, decisions.answered > 0, editor.refusal == nil {
                    Line(text: notice.text, tone: notice.tone == .done ? .done : .problem, identifier: "editor.notice")
                }
                if !draft.entry.history.isEmpty {
                    history(draft.entry)
                }
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: What it is

    private func head(_ draft: EntryDraft) -> some View {
        let entry = draft.entry
        return VStack(alignment: .leading, spacing: 6) {
            if entry.may.date || entry.may.amount {
                HStack(spacing: 8) {
                    if entry.may.date {
                        labelled("Date") {
                            TextField("YYYY-MM-DD", text: bound.day)
                                .modifier(FieldStyle(focused: focus == .day, invalid: false))
                                .focused($focus, equals: .day)
                                .frame(width: 120)
                                .accessibilityIdentifier("editor.date")
                        }
                    }
                    if entry.may.amount {
                        labelled("Amount") {
                            TextField("Amount", text: bound.amountText)
                                .modifier(FieldStyle(focused: focus == .amount, invalid: false))
                                .focused($focus, equals: .amount)
                                .monospacedDigit()
                                .accessibilityIdentifier("editor.amount")
                        }
                    }
                }
                Text(entry.account?.name ?? "")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
            } else {
                Text([Figures.day(entry.date), entry.account?.name].compactMap { $0 }.joined(separator: " · "))
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                if let amount = entry.amount {
                    Text(Figures.cents(amount, currency: currency))
                        .font(.system(size: 28, weight: .semibold))
                        .tracking(-0.5)
                        .monospacedDigit()
                        .foregroundStyle(amount.amount > 0 ? Palette.favourable : Palette.ink)
                        .textSelection(.enabled)
                        .accessibilityIdentifier("editor.amount.fixed")
                }
            }
            if let fixed = EntryWords.fixed(entry) {
                Label(fixed, systemImage: "lock")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("editor.fixed")
            }
        }
    }

    private var words: some View {
        VStack(alignment: .leading, spacing: 8) {
            labelled("Payee") {
                TextField(editor.draft?.entry.original.payee ?? "Payee", text: bound.payee)
                    .modifier(FieldStyle(focused: focus == .payee, invalid: false))
                    .focused($focus, equals: .payee)
                    .disabled(editor.draft?.entry.may.payee != true)
                    .accessibilityIdentifier("editor.payee")
            }
            labelled("Description") {
                TextField(editor.draft?.entry.original.narration ?? "What it was for", text: bound.narration)
                    .modifier(FieldStyle(focused: focus == .narration, invalid: false))
                    .focused($focus, equals: .narration)
                    .accessibilityIdentifier("editor.narration")
            }
            labelled("Note") {
                TextField("Seen by whoever owns its accounts", text: bound.note, axis: .vertical)
                    .lineLimit(1...4)
                    .modifier(FieldStyle(focused: focus == .note, invalid: false))
                    .focused($focus, equals: .note)
                    .accessibilityIdentifier("editor.note")
            }
        }
    }

    // MARK: Where its money went

    @ViewBuilder
    private func booking(_ draft: EntryDraft) -> some View {
        if draft.entry.may.booking {
            Panel(title: heading(draft)) {
                if draft.splitting {
                    split(draft)
                } else {
                    HStack(spacing: 8) {
                        TargetMenu(
                            target: bound.category, categories: categories, accounts: editor.accounts,
                            placeholder: "Choose a category", identifier: "editor.category")
                        Button("Split…") { startSplit(draft) }
                            .buttonStyle(QuietButtonStyle())
                            .keyboardShortcut("s", modifiers: [.command, .shift])
                            .accessibilityIdentifier("editor.split")
                    }
                }
            }
        }
    }

    private func heading(_ draft: EntryDraft) -> String {
        if draft.splitting { return "Split" }
        if case .account = draft.category { return "Moves to" }
        return "Category"
    }

    private func split(_ draft: EntryDraft) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(bound.parts) { $part in
                HStack(spacing: 6) {
                    TargetMenu(
                        target: $part.target, categories: categories, accounts: editor.accounts,
                        placeholder: "Where it went", identifier: "editor.part.target")
                    TextField(
                        "0.00",
                        text: Binding(get: { part.share }, set: { editor.draft?.setShare(part.id, $0) }))
                        .modifier(FieldStyle(focused: focus == .share(part.id), invalid: !part.share.isEmpty && draft.share(part) == nil))
                        .focused($focus, equals: .share(part.id))
                        .monospacedDigit()
                        .multilineTextAlignment(.trailing)
                        .frame(width: 96)
                        .accessibilityIdentifier("editor.part.share")
                    Button {
                        editor.draft?.removePart(part.id)
                    } label: {
                        Image(systemName: "minus.circle")
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(Palette.ink3)
                    .help("Remove this part")
                    .disabled(draft.parts.count <= 2)
                    .accessibilityLabel("Remove")
                }
            }
            HStack {
                Button("Add a Part") {
                    editor.draft?.addPart()
                }
                .buttonStyle(QuietButtonStyle())
                .disabled(draft.parts.count >= EntryDraft.mostParts)
                .accessibilityIdentifier("editor.addPart")
                Spacer()
                Button("One Category") {
                    editor.draft?.splitting = false
                }
                .buttonStyle(QuietButtonStyle())
            }
            Text(EntryWords.remainder(draft, currency: currency))
                .font(.system(size: 12, weight: draft.remainder == 0 ? .regular : .semibold))
                .monospacedDigit()
                .foregroundStyle(draft.remainder == 0 ? Palette.ink3 : Palette.warning)
                .accessibilityIdentifier("editor.remainder")
        }
    }

    private func startSplit(_ draft: EntryDraft) {
        editor.draft?.split()
    }

    // MARK: Saving

    private func actions(_ draft: EntryDraft) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Button(draft.saveLabel) { Task { await editor.save() } }
                    .buttonStyle(PrimaryButtonStyle())
                    .keyboardShortcut(.return, modifiers: .command)
                    .help("Command-Return")
                    .disabled(!draft.canSave || editor.isSaving)
                    .accessibilityIdentifier("editor.save")
                Button("Cancel", action: cancel)
                    .buttonStyle(SecondaryButtonStyle())
                    .keyboardShortcut(.cancelAction)
                    .help("Escape")
                    .accessibilityIdentifier("editor.cancel")
                Spacer(minLength: 0)
            }
            .fixedSize(horizontal: false, vertical: true)
            if draft.entry.may.putBack {
                Button(putBackLabel(draft.entry)) { Task { await editor.putBack() } }
                    .buttonStyle(QuietButtonStyle())
                    .font(.system(size: 12))
                    .disabled(editor.isSaving)
                    .accessibilityIdentifier("editor.putBack")
            }
        }
        .padding(.top, 2)
    }

    private func putBackLabel(_ entry: EditableEntry) -> String {
        switch entry.from {
        case .bank: "Put Back as It Came"
        case .ledger: "Put Back as Your Ledger Had It"
        case .card: "Put Back"
        case .hand: "Delete"
        case .count: "Put Back"
        }
    }

    private func cancel() {
        editor.cancel()
        close()
    }

    // MARK: History

    private func history(_ entry: EditableEntry) -> some View {
        Panel(title: "History") {
            VStack(alignment: .leading, spacing: 6) {
                ForEach(entry.history) { change in
                    Text(EntryWords.change(change))
                        .font(.system(size: 12))
                        .foregroundStyle(change.standing ? Palette.ink2 : Palette.ink3)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .accessibilityIdentifier("editor.history")
    }

    private func labelled<Content: View>(_ title: String, @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(Palette.ink3)
            content()
        }
    }
}

/// One line the editor says: what was done, what was refused, or who will see a note.
private struct Line: View {
    enum Tone { case done, problem, warning }
    let text: String
    let tone: Tone
    let identifier: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: tone == .done ? "checkmark.circle.fill" : "exclamationmark.circle.fill")
                .foregroundStyle(tone == .done ? Palette.favourable : Palette.warning)
                .accessibilityHidden(true)
            Text(text)
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier(identifier)
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 6).fill(tone == .done ? Palette.sunk : Palette.warningBackground))
    }
}

/// Where a row, or a part of it, goes: a category the person's rows use, one of their own
/// accounts, or a category typed in full.
private struct TargetMenu: View {
    @Binding var target: PartTarget?
    let categories: [CategoryRef]
    let accounts: [OwnedAccount]
    let placeholder: String
    let identifier: String
    @State private var typing = false
    @State private var typed = ""

    var body: some View {
        Menu {
            if !categories.isEmpty {
                Section("Categories") {
                    ForEach(categories, id: \.name) { category in
                        Button(category.label) { target = .category(category) }
                    }
                }
            }
            if !accounts.isEmpty {
                Section("Your accounts") {
                    ForEach(accounts) { account in
                        Button(account.sharedWith.isEmpty ? account.name : "\(account.name), with \(account.sharedWith.joined(separator: ", "))") {
                            target = .account(account)
                        }
                    }
                }
            }
            Divider()
            Button("Another Category…") { typing = true }
        } label: {
            Text(target.map(Self.said) ?? placeholder)
                .foregroundStyle(target == nil ? Palette.ink3 : Palette.ink)
                .lineLimit(1)
        }
        .menuStyle(.borderlessButton)
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 8)
        .frame(height: 28)
        .background(RoundedRectangle(cornerRadius: 6).fill(Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Palette.control, lineWidth: 1))
        .accessibilityIdentifier(identifier)
        .popover(isPresented: $typing) {
            VStack(alignment: .leading, spacing: 8) {
                TextField("A full name, like Expenses:Garden", text: $typed)
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 260)
                    .onSubmit(use)
                Button("Use It", action: use)
                    .keyboardShortcut(.defaultAction)
                    .disabled(!typed.contains(":"))
            }
            .padding(12)
        }
    }

    /// A category by its name; one of the person's own accounts as the journal says a move
    /// there, "To Joint checking".
    static func said(_ target: PartTarget) -> String {
        if case .account(let account) = target { return "To \(account.name)" }
        return target.label
    }

    private func use() {
        let name = typed.trimmingCharacters(in: .whitespaces)
        guard name.contains(":") else { return }
        let label = name.split(separator: ":").last.map(String.init) ?? name
        target = .category(CategoryRef(name: name, label: label))
        typing = false
        typed = ""
    }
}
