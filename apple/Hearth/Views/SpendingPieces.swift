import HearthKit
import SwiftUI

/// Pieces Home and Spending both draw from the engine's spending answer (`Spending`): the
/// pace of a month against its usual, the row of three, and the top categories.

/// Where a figure stands against the usual month, as a length: the month so far filled, a
/// tick at the usual by this day. Drawn only where the books hold a usual month; how long is
/// a matter of drawing, never a figure anyone reads.
struct PaceBar: View {
    let spending: Spending
    var height: CGFloat = 6

    var body: some View {
        if let month = spending.usual.month, month.amount > 0 {
            GeometryReader { proxy in
                let width = proxy.size.width
                ZStack(alignment: .leading) {
                    Capsule().fill(Palette.sunk)
                    Capsule()
                        .fill(Palette.dataBar)
                        .frame(width: width * fraction(spending.spending, of: month))
                    if spending.soFar, let byDay = spending.usual.byDay {
                        RoundedRectangle(cornerRadius: 1)
                            .fill(Palette.ink2)
                            .frame(width: 2, height: height + 6)
                            .offset(x: width * fraction(byDay, of: month) - 1)
                    }
                }
            }
            .frame(height: height)
            .accessibilityHidden(true)
        }
    }
}

/// How far one figure is along another, for drawing alone, held between nothing and whole.
func fraction(_ part: Money, of whole: Money) -> CGFloat {
    guard whole.amount > 0 else { return 0 }
    let ratio = NSDecimalNumber(decimal: part.amount / whole.amount).doubleValue
    return CGFloat(min(max(ratio, 0), 1))
}

/// Home's row of three: what the month has cost so far, against its pace, what came in, and
/// what was saved, each opening Spending.
struct MonthTiles: View {
    let spending: Spending
    @Environment(Navigator.self) private var navigator

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            tile("Spent so far", spending.spending, identifier: "home.spent", first: true) {
                PaceBar(spending: spending)
                    .padding(.top, 12)
                    .padding(.bottom, 9)
                Text(spentSub)
                    .tileSub()
            }
            divider
            tile("Income", spending.income, identifier: "home.income") {
                Text(SpendingWords.incomeOf).tileSub().padding(.top, 17)
            }
            divider
            if let saved = spending.saved {
                tile("Saved", saved, identifier: "home.saved") {
                    Text(SpendingWords.savedOf).tileSub().padding(.top, 17)
                }
            }
        }
        .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
    }

    private var divider: some View {
        Rectangle().fill(Palette.line).frame(width: 1)
    }

    /// Under the spent figure: the usual by this day, or why there is none.
    private var spentSub: String {
        SpendingWords.usualByDay(spending) ?? SpendingWords.usualMonth(spending) ?? "Not enough history yet"
    }

    private func tile<Below: View>(
        _ label: String, _ figure: Money, identifier: String, first: Bool = false,
        @ViewBuilder below: () -> Below
    ) -> some View {
        Button {
            navigator.go(to: .spending)
        } label: {
            VStack(alignment: .leading, spacing: 0) {
                Text(label)
                    .font(.system(size: 12.5))
                    .foregroundStyle(Palette.ink2)
                Text(Figures.total(figure, currency: spending.currency))
                    .font(.system(size: 24, weight: .semibold))
                    .tracking(-0.36)
                    .monospacedDigit()
                    .foregroundStyle(Palette.ink)
                    .lineLimit(1)
                    .padding(.top, 3)
                    .accessibilityIdentifier(identifier)
                below()
            }
            .padding(.leading, first ? 0 : 16)
            .padding(.trailing, 16)
            .padding(.top, 12)
            .padding(.bottom, 14)
            .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help("Open Spending")
    }
}

extension Text {
    /// The quiet line under a tile's figure.
    fileprivate func tileSub() -> some View {
        font(.system(size: 12))
            .foregroundStyle(Palette.ink3)
            .lineLimit(2)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// The month's largest categories on Home, each a bar against the largest, opening its
/// category on Spending; and how many more there are.
struct TopCategories: View {
    let spending: Spending
    var count = 5
    @Environment(Navigator.self) private var navigator

    private var top: [Spending.Category] {
        Array(spending.categories.filter { $0.amount.amount > 0 }.sorted { $0.amount > $1.amount }.prefix(count))
    }

    private var more: Int {
        spending.categories.filter { $0.amount.amount > 0 }.count - top.count
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHead(
                title: "Top categories",
                sub: SpendingWords.monthChoice(spending.period.from, asOf: spending.asOf),
                link: SectionHead.Link(title: "All spending", identifier: "home.allSpending") {
                    navigator.go(to: .spending)
                })
            VStack(spacing: 0) {
                if top.isEmpty {
                    Text("Nothing spent yet this month")
                        .foregroundStyle(Palette.ink3)
                        .rowStyle()
                }
                ForEach(top) { category in
                    Button {
                        navigator.spendingFocus = category.name
                        navigator.go(to: .spending)
                    } label: {
                        HStack(spacing: 12) {
                            Text(category.label)
                                .lineLimit(1)
                                .frame(width: 96, alignment: .leading)
                            GeometryReader { proxy in
                                RoundedRectangle(cornerRadius: 3)
                                    .fill(Palette.dataBar)
                                    .frame(
                                        width: max(2, proxy.size.width * fraction(category.amount, of: top[0].amount)),
                                        height: 8)
                                    .frame(maxHeight: .infinity, alignment: .center)
                            }
                            .frame(height: 8)
                            Text(Figures.total(category.amount, currency: spending.currency))
                                .monospacedDigit()
                                .frame(width: 72, alignment: .trailing)
                        }
                        .rowStyle()
                        .frame(minHeight: 34)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("home.category.\(category.label)")
                }
                if more > 0 {
                    Button {
                        navigator.go(to: .spending)
                    } label: {
                        Text(more == 1 ? "1 more category" : "\(more) more categories")
                            .font(.system(size: 12))
                            .foregroundStyle(Palette.ink3)
                            .rowStyle()
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }
}
