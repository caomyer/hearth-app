import AppKit
import HearthKit
import SwiftUI

/// Statements: the books read the way a business reads its own, over the parts of the
/// household the viewer may see in full. Four tabs: this period against the same days a year
/// before, the income statement, the balance sheet, and every year the books hold. Every
/// figure that adds up rows opens the journal onto exactly those rows; every account opens its
/// page. The period and how holdings are valued are chosen here, for every tab at once.
struct StatementsView: View {
    let model: StatementsModel
    @State private var openedStart = false
    /// Whether tax is counted as spending, as the person chose; off unless they turn it on.
    @AppStorage(TaxInSpending.key) private var withTax = false

    var body: some View {
        ScreenFrame {
            ScopeBar(whose: .narrows(told), valuation: valuation, say: say) {
                ReportsPeriod(model: model)
            }
        } content: {
            VStack(alignment: .leading, spacing: 0) {
                // One sub-navigation over the four, the tab's own lines beneath it.
                StatementsHead(model: model)
                    .padding(.horizontal, FrameMetrics.margin)
                    .padding(.top, FrameMetrics.top)
                    .padding(.bottom, model.tab == .summary ? 0 : 10)
                tab
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
        }
        // Year by year says which whole years there are to choose, on every tab.
        .task { await model.years.watch() }
        .task(id: model.tab) { await watch(model.tab) }
        .onAppear {
            guard !openedStart else { return }
            openedStart = true
            if let tab = StartScreen.statementsTab { model.tab = tab }
            Task {
                if let year = StartScreen.statementsYear { await model.choose(.year(year)) }
                if let valuation = StartScreen.statementsValuation { await model.choose(valuation) }
                if let columns = StartScreen.statementsColumns { await model.choose(columns) }
            }
        }
    }

    /// Market value or Cost, for every tab whose figures it changes: the income statement's
    /// are never valued, so there it stands greyed.
    private var valuation: ValuationSlot {
        guard model.tab != .incomeStatement else { return .greyed }
        let atCost = Binding(
            get: { model.valuation == .cost },
            set: { cost in Task { await model.choose(cost ? Valuation.cost : .market) } })
        return .live(atCost: atCost, identifier: "statements.valuation")
    }

    /// Whose money the tab in front is of, as its answer says, else any tab's.
    private var told: WhoseTold? {
        let tabs: [WhoseTold?] = [
            model.summary.content?.whose, model.incomeStatement.content?.whose,
            model.balanceSheet.content?.whose, model.years.content?.whose,
        ]
        let front: WhoseTold? =
            switch model.tab {
            case .summary: tabs[0]
            case .incomeStatement: tabs[1]
            case .balanceSheet: tabs[2]
            case .years: tabs[3]
            }
        return front ?? tabs.compactMap { $0 }.first
    }

    /// The days the tab in front reads, as the engine answered them.
    private var say: String? {
        switch model.tab {
        case .summary:
            return model.summary.content.map { Figures.span(from: $0.period.from, to: $0.period.to) }
        case .incomeStatement:
            return model.incomeStatement.content.map { Figures.span(from: $0.period.from, to: $0.period.to) }
        case .balanceSheet:
            return model.balanceSheet.content.map { sheet in
                let from = Figures.day(sheet.period.from, asOf: sheet.period.to)
                return "\(from) and \(Figures.date(sheet.period.to))"
            }
        case .years:
            return "Each year, Jan 1 to Dec 31"
        }
    }

    private func watch(_ tab: StatementsModel.Tab) async {
        switch tab {
        case .summary: await model.summary.watch()
        case .incomeStatement: await model.incomeStatement.watch()
        case .balanceSheet: await model.balanceSheet.watch()
        case .years: break
        }
    }

    @ViewBuilder
    private var tab: some View {
        switch model.tab {
        case .summary:
            Answered(model: model.summary, loading: "statements.loading") { SummaryTab(summary: $0, withTax: withTax) }
        case .incomeStatement:
            Answered(model: model.incomeStatement, loading: "statements.loading") { IncomeTab(statement: $0, withTax: withTax) }
        case .balanceSheet:
            Answered(model: model.balanceSheet, loading: "statements.loading") { SheetTab(sheet: $0) }
        case .years:
            Answered(model: model.years, loading: "statements.loading") { YearsTab(years: $0, withTax: withTax) }
        }
    }
}

/// Where the app keeps whether tax is counted as spending: one choice, remembered across
/// launches, for Statements and the Overview alike. The engine never hears it; it sends every
/// figure that changes with it both ways.
enum TaxInSpending {
    static let key = "spending.includesTax"
}

/// The page's title, its tabs, and what every tab is asked for.
private struct StatementsHead: View {
    let model: StatementsModel
    @AppStorage(TaxInSpending.key) private var withTax = false
    @Environment(Navigator.self) private var navigator

