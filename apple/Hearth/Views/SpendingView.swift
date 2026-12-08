import Charts
import HearthKit
import SwiftUI

/// Spending: what a month cost, by category, against the usual month, beside twelve months
/// of spending and income and the money out that is not spending (`.lavish/hearth-whole.html`,
/// `#spending`). Every figure is the engine's `spending` answer (`docs/spending.md`); a
/// category opens beside the list with the rows it is made of.
struct SpendingView: View {
    let model: ScreenModel<Spending>
    @Environment(Navigator.self) private var navigator
    /// The category beside the list, by its ledger name.
    @State private var chosen: String?
    /// Whether the inspector is shut for a moment, to be shown again at once (`SettlesInspector`).
    @State private var resting = false
    @State private var openedStart = false

    var body: some View {
        ScreenFrame {
            ScopeBar(
                whose: .narrows(model.content?.whose),
                say: model.content.map { Figures.span(from: $0.period.from, to: $0.period.to) }
            ) {
                if let spending = model.content {
                    MonthMenu(model: model, spending: spending)
                } else {
                    ScopeGreyed(symbol: "calendar", text: "This month")
                }
            }
        } content: {
            content
                .footnote(sentences: model.content.map { SpendingWords.footnote($0) } ?? [])
        }
        .task { await model.watch() }
        .modifier(SettlesInspector(resting: $resting, shown: chosen != nil))
        .inspector(isPresented: inspecting) {
            if let spending = model.content, let category = spending.categories.first(where: { $0.name == chosen }) {
                CategoryInspector(spending: spending, category: category) { chosen = nil }
                    .id("\(spending.month):\(category.name)")
                    .inspectorColumnWidth(
                        min: InspectorFit.journal.least, ideal: InspectorFit.journal.opens,
                        max: InspectorFit.journal.most)
            }
        }
        .onChange(of: model.content?.month, initial: true) {
            // A category Home led here to opens once the month is in; so does one a debug build
            // was asked to open on, by its name.
            guard let spending = model.content else { return }
            if !openedStart, let label = StartScreen.spendingCategory {
                openedStart = true
                if let found = spending.categories.first(where: { $0.label == label }) {
                    openingInspector { chosen = found.name }
                }
            }
            guard let focus = navigator.spendingFocus else { return }
            navigator.spendingFocus = nil
            openingInspector { chosen = focus }
        }
    }

    private var inspecting: Binding<Bool> {
        Binding(get: { !resting && chosen != nil }, set: { shown in if !shown { chosen = nil } })
    }

    @ViewBuilder
    private var content: some View {
        switch model.state {
        case .starting, .loading:
            Waiting(text: "Working out the books", identifier: "spending.loading")
        case .signedOut:
            Color.clear
        case .failed(let summary):
            Unavailable(title: "The books could not be worked out", detail: summary)
        case .missing:
            Unavailable(title: "Nothing to show", detail: "There is no spending for you here for that month.")
        case .stopped:
            Unavailable(title: "Hearth's engine stopped", detail: "Quit hearth and open it again.")
        case .ready(let spending):
            SpendingPage(spending: spending, chosen: $chosen)
        }
    }
}

/// The month the screen is on, in the scope bar: this month or one of the eleven before it,
/// the months the answer's twelve are.
private struct MonthMenu: View {
    let model: ScreenModel<Spending>
    let spending: Spending

    var body: some View {
        ScopeMenu(
            symbol: "calendar", text: SpendingWords.monthChoice(spending.period.from, asOf: spending.asOf),
            identifier: "spending.month"
        ) {
            ForEach(spending.columns.reversed()) { column in
                Button(SpendingWords.monthChoice(column.from, asOf: spending.asOf)) {
                    Task { await model.narrow(to: ["month": .text(column.month)]) }
                }
            }
        }
    }
}

