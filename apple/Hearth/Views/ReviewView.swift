import HearthKit
import SwiftUI

/// Review: what waits for the viewer, groups first, largest first, a group that is one
/// decision offered as one accept, the rest row by row; and beside it, the item they are on.
struct ReviewView: View {
    let desk: Desk
    @State private var section: Section = .queue
    @State private var text = ""
    @State private var choosing = false
    @State private var openedStart = false
    @FocusState private var queueFocused: Bool
    @Environment(Navigator.self) private var navigator

    enum Section: Hashable {
        case queue
        case elsewhere
    }

    private var review: ReviewModel { desk.review }

    var body: some View {
        content
            .task(id: text) {
                // Asked once typing pauses, not at every key.
                guard text != review.query.text else { return }
                try? await Task.sleep(for: .milliseconds(250))
                guard !Task.isCancelled else { return }
                var query = review.query
                query.text = text
                await review.apply(query)
            }
            .task { await review.watch() }
            .focusedSceneValue(\.reviewCommands, commands)
    }

    @ViewBuilder
    private var content: some View {
        switch review.state {
        case .starting, .loading:
            Waiting(text: "Working out the books", identifier: "review.loading")
        case .signedOut:
            Color.clear
        case .failed(let summary):
            Unavailable(title: "The books could not be worked out", detail: summary)
        case .missing:
            Unavailable(title: "Nothing to show", detail: "There is nothing for you to review here.")
        case .stopped:
            Unavailable(title: "Hearth's engine stopped", detail: "Quit Hearth and open it again.")
        case .ready:
            if let queue = review.queue {
                GeometryReader { proxy in
                HStack(spacing: 0) {
                    VStack(spacing: 0) {
                        ReviewHead(review: review, queue: queue, section: $section, text: $text)
                            .padding(.horizontal, 28)
                            .padding(.top, 20)
                            .padding(.bottom, 12)
                        Divider().overlay(Palette.line)
                        switch section {
                        case .queue:
                            QueueList(review: review, focused: $queueFocused)
                        case .elsewhere:
                            WhereList(desk: desk)
                        }
                        NoticeBar(decisions: desk.decisions)
                    }
                    .frame(maxWidth: .infinity)
                    if section == .queue {
                        Divider().overlay(Palette.line)
                        // The queue and the item it is on share the width, the queue the larger.
                        ItemPane(desk: desk, choosing: $choosing)
                            .frame(width: min(max(proxy.size.width * 0.44, 300), 440))
                    }
                }
                }
                .onAppear {
                    // The queue has the keyboard once it is in, unless the person is arrowing
                    // through the sidebar, which keeps it (`Navigator.keepsSidebar`).
                    if !navigator.keepsSidebar { queueFocused = true }
                    openStart(queue)
                }
                .onChange(of: choosing) { _, open in
                    // Once a category is chosen the queue has the keyboard again, so Return saves it.
                    if !open, section == .queue { queueFocused = true }
                }
                .onChange(of: queue.elsewhere.rows) { _, rows in
                    if rows == 0 { section = .queue }
                }
            }
        }
    }

    /// What a debug build was asked to open Review on: "Where did it go?", or a row by its
    /// payee, with its category chooser open or not (`StartScreen`).
    private func openStart(_ queue: ReviewQueue) {
        guard !openedStart else { return }
        openedStart = true
        if StartScreen.reviewOneByOne { review.showOneByOne(true) }
        if StartScreen.elsewhere, queue.elsewhere.rows == 0 {
            // Said where whoever launched the build is looking: there is nothing to answer, so
            // the queue is shown; the sample of a first import (`-firstReview YES`) has some.
            FileHandle.standardError.write(Data("-startScreen review:where: nothing waits to be told where it went\n".utf8))
        }
        if StartScreen.elsewhere, queue.elsewhere.rows > 0 {
            section = .elsewhere
        }
        guard let (payee, choose) = StartScreen.reviewRow,
            let row = queue.rows.first(where: { $0.title == payee })
        else { return }
        if !review.oneByOne, let group = queue.groups.first(where: { $0.rows.contains(row.id) }),
            !review.isOpen(group)
        {
            review.toggle(group)
        }
        review.selection = .row(row.id)
        if choose {
            // Once the row's own detail, which holds the chooser, is in.
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { choosing = true }
        }
    }

