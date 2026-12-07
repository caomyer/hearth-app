import HearthKit
import SwiftUI

/// Reports' Summary (`.lavish/hearth-whole.html`, `#reports/summary`): the four summary
/// figures in one strip, then why net worth changed as a list that visibly adds up, from the
/// start through each part to the end, and the income statement in a few lines against the
/// same days a year before, each in the one row style. Whose it reads, what it is set against
/// and what the books do not hold are said in the footnote.
struct SummaryTab: View {
    let summary: StatementSummary
    let withTax: Bool
    @Environment(Navigator.self) private var navigator

    private var currency: String { summary.currency }
    /// Spending, the savings rate and the lines, as the person counts tax: the engine's own.
    private var shown: StatementSummary.Counted { summary.counted(withTax: withTax) }
    /// Whether tax is counted as spending here: the person chose so and the books hold any.
    private var counted: Bool { withTax && summary.scope.taxed }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                figures
                WhyList(summary: summary)
                    .padding(.top, 28)
                SummaryLines(summary: summary, lines: shown.lines)
                    .padding(.top, 28)
            }
            .padding(.horizontal, FrameMetrics.margin)
            .padding(.top, 16)
            .padding(.bottom, 24)
            .frame(maxWidth: 1000, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        // A scroll view asks for the width its content would like as its least; the summary
        // asks for none, so a small window narrows it rather than fold the sidebar away.
        .frame(minWidth: 0, maxWidth: .infinity)
        .footnote(sentences: footnote)
    }

    // MARK: The four figures

    /// Net worth, the savings rate, spending and what the market did: four across where they
    /// fit, two by two where not.
    private var figures: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 0) {
                ForEach(Array(cells.enumerated()), id: \.offset) { index, cell in
                    if index > 0 { Rectangle().fill(Palette.line).frame(width: 1) }
                    cell.frame(minWidth: 150, maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .ruled()
            VStack(spacing: 0) {
                ForEach(0..<2, id: \.self) { row in
                    if row > 0 { Rectangle().fill(Palette.line).frame(height: 1) }
                    HStack(spacing: 0) {
                        cells[row * 2].frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                        Rectangle().fill(Palette.line).frame(width: 1)
                        cells[row * 2 + 1].frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                }
            }
            .ruled()
        }
    }

    private var cells: [FigureCell] {
        [
            FigureCell(
                label: summary.isFloor ? "Net worth, at least" : "Net worth",
                figure: StatementWords.figure(summary.netWorth.now, rate: false, currency: currency),
                change: StatementWords.change(summary.netWorth, currency: currency),
                tone: summary.netWorth.tone, identifier: "statements.netWorth",
                note: summary.netWorth.change == nil ? nil : "since \(Figures.day(summary.period.from))",
                open: sheet, opens: "The balance sheet it is"),
            savedCell,
            FigureCell(
                label: shown.spending.label,
                figure: StatementWords.figure(shown.spending.now, rate: false, currency: currency),
                change: StatementWords.change(shown.spending, currency: currency),
                tone: shown.spending.tone, identifier: "statements.spending",
                note: shown.spending.change == nil ? nil : "against a year before",
                open: rows(shown.spending)),
            FigureCell(
                label: (summary.market?.amount ?? 0) < 0 ? "Market took away" : "Market added",
                figure: summary.market.map { Figures.total(Money(abs($0.amount)), currency: currency) } ?? "\u{2013}",
                change: nil, tone: .quiet, identifier: "statements.market",
                note: "What prices did to what was held"),
        ]
    }

    /// Saved, the engine's: pay less spending and tax, with the savings rate it makes as its
    /// note; the savings rate alone from an engine that does not say what was saved.
    private var savedCell: FigureCell {
        let rate = shown.savingsRate.now.map { StatementWords.rate($0) }
        guard let saved = summary.saved else {
            return FigureCell(
                label: shown.savingsRate.label,
                figure: StatementWords.figure(shown.savingsRate.now, rate: true, currency: currency),
                change: nil, tone: .quiet, identifier: "statements.savingsRate",
                note: shown.savingsRate.before.map { "\(StatementWords.rate($0)) a year before" })
        }
        return FigureCell(
            label: "Saved",
            figure: StatementWords.figure(saved.now, rate: false, currency: currency),
            change: StatementWords.change(saved, currency: currency),
            tone: saved.tone, identifier: "statements.saved",
            note: saved.change != nil ? "against a year before" : rate.map { "\($0) savings rate" },
            open: rows(saved))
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

    // MARK: The footnote

    /// Whose accounts it reads and what it is set against, then what the books do not hold,
    /// then how holdings were valued and what rests on rows nobody reviewed.
    /// Each sentence told what it is (`FootnoteSentence.Kind`): whose accounts it reads and
    /// whom it is without, what the books do not hold, what is priced late, old or not at all,
    /// and what rests on rows nobody reviewed never give way; what it is set against and the
    /// day the prices are from explain, and may.
    private var footnote: [FootnoteSentence] {
        var said: [FootnoteSentence] = []
        func line(_ parts: [(String, FootnoteSentence.Kind)], _ identifier: String) {
            for (index, part) in parts.enumerated() {
                said.append(FootnoteSentence(part.0, part.1, identifier: identifier, startsLine: index == 0))
            }
        }
        line(
            [("\(StatementWords.scope(summary.scope)).", .caveat),
             ("\(StatementWords.against(summary.period, summary.against)).", .explains)],
            "statements.scope")
        line(coverage.map { ($0, .caveat) }, "statements.coverage")
        let valuing = StatementWords.valuing(summary.valuing).map { text in
            (text, text.hasPrefix("Prices from ") ? FootnoteSentence.Kind.explains : .caveat)
        }
        let unreviewed = StatementWords.unreviewed(summary.unreviewed, withTax: counted, currency: currency)
            .map { ($0, FootnoteSentence.Kind.caveat) }
        line(valuing + unreviewed, "statements.notes")
        return said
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
                lines.append("\(valued.account) comes in on \(day), when it was first valued; what it moved before then is taken back out under Before it was first valued.")
            } else {
                lines.append("\(valued.account) was first valued on \(day), so it comes in on that day, under First valued in this period.")
            }
        }
        if summary.scope.awaiting > 0 {
            lines.append("A balance is not known yet, so net worth and why it changed are not shown.")
        }
        return lines
    }
}

