import Charts
import HearthKit
import SwiftUI

/// What one account held at the end of each month the books know it on, ending today, as its
/// page shows it: the line ends on the balance written above it. The title says what the chart
/// is of; the line is the data and carries no colour of its own.
struct BalanceChart: View {
    let points: [AccountPage.Point]
    let currency: String
    /// Some point leaves out a holding with no price, so the line is at least what it shows.
    let floor: Bool
    var height: CGFloat = 140

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(floor ? "Balance, end of each month, at least" : "Balance, end of each month")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(Palette.ink3)
            Chart(points, id: \.day) { point in
                LineMark(
                    x: .value("Month end", point.day.date()),
                    y: .value("Balance", value(point))
                )
                .foregroundStyle(Palette.chartLine)
                .lineStyle(StrokeStyle(lineWidth: 2))
                if point.day == points.last?.day {
                    PointMark(
                        x: .value("Month end", point.day.date()),
                        y: .value("Balance", value(point))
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
                let ticks = ChartTicks.pick(points.map(\.day), most: 4)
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
        }
    }

    /// What the line says, for whoever cannot see it: where it starts and where it ends.
    private var summary: String {
        guard let first = points.first, let last = points.last else { return "No balance over time" }
        let from = Figures.cents(first.value, currency: currency)
        let to = Figures.cents(last.value, currency: currency)
        return "Balance from \(from) on \(Figures.day(first.day)) to \(to) on \(Figures.day(last.day))"
    }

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
