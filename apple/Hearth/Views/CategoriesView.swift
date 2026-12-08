import HearthKit
import SwiftUI

/// Categories: every category the viewer's statements book to, by section and group, with its
/// month, its usual month and its rows (`.lavish/hearth-whole.html`, `#categories`). Every
/// figure, label, group and order is the engine's `categories` answer (`docs/categories.md`);
/// a category or a group opens beside the list, where how it reads may be changed.
struct CategoriesView: View {
    let model: ScreenModel<Categories>
    @Environment(Navigator.self) private var navigator
    /// What is beside the list: a category by its ledger name, or a group (`Chosen`).
    @State private var chosen: Chosen?
    @State private var resting = false
    @State private var openedStart = false
    @State private var actedStart = false
    /// Whether categories hidden when unused are listed too.
    @State private var showsHidden = false
    /// What was just done that the list no longer shows, with its Undo: a category removed, or
    /// the household started from a set.
    @State private var notice: CategoriesNotice?
    /// Whether Start from a set is open over the list.
    @State private var startingSet = false
    /// A category to open beside the list once the list holds it: one just made, or given back.
    @State private var opening: String?

    var body: some View {
        ScreenFrame {
            ScopeBar(
                whose: .narrows(model.content?.whose),
                say: model.content.map { Figures.span(from: $0.period.from, to: $0.period.to) }
            ) {
                if let categories = model.content {
                    ScopeMenu(
                        symbol: "calendar", text: SpendingWords.monthChoice(categories.period.from, asOf: categories.asOf),
                        identifier: "categories.month"
                    ) {
                        ForEach(categories.columns.reversed()) { column in
                            Button(SpendingWords.monthChoice(column.from, asOf: categories.asOf)) {
                                Task { await model.narrow(to: ["month": .text(column.month)]) }
                            }
                        }
                    }
                } else {
                    ScopeGreyed(symbol: "calendar", text: "This month")
                }
            }
        } content: {
            content
                .footnote(sentences: model.content.map { CategoriesWords.footnote($0) } ?? [])
        }
        .task { await model.watch() }
        // Whether the household may still start from a set, asked again after every act.
        .task { await navigator.desk.starters.refresh() }
        .sheet(isPresented: $startingSet) {
            StartFromSet(model: navigator.desk.starters, way: StartScreen.categoriesStart?.way) { started in
                startingSet = false
                if let started { notice = started }
            }
        }
        // What was just done is said until the next act is saved, whatever it is: the line
        // over the list speaks of the latest act only.
        .onChange(of: navigator.desk.categoryDesk.saved) { _, saved in
            if let shown = notice, saved > shown.at { notice = nil }
        }
        .modifier(SettlesInspector(resting: $resting, shown: chosen != nil))
        .inspector(isPresented: inspecting) {
            Group {
                if let categories = model.content {
                    switch chosen {
                    case .category(let name):
                        if let category = categories.category(name), let place = categories.place(of: name) {
                            CategoryEditor(
                                categories: categories, category: category, section: place.section, group: place.group,
                                choose: choose, removed: removed
                            ) { chosen = nil }
                            .id("\(categories.month):\(name)")
                        }
                    case .group(let section, let name):
                        if let found = categories.sections.first(where: { $0.key == section }),
                            let group = found.groups.first(where: { $0.id == name })
                        {
                            GroupEditor(categories: categories, section: found, group: group, choose: choose) { chosen = nil }
                                .id("\(categories.month):\(section):\(name)")
                        }
                    case nil:
                        EmptyView()
                    }
                }
            }
            .inspectorColumnWidth(
                min: InspectorFit.journal.least, ideal: InspectorFit.journal.opens, max: InspectorFit.journal.most)
        }
        .onChange(of: model.content?.computedAt, initial: true) {
            guard let categories = model.content else { return }
            if !actedStart, let state = StartScreen.categoriesState {
                actedStart = true
                Task { await act(state, on: categories) }
            }
            if !actedStart, let kind = StartScreen.categoriesKind,
                let found = categories.sections.flatMap(\.categories).first(where: { $0.label == kind.category })
            {
                actedStart = true
                Task { _ = await navigator.desk.categoryDesk.setKind(found.name, kind.kind) }
            }
            if !actedStart, let merge = StartScreen.categoriesMerge, !merge.ask,
                let found = categories.sections.flatMap(\.categories).first(where: { $0.label == merge.category }),
                let into = categories.sections.flatMap(\.categories).first(where: { $0.label == merge.into })
            {
                actedStart = true
                Task { _ = await navigator.desk.categoryDesk.merge(found.name, into: into.name) }
            }
            if !actedStart, let rename = StartScreen.categoriesRename,
                let found = categories.sections.flatMap(\.categories).first(where: { $0.label == rename.category })
            {
                actedStart = true
                Task {
                    let desk = navigator.desk.categoryDesk!
                    _ = await desk.label(found.name, rename.name)
                    // Undo as its history offers it, from the answer asked again.
                    guard rename.undo, let token = model.content?.category(found.name)?.history.compactMap(\.act).last
                    else { return }
                    _ = await desk.undo(token)
                }
            }
            // A category Spending led here to opens once the categories are in; so does one a
            // debug build was asked to open on, by its label, waiting for a set it was asked to
            // start from to make it.
            if !openedStart, let label = StartScreen.categoriesCategory {
                let found = categories.sections.flatMap(\.categories).first(where: { $0.label == label })
                openedStart = found != nil || StartScreen.categoriesStart == nil
                if let found {
                    openingInspector { chosen = .category(found.name) }
                }
            }
            if let name = opening, categories.category(name) != nil {
                opening = nil
                choose(.category(name))
            }
            if !actedStart, StartScreen.categoriesStart != nil {
                actedStart = true
                startingSet = true
            }
            if let focus = navigator.categoriesFocus {
                navigator.categoriesFocus = nil
                if let found = categories.category(focus) {
                    if found.hidden { showsHidden = true }
                    openingInspector { chosen = .category(focus) }
                }
            }
        }
    }

    /// What a debug build was asked to do as Categories opens: a group of spending made, and
    /// the categories named put in it, each by the one act a person makes.
    private func act(_ state: (group: String, categories: [String]), on categories: Categories) async {
        let desk = navigator.desk.categoryDesk!
        guard case .saved(_, let group?) = await desk.newGroup(in: "spending", label: state.group) else { return }
        let all = categories.sections.flatMap(\.categories)
        for label in state.categories {
            if let found = all.first(where: { $0.label == label }) {
                _ = await desk.group(found.name, in: group)
            }
        }
    }

    /// Opens a category beside the list: now, if the list holds it already, else once it does.
    private func open(_ name: String) {
        if model.content?.category(name) != nil {
            choose(.category(name))
        } else {
            opening = name
        }
    }

    /// A category removed leaves the list, and its editor closes; over the list, it says so,
    /// with Undo, which gives it back and opens it again.
    private func removed(_ category: Categories.Category, act: String?) {
        chosen = nil
        notice = CategoriesNotice(
            text: CategoriesWords.removed(category.label), act: act, reopen: category.name,
            at: navigator.desk.categoryDesk.saved)
    }

    private func choose(_ next: Chosen?) {
        if chosen == nil || next == nil {
            openingInspector { chosen = next }
        } else {
            chosen = next
        }
    }

    private var inspecting: Binding<Bool> {
        Binding(get: { !resting && chosen != nil }, set: { shown in if !shown { chosen = nil } })
    }

