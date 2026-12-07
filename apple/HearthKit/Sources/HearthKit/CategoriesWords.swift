import Foundation

/// How the Categories screen says what the engine's `categories` answer holds
/// (`docs/categories.md`); none of it works out a figure.
public enum CategoriesWords {
    /// The headline's label: "Counted as spending, this month".
    public static func headline(_ categories: Categories, locale: Locale = .current) -> String {
        categories.soFar
            ? "Counted as spending, this month"
            : "Counted as spending, \(SpendingWords.monthYear(categories.period.from, locale: locale))"
    }

    /// Under the headline: "9 of 14 categories count as spending", of those shown.
    public static func counted(_ categories: Categories) -> String {
        let shown = categories.sections.flatMap(\.categories).filter { !$0.hidden }
        let spending = shown.filter { $0.kind == "spending" }.count
        return "\(spending.formatted()) of \(counted(shown.count)) count as spending"
    }

    /// "1 category", "14 categories".
    public static func counted(_ count: Int) -> String {
        count == 1 ? "1 category" : "\(count.formatted()) categories"
    }

    /// A group's name as a row says it: its label, or, for the categories in no group, so.
    public static func group(_ group: Categories.Group) -> String {
        group.label ?? "No group"
    }

    /// The inspector's eyebrow over a category: "Category in Essentials", "Tax, in no group".
    public static func eyebrow(_ category: Categories.Category, in group: Categories.Group, section: Categories.Section) -> String {
        let what = section.key == "not_spending" ? category.kindLabel : "Category"
        guard let label = group.label else { return "\(what), in no group" }
        return "\(what) in \(label)"
    }

    /// Under a category's figure: "2 transactions this month · usual month $880".
    public static func sub(_ category: Categories.Category, in categories: Categories, locale: Locale = .current) -> String {
        var said = ReviewWords.transactions(category.rows) + (categories.soFar ? " this month" : "")
        if let usual = category.usual {
            said += " \u{00B7} usual month \(Figures.total(usual, currency: categories.currency, locale: locale))"
        } else {
            said += " \u{00B7} no usual month yet"
        }
        return said
    }

    /// Under a group's figure: "3 categories · usual month $1,431".
    public static func groupSub(_ group: Categories.Group, in categories: Categories, locale: Locale = .current) -> String {
        var said = counted(group.categories.count)
        if let usual = group.usual {
            said += " \u{00B7} usual month \(Figures.total(usual, currency: categories.currency, locale: locale))"
        }
        return said
    }

    /// Said once, before the first act on a category nobody has acted on: what acting does.
    public static let becomesTheHouseholds =
        "Changing how it reads makes it the household's: its name, label and history are shown to every member from then on."

    /// What a usual month nobody can know yet says, where its figure would be.
    public static let noUsual = "Not enough history yet: a usual month needs three full months."

    /// A rule's foot: the accounts it learned on.
    public static func learnedOn(_ rule: Categories.Rule, locale: Locale = .current) -> String? {
        guard !rule.on.isEmpty else { return nil }
        let where_ = rule.on.map(\.name).formatted(.list(type: .and).locale(locale))
        let how: String =
            switch rule.source {
            case "ledger": "From your ledger, on "
            case "bank": "From the bank's category, on "
            default: "Learned on "
            }
        return how + where_
    }

    /// One act of a category's history: "Avery, Oct 20".
    public static func by(_ act: Categories.Act, asOf: Day, calendar: Calendar = .current, locale: Locale = .current) -> String {
        let day = Day(act.at, in: calendar)
        return "\(act.by), \(Figures.day(day, asOf: asOf, locale: locale))"
    }