private struct SpendingPage: View {
    let spending: Spending
    @Binding var chosen: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                head
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .top, spacing: 36) {
                        ByCategory(spending: spending, chosen: $chosen)
                            .frame(minWidth: 420, maxWidth: .infinity, alignment: .leading)
                        side.frame(width: 340, alignment: .leading)
                    }
                    VStack(alignment: .leading, spacing: 28) {
                        ByCategory(spending: spending, chosen: $chosen)
                        side
                    }
                }
            }
            .padding(.horizontal, FrameMetrics.margin)
            .padding(.top, FrameMetrics.top)
            .padding(.bottom, 28)
        }
        // A scroll view asks for the width its content would like as its least; this asks
        // for none, so an inspector beside it takes its room from the page.
        .frame(minWidth: 0, maxWidth: .infinity)
    }

    /// The headline: what the month cost so far, against the usual; and the pace beside it.
    private var head: some View {
        // The pace beside the headline where both fit, under it where not.
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .bottom, spacing: 24) {
                headline
                Spacer(minLength: 0)
                pace.frame(width: 300).padding(.bottom, 6)
            }
            VStack(alignment: .leading, spacing: 14) {
                headline
                pace.frame(maxWidth: 300)
            }
        }
    }

    private var headline: some View {
        Headline(label: SpendingWords.spent(spending), comparison: comparison) {
            HeadlineFigure(text: Figures.total(spending.spending, currency: spending.currency))
                .accessibilityIdentifier("spending.total")
        }
        .fixedSize()
    }

    @ViewBuilder
    private var pace: some View {
        if spending.usual.month != nil {
            VStack(alignment: .leading, spacing: 8) {
                PaceBar(spending: spending, height: 8)
                HStack {
                    if let byDay = SpendingWords.usualByDay(spending) { Text(byDay) }
                    Spacer(minLength: 8)
                    if let month = SpendingWords.usualMonth(spending) { Text(month) }
                }
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .lineLimit(1)
            }
        }
    }

    private var comparison: HeadlineComparison {
        let said = SpendingWords.comparison(spending)
        let tone: HeadlineComparison.Tone =
            switch SpendingWords.against(spending) {
            case .less: .favourable
            case .more: .unfavourable
            default: .neither
            }
        return HeadlineComparison(change: said.change, tone: tone, against: said.against)
    }

    private var side: some View {
        VStack(alignment: .leading, spacing: 28) {
            TwelveMonths(spending: spending)
            // A heading over nothing says nothing: a month, or a choice of whose money, with no
            // money out that is not spending has no such list.
            if !NotCountedList.lines(spending).isEmpty {
                NotCountedList(spending: spending)
            }
        }
    }
}

/// Every spending category the twelve months book to, indented as the books nest them: its
/// month as a bar, a tick at its usual month, its money and its share.
private struct ByCategory: View {
    let spending: Spending
    @Binding var chosen: String?

    private enum Column {
        static let bar: CGFloat = 150
        static let amount: CGFloat = 84
        static let share: CGFloat = 60
    }

    /// The length every bar and tick is drawn against: the largest month or usual month.
    private var scale: Money {
        spending.categories.flatMap { [$0.amount, $0.usual].compactMap(\.self) }.max() ?? Money(0)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline) {
                SectionHead(title: "By category")
                Spacer(minLength: 8)
                HStack(spacing: 6) {
                    RoundedRectangle(cornerRadius: 1).fill(Palette.ink2).frame(width: 2, height: 12)
                    Text("Usual month")
                }
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
            }
            VStack(spacing: 0) {
                HStack(spacing: 12) {
                    Text("Category").frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                    Text(spending.soFar ? "This month" : "The month").frame(width: Column.bar, alignment: .leading)
                    Text("Amount").frame(width: Column.amount, alignment: .trailing)
                    Text("Share").frame(width: Column.share, alignment: .trailing)
                }
                .rowStyle(.head)
                if spending.categories.isEmpty {
                    Text("No spending in these months")
                        .foregroundStyle(Palette.ink3)
                        .rowStyle()
                }
                // By the household's groups, in its order, each group's figure as the engine
                // sends it; the categories in no group after them.
                let grouped = spending.grouped
                ForEach(Array(grouped.enumerated()), id: \.offset) { _, entry in
                    // The one group of categories in no group heads nothing.
                    let headed = entry.group?.label != nil || grouped.count > 1
                    if headed {
                        groupRow(entry.group)
                    }
                    ForEach(entry.categories) { category in
                        row(category, indent: headed ? 16 : 0)
                    }
                }
                HStack(spacing: 12) {
                    Text("Spending").frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                    Color.clear.frame(width: Column.bar, height: 1)
                    Text(Figures.total(spending.spending, currency: spending.currency))
                        .monospacedDigit()
                        .frame(width: Column.amount, alignment: .trailing)
                    Text(spending.spending.amount > 0 ? "100%" : "")
                        .frame(width: Column.share, alignment: .trailing)
                }
                .rowStyle(.total)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("spending.categories")
    }

    /// A group's own line: its label and its money as the engine sends them.
    private func groupRow(_ group: Spending.Group?) -> some View {
        HStack(spacing: 12) {
            Text(group?.label ?? "No group")
                .fontWeight(.semibold)
                .foregroundStyle(group?.label == nil ? Palette.ink2 : Palette.ink)
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            Color.clear.frame(width: Column.bar, height: 1)
            Text(group.map { Figures.total($0.amount, currency: spending.currency) } ?? "")
                .fontWeight(.semibold)
                .monospacedDigit()
                .frame(width: Column.amount, alignment: .trailing)
            Color.clear.frame(width: Column.share, height: 1)
        }
        .rowStyle()
        .frame(minHeight: 32)
        .accessibilityIdentifier("spending.group.\(group?.label ?? "none")")
    }