    @ViewBuilder
    private var content: some View {
        switch model.state {
        case .starting, .loading:
            Waiting(text: "Working out the books", identifier: "categories.loading")
        case .signedOut:
            Color.clear
        case .failed(let summary):
            Unavailable(title: "The books could not be worked out", detail: summary)
        case .missing:
            Unavailable(title: "Nothing to show", detail: "There are no categories for you here for that month.")
        case .stopped:
            Unavailable(title: "Hearth's engine stopped", detail: "Quit hearth and open it again.")
        case .ready(let categories):
            CategoriesPage(
                categories: categories, chosen: chosen, showsHidden: $showsHidden, notice: $notice,
                starters: navigator.desk.starters.content, choose: choose, open: open
            ) {
                startingSet = true
            }
        }
    }
}

/// What was just done that the list cannot show, as a line over it with Undo.
struct CategoriesNotice: Equatable {
    let text: String
    /// The token Undo takes back, where the engine told one.
    let act: String?
    /// The category to open again once Undo gives it back.
    let reopen: String?
    /// The desk's count of saved acts when it was said: any act saved after it ends it.
    let at: Int
}

/// What is beside the list.
enum Chosen: Hashable {
    /// A category, by its ledger name.
    case category(String)
    /// A group of a section, by the section's key and the group's name, empty for no group.
    case group(section: String, name: String)
}

/// The widths of the list's figures: the mock's own, and narrower where the list is narrow, as
/// beside an inspector in the smallest window, so a category's name keeps its room.
private struct CategoryColumns {
    let amount: CGFloat
    let usual: CGFloat
    let count: CGFloat

    static let wide = CategoryColumns(amount: 92, usual: 92, count: 56)
    static let narrow = CategoryColumns(amount: 76, usual: 80, count: 40)
    /// The list's width under which it is drawn narrow.
    static let narrowUnder: CGFloat = 560
    /// How far a category is set in under its group.
    static let indent: CGFloat = 16
}

private struct CategoriesPage: View {
    let categories: Categories
    let chosen: Chosen?
    @Binding var showsHidden: Bool
    @Binding var notice: CategoriesNotice?
    /// How the household started its categories, once asked.
    let starters: Starters?
    let choose: (Chosen?) -> Void
    /// Opens a category by its ledger name, once the list holds it.
    let open: (String) -> Void
    /// Opens Start from a set.
    let startSet: () -> Void
    @Environment(Navigator.self) private var navigator
    /// The groups closed, by section and name.
    @State private var closed: Set<String> = []
    @State private var naming = false
    @State private var making = false
    @State private var columns = CategoryColumns.wide

