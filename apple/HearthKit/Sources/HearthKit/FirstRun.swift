import Foundation
import Observation

/// Which start a data directory needs, as `hearth bridge --which` says it on one line
/// (`hearth.datadir.start_for`): a founding bridge where no household is, a bridge to sign in
/// to where one is, or neither, and why. The app asks it before every start of a household's
/// engine and starts what it says, so its choice and the engine's never disagree.
public enum StartFor: Equatable, Sendable {
    case found
    case signIn
    case refused(Refused)

    /// Why neither start is made, in the engine's word.
    public enum Refused: String, Sendable, CaseIterable {
        /// Another user of the Mac owns the folder or a file in it.
        case notOurs = "not_ours"
        /// The folder holds hearth data, but no household.
        case notEmpty = "not_empty"
        case newer
        case notHousehold = "not_household"
        case noKey = "no_key"
    }

    /// The line `--which` printed, or nil for anything it never prints.
    public init?(line: String) {
        let words = line.trimmingCharacters(in: .whitespacesAndNewlines).split(separator: " ")
        switch (words.first, words.count) {
        case ("found", 1): self = .found
        case ("sign-in", 1): self = .signIn
        case ("refused", 2):
            guard let why = Refused(rawValue: String(words[1])) else { return nil }
            self = .refused(why)
        default: return nil
        }
    }
}

/// What the engine says of an act on the household itself: founding it, adding a member, and
/// saving a Plaid account's keys (`hearth.native.common.Kept`), kept apart from `ActOutcome`,
/// as the engine keeps it apart from what every other act says (`first_run.json`).
public enum KeptOutcome: String, Sendable, CaseIterable {
    /// The member is added; nobody can sign in as them yet.
    case added
    /// The keys are sealed; they are never told again.
    case saved
    /// The household is founded and its founder signed in.
    case signedIn = "signed_in"
    /// The household is founded, but the founder was kept from signing in: they sign in.
    case throttled
    /// Nothing was written, for the reason `refused` says.
    case refused
    /// Given something the act does not take, or asked by someone who may not.
    case missing
    case signedOut = "signed_out"
    /// It stopped on an error the engine did not expect, which it does not say.
    case failed
    /// An outcome this app does not know yet: nothing is assumed of it.
    case unknown
}

extension KeptOutcome: Decodable {
    public init(from decoder: any Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = Self(rawValue: raw).flatMap { $0 == .unknown ? nil : $0 } ?? .unknown
    }
}

/// An act on the household's outcome, why nothing was written when it was refused (the
/// engine's word and its sentence), and what the person must know of what was done, where the
/// engine has something to say: all shown as the engine says it.
public struct Settled: Decodable, Sendable, Equatable {
    public let outcome: KeptOutcome
    public let refused: ActResult.Refusal?
    public let said: String?

    public init(outcome: KeptOutcome, refused: ActResult.Refusal? = nil, said: String? = nil) {
        self.outcome = outcome
        self.refused = refused
        self.said = said
    }
}

/// An engine a household can be founded through: `hearth bridge --found`, or the sample's
/// throwaway one (`hearth demo --bridge --from-zero`), which go on as a household's bridge
/// once it is founded, and any bridge, which refuses to found where a household is.
public protocol Founding: Bridging {
    /// Founds the household with its first member, an admin with the password they chose,
    /// and signs them in. The password is written to the engine and kept by neither side.
    func found(name: String, username: String, password: String) async throws -> Settled
    /// Asks the engine to do `action` to the household itself: `add_member` or `plaid_keys`.
    func keep(_ action: String, with given: Given) async throws -> Settled
}

/// What a household holds that its first run goes by, for the member signed in alone (the
/// engine's `setup` screen): never a step, so the app works out which step to show from it.
public struct HouseholdSetup: Decodable, Sendable, Equatable {
    public struct You: Decodable, Sendable, Equatable {
        public let username: String
        public let name: String
        public let hue: Int
        public let admin: Bool
    }

