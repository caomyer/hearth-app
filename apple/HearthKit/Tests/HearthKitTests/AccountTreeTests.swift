import Foundation
import Testing

@testable import HearthKit

@Suite("The Accounts tree: what shows, and what opens and closes")
struct AccountTreeTests {
    private func accounts() throws -> Accounts {
        let reply = try replyDecoder().decode(Reply<Accounts>.self, from: fixture("accounts"))
        guard case .ready(let accounts) = reply.answer else { throw Unexpected.answer }
        return accounts
    }

    private enum Unexpected: Error { case answer }

    private func key(_ group: String, _ path: String) -> String { AccountTree.key(group: group, place: path) }

    @Test("the fixture's tree decodes, each parent with the engine's total or none")
    func decodes() throws {
        let accounts = try accounts()
        let cash = try #require(accounts.groups.first)
        #expect(cash.tree.map(\.path) == ["Assets:Avery"])
        #expect(cash.total == nil)
        let credit = accounts.groups[1]
        #expect(credit.total?.value == Money(Decimal(string: "-612.15")!))
        let checking = try #require(accounts.account("h1LQFxEvalLFwj4a"))
        #expect(checking.ledger == "Assets:Avery:Larkspur:Checking")
        #expect(!checking.closed)
        // Another member's ledger's names are theirs: their account is no path, by its name.
        let blakes = try #require(accounts.groups.last?.tree.first)
        #expect(blakes.path == nil)
        #expect(blakes.name == "Blake's checking")
        #expect(accounts.groups.last?.accounts.first?.ledger == nil)
        #expect(AccountTree(accounts: accounts).rows.last?.node.id == "account pQ8sTt2uVw9xYz0a")
    }

    @Test("everything is open until it is closed, and a closed parent hides what is beneath it")
    func opens() throws {
        var tree = AccountTree(accounts: try accounts())
        let bank = key("Cash", "Assets:Avery:Larkspur")
        #expect(tree.rows.prefix(3).map(\.node.path) == ["Assets:Avery:Larkspur", "Assets:Avery:Larkspur:Checking", "Assets:Avery:Larkspur:Savings"])
        #expect(tree.rows[1].depth == 1)
        #expect(tree.rows[1].parent == bank)
        tree.closed = [bank]
        let cash = tree.rows.filter { $0.group == "Cash" }.map(\.node.path)
        #expect(cash == ["Assets:Avery:Larkspur"])
        #expect(tree.rows[0].isOpen == false)
    }

    @Test("a chain of places with one place beneath each is one row, and a lone account stands at its top")
    func folds() throws {
        let tree = AccountTree(accounts: try accounts())
        let cash = try #require(tree.rows.first)
        // Avery holds only Larkspur, which is no account: one row for the two, called by the
        // bank every account beneath it is at, as the engine names it to Avery.
        #expect(cash.title == "Larkspur Savings Bank")
        #expect(cash.depth == 0)
        #expect(cash.node.total?.value == nil)
        // The card is all Avery's credit holds: it stands at the group's top, by its own name.
        let card = try #require(tree.rows.first { $0.group == "Credit" })
        #expect(card.title == "Rewards card")
        #expect(card.depth == 0)
        #expect(card.account?.name == "Rewards card")
        #expect(card.node.path == "Liabilities:Avery:Larkspur:Card")
        #expect(!card.hasChildren)
        // Investments: the chain folds into its one account, with its own balance.
        let brokerage = try #require(tree.rows.first { $0.group == "Investments" })
        #expect(brokerage.title == "Brokerage")
    }

    @Test("the filter narrows to what matches by name or path, with the places on the way, all open")
    func narrows() throws {
        var tree = AccountTree(accounts: try accounts(), closed: [key("Cash", "Assets:Avery:Larkspur")])
        tree.filter = "savings"
        // What is left on the way to the one match folds into it.
        #expect(tree.rows.map(\.node.path) == ["Assets:Avery:Larkspur:Savings"])
        #expect(tree.rows.allSatisfy { $0.isOpen })
        tree.filter = "Larkspur:Checking"
        #expect(tree.rows.last?.account?.name == "Everyday checking")
        tree.filter = "nothing like it"
        #expect(tree.sections.isEmpty)
        // A parent that matches shows everything beneath it, open whatever was closed.
        tree.filter = "Larkspur"
        #expect(tree.rows.filter { $0.group == "Cash" }.count == 3)
    }

