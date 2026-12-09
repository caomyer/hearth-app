import Foundation
import Observation

/// How the app starts `hearth link` for the books open: whether it can for them at all (never
/// for the seeded sample, whose banks are invented), starting one, the member's sign-in from
/// where the bridge's comes from, and opening an address in the person's own browser.
public struct LinkLauncher {
    public var available: @MainActor (Books) -> Bool
    public var start: @MainActor (Books) throws -> any LinkChannel
    public var open: @MainActor (URL) -> Void

    public init(
        available: @escaping @MainActor (Books) -> Bool,
        start: @escaping @MainActor (Books) throws -> any LinkChannel,
        open: @escaping @MainActor (URL) -> Void
    ) {
        self.available = available
        self.start = start
        self.open = open
    }
}

/// Connecting one bank, or signing in again to one of the member's own, from the app, one click
/// at a time (`docs/native.md`, "Connecting a bank from the app" and "Signing in to a bank again
/// from the app"): the person's click is the approval for that one Plaid call, for that one
/// bank, so each click starts one `hearth link`, signs it in as the member, sends its one act,
/// and follows it to its one outcome; the bank's own sign-in is in the person's own browser,
/// never here.
///
/// It decides nothing: whether there are keys, a connection left, a bank that wants a sign-in,
/// or a session waiting to be finished is the engine's to say. It never has two running, and it
/// ends the one running on cancel, so none is ever left behind.
@MainActor
@Observable
public final class ConnectFlow {
    public enum Phase: Equatable, Sendable {
        /// Nothing under way.
        case idle
        /// The first click of its kind on this household: what it asks of Plaid, before
        /// anything starts.
        case confirming(Confirming)
        /// `hearth link` started, signing in and asking for Link.
        case starting
        /// Link is open: in the person's browser at its address, or the stand-in's banks offered.
        case opening(LinkOpening)
        /// A stand-in's bank was chosen, or Link closed in it, and its end is being heard.
        case choosing(LinkOpening, bank: String?)
        /// How the act ended.
        case ended(LinkOutcome)
        /// The member's sign-in was not taken, so nothing was asked of Plaid.
        case notSignedIn(SignInOutcome?)
        /// `hearth link` could not start, or ended without saying how the act ended.
        case stopped
        /// The books open are the seeded sample, to which no bank can be connected, and none of
        /// whose banks can be signed in to again.
        case sample
    }

    /// What the first click of each kind on a household says before anything starts.
    public enum Confirming: Equatable, Sendable {
        /// What connecting spends, from the Plaid account the next connection goes through.
        case connect(PlaidAccounts.Account)
        /// What signing in again asks of Plaid, for the bank named.
        case signInAgain(SigningIn)
    }

    public private(set) var phase: Phase = .idle
    /// The act under way, or the last one: what the sheet's words are about.
    public private(set) var act: LinkAct = .connect
    /// Whether a connection begun before waits to be finished (`setup`'s `link_waiting`).
    public private(set) var waiting = false
    /// The Plaid account the next connection goes through, as the engine's `plaid` screen says.
    public private(set) var plaid: PlaidAccounts?

    private let launcher: LinkLauncher?
    private let books: @MainActor () -> Books?
    private let asking: @MainActor () -> (any Asking)?
    private let banks: @MainActor () -> Banks?
    private let refreshBanks: @MainActor () async -> Void
    private let credential: @MainActor () async -> Credential?
    private let confirmed: @MainActor (LinkAct.Kind) -> Bool
    private let rememberConfirmed: @MainActor (LinkAct.Kind) -> Void
    private let connected: @MainActor (LinkAct) async -> Void
    private var channel: (any LinkChannel)?
    private var nextChoice = LinkWire.firstChoiceNumber
    /// Bumped whenever an act starts or is let go, so lines of one let go are not heard.
    private var generation = 0

