import HearthKit
import SwiftUI

// MARK: The search

/// One option of the search: a category, or one of the viewer's own accounts.
struct SearchOption: Identifiable, Equatable {
    enum Kind: Equatable {
        case category(CategoryRef)
        case account(AccountRef)
        /// A full ledger name typed that no option holds: "Expenses:Garden".
        case typed(String)
    }

    let kind: Kind
    let label: String
    let path: String
    /// How often it was used, or why it is not offered.
    let hint: String
    /// Shown, but not offered: closed on the row's day, or kept for another currency.
    let closed: Bool
    let section: String

    var id: String { "\(section)/\(path)/\(label)" }

    /// How a test finds it: by its label, or `typed` for a name typed in full.
    var identifier: String {
        if case .typed = kind { return "review.option.typed" }
        return "review.option.\(label)"
    }

    var destination: Destination? {
        guard !closed else { return nil }
        switch kind {
        case .category(let category): return .category(category)
        case .account(let account): return .account(account)
        case .typed(let name): return .typed(name)
        }
    }
}

/// The search under the decision: typing narrows the categories by short name or ledger path,
/// the household's most used first; a category the books close on the row's day is shown but
/// not offered. Return books the one chosen, reviews the row and moves on, in one key; the one
/// chosen is the row's own suggestion, or what the person typed or moved to, never a most used
/// category nobody chose (`Chooser`), and with none chosen Return does nothing.
struct CategorySearch: View {
    let desk: Desk
    let ui: ReviewUI
    var focus: FocusState<ReviewFocus?>.Binding
    let row: ReviewRow
    let detail: ReviewDetail?

    private var review: ReviewModel { desk.review }