    private var hiddenCount: Int { categories.sections.flatMap(\.categories).filter(\.hidden).count }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                head
                if notice != nil {
                    NoticeLine(notice: $notice, open: open)
                }
                // What hearth was told to forget, above the list, where it is seen.
                if let forgotten = categories.forgotten, !forgotten.isEmpty {
                    ForgottenRules(rules: forgotten, asOf: categories.asOf)
                }
                VStack(spacing: 0) {
                    HStack(spacing: 12) {
                        Text("Category").frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                        Text(categories.soFar ? "This month" : "The month").frame(width: columns.amount, alignment: .trailing)
                        Text("Usual month").frame(width: columns.usual, alignment: .trailing)
                        Text("Count").frame(width: columns.count, alignment: .trailing)
                    }
                    .rowStyle(.head)
                    ForEach(categories.sections) { section in
                        sectionRows(section)
                    }
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("categories.list")
                .onGeometryChange(for: Bool.self) { $0.size.width < CategoryColumns.narrowUnder } action: { narrow in
                    columns = narrow ? .narrow : .wide
                }
                // Worked out again with a change, the figures above are from before it, and
                // drawn so.
                .opacity(categories.recomputing ? 0.5 : 1)
            }
            .padding(.horizontal, FrameMetrics.margin)
            .padding(.top, FrameMetrics.top)
            .padding(.bottom, 28)
        }
        .frame(minWidth: 0, maxWidth: .infinity)
        // A sheet, centred over the window, so its fields are never cut at the window's edge.
        .sheet(isPresented: $making) {
            NewCategoryForm(categories: categories) { name in
                making = false
                if let name { open(name) }
            }
        }
        .onAppear {
            // A debug build asked to open New Category, and maybe make one, as it opens.
            if StartScreen.categoriesNew != nil, !DebugActs.newCategory {
                DebugActs.newCategory = true
                making = true
            }
        }
    }

    /// The headline: what counts as spending this month, and how many categories do; beside
    /// it, the hidden categories shown or not, a start from a set while the household may still
    /// make one, a new group and a new category. Narrower, the buttons go under the headline,
    /// and narrower still, on two lines.
    private var head: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: 16) {
                headline
                Spacer(minLength: 0)
                HStack(spacing: 8) {
                    quiet
                    makes
                }
                .padding(.top, 18)
            }
            VStack(alignment: .leading, spacing: 12) {
                headline
                HStack(spacing: 8) {
                    makes
                    quiet
                }
            }
            VStack(alignment: .leading, spacing: 12) {
                headline
                HStack(spacing: 8) { makes }
                HStack(spacing: 8) { quiet }
            }
        }
    }

    private var headline: some View {
        VStack(alignment: .leading, spacing: 0) {
            Headline(label: CategoriesWords.headline(categories)) {
                HeadlineFigure(text: Figures.total(spendingTotal, currency: categories.currency))
                    .accessibilityIdentifier("categories.total")
            }
            Text(CategoriesWords.counted(categories))
                .font(.system(size: 13))
                .foregroundStyle(Palette.ink2)
                .padding(.top, 2)
            if categories.recomputing {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.mini)
                    Text("Working out the books with the latest change")
                }
                .font(.system(size: 12))
                .foregroundStyle(Palette.warning)
                .padding(.top, 6)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("categories.recomputing")
            }
        }
        .fixedSize()
    }

    /// What only changes how the list is read, or is offered once: quietly.
    @ViewBuilder
    private var quiet: some View {
        if starters?.offersAStart == true {
            Button("Start from a Set") { startSet() }
                .buttonStyle(QuietButtonStyle())
                .font(.system(size: 12.5, weight: .medium))
                .help("Start the household's categories from a set, or from its own ledger")
                .accessibilityIdentifier("categories.startSet")
        }
        if hiddenCount > 0 {
            Button(showsHidden ? "Leave Out Hidden" : "Show Hidden (\(hiddenCount.formatted()))") {
                showsHidden.toggle()
            }
            .buttonStyle(SmallButtonStyle())
            .accessibilityIdentifier("categories.showHidden")
        }
    }

    /// A new group, and a new category, the head's one main action, as the mock draws them.
    @ViewBuilder
    private var makes: some View {
        Button {
            naming = true
        } label: {
            Label("New Group", systemImage: "plus")
        }
        .buttonStyle(SmallButtonStyle())
        .accessibilityIdentifier("categories.newGroup")
        .popover(isPresented: $naming, arrowEdge: .bottom) {
            NewGroupForm(categories: categories, section: nil) { _ in naming = false }
        }
        Button {
            making = true
        } label: {
            Label("New Category", systemImage: "plus")
        }
        .buttonStyle(SmallPrimaryButtonStyle())
        .accessibilityIdentifier("categories.newCategory")
    }

    private var spendingTotal: Money {
        categories.sections.first { $0.key == "spending" }?.amount ?? Money(0)
    }

    @ViewBuilder
    private func sectionRows(_ section: Categories.Section) -> some View {
        figuresRow(
            title: section.label, amount: section.amount, usual: section.usual, count: nil,
            weight: .semibold, kind: .group
        )
        .accessibilityIdentifier("categories.section.\(section.key)")
        ForEach(Array(section.groups.enumerated()), id: \.element.id) { index, group in
            let headed = group.label != nil || section.groups.count > 1
            if headed {
                groupRow(group, in: section, index: index)
            }
            if !headed || !closed.contains(key(section, group)) {
                let listed = group.categories.filter { showsHidden || !$0.hidden }
                ForEach(Array(listed.enumerated()), id: \.element.id) { place, category in
                    categoryRow(category, in: group, at: place, of: listed, indent: headed ? CategoryColumns.indent * 2 : CategoryColumns.indent)
                }
            }
        }
        if let moved = section.moved {
            movedRow(moved, in: section)
        }
    }

    private func key(_ section: Categories.Section, _ group: Categories.Group) -> String {
        "\(section.key):\(group.id)"
    }

    private func groupRow(_ group: Categories.Group, in section: Categories.Section, index: Int) -> some View {
        let named = section.groups.filter { $0.name != nil }
        let place = named.firstIndex(where: { $0.id == group.id })
        let open = !closed.contains(key(section, group))
        return Button {
            choose(.group(section: section.key, name: group.id))
        } label: {
            HStack(spacing: 12) {
                HStack(spacing: 6) {
                    Button {
                        if open { closed.insert(key(section, group)) } else { closed.remove(key(section, group)) }
                    } label: {
                        Image(systemName: "chevron.down")
                            .font(.system(size: 9.5, weight: .semibold))
                            .foregroundStyle(Palette.ink3)
                            .rotationEffect(.degrees(open ? 0 : -90))
                            .frame(width: 14, height: 14)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help(open ? "Close the group" : "Open the group")
                    .accessibilityLabel(open ? "Close \(CategoriesWords.group(group))" : "Open \(CategoriesWords.group(group))")
                    Text(CategoriesWords.group(group))
                        .fontWeight(.semibold)
                        .foregroundStyle(group.label == nil ? Palette.ink2 : Palette.ink)
                        .lineLimit(1)
                }
                .padding(.leading, CategoryColumns.indent - 14)
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                figures(amount: group.amount, usual: group.usual, count: nil, weight: .semibold)
            }
            .rowStyle()
            .frame(minHeight: 32)
            .background(chosen == .group(section: section.key, name: group.id) ? Palette.accentBackground : Color.clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            if let place, group.name != nil {
                Button("Move Up") { move(named, from: place, by: -1) }
                    .disabled(place == 0)
                Button("Move Down") { move(named, from: place, by: 1) }
                    .disabled(place == named.count - 1)
            }
        }
        .accessibilityIdentifier("categories.group.\(CategoriesWords.group(group))")
    }

    private func categoryRow(
        _ category: Categories.Category, in group: Categories.Group, at place: Int, of listed: [Categories.Category],
        indent: CGFloat
    ) -> some View {
        let all = group.categories
        let index = all.firstIndex(where: { $0.id == category.id }) ?? place
        return Button {
            choose(.category(category.name))
        } label: {
            HStack(spacing: 12) {
                HStack(spacing: 6) {
                    Text(category.label)
                        .foregroundStyle(category.hidden ? Palette.ink3 : Palette.ink)
                        .lineLimit(1)
                    if category.hidden {
                        Image(systemName: "eye.slash")
                            .font(.system(size: 10.5))
                            .foregroundStyle(Palette.ink3)
                            .help("Hidden while unused")
                    }
                    if let merged = CategoriesWords.mergedInto(category) {
                        Image(systemName: "arrow.triangle.merge")
                            .font(.system(size: 10.5))
                            .foregroundStyle(Palette.ink3)
                            .help(merged)
                    }
                    if category.kind == "tax" || category.kind == "not-spending", category.kindLabel != category.label {
                        Text(category.kindLabel)
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(Palette.ink3)
                            .padding(.horizontal, 6)
                            .frame(height: 18)
                            .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Palette.lineStrong, lineWidth: 1))
                    }
                }
                .padding(.leading, indent - 8)
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                figures(amount: category.amount, usual: category.usual, count: category.rows, weight: .regular)
            }
            .rowStyle()
            .frame(minHeight: 32)
            .background(chosen == .category(category.name) ? Palette.accentBackground : Color.clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(category.usual == nil ? CategoriesWords.noUsual : "")
        .contextMenu {
            Button("Move Up") { move(all, from: index, by: -1) }
                .disabled(index == 0)
            Button("Move Down") { move(all, from: index, by: 1) }
                .disabled(index == all.count - 1)
        }
        .accessibilityIdentifier("categories.category.\(category.label)")
    }

    /// Between your accounts: what moved between the statement's own accounts, no category,
    /// leading to its rows and offering nothing to change.
    private func movedRow(_ moved: Categories.Moved, in section: Categories.Section) -> some View {
        Button {
            guard let ask = categories.journal(moved.leads?["amount"]) else { return }
            navigator.show(
                JournalFilter.StatementRows(label: moved.label, categories: [], ask: ask),
                from: categories.period.from, to: categories.period.to)
        } label: {
            HStack(spacing: 12) {
                Text(moved.label)
                    .foregroundStyle(Palette.ink2)
                    .padding(.leading, CategoryColumns.indent - 8)
                    .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                Text(Figures.total(moved.amount, currency: categories.currency))
                    .monospacedDigit()
                    .foregroundStyle(Palette.ink2)
                    .frame(width: columns.amount, alignment: .trailing)
                Color.clear.frame(width: columns.usual, height: 1)
                Text(moved.rows.formatted())
                    .monospacedDigit()
                    .foregroundStyle(Palette.ink3)
                    .frame(width: columns.count, alignment: .trailing)
            }
            .rowStyle()
            .frame(minHeight: 32)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help("What moved between your accounts, which is no category. Show these transactions.")
        .accessibilityIdentifier("categories.moved")
    }

    private func figuresRow(
        title: String, amount: Money, usual: Money?, count: Int?, weight: Font.Weight, kind: RowStyle.Kind
    ) -> some View {
        HStack(spacing: 12) {
            Text(title)
                .fontWeight(weight)
                .foregroundStyle(Palette.ink)
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            figures(amount: amount, usual: usual, count: count, weight: weight)
        }
        .rowStyle(kind)
    }

    private func figures(amount: Money, usual: Money?, count: Int?, weight: Font.Weight) -> some View {
        HStack(spacing: 12) {
            Text(Figures.total(amount, currency: categories.currency))
                .fontWeight(weight)
                .foregroundStyle(Palette.ink)
                .frame(width: columns.amount, alignment: .trailing)
            Text(usual.map { Figures.total($0, currency: categories.currency) } ?? "")
                .fontWeight(weight)
                .foregroundStyle(weight == .regular ? Palette.ink3 : Palette.ink)
                .frame(width: columns.usual, alignment: .trailing)
            Text(count.map { $0.formatted() } ?? "")
                .foregroundStyle(Palette.ink3)
                .frame(width: columns.count, alignment: .trailing)
        }
        .monospacedDigit()
    }

    /// One place up or down: the whole list's order, sent as one act.
    private func move<Item: Identifiable>(_ items: [Item], from index: Int, by step: Int) where Item.ID == String {
        let to = index + step
        guard items.indices.contains(index), items.indices.contains(to) else { return }
        var names = items.map(\.id)
        names.swapAt(index, to)
        let desk = navigator.desk.categoryDesk!
        if Item.self == Categories.Group.self {
            Task { _ = await desk.order(groups: names) }
        } else {
            Task { _ = await desk.order(categories: names) }
        }
    }
}

/// A name being typed for something: saved on Return or Save, and any refusal said beside the
/// field in a sentence, never an alert.
private struct NameField: View {
    let prompt: String
    let current: String
    let identifier: String
    let save: (String) async -> CategoryActed
    @State private var text = ""
    @State private var said: String?
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 8) {
                TextField(prompt, text: $text)
                    .textFieldStyle(.roundedBorder)
                    .focused($focused)
                    .onSubmit { Task { await commit() } }
                    .accessibilityIdentifier(identifier)
                if text != current {
                    Button("Save") { Task { await commit() } }
                        .buttonStyle(SmallButtonStyle())
                        .accessibilityIdentifier("\(identifier).save")
                }
            }
            if let said {
                Text(said)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.unfavourable)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("\(identifier).refused")
            }
        }
        .onAppear { text = current }
        .onChange(of: current) { _, now in
            text = now
            said = nil
        }
        .onChange(of: text) { said = nil }
    }

    private func commit() async {
        guard text != current else { return }
        switch await save(text) {
        case .saved, .undone: said = nil
        case .refused(let why, let words): said = CategoriesWords.refused(why, said: words)
        case .missing: said = CategoriesWords.missing
        case .failed: said = CategoriesWords.failed
        }
    }
}