    @Test("an account closed or holding nothing is left out until asked for, and counted")
    func quiet() throws {
        let json = """
            {"state": "ready", "computed_at": "2026-10-15T12:00:00Z", "as_of": "2026-10-15", "currency": "USD",
             "recomputing": false, "groups": [{"name": "Cash", "yours": true, "total": null,
             "accounts": [\(account("a", "Assets:Zq:Open", value: "10.00", closed: false)),
                          \(account("b", "Assets:Zq:Old", value: "0", closed: true)),
                          \(account("c", "Assets:Zq:Empty", value: "0.00", closed: false)),
                          \(account("d", "Assets:Zq:Hidden", value: nil, closed: false))],
             "tree": [{"name": "Zq", "path": "Assets:Zq", "account": null, "total": null, "children": [
                 \(leaf("a", "Assets:Zq:Open")), \(leaf("b", "Assets:Zq:Old")),
                 \(leaf("c", "Assets:Zq:Empty")), \(leaf("d", "Assets:Zq:Hidden"))]}]}]}
            """
        guard case .ready(let accounts) = try decode(json, as: Accounts.self) else {
            Issue.record("a ready answer")
            return
        }
        var tree = AccountTree(accounts: accounts)
        // One whose balance is not told is never quiet: nothing says it holds nothing.
        #expect(tree.rows.map(\.node.path) == ["Assets:Zq", "Assets:Zq:Open", "Assets:Zq:Hidden"])
        #expect(tree.quietCount == 2)
        tree.showsQuiet = true
        #expect(tree.rows.count == 5)
        // Nothing but quiet accounts beneath it, and the parent goes too.
        tree.showsQuiet = false
        tree.filter = "Old"
        #expect(tree.sections.isEmpty)
    }

    @Test("the outline holds each group at its top, with every place beneath, open or not")
    func outline() throws {
        var tree = AccountTree(accounts: try accounts())
        let bank = key("Cash", "Assets:Avery:Larkspur")
        let lines = tree.outline
        #expect(lines.map(\.id) == tree.sections.map { AccountTree.groupKey($0.group.name) })
        let cash = try #require(lines.first)
        guard case .group(let group) = cash.kind else {
            Issue.record("a group at the top")
            return
        }
        #expect(group.name == "Cash")
        #expect(cash.children.map(\.id) == [bank])
        #expect(cash.children[0].children.map { $0.row?.account?.name } == ["Everyday checking", "Savings"])
        // Closed, it still holds what is beneath it, for the outline to open again.
        tree.closed = [bank, AccountTree.groupKey("Credit")]
        #expect(tree.outline.first?.children.first?.children.count == 2)
        #expect(tree.outline.first?.children.first?.row?.isOpen == false)
        #expect(!tree.isOpen(AccountTree.groupKey("Credit")))
        #expect(tree.isOpen(AccountTree.groupKey("Cash")))
        // Narrowed, everything on the way is open, whatever was closed.
        tree.filter = "savings"
        #expect(tree.isOpen(bank))
        #expect(tree.keys == [AccountTree.groupKey("Cash"), key("Cash", "Assets:Avery:Larkspur:Savings")])
    }

