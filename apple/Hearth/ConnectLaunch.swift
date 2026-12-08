import Foundation
import HearthKit

/// `-connect <state>` in a debug build: once the books (or the first run's Banks step) are in,
/// connecting a bank is pressed to a state, as a person would, so each can be looked at without
/// a click. Through the stand-in for Plaid, as every UI test is: `confirm` (the first click's
/// confirmation), `banks` (the stand-in's banks offered), `connected` and `closed` (one chosen,
/// or Link closed in it), `asking` (one connected, then asking for new transactions turned on,
/// as the first run's Banks step or Settings does, so its accounts arrive), `waiting` (Link left open and cancelled, so "Finish connecting" is
/// offered) and, on the seeded sample, `sample`. The states no stand-in reaches are drawn as
/// they would be, starting nothing: `starting`, `browser` and `resumed` (Link open in the
/// person's browser), `choosing`, `left`, `failed`, `claimLock` (hearth's own lock, before Plaid), `expired`, `noSlot`, `noKeys`,
/// `signedOut`, `notSignedIn` and `stopped`. A Release build reads none of it.
enum ConnectLaunch {
    static var state: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "connect")
        #else
            nil
        #endif
    }

    /// An invented Hosted Link address, for pictures alone: never opened.
    private static let invented = URL(string: "https://hosted.plaid.com/link/invented")!

    @MainActor
    static func run(_ session: Session) async {
        #if DEBUG
            guard let state else { return }
            Snapshot.waiting += 1
            defer { Snapshot.waiting -= 1 }
            guard await until(60, { ready(session) }) else { return }
            let flow = session.connect!
            switch state {
            case "starting": flow.drawn(.starting)
            case "browser": flow.drawn(.opening(LinkOpening(url: invented)))
            case "resumed": flow.drawn(.opening(LinkOpening(url: invented, resumed: true)))
            case "choosing":
                flow.drawn(
                    .choosing(LinkOpening(url: nil, banks: [StandInBank(name: "Lakeside Bank", id: "ins_lakeside")]),
                              bank: "ins_lakeside"))
            case "left": flow.drawn(.ended(.left(PlaidStop(code: "USER_ABANDONED", request: "demo1a2b3c"))))
            case "failed": flow.drawn(.ended(.failed(PlaidStop(code: "INSTITUTION_DOWN", request: "demo1a2b3c"))))
            case "expired": flow.drawn(.ended(.expired))
            case "noSlot": flow.drawn(.ended(.noSlot))
            case "noKeys": flow.drawn(.ended(.noKeys))
            case "signedOut": flow.drawn(.ended(.signedOut))
            case "notSignedIn": flow.drawn(.notSignedIn(.rejected))
            case "stopped": flow.drawn(.stopped)
            case "claimLock":
                flow.drawn(.ended(.failed(PlaidStop(code: ConnectWords.claimLock))))
            case "confirm", "sample":
                await flow.begin()
                // Drawn only once the confirmation, or the sample's sentence, is up, never as it
                // starts.
                _ = await until(30) {
                    switch flow.phase {
                    case .confirming: state == "confirm"
                    case .sample: state == "sample"
                    default: false
                    }
                }
            case "banks", "connected", "asking", "closed", "waiting":
                guard await opened(flow) else { return }
                guard case .opening(let opening) = flow.phase else { return }
                switch state {
                case "connected", "asking":
                    // A bank not connected yet, as a person adding another would choose.
                    let known = Set(
                        (session.firstRun?.banks?.banks ?? session.desk?.sync.banks?.banks ?? []).map(\.institution))
                    flow.choose((opening.banks.first { !known.contains($0.name) } ?? opening.banks.first)?.id)
                    _ = await until(60) { if case .ended = flow.phase { true } else { false } }
                    guard state == "asking" else { break }
                    let before = session.firstRun?.whose.content?.accounts.count ?? 0
                    flow.dismiss()
                    // The switch turned on, on the Banks step or in Settings, as a person would.
                    var consent = session.consent
                    consent.transactions = true
                    await session.allow(consent)
                    if session.firstRun != nil {
                        _ = await until(60) { (session.firstRun?.whose.content?.accounts.count ?? 0) > before }
                    } else {
                        _ = await until(60) {
                            guard let banks = session.desk?.sync.banks?.banks, !banks.isEmpty else { return false }
                            return banks.allSatisfy { $0.syncedAt != nil }
                        }
                    }
                case "closed":
                    flow.choose(nil)
                    _ = await until(60) { if case .ended = flow.phase { true } else { false } }
                case "waiting":
                    flow.cancel()
                    _ = await until(30) { flow.waiting }
                default: break
                }
            default:
                FileHandle.standardError.write(Data("connect: no state \(state)\n".utf8))
            }
            // A moment for the sheet to be up before the window is drawn.
            try? await Task.sleep(for: .seconds(1))
        #endif
    }

    /// Begun, the first click's confirmation confirmed, and the stand-in's banks offered.
    @MainActor
    private static func opened(_ flow: ConnectFlow) async -> Bool {
        await flow.begin()
        if case .confirming = flow.phase { flow.confirm() }
        return await until(60) { if case .opening = flow.phase { true } else { false } }
    }

    /// Where connecting is offered and has what it reads: the books' Accounts, or the first
    /// run's Banks step with keys saved.
    @MainActor
    private static func ready(_ session: Session) -> Bool {
        switch session.screen {
        case .open: session.desk?.accounts.content != nil && session.desk?.sync.banks != nil
        case .firstRun:
            session.firstRun?.step == .banks && session.firstRun?.isBusy == false
                && session.firstRun?.plaid != nil
        default: false
        }
    }

    @MainActor
    private static func until(_ seconds: Double, _ done: () -> Bool) async -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while Date() < end {
            if done() { return true }
            try? await Task.sleep(for: .milliseconds(200))
        }
        return done()
    }
}
