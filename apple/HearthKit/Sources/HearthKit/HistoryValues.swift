import Foundation

/// One field a change set, as it was just before it and as it is just after, as far as the
/// viewer may be told (`hearth.review.history.Value`).
public struct HistoryValue: Decodable, Sendable, Equatable {
    /// "category", "payee", "description", "note", "date", "account", "amount", "excluded" or
    /// "balance".
    public let field: String
    public let was: Said?
    public let now: Said?

    public init(field: String, was: Said?, now: Said?) {
        self.field = field
        self.was = was
        self.now = now
    }

    /// What a field held: text, a day or an amount as the engine writes it, whether the entry is
    /// left out, where it is booked, or a split of where and how much.
    public enum Said: Decodable, Sendable, Equatable {
        case text(String)
        case flag(Bool)
        case place(Place)
        case parts([Part])

        public init(from decoder: any Decoder) throws {
            let single = try decoder.singleValueContainer()
            if let flag = try? single.decode(Bool.self) {
                self = .flag(flag)
            } else if let text = try? single.decode(String.self) {
                self = .text(text)
            } else if let split = try? single.decode(Split.self) {
                self = .parts(split.parts)
            } else {
                self = .place(try single.decode(Place.self))
            }
        }

        private struct Split: Decodable {
            let parts: [Part]
        }
    }

    /// Where a value puts a row or a part of it: a category, one of the viewer's own accounts,
    /// or "another account", which is never named, whoever's it is.
    public enum Place: Decodable, Sendable, Equatable {
        case category(CategoryRef)
        case account(OwnedAccount)
        case elsewhere

        private enum CodingKeys: String, CodingKey {
            case category, account, elsewhere
        }

        public init(from decoder: any Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            if let category = try container.decodeIfPresent(CategoryRef.self, forKey: .category) {
                self = .category(category)
            } else if let account = try container.decodeIfPresent(OwnedAccount.self, forKey: .account) {
                self = .account(account)
            } else {
                self = .elsewhere
            }
        }
    }

    /// One part of a split: where it goes and its amount, as the engine writes it.
    public struct Part: Decodable, Sendable, Equatable {
        public let place: Place
        public let amount: String

        public init(place: Place, amount: String) {
            self.place = place
            self.amount = amount
        }

        private enum CodingKeys: String, CodingKey {
            case amount
        }

        public init(from decoder: any Decoder) throws {
            place = try Place(from: decoder)
            amount = try decoder.container(keyedBy: CodingKeys.self).decode(String.self, forKey: .amount)
        }
    }
}

/// What a change set, in a line for each field, in the voice of `EntryWords`: "Category:
/// Snacks → Coffee", "Note: “Zq ours”", "Split: Snacks 4.00, Coffee 2.50".
public enum HistoryWords {
    /// Each field the change set, a line for each.
    public static func lines(_ change: EditableEntry.Change) -> [String] {
        if change.set == ["added"] {
            return added(change.values).map { [$0] } ?? []
        }
        return change.values.compactMap(line)
    }

    /// A leave, in the voice of Review: "Left for Blake: “Zq yours?”".
    public static func leave(_ change: EditableEntry.Change) -> String? {
        guard change.set == ["left"], let said = change.said else { return nil }
        return "\u{201C}\(said)\u{201D}"
    }

    /// What an entry made by hand was made as, in one line: "Snacks · Zq Corner Cart · −6.50".
    static func added(_ values: [HistoryValue]) -> String? {
        let order = ["date", "account", "payee", "category", "amount"]
        let pieces = order.compactMap { field in
            values.first { $0.field == field }?.now.flatMap { said(field, $0) }
        }
        return pieces.isEmpty ? nil : pieces.joined(separator: " · ")
    }

    static func line(_ value: HistoryValue) -> String? {
        if value.field == "excluded" {
            return value.now == .flag(true) ? "Left out of the books" : "Back in the books"
        }
        let name = names[value.field] ?? value.field.capitalized
        let was = value.was.flatMap { said(value.field, $0) }
        let now = value.now.flatMap { said(value.field, $0) }
        switch (was, now) {
        case let (was?, now?): return "\(name): \(was) \u{2192} \(now)"
        case let (nil, now?): return "\(name): \(now)"
        case let (was?, nil): return "\(name): \(was) removed"
        case (nil, nil): return nil
        }
    }

    private static let names = [
        "category": "Category", "payee": "Payee", "description": "Description", "note": "Note",
        "date": "Date", "account": "Account", "amount": "Amount", "balance": "Counted",
    ]

    /// One value, as a person reads it.
    static func said(_ field: String, _ said: HistoryValue.Said) -> String? {
        switch said {
        case .flag:
            return nil
        case .place(let place):
            return name(place)
        case .parts(let parts):
            return parts.map { "\(name($0.place)) \(amount($0.amount))" }.joined(separator: ", ")
        case .text(let text):
            switch field {
            case "amount", "balance": return amount(text)
            case "date": return Day(text).map { Figures.date($0) } ?? text
            case "payee", "description", "note": return "\u{201C}\(text)\u{201D}"
            default: return text
            }
        }
    }

    /// A place, by name: "another account" for one the viewer may not be told.
    public static func name(_ place: HistoryValue.Place) -> String {
        switch place {
        case .category(let category): category.label
        case .account(let account): account.name
        case .elsewhere: "another account"
        }
    }

    /// An amount as the engine writes it, exact, as the app writes amounts: "−1,200.10".
    static func amount(_ written: String) -> String {
        guard let number = Decimal(string: written, locale: Locale(identifier: "en_US_POSIX")) else { return written }
        let places = written.firstIndex(of: ".").map { written.distance(from: written.index(after: $0), to: written.endIndex) } ?? 0
        return EntryDraft.shown(number, places: places)
    }
}