extension View {
    /// Between two hairlines, as the summary's strip of figures is.
    fileprivate func ruled() -> some View {
        overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
            .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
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

/// One of the four summary figures: what it is, the figure, its change in words and colour,
/// and what the change is over.
private struct FigureCell: View {
    let label: String
    let figure: String
    let change: String?
    let tone: Tone
    let identifier: String
    var note: String? = nil
    var open: (() -> Void)? = nil
    /// What opening it shows, as its help.
    var opens: String = "Show these transactions"

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
            if let open {
                Button(action: open) { number }
                    .buttonStyle(.plain)
                    .help(opens)
                    .accessibilityIdentifier(identifier)
            } else {
                number.accessibilityIdentifier(identifier)
            }
            HStack(spacing: 5) {
                if let change {
                    Text(change)
                        .fontWeight(tone == .quiet ? .regular : .semibold)
                        .foregroundStyle(ToneColour.of(tone))
                        .accessibilityLabel([change, note, StatementWords.meaning(tone)].compactMap(\.self).joined(separator: ", "))
                }
                if let note {
                    Text(note)
                        .foregroundStyle(Palette.ink3)
                        .accessibilityHidden(change != nil)
                }
            }
            .font(.system(size: 12))
            .monospacedDigit()
            .lineLimit(1)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 14)
    }

