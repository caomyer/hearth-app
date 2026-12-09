import Foundation
import Observation

/// The running app: which books it opened, the engine it started for them, and who is signed
/// in to it.
///
/// The app decides nothing about who may see what. It starts the engine over the books chosen
/// and hands it the username and password a member typed, or the ones it saved for them in
/// the Keychain; the engine checks them, every time, and answers nothing about a household
/// until it has (`hearth.native.bridge`).
///
/// Nor does it decide what the engine may ask the banks: it starts the engine approved for
/// what the person switched on for these books (`Consent`), and starts it again when they
/// change a switch, as the engine takes its approvals only when it starts.
@MainActor
@Observable
public final class Session {
    public enum Screen: Equatable, Sendable {
        /// Nothing decided yet.
        case starting
        /// Which books to open: the household set up on this Mac, or the sample.
        case choosing
        /// No household is here yet: the first run founds one, or opens the sample (`firstRun`).
        case firstRun
        /// The engine is starting, or being handed the saved sign-in.
        case opening(Books)
        /// The household's books are open, and a member is to sign in to them.
        case signIn(SignInProblem?)
        /// The books are open, and the Overview shows them.
        case open(Books)
        case unavailable(Trouble)
    }

    /// Why the last sign-in did not get in.
    public enum SignInProblem: Equatable, Sendable {
        /// The username or the password is wrong; which of the two is never known here.
        case rejected
        case throttled
        /// A one-time password, to be changed in hearth's web pages first.
        case mustChangePassword
        /// The sign-in saved on this Mac no longer works, and has been forgotten.
        case savedSignInFailed
    }

    public enum Trouble: Equatable, Sendable {
        /// The engine could not be started at all.
        case engineMissing
        /// The engine stopped while the app was talking to it.
        case engineStopped
        /// The household was last opened by a newer hearth, which this one refuses to open.
        case newer
        /// The folder's database is no hearth household at all.
        case notHousehold
        /// The household's key is missing.
        case noKey
        /// Another user of the Mac owns the household's folder, so hearth cannot keep it private.
        case notOurs
        /// The folder holds hearth data but no household, so none is founded in it.
        case notEmpty
    }

    /// Starts the engine for the books given, approved for what the consent allows.
    public typealias Launch = @MainActor (Books, Consent) throws -> any Bridging
    /// Asks the engine which start the household's folder needs, starting none
    /// (`hearth bridge --which`): nil when it said nothing it ever says.
    public typealias Which = @MainActor (Setup) async throws -> StartFor?
    /// Starts an engine a household is founded through, approved for what the consent allows.
    public typealias Founder = @MainActor (Consent) throws -> any Founding

    public private(set) var screen: Screen = .starting
    /// The screens of the books, while they are open to someone.
    public private(set) var desk: Desk?
    /// The first run, while it is on screen.
    public private(set) var firstRun: FirstRun?
    /// The Overview screen, while the books are open to someone.
    public var overview: OverviewModel? { desk?.overview }
    /// True while a sign-in the person asked for is with the engine.
    public private(set) var isSigningIn = false
    /// What the person allowed the engine to ask the banks of the books open or opening.
    public private(set) var consent: Consent = .nothing
    /// Connecting a bank, one click at a time, from Accounts, Settings or the first run.
    public private(set) var connect: ConnectFlow!
    /// True while the engine under a first run starts again, approved for what the person just
    /// allowed, so the first run stays on screen and is taken up where it was.
    public private(set) var isRestarting = false
    public let setup: Setup

    private let defaults: UserDefaults
    /// Where the order Review was last put in is kept on this Mac.
    static let reviewOrderKey = "review order"
    private let credentials: any CredentialStore
    private let consents: ConsentStore
    private let launch: Launch
    private let which: Which?
    private let founder: Founder?
    private var engine: (any Bridging)?
    private var running: Books?
    /// What the engine running now was started approved for.
    private var approved: Consent?
    /// Bumped whenever what the app is doing changes, so an answer to something it has since
    /// moved on from is let go.
    private var generation = 0
    /// The step a first run is taken up at once its engine has started again.
    private var resumeAt: FirstRunStep?

