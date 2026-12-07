import HearthKit
import SwiftUI

/// Investments' allocation (`.lavish/hearth-whole.html`, `#investments`): what the holdings
/// listed are worth by class of asset at market value, as one stacked bar and its legend, each
/// class with its share and its value, as the engine sends them, "Unclassified" among them
/// where nothing says the class; then how many holdings no class holds, where any. The bar's
/// lengths are drawing alone: every figure beside them is the engine's.
struct AllocationSection: View {
    let allocation: Holdings.Allocation
    let currency: String
    /// How many columns the legend is laid in.
    let columns: Int

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            // The engine values the classes at market value alone, whichever the scope bar says.
            SectionHead(title: "Allocation", sub: "At market value")
            if !allocation.classes.isEmpty {
                bar
                    .padding(.top, 10)
                legend
                    .padding(.top, 10)
            }
            if let unclassed = InvestmentsWords.unclassed(allocation) {
                Text(unclassed)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .padding(.top, 8)
                    .accessibilityIdentifier("holdings.allocation.unpriced")
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("holdings.allocation")
    }

    /// Each class a length of the bar, by its share, two points apart.
    private var bar: some View {
        GeometryReader { proxy in
            let gaps = CGFloat(max(allocation.classes.count - 1, 0)) * Self.gap
            let room = max(proxy.size.width - gaps, 0)
            HStack(spacing: Self.gap) {
                ForEach(Array(allocation.classes.enumerated()), id: \.element.id) { index, found in
                    Swatch(label: found.label, index: index)
                        .frame(width: max(room * share(found), 1))
                        .help(help(found))
                }
            }
        }
        .frame(height: 12)
        .clipShape(RoundedRectangle(cornerRadius: 4))
        .accessibilityHidden(true)
    }

    private var legend: some View {
        LazyVGrid(
            columns: Array(repeating: GridItem(.flexible(), spacing: 16, alignment: .topLeading), count: columns),
            alignment: .leading, spacing: 8
        ) {
            ForEach(Array(allocation.classes.enumerated()), id: \.element.id) { index, found in
                VStack(alignment: .leading, spacing: 2) {
                    HStack(alignment: .center, spacing: 7) {
                        Swatch(label: found.label, index: index)
                            .frame(width: 10, height: 10)
                            .clipShape(RoundedRectangle(cornerRadius: 2))
                        Text(found.label)
                            .foregroundStyle(Palette.ink)
                            .lineLimit(1)
                            .truncationMode(.tail)
                        Spacer(minLength: 4)
                        if let share = found.share {
                            Text(InvestmentsWords.share(share))
                                .fontWeight(.medium)
                                .foregroundStyle(Palette.ink2)
                                .monospacedDigit()
                                .fixedSize()
                        }
                    }
                    .font(.system(size: 12.5))
                    if let value = found.value {
                        Text(Figures.total(value, currency: currency))
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink3)
                            .monospacedDigit()
                            .padding(.leading, 17)
                    }
                }
                .help(help(found))
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("holdings.allocation.\(found.label)")
            }
        }
    }

    private static let gap: CGFloat = 2

    /// A class's share as a length: the engine's ratio, drawn.
    private func share(_ found: Holdings.Allocation.Class) -> CGFloat {
        CGFloat(NSDecimalNumber(decimal: found.share?.amount ?? 0).doubleValue)
    }

    private func help(_ found: Holdings.Allocation.Class) -> String {
        var said = found.label
        if let holdings = found.holdings {
            said += ", \(holdings == 1 ? "1 holding" : "\(holdings.formatted()) holdings")"
        }
        if InvestmentsWords.isUnclassified(found.label) {
            said += ". Hearth knows a holding's class only from the asset-class your ledger gives its commodity, and nothing says this one's."
        }
        return said
    }
}

/// A class's colour, by its place among the classes: cash its own grey, "Unclassified" hatched,
/// as a class nothing says, every other the next of the design's series.
private struct Swatch: View {
    let label: String
    let index: Int

    var body: some View {
        if InvestmentsWords.isUnclassified(label) {
            Hatched()
        } else if label == "Cash" {
            Rectangle().fill(Palette.seriesCash)
        } else {
            Rectangle().fill(Palette.series[index % Palette.series.count])
        }
    }
}

/// Fine diagonal lines on a quiet ground: what nothing says the class of.
private struct Hatched: View {
    var body: some View {
        Canvas { context, size in
            context.fill(Path(CGRect(origin: .zero, size: size)), with: .color(Palette.line))
            var lines = Path()
            var x: CGFloat = -size.height
            while x < size.width + size.height {
                lines.move(to: CGPoint(x: x, y: size.height))
                lines.addLine(to: CGPoint(x: x + size.height, y: 0))
                x += 5
            }
            context.stroke(lines, with: .color(Palette.control.opacity(0.6)), lineWidth: 1.2)
        }
    }
}

/// A holding's lots in one account, in the inspector: the day each was bought, its units and
/// what it cost, and their total, the holding's units and cost as the engine gave them; or
/// that they are not known, where any of it was booked with no lot.
struct HoldingLots: View {
    let lots: PriceHistory.AccountLots
    let held: Holdings.Held
    let currency: String

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Lots")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.ink2)
                .padding(.top, 16)
                .padding(.bottom, 4)
                .accessibilityAddTraits(.isHeader)
            if lots.known {
                ForEach(Array(lots.lots.enumerated()), id: \.offset) { _, lot in
                    line(
                        lot.day.map { Figures.date($0) } ?? "", units: lot.units,
                        total: lot.total.map { Figures.cents($0, currency: currency) } ?? ""
                    )
                    .rowStyle(.row)
                    .help(lot.cost.map { "\(Figures.cents($0, currency: currency)) a unit" } ?? "")
                }
                if let cost = held.cost {
                    line("Cost", units: held.units, total: Figures.cents(cost, currency: currency), bold: true)
                        .rowStyle(.total)
                }
            } else {
                VStack(alignment: .leading, spacing: 2) {
                    Text(InvestmentsWords.lotsNotKnown)
                        .foregroundStyle(Palette.ink2)
                    Text(InvestmentsWords.lotsNotKnownWhy)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .font(.system(size: 12.5))
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("price.lotsNotKnown")
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("price.lots")
    }

    /// A lot, or their total: what it is over how many units, and what it cost at its right,
    /// two lines in the inspector's narrow width rather than three columns cut.
    private func line(_ day: String, units: Quantity?, total: String, bold: Bool = false) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            VStack(alignment: .leading, spacing: 1) {
                Text(day)
                    .font(.system(size: 12.5, weight: bold ? .semibold : .regular))
                    .foregroundStyle(bold ? Palette.ink : Palette.ink2)
                if let units {
                    Text("\(Figures.units(units)) units")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .monospacedDigit()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Text(total)
                .font(.system(size: 12.5, weight: bold ? .semibold : .regular))
                .monospacedDigit()
                .fixedSize()
        }
        .padding(.vertical, 5)
        .padding(.horizontal, -6)
        .accessibilityElement(children: .combine)
    }
}
