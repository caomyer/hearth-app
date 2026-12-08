import Foundation
import Testing

@testable import HearthKit

/// The engine's example answer to `screen`, as the app is told it: the reply's answer alone.
private func example(_ screen: String) throws -> String {
    let reply = try JSONSerialization.jsonObject(with: fixture(screen)) as? [String: Any]
    let answer = try JSONSerialization.data(withJSONObject: reply?["answer"] as Any)
    return String(decoding: answer, as: UTF8.self)
}

/// `answer` as if it were worked out under `chosen`, offering `choices` (keys and kinds).
private func under(_ answer: String, chosen: String, choices: [(String, String, String)] = everyChoice) throws -> String {
    var object = try JSONSerialization.jsonObject(with: Data(answer.utf8)) as? [String: Any] ?? [:]
    object["whose"] = [
        "chosen": chosen,
        "choices": choices.map { ["key": $0.0, "label": $0.1, "kind": $0.2] },
    ]
    return String(decoding: try JSONSerialization.data(withJSONObject: object), as: UTF8.self)
}

private let everything = "EVERYTHINGAAAAAA"
private let mine = "MINEAAAAAAAAAAAA"
private let joint = "JOINTAAAAAAAAAAA"
private let everyChoice = [
    (everything, "Everything I can see", "all"), (mine, "Mine", "yours"), (joint, "Joint", "joint"),
    ("BLAKESAAAAAAAAAA", "Blake\u{2019}s", "member"),
]
private let missing = #"{"state":"missing"}"#
/// A sitting begun with nothing in it, as a ready engine says one.
private let emptySitting = #"{"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false,"starts":{"since":"AAAAAAAAAAAAAAAA","since_leave":"BBBBBBBBBBBBBBBB"},"steps":[]}"#

/// An engine answering each screen from a script, in order, the last answer standing for every
/// later ask, and noting what every ask and act was given.
private actor ByScreen: Acting {
    private var answers: [String: [String]]
    private var results: [ActResult]
    private(set) var asked: [(screen: String, given: Given)] = []
    private(set) var acted: [(action: String, given: Given)] = []

    init(_ answers: [String: [String]], results: [ActResult] = []) {
        self.answers = answers
        self.results = results
    }

    func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> Answer<Content> {
        asked.append((screen, given))
        guard var waiting = answers[screen], !waiting.isEmpty else { throw Engine.Failure.stopped }
        let answer = waiting.count > 1 ? waiting.removeFirst() : waiting[0]
        answers[screen] = waiting
        return try decode(answer)
    }

    func act(_ action: String, with given: Given) async throws -> ActResult {
        acted.append((action, given))
        guard !results.isEmpty else { throw Engine.Failure.stopped }
        return results.removeFirst()
    }

    /// What each ask of `screen` sent as `whose`, nil where it sent none.
    func whose(of screen: String) -> [String?] {
        asked.filter { $0.screen == screen }.map { asked in
            if case .text(let token) = asked.given["whose"] { token } else { nil }
        }
    }
}

@Suite("Whose money")
@MainActor
struct WhoseTests {
    @Test("the choices are the engine's, in its order and its words, the one answered under known")
    func decodes() throws {
        guard case .ready(let overview) = try replyDecoder().decode(Reply<Overview>.self, from: fixture("overview")).answer,
            let told = overview.whose
        else {
            Issue.record("the example tells whose money it shows")
            return
        }
        #expect(told.choices.map(\.label) == ["Everything I can see", "Mine", "Joint", "Blake\u{2019}s"])
        #expect(told.choices.map(\.kind) == ["all", "yours", "joint", "member"])
        #expect(told.current?.isEverything == true)
        #expect(told.offers(mine))
        #expect(!told.offers("NOTOFFEREDAAAAA"))
        // Every screen that takes `whose` says it.
        for screen in ["accounts", "transactions", "review", "spending", "categories", "holdings"] {
            let reply = try fixture(screen)
            let said: WhoseTold? =
                switch screen {
                case "accounts": try replyDecoder().decode(Reply<Accounts>.self, from: reply).answer.ready?.whose
                case "transactions": try replyDecoder().decode(Reply<Journal>.self, from: reply).answer.ready?.whose
                case "review": try replyDecoder().decode(Reply<ReviewQueue>.self, from: reply).answer.ready?.whose
                case "spending": try replyDecoder().decode(Reply<Spending>.self, from: reply).answer.ready?.whose
                case "categories": try replyDecoder().decode(Reply<Categories>.self, from: reply).answer.ready?.whose
                default: try replyDecoder().decode(Reply<Holdings>.self, from: reply).answer.ready?.whose
                }
            #expect(said == told, "\(screen) does not tell the choices the overview does")
        }
    }

