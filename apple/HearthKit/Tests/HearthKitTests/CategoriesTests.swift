import Foundation
import Testing

@testable import HearthKit

@Suite("Categories, as the engine answers it, acts on it and the screen says it")
struct CategoriesTests {
    private struct Unready: Error {}

    private func answer() throws -> Categories {
        let reply = try replyDecoder().decode(Reply<Categories>.self, from: fixture("categories"))
        guard case .ready(let categories) = reply.answer else { throw Unready() }
        return categories
    }

    @Test("the fixture the engine's own tests check is the one the app reads, in its order")
    func fixtureShape() throws {
        let categories = try answer()
        #expect(categories.sections.map(\.key) == ["spending", "income", "not_spending"])
        let spending = try #require(categories.sections.first)
        #expect(spending.amount == money("1248.09"))
        #expect(spending.groups.map(\.label) == ["Zq", "Essentials"])
        #expect(spending.groups.map(\.made) == [false, true])
        #expect(spending.categories.map(\.label) == ["Dining", "Home", "Food shop"])
        let shop = try #require(categories.category("Expenses:Zq:Food:Groceries"))
        #expect(shop.guessedLabel == "Groceries")
        #expect(shop.rows == 2)
        #expect(shop.months.count == 12)
        #expect(shop.rules.first?.says.contains("usually") == true)
        #expect(shop.history.map(\.act) == ["UGXXDEB4UANND4Z6", "Y6AFPEZWCZDPVNPR"])
        // Between your accounts is a line of the not counted section, and no category.
        let not = try #require(categories.sections.last)
        #expect(not.moved?.label == "Between your accounts")
        #expect(not.categories.map(\.kindLabel) == ["Not spending", "Tax"])
        #expect(categories.place(of: "Expenses:Zq:Food:Groceries")?.group.label == "Essentials")
        // Every lead of a category names an ask the answer holds.
        let ask = try #require(categories.journal(shop.leads?["amount"]))
        #expect(ask["categories"] == .list(["Expenses:Zq:Food:Groceries"]))
        #expect(ask["from"] == .text("2026-10-01"))
    }

