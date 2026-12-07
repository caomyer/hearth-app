import HearthKit
import SwiftUI

/// Home's latest five rows of the viewer's journal, each as the journal tells it, each opening
/// in Transactions on its own day, chosen (`.lavish/hearth-whole.html`, `#home`, "Latest").
struct LatestRows: View {
    let entries: [Entry]
    let currency: String
    let asOf: Day
    @Environment(Navigator.self) private var navigator

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHead(
                title: "Latest",
                link: .init(title: "All transactions", identifier: "overview.latest.all") {
                    navigator.go(to: .transactions)
                })
            VStack(spacing: 0) {
                // By its place in the answer: an entry's `position` is its place in the journal of
                // its own day, so two rows of different days share one, and a list keyed by it
                // draws the first of them again in the other's place.
                ForEach(Array(entries.enumerated()), id: \.offset) { index, entry in
                    row(entry, at: index)
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("overview.latest")
    }

    private func row(_ entry: Entry, at index: Int) -> some View {
        Button {
            navigator.show(entry)
        } label: {
            // The account, then the category, give way where the column is narrow; the day, the
            // payee and the amount always keep their place.
            ViewThatFits(in: .horizontal) {
                line(entry, accounts: true, category: true)
                line(entry, accounts: false, category: true)
                line(entry, accounts: false, category: false)
            }
            .font(.system(size: 13))
            .rowStyle()
            .frame(minHeight: 32)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help("Show it in Transactions")
        .accessibilityLabel("\(entry.payee), \(Figures.day(entry.date, asOf: asOf))")
        .accessibilityIdentifier("overview.latest.row.\(index)")
    }

    private func line(_ entry: Entry, accounts: Bool, category: Bool) -> some View {
        HStack(spacing: 10) {
            Text(Figures.day(entry.date, asOf: asOf))
                .foregroundStyle(Palette.ink3)
                .frame(width: 44, alignment: .leading)
            HStack(spacing: 7) {
                Circle()
                    .fill(entry.unreviewed ? Palette.warningLine : Color.clear)
                    .frame(width: 6, height: 6)
                    .help(entry.unreviewed ? "Not reviewed yet" : "")
                Text(entry.payee).lineLimit(1)
            }
            .frame(minWidth: category ? 120 : 60, maxWidth: .infinity, alignment: .leading)
            if accounts {
                Text(entry.accounts.first?.name ?? "")
                    .font(.system(size: 12.5))
                    .foregroundStyle(Palette.ink2)
                    .lineLimit(1)
                    .help(entry.accounts.map(\.name).joined(separator: ", "))
                    .frame(width: 124, alignment: .leading)
            }
            if category {
                chip(entry)
                    .frame(width: 92, alignment: .leading)
            }
            Text(Figures.exactAmount(entry.amount, in: entry.currency, books: currency))
                .monospacedDigit()
                .foregroundStyle(entry.amount.amount > 0 ? Palette.favourable : Palette.ink)
                .lineLimit(1)
                .frame(width: 76, alignment: .trailing)
        }
    }

    @ViewBuilder
    private func chip(_ entry: Entry) -> some View {
        if let category = entry.category {
            CategoryChip(name: category.label)
        } else if entry.waiting != nil {
            CategoryChip(name: "", kind: .none)
        } else if entry.kind == .transfer {
            CategoryChip(name: "Transfer", kind: .split)
        } else if entry.sides.contains(where: { $0.category != nil }) {
            CategoryChip(name: "Split", kind: .split)
        } else {
            Color.clear.frame(height: 1)
        }
    }
}

/// What Home's net worth is made of, beside it: the balance sheet's groups of the parts read
/// in full, each opening that balance sheet, and each total another member shares, one figure
/// with nothing behind it, adding up to net worth (`net_worth.made_of`).
struct NetWorthInspector: View {
    let overview: Overview
    let close: () -> Void
    @Environment(Navigator.self) private var navigator

    private var worth: Overview.NetWorth { overview.netWorth }

    /// The balance sheet of the day, where the engine says the figure is one.
    private var sheet: [String: String]? {
        if case .sheet(let given, _) = worth.leads?["value"] { given } else { nil }
    }

    var body: some View {
        InspectorShell(
            eyebrow: "Net worth, \(Figures.day(overview.asOf))",
            // Whose it is in two words; what it holds of others is said line by line below.
            title: worth.others.isEmpty ? "Net worth" : "Household net worth",
            figure: worth.madeOf.map { Figures.exact($0.total, currency: overview.currency) }
                ?? Figures.total(worth.value, currency: overview.currency),
            sub: worth.sinceMonthStart.map {
                "\(FrameWords.change($0, currency: overview.currency)) since \(FrameWords.monthStart(overview.asOf))"
            },
            identifiers: .init(title: "overview.inspector.title", figure: "overview.inspector.figure"),
            close: close
        ) {
            if let made = worth.madeOf {
                Text("What makes up this number")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Palette.ink2)
                    .padding(.top, 16)
                    .padding(.bottom, 4)
                    .accessibilityAddTraits(.isHeader)
                ForEach(made.groups) { line in
                    Button {
                        if case .sheet(let given, _) = line.leads?["value"] { navigator.showSheet(given) }
                    } label: {
                        makeupLine(line.title, line.value)
                    }
                    .buttonStyle(.plain)
                    .help("The balance sheet of this day")
                    .accessibilityIdentifier("overview.inspector.group.\(line.title)")
                }
                ForEach(made.shared) { line in
                    makeupLine("\(line.title)'s own accounts", line.value, locked: true)
                    .help("One figure \(line.title) shares; its accounts and transactions stay private to \(line.title).")
                }
                makeupLine(worth.others.isEmpty ? "Net worth" : "Household", made.total, total: true)
                if !made.shared.isEmpty {
                    Text(
                        made.shared.count == 1
                            ? "\(made.shared[0].title)'s total is one figure \(made.shared[0].title) shares; its accounts and transactions stay private to \(made.shared[0].title)."
                            : "Each shared total is one figure its owner shares; their accounts and transactions stay private to them.")
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 10)
                }
            } else {
                Text("What it is made of is told once every balance is known.")
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .padding(.top, 14)
            }
            if let sheet {
                Button("Balance sheet") { navigator.showSheet(sheet) }
                    .buttonStyle(LinkButtonStyle())
                    .padding(.top, 12)
                    .accessibilityIdentifier("overview.inspector.sheet")
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("overview.inspector")
    }

    private func makeupLine(_ label: String, _ value: Money, total: Bool = false, locked: Bool = false) -> some View {
        HStack(spacing: 6) {
            if locked {
                Image(systemName: "lock")
                    .font(.system(size: 10.5))
                    .foregroundStyle(Palette.ink3)
            }
            Text(label).lineLimit(1)
            Spacer(minLength: 8)
            Text(Figures.exact(value, currency: overview.currency)).monospacedDigit()
        }
        .font(.system(size: 12.5, weight: total ? .semibold : .regular))
        .padding(.horizontal, -6)
        .rowStyle(total ? .total : .row)
        .contentShape(Rectangle())
    }
}
