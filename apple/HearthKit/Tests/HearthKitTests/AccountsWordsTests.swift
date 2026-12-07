import Foundation
import Testing

@testable import HearthKit

@Suite("Accounts, in the frame's words: a state only where something is wrong")
struct AccountsWordsTests {
    private func accounts() throws -> Accounts {
        let reply = try replyDecoder().decode(Reply<Accounts>.self, from: fixture("accounts"))
        guard case .ready(let accounts) = reply.answer else { throw Unready() }
        return accounts
    }

    private struct Unready: Error {}

    private func account(_ name: String) throws -> Account {
        try #require(accounts().groups.flatMap(\.accounts).first { $0.name == name })
    }

    private let asOf = Day(year: 2026, month: 10, day: 15)

    @Test("an account nothing is wrong with says when it was last updated, plainly")
    func plain() throws {
        let said = AccountsWords.updated(try account("Everyday checking"), asOf: asOf, currency: "USD", locale: unitedStates)
        #expect(said.text == "Oct 15")
        #expect(said.tone == .plain)
        #expect(said.help == nil)
    }

    @Test("a bank to sign in to again comes before everything else, its whole in the help")
    func attention() throws {
        let said = AccountsWords.updated(try account("Savings"), asOf: asOf, currency: "USD", locale: unitedStates)
        #expect(said.text == "Sign in again")
        #expect(said.tone == .warning)
    }

    @Test("a balance that does not match its bank says so in its place, as a problem")
    func failed() throws {
        let said = AccountsWords.updated(try account("Rewards card"), asOf: asOf, currency: "USD", locale: unitedStates)
        #expect(said.text == "Does not match")
        #expect(said.tone == .problem)
        #expect(said.help?.hasPrefix("Does not match") == true)
    }

    @Test("beside the name, where it is and what kind, never whose: that is the owner pill's")
    func aside() throws {
        let aside = try #require(AccountsWords.aside(try account("Car loan")))
        #expect(aside.hasPrefix("Thistle Lending") && aside.hasSuffix(" · Loan"))
        #expect(!aside.contains("Avery"))
        #expect(AccountsWords.eyebrow(try account("Car loan"), kept: false) == "Thistle Lending")
        #expect(AccountsWords.eyebrow(try account("Everyday checking"), kept: true) == "Kept by hand")
        #expect(AccountsWords.updated(try account("Car loan"), asOf: asOf, currency: "USD").text == "")
    }
}