    public struct Other: Decodable, Sendable, Equatable {
        public let name: String
        public let hue: Int
    }

    public struct Ledger: Decodable, Sendable, Equatable {
        public let imported: Bool
        public let inherited: Bool
    }

    public let you: You
    public let others: [Other]
    /// Whether the member's next connection has a Plaid account to go through.
    public let keys: Bool
    /// Working connections of the member's own.
    public let connections: Int
    /// Accounts those reach, and how many of them feed an account in the books.
    public let accounts: Int
    public let confirmed: Int
    public let ledger: Ledger
}

/// The Plaid accounts the member may connect through (the engine's `plaid` screen): their own,
/// the household's, which one their next connection uses, and the environments a Plaid account
/// may be in on this engine.
public struct PlaidAccounts: Decodable, Sendable, Equatable {
    public struct Account: Decodable, Sendable, Equatable {
        public let environment: String
        public let allowance: Int
        public let usedElsewhere: Int
        public let inHearth: Int
        public let remaining: Int
        public let registeredBy: String
        public let savedAt: Date
    }

    public let own: Account?
    public let household: Account?
    public let choseHousehold: Bool
    /// `own`, `household`, or nil when neither is there.
    public let using: String?
    public let maySetHousehold: Bool
    public let environments: [String]

    /// The account the member's next connection goes through, if any.
    public var used: Account? {
        switch using {
        case "own": own
        case "household": household
        default: nil
        }
    }
}

/// How a first run was begun, which is one of the two things the app keeps of it.
public enum FirstRunWay: String, Sendable, CaseIterable {
    case banks
    case ledger
    /// Looking around the sample first, which founds nothing.
    case sample
}

/// The steps of the first run this app has, in order. A step later than the last here (whose
/// each account is, the categories to start from, and what was sorted) is another change's to
/// add: `FirstRun.after` is where it goes.
public enum FirstRunStep: Int, Sendable, CaseIterable, Comparable {
    case welcome = 1
    case household
    case banks

    public var title: String {
        switch self {
        case .welcome: "Welcome"
        case .household: "Household"
        case .banks: "Banks"
        }
    }

    public static func < (lhs: FirstRunStep, rhs: FirstRunStep) -> Bool { lhs.rawValue < rhs.rawValue }

    /// Where a household founded already, and opened again, takes its first run up again:
    /// worked out from what it holds, never from a step remembered, so a step that failed, or
    /// one quit halfway, is shown again. Nil once nothing this app has is left to do.
    public static func resuming(from setup: HouseholdSetup) -> FirstRunStep? {
        // The keys step is shown while the member's next connection has no Plaid account.
        setup.keys ? nil : .banks
    }
}

/// The part of a form the engine's refusal is about, so its sentence is said beside it.
public enum FirstRunField: String, Sendable {
    case name, username, password
    case partnerName, partnerUsername
    case keys
    /// None field alone: the step as a whole.
    case step

    /// The field a founding's refusal is about (`first_run.json`, `found`).
    static func founding(_ why: String) -> FirstRunField {
        switch why {
        case "name": .name
        case "username": .username
        case "password": .password
        default: .step
        }
    }

    /// The field an added member's refusal is about (`first_run.json`, `add_member`).
    static func member(_ why: String) -> FirstRunField {
        switch why {
        case "name": .partnerName
        case "username", "taken": .partnerUsername
        default: .step
        }
    }
}

/// A household's first run: how it was begun, founding it with its first member, a partner
/// added or not, and the Plaid account its banks are connected through, entered or skipped.
///
/// It decides nothing and words nothing but labels: each act is the engine's, and each refusal
/// is the engine's own sentence, said beside the field it is about. What a person types is
/// handed to the engine and kept by neither: a password or a secret is never held here.
@MainActor
@Observable
public final class FirstRun {
    public private(set) var step: FirstRunStep
    public var way: FirstRunWay
    /// What the household holds, once it is founded.
    public private(set) var household: HouseholdSetup?
    /// The Plaid accounts the founder may connect through, once the household is founded.
    public private(set) var plaid: PlaidAccounts?
    /// The engine's sentence for the last thing refused, and the field it is about.
    public private(set) var refusal: (field: FirstRunField, said: String)?
    /// What the engine said of the partner just added: that nobody can sign in as them yet,
    /// and how a password reaches them. Told once, on adding, so a run taken up again has none.
    public private(set) var partnerSaid: String?
    /// True while an act is with the engine.
    public private(set) var isBusy = false

