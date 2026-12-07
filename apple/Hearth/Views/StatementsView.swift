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
            ScopeBar(valuation: valuation, say: say) {
                ReportsPeriod(model: model)
            }
        } content: {
            VStack(alignment: .leading, spacing: 0) {
                StatementsHead(model: model)
                    .padding(.horizontal, FrameMetrics.margin)
                    .padding(.top, 14)
                    .padding(.bottom, 12)
                Divider()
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
        VStack(alignment: .leading, spacing: 12) {
            // The title beside what every tab is asked for, and the tabs under them, so the
            // head is never wider than the narrowest window.
            // The period, which every tab but Year by year reads, stays beside the title on
            // every tab and while one is worked out; only what a tab alone is asked for sits
            // apart, at the right.
            // The tabs, and what one tab alone is asked for at the right; the period and the
            // valuation every tab reads are the scope bar's.
            HStack(alignment: .center, spacing: 12) {
                Picker("Statement", selection: tab) {
                    ForEach(StatementsModel.Tab.allCases) { tab in
                        Text(tab.title).tag(tab)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .fixedSize()
                .accessibilityIdentifier("statements.tabs")
                Spacer(minLength: 12)
                choices
            }
        }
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
            Unavailable(title: "Hearth's engine stopped", detail: "Quit Hearth and open it again.")
        case .ready(let content):
            shown(content)
        }
    }
}

// MARK: - Summary

private struct SummaryTab: View {
    let summary: StatementSummary
    let withTax: Bool
    @Environment(Navigator.self) private var navigator
    /// The tallest headline tile's own height, which every tile takes.
    @State private var tallest: CGFloat = 0

    private var currency: String { summary.currency }
    /// Spending, the savings rate and the lines, as the person counts tax: the engine's own.
    private var shown: StatementSummary.Counted { summary.counted(withTax: withTax) }
    /// Whether tax is counted as spending here: the person chose so and the books hold any.
    private var counted: Bool { withTax && summary.scope.taxed }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                Text(StatementWords.against(summary.period, summary.against))
                    .font(.callout)
                    .foregroundStyle(Palette.ink2)
                    .accessibilityIdentifier("statements.span")
                Text(StatementWords.scope(summary.scope))
                    .font(.callout)
                    .foregroundStyle(Palette.ink3)
                    .padding(.top, 2)
                    .accessibilityIdentifier("statements.scope")
                Notes(lines: coverage)
                    .padding(.top, 10)
                headline
                    .padding(.top, 18)
                // Side by side where the window is wide enough, one under the other where not.
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .top, spacing: 36) {
                        StatementLines(summary: summary, lines: shown.lines).fixedSize()
                        WhyPanel(summary: summary).fixedSize()
                    }
                    VStack(alignment: .leading, spacing: 28) {
                        StatementLines(summary: summary, lines: shown.lines).fixedSize()
                        WhyPanel(summary: summary).fixedSize()
                    }
                }
                .padding(.top, 26)
            }
            .padding(.horizontal, 28)
            .padding(.vertical, 22)
            .frame(maxWidth: 1000, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        // How holdings were valued and what rests on rows nobody reviewed, at the screen's foot.
        // How it was valued on one line, what rests on rows nobody reviewed on the next.
        .footnote(
            [
                StatementWords.valuing(summary.valuing).joined(separator: " "),
                StatementWords.unreviewed(summary.unreviewed, withTax: counted, currency: currency).joined(separator: " "),
            ]
            .filter { !$0.isEmpty }
            .map { FootnoteLine(text: $0, identifier: "statements.notes") })
    }

    private var coverage: [String] {
        var lines: [String] = []
        if !summary.covered {
            lines.append("The books do not hold all of this period: an account that begins in it comes in as an opening balance.")
        }
        if !summary.againstCovered {
            lines.append("The books do not hold all of the same days a year before, so nothing is set against them.")
        }
        // What rows before a first valuation moved in the lines, which why it changed takes back
        // out: said with the account it comes in with, so the two lines read as one.
        let before = summary.why?.others.first { $0.key == "before_valued" }?.amount
        // Said only where its line is shown: in whole units, more than nothing.
        let earlier = before.map { abs($0.amount) >= Decimal(string: "0.5")! } ?? false
        for valued in summary.valuedFrom {
            let day = Figures.day(valued.day, asOf: summary.asOf)
            if valued.day > summary.period.to {
                lines.append("\(valued.account) was first valued on \(day), after this period, so net worth at its end is not known.")
            } else if earlier {
                lines.append("\(valued.account) comes in on \(day), when it was first valued; what it moved before then is counted below and taken back out under Before it was first valued.")
            } else {
                lines.append("\(valued.account) was first valued on \(day), so it comes in on that day, under First valued in this period.")
            }
        }
        if summary.scope.awaiting > 0 {
            lines.append("A balance is not known yet, so net worth and why it changed are not shown.")
        }
        return lines
    }

    private var headline: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 160), spacing: 12, alignment: .top)], alignment: .leading, spacing: 12) {
            Tile(
                label: summary.isFloor ? "Net worth, at least" : "Net worth",
                figure: StatementWords.figure(summary.netWorth.now, rate: false, currency: currency),
                detail: StatementWords.change(summary.netWorth, currency: currency),
                tone: summary.netWorth.tone, identifier: "statements.netWorth",
                note: summary.netWorth.change == nil ? nil : "since \(Figures.day(summary.period.from))",
                open: sheet, opens: "The balance sheet it is", height: tallest, measured: measured)
            Tile(
                label: shown.savingsRate.label,
                figure: StatementWords.figure(shown.savingsRate.now, rate: true, currency: currency),
                detail: shown.savingsRate.before.map { "\(StatementWords.rate($0)) a year before" },
                tone: .quiet, identifier: "statements.savingsRate", height: tallest, measured: measured)
            Tile(
                label: shown.spending.label,
                figure: StatementWords.figure(shown.spending.now, rate: false, currency: currency),
                detail: StatementWords.change(shown.spending, currency: currency),
                tone: shown.spending.tone, identifier: "statements.spending",
                note: shown.spending.change == nil ? nil : "against the same days a year before",
                open: rows(shown.spending), height: tallest, measured: measured)
            Tile(
                label: (summary.market?.amount ?? 0) < 0 ? "Market took away" : "Market added",
                figure: summary.market.map { Figures.total(Money(abs($0.amount)), currency: currency) } ?? "\u{2013}",
                detail: (summary.market?.amount ?? 0) < 0 ? "Loss not yet realised" : "Gain not yet realised",
                tone: .quiet, identifier: "statements.market", height: tallest, measured: measured)
        }
        // One height for every tile, the tallest's own, measured afresh for each summary.
        .onChange(of: summary) { tallest = 0 }
    }

    private func measured(_ height: CGFloat) {
        if height > tallest { tallest = height }
    }

    /// A headline figure's rows: those of the line below it of the same key, which its lead
    /// names (`Lead.of`), over this period.
    private func rows(_ line: StatementLine) -> (() -> Void)? {
        let named = shown.lines.first { $0.key == line.key } ?? line
        guard !named.categories.isEmpty else { return nil }
        return { navigator.showRows(of: named, in: summary) }
    }

    /// Net worth's balance sheet, which its lead names.
    private var sheet: (() -> Void)? {
        guard case .sheet(let given, _) = summary.netWorth.leads?["now"] else { return nil }
        return { navigator.showSheet(given) }
    }
}