    /// The Review menu's commands, while the queue has the keyboard: never while a field
    /// does, the chooser's among them, so a letter typed there is only ever a letter.
    private var commands: ReviewCommands? {
        guard queueFocused, !choosing, section == .queue, review.state == .ready, !desk.decisions.isDeciding else {
            return nil
        }
        return ReviewCommands(
            next: { review.move(1) },
            previous: { review.move(-1) },
            accept: { Task { await review.acceptSelected() } },
            changeCategory: review.canChooseForSelected ? { choosing = true } : nil,
            exclude: review.canExcludeSelected ? { if let row = review.selectedRow { Task { await review.exclude(row) } } } : nil,
            skip: { review.skip() })
    }
}

/// The hero count, what it moves, how far along the viewer is, and what narrows the queue.
private struct ReviewHead: View {
    let review: ReviewModel
    let queue: ReviewQueue
    @Binding var section: ReviewView.Section
    /// The words the queue is narrowed to, typed above it rather than in the window's toolbar,
    /// so the toolbar is the same on every screen.
    @Binding var text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text("Review")
                    .font(.system(size: 22, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                Spacer()
                if queue.elsewhere.rows > 0 || section == .elsewhere {
                    Picker("Show", selection: $section) {
                        Text("To review").tag(ReviewView.Section.queue)
                        Text("Where did it go?").tag(ReviewView.Section.elsewhere)
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .fixedSize()
                    .accessibilityIdentifier("review.section")
                }
            }
            if section == .queue {
                if queue.remaining.rows > 0 {
                    figures
                    tools
                } else {
                    caughtUp
                }
            }
        }
    }

