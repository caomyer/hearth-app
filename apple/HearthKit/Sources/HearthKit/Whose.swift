import Foundation
import Observation

/// What an answer that takes `whose` says of it (`docs/native.md`, "Whose money"): the token it
/// was answered under, and every choice offered, in the engine's order, each in its own words.
/// The app sorts nothing and labels nothing: a menu drawn from it is the engine's.
public struct WhoseTold: Decodable, Sendable, Equatable {
    /// The token of the choice the answer was worked out under: everything's, when asked
    /// without one.
    public let chosen: String
    public let choices: [Choice]

    /// One choice of whose money to show, by a token of the viewer's own, which the app sends
    /// back as it was told and never reads.
    public struct Choice: Decodable, Sendable, Equatable, Hashable, Identifiable {
        public let key: String
        /// What the menu says: "Everything I can see", "Mine", "Joint", "Blake’s".
        public let label: String
        /// `all`, `yours`, `joint` or `member`.
        public let kind: String

        public var id: String { key }

        /// Whether it is everything the viewer may see, which narrows nothing.
        public var isEverything: Bool { kind == "all" }

        public init(key: String, label: String, kind: String) {
            self.key = key
            self.label = label
            self.kind = kind
        }
    }

    public init(chosen: String, choices: [Choice]) {
        self.chosen = chosen
        self.choices = choices
    }

    /// The choice the answer was worked out under, as it was offered.
    public var current: Choice? { choices.first { $0.key == chosen } }

    /// Whether `token` is among the choices offered now.
    public func offers(_ token: String) -> Bool { choices.contains { $0.key == token } }
}

/// A screen whose answer says whose money it shows, as every screen that takes `whose` does.
public protocol Narrowed {
    /// Nil from a screen asked of an engine that does not narrow.
    var whose: WhoseTold? { get }
}

/// Whose money the screens of the books show: one choice for the whole app, kept as the person
/// moves from screen to screen and back, as the scope bar's period is.
///
/// It computes nothing. What each choice is, its label and its order are the engine's, told
/// with every answer that takes `whose`; what is kept here is the token chosen, sent back with
/// every ask of such a screen, or none for everything. A token is the viewer's own and may go
/// stale, its sharing changed or its accounts closed: the engine then answers `missing`, and
/// the screen is asked once more without it; if that answer no longer offers the token, it is
/// forgotten, silently, and every screen goes back to everything.
@MainActor
@Observable
public final class Whose {
    /// What an ask names the choice by.
    public nonisolated static let key = "whose"

    /// The token chosen, or nil for everything, which is asked without one.
    public private(set) var chosen: String?
    /// The choices the engine last told, in its order.
    public private(set) var choices: [WhoseTold.Choice] = []

    /// What follows a change of choice: every screen that narrows, asked again.
    @ObservationIgnored private var followers: [@MainActor () async -> Void] = []

    public init() {}

    /// Whether a choice other than everything is chosen.
    public var narrows: Bool { chosen != nil }

    /// Everything the viewer may see, as the engine labels it, once it has said.
    public var everything: WhoseTold.Choice? { choices.first(where: \.isEverything) }

    /// The choice chosen, as the engine last told it.
    public var current: WhoseTold.Choice? {
        guard let chosen else { return everything }
        return choices.first { $0.key == chosen }
    }

    /// Chooses whose money every screen shows, as an answer offered it, and asks every screen
    /// that narrows again. Everything is chosen as no token at all, so every ask is as it was.
    public func choose(_ choice: WhoseTold.Choice) async {
        let token = choice.isEverything ? nil : choice.key
        guard token != chosen else { return }
        chosen = token
        KeyRecord.shared.note("whose: chose \(choice.kind)")
        await follow()
    }

    /// Chooses everything again.
    public func chooseEverything() async {
        guard chosen != nil else { return }
        chosen = nil
        await follow()
    }

    /// Does `follow` after every change of choice.
    public func whenChanged(_ follow: @escaping @MainActor () async -> Void) {
        followers.append(follow)
    }

    /// `given`, under `token`: with it as `whose`, or without any for everything.
    public nonisolated static func given(_ given: Given, under token: String?) -> Given {
        var given = given
        given[key] = token.map(Asked.text)
        return given
    }

    /// `given` under the choice now.
    public func given(_ given: Given) -> Given {
        Self.given(given, under: chosen)
    }

    /// What an answer said of the choices.
    func told(_ told: WhoseTold) {
        if told.choices != choices { choices = told.choices }
    }

    /// The choices an answer told, if it says whose money it shows.
    func told<Content>(by answer: Answer<Content>) -> WhoseTold? {
        guard case .ready(let content) = answer, let told = (content as? any Narrowed)?.whose else {
            return nil
        }
        self.told(told)
        return told
    }

    /// Asks `screen` under the choice, and says which token the answer is of (nil for
    /// everything). A token the engine answers `missing` under is asked once more without: if
    /// that answer no longer offers it, it is forgotten and that answer is the screen's; if it
    /// still does, the screen is missing under the choice for a reason of its own, such as a
    /// period before the part's books begin, and the choice stands.
    public func ask<Content: Decodable & Sendable>(
        _ engine: any Asking, _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> (answer: Answer<Content>, under: String?) {
        let token = chosen
        let answer = try await engine.ask(screen, with: Self.given(given, under: token), as: content)
        _ = told(by: answer)
        guard case .missing = answer, let token else { return (answer, token) }
        let again = try await engine.ask(screen, with: Self.given(given, under: nil), as: content)
        guard let offered = told(by: again) else {
            // Not an answer that says: missing whatever is chosen, or not worked out yet.
            if case .ready = again { return (.missing, token) }
            return (again, token)
        }
        if offered.offers(token) { return (.missing, token) }
        forget(token)
        return (again, nil)
    }

    /// A token the engine no longer offers: everything again, and every screen asked again,
    /// apart from the ask that found it out.
    func forget(_ token: String) {
        guard chosen == token else { return }
        KeyRecord.shared.note("whose: a choice no longer offered, everything again")
        chosen = nil
        Task { await follow() }
    }

    private func follow() async {
        for follow in followers {
            await follow()
        }
    }
}

// Every screen that takes `whose` (`hearth.native.doorway.SCREENS`, `narrows`).
extension Overview: Narrowed {}
extension Accounts: Narrowed {}
extension Journal: Narrowed {}
extension ReviewQueue: Narrowed {}
extension StatementSummary: Narrowed {}
extension IncomeStatement: Narrowed {}
extension BalanceSheet: Narrowed {}
extension YearByYear: Narrowed {}
extension Spending: Narrowed {}
extension Categories: Narrowed {}
extension Holdings: Narrowed {}