    /// What the session does once something here has happened.
    public struct Outcomes {
        /// The household is founded and the founder signed in, with what they typed to.
        public var founded: @MainActor (Credential) async -> Void
        /// Founded, but the founder was kept from signing in.
        public var throttled: @MainActor () async -> Void
        /// The engine answered something nobody could act on, or stopped.
        public var stopped: @MainActor () async -> Void
        /// The person chose to look at the sample.
        public var sample: @MainActor () async -> Void
        /// Nothing this app has is left to do.
        public var finished: @MainActor (FirstRunWay) async -> Void

        public init(
            founded: @escaping @MainActor (Credential) async -> Void,
            throttled: @escaping @MainActor () async -> Void,
            stopped: @escaping @MainActor () async -> Void,
            sample: @escaping @MainActor () async -> Void,
            finished: @escaping @MainActor (FirstRunWay) async -> Void
        ) {
            self.founded = founded
            self.throttled = throttled
            self.stopped = stopped
            self.sample = sample
            self.finished = finished
        }
    }

    private let engine: any Founding
    private let outcomes: Outcomes

    public init(
        engine: any Founding, step: FirstRunStep = .welcome, way: FirstRunWay = .banks,
        outcomes: Outcomes
    ) {
        self.engine = engine
        self.step = step
        self.way = way
        self.outcomes = outcomes
    }

    /// Whether the household is founded: from then on its founder is signed in.
    public var isFounded: Bool { household != nil }

    /// Whether Back leads anywhere: never past the founding, which cannot be taken back.
    public var canGoBack: Bool {
        switch step {
        case .welcome: false
        case .household: !isFounded
        case .banks: true
        }
    }

    /// The step after `step`, or nil once nothing this app has is left. Whose each account
    /// is, and the rest, go here.
    public static func after(_ step: FirstRunStep) -> FirstRunStep? {
        FirstRunStep(rawValue: step.rawValue + 1)
    }

    /// The refusal said beside `field`, if it is about it.
    public func refused(_ field: FirstRunField) -> String? {
        refusal?.field == field ? refusal?.said : nil
    }

    /// Takes a founded household's first run up at `step`, as `FirstRunStep.resuming` says.
    public func resume(at step: FirstRunStep) {
        guard isFounded else { return }
        refusal = nil
        self.step = step
    }

    /// Back one step, saying nothing of what was refused there.
    public func back() {
        guard canGoBack, let earlier = FirstRunStep(rawValue: step.rawValue - 1) else { return }
        refusal = nil
        step = earlier
    }

    /// On from the welcome: the sample opens, or the household step follows.
    public func begin() async {
        guard step == .welcome else { return }
        if way == .sample {
            await outcomes.sample()
            return
        }
        step = .household
    }

    /// On from the household step: founds the household, unless it is founded already, then
    /// adds the partner named, if any. Stays on the step, with the engine's sentence, at the
    /// first refusal.
    public func settleHousehold(
        name: String, username: String, password: String, partner: (name: String, username: String)?
    ) async {
        guard step == .household, !isBusy else { return }
        isBusy = true
        defer { isBusy = false }
        refusal = nil
        if !isFounded {
            guard await found(name: name, username: username, password: password) else { return }
        }
        if let partner, !hasPartner(named: partner.name) {
            guard await add(partner) else { return }
        }
        await readHousehold()
        step = .banks
    }

