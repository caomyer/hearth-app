import Foundation
import Testing

@testable import HearthKit

/// The answers the restyled screens read last (`tests/native/fixtures`), decoded as the engine
/// writes them, each absence left unsaid; and how they are said.
@Suite struct RestyleTests {
    private func ready<Content: Decodable & Sendable>(_ name: String, as: Content.Type) throws -> Content {
        guard case .ready(let found) = try replyDecoder().decode(Reply<Content>.self, from: fixture(name)).answer else {
            Issue.record("\(name) is not ready")
            throw CancellationError()
        }
        return found
    }

    @Test func theAccountsTotalAndWhoseAreWithheld() throws {
        let accounts = try ready("accounts", as: Accounts.self)
        #expect(accounts.total == Accounts.Total(value: money("21085.08"), counted: 3, listed: 4, sinceMonthStart: money("-412.90")))
        #expect(accounts.withheld?.map(\.name) == ["Blake"])
        #expect(accounts.withheld?.first?.inTotal == true)
        #expect(AccountsWords.Whose(accounts) == .yoursAndJoint)
        // The brokerage's balance leaves a holding out, so the total is at least what it says.
        #expect(AccountsWords.headline(accounts, locale: unitedStates) == "Your accounts and joint ones, Oct 15, at least")
        #expect(AccountsWords.headlineFigure(accounts, locale: unitedStates) == "$21,085")
        #expect(AccountsWords.totalFigure(accounts, locale: unitedStates) == "at least $21,085.08")
        #expect(
            AccountsWords.leavesOut(accounts.total, locale: unitedStates)
                == "The total adds up 3 of the 4 accounts listed: the other has no balance it can add.")
        #expect(
            accounts.withheld?.first?.accountsSentence
                == "Blake\u{2019}s own accounts are private to Blake. Their total is inside the household\u{2019}s net worth.")
    }

    @Test func anOlderAnswerSaysNoTotal() throws {
        let found = try decode(
            #"{"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false,"groups":[]}"#,
            as: Accounts.self)
        guard case .ready(let accounts) = found else { throw CancellationError() }
        #expect(accounts.total == nil && accounts.withheld == nil)
        #expect(AccountsWords.headlineFigure(accounts) == nil)
        // A total of nothing told is no figure, never a zero.
        let none = Accounts.Total(value: nil, counted: 0, listed: 2, sinceMonthStart: nil)
        #expect(none.value == nil)
    }

    @Test func anAccountsChangeSinceTheMonthBegan() throws {
        let page = try ready("account", as: AccountPage.self)
        #expect(page.changes == AccountPage.Changes(sinceMonthStart: money("-318.42"), sinceFrom: nil))
        #expect(AccountsWords.change(money("-318.42"), currency: "USD", locale: unitedStates) == "Down $318.42")
        #expect(AccountsWords.change(money("12"), currency: "USD", locale: unitedStates) == "Up $12.00")
        #expect(AccountsWords.change(money("0"), currency: "USD", locale: unitedStates) == "No change")
    }

    @Test func theHoldingsByClassOfAsset() throws {
        let holdings = try ready("holdings", as: Holdings.self)
        let allocation = try #require(holdings.allocation)
        #expect(allocation.classes.map(\.label) == ["Unclassified", "Cash"])
        #expect(allocation.classes.map(\.value) == [money("18633.40"), money("212.30")])
        #expect(allocation.classes.map(\.holdings) == [3, 1])
        #expect(allocation.total == money("18845.70"))
        #expect(InvestmentsWords.share(try #require(allocation.classes[0].share), locale: unitedStates) == "98.9%")
        #expect(InvestmentsWords.isUnclassified(allocation.classes[0].label))
        #expect(InvestmentsWords.unclassed(allocation, locale: unitedStates) == "1 holding with no price is in no class.")
        #expect(InvestmentsWords.unclassed(Holdings.Allocation(unpriced: 0)) == nil)
    }

    @Test func investmentsFootnoteNeverLetsACaveatGiveWay() throws {
        let holdings = try ready("holdings", as: Holdings.self)
        let said = InvestmentsWords.footnoteSentences(holdings, atCost: false, locale: unitedStates)
        // The same words as the footnote's lines, each sentence told what it is.
        #expect(
            said.map(\.text).joined(separator: " ")
                == InvestmentsWords.footnote(holdings, atCost: false, locale: unitedStates).joined(separator: " "))
        #expect(said.first { $0.text.hasPrefix("Figures as of") }?.kind == .asOf)
        #expect(said.filter { $0.text.contains("no price") || $0.text.contains("Leaves out") }.allSatisfy { $0.kind == .caveat })
        // However narrow, what the totals are without is still said.
        let narrow = FrameWords.footnoteLines(said, width: 200, measure: { Double($0.count) * 6 })
        let kept = narrow.flatMap(\.sentences)
        func caveats(_ sentences: [FootnoteSentence]) -> String {
            sentences.filter { $0.kind == .caveat }.map(\.text).joined(separator: " ")
        }
        #expect(!caveats(said).isEmpty && caveats(kept) == caveats(said))
    }

    @Test func aHoldingsLots() throws {
        let history = try ready("price_history", as: PriceHistory.self)
        let lots = try #require(history.lots)
        #expect(lots.map(\.account.name) == ["Brokerage", "Retirement"])
        #expect(lots[0].known && !lots[1].known)
        #expect(lots[0].lots.first?.total == money("1060.80"))
        #expect(lots[0].lots.first?.day == Day("2025-03-04"))
        #expect(lots[1].lots.isEmpty)
    }

    @Test func whichBankSetARow() throws {
        guard case .ready(let screen) = try replyDecoder().decode(Reply<EntryScreen>.self, from: fixture("entry")).answer
        else { throw CancellationError() }
        // Not a bank's row: no bank is named.
        #expect(screen.entry?.setBy == nil)
    }

    @Test func theSummarysSavedAndWhatItIsWithout() throws {
        let summary = try ready("statement_summary", as: StatementSummary.self)
        #expect(summary.saved?.now == money("-5001.81"))
        #expect(summary.saved?.label == "Saved from work")
        #expect(summary.shared == [StatementSummary.Shared(name: "Blake", change: money("2250.26"), why: "shared_total")])
        #expect(StatementWords.sharedLine("Blake") == "Blake\u{2019}s own accounts, a total Blake shares")
        #expect(
            StatementWords.leadsNowhere("shared_total", name: "Blake")
                == "Blake shares this total with you, not its transactions, so nothing behind it is shown.")
    }

    @Test func theIncomeStatementsUsualMonth() throws {
        let statement = try ready("income_statement", as: IncomeStatement.self)
        #expect(statement.usual?.months == [StatementPeriod(from: Day("2025-09-01")!, to: Day("2025-09-30")!)])
        // No usual month yet: nothing to say, never a zero.
        #expect(statement.everyNode.allSatisfy { $0.usual == nil && $0.ownUsual == nil })
    }

    @Test func theRowsReviewCannotHold() throws {
        let queue = try ready("review", as: ReviewQueue.self)
        let row = try #require(queue.notHeld?.first)
        #expect(row.account == AccountRef(id: "eDUVDA9IScyfzS3o", name: "Rewards card"))
        #expect(ReviewWords.notHeldTitle(row) == "Lantern Noodle Bar")
        #expect(ReviewWords.notHeldWhere(row, asOf: Day("2026-10-15"), locale: unitedStates) == "Oct 8 \u{00B7} Rewards card")
        #expect(ReviewWords.notHeldAmount(row, books: "USD", locale: unitedStates) == "\u{2212}36.10")
        #expect(row.why?.hasSuffix("exactly as your ledger has it.") == true)
        // Each part may be missing, and is then unsaid.
        let bare = ReviewQueue.NotHeld()
        #expect(ReviewWords.notHeldTitle(bare) == "No words")
        #expect(ReviewWords.notHeldWhere(bare, asOf: nil) == nil)
        #expect(ReviewWords.notHeldAmount(bare, books: "USD") == nil)
        #expect(
            ReviewWords.notHeldSaid(1, listedBelow: false)
                == "One transaction in your ledger is marked to check, but Review cannot ask about it. It still counts, exactly as your ledger has it, and is listed under the queue.")
        #expect(
            ReviewWords.notHeldSaid(2, listedBelow: true)
                == "2 transactions in your ledger are marked to check, but Review cannot ask about them. They still count, exactly as your ledger has them, and are listed below.")
    }

    @Test func eachBankSaysTheAccountsItFeeds() throws {
        let banks = try replyDecoder().decode(Reply<Banks>.self, from: fixture("banks"))
        guard case .ready(let found) = banks.answer else { throw CancellationError() }
        #expect(found.banks.map { $0.accounts.map(\.name) } == [["Everyday checking"], ["Brokerage"]])
    }
}
