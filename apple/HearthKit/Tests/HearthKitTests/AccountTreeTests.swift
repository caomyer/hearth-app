import Foundation
import Testing

@testable import HearthKit

@Suite("The Accounts tree: what shows, what opens and closes, and where the keys go")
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
        let all = tree.rows.map(\.node.path)
        #expect(all.prefix(4) == ["Assets:Avery", "Assets:Avery:Larkspur", "Assets:Avery:Larkspur:Checking", "Assets:Avery:Larkspur:Savings"])
        #expect(tree.rows[2].depth == 2)
        #expect(tree.rows[2].parent == key("Cash", "Assets:Avery:Larkspur"))
        tree.closed = [key("Cash", "Assets:Avery:Larkspur")]
        let cash = tree.rows.filter { $0.group == "Cash" }.map(\.node.path)
        #expect(cash == ["Assets:Avery", "Assets:Avery:Larkspur"])
        #expect(tree.rows[1].isOpen == false)
    }

    @Test("the filter narrows to what matches by name or path, with the places on the way, all open")
    func narrows() throws {
        var tree = AccountTree(accounts: try accounts(), closed: [key("Cash", "Assets:Avery")])
        tree.filter = "savings"
        #expect(tree.rows.map(\.node.path) == ["Assets:Avery", "Assets:Avery:Larkspur", "Assets:Avery:Larkspur:Savings"])
        #expect(tree.rows.allSatisfy { $0.isOpen })
        tree.filter = "Larkspur:Checking"
        #expect(tree.rows.last?.account?.name == "Everyday checking")
        tree.filter = "nothing like it"
        #expect(tree.sections.isEmpty)
        // A parent that matches shows everything beneath it.
        tree.filter = "Larkspur"
        #expect(tree.rows.filter { $0.group == "Cash" }.count == 4)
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

    @Test("Right opens a parent, then goes into it; Left closes it, goes up, then to the sidebar")
    func keys() throws {
        var tree = AccountTree(accounts: try accounts())
        let top = key("Cash", "Assets:Avery")
        let bank = key("Cash", "Assets:Avery:Larkspur")
        let checking = key("Cash", "Assets:Avery:Larkspur:Checking")
        #expect(tree.step(1, from: nil) == top)
        #expect(tree.step(1, from: top) == bank)
        #expect(tree.step(-1, from: top) == top)
        #expect(tree.right(from: top) == .choose(bank))
        #expect(tree.right(from: checking) == .nothing)
        #expect(tree.left(from: checking) == .choose(bank))
        #expect(tree.left(from: bank) == .close(bank))
        tree.closed = [bank]
        #expect(tree.right(from: bank) == .open(bank))
        #expect(tree.left(from: bank) == .choose(top))
        tree.closed = [top]
        #expect(tree.left(from: top) == .toSidebar)
        #expect(tree.left(from: nil) == .toSidebar)
    }

    private func account(_ id: String, _ path: String, value: String?, closed: Bool) -> String {
        let balance = value.map { #"{"value": "\#($0)", "is_known": true, "is_floor": false, "unpriced": []}"# } ?? "null"
        return """
            {"id": "\(id)", "name": "\(path)", "owners": ["Avery"], "yours": true, "kind": "Cash", "balance": \(balance),
             "standing": "\(value == nil ? "withheld" : "unchecked")", "why": null, "checked": null, "failed": null,
             "updated": null, "behind": false, "priced": null, "transactions": true, "institution": null, "mask": null,
             "attention": false, "unseen_kind": null, "reconciling": false, "counting": false, "ledger": "\(path)",
             "closed": \(closed)}
            """
    }

    private func leaf(_ id: String, _ path: String) -> String {
        #"{"name": "\#(path.split(separator: ":").last!)", "path": "\#(path)", "account": "\#(id)", "total": null, "children": []}"#
    }
}