extension Navigator {
    /// A summary line's rows this period, exactly as its lead names them (`Lead.journal`).
    func showRows(of line: StatementLine, in summary: StatementSummary) {
        let ask = line.leads?["now"]?.journal(
            asks: summary.asks ?? [], period: summary.period, against: summary.against)
        show(
            JournalFilter.StatementRows(label: line.label, categories: line.categories, ask: ask),
            from: summary.period.from, to: summary.period.to)
    }
}

/// One headline figure: what it is, the figure, and its change with arrow, word and colour.
private struct Tile: View {
    let label: String
    let figure: String
    let detail: String?
    let tone: Tone
    let identifier: String
    /// What the change is over, under it: "since Jan 1".
    var note: String? = nil
    var open: (() -> Void)? = nil
    /// What opening it shows, as its help.
    var opens: String = "Show these transactions"
    /// The height every tile of the row takes, the tallest's.
    var height: CGFloat = 0
    /// Told this tile's own height, so the row can take the tallest.
    var measured: (CGFloat) -> Void = { _ in }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            content
        }
        .padding(14)
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { measured($0) }
        .frame(maxWidth: .infinity, minHeight: height, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Palette.sunk))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Palette.line, lineWidth: 1))
    }

    @ViewBuilder
    private var content: some View {
        Group {
            Text(label)
                .font(.callout)
                .foregroundStyle(Palette.ink3)
            if let open {
                Button(action: open) {
                    Text(figure).font(.system(size: 24, weight: .semibold)).monospacedDigit()
                }
                .buttonStyle(.plain)
                .foregroundStyle(Palette.ink)
                .help(opens)
                .accessibilityIdentifier(identifier)
            } else {
                Text(figure)
                    .font(.system(size: 24, weight: .semibold))
                    .monospacedDigit()
                    .foregroundStyle(Palette.ink)
                    .accessibilityIdentifier(identifier)
            }
            if let detail {
                Text(detail)
                    .font(.footnote.weight(tone == .quiet ? .regular : .semibold))
                    .monospacedDigit()
                    .foregroundStyle(ToneColour.of(tone))
                    .accessibilityLabel([detail, note, StatementWords.meaning(tone)].compactMap(\.self).joined(separator: ", "))
            }
            if let note {
                Text(note)
                    .font(.footnote)
                    .foregroundStyle(Palette.ink3)
                    .accessibilityHidden(true)
            }
        }
    }
}