    private var number: some View {
        Text(figure)
            .font(.system(size: 24, weight: .semibold))
            .tracking(-0.36)
            .monospacedDigit()
            .foregroundStyle(Palette.ink)
            .lineLimit(1)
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

/// Why net worth changed, as a list that visibly adds up: the start, each part with a bar from
/// where the last one ended, the change they make, and the end; then whether that is the
/// balance sheet, any difference shown, never hidden.
private struct WhyList: View {
    let summary: StatementSummary

    /// The bars' room beside the figures.
    private static let bars: CGFloat = 220

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                SectionHead(title: "Why net worth changed", sub: Figures.span(from: summary.period.from, to: summary.period.to))
                if summary.why != nil {
                    legend.fixedSize()
                }
            }
            .padding(.bottom, 6)
            if let why = summary.why {
                let parts = parts(why)
                let scale = Waterfall(parts: parts.map { ($0.amount, $0.indent) })
                line("Net worth, \(Figures.day(summary.period.from, asOf: summary.asOf))", total(why.start))
                    .rowStyle(.row)
                ForEach(Array(parts.enumerated()), id: \.element.key) { index, part in
                    line(part.label, signed(part.amount), bar: scale.bar(index, width: Self.bars), indent: part.indent)
                        .rowStyle(.row)
                        .accessibilityIdentifier("statements.why.\(part.key)")
                }
                if let change = summary.netWorth.change {
                    line("Change", signed(change), bar: scale.whole(width: Self.bars), bold: true)
                        .rowStyle(.total)
                }
                line("Net worth, \(Figures.day(summary.period.to, asOf: summary.asOf))", total(why.end), bold: true)
                    .rowStyle(.total)
                // Each part read only as a total its owners share: outside the change, which is of
                // the accounts read in full, and leading nowhere, the engine's reason its help.
                ForEach(summary.shared ?? []) { part in
                    shared(part)
                }
                adds(why)
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    .padding(.top, 8)
                    .padding(.trailing, 8)
            } else {
                Text("Not known yet: a balance behind it has not arrived.")
                    .foregroundStyle(Palette.ink2)
                    .rowStyle(.row)
            }
        }
    }

    private func shared(_ part: StatementSummary.Shared) -> some View {
        HStack(spacing: 12) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: "lock")
                    .font(.system(size: 11))
                    .foregroundStyle(Palette.privacy)
                    .accessibilityHidden(true)
                Text(StatementWords.sharedLine(part.name))
                    .foregroundStyle(Palette.ink2)
                    .truncationMode(.tail)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Color.clear.frame(width: Self.bars, height: 1)
            Text(part.change.map(signed) ?? "Not known")
                .monospacedDigit()
                .foregroundStyle(part.change == nil ? Palette.ink3 : Palette.ink2)
                .frame(minWidth: 96, alignment: .trailing)
        }
        .font(.system(size: 13))
        .rowStyle(.row)
        .help(StatementWords.leadsNowhere(part.why, name: part.name))
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("statements.why.shared.\(part.name)")
    }

    private var legend: some View {
        HStack(spacing: 14) {
            swatch(Palette.favourable, "Added")
            swatch(Palette.unfavourable, "Took away")
        }
        .font(.system(size: 12))
        .foregroundStyle(Palette.ink2)
        .accessibilityHidden(true)
    }

    private func swatch(_ colour: Color, _ text: String) -> some View {
        HStack(spacing: 5) {
            RoundedRectangle(cornerRadius: 2).fill(colour.opacity(0.8)).frame(width: 9, height: 9)
            Text(text)
        }
    }

    /// One step of the list: what it is, its bar, and its amount.
    private func line(
        _ label: String, _ amount: String, bar: Waterfall.Bar? = nil, indent: Bool = false, bold: Bool = false
    ) -> some View {
        HStack(spacing: 12) {
            Text(label)
                .foregroundStyle(indent ? Palette.ink2 : Palette.ink)
                .padding(.leading, indent ? 14 : 0)
                .frame(maxWidth: .infinity, alignment: .leading)
            ZStack(alignment: .leading) {
                if let bar {
                    Rectangle().fill(Palette.line).frame(width: 1, height: 14).offset(x: bar.zero)
                    RoundedRectangle(cornerRadius: 2)
                        .fill(bar.colour)
                        .frame(width: max(1, bar.width), height: 12)
                        .offset(x: bar.start)
                }
            }
            .frame(width: Self.bars, alignment: .leading)
            .accessibilityHidden(true)
            Text(amount)
                .monospacedDigit()
                .foregroundStyle(amountColour(amount, indent: indent))
                .frame(minWidth: 96, alignment: .trailing)
        }
        .font(.system(size: indent ? 12.5 : 13, weight: bold ? .semibold : .regular))
        .accessibilityElement(children: .combine)
    }

    private func amountColour(_ amount: String, indent: Bool) -> Color {
        if indent { return Palette.ink2 }
        if amount.hasPrefix("+") { return Palette.favourable }
        return Palette.ink
    }

    /// Each part as the engine gave it, those written as nothing left out, the others under
    /// Other where they make it up.
    private func parts(_ why: StatementSummary.Why) -> [Part] {
        var found: [Part] = []
        if shownAsMoreThanNothing(why.firstValued) {
            found.append(Part(key: "firstValued", label: "First valued in this period", amount: why.firstValued))
        }
        found.append(Part(key: "saved", label: "Saved from work", amount: why.saved))
        found.append(Part(key: "investmentIncome", label: "Investment income", amount: why.investmentIncome))
        if let market = why.market {
            found.append(Part(key: "market", label: "Market movement", amount: market))
        }
        found.append(Part(key: "other", label: "Other", amount: why.other))
        for part in why.others where shownAsMoreThanNothing(part.amount) {
            found.append(Part(key: "other." + part.key, label: part.label, amount: part.amount, indent: true))
        }
        return found
    }

    private struct Part {
        let key: String
        let label: String
        let amount: Money
        var indent = false
    }

    @ViewBuilder
    private func adds(_ why: StatementSummary.Why) -> some View {
        if abs(why.difference.amount) >= Decimal(string: "0.005")! {
            Text("Difference \(Figures.cents(why.difference, currency: summary.currency)): an amount with no price to convert it.")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.unfavourable)
                .accessibilityIdentifier("statements.why.difference")
        } else {
            Label("Matches the balance sheet", systemImage: "checkmark")
                .font(.system(size: 12))
                .foregroundStyle(Palette.favourable)
                .accessibilityIdentifier("statements.why.difference")
        }
    }

    private func total(_ amount: Money) -> String {
        Figures.total(amount, currency: summary.currency)
    }

    /// A part of the change in whole units with its sign: "+60,700", "−777".
    private func signed(_ amount: Money) -> String {
        let text = Figures.total(Money(abs(amount.amount)), currency: summary.currency)
        if text.allSatisfy({ !("1"..."9").contains($0) }) { return text }
        return (amount.amount < 0 ? "\u{2212}" : "+") + text
    }

    /// Whether an amount written in whole units, as these lines are, reads as more than
    /// nothing: never a line that says "$0".
    private func shownAsMoreThanNothing(_ amount: Money) -> Bool {
        signed(amount) != Figures.total(Money(0), currency: summary.currency)
    }
}