    var body: some View {
        @Bindable var ui = ui
        let found = options
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 11))
                    .foregroundStyle(Palette.ink3)
                TextField(prompt, text: $ui.typed)
                    .textFieldStyle(.plain)
                    .foregroundStyle(Palette.ink)
                    .focused(focus, equals: .search)
                    .onSubmit { choose(found) }
                    .onExitCommand { ui.close() }
                    .onKeyPress(.downArrow) {
                        ui.highlighted = Chooser.moved(from: chosen(found), by: 1, count: found.count)
                        return .handled
                    }
                    .onKeyPress(.upArrow) {
                        ui.highlighted = Chooser.moved(from: chosen(found), by: -1, count: found.count)
                        return .handled
                    }
                    .onChange(of: ui.typed) { ui.highlighted = nil }
                    .accessibilityIdentifier("review.search")
                    .plainTyping()
            }
            .font(.system(size: 13))
            .padding(.leading, 10)
            .padding(.trailing, 6)
            .frame(height: 32)
            .background(RoundedRectangle(cornerRadius: 8).fill(Palette.surface))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Palette.accent, lineWidth: 1))
            .background(RoundedRectangle(cornerRadius: 8).strokeBorder(Palette.accent.opacity(0.25), lineWidth: 4).padding(-3))
            .overlay(alignment: .topLeading) {
                results(found)
                    .padding(.horizontal, 16)
                    .offset(y: 26)
            }
            .zIndex(1)
        }
        .onChange(of: chosen(found) != nil, initial: true) { _, now in ui.searchChosen = now }
        .onAppear {
            focus.wrappedValue = .search
            // Again once the click or key that opened it is done with the focus.
            DispatchQueue.main.async { focus.wrappedValue = .search }
        }
    }

    private var prompt: String {
        if case .search(.accounts) = ui.open { return "Type one of your accounts" }
        if case .search(.elsewhere(accounts: true)) = ui.open { return "Type one of your accounts" }
        if ui.open == .search(.group) {
            return answersByCategory ? "Type one of your accounts, or a category" : "Type one of your accounts"
        }
        return "Type a category or a ledger path"
    }

    /// The group "Where did it go?" asks of the row, all of which the group search answers.
    private var asks: WhereAsk? { review.queue?.group(of: row)?.where }

    /// Whether the group's question may be answered by a category: not a card's payment.
    private var answersByCategory: Bool {
        guard let question = asks?.question else { return true }
        return question != .paidTo && question != .paidFrom
    }

    /// What Return does with a line chosen: books it, or for a group, shows every row the
    /// answer would settle first.
    private var returnSays: String {
        guard ui.open == .search(.group), let size = review.offer?.rows.count else { return "book it and go on" }
        return "see all \(size.formatted()) first"
    }

    private func results(_ found: [SearchOption]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                if found.isEmpty {
                    Text(nothingFound)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(Palette.ink3)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 10)
                }
                ForEach(Array(found.enumerated()), id: \.element.id) { index, option in
                    if index == 0 || found[index - 1].section != option.section {
                        Text(option.section)
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(Palette.ink3)
                            .padding(.horizontal, 12)
                            .padding(.top, 6)
                            .padding(.bottom, 2)
                    }
                    SearchRow(option: option, typed: ui.typed, on: index == chosen(found))
                        .accessibilityIdentifier(option.identifier)
                        .onTapGesture {
                            ui.highlighted = index
                            choose(found)
                        }
                }
            }
            .padding(.vertical, 4)
            .frame(maxHeight: 278, alignment: .top)
            .clipped()
            HStack(spacing: 12) {
                HStack(spacing: 4) {
                    Keycap("\u{2191}")
                    Keycap("\u{2193}")
                    Text("choose")
                }
                HStack(spacing: 4) {
                    Keycap("Return")
                    // With nothing chosen, Return books nothing: the person types or chooses.
                    Text(chosen(found) == nil ? "type or choose one first" : returnSays)
                }
                HStack(spacing: 4) {
                    Keycap("esc")
                    Text("back")
                }
            }
            .font(.system(size: 11.5))
            .foregroundStyle(Palette.ink3)
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Palette.sunk)
            .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
        }
        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.surface))
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.lineStrong, lineWidth: 1))
        .shadow(color: .black.opacity(0.18), radius: 20, y: 12)
        .shadow(color: .black.opacity(0.10), radius: 3, y: 2)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.results")
    }

    /// What the list says with nothing in it: for one of the viewer's accounts hearth does not
    /// see, that none is named yet, where nothing was typed.
    private var nothingFound: String {
        let accountsOnly = ui.open == .search(.elsewhere(accounts: true)) || (ui.open == .search(.group) && !answersByCategory)
        guard accountsOnly else { return "Nothing matches. Categories come from your ledger." }
        if (asks?.accounts ?? []).isEmpty {
            return "No account of yours that hearth does not see is named yet. Add one by hand in Accounts."
        }
        return "None of your accounts that hearth does not see matches."
    }

    /// The line chosen: where the person moved, else as `Chooser` says, never a most used
    /// category nobody chose.
    private func chosen(_ found: [SearchOption]) -> Int? {
        Chooser.chosen(
            picked: ui.highlighted, count: found.count, typed: ui.typed,
            suggestionFirst: found.first?.section == Self.suggested)
    }

    private static let suggested = "Suggested"

    private func choose(_ found: [SearchOption]) {
        guard let index = chosen(found) else { return }
        let option = found[index]
        guard let destination = option.destination else {
            review.say(refusal: ReviewWords.closedCategory(option.label, on: Figures.day(row.date, asOf: review.queue?.asOf)))
            ui.close()
            return
        }
        if ui.open == .search(.group) {
            // The answer for every row of the group: nothing is decided until the sheet of the
            // rows it will answer is confirmed.
            ui.close()
            ui.groupAnswer = destination
            ui.open = .sheet
            return
        }
        ui.close()
        Task { await review.book(row, to: destination) }
    }

    /// The options, as typed: most used first when nothing is typed, the label's start before
    /// the rest of it, the viewer's own accounts after; at most seven.
    private var options: [SearchOption] {
        let words = ui.typed.trimmingCharacters(in: .whitespaces).lowercased()
        var found: [SearchOption] = []
        if case .search(let search) = ui.open {
            switch search {
            case .categories:
                found = categories(words) + accounts(words)
            case .accounts:
                found = accounts(words)
            case .elsewhere(let mine):
                found = mine ? elsewhereAccounts(words) : elsewhereCategories(words)
            case .group:
                found = groupAnswers(words)
            }
        }
        // With nothing typed, the row's own suggestion first, under its own heading, and chosen.
        if ui.open == .search(.categories), let suggested = row.suggested?.name {
            let paths = found.map(\.path)
            if Chooser.leadsWithSuggestion(paths, suggested: suggested, typed: words) {
                let order = Chooser.arranged(paths, suggested: suggested, typed: words)
                found = order.map { found[$0] }
                let first = found[0]
                found[0] = SearchOption(
                    kind: first.kind, label: first.label, path: first.path, hint: first.hint,
                    closed: first.closed, section: Self.suggested)
            }
        }
        // A full ledger name typed that no line holds, wherever a category may answer.
        let takesTyped =
            ui.open == .search(.categories) || ui.open == .search(.elsewhere(accounts: false))
            || (ui.open == .search(.group) && answersByCategory)
        if words.contains(":"), !found.contains(where: { $0.path.lowercased() == words }), takesTyped {
            let name = ui.typed.trimmingCharacters(in: .whitespaces)
            found.append(
                SearchOption(
                    kind: .typed(name), label: name.split(separator: ":").last.map(String.init) ?? name,
                    path: name, hint: "New in your books", closed: false, section: "Categories"))
        }
        return Array(found.prefix(7))
    }

    private func matches(_ label: String, _ path: String, _ words: String) -> Bool {
        words.isEmpty || label.lowercased().contains(words) || path.lowercased().contains(words)
    }

    private func ranked(_ options: [SearchOption], _ words: String) -> [SearchOption] {
        guard !words.isEmpty else { return options }
        return options.enumerated().sorted { one, other in
            let first = one.element.label.lowercased().hasPrefix(words)
            let second = other.element.label.lowercased().hasPrefix(words)
            if first != second { return first }
            return one.offset < other.offset
        }.map(\.element)
    }

    private func categories(_ words: String) -> [SearchOption] {
        let offered = (detail?.categories ?? []).filter { matches($0.label, $0.name, words) }
        let section = words.isEmpty ? "Most used" : "Categories"
        return ranked(
            offered.map { category in
                SearchOption(
                    kind: .category(category.ref), label: category.label, path: category.name,
                    hint: hint(category), closed: !category.open, section: section)
            }, words)
    }

    private func hint(_ category: ReviewDetail.Offered) -> String {
        if !category.open {
            if let closes = category.closes {
                return "Closed since \(Figures.date(closes))"
            }
            return "Not open on its day"
        }
        switch category.used {
        case 0: return ""
        case 1: return "Once"
        case 2: return "Twice"
        default: return "\(category.used.formatted()) times"
        }
    }

    private func accounts(_ words: String) -> [SearchOption] {
        (detail?.accounts ?? []).filter { matches($0.name, "", words) }.map { account in
            SearchOption(
                kind: .account(account), label: account.name, path: "", hint: "Yours", closed: false,
                section: "My accounts")
        }
    }

    private func elsewhereAccounts(_ words: String) -> [SearchOption] {
        (asks?.accounts ?? []).filter { matches($0.name, "", words) }.map { account in
            SearchOption(
                kind: .account(account), label: account.name, path: "", hint: "Hearth does not see it",
                closed: false, section: "My accounts")
        }
    }

    /// The categories "Someone else" offers: those rows like it were booked to, then every
    /// other the row may be booked to, so income is never answered from spending alone.
    private func elsewhereCategories(_ words: String, section named: String? = nil) -> [SearchOption] {
        let section = named ?? (words.isEmpty ? "Most used" : "Categories")
        let first = (asks?.categories ?? []).map { category in
            SearchOption(
                kind: .category(category), label: category.label, path: category.name, hint: "",
                closed: false, section: section)
        }
        let listed = Set(first.map(\.path))
        let rest = (detail?.categories ?? []).filter { !listed.contains($0.name) }.map { category in
            SearchOption(
                kind: .category(category.ref), label: category.label, path: category.name, hint: hint(category),
                closed: !category.open, section: section)
        }
        return ranked((first + rest).filter { matches($0.label, $0.path, words) }, words)
    }

    /// Where all of a group went, given once: what rows like it went to before, chosen to begin
    /// with, the viewer's other accounts hearth does not see, then, where the question allows
    /// it, the categories "Someone else" offers.
    private func groupAnswers(_ words: String) -> [SearchOption] {
        let learned = asks?.learned
        var found: [SearchOption] = []
        if let learned, matches(learned.account.name, "", words) {
            let like = "Like \(learned.like.formatted()) past \(learned.like == 1 ? "decision" : "decisions")"
            found.append(
                SearchOption(
                    kind: .account(learned.account), label: learned.account.name, path: "", hint: like, closed: false,
                    section: Self.suggested))
        }
        found += elsewhereAccounts(words).filter { option in learned.map { option.kind != .account($0.account) } ?? true }
        if answersByCategory {
            found += elsewhereCategories(words, section: asks.map { ReviewWords.other($0.question) } ?? "Someone else")
        }
        return found
    }
}