/// A group named here: in the section given, or in one chosen, its id told to `done`.
private struct NewGroupForm: View {
    let categories: Categories
    /// The section it is made in, or nil to choose one.
    let section: String?
    let done: (String?) -> Void
    @Environment(Navigator.self) private var navigator
    @State private var chosenSection = "spending"

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("New Group")
                .font(.system(size: 13, weight: .semibold))
            if section == nil {
                Picker("Section", selection: $chosenSection) {
                    ForEach(categories.sections) { section in
                        Text(section.label).tag(section.key)
                    }
                }
                .pickerStyle(.menu)
                .fixedSize()
                .accessibilityIdentifier("categories.newGroup.section")
            }
            NameField(prompt: "Its name", current: "", identifier: "categories.newGroup.name") { label in
                let acted = await navigator.desk.categoryDesk.newGroup(in: section ?? chosenSection, label: label)
                if case .saved(_, let group) = acted { done(group) }
                return acted
            }
            .frame(width: 240)
            Text("A group is how the list reads, and changes no figure.")
                .font(.system(size: 11.5))
                .foregroundStyle(Palette.ink3)
                .fixedSize(horizontal: false, vertical: true)
                .frame(width: 240, alignment: .leading)
        }
        .padding(14)
    }
}

/// What a debug build was asked to do as Categories opens, each done once.
@MainActor
private enum DebugActs {
    static var newCategory = false
    static var remove = false
    static var start = false
}

/// A category made here: its name in the books, its section, and optionally a group made in
/// that section and how it reads. Its name told to `done` once it is made, nil if not; each
/// refusal is the engine's sentence beside the field it is about, never an alert.
private struct NewCategoryForm: View {
    let categories: Categories
    let done: (String?) -> Void
    @Environment(Navigator.self) private var navigator
    @State private var section = "spending"
    @State private var name = ""
    @State private var group = ""
    @State private var label = ""
    @State private var said: (field: CategoriesWords.NewCategoryField, text: String)?
    @FocusState private var naming: Bool

    private var desk: CategoryDesk { navigator.desk.categoryDesk }
    private var groups: [Categories.Group] {
        categories.sections.first { $0.key == section }?.groups.filter(\.made) ?? []
    }
    /// The root the engine tells of the section chosen, which leads the name.
    private var root: String? { categories.sections.first { $0.key == section }?.root }
    /// The name the category is made with: the root, then what was typed.
    private var named: String {
        guard let root else { return name }
        return CategoriesWords.newName(name, under: root)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("New category")
                .font(.system(size: 17, weight: .semibold))
                .foregroundStyle(Palette.ink)
                .accessibilityAddTraits(.isHeader)
                .padding(.bottom, 2)
            field("Section") {
                Picker("Section", selection: $section) {
                    ForEach(categories.sections) { section in
                        Text(section.label).tag(section.key)
                    }
                }
                .labelsHidden()
                .pickerStyle(.menu)
                .fixedSize()
                .accessibilityIdentifier("categories.newCategory.section")
            }
            field("Name", refused: .name) {
                HStack(spacing: 4) {
                    if let root {
                        // The section's root, which the name is under, fixed: a member types
                        // only what follows it.
                        Text("\(root):")
                            .foregroundStyle(Palette.ink2)
                            .fixedSize()
                            .accessibilityIdentifier("categories.newCategory.root")
                    }
                    TextField(CategoriesWords.namePrompt(section: section), text: $name)
                        .textFieldStyle(.roundedBorder)
                        .focused($naming)
                        .onSubmit { Task { await make() } }
                        .accessibilityIdentifier("categories.newCategory.name")
                }
            }
            field("Group", refused: .group) {
                Picker("Group", selection: $group) {
                    Text("No Group").tag("")
                    ForEach(groups) { made in
                        Text(made.label ?? "").tag(made.name ?? "")
                    }
                }
                .labelsHidden()
                .pickerStyle(.menu)
                .fixedSize()
                .disabled(groups.isEmpty)
                .accessibilityIdentifier("categories.newCategory.group")
            }
            field("Label", refused: .label) {
                TextField("As its name reads", text: $label)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { Task { await make() } }
                    .accessibilityIdentifier("categories.newCategory.label")
            }
            if let said, said.field == .form {
                Refused(text: said.text, identifier: "categories.newCategory.refused")
            }
            HStack(spacing: 8) {
                Spacer(minLength: 0)
                Button("Cancel") { done(nil) }
                    .buttonStyle(SecondaryButtonStyle())
                    .keyboardShortcut(.cancelAction)
                Button("Make Category") { Task { await make() } }
                    .buttonStyle(PrimaryButtonStyle())
                    .keyboardShortcut(.defaultAction)
                    .disabled(name.isEmpty || desk.isActing)
                    .accessibilityIdentifier("categories.newCategory.make")
            }
            .padding(.top, 8)
        }
        .font(.system(size: 13))
        .padding(20)
        .frame(width: 440, alignment: .leading)
        .background(Palette.surface)
        .onAppear {
            naming = true
            // A debug build asked to fill it in, and maybe make it.
            if let asked = StartScreen.categoriesNew {
                section = asked.section
                name = asked.name
                label = asked.label
                if !asked.name.isEmpty { Task { await make() } }
            }
        }
        .onChange(of: section) {
            group = ""
            said = nil
        }
        .onChange(of: name) { if said?.field == .name || said?.field == .form { said = nil } }
        .onChange(of: group) { if said?.field == .group { said = nil } }
        .onChange(of: label) { if said?.field == .label { said = nil } }
    }

    /// One field: its name over what sets it, and under it what the engine said of it.
    private func field<Control: View>(
        _ title: String, refused: CategoriesWords.NewCategoryField? = nil, @ViewBuilder control: () -> Control
    ) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .center, spacing: 10) {
                Text(title)
                    .font(.system(size: 12.5))
                    .foregroundStyle(Palette.ink2)
                    .lineLimit(1)
                    .frame(width: 128, alignment: .leading)
                control()
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            if let refused, let said, said.field == refused {
                Refused(text: said.text, identifier: "categories.newCategory.refused")
                    .padding(.leading, 138)
            }
        }
    }

    private func make() async {
        guard !name.isEmpty, !desk.isActing else { return }
        let made = named
        switch await desk.newCategory(made, in: section, group: group, label: label) {
        case .saved, .undone:
            said = nil
            done(made)
        case .refused(let why, let words):
            said = (CategoriesWords.field(of: why), CategoriesWords.refused(why, said: words))
        case .missing: said = (.form, CategoriesWords.missing)
        case .failed: said = (.form, CategoriesWords.failed)
        }
    }
}