    @Test("the screen says what counts as spending, a category's month and where it is")
    func words() throws {
        let categories = try answer()
        #expect(CategoriesWords.counted(categories) == "3 of 6 categories count as spending")
        let shop = try #require(categories.category("Expenses:Zq:Food:Groceries"))
        let place = try #require(categories.place(of: shop.name))
        #expect(CategoriesWords.eyebrow(shop, in: place.group, section: place.section) == "Category in Essentials")
        #expect(
            CategoriesWords.sub(shop, in: categories, locale: unitedStates)
                == "2 transactions this month \u{00B7} usual month $135")
        let taxes = try #require(categories.category("Expenses:Zq:Taxes"))
        let taxed = try #require(categories.place(of: taxes.name))
        #expect(CategoriesWords.eyebrow(taxes, in: taxed.group, section: taxed.section) == "Tax in Zq")
        let rule = try #require(shop.rules.first)
        #expect(CategoriesWords.learnedOn(rule, locale: unitedStates) == "Learned on Checking")
        #expect(CategoriesWords.refused("empty", said: "") == "A name needs at least one letter or number.")
    }

    @Test("each act's reply is read as saved with its token, refused in words, missing or undone")
    @MainActor
    func acts() async throws {
        let replies = try JSONSerialization.jsonObject(with: fixture("category_acts")) as? [String: Any] ?? [:]
        func result(_ key: String) throws -> ActResult {
            let value = replies[key] as Any
            let object = (value as? [String: Any]) ?? ["outcome": value]
            return try replyDecoder().decode(ActResult.self, from: JSONSerialization.data(withJSONObject: object))
        }
        let engine = Acts(results: [
            try result("label_category"), try result("new_group"), try result("refused"),
            try result("missing"), try result("undo_category"),
        ])
        var after = 0
        let desk = CategoryDesk(engine: engine, after: { after += 1 })
        #expect(await desk.label("Expenses:Zq:Home", "House") == .saved(act: "QPO2B6QNU5INQGCY", group: nil))
        #expect(await desk.newGroup(in: "spending", label: "Lifestyle") == .saved(act: "TTZXUSG35SIFXJ6G", group: "a73df1f988"))
        #expect(await desk.label("Expenses:Zq:Home", "") == .refused(why: "empty", said: "A name needs at least one letter or number."))
        #expect(await desk.group("Expenses:Zq:Home", in: "nowhere") == .missing)
        #expect(await desk.undo("QPO2B6QNU5INQGCY") == .undone)
        // Only what was saved or taken back sends the screens to ask again.
        #expect(after == 3, "after was \(after)")
        let sent = await engine.sent
        #expect(sent.map(\.action) == ["label_category", "new_group", "label_category", "group_category", "undo_category"])
        #expect(sent[0].given["label"] == .text("House"))
        #expect(sent[1].given["section"] == .text("spending"))
    }

    @Test("a category says how it counts, who decided, the kinds its root takes, and what can be forgotten")
    func kindsAndRules() throws {
        let categories = try answer()
        #expect(categories.kinds(for: "Expenses:Zq:Home").map(\.label) == ["Spending", "Tax", "Not spending"])
        #expect(categories.kinds(for: "Income:Zq:Salary").map(\.kind) == ["pay", "investment-income", "other-income"])
        let shop = try #require(categories.category("Expenses:Zq:Food:Groceries"))
        #expect(shop.kindSet == true)
        #expect(CategoriesWords.kindSet(shop) == "Set by a member")
        let home = try #require(categories.category("Expenses:Zq:Home"))
        #expect(CategoriesWords.kindSet(home) == "As its name says")
        #expect(shop.rules.first?.forget == "ZQINVENTEDTOKEN2")
        let forgotten = try #require(categories.forgotten?.first)
        #expect(forgotten.act == "ZQINVENTEDTOKEN3")
        #expect(CategoriesWords.forgotten(forgotten, asOf: categories.asOf, locale: unitedStates).hasPrefix("Zq Bistro, forgotten by Avery"))
        #expect(CategoriesWords.refused("kind", said: "") == "A category of its kind of money cannot count that way.")
    }

    @Test("a kind and a forget are sent as the engine reads them, a kind cleared as null")
    @MainActor
    func bookActs() async throws {
        let replies = try JSONSerialization.jsonObject(with: fixture("category_acts")) as? [String: Any] ?? [:]
        func result(_ key: String) throws -> ActResult {
            try replyDecoder().decode(ActResult.self, from: JSONSerialization.data(withJSONObject: replies[key] as Any))
        }
        let engine = Acts(results: [try result("set_kind"), try result("forget_rule"), try result("set_kind")])
        let desk = CategoryDesk(engine: engine)
        #expect(await desk.setKind("Expenses:Zq:Home", "tax") == .saved(act: "QPO2B6QNU5INQGCY", group: nil))
        #expect(await desk.forget(rule: "ZQINVENTEDTOKEN2") == .saved(act: "QPO2B6QNU5INQGCY", group: nil))
        _ = await desk.setKind("Expenses:Zq:Home", nil)
        let sent = await engine.sent
        #expect(sent.map(\.action) == ["set_kind", "forget_rule", "set_kind"])
        #expect(sent[0].given["kind"] == .text("tax"))
        #expect(sent[1].given["rule"] == .text("ZQINVENTEDTOKEN2"))
        #expect(sent[2].given["kind"] == .nothing)
    }

    @Test("while the books are worked out again, every footnote says its figures are from before")
    func recomputing() throws {
        let data = try fixture("categories")
        var object = try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
        var answer = object["answer"] as? [String: Any] ?? [:]
        answer["recomputing"] = true
        object["answer"] = answer
        let reply = try replyDecoder().decode(Reply<Categories>.self, from: JSONSerialization.data(withJSONObject: object))
        guard case .ready(let categories) = reply.answer else { throw Unready() }
        let said = CategoriesWords.footnote(categories, locale: unitedStates)
        #expect(said.contains { $0.kind == .caveat && $0.text == CategoriesWords.recomputing })
    }

    /// The fixture with each category's answer changed by `change`, by ledger name.
    private func changed(_ change: [String: [String: Any]], notice: String? = nil) throws -> Categories {
        var object = try JSONSerialization.jsonObject(with: fixture("categories")) as? [String: Any] ?? [:]
        var answer = object["answer"] as? [String: Any] ?? [:]
        if let notice { answer["merge_notice"] = notice }
        var sections = answer["sections"] as? [[String: Any]] ?? []
        for s in sections.indices {
            var groups = sections[s]["groups"] as? [[String: Any]] ?? []
            for g in groups.indices {
                var found = groups[g]["categories"] as? [[String: Any]] ?? []
                for c in found.indices {
                    guard let name = found[c]["name"] as? String, let fields = change[name] else { continue }
                    found[c].merge(fields) { $1 }
                }
                groups[g]["categories"] = found
            }
            sections[s]["groups"] = groups
        }
        answer["sections"] = sections
        object["answer"] = answer
        let reply = try replyDecoder().decode(Reply<Categories>.self, from: JSONSerialization.data(withJSONObject: object))
        guard case .ready(let categories) = reply.answer else { throw Unready() }
        return categories
    }

    @Test("a merge is told on both sides: where it went and what stays, and what it includes")
    func merged() throws {
        let plain = try answer()
        let home = try #require(plain.category("Expenses:Zq:Home"))
        #expect(home.mergedInto == nil && home.mergeAside == nil && home.mergedFrom == [])
        #expect(home.declared == false)
        #expect(CategoriesWords.mergedInto(home) == nil && CategoriesWords.stays(home) == nil)
        #expect(CategoriesWords.mergeChoice(home) == "Not merged")
        #expect(plain.mergeNotice?.hasPrefix("Merging makes both categories the household's") == true)

        let categories = try changed([
            "Expenses:Zq:Home": [
                "merged_into": ["name": "Expenses:Zq:Food:Groceries", "label": "Food shop"],
                "stays": ["before": "2026-03-01", "after": "2026-09-30", "only_in": ["USD"]],
            ],
            "Expenses:Zq:Food:Groceries": [
                "merged_from": [
                    ["name": "Expenses:Zq:Home", "label": "Home"], ["name": "Expenses:Zq:Food:Dining", "label": "Dining"],
                ]
            ],
        ])
        let merged = try #require(categories.category("Expenses:Zq:Home"))
        #expect(CategoriesWords.mergedInto(merged) == "Merged into Food shop")
        #expect(CategoriesWords.mergeChoice(merged) == "Food shop")
        #expect(
            CategoriesWords.stays(merged, locale: unitedStates)
                == "Rows before Mar 1, 2026 stay here, as Food shop opens that day."
                + " Rows after Sep 30, 2026 stay here, as Food shop closes that day."
                + " Rows in any currency but USD stay here, as Food shop is kept only in USD.")
        let shop = try #require(categories.category("Expenses:Zq:Food:Groceries"))
        #expect(CategoriesWords.includes(shop, locale: unitedStates) == "Includes Home and Dining")
        #expect(CategoriesWords.mergeAsked(merged, into: shop) == "Merge Home into Food shop?")

        // Where nothing stays for a reason, that reason says nothing.
        let partly = try changed([
            "Expenses:Zq:Home": [
                "merged_into": ["name": "Expenses:Zq:Food:Groceries", "label": "Food shop"],
                "stays": ["before": NSNull(), "after": NSNull(), "only_in": ["USD", "CAD"]],
            ]
        ])
        let home2 = try #require(partly.category("Expenses:Zq:Home"))
        #expect(
            CategoriesWords.stays(home2, locale: unitedStates)
                == "Rows in any currency but USD and CAD stay here, as Food shop is kept only in USD and CAD.")
    }

    @Test("a merge the books set aside is said in the engine's words, and merges nothing")
    func setAside() throws {
        let says =
            "The books cannot hold the merge into Food shop now, so this category and Food shop stay as they were before it; it holds again by itself once the books can."
        let categories = try changed([
            "Expenses:Zq:Home": [
                "merge_aside": ["into": ["name": "Expenses:Zq:Food:Groceries", "label": "Food shop"], "says": says]
            ]
        ])
        let home = try #require(categories.category("Expenses:Zq:Home"))
        #expect(home.mergeAside?.says == says)
        #expect(home.mergeAside?.into?.label == "Food shop")
        #expect(CategoriesWords.mergedInto(home) == nil)
        #expect(CategoriesWords.refused("merge_roots", said: "") == "Spending merges only into spending, and income only into income.")
        // A merge the books cannot hold is one refusal, said in the engine's one sentence.
        let notHeld = "The books cannot hold this merge now, so nothing was changed."
        #expect(CategoriesWords.refused("merge_not_held", said: notHeld) == notHeld)
        #expect(CategoriesWords.refused("merge_not_held", said: "") == notHeld)
    }

    @Test("a category may be merged into another under its root, its own section first, never into a loop")
    func mergeTargets() throws {
        let plain = try answer()
        let home = plain.mergeTargets(for: "Expenses:Zq:Home")
        #expect(home.map(\.section.key) == ["spending", "not_spending"])
        #expect(home.first?.categories.map(\.label) == ["Dining", "Food shop"])
        #expect(!home.flatMap(\.categories).contains { $0.name.hasPrefix("Income:") })
        #expect(plain.mergeTargets(for: "Income:Zq:Salary").isEmpty)

        let categories = try changed([
            "Expenses:Zq:Home": ["merged_from": [["name": "Expenses:Zq:Food:Dining", "label": "Dining"]]],
            "Expenses:Zq:Taxes": ["merged_into": ["name": "Expenses:Zq:Home", "label": "Home"]],
        ])
        // Not into one merged into it, nor into one merged away already.
        let names = categories.mergeTargets(for: "Expenses:Zq:Home").flatMap(\.categories).map(\.name)
        #expect(!names.contains("Expenses:Zq:Food:Dining"))
        #expect(!names.contains("Expenses:Zq:Taxes"))
        #expect(names.contains("Expenses:Zq:Food:Groceries"))
    }

    @Test("a merge is sent as the engine reads it, and the screens ask again after it")
    @MainActor
    func mergeAct() async throws {
        // A merge replies as every act does: the set_kind reply is one.
        let replies = try JSONSerialization.jsonObject(with: fixture("category_acts")) as? [String: Any] ?? [:]
        let saved = try replyDecoder().decode(
            ActResult.self, from: JSONSerialization.data(withJSONObject: replies["set_kind"] as Any))
        let engine = Acts(results: [saved])
        var after = 0
        let desk = CategoryDesk(engine: engine, after: { after += 1 })
        #expect(
            await desk.merge("Expenses:Zq:Home", into: "Expenses:Zq:Food:Groceries")
                == .saved(act: "QPO2B6QNU5INQGCY", group: nil))
        #expect(after == 1)
        let sent = await engine.sent
        #expect(sent.map(\.action) == ["merge_category"])
        #expect(sent[0].given["category"] == .text("Expenses:Zq:Home"))
        #expect(sent[0].given["into"] == .text("Expenses:Zq:Food:Groceries"))
        #expect(sent[0].given.count == 2)
    }

    @Test("a category says whether a member made it, and which of the bank's categories land in it")
    func madeAndBank() throws {
        let plain = try answer()
        let home = try #require(plain.category("Expenses:Zq:Home"))
        #expect(home.made == false)
        #expect(home.bank == [])
        let says = "Food and drink: groceries"
        let categories = try changed([
            "Expenses:Zq:Home": [
                "made": true, "bank": [["category": "FOOD_AND_DRINK_GROCERIES", "says": says]],
            ]
        ])
        let made = try #require(categories.category("Expenses:Zq:Home"))
        #expect(made.made == true)
        #expect(made.bank?.map(\.says) == [says])
        #expect(made.bank?.first?.category == "FOOD_AND_DRINK_GROCERIES")
        #expect(CategoriesWords.bank(made, locale: unitedStates) == says)
        #expect(CategoriesWords.bank(home) == nil)
        let two = try changed([
            "Expenses:Zq:Home": [
                "made": true,
                "bank": [
                    ["category": "FOOD_AND_DRINK_GROCERIES", "says": says],
                    ["category": "GENERAL_MERCHANDISE_SUPERSTORES", "says": "General merchandise: superstores"],
                ],
            ]
        ])
        let both = try #require(two.category("Expenses:Zq:Home"))
        #expect(
            CategoriesWords.bank(both, locale: unitedStates)
                == "Food and drink: groceries and General merchandise: superstores")
    }

    @Test("a new category's refusal is said beside the field it is about, in the engine's words")
    func newCategoryFields() throws {
        for why in ["not_a_category", "section", "exists", "name_unseen", "name_mixed", "name_taken"] {
            #expect(CategoriesWords.field(of: why) == .name, "\(why)")
        }
        #expect(CategoriesWords.field(of: "other_section") == .group)
        for why in ["empty", "long", "unreadable", "mixed", "taken"] {
            #expect(CategoriesWords.field(of: why) == .label, "\(why)")
        }
        #expect(CategoriesWords.field(of: "kind") == .form)
        // The engine tells each section's root, which leads the name; a member types the rest.
        let categories = try answer()
        #expect(categories.sections.map(\.root) == ["Expenses", "Income", "Expenses"])
        #expect(CategoriesWords.newName("Hobbies", under: "Expenses") == "Expenses:Hobbies")
        #expect(CategoriesWords.newName(" Travel:Flights ", under: "Expenses") == "Expenses:Travel:Flights")
        #expect(CategoriesWords.newName("Gifts", under: "Income") == "Income:Gifts")
        #expect(!CategoriesWords.namePrompt(section: "spending").contains(":"))
        // The engine's sentence is what is said, whatever the app would have said.
        let replies = try JSONSerialization.jsonObject(with: fixture("category_acts")) as? [String: Any] ?? [:]
        let refused = (replies["refused_name"] as? [String: Any])?["refused"] as? [String: Any]
        let said = try #require(refused?["said"] as? String)
        #expect(CategoriesWords.refused("name_taken", said: said) == said)
        #expect(CategoriesWords.refused("in_use", said: "").hasPrefix("Transactions are booked to it"))
    }

    @Test("making, removing and starting are sent as the engine reads them, and the screens ask again")
    @MainActor
    func makeRemoveStart() async throws {
        let replies = try JSONSerialization.jsonObject(with: fixture("category_acts")) as? [String: Any] ?? [:]
        func result(_ key: String) throws -> ActResult {
            let value = replies[key] as Any
            let object = (value as? [String: Any]) ?? ["outcome": value]
            return try replyDecoder().decode(ActResult.self, from: JSONSerialization.data(withJSONObject: object))
        }
        let engine = Acts(results: [
            try result("new_category"), try result("refused_name"), try result("new_category"),
            try result("remove_category"), try result("start_categories"),
        ])
        var after = 0
        let desk = CategoryDesk(engine: engine, after: { after += 1 })
        #expect(await desk.newCategory("Expenses:Zq:Pets", in: "spending") == .saved(act: "QPO2B6QNU5INQGCY", group: nil))
        guard case .refused(let why, let said) = await desk.newCategory("Expenses:Zq:PETS", in: "spending") else {
            Issue.record("a name like one shown was not refused")
            return
        }
        #expect(why == "name_taken" && CategoriesWords.field(of: why) == .name && said.hasPrefix("That name reads the same"))
        _ = await desk.newCategory("Expenses:Zq:Vet", in: "spending", group: "a73df1f988", label: "Vet bills")
        #expect(await desk.remove("Expenses:Zq:Pets") == .saved(act: "QPO2B6QNU5INQGCY", group: nil))
        #expect(await desk.start(from: "simple") == .saved(act: "QPO2B6QNU5INQGCY", group: nil))
        #expect(after == 4, "after was \(after)")
        // Each act saved counts, a refusal does not: what was said of one act ends at the next.
        #expect(desk.saved == 4)
        let sent = await engine.sent
        #expect(sent.map(\.action) == ["new_category", "new_category", "new_category", "remove_category", "start_categories"])
        // No group and no label are left out, never sent empty.
        #expect(sent[0].given == ["category": .text("Expenses:Zq:Pets"), "section": .text("spending")])
        #expect(sent[2].given["group"] == .text("a73df1f988"))
        #expect(sent[2].given["label"] == .text("Vet bills"))
        #expect(sent[3].given == ["category": .text("Expenses:Zq:Pets")])
        #expect(sent[4].given == ["start": .text("simple")])
    }

    @Test("a label set back to its name, and a category back in its guess, send null")
    @MainActor
    func nulls() async throws {
        let engine = Acts(results: [ActResult(outcome: .amended), ActResult(outcome: .amended)])
        let desk = CategoryDesk(engine: engine)
        _ = await desk.label("Expenses:Zq:Home", nil)
        _ = await desk.group("Expenses:Zq:Home", in: nil)
        let sent = await engine.sent
        #expect(sent[0].given["label"] == .nothing)
        #expect(sent[1].given["group"] == .nothing)
    }
}

