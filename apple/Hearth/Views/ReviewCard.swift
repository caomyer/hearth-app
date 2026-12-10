import AppKit
import HearthKit
import SwiftUI

/// The row in front, large: its day, account and who owns it, the merchant and the amount, the
/// bank's own words, the decision with its reason, the other things that may be done, the group
/// it may be settled with, and how its merchant was booked before.
struct ReviewCard: View {
    let desk: Desk
    let ui: ReviewUI
    var focus: FocusState<ReviewFocus?>.Binding
    let row: ReviewRow
    let compact: Bool

    private var review: ReviewModel { desk.review }
    private var front: ReviewFront { ui.front(row.id, desk: desk) }
    private var detail: ReviewDetail? { front.detail.content }
    private var draft: EntryDraft? { front.editor.draft }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if ui.open == .edit {
                EntryEditorView(
                    editor: front.editor, categories: categories, currency: review.queue?.currency ?? "USD",
                    decisions: desk.decisions
                ) { ui.close() }
                // Another row's editor is another view.
                .id(ObjectIdentifier(front.editor))
            } else {
                meta
                title
                bankSent
                bankWords
                if let words = jointWords {
                    Text(words)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 8)
                        .accessibilityIdentifier("review.joint")
                }
                if review.changedUnder?.id == row.id {
                    changedUnder
                } else {
                    decision
                    if ui.open == .note || ui.open == .leaving { noteField }
                    if ui.open != .split, ui.open != .note, ui.open != .leaving {
                        actions
                        offer
                    }
                    if !ReviewKind.isDifference(row) { ReviewBefore(row: row, before: detail?.before, compact: compact) }
                    if ui.entryShown, let entry = detail?.entry {
                        ReviewEntryText(text: entry, history: detail?.history ?? [])
                    }
                }
            }
        }
        .task(id: "\(row.id)/\(desk.decisions.answered)") { await front.load() }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.card")
    }

    // MARK: The row

    private var meta: some View {
        HStack(spacing: 8) {
            Text("\(Figures.day(row.date, asOf: review.queue?.asOf)) · \(row.account?.name ?? "No account")")
            if owners.count > 1 {
                OwnerPill(owners: owners, members: desk.members)
            }
            if row.elsewhere {
                KindPill(text: "Money between accounts", warn: false)
            }
            if ReviewKind.isCount(row) {
                KindPill(text: "Your count", warn: true)
            } else if row.isReconciling {
                KindPill(text: "Imported ledger", warn: true)
            }
            Spacer(minLength: 8)
            // What it waits as, said where the eye ends the line: its suggestion, or that it
            // has none, or the question it waits on.
            Text(ReviewWords.waitsAs(row, difference: ReviewKind.isDifference(row)))
                .truncationMode(.tail)
                .accessibilityIdentifier("review.waitsAs")
        }
        .font(.system(size: 12))
        .foregroundStyle(Palette.ink3)
        .lineLimit(1)
    }

    /// The bank's own words, never editable, under the title they are the source of, only
    /// where they say more than it.
    @ViewBuilder
    private var bankSent: some View {
        if let words = bankWordsBeyondTitle {
            HStack(alignment: .firstTextBaseline, spacing: 5) {
                Image(systemName: "lock")
                    .font(.system(size: 9.5))
                    .accessibilityHidden(true)
                Text(words)
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(Palette.ink2)
                    .truncationMode(.tail)
                    .layoutPriority(-1)
                Text("as the bank sent it")
                    .font(.system(size: 12))
                    .fixedSize()
            }
            .foregroundStyle(Palette.ink3)
            .lineLimit(1)
            .padding(.top, 4)
            .help("\(words), as the bank sent it. Its own words are never changed.")
            .accessibilityElement(children: .combine)
            .accessibilityLabel("As the bank sent it: \(words)")
            .accessibilityIdentifier("review.bankWords")
        }
    }

    private var title: some View {
        HStack(alignment: .firstTextBaseline, spacing: 16) {
            Text(heading)
                .lineLimit(1)
                .truncationMode(.tail)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("review.payee")
            // In its own currency, as its bank or its ledger has it.
            Text(Figures.exact(row.amount, currency: row.currency(or: currency), signed: true))
                .foregroundStyle(row.amount.amount > 0 ? Palette.favourable : Palette.ink)
                .monospacedDigit()
                .lineLimit(1)
                .fixedSize()
                .accessibilityIdentifier("review.amount")
        }
        .font(.system(size: 26, weight: .semibold))
        .tracking(-0.4)
        .foregroundStyle(Palette.ink)
        .padding(.top, 6)
    }

    /// The merchant, or for a count's difference, the count it is of.
    private var heading: String {
        if ReviewKind.isCount(row), let account = row.account { return "Your count of \(account.name)" }
        // A carried account's difference is titled by who disagrees, its bank named as the
        // engine's words name it ("The imported ledger and <bank> disagree by this much..."),
        // the words in full beneath; words of another shape are the title as they are.
        if row.isReconciling,
            let bank = row.narration.firstMatch(of: #/^The imported ledger and (.+) disagree by /#)?.output.1
        {
            return "Your ledger and \(bank)"
        }
        return row.title
    }

    @ViewBuilder
    private var bankWords: some View {
        if ReviewKind.isCount(row) {
            Text("Your count and the books disagree by \(Figures.exact(Money(abs(row.amount.amount)), currency: row.currency(or: currency))) as of \(Figures.day(row.date, asOf: review.queue?.asOf)).")
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink2)
                .padding(.top, 8)
        } else if row.isReconciling {
            Text(ReviewWords.carriedDifference(row.narration, asOf: review.queue?.asOf))
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink2)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)
        }
    }

    /// The bank's own words for the row, when they are not what its title already says.
    private var bankWordsBeyondTitle: String? {
        guard !ReviewKind.isCount(row), !row.isReconciling else { return nil }
        return ReviewWords.bankSent(row, heading: heading)
    }

    private var currency: String { review.queue?.currency ?? "USD" }

    /// Every owner of the row's account, the viewer first, by name.
    private var owners: [String] {
        guard let id = row.account?.id,
            let account = desk.accounts.content?.groups.flatMap(\.accounts).first(where: { $0.id == id })
        else { return [] }
        let others = draft?.entry.account?.sharedWith ?? []
        let mine = account.owners.filter { !others.contains($0) }
        return mine + others
    }

    /// For a joint row: who may decide it and who is told, or the leave it waits under.
    private var jointWords: String? {
        if let left = row.left {
            let when = Figures.day(Day(left.at), asOf: review.queue?.asOf)
            if left.by == "you" {
                let whom = left.for.formatted(.list(type: .and))
                return "You left this for \(whom) on \(when). Either of you can still decide it."
            }
            // Their note after what they did, as words of theirs, then what either may do.
            let note = left.note.map { ": \u{201C}\($0)\u{201D}" } ?? ""
            return "\(left.by) left this for you on \(when)\(note). Either of you can decide it."
        }
        let others = draft?.entry.account?.sharedWith ?? []
        guard !others.isEmpty, row.may?.leave ?? false else { return nil }
        let who = others.count == 1 ? "Either of you" : "Any of you"
        return "\(who) can decide it. \(others.formatted(.list(type: .and))) will see that you did."
    }

    // MARK: The decision

    @ViewBuilder
    private var decision: some View {
        ReviewDecisionBox(desk: desk, ui: ui, focus: focus, row: row, detail: detail, draft: draft)
            .padding(.top, 16)
            // The search's options open over what follows.
            .zIndex(1)
    }

    private var noteField: some View {
        NoteField(desk: desk, ui: ui, focus: focus, row: row, front: front)
            .padding(.top, 12)
    }

    @ViewBuilder
    private var actions: some View {
        FlowChips(spacing: 6) {
            if !ReviewKind.isDifference(row), !row.elsewhere {
                ActButton(title: "Split", key: "\u{21E7}S") { run(.split) }
            }
            ActButton(title: "Note", key: "N") { run(.note) }
            if !ReviewKind.isDifference(row), !row.elsewhere {
                ActButton(title: "Between my accounts", key: "T") { run(.between) }
            }
            if row.excludable, !ReviewKind.isDifference(row) {
                ActButton(title: "Not a transaction", key: "X") { run(.exclude) }
            }
            ActButton(title: "Skip", key: "S") { run(.skip) }
            if row.may?.leave ?? false, row.left == nil {
                let others = draft?.entry.account?.sharedWith ?? []
                ActButton(title: "Leave for \(others.isEmpty ? "the other owner" : others.formatted(.list(type: .and)))", key: "F") {
                    run(.leave)
                }
            }
        }
        .padding(.top, 12)
    }

    @ViewBuilder
    private var offer: some View {
        if let group = review.offer {
            let size = group.rows.count
            HStack(spacing: 12) {
                Group {
                    // The group's name is never bent to fit a sentence: the row's own title
                    // already says it, as the bank or the books wrote it.
                    if row.elsewhere {
                        Text("\(GroupWords.more(group, count: size)) \(Text("Answer all \(size.formatted()) the same way.").foregroundStyle(Palette.ink2))")
                    } else {
                        Text("\(GroupWords.more(group, count: size)) \(Text("Look them over and accept all \(size.formatted()) at once.").foregroundStyle(Palette.ink2))")
                    }
                }
                .foregroundStyle(Palette.ink)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
                ActButton(title: row.elsewhere ? "Answer \(size.formatted())" : "Accept \(size.formatted())", key: "A", accent: true) {
                    run(.group)
                }
                .accessibilityIdentifier("review.offer.accept")
            }
            .font(.system(size: 12.5))
            .padding(.leading, 14)
            .padding(.trailing, 10)
            .padding(.vertical, 9)
            .background(RoundedRectangle(cornerRadius: 10).fill(Palette.accentBackground))
            .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.accent.opacity(0.35), lineWidth: 1))
            .padding(.top, 12)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("review.offer")
        } else if ReviewKind.isDifference(row) {
            Text("A difference is decided on its own, never with others.")
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink2)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.leading, 14)
                .padding(.trailing, 10)
                .padding(.vertical, 9)
                .background(RoundedRectangle(cornerRadius: 10).fill(Palette.sunk))
                .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.line, lineWidth: 1))
                .padding(.top, 12)
        }
    }

    // MARK: Decided under the person

    @ViewBuilder
    private var changedUnder: some View {
        // Said as one element, its words its label, as a combined one is told without them.
        InPlaceRefusal(text: ReviewWords.changedUnder(by: detail?.history.last?.by), warn: true)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(ReviewWords.changedUnder(by: detail?.history.last?.by))
            .accessibilityIdentifier("review.changed")
            .padding(.top, 14)
        VStack(alignment: .leading, spacing: 0) {
            Text(reviewedBy)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.ink2)
            HStack(alignment: .center, spacing: 14) {
                CategoryName(label: detail?.booked?.label ?? "Reviewed", path: detail?.booked?.name)
                PrimaryKeyButton(title: "Next", key: "\u{21A9}") { run(.accept) }
            }
            .padding(.top, 6)
            WhyLine(text: "Still yours to change from Transactions, as either owner may.")
        }
        .decideBox()
        .padding(.top, 16)
        ReviewBefore(row: row, before: detail?.before, compact: compact)
    }

    private var reviewedBy: String {
        guard let last = detail?.history.last else { return "Reviewed" }
        let by = last.by == "you" ? "you" : last.by
        return "Reviewed by \(by) on \(Figures.day(Day(last.at), asOf: review.queue?.asOf))"
    }

    private var categories: [CategoryRef] {
        (detail?.categories ?? []).map(\.ref)
    }

    private func run(_ command: ReviewCommand) {
        ReviewActions(desk: desk, ui: ui).run(command)
    }
}