    private var figures: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .bottom, spacing: 24) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Waiting for you")
                        .font(.callout)
                        .foregroundStyle(Palette.ink3)
                    Text(queue.remaining.rows.formatted())
                        .font(.system(size: 34, weight: .semibold))
                        .tracking(-0.5)
                        .monospacedDigit()
                        .foregroundStyle(Palette.ink)
                        .accessibilityIdentifier("review.remaining")
                }
                Spacer(minLength: 0)
                Progress(reviewed: queue.reviewed, total: queue.total, queue: queue)
                    .frame(width: 170)
                    .padding(.bottom, 8)
            }
            Text(summary)
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink2)
                .monospacedDigit()
                .fixedSize(horizontal: false, vertical: true)
            if queue.elsewhere.rows > 0 {
                Button {
                    section = .elsewhere
                } label: {
                    Text(elsewhere)
                }
                .buttonStyle(QuietButtonStyle())
                .font(.system(size: 12))
                .padding(.top, 2)
                .accessibilityIdentifier("review.elsewhere")
            }
        }
    }

    private var summary: String {
        var text = "\(Figures.cents(queue.remaining.moved, currency: queue.currency)) moved, across "
        text += queue.groupsWaiting == 1 ? "1 group." : "\(queue.groupsWaiting.formatted()) groups."
        if let oldest = queue.oldest {
            // A day is never broken over two lines.
            let day = Figures.day(oldest, asOf: queue.asOf).replacingOccurrences(of: " ", with: "\u{00A0}")
            text += " Oldest from \(day)."
        }
        return text
    }

    private var elsewhere: String {
        let rows = queue.elsewhere.rows
        return "\(rows.formatted()) more \(rows == 1 ? "needs" : "need") to know where the money went"
    }

    private var tools: some View {
        VStack(alignment: .leading, spacing: 6) {
            // One row where it fits, two where the window is narrower, and the words on a row
            // of their own where it is narrower still, so the queue never asks for more room
            // than the window has.
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) {
                    viewPicker
                    narrowing
                    search
                    Spacer(minLength: 0)
                }
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 8) {
                        viewPicker
                        OrderMenu(review: review)
                        Spacer(minLength: 0)
                    }
                    HStack(spacing: 8) {
                        filters
                        search
                        Spacer(minLength: 0)
                    }
                }
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 8) {
                        viewPicker
                        OrderMenu(review: review)
                        Spacer(minLength: 0)
                    }
                    HStack(spacing: 8) {
                        filters
                        Spacer(minLength: 0)
                    }
                    search
                }
            }
            if queue.filtered {
                HStack(spacing: 6) {
                    Text(filtered)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink2)
                        .monospacedDigit()
                    Button("Show everything") {
                        var query = ReviewQuery()
                        query.order = review.query.order
                        Task { await review.apply(query) }
                    }
                    .buttonStyle(QuietButtonStyle())
                    .font(.system(size: 12))
                }
            }
            if queue.changed > 0 || queue.revised > 0 || queue.kept > 0 {
                Text(cameBack)
                    .font(.system(size: 11))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var viewPicker: some View {
        Picker("View", selection: Binding(get: { review.oneByOne }, set: { review.showOneByOne($0) })) {
            Text("By group").tag(false)
            Text("One by one").tag(true)
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .fixedSize()
        .accessibilityIdentifier("review.view")
    }

    @ViewBuilder
    private var narrowing: some View {
        OrderMenu(review: review)
        filters
    }

    @ViewBuilder
    private var filters: some View {
        ChoiceMenu(
            title: "All accounts", symbol: "building.columns", choices: queue.accounts,
            chosen: review.query.account
        ) { choice in
            var query = review.query
            query.account = choice
            Task { await review.apply(query) }
        }
        .accessibilityIdentifier("review.account")
        ChoiceMenu(
            title: "All categories", symbol: "tag", choices: queue.categories,
            chosen: review.query.category
        ) { choice in
            var query = review.query
            query.category = choice
            Task { await review.apply(query) }
        }
        .accessibilityIdentifier("review.category")
    }

    /// The words the queue is narrowed to, as wide as it is given up to a comfortable width.
    private var search: some View {
        SearchBox(text: $text, prompt: "Merchant or description", identifier: "review.search")
            .frame(minWidth: 150, idealWidth: 220, maxWidth: 260)
    }

    private var filtered: String {
        guard queue.shown.rows > 0 else { return "Nothing waiting matches this filter." }
        let moved = Figures.cents(queue.shown.moved, currency: queue.currency)
        return "Showing \(queue.shown.rows.formatted()) of \(queue.remaining.rows.formatted()) waiting, \(moved) moved."
    }

    private var cameBack: String {
        var said: [String] = []
        if queue.changed > 0 {
            said.append(
                "\(ReviewWords.transactions(queue.changed)) came back because the suggestion changed after you accepted it.")
        }
        if queue.revised > 0 {
            said.append(
                "\(ReviewWords.transactions(queue.revised)) came back because the bank changed \(queue.revised == 1 ? "it" : "them") after \(queue.revised == 1 ? "it was" : "they were") reviewed.")
        }
        if queue.kept > 0 {
            said.append(
                "\(ReviewWords.transactions(queue.kept)) came back because the decision on \(queue.kept == 1 ? "it" : "them") would change an account whose balance its bank decides now.")
        }
        return said.joined(separator: " ")
    }

    private var caughtUp: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: 18))
                .foregroundStyle(Palette.favourable)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(queue.total > 0 || queue.elsewhere.rows > 0 ? "All caught up" : "Nothing to review")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                    .accessibilityIdentifier("review.caughtUp")
                Text(caughtUpWords)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink2)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 6)
    }

    private var caughtUpWords: String {
        if queue.elsewhere.rows > 0 {
            let rows = queue.elsewhere.rows
            return "Every transaction has been checked except \(rows.formatted()) whose other side Hearth does not see. New ones wait here, counted at their suggested category, until you look at them."
        }
        return "Nothing in your accounts is waiting for review. New transactions wait here, counted at their suggested category, until you look at them."
    }
}

/// How many are reviewed of the total, as the desk counts them.
private struct Progress: View {
    let reviewed: Int
    let total: Int
    let queue: ReviewQueue

