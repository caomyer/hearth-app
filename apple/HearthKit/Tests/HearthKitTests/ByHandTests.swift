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

    @Test("a count the engine refused is not ready to send again until the day or balance changes")
    func refusedStaysRefused() async throws {
        let engine = Refusing(said: "That day has not come yet.")
        let sheet = await ByHandSheet(decisions: Decisions(engine: engine))
        var draft = CountDraft(account: Kept(id: "w", name: "Wallet"), today: today)
        draft.dayText = "Oct 17, 2026"
        draft.balanceText = "61.60"
        #expect(await sheet.ready(draft))
        await sheet.count(draft)
        #expect(await sheet.refusal == "That day has not come yet.")
        #expect(await !sheet.ready(draft), "the same count would only be refused again")
        // The same balance typed another way is the same count.
        var same = draft
        same.balanceText = "61.6"
        #expect(await !sheet.ready(same))
        await sheet.count(draft)
        #expect(await engine.sent == 1, "pressing Count again sends nothing")
        var changed = draft
        changed.dayText = "Oct 15, 2026"
        #expect(await sheet.ready(changed))
        changed = draft
        changed.balanceText = "61.70"
        #expect(await sheet.ready(changed))
    }

    @Test("an account the engine refused to name is not ready to send again until something changes")
    func refusedNameStaysRefused() async throws {
        let engine = Refusing(said: "That name is taken.")
        let sheet = await ByHandSheet(decisions: Decisions(engine: engine))
        var draft = NameDraft(naming: KeptScreen.Naming(kinds: ["cash"], owners: [.init(key: "1", label: "Just Avery")]))
        draft.name = "Jar"
        await sheet.name(draft)
        #expect(await !sheet.ready(draft))
        draft.name = "Holiday jar"
        #expect(await sheet.ready(draft))
    }
}

/// An engine that refuses every act, and counts what was sent.
private actor Refusing: Acting {
    let said: String
    private(set) var sent = 0

    init(said: String) { self.said = said }

    func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> Answer<Content> {
        throw Engine.Failure.stopped
    }

    func act(_ action: String, with given: Given) async throws -> ActResult {
        sent += 1
        return ActResult(outcome: .refused, refused: .init(why: "refused", said: said))
    }
}