    /// Without `which`, the folder is taken to need a sign-in where hearth's database is and
    /// a founding where it is not, as a stand-in for the engine in tests; without `founder`,
    /// nothing is founded here.
    public init(
        setup: Setup, defaults: UserDefaults, credentials: any CredentialStore,
        which: Which? = nil, founder: Founder? = nil, link: LinkLauncher? = nil, launch: @escaping Launch
    ) {
        self.setup = setup
        self.defaults = defaults
        self.credentials = credentials
        self.consents = ConsentStore(defaults: defaults, setup: setup)
        self.which = which
        self.founder = founder
        self.launch = launch
        // Each kind of act is confirmed once a household on this Mac, each on its own: what
        // connecting spends is not what signing in again asks.
        let confirmedKey: (LinkAct.Kind) -> String = { kind in
            switch kind {
            case .connect: "connect confirmed \(setup.key)"
            case .signInAgain: "sign in again confirmed \(setup.key)"
            }
        }
        connect = ConnectFlow(
            launcher: link,
            books: { [weak self] in self.flatMap { $0.books ?? $0.running } },
            asking: { [weak self] in self?.engine },
            banks: { [weak self] in self?.desk?.sync.banks ?? self?.firstRun?.banks },
            refreshBanks: { [weak self] in
                guard let desk = self?.desk else { return }
                await desk.sync.refresh()
            },
            credential: { [weak self] in
                guard let self else { return nil }
                return try? await self.credentials.read(for: self.setup.key)
            },
            confirmed: { defaults.bool(forKey: confirmedKey($0)) },
            rememberConfirmed: { defaults.set(true, forKey: confirmedKey($0)) },
            connected: { [weak self] act in
                switch act {
                case .connect:
                    await self?.desk?.newBank()
                    await self?.firstRun?.newBank()
                case .signInAgain(let bank):
                    await self?.desk?.signedInAgain(bank)
                }
            })
    }

    /// Keeps what the person allowed for the books open, and starts their engine again, approved
    /// for it: the engine takes its approvals when it starts and never over the wire. A sync
    /// running when a switch changes ends with that engine; what it stored is kept, and the
    /// next one carries on from there.
    ///
    /// Under a first run, once the household is founded, the switch on its Banks step is the
    /// same stored setting: its engine starts again, approved for it, and the first run is taken
    /// up at the step it was on.
    public func allow(_ consent: Consent) async {
        if screen == .firstRun, running == .own, let run = firstRun, consent != self.consent, !isRestarting {
            consents.save(consent, for: .own)
            self.consent = consent
            resumeAt = run.step
            isRestarting = true
            await open(.own, known: true)
            if screen != .firstRun { settleRestart() }
            return
        }
        guard let books, consent != self.consent else { return }
        consents.save(consent, for: books)
        self.consent = consent
        guard engine != nil, running == books else { return }
        await open(books)
    }

    /// The books chosen the last time, for this household's data directory.
    public var remembered: Books? {
        defaults.string(forKey: rememberedKey).flatMap(Books.init(rawValue:))
    }

    /// The books open or opening, if any.
    public var books: Books? {
        switch screen {
        case .opening(let books), .open(let books): books
        case .signIn: .own
        case .starting, .choosing, .firstRun, .unavailable: nil
        }
    }

    /// Whether a member is signed in, so there is something to sign out of.
    public var isSignedIn: Bool { screen == .open(.own) }

    /// On launch: the sample if it was chosen last time; otherwise what the household's folder
    /// needs, as the engine says it: the books chosen last time, or the choice, where a household
    /// is; the first run where none is yet; or why neither.
    public func start() async {
        guard screen == .starting else { return }
        if remembered == .sample {
            await open(.sample)
            return
        }
        generation += 1
        let mine = generation
        let start = await startFor()
        guard mine == generation else { return }
        switch start {
        case .signIn:
            if remembered == .own {
                await open(.own, known: true)
            } else {
                screen = .choosing
            }
        case .found: await beginFirstRun()
        case .refused(let why): screen = .unavailable(Self.trouble(why))
        case .stopped: screen = .unavailable(.engineStopped)
        case .missing: screen = .unavailable(.engineMissing)
        }
    }

    /// Opens `books` and remembers the choice for the next launch. A household's books open
    /// only once there is a household: where none is yet, the first run is shown instead.
    public func choose(_ books: Books) async {
        guard books == .sample || setup.isPresent else {
            await beginFirstRun()
            return
        }
        defaults.set(books.rawValue, forKey: rememberedKey)
        await open(books)
    }

    /// Hands the engine what the person typed. Saved in the Keychain only once it gets in.
    public func signIn(username: String, password: String) async {
        guard case .signIn = screen, !isSigningIn, let engine, running == .own else { return }
        isSigningIn = true
        defer { isSigningIn = false }
        let mine = generation
        do {
            let outcome = try await engine.signIn(username: username, password: password)
            guard mine == generation else { return }
            switch outcome {
            case .signedIn:
                // Not being able to save it costs only being asked again next time.
                try? await credentials.save(Credential(username: username, password: password), for: setup.key)
                guard mine == generation else { return }
                await showOwn(on: engine, generation: mine)
            case .rejected, .signedOut: screen = .signIn(.rejected)
            case .throttled: screen = .signIn(.throttled)
            case .mustChangePassword: screen = .signIn(.mustChangePassword)
            case .newer: screen = .unavailable(.newer)
            case .notHousehold: screen = .unavailable(.notHousehold)
            case .noKey: screen = .unavailable(.noKey)
            }
        } catch {
            guard mine == generation else { return }
            screen = .unavailable(.engineStopped)
        }
    }

