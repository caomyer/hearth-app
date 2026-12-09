import Foundation
import Testing

@testable import HearthKit

/// The engine's `banks` screen, asking for `asking`, listing one bank of the member's whose
/// accounts feed nothing yet, as a bank connected and synced before whose they are is said.
private func banksAnswer(asking: [String], running: Bool = false) -> String {
    let asked = asking.map { #""\#($0)""# }.joined(separator: ",")
    return #"""
        {"state":"ready","asking":[\#(asked)],"running":\#(running),"finished_at":null,"stopped":null,
         "banks":[{"institution":"Juniper Brokerage","synced_at":null,"needs_sign_in":false,"added":null,
                   "trouble":null,"accounts":[]}]}
        """#
}

/// An account of Avery's at `bank`, not said yet, as `whose` lists it.
private func unsaid(_ id: String, at bank: String) -> String {
    #"""
    {"id":"\#(id)","institution":"\#(bank)","name":"Brokerage","mask":null,"kind":"Brokerage","set":false,
     "called":"\#(bank) brokerage","ledger":"Assets:AveryQuill:Juniper:Brokerage",
     "choices":[{"key":"TOKENFORAVERYONE","label":"Just Avery Quill"}]}
    """#
}

/// An account of Avery's said already.
private let said = #"""
    {"id":"chk","institution":"Lakeside Bank","name":"Checking","mask":"5521","kind":"Checking","set":true,
     "called":"Lakeside Checking","owners":"Just Avery Quill"}
    """#

private func whose(_ accounts: [String]) -> String {
    let header = #""state":"ready","computed_at":"2026-10-15T19:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false"#
    let waiting = accounts.filter { $0.contains(#""set":false"#) }.count
    return #"{\#(header),"accounts":[\#(accounts.joined(separator: ","))],"waiting":\#(waiting)}"#
}

private func ready<Content: Screen>(_ json: String, as content: Content.Type) throws -> Content {
    guard case .ready(let found) = try decode(json, as: Content.self) else { throw Unexpected.answer }
    return found
}

private enum Unexpected: Error { case answer }

@Suite("Saying whose a bank's accounts are, after the first run")
@MainActor
struct ClaimingTests {
    @Test("the desk of an engine that takes acts on the household says whose; one that takes none offers nothing")
    func deskOffersIt() async {
        let desk = Desk(engine: ScriptedFounding(screens: ["whose": whose([said, unsaid("brk", at: "Juniper Brokerage")])]))
        let claiming = try? #require(desk.claiming)
        await claiming?.whose.refresh()
        #expect(claiming?.unsaid.map(\.id) == ["brk"])
        #expect(desk.keys != nil)
    }

    @Test("whose each is is said all at once, as proposed unless typed, and the screens ask again")
    func claims() async throws {
        let engine = ScriptedFounding(
            keeps: [Settled(outcome: .claimed)],
            screens: ["whose": whose([said, unsaid("brk", at: "Juniper Brokerage"), unsaid("ira", at: "Juniper Brokerage")])])
        let claiming = Claiming(engine: engine, whose: ScreenModel(engine: engine, screen: "whose"))
        var told = 0
        claiming.whenClaimed { told += 1 }
        await claiming.whose.refresh()
        claiming.names["ira"] = "Retirement"
        claiming.ledgers["ira"] = " Assets:AveryQuill:Juniper:Retirement "

        await engine.answer("whose", whose([said]))
        #expect(await claiming.claim() == .claimed)
        let (action, given) = try #require(await engine.kept.last)
        #expect(action == "claim_accounts")
        #expect(given == [
            "accounts": .objects([
                ["id": .text("brk"), "owners": .text("TOKENFORAVERYONE"), "name": .text("")],
                ["id": .text("ira"), "owners": .text("TOKENFORAVERYONE"), "name": .text("Retirement"),
                 "ledger": .text("Assets:AveryQuill:Juniper:Retirement")],
            ])
        ])
        for _ in 0..<100 where told == 0 { await Task.yield() }
        #expect(told == 1)
        // What is said is asked again, so nothing waits now, and nothing typed is kept.
        #expect(claiming.unsaid.isEmpty)
        #expect(claiming.names.isEmpty && claiming.ledgers.isEmpty && claiming.owners.isEmpty)
        #expect(await claiming.claim() == .nothing)
    }

    @Test("a refusal about one account is said under its field, and nothing is written for any")
    func refused() async {
        let engine = ScriptedFounding(
            keeps: [
                Settled(
                    outcome: .refused,
                    refused: .init(why: "malformed", said: "That is not a name the books can hold.", accounts: ["brk"])),
                Settled(outcome: .refused, refused: .init(why: "changed", said: "Something changed since this was shown.")),
                Settled(outcome: .failed),
            ],
            screens: ["whose": whose([unsaid("brk", at: "Juniper Brokerage")])])
        let claiming = Claiming(engine: engine, whose: ScreenModel(engine: engine, screen: "whose"))
        var told = 0
        claiming.whenClaimed { told += 1 }
        await claiming.whose.refresh()
        claiming.ledgers["brk"] = "Assets:juniper brokerage"

        #expect(await claiming.claim() == .refused)
        #expect(claiming.refused(.ledger("brk")) == "That is not a name the books can hold.")
        #expect(claiming.refused(.called("brk")) == nil)
        #expect(claiming.refused(.step) == nil)
        // What was typed stays, to be put right.
        #expect(claiming.ledger(of: claiming.unsaid[0]) == "Assets:juniper brokerage")

        #expect(await claiming.claim() == .refused)
        #expect(claiming.refused(.step) == "Something changed since this was shown.")
        #expect(claiming.refused(.ledger("brk")) == nil)

        #expect(await claiming.claim() == .stopped)
        #expect(told == 0)
        claiming.reset()
        #expect(claiming.refusal == nil && claiming.ledgers.isEmpty)
    }

    @Test("a bank connected while hearth may ask is waited on until its accounts are listed to say whose")
    func newBankWaitsForItsAccounts() async {
        let engine = ScriptedFounding(
            screens: ["whose": whose([said]), "banks": banksAnswer(asking: ["read"], running: true)])
        let desk = Desk(engine: engine, pause: { _ in })
        await desk.claiming?.whose.refresh()
        let arrives = Task { @MainActor in
            while !desk.bringingIn { await Task.yield() }
            await engine.answer("banks", banksAnswer(asking: ["read"]))
            await engine.answer("whose", whose([said, unsaid("brk", at: "Juniper Brokerage")]))
        }
        await desk.newBank()
        await arrives.value
        #expect(!desk.bringingIn)
        #expect(desk.claiming?.unsaid.map(\.id) == ["brk"])
    }

    @Test("the line on Accounts names how many, and every bank they are at")
    func words() throws {
        let one = try ready(whose([unsaid("brk", at: "Juniper Brokerage")]), as: WhoseAccounts.self).unsaid
        #expect(ClaimWords.waiting(one) == "1 account at Juniper Brokerage is not yours or anyone's yet.")
        #expect(ClaimWords.sayWhose(one) == "Say Whose It Is\u{2026}")
        let two = try ready(
            whose([unsaid("brk", at: "Juniper Brokerage"), unsaid("ira", at: "Juniper Brokerage")]), as: WhoseAccounts.self
        ).unsaid
        #expect(ClaimWords.waiting(two) == "2 accounts at Juniper Brokerage are not yours or anyone's yet.")
        #expect(ClaimWords.sayWhose(two) == "Say Whose They Are\u{2026}")
        let three = try ready(
            whose([unsaid("a", at: "Juniper Brokerage"), unsaid("b", at: "Lakeside Bank"), unsaid("c", at: "Pinecone Card")]),
            as: WhoseAccounts.self
        ).unsaid
        #expect(
            ClaimWords.waiting(three)
                == "3 accounts at Juniper Brokerage, Lakeside Bank and Pinecone Card are not yours or anyone's yet.")
        #expect(ClaimWords.waiting([]) == nil)
        for line in [ClaimWords.lede, ClaimWords.fixed, ClaimWords.waiting(three) ?? ""] {
            #expect(!line.contains("\u{2014}"))
        }
    }
}

@Suite("Entering a Plaid account's keys in Settings")
@MainActor
struct KeyEntryTests {
    /// The `plaid` screen with the member's own account entered.
    private let entered = #"""
        {"state":"ready","own":{"environment":"demo","allowance":10,"used_elsewhere":0,"in_hearth":4,"remaining":6,
         "registered_by":"Avery Quill","saved_at":"2026-12-07T10:00:00Z"},
         "household":null,"chose_household":false,"using":"own","may_set_household":true,
         "environments":["demo","production","sandbox"]}
        """#

    @Test("keys are handed to the engine in the first run's very act, and what it says of the account is read again")
    func saves() async throws {
        let engine = ScriptedFounding(keeps: [Settled(outcome: .saved)])
        let entry = KeyEntry(engine: engine)
        var told = 0
        entry.whenSaved { told += 1 }
        await entry.refresh()
        #expect(entry.plaid?.used == nil)

        await engine.answerPlaid(entered)
        #expect(await entry.save(clientID: "demo-invented-id", secret: "demo-invented-secret", environment: "demo", household: true))
        let (action, given) = try #require(await engine.kept.last)
        #expect(action == "plaid_keys")
        #expect(given == KeyEntry.given(clientID: "demo-invented-id", secret: "demo-invented-secret", environment: "demo", household: true))
        #expect(given["scope"] == .text("household"))
        #expect(entry.plaid?.used?.remaining == 6)
        #expect(entry.refusal == nil)
        #expect(told == 1)
        // Its own account's keys say no scope, as the first run's do.
        #expect(KeyEntry.given(clientID: "a", secret: "b", environment: "demo", household: false)["scope"] == nil)
    }

    @Test("keys refused say the engine's sentence, and anything else says they were not saved")
    func refused() async {
        let engine = ScriptedFounding(keeps: [
            Settled(outcome: .refused, refused: .init(why: "in_use", said: "This Plaid account still has connections.")),
            Settled(outcome: .failed),
        ])
        let entry = KeyEntry(engine: engine)
        #expect(!(await entry.save(clientID: "a", secret: "b", environment: "demo", household: false)))
        #expect(entry.refusal == "This Plaid account still has connections.")
        #expect(!(await entry.save(clientID: "a", secret: "b", environment: "demo", household: false)))
        #expect(entry.refusal == KeyWords.notSaved)
        entry.forgetRefusal()
        #expect(entry.refusal == nil)
    }

    @Test("an account is said as the engine says it, and whether the next connection goes through it")
    func words() throws {
        guard case .ready(let plaid) = try decode(entered, as: PlaidAccounts.self), let own = plaid.own else {
            Issue.record("a ready answer")
            return
        }
        #expect(KeyWords.detail(own, using: true) == "Invented banks, 6 connections left, entered by Avery Quill. Your next connection goes through it.")
        #expect(KeyWords.detail(own, using: false) == "Invented banks, 6 connections left, entered by Avery Quill.")
        #expect(KeyWords.enter(replacing: false) == "Enter Keys\u{2026}")
        #expect(KeyWords.enter(replacing: true) == "Replace Keys\u{2026}")
    }

    @Test("no Plaid account, after the first run, leads to entering its keys in Settings")
    func noKeysLeadsToSettings() {
        let said = ConnectWords.ended(.noKeys, asks: true)
        #expect(said.next == .keys)
        #expect(said.sentence == "Each household brings its own Plaid account. Enter its keys in Settings, then connect a bank.")
        #expect(!said.sentence.contains("browser"))
        #expect(ConnectWords.ended(.noKeys, asks: true, firstRun: true).next == .done)
    }
}