/// Colour, last: what a change means for the household, never which way it went.
enum ToneColour {
    static func of(_ tone: Tone) -> Color {
        switch tone {
        case .favourable: Palette.favourable
        case .unfavourable: Palette.unfavourable
        case .quiet: Palette.ink2
        }
    }
}

/// The compact income statement, this period beside the same days a year before.
private struct StatementLines: View {
    let summary: StatementSummary
    /// The lines as the person counts tax (`StatementSummary.counted`).
    let lines: [StatementLine]
    @Environment(Navigator.self) private var navigator

    /// Whether the books hold the same days a year before, so there is anything to set against.
    private var compared: Bool { summary.againstCovered }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Income statement")
                .font(.headline)
                .foregroundStyle(Palette.ink)
            Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 7) {
                GridRow {
                    // As wide as the longest label either way tax is counted, so turning the
                    // switch never moves a column.
                    Text("").frame(minWidth: 190, alignment: .leading)
                    Text(String(summary.period.to.year)).gridColumnAlignment(.trailing)
                    if compared {
                        Text(String(summary.against.to.year)).gridColumnAlignment(.trailing)
                        Text("Change").gridColumnAlignment(.trailing)
                    }
                }
                .font(.caption.weight(.semibold))
                .foregroundStyle(Palette.ink3)
                Divider().gridCellUnsizedAxes(.horizontal)
                ForEach(lines) { line in
                    GridRow {
                        Text(line.label)
                            .fontWeight(line.total ? .semibold : .regular)
                            .padding(.leading, CGFloat(line.depth) * 14)
                            .foregroundStyle(line.depth > 0 ? Palette.ink2 : Palette.ink)
                        figure(line)
                        if compared {
                            Text(StatementWords.figure(line.before, rate: line.isRate, currency: summary.currency))
                                .foregroundStyle(Palette.ink2)
                            Text(StatementWords.change(line, currency: summary.currency) ?? "")
                                .fontWeight(line.tone == .quiet ? .regular : .semibold)
                                .foregroundStyle(ToneColour.of(line.tone))
                                .accessibilityLabel(
                                    [StatementWords.change(line, currency: summary.currency), StatementWords.meaning(line.tone)]
                                        .compactMap(\.self).joined(separator: ", "))
                        }
                    }
                    .monospacedDigit()
                    .accessibilityIdentifier("statements.line.\(line.key)")
                }
            }
            .font(.system(size: 13))
        }
    }

    /// The line's rows this period, exactly as its lead names them (`Lead.journal`).
    private func openRows(_ line: StatementLine) {
        navigator.showRows(of: line, in: summary)
    }

    @ViewBuilder
    private func figure(_ line: StatementLine) -> some View {
        let text = StatementWords.figure(line.now, rate: line.isRate, currency: summary.currency)
        if line.categories.isEmpty {
            Text(text).fontWeight(line.total ? .semibold : .regular)
        } else {
            Button(text) { openRows(line) }
            .buttonStyle(.plain)
            .fontWeight(line.total ? .semibold : .regular)
            .foregroundStyle(Palette.ink)
            .help("Show these transactions")
        }
    }
}

