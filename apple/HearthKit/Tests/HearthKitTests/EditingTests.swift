import Foundation
import Testing

@testable import HearthKit

/// A bank's row Avery and Blake keep together, waiting at Groceries, as `entry` answers it.
private let bankRow = """
    {"state": "ready", "computed_at": "2026-11-20T12:00:00Z", "as_of": "2026-11-20",
     "currency": "USD", "recomputing": false, "new": null,
     "entry": {"id": "5f0c2a9e1d", "from": "bank", "date": "2026-11-18", "removed": false,
       "payee": "Northfield Store", "narration": "NORTHFIELD 0412", "note": null,
       "postings": [
         {"account": {"id": "h1", "name": "Joint checking", "shared_with": ["Blake"]},
          "category": null, "amount": "-142.10", "currency": "USD"},
         {"account": null, "category": {"name": "Expenses:Groceries", "label": "Groceries"},
          "amount": "142.10", "currency": "USD"}],
       "original": {"date": "2026-11-18", "payee": "NORTHFIELD", "narration": "NORTHFIELD 0412",
         "postings": []},
       "says": "9c1e", "version": "F7BXN3QK6WDZRMA2", "reviewed": false,
       "may": {"booking": true, "payee": true, "words": true, "date": false, "removed": false,
         "amount": false, "account": false, "put_back": true},
       "fixed": "bank", "set_aside": [],
       "history": [{"ruling": "P2T6LCRJ5YEWQ7GN", "by": "Blake", "at": "2026-11-19T09:12:00Z",
         "set": ["note"], "standing": true, "undoable": false}]},
     "choices": {"accounts": [], "parts": [
       {"id": "h2", "name": "Avery's savings", "shared_with": []},
       {"id": "h3", "name": "Money owed to me", "shared_with": ["Casey"]}]}}
    """

private func entry() throws -> EntryScreen {
    guard case .ready(let found) = try decode(bankRow, as: EntryScreen.self) else {
        throw Engine.Failure.refused
    }
    return found
}

@Suite("Changing a row")
struct EditingTests {
    @Test("the engine's example of an entry is one the app reads")
    func fixtureShape() throws {
        let found = try replyDecoder().decode(Reply<EntryScreen>.self, from: fixture("entry")).answer
        guard case .ready(let screen) = found, let entry = screen.entry else {
            Issue.record("a ready answer with an entry")
            return
        }
        #expect(entry.from == .ledger)
        #expect(entry.history.first?.by == "you")
        #expect(entry.account?.sharedWith == ["Blake"])
    }

    @Test("a bank's row says its date and amount are the bank's, in one line")
    func fixed() throws {
        let row = try #require(try entry().entry)
        #expect(row.may.amount == false)
        #expect(EntryWords.fixed(row) == "The date, amount and account are as the bank sent them, so they stay as they are.")
    }