/// The decision, in its sunk box: what is suggested and why, or for a row that is not a plain
/// suggestion, what Return does for it; the search under it; and, in place, why the last
/// decision on it saved nothing.
struct ReviewDecisionBox: View {
    let desk: Desk
    let ui: ReviewUI
    var focus: FocusState<ReviewFocus?>.Binding
    let row: ReviewRow
    let detail: ReviewDetail?
    let draft: EntryDraft?

    private var review: ReviewModel { desk.review }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if ui.open == .split, let editor = ui.fronts[row.id]?.editor {
                SplitBox(desk: desk, ui: ui, focus: focus, row: row, editor: editor)
            } else if row.elsewhere {
                elsewhere
            } else if ReviewKind.isDifference(row) {
                difference
            } else {
                suggestion
            }
            if let refusal = review.refusal, review.selectedRow?.id == row.id {
                InPlaceRefusal(text: refusal, warn: false)
                    .padding(.top, 10)
                    .accessibilityElement(children: .contain)
                    .accessibilityIdentifier("review.refusal")
            }
        }
        .decideBox()
    }

    // A plain row: suggested, or asked plainly.

    @ViewBuilder
    private var suggestion: some View {
        Text(row.suggested == nil ? ReviewWords.noSuggestion : "Suggested")
            .font(.system(size: 12, weight: .semibold))
            .foregroundStyle(Palette.ink2)
        HStack(alignment: .center, spacing: 14) {
            if let suggested = row.suggested {
                CategoryName(label: suggested.label, path: suggested.name)
                PrimaryKeyButton(title: "Accept", key: "\u{21A9}") { run(.accept) }
                    .accessibilityIdentifier("review.accept")
            } else {
                CategoryName(label: "Choose a category", path: nil, none: true)
                PrimaryKeyButton(title: "Choose", key: "\u{21A9}") { run(.accept) }
                    .accessibilityIdentifier("review.accept")
            }
        }
        .padding(.top, 6)
        // Said once: where nothing is suggested and the books hold nothing earlier, the head
        // says it all.
        if let why = ReviewWords.reason(row, before: detail?.before) {
            WhyLine(text: why, help: ReviewWords.reasonHelp(row))
        }
        if row.suggested == nil, let ways = detail?.before?.ways, !ways.isEmpty {
            HStack(spacing: 6) {
                Text("Booked before as")
                ForEach(Array(ways.prefix(3).enumerated()), id: \.offset) { index, way in
                    Chip(key: "\(index + 1)", title: way.label) { run(.answer(index + 1)) }
                }
            }
            .font(.system(size: 12))
            .foregroundStyle(Palette.ink3)
            .padding(.top, 10)
        }
        typer(prompt: "Something else? Type a category")
    }

    // A difference: confirmed as it is.

    @ViewBuilder
    private var difference: some View {
        Text("What to do")
            .font(.system(size: 12, weight: .semibold))
            .foregroundStyle(Palette.ink2)
        HStack(alignment: .center, spacing: 14) {
            CategoryName(label: "Confirm the difference", path: row.suggested?.name)
            PrimaryKeyButton(title: "Confirm", key: "\u{21A9}") { run(.accept) }
                .accessibilityIdentifier("review.accept")
        }
        .padding(.top, 6)
        WhyLine(text: row.reason)
        if ReviewKind.isCount(row) {
            typer(prompt: "Or say what it was: type a category")
        }
    }

    // Where did it go?

    @ViewBuilder
    private var elsewhere: some View {
        // As its group asks it, money in asked where it came from; answering the whole group,
        // the question is asked of all of it.
        Text(groupAsked ?? asks.map { ReviewWords.question($0.question) } ?? "Where did it go?")
            .font(.system(size: 12, weight: .semibold))
            .foregroundStyle(Palette.ink2)
        VStack(spacing: 6) {
            ForEach(Array(ReviewAnswers.elsewhere(row, review: review).enumerated()), id: \.offset) { index, answer in
                ElsewhereOption(number: index + 1, answer: answer, best: index == 0 && isAccount(answer), asks: asks) {
                    run(.answer(index + 1))
                }
            }
        }
        .padding(.top, 8)
        if case .search = ui.open {
            typerField
                .padding(.top, 8)
        }
    }

    private var asks: WhereAsk? { review.queue?.group(of: row)?.where }

    /// The question of every row of the group, while its one answer is being chosen.
    private var groupAsked: String? {
        guard ui.open == .search(.group), let asks, let size = review.offer?.rows.count else { return nil }
        return GroupWords.question(asks.question, count: size)
    }

    private func isAccount(_ answer: ReviewAnswers.Elsewhere) -> Bool {
        if case .account = answer { return true }
        return false
    }

    // The search

    @ViewBuilder
    private func typer(prompt: String) -> some View {
        if case .search = ui.open {
            typerField
                .padding(.top, 12)
        } else {
            Button {
                run(.category)
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 11))
                    Text(prompt)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Keycap("C")
                }
                .font(.system(size: 13))
                .foregroundStyle(Palette.ink3)
                .padding(.leading, 10)
                .padding(.trailing, 6)
                .frame(height: 32)
                .background(RoundedRectangle(cornerRadius: 8).fill(Palette.surface))
                .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Palette.control, lineWidth: 1))
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(.top, 12)
            .accessibilityIdentifier("review.typer")
        }
    }

    private var typerField: some View {
        CategorySearch(desk: desk, ui: ui, focus: focus, row: row, detail: detail)
    }

    private func run(_ command: ReviewCommand) {
        ReviewActions(desk: desk, ui: ui).run(command)
    }
}

