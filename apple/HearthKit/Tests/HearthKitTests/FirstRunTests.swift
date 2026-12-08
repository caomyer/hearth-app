import Foundation
import Testing

@testable import HearthKit

/// What the engine's `setup` screen says of a household founded a moment ago, by Avery: `keys`
/// and `others` as given, and `next` the step the engine names next, with its sentence.
func setupAnswer(keys: Bool = false, others: [String] = [], next: String = "banks") -> String {
    let named = others.enumerated().map { #"{"name":"\#($1)","hue":\#($0 + 2)}"# }.joined(separator: ",")
    let order = ["household", "banks", "whose"]
    let done = order.map { #"{"step":"\#($0)","done":\#(order.firstIndex(of: $0)! < (order.firstIndex(of: next) ?? 3))}"# }
    return #"""
        {"state":"ready","you":{"username":"avery","name":"Avery Quill","hue":1,"admin":true},
         "others":[\#(named)],"keys":\#(keys),"connections":0,"accounts":0,"confirmed":0,"named":0,
         "ledger":{"imported":false,"inherited":false,"unclaimed":null},
         "steps":[\#(done.joined(separator: ","))],"next":{"step":"\#(next)","said":"What is next, in the engine's words."}}
        """#
}

/// The engine's `plaid` screen with no Plaid account yet, offering the stand-in's environment.
let noPlaid = #"""
    {"state":"ready","own":null,"household":null,"chose_household":false,"using":null,
     "may_set_household":true,"environments":["demo","production","sandbox"]}
    """#

/// What the books' header says of every screen of the books, before what the screen holds.
private let booksHeader = #""state":"ready","computed_at":"2026-10-15T19:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false"#

/// The engine's `whose` screen listing `accounts`, each a JSON object.
func whoseAnswer(_ accounts: [String]) -> String {
    let waiting = accounts.filter { $0.contains(#""set":false"#) }.count
    return #"{\#(booksHeader),"accounts":[\#(accounts.joined(separator: ","))],"waiting":\#(waiting)}"#
}

/// An account of Avery's not said yet, as `whose` lists it, which may be Avery's alone or
/// joint with Blake.
func unsaid(_ id: String, called: String, ledger: String) -> String {
    #"""
    {"id":"\#(id)","institution":"Lakeside Bank","name":"Checking","mask":"5521","kind":"Checking","set":false,
     "called":"\#(called)","ledger":"\#(ledger)",
     "choices":[{"key":"TOKENFORAVERYONE","label":"Just Avery Quill"},{"key":"TOKENFORTHETWOOF","label":"Joint with Blake Fenn"}]}
    """#
}

/// The engine's `starters` screen: nobody has chosen, or `chosen` has.
func startersAnswer(chosen: String? = nil) -> String {
    let chose = chosen.map { #""\#($0)""# } ?? "null"
    let ways = ["simple", "detailed"].map { key in
        #"""
        {"key":"\#(key)","label":"\#(key.capitalized)","summary":"A set","offered":\#(chosen == nil),
         "why_not":\#(chosen == nil ? "null" : #""Categories were started already.""#),"sections":[],"folds":[]}
        """#
    }
    return #"{\#(booksHeader),"chosen":\#(chose),"ledger":false,"ways":[\#(ways.joined(separator: ","))]}"#
}

/// The engine's `ready` screen with nothing waiting.
let nothingReady = #"""
    {"state":"ready","computed_at":"2026-10-15T19:00:00Z","as_of":"2026-10-15","currency":"USD","recomputing":false,
     "rows":{"suggested":0,"unsuggested":0,"where":0,"reviewed":0,"total":0},"connections":0,"arriving":false,
     "said":"Nothing waits for you yet."}
    """#

/// An engine a household is founded through, for tests: what founding and each act on the
/// household say are scripted, `setup`, `plaid` and the first run's screens of the books answer
/// what they are set to, and everything it was told is noted, passwords and secrets included,
/// so a test can see they went only here.
actor ScriptedFounding: Founding {
    private var founds: [Settled]
    private var keeps: [Settled]
    private var acts: [ActResult]
    var setup: String
    var plaid: String
    var screens: [String: String]
    private(set) var founded: [[String]] = []
    private(set) var kept: [(String, Given)] = []
    private(set) var acted: [(String, Given)] = []
    private(set) var signIns: [Credential] = []
    private(set) var stopped = false
    private var signInOutcomes: [SignInOutcome]

    init(
        founds: [Settled] = [Settled(outcome: .signedIn)], keeps: [Settled] = [], acts: [ActResult] = [],
        setup: String = setupAnswer(), plaid: String = noPlaid,
        screens: [String: String] = [
            "whose": whoseAnswer([]), "starters": startersAnswer(), "ready": nothingReady,
        ],
        signIns: [SignInOutcome] = []
    ) {
        self.founds = founds
        self.keeps = keeps
        self.acts = acts
        self.setup = setup
        self.plaid = plaid
        self.screens = screens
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
        default:
            guard let answer = screens[screen] else { return .signedOut }
            return try decode(answer)
        }
    }

    func act(_ action: String, with given: Given) async throws -> ActResult {
        guard !stopped else { throw Engine.Failure.stopped }
        acted.append((action, given))
        return acts.isEmpty ? ActResult(outcome: .missing) : acts.removeFirst()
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
    func answer(_ screen: String, _ json: String) { screens[screen] = json }
    func expect(keeps more: [Settled]) { keeps += more }
    func expect(acts more: [ActResult]) { acts += more }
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
            finished: { self.said.append("finished \($0.rawValue) \($1)") })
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
        // Its banks connected as it is founded, for the steps after them; never a household's.
        let connected = EngineCommand.founding(
            setup: setup, sample: true, connected: true, in: resources, home: "/Users/someone", temporary: "/tmp/x")
        #expect(Array(connected.arguments.suffix(4)) == start["sample_founding"]! + ["--connected"])
        let household = EngineCommand.founding(
            setup: setup, connected: true, in: resources, home: "/Users/someone", temporary: "/tmp/x")
        #expect(!household.arguments.contains("--connected"))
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
        #expect(FirstRunStep.resuming(from: household) == .whose)
        #expect(household.steps.map(\.done) == [true, true, false])
        #expect(household.next.said == "Say whose each of your 2 new accounts is.")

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

    @Test("whose each account is, and what the books hold once set up, are read as the engine says them")
    func laterScreens() throws {
        let whose = try replyDecoder().decode(Reply<WhoseAccounts>.self, from: fixture("whose")).answer
        guard case .ready(let found) = whose else {
            Issue.record("the whose screen is ready")
            return
        }
        #expect(found.waiting == 1)
        let card = try #require(found.unsaid.first)
        #expect(card.institution == "Gryphon Mutual")
        #expect(card.ledger == "Liabilities:Avery:Gryphon:Card")
        #expect(card.choices.map(\.label).first == "Just Avery")
        let said = try #require(found.accounts.first { $0.isSet })
        #expect(said.owners == "Joint with Blake")
        #expect(said.choices.isEmpty)
        #expect(found.banks.map(\.institution) == ["Gryphon Mutual"])
        #expect(found.banks.first?.accounts.count == 2)

        let ready = try replyDecoder().decode(Reply<ReadyBooks>.self, from: fixture("ready")).answer
        guard case .ready(let books) = ready else {
            Issue.record("the ready screen is ready")
            return
        }
        #expect(books.rows.whereTo == 3)
        #expect(books.rows.total == 439)
        #expect(books.arriving)
        #expect(books.waits)
        #expect(books.said.hasPrefix("439 transactions wait for you"))
    }

    @Test("a claim's refusal about one account names it")
    func claimReplies() throws {
        let example = try JSONSerialization.jsonObject(with: fixture("first_run")) as! [String: Any]
        let part = example["claim_accounts"] as! [String: Any]
        for outcome in part["outcomes"] as! [String] {
            #expect(KeptOutcome(rawValue: outcome) != nil, "claim_accounts may say \(outcome)")
        }
        let replies = try (part["replies"] as! [[String: Any]]).map {
            try replyDecoder().decode(Settled.self, from: JSONSerialization.data(withJSONObject: $0))
        }
        #expect(replies.map(\.outcome) == [.claimed, .refused, .refused])
        #expect(replies[1].refused?.accounts == [])
        #expect(FirstRunField.claim(replies[1].refused!) == [.step])
        #expect(replies[2].refused?.accounts == ["invented-plaid-account-id"])
        #expect(FirstRunField.claim(replies[2].refused!) == [.ledger("invented-plaid-account-id")])
        let name = ActResult.Refusal(why: "name", said: "Too long.", accounts: ["invented-plaid-account-id"])
        #expect(FirstRunField.claim(name) == [.called("invented-plaid-account-id")])
        let twice = ActResult.Refusal(why: "twice", said: "Each needs its own.", accounts: ["chk", "sav"])
        #expect(FirstRunField.claim(twice) == [.ledger("chk"), .ledger("sav")])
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

        // On from the keys: whose each account is follows.
        await run.next()
        #expect(run.step == .whose)
        #expect(told.said == ["founded"])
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

    @Test("a household founded already takes its first run up at the step the engine names next")
    func resuming() throws {
        let setup = { (next: String) throws -> HouseholdSetup in
            guard case .ready(let household) = try decode(setupAnswer(next: next), as: HouseholdSetup.self) else {
                throw Engine.Failure.refused
            }
            return household
        }
        // Whether the keys are in decides nothing here: the engine's next step does.
        #expect(FirstRunStep.resuming(from: try setup("banks")) == .banks)
        #expect(FirstRunStep.resuming(from: try setup("whose")) == .whose)
        // Every step of the engine's done: the categories, then the closing step.
        #expect(FirstRunStep.resuming(from: try setup("ready")) == .categories)
        #expect(FirstRunStep.resuming(from: try setup("household")) == .household)
        #expect(FirstRunStep.resuming(from: try setup("something_new")) == nil)
        #expect(FirstRunStep.allCases.map(\.title) == ["Welcome", "Household", "Banks", "Whose", "Categories", "Ready"])
        #expect(FirstRunWords.place(of: .whose) == "Step 4 of 6")
        #expect(FirstRun.after(.banks) == .whose)
        #expect(FirstRun.after(.categories) == .ready)
        #expect(FirstRun.after(.ready) == nil)
    }

    @Test("a run taken up again shows its step with what it reads already asked")
    func resumes() async throws {
        let engine = ScriptedFounding(
            setup: setupAnswer(keys: true, next: "whose"),
            screens: ["whose": whoseAnswer([unsaid("chk", called: "Lakeside Checking", ledger: "Assets:Avery:Lakeside")])])
        let run = FirstRun(engine: engine, step: .banks, outcomes: Told().outcomes)
        await run.readHousehold()
        let household = try #require(run.household)
        let step = try #require(FirstRunStep.resuming(from: household))
        await run.resume(at: step)
        #expect(run.step == .whose)
        #expect(run.whose.content?.unsaid.map(\.id) == ["chk"])
        #expect(run.canGoOn)
    }

    /// A run founded and on the whose step, its engine listing `accounts`.
    private func onWhose(_ engine: ScriptedFounding, told: Told = Told()) async -> FirstRun {
        let run = FirstRun(engine: engine, outcomes: told.outcomes)
        await run.begin()
        await run.settleHousehold(name: "Avery Quill", username: "avery", password: passphrase, partner: nil)
        await run.next()
        return run
    }

    @Test("whose each account is, as proposed, is said all at once, and the categories follow")
    func claims() async throws {
        let engine = ScriptedFounding(
            keeps: [Settled(outcome: .claimed)],
            screens: [
                "whose": whoseAnswer([
                    unsaid("chk", called: "Lakeside Checking", ledger: "Assets:Avery:Lakeside:Checking"),
                    unsaid("sav", called: "Lakeside Savings", ledger: "Assets:Avery:Lakeside:Savings"),
                ]),
                "starters": startersAnswer(),
            ])
        let run = await onWhose(engine)
        #expect(run.step == .whose)
        let accounts = try #require(run.whose.content?.unsaid)
        #expect(run.owner(of: accounts[0]) == "TOKENFORAVERYONE")
        #expect(run.called(accounts[0]) == "Lakeside Checking")
        #expect(run.ledger(of: accounts[1]) == "Assets:Avery:Lakeside:Savings")

        // Joint, renamed, and kept elsewhere in the books; the other as proposed.
        run.owners["chk"] = "TOKENFORTHETWOOF"
        run.names["chk"] = " Our checking "
        run.ledgers["chk"] = "Assets:Joint:Checking"
        await run.next()

        let (action, given) = try #require(await engine.kept.last)
        #expect(action == "claim_accounts")
        #expect(given == [
            "accounts": .objects([
                ["id": .text("chk"), "owners": .text("TOKENFORTHETWOOF"), "name": .text("Our checking"),
                 "ledger": .text("Assets:Joint:Checking")],
                // Proposed: the name empty, as the engine takes it, and no ledger name given.
                ["id": .text("sav"), "owners": .text("TOKENFORAVERYONE"), "name": .text("")],
            ])
        ])
        #expect(run.step == .categories)
        #expect(run.starters.content?.offersAStart == true)
        #expect(run.owners.isEmpty && run.names.isEmpty && run.ledgers.isEmpty)
    }

    @Test("a claim refused for one account says the engine's sentence beside that account's field, and nothing moves on")
    func claimRefused() async throws {
        let inUse = Settled(
            outcome: .refused,
            refused: .init(why: "in_use", said: "That name is not available.", accounts: ["sav"]))
        let tooLong = Settled(
            outcome: .refused, refused: .init(why: "name", said: "That name is too long.", accounts: ["chk"]))
        let twice = Settled(
            outcome: .refused,
            refused: .init(why: "twice", said: "Each needs its own.", accounts: ["chk", "sav"]))
        let notReady = Settled(
            outcome: .refused, refused: .init(why: "not_ready", said: "Your books are still being worked out."))
        let engine = ScriptedFounding(
            keeps: [inUse, tooLong, twice, notReady, Settled(outcome: .claimed)],
            screens: [
                "whose": whoseAnswer([
                    unsaid("chk", called: "Lakeside Checking", ledger: "Assets:Avery:Lakeside:Checking"),
                    unsaid("sav", called: "Lakeside Savings", ledger: "Assets:Avery:Lakeside:Savings"),
                ]),
                "starters": startersAnswer(),
            ])
        let run = await onWhose(engine)

        await run.next()
        #expect(run.step == .whose)
        #expect(run.refused(.ledger("sav")) == "That name is not available.")
        #expect(run.refused(.ledger("chk")) == nil)
        #expect(run.refused(.called("sav")) == nil)

        await run.next()
        #expect(run.refused(.called("chk")) == "That name is too long.")
        #expect(run.refused(.ledger("sav")) == nil)

        // Two given one ledger name: said under both, the one just typed among them.
        await run.next()
        #expect(run.refused(.ledger("chk")) == "Each needs its own.")
        #expect(run.refused(.ledger("sav")) == "Each needs its own.")
        #expect(run.refused(.step) == nil)

        await run.next()
        #expect(run.refused(.step) == "Your books are still being worked out.")
        #expect(run.step == .whose)

        await run.next()
        #expect(run.refused(.step) == nil)
        #expect(run.step == .categories)
        #expect(await engine.kept.count == 5)
    }

    @Test("with no account waiting, the whose step says nothing to the engine and goes on")
    func nothingWaits() async {
        let engine = ScriptedFounding()
        let run = await onWhose(engine)
        #expect(run.whose.content?.accounts.isEmpty == true)
        await run.next()
        #expect(run.step == .categories)
        #expect(await engine.kept.isEmpty)
    }

    @Test("the categories start from the way picked, refused in the engine's words, and the closing step follows")
    func categories() async throws {
        let refused = ActResult(
            outcome: .refused, refused: .init(why: "chosen", said: "Categories were started already."))
        let engine = ScriptedFounding(acts: [refused, ActResult(outcome: .amended)])
        let run = await onWhose(engine)
        await run.next()
        #expect(run.step == .categories)
        #expect(run.starterPicked == "simple")

        run.starter = "detailed"
        await run.next()
        #expect(run.step == .categories)
        #expect(run.refused(.step) == "Categories were started already.")

        await run.next()
        #expect(run.step == .ready)
        let asked = await engine.acted.map(\.0)
        #expect(asked == ["start_categories", "start_categories"])
        #expect(await engine.acted.last?.1 == ["start": .text("detailed")])
        #expect(run.ready.content?.said == "Nothing waits for you yet.")
        #expect(run.ready.content?.waits == false)
    }

    @Test("categories started already are shown, and nothing is started again")
    func categoriesChosen() async {
        let engine = ScriptedFounding(screens: ["whose": whoseAnswer([]), "starters": startersAnswer(chosen: "simple"), "ready": nothingReady])
        let run = await onWhose(engine)
        await run.next()
        #expect(run.starters.content?.offersAStart == false)
        await run.next()
        #expect(run.step == .ready)
        #expect(await engine.acted.isEmpty)
    }

    @Test("the closing step opens the books on Home, or on Review; Back goes back a step at a time")
    func closes() async {
        let told = Told()
        // Started twice, as the scripted engine still offers a start after the first.
        let engine = ScriptedFounding(acts: [ActResult(outcome: .amended), ActResult(outcome: .amended)])
        let run = await onWhose(engine, told: told)
        await run.next()
        await run.next()
        #expect(run.step == .ready)

        run.back()
        #expect(run.step == .categories)
        run.back()
        #expect(run.step == .whose)
        run.back()
        #expect(run.step == .banks)
        await run.next()
        await run.next()
        await run.next()
        #expect(run.step == .ready)

        await run.finish(.review)
        await run.next()
        #expect(told.said == ["founded", "finished banks review", "finished banks home"])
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