    var body: some View {
        VStack(alignment: .trailing, spacing: 6) {
            Text("\(reviewed.formatted()) of \(total.formatted()) reviewed")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(Palette.ink2)
                .monospacedDigit()
            GeometryReader { proxy in
                ZStack(alignment: .leading) {
                    Capsule().fill(Palette.lineStrong)
                    Capsule()
                        .fill(Palette.favourable)
                        .frame(width: total > 0 ? proxy.size.width * CGFloat(reviewed) / CGFloat(total) : 0)
                }
            }
            .frame(height: 6)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(reviewed.formatted()) of \(total.formatted()) reviewed")
        .accessibilityIdentifier("review.progress")
    }
}

/// What the queue puts first.
private struct OrderMenu: View {
    let review: ReviewModel

    var body: some View {
        Menu {
            Picker("Put first", selection: Binding(get: { review.query.order }, set: choose)) {
                ForEach(ReviewOrder.allCases, id: \.self) { order in
                    Text(order.label).tag(order)
                }
            }
            .pickerStyle(.inline)
        } label: {
            Label("Put first: \(review.query.order.label)", systemImage: "arrow.up.arrow.down")
                .labelStyle(.titleAndIcon)
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .font(.system(size: 12))
        .help("What to put first")
        .accessibilityIdentifier("review.order")
    }

    private func choose(_ order: ReviewOrder) {
        var query = review.query
        query.order = order
        Task { await review.apply(query) }
    }
}

/// One way to narrow the queue: every value of it, with how many rows wait under each.
private struct ChoiceMenu: View {
    let title: String
    let symbol: String
    let choices: [ReviewQueue.Choice]
    let chosen: ReviewQueue.Choice?
    let choose: (ReviewQueue.Choice?) -> Void

    var body: some View {
        Menu {
            Button(title) { choose(nil) }
            Divider()
            ForEach(choices) { choice in
                Button("\(choice.label) (\(choice.rows.formatted()))") { choose(choice) }
            }
        } label: {
            Label(chosen?.label ?? title, systemImage: symbol)
                .labelStyle(.titleAndIcon)
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .font(.system(size: 12))
    }
}

/// The queue: each group, and its rows when it is open; or every row, one by one.
private struct QueueList: View {
    @Bindable var review: ReviewModel
    var focused: FocusState<Bool>.Binding
    /// Whether the list holds every item yet: a first import's queue is hundreds, and the
    /// list is first drawn with a page of them (`FirstFill`).
    @State private var filled = false

    var body: some View {
        if let queue = review.queue, !queue.rows.isEmpty {
            ScrollViewReader { proxy in
                List(selection: $review.selection) {
                    items(queue)
                }
                .listStyle(.inset)
                .scrollContentBackground(.hidden)
                .background(Palette.surface)
                .quietSelection()
                .focused(focused)
                // The screen's list, as the sidebar's keys reach it (`ListKey`): Review reads
                // its own keys (`ReviewCommands`), so it takes none of them here.
                .background(ListKey(keys: [], active: review.selection != nil, first: chooseFirst) { _, _ in })
                .accessibilityIdentifier("review.list")
                .task { filled = true }
                .onChange(of: filled) {
                    // The item the person was on may only now be in the list.
                    if let item = review.selection { proxy.scrollTo(item) }
                }
                .onChange(of: review.selection) { _, item in
                    // The next item after a decision can be a long way down. Scrolled once the
                    // list has taken in what changed, never while it is still doing so.
                    guard let item else { return }
                    DispatchQueue.main.async {
                        withAnimation(.easeOut(duration: 0.15)) { proxy.scrollTo(item) }
                    }
                }
            }
        } else {
            Spacer()
        }
    }

    /// The first item of the queue, chosen.
    private func chooseFirst() {
        if let first = review.items.first { review.selection = first }
    }