    @Test("a place of one path in two kinds is two rows, each with its own key, open or closed apart")
    func onePathTwoKinds() throws {
        let json = """
            {"state": "ready", "computed_at": "2026-10-15T12:00:00Z", "as_of": "2026-10-15", "currency": "USD",
             "recomputing": false, "groups": [
              {"name": "Cash", "yours": true, "total": null,
               "accounts": [\(account("a", "Assets:Zq:Bank:Checking", value: "10.00", closed: false)),
                            \(account("b", "Assets:Zq:Bank:Savings", value: "20.00", closed: false))],
               "tree": [{"name": "Zq", "path": "Assets:Zq", "account": null, "total": null, "children": [
                 \(leaf("a", "Assets:Zq:Bank:Checking")), \(leaf("b", "Assets:Zq:Bank:Savings"))]}]},
              {"name": "Investments", "yours": true, "total": null,
               "accounts": [\(account("c", "Assets:Zq:Broker:One", value: "30.00", closed: false)),
                            \(account("d", "Assets:Zq:Broker:Two", value: "40.00", closed: false))],
               "tree": [{"name": "Zq", "path": "Assets:Zq", "account": null, "total": null, "children": [
                 \(leaf("c", "Assets:Zq:Broker:One")), \(leaf("d", "Assets:Zq:Broker:Two"))]}]}]}
            """
        guard case .ready(let accounts) = try decode(json, as: Accounts.self) else {
            Issue.record("a ready answer")
            return
        }
        var tree = AccountTree(accounts: accounts)
        // Every line's key is its own, the kinds' and the places' alike.
        #expect(Set(tree.keys).count == tree.keys.count)
        #expect(Set(tree.rows.map(\.id)).count == tree.rows.count)
        let cash = key("Cash", "Assets:Zq")
        let investing = key("Investments", "Assets:Zq")
        #expect(cash != investing)
        #expect(tree.rows.filter { $0.node.path == "Assets:Zq" }.map(\.id) == [cash, investing])
        // Closing the one leaves the other open.
        tree.closed = [cash]
        #expect(!tree.isOpen(cash))
        #expect(tree.isOpen(investing))
        #expect(tree.rows.compactMap { $0.account?.id } == ["c", "d"])
    }

    @Test("a place is called by its bank only where every account beneath it is at that one bank, as told")
    func bankNames() throws {
        let json = """
            {"state": "ready", "computed_at": "2026-10-15T12:00:00Z", "as_of": "2026-10-15", "currency": "USD",
             "recomputing": false, "groups": [{"name": "Cash", "yours": true, "total": null,
             "accounts": [\(account("a", "Assets:AveryQuill:Lakeside:Checking", value: "10.00", closed: false, bank: "Lakeside Bank")),
                          \(account("b", "Assets:AveryQuill:Lakeside:Savings", value: "20.00", closed: false, bank: "Lakeside Bank")),
                          \(account("c", "Assets:AveryQuill:Juniper:Cash", value: "5.00", closed: false, bank: "Juniper Brokerage")),
                          \(account("d", "Assets:AveryQuill:Juniper:Wallet", value: "1.00", closed: false))],
             "tree": [{"name": "AveryQuill", "path": "Assets:AveryQuill", "account": null, "total": null, "children": [
                 {"name": "Lakeside", "path": "Assets:AveryQuill:Lakeside", "account": null, "total": null, "children": [
                     \(leaf("a", "Assets:AveryQuill:Lakeside:Checking")), \(leaf("b", "Assets:AveryQuill:Lakeside:Savings"))]},
                 {"name": "Juniper", "path": "Assets:AveryQuill:Juniper", "account": null, "total": null, "children": [
                     \(leaf("c", "Assets:AveryQuill:Juniper:Cash")), \(leaf("d", "Assets:AveryQuill:Juniper:Wallet"))]}]}]}]}
            """
        guard case .ready(let accounts) = try decode(json, as: Accounts.self) else {
            Issue.record("a ready answer")
            return
        }
        var tree = AccountTree(accounts: accounts)
        // Above two banks, and above an account no bank is told of: the ledger's own names.
        #expect(tree.rows.filter { $0.account == nil }.map(\.title) == ["AveryQuill", "Lakeside Bank", "Juniper"])
        // Beneath the place called by its bank, an account does not say its bank again.
        let checking = try #require(tree.rows.first { $0.account?.id == "a" })
        #expect(checking.bank == "Lakeside Bank")
        #expect(AccountsWords.aside(try #require(checking.account), under: checking.bank) == nil)
        #expect(AccountsWords.aside(try #require(checking.account)) == "Lakeside Bank")
        #expect(tree.rows.first { $0.account?.id == "c" }?.bank == nil)
        // Narrowed to one bank's, the chain folds into the bank's name.
        tree.filter = "Lakeside"
        #expect(tree.rows.first?.title == "Lakeside Bank")
        #expect(tree.rows.first?.depth == 0)
        // An account goes by its own name, never its bank's.
        #expect(tree.rows.dropFirst().map(\.title) == ["Checking", "Savings"])
    }