private struct SearchRow: View {
    let option: SearchOption
    let typed: String
    let on: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                marked(option.label)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(on ? Color.white : option.closed ? Palette.ink3 : Palette.ink)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(option.hint)
                    .font(.system(size: 11.5))
                    .foregroundStyle(on ? Color.white.opacity(0.82) : Palette.ink3)
            }
        }
        // Where the ledger keeps it is still found by what is typed, and said only in its help.
        .help(option.path.isEmpty ? "" : "Kept in your ledger as \(option.path)")
        .lineLimit(1)
        .padding(.horizontal, 12)
        .padding(.vertical, 4)
        .background(RoundedRectangle(cornerRadius: 6).fill(on ? Palette.selection : Color.clear))
        .padding(.horizontal, 4)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// The words typed, in bold where they are found.
    private func marked(_ text: String) -> Text {
        let words = typed.trimmingCharacters(in: .whitespaces)
        guard !words.isEmpty, let range = text.range(of: words, options: .caseInsensitive) else {
            return Text(text)
        }
        return Text(text[..<range.lowerBound]) + Text(text[range]).fontWeight(.bold) + Text(text[range.upperBound...])
    }
}

// MARK: A split

/// The decision box turned into parts: the last part takes whatever the others leave, so the
/// parts always come to the row's own amount. Command-Return saves and reviews.
struct SplitBox: View {
    let desk: Desk
    let ui: ReviewUI
    var focus: FocusState<ReviewFocus?>.Binding
    let row: ReviewRow
    @Bindable var editor: EntryEditor

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Split into parts")
                    .fontWeight(.semibold)
                    .foregroundStyle(Palette.ink2)
                Spacer()
                Text("Up to \(EntryDraft.mostParts)")
                    .foregroundStyle(Palette.ink3)
            }
            .font(.system(size: 12))
            if let draft = editor.draft {
                VStack(spacing: 6) {
                    ForEach(Array(draft.parts.enumerated()), id: \.element.id) { index, part in
                        partRow(part, last: index == draft.parts.count - 1, first: index == 0, draft: draft)
                    }
                }
                .padding(.top, 8)
                HStack(spacing: 10) {
                    Button("Add a part") { editor.draft?.addPart() }
                        .buttonStyle(QuietButtonStyle())
                        .font(.system(size: 12.5, weight: .medium))
                        .disabled(draft.parts.count >= EntryDraft.mostParts)
                    Spacer()
                    Text(sum(draft))
                        .foregroundStyle(draft.remainder == 0 ? Palette.ink2 : Palette.warning)
                }
                .font(.system(size: 12.5))
                .padding(.top, 10)
                if let refusal = editor.refusal {
                    InPlaceRefusal(text: refusal, warn: false)
                        .padding(.top, 10)
                }
                HStack(spacing: 10) {
                    Spacer()
                    ActButton(title: "Cancel", key: "esc") {
                        editor.cancel()
                        ui.close()
                    }
                    Button {
                        save()
                    } label: {
                        HStack(spacing: 8) {
                            Text(draft.saveLabel)
                            Keycap("\u{2318}\u{21A9}", onAccent: true)
                        }
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(draft.canSave ? Palette.onAccent : Palette.ink3)
                        .padding(.leading, 14)
                        .padding(.trailing, 10)
                        .frame(height: 32)
                        .background(RoundedRectangle(cornerRadius: 7).fill(draft.canSave ? Palette.accent : Palette.line))
                    }
                    .buttonStyle(.plain)
                    .keyboardShortcut(.return, modifiers: .command)
                    .disabled(!draft.canSave || editor.isSaving)
                    .accessibilityIdentifier("review.split.save")
                }
                .padding(.top, 10)
            }
        }
        .onExitCommand {
            editor.cancel()
            ui.close()
        }
    }

    @ViewBuilder
    private func partRow(_ part: DraftPart, last: Bool, first: Bool, draft: EntryDraft) -> some View {
        HStack(spacing: 8) {
            // The field as the design draws it, the menu of where a part may go laid over it.
            ZStack {
                HStack(spacing: 6) {
                    Text(part.target?.label ?? "Choose where")
                        .foregroundStyle(part.target == nil ? Palette.ink3 : Palette.ink)
                    Spacer(minLength: 4)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 8, weight: .semibold))
                        .foregroundStyle(Palette.ink3)
                }
                .font(.system(size: 13))
                .padding(.horizontal, 10)
                .frame(maxWidth: .infinity)
                .frame(height: 30)
                .background(RoundedRectangle(cornerRadius: 7).fill(Palette.surface))
                .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Palette.control, lineWidth: 1))
                .allowsHitTesting(false)
                Menu {
                    ForEach(targets(draft), id: \.self) { target in
                        Button(target.label) { setTarget(part.id, target) }
                    }
                } label: {
                    Color.clear.frame(maxWidth: .infinity, maxHeight: .infinity)
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .opacity(0.02)
                .accessibilityLabel("Where this part goes")
            }
            .frame(maxWidth: .infinity, minHeight: 30, maxHeight: 30)
            HStack(spacing: 6) {
                if last {
                    Text("The rest")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink2)
                    Spacer(minLength: 0)
                    Text(DraftDisplay.share(part, draft: draft))
                        .foregroundStyle(Palette.ink2)
                } else {
                    TextField(
                        "0.00",
                        text: Binding(get: { part.share }, set: { editor.draft?.setShare(part.id, $0) })
                    )
                    .textFieldStyle(.plain)
                    .multilineTextAlignment(.trailing)
                    .focused(focus, equals: first ? .split : nil)
                }
            }
            .font(.system(size: 13))
            .monospacedDigit()
            .padding(.horizontal, 10)
            .frame(width: 132, height: 30)
            .background(RoundedRectangle(cornerRadius: 7).fill(last ? Palette.sunk : Palette.surface))
            .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(last ? Palette.lineStrong : Palette.control, lineWidth: 1))
            Button {
                editor.draft?.removePart(part.id)
            } label: {
                Image(systemName: "minus")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(Palette.ink3)
                    .frame(width: 18, height: 18)
                    .overlay(Circle().strokeBorder(Palette.control, lineWidth: 1.5))
            }
            .buttonStyle(.plain)
            .disabled(draft.parts.count <= 2)
            .accessibilityLabel("Take this part away")
        }
        .onAppear { if first { focus.wrappedValue = .split } }
    }

    private func targets(_ draft: EntryDraft) -> [PartTarget] {
        let detail = ui.fronts[row.id]?.detail.content
        let categories = (detail?.categories ?? []).filter(\.open).map { PartTarget.category($0.ref) }
        return categories + editor.accounts.map(PartTarget.account)
    }

    private func setTarget(_ id: UUID, _ target: PartTarget) {
        guard let index = editor.draft?.parts.firstIndex(where: { $0.id == id }) else { return }
        editor.draft?.parts[index].target = target
    }

    private func sum(_ draft: EntryDraft) -> String {
        let whole = Figures.exact(Money(abs(draft.total)), currency: row.currency(or: desk.review.queue?.currency ?? "USD"))
        if draft.remainder == 0 { return "The parts come to \(whole), the whole transaction." }
        let left = Figures.exact(Money(abs(draft.remainder)), currency: row.currency(or: desk.review.queue?.currency ?? "USD"))
        return "\(left) is left to place of \(whole)."
    }

    private func save() {
        Task {
            await editor.save()
            if editor.refusal == nil { ui.close() }
        }
    }
}

