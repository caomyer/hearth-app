import Foundation
import Testing

@testable import HearthKit

/// What the engine's `setup` screen says of a household founded a moment ago, by Avery, with
/// nothing connected yet; `keys` and `others` as given.
func setupAnswer(keys: Bool = false, others: [String] = []) -> String {
    let named = others.enumerated().map { #"{"name":"\#($1)","hue":\#($0 + 2)}"# }.joined(separator: ",")
    return #"""
        {"state":"ready","you":{"username":"avery","name":"Avery Quill","hue":1,"admin":true},
         "others":[\#(named)],"keys":\#(keys),"connections":0,"accounts":0,"confirmed":0,
         "ledger":{"imported":false,"inherited":false}}
        """#
}

/// The engine's `plaid` screen with no Plaid account yet, offering the stand-in's environment.
let noPlaid = #"""
    {"state":"ready","own":null,"household":null,"chose_household":false,"using":null,
     "may_set_household":true,"environments":["demo","production","sandbox"]}
    """#

/// An engine a household is founded through, for tests: what founding and each act on the
/// household say are scripted, `setup` and `plaid` answer what they are set to, and everything
/// it was told is noted, passwords and secrets included, so a test can see they went only here.
actor ScriptedFounding: Founding {
    private var founds: [Settled]
    private var keeps: [Settled]
    var setup: String
    var plaid: String
    private(set) var founded: [[String]] = []
    private(set) var kept: [(String, Given)] = []
    private(set) var signIns: [Credential] = []
    private(set) var stopped = false
    private var signInOutcomes: [SignInOutcome]

    init(
        founds: [Settled] = [Settled(outcome: .signedIn)], keeps: [Settled] = [],
        setup: String = setupAnswer(), plaid: String = noPlaid, signIns: [SignInOutcome] = []
    ) {
        self.founds = founds
        self.keeps = keeps
        self.setup = setup
        self.plaid = plaid
        self.signInOutcomes = signIns
    }

    func found(name: String, username: String, password: String) async throws -> Settled {
        guard !stopped else { throw Engine.Failure.stopped }
        founded.append([name, username, password])
        return founds.isEmpty ? Settled(outcome: .failed) : founds.removeFirst()
    }

    func keep(_ action: String, with given: Given) async throws -> Settled {
        guard !stopped else { throw Engine.Failure.stopped }
        kept.append((action, given))
        return keeps.isEmpty ? Settled(outcome: .failed) : keeps.removeFirst()
    }

    func ask<Content: Decodable & Sendable>(_ screen: String, with given: Given, as content: Content.Type) async throws -> Answer<Content> {
        guard !stopped else { throw Engine.Failure.stopped }
        switch screen {
        case "setup": return try decode(setup)
        case "plaid": return try decode(plaid)
        default: return .signedOut
        }
    }

    func act(_ action: String, with given: Given) async throws -> ActResult {
        ActResult(outcome: .missing)
    }

    func signIn(username: String, password: String) async throws -> SignInOutcome {
        guard !stopped else { throw Engine.Failure.stopped }
        signIns.append(Credential(username: username, password: password))
        return signInOutcomes.isEmpty ? .rejected : signInOutcomes.removeFirst()
    }

    func signOut() async throws {}
    func stop() async { stopped = true }

    func answerSetup(_ json: String) { setup = json }
    func answerPlaid(_ json: String) { plaid = json }
    func expect(keeps more: [Settled]) { keeps += more }
}

/// What the model told the session, in order.
@MainActor
private final class Told {
    var said: [String] = []
    var credentials: [Credential] = []

    var outcomes: FirstRun.Outcomes {
        FirstRun.Outcomes(
            founded: { self.said.append("founded"); self.credentials.append($0) },
            throttled: { self.said.append("throttled") },
            stopped: { self.said.append("stopped") },
            sample: { self.said.append("sample") },
            finished: { self.said.append("finished \($0.rawValue)") })
    }
}

private let passphrase = "an invented passphrase"
private let refusedPassword = Settled(
    outcome: .refused, refused: .init(why: "password", said: "Use at least 12 characters."))

@Suite("The first run's words from the engine")
struct FirstRunAnswerTests {
    @Test("every word --which says is read, and anything else is nothing it says")
    func which() throws {
        let example = try JSONSerialization.jsonObject(with: fixture("first_run")) as! [String: Any]
        let start = example["start"] as! [String: Any]
        let says = start["which_says"] as! [String]

        let read = says.compactMap(StartFor.init(line:))
        #expect(read.count == says.count)
        #expect(read.first == .found)
        #expect(read.dropFirst().first == .signIn)
        #expect(Set(read.dropFirst(2).map { "\($0)" }).count == StartFor.Refused.allCases.count)
        #expect(StartFor(line: "found\n") == .found)
        for nothing in ["", "founded", "refused", "refused gone", "sign-in now"] {
            #expect(StartFor(line: nothing) == nil)
        }
    }

    @Test("the engine is asked which start, and to found, exactly as first_run.json starts it")
    func commands() throws {
        let example = try JSONSerialization.jsonObject(with: fixture("first_run")) as! [String: Any]
        let start = example["start"] as! [String: [String]]
        let setup = Setup(dataDirectory: URL(fileURLWithPath: "/Users/someone/.local/share/hearth"))
        let resources = URL(fileURLWithPath: "/Applications/Hearth.app/Contents/Resources")

        let which = EngineCommand.which(setup: setup, in: resources, home: "/Users/someone", temporary: "/tmp/x")
        let founding = EngineCommand.founding(
            setup: setup, consent: Consent(transactions: true), in: resources, home: "/Users/someone", temporary: "/tmp/x")
        let sample = EngineCommand.founding(setup: setup, sample: true, in: resources, home: "/Users/someone", temporary: "/tmp/x")

        #expect(Array(which.arguments.suffix(2)) == start["which"])
        #expect(which.environment["HEARTH_DATA_DIR"] == "/Users/someone/.local/share/hearth")
        #expect(Array(founding.arguments.suffix(4)) == start["founding"]! + ["--approve-plaid", "read"])
        #expect(founding.environment["HEARTH_DATA_DIR"] == "/Users/someone/.local/share/hearth")
        #expect(Array(sample.arguments.suffix(3)) == start["sample_founding"])
        // The throwaway household is the engine's own: it is told no folder of this Mac's.
        #expect(sample.environment["HEARTH_DATA_DIR"] == nil)
        // Nothing typed is ever an argument or in the environment.
        for command in [which, founding, sample] {
            #expect(!command.arguments.contains { $0.contains("passphrase") })
        }
    }

    @Test("every reply and refusal of founding, adding a member and saving keys is read")
    func replies() throws {
        let example = try JSONSerialization.jsonObject(with: fixture("first_run")) as! [String: Any]
        for act in ["found", "add_member", "plaid_keys"] {
            let part = example[act] as! [String: Any]
            for outcome in part["outcomes"] as! [String] {
                #expect(KeptOutcome(rawValue: outcome) != nil, "\(act) may say \(outcome)")
            }
            for reply in part["replies"] as! [[String: Any]] {
                let data = try JSONSerialization.data(withJSONObject: reply)
                let settled = try replyDecoder().decode(Settled.self, from: data)
                #expect(settled.outcome != .unknown)
                if settled.outcome == .refused {
                    #expect(settled.refused?.said.isEmpty == false)
                }
            }
        }
        let unknown = try replyDecoder().decode(Settled.self, from: Data(#"{"outcome":"something_new"}"#.utf8))
        #expect(unknown.outcome == .unknown)
    }

    @Test("what the household holds, and its Plaid accounts, are read as the engine says them")
    func screens() throws {
        let setup = try replyDecoder().decode(Reply<HouseholdSetup>.self, from: fixture("setup")).answer
        guard case .ready(let household) = setup else {
            Issue.record("the setup screen is ready")
            return
        }
        #expect(household.you.name == "Avery Quill")
        #expect(household.you.admin)
        #expect(household.others.map(\.name) == ["Blake Fenn"])
        #expect(household.keys)
        #expect(FirstRunStep.resuming(from: household) == nil)

        let plaid = try replyDecoder().decode(Reply<PlaidAccounts>.self, from: fixture("plaid")).answer
        guard case .ready(let accounts) = plaid else {
            Issue.record("the plaid screen is ready")
            return
        }
        #expect(accounts.used?.environment == "production")
        #expect(accounts.used?.remaining == 10)
        #expect(accounts.household?.usedElsewhere == 3)
        #expect(accounts.maySetHousehold)
        #expect(accounts.environments == ["production", "sandbox"])
    }

    @Test("the environments offered are the engine's alone: a household's never the sample's invented banks")
    func environments() throws {
        // A household's bridge (`plaid.json`) offers Plaid's two; the app adds none.
        let plaid = try replyDecoder().decode(Reply<PlaidAccounts>.self, from: fixture("plaid")).answer
        guard case .ready(let household) = plaid else {
            Issue.record("the plaid screen is ready")
            return
        }
        let offered = FirstRunWords.environments(household)
        #expect(offered.map(\.value) == ["production", "sandbox"])
        #expect(offered.map(\.title) == ["Production", "Sandbox"])
        #expect(!offered.map(\.title).contains("Invented banks"))

        // Only an engine that offers the stand-in, the sample's, has its invented banks.
        let sample = try replyDecoder().decode(
            PlaidAccounts.self,
            from: Data(
                #"{"own": null, "household": null, "chose_household": false, "using": null, "may_set_household": true, "environments": ["demo", "production", "sandbox"]}"#
                    .utf8))
        #expect(FirstRunWords.environments(sample).map(\.title) == ["Invented banks", "Production", "Sandbox"])
    }

    @Test("adding a member says, in the engine's words, that nobody can sign in as them yet")
    func added() throws {
        let example = try JSONSerialization.jsonObject(with: fixture("first_run")) as! [String: Any]
        let replies = (example["add_member"] as! [String: Any])["replies"] as! [[String: Any]]
        let data = try JSONSerialization.data(withJSONObject: replies[0])
        let settled = try replyDecoder().decode(Settled.self, from: data)
        #expect(settled.outcome == .added)
        #expect(settled.said?.hasPrefix("Nobody can sign in as them yet.") == true)
    }

    @Test("a folder another user owns, or one holding hearth data but no household, says the engine's sentence")
    func folderWords() throws {
        let example = try JSONSerialization.jsonObject(with: fixture("first_run")) as! [String: Any]
        let replies = (example["found"] as! [String: Any])["replies"] as! [[String: Any]]
        let said = Dictionary(
            uniqueKeysWithValues: replies.compactMap { reply -> (String, String)? in
                guard let refused = reply["refused"] as? [String: String] else { return nil }
                return (refused["why"]!, refused["said"]!)
            })
        #expect(FirstRunWords.notOurs == said["not_ours"])
        #expect(FirstRunWords.notEmpty == said["not_empty"])
    }
}

@Suite("A household's first run")
@MainActor
struct FirstRunTests {
    @Test("the welcome leads to the household step, or opens the sample")
    func welcome() async {
        let told = Told()
        let run = FirstRun(engine: ScriptedFounding(), outcomes: told.outcomes)
        #expect(run.step == .welcome)
        #expect(!run.canGoBack)

        run.way = .sample
        await run.begin()
        #expect(told.said == ["sample"])
        #expect(run.step == .welcome)

        run.way = .ledger
        await run.begin()
        #expect(run.step == .household)
        #expect(run.canGoBack)
        run.back()
        #expect(run.step == .welcome)
    }

    @Test("founding hands the engine what was typed, signs the founder in, and goes on to the banks")
    func founds() async {
        let engine = ScriptedFounding()
        let told = Told()
        let run = FirstRun(engine: engine, outcomes: told.outcomes)
        await run.begin()

        await run.settleHousehold(name: "Avery Quill", username: " Avery ", password: passphrase, partner: nil)

        #expect(await engine.founded == [["Avery Quill", " Avery ", passphrase]])
        #expect(told.said == ["founded"])
        // Saved as the engine holds the username, not as it was typed.
        #expect(told.credentials == [Credential(username: "avery", password: passphrase)])
        #expect(run.isFounded)
        #expect(run.step == .banks)
        #expect(await engine.kept.isEmpty)
        // The founding cannot be taken back: Back from the banks goes to the household step,
        // and no further.
        run.back()
        #expect(run.step == .household)
        #expect(!run.canGoBack)
    }

    @Test("a founding refused stays on its step with the engine's sentence beside the field")
    func foundingRefused() async {
        let engine = ScriptedFounding(founds: [refusedPassword, Settled(outcome: .signedIn)])
        let told = Told()
        let run = FirstRun(engine: engine, outcomes: told.outcomes)
        await run.begin()

        await run.settleHousehold(name: "Avery Quill", username: "avery", password: "short", partner: nil)
        #expect(run.step == .household)
        #expect(run.refused(.password) == "Use at least 12 characters.")
        #expect(run.refused(.username) == nil)
        #expect(told.said.isEmpty)
        #expect(!run.isFounded)

        await run.settleHousehold(name: "Avery Quill", username: "avery", password: passphrase, partner: nil)
        #expect(run.refused(.password) == nil)
        #expect(run.step == .banks)
    }

    @Test("a partner is added after the founding, and a refusal of them is theirs alone")
    func partner() async {
        let taken = Settled(outcome: .refused, refused: .init(why: "taken", said: "That username is taken."))
        let said = "Nobody can sign in as them yet."
        let engine = ScriptedFounding(keeps: [taken, Settled(outcome: .added, said: said)])
        let told = Told()
        let run = FirstRun(engine: engine, outcomes: told.outcomes)
        await run.begin()

        await run.settleHousehold(
            name: "Avery Quill", username: "avery", password: passphrase, partner: ("Blake Fenn", "avery"))
        #expect(run.isFounded)
        #expect(run.step == .household)
        #expect(run.refused(.partnerUsername) == "That username is taken.")
        #expect(run.partnerSaid == nil)
        #expect(!run.canGoBack)

        // Founded once: asked again, only the partner is added.
        await engine.answerSetup(setupAnswer(others: ["Blake Fenn"]))
        await run.settleHousehold(
            name: "Avery Quill", username: "avery", password: "", partner: ("Blake Fenn", "blake"))
        #expect(await engine.founded.count == 1)
        let added = await engine.kept.map(\.0)
        #expect(added == ["add_member", "add_member"])
        #expect(await engine.kept.last?.1 == ["name": .text("Blake Fenn"), "username": .text("blake")])
        #expect(run.step == .banks)
        #expect(run.household?.others.map(\.name) == ["Blake Fenn"])
        // What the engine said of them is shown as it said it.
        #expect(run.partnerSaid == said)
    }

    @Test("keys are sealed through the engine, or refused with its sentence; skipping finishes")
    func keys() async {
        let malformed = Settled(
            outcome: .refused,
            refused: .init(why: "malformed", said: "That is not a Plaid client ID and secret."))
        let engine = ScriptedFounding(keeps: [malformed, Settled(outcome: .saved)])
        let told = Told()
        let run = FirstRun(engine: engine, way: .ledger, outcomes: told.outcomes)
        await run.begin()
        await run.settleHousehold(name: "Avery Quill", username: "avery", password: passphrase, partner: nil)
        #expect(run.plaid?.environments == ["demo", "production", "sandbox"])

        await run.saveKeys(clientID: "an id", secret: "a secret", environment: "demo", household: false)
        #expect(run.refused(.keys) == "That is not a Plaid client ID and secret.")
        #expect(run.step == .banks)

        await engine.answerSetup(setupAnswer(keys: true))
        await run.saveKeys(clientID: "an-id", secret: "a-secret", environment: "demo", household: true)
        #expect(run.refused(.keys) == nil)
        #expect(run.household?.keys == true)
        #expect(await engine.kept.last?.1 == [
            "client_id": .text("an-id"), "secret": .text("a-secret"), "environment": .text("demo"),
            "scope": .text("household"),
        ])

        // The last step this app has: nothing else is left, so the run is finished.
        await run.next()
        #expect(told.said == ["founded", "finished ledger"])
    }

    @Test("an engine that stops, or answers what nothing can act on, is said as stopped")
    func stops() async {
        let told = Told()
        let run = FirstRun(engine: ScriptedFounding(founds: [Settled(outcome: .failed)]), outcomes: told.outcomes)
        await run.begin()
        await run.settleHousehold(name: "Avery Quill", username: "avery", password: passphrase, partner: nil)
        #expect(told.said == ["stopped"])
        #expect(!run.isFounded)
    }

    @Test("a founding the throttle kept from signing in says so, and goes no further")
    func throttled() async {
        let told = Told()
        let run = FirstRun(engine: ScriptedFounding(founds: [Settled(outcome: .throttled)]), outcomes: told.outcomes)
        await run.begin()
        await run.settleHousehold(name: "Avery Quill", username: "avery", password: passphrase, partner: nil)
        #expect(told.said == ["throttled"])
        #expect(told.credentials.isEmpty)
    }

    @Test("a household founded already takes its first run up where it stands")
    func resuming() throws {
        let setup = { (keys: Bool) throws -> HouseholdSetup in
            guard case .ready(let household) = try decode(setupAnswer(keys: keys), as: HouseholdSetup.self) else {
                throw Engine.Failure.refused
            }
            return household
        }
        #expect(FirstRunStep.resuming(from: try setup(false)) == .banks)
        #expect(FirstRunStep.resuming(from: try setup(true)) == nil)
        #expect(FirstRun.after(.welcome) == .household)
        #expect(FirstRun.after(.banks) == nil)
    }

    @Test("what is kept of a first run is how it was begun and whether it was finished, per household")
    func record() {
        let defaults = UserDefaults(suiteName: "hearth-tests-\(UUID().uuidString)")!
        let here = FirstRunRecord(defaults: defaults, household: "/a")
        let there = FirstRunRecord(defaults: defaults, household: "/b")
        #expect(!here.isUnfinished)

        here.begin(.ledger)
        #expect(here.begun == .ledger)
        #expect(here.isUnfinished)
        #expect(there.begun == nil)

        here.finish()
        #expect(!here.isUnfinished)
        #expect(here.isFinished)
    }
}