/// One answer to "Where did it go?", with its number and, for the account it went to before,
/// what Return does.
private struct ElsewhereOption: View {
    let number: Int
    let answer: ReviewAnswers.Elsewhere
    let best: Bool
    let asks: WhereAsk?
    let choose: () -> Void

    var body: some View {
        Button(action: choose) {
            HStack(spacing: 10) {
                Keycap("\(number)")
                    .frame(width: 24, alignment: .leading)
                VStack(alignment: .leading, spacing: 0) {
                    Text(title)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Palette.ink)
                    Text(detail)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if best {
                    PrimaryKeyButton(title: "Move it there", key: "\u{21A9}", action: choose)
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
            .background(RoundedRectangle(cornerRadius: 9).fill(Palette.surface))
            .overlay(
                RoundedRectangle(cornerRadius: 9)
                    .strokeBorder(best ? Palette.accent : Palette.lineStrong, lineWidth: best ? 2 : 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("review.elsewhere.\(number)")
    }

    private var title: String {
        switch answer {
        case .account(let account, _): account.name
        case .another: "Another account of mine"
        case .someoneElse: "Someone else"
        }
    }

    private var detail: String {
        switch answer {
        case .account(_, let like):
            let kind = asks.map(ReviewWords.unseenAccount) ?? "an account of yours hearth does not see"
            guard let like else { return kind.prefix(1).uppercased() + kind.dropFirst() }
            return "Like \(like.formatted()) past \(like == 1 ? "decision" : "decisions") · \(kind)"
        // Only one hearth does not see may answer: one it sees takes its bank's rows alone.
        case .another: return "One you named that hearth does not see"
        case .someoneElse:
            return asks?.question == .came ? "It was income; choose a category" : "It was spending; choose a category"
        }
    }
}

/// A note, typed under the decision: Return saves it and accepts the row as shown.
private struct NoteField: View {
    let desk: Desk
    let ui: ReviewUI
    var focus: FocusState<ReviewFocus?>.Binding
    let row: ReviewRow
    let front: ReviewFront

    var body: some View {
        @Bindable var ui = ui
        HStack(spacing: 8) {
            Text(leaving ? "Note for \(whom)" : "Note")
                .foregroundStyle(Palette.ink3)
            TextField(leaving ? "Optional" : "", text: $ui.note)
                .textFieldStyle(.plain)
                .foregroundStyle(Palette.ink)
                .focused(focus, equals: .note)
                .onSubmit(save)
                .onExitCommand { ui.close() }
                .accessibilityIdentifier("review.note")
            Text(saves)
                .font(.system(size: 11.5))
                .foregroundStyle(Palette.ink3)
                .fixedSize()
        }
        .font(.system(size: 13))
        .padding(.leading, 10)
        .padding(.trailing, 6)
        .frame(height: 32)
        .background(RoundedRectangle(cornerRadius: 8).fill(Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Palette.accent, lineWidth: 1))
        .background(RoundedRectangle(cornerRadius: 8).strokeBorder(Palette.accent.opacity(0.25), lineWidth: 4).padding(-3))
        .onAppear { focus.wrappedValue = .note }
    }

    private var leaving: Bool { ui.open == .leaving }

    private var whom: String {
        let others = front.editor.draft?.entry.account?.sharedWith ?? []
        return others.isEmpty ? "the other owner" : others.formatted(.list(type: .and))
    }

    private var saves: String {
        if leaving { return "Return leaves it for \(whom)" }
        return front.editor.draft?.entry.reviewed == false && row.suggested != nil ? "Return saves and accepts" : "Return saves"
    }

    private func save() {
        if leaving {
            let names = front.editor.draft?.entry.account?.sharedWith ?? []
            let note = ui.note
            ui.close()
            Task { await desk.review.leave(row, note: note, for: names) }
            return
        }
        guard front.editor.draft != nil else { return }
        front.editor.draft?.note = ui.note
        Task {
            await front.editor.save()
            if front.editor.refusal == nil { ui.close() }
        }
    }
}

/// How the row's merchant was booked before, from the books: who decided each, and how often
/// it was booked one way.
struct ReviewBefore: View {
    let row: ReviewRow
    let before: ReviewDetail.Before?
    let compact: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("\(row.title) before")
                    .fontWeight(.semibold)
                    .foregroundStyle(Palette.ink2)
                Spacer(minLength: 8)
                Text(summary)
                    .foregroundStyle(Palette.ink3)
            }
            .font(.system(size: 12))
            .lineLimit(1)
            .padding(.bottom, 4)
            if let before, !before.rows.isEmpty {
                ForEach(Array(before.rows.prefix(compact ? 2 : 4).enumerated()), id: \.offset) { _, earlier in
                    BeforeRow(earlier: earlier)
                }
            } else if before != nil {
                Text("Nothing from this merchant is in your books yet.")
                    .font(.system(size: 12.5))
                    .foregroundStyle(Palette.ink3)
                    .padding(.vertical, 5)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
            }
        }
        .padding(.top, 16)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.before")
    }

    private var summary: String {
        guard let before else { return "" }
        if before.rows.isEmpty { return "New merchant" }
        return before.said ?? ""
    }
}

private struct BeforeRow: View {
    let earlier: ReviewDetail.Before.Row

    var body: some View {
        HStack(spacing: 10) {
            Text(Figures.day(earlier.date))
                .frame(width: 62, alignment: .leading)
            Text(ReviewWords.booked(earlier))
                .frame(maxWidth: .infinity, alignment: .leading)
            Text(by)
                .foregroundStyle(Palette.ink3)
                .frame(width: 96, alignment: .leading)
            Text(Figures.exactAmount(earlier.amount, in: earlier.currency))
                .foregroundStyle(Palette.ink)
                .monospacedDigit()
                .frame(width: 92, alignment: .trailing)
        }
        .font(.system(size: 12.5))
        .foregroundStyle(Palette.ink2)
        .lineLimit(1)
        .padding(.vertical, 5)
        .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
    }

    /// Who decided it, as the engine says it: "by you", "by Blake", or how it came to be:
    /// "your ledger", "by hand", "the bank", "waiting".
    private var by: String {
        guard let by = earlier.by else { return "" }
        if ["your ledger", "by hand", "the bank", "waiting"].contains(by) { return by }
        return "by \(by)"
    }
}

/// The entry as the books file holds it, for reading (B).
private struct ReviewEntryText: View {
    let text: String
    /// Who changed it, and what each change set, beneath it.
    let history: [EditableEntry.Change]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("As your books hold it now")
                Spacer()
                Text("Accepting makes it \(Text("*").fontWeight(.bold))")
            }
            .font(.system(size: 12))
            .foregroundStyle(Palette.ink2)
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(Palette.sunk)
            Text(text.trimmingCharacters(in: .newlines))
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(Palette.ink)
                .lineSpacing(3)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
            if !history.isEmpty {
                Divider().overlay(Palette.line)
                HistoryList(history: history)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                    .accessibilityIdentifier("review.entry.history")
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.line, lineWidth: 1))
        .padding(.top, 12)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.entry")
    }
}

