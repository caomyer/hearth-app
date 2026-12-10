import Foundation
import Testing

@testable import HearthKit

/// A review row, as the engine writes it.
private func row(
    _ id: String, group: String, amount: String = "-10.00", suggested: String? = "Expenses:Kites",
    excludable: Bool = true, says: String? = nil, kind: String = "transaction",
    may: (leave: Bool, scope: Bool)? = nil
) -> String {
    let allowed = may.map { #","elsewhere":false,"left":null,"may":{"leave":\#($0.leave),"scope":\#($0.scope)}"# } ?? ""
    let suggestion =
        suggested.map { #"{"name":"\#($0)","label":"\#($0.split(separator: ":").last!)"}"# } ?? "null"
    return #"""
        {"id":"\#(id)","kind":"\#(kind)","group":"\#(group)","group_title":"\#(group)","date":"2026-10-04","payee":"Payee \#(id)","narration":"",
         "account":{"id":"acct-1","name":"Everyday checking"},"amount":"\#(amount)",
         "suggested":\#(suggestion),"reason":"Suggested by a rule","excludable":\#(excludable),
         "says":"\#(says ?? "says-\(id)")"\#(allowed)}
        """#
}

/// A queue answer: each group by name, with its rows' ids and whether it is one decision.
private func queue(_ groups: [(name: String, rows: [String], one: Bool)], rows: [String]) -> String {
    let written = groups.map { group in
        let ids = group.rows.map { "\"\($0)\"" }.joined(separator: ",")
        return #"""
            {"name":"\#(group.name)","title":"\#(group.name)","size":\#(group.rows.count),"total":"-10.00","moved":"10.00",
             "suggested":\#(group.one ? #"[{"name":"Expenses:\#(group.name)","label":"\#(group.name)"}]"# : "[]"),"one_decision":\#(group.one),"least_sure":"Suggested by a rule","rows":[\#(ids)]}
            """#
    }
    let count = groups.reduce(0) { $0 + $1.rows.count }
    return #"""
        {"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD",
         "recomputing":false,"order":"size","remaining":{"rows":\#(count),"moved":"10.00"},
         "shown":{"rows":\#(count),"moved":"10.00"},"filtered":false,"reviewed":0,"total":\#(count),
         "groups_waiting":\#(groups.count),"oldest":null,"changed":0,"revised":0,"kept":0,
         "elsewhere":{"rows":0,"moved":"0"},"accounts":[],"categories":[],
         "groups":[\#(written.joined(separator: ","))],"rows":[\#(rows.joined(separator: ","))]}
        """#
}

/// An engine for Review: asks answered by screen, from a script, actions from another, and
/// everything it was asked noted.
private actor ScriptedReview: Acting {
    private var answers: [String: [String]]
    private var results: [ActResult]
    private(set) var acted: [(String, Given)] = []
    private(set) var asked: [(String, Given)] = []
    /// Every ask and act, in the order they came: "ask <screen>" or "act <action>".
    private(set) var order: [String] = []

    /// How long the engine takes to say where a sitting begins.
    private let sittingTakes: Duration

    init(_ answers: [String: [String]], results: [ActResult] = [], sittingTakes: Duration = .zero) {
        self.answers = answers
        self.results = results
        self.sittingTakes = sittingTakes
    }

    func more(_ screen: String, _ answer: String) {
        answers[screen, default: []].append(answer)
    }

    func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> Answer<Content> {
        asked.append((screen, given))
        order.append("ask \(screen)")
        if screen == "review_sitting", sittingTakes > .zero {
            try await Task.sleep(for: sittingTakes)
            order.append("answered \(screen)")
        }
        // A ready engine says where a sitting begins, though a test scripts nothing of it.
        let unscripted = screen == "review_sitting" ? [emptySitting] : nil
        guard var waiting = answers[screen] ?? unscripted, !waiting.isEmpty else { throw Engine.Failure.stopped }
        // The last answer of a screen stands for every later ask of it.
        let answer = waiting.count > 1 ? waiting.removeFirst() : waiting[0]
        answers[screen] = waiting
        return try decode(answer)
    }

    func act(_ action: String, with given: Given) async throws -> ActResult {
        acted.append((action, given))
        order.append("act \(action)")
        guard !results.isEmpty else { throw Engine.Failure.stopped }
        return results.removeFirst()
    }
}

/// A queue whose one group is "Where did it go?"'s: two transfers out to an account nobody
/// connected, answered as one.
private let elsewhereQueue: String = {
    let rows = ["w1", "w2"].map { id in
        #"{"id":"\#(id)","kind":"transaction","group":"Transfers out","group_title":"Transfers out","date":"2026-10-01","payee":null,"narration":"Online transfer to SAV 0417","account":{"id":"chk","name":"Everyday checking"},"amount":"-100.00","currency":"USD","suggested":null,"reason":"Nothing suggested","excludable":false,"says":"says-\#(id)","elsewhere":true,"left":null,"may":{"leave":false,"scope":true}}"#
    }
    let asks = #"{"key":"g1","title":"Transfers out","question":"went","total":"-200.00","moved":"200.00","since":"2026-10-01","mask":"0417","described_once":true,"learned":null,"accounts":[{"id":"named-1","name":"Zq savings"}],"categories":[],"chosen":"named-1","by_account":true}"#
    return #"""
        {"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD",
         "recomputing":false,"order":"size","remaining":{"rows":2,"moved":"200.00"},
         "shown":{"rows":2,"moved":"200.00"},"filtered":false,"reviewed":0,"total":2,
         "groups_waiting":1,"oldest":null,"changed":0,"revised":0,"kept":0,
         "elsewhere":{"rows":0,"moved":"0"},"accounts":[],"categories":[],
         "groups":[{"name":"Transfers out","title":"Transfers out","size":2,"total":"-200.00","moved":"200.00",
          "suggested":[],"one_decision":false,"least_sure":"Nothing suggested","rows":["w1","w2"],"where":\#(asks)}],
         "rows":[\#(rows.joined(separator: ","))]}
        """#
}()

/// Holds what follows one decision of `decisions` (the `n`th it makes from now) loading, the screens
/// beside the queue still being asked again, until `release`.
@MainActor
private final class Held {
    private var made = 0
    private let loading: AsyncStream<Void>
    private let loaded: AsyncStream<Void>.Continuation

    init(the n: Int, of decisions: Decisions) {
        (loading, loaded) = AsyncStream<Void>.makeStream()
        decisions.whenDecided { [self] in
            made += 1
            guard made == n else { return }
            for await _ in loading { break }
        }
    }

    func release() { loaded.yield() }
}

/// A sitting begun with nothing in it, as a ready engine says one.
private let emptySitting = #"{"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false,"starts":{"since":"AAAAAAAAAAAAAAAA","since_leave":"BBBBBBBBBBBBBBBB"},"steps":[]}"#

private let kites = [row("k1", group: "Kites"), row("k2", group: "Kites"), row("k3", group: "Kites")]
private let unsure = row("u1", group: "Unsure", amount: "-23.45", suggested: nil, excludable: false)
private let full = queue(
    [("Kites", ["k1", "k2", "k3"], true), ("Unsure", ["u1"], false)], rows: kites + [unsure])

@Suite("What Review is told")
struct ReviewShapeTests {
    @Test("a row as an older screen showed it differs in what it says, and in nothing else")
    func shownBefore() throws {
        guard case .ready(let found) = try replyDecoder().decode(Reply<ReviewQueue>.self, from: fixture("review")).answer,
            let row = found.rows.first
        else {
            Issue.record("the example is a ready answer with rows")
            return
        }
        let before = row.shown(saying: "as-shown-before")
        #expect(before.says == "as-shown-before")
        #expect(before.says != row.says)
        #expect((before.id, before.amount, before.title) == (row.id, row.amount, row.title))
    }

    @Test("the queue has the shape the engine writes")
    func queueShape() throws {
        guard case .ready(let found) = try replyDecoder().decode(Reply<ReviewQueue>.self, from: fixture("review")).answer
        else {
            Issue.record("the example is a ready answer")
            return
        }
        #expect(found.remaining.rows == 5)
        #expect(found.remaining.moved == money("271.32"))
        #expect(found.elsewhere.rows == 2)
        #expect(found.kept == 1)
        #expect(found.order == .size)
        // Each row says what its amount is in; one in the books' currency says nothing beside it.
        #expect(!found.rows.isEmpty && found.rows.allSatisfy { $0.currency == "USD" })
        #expect(found.rows.allSatisfy { $0.currency(apartFrom: found.currency) == nil })
        #expect(found.rows.first?.currency(apartFrom: "EUR") == "USD")
        #expect(
            found.groups.map(\.name) == [
                "Food and drink: groceries", "Uncategorised", "Where the imported ledger and the bank disagree",
            ])
        #expect(found.groups[0].oneDecision)
        #expect(!found.groups[1].oneDecision)
        #expect(!found.groups[2].oneDecision)
        #expect(found.groups[0].suggested.first?.label == "Groceries")
        #expect(found.rows.count == 5)
        #expect(found.rows.filter(\.isReconciling).map(\.id) == ["d40a7be915"])
        let difference = try #require(found.row("d40a7be915"))
        #expect(!difference.excludable)
        #expect(difference.reason.hasPrefix("Confirm it once you know why they differ"))
        let pos = try #require(found.row("0e92b4d7c1"))
        #expect(pos.payee == nil)
        #expect(pos.title == "POS PURCHASE 3381")
        #expect(found.row("91d2e6f0a8")?.suggested == nil)
        #expect(found.row("7a1c9e04b2")?.excludable == false)
        #expect(found.categories.last?.value == "-")
    }

    @Test("a row's detail has the shape the engine writes")
    func detailShape() throws {
        guard case .ready(let found) = try replyDecoder().decode(Reply<ReviewDetail>.self, from: fixture("review_row")).answer
        else {
            Issue.record("the example is a ready answer")
            return
        }
        #expect(found.decision == .waiting)
        #expect(found.row.narration == "COBBLE ST MKT 0412")
        #expect(found.categories.map(\.label) == ["Groceries", "Home", "Wages"])
        #expect(found.accounts.map(\.name) == ["Harbor savings"])
        #expect(found.earlier.map(\.decision) == [.reviewed, .excluded])
        #expect(found.earlier[1].category == nil)
    }

    @Test("where it went has the shape the engine writes")
    func whereShape() throws {
        guard case .ready(let found) = try replyDecoder().decode(Reply<WherePage>.self, from: fixture("where")).answer
        else {
            Issue.record("the example is a ready answer")
            return
        }
        let group = try #require(found.groups.first)
        #expect(group.question == .went)
        #expect(group.learned?.like == 22)
        #expect(group.mask == "0417")
        #expect(group.outgoing)
        #expect(group.rows.count == 2)
        #expect(group.chosen == group.accounts.first?.id)
    }

    @Test("a decision's reply says what it decided")
    func decidedShape() throws {
        let found = try replyDecoder().decode(ActResult.self, from: fixture("decided"))
        #expect(found == ActResult(outcome: .changed, ruling: "K4WZQ7HD2MXVNA3B", rows: 2, changed: 1))
        // A sync's reply has nothing but its outcome.
        let sync = try replyDecoder().decode(ActResult.self, from: Data(#"{"id":2,"outcome":"started"}"#.utf8))
        #expect(sync == ActResult(outcome: .started))
    }

    @Test("the overview says what waits in Review, and a journal entry which review it waits on")
    func waitingShape() throws {
        guard case .ready(let overview) = try replyDecoder().decode(Reply<Overview>.self, from: fixture("overview")).answer,
            case .ready(let journal) = try replyDecoder().decode(Reply<Journal>.self, from: fixture("transactions")).answer
        else {
            Issue.record("the examples are ready answers")
            return
        }
        #expect(overview.review.waiting == 14)
        #expect(overview.review.spending == money("1120.37"))
        #expect(journal.entries.first?.review == "5f0c2a9e1d")
        #expect(journal.entries.dropFirst().allSatisfy { $0.review == nil })
    }

    @Test("every decision is bound to what was shown")
    func binding() throws {
        guard case .ready(let found) = try decode(full, as: ReviewQueue.self) else {
            Issue.record("a ready answer")
            return
        }
        let k1 = try #require(found.row("k1"))
        #expect(Decision.accept(k1).given == ["row": .text("k1"), "shown": .text("Expenses:Kites")])
        let group = Decision.acceptGroup(name: "Kites", rows: found.rows.filter { $0.group == "Kites" })
        #expect(
            group.given == [
                "group": .text("Kites"),
                "rows": .table(["k1": "Expenses:Kites", "k2": "Expenses:Kites", "k3": "Expenses:Kites"]),
            ])
        let account = AccountRef(id: "acct-9", name: "Harbor savings")
        #expect(
            Decision.book(k1, to: .account(account)).given == [
                "row": .text("k1"), "says": .text("says-k1"), "account": .text("acct-9"),
            ])
        #expect(
            Decision.book(k1, to: .typed("Expenses:Garden")).given == [
                "row": .text("k1"), "says": .text("says-k1"), "category": .text("Expenses:Garden"),
            ])
        #expect(Decision.exclude(k1).given == ["row": .text("k1"), "says": .text("says-k1")])
    }

    @Test("what the queue is narrowed to is asked for by the names the engine reads")
    func query() {
        var query = ReviewQuery()
        // The rows "Where did it go?" asks are always among the rest, in queue order.
        #expect(query.given == ["elsewhere": .flag(true)])
        query.order = .amount
        query.category = ReviewQueue.Choice(value: "-", label: "Nothing suggested", rows: 1)
        query.text = "  corner   hardware "
        query.merchantOf = "k1"
        #expect(
            query.given == [
                "elsewhere": .flag(true), "order": .text("amount"), "category": .text("-"),
                "text": .text("corner hardware"), "merchant_of": .text("k1"),
            ])
    }

    @Test("a carried difference says its days by the app's one rule, as a count's does")
    func carriedDays() {
        let said = "The imported ledger and Zq Bank disagree by this much as of Sep 2, 2026, including what moved from May 2, 2025 to Aug 2, 2026, which neither the ledger nor Zq Bank holds."
        let locale = Locale(identifier: "en_US")
        #expect(
            ReviewWords.carriedDifference(said, asOf: Day(year: 2026, month: 11, day: 20), locale: locale)
                == "The imported ledger and Zq Bank disagree by this much as of Sep 2, including what moved from May 2, 2025 to Aug 2, which neither the ledger nor Zq Bank holds.")
        #expect(ReviewWords.carriedDifference(said, asOf: nil, locale: locale) == said)
    }

    @Test("a queue, a row and a sitting carry what the flow is drawn from")
    func flowShapes() throws {
        guard case .ready(let found) = try replyDecoder().decode(Reply<ReviewQueue>.self, from: fixture("review")).answer,
            case .ready(let detail) = try replyDecoder().decode(Reply<ReviewDetail>.self, from: fixture("review_row")).answer,
            case .ready(let sitting) = try replyDecoder().decode(Reply<ReviewSitting>.self, from: fixture("review_sitting")).answer
        else {
            Issue.record("the examples are ready answers")
            return
        }
        #expect(found.progress == ReviewQueue.Progress(of: 8, reviewed: 3))
        #expect(found.left?.said == "Blake left one transaction for you.")
        let left = try #require(found.row("7a1c9e04b2")?.left)
        #expect(left.by == "Blake" && left.for == ["you"] && !left.undoable)
        #expect(found.row("7a1c9e04b2")?.may == ReviewRow.May(leave: true, scope: true))
        #expect(detail.categories.map(\.used) == [4, 0, 0])
        #expect(detail.categories.last?.closes == Day(year: 2026, month: 12, day: 31))
        #expect(detail.before?.said == "Decided as Groceries 7 times, split once")
        #expect(detail.before?.rows.map(\.by) == ["you", "Blake"])
        #expect(detail.entry?.hasPrefix("2026-10-12 !") == true)
        #expect(detail.history.first?.by == "Blake")
        #expect(sitting.starts.since == "K4WZQ7HD2MXVNA3B")
        #expect(sitting.steps.map(\.said) == ["Booked Linen Loft as Gifts", "Left Greenleaf Market for Blake"])
        #expect(sitting.steps.last?.leave == "H3MGV5ZT2QXCKW7E")
    }
}

@Suite("Working through Review")
@MainActor
struct ReviewModelTests {
    private func model(_ engine: ScriptedReview, order: ReviewOrder = .size, remember: @escaping @MainActor (ReviewOrder) -> Void = { _ in })
        -> (ReviewModel, Desk)
    {
        let desk = Desk(engine: engine, pause: { _ in }, reviewOrder: order, rememberReviewOrder: remember)
        return (desk.review, desk)
    }

    @Test("the flow opens on the queue's first row, every row in the queue's order")
    func opens() async {
        let engine = ScriptedReview(["review": [full]])
        let (review, _) = model(engine)

        await review.reload()

        #expect(review.state == .ready)
        #expect(review.selection == .row("k1"))
        #expect(review.items == [.row("k1"), .row("k2"), .row("k3"), .row("u1")])
    }

    @Test("J and K move between rows, deciding nothing, and stop at either end")
    func moves() async {
        let engine = ScriptedReview(["review": [full]])
        let (review, _) = model(engine)
        await review.reload()

        review.move(1)
        #expect(review.selection == .row("k2"))
        review.move(5)
        #expect(review.selection == .row("u1"))
        review.move(-9)
        #expect(review.selection == .row("k1"))
        #expect(await engine.acted.isEmpty)
    }

    @Test("a row of a group that is one decision offers it, its rows bound to the accept")
    func offersAGroup() async throws {
        let after = queue([("Unsure", ["u1"], false)], rows: [unsure])
        let engine = ScriptedReview(
            ["review": [full, after], "overview": []],
            results: [ActResult(outcome: .accepted, ruling: "R7", rows: 3)])
        let (review, desk) = model(engine)
        await review.reload()

        let offer = try #require(review.offer)
        await review.accept(offer)

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["accept_group"])
        #expect(acted.first?.1["rows"] == .table(["k1": "Expenses:Kites", "k2": "Expenses:Kites", "k3": "Expenses:Kites"]))
        #expect(review.selection == .row("u1"))
        #expect(desk.decisions.notice?.text == "Accepted 3 as Kites.")
    }

    @Test("a group that is not one decision, or of one row, is never offered")
    func noOffer() async {
        let engine = ScriptedReview(["review": [full]])
        let (review, _) = model(engine)
        await review.reload()
        review.selection = .row("u1")

        #expect(review.offer == nil)
        await review.acceptSelected()
        #expect(await engine.acted.isEmpty, "nothing suggested is nothing to accept")
        #expect(review.needsChoosing, "Return opens the search instead")
        #expect(!review.canExcludeSelected)
    }

    @Test("a difference with a bank is only confirmed: Return accepts it, nothing excludes or rebooks it")
    func confirmsADifference() async throws {
        let difference = row(
            "d1", group: "Where the imported ledger and the bank disagree", amount: "-8.00",
            suggested: "Equity:Ledger-Bank-Difference", excludable: true, kind: "reconciling")
        let before = queue([("Where the imported ledger and the bank disagree", ["d1"], false)], rows: [difference])
        let after = queue([], rows: [])
        let engine = ScriptedReview(
            ["review": [before, after], "overview": []],
            results: [ActResult(outcome: .accepted, ruling: "R9", rows: 1)])
        let (review, desk) = model(engine)
        await review.reload()
        let shown = try #require(review.selectedRow)

        #expect(shown.isReconciling)
        #expect(!review.canExcludeSelected)
        #expect(!review.canChooseForSelected)
        await review.exclude(shown)
        review.chosen = .typed("Expenses:Garden")
        await review.acceptSelected()

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["accept"])
        #expect(acted.first?.1 == ["row": .text("d1"), "shown": .text("Equity:Ledger-Bank-Difference")])
        #expect(desk.decisions.notice?.text == "Confirmed. The difference stays booked as it is.")
        #expect(review.selectedRow == nil, "the end: nothing waits")
    }

    @Test("a row kind this app does not know is read as a transaction, not a failed queue")
    func unknownKind() throws {
        let later = row("n1", group: "New", kind: "something-new")
        guard case .ready(let found) = try decode(queue([("New", ["n1"], false)], rows: [later]), as: ReviewQueue.self)
        else {
            Issue.record("a ready answer")
            return
        }
        #expect(found.row("n1")?.kind == .transaction)
    }

    @Test("after a row is decided the next row comes in, as the queue was")
    func keepsPlace() async throws {
        let rest = queue([("Kites", ["k2", "k3"], true), ("Unsure", ["u1"], false)], rows: Array(kites[1...]) + [unsure])
        let engine = ScriptedReview(
            ["review": [full, rest], "overview": []], results: [ActResult(outcome: .accepted, ruling: "R8", rows: 1)])
        let (review, desk) = model(engine)
        await review.reload()

        await review.acceptSelected()

        #expect(await engine.acted.first?.1 == ["row": .text("k1"), "shown": .text("Expenses:Kites")])
        #expect(review.selection == .row("k2"))
        #expect(desk.decisions.notice?.text == "Accepted Payee k1 as Kites.")
    }

    @Test("a row decided under the person stays in front as it is now, until they go on")
    func changedUnder() async throws {
        let rest = queue([("Kites", ["k2", "k3"], true), ("Unsure", ["u1"], false)], rows: Array(kites[1...]) + [unsure])
        let engine = ScriptedReview(
            ["review": [full, rest], "overview": []], results: [ActResult(outcome: .changed, changed: 1)])
        let (review, desk) = model(engine)
        await review.reload()

        await review.book(review.selectedRow!, to: .typed("Expenses:Garden"))

        #expect(review.selection == .row("k1"))
        #expect(review.changedUnder?.id == "k1")
        #expect(review.selectedRow?.id == "k1")
        #expect(review.offer == nil, "nothing is offered with a row decided under the person")
        #expect(desk.decisions.notice?.tone == .problem)
        await review.acceptSelected()
        #expect(review.selection == .row("k2"), "Return goes on")
        #expect(review.changedUnder == nil)
        #expect(await engine.acted.count == 1)
    }

    @Test("a refusal is said in place, on the row, which stays in front")
    func refusedInPlace() async throws {
        let engine = ScriptedReview(["review": [full], "overview": []], results: [ActResult(outcome: .notOpen)])
        let (review, _) = model(engine)
        await review.reload()

        await review.book(review.selectedRow!, to: .typed("Expenses:Garden"))

        #expect(review.selection == .row("k1"))
        let refusal = try #require(review.refusal)
        #expect(refusal.contains("Your books close that category before the day of this transaction"))
        review.move(1)
        #expect(review.refusal == nil, "said of that row alone")
    }

    @Test("S skips for later: the row waits at the end, and Undo brings it back first")
    func skips() async {
        let engine = ScriptedReview(["review": [full], "overview": []])
        let (review, desk) = model(engine)
        await review.reload()

        review.skip()

        #expect(review.selection == .row("k2"))
        #expect(review.items == [.row("k2"), .row("k3"), .row("u1"), .row("k1")])
        #expect(review.later.map(\.id) == ["k1"])
        await review.undo()
        #expect(review.later.isEmpty)
        #expect(review.selection == .row("k1"))
        #expect(desk.decisions.notice?.text == "Payee k1 is back where it was.")
        #expect(await engine.acted.isEmpty, "a skip is the app's own: the engine is told nothing")
    }

    @Test("Undo steps back through this sitting, newest first, each taking back exactly one")
    func undoSteps() async throws {
        let starts = #"{"since":"AAAAAAAAAAAAAAAA","since_leave":"BBBBBBBBBBBBBBBB"}"#
        func sitting(_ steps: String) -> String {
            #"{"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false,"starts":\#(starts),"steps":[\#(steps)]}"#
        }
        let two = #"{"ruling":"R12","leave":null,"said":"Excluded Payee k2","rows":1,"at":"2026-10-15T11:59:00Z","undoable":true},{"ruling":"R11","leave":null,"said":"Accepted Payee k1 as Kites","rows":1,"at":"2026-10-15T11:58:00Z","undoable":true}"#
        let one = #"{"ruling":"R12","leave":null,"said":"Excluded Payee k2","rows":1,"at":"2026-10-15T11:59:00Z","undoable":false},{"ruling":"R11","leave":null,"said":"Accepted Payee k1 as Kites","rows":1,"at":"2026-10-15T11:58:00Z","undoable":true}"#
        let engine = ScriptedReview(
            ["review": [full], "overview": [], "review_sitting": [sitting(""), sitting(""), sitting(""), sitting(two), sitting(two), sitting(one), sitting(one)]],
            results: [
                ActResult(outcome: .accepted, ruling: "R11", rows: 1),
                ActResult(outcome: .excluded, ruling: "R12", rows: 1),
                ActResult(outcome: .undone, rows: 1),
                ActResult(outcome: .undone, rows: 1),
            ])
        let (review, desk) = model(engine)
        await review.sitting.refresh()
        await review.reload()

        await review.accept(review.queue!.row("k1")!)
        await review.exclude(review.queue!.row("k2")!)
        await review.undo()
        await review.undo()

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["accept", "exclude", "undo", "undo"])
        #expect(acted[2].1 == ["ruling": .text("R12")])
        #expect(acted[3].1 == ["ruling": .text("R11")])
        #expect(desk.decisions.notice?.text == "Taken back. That transaction is waiting for review again.")
        let asked = await engine.asked.filter { $0.0 == "review_sitting" }
        #expect(asked.first?.1 == [:], "a sitting begins by asking where it begins")
        #expect(asked.last?.1 == ["since": .text("AAAAAAAAAAAAAAAA"), "since_leave": .text("BBBBBBBBBBBBBBBB")])
    }

    @Test("a sitting the engine could not yet say begins before the first decision, so Undo takes it back")
    func sittingBegunBeforeTheFirstDecision() async throws {
        let starts = #"{"since":"AAAAAAAAAAAAAAAA","since_leave":"BBBBBBBBBBBBBBBB"}"#
        func sitting(_ steps: String) -> String {
            #"{"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false,"starts":\#(starts),"steps":[\#(steps)]}"#
        }
        let accepted = #"{"ruling":"R11","leave":null,"said":"Accepted Payee k1 as Kites","rows":1,"at":"2026-10-15T11:58:00Z","undoable":true}"#
        // As the engine answers just after Hearth opens: the books are still being worked out.
        let loading = #"{"state":"loading"}"#
        let engine = ScriptedReview(
            ["review": [full], "overview": [], "review_sitting": [loading, sitting(""), sitting(accepted)]],
            results: [ActResult(outcome: .accepted, ruling: "R11", rows: 1), ActResult(outcome: .undone, rows: 1)])
        let (review, desk) = model(engine)
        await review.sitting.begin()
        #expect(review.sitting.starts == nil, "the engine said nothing of the sitting yet")
        await review.reload()

        await review.accept(review.queue!.row("k1")!)
        await review.undo()

        let order = await engine.order.filter { $0.hasPrefix("act") || $0 == "ask review_sitting" }
        #expect(Array(order.prefix(3)) == ["ask review_sitting", "ask review_sitting", "act accept"], "begun before the decision")
        let acted = await engine.acted
        #expect(acted.map(\.0) == ["accept", "undo"])
        #expect(acted[1].1 == ["ruling": .text("R11")])
        #expect(desk.decisions.notice?.text == "Taken back. That transaction is waiting for review again.")
    }

    /// The engine as just after Hearth opens: it says nothing of a sitting until the books are
    /// worked out, then where one begins.
    private func justOpened(_ answers: [String: [String]], results: [ActResult]) -> ScriptedReview {
        ScriptedReview(answers.merging(["review_sitting": [#"{"state":"loading"}"#, emptySitting]]) { $1 }, results: results)
    }

    /// Whether the sitting's begin was answered before `action` was sent: the second ask of
    /// `review_sitting` (the first was answered `loading`) comes before it.
    private func begunBefore(_ action: String, in engine: ScriptedReview) async -> Bool {
        let order = await engine.order.filter { $0 == "ask review_sitting" || $0.hasPrefix("act") }
        guard let acted = order.firstIndex(of: "act \(action)") else { return false }
        return order[..<acted].filter { $0 == "ask review_sitting" }.count >= 2
    }

    @Test("accept-all, a leave, a Where answer and an entry's change are each made in a sitting begun first")
    func everyDecisionBeginsTheSitting() async throws {
        let joint = row("j1", group: "Joint", may: (leave: true, scope: true))
        let cases: [(action: String, answers: [String: [String]], result: ActResult, decide: @MainActor (ReviewModel, Desk) async -> Void)] = [
            ("accept_group", ["review": [full], "overview": []], ActResult(outcome: .accepted, ruling: "R1", rows: 3), { review, _ in
                await review.accept(review.queue!.groups.first { $0.name == "Kites" }!)
            }),
            ("leave", ["review": [queue([("Joint", ["j1"], false)], rows: [joint])], "overview": []], ActResult(outcome: .left, leave: "LLLLLLLLLLLLLLLL"), { review, _ in
                await review.leave(review.queue!.row("j1")!)
            }),
            ("amend", ["review": [full], "overview": []], ActResult(outcome: .amended, ruling: "R2", rows: 1), { _, desk in
                // As the editor saves a split or a note (`EntryEditor.save`), through the desk's
                // own decisions, as every decision is made.
                _ = await desk.decisions.act("amend", ["entry": .text("k1")]) { _ in nil }
            }),
            ("move_group", ["review": [elsewhereQueue], "overview": []], ActResult(outcome: .moved, ruling: "R3", rows: 2), { review, _ in
                let asked = review.queue!.groups.first { $0.where != nil }!
                await review.answer(asked, to: .account(AccountRef(id: "named-1", name: "Zq savings")))
            }),
        ]
        for one in cases {
            let engine = justOpened(one.answers, results: [one.result])
            let (review, desk) = model(engine)
            await review.sitting.begin()
            #expect(review.sitting.starts == nil, "the engine said nothing of the sitting yet")
            await review.reload()

            await one.decide(review, desk)

            #expect(await engine.acted.map(\.0) == [one.action], "\(one.action) was not made")
            #expect(await begunBefore(one.action, in: engine), "\(one.action) was made outside a sitting")
        }
    }

    @Test("a decision made while the sitting's begin is with the engine waits for it, asking once")
    func aDecisionWaitsForTheBeginUnderWay() async throws {
        let engine = ScriptedReview(
            ["review": [full], "overview": [], "review_sitting": [emptySitting]],
            results: [ActResult(outcome: .accepted, ruling: "R11", rows: 1)], sittingTakes: .milliseconds(200))
        let (review, _) = model(engine)
        await review.reload()

        async let begun = review.sitting.begin()
        try await Task.sleep(for: .milliseconds(20))
        await review.accept(review.queue!.row("k1")!)
        #expect(await begun)

        let order = await engine.order.filter { $0.hasSuffix("review_sitting") || $0.hasPrefix("act") }
        // After it, the sitting is asked again what it decided.
        #expect(Array(order.prefix(3)) == ["ask review_sitting", "answered review_sitting", "act accept"], "\(order)")
    }

    @Test("a decision while Hearth cannot yet say where the sitting begins is not made, and says why")
    func aDecisionOutsideASittingIsNotMade() async throws {
        let loading = #"{"state":"loading"}"#
        let engine = ScriptedReview(
            ["review": [full], "overview": [], "review_sitting": [loading]],
            results: [ActResult(outcome: .accepted, ruling: "R11", rows: 1)])
        let (review, desk) = model(engine)
        await review.reload()

        await review.accept(review.queue!.row("k1")!)

        #expect(await engine.acted.isEmpty)
        #expect(desk.decisions.notice?.text == "Hearth is still working out your books. Try that again in a moment.")
    }

    /// A sitting whose steps are `steps`, newest first, each undoable.
    private func sittingOf(_ steps: [(ruling: String, said: String)]) -> String {
        let written = steps.map {
            #"{"ruling":"\#($0.ruling)","leave":null,"said":"\#($0.said)","rows":1,"at":"2026-10-15T11:58:00Z","undoable":true}"#
        }
        return #"{"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false,"starts":{"since":"AAAAAAAAAAAAAAAA","since_leave":"BBBBBBBBBBBBBBBB"},"steps":[\#(written.joined(separator: ","))]}"#
    }

    /// Waits until `engine` has been asked to do `count` things.
    private func untilActed(_ count: Int, _ engine: ScriptedReview) async {
        while await engine.acted.count < count { await Task.yield() }
    }

    @Test("Undo asked while a decision's follow-up still loads waits for it, then takes it back")
    func undoWhileTheDecisionsFollowUpLoads() async throws {
        let engine = ScriptedReview(
            ["review": [full], "overview": [], "review_sitting": [emptySitting, sittingOf([("R11", "Accepted Payee k1 as Kites")])]],
            results: [ActResult(outcome: .accepted, ruling: "R11", rows: 1), ActResult(outcome: .undone, rows: 1)])
        let (review, desk) = model(engine)
        await review.sitting.begin()
        await review.reload()
        let held = Held(the: 1, of: desk.decisions)

        let deciding = Task { await review.accept(review.queue!.row("k1")!) }
        await untilActed(1, engine)
        while desk.decisions.notice == nil { await Task.yield() }
        // The person sees what was done, and takes it back at once.
        let undoing = Task { await review.undo() }
        for _ in 0..<50 { await Task.yield() }
        #expect(await engine.acted.map(\.0) == ["accept"], "Undo acted before the decision's follow-up was in")
        held.release()
        await deciding.value
        await undoing.value

        #expect(await engine.acted.map(\.0) == ["accept", "undo"], "the Undo was dropped")
        #expect(await engine.acted[1].1 == ["ruling": .text("R11")])
        #expect(desk.decisions.notice?.text == "Taken back. That transaction is waiting for review again.")
    }

    @Test("Return pressed again while a decision's follow-up loads decides the row then in front")
    func decideThenDecideAtOnce() async throws {
        let afterK1 = queue(
            [("Kites", ["k2", "k3"], true), ("Unsure", ["u1"], false)],
            rows: [row("k2", group: "Kites"), row("k3", group: "Kites"), unsure])
        let engine = ScriptedReview(
            ["review": [full, afterK1], "overview": []],
            results: [ActResult(outcome: .accepted, ruling: "R11", rows: 1), ActResult(outcome: .accepted, ruling: "R12", rows: 1)])
        let (review, desk) = model(engine)
        await review.reload()
        review.selection = .row("k1")
        let held = Held(the: 1, of: desk.decisions)

        let first = Task { await review.acceptSelected() }
        await untilActed(1, engine)
        let second = Task { await review.acceptSelected() }
        for _ in 0..<50 { await Task.yield() }
        #expect(await engine.acted.count == 1, "the second decision was made on a queue about to change")
        held.release()
        await first.value
        await second.value

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["accept", "accept"])
        #expect(acted[0].1["row"] == .text("k1"))
        #expect(acted[1].1["row"] == .text("k2"), "not the row in front once the first was in")
    }

    @Test("Undo pressed twice at once takes back two decisions, newest first, each once")
    func undoThenUndoAtOnce() async throws {
        let both = sittingOf([("R12", "Excluded Payee k2"), ("R11", "Accepted Payee k1 as Kites")])
        let one = sittingOf([("R11", "Accepted Payee k1 as Kites")])
        let engine = ScriptedReview(
            ["review": [full], "overview": [], "review_sitting": [emptySitting, both, both, both, one, one, emptySitting]],
            results: [
                ActResult(outcome: .accepted, ruling: "R11", rows: 1), ActResult(outcome: .excluded, ruling: "R12", rows: 1),
                ActResult(outcome: .undone, rows: 1), ActResult(outcome: .undone, rows: 1),
            ])
        let (review, desk) = model(engine)
        await review.sitting.begin()
        await review.reload()
        await review.accept(review.queue!.row("k1")!)
        await review.exclude(review.queue!.row("k2")!)
        // The first Undo's follow-up, held loading.
        let held = Held(the: 1, of: desk.decisions)

        let firstUndo = Task { await review.undo() }
        await untilActed(3, engine)
        let secondUndo = Task { await review.undo() }
        for _ in 0..<50 { await Task.yield() }
        #expect(await engine.acted.count == 3, "the second Undo acted before the first was in")
        held.release()
        await firstUndo.value
        await secondUndo.value

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["accept", "exclude", "undo", "undo"])
        #expect(acted[2].1 == ["ruling": .text("R12")])
        #expect(acted[3].1 == ["ruling": .text("R11")])
    }

    @Test("Undo at once after accepting a group takes the group back, once its follow-up is in")
    func acceptAllThenUndoAtOnce() async throws {
        let engine = ScriptedReview(
            ["review": [full], "overview": [], "review_sitting": [emptySitting, sittingOf([("R1", "Accepted 3 as Kites")])]],
            results: [ActResult(outcome: .accepted, ruling: "R1", rows: 3), ActResult(outcome: .undone, rows: 3)])
        let (review, desk) = model(engine)
        await review.sitting.begin()
        await review.reload()
        let held = Held(the: 1, of: desk.decisions)

        let accepting = Task { await review.accept(review.queue!.groups.first { $0.name == "Kites" }!) }
        await untilActed(1, engine)
        let undoing = Task { await review.undo() }
        for _ in 0..<50 { await Task.yield() }
        #expect(await engine.acted.count == 1)
        held.release()
        await accepting.value
        await undoing.value

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["accept_group", "undo"])
        #expect(acted[1].1 == ["ruling": .text("R1")])
    }

    @Test("Undo at once after the editor saves takes the change back, once its follow-up is in")
    func editorSaveThenUndoAtOnce() async throws {
        let engine = ScriptedReview(
            ["review": [full], "overview": [], "review_sitting": [emptySitting, sittingOf([("R2", "Split Payee k1")])]],
            results: [ActResult(outcome: .amended, ruling: "R2", rows: 1), ActResult(outcome: .undone, rows: 1)])
        let (review, desk) = model(engine)
        await review.sitting.begin()
        await review.reload()
        let held = Held(the: 1, of: desk.decisions)

        // As the editor saves a split or a note (`EntryEditor.save`), through the desk's decisions.
        let saving = Task { await desk.decisions.act("amend", ["entry": .text("k1")]) { _ in nil } }
        await untilActed(1, engine)
        let undoing = Task { await review.undo() }
        for _ in 0..<50 { await Task.yield() }
        #expect(await engine.acted.count == 1)
        held.release()
        _ = await saving.value
        await undoing.value

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["amend", "undo"])
        #expect(acted[1].1 == ["ruling": .text("R2")])
    }

    @Test("a held key decides once: its repeats decide nothing, and keys that only move repeat")
    func aHeldKeyDecidesOnce() {
        #expect(HeldKey.acts(decides: true, isARepeat: false))
        #expect(!HeldKey.acts(decides: true, isARepeat: true), "a held Return worked through the queue")
        #expect(HeldKey.acts(decides: false, isARepeat: true), "the arrows no longer repeat")
        #expect(HeldKey.acts(decides: false, isARepeat: false))
    }

    @Test("three fresh presses faster than decisions settle decide three rows in order, each said, each taken back")
    func threeFreshPresses() async throws {
        let k2k3 = queue([("Kites", ["k2", "k3"], true), ("Unsure", ["u1"], false)], rows: [row("k2", group: "Kites"), row("k3", group: "Kites"), unsure])
        let k3 = queue([("Kites", ["k3"], true), ("Unsure", ["u1"], false)], rows: [row("k3", group: "Kites"), unsure])
        let none = queue([("Unsure", ["u1"], false)], rows: [unsure])
        let three = sittingOf([("R13", "Accepted Payee k3 as Kites"), ("R12", "Accepted Payee k2 as Kites"), ("R11", "Accepted Payee k1 as Kites")])
        let two = sittingOf([("R12", "Accepted Payee k2 as Kites"), ("R11", "Accepted Payee k1 as Kites")])
        let one = sittingOf([("R11", "Accepted Payee k1 as Kites")])
        let engine = ScriptedReview(
            [
                "review": [full, k2k3, k3, none, k3, k2k3, full], "overview": [],
                "review_sitting": [emptySitting, one, two, three, three, two, two, one, one, emptySitting],
            ],
            results: [
                ActResult(outcome: .accepted, ruling: "R11", rows: 1), ActResult(outcome: .accepted, ruling: "R12", rows: 1),
                ActResult(outcome: .accepted, ruling: "R13", rows: 1),
                ActResult(outcome: .undone, rows: 1), ActResult(outcome: .undone, rows: 1), ActResult(outcome: .undone, rows: 1),
            ])
        let (review, desk) = model(engine)
        await review.sitting.begin()
        await review.reload()
        review.selection = .row("k1")
        var said: [String] = []
        desk.decisions.whenDecided { said.append(desk.decisions.notice?.text ?? "") }
        let held = Held(the: 1, of: desk.decisions)

        // Return, Return, Return, the second and third before the first is in.
        let presses = (0..<3).map { _ in Task { await review.acceptSelected() } }
        await untilActed(1, engine)
        held.release()
        for press in presses { await press.value }
        for _ in 0..<3 { await review.undo() }

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["accept", "accept", "accept", "undo", "undo", "undo"])
        #expect(acted[0..<3].map { $0.1["row"] } == [.text("k1"), .text("k2"), .text("k3")], "not each in front in turn")
        #expect(Array(said.prefix(3)) == ["Accepted Payee k1 as Kites.", "Accepted Payee k2 as Kites.", "Accepted Payee k3 as Kites."])
        #expect(acted[3..<6].map { $0.1["ruling"] } == [.text("R13"), .text("R12"), .text("R11")], "Undo did not walk back one at a time")
    }

    @Test("Undo with nothing to take back says so")
    func undoWithNothingSaysSo() async throws {
        let engine = ScriptedReview(["review": [full], "overview": []])
        let (review, desk) = model(engine)
        await review.reload()

        await desk.decisions.undo()

        #expect(await engine.acted.isEmpty)
        #expect(desk.decisions.notice?.text == ReviewWords.nothingToTakeBack)
    }

    @Test("F leaves a joint row for the other owner, and Undo takes the leave back")
    func leaves() async throws {
        let joint = row("j1", group: "Joint", may: (leave: true, scope: true))
        let start = queue([("Joint", ["j1"], false)], rows: [joint])
        let starts = #"{"since":"AAAAAAAAAAAAAAAA","since_leave":"BBBBBBBBBBBBBBBB"}"#
        let left = #"{"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false,"starts":\#(starts),"steps":[{"ruling":null,"leave":"LLLLLLLLLLLLLLLL","said":"Left Payee j1 for Blake","rows":1,"at":"2026-10-15T11:59:00Z","undoable":true}]}"#
        let engine = ScriptedReview(
            ["review": [start], "overview": [], "review_sitting": [left]],
            results: [ActResult(outcome: .left, leave: "LLLLLLLLLLLLLLLL"), ActResult(outcome: .undone)])
        let (review, desk) = model(engine)
        await review.reload()

        await review.leave(review.selectedRow!, note: "Half is a gift", for: ["Blake"])
        #expect(desk.decisions.notice?.text == "Left Payee j1 for Blake. Either of you can still decide it.")
        await review.undo()

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["leave", "undo_leave"])
        #expect(acted[0].1 == ["row": .text("j1"), "says": .text("says-j1"), "note": .text("Half is a gift")])
        #expect(acted[1].1 == ["leave": .text("LLLLLLLLLLLLLLLL")])
        #expect(review.selection == .row("j1"))
    }

    @Test("choosing the suggestion is accepting it")
    func choosingTheSuggestion() async {
        let engine = ScriptedReview(
            ["review": [full], "overview": []], results: [ActResult(outcome: .accepted, ruling: "R3", rows: 1)])
        let (review, _) = model(engine)
        await review.reload()
        let k1 = review.queue!.row("k1")!

        await review.book(k1, to: .category(k1.suggested!))

        #expect(await engine.acted.map(\.0) == ["accept"])
    }

    @Test("Return settles a row as chosen, and a choice lasts only while the person stays on it")
    func returnTakesTheChoice() async {
        let engine = ScriptedReview(
            ["review": [full], "overview": []], results: [ActResult(outcome: .booked, ruling: "R4", rows: 1)])
        let (review, desk) = model(engine)
        await review.reload()
        #expect(review.chosen == .category(CategoryRef(name: "Expenses:Kites", label: "Kites")))

        review.chosen = .typed("Expenses:Garden")
        review.move(1)
        #expect(review.chosen == .category(CategoryRef(name: "Expenses:Kites", label: "Kites")))
        review.move(-1)
        review.chosen = .typed("Expenses:Garden")
        await review.acceptSelected()

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["book"])
        #expect(acted.first?.1["category"] == .text("Expenses:Garden"))
        #expect(desk.decisions.notice?.text == "Booked Payee k1 as Garden.")
    }

    @Test("a decision refused is said in words and decides nothing")
    func refused() async throws {
        let engine = ScriptedReview(
            ["review": [full], "overview": []], results: [ActResult(outcome: .banksRow)])
        let (review, desk) = model(engine)
        await review.reload()

        await desk.decisions.make(.exclude(review.queue!.row("k1")!))

        let notice = try #require(desk.decisions.notice)
        #expect(notice.tone == .problem)
        #expect(notice.text.contains("Its bank counts it in the balance it reports"))
        #expect(!desk.decisions.canUndo)
    }

    @Test("an outcome this app does not know says so, and offers no Undo")
    func unknownOutcome() async throws {
        let engine = ScriptedReview(
            ["review": [full], "overview": []], results: [ActResult(outcome: .unknown, ruling: "R7", rows: 1)])
        let (review, desk) = model(engine)
        await review.reload()

        await desk.decisions.make(.exclude(review.queue!.row("k1")!))

        let notice = try #require(desk.decisions.notice)
        #expect(notice.tone == .problem)
        #expect(notice.text == "Hearth could not say what became of that. Here is what is waiting now.")
        #expect(!desk.decisions.canUndo)
    }

    @Test("what this month's totals leave out unplaced is said as the person's own page says it")
    func unplaced() {
        let waiting = Overview.Waiting(
            waiting: 4, unplacedSpending: Overview.Unplaced(rows: 1, moved: money("12.00")),
            unplacedIncome: Overview.Unplaced(rows: 2, moved: money("300.00")))
        #expect(
            ReviewWords.unplaced(waiting, month: "October", currency: "USD", locale: Locale(identifier: "en_US")) == [
                "October's spending leaves out 1 transaction of $12 nobody has said what it was yet, which is in no total until placed in Review.",
                "October's income leaves out 2 transactions of $300 nobody has said what they were yet, which are in no total until placed in Review.",
            ])
        #expect(ReviewWords.unplaced(Overview.Waiting(waiting: 4), month: "October", currency: "USD") == [])
    }

    @Test("an order chosen is asked for, and remembered")
    func orders() async {
        var remembered: [ReviewOrder] = []
        let engine = ScriptedReview(["review": [full]])
        let (review, _) = model(engine, order: .oldest, remember: { remembered.append($0) })
        await review.reload()
        #expect(await engine.asked.last?.1["order"] == .text("oldest"), "the order chosen last opens the queue")
        var query = review.query
        query.order = .confidence
        query.text = "kite"

        await review.apply(query)

        #expect(await engine.asked.last?.1 == ["elsewhere": .flag(true), "order": .text("confidence"), "text": .text("kite")])
        #expect(remembered == [.confidence])
    }

    @Test("M narrows the queue to the row's merchant, and back")
    func merchant() async {
        let scoped = row("k1", group: "Kites", may: (leave: false, scope: true))
        let start = queue([("Kites", ["k1"], true)], rows: [scoped])
        let engine = ScriptedReview(["review": [start]])
        let (review, _) = model(engine)
        await review.reload()

        await review.scopeToMerchant()
        #expect(await engine.asked.last?.1["merchant_of"] == .text("k1"))
        await review.scopeToMerchant()
        #expect(await engine.asked.last?.1["merchant_of"] == nil)
    }

    @Test("an engine that says nobody is signed in ends the screen")
    func signedOut() async {
        var ended = false
        let engine = ScriptedReview(["review": [#"{"state":"signed_out"}"#]])
        let desk = Desk(engine: engine, signedOut: { ended = true }, pause: { _ in })

        await desk.review.reload()

        #expect(desk.review.state == .signedOut)
        #expect(ended)
    }
}

/// Raised once, from whichever thread observation calls back on.
private final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false

    var raised: Bool { lock.withLock { value } }

    func raise() { lock.withLock { value = true } }
}

/// Pay days a bank calls transfers in, one merchant's words alike, which nothing pairs and
/// nothing suggests: one group "Where did it go?" asks, with no answer to begin with, as Plaid's
/// Sandbox sends a payroll's deposits (`tests.native.unusual`, `WREN`).
private let payDays: String = {
    let ids = ["p1", "p2", "p3"]
    let rows = ids.map { id in
        #"{"id":"\#(id)","kind":"transaction","group":"g-pay","group_title":"ACH Electronic CreditZQ WREN PAY 004411","date":"2026-10-01","payee":"ACH Electronic CreditZQ WREN PAY 004411","narration":"ACH Electronic CreditZQ WREN PAY 004411","account":{"id":"chk","name":"Checking"},"amount":"1200.00","currency":"USD","suggested":null,"reason":"Nothing suggested","excludable":false,"says":"says-\#(id)","elsewhere":true,"left":null,"may":{"leave":false,"scope":true}}"#
    }
    let asks = #"{"key":"g-pay","title":"ACH Electronic CreditZQ WREN PAY 004411","question":"came","total":"3600.00","moved":"3600.00","since":"2026-09-04","mask":null,"described_once":true,"learned":null,"accounts":[{"id":"jar","name":"Zq Cash jar"}],"categories":[{"name":"Income:Zq:Wages","label":"Wages"}],"chosen":"new","by_account":false}"#
    return #"""
        {"state":"ready","computed_at":"2026-10-15T12:00:00Z","as_of":"2026-10-15","currency":"USD",
         "recomputing":false,"order":"size","remaining":{"rows":3,"moved":"3600.00"},
         "shown":{"rows":3,"moved":"3600.00"},"filtered":false,"reviewed":0,"total":3,
         "groups_waiting":1,"oldest":null,"changed":0,"revised":0,"kept":0,
         "elsewhere":{"rows":0,"moved":"0"},"accounts":[],"categories":[],
         "groups":[{"name":"g-pay","title":"ACH Electronic CreditZQ WREN PAY 004411","size":3,"total":"3600.00","moved":"3600.00",
          "suggested":[],"one_decision":false,"least_sure":"Nothing suggested","rows":["p1","p2","p3"],"where":\#(asks)}],
         "rows":[\#(rows.joined(separator: ","))]}
        """#
}()

@Suite("Answering a whole group once")
@MainActor
struct AnswerGroupTests {
    private let wages = CategoryRef(name: "Income:Zq:Wages", label: "Wages")
    private let jar = AccountRef(id: "jar", name: "Zq Cash jar")

    private func model(_ engine: ScriptedReview) -> (ReviewModel, Desk) {
        let desk = Desk(engine: engine, pause: { _ in })
        return (desk.review, desk)
    }

    private func group(_ json: String) throws -> ReviewGroup {
        let found: Answer<ReviewQueue> = try decode(json)
        guard case .ready(let queue) = found else { throw Engine.Failure.stopped }
        return queue.groups[0]
    }

    @Test("a group with no answer yet offers nothing to settle it with until one is given")
    func nothingToApplyUntilAnswered() throws {
        let pay = try group(payDays)
        #expect(GroupAct.of(pay, answer: nil) == nil)
        #expect(GroupAct.of(pay, answer: .category(wages)) == .answer(.category(wages)))
        // A group of one suggestion is accepted as it; a group of none has nothing to accept.
        let kites = try group(queue([("Kites", ["k1"], true)], rows: [row("k1", group: "Kites")]))
        #expect(GroupAct.of(kites, answer: nil) == .accept(CategoryRef(name: "Expenses:Kites", label: "Kites")))
        let mixed = try group(queue([("Unsure", ["u1"], false)], rows: [unsure]))
        #expect(GroupAct.of(mixed, answer: .category(wages)) == nil)
    }

    @Test("the sheet says what each row becomes, never 'as suggested', its question asked of all")
    func sheetWords() throws {
        let pay = try group(payDays)
        let moved = GroupAct.answer(.account(jar))
        #expect(GroupWords.heading(moved, count: 25) == "Move all 25 to Zq Cash jar?")
        #expect(
            GroupWords.explained(moved, asks: pay.where).hasPrefix(
                "Each becomes a transfer from Zq Cash jar, an account of yours hearth does not see, so none of it is spending or income."))
        #expect(GroupWords.confirm(moved, count: 25) == "Move 25")
        let booked = GroupAct.answer(.category(wages))
        #expect(GroupWords.heading(booked, count: 25) == "Book all 25 as Wages?")
        #expect(GroupWords.explained(booked, asks: pay.where).hasPrefix("Each goes to Wages. These are the ones waiting now"))
        #expect(GroupWords.confirm(booked, count: 25) == "Book 25")
        let accepted = GroupAct.accept(CategoryRef(name: "Expenses:Groceries", label: "Groceries"))
        #expect(GroupWords.heading(accepted, count: 2) == "Accept all 2 as Groceries?")
        for act in [moved, booked, accepted] {
            #expect(!GroupWords.explained(act, asks: pay.where).contains("as suggested"))
        }
        #expect(GroupWords.question(.came, count: 25) == "Where did all 25 come from?")
        #expect(GroupWords.question(.went, count: 25) == "Where did all 25 go?")
    }

    @Test("a merchant's name is never bent into the card's sentence")
    func namesAsGiven() throws {
        let said = GroupWords.more(try group(payDays), count: 25)
        #expect(said == "24 more like it wait.")
        #expect(!said.contains("aCH"))
    }

    @Test("a group with nothing to accept it as is never sent, and says so")
    func neverSentEmpty() async throws {
        let engine = ScriptedReview(["review": [payDays], "overview": []])
        let (review, _) = model(engine)
        await review.reload()
        let offer = try #require(review.offer)

        await review.accept(offer)

        #expect(await engine.acted.isEmpty)
        #expect(review.refusal == ReviewWords.unanswered)
    }

    @Test("the answer given once goes to every row shown, one decision, said with its count")
    func answeredOnce() async throws {
        let engine = ScriptedReview(
            ["review": [payDays], "overview": []],
            results: [ActResult(outcome: .booked, ruling: "R1", rows: 3)])
        let (review, desk) = model(engine)
        await review.reload()
        let offer = try #require(review.offer)
        let act = try #require(GroupAct.of(offer, answer: .category(wages)))

        await review.settle(offer, as: act)

        let acted = await engine.acted
        #expect(acted.map(\.0) == ["move_group"])
        #expect(acted[0].1["rows"] == .table(["p1": "says-p1", "p2": "says-p2", "p3": "says-p3"]))
        #expect(acted[0].1["category"] == .text("Income:Zq:Wages"))
        #expect(desk.decisions.notice?.text == "Booked 3 as Wages.")
        #expect(desk.decisions.notice?.ruling == "R1")
    }

    @Test("rows an answer could not stand for are counted, and why, never silently")
    func leftWaitingSaysWhy() throws {
        let pay = try #require(try group(payDays).where)
        let booked = Decision.moveGroup(pay.whereGroup(rows: []), to: .category(wages))
        let moved = Decision.moveGroup(pay.whereGroup(rows: []), to: .account(jar))
        let changed = ReviewWords.notice(for: booked, ActResult(outcome: .changed, ruling: "R1", rows: 3, changed: 2))
        #expect(changed?.text == "Booked 3 as Wages. 2 changed since hearth showed them, so they were left waiting.")
        let checked = ReviewWords.notice(
            for: moved, ActResult(outcome: .checked, ruling: "R1", rows: 3, changed: 2, checked: 2))
        #expect(
            checked?.text
                == "Moved 3 to Zq Cash jar. 2 were left waiting, as they would change an account whose balance your ledger checks.")
        let both = ReviewWords.notice(
            for: moved, ActResult(outcome: .checked, ruling: "R1", rows: 1, changed: 3, checked: 1))
        #expect(
            both?.text
                == "Moved 1 to Zq Cash jar. 3 were left waiting: 2 changed since hearth showed them, and 1 would change an account whose balance your ledger checks.")
        let none = ReviewWords.notice(for: moved, ActResult(outcome: .checked, changed: 3, checked: 3))
        #expect(
            none?.text
                == "Nothing was saved. 3 were left waiting, as they would change an account whose balance your ledger checks.")
        let refused = ReviewWords.notice(for: booked, ActResult(outcome: .unanswered))
        #expect(refused == Notice(text: ReviewWords.unanswered, tone: .problem))
    }

    @Test("how many a balance check held back is read from the engine, and none from an older one")
    func decodesChecked() throws {
        let told = try replyDecoder().decode(
            ActResult.self, from: Data(#"{"outcome":"checked","ruling":"R","rows":3,"changed":2,"checked":1}"#.utf8))
        #expect(told.rows == 3 && told.changed == 2 && told.checked == 1)
        let older = try replyDecoder().decode(ActResult.self, from: Data(#"{"outcome":"changed","rows":1,"changed":1}"#.utf8))
        #expect(older.checked == 0)
    }
}

@Suite("How long the notice of a decision stays")
struct ToastLifeTests {
    @Test("it stays over the row the decision brought in, and goes once the person moves on")
    func goesWhenThePersonMoves() {
        var life = ToastLife()
        // Said while the decision is under way, which then brings in the next row.
        life.said(at: .row("a"), busy: true)
        life.moved(to: .row("b"), busy: true)
        life.settled(at: .row("b"))
        #expect(!life.gone)
        life.moved(to: .row("b"), busy: false)
        #expect(!life.gone)
        life.moved(to: .row("c"), busy: false)
        #expect(life.gone)
        // The next decision says its own.
        life.said(at: .row("c"), busy: true)
        #expect(!life.gone)
    }

    @Test("a notice said with nothing under way is over the row in front")
    func saidOutright() {
        var life = ToastLife()
        life.said(at: .row("a"), busy: false)
        life.settled(at: .row("z"))
        life.moved(to: .row("a"), busy: false)
        #expect(!life.gone)
        life.moved(to: nil, busy: false)
        #expect(life.gone)
    }
}