/// A refusal in the engine's words, under what it is about.
private struct Refused: View {
    let text: String
    let identifier: String

    var body: some View {
        Text(text)
            .font(.system(size: 12))
            .foregroundStyle(Palette.unfavourable)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier(identifier)
    }
}

/// Over the list, what was just done that the list no longer shows, with its Undo; any
/// refusal of the Undo said beside it.
private struct NoticeLine: View {
    @Binding var notice: CategoriesNotice?
    let open: (String) -> Void
    @Environment(Navigator.self) private var navigator
    @State private var said: String?

    var body: some View {
        if let shown = notice {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 10) {
                    Image(systemName: "checkmark.circle")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .accessibilityHidden(true)
                    Text(shown.text)
                        .font(.system(size: 13))
                        .foregroundStyle(Palette.ink)
                        .lineLimit(1)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityIdentifier("categories.notice.text")
                    if let token = shown.act {
                        Button("Undo") { Task { await undo(token, shown) } }
                            .buttonStyle(SmallButtonStyle())
                            .disabled(navigator.desk.categoryDesk.isActing)
                            .help("Take this back")
                            .accessibilityIdentifier("categories.notice.undo")
                    }
                    Button {
                        notice = nil
                    } label: {
                        Image(systemName: "xmark")
                            .font(.system(size: 9.5, weight: .semibold))
                            .foregroundStyle(Palette.ink3)
                            .frame(width: 18, height: 18)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("Close")
                    .accessibilityLabel("Close")
                }
                if let said {
                    Refused(text: said, identifier: "categories.notice.refused")
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background(RoundedRectangle(cornerRadius: 8).fill(Palette.sunk))
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("categories.notice")
        }
    }

    private func undo(_ token: String, _ shown: CategoriesNotice) async {
        switch await navigator.desk.categoryDesk.undo(token) {
        case .saved, .undone:
            said = nil
            notice = nil
            if let name = shown.reopen { open(name) }
        case .refused(let why, let words): said = CategoriesWords.refused(why, said: words)
        case .missing: said = CategoriesWords.missing
        case .failed: said = CategoriesWords.failed
        }
    }
}

/// Start from a set, over Categories: the chooser the first run draws too, and Start, which
/// starts the household's categories from the way picked as one act, its Undo told back.
private struct StartFromSet: View {
    let model: ScreenModel<Starters>
    /// The way a debug build asked to open on.
    let way: String?
    /// The notice of what started, with its Undo, or nil where nothing did.
    let done: (CategoriesNotice?) -> Void
    @Environment(Navigator.self) private var navigator
    @State private var selection: String?
    @State private var said: String?

    private var desk: CategoryDesk { navigator.desk.categoryDesk }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Start from a set")
                .font(.system(size: 17, weight: .semibold))
                .foregroundStyle(Palette.ink)
                .accessibilityAddTraits(.isHeader)
            if let starters = model.content {
                StarterChooser(starters: starters, selection: $selection)
            } else {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("Working out the books").foregroundStyle(Palette.ink2)
                }
                .frame(maxWidth: .infinity, minHeight: 200)
            }
            if let said {
                Refused(text: said, identifier: "starters.refused")
            }
            HStack(spacing: 8) {
                Spacer(minLength: 0)
                Button("Cancel") { done(nil) }
                    .buttonStyle(SecondaryButtonStyle())
                    .keyboardShortcut(.cancelAction)
                Button("Start") { Task { await start() } }
                    .buttonStyle(PrimaryButtonStyle())
                    .keyboardShortcut(.defaultAction)
                    .disabled(!startable || desk.isActing)
                    .accessibilityIdentifier("starters.start")
            }
        }
        .font(.system(size: 13))
        .padding(20)
        .frame(width: 660, alignment: .leading)
        .background(Palette.surface)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("starters.sheet")
        .task {
            if let way { selection = way }
            await model.refresh()
            // A debug build asked to start from a way, as a person would, whatever is offered.
            if let way, StartScreen.categoriesStart?.ask == false, !DebugActs.start {
                DebugActs.start = true
                await start(way)
            }
        }
        .onChange(of: selection) { said = nil }
    }

    /// Whether Start may be pressed: a way the engine offers is picked, while nobody has chosen.
    private var startable: Bool {
        guard let starters = model.content, let selection, let way = starters.way(selection) else { return false }
        return starters.chosen == nil && way.offered
    }

    private func start(_ forced: String? = nil) async {
        guard let key = forced ?? selection else { return }
        switch await desk.start(from: key) {
        case .saved(let act, _):
            said = nil
            let text = model.content?.way(key).map(CategoriesWords.started) ?? CategoriesWords.started(key)
            done(CategoriesNotice(text: text, act: act, reopen: nil, at: desk.saved))
        case .undone: done(nil)
        case .refused(let why, let words): said = CategoriesWords.refused(why, said: words)
        case .missing: said = CategoriesWords.missing
        case .failed: said = CategoriesWords.failed
        }
    }
}

/// A heading inside an editor, and what it says beside it in grey.
private struct EditorHead: View {
    let title: String
    var aside: String?

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            Text(title)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.ink2)
                .accessibilityAddTraits(.isHeader)
            Spacer(minLength: 8)
            if let aside {
                Text(aside)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .lineLimit(1)
            }
        }
        .padding(.top, 18)
        .padding(.bottom, 6)
    }
}

/// One field of an editor: its name on the left, what sets it on the right.
private struct EditorField<Control: View>: View {
    let label: String
    @ViewBuilder let control: Control

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            Text(label)
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
                .frame(width: 112, alignment: .leading)
            control
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, 5)
    }
}

/// One category beside the list: its month, its usual month and rows, and how it reads, which
/// may be changed: its name, its group, its place, and whether it hides when unused. Below,
/// twelve months of it, what hearth has learned to suggest as it, and what has been done to it.
private struct CategoryEditor: View {
    let categories: Categories
    let category: Categories.Category
    let section: Categories.Section
    let group: Categories.Group
    let choose: (Chosen?) -> Void
    /// Told once it is removed, with the token its Undo takes.
    let removed: (Categories.Category, String?) -> Void
    let close: () -> Void
    @Environment(Navigator.self) private var navigator
    @State private var naming = false
    @State private var said: String?
    /// What the engine said of a removal it would not make.
    @State private var removeSaid: String?
    /// What the engine said of a kind it would not set, under "Counts as".
    @State private var kindSaid: String?
    /// A rule asked to be forgotten, waiting on the one explanation before the first forget.
    @State private var forgetting: String?
    /// Whether this Mac has said what forgetting does, before the first forget.
    @AppStorage("categories.forgetExplained") private var forgetExplained = false
    /// The category chosen to merge this one into, waiting on Merge or Keep Them Apart.
    @State private var merging: String?
    /// What the engine said of a merge it would not make.
    @State private var mergeSaid: String?

    private var desk: CategoryDesk { navigator.desk.categoryDesk }