// MARK: Pieces

/// A category's name, large, over its ledger path.
struct CategoryName: View {
    let label: String
    let path: String?
    var none = false

    var body: some View {
        // Its own name alone: where the ledger keeps it is never shown, only offered in its
        // help and, to copy, in its menu.
        Text(label)
            .font(.system(size: 19, weight: .semibold))
            .tracking(-0.2)
            .foregroundStyle(none ? Palette.ink3 : Palette.ink)
            .lineLimit(1)
            .help(path.map { "\(label), kept in your ledger as \($0)" } ?? label)
            .contextMenu {
                if let path {
                    Button("Copy Its Ledger Name") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(path, forType: .string)
                    }
                }
            }
            .accessibilityIdentifier("review.suggested")
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Why it is suggested, said under the suggestion, the engine's own word for it in its help.
struct WhyLine: View {
    let text: String
    var help: String? = nil

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: "text.alignleft")
                .font(.system(size: 11))
                .foregroundStyle(Palette.ink3)
                .accessibilityHidden(true)
            Text(text)
                .fixedSize(horizontal: false, vertical: true)
                .help(help ?? "")
                .accessibilityIdentifier("review.reason")
        }
        .font(.system(size: 12.5))
        .foregroundStyle(Palette.ink2)
        .padding(.top, 8)
    }
}