/// Why net worth changed: from the start through each part to the end, and whether that adds
/// up to the balance sheet, any difference shown, never hidden.
private struct WhyPanel: View {
    let summary: StatementSummary

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Why net worth changed")
                .font(.headline)
                .foregroundStyle(Palette.ink)
            if let why = summary.why {
                Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 7) {
                    step("Start, \(Figures.day(summary.period.from, asOf: summary.asOf))", why.start, base: true)
                    Divider().gridCellUnsizedAxes(.horizontal)
                    if shownAsMoreThanNothing(why.firstValued) {
                        step("First valued in this period", why.firstValued)
                    }
                    step("Saved from work", why.saved)
                    step("Investment income", why.investmentIncome)
                    if let market = why.market {
                        step("Market movement", market)
                    }
                    step("Other", why.other)
                    ForEach(why.others.filter { shownAsMoreThanNothing($0.amount) }) { part in
                        GridRow {
                            Text(part.label).foregroundStyle(Palette.ink2).padding(.leading, 14)
                            Text(signed(part.amount)).foregroundStyle(Palette.ink2)
                        }
                        .font(.system(size: 12))
                    }
                    Divider().gridCellUnsizedAxes(.horizontal)
                    step("End, \(Figures.day(summary.period.to, asOf: summary.asOf))", why.end, base: true)
                }
                .font(.system(size: 13))
                .monospacedDigit()
                adds(why)
            } else {
                Text("Not known yet: a balance behind it has not arrived.")
                    .foregroundStyle(Palette.ink2)
            }
        }
    }

    private func step(_ label: String, _ amount: Money, base: Bool = false) -> some View {
        GridRow {
            Text(label).fontWeight(base ? .semibold : .regular)
            Text(base ? Figures.total(amount, currency: summary.currency) : signed(amount))
                .fontWeight(base ? .semibold : .regular)
                .gridColumnAlignment(.trailing)
        }
        .foregroundStyle(Palette.ink)
    }

    @ViewBuilder
    private func adds(_ why: StatementSummary.Why) -> some View {
        if worthALine(why.difference) {
            Text("Difference \(Figures.cents(why.difference, currency: summary.currency)): an amount with no price to convert it.")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(Palette.unfavourable)
                .accessibilityIdentifier("statements.why.difference")
        } else {
            Label("Matches the balance sheet", systemImage: "checkmark.circle")
                .font(.footnote)
                .foregroundStyle(Palette.favourable)
                .accessibilityIdentifier("statements.why.difference")
        }
    }

    /// A part of the change in whole units with its sign: "+60,700", "−777".
    private func signed(_ amount: Money) -> String {
        let text = Figures.total(Money(abs(amount.amount)), currency: summary.currency)
        if text.allSatisfy({ !("1"..."9").contains($0) }) { return text }
        return (amount.amount < 0 ? "\u{2212}" : "+") + text
    }

    /// Whether an amount is worth a line: a cent or more either way.
    private func worthALine(_ amount: Money) -> Bool {
        abs(amount.amount) >= Decimal(string: "0.005")!
    }

    /// Whether an amount written in whole units, as these lines are, reads as more than
    /// nothing: never a line that says "$0".
    private func shownAsMoreThanNothing(_ amount: Money) -> Bool {
        signed(amount) != Figures.total(Money(0), currency: summary.currency)
    }
}