    /// The engine's own day, never the Mac's: "2026 so far" is the books' year.
    private var asOf: Day? { model.asOf }

    var body: some View {
        // The tabs, and what one tab alone is asked for at the right, or under them where the
        // window is too narrow for both, so the head is never wider than the narrowest window;
        // the period and the valuation every tab reads are the scope bar's.
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .center, spacing: 12) {
                tabs
                Spacer(minLength: 12)
                choices
            }
            VStack(alignment: .leading, spacing: 10) {
                tabs
                HStack(spacing: 12) { choices }
            }
        }
    }

    private var tabs: some View {
        Picker("Statement", selection: tab) {
            ForEach(StatementsModel.Tab.allCases) { tab in
                Text(tab.title).tag(tab)
            }
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .controlSize(.small)
        .fixedSize()
        .accessibilityIdentifier("statements.tabs")
    }

    @ViewBuilder
    private var choices: some View {
        if model.tab == .incomeStatement {
            Picker("Columns", selection: columns) {
                Text("Month").tag(Columns.month)
                Text("Quarter").tag(Columns.quarter)
                Text("Year").tag(Columns.year)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .fixedSize()
            .accessibilityIdentifier("statements.columns")
        }
        // Only where the books hold tax, and on the tabs whose figures it changes.
        if model.taxed, model.tab != .balanceSheet {
            Toggle("Include tax in spending", isOn: $withTax)
                .toggleStyle(.checkbox)
                .fixedSize()
                .help("Count tax as spending in every figure here and on the Overview")
                .accessibilityIdentifier("statements.withTax")
        }
    }

    private var tab: Binding<StatementsModel.Tab> {
        // Through the window's navigation, so Back returns to the tab before.
        Binding(get: { model.tab }, set: { navigator.show($0) })
    }

    private var columns: Binding<Columns> {
        Binding(get: { model.columns }, set: { chosen in Task { await model.choose(chosen) } })
    }
}

/// The period every tab but Year by year reads, in the scope bar: greyed on Year by year,
/// which is every year the books hold.
private struct ReportsPeriod: View {
    let model: StatementsModel

    var body: some View {
        if model.tab == .years {
            ScopeGreyed(symbol: "calendar", text: "Every year")
                .help("Year by year is every year the books hold.")
                .accessibilityIdentifier("statements.period")
        } else if let asOf = model.asOf {
            ScopeMenu(symbol: "calendar", text: model.period.label(asOf: asOf), identifier: "statements.period") {
                Picker("Period", selection: period) {
                    ForEach(model.periods, id: \.self) { period in
                        Text(period.label(asOf: asOf)).tag(period)
                    }
                }
                .pickerStyle(.inline)
                .labelsHidden()
            }
        } else {
            ScopeGreyed(symbol: "calendar", text: "This year so far")
                .accessibilityIdentifier("statements.period")
        }
    }

    private var period: Binding<JournalFilter.Period> {
        Binding(get: { model.period }, set: { chosen in Task { await model.choose(chosen) } })
    }
}

/// A tab's answer, and every state before it has one.
private struct Answered<Content: Screen, Shown: View>: View {
    let model: ScreenModel<Content>
    let loading: String
    @ViewBuilder let shown: (Content) -> Shown

    var body: some View {
        switch model.state {
        case .starting, .loading:
            Waiting(text: "Working out the books", identifier: loading)
        case .signedOut:
            Color.clear
        case .failed(let summary):
            Unavailable(title: "The books could not be worked out", detail: summary)
        case .missing:
            Unavailable(title: "Nothing to show", detail: "There is no statement for these days.")
        case .stopped:
            Unavailable(title: "Hearth's engine stopped", detail: "Quit hearth and open it again.")
        case .ready(let content):
            shown(content)
        }
    }
}

// MARK: - Income statement

/// A tree shown as rows, each with its depth, under the branches left open.
private struct TreeRow<Node: Identifiable>: Identifiable {
    let node: Node
    let depth: Int
    let branch: Bool
    let total: Bool

    var id: Node.ID { node.id }
}

private struct IncomeTab: View {
    let statement: IncomeStatement
    let withTax: Bool
    /// Whether tax is counted as spending here: the person chose so and the books hold any.
    private var counted: Bool { withTax && statement.scope.taxed }
    @Environment(Navigator.self) private var navigator
    @State private var closed: Set<String> = []
    /// The row chosen with a click or the arrow keys, whose rows Return opens.
    @State private var chosen: String?
    /// The table's own width, which decides how many periods it draws (`SheetFit.periods`).
    @State private var tableWidth: CGFloat = 0

    private struct ColumnRef: Identifiable {
        let id: Int
        let column: IncomeStatement.Column
    }

    private var refs: [ColumnRef] {
        statement.columns.enumerated().map { ColumnRef(id: $0.offset, column: $0.element) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Table(rows, selection: $chosen) {
                TableColumn("Account") { row in
                    Disclosed(
                        label: row.node.label, depth: row.depth, branch: row.branch, total: row.total,
                        open: !closed.contains(row.node.name)
                    ) { toggle(row.node.name) }
                }
                .width(min: FigureWidth.names)
                TableColumn(totalTitle) { row in
                    cell(row, index: nil)
                }
                .width(width(nil, totalTitle))
                .alignment(.trailing)
                // The usual month, by the spending screen's one definition, where the engine
                // says one: of the month the period ends in.
                if showsUsual {
                    TableColumn(Self.usualTitle) { row in
                        usualCell(row)
                    }
                    .width(usualWidth)
                    .alignment(.trailing)
                }
                TableColumnForEach(drawnRefs) { ref in
                    let heading = title(ref)
                    TableColumn(heading) { row in
                        cell(row, index: ref.id)
                    }
                    .width(width(ref.id, heading))
                    .alignment(.trailing)
                }
            }
            .alternatingRowBackgrounds(.disabled)
            .quietTableSelection()
            // Return on the chosen row: the row the table itself has chosen, as a click on a
            // row's own words chooses it in the table before SwiftUI is told (`ListKey`).
            // Left and Right open and close its rows as an outline's (`OutlineKeys`).
            .background(ListKey(
                keys: [ListKey.returnKey, ListKey.left, ListKey.right], active: chosen != nil,
                first: { chosen = rows.first?.id },
                keepsLeft: { OutlineKeys.left(lines, chosen: chosen) != .none }
            ) { key, row in
                if let row, rows.indices.contains(row) { chosen = rows[row].id }
                switch key {
                case ListKey.left: move(OutlineKeys.left(lines, chosen: chosen))
                case ListKey.right: move(OutlineKeys.right(lines, chosen: chosen))
                default: _ = openChosen()
                }
            })
            // It draws only the periods that fit whole, and never widens the window. Its first
            // column's heading and its last column's figures line up with the page's margins,
            // as the balance sheet's do.
            .padding(.leading, 8)
            .padding(.trailing, 12)
            .frame(minWidth: 320, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { tableWidth = $0 }
            .accessibilityIdentifier("statements.income")
        }
        // What of each column rests on rows not reviewed, and what the width leaves out.
        .footnote(sentences: footer)
    }

    /// Whose accounts it reads, its days being the scope bar's.
    private var caption: String {
        StatementWords.scope(statement.scope)
    }

    private func title(_ ref: ColumnRef) -> String {
        StatementWords.column(ref.column, by: statement.columnsBy, withYear: spansYears)
    }

    /// The periods drawn, newest first: every one that fits whole beside the total, the oldest
    /// left out first (`SheetFit.periods`), and all of them before the table is measured.
    private var drawnRefs: [ColumnRef] {
        let newest = Array(refs.reversed())
        guard tableWidth > 0 else { return newest }
        // The usual month stands beside the total, so the periods have what is left of both.
        let beside = showsUsual ? usualWidth + FigureWidth.spacing + FigureWidth.padding : 0
        let shown = SheetFit.periods(
            total: width(nil, totalTitle) + beside, periods: newest.map { width($0.id, title($0)) },
            // The width measured holds the 8 and 12 points that line the table up with the page.
            // Each of its many columns is drawn a few points wider than the balance sheet's few
            // are measured at, so each is given its cell's inset again, never to cut the last.
            available: tableWidth - 20 - FigureWidth.insets, names: FigureWidth.names,
            spacing: FigureWidth.spacing + FigureWidth.padding)
        return Array(newest.prefix(shown))
    }

    /// A column as wide as the widest figure it shows, so no figure is cut.
    private func width(_ index: Int?, _ title: String) -> CGFloat {
        FigureWidth.holding(statement.texts(at: index), title: title)
    }

    private static let usualTitle = "Usual month"

    /// Whether any row says its usual month: none while the books hold too little history, or
    /// from an engine that does not say, when the column is not drawn.
    private var showsUsual: Bool {
        statement.everyNode.contains { $0.usual != nil }
    }

    private var usualWidth: CGFloat {
        FigureWidth.holding(
            statement.everyNode.compactMap { $0.usual.map { Figures.amount($0, signed: false) } }, title: Self.usualTitle)
    }

    /// A row's usual month, its own and its children's, the engine's; where it has an account
    /// of its own beside its children, that account's alone is in its help.
    @ViewBuilder
    private func usualCell(_ row: TreeRow<IncomeStatement.Node>) -> some View {
        if let usual = row.node.usual {
            Text(Figures.amount(usual, signed: false))
                .fontWeight(row.total ? .semibold : .regular)
                .monospacedDigit()
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
                .help(usualHelp(row.node))
                .accessibilityIdentifier("statements.usual.\(row.node.label)")
        }
    }

    private func usualHelp(_ node: IncomeStatement.Node) -> String {
        var said = "\(node.label) in a usual month"
        if let months = statement.usual?.months, let first = months.first, let last = months.last {
            said += ", the mean of \(Figures.span(from: first.from, to: last.to))"
        }
        if !node.children.isEmpty, let own = node.ownUsual {
            said += ". Its own account alone: \(Figures.amount(own, signed: false))"
        }
        return said + "."
    }

    /// Whether the columns run over more than one year, so each heading needs its year.
    private var spansYears: Bool { statement.period.from.year != statement.period.to.year }

    private var totalTitle: String {
        statement.period.to == statement.asOf ? "\(statement.period.to.year) so far" : "Total"
    }

    /// Income and expenses, each open to the accounts beneath unless closed, then net income.
    private var rows: [TreeRow<IncomeStatement.Node>] {
        var found: [TreeRow<IncomeStatement.Node>] = []
        func add(_ node: IncomeStatement.Node, depth: Int) {
            found.append(TreeRow(node: node, depth: depth, branch: !node.children.isEmpty, total: depth == 0))
            guard !closed.contains(node.name) else { return }
            for child in node.children { add(child, depth: depth + 1) }
        }
        add(statement.income, depth: 0)
        add(statement.expenses, depth: 0)
        let net = IncomeStatement.Node(
            name: "net", label: "Net income", kind: nil, cells: statement.net.cells,
            total: statement.net.total, children: [])
        found.append(TreeRow(node: net, depth: 0, branch: false, total: true))
        // Spending and tax by kind, as the person counts tax, where the books hold any: tax is
        // its own line, under spending when it is counted in it.
        for total in statement.totalsShown(withTax: withTax) {
            let node = IncomeStatement.Node(
                name: Self.byKind + total.key, label: total.label, kind: nil, cells: total.cells,
                total: total.total, children: [], leads: total.leads)
            let under = withTax && total.key == "tax"
            found.append(TreeRow(node: node, depth: under ? 1 : 0, branch: false, total: !under))
        }
        if statement.unreviewed.rows > 0 {
            // How many rows each column rests on that nobody has reviewed yet.
            let waiting = IncomeStatement.Node(
                name: Self.waiting, label: "Not reviewed yet", kind: nil, cells: [], total: Money(0), children: [])
            found.append(TreeRow(node: waiting, depth: 0, branch: false, total: false))
        }
        return found
    }

    private func toggle(_ name: String) {
        if closed.contains(name) { closed.remove(name) } else { closed.insert(name) }
    }

    /// Its rows as Left and Right read them (`OutlineKeys`).
    private var lines: [OutlineKeys.Line<String>] {
        rows.map { .init(id: $0.id, depth: $0.depth, branch: $0.branch, open: !closed.contains($0.node.name)) }
    }

    private func move(_ move: OutlineKeys.Move<String>) {
        switch move {
        case .open(let name): closed.remove(name)
        case .close(let name): closed.insert(name)
        case .choose(let id): chosen = id
        case .none: break
        }
    }

    /// Opens the chosen row's transactions over the statement's period: what its total adds
    /// up. A row that adds up no category, as net income does, opens nothing.
    private func openChosen() -> Bool {
        guard let chosen, let row = rows.first(where: { $0.node.name == chosen }) else { return false }
        let categories = categories(row.node)
        guard row.node.name != "net", row.node.name != Self.waiting, !categories.isEmpty else { return false }
        let ask = row.node.leads?["total"]?.journal(asks: statement.asks ?? [], period: statement.period)
        navigator.show(
            JournalFilter.StatementRows(label: row.node.label, categories: categories, ask: ask),
            from: statement.period.from, to: statement.period.to)
        return true
    }

    private static let waiting = "unreviewed"
    /// What a figure by kind's row is named, before its key: no ledger name starts so.
    private static let byKind = "kind:"

    /// The categories whose rows a row adds up: a figure by kind's, as the engine names them,
    /// or every category in a node.
    private func categories(_ node: IncomeStatement.Node) -> [String] {
        guard node.name.hasPrefix(Self.byKind) else { return node.categories }
        let key = String(node.name.dropFirst(Self.byKind.count))
        return statement.totals.first { $0.key == key }?.categories ?? []
    }

    @ViewBuilder
    private func cell(_ row: TreeRow<IncomeStatement.Node>, index: Int?) -> some View {
        if row.node.name == Self.waiting {
            let found = index.map { statement.columns[$0].unreviewed } ?? statement.unreviewed
            Text(found.rows == 0 ? "" : found.rows.formatted())
                .monospacedDigit()
                .foregroundStyle(Palette.warning)
                .help(StatementWords.unreviewed(found, withTax: counted, currency: statement.currency).joined(separator: " "))
        } else {
            figureCell(row, index: index)
        }
    }

    @ViewBuilder
    private func figureCell(_ row: TreeRow<IncomeStatement.Node>, index: Int?) -> some View {
        let text = IncomeStatement.text(row.node, at: index)
        let categories = categories(row.node)
        if row.node.name == "net" || categories.isEmpty {
            Text(text).fontWeight(row.total ? .semibold : .regular).monospacedDigit().lineLimit(1)
                // Net income's cells say which column they are, so a test can find the total
                // and the latest month wherever the table lays them.
                .accessibilityIdentifier(row.node.name == "net" ? "statements.net.\(index.map(String.init) ?? "total")" : "")
        } else {
            let span = index.map { statement.columns[$0] }
            Button(text) {
                // A cell's rows are its row's over its column's days, as its lead names them.
                let lead = row.node.leads?[index == nil ? "total" : "cells"]
                let ask = lead?.journal(
                    asks: statement.asks ?? [], period: statement.period,
                    column: span.map { ($0.from, $0.to) })
                navigator.show(
                    JournalFilter.StatementRows(label: row.node.label, categories: categories, ask: ask),
                    from: span?.from ?? statement.period.from, to: span?.to ?? statement.period.to)
            }
            .buttonStyle(.plain)
            .fontWeight(row.total ? .semibold : .regular)
            .monospacedDigit()
            .help("Show these transactions")
            .accessibilityIdentifier("statements.cell.\(row.node.label).\(index.map(String.init) ?? "total")")
        }
    }

    /// What of each column rests on rows not reviewed or placed yet.
    /// Whose accounts it reads, first, as every tab says it; what rests on rows nobody
    /// reviewed on a line; what is priced late, the periods the width hides and a usual month
    /// not known yet on the next. What it reads and rests on never gives way; what the width
    /// hides and the usual month explain, and may.
    private var footer: [FootnoteSentence] {
        let drawn = Set(drawnRefs.map(\.id))
        let hidden = refs.filter { !drawn.contains($0.id) }.map(title)
        let unreviewed = StatementWords.unreviewed(statement.unreviewed, withTax: counted, currency: statement.currency)
        // A usual month the engine was asked for and could not say: never a column of nothing.
        let noUsual = statement.usual != nil && !showsUsual ? "No usual month yet: the books hold too little history for one." : nil
        let apart: [(String, FootnoteSentence.Kind)] =
            [StatementWords.later(statement.later).map { ($0, .caveat) }, StatementWords.hidden(hidden).map { ($0, .explains) },
             noUsual.map { ($0, .explains) }].compactMap(\.self)
        var said = [FootnoteSentence("\(caption).", .caveat, startsLine: true)]
        for (index, text) in unreviewed.enumerated() {
            said.append(FootnoteSentence(text, .caveat, startsLine: index == 0))
        }
        for (index, part) in apart.enumerated() {
            said.append(FootnoteSentence(part.0, part.1, startsLine: index == 0))
        }
        return said
    }
}

/// An account's name in a tree: indented to its depth, with a disclosure to open or close
/// the accounts beneath it.
private struct Disclosed: View {
    let label: String
    let depth: Int
    let branch: Bool
    let total: Bool
    let open: Bool
    let toggle: () -> Void

    var body: some View {
        HStack(spacing: 4) {
            if branch {
                Button(action: toggle) {
                    Image(systemName: open ? "chevron.down" : "chevron.right")
                        .font(.system(size: 10, weight: .semibold))
                        .frame(width: 12)
                }
                .buttonStyle(.plain)
                .foregroundStyle(Palette.ink3)
                .accessibilityLabel(open ? "Close \(label)" : "Open \(label)")
            } else {
                Color.clear.frame(width: 12, height: 1)
            }
            Text(label)
                .fontWeight(total ? .semibold : .regular)
                .lineLimit(1)
        }
        .padding(.leading, CGFloat(depth) * 14)
    }
}

// MARK: - Balance sheet

private struct SheetTab: View {
    let sheet: BalanceSheet
    @Environment(Navigator.self) private var navigator
    @State private var closed: Set<String> = []
    /// The row chosen with a click or the arrow keys: Return opens its account, or opens or
    /// closes a group.
    @State private var chosen: String?
    /// The table's own width, which decides the columns it draws (`SheetFit`).
    @State private var tableWidth: CGFloat = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Table(rows, selection: $chosen) {
                TableColumn("Account") { row in
                    if let account = row.node.account {
                        HStack(spacing: 0) {
                            Color.clear.frame(width: 16 + CGFloat(row.depth) * 14, height: 1)
                            Button(account.name) { navigator.open(account) }
                                .buttonStyle(.plain)
                                .foregroundStyle(Palette.ink)
                                .lineLimit(1)
                                .help(row.node.since.map { "In the books from \(Figures.day($0))" } ?? "Open \(account.name)")
                        }
                    } else {
                        Disclosed(
                            label: row.node.label, depth: row.depth, branch: row.branch, total: row.total,
                            open: !closed.contains(row.node.id)
                        ) { toggle(row.node.id) }
                    }
                }
                .width(min: drawn.names)
                TableColumn(startTitle) { row in cell(row, .start) }
                    .width(width(.start, startTitle))
                    .alignment(.trailing)
                TableColumn(endTitle) { row in cell(row, .end) }
                    .width(width(.end, endTitle))
                    .alignment(.trailing)
                if !drawn.hidesChange {
                    TableColumn("Change") { row in cell(row, .change) }
                        .width(width(.change, "Change"))
                        .alignment(.trailing)
                }
                // What holdings cost and gained, only where an account here holds any.
                if costed {
                    TableColumn("Cost") { row in cell(row, .cost) }
                        .width(width(.cost, "Cost"))
                        .alignment(.trailing)
                    TableColumn(Self.gainTitle) { row in cell(row, .gain) }
                        .width(width(.gain, Self.gainTitle))
                        .alignment(.trailing)
                }
            }
            // No stripes run on below the last row as rows that are not there.
            .alternatingRowBackgrounds(.disabled)
            .quietTableSelection()
            // Return on the chosen row: the row the table itself has chosen, as a click on a
            // row's own words chooses it in the table before SwiftUI is told (`ListKey`).
            // Left and Right open and close its rows as an outline's (`OutlineKeys`).
            .background(ListKey(
                keys: [ListKey.returnKey, ListKey.left, ListKey.right], active: chosen != nil,
                first: { chosen = rows.first?.id },
                keepsLeft: { OutlineKeys.left(lines, chosen: chosen) != .none }
            ) { key, row in
                if let row, rows.indices.contains(row) { chosen = rows[row].id }
                switch key {
                case ListKey.left: move(OutlineKeys.left(lines, chosen: chosen))
                case ListKey.right: move(OutlineKeys.right(lines, chosen: chosen))
                default: _ = openChosen()
                }
            })
            // Its columns scroll within it; they never widen the window. Its first column's
            // heading and its last column's figures line up with the page's margins, as the
            // table keeps 20 points inside its left edge and 16 inside its right.
            .padding(.leading, 8)
            .padding(.trailing, 12)
            .frame(minWidth: 320, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { tableWidth = $0 }
            .accessibilityIdentifier("statements.sheet")
        }
        // How it was valued, and a column the width leaves out, said at the screen's foot,
        // never silently gone.
        .footnote(notes)
    }

    private var notes: [String] {
        let valuing = StatementWords.valuing(sheet.valuing).joined(separator: " ")
        // Whose accounts it reads and the days it sets side by side, first, as every tab says it.
        return ["\(caption).", valuing].filter { !$0.isEmpty } + (drawn.hidesChange ? ["Change is hidden at this width."] : [])
    }

    /// Whether cost and unrealised gain are columns: only where an account here holds anything.
    private var costed: Bool {
        sheet.valuation != "cost" && sheet.everyRow.contains(where: \.invested)
    }

    /// The columns drawn in the table's width (`SheetFit`): all of them until they do not fit.
    private var drawn: SheetFit.Drawn {
        var columns: [(column: SheetColumn, width: CGFloat)] = [
            (.start, width(.start, startTitle)), (.end, width(.end, endTitle)),
            (.change, width(.change, "Change")),
        ]
        if costed { columns += [(.cost, width(.cost, "Cost")), (.gain, width(.gain, Self.gainTitle))] }
        // Before the table is measured, as though every column fits.
        guard tableWidth > 0 else { return SheetFit.Drawn(columns: columns.map(\.column), names: FigureWidth.names) }
        return SheetFit.drawn(
            // The width measured holds the 8 and 12 points that line the table up with the page.
            columns, available: tableWidth - 20 - FigureWidth.insets, names: FigureWidth.names,
            spacing: FigureWidth.spacing)
    }

    private var caption: String {
        // Days always with their year, as one stands against the other.
        func day(_ day: Day) -> String { Figures.day(day, asOf: Day(year: 0, month: 1, day: 1)) }
        var text = "\(day(sheet.period.to)), against \(day(sheet.period.from))"
        text += " · " + StatementWords.scope(sheet.scope)
        return text
    }

    private var rows: [TreeRow<BalanceSheet.Row>] {
        var found: [TreeRow<BalanceSheet.Row>] = []
        func add(_ row: BalanceSheet.Row, depth: Int) {
            found.append(TreeRow(node: row, depth: depth, branch: !row.children.isEmpty, total: depth == 0))
            guard !closed.contains(row.id) else { return }
            for child in row.children { add(child, depth: depth + 1) }
        }
        add(sheet.assets, depth: 0)
        add(sheet.liabilities, depth: 0)
        found.append(TreeRow(node: sheet.netWorth, depth: 0, branch: false, total: true))
        return found
    }

    private func toggle(_ id: String) {
        if closed.contains(id) { closed.remove(id) } else { closed.insert(id) }
    }

    /// Its rows as Left and Right read them (`OutlineKeys`).
    private var lines: [OutlineKeys.Line<String>] {
        rows.map { .init(id: $0.id, depth: $0.depth, branch: $0.branch, open: !closed.contains($0.node.id)) }
    }

    private func move(_ move: OutlineKeys.Move<String>) {
        switch move {
        case .open(let id): closed.remove(id)
        case .close(let id): closed.insert(id)
        case .choose(let id): chosen = id
        case .none: break
        }
    }

    /// Opens the chosen row's account, or opens or closes the group it heads.
    private func openChosen() -> Bool {
        guard let chosen, let row = rows.first(where: { $0.node.id == chosen }) else { return false }
        if let account = row.node.account {
            navigator.open(account)
        } else if row.branch {
            toggle(row.node.id)
        } else {
            return false
        }
        return true
    }

    /// As short as says it, so the column is never cut at the smallest window.
    private static let gainTitle = "Unrealised gain"
    private var startTitle: String { Figures.day(sheet.period.from, asOf: sheet.asOf) }
    private var endTitle: String { Figures.day(sheet.period.to, asOf: sheet.asOf) }

    /// A column as wide as the widest text it shows, so no figure is cut.
    private func width(_ column: SheetColumn, _ title: String) -> CGFloat {
        FigureWidth.holding(sheet.texts(column), title: title)
    }

    /// A figure to the cent, as a balance sheet reconciles; "Not known" while a balance in it
    /// has not arrived, and a dash where nothing says what it cost.
    @ViewBuilder
    private func cell(_ row: TreeRow<BalanceSheet.Row>, _ column: SheetColumn) -> some View {
        if let text = BalanceSheet.text(row.node, column) {
            let placeholder = text == BalanceSheet.notKnown || text == BalanceSheet.dash
            if let (account, day, held, exchanged) = balance(row, column) {
                // An account's balance opens its page, its rows from its opening to this day.
                Button(text) {
                    navigator.showBalance(of: account, on: day, figure: held.value, exchanged: exchanged)
                }
                    .buttonStyle(.plain)
                    .fontWeight(row.total ? .semibold : .regular)
                    .monospacedDigit()
                    .lineLimit(1)
                    .foregroundStyle(Palette.ink)
                    .help("\(account.name)'s rows to \(Figures.day(day, asOf: sheet.asOf)), from what its money stood at")
                    .accessibilityIdentifier("statements.sheet.balance")
            } else {
                Text(text)
                    .fontWeight(row.total && !placeholder ? .semibold : .regular)
                    .monospacedDigit()
                    .lineLimit(1)
                    .foregroundStyle(placeholder || column == .change ? Palette.ink3 : Palette.ink)
                    .help(help(row, text))
            }
        }
    }

    /// An account's balance at the start or the end, where its lead names its parts: the
    /// account, its day and what it held.
    private func balance(
        _ row: TreeRow<BalanceSheet.Row>, _ column: SheetColumn
    ) -> (AccountRef, Day, BalanceSheet.Held, Money?)? {
        guard let account = row.node.account else { return nil }
        let held: BalanceSheet.Held?
        switch column {
        case .start: held = row.node.start
        case .end: held = row.node.end
        default: held = nil
        }
        guard let held, case .parts(_, let on, let exchanged) = held.leads?["value"] else { return nil }
        return (account, on, held, exchanged)
    }

    private func help(_ row: TreeRow<BalanceSheet.Row>, _ text: String) -> String {
        if text == BalanceSheet.dash { return "Nothing says what it cost" }
        if row.node.end?.isFloor == true { return "At least this: a holding in it has no price" }
        return ""
    }
}

// MARK: - Year by year

private struct YearsTab: View {
    let years: YearByYear
    let withTax: Bool

    /// Whether the years hold any tax, so it is a column of its own and the switch applies.
    private var taxed: Bool { years.scope.taxed }
    private var counted: Bool { taxed && withTax }
    private var spendingTitle: String { StatementWords.spending(withTax: counted) }
    private var payTitle: String { years.payLabel }
    private var rateTitle: String { StatementWords.savingsRate(taxed: taxed, withTax: withTax) }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if years.years.isEmpty {
                Unavailable(title: "No years yet", detail: "A year appears once the books hold any of it.")
            } else {
                Table(years.years.reversed()) {
                    TableColumn("Year") { year in
                        HStack(spacing: 6) {
                            Text(year.partial ? "\(year.year) so far" : String(year.year))
                            if year.sparse {
                                Text("Sparse")
                                    .font(.caption)
                                    .foregroundStyle(Palette.warning)
                                    .help("The books hold too little of this year to set it against another")
                            }
                        }
                    }
                    // As wide as "2026 so far Sparse", never half the table.
                    .width(min: 150, ideal: 160, max: 200)
                    TableColumn("Net worth") { year in money(year.netWorth) }
                        .width(width(\.netWorth, "Net worth"))
                        .alignment(.trailing)
                    TableColumn(payTitle) { year in money(year.pay) }
                        .width(width(\.pay, payTitle))
                        .alignment(.trailing)
                    if taxed {
                        TableColumn("Tax") { year in money(year.tax) }
                            .width(width(\.tax, "Tax"))
                            .alignment(.trailing)
                    }
                    TableColumn(spendingTitle) { year in money(year.spending(withTax: counted)) }
                        .width(width({ $0.spending(withTax: counted) }, spendingTitle))
                        .alignment(.trailing)
                    TableColumn("Saved from work") { year in money(year.saved) }
                        .width(width(\.saved, "Saved from work"))
                        .alignment(.trailing)
                    TableColumn(rateTitle) { year in
                        Text(rate(year)).monospacedDigit()
                    }
                    // As wide as its heading, which says how tax is counted, and its widest rate.
                    .width(FigureWidth.holding(years.years.map(rate), title: rateTitle))
                    .alignment(.trailing)
                }
                // A few years, never a page of them: stripes would run on down the empty table.
                .alternatingRowBackgrounds(.disabled)
                .padding(.leading, 8)
                .frame(minWidth: 320, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
                .accessibilityIdentifier("statements.years")
            }
        }
        // Whose accounts it reads, as every tab says it.
        .footnote(["\(StatementWords.scope(years.scope))."])
    }

    private func money(_ value: Money?) -> some View {
        Text(StatementWords.figure(value, rate: false, currency: years.currency)).monospacedDigit().lineLimit(1)
    }

    private func rate(_ year: YearByYear.Year) -> String {
        StatementWords.figure(year.savingsRate(withTax: counted), rate: true, currency: years.currency)
    }

    private func width(_ value: KeyPath<YearByYear.Year, Money?>, _ title: String) -> CGFloat {
        FigureWidth.holding(years.texts({ $0[keyPath: value] }, currency: years.currency), title: title)
    }

    private func width(_ value: KeyPath<YearByYear.Year, Money>, _ title: String) -> CGFloat {
        FigureWidth.holding(years.texts({ $0[keyPath: value] }, currency: years.currency), title: title)
    }

    private func width(_ value: @escaping (YearByYear.Year) -> Money, _ title: String) -> CGFloat {
        FigureWidth.holding(years.texts({ value($0) }, currency: years.currency), title: title)
    }
}