    /// Every item on screen, in the queue's order: a group and then its rows while it is
    /// open, or every row one by one.
    private func items(_ queue: ReviewQueue) -> some View {
        let shown = review.items
        let groups = Dictionary(queue.groups.map { ($0.name, $0) }, uniquingKeysWith: { first, _ in first })
        let rows = Dictionary(queue.rows.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        return ForEach(filled ? shown : Array(shown.prefix(FirstFill.rows)), id: \.self) { item in
            switch item {
            case .group(let name):
                if let group = groups[name] {
                    GroupLine(review: review, group: group, currency: queue.currency, chosen: review.selection == item)
                        .modifier(Chosen(review: review, item: item, focused: focused))
                }
            case .row(let id):
                if let row = rows[id] {
                    QueueRow(row: row, currency: queue.currency, asOf: queue.asOf, showsGroup: review.oneByOne)
                        .padding(.leading, review.oneByOne ? 0 : 14)
                        .modifier(Chosen(review: review, item: item, focused: focused))
                }
            }
        }
    }
}

/// An item of the queue, drawn on the accent's own pale ground when it is chosen.
private struct Chosen: ViewModifier {
    let review: ReviewModel
    let item: ReviewItem
    var focused: FocusState<Bool>.Binding

    func body(content: Content) -> some View {
        let chosen = review.selection == item
        content
            .tag(item)
            .listRowBackground(
                RoundedRectangle(cornerRadius: 6)
                    .fill(chosen ? Palette.accentBackground : Color.clear)
                    .padding(.horizontal, 8)
            )
            .listRowSeparator(.hidden)
            .accessibilityAddTraits(chosen ? .isSelected : [])
            .id(item)
    }
}

/// A group: what it is, how many and how much, and its accept when it is one decision; the
/// group chosen accepts beside the queue instead, so the act is never offered twice.
private struct GroupLine: View {
    let review: ReviewModel
    let group: ReviewGroup
    let currency: String
    let chosen: Bool

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            Button {
                review.toggle(group)
            } label: {
                Image(systemName: "chevron.right")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(Palette.ink3)
                    .rotationEffect(.degrees(review.isOpen(group) ? 90 : 0))
                    .frame(width: 14, height: 20)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(review.isOpen(group) ? "Hide its transactions" : "Show its transactions")
            VStack(alignment: .leading, spacing: 2) {
                Text("\(group.title) · \(group.size.formatted())")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("review.groupName")
                // Wrapped where the queue is narrow, never cut.
                Text(caption)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .monospacedDigit()
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            if group.oneDecision, !chosen {
                Button("Accept \(group.rows.count.formatted())") {
                    Task { await review.accept(group) }
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.small)
                .disabled(review.decisions.isDeciding)
                .help("Accept every one as \(group.suggested.first?.label ?? "suggested")")
                .accessibilityIdentifier("review.acceptGroup.\(group.name)")
            }
        }
        .padding(.vertical, 5)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.group.\(group.name)")
    }

    private var caption: String {
        let total = Figures.cents(group.total, currency: currency)
        if group.oneDecision, let suggested = group.suggested.first {
            return "\(total) · \(suggested.label)"
        }
        if group.suggested.isEmpty {
            return "\(total) · Nothing suggested; each needs a look"
        }
        return "\(total) · Not one kind; each needs its own look"
    }
}

/// One row waiting: its merchant, day, why it is suggested, its account, the suggestion and
/// the amount.
private struct QueueRow: View {
    let row: ReviewRow
    let currency: String
    let asOf: Day
    let showsGroup: Bool

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(row.title)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Palette.ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("review.payee")
                // Its day and why it is suggested so are never cut: the group and the account,
                // which the item beside the queue says too, give way first, then the line wraps.
                ViewThatFits(in: .horizontal) {
                    ForEach(Array(captions.enumerated()), id: \.offset) { _, caption in
                        Text(caption).lineLimit(1)
                    }
                    Text(captions.last ?? "").fixedSize(horizontal: false, vertical: true)
                }
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .accessibilityIdentifier("review.caption")
                .help(captions.first ?? "")
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Text(row.isReconciling ? "To confirm" : row.suggested?.label ?? "Nothing suggested")
                .font(.system(size: 12))
                .foregroundStyle(row.suggested == nil ? Palette.ink3 : Palette.ink2)
                .fixedSize(horizontal: false, vertical: true)
                .frame(width: 104, alignment: .leading)
            Text(Figures.amount(row.amount))
                .font(.system(size: 13))
                .monospacedDigit()
                .foregroundStyle(row.amount.amount > 0 ? Palette.favourable : Palette.ink)
                .frame(width: 84, alignment: .trailing)
        }
        .padding(.vertical, 3)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.row.\(row.id)")
    }