    /// Signs out of the engine and forgets the saved sign-in.
    public func signOut() async {
        guard isSignedIn, let engine else { return }
        connect.cancel()
        generation += 1
        desk = nil
        screen = .signIn(nil)
        try? await credentials.forget(for: setup.key)
        try? await engine.signOut()
    }

    /// Stops the engine, as the app quits.
    public func stop() async {
        connect.cancel()
        generation += 1
        desk = nil
        firstRun = nil
        await stopEngine()
    }

    private var rememberedKey: String { "books \(setup.key)" }

    /// What `--which` said, or that it could not be asked.
    private enum Asked: Equatable {
        case found, signIn
        case refused(StartFor.Refused)
        /// It said nothing it ever says.
        case stopped
        /// The engine could not be started at all.
        case missing
    }

    private func startFor() async -> Asked {
        guard let which else { return setup.isPresent ? .signIn : .found }
        do {
            switch try await which(setup) {
            case .found: return .found
            case .signIn: return .signIn
            case .refused(let why): return .refused(why)
            case nil: return .stopped
            }
        } catch {
            return .missing
        }
    }

    private static func trouble(_ why: StartFor.Refused) -> Trouble {
        switch why {
        case .notOurs: .notOurs
        case .notEmpty: .notEmpty
        case .newer: .newer
        case .notHousehold: .notHousehold
        case .noKey: .noKey
        }
    }

    /// Opens `books`. A household's engine is started only once `--which` says the folder
    /// needs a sign-in, unless `known` says it was just asked.
    private func open(_ books: Books, known: Bool = false) async {
        generation += 1
        let mine = generation
        desk = nil
        if !isRestarting { firstRun = nil }
        if running != books { connect.cancel() }
        let consent = consents.consent(for: books)
        self.consent = consent
        if running != books || engine == nil || approved != consent {
            await stopEngine()
            guard mine == generation else { return }
            if books == .own, !known {
                let start = await startFor()
                guard mine == generation else { return }
                switch start {
                case .signIn: break
                case .found:
                    await beginFirstRun()
                    return
                case .refused(let why):
                    screen = .unavailable(Self.trouble(why))
                    return
                case .stopped:
                    screen = .unavailable(.engineStopped)
                    return
                case .missing:
                    screen = .unavailable(.engineMissing)
                    return
                }
            }
            do {
                engine = try launch(books, consent)
                running = books
                approved = consent
            } catch {
                screen = .unavailable(.engineMissing)
                return
            }
        }
        guard let engine else { return }
        switch books {
        case .sample:
            show(.sample, on: engine)
        case .own:
            // Whoever was signed in before is not, until the engine has checked again.
            if !isRestarting { screen = .opening(.own) }
            try? await engine.signOut()
            guard mine == generation else { return }
            await presentSaved(to: engine, generation: mine)
        }
    }

    /// A first run's engine started again has either taken the first run up or not: either
    /// way, nothing is starting again any more.
    private func settleRestart() {
        isRestarting = false
        resumeAt = nil
    }

    /// Hands the engine the sign-in saved for this household, if there is one.
    private func presentSaved(to engine: any Bridging, generation mine: Int) async {
        let saved = try? await credentials.read(for: setup.key)
        guard mine == generation else { return }
        guard let saved else {
            settleRestart()
            screen = .signIn(nil)
            return
        }
        if !isRestarting { screen = .opening(.own) }
        do {
            let outcome = try await engine.signIn(username: saved.username, password: saved.password)
            guard mine == generation else { return }
            switch outcome {
            case .signedIn:
                await showOwn(on: engine, generation: mine)
            case .throttled:
                screen = .signIn(.throttled)
            case .newer:
                // The saved sign-in is not at fault: it is kept for a copy that opens the household.
                screen = .unavailable(.newer)
            case .notHousehold:
                screen = .unavailable(.notHousehold)
            case .noKey:
                screen = .unavailable(.noKey)
            case .rejected, .mustChangePassword, .signedOut:
                try? await credentials.forget(for: setup.key)
                guard mine == generation else { return }
                screen = .signIn(.savedSignInFailed)
            }
        } catch {
            guard mine == generation else { return }
            screen = .unavailable(.engineStopped)
        }
    }

