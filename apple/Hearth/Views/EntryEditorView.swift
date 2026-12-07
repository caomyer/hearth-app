import HearthKit
import SwiftUI

/// The one editor for any row a person may change: a bank's, an entry of the household's own
/// ledger, a card payment or one made by hand, which it never has to tell apart. What may not
/// change is shown as it is, with one line saying why; a refusal is said in place, and what
/// was typed stays.
struct EntryEditorView: View {
    /// The editor this view opened with, kept for as long as the view is: the screen around it
    /// is drawn again whenever anything on it changes, and makes a new editor each time, which
    /// would come in still opening, its entry never asked for again and what was typed lost.
    @State private var editor: EntryEditor
    /// The categories the person's own rows use, to choose among.
    let categories: [CategoryRef]
    let currency: String
    let decisions: Decisions
    /// Closes the editor, as Escape does.
    let close: () -> Void
    /// What stands under the row's head, above what the person may change: for a row nobody
    /// has reviewed, that it waits, and its decision (`NotReviewedCard`).
    let lead: AnyView?

    init(
        editor: EntryEditor, categories: [CategoryRef], currency: String, decisions: Decisions,
        lead: AnyView? = nil, close: @escaping () -> Void
    ) {
        _editor = State(initialValue: editor)
        self.categories = categories
        self.currency = currency
        self.decisions = decisions
        self.lead = lead
        self.close = close
    }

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
                Unavailable(title: "Hearth's engine stopped", detail: "Quit hearth and open it again.")
            case .unreadable:
                Unavailable(
                    title: "This transaction could not be read",
                    detail: "Hearth's engine answered in a way this copy of the app does not understand. Quit hearth and open it again; if it stays, the app needs updating.")
            case .ready:
                if let draft = editor.draft {
                    form(draft)
                } else {
                    Unavailable(title: "Nothing to change", detail: "This transaction is not yours to change.")
                }
            }
        }
        .task {
            if editor.state == .opening { await editor.open() }
            arrangeForSnapshot()
            if editor.draft?.entry.isNew == true { focus = .amount }
        }
        // A new transaction, made, closes its sheet; its notice says where it went.
        .onChange(of: editor.made) { _, made in if made { close() } }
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
            // Room below the last field once scrolled to the end, and the form fading out
            // above the pinned bar rather than cut through by its edge.
            .contentMargins(.bottom, 12, for: .scrollContent)
            .mask(
                VStack(spacing: 0) {
                    Color.black
                    LinearGradient(colors: [.black, .clear], startPoint: .top, endPoint: .bottom)
                        .frame(height: 20)
                })
            Divider().overlay(Palette.line)
            // Always in view, whatever the window's height: the fields scroll under it.
            actions(draft)
                .padding(.horizontal, 20)
                .padding(.vertical, 12)
                .background(Palette.surface)
        }
        .onExitCommand(perform: cancel)
    }

    @ViewBuilder
    private func fields(_ draft: EntryDraft) -> some View {
        if draft.entry.isNew {
            newFields(draft)
        } else {
            VStack(alignment: .leading, spacing: 0) {
                header(draft)
                Rectangle().fill(Palette.line).frame(height: 1)
                VStack(alignment: .leading, spacing: 0) {
                    if let lead {
                        lead.padding(.top, 16)
                    }
                    yours(draft)
                    setBy(draft)
                    said(draft)
                        .padding(.top, 14)
                    if !draft.entry.history.isEmpty {
                        EditorSection(title: "History") {
                            HistoryList(history: draft.entry.history)
                        }
                        .accessibilityIdentifier("editor.history")
                    }
                }
                .padding(.horizontal, 18)
                .padding(.bottom, 18)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    // MARK: A row that is made, in the one inspector's shape

    /// What the row is, as the one inspector heads what was chosen: its payee, its amount as it
    /// stands, and its day and account; the close button cancels, as Escape does.
    private func header(_ draft: EntryDraft) -> some View {
        let entry = draft.entry
        return VStack(alignment: .leading, spacing: 0) {
            Text("Transaction")
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(Palette.ink3)
            Text(entry.payee ?? entry.original.payee ?? "No payee")
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(Palette.ink)
                .lineLimit(1)
                .padding(.top, 3)
                .padding(.trailing, 20)
            if let amount = entry.amount {
                Text(Figures.exact(amount, currency: currency))
                    .font(.system(size: 24, weight: .semibold))
                    .tracking(-0.36)
                    .monospacedDigit()
                    .foregroundStyle(amount.amount > 0 ? Palette.favourable : Palette.ink)
                    .textSelection(.enabled)
                    .padding(.top, 4)
                    .accessibilityIdentifier("editor.amount.fixed")
            }
            Text([Figures.day(entry.date, asOf: editor.screen?.asOf), entry.account?.name].compactMap { $0 }.joined(separator: " · "))
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
                .padding(.top, 3)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 18)
        .padding(.top, 16)
        .padding(.bottom, 14)
        .overlay(alignment: .topTrailing) {
            Button(action: cancel) {
                Image(systemName: "xmark")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(Palette.ink3)
                    .frame(width: 22, height: 22)
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .help("Close")
            .accessibilityLabel("Close")
            .accessibilityIdentifier("inspector.close")
            .padding(12)
        }
    }

    /// What the person may change: its words, where its money went, and its day, amount and
    /// account where those are theirs to change.
    private func yours(_ draft: EntryDraft) -> some View {
        let entry = draft.entry
        return EditorSection(title: "Yours to change") {
            VStack(alignment: .leading, spacing: 8) {
                words
                if entry.may.booking {
                    if draft.splitting {
                        // A split's parts take the whole width, each a target and a share.
                        VStack(alignment: .leading, spacing: 6) {
                            Text(heading(draft))
                                .font(.system(size: 12.5))
                                .foregroundStyle(Palette.ink2)
                            bookingField(draft)
                        }
                        .padding(.top, 4)
                    } else {
                        FormRow(title: heading(draft)) { bookingField(draft) }
                    }
                }
                if entry.may.date || entry.may.amount || entry.may.account {
                    facts(draft)
                        .padding(.top, 4)
                }
            }
        }
    }

    /// What the bank, a trade or a count set and the person may not change, shown as it is,
    /// locked, with one short line why, and the words as the bank sent them.
    @ViewBuilder
    private func setBy(_ draft: EntryDraft) -> some View {
        let entry = draft.entry
        let fixedDate = !entry.may.date
        let fixedAmount = !entry.may.amount && entry.amount != nil
        let fixedAccount = !entry.may.account && entry.account != nil
        if fixedDate || fixedAmount || fixedAccount || entry.original.payee != nil && entry.from == .bank {
            EditorSection(title: setByTitle(entry), locked: true) {
                VStack(alignment: .leading, spacing: 8) {
                    if fixedDate {
                        FormRow(title: "Date") { Locked(text: Figures.date(entry.date)) }
                    }
                    if fixedAmount, let amount = entry.amount {
                        FormRow(title: "Amount") { Locked(text: Figures.exactAmount(amount, currency: currency)) }
                    }
                    if fixedAccount, let account = entry.account {
                        FormRow(title: "Account") {
                            Locked(text: account.name).accessibilityIdentifier("editor.account")
                        }
                    }
                    if let fixed = EntryWords.fixed(entry) {
                        Text(fixed)
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink2)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("editor.fixed")
                    }
                    if entry.from == .bank, let sent = entry.original.payee {
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Text(sent)
                                .font(.system(size: 11.5, design: .monospaced))
                                .foregroundStyle(Palette.ink)
                                .textSelection(.enabled)
                            Text("as the bank sent it")
                                .font(.system(size: 12))
                                .foregroundStyle(Palette.ink3)
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityIdentifier("editor.sent")
                    }
                }
            }
        }
    }

    /// Who set what the person may not change: a bank's row by its bank's name, where the
    /// engine tells it, else as their bank.
    private func setByTitle(_ entry: EditableEntry) -> String {
        let bank = entry.setBy.flatMap { $0.isEmpty ? nil : "Set by \($0)" } ?? "Set by your bank"
        switch entry.fixed {
        case .bank?: return bank
        case .security?: return "Set by its trade"
        case .count?: return "Set by your count"
        case nil:
            switch entry.from {
            case .bank: return bank
            case .ledger: return "Set by your ledger"
            case .card: return "Set by both banks"
            case .hand, .count: return "Set when it was made"
            }
        }
    }

    /// What saving said, a refusal, and who else will read what is typed.
    @ViewBuilder
    private func said(_ draft: EntryDraft) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if let readers = EntryWords.newReaders(draft.newReaders) {
                Line(text: readers, tone: .warning, identifier: "editor.readers")
            }
            if let refusal = editor.refusal {
                Line(text: refusal, tone: .problem, identifier: "editor.refusal")
            }
            if let notice = decisions.notice, decisions.answered > 0, editor.refusal == nil {
                Line(text: notice.text, tone: notice.tone == .done ? .done : .problem, identifier: "editor.notice")
            }
        }
    }

    // MARK: A new one, in its sheet

    private func newFields(_ draft: EntryDraft) -> some View {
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

    /// A new one's head, in its sheet: what it is, and its day, amount and account.
    private func head(_ draft: EntryDraft) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("New Transaction")
                .font(.system(size: 20, weight: .semibold))
                .foregroundStyle(Palette.ink)
            facts(draft)
                .padding(.top, 8)
        }
    }

    /// Its day, amount and account, where they are its owner's to change.
    private func facts(_ draft: EntryDraft) -> some View {
        let entry = draft.entry
        return VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                if entry.may.date {
                    labelled("Date") {
                        DayField(
                            text: bound.dayText, day: draft.typedDay ?? entry.date, focus: $focus,
                            invalid: !draft.dayText.isEmpty && draft.typedDay == nil)
                    }
                    .frame(width: 170)
                }
                if entry.isNew {
                    labelled("Money") {
                        Picker("Money", selection: bound.outgoing) {
                            Text("Out").tag(true)
                            Text("In").tag(false)
                        }
                        .pickerStyle(.segmented)
                        .labelsHidden()
                        .frame(height: 28)
                        .help("Whether the money left the account or came into it")
                        .accessibilityIdentifier("editor.direction")
                    }
                    .frame(width: 96)
                }
                if entry.may.amount {
                    labelled("Amount") {
                        TextField(entry.isNew ? "0.00" : "", text: bound.amountText)
                            .modifier(FieldStyle(focused: focus == .amount, invalid: !draft.amountText.isEmpty && draft.typedAmount == nil))
                            .focused($focus, equals: .amount)
                            .monospacedDigit()
                            .multilineTextAlignment(.trailing)
                            .onSubmit { tidyAmount() }
                            .onChange(of: focus) { was, _ in if was == .amount { tidyAmount() } }
                            .plainTyping()
                            .accessibilityIdentifier("editor.amount")
                    }
                }
            }
            // A made row's account that is not its owner's to change is shown with what else
            // is set, locked (`setBy`).
            if entry.isNew || entry.may.account {
                labelled("Account") {
                    if entry.isNew, editor.keptAccounts.count > 1 {
                        // Another account kept by hand: what it may take is asked of it anew.
                        AccountMenu(
                            account: Binding(
                                get: { draft.account },
                                set: { chosen in
                                    guard let kept = editor.keptAccounts.first(where: { $0.id == chosen?.id }) else { return }
                                    Task { await editor.choose(kept) }
                                }),
                            accounts: editor.movesTo)
                    } else if entry.may.account, editor.movesTo.count > 1 {
                        AccountMenu(account: bound.account, accounts: editor.movesTo)
                    } else {
                        Text(draft.account?.name ?? "")
                            .foregroundStyle(Palette.ink)
                            .frame(height: 28, alignment: .leading)
                            .accessibilityIdentifier("editor.account")
                    }
                }
            }
        }
    }

    /// The amount as the app writes amounts, once it is one: its minus, grouping and places.
    private func tidyAmount() {
        guard let draft = editor.draft, let amount = draft.typedAmount else { return }
        // A new one's amount is shown without its sign, which Out or In says.
        editor.draft?.amountText = EntryDraft.shown(draft.entry.isNew ? abs(amount) : amount, places: draft.places)
    }

    /// Its words: label above field in a new one's sheet, beside it in the inspector.
    private func field<Content: View>(_ title: String, @ViewBuilder _ content: () -> Content) -> some View {
        Group {
            if editor.draft?.entry.isNew == true {
                labelled(title, content)
            } else {
                FormRow(title: title, content: content)
            }
        }
    }

    private var words: some View {
        VStack(alignment: .leading, spacing: 8) {
            field("Payee") {
                TextField(editor.draft?.entry.original.payee ?? "Shop, person or employer", text: bound.payee)
                    .modifier(FieldStyle(focused: focus == .payee, invalid: false))
                    .focused($focus, equals: .payee)
                    .disabled(editor.draft?.entry.may.payee != true)
                    .accessibilityIdentifier("editor.payee")
            }
            field("Description") {
                TextField(editor.draft?.entry.original.narration ?? "What it was for", text: bound.narration)
                    .modifier(FieldStyle(focused: focus == .narration, invalid: false))
                    .focused($focus, equals: .narration)
                    .accessibilityIdentifier("editor.narration")
            }
            field("Note") {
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
                bookingField(draft)
            }
        }
    }

    /// Its category, with the way to split it, or its split.
    @ViewBuilder
    private func bookingField(_ draft: EntryDraft) -> some View {
        if draft.splitting {
            split(draft)
        } else {
            HStack(spacing: 8) {
                // A new transaction goes to another account only as a part of a split.
                TargetMenu(
                    target: bound.category, categories: categories,
                    accounts: draft.entry.isNew ? [] : editor.accounts,
                    placeholder: "Choose a category", identifier: "editor.category")
                Button("Split") { startSplit(draft) }
                    .buttonStyle(SmallButtonStyle())
                    .keyboardShortcut("s", modifiers: [.command, .shift])
                    .help("Split it across categories (Shift-Command-S)")
                    .accessibilityIdentifier("editor.split")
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
                        .plainTyping()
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
        }
    }

    private func startSplit(_ draft: EntryDraft) {
        editor.draft?.split()
    }

    // MARK: Saving

    private func actions(_ draft: EntryDraft) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            // What a split still has to come to is the one thing to see while splitting: it is
            // pinned with Save, never scrolled away.
            if draft.splitting {
                Text(EntryWords.remainder(draft, currency: currency))
                    .font(.system(size: 12, weight: draft.remainder == 0 ? .regular : .semibold))
                    .monospacedDigit()
                    .foregroundStyle(draft.remainder == 0 ? Palette.ink3 : Palette.warning)
                    .accessibilityIdentifier("editor.remainder")
            }
            if draft.entry.isNew {
                // In a sheet, as every sheet on the Mac: Cancel on the left, the default on the
                // right, Return making it and Escape cancelling.
                HStack(spacing: 8) {
                    Spacer(minLength: 0)
                    cancelButton
                    saveButton(draft)
                        .keyboardShortcut(.defaultAction)
                        .help("Return")
                }
                .fixedSize(horizontal: false, vertical: true)
            } else {
                HStack(spacing: 8) {
                    saveButton(draft)
                        .keyboardShortcut(.return, modifiers: .command)
                        .help("Command-Return")
                    cancelButton
                    Spacer(minLength: 0)
                }
                .fixedSize(horizontal: false, vertical: true)
            }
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

    private func saveButton(_ draft: EntryDraft) -> some View {
        Button(draft.saveLabel) { Task { await editor.save() } }
            .buttonStyle(PrimaryButtonStyle())
            .disabled(!draft.canSave || editor.isSaving)
            .accessibilityIdentifier("editor.save")
    }

    private var cancelButton: some View {
        Button("Cancel", action: cancel)
            .buttonStyle(SecondaryButtonStyle())
            .keyboardShortcut(.cancelAction)
            .help("Escape")
            .accessibilityIdentifier("editor.cancel")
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
            HistoryList(history: entry.history)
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

/// A day as the app writes days, "Mar 5, 2026", which takes typing, read as a person types a
/// day, and offers a calendar to pick one from.
private struct DayField: View {
    @Binding var text: String
    let day: Day
    var focus: FocusState<EntryEditorView.Field?>.Binding
    let invalid: Bool
    @State private var picking = false

    var body: some View {
        HStack(spacing: 4) {
            TextField("", text: $text)
                .modifier(FieldStyle(focused: focus.wrappedValue == .day, invalid: invalid))
                .focused(focus, equals: .day)
                .onSubmit(tidy)
                .onChange(of: focus.wrappedValue) { was, _ in if was == .day { tidy() } }
                .plainTyping()
                .accessibilityIdentifier("editor.date")
            Button {
                picking = true
            } label: {
                Image(systemName: "calendar")
            }
            .buttonStyle(.plain)
            .foregroundStyle(Palette.ink3)
            .help("Choose a day")
            .accessibilityLabel("Choose a Day")
            .popover(isPresented: $picking) {
                DatePicker(
                    "Date",
                    selection: Binding(
                        get: { day.date(in: Self.utc) },
                        set: { text = Figures.date(Self.day(of: $0)) }),
                    displayedComponents: .date
                )
                .datePickerStyle(.graphical)
                .environment(\.timeZone, Self.utc.timeZone)
                .labelsHidden()
                .padding(12)
            }
        }
    }

    /// The day as the app writes it, once it is one.
    private func tidy() {
        if let read = Figures.readDay(text, near: day) { text = Figures.date(read) }
    }

    private static var utc: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC") ?? .gmt
        return calendar
    }

    private static func day(of moment: Date) -> Day {
        let parts = utc.dateComponents([.year, .month, .day], from: moment)
        return Day(year: parts.year ?? 2000, month: parts.month ?? 1, day: parts.day ?? 1)
    }
}

/// Which of the viewer's own accounts an entry is on, where it may move.
private struct AccountMenu: View {
    @Binding var account: OwnedAccount?
    let accounts: [OwnedAccount]

    var body: some View {
        Menu {
            ForEach(accounts) { choice in
                Button(choice.sharedWith.isEmpty ? choice.name : "\(choice.name), with \(choice.sharedWith.joined(separator: ", "))") {
                    account = choice
                }
            }
        } label: {
            Text(account?.name ?? "Choose an account")
                .foregroundStyle(account == nil ? Palette.ink3 : Palette.ink)
                .lineLimit(1)
        }
        .menuStyle(.borderlessButton)
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 8)
        .frame(height: 28)
        .background(RoundedRectangle(cornerRadius: 6).fill(Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Palette.control, lineWidth: 1))
        .accessibilityLabel("Account")
        .accessibilityValue(account?.name ?? "")
        .accessibilityIdentifier("editor.account")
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