    /// The second line, whole first, then with less: the account goes, then the group. The day
    /// and the reason always stay. A difference's reason is what to do about it, which its
    /// detail says in full, so it carries its account instead.
    private var captions: [String] {
        let day = Figures.day(row.date, asOf: asOf).replacingOccurrences(of: " ", with: "\u{00A0}")
        let account = row.account?.name
        if row.isReconciling {
            return [[day, account].compactMap { $0 }.joined(separator: " · "), day]
        }
        // "Nothing suggested" beside a suggestion that says None says nothing more.
        let reason = row.suggested == nil && row.reason == "Nothing suggested" ? nil : row.reason
        let kept = [day, reason].compactMap { $0 }
        // A group named for the row's own merchant says nothing the line above does not.
        let named = row.groupTitle.caseInsensitiveCompare(row.title) == .orderedSame
        let group = showsGroup && !named ? [row.groupTitle] : []
        var said = [(kept + group + [account].compactMap { $0 }).joined(separator: " · ")]
        if account != nil { said.append((kept + group).joined(separator: " · ")) }
        if !group.isEmpty { said.append(kept.joined(separator: " · ")) }
        return said
    }
}

/// What the last decision did, and its Undo while it is the last: pinned under the queue, as
/// the next item can be a long way from the one decided.
private struct NoticeBar: View {
    let decisions: Decisions

    var body: some View {
        if let notice = decisions.notice {
            VStack(spacing: 0) {
                Divider().overlay(Palette.line)
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Image(systemName: notice.tone == .done ? "checkmark.circle.fill" : "exclamationmark.circle.fill")
                        .foregroundStyle(notice.tone == .done ? Palette.favourable : Palette.warning)
                        .accessibilityHidden(true)
                    Text(notice.text)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityIdentifier("review.notice")
                    if decisions.canUndo {
                        Button(notice.undoLabel) {
                            Task { await decisions.undo() }
                        }
                        .buttonStyle(QuietButtonStyle())
                        .help(ReviewWords.undoHelp(notice))
                        .accessibilityIdentifier("review.undo")
                    }
                }
                .padding(.horizontal, 28)
                .padding(.vertical, 12)
            }
            .background(Palette.surface)
        }
    }
}

/// The item the person is on: a row's detail and its decision, or a group's.
private struct ItemPane: View {
    let desk: Desk
    @Binding var choosing: Bool
    /// The row being changed in the editor, by its id, while it is: its words or its split,
    /// as in Transactions (Command-E).
    @State private var editing: String?