    /// A sentence for a refusal the engine gave no words for, by its word.
    public static func refused(_ why: String, said: String) -> String {
        if !said.isEmpty { return said }
        switch why {
        case "empty": return "A name needs at least one letter or number."
        case "long": return "That name is too long."
        case "unreadable": return "That name has a character names are not written with."
        case "mixed": return "That name mixes letters of alphabets that look alike."
        case "taken": return "Another category, or group, already reads that way."
        case "other_section": return "A category goes only in a group of its own section."
        case "kind": return "A category of its kind of money cannot count that way."
        case "merge_same": return "A category cannot be merged into itself, or into one merged into it."
        case "merge_roots": return "Spending merges only into spending, and income only into income."
        case "merge_not_held": return "The books cannot hold this merge now, so nothing was changed."
        case "not_a_category":
            return "A category's name is its section's root, then its parts, each starting with a capital letter or a number, as in Expenses:Groceries."
        case "section": return "Spending and what is not counted as spending are under Expenses, income under Income."
        case "exists": return "That category is there already."
        case "in_use": return "Transactions are booked to it, so it stays; merge it into another category instead."
        case "not_made": return "Only a category made in hearth can be removed; merge this one into another instead."
        case "chosen": return "Your household has chosen how to start its categories already; change them in Categories."
        case "ledger": return "Your household keeps its own ledger, so its categories come from it."
        case "no_ledger": return "Your household keeps no ledger of its own to start from."
        default: return "That was not saved."
        }
    }

    /// The fields of a new category a refusal may be about.
    public enum NewCategoryField: Sendable, Equatable {
        /// Its name in the books, which the section's root starts.
        case name
        case group
        case label
        /// Nothing one field holds: said under the form as a whole.
        case form
    }

    /// Which field of a new category the engine's refusal is about, by its word, so its
    /// sentence is said beside that field (`docs/native.md`, "How categories read").
    public static func field(of why: String) -> NewCategoryField {
        switch why {
        case "not_a_category", "section", "exists", "name_unseen", "name_mixed", "name_taken": .name
        case "other_section": .group
        case "empty", "long", "unreadable", "mixed", "taken": .label
        default: .form
        }
    }

    /// What a new category's name field shows before anything is typed: an example of what
    /// follows the section's root, which leads the field, never sent.
    public static func namePrompt(section: String) -> String {
        switch section {
        case "income": "Gifts"
        case "not_spending": "Savings"
        default: "Garden"
        }
    }

    /// The name a new category is made with: the root the engine tells of its section, then
    /// what the member typed after it, as in `Expenses:Hobbies` or `Expenses:Travel:Flights`.
    /// Only the spaces around what was typed are left out; the engine judges the rest.
    public static func newName(_ typed: String, under root: String) -> String {
        "\(root):\(typed.trimmingCharacters(in: .whitespaces))"
    }

    /// The quiet line over the list after a category was removed, beside its Undo.
    public static func removed(_ label: String) -> String { "Removed \(label)" }

    /// The quiet line over the list after the household started from a way, beside its Undo.
    public static func started(_ way: Starters.Way) -> String { started(way.label) }

    /// The same, by the way's label alone.
    public static func started(_ label: String) -> String { "Started from \(label)" }

    /// The head of what a category takes in from the bank's own categories, by the household's
    /// map; each line under it is the engine's own words.
    public static let fromTheBank = "From your bank"

    /// Under that head, each of the bank's categories whose rows land in it, in the engine's own
    /// words, as one list: "Food and drink: groceries and Food and drink: supermarkets". Nil
    /// where none does.
    public static func bank(_ category: Categories.Category, locale: Locale = .current) -> String? {
        guard let bank = category.bank, !bank.isEmpty else { return nil }
        return bank.map(\.says).formatted(.list(type: .and).locale(locale))
    }

    /// Under "Counts as": who decided how it counts, quietly.
    public static func kindSet(_ category: Categories.Category) -> String? {
        guard let set = category.kindSet else { return nil }
        return set ? "Set by a member" : "As its name says"
    }

    /// Said once, before the first rule is forgotten: what forgetting does.
    public static let forgetExplained =
        "hearth will stop suggesting this from what was decided so far, and learn again from what you decide next."