    var body: some View {
        InspectorShell(
            eyebrow: CategoriesWords.eyebrow(category, in: group, section: section),
            title: category.label,
            figure: Figures.exact(category.amount, currency: categories.currency),
            sub: CategoriesWords.sub(category, in: categories),
            identifiers: .init(title: "categories.inspector.title", figure: "categories.inspector.figure"),
            close: close
        ) {
            if category.history.isEmpty {
                Text(CategoriesWords.becomesTheHouseholds)
                    .font(.system(size: 11.5))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 12)
            }
            if let aside = category.mergeAside {
                MergeNote(title: "Merge set aside", says: aside.says, warns: true)
                    .accessibilityIdentifier("categories.inspector.mergeAside")
            }
            if let merged = CategoriesWords.mergedInto(category) {
                MergeNote(title: merged, says: CategoriesWords.stays(category), warns: false)
                    .accessibilityIdentifier("categories.inspector.mergedInto")
            }
            if let includes = CategoriesWords.includes(category) {
                Text(includes)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink2)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 12)
                    .accessibilityIdentifier("categories.inspector.includes")
            }
            // Which of the bank's own categories the household's map sends here, in the
            // engine's words, as one list however many there are.
            if let bank = CategoriesWords.bank(category) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(CategoriesWords.fromTheBank)
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(Palette.ink2)
                    Text(bank)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("categories.inspector.bank")
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 8).fill(Palette.sunk))
                .padding(.top, 12)
                .accessibilityElement(children: .combine)
            }
            EditorHead(title: "Name")
            NameField(prompt: category.guessedLabel, current: category.label, identifier: "categories.inspector.name") { label in
                await desk.label(category.name, label)
            }
            if category.label != category.guessedLabel {
                Button("Use \u{201C}\(category.guessedLabel)\u{201D}, as its name reads") {
                    Task { report(await desk.label(category.name, nil)) }
                }
                .buttonStyle(LinkButtonStyle())
                .padding(.top, 6)
                .accessibilityIdentifier("categories.inspector.ownName")
            }
            EditorHead(title: "How it counts")
            EditorField(label: "Counts as") { kindMenu }
            if let set = CategoriesWords.kindSet(category) {
                Text(set)
                    .font(.system(size: 11.5))
                    .foregroundStyle(Palette.ink3)
                    .padding(.leading, 122)
                    .accessibilityIdentifier("categories.inspector.kindSet")
            }
            if let kindSaid {
                Text(kindSaid)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.unfavourable)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 122)
                    .padding(.top, 2)
                    .accessibilityIdentifier("categories.inspector.kindRefused")
            }
            EditorField(label: "Merge into") { mergeMenu }
            // Before a merge, what it does, in the engine's words; then Merge or not.
            if let name = merging, let into = categories.category(name) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(CategoriesWords.mergeAsked(category, into: into))
                        .font(.system(size: 12.5, weight: .semibold))
                        .foregroundStyle(Palette.ink)
                    if let notice = categories.mergeNotice {
                        Text(notice)
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink2)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("categories.inspector.mergeNotice")
                    }
                    HStack(spacing: 6) {
                        Button("Merge") { merge(into: name) }
                            .accessibilityIdentifier("categories.inspector.mergeConfirm")
                        Button("Keep Them Apart") { merging = nil }
                    }
                    .buttonStyle(SmallButtonStyle())
                    .disabled(desk.isActing)
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 8).fill(Palette.sunk))
                .padding(.top, 4)
            }
            if let mergeSaid {
                Text(mergeSaid)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.unfavourable)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 122)
                    .padding(.top, 2)
                    .accessibilityIdentifier("categories.inspector.mergeRefused")
            }
            EditorHead(title: "How it reads")
            EditorField(label: "Group") { groupMenu }
            EditorField(label: "Hide when unused") {
                Toggle(
                    "",
                    isOn: Binding(
                        get: { category.hides },
                        set: { hide in Task { report(await desk.hide(category.name, hide)) } })
                )
                .toggleStyle(.switch)
                .controlSize(.small)
                .labelsHidden()
                .help("It leaves the list, and the choices in Review, in months nothing books to it.")
                .accessibilityIdentifier("categories.inspector.hide")
            }
            EditorField(label: "Order") {
                HStack(spacing: 6) {
                    Button("Move Up") { move(by: -1) }
                        .disabled(index == 0)
                    Button("Move Down") { move(by: 1) }
                        .disabled(index == group.categories.count - 1)
                }
                .buttonStyle(SmallButtonStyle())
            }
            if let said {
                Text(said)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.unfavourable)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 4)
                    .accessibilityIdentifier("categories.inspector.said")
            }
            // A category a member made may be removed while none of the viewer's rows book to
            // it; the engine decides, and says why not.
            if category.made == true {
                EditorField(label: "Made in hearth") {
                    Button("Remove") { remove() }
                        .buttonStyle(SmallButtonStyle())
                        .disabled(desk.isActing)
                        .help("Take it out of the list; Undo gives it back.")
                        .accessibilityIdentifier("categories.inspector.remove")
                }
                if let removeSaid {
                    Text(removeSaid)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.unfavourable)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.leading, 122)
                        .padding(.top, 2)
                        .accessibilityIdentifier("categories.inspector.removeRefused")
                }
            }
            // What was done to it, newest first, beside the fields it was done with, so the
            // Undo of an act is where the act was made.
            if !category.history.isEmpty {
                EditorHead(title: "History")
                // By place: two acts alike in every word told, as two renames to one name in
                // one minute both taken back, are still two.
                ForEach(Array(category.history.reversed().enumerated()), id: \.offset) { _, act in
                    HistoryLine(act: act, asOf: categories.asOf) { token in
                        Task { report(await desk.undo(token)) }
                    }
                }
            }
            EditorHead(title: "Twelve months", aside: category.usual == nil ? nil : "Dashed: usual month")
            MonthBars(months: category.months, usual: category.usual, columns: categories.columns)
            EditorHead(title: "Rules", aside: "Suggestions, never bookings")
            if category.rules.isEmpty {
                Text("No rules yet. hearth learns one when a merchant is booked the same way.")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(Array(category.rules.enumerated()), id: \.offset) { _, rule in
                VStack(alignment: .leading, spacing: 6) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(rule.says)
                                .font(.system(size: 12.5))
                                .foregroundStyle(rule.suggested ? Palette.ink : Palette.ink2)
                                .fixedSize(horizontal: false, vertical: true)
                            if let on = CategoriesWords.learnedOn(rule) {
                                Text(on)
                                    .font(.system(size: 11.5))
                                    .foregroundStyle(Palette.ink3)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityElement(children: .combine)
                        .accessibilityIdentifier("categories.inspector.rule")
                        if let token = rule.forget {
                            Button("Forget") { forget(token) }
                                .buttonStyle(SmallButtonStyle())
                                .help(CategoriesWords.forgetExplained)
                                .accessibilityIdentifier("categories.inspector.forget")
                        }
                    }
                    // Before the first forget on this Mac, what it does, once.
                    if let token = rule.forget, forgetting == token {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(CategoriesWords.forgetExplained)
                                .font(.system(size: 12))
                                .foregroundStyle(Palette.ink2)
                                .fixedSize(horizontal: false, vertical: true)
                                .accessibilityIdentifier("categories.inspector.forgetExplained")
                            HStack(spacing: 6) {
                                Button("Forget It") {
                                    forgetExplained = true
                                    forgetting = nil
                                    forget(token)
                                }
                                .accessibilityIdentifier("categories.inspector.forgetConfirm")
                                Button("Keep It") { forgetting = nil }
                            }
                            .buttonStyle(SmallButtonStyle())
                        }
                        .padding(10)
                        .background(RoundedRectangle(cornerRadius: 8).fill(Palette.sunk))
                    }
                }
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
            }
            if let rows = rows {
                Button("Show in Transactions") {
                    navigator.show(rows, from: categories.period.from, to: categories.period.to)
                }
                .buttonStyle(LinkButtonStyle())
                .padding(.top, 14)
                .accessibilityIdentifier("categories.inspector.transactions")
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("categories.inspector")
        .onAppear {
            // A debug build asked to show what a merge asks before it is made.
            if let merge = StartScreen.categoriesMerge, merge.ask, merge.category == category.label {
                merging = categories.sections.flatMap(\.categories).first { $0.label == merge.into }?.name
            }
            // A debug build asked to remove it, as a person would.
            if StartScreen.categoriesRemove == category.label, !DebugActs.remove {
                DebugActs.remove = true
                remove()
            }
        }
    }

    /// Removes it; once it is, the list no longer holds it and says so over the list, with Undo.
    private func remove() {
        Task {
            switch await desk.remove(category.name) {
            case .saved(let act, _):
                removeSaid = nil
                removed(category, act)
            case .undone: removeSaid = nil
            case .refused(let why, let words): removeSaid = CategoriesWords.refused(why, said: words)
            case .missing: removeSaid = CategoriesWords.missing
            case .failed: removeSaid = CategoriesWords.failed
            }
        }
    }

    private var rows: JournalFilter.StatementRows? {
        categories.journal(category.leads?["amount"]).map {
            JournalFilter.StatementRows(label: category.label, categories: [category.name], ask: $0)
        }
    }

    private var index: Int { group.categories.firstIndex(where: { $0.id == category.id }) ?? 0 }

    /// The groups a category may be put in: one made in its section, no group, or its guess.
    private var groupMenu: some View {
        Menu {
            ForEach(section.groups.filter(\.made)) { made in
                Button(made.label ?? "") { put(in: made.name) }
            }
            Button("No Group") { put(in: "") }
            Divider()
            Button("Where Its Name Places It") { put(in: nil) }
            Divider()
            Button("New Group\u{2026}") { naming = true }
        } label: {
            PillLabel(text: CategoriesWords.group(group))
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityLabel("Group")
        .accessibilityValue(CategoriesWords.group(group))
        .accessibilityIdentifier("categories.inspector.group")
        .popover(isPresented: $naming, arrowEdge: .bottom) {
            NewGroupForm(categories: categories, section: section.key) { made in
                naming = false
                if let made { put(in: made) }
            }
        }
    }

    /// How it counts: each kind its root takes, or as its name says. A change moves money
    /// between spending, tax and not spending on every screen, once the books are worked out.
    private var kindMenu: some View {
        Menu {
            ForEach(Array(categories.kinds(for: category.name).enumerated()), id: \.offset) { _, choice in
                Button(choice.label) { setKind(choice.kind) }
            }
            Divider()
            Button("As Its Name Says") { setKind(nil) }
                .disabled(category.kindSet == false)
        } label: {
            PillLabel(text: category.kindLabel)
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .disabled(categories.kinds(for: category.name).isEmpty)
        .accessibilityLabel("Counts as")
        .accessibilityValue(category.kindLabel)
        .accessibilityIdentifier("categories.inspector.kind")
    }

    /// What it may be merged into: every other category under its root, its own section first.
    private var mergeMenu: some View {
        let targets = categories.mergeTargets(for: category.name)
        return Menu {
            ForEach(Array(targets.enumerated()), id: \.offset) { _, found in
                Section(found.section.label) {
                    ForEach(found.categories) { into in
                        Button(into.label) {
                            mergeSaid = nil
                            merging = into.name
                        }
                    }
                }
            }
        } label: {
            PillLabel(text: chosenMerge)
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .disabled(targets.isEmpty)
        .help("Its transactions become the other category's, each one the other can take.")
        .accessibilityLabel("Merge into")
        .accessibilityValue(chosenMerge)
        .accessibilityIdentifier("categories.inspector.merge")
    }

    /// What Merge into reads: the category chosen while Merge waits, else where it went.
    private var chosenMerge: String {
        if let name = merging, let into = categories.category(name) { return into.label }
        return CategoriesWords.mergeChoice(category)
    }

    /// Merges it, then shows where it went: what it was merged into, with its Undo.
    private func merge(into name: String) {
        Task {
            let acted = await desk.merge(category.name, into: name)
            merging = nil
            switch acted {
            case .saved, .undone:
                mergeSaid = nil
                choose(.category(name))
            case .refused(let why, let words): mergeSaid = CategoriesWords.refused(why, said: words)
            case .missing: mergeSaid = CategoriesWords.missing
            case .failed: mergeSaid = CategoriesWords.failed
            }
        }
    }

    private func setKind(_ kind: String?) {
        Task {
            let acted = await desk.setKind(category.name, kind)
            switch acted {
            case .saved, .undone: kindSaid = nil
            case .refused(let why, let words): kindSaid = CategoriesWords.refused(why, said: words)
            case .missing: kindSaid = CategoriesWords.missing
            case .failed: kindSaid = CategoriesWords.failed
            }
        }
    }

    /// Forgets a rule, after saying once on this Mac what that does.
    private func forget(_ token: String) {
        guard forgetExplained else {
            forgetting = token
            return
        }
        Task { report(await desk.forget(rule: token)) }
    }

    private func put(in group: String?) {
        Task { report(await desk.group(category.name, in: group)) }
    }

    private func move(by step: Int) {
        let to = index + step
        guard group.categories.indices.contains(to) else { return }
        var names = group.categories.map(\.name)
        names.swapAt(index, to)
        Task { report(await desk.order(categories: names)) }
    }

    private func report(_ acted: CategoryActed) {
        switch acted {
        case .saved, .undone: said = nil
        case .refused(let why, let words): said = CategoriesWords.refused(why, said: words)
        case .missing: said = CategoriesWords.missing
        case .failed: said = CategoriesWords.failed
        }
    }
}

/// The rules of the viewer's own owner sets hearth was told to forget, each with Undo where
/// the viewer did it.
private struct ForgottenRules: View {
    let rules: [Categories.Forgotten]
    let asOf: Day
    @Environment(Navigator.self) private var navigator
    @State private var said: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHead(title: "Forgotten", sub: "hearth learns these again from what is decided next")
            VStack(spacing: 0) {
                ForEach(Array(rules.enumerated()), id: \.offset) { _, rule in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(CategoriesWords.forgotten(rule, asOf: asOf))
                                .font(.system(size: 13))
                                .foregroundStyle(Palette.ink)
                            if !rule.on.isEmpty {
                                Text("Learned on " + rule.on.map(\.name).formatted(.list(type: .and)))
                                    .font(.system(size: 11.5))
                                    .foregroundStyle(Palette.ink3)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        if let token = rule.act {
                            Button("Undo") {
                                Task {
                                    switch await navigator.desk.categoryDesk.undo(token) {
                                    case .saved, .undone: said = nil
                                    case .refused(let why, let words): said = CategoriesWords.refused(why, said: words)
                                    case .missing: said = CategoriesWords.missing
                                    case .failed: said = CategoriesWords.failed
                                    }
                                }
                            }
                            .buttonStyle(SmallButtonStyle())
                            .help("Learn it again from what was decided so far")
                            .accessibilityIdentifier("categories.forgotten.undo")
                        }
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 8)
                    .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
                    .accessibilityElement(children: .contain)
                    .accessibilityIdentifier("categories.forgotten")
                }
            }
            if let said {
                Text(said)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.unfavourable)
            }
        }
    }
}