    /// The first run, from its welcome, over an engine a household is founded through, which
    /// writes nothing until it is.
    private func beginFirstRun() async {
        generation += 1
        let mine = generation
        desk = nil
        firstRun = nil
        await stopEngine()
        guard mine == generation else { return }
        guard let founder else {
            screen = .unavailable(.engineMissing)
            return
        }
        let consent = consents.consent(for: .own)
        self.consent = consent
        do {
            let founding = try founder(consent)
            engine = founding
            // Over no household yet: it is the household's once one is founded through it.
            running = nil
            approved = consent
            firstRun = makeFirstRun(on: founding, generation: mine)
            screen = .firstRun
        } catch {
            screen = .unavailable(.engineMissing)
        }
    }

    private var record: FirstRunRecord { FirstRunRecord(defaults: defaults, household: setup.key) }

    private func makeFirstRun(
        on engine: any Founding, step: FirstRunStep = .welcome, way: FirstRunWay = .banks, generation mine: Int
    ) -> FirstRun {
        FirstRun(
            engine: engine, step: step, way: way,
            outcomes: FirstRun.Outcomes(
                founded: { [weak self] credential in
                    guard let self, mine == self.generation else { return }
                    self.founded(way: self.firstRun?.way ?? way)
                    // Saved as a sign-in is, once it got in; not being able to costs only being
                    // asked again next time.
                    try? await self.credentials.save(credential, for: self.setup.key)
                },
                throttled: { [weak self] in
                    guard let self, mine == self.generation else { return }
                    self.founded(way: self.firstRun?.way ?? way)
                    self.firstRun = nil
                    self.screen = .signIn(.throttled)
                },
                stopped: { [weak self] in
                    guard let self, mine == self.generation else { return }
                    self.firstRun = nil
                    self.screen = .unavailable(.engineStopped)
                },
                sample: { [weak self] in
                    guard let self, mine == self.generation else { return }
                    await self.choose(.sample)
                },
                finished: { [weak self] _, landing in
                    guard let self, mine == self.generation, let engine = self.engine else { return }
                    self.record.finish()
                    self.firstRun = nil
                    self.show(.own, on: engine, landing: landing)
                }))
    }

    /// The household is founded: from now on it is the household's books, opened on launch.
    private func founded(way: FirstRunWay) {
        record.begin(way)
        defaults.set(Books.own.rawValue, forKey: rememberedKey)
        running = .own
    }

    /// A household's books, once a member is signed in: or, where a first run was begun here
    /// and not finished, that first run, taken up where the household stands.
    private func showOwn(on engine: any Bridging, generation mine: Int) async {
        if record.isUnfinished, let founding = engine as? any Founding {
            let run = makeFirstRun(on: founding, step: .banks, way: record.begun ?? .banks, generation: mine)
            await run.readHousehold()
            guard mine == generation else { return }
            if let household = run.household {
                // Started again under it, the first run is taken up at the step it was on.
                if let step = resumeAt ?? FirstRunStep.resuming(from: household) {
                    let restarted = resumeAt != nil
                    await run.resume(at: step)
                    guard mine == generation else { return }
                    firstRun = run
                    screen = .firstRun
                    settleRestart()
                    // Approved for more, the bridge brings in what it may now ask for.
                    if restarted { Task { await run.newBank() } }
                    return
                }
                record.finish()
            }
        }
        settleRestart()
        show(.own, on: engine)
    }

    private func show(_ books: Books, on engine: any Bridging, landing: FirstRunLanding = .home) {
        let mine = generation
        let defaults = defaults
        let asked = "ledger asked \(setup.key)"
        // Which places of the Accounts tree are closed, kept for each household apart: the
        // sample's apart from the household's own.
        let closed = "accounts closed \(books == .sample ? "sample" : setup.key)"
        desk = Desk(
            engine: engine, signedOut: { [weak self] in self?.endedElsewhere(mine) },
            // The sample is invented, and asked nothing of.
            ledgerAsked: { books == .sample || defaults.bool(forKey: asked) },
            rememberLedgerAsked: { defaults.set(true, forKey: asked) },
            closedPlaces: defaults.stringArray(forKey: closed) ?? [],
            rememberClosedPlaces: { defaults.set($0, forKey: closed) },
            reviewOrder: defaults.string(forKey: Self.reviewOrderKey).flatMap(ReviewOrder.init(rawValue:)) ?? .size,
            rememberReviewOrder: { defaults.set($0.rawValue, forKey: Self.reviewOrderKey) })
        desk?.landing = landing
        screen = .open(books)
    }

    /// The engine signed the member out on its own, as it does when their password is reset
    /// or their session runs its course: what is on screen goes, and the saved sign-in is
    /// tried once more.
    private func endedElsewhere(_ shown: Int) {
        guard shown == generation, running == .own, let engine else { return }
        generation += 1
        let mine = generation
        desk = nil
        screen = .opening(.own)
        Task { await presentSaved(to: engine, generation: mine) }
    }

    private func stopEngine() async {
        let stopping = engine
        engine = nil
        running = nil
        approved = nil
        await stopping?.stop()
    }
}