    /// One forgotten rule: "Zq Bistro, forgotten by Avery, Oct 20".
    public static func forgotten(_ rule: Categories.Forgotten, asOf: Day, calendar: Calendar = .current, locale: Locale = .current) -> String {
        var said = (rule.merchant.map { $0.capitalized } ?? "What the bank calls it") + ", forgotten"
        if let by = rule.by { said += " by \(by)" }
        if let at = rule.at { said += ", \(Figures.day(Day(at, in: calendar), asOf: asOf, locale: locale))" }
        return said
    }

    /// Over a category merged away: "Merged into Groceries".
    public static func mergedInto(_ category: Categories.Category) -> String? {
        category.mergedInto.map { "Merged into \($0.label)" }
    }

    /// What of a merged category's rows stay on it, each as the engine says why, one sentence
    /// each: "Rows before Mar 1, 2026 stay here, as Groceries opens that day." Nil where
    /// nothing stays.
    public static func stays(_ category: Categories.Category, locale: Locale = .current) -> String? {
        guard let into = category.mergedInto, let stays = category.stays else { return nil }
        var said: [String] = []
        if let before = stays.before {
            said.append("Rows before \(Figures.date(before, locale: locale)) stay here, as \(into.label) opens that day.")
        }
        if let after = stays.after {
            said.append("Rows after \(Figures.date(after, locale: locale)) stay here, as \(into.label) closes that day.")
        }
        if let only = stays.onlyIn {
            let kept = only.formatted(.list(type: .and).locale(locale))
            said.append(
                only.isEmpty
                    ? "Rows stay here, as \(into.label) is kept in no currency."
                    : "Rows in any currency but \(kept) stay here, as \(into.label) is kept only in \(kept).")
        }
        return said.isEmpty ? nil : said.joined(separator: " ")
    }

    /// Over a category others were merged into: "Includes Deli and Snacks".
    public static func includes(_ category: Categories.Category, locale: Locale = .current) -> String? {
        guard let from = category.mergedFrom, !from.isEmpty else { return nil }
        return "Includes " + from.map(\.label).formatted(.list(type: .and).locale(locale))
    }

    /// What a merge asks before it is made: "Merge Deli into Groceries?"
    public static func mergeAsked(_ category: Categories.Category, into: Categories.Category) -> String {
        "Merge \(category.label) into \(into.label)?"
    }

    /// What the "Merge into" pop-up reads: where it went, or that it is in none.
    public static func mergeChoice(_ category: Categories.Category) -> String {
        category.mergedInto?.label ?? "Not merged"
    }

    /// What a screen says while the books are worked out again with a change: its figures are
    /// from before it.
    public static let recomputing = "Working out the books with the latest change; these figures are from before it."

    /// What an act that found nothing says: it is not there for this viewer.
    public static let missing = "That is not there any more. The list shows how it stands now."
    public static let failed = "That could not be saved. Quit hearth and open it again if it keeps happening."

    /// The screen's foot: when, which may give way first; what the usual month is, which may
    /// give way next; and what it leaves out, which never does.
    public static func footnote(
        _ categories: Categories, now: Date = .now, calendar: Calendar = .current, locale: Locale = .current
    ) -> [FootnoteSentence] {
        let months = categories.usual.months
        var said = [
            FootnoteSentence(
                FrameWords.asOf(categories.computedAt, now: now, calendar: calendar, locale: locale), .asOf,
                identifier: "categories.asOf"),
            FootnoteSentence(
                months >= 3
                    ? "Usual month: the average of \(months.formatted()) full months."
                    : "No usual month yet: it needs three full months.", .explains,
                identifier: "categories.footnote"),
        ]
        if categories.recomputing {
            said.insert(FootnoteSentence(recomputing, .caveat, identifier: "categories.recomputing"), at: 1)
        }
        if let without = SpendingWords.without(categories.scope, locale: locale) {
            said.append(FootnoteSentence(without, .caveat, identifier: "categories.footnote"))
        }
        if let unseen = categories.scope.leavesOut {
            said.append(FootnoteSentence("Without \(unseen).", .caveat, identifier: "categories.footnote"))
        }
        return said
    }
}
