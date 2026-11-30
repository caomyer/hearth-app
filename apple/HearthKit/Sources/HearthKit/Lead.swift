import Foundation

/// What a figure is made of, as the engine writes it beside the figure under its object's
/// `leads` (`hearth.native.leads`, `docs/native.md`, "What each figure leads to"). The app
/// opens what it says and adds nothing up itself.
public enum Lead: Decodable, Sendable, Equatable {
    /// The journal rows that make it up: the answer's `asks` entry `ask`, over `days`.
    case rows(ask: Int, days: Days, negated: Bool)
    /// A balance: what each of `accounts` held at the end of `on`, and, for one account,
    /// what changing other money for its own moved it by, which no row holds (`exchanged`).
    case parts(accounts: [String], on: Day, exchanged: Money?)
    /// A net worth: the balance sheet asked with `given`, at its `start`, `end` or `change`.
    case sheet(given: [String: String], at: String)
    /// The figures of the same answer, by JSON pointer, it is made of.
    case of(pointers: [String], by: String)
    /// None of these, and why: `prices`, `ratio`, `shared_total`, `not_known`, `opening`.
    case why(String)

    /// Which days a `rows` lead's ask is over.
    public enum Days: Sendable, Equatable {
        /// The answer's period.
        case period
        /// The same days a year before.
        case against
        /// The days of the column the figure is in.
        case column
        case own(from: Day, to: Day)
    }

    private enum Keys: String, CodingKey {
        case rows, days, negated, parts, sheet, at, of, by, why
    }

    private struct Parts: Decodable {
        let accounts: [String]
        let on: Day
        let exchanged: Money?
    }

    private struct Span: Decodable {
        let from: Day
        let to: Day
    }

    public init(from decoder: Decoder) throws {
        let found = try decoder.container(keyedBy: Keys.self)
        if let ask = try found.decodeIfPresent(Int.self, forKey: .rows) {
            let days: Days
            if let named = try? found.decode(String.self, forKey: .days) {
                switch named {
                case "against": days = .against
                case "column": days = .column
                default: days = .period
                }
            } else if let span = try found.decodeIfPresent(Span.self, forKey: .days) {
                days = .own(from: span.from, to: span.to)
            } else {
                days = .period
            }
            self = .rows(ask: ask, days: days, negated: try found.decodeIfPresent(Bool.self, forKey: .negated) ?? false)
        } else if let parts = try found.decodeIfPresent(Parts.self, forKey: .parts) {
            self = .parts(accounts: parts.accounts, on: parts.on, exchanged: parts.exchanged)
        } else if let given = try found.decodeIfPresent([String: String].self, forKey: .sheet) {
            self = .sheet(given: given, at: try found.decode(String.self, forKey: .at))
        } else if let pointers = try found.decodeIfPresent([String].self, forKey: .of) {
            self = .of(pointers: pointers, by: try found.decodeIfPresent(String.self, forKey: .by) ?? "sum")
        } else {
            self = .why(try found.decode(String.self, forKey: .why))
        }
    }

    /// The journal ask a `rows` lead names, sent as the engine wrote it with its days added:
    /// the app builds none of it. Nil for any other lead, or for an ask the answer lacks.
    public func journal(
        asks: [Given], period: StatementPeriod, against: StatementPeriod? = nil,
        column: (from: Day, to: Day)? = nil
    ) -> Given? {
        guard case .rows(let ask, let days, _) = self, asks.indices.contains(ask) else { return nil }
        let span: (from: Day, to: Day)?
        switch days {
        case .period: span = (period.from, period.to)
        case .against: span = against.map { ($0.from, $0.to) }
        case .column: span = column
        case .own(let from, let to): span = (from, to)
        }
        guard let span else { return nil }
        var given = asks[ask]
        given["from"] = .text(span.from.iso)
        given["to"] = .text(span.to.iso)
        return given
    }
}

extension Asked: Decodable {
    /// An entry of an answer's `asks` reads back as the ask it is: text, a whole number, or a
    /// list of names.
    public init(from decoder: Decoder) throws {
        let found = try decoder.singleValueContainer()
        if let text = try? found.decode(String.self) {
            self = .text(text)
        } else if let number = try? found.decode(Int.self) {
            self = .number(number)
        } else {
            self = .list(try found.decode([String].self))
        }
    }
}