/// Where each part's bar is drawn, each from where the one before it ended, so the bars show
/// the parts adding up to the change. Drawing alone: every figure beside a bar is the engine's,
/// and no figure is worked out from these.
private struct Waterfall {
    /// Each part's bar from and to, as drawn, in the parts' own order.
    private let spans: [(from: Double, to: Double)]
    /// Where the last part ended: the whole change, as drawn.
    private let end: Double
    private let low: Double
    private let high: Double
    /// A part that makes up the one before it (`Other`'s) is drawn from that part's own start,
    /// and moves nothing on: the part it makes up has drawn it already.
    init(parts: [(amount: Money, nested: Bool)]) {
        var at = 0.0
        var within = 0.0
        var spans: [(Double, Double)] = []
        for part in parts {
            let size = NSDecimalNumber(decimal: part.amount.amount).doubleValue
            if part.nested {
                spans.append((within, within + size))
                within += size
            } else {
                within = at
                spans.append((at, at + size))
                at += size
            }
        }
        self.spans = spans
        end = at
        let ends: [Double] = spans.map(\.0) + spans.map(\.1) + [0]
        low = ends.min() ?? 0
        high = max(ends.max() ?? 0, low + 1)
    }

    struct Bar {
        let start: CGFloat
        let width: CGFloat
        let zero: CGFloat
        let colour: Color
    }

