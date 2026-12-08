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

/// What the engine says of an act on the household itself: founding it, adding a member,
/// saving a Plaid account's keys and saying whose each account is (`hearth.native.common.Kept`),
/// kept apart from `ActOutcome`, as the engine keeps it apart from what every other act says
/// (`first_run.json`).
public enum KeptOutcome: String, Sendable, CaseIterable {
    /// The member is added; nobody can sign in as them yet.
    case added
    /// The keys are sealed; they are never told again.
    case saved
    /// Whose each account named is, and what it is called, is said; the books are worked out
    /// again behind the app.
    case claimed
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
    /// Asks the engine to do `action` to the household itself: `add_member`, `plaid_keys` or
    /// `claim_accounts`.
    func keep(_ action: String, with given: Given) async throws -> Settled
}

/// What a household holds that its first run goes by, for the member signed in alone (the
/// engine's `setup` screen), and which of the first run's steps that makes done and what is
/// next, as the engine says it: so a run taken up again resumes where the engine says.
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
    /// Whether a connection the member began in their browser waits to be finished, because
    /// the `hearth link` that began it ended before hearing how it ended: "Connect a bank" then
    /// finishes it rather than begins another, so no connection is spent twice. Nil from an
    /// engine that does not say.
    public let linkWaiting: Bool?
    /// Accounts those reach, and how many of them feed an account in the books.
    public let accounts: Int
    public let confirmed: Int
    public let ledger: Ledger
    /// The engine's steps, `household`, `banks` and `whose`, in order, and whether each is done
    /// by what the household holds.
    public let steps: [Step]
    /// The first step not done, or `ready`, and what it is in the engine's words.
    public let next: Next

    public struct Step: Decodable, Sendable, Equatable {
        public let step: String
        public let done: Bool
    }

    public struct Next: Decodable, Sendable, Equatable {
        public let step: String
        public let said: String
    }

    /// Whether every step the engine has is done.
    public var isReady: Bool { next.step == "ready" }
}

/// Each of the member's own connected accounts, and whose it is (the engine's `whose`
/// screen): said already, with what the household calls it and its owners in words; or not
/// yet, with the name and the ledger name proposed for it and whom it may be, each choice a
/// token of the member's own. Nothing of another member's connections.
public struct WhoseAccounts: Screen {
    public let recomputing: Bool
    public let accounts: [Account]
    /// How many are not said yet.
    public let waiting: Int

    public struct Account: Decodable, Sendable, Equatable, Identifiable {
        public let id: String
        public let institution: String
        /// The bank's own name for it.
        public let name: String
        public let mask: String?
        public let kind: String
        /// Whether whose it is was said.
        public let isSet: Bool
        /// What the household calls it, or, until said, the name proposed.
        public let called: String?
        /// Once said, whose it is in words ("Joint with Blake").
        public let owners: String?
        /// Until said, where the books would keep it.
        public let ledger: String?
        /// Until said, whom it may be: the member alone, or joint with others.
        public let choices: [Choice]

        public struct Choice: Decodable, Sendable, Equatable, Identifiable {
            /// A token of the member's own, which `claim_accounts` takes back.
            public let key: String
            public let label: String

            public var id: String { key }
        }

        private enum CodingKeys: String, CodingKey {
            case id, institution, name, mask, kind, called, owners, ledger, choices
            case isSet = "set"
        }

        public init(from decoder: any Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            institution = try c.decode(String.self, forKey: .institution)
            name = try c.decode(String.self, forKey: .name)
            mask = try c.decodeIfPresent(String.self, forKey: .mask)
            kind = try c.decode(String.self, forKey: .kind)
            isSet = try c.decode(Bool.self, forKey: .isSet)
            called = try c.decodeIfPresent(String.self, forKey: .called)
            owners = try c.decodeIfPresent(String.self, forKey: .owners)
            ledger = try c.decodeIfPresent(String.self, forKey: .ledger)
            choices = try c.decodeIfPresent([Choice].self, forKey: .choices) ?? []
        }
    }