    var body: some View {
        @Bindable var review = desk.review
        Group {
            if let row = review.selectedRow, editing == row.id {
                EntryEditorView(
                    editor: desk.editor(row.id), categories: categories,
                    currency: desk.review.queue?.currency ?? "USD", decisions: desk.decisions
                ) { editing = nil }
                .id("edit:\(row.id)")
            } else if let row = review.selectedRow {
                VStack(alignment: .leading, spacing: 0) {
                    HStack {
                        Spacer()
                        Button("Edit Details…") { editing = row.id }
                            .buttonStyle(QuietButtonStyle())
                            .keyboardShortcut("e", modifiers: .command)
                            .help("Change its words, or split it (Command-E)")
                            .accessibilityIdentifier("review.edit")
                    }
                    .padding(.horizontal, 20)
                    .padding(.top, 14)
                    RowDetail(
                        desk: desk, id: row.id, shown: row, chosen: $review.chosen, choosing: $choosing,
                        inQueue: true
                    )
                }
                .id(row.id)
            } else if let group = desk.review.selectedGroup {
                GroupDetail(review: desk.review, group: group, currency: desk.review.queue?.currency ?? "USD")
                    .id(group.name)
            } else {
                Color.clear
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Palette.surface)
        .onChange(of: review.selectedRow?.id) { _, id in
            if editing != id { editing = nil }
            if id != nil, StartScreen.reviewEditing { editing = id }
        }
    }

    /// The categories the person's own rows are suggested or reviewed as, to choose among.
    private var categories: [CategoryRef] {
        (desk.review.queue?.categories ?? []).map { CategoryRef(name: $0.value, label: $0.label) }
            .filter { $0.name.contains(":") }
    }
}

/// A group, chosen: what one decision would settle, or why there is none.
private struct GroupDetail: View {
    let review: ReviewModel
    let group: ReviewGroup
    let currency: String

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(ReviewWords.transactions(group.size))
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                    Text(Figures.cents(group.total, currency: currency))
                        .font(.system(size: 32, weight: .semibold))
                        .tracking(-0.5)
                        .monospacedDigit()
                        .foregroundStyle(Palette.ink)
                    Text(group.title)
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(Palette.ink)
                        .accessibilityIdentifier("review.detail.group")
                }
                Panel(title: "Suggested") {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(suggested)
                            .font(.system(size: 13, weight: .medium))
                            .foregroundStyle(group.suggested.isEmpty ? Palette.ink3 : Palette.ink)
                        Text(explained)
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                // The keys beside the buttons where they fit whole, under them where they do not.
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) {
                        actions
                        Spacer(minLength: 8)
                        keys
                    }
                    VStack(alignment: .leading, spacing: 8) {
                        actions
                        keys
                    }
                }
            }
            .padding(20)
        }
    }

    private var actions: some View {
        HStack(spacing: 8) {
            if group.oneDecision {
                Button("Accept \(group.rows.count.formatted()) as \(group.suggested.first?.label ?? "suggested")") {
                    Task { await review.accept(group) }
                }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(review.decisions.isDeciding)
                .accessibilityIdentifier("review.decideGroup")
            }
            Button(review.isOpen(group) ? "Hide them" : "Show them") { review.toggle(group) }
                .buttonStyle(.bordered)
        }
        .fixedSize()
    }

    private var keys: some View {
        KeyHint(text: group.oneDecision ? "↑↓ · Return" : "↑↓ · Return opens it")
            .fixedSize()
    }

    private var suggested: String {
        switch group.suggested.count {
        case 0: "Nothing suggested"
        case 1: group.suggested[0].label
        case 2, 3: "Varies: " + group.suggested.map(\.label).formatted(.list(type: .and))
        default: "Varies across \(group.suggested.count) categories"
        }
    }

    /// As the review page says it: whether one decision settles the group, and why the least
    /// sure of its rows is suggested as it is, in the engine's words ("Dining twice before").
    private var explained: String {
        if group.suggested.isEmpty {
            return "Nothing could be suggested; each needs a look."
        }
        let settles =
            group.oneDecision
            ? "Each has the same suggestion, so one decision settles them."
            : "Not one kind of transaction, so there is no accepting them together; each needs its own look."
        // Of one row there is no "each" and no "least sure": only its own reason.
        if group.size == 1 { return "\(group.leastSure)." }
        return "\(settles) Least sure: \(group.leastSure)."
    }
}

/// A box with a heading, as the pages' panels are.
struct Panel<Content: View>: View {
    let title: String
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.ink2)
                .accessibilityAddTraits(.isHeader)
            content
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.sunk))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.line, lineWidth: 1))
    }
}

/// The keys that work here, said quietly.
struct KeyHint: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 11))
            .foregroundStyle(Palette.ink3)
            .lineLimit(1)
            .accessibilityHidden(true)
    }
}

/// The Review menu's commands, offered while the queue has the keyboard.
struct ReviewCommands {
    let next: () -> Void
    let previous: () -> Void
    let accept: () -> Void
    /// Nil where there is no row to change.
    let changeCategory: (() -> Void)?
    /// Nil where the desk would refuse it.
    let exclude: (() -> Void)?
    let skip: () -> Void
}

extension FocusedValues {
    @Entry var reviewCommands: ReviewCommands?
}