/// Lines of plain words under a figure.
private struct Notes: View {
    let lines: [String]
    /// Whether each line wraps to its full height, as it may on a page that scrolls; under a
    /// table, which takes every point the window has, each is one line, its whole in its help.
    var wraps = true

    var body: some View {
        if !lines.isEmpty {
            VStack(alignment: .leading, spacing: 3) {
                ForEach(lines, id: \.self) { line in
                    if wraps {
                        Text(line)
                            .font(.footnote)
                            .foregroundStyle(Palette.ink3)
                            .fixedSize(horizontal: false, vertical: true)
                    } else {
                        Text(line)
                            .font(.footnote)
                            .foregroundStyle(Palette.ink3)
                            .lineLimit(1)
                            .truncationMode(.tail)
                            .help(line)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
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
            Text(caption)
                .font(.callout)
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
                .truncationMode(.tail)
                .help(caption)
                .padding(.horizontal, 28)
                .padding(.vertical, 10)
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
        .footnote(footer)
    }

    private var caption: String {
        var text = Figures.span(from: statement.period.from, to: statement.period.to)
        text += " · " + StatementWords.scope(statement.scope)
        return text
    }

    private func title(_ ref: ColumnRef) -> String {
        StatementWords.column(ref.column, by: statement.columnsBy, withYear: spansYears)
    }

    /// The periods drawn, newest first: every one that fits whole beside the total, the oldest
    /// left out first (`SheetFit.periods`), and all of them before the table is measured.
    private var drawnRefs: [ColumnRef] {
        let newest = Array(refs.reversed())
        guard tableWidth > 0 else { return newest }
        let shown = SheetFit.periods(
            total: width(nil, totalTitle), periods: newest.map { width($0.id, title($0)) },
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
    private var footer: [String] {
        let drawn = Set(drawnRefs.map(\.id))
        let hidden = refs.filter { !drawn.contains($0.id) }.map(title)
        // What rests on rows nobody reviewed on one line; what is priced late or hidden on the next.
        let unreviewed = StatementWords.unreviewed(statement.unreviewed, withTax: counted, currency: statement.currency)
        let apart = [StatementWords.later(statement.later), StatementWords.hidden(hidden)].compactMap(\.self)
        return [unreviewed.joined(separator: " "), apart.joined(separator: " ")].filter { !$0.isEmpty }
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
            Text(caption)
                .font(.callout)
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
                .truncationMode(.tail)
                .help(caption)
                .padding(.horizontal, 28)
                .padding(.vertical, 10)
            Table(rows, selection: $chosen) {
                TableColumn("Account") { row in
                    if let account = row.node.account {
                        HStack(spacing: 0) {
                            Color.clear.frame(width: 16 + CGFloat(row.depth) * 14, height: 1)
                            Button(account.name) { navigator.open(account) }
                                .buttonStyle(.plain)
                                .foregroundStyle(Palette.accent)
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
        return [valuing].filter { !$0.isEmpty } + (drawn.hidesChange ? ["Change is hidden at this width."] : [])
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
            Text(StatementWords.scope(years.scope))
                .font(.callout)
                .foregroundStyle(Palette.ink2)
                .padding(.horizontal, 28)
                .padding(.vertical, 10)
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