    /// The accounts not said yet, in the engine's order.
    public var unsaid: [Account] { accounts.filter { !$0.isSet } }

    /// The member's banks, each with its accounts, in the order the engine lists them.
    public var banks: [(institution: String, accounts: [Account])] {
        var order: [String] = []
        var found: [String: [Account]] = [:]
        for account in accounts {
            if found[account.institution] == nil { order.append(account.institution) }
            found[account.institution, default: []].append(account)
        }
        return order.map { ($0, found[$0] ?? []) }
    }
}

/// What the books hold for the member once set up (the engine's `ready` screen): of the rows on
/// their own desk, how many have a suggestion, how many none and how many wait to be told
/// where the money went, all waiting for them; how many are reviewed, and all of them; and
/// whether their banks' history is still arriving; then all of it in the engine's words.
public struct ReadyBooks: Screen {
    public let recomputing: Bool
    public let rows: Rows
    public let connections: Int
    public let arriving: Bool
    public let said: String

    public struct Rows: Decodable, Sendable, Equatable {
        public let suggested: Int
        public let unsuggested: Int
        public let whereTo: Int
        public let reviewed: Int
        public let total: Int

        private enum CodingKeys: String, CodingKey {
            case suggested, unsuggested, reviewed, total
            case whereTo = "where"
        }
    }

    /// Whether any row waits for the member: one of the engine's three counts is not none.
    public var waits: Bool { rows.suggested > 0 || rows.unsuggested > 0 || rows.whereTo > 0 }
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

/// The steps of the first run, in order, as the mock draws them (`#start/1..6`).
public enum FirstRunStep: Int, Sendable, CaseIterable, Comparable {
    case welcome = 1
    case household
    /// The Plaid account the banks are connected through.
    case banks
    /// Whose each connected account is, what the household calls it and where the books keep it.
    case whose
    /// The categories to start from.
    case categories
    /// What the books hold now, and the way into them.
    case ready

    public var title: String {
        switch self {
        case .welcome: "Welcome"
        case .household: "Household"
        case .banks: "Banks"
        case .whose: "Whose"
        case .categories: "Categories"
        case .ready: "Ready"
        }
    }

    public static func < (lhs: FirstRunStep, rhs: FirstRunStep) -> Bool { lhs.rawValue < rhs.rawValue }

    /// Where a household founded already, and opened again, takes its first run up again: the
    /// step the engine's `setup` names as next, never a step remembered, so a step that failed,
    /// or one quit halfway, is shown again. Once every step the engine has is done, the
    /// categories, which no step of the engine's says, and then the closing step. Nil for a step
    /// this app does not know.
    public static func resuming(from setup: HouseholdSetup) -> FirstRunStep? {
        switch setup.next.step {
        case "household": .household
        case "banks": .banks
        case "whose": .whose
        case "ready": .categories
        default: nil
        }
    }
}

/// Where the books open once the first run is finished.
public enum FirstRunLanding: Sendable, Equatable {
    case home
    case review
}

/// The part of a form the engine's refusal is about, so its sentence is said beside it.
public enum FirstRunField: Hashable, Sendable {
    case name, username, password
    case partnerName, partnerUsername
    case keys
    /// The name the household calls a connected account, by its id.
    case called(String)
    /// Where the books keep a connected account, by its id.
    case ledger(String)
    /// None field alone: the step as a whole.
    case step

