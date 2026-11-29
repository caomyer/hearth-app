import Charts
import HearthKit
import SwiftUI

/// What one account held at the end of each month the books know it on, ending on the day its
/// data is known through, as its page shows it: the line ends on the balance written above it.
/// The title says what the chart is of and, when that last day is not today, the day it is as
/// of; the line is the data and carries no colour of its own. A carried account's months before
/// its cut-over are its imported ledger's own figures, drawn dashed and said so.
struct BalanceChart: View {
    let points: [AccountPage.Point]
    let currency: String
    /// The books' own day: a line ending before it says the day it is as of.
    let asOf: Day
    var height: CGFloat = 140

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(Palette.ink3)
                .accessibilityIdentifier("account.history.title")
            Chart {
                ForEach(Array(points.enumerated()), id: \.offset) { index, point in
                    // A dashed line from the ledger's own months up to the first of the bank's,
                    // and a solid one from there.
                    if point.ledger || points.indices.contains(index - 1) && points[index - 1].ledger {
                        LineMark(
                            x: .value("Month end", day(point).date()),
                            y: .value("Balance", value(point)),
                            series: .value("From", "ledger")
                        )
                        .foregroundStyle(Palette.chartLine)
                        .lineStyle(StrokeStyle(lineWidth: 2, dash: [4, 3]))
                    }
                    if !point.ledger {
                        LineMark(
                            x: .value("Month end", day(point).date()),
                            y: .value("Balance", value(point)),
                            series: .value("From", "books")
                        )
                        .foregroundStyle(Palette.chartLine)
                        .lineStyle(StrokeStyle(lineWidth: 2))
                    }
                }
                if let last = points.last {
                    PointMark(
                        x: .value("Month end", day(last).date()),
                        y: .value("Balance", value(last))
                    )
                    .foregroundStyle(Palette.chartLine)
                    .symbolSize(40)
                }
            }
            .chartYScale(domain: .automatic(includesZero: false))
            .chartYAxis {
                AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) { mark in
                    AxisGridLine().foregroundStyle(Palette.chartGrid)
                    AxisValueLabel {
                        if let amount = mark.as(Double.self) {
                            Text(compact(amount)).foregroundStyle(Palette.ink3)
                        }
                    }
                }
            }
            .chartXAxis {
                // From the first point, with the year wherever a new one starts (`ChartTicks`).
                let ticks = ChartTicks.pick(points.map(day), most: 4)
                AxisMarks(values: ticks.map { $0.date() }) { value in
                    AxisValueLabel(anchor: value.index == 0 ? .topLeading : .top) {
                        Text(ChartTicks.label(ticks[value.index], isFirst: value.index == 0))
                            .foregroundStyle(Palette.ink3)
                    }
                }
            }
            .frame(height: height)
            .accessibilityLabel(summary)
            .accessibilityIdentifier("account.history")
            ForEach(notes, id: \.self) { note in
                Text(note)
                    .font(.system(size: 11))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// "Balance, end of each month", with "at least" where a holding has no price, and the day
    /// it is as of where that is not today.
    private var title: String {
        var text = "Balance, end of each month"
        if points.contains(where: \.isFloor) { text += ", at least" }
        if let last = points.last, day(last) != asOf {
            text += ", as of \(Figures.day(day(last), asOf: asOf))"
        }
        return text
    }

    /// What the line's marks mean, where any is drawn.
    private var notes: [String] {
        var notes: [String] = []
        if let first = points.first(where: { !$0.ledger }), points.contains(where: \.ledger) {
            notes.append("Dashed, before \(Figures.day(day(first), asOf: asOf)): from your ledger.")
        }
        // A securities account's last point is its balance at the newest prices, whatever day
        // its holdings are known through.
        if let last = points.last, let priced = last.priced, priced != day(last) {
            notes.append("Its last point is at \(Figures.day(priced, asOf: asOf)) prices.")
        }
        if points.contains(where: \.reconciling) {
            notes.append("It includes a difference with its bank that nobody has confirmed yet.")
        }
        return notes
    }

    /// What the line says, for whoever cannot see it: where it starts and where it ends.
    private var summary: String {
        guard let first = points.first, let last = points.last else { return "No balance over time" }
        let from = Figures.cents(first.value, currency: currency)
        let to = Figures.cents(last.value, currency: currency)
        return "Balance from \(from) on \(Figures.day(day(first))) to \(to) on \(Figures.day(day(last)))"
    }

    /// A point's day. Only a page that draws a line draws this chart, and every point of a line
    /// has its day (`AccountPage.hasLine`): a point without one is the lone balance of a viewer
    /// not shown when the account last moved, which is never drawn.
    private func day(_ point: AccountPage.Point) -> Day { point.day ?? asOf }

    /// A chart places marks by a binary number; the figures people read never pass through one.
    private func value(_ point: AccountPage.Point) -> Double {
        NSDecimalNumber(decimal: point.value.amount).doubleValue
    }

    /// With a true minus, as every figure the app writes has (`Figures`).
    private func compact(_ amount: Double) -> String {
        let text = abs(amount).formatted(
            .currency(code: currency).notation(.compactName).precision(.fractionLength(0...1)))
        return amount < 0 ? "\u{2212}" + text : text
    }
}