    @Test("a screen asks without whose under everything, with the token chosen, and without it again")
    func asks() async throws {
        let spending = try example("spending")
        let engine = ByScreen(["spending": [spending, try under(spending, chosen: mine), spending]])
        let whose = Whose()
        let model = ScreenModel<Spending>(engine: engine, screen: "spending", given: ["month": .text("2026-10")], whose: whose)
        whose.whenChanged { await model.refresh() }

        await model.refresh()
        #expect(whose.choices.map(\.label) == ["Everything I can see", "Mine", "Joint", "Blake\u{2019}s"])
        #expect(whose.current?.isEverything == true)

        await whose.choose(try #require(whose.choices.first { $0.label == "Mine" }))
        #expect(whose.chosen == mine)
        #expect(model.content?.whose?.chosen == mine)

        await whose.choose(try #require(whose.everything))
        #expect(whose.chosen == nil)
        #expect(await engine.whose(of: "spending") == [nil, mine, nil])
        // What else it was given goes with it, whatever is chosen.
        #expect(await engine.asked.allSatisfy { $0.given["month"] == .text("2026-10") })
    }

    @Test("a token no longer offered is missing: asked again without it, everything again, silently")
    func stale() async throws {
        let spending = try example("spending")
        // Mine's sharing changed: the engine offers everything and Joint alone.
        let without = try under(
            spending, chosen: everything,
            choices: [(everything, "Everything I can see", "all"), (joint, "Joint", "joint")])
        let engine = ByScreen(["spending": [spending, missing, without]])
        let whose = Whose()
        let model = ScreenModel<Spending>(engine: engine, screen: "spending", whose: whose)
        var followed = 0
        whose.whenChanged { followed += 1 }
        await model.refresh()
        await whose.choose(try #require(whose.choices.first { $0.label == "Mine" }))
        #expect(followed == 1)

        await model.refresh()

        #expect(whose.chosen == nil)
        #expect(whose.choices.map(\.label) == ["Everything I can see", "Joint"])
        #expect(model.content?.whose?.chosen == everything)
        #expect(model.state != .missing)
        // Asked under Mine, then once more without anything chosen, and no more.
        #expect(await engine.whose(of: "spending") == [nil, mine, nil])
        // Every other screen follows, asking without it.
        await Task.yield()
        try await Task.sleep(for: .milliseconds(50))
        #expect(followed == 2)
    }

    @Test("missing under a token still offered is the screen's own: the choice stands")
    func missingOfItsOwn() async throws {
        let years = try example("year_by_year")
        let engine = ByScreen(["year_by_year": [years, missing, years]])
        let whose = Whose()
        let model = ScreenModel<YearByYear>(engine: engine, screen: "year_by_year", whose: whose)
        await model.refresh()
        await whose.choose(try #require(whose.choices.first { $0.label == "Joint" }))

        await model.refresh()

        #expect(model.state == .missing)
        #expect(whose.chosen == joint)
        #expect(await engine.whose(of: "year_by_year") == [nil, joint, nil])
    }

    @Test("an answer worked out before another choice is asked again under it at once, never shown")
    func overtaken() async throws {
        let spending = try example("spending")
        let engine = Held(spending: spending, mine: try under(spending, chosen: mine))
        let whose = Whose()
        whose.told(try #require(try decode(spending, as: Spending.self).readyWhose))
        let model = ScreenModel<Spending>(engine: engine, screen: "spending", whose: whose)
        // Asked under everything, as Mine is chosen, its answer still out.
        let asking = Task { await model.refresh() }
        while await engine.asks == 0 { await Task.yield() }
        await whose.choose(try #require(whose.choices.first { $0.label == "Mine" }))
        await engine.release()
        _ = await asking.value

        #expect(model.content?.whose?.chosen == mine)
        #expect(await engine.whose == [nil, mine])
    }

    @Test("the journal of the books carries the choice, a figure's own rows under the one chosen now; an account's journal never")
    func journals() async throws {
        let transactions = try example("transactions")
        let engine = ByScreen(["transactions": [transactions], "spending": [try example("spending")]])
        let desk = Desk(engine: engine, pause: { _ in })
        await desk.spendingMonth.refresh()
        await desk.whose.choose(try #require(desk.whose.choices.first { $0.label == "Mine" }))

        await desk.transactions.reload()
        // A figure's lead, worked out under Joint before Mine was chosen.
        let lead = JournalFilter.StatementRows(
            label: "Dining", categories: [], ask: ["category": .text("Expenses:Dining"), "whose": .text(joint)])
        await desk.journal(narrowedTo: JournalFilter(statement: lead)).reload()
        await desk.journal(of: AccountRef(id: "acct-1", name: "Everyday checking")).reload()

        #expect(await engine.whose(of: "transactions") == [mine, mine, nil])
    }

    @Test("another choice asks every screen that narrows again, those not yet asked left alone")
    func follows() async throws {
        let engine = ByScreen([
            "spending": [try example("spending")], "transactions": [try example("transactions")],
            "review": [try example("review")], "overview": [try example("overview")],
            "accounts": [try example("accounts")],
        ])
        let desk = Desk(engine: engine, pause: { _ in })
        await desk.spendingMonth.refresh()
        await desk.transactions.reload()
        await desk.overview.refresh()

        await desk.whose.choose(try #require(desk.whose.choices.first { $0.label == "Joint" }))

        #expect(await engine.whose(of: "spending") == [nil, joint])
        #expect(await engine.whose(of: "transactions") == [nil, joint])
        // Home and Accounts under the choice are their own asks; the whole ones stay whole.
        #expect(await engine.whose(of: "overview") == [nil, joint])
        #expect(await engine.whose(of: "accounts") == [joint])
        // Not asked yet, so not asked now.
        #expect(await engine.whose(of: "review").isEmpty)
        #expect(await engine.whose(of: "holdings").isEmpty)
    }

    @Test("the journal lets go of an account the choice does not hold, and keeps one it does")
    func journalAccount() async throws {
        let accounts = try example("accounts")
        let listed = try #require(try decode(accounts, as: Accounts.self).ready?.groups.first?.accounts.first)
        let engine = ByScreen([
            "spending": [try example("spending")], "transactions": [try example("transactions")],
            "accounts": [try under(accounts, chosen: joint)],
        ])
        let desk = Desk(engine: engine, pause: { _ in })
        await desk.spendingMonth.refresh()
        await desk.transactions.apply(JournalFilter(account: AccountRef(id: listed.id, name: listed.name)))
        await desk.whose.choose(try #require(desk.whose.choices.first { $0.label == "Joint" }))
        #expect(desk.transactions.filter.account?.id == listed.id)

        await desk.transactions.apply(JournalFilter(account: AccountRef(id: "nobody-lists-it", name: "Elsewhere")))
        await desk.whose.choose(try #require(desk.whose.choices.first { $0.label == "Mine" }))
        #expect(desk.transactions.filter.account == nil)
    }

    @Test("Home and Accounts show everything until the choice has answered, then the narrowed")
    func home() async throws {
        let overview = try example("overview")
        let engine = ByScreen([
            "overview": [overview, try under(overview, chosen: mine)], "accounts": [try example("accounts")],
        ])
        let desk = Desk(engine: engine, pause: { _ in })
        await desk.overview.refresh()
        #expect(desk.home === desk.overview)

        await desk.whose.choose(try #require(desk.whose.choices.first { $0.label == "Mine" }))

        #expect(desk.home === desk.narrowedOverview)
        #expect(desk.home.content?.whose?.chosen == mine)
        // The answer to the accounts was not worked out under Mine: the whole ones stay shown.
        #expect(desk.accountsShown === desk.accounts)

        await desk.whose.chooseEverything()
        #expect(desk.home === desk.overview)
    }

    @Test("a group is accepted under the choice its queue was shown under; nothing else Review sends carries one")
    func acceptGroup() async throws {
        let review = try example("review")
        let engine = ByScreen(
            ["review": [try under(review, chosen: mine)], "review_sitting": [emptySitting], "overview": []],
            results: [ActResult(outcome: .accepted, ruling: "R1", rows: 2), ActResult(outcome: .accepted, ruling: "R2", rows: 1)])
        let desk = Desk(engine: engine, pause: { _ in })
        await desk.review.reload()
        let queue = try #require(desk.review.queue)
        let group = try #require(queue.groups.first { $0.oneDecision })

        await desk.review.accept(group)
        let row = try #require(queue.rows.first { $0.suggested != nil })
        await desk.review.accept(row)

        let acted = await engine.acted
        #expect(acted.map(\.action) == ["accept_group", "accept"])
        #expect(acted[0].given["whose"] == .text(mine))
        #expect(acted[0].given["group"] == .text(group.name))
        #expect(acted[1].given["whose"] == nil)
    }

    @Test("an accept from a queue shown under everything says so, as the queue told it")
    func acceptGroupUnderEverything() {
        let rows: [ReviewRow] = []
        #expect(Decision.acceptGroup(name: "Kites", rows: rows, whose: everything).given["whose"] == .text(everything))
        #expect(Decision.acceptGroup(name: "Kites", rows: rows).given["whose"] == nil)
    }

    @Test("Home's footnote says the engine's sentence where the viewer's own month is not told, never a figure")
    func ownMonth() throws {
        let said = "What rests on review this month is on Spending for these accounts. Mine shows it for your own."
        // Joint's Home, as the engine answers it: every figure of the viewer's own month null.
        var object = try JSONSerialization.jsonObject(with: Data(try example("overview").utf8)) as? [String: Any] ?? [:]
        object["review"] = [
            "waiting": 3, "spending": NSNull(), "spending_with_tax": NSNull(), "tax": NSNull(),
            "tax_unreviewed": NSNull(), "unplaced_spending": NSNull(), "unplaced_income": NSNull(),
            "not_spending": NSNull(), "own_month": false, "own_month_said": said,
        ]
        let joint = String(decoding: try JSONSerialization.data(withJSONObject: object), as: UTF8.self)
        guard case .ready(let overview) = try decode(joint, as: Overview.self) else {
            Issue.record("a ready answer")
            return
        }
        #expect(overview.review.ownMonth == false)
        let lines = FrameWords.homeFootnote(overview, withTax: false).map(\.text)
        #expect(lines.contains(said))
        #expect(!lines.contains { $0.contains("tax") || $0.contains("$0") })
        #expect(lines.contains("3 transactions not reviewed yet."))

        // Under everything or Mine, the figures, and no sentence in their place.
        guard case .ready(let whole) = try decode(try example("overview"), as: Overview.self) else {
            Issue.record("a ready answer")
            return
        }
        #expect(whole.review.ownMonth == true)
        #expect(!FrameWords.homeFootnote(whole, withTax: false).map(\.text).contains(said))
    }
}

extension Answer {
    fileprivate var ready: Content? {
        if case .ready(let content) = self { content } else { nil }
    }

    fileprivate var readyWhose: WhoseTold? {
        (ready as? any Narrowed)?.whose
    }
}

/// An engine whose first answer is held until released, the answer to an ask under Mine as
/// Mine's, and every other everything's.
private actor Held: Asking {
    let spending: String
    let mine: String
    private(set) var asks = 0
    private(set) var whose: [String?] = []
    private var waiting: CheckedContinuation<Void, Never>?
    private var released = false

    init(spending: String, mine: String) {
        self.spending = spending
        self.mine = mine
    }

    func release() {
        released = true
        waiting?.resume()
        waiting = nil
    }

    func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> Answer<Content> {
        asks += 1
        let token: String? = if case .text(let token) = given["whose"] { token } else { nil }
        whose.append(token)
        if asks == 1, !released {
            await withCheckedContinuation { waiting = $0 }
        }
        return try decode(token == nil ? spending : mine)
    }
}