/// Over a category's editor, what a merge did to it: where it went and what of it stays, or
/// that the books set its merge aside, and why.
private struct MergeNote: View {
    let title: String
    let says: String?
    let warns: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label {
                Text(title)
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(warns ? Palette.unfavourable : Palette.ink)
            } icon: {
                Image(systemName: warns ? "exclamationmark.triangle" : "arrow.triangle.merge")
                    .font(.system(size: 11))
                    .foregroundStyle(warns ? Palette.unfavourable : Palette.ink3)
            }
            if let says {
                Text(says)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink2)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Palette.sunk))
        .padding(.top, 12)
        .accessibilityElement(children: .combine)
    }
}

/// The face of a pop-up in an editor: what it is set to, and the up and down chevron.
private struct PillLabel: View {
    let text: String

    var body: some View {
        HStack(spacing: 6) {
            Text(text)
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink)
                .lineLimit(1)
            Image(systemName: "chevron.up.chevron.down")
                .font(.system(size: 8, weight: .semibold))
                .foregroundStyle(Palette.ink3)
        }
        .padding(.leading, 8)
        .padding(.trailing, 6)
        .frame(height: 24)
        .background(RoundedRectangle(cornerRadius: 6).fill(Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Palette.lineStrong, lineWidth: 1))
        .contentShape(RoundedRectangle(cornerRadius: 6))
    }
}

