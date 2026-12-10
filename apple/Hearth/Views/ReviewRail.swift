import HearthKit
import SwiftUI

/// Up next: the queue beside the row, as an ordering. Each group of more than one row under
/// its name and count, rows of a kind of their own under "One of a kind", the rows skipped for
/// later at the end; what narrows it above, and what waits at its foot.
struct ReviewRail: View {
    let review: ReviewModel
    let ui: ReviewUI
    var focus: FocusState<ReviewFocus?>.Binding

    var body: some View {
        VStack(spacing: 0) {
            head
            Rectangle().fill(Palette.line).frame(height: 1)
            list
            foot
        }
        .background(Palette.surface)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.rail")
    }

    private var head: some View {
        @Bindable var ui = ui
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 11))
                    .foregroundStyle(Palette.ink3)
                TextField("Find a merchant", text: $ui.find)
                    .textFieldStyle(.plain)
                    .focused(focus, equals: .find)
                    .onExitCommand { focus.wrappedValue = .flow }
                    .accessibilityIdentifier("review.find")
                    .plainTyping()
                if ui.find.isEmpty {
                    Keycap("\u{2318}F")
                } else {
                    Button {
                        ui.find = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(Palette.ink3)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Clear the words")
                }
            }
            .font(.system(size: 13))
            .padding(.horizontal, 8)
            .frame(height: 28)
            .background(RoundedRectangle(cornerRadius: 7).fill(Palette.surface))
            .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Palette.control, lineWidth: 1))
            if review.query.merchantOf != nil, let row = review.selectedRow {
                HStack(spacing: 6) {
                    Text("Only \(row.title)")
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    Keycap("M")
                }
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.accent)
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(RoundedRectangle(cornerRadius: 6).fill(Palette.accentBackground))
                .onTapGesture { Task { await review.scopeToMerchant() } }
            }
            HStack(spacing: 4) {
                ReviewOrderMenu(review: review)
                QueueAccountMenu(review: review)
            }
        }
        .padding(.horizontal, 14)
        .padding(.top, 14)
        .padding(.bottom, 10)
    }

    private var list: some View {
        ScrollViewReader { proxy in
            List(selection: selection) {
                ForEach(sections, id: \.id) { section in
                    if let title = section.title {
                        RailHeading(title: title, count: section.count)
                            .listRowInsets(EdgeInsets(top: 0, leading: 6, bottom: 0, trailing: 6))
                            .listRowSeparator(.hidden)
                            .selectionDisabled()
                    }
                    ForEach(section.rows) { row in
                        RailRow(row: row, skipped: section.later, books: review.queue?.currency ?? "USD", asOf: review.queue?.asOf)
                            .tag(ReviewItem.row(row.id))
                            .id(ReviewItem.row(row.id))
                            .listRowInsets(EdgeInsets(top: 0, leading: 6, bottom: 0, trailing: 6))
                            .listRowSeparator(.hidden)
                            .listRowBackground(
                                RoundedRectangle(cornerRadius: 7)
                                    .fill(review.selection == .row(row.id) ? Palette.accentBackground : Color.clear)
                                    .padding(.horizontal, 6))
                    }
                }
                // Under the queue, quietly: what Review cannot hold, which nothing here decides.
                let unheld = review.queue?.unheld ?? []
                if !unheld.isEmpty {
                    NotHeldHeading(count: unheld.count)
                        .listRowInsets(EdgeInsets(top: 0, leading: 6, bottom: 0, trailing: 6))
                        .listRowSeparator(.hidden)
                        .selectionDisabled()
                    ForEach(Array(unheld.enumerated()), id: \.offset) { _, row in
                        NotHeldRow(row: row, books: review.queue?.currency ?? "USD", asOf: review.queue?.asOf)
                            .listRowInsets(EdgeInsets(top: 0, leading: 6, bottom: 0, trailing: 6))
                            .listRowSeparator(.hidden)
                            .selectionDisabled()
                    }
                }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .environment(\.defaultMinListRowHeight, 1)
            .quietSelection()
            .focused(focus, equals: .rail)
            // The screen's list, as the sidebar's keys reach it (`ListKey`): Review reads its
            // own keys (`ReviewCommands`), so it takes none of them here.
            .background(ListKey(keys: [], active: review.selection != nil, first: chooseFirst) { _, _ in })
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("review.list")
            .task(id: "\(String(describing: review.selection))/\(review.revision)") {
                // Once the list has taken in what changed, the queue answered again among it, and
                // never while it is still doing so: a row far down a long queue is only there then.
                guard let item = review.selection else { return }
                try? await Task.sleep(for: .milliseconds(60))
                guard !Task.isCancelled else { return }
                withAnimation(.easeOut(duration: 0.15)) { proxy.scrollTo(item, anchor: .center) }
            }
        }
    }

    private var selection: Binding<ReviewItem?> {
        Binding(get: { review.selection }, set: { if let item = $0 { review.selection = item } })
    }

    private func chooseFirst() {
        if let first = review.items.first { review.selection = first }
    }

    private var foot: some View {
        VStack(alignment: .trailing, spacing: 2) {
            HStack {
                Text("\((review.queue?.remaining.rows ?? 0).formatted()) waiting")
                    .accessibilityIdentifier("review.waiting")
                Spacer(minLength: 8)
                Text("\(Figures.exact(review.queue?.remaining.moved ?? Money(0), currency: review.queue?.currency ?? "USD").replacingOccurrences(of: "\u{2212}", with: "")) moved")
            }
            // What the sum leaves out, said under it rather than left out silently, and whole:
            // on more lines where the queue is narrow, never cut, as a footnote's caveat.
            if let words = review.queue?.remaining.notCounting {
                Text(words)
                    .multilineTextAlignment(.trailing)
                    .lineLimit(nil)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("review.notCounting")
            }
        }
        .font(.system(size: 12))
        .foregroundStyle(Palette.ink3)
        .monospacedDigit()
        .lineLimit(1)
        .padding(.horizontal, 14)
        .padding(.vertical, 9)
        .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
    }

    /// The queue's rows under their headings: a group of more than one under its title, rows of
    /// a kind of their own under "One of a kind", the rows skipped for later at the end.
    private var sections: [RailSection] {
        guard let queue = review.queue else { return [] }
        var found: [RailSection] = []
        for row in review.ahead {
            let group = queue.group(of: row)
            let size = group?.size ?? 1
            let lone = size <= 1
            let kind = lone ? "\u{0}one" : (group?.name ?? row.group)
            if let last = found.last, last.kind == kind {
                found[found.count - 1].rows.append(row)
                continue
            }
            // A section is known by where it begins, as one group's or one kind's rows may come
            // in more than one run: two by one name would draw the first's rows in the second's
            // place.
            let title: String? = lone ? (found.isEmpty ? nil : "One of a kind") : (group?.title ?? row.groupTitle)
            found.append(
                RailSection(id: "\(kind)/\(row.id)", kind: kind, title: title, count: lone ? nil : size, rows: [row]))
        }
        let later = review.later
        if !later.isEmpty {
            found.append(
                RailSection(
                    id: "\u{0}later", kind: "\u{0}later", title: "Skipped for later", count: later.count, rows: later,
                    later: true))
        }
        return found
    }
}