/// Why the last decision saved nothing, or that it was decided under the person.
struct InPlaceRefusal: View {
    let text: String
    let warn: Bool

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "exclamationmark.triangle")
                .font(.system(size: 11))
                .accessibilityHidden(true)
            Text(text)
                .fixedSize(horizontal: false, vertical: true)
        }
        .font(.system(size: 12.5))
        .foregroundStyle(warn ? Palette.warning : Palette.unfavourable)
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(warn ? Palette.warningBackground : Palette.errorBackground))
    }
}

/// The one thing Return does, with its key.
struct PrimaryKeyButton: View {
    let title: String
    let key: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                Text(title)
                Keycap(key, onAccent: true)
            }
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(Palette.onAccent)
            .padding(.leading, 14)
            .padding(.trailing, 10)
            .frame(height: 32)
            .background(RoundedRectangle(cornerRadius: 7).fill(Palette.accent))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .fixedSize()
    }
}

/// Another thing that may be done to the row, with its key.
struct ActButton: View {
    let title: String
    let key: String
    var accent = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                Text(title)
                Keycap(key)
            }
            .font(.system(size: 12.5, weight: accent ? .semibold : .medium))
            .foregroundStyle(accent ? Palette.accent : Palette.ink)
            .padding(.leading, 10)
            .padding(.trailing, 6)
            .frame(height: 28)
            .background(RoundedRectangle(cornerRadius: 7).fill(Palette.surface))
            .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(accent ? Palette.accent : Palette.control, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .fixedSize()
    }
}