/// How a part's share reads where the person does not type it.
enum DraftDisplay {
    static func share(_ part: DraftPart, draft: EntryDraft) -> String {
        guard let share = draft.share(part) else { return part.share }
        return EntryDraft.shown(abs(share), places: draft.places)
    }
}

// MARK: A group's accept

/// Every row a group's accept, or the answer given once for all of it, would settle, before it
/// does: Return settles exactly those; Escape goes back to the one row. Never a surprise bulk
/// act, never offered for a group of guesses, and never opened with nothing to apply: what it
/// says it will do (`act`) is what it does.
struct GroupSheet: View {
    let review: ReviewModel
    let ui: ReviewUI
    let group: ReviewGroup
    let act: GroupAct
    @FocusState private var focused: Bool

    var body: some View {
        let rows = review.rows(of: group)
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 4) {
                Text(GroupWords.heading(act, count: rows.count))
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                Text(GroupWords.explained(act, asks: group.where))
                    .font(.system(size: 12.5))
                    .foregroundStyle(Palette.ink2)
                    .lineSpacing(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, 20)
            .padding(.top, 18)
            .padding(.bottom, 10)
            ScrollView {
                VStack(spacing: 0) {
                    ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                        HStack(spacing: 10) {
                            Text(Figures.day(row.date, asOf: review.queue?.asOf))
                                .foregroundStyle(Palette.ink3)
                                .frame(width: 52, alignment: .leading)
                            Text(row.title)
                                .frame(maxWidth: .infinity, alignment: .leading)
                            Text(row.account?.name ?? "")
                                .foregroundStyle(Palette.ink3)
                                .frame(width: 120, alignment: .leading)
                            Text(Figures.exactAmount(row.amount, in: row.currency(apartFrom: review.queue?.currency ?? "USD"), books: review.queue?.currency ?? "USD"))
                                .monospacedDigit()
                                .frame(width: 84, alignment: .trailing)
                        }
                        .font(.system(size: 12.5))
                        .foregroundStyle(Palette.ink)
                        .lineLimit(1)
                        .padding(.vertical, 5)
                        .overlay(alignment: .top) {
                            if index > 0 { Rectangle().fill(Palette.line).frame(height: 1) }
                        }
                    }
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 2)
            }
            .frame(maxHeight: 420)
            .fixedSize(horizontal: false, vertical: true)
            .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
            .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
            HStack(spacing: 10) {
                // What the engine says they move, never a sum made here, and what it leaves out.
                Text(
                    "\(ReviewWords.transactions(rows.count)) · \(Figures.exact(group.moved, currency: review.queue?.currency ?? "USD"))"
                        + (group.notCounting.map { ", \($0)" } ?? ""))
                    .foregroundStyle(Palette.ink2)
                Spacer()
                ActButton(title: "Cancel", key: "esc") { ui.close() }
                PrimaryKeyButton(title: GroupWords.confirm(act, count: rows.count), key: "\u{21A9}") {
                    accept()
                }
                .accessibilityIdentifier("review.sheet.accept")
            }
            .font(.system(size: 12.5))
            .padding(.horizontal, 20)
            .padding(.vertical, 12)
        }
        .background(Palette.surface)
        .clipShape(UnevenRoundedRectangle(bottomLeadingRadius: 12, bottomTrailingRadius: 12))
        .overlay(
            UnevenRoundedRectangle(bottomLeadingRadius: 12, bottomTrailingRadius: 12)
                .strokeBorder(Palette.lineStrong, lineWidth: 1)
        )
        .shadow(color: .black.opacity(0.18), radius: 20, y: 12)
        .focusable()
        .focusEffectDisabled()
        .focused($focused)
        .onKeyPress(.return) {
            accept()
            return .handled
        }
        .onExitCommand { ui.close() }
        .onAppear { focused = true }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.sheet")
    }

    private func accept() {
        ui.close()
        Task { await review.settle(group, as: act) }
    }
}