    /// `books` is the books the bridge is open over, `asking` the bridge itself, `banks` the
    /// latest of its `banks` screen and `refreshBanks` asks it again; `credential` is the
    /// member's sign-in from where the bridge's comes from; `confirmed` says whether the person
    /// was shown once what an act of that kind asks, on this household, and `rememberConfirmed`
    /// keeps that they were; `connected` is done once an act connected a bank or signed one in
    /// again, so the screens ask again.
    public init(
        launcher: LinkLauncher?, books: @escaping @MainActor () -> Books?,
        asking: @escaping @MainActor () -> (any Asking)?,
        banks: @escaping @MainActor () -> Banks? = { nil },
        refreshBanks: @escaping @MainActor () async -> Void = {},
        credential: @escaping @MainActor () async -> Credential?,
        confirmed: @escaping @MainActor (LinkAct.Kind) -> Bool,
        rememberConfirmed: @escaping @MainActor (LinkAct.Kind) -> Void,
        connected: @escaping @MainActor (LinkAct) async -> Void = { _ in }
    ) {
        self.launcher = launcher
        self.books = books
        self.asking = asking
        self.banks = banks
        self.refreshBanks = refreshBanks
        self.credential = credential
        self.confirmed = confirmed
        self.rememberConfirmed = rememberConfirmed
        self.connected = connected
    }

    /// Whether the sheet is up: anything but idle.
    public var isPresented: Bool { phase != .idle }

    /// Whether an act is under way, so another click is refused and the window's closing ends it.
    public var isRunning: Bool {
        switch phase {
        case .starting, .opening, .choosing: true
        case .idle, .confirming, .ended, .notSignedIn, .stopped, .sample: false
        }
    }

    /// What the button says: finishing the connection begun before, while one waits.
    public var buttonTitle: String { waiting ? "Finish connecting" : "Connect a bank" }

    /// Whether a sign-in again of that bank, begun before, waits to be finished.
    public func signInWaiting(_ bank: SigningIn) -> Bool {
        banks()?.bank(token: bank.token)?.signInWaiting == true
    }

    /// Whether the act under way, or the last one, waits to be finished, as a session left
    /// open in the browser does: what the sheet's second try says.
    public var actWaiting: Bool {
        switch act {
        case .connect: waiting
        case .signInAgain(let bank): signInWaiting(bank)
        }
    }

    /// What else of the member's is still open when the engine said `busy`, as far as the
    /// screens say: a new connection waiting, or a sign-in to another bank.
    public var elsewhere: ConnectWords.Elsewhere? {
        switch act {
        case .connect:
            return banks()?.banks.first(where: \.signInWaiting).map { .signingIn($0.institution) }
        case .signInAgain(let bank):
            if waiting { return .connecting }
            return banks()?.banks.first { $0.signInWaiting && $0.token != bank.token }.map { .signingIn($0.institution) }
        }
    }

    /// Asks the engine whether a connection waits, which Plaid account the next one uses, and
    /// how the member's banks stand, a sign-in waiting among them.
    public func refresh() async {
        guard let engine = asking() else { return }
        if case .ready(let setup)? = try? await engine.ask("setup", as: HouseholdSetup.self) {
            waiting = setup.linkWaiting == true
        }
        if case .ready(let accounts)? = try? await engine.ask("plaid", as: PlaidAccounts.self) {
            plaid = accounts
        }
        await refreshBanks()
    }

    /// A click on "Connect a bank" or "Finish connecting", or with `act` a bank's "Sign In
    /// Again" or "Finish Signing In". Refused, saying false, while one is under way. The first
    /// time of each kind on a household, what it asks of Plaid is said before anything starts;
    /// finishing one begun before asks nothing new, so it is never asked.
    @discardableResult
    public func begin(_ act: LinkAct = .connect) async -> Bool {
        guard !isRunning, phase == .idle || isFinished else { return false }
        self.act = act
        guard let books = books(), let launcher, launcher.available(books) else {
            phase = .sample
            return true
        }
        phase = .starting
        let mine = generation
        await refresh()
        guard mine == generation, phase == .starting else { return true }
        if !actWaiting, !confirmed(act.kind) {
            switch act {
            case .connect:
                if let account = plaid?.used {
                    phase = .confirming(.connect(account))
                    return true
                }
            case .signInAgain(let bank):
                phase = .confirming(.signInAgain(bank))
                return true
            }
        }
        start(books, launcher)
        return true
    }

