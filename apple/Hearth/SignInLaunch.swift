import Foundation
import HearthKit

/// `-signInAgain <state>` in a debug build: once the books are in, signing in again to the bank
/// that wants it is pressed to a state, as a person would, so each can be looked at without a
/// click. On the first run's household with a bank that wants a sign-in (`-firstRun books
/// -needsSignIn YES`, over `hearth demo --bridge --from-zero --connected --needs-sign-in`),
/// through the stand-in for Plaid as every UI test is: `confirm` (the first click's
/// confirmation), `banks` (the stand-in's one bank offered), `connected` and `closed` (it chosen,
/// or Link closed in it), `waiting` (Link left open and cancelled, so its row offers "Finish
/// Signing In") and, on the seeded sample, `sample`. The states no stand-in reaches are drawn
/// as they would be, starting nothing: `starting`, `browser` and `resumed` (Link open in the
/// person's browser), `choosing`, `left`, `failed`, `claimLock`, `expired`, `busy` (a
/// connection begun earlier still open), `notNeeded`, `missing`, `noKeys`, `signedOut`,
/// `notSignedIn` and `stopped`. A Release build reads none of it.
enum SignInLaunch {
    static var state: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "signInAgain")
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
            guard await ConnectLaunch.until(60, { ConnectLaunch.ready(session) && session.screen != .firstRun }) else {
                return
            }
            let flow = session.connect!
            // The bank that wants a sign-in, as its row offers it; an invented one where none
            // does, for a state drawn as it would be.
            let found = session.desk?.sync.banks?.banksToSignIn.compactMap(SigningIn.init).first
            let bank = found ?? SigningIn(token: "INVENTED", institution: "Pinecone Card")
            let act = LinkAct.signInAgain(bank)
            func ended(_ outcome: LinkOutcome) { flow.drawn(.ended(outcome), act: act) }
            switch state {
            case "starting": flow.drawn(.starting, act: act)
            case "browser": flow.drawn(.opening(LinkOpening(url: invented)), act: act)
            case "resumed": flow.drawn(.opening(LinkOpening(url: invented, resumed: true)), act: act)
            case "choosing":
                flow.drawn(
                    .choosing(
                        LinkOpening(url: nil, banks: [StandInBank(name: bank.institution, id: "ins_pinecone")]),
                        bank: "ins_pinecone"),
                    act: act)
            case "left": ended(.left(PlaidStop(code: "USER_ABANDONED", request: "demo1a2b3c")))
            case "failed": ended(.failed(PlaidStop(code: "INSTITUTION_DOWN", request: "demo1a2b3c")))
            case "claimLock": ended(.failed(PlaidStop(code: ConnectWords.claimLock)))
            case "expired": ended(.expired)
            case "busy": ended(.busy)
            case "notNeeded": ended(.notNeeded)
            case "missing": ended(.missing)
            case "noKeys": ended(.noKeys)
            case "signedOut": ended(.signedOut)
            case "notSignedIn": flow.drawn(.notSignedIn(.rejected), act: act)
            case "stopped": flow.drawn(.stopped, act: act)
            case "confirm", "sample":
                await flow.begin(act)
                _ = await ConnectLaunch.until(30) {
                    switch flow.phase {
                    case .confirming: state == "confirm"
                    case .sample: state == "sample"
                    default: false
                    }
                }
            case "banks", "connected", "closed", "waiting":
                await flow.begin(act)
                if case .confirming = flow.phase { flow.confirm() }
                guard await ConnectLaunch.until(60, { if case .opening = flow.phase { true } else { false } }),
                    case .opening(let opening) = flow.phase
                else { return }
                switch state {
                case "connected":
                    flow.choose(opening.banks.first?.id)
                    _ = await ConnectLaunch.until(60) { if case .ended = flow.phase { true } else { false } }
                    // The screens asked again, so the bank's row says it is working.
                    _ = await ConnectLaunch.until(60) {
                        session.desk?.sync.banks?.bank(token: bank.token)?.wantsSignIn == false
                    }
                case "closed":
                    flow.choose(nil)
                    _ = await ConnectLaunch.until(60) { if case .ended = flow.phase { true } else { false } }
                case "waiting":
                    flow.cancel()
                    _ = await ConnectLaunch.until(30) { flow.signInWaiting(bank) }
                default: break
                }
            default:
                FileHandle.standardError.write(Data("signInAgain: no state \(state)\n".utf8))
            }
            // A moment for the sheet to be up before the window is drawn.
            try? await Task.sleep(for: .seconds(1))
        #endif
    }
}