@Suite("Home and Spending read one unreviewed figure, and the answers the frame reads")
struct HomeFiguresTests {
    private struct Unready: Error {}

    private func ready<Content: Decodable & Sendable>(_ name: String, as content: Content.Type) throws -> Content {
        let reply = try replyDecoder().decode(Reply<Content>.self, from: fixture(name))
        guard case .ready(let found) = reply.answer else { throw Unready() }
        return found
    }

    @Test("Home's footnote says what rests on review exactly as Spending's does")
    func oneFigure() throws {
        let spending = try ready("spending", as: Spending.self)
        let overview = try ready("overview", as: Overview.self)
        let line = try #require(SpendingWords.unreviewed(spending, locale: unitedStates))
        #expect(line == "2 transactions not reviewed yet, $12 of this month's spending.")
        let home = FrameWords.homeFootnote(overview, withTax: false, spending: spending, locale: unitedStates)
        let said = SpendingWords.footnote(spending, locale: unitedStates)
        #expect(home.contains(FootnoteSentence(line, .caveat, identifier: "overview.footnote")))
        #expect(said.contains(FootnoteSentence(line, .caveat, identifier: "spending.footnote")))
        // And the overview's own count of what waits is not said beside it.
        #expect(!home.map(\.text).joined(separator: " ").contains("accounts you alone own"))
    }

