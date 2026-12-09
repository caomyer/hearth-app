import Foundation
import Observation

/// Entering a Plaid account's keys, or replacing them, after the first run, as its Banks step
/// enters them: through the very act it uses (`plaid_keys`), so the engine seals them in the
/// vault as `/connect/credentials` does (`docs/native.md`, "The household itself"), and with
/// what the engine's `plaid` screen says of each account: its environment, the connections it
/// has left and who entered it.
///
/// Keys are secrets: they are never held here, only handed to the engine as they are saved,
/// never logged, and the engine never tells them back. Whose account the keys are for, the
/// member's own or the household's, an admin's alone to enter, is the engine's to allow.
@MainActor
@Observable
public final class KeyEntry {
    /// The Plaid accounts the member may connect through, once the engine has said.
    public private(set) var plaid: PlaidAccounts?
    /// The engine's sentence for the last keys refused.
    public private(set) var refusal: String?
    /// True while keys are with the engine.
    public private(set) var isBusy = false

    private let engine: any Keeping
    @ObservationIgnored private var saved: @MainActor () async -> Void = {}

    public init(engine: any Keeping) {
        self.engine = engine
    }

    /// Done once keys are saved, as what connecting goes through then changes.
    public func whenSaved(_ done: @escaping @MainActor () async -> Void) {
        saved = done
    }

    /// The act's `Given`: the keys, the environment chosen and, for the household's account,
    /// its scope. The keys go into it and nowhere else.
    public static func given(clientID: String, secret: String, environment: String, household: Bool) -> Given {
        var given: Given = [
            "client_id": .text(clientID), "secret": .text(secret), "environment": .text(environment),
        ]
        if household { given["scope"] = .text("household") }
        return given
    }

    /// Asks the engine which Plaid accounts the member may connect through.
    public func refresh() async {
        if case .ready(let accounts)? = try? await engine.ask("plaid", as: PlaidAccounts.self) {
            plaid = accounts
        }
    }

    /// Says nothing more of the last refusal, as when the person puts the form away.
    public func forgetRefusal() {
        refusal = nil
    }

    /// Hands the keys to the engine to seal: the member's own account's, or with `household`
    /// the household's. True once saved; refused, the engine's sentence says why.
    @discardableResult
    public func save(clientID: String, secret: String, environment: String, household: Bool) async -> Bool {
        guard !isBusy else { return false }
        isBusy = true
        defer { isBusy = false }
        refusal = nil
        let given = Self.given(clientID: clientID, secret: secret, environment: environment, household: household)
        do {
            let settled = try await engine.keep("plaid_keys", with: given)
            switch settled.outcome {
            case .saved:
                await refresh()
                await saved()
                return true
            case .refused:
                refusal = settled.refused?.said ?? KeyWords.notSaved
            default:
                refusal = KeyWords.notSaved
            }
        } catch {
            refusal = KeyWords.notSaved
        }
        return false
    }
}

/// How Settings says what the engine told it of a Plaid account, around the engine's own
/// figures and words (`FirstRunWords` for the account itself).
public enum KeyWords {
    /// When the engine answered something nobody could act on, or stopped.
    public static let notSaved = "Hearth could not save the keys. Try again in a moment."

    /// What a Plaid account is to the person, by whose it is.
    public static func title(household: Bool) -> String {
        household ? "The household's Plaid account" : "Your Plaid account"
    }

    /// Of an account the person may connect through: what the engine says of it, and whether
    /// the next connection goes through it.
    public static func detail(_ account: PlaidAccounts.Account, using: Bool) -> String {
        FirstRunWords.plaid(account) + (using ? ". Your next connection goes through it." : ".")
    }

    /// With neither account entered.
    public static let none = "Each household brings its own Plaid account. Enter its keys, from Plaid's dashboard, to connect a bank."

    /// What the button that opens the form says.
    public static func enter(replacing: Bool) -> String {
        replacing ? "Replace Keys\u{2026}" : "Enter Keys\u{2026}"
    }
}