    private func row(_ category: Spending.Category, indent: CGFloat) -> some View {
        Button {
            chosen = chosen == category.name ? nil : category.name
        } label: {
            HStack(spacing: 12) {
                HStack(spacing: 6) {
                    if let waiting = category.unreviewed, waiting.rows > 0 {
                        Circle().fill(Palette.warningLine).frame(width: 7, height: 7)
                            .help("\(waiting.rows) not reviewed yet")
                    }
                    Text(category.label).lineLimit(1)
                }
                .padding(.leading, indent)
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                bar(category)
                Text(Figures.total(category.amount, currency: spending.currency))
                    .monospacedDigit()
                    .frame(width: Column.amount, alignment: .trailing)
                Text(SpendingWords.share(category.share))
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .monospacedDigit()
                    .frame(width: Column.share, alignment: .trailing)
            }
            .rowStyle()
            .frame(minHeight: 34)
            .background(chosen == category.name ? Palette.accentBackground : Color.clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(category.usual == nil ? SpendingWords.notEnoughHistory : "")
        .accessibilityIdentifier("spending.category.\(category.label)")
    }

    private func bar(_ category: Spending.Category) -> some View {
        GeometryReader { proxy in
            let width = proxy.size.width
            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 3)
                    .fill(Palette.dataBar)
                    .frame(width: category.amount.amount > 0 ? max(2, width * fraction(category.amount, of: scale)) : 0, height: 8)
                if let usual = category.usual, usual.amount > 0 {
                    RoundedRectangle(cornerRadius: 1)
                        .fill(Palette.ink2)
                        .frame(width: 2, height: 16)
                        .offset(x: min(width * fraction(usual, of: scale), width - 2))
                }
            }
            .frame(maxHeight: .infinity, alignment: .center)
        }
        .frame(width: Column.bar, height: 16)
        .accessibilityHidden(true)
    }
}

/// Twelve months of spending as bars, the month asked drawn as so far, with income as a line.
private struct TwelveMonths: View {
    let spending: Spending

    private func value(_ money: Money) -> Double {
        NSDecimalNumber(decimal: money.amount).doubleValue
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                SectionHead(title: "Twelve months")
                Spacer(minLength: 8)
                HStack(spacing: 12) {
                    HStack(spacing: 6) {
                        RoundedRectangle(cornerRadius: 2).fill(Palette.dataBar).frame(width: 10, height: 10)
                        Text("Spending")
                    }
                    HStack(spacing: 6) {
                        Rectangle().fill(Palette.favourable).frame(width: 14, height: 2)
                        Text("Income")
                    }
                }
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
            }
            Chart(spending.columns) { column in
                BarMark(
                    x: .value("Month", column.month),
                    y: .value("Spending", value(column.spending)),
                    width: .ratio(0.6)
                )
                .foregroundStyle(column.partial ? Palette.dataBarPale : Palette.dataBar)
                .cornerRadius(2)
                LineMark(x: .value("Month", column.month), y: .value("Income", value(column.income)))
                    .foregroundStyle(Palette.favourable)
                    .lineStyle(StrokeStyle(lineWidth: 2, lineJoin: .round))
                PointMark(x: .value("Month", column.month), y: .value("Income", value(column.income)))
                    .foregroundStyle(Palette.favourable)
                    .symbolSize(18)
            }
            .chartXAxis {
                AxisMarks(values: spending.columns.map(\.month)) { value in
                    AxisValueLabel {
                        if let month = value.as(String.self), let column = spending.columns.first(where: { $0.month == month }) {
                            Text(SpendingWords.monthLetter(column).prefix(1))
                                .font(.system(size: 11))
                                .foregroundStyle(Palette.ink3)
                        }
                    }
                }
            }
            .chartYAxis {
                AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { mark in
                    AxisGridLine().foregroundStyle(Palette.line)
                    AxisValueLabel {
                        if let amount = mark.as(Double.self) {
                            Text(amount.formatted(.currency(code: spending.currency).notation(.compactName).precision(.fractionLength(0...1))))
                                .font(.system(size: 11))
                                .foregroundStyle(Palette.ink3)
                        }
                    }
                }
            }
            .frame(height: 170)
            .accessibilityIdentifier("spending.months")
            if spending.soFar {
                Text("\(FrameWords.monthName(spending.period.from)) is so far, to \(Figures.day(spending.period.to)).")
                    .font(.system(size: 11.5))
                    .foregroundStyle(Palette.ink3)
            }
        }
    }
}