private struct RailSection {
    /// Its kind and the row it begins with: unique, however the queue's order runs.
    let id: String
    /// The group its rows are of, or rows of a kind of their own, or those skipped for later.
    let kind: String
    let title: String?
    let count: Int?
    var rows: [ReviewRow]
    var later = false
}

private struct RailHeading: View {
    let title: String
    let count: Int?

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(title)
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
            Spacer(minLength: 4)
            if let count {
                Text(count.formatted())
                    .fontWeight(.medium)
                    .monospacedDigit()
            }
        }
        .font(.system(size: 11, weight: .semibold))
        .foregroundStyle(Palette.ink3)
        .padding(.horizontal, 8)
        .padding(.top, 8)
        .padding(.bottom, 3)
        // Every line of the queue is of a known height, so a row far down a long queue is
        // scrolled to exactly, never to where the list guessed it was.
        .frame(height: RailRow.heading, alignment: .bottom)
        .accessibilityAddTraits(.isHeader)
    }
}

/// One row of the queue: its merchant and amount, its day and what it is suggested as.
private struct RailRow: View {
    static let height: CGFloat = 46
    static let heading: CGFloat = 26

    let row: ReviewRow
    let skipped: Bool
    /// The currency the queue is in, which a row in another says beside its amount.
    var books = "USD"
    let asOf: Day?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(row.title)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(skipped ? Palette.ink3 : Palette.ink)
                    .lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(Figures.exactAmount(row.amount, in: row.currency(apartFrom: books), books: books))
                    .font(.system(size: 13))
                    .monospacedDigit()
                    .foregroundStyle(skipped ? Palette.ink3 : row.amount.amount > 0 ? Palette.favourable : Palette.ink)
                    .fixedSize()
            }
            Text("\(Figures.day(row.date, asOf: asOf)) · \(caption)")
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .lineLimit(1)
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 5)
        .frame(height: Self.height)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("review.row.\(row.id)")
    }

    private var caption: String {
        if row.elsewhere { return "Where did it go?" }
        if ReviewKind.isDifference(row) { return "To confirm or place" }
        return row.suggested?.label ?? ReviewWords.noSuggestion
    }
}