/// One act of a category's history: what was done, by whom and when, whether it was taken
/// back, and Undo for the viewer's own that stand.
private struct HistoryLine: View {
    let act: Categories.Act
    let asOf: Day
    let undo: (String) -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            VStack(alignment: .leading, spacing: 2) {
                Text(act.says)
                    .font(.system(size: 12.5))
                    .foregroundStyle(act.undone ? Palette.ink3 : Palette.ink)
                    .strikethrough(act.undone, color: Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
                Text(CategoriesWords.by(act, asOf: asOf) + (act.undone ? ", taken back" : ""))
                    .font(.system(size: 11.5))
                    .foregroundStyle(Palette.ink3)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if let token = act.act {
                Button("Undo") { undo(token) }
                    .buttonStyle(SmallButtonStyle())
                    .help("Take this back")
                    .accessibilityIdentifier("categories.inspector.undo")
            }
        }
        .padding(.vertical, 7)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
    }
}

/// Twelve months of a category as bars, the month asked drawn as so far, and its usual month
/// dashed across them.
private struct MonthBars: View {
    let months: [Money]
    let usual: Money?
    let columns: [Categories.Column]

    private func value(_ money: Money) -> CGFloat {
        CGFloat(NSDecimalNumber(decimal: money.amount).doubleValue)
    }

    var body: some View {
        let values = months.map(value)
        let top = max(values.max() ?? 0, usual.map(value) ?? 0, 1) * 1.1
        let height: CGFloat = 72
        VStack(spacing: 4) {
            GeometryReader { proxy in
                let slot = proxy.size.width / CGFloat(max(values.count, 1))
                ZStack(alignment: .bottomLeading) {
                    ForEach(Array(values.enumerated()), id: \.offset) { index, amount in
                        let partial = columns.indices.contains(index) && columns[index].partial
                        RoundedRectangle(cornerRadius: 1.5)
                            .fill(partial ? Palette.dataBarPale : Palette.dataBar)
                            .overlay {
                                if partial {
                                    RoundedRectangle(cornerRadius: 1.5)
                                        .strokeBorder(Palette.dataBar, style: StrokeStyle(lineWidth: 1, dash: [2, 2]))
                                }
                            }
                            .frame(width: slot * 0.64, height: max(amount > 0 ? 1 : 0, height * amount / top))
                            .offset(x: slot * CGFloat(index) + slot * 0.18)
                    }
                    if let usual {
                        Path { path in
                            let y = height - height * value(usual) / top
                            path.move(to: CGPoint(x: 0, y: y))
                            path.addLine(to: CGPoint(x: proxy.size.width, y: y))
                        }
                        .stroke(Palette.ink2, style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
                    }
                }
            }
            .frame(height: height)
            HStack(spacing: 0) {
                ForEach(columns) { column in
                    Text(FrameWords.monthName(column.from).prefix(1))
                        .font(.system(size: 10.5))
                        .foregroundStyle(Palette.ink3)
                        .frame(maxWidth: .infinity)
                }
            }
        }
        .accessibilityElement()
        .accessibilityLabel("Twelve months of it")
        .accessibilityIdentifier("categories.inspector.months")
    }
}

/// One group beside the list: what its categories come to, and how it reads, which may be
/// changed where it is a group a member made or a branch: its name, and its place.
private struct GroupEditor: View {
    let categories: Categories
    let section: Categories.Section
    let group: Categories.Group
    let choose: (Chosen?) -> Void
    let close: () -> Void
    @Environment(Navigator.self) private var navigator
    @State private var said: String?

    private var desk: CategoryDesk { navigator.desk.categoryDesk }
    private var named: [Categories.Group] { section.groups.filter { $0.name != nil } }
    private var index: Int? { named.firstIndex(where: { $0.id == group.id }) }

    var body: some View {
        InspectorShell(
            eyebrow: group.made ? "Group in \(section.label)" : group.name == nil ? section.label : "Branch in \(section.label)",
            title: CategoriesWords.group(group),
            figure: Figures.exact(group.amount, currency: categories.currency),
            sub: CategoriesWords.groupSub(group, in: categories),
            identifiers: .init(title: "categories.inspector.title", figure: "categories.inspector.figure"),
            close: close
        ) {
            if let name = group.name {
                EditorHead(title: "Name")
                NameField(prompt: "Its name", current: group.label ?? "", identifier: "categories.inspector.groupName") { label in
                    await desk.label(group: name, label)
                }
                if group.isBranch {
                    Text("Its categories are here as the ledger names them; a name given here is how it reads.")
                        .font(.system(size: 11.5))
                        .foregroundStyle(Palette.ink3)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 6)
                    Button("Use the ledger's name") {
                        Task { report(await desk.label(group: name, nil)) }
                    }
                    .buttonStyle(LinkButtonStyle())
                    .padding(.top, 6)
                }
                if let index {
                    EditorHead(title: "Order")
                    HStack(spacing: 6) {
                        Button("Move Up") { move(index, by: -1) }
                            .disabled(index == 0)
                        Button("Move Down") { move(index, by: 1) }
                            .disabled(index == named.count - 1)
                    }
                    .buttonStyle(SmallButtonStyle())
                }
                if let said {
                    Text(said)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.unfavourable)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 4)
                }
            }
            EditorHead(title: "What makes up this number")
            ForEach(group.categories) { category in
                Button {
                    choose(.category(category.name))
                } label: {
                    HStack {
                        Text(category.label).lineLimit(1)
                        Spacer(minLength: 8)
                        Text(Figures.exact(category.amount, currency: categories.currency)).monospacedDigit()
                    }
                    .font(.system(size: 12.5))
                    .padding(.horizontal, -6)
                    .rowStyle()
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            HStack {
                Text("Total").lineLimit(1)
                Spacer(minLength: 8)
                Text(Figures.exact(group.amount, currency: categories.currency)).monospacedDigit()
            }
            .font(.system(size: 12.5))
            .padding(.horizontal, -6)
            .rowStyle(.total)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("categories.inspector")
    }

    private func move(_ index: Int, by step: Int) {
        let to = index + step
        guard named.indices.contains(to) else { return }
        var names = named.compactMap(\.name)
        names.swapAt(index, to)
        Task { report(await desk.order(groups: names)) }
    }

    private func report(_ acted: CategoryActed) {
        switch acted {
        case .saved, .undone: said = nil
        case .refused(let why, let words): said = CategoriesWords.refused(why, said: words)
        case .missing: said = CategoriesWords.missing
        case .failed: said = CategoriesWords.failed
        }
    }
}