/// One of the row's own answers, by its number.
private struct Chip: View {
    let key: String
    let title: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Keycap(key)
                Text(title)
                    .foregroundStyle(Palette.ink)
            }
            .font(.system(size: 12.5))
            .padding(.leading, 4)
            .padding(.trailing, 10)
            .frame(height: 26)
            .background(Pill().fill(Palette.surface))
            .overlay(Pill().strokeBorder(Palette.lineStrong, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .fixedSize()
    }
}

/// A word about what kind of row it is, beside its day.
private struct KindPill: View {
    let text: String
    let warn: Bool

    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .semibold))
            .foregroundStyle(warn ? Palette.warning : Palette.ink2)
            .padding(.horizontal, 8)
            .padding(.vertical, 1)
            .background(Pill().fill(warn ? Palette.warningBackground : Palette.sunk))
            .fixedSize()
    }
}

extension View {
    /// The decision's sunk box.
    func decideBox() -> some View {
        padding(.horizontal, 16)
            .padding(.vertical, 14)
            .frame(maxWidth: .infinity, alignment: .leading)
            // Its edge drawn under what it holds, so the search's options, which open past the
            // box's foot, are never crossed by it.
            .background {
                ZStack {
                    RoundedRectangle(cornerRadius: 12).fill(Palette.sunk)
                    RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.line, lineWidth: 1)
                }
            }
    }
}