/// What the queue puts first (O): the choice is remembered.
struct ReviewOrderMenu: View {
    let review: ReviewModel

    var body: some View {
        Menu {
            Picker("Order", selection: Binding(get: { review.query.order }, set: choose)) {
                ForEach(ReviewOrder.offered, id: \.self) { order in
                    Text(order.title).tag(order)
                }
            }
            .pickerStyle(.inline)
        } label: {
            HStack(spacing: 4) {
                Text(review.query.order.title)
                Image(systemName: "chevron.down").font(.system(size: 8, weight: .semibold))
            }
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .font(.system(size: 12))
        .foregroundStyle(Palette.accent)
        .tint(Palette.accent)
        .accessibilityIdentifier("review.order")
    }

    private func choose(_ order: ReviewOrder) {
        var query = review.query
        query.order = order
        Task { await review.apply(query) }
    }
}

/// Which account's rows alone the queue shows.
struct QueueAccountMenu: View {
    let review: ReviewModel

    var body: some View {
        Menu {
            Button("All accounts") { choose(nil) }
            Divider()
            ForEach(review.queue?.accounts ?? []) { choice in
                Button("\(choice.label) (\(choice.rows.formatted()))") { choose(choice) }
            }
        } label: {
            HStack(spacing: 4) {
                Text(review.query.account?.label ?? "All accounts")
                Image(systemName: "chevron.down").font(.system(size: 8, weight: .semibold))
            }
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .font(.system(size: 12))
        .foregroundStyle(Palette.accent)
        .tint(Palette.accent)
        .accessibilityIdentifier("review.account")
    }

    private func choose(_ choice: ReviewQueue.Choice?) {
        var query = review.query
        query.account = choice
        Task { await review.apply(query) }
    }
}

/// Which category's rows alone the queue shows.
struct QueueCategoryMenu: View {
    let review: ReviewModel

    var body: some View {
        Menu {
            Button("All categories") { choose(nil) }
            Divider()
            ForEach(review.queue?.categories ?? []) { choice in
                Button("\(choice.label) (\(choice.rows.formatted()))") { choose(choice) }
            }
        } label: {
            HStack(spacing: 4) {
                Text(review.query.category?.label ?? "All categories")
                Image(systemName: "chevron.down").font(.system(size: 8, weight: .semibold))
            }
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .font(.system(size: 12))
        .foregroundStyle(Palette.accent)
        .tint(Palette.accent)
        .accessibilityIdentifier("review.category")
    }

    private func choose(_ choice: ReviewQueue.Choice?) {
        var query = review.query
        query.category = choice
        Task { await review.apply(query) }
    }
}

// MARK: The list

/// The queue widened into a list (L), for scanning hundreds at once: each group under its
/// heading with its accept, its first rows and the rest a click away. The selection and the
/// keys are the same as with the row in front.
struct ReviewList: View {
    let desk: Desk
    let ui: ReviewUI
    var focus: FocusState<ReviewFocus?>.Binding
    let queue: ReviewQueue
    @State private var opened: Set<String> = []

    private var review: ReviewModel { desk.review }