    /// The fields a claim's refusal is about (`first_run.json`, `claim_accounts`): the name or
    /// the ledger name of every account it names, so two given one ledger name both say so,
    /// or the step as a whole where no account is named.
    static func claim(_ refused: ActResult.Refusal) -> Set<FirstRunField> {
        guard !refused.accounts.isEmpty else { return [.step] }
        return Set(refused.accounts.map { refused.why == "name" ? .called($0) : .ledger($0) })
    }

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
/// added or not, the Plaid account its banks are connected through, entered or skipped, whose
/// each connected account is, the categories it starts from, and what the books hold then.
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
    /// The member's own connections, once founded, so a bank whose accounts have not arrived yet
    /// is listed too (the engine's `banks`).
    public private(set) var banks: Banks?
    /// The engine's sentence for the last thing refused, and the fields it is about.
    public private(set) var refusal: (fields: Set<FirstRunField>, said: String)?
    /// What the engine said of the partner just added: that nobody can sign in as them yet,
    /// and how a password reaches them. Told once, on adding, so a run taken up again has none.
    public private(set) var partnerSaid: String?
    /// True while an act is with the engine.
    public private(set) var isBusy = false

    /// The member's connected accounts, and whose each is: the banks step lists them, and the
    /// whose step says whose the ones not said yet are.
    public let whose: ScreenModel<WhoseAccounts>
    /// The ways to start the household's categories.
    public let starters: ScreenModel<Starters>
    /// What the books hold once set up.
    public let ready: ScreenModel<ReadyBooks>

    /// Whose the person chose each account not said yet is, by its id: the key of one of the
    /// choices the engine offered it. Until chosen, the first it offers, the member alone.
    public var owners: [String: String] = [:]
    /// What the person typed for what the household calls each account, by its id. Until typed,
    /// the name the engine proposed.
    public var names: [String: String] = [:]
    /// What the person typed for where the books keep each account, by its id. Until typed, the
    /// ledger name the engine proposed.
    public var ledgers: [String: String] = [:]
    /// The way to start the categories the person picked, by its key.
    public var starter: String?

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
        /// The first run is finished: the books open where the person asked.
        public var finished: @MainActor (FirstRunWay, FirstRunLanding) async -> Void

        public init(
            founded: @escaping @MainActor (Credential) async -> Void,
            throttled: @escaping @MainActor () async -> Void,
            stopped: @escaping @MainActor () async -> Void,
            sample: @escaping @MainActor () async -> Void,
            finished: @escaping @MainActor (FirstRunWay, FirstRunLanding) async -> Void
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
    private let pause: @Sendable (Duration) async throws -> Void

    public init(
        engine: any Founding, step: FirstRunStep = .welcome, way: FirstRunWay = .banks,
        pause: @escaping @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) },
        outcomes: Outcomes
    ) {
        self.engine = engine
        self.step = step
        self.way = way
        self.outcomes = outcomes
        self.pause = pause
        whose = ScreenModel(engine: engine, screen: "whose", pause: pause)
        starters = ScreenModel(engine: engine, screen: "starters", pause: pause)
        ready = ScreenModel(engine: engine, screen: "ready", pause: pause)
    }

    /// Whether the household is founded: from then on its founder is signed in.
    public var isFounded: Bool { household != nil }

    /// Whether Back leads anywhere: never past the founding, which cannot be taken back.
    public var canGoBack: Bool {
        switch step {
        case .welcome: false
        case .household: !isFounded
        case .banks, .whose, .categories, .ready: true
        }
    }

    /// Whether the step's one thing to do may be done: never while what it acts on has not
    /// been heard from the engine yet.
    public var canGoOn: Bool {
        switch step {
        case .welcome, .household, .banks, .ready: !isBusy
        case .whose: !isBusy && whose.content != nil
        case .categories: !isBusy && starters.content != nil
        }
    }

    /// The step after `step`, or nil after the last.
    public static func after(_ step: FirstRunStep) -> FirstRunStep? {
        FirstRunStep(rawValue: step.rawValue + 1)
    }

    /// The refusal said beside `field`, if it is about it.
    public func refused(_ field: FirstRunField) -> String? {
        refusal?.fields.contains(field) == true ? refusal?.said : nil
    }