    @Test("the overview says who the viewer is, its latest rows and what net worth is made of")
    func overview() throws {
        let overview = try ready("overview", as: Overview.self)
        #expect(overview.you == "Avery")
        #expect(overview.latest?.first?.payee == "Quill Bookshop")
        #expect(overview.latest?.first?.position == 2)
        let made = try #require(overview.netWorth.madeOf)
        #expect(made.groups.map(\.title) == ["Cash", "Investments", "Credit"])
        #expect(made.shared.map(\.title) == ["Blake"])
        #expect(made.total == money("354105.63"))
    }


    @Test("net worth's line under its heading gives way a part at a time, down to whose and the day")
    func netWorthSubs() throws {
        let overview = try ready("overview", as: Overview.self)
        let subs = FrameWords.netWorthSubs(overview.netWorth, asOf: overview.asOf, locale: unitedStates)
        #expect(subs.first == FrameWords.netWorthSub(overview.netWorth, asOf: overview.asOf, locale: unitedStates))
        #expect(subs.last?.hasPrefix("Household, ") == true)
        #expect(subs.last?.contains("with") == false)
    }

    @Test("a journal's rows are told apart by position across all its days, which lists key them by")
    func positionsAcrossDays() throws {
        let reply = try replyDecoder().decode(Reply<Journal>.self, from: fixture("transactions"))
        guard case .ready(let journal) = reply.answer else { throw Unready() }
        #expect(Set(journal.entries.map(\.date)).count > 1)
        #expect(Set(journal.entries.map(\.id)).count == journal.entries.count)
    }