    var body: some View {
        @Bindable var ui = ui
        VStack(spacing: 0) {
            // The screen's name is the toolbar's.
            HStack(spacing: 14) {
                Spacer(minLength: 0)
                ReviewProgress(review: review, queue: queue)
            }
            .padding(.horizontal, 28)
            .padding(.top, 14)
            .padding(.bottom, 6)
            HStack(spacing: 8) {
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 11))
                        .foregroundStyle(Palette.ink3)
                    TextField("Find a merchant", text: $ui.find)
                        .textFieldStyle(.plain)
                        .focused(focus, equals: .find)
                        .plainTyping()
                    if ui.find.isEmpty { Keycap("\u{2318}F") }
                }
                .font(.system(size: 13))
                .padding(.horizontal, 8)
                .frame(width: 220, height: 28)
                .background(RoundedRectangle(cornerRadius: 7).fill(Palette.surface))
                .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Palette.control, lineWidth: 1))
                ReviewOrderMenu(review: review)
                QueueAccountMenu(review: review)
                QueueCategoryMenu(review: review)
                Spacer(minLength: 0)
                // What they move, where it fits whole; a figure is never cut, so else the count.
                ViewThatFits(in: .horizontal) {
                    Text(
                        "\(queue.remaining.rows.formatted()) waiting · \(Figures.exact(queue.remaining.moved, currency: queue.currency)) moved"
                            + (queue.remaining.notCounting.map { ", \($0)" } ?? ""))
                    // What the sum leaves out never gives way: it stays, under the count.
                    VStack(alignment: .trailing, spacing: 1) {
                        Text("\(queue.remaining.rows.formatted()) waiting")
                        if let words = queue.remaining.notCounting {
                            Text(words).accessibilityIdentifier("review.notCounting")
                        }
                    }
                }
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .monospacedDigit()
                .lineLimit(1)
            }
            .padding(.horizontal, 28)
            .padding(.bottom, 10)
            Rectangle().fill(Palette.line).frame(height: 1)
            ScrollViewReader { proxy in
                List(selection: selection) {
                    ForEach(groupsInOrder, id: \.name) { group in
                        ListGroupHeading(review: review, group: group, queue: queue, current: current?.name == group.name) {
                            // As A does: a group "Where did it go?" asks is answered once, on
                            // its row, before the sheet of its rows.
                            ReviewActions(desk: desk, ui: ui).run(.group, isARepeat: false)
                        }
                        .listRowInsets(EdgeInsets(top: 0, leading: 4, bottom: 0, trailing: 4))
                        .listRowSeparator(.hidden)
                        .selectionDisabled()
                        let rows = review.rows(of: group).filter { !review.skipped.contains($0.id) }
                        let shown = opened.contains(group.name) || rows.count <= 5 ? rows : Array(rows.prefix(4))
                        ForEach(shown) { row in
                            ListRow(row: row, asOf: queue.asOf, books: queue.currency)
                                .tag(ReviewItem.row(row.id))
                                .id(ReviewItem.row(row.id))
                                .listRowInsets(EdgeInsets(top: 0, leading: 4, bottom: 0, trailing: 4))
                                .listRowSeparator(.hidden)
                                .listRowBackground(
                                    RoundedRectangle(cornerRadius: 7)
                                        .fill(review.selection == .row(row.id) ? Palette.accentBackground : Color.clear)
                                        .padding(.horizontal, 4))
                        }
                        if shown.count < rows.count {
                            Button("Show \((rows.count - shown.count).formatted()) more in \(group.title) \u{2192}") {
                                opened.insert(group.name)
                            }
                            .buttonStyle(QuietButtonStyle())
                            .font(.system(size: 12, weight: .medium))
                            .padding(.leading, 70)
                            .padding(.bottom, 4)
                            .listRowSeparator(.hidden)
                            .selectionDisabled()
                        }
                    }
                    // Under the queue, quietly: what Review cannot hold.
                    if !queue.unheld.isEmpty {
                        NotHeldList(rows: queue.unheld, books: queue.currency, asOf: queue.asOf)
                            .frame(maxWidth: 640, alignment: .leading)
                            .listRowInsets(EdgeInsets(top: 0, leading: 4, bottom: 0, trailing: 4))
                            .listRowSeparator(.hidden)
                            .selectionDisabled()
                    }
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
                .environment(\.defaultMinListRowHeight, 1)
                .quietSelection()
                .focused(focus, equals: .rail)
                .background(ListKey(keys: [], active: review.selection != nil) { _, _ in })
                .onAppear {
                    if let item = review.selection { proxy.scrollTo(item, anchor: .center) }
                    focus.wrappedValue = .rail
                }
            }
            .padding(.horizontal, 12)
            ReviewLegend(review: review, ui: ui)
                .frame(height: ReviewLayout.legendHeight)
        }
        .overlay { if ui.open == .sheet, let group = review.offer, let act = ui.act(for: group) { sheet(group, act) } }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.listing")
    }

    private func sheet(_ group: ReviewGroup, _ act: GroupAct) -> some View {
        ZStack(alignment: .top) {
            Color.black.opacity(0.18).onTapGesture { ui.close() }
            GroupSheet(review: review, ui: ui, group: group, act: act).frame(width: 560)
        }
    }

    private var current: ReviewGroup? { review.selectedGroup }

    private var selection: Binding<ReviewItem?> {
        Binding(get: { review.selection }, set: { if let item = $0 { review.selection = item } })
    }

    /// The groups, in the order their first rows come in the queue.
    private var groupsInOrder: [ReviewGroup] {
        var seen: Set<String> = []
        var found: [ReviewGroup] = []
        for row in review.ahead {
            guard let group = queue.group(of: row), !seen.contains(group.name) else { continue }
            seen.insert(group.name)
            found.append(group)
        }
        return found
    }
}

