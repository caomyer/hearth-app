import Foundation
import Testing

@testable import HearthKit

private let today = Day(year: 2026, month: 10, day: 15)

@Suite("Accounts kept by hand")
struct ByHandTests {
    @Test("the engine's example of the accounts kept by hand is one the app reads")
    func fixtureShape() throws {
        let found = try replyDecoder().decode(Reply<KeptScreen>.self, from: fixture("kept")).answer
        guard case .ready(let screen) = found else {
            Issue.record("a ready answer")
            return
        }
        let wallet = try #require(screen.accounts.first { $0.name == "Wallet" })
        #expect(wallet.countedOn == Day(year: 2026, month: 10, day: 2))
        #expect(wallet.waiting?.amount == money("-18.40"))
        #expect(screen.naming.kinds.contains("cash"))
        #expect(screen.naming.owners.first?.label == "Just Avery")
    }

    @Test("a count and the books disagreeing is said in plain words, and so is where it stands")
    func words() {
        let waiting = Kept.Waiting(date: Day(year: 2026, month: 10, day: 2), amount: money("-18.40"))
        let wallet = Kept(id: "w", name: "Wallet", countedOn: Day(year: 2026, month: 10, day: 2), waiting: waiting)
        #expect(ByHandWords.difference(waiting, currency: "USD").hasPrefix("You counted $18.40 less than the books held on "))
        // In the currency's own places, and never cut: yen has none, a finer amount keeps its own.
        let yen = Kept.Waiting(date: Day(year: 2026, month: 10, day: 2), amount: money("1840"))
        #expect(ByHandWords.difference(yen, currency: "JPY").hasPrefix("You counted ¥1,840 more"))
        let fine = Kept.Waiting(date: Day(year: 2026, month: 10, day: 2), amount: money("-1.005"))
        #expect(ByHandWords.difference(fine, currency: "USD").contains("1.005"))
        #expect(ByHandWords.standing(wallet, counting: true) == "Not checked: your count and the books disagree, in Review")
        #expect(ByHandWords.standing(wallet, counting: false)?.hasPrefix("As you counted it on ") == true)
        #expect(ByHandWords.standing(Kept(id: "x", name: "Jar"), counting: false)?.hasPrefix("Not counted yet") == true)
    }

    @Test("a count is a day that has come and a balance, as a person types them")
    func count() {
        var draft = CountDraft(account: Kept(id: "w", name: "Wallet"), today: today)
        #expect(!draft.canSave, "no balance yet")
        draft.balanceText = "$1,041.6"
        #expect(draft.canSave)
        #expect(draft.given["balance"] == .text("1041.60"))
        #expect(draft.given["date"] == .text("2026-10-15"))
        draft.dayText = "Oct 16, 2026"
        #expect(draft.canSave, "a day that has not come is the engine's to refuse, in its words")
        draft.dayText = "0"
        #expect(!draft.canSave)
    }

    @Test("naming takes a name and two to four last digits or none")
    func naming() {
        let naming = KeptScreen.Naming(kinds: ["bank", "cash"], owners: [.init(key: "1", label: "Just Avery")])
        var draft = NameDraft(naming: naming)
        #expect(!draft.canSave)
        draft.name = " Holiday jar "
        draft.kind = "cash"
        #expect(draft.canSave)
        #expect(draft.given["name"] == .text("Holiday jar"))
        #expect(draft.given["owners"] == .text("1"))
        // Nothing said is nothing sent: the engine refuses an empty word as malformed.
        #expect(draft.given["where"] == nil)
        #expect(draft.given["mask"] == nil)
        draft.mask = "12345"
        #expect(!draft.canSave)
    }

    @Test("a new transaction is made out or in, under one category or split, with only the words given")
    func newTransaction() {
        let wallet = Kept(id: "w", name: "Wallet")
        var draft = EntryDraft(.blank(on: wallet, day: today))
        #expect(draft.entry.isNew)
        #expect(draft.saveLabel == "Add Transaction")
        #expect(!draft.canSave)
        draft.amountText = "6.50"
        draft.category = .category(CategoryRef(name: "Expenses:Coffee", label: "Coffee"))
        draft.payee = "Corner cart"
        #expect(draft.canSave)
        #expect(draft.entering["amount"] == .text("-6.50"), "money out, as most is")
        #expect(draft.entering["category"] == .text("Expenses:Coffee"))
        #expect(draft.entering["payee"] == .text("Corner cart"))
        #expect(draft.entering["note"] == nil)
        draft.outgoing = false
        #expect(draft.entering["amount"] == .text("6.50"))
        // A whole new transaction goes to another account only as a part of a split.
        draft.category = .account(OwnedAccount(id: "s", name: "Savings"))
        #expect(!draft.canSave)
        draft.split()
        #expect(draft.total == Decimal(string: "-6.50"), "the split's whole is the amount typed")
    }
}