/// The month's money out that is not spending, each line leading to its rows.
private struct NotCountedList: View {
    let spending: Spending
    @Environment(Navigator.self) private var navigator

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHead(title: "Not counted as spending")
            VStack(spacing: 0) {
                ForEach(Self.lines(spending)) { line in
                    Button {
                        open(line)
                    } label: {
                        HStack(spacing: 10) {
                            HStack(spacing: 7) {
                                if line.key == "unplaced" {
                                    Circle().fill(Palette.warningLine).frame(width: 7, height: 7)
                                }
                                Text(line.label).lineLimit(1)
                            }
                            .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                            VStack(alignment: .trailing, spacing: 1) {
                                Text(SpendingWords.rows(line))
                                if let left = SpendingWords.leftOut(line) { Text(left) }
                            }
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink3)
                            .fixedSize()
                            Text(Figures.exact(line.amount, currency: spending.currency))
                                .monospacedDigit()
                                .frame(width: 92, alignment: .trailing)
                        }
                        .rowStyle()
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("Show these transactions")
                    .accessibilityIdentifier("spending.notCounted.\(line.key)")
                }
            }
        }
    }

    /// The lines it lists: a line with nothing in it this month says nothing.
    static func lines(_ spending: Spending) -> [Spending.NotCounted] {
        spending.notCounted.filter { $0.rows > 0 || $0.amount.amount != 0 }
    }

    private func open(_ line: Spending.NotCounted) {
        guard let ask = spending.journal(line.leads?["amount"]) else { return }
        navigator.show(
            JournalFilter.StatementRows(label: line.label, categories: [], ask: ask),
            from: spending.period.from, to: spending.period.to)
    }
}

/// One category beside the list: its money, its rows and usual month, and the rows it is made
/// of, as the journal it leads to lists them.
private struct CategoryInspector: View {
    let spending: Spending
    let category: Spending.Category
    let close: () -> Void
    @Environment(Navigator.self) private var navigator
    @State private var journal: JournalModel?

    private var rows: JournalFilter.StatementRows? {
        spending.journal(category.leads?["amount"]).map {
            JournalFilter.StatementRows(label: category.label, categories: [category.name], ask: $0)
        }
    }

    var body: some View {
        InspectorShell(
            eyebrow: "Spending, \(Figures.span(from: spending.period.from, to: spending.period.to))",
            title: category.label,
            figure: Figures.exact(category.amount, currency: spending.currency),
            sub: SpendingWords.categorySub(category, currency: spending.currency),
            close: close
        ) {
            Text("What makes up this number")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.ink2)
                .padding(.top, 16)
                .padding(.bottom, 4)
            if let journal, journal.state == .ready {
                ForEach(journal.entries) { entry in
                    HStack(spacing: 8) {
                        Text(Figures.day(entry.date, asOf: spending.asOf))
                            .font(.system(size: 11.5))
                            .foregroundStyle(Palette.ink3)
                            .frame(width: 46, alignment: .leading)
                        HStack(spacing: 6) {
                            Circle()
                                .fill(entry.unreviewed ? Palette.warningLine : Color.clear)
                                .frame(width: 7, height: 7)
                            Text(entry.payee).lineLimit(1)
                        }
                        .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                        Text(Figures.exactAmount(entry.amount, currency: spending.currency))
                            .monospacedDigit()
                    }
                    .font(.system(size: 12.5))
                    .padding(.horizontal, -6)
                    .rowStyle()
                }
                if journal.hasMore {
                    Text("\(journal.total - journal.entries.count) more in Transactions")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .padding(.top, 6)
                }
            } else {
                ProgressView().controlSize(.small).padding(.top, 8)
            }
            if let rows {
                Button("Show in Transactions") {
                    navigator.show(rows, from: spending.period.from, to: spending.period.to)
                }
                .buttonStyle(LinkButtonStyle())
                .padding(.top, 12)
                .accessibilityIdentifier("spending.inspector.transactions")
            }
            Button("Edit Category") { navigator.edit(category: category.name) }
                .buttonStyle(SmallButtonStyle())
                .padding(.top, 12)
                .help("How it reads, its group and what hearth has learned of it, in Categories")
                .accessibilityIdentifier("spending.inspector.edit")
            if let waiting = SpendingWords.categoryWaiting(category, currency: spending.currency) {
                Text(waiting)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 8)
            }
        }
        .task {
            guard let rows else { return }
            let made = navigator.desk.journal(
                narrowedTo: JournalFilter(period: .range(from: spending.period.from, to: spending.period.to), statement: rows))
            journal = made
            await made.reload()
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("spending.inspector")
    }
}