extension ReviewUI {
    /// What the sheet over `group` would settle it as: its one suggestion, or the answer given
    /// for all of it; nil, and no sheet, when there is nothing to apply.
    @MainActor
    func act(for group: ReviewGroup?) -> GroupAct? {
        group.flatMap { GroupAct.of($0, answer: groupAnswer) }
    }
}

// MARK: Every key

/// Every key in Review, over the row (?): each is also in the Review menu.
struct ReviewHelp: View {
    let ui: ReviewUI
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                Text("Keys in Review")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                Spacer()
                HStack(spacing: 4) {
                    Text("Every key is also in the Review menu.")
                    Keycap("esc")
                    Text("closes")
                }
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
            }
            HStack(alignment: .top, spacing: 22) {
                ForEach(ReviewKeyMap.groups, id: \.title) { group in
                    VStack(alignment: .leading, spacing: 0) {
                        Text(group.title)
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(Palette.ink3)
                            .padding(.bottom, 4)
                        ForEach(Array(group.keys.enumerated()), id: \.offset) { index, key in
                            HStack(alignment: .firstTextBaseline, spacing: 8) {
                                HStack(spacing: 2) { ForEach(key.keys, id: \.self) { Keycap($0) } }
                                    .frame(width: 62, alignment: .leading)
                                Text(key.short)
                                    .foregroundStyle(Palette.ink2)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            .font(.system(size: 12.5))
                            .padding(.vertical, 4)
                            .overlay(alignment: .top) {
                                if index > 0 { Rectangle().fill(Palette.line).frame(height: 1) }
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .padding(.top, 14)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 26)
        .padding(.vertical, 22)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 14).fill(Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Palette.lineStrong, lineWidth: 1))
        .shadow(color: .black.opacity(0.18), radius: 20, y: 12)
        .focusable()
        .focusEffectDisabled()
        .focused($focused)
        .onKeyPress(characters: ["?"]) { _ in
            ui.close()
            return .handled
        }
        .onExitCommand { ui.close() }
        .onAppear { focused = true }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.help")
    }
}

/// The keyboard map of the approved design, in one place: the help over the row, Help >
/// Keyboard Shortcuts and the Review menu all say these.
enum ReviewKeyMap {
    struct Key {
        let keys: [String]
        /// As the help over the row says it.
        let short: String
        /// As Help > Keyboard Shortcuts says it.
        let long: String
    }

    struct Group {
        let title: String
        let keys: [Key]
    }

    static let groups: [Group] = [
        Group(
            title: "Deciding",
            keys: [
                Key(keys: ["\u{21A9}"], short: "Accept, or what the row\u{2019}s Return says", long: "Accept as suggested, or do what the row\u{2019}s Return says (Confirm, the matching account)"),
                Key(keys: ["C"], short: "Type a category, Return books it", long: "Type a category; Return books it and moves on"),
                Key(keys: ["1", "2", "3"], short: "One of the row\u{2019}s own answers", long: "Pick one of the row\u{2019}s own answers (ways it was booked before, where it went)"),
                Key(keys: ["A"], short: "Accept or answer the group, after seeing it", long: "Accept the group, or answer all of it once, after seeing its rows"),
                Key(keys: ["\u{21E7}S"], short: "Split into parts", long: "Split into parts"),
                Key(keys: ["T"], short: "Between my own accounts", long: "Between my own accounts"),
                Key(keys: ["X"], short: "Not a transaction, where allowed", long: "Not a transaction, where its bank allows it"),
                Key(keys: ["N"], short: "Note, saving accepts as shown", long: "Note; saving it accepts as shown"),
                Key(keys: ["E"], short: "Edit payee and description", long: "Edit payee and description"),
            ]),
        Group(
            title: "Moving",
            keys: [
                Key(keys: ["J", "\u{2193}"], short: "Next, deciding nothing", long: "Next row, deciding nothing"),
                Key(keys: ["K", "\u{2191}"], short: "Previous", long: "Previous row"),
                Key(keys: ["S"], short: "Skip for later", long: "Skip for later; it waits at the end"),
                Key(keys: ["F"], short: "Leave for the other owner", long: "Leave for the other owner (joint rows)"),
                Key(keys: ["U", "\u{2318}Z"], short: "Undo the last decision", long: "Undo the last decision"),
                Key(keys: ["H"], short: "What this sitting decided", long: "What this sitting decided"),
            ]),
        Group(
            title: "Scope and window",
            keys: [
                Key(keys: ["M"], short: "Only this merchant, and back", long: "Only this merchant, and back"),
                Key(keys: ["O"], short: "Order the queue", long: "Order: by group, oldest, newest, largest, least sure, most sure"),
                Key(keys: ["\u{2318}F"], short: "Find a merchant or words", long: "Find a merchant or words"),
                Key(keys: ["L"], short: "Row or list", long: "Row or list"),
                Key(keys: ["\\"], short: "Show or hide the queue", long: "Show or hide the queue"),
                Key(keys: ["B"], short: "The entry as your books hold it", long: "Show the entry as the books will hold it"),
            ]),
    ]
}

// MARK: This sitting

/// What this sitting decided, newest first (H): the latest can be taken back from here; any
/// earlier one is changed where it is.
struct SittingPopover: View {
    let review: ReviewModel
    let ui: ReviewUI

    var body: some View {
        let steps = review.sitting.steps
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("This sitting")
                    .font(.system(size: 13, weight: .semibold))
                Spacer()
                Text("\(review.sitting.decided.formatted()) \(review.sitting.decided == 1 ? "decision" : "decisions")")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
            }
            .foregroundStyle(Palette.ink)
            .padding(.horizontal, 14)
            .padding(.top, 12)
            .padding(.bottom, 8)
            if steps.isEmpty {
                Text("Nothing decided yet in this sitting.")
                    .font(.system(size: 12.5))
                    .foregroundStyle(Palette.ink3)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
            }
            ForEach(Array(steps.prefix(6).enumerated()), id: \.element.id) { index, step in
                let latest = index == 0 && step.undoable
                HStack(alignment: .center, spacing: 10) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(step.said)
                            .font(.system(size: 12.5))
                            .foregroundStyle(step.undoable ? Palette.ink : Palette.ink3)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(Figures.moment(step.at))
                            .font(.system(size: 11.5))
                            .foregroundStyle(Palette.ink3)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if latest {
                        ActButton(title: "Undo", key: "\u{2318}Z") {
                            Task { await review.undo() }
                        }
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                .background(latest ? Palette.accentBackground : Color.clear)
                .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
            }
            Text("Only the latest is taken back from here; open any other to change it, or find it in Transactions.")
                .font(.system(size: 11.5))
                .foregroundStyle(Palette.ink3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Palette.sunk)
                .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
        }
        .frame(width: 380)
        .background(RoundedRectangle(cornerRadius: 12).fill(Palette.surface))
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.lineStrong, lineWidth: 1))
        .shadow(color: .black.opacity(0.18), radius: 20, y: 12)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.sitting")
    }
}

