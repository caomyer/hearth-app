import Charts
import HearthKit
import SwiftUI

/// Net worth at the end of each month, ending today, as Home draws it under the figure: one
/// line over a faint area, today's point marked, its scale at the left.
struct NetWorthChart: View {
    let points: [Overview.Point]
    let currency: String
    var height: CGFloat = 142

    var body: some View {
        Chart(points, id: \.day) { point in
            AreaMark(
                x: .value("Month end", point.day.date()),
                yStart: .value("Floor", floor),
                yEnd: .value("Net worth", value(point))
            )
            .foregroundStyle(Palette.accent.opacity(0.08))
            LineMark(
                x: .value("Month end", point.day.date()),
                y: .value("Net worth", value(point))
            )
            .foregroundStyle(Palette.accent)
            .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
            if point.day == points.last?.day {
                PointMark(
                    x: .value("Month end", point.day.date()),
                    y: .value("Net worth", value(point))
                )
                .symbol {
                    Circle()
                        .fill(Palette.accent)
                        .frame(width: 8, height: 8)
                        .overlay(Circle().strokeBorder(Palette.surface, lineWidth: 2).frame(width: 10, height: 10))
                }
            }
        }
        .chartYScale(domain: floor...ceiling)
        .chartYAxis {
            AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { mark in
                AxisGridLine().foregroundStyle(Palette.line)
                AxisValueLabel {
                    if let amount = mark.as(Double.self) {
                        Text(compact(amount))
                            .font(.system(size: 11))
                            .foregroundStyle(Palette.ink3)
                    }
                }
            }
        }
        .chartXAxis {
            // From the first point, with the year wherever a new one starts (`ChartTicks`).
            let ticks = ChartTicks.pick(points.map(\.day), most: 5)
            AxisMarks(values: ticks.map { $0.date() }) { value in
                AxisValueLabel(anchor: value.index == 0 ? .topLeading : .top) {
                    Text(ChartTicks.label(ticks[value.index], isFirst: value.index == 0))
                        .font(.system(size: 11))
                        .foregroundStyle(Palette.ink3)
                }
            }
        }
        .frame(height: height)
        .accessibilityIdentifier("overview.history")
    }

    /// The scale's bottom and top: the lowest and highest month end with a twelfth of their
    /// spread around them, so the line never runs along an edge. Where to draw, never a figure
    /// anyone reads.
    private var floor: Double {
        let values = points.map(value)
        let low = values.min() ?? 0
        return low - spread(values)
    }

    private var ceiling: Double {
        let values = points.map(value)
        let high = values.max() ?? 0
        return high + spread(values)
    }

    private func spread(_ values: [Double]) -> Double {
        let span = (values.max() ?? 0) - (values.min() ?? 0)
        return span > 0 ? span / 12 : max(abs(values.first ?? 1) / 20, 1)
    }

    /// A chart places marks by a binary number; the figures people read never pass through one.
    private func value(_ point: Overview.Point) -> Double {
        NSDecimalNumber(decimal: point.value.amount).doubleValue
    }

    private func compact(_ amount: Double) -> String {
        amount.formatted(
            .currency(code: currency).notation(.compactName).precision(.fractionLength(0...1)))
    }
}