    @Test("Save on a row nobody reviewed says it reviews it too, and books it as shown")
    func saveAndReview() throws {
        let draft = EntryDraft(try #require(try entry().entry))
        #expect(draft.saveLabel == "Save and Review")
        #expect(draft.canSave)
        guard case .object(let set)? = draft.given["set"] else {
            Issue.record("a change to send")
            return
        }
        #expect(set["category"] == .text("Expenses:Groceries"))
    }

    @Test("a word emptied goes back to the row's own, and an unchanged one is not sent")
    func words() throws {
        var draft = EntryDraft(try #require(try entry().entry))
        draft.payee = ""
        draft.note = "Half is Sam's"
        let set = draft.changes
        #expect(set["payee"] == .nothing)
        #expect(set["note"] == .text("Half is Sam's"))
        #expect(set["narration"] == nil)
    }

    @Test("a split's remainder is live, in the row's own places, and must reach zero")
    func split() throws {
        var draft = EntryDraft(try #require(try entry().entry))
        draft.splitting = true
        draft.parts = [
            DraftPart(target: .category(CategoryRef(name: "Expenses:Groceries", label: "Groceries")), share: "96.40"),
            DraftPart(target: .category(CategoryRef(name: "Expenses:Home", label: "Home")), share: "40"),
        ]
        #expect(draft.places == 2)
        #expect(draft.remainder == Decimal(string: "5.70"))
        #expect(!draft.canSave)
        #expect(EntryWords.remainder(draft, currency: "USD").hasSuffix("is left to place."))
        draft.parts[1].share = "45.700"
        #expect(draft.share(draft.parts[1]) == nil, "finer than the row's own cents")
        draft.parts[1].share = "45.70"
        #expect(draft.remainder == 0)
        #expect(draft.canSave)
        guard case .object(let set)? = draft.given["set"], case .objects(let parts)? = set["parts"] else {
            Issue.record("parts to send")
            return
        }
        // In the row's own sign, the last taking the rest.
        #expect(parts[0]["amount"] == .text("-96.40"))
        #expect(parts[1]["rest"] == .flag(true))
        #expect(parts[1]["amount"] == nil)
    }

    @Test("typing in one part of two fills the other with what is left, until it is typed in too")
    func fillsTheRest() throws {
        var draft = EntryDraft(try #require(try entry().entry))
        draft.split()
        #expect(draft.parts[0].share == "142.10")
        draft.setShare(draft.parts[1].id, "40.00")
        #expect(draft.parts[0].share == "102.10")
        #expect(draft.remainder == 0)
        draft.setShare(draft.parts[0].id, "100.00")
        #expect(draft.parts[1].share == "40.00", "typed in, it is the person's")
        #expect(draft.remainder == Decimal(string: "2.10"))
        draft.addPart()
        #expect(draft.parts[2].share == "2.10", "a new part holds what is left")
        #expect(draft.remainder == 0)
    }

    @Test("a note moving onto an account another member owns says who will see it")
    func newReaders() throws {
        let screen = try entry()
        var draft = EntryDraft(try #require(screen.entry))
        draft.note = "For the dentist"
        draft.category = .account(screen.choices.parts[1])
        #expect(draft.newReaders == ["Casey"])
        #expect(EntryWords.newReaders(draft.newReaders) == "Casey will see this note, as they own an account it goes to.")
        // Blake owns the account it is on already.
        draft.category = .account(OwnedAccount(id: "h4", name: "Joint savings", sharedWith: ["Blake"]))
        #expect(draft.newReaders.isEmpty)
    }

    @Test("its history names who changed it")
    func history() throws {
        let row = try #require(try entry().entry)
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        let said = EntryWords.change(row.history[0], calendar: calendar)
        #expect(said == "Blake changed the note · \(Figures.day(Day(year: 2026, month: 11, day: 19)))")
        #expect(EntryWords.did(["category", "note"]) == "changed the category and the note")
        #expect(EntryWords.did(["accepted", "description"]) == "accepted it and changed the description")
        #expect(EntryWords.did(["put back"]) == "put it back")
        let at = Date(timeIntervalSince1970: 1_795_000_000)
        let gone = EditableEntry.Change(ruling: "R1", by: "you", at: at, set: ["note"], standing: false, undoable: false)
        let undo = EditableEntry.Change(ruling: "R2", by: "you", at: at, set: ["taken back"], standing: false, undoable: false)
        #expect(EntryWords.change(gone, calendar: calendar).hasSuffix(" · no longer stands"))
        #expect(!EntryWords.change(undo, calendar: calendar).contains("no longer"))
        let back = EditableEntry.Change(ruling: "R3", by: "Blake", at: at, set: ["brought back"], standing: false, undoable: false)
        #expect(EntryWords.change(back, calendar: calendar).hasPrefix("Blake brought it back · "))
        #expect(!EntryWords.change(back, calendar: calendar).contains("no longer"))
        #expect(EntryWords.did(["moved away"]) == "moved it away")
    }

    @Test("a history says what each change set, as it was and is, and never names another account")
    func historyValues() throws {
        let found = try replyDecoder().decode(Reply<EntryScreen>.self, from: fixture("entry")).answer
        guard case .ready(let screen) = found, let entry = screen.entry else {
            Issue.record("a ready answer with an entry")
            return
        }
        let (changed, left) = (entry.history[0], entry.history[1])
        #expect(HistoryWords.lines(changed) == [
            "Category: Groceries \u{2212}15.00, another account \u{2212}5.00 \u{2192} Groceries",
            "Note: \u{201C}Zq market run\u{201D}",
        ])
        #expect(left.leftFor == ["you"])
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        #expect(EntryWords.change(left, calendar: calendar).hasPrefix("Blake left it for you · "))
        #expect(HistoryWords.leave(left) == "\u{201C}Zq which shop was this?\u{201D}")

        let at = Date(timeIntervalSince1970: 1_795_000_000)
        let made = EditableEntry.Change(
            ruling: "R1", by: "Avery", at: at, set: ["added"], standing: true, undoable: false,
            values: [
                HistoryValue(field: "category", was: nil, now: .place(.category(CategoryRef(name: "Expenses:Zq:Snacks", label: "Snacks")))),
                HistoryValue(field: "payee", was: nil, now: .text("Zq Corner Cart")),
                HistoryValue(field: "amount", was: nil, now: .text("-1206.50")),
            ])
        #expect(HistoryWords.lines(made) == ["\u{201C}Zq Corner Cart\u{201D} · Snacks · \u{2212}1,206.50"])
        let recount = EditableEntry.Change(
            ruling: "R2", by: "Avery", at: at, set: ["counted"], standing: true, undoable: false,
            values: [HistoryValue(field: "balance", was: .text("80.00"), now: .text("75.00"))])
        #expect(HistoryWords.lines(recount) == ["Counted: 80.00 \u{2192} 75.00"])
        #expect(EntryWords.change(recount, calendar: calendar).hasPrefix("Avery counted it · "))
        let cleared = HistoryValue(field: "note", was: .text("Zq ours"), now: nil)
        #expect(HistoryWords.line(cleared) == "Note: \u{201C}Zq ours\u{201D} removed")
        let leftOut = HistoryValue(field: "excluded", was: .flag(false), now: .flag(true))
        #expect(HistoryWords.line(leftOut) == "Left out of the books")
        let moved = HistoryValue(field: "account", was: .place(.elsewhere), now: .place(.account(OwnedAccount(id: "a", name: "Cash"))))
        #expect(HistoryWords.line(moved) == "Account: another account \u{2192} Cash")
    }

    @Test("an entry of the ledger shows its day and amount as the app writes them, and reads them as typed")
    func facts() throws {
        guard case .ready(let screen) = try replyDecoder().decode(Reply<EntryScreen>.self, from: fixture("entry")).answer,
            let found = screen.entry
        else {
            Issue.record("a ready answer with an entry")
            return
        }
        var draft = EntryDraft(found)
        #expect(draft.amountText == "\u{2212}20.00")
        #expect(draft.typedDay == found.date)
        #expect(draft.changes.isEmpty, "nothing typed, nothing sent")
        draft.amountText = "-1,250.5"
        draft.dayText = "Mar 9, 2025"
        draft.account = screen.choices.accounts[0]
        #expect(draft.changes["amount"] == .text("-1250.50"))
        #expect(draft.changes["date"] == .text("2025-03-09"))
        #expect(draft.changes["account"] == .text("h7Qw"))
        #expect(draft.canSave)
        draft.dayText = "the ides of March"
        #expect(draft.factsInvalid)
        #expect(!draft.canSave)
    }

    @Test("a day and an amount are read as a person types them")
    func reading() {
        let near = Day(year: 2026, month: 11, day: 20)
        let posix = Locale(identifier: "en_US_POSIX")
        for typed in ["2026-03-05", "Mar 5, 2026", "March 5 2026", "3/5/2026", "Mar 5"] {
            #expect(Figures.readDay(typed, near: near, locale: posix) == Day(year: 2026, month: 3, day: 5), "\(typed)")
        }
        #expect(Figures.readDay("Feb 30, 2026", near: near, locale: posix) == nil)
        #expect(Figures.readDay("soon", near: near, locale: posix) == nil)
        #expect(EntryDraft.readAmount("\u{2212}40.00", places: 2) == Decimal(-40))
        #expect(EntryDraft.readAmount("-40", places: 2) == Decimal(-40))
        #expect(EntryDraft.readAmount("$1,200.10", places: 2) == Decimal(string: "1200.10"))
        #expect(EntryDraft.readAmount("+3.5", places: 2) == Decimal(string: "3.5"))
        #expect(EntryDraft.readAmount("1.005", places: 2) == nil)
        #expect(EntryDraft.readAmount("forty", places: 2) == nil)
        #expect(EntryDraft.shown(Decimal(-1200), places: 2) == "\u{2212}1,200.00")
    }

    @Test("a refusal's own words reach the editor, and what was typed stays")
    func refused() async throws {
        let engine = Acted(answers: [bankRow], results: [
            ActResult(outcome: .refused, refused: .init(why: "checked", said: "That would change a balance your ledger checks, so it was not saved."))
        ])
        let decisions = await Decisions(engine: engine)
        let editor = await EntryEditor(id: "5f0c2a9e1d", engine: engine, decisions: decisions)
        await editor.open()
        await MainActor.run { editor.draft?.note = "Typed" }
        await editor.save()
        let refusal = await editor.refusal
        let note = await editor.draft?.note
        #expect(refusal == "That would change a balance your ledger checks, so it was not saved.")
        #expect(note == "Typed")
    }

    @Test("an act's reply carries the entry it made and why it was refused")
    func actShape() throws {
        let line = #"{"id":3,"outcome":"refused","ruling":null,"rows":0,"changed":0,"refused":{"why":"too_much","said":"No."}}"#
        let found = try replyDecoder().decode(ActResult.self, from: Data(line.utf8))
        #expect(found.refused == .init(why: "too_much", said: "No."))
        let made = try replyDecoder().decode(ActResult.self, from: Data(#"{"id":4,"outcome":"entered","ruling":"K4WZQ7HD2MXVNA3B","rows":1,"changed":0,"entry":"b81f"}"#.utf8))
        #expect(made.entry == "b81f")
    }
}

/// Answers asks from a list and acts from another, in order.
private actor Acted: Acting {
    private var answers: [String]
    private var results: [ActResult]

    init(answers: [String], results: [ActResult]) {
        self.answers = answers
        self.results = results
    }

    func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> Answer<Content> {
        guard !answers.isEmpty else { return try decode(answersLast ?? bankRow) }
        let answer = answers.removeFirst()
        answersLast = answer
        return try decode(answer)
    }

    private var answersLast: String?

    func act(_ action: String, with given: Given) async throws -> ActResult {
        guard !results.isEmpty else { throw Engine.Failure.stopped }
        return results.removeFirst()
    }
}