/// How wide a column of figures must be to hold the widest of them in the table's own font,
/// bold as a total is drawn, and its heading: a column is never narrower, so no figure is cut;
/// when the columns are wider than the window, the table scrolls sideways.
enum FigureWidth {
    /// What a cell keeps beside what it draws: its own inset. The table puts its intercell
    /// spacing between columns as well, so the gap between two figures is that spacing and
    /// this, never this twice.
    static let padding: CGFloat = 6
    /// The narrowest the name column goes, readable, before the table scrolls sideways: it
    /// takes all the width the figures leave, and is never squeezed to give them more.
    static let names: CGFloat = 180
    /// What a table keeps between one column and the next.
    static let spacing: CGFloat = 13
    /// What a table keeps inside its own edges, left and right together, beside its columns.
    static let insets: CGFloat = 36

    static func holding(_ texts: [String], title: String) -> CGFloat {
        let figures = NSFont.monospacedDigitSystemFont(ofSize: NSFont.systemFontSize, weight: .semibold)
        let heading = NSFont.systemFont(ofSize: NSFont.smallSystemFontSize, weight: .medium)
        let widths = texts.map { measure($0, figures) } + [measure(title, heading)]
        return ceil(widths.max() ?? 0) + padding
    }

    private static func measure(_ text: String, _ font: NSFont) -> CGFloat {
        (text as NSString).size(withAttributes: [.font: font]).width
    }
}