    /// Seals a Plaid account's keys, the founder's own or, with `household`, the household's.
    /// Stays on the step, with the engine's sentence, if they are refused.
    public func saveKeys(clientID: String, secret: String, environment: String, household: Bool) async {
        guard step == .banks, !isBusy else { return }
        isBusy = true
        defer { isBusy = false }
        refusal = nil
        var given: Given = [
            "client_id": .text(clientID), "secret": .text(secret), "environment": .text(environment),
        ]
        if household { given["scope"] = .text("household") }
        do {
            let settled = try await engine.keep("plaid_keys", with: given)
            switch settled.outcome {
            case .saved:
                await readHousehold()
            case .refused:
                refusal = (.keys, settled.refused?.said ?? "")
            default:
                await outcomes.stopped()
            }
        } catch {
            await outcomes.stopped()
        }
    }

    /// On from the last step this app has.
    public func next() async {
        guard !isBusy else { return }
        refusal = nil
        if let later = Self.after(step) {
            step = later
        } else {
            await outcomes.finished(way)
        }
    }

    /// Reads what the household holds and the Plaid accounts it may use, as the steps after
    /// the founding show them; called when a founded household's first run is taken up again.
    public func readHousehold() async {
        if case .ready(let setup)? = try? await engine.ask("setup", as: HouseholdSetup.self) {
            household = setup
        }
        if case .ready(let accounts)? = try? await engine.ask("plaid", as: PlaidAccounts.self) {
            plaid = accounts
        }
    }

    private func hasPartner(named name: String) -> Bool {
        household?.others.contains { $0.name == name } ?? false
    }

    /// Founds the household; true once its founder is signed in.
    private func found(name: String, username: String, password: String) async -> Bool {
        do {
            let settled = try await engine.found(name: name, username: username, password: password)
            switch settled.outcome {
            case .signedIn:
                await readHousehold()
                // The founder as they will sign in: their username as the engine holds it,
                // which is not always as it was typed.
                let held = household?.you.username ?? username
                await outcomes.founded(Credential(username: held, password: password))
                return true
            case .throttled:
                await outcomes.throttled()
            case .refused:
                let why = settled.refused?.why ?? ""
                refusal = (FirstRunField.founding(why), settled.refused?.said ?? "")
            default:
                await outcomes.stopped()
            }
        } catch {
            await outcomes.stopped()
        }
        return false
    }

    /// Adds the partner; true once they are a member.
    private func add(_ partner: (name: String, username: String)) async -> Bool {
        do {
            let settled = try await engine.keep(
                "add_member", with: ["name": .text(partner.name), "username": .text(partner.username)])
            switch settled.outcome {
            case .added:
                partnerSaid = settled.said
                return true
            case .refused:
                let why = settled.refused?.why ?? ""
                refusal = (FirstRunField.member(why), settled.refused?.said ?? "")
            default:
                await outcomes.stopped()
            }
        } catch {
            await outcomes.stopped()
        }
        return false
    }
}

/// What the app keeps of a household's first run on this Mac: how it was begun, and whether it
/// was finished. Nothing else: which step to show is worked out from the household itself.
public struct FirstRunRecord {
    private let defaults: UserDefaults
    private let household: String

    public init(defaults: UserDefaults, household: String) {
        self.defaults = defaults
        self.household = household
    }

    private var begunKey: String { "first run begun \(household)" }
    private var finishedKey: String { "first run finished \(household)" }

    /// How it was begun, once a household was founded on it.
    public var begun: FirstRunWay? {
        defaults.string(forKey: begunKey).flatMap(FirstRunWay.init(rawValue:))
    }

    public var isFinished: Bool { defaults.bool(forKey: finishedKey) }

    /// Whether a household founded here has a first run still to take up.
    public var isUnfinished: Bool { begun != nil && !isFinished }

    public func begin(_ way: FirstRunWay) {
        defaults.set(way.rawValue, forKey: begunKey)
    }

    public func finish() {
        defaults.set(true, forKey: finishedKey)
    }
}
