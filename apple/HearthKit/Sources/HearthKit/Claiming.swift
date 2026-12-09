import Foundation
import Observation

/// An engine the household's own acts are asked of, beside the review decisions every engine
/// takes: saying whose each connected account is (`claim_accounts`), saving a Plaid account's
/// keys (`plaid_keys`) and adding a member (`add_member`), each told as the engine tells an act
/// on the household itself (`Settled`).
public protocol Keeping: Acting {
    /// Asks the engine to do `action` to the household itself. A secret given is written to the
    /// engine and kept by neither side.
    func keep(_ action: String, with given: Given) async throws -> Settled
}

/// Saying whose each of the member's own connected accounts not said yet is, what the household
/// calls it and where the books keep it, all at once or none (`claim_accounts`): on the first
/// run's Whose step, and after it, for a bank connected since (`docs/native.md`, "The household
/// itself").
///
/// The accounts, and the choices of owners each is offered, are the engine's `whose` screen,
/// which lists the member's own connections alone; any member may say whose their own are,
/// an admin or not, and nobody another member's. It decides nothing: each refusal is the
/// engine's own sentence, said beside the field it is about.
@MainActor
@Observable
public final class Claiming {
    /// How a claim went.
    public enum Claimed: Equatable, Sendable {
        /// Whose each account is was said; the books are worked out again behind the app.
        case claimed
        /// Nothing waited to be said.
        case nothing
        /// Nothing was written, for the reason the refusal beside its field says.
        case refused
        /// The engine answered something nobody could act on, or stopped.
        case stopped
    }

    /// The member's connected accounts, and whose each is.
    public let whose: ScreenModel<WhoseAccounts>

    /// Whose the person chose each account not said yet is, by its id: the key of one of the
    /// choices the engine offered it. Until chosen, the first it offers, the member alone.
    public var owners: [String: String] = [:]
    /// What the person typed for what the household calls each account, by its id. Until typed,
    /// the name the engine proposed.
    public var names: [String: String] = [:]
    /// What the person typed for where the books keep each account, by its id. Until typed, the
    /// ledger name the engine proposed.
    public var ledgers: [String: String] = [:]
    /// The engine's sentence for the last claim refused, and the fields it is about.
    public private(set) var refusal: (fields: Set<FirstRunField>, said: String)?
    /// True while a claim is with the engine.
    public private(set) var isBusy = false

    private let engine: any Keeping
    @ObservationIgnored private var claimed: @MainActor () async -> Void = {}

    public init(engine: any Keeping, whose: ScreenModel<WhoseAccounts>) {
        self.engine = engine
        self.whose = whose
    }

    /// Done once whose the accounts are is said, as the screens then ask again.
    public func whenClaimed(_ done: @escaping @MainActor () async -> Void) {
        claimed = done
    }

    /// The accounts not said yet, in the engine's order; none until `whose` has answered.
    public var unsaid: [WhoseAccounts.Account] { whose.content?.unsaid ?? [] }

    /// Whose `account` is chosen to be, by the key of one of its choices.
    public func owner(of account: WhoseAccounts.Account) -> String? {
        owners[account.id] ?? account.choices.first?.key
    }

    /// What the household is to call `account`, as typed or as proposed.
    public func called(_ account: WhoseAccounts.Account) -> String {
        names[account.id] ?? account.called ?? ""
    }

    /// Where the books are to keep `account`, as typed or as proposed.
    public func ledger(of account: WhoseAccounts.Account) -> String {
        ledgers[account.id] ?? account.ledger ?? ""
    }

    /// The refusal said beside `field`, if it is about it.
    public func refused(_ field: FirstRunField) -> String? {
        refusal?.fields.contains(field) == true ? refusal?.said : nil
    }

    /// Says nothing more of the last refusal, as when the person goes elsewhere.
    public func forgetRefusal() {
        refusal = nil
    }

    /// Lets go of everything typed and refused, as when the person leaves without saying.
    public func reset() {
        owners = [:]
        names = [:]
        ledgers = [:]
        refusal = nil
    }

    /// Says whose each account not said yet is, what the household calls it and where the books
    /// keep it, all at once: the engine claims all of them or none. A refusal about one account
    /// is said beside its field; any other, over the whole. What changed since it was shown is
    /// asked for again.
    public func claim() async -> Claimed {
        guard !isBusy else { return .refused }
        let unsaid = unsaid
        guard !unsaid.isEmpty else { return .nothing }
        isBusy = true
        defer { isBusy = false }
        refusal = nil
        var rows: [[String: Asked]] = []
        for account in unsaid {
            guard let owners = owner(of: account) else { continue }
            let name = called(account).trimmingCharacters(in: .whitespaces)
            // Empty is the name proposed, as the engine takes it.
            var row: [String: Asked] = [
                "id": .text(account.id), "owners": .text(owners),
                "name": .text(name == account.called ? "" : name),
            ]
            // Only a ledger name the person changed is given: else the one proposed stands.
            let ledger = ledger(of: account).trimmingCharacters(in: .whitespaces)
            if ledger != account.ledger { row["ledger"] = .text(ledger) }
            rows.append(row)
        }
        do {
            let settled = try await engine.keep("claim_accounts", with: ["accounts": .objects(rows)])
            switch settled.outcome {
            case .claimed:
                owners = [:]
                names = [:]
                ledgers = [:]
                await whose.refresh()
                // The screens ask again behind whatever is shown next, never holding it back.
                let claimed = claimed
                Task { await claimed() }
                return .claimed
            case .refused:
                guard let refused = settled.refused else { return .stopped }
                refusal = (FirstRunField.claim(refused), refused.said)
                // What changed since it was shown is shown again.
                if refused.why == "changed" || refused.why == "set" { await whose.refresh() }
                return .refused
            default:
                return .stopped
            }
        } catch {
            return .stopped
        }
    }
}
