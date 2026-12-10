import Foundation

/// What settling a whole group at once would do, decided before the sheet that shows its rows
/// opens: accept every row as the one category they all suggest, or, for a group "Where did it
/// go?" asks, the answer the person gave once. A group with neither has nothing to settle it
/// with, so no sheet opens for it and nothing is ever sent: never a confirm that does nothing.
public enum GroupAct: Sendable, Equatable {
    /// Every row as the group's one suggestion (`accept_group`).
    case accept(CategoryRef)
    /// Every row to where the person said its money went (`move_group`).
    case answer(Destination)

    /// What settling `group` would do: its one suggestion, when it is one decision; for a
    /// group "Where did it go?" asks, `answer`, the place the person chose for all of it. Nil
    /// when there is nothing to apply, so it is not offered.
    public static func of(_ group: ReviewGroup, answer: Destination?) -> GroupAct? {
        if group.where != nil { return answer.map(GroupAct.answer) }
        guard group.oneDecision, group.suggested.count == 1, let suggested = group.suggested.first else { return nil }
        return .accept(suggested)
    }
}

/// How the sheet over a group's rows says what its confirm will do, every word from what it
/// will actually apply: never "as suggested" of rows nothing suggests.
public enum GroupWords {
    /// The sheet's question: "Accept all 12 as Groceries?", "Move all 25 to Savings?",
    /// "Book all 25 as Wages?".
    public static func heading(_ act: GroupAct, count: Int) -> String {
        let all = "all \(count.formatted())"
        switch act {
        case .accept(let category): return "Accept \(all) as \(category.label)?"
        case .answer(.account(let account)): return "Move \(all) to \(account.name)?"
        case .answer(let place): return "Book \(all) as \(place.label)?"
        }
    }

    /// What happens to each row, then which rows: "Each becomes a transfer from Savings, ...".
    public static func explained(_ act: GroupAct, asks: WhereAsk?) -> String {
        let each: String
        switch act {
        case .accept(let category):
            each = "Each is suggested as \(category.label), and goes there."
        case .answer(.account(let account)):
            // Which way the money moved, as the rows' own sum says.
            let way = (asks?.total.amount ?? 0) > 0 ? "from" : "to"
            let kind = asks.map(ReviewWords.unseenAccount) ?? "an account of yours hearth does not see"
            each = "Each becomes a transfer \(way) \(account.name), \(kind), so none of it is spending or income."
        case .answer(let place):
            each = "Each goes to \(place.label)."
        }
        return "\(each) These are the ones waiting now; one that arrives later waits to be seen. One Undo takes all of them back."
    }

    /// The confirm's title: "Accept 12", "Move 25", "Book 25".
    public static func confirm(_ act: GroupAct, count: Int) -> String {
        let count = count.formatted()
        switch act {
        case .accept: return "Accept \(count)"
        case .answer(.account): return "Move \(count)"
        case .answer: return "Book \(count)"
        }
    }

    /// The question a group "Where did it go?" asks of all its rows at once, as the answer is
    /// chosen: "Where did all 25 come from?".
    public static func question(_ question: WhereGroup.Question, count: Int) -> String {
        let all = "all \(count.formatted())"
        switch question {
        case .paidFrom: return "What paid \(all)?"
        case .paidTo: return "Which card did \(all) pay?"
        case .loan: return "What are \(all) paying?"
        case .came: return "Where did \(all) come from?"
        case .went: return "Where did \(all) go?"
        }
    }

    /// What the card says of the rows waiting with the one in front, the group's name never
    /// bent into the sentence: "24 more like it wait." For a group of one suggestion, "24 more
    /// wait as Groceries."
    public static func more(_ group: ReviewGroup, count: Int) -> String {
        let more = (count - 1).formatted()
        if group.where != nil { return "\(more) more like it wait." }
        if let suggested = group.suggested.first, group.suggested.count == 1 {
            return "\(more) more wait as \(suggested.label)."
        }
        return "\(more) more wait."
    }
}