private struct ListGroupHeading: View {
    let review: ReviewModel
    let group: ReviewGroup
    let queue: ReviewQueue
    let current: Bool
    let accept: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            Text(group.title)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(Palette.ink)
            Text(caption)
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .monospacedDigit()
            Spacer(minLength: 8)
            if case .accept(let suggested) = GroupAct.of(group, answer: nil), group.size > 1 {
                if current {
                    ActButton(title: "Accept \(group.rows.count.formatted()) as \(suggested.label)", key: "A", action: accept)
                } else {
                    Button("Accept \(group.rows.count.formatted()) as \(suggested.label)") {
                        if let first = group.rows.first { review.selection = .row(first) }
                        accept()
                    }
                    .buttonStyle(ListAcceptStyle())
                }
            } else if group.where != nil, group.size > 1 {
                Button("Answer \(group.rows.count.formatted())") {
                    if let first = group.rows.first { review.selection = .row(first) }
                    accept()
                }
                .buttonStyle(ListAcceptStyle())
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, 10)
        .padding(.bottom, 6)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
    }

    private var caption: String {
        var said = "\(group.size.formatted()) · \(Figures.exact(group.moved, currency: queue.currency))"
        if let words = group.notCounting { said += ", \(words)" }
        if group.oneDecision, group.size > 1, let suggested = group.suggested.first {
            said += " · Each suggests \(suggested.label)"
        } else if group.where != nil {
            said += " · Where did it go?"
        } else if group.name == ReviewKind.counted || group.rows.compactMap({ queue.row($0) }).contains(where: \.isReconciling) {
            said += " · Decided one at a time"
        } else if !group.oneDecision, group.size > 1 {
            said += " · Each needs its own look"
        }
        return said
    }
}

private struct ListAcceptStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12.5, weight: .medium))
            .foregroundStyle(Palette.ink)
            .padding(.horizontal, 10)
            .frame(height: 28)
            .background(RoundedRectangle(cornerRadius: 7).fill(Palette.surface))
            .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Palette.control, lineWidth: 1))
            .opacity(configuration.isPressed ? 0.7 : 1)
    }
}

private struct ListRow: View {
    let row: ReviewRow
    let asOf: Day
    /// The currency the queue is in, which a row in another says beside its amount.
    var books = "USD"

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(Figures.day(row.date, asOf: asOf))
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .frame(width: 58, alignment: .leading)
            VStack(alignment: .leading, spacing: 0) {
                Text(row.title)
                    .foregroundStyle(Palette.ink)
                Text(row.elsewhere ? "Where did it go?" : row.reason)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Text(row.account?.name ?? "")
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .frame(width: 150, alignment: .leading)
            Text(suggested)
                .foregroundStyle(row.suggested == nil && !row.elsewhere ? Palette.ink3 : Palette.ink2)
                .frame(width: 140, alignment: .leading)
            Text(Figures.exactAmount(row.amount, in: row.currency(apartFrom: books), books: books))
                .monospacedDigit()
                .foregroundStyle(row.amount.amount > 0 ? Palette.favourable : Palette.ink)
                .frame(width: 92, alignment: .trailing)
        }
        .font(.system(size: 13))
        .lineLimit(1)
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("review.row.\(row.id)")
    }

    private var suggested: String {
        if row.elsewhere { return "Where did it go?" }
        if ReviewKind.isDifference(row) { return "To confirm" }
        return row.suggested?.label ?? ReviewWords.noSuggestion
    }
}