    @Test("a place above more than one bank is called by the one member who owns all beneath it, as told")
    func ownerNames() throws {
        func tree(owners: (String, String)) throws -> AccountTree {
            let json = """
                {"state": "ready", "computed_at": "2026-10-15T12:00:00Z", "as_of": "2026-10-15", "currency": "USD",
                 "recomputing": false, "groups": [{"name": "Cash", "yours": true, "total": null,
                 "accounts": [\(account("a", "Assets:AveryQuill:Lakeside:Checking", value: "10.00", closed: false, bank: "Lakeside Bank", owners: owners.0)),
                              \(account("c", "Assets:AveryQuill:Juniper:Cash", value: "5.00", closed: false, bank: "Juniper Brokerage", owners: owners.1))],
                 "tree": [{"name": "AveryQuill", "path": "Assets:AveryQuill", "account": null, "total": null, "children": [
                     {"name": "Lakeside", "path": "Assets:AveryQuill:Lakeside", "account": null, "total": null, "children": [
                         \(leaf("a", "Assets:AveryQuill:Lakeside:Checking"))]},
                     {"name": "Juniper", "path": "Assets:AveryQuill:Juniper", "account": null, "total": null, "children": [
                         \(leaf("c", "Assets:AveryQuill:Juniper:Cash"))]}]}]}]}
                """
            guard case .ready(let accounts) = try decode(json, as: Accounts.self) else { throw Unexpected.answer }
            return AccountTree(accounts: accounts)
        }
        // Two banks, one owner: the owner's name, each bank's one account folded beneath it.
        #expect(try tree(owners: (#""Avery Quill""#, #""Avery Quill""#)).rows.map(\.title) == ["Avery Quill", "Checking", "Cash"])
        // Joint, or two owners: the ledger's own name.
        #expect(try tree(owners: (#""Avery Quill", "Blake Fenn""#, #""Avery Quill""#)).rows.first?.title == "AveryQuill")
        #expect(try tree(owners: (#""Avery Quill""#, #""Blake Fenn""#)).rows.first?.title == "AveryQuill")
    }

    @Test("the Check column speaks only of a balance something checks, or one that differs")
    func standing() throws {
        let accounts = try accounts()
        let checking = try #require(accounts.account("h1LQFxEvalLFwj4a"))
        #expect(checking.hasStanding)
        let json = """
            {"state": "ready", "computed_at": "2026-10-15T12:00:00Z", "as_of": "2026-10-15", "currency": "USD",
             "recomputing": false, "groups": [{"name": "Cash", "yours": true, "total": null,
             "accounts": [\(account("a", "Assets:Zq:Kept", value: "10.00", closed: false))],
             "tree": [\(leaf("a", "Assets:Zq:Kept"))]}]}
            """
        guard case .ready(let kept) = try decode(json, as: Accounts.self) else {
            Issue.record("a ready answer")
            return
        }
        // Kept in a ledger alone, nothing checks it: nothing to say of it there.
        #expect(kept.groups[0].accounts[0].hasStanding == false)
    }

    private func account(_ id: String, _ path: String, value: String?, closed: Bool, bank: String? = nil, owners: String = #""Avery""#) -> String {
        let balance = value.map { #"{"value": "\#($0)", "is_known": true, "is_floor": false, "unpriced": []}"# } ?? "null"
        let institution = bank.map { "\"\($0)\"" } ?? "null"
        return """
            {"id": "\(id)", "name": "\(path)", "owners": [\(owners)], "yours": true, "kind": "Cash", "balance": \(balance),
             "standing": "\(value == nil ? "withheld" : "unchecked")", "why": null, "checked": null, "failed": null,
             "updated": null, "behind": false, "priced": null, "transactions": true, "institution": \(institution), "mask": null,
             "attention": false, "unseen_kind": null, "reconciling": false, "counting": false, "ledger": "\(path)",
             "closed": \(closed)}
            """
    }

    private func leaf(_ id: String, _ path: String) -> String {
        #"{"name": "\#(path.split(separator: ":").last!)", "path": "\#(path)", "account": "\#(id)", "total": null, "children": []}"#
    }
}