// MARK: The end

/// All caught up: what this sitting settled, and what is left on purpose, rows skipped for
/// later and rows waiting for the other owner.
struct ReviewEnd: View {
    let review: ReviewModel
    let queue: ReviewQueue
    /// Whether the rows Review cannot hold are listed here, as the queue is not beside it to
    /// list them under.
    var listsNotHeld = true

    /// What Review cannot hold: while there is any, the end never says everything is done.
    private var unheld: [ReviewQueue.NotHeld] { queue.unheld }

    var body: some View {
        let later = review.later
        let left = review.leftForOthers.count
        VStack(spacing: 0) {
            Group {
                if unheld.isEmpty {
                    Image(systemName: "checkmark")
                        .font(.system(size: 24, weight: .bold))
                        .foregroundStyle(Palette.favourable)
                        .background(Circle().fill(Palette.favourable.opacity(0.12)).frame(width: 56, height: 56))
                } else {
                    Image(systemName: "tray")
                        .font(.system(size: 22, weight: .medium))
                        .foregroundStyle(Palette.ink2)
                        .background(Circle().fill(Palette.sunk).frame(width: 56, height: 56))
                }
            }
            .frame(width: 56, height: 56)
            .padding(.bottom, 14)
            Text(!unheld.isEmpty ? ReviewWords.nothingToAsk : queue.total > 0 ? "All caught up" : "Nothing to review")
                .font(.system(size: 24, weight: .semibold))
                .tracking(-0.3)
                .foregroundStyle(Palette.ink)
                .accessibilityIdentifier("review.caughtUp")
            Text(said)
                .font(.system(size: 13))
                .foregroundStyle(Palette.ink2)
                .multilineTextAlignment(.center)
                .lineSpacing(3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
            if !later.isEmpty || left > 0 {
                VStack(spacing: 0) {
                    if !later.isEmpty {
                        HStack(spacing: 12) {
                            VStack(alignment: .leading, spacing: 0) {
                                Text("\(later.count.formatted()) skipped for later")
                                    .foregroundStyle(Palette.ink)
                                Text(later.map(\.title).formatted(.list(type: .and)).replacingOccurrences(of: " and ", with: ", "))
                                    .font(.system(size: 12))
                                    .foregroundStyle(Palette.ink3)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            PrimaryKeyButton(title: "Review them", key: "\u{21A9}") { review.reviewSkipped() }
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 11)
                    }
                    if left > 0 {
                        HStack(spacing: 12) {
                            VStack(alignment: .leading, spacing: 0) {
                                Text("\(left.formatted()) left for \(whom)")
                                    .foregroundStyle(Palette.ink)
                                Text("\(whom) \(whomSees) \(left == 1 ? "it" : "them") first; either of you can still decide.")
                                    .font(.system(size: 12))
                                    .foregroundStyle(Palette.ink3)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            Button("Show") { review.showLeft() }
                                .buttonStyle(QuietButtonStyle())
                                .accessibilityIdentifier("review.end.showLeft")
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 11)
                        .overlay(alignment: .top) {
                            if !later.isEmpty { Rectangle().fill(Palette.line).frame(height: 1) }
                        }
                    }
                }
                .font(.system(size: 13))
                .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.line, lineWidth: 1))
                .padding(.top, 22)
            }
            if listsNotHeld, !unheld.isEmpty {
                NotHeldList(rows: unheld, books: queue.currency, asOf: queue.asOf)
                    .padding(.horizontal, 6)
                    .padding(.bottom, 4)
                    .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.line, lineWidth: 1))
                    .padding(.top, 22)
            }
            Text("New transactions wait here until you look at them; until then they count at their suggested category.")
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 18)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.end")
    }

    /// Whom the viewer left rows for, by name.
    private var whom: String {
        let names = Set(review.leftForOthers.flatMap { $0.left?.for ?? [] }).sorted()
        return names.isEmpty ? "the other owner" : names.formatted(.list(type: .and))
    }

    private var whomSees: String {
        Set(review.leftForOthers.flatMap { $0.left?.for ?? [] }).count > 1 ? "see" : "sees"
    }

    private var said: String {
        if !unheld.isEmpty {
            let decided = review.sitting.decided
            let sitting = decided > 0 ? "You decided \(ReviewWords.transactions(decided)) this sitting. " : ""
            return sitting + ReviewWords.notHeldSaid(unheld.count, listedBelow: listsNotHeld)
        }
        let decided = review.sitting.decided
        guard decided > 0 else {
            return "Every row in your accounts has been looked at, except what you left on purpose."
        }
        return "You decided \(ReviewWords.transactions(decided)) this sitting. Every row in your accounts has been looked at, except what you left on purpose."
    }
}