    /// Takes a founded household's first run up at `step`, as `FirstRunStep.resuming` says.
    public func resume(at step: FirstRunStep) async {
        guard isFounded else { return }
        await go(to: step)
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
        await go(to: .banks)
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
                refusal = ([.keys], settled.refused?.said ?? "")
            default:
                await outcomes.stopped()
            }
        } catch {
            await outcomes.stopped()
        }
    }

    /// The step's one thing to do, past the household and the keys, which take what was typed:
    /// on from the banks; whose each account is, said; the categories, started from the way
    /// picked; and from the closing step, the books, on Home.
    public func next() async {
        guard !isBusy else { return }
        switch step {
        case .welcome: await begin()
        case .household: return
        case .banks: await go(to: .whose)
        case .whose: await claim()
        case .categories: await startCategories()
        case .ready: await finish(.home)
        }
    }

    /// The first run is finished: the books open on `landing`.
    public func finish(_ landing: FirstRunLanding) async {
        guard step == .ready, !isBusy else { return }
        await outcomes.finished(way, landing)
    }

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

    /// The way to start the categories picked: the person's, else the one a chooser starts on.
    public var starterPicked: String? {
        starter ?? starters.content?.firstChoice
    }

    /// Says whose each account not said yet is, what the household calls it and where the books
    /// keep it, all at once: the engine claims all of them or none. A refusal about one account
    /// is said beside its field; any other, over the step. Nothing waiting, it goes on.
    private func claim() async {
        guard let found = whose.content else { return }
        let unsaid = found.unsaid
        guard !unsaid.isEmpty else {
            await go(to: .categories)
            return
        }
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
                await readHousehold()
                await go(to: .categories)
            case .refused:
                guard let refused = settled.refused else {
                    await outcomes.stopped()
                    return
                }
                refusal = (FirstRunField.claim(refused), refused.said)
                // What changed since it was shown is shown again.
                if refused.why == "changed" || refused.why == "set" { await whose.refresh() }
            default:
                await outcomes.stopped()
            }
        } catch {
            await outcomes.stopped()
        }
    }

    /// Starts the household's categories from the way picked, where nobody has chosen and it
    /// is offered; otherwise there is nothing to start, and it goes on.
    private func startCategories() async {
        guard let found = starters.content else { return }
        guard found.offersAStart, let pick = starterPicked, found.way(pick)?.offered == true else {
            await go(to: .ready)
            return
        }
        isBusy = true
        defer { isBusy = false }
        refusal = nil
        do {
            let acted = try await engine.act("start_categories", with: ["start": .text(pick)])
            switch acted.outcome {
            case .amended:
                await starters.refresh()
                await go(to: .ready)
            case .refused:
                refusal = ([.step], acted.refused?.said ?? "")
                await starters.refresh()
            default:
                await outcomes.stopped()
            }
        } catch {
            await outcomes.stopped()
        }
    }

    /// Shows `step`, with what it reads asked once, so it is there to act on.
    private func go(to step: FirstRunStep) async {
        refusal = nil
        self.step = step
        switch step {
        case .welcome, .household: break
        case .banks:
            await readHousehold()
            await whose.refresh()
        case .whose: await whose.refresh()
        case .categories: await starters.refresh()
        case .ready:
            await readHousehold()
            await ready.refresh()
        }
    }

    /// A bank was just connected from the Banks step: what the household holds is read again,
    /// and its accounts asked for every second until the bridge has brought them in, for a minute
    /// at most, as it does once it may ask the banks; until then the step says so.
    public func newBank() async {
        await readHousehold()
        let before = whose.content?.accounts.count ?? 0
        for _ in 0..<60 {
            await whose.refresh()
            if (whose.content?.accounts.count ?? 0) > before { return }
            do {
                try await pause(.seconds(1))
            } catch {
                return
            }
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
        if case .ready(let connected)? = try? await engine.ask("banks", as: Banks.self) {
            banks = connected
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
                refusal = ([FirstRunField.founding(why)], settled.refused?.said ?? "")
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
                refusal = ([FirstRunField.member(why)], settled.refused?.said ?? "")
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