    @Test("each bank names the accounts it feeds")
    func banks() throws {
        let reply = try replyDecoder().decode(Reply<Banks>.self, from: fixture("banks"))
        guard case .ready(let banks) = reply.answer else { throw Unready() }
        #expect(banks.banks.map { $0.accounts.map(\.name) } == [["Everyday checking"], ["Brokerage"]])
    }

    @Test("Spending's categories come by the household's groups, the rest after them")
    func groups() throws {
        let spending = try ready("spending", as: Spending.self)
        let grouped = spending.grouped
        #expect(grouped.map { $0.group?.label } == ["Food", nil])
        #expect(grouped[0].categories.map(\.label) == ["Dining"])
        #expect(grouped[1].categories.map(\.label) == ["Groceries", "Home"])
    }
}

/// Answers acts from a list, in order, and keeps what each was sent.
private actor Acts: Acting {
    private var results: [ActResult]
    private(set) var sent: [(action: String, given: Given)] = []

    init(results: [ActResult]) {
        self.results = results
    }

    func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> Answer<Content> {
        throw Engine.Failure.stopped
    }

    func act(_ action: String, with given: Given) async throws -> ActResult {
        sent.append((action, given))
        guard !results.isEmpty else { throw Engine.Failure.stopped }
        return results.removeFirst()
    }
}