    func bar(_ index: Int, width: CGFloat) -> Bar? {
        guard spans.indices.contains(index) else { return nil }
        let (from, to) = spans[index]
        return bar(from: from, to: to, width: width, colour: to >= from ? Palette.favourable : Palette.unfavourable)
    }

    /// The whole change, from nothing to where the last part ended.
    func whole(width: CGFloat) -> Bar? {
        guard !spans.isEmpty else { return nil }
        return bar(from: 0, to: end, width: width, colour: Palette.ink2)
    }

    private func bar(from: Double, to: Double, width: CGFloat, colour: Color) -> Bar {
        let scale = Double(width) / (high - low)
        let start = (min(from, to) - low) * scale
        let size = abs(to - from) * scale
        return Bar(start: CGFloat(start), width: CGFloat(size), zero: CGFloat((0 - low) * scale), colour: colour.opacity(0.8))
    }
}

/// The income statement in a few lines, this period beside the same days a year before, in
/// the one row style; a line that adds up rows opens them.
private struct SummaryLines: View {
    let summary: StatementSummary
    /// The lines as the person counts tax (`StatementSummary.counted`).
    let lines: [StatementLine]
    @Environment(Navigator.self) private var navigator

    /// Whether the books hold the same days a year before, so there is anything to set against.
    private var compared: Bool { summary.againstCovered }

    private enum Column {
        static let figure: CGFloat = 104
        static let change: CGFloat = 150
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionHead(title: "Income and spending", sub: compared ? "Against the same days a year before" : nil)
                .padding(.bottom, 6)
            HStack(spacing: 12) {
                Text("").frame(maxWidth: .infinity)
                Text(String(summary.period.to.year)).frame(width: Column.figure, alignment: .trailing)
                if compared {
                    Text(String(summary.against.to.year)).frame(width: Column.figure, alignment: .trailing)
                    Text("Change").frame(width: Column.change, alignment: .trailing)
                }
            }
            .rowStyle(.head)
            ForEach(lines) { line in
                HStack(spacing: 12) {
                    Text(line.label)
                        .foregroundStyle(line.depth > 0 ? Palette.ink2 : Palette.ink)
                        .padding(.leading, CGFloat(line.depth) * 14)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    figure(line).frame(width: Column.figure, alignment: .trailing)
                    if compared {
                        Text(StatementWords.figure(line.before, rate: line.isRate, currency: summary.currency))
                            .foregroundStyle(Palette.ink2)
                            .frame(width: Column.figure, alignment: .trailing)
                        Text(StatementWords.change(line, currency: summary.currency) ?? "")
                            .fontWeight(line.tone == .quiet ? .regular : .semibold)
                            .foregroundStyle(ToneColour.of(line.tone))
                            .frame(width: Column.change, alignment: .trailing)
                            .accessibilityLabel(
                                [StatementWords.change(line, currency: summary.currency), StatementWords.meaning(line.tone)]
                                    .compactMap(\.self).joined(separator: ", "))
                    }
                }
                .monospacedDigit()
                .rowStyle(line.total ? .total : .row)
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("statements.line.\(line.key)")
            }
        }
    }

    @ViewBuilder
    private func figure(_ line: StatementLine) -> some View {
        let text = StatementWords.figure(line.now, rate: line.isRate, currency: summary.currency)
        if line.categories.isEmpty {
            Text(text)
        } else {
            Button(text) { navigator.showRows(of: line, in: summary) }
                .buttonStyle(.plain)
                .foregroundStyle(Palette.ink)
                .help("Show these transactions")
        }
    }
}
