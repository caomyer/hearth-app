import Foundation
import HearthKit

/// A figure a debug build clicks once its screen is in, from `-clickThrough`, through the very
/// call its click makes, so a snapshot can be taken of where a figure leads:
///
/// - `netWorth`, Overview's net worth, which opens the balance sheet of its day when it is the
///   viewer's own (the sample's, with others' shared totals in it, leads nowhere);
/// - `summaryNetWorth`, the Summary's net worth, which opens the balance sheet of its period;
/// - `cell:<row>:<column>`, the income statement's cell of the row of that label in the column
///   of that place, from 0, which opens its rows;
/// - `balance:<account>`, the balance sheet's end figure of the account of that name, which
///   opens the account's page, its rows from its opening through the day;
/// - `editCategory:<category>`, Spending's Edit Category of the category of that label, which
///   opens it on Categories;
/// - `tour`, every place in turn, twice, as Command and a number moves the window through them.
///
/// Underscores stand for spaces, as the snapshot script writes them.
enum DebugClick {
    static var requested: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "clickThrough")
        #else
            nil
        #endif
    }

    @MainActor
    static func perform(_ given: String, navigator: Navigator) async {
        let parts = given.split(separator: ":", omittingEmptySubsequences: false).map(String.init)
        switch parts.first {
        case "netWorth":
            guard let worth = await ready({ navigator.desk.overview.content?.netWorth }),
                case .sheet(let sheet, _) = worth.leads?["value"]
            else { return }
            navigator.showSheet(sheet)
        case "summaryNetWorth":
            navigator.show(.summary)
            guard let summary = await ready({ navigator.desk.statements.summary.content }),
                case .sheet(let sheet, _) = summary.netWorth.leads?["now"]
            else { return }
            navigator.showSheet(sheet)
        case "cell" where parts.count == 3:
            navigator.show(.incomeStatement)
            guard let statement = await ready({ navigator.desk.statements.incomeStatement.content }),
                let column = Int(parts[2]), statement.columns.indices.contains(column),
                let node = find(parts[1], in: [statement.income, statement.expenses])
            else { return }
            let span = statement.columns[column]
            let ask = node.leads?["cells"]?.journal(
                asks: statement.asks ?? [], period: statement.period, column: (span.from, span.to))
            navigator.show(
                JournalFilter.StatementRows(label: node.label, categories: [node.name], ask: ask),
                from: span.from, to: span.to)
        case "balance" where parts.count == 2:
            navigator.show(.balanceSheet)
            guard let sheet = await ready({ navigator.desk.statements.balanceSheet.content }),
                let row = sheet.everyRow.first(where: { $0.account?.name == parts[1] }),
                let account = row.account, let end = row.end,
                case .parts(_, let on, let exchanged) = end.leads?["value"]
            else { return }
            navigator.showBalance(of: account, on: on, figure: end.value, exchanged: exchanged)
        case "tour":
            // Every place in turn, as Command and a number moves the window through them, so a
            // place whose drawing unsettles the window is met as a person would meet it.
            for _ in 0..<2 {
                for place in [Place.statements, .overview, .spending, .categories, .transactions, .holdings, .accounts, .review] {
                    navigator.go(to: place)
                    try? await Task.sleep(for: .milliseconds(700))
                }
            }
        case "editCategory" where parts.count == 2:
            let label = parts[1].replacingOccurrences(of: "_", with: " ")
            guard let spending = await ready({ navigator.desk.spendingMonth.content }),
                let category = spending.categories.first(where: { $0.label == label })
            else { return }
            navigator.edit(category: category.name)
        default:
            let said = "-clickThrough \(given) is no figure this build clicks"
            FileHandle.standardError.write(Data((said + "\n").utf8))
        }
    }

    /// What `found` gives once it gives anything, waiting at most twenty seconds.
    @MainActor
    private static func ready<T>(_ found: () -> T?) async -> T? {
        for _ in 0..<200 {
            if let value = found() { return value }
            try? await Task.sleep(for: .milliseconds(100))
        }
        return nil
    }

    private static func find(_ label: String, in nodes: [IncomeStatement.Node]) -> IncomeStatement.Node? {
        for node in nodes {
            if node.label == label { return node }
            if let found = find(label, in: node.children) { return found }
        }
        return nil
    }
}