    /// The sheet's second try: the same act again, finishing it where it waits.
    public func again() async {
        await begin(act)
    }

    /// The person confirmed what the act asks: never asked again of its kind on this household.
    public func confirm() {
        guard case .confirming = phase, let books = books(), let launcher else { return }
        rememberConfirmed(act.kind)
        start(books, launcher)
    }

    /// Opens Link's address in the person's browser again, as after closing its tab.
    public func reopen() {
        guard case .opening(let opening) = phase, let url = opening.url else { return }
        launcher?.open(url)
    }

    /// The stand-in's sheet: the person chose one of its invented banks, or, with nil, closed
    /// Link without signing in anywhere.
    public func choose(_ bank: String?) {
        guard case .opening(let opening) = phase, opening.isStandIn, let channel else { return }
        if let bank, !opening.banks.contains(where: { $0.id == bank }) { return }
        channel.write(LinkWire.choose(bank, number: nextChoice))
        nextChoice += 1
        phase = .choosing(opening, bank: bank)
    }

    /// Cancel, closing the sheet or the window: the process running is ended at once, and
    /// whatever Link holds that hearth has not heard stays sealed for "Finish connecting", or
    /// the bank's "Finish Signing In".
    public func cancel() {
        let wasRunning = isRunning || phase == .starting
        letGo()
        phase = .idle
        if wasRunning {
            Task { await refresh() }
        }
    }

    /// Closes the sheet once it has said how the act ended.
    public func dismiss() {
        guard !isRunning else { return }
        letGo()
        phase = .idle
    }

    #if DEBUG
        /// Draws `phase` as it is, for `act`, for a picture of a state the stand-in for Plaid
        /// cannot reach, such as Link open in a browser; a debug build's alone, and nothing is
        /// started.
        public func drawn(_ phase: Phase, act: LinkAct = .connect) {
            letGo()
            self.act = act
            self.phase = phase
        }
    #endif

    /// Whether the last act has ended, one way or another.
    private var isFinished: Bool {
        switch phase {
        case .ended, .notSignedIn, .stopped, .sample: true
        case .idle, .confirming, .starting, .opening, .choosing: false
        }
    }

    private func letGo() {
        generation += 1
        channel?.end()
        channel = nil
    }

    private func start(_ books: Books, _ launcher: LinkLauncher) {
        letGo()
        let mine = generation
        phase = .starting
        nextChoice = LinkWire.firstChoiceNumber
        let started: any LinkChannel
        do {
            started = try launcher.start(books)
        } catch {
            phase = .stopped
            return
        }
        channel = started
        let act = act
        Task { await follow(started, act: act, generation: mine, open: launcher.open) }
    }

    private func follow(
        _ channel: any LinkChannel, act: LinkAct, generation mine: Int, open: @MainActor (URL) -> Void
    ) async {
        guard let signIn = await credential() else {
            guard mine == generation else { return }
            letGo()
            phase = .notSignedIn(nil)
            return
        }
        guard mine == generation else { return }
        channel.write(LinkWire.signIn(signIn))
        for await line in channel.lines {
            guard mine == generation else { return }
            switch LinkWire.read(line) {
            case .signedIn(.signedIn):
                channel.write(LinkWire.line(for: act))
            case .signedIn(let outcome):
                letGo()
                phase = .notSignedIn(outcome)
                return
            case .opening(let opening):
                if let url = opening.url { open(url) }
                phase = .opening(opening)
            case .chose(_, let taken):
                // A bank it does not offer: offered again.
                if !taken, case .choosing(let opening, _) = phase { phase = .opening(opening) }
            case .ended(let outcome):
                letGo()
                phase = .ended(outcome)
                if outcome == .connected { await connected(act) }
                await refresh()
                return
            case .refused, nil:
                continue
            }
        }
        // Its lines ended without saying how the act ended.
        guard mine == generation else { return }
        letGo()
        phase = .stopped
        await refresh()
    }
}
