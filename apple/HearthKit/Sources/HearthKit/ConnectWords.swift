import Foundation

/// How connecting a bank says where it is: a title, one plain sentence, and what to do next,
/// around the engine's own outcome and Plaid's own code, never jargon around them.
public enum ConnectWords {
    /// What the person can do next once a connection has ended.
    public enum Next: Equatable, Sendable {
        /// Close the sheet: nothing else to do.
        case done
        /// Start another connection.
        case again
        /// Settings, Banks, where hearth is allowed to ask the banks.
        case settings
        /// Settings, Banks, with a Plaid account's keys being entered.
        case keys
    }

    public struct Said: Equatable, Sendable {
        public let title: String
        public let sentence: String
        public let next: Next
    }

    /// The one `failed` code that is hearth's own, not Plaid's: it could not use the member's
    /// claim lock in its data folder, so Plaid was never asked (`docs/native.md`, "The wire").
    public static let claimLock = "HEARTH_CLAIM_LOCK"

    /// The native confirmation before the first connection on a household: what it spends.
    public static func confirmation(_ account: PlaidAccounts.Account) -> String {
        "Connecting a bank uses one of your Plaid account's connections (\(account.remaining) of \(account.allowance) left)."
    }

    /// While Link is open in the person's browser.
    public static func browser(resumed: Bool) -> String {
        resumed
            ? "The connection you began earlier is still open in your browser. Finish it there, at your bank's own sign-in; hearth never sees your password."
            : "Your bank's own sign-in is open in your browser. Finish there; hearth never sees your password."
    }

    /// While the stand-in for Plaid offers its invented banks.
    public static let standIn = "These banks are invented, and nothing reaches Plaid or a bank. Choose one to connect it."

    /// How a connection ended, for the person: `asks` says whether hearth may ask the banks
    /// for new transactions, so a new bank's history comes on its own; `firstRun` whether the
    /// first run's Banks step, which offers that switch in place, is where it is said.
    public static func ended(_ outcome: LinkOutcome, asks: Bool, firstRun: Bool = false) -> Said {
        switch outcome {
        case .connected:
            if asks {
                return Said(
                    title: "Bank connected",
                    sentence: "Its accounts and history arrive in a moment.", next: .done)
            }
            return Said(
                title: "Bank connected",
                sentence: firstRun
                    ? "Its accounts and history arrive once you let hearth ask your banks for new transactions, below."
                    : "Its accounts and history arrive once you let hearth ask your banks for new transactions, in Settings.",
                next: firstRun ? .done : .settings)
        case .closed:
            return Said(
                title: "Nothing was connected",
                sentence: "Link closed without a bank being connected, so no connection was used.", next: .again)
        case .left(let stop):
            return Said(
                title: "Nothing was connected",
                sentence: "Link was closed after your bank's sign-in opened, so Plaid may count a connection hearth never received."
                    + plaid(stop),
                next: .again)
        case .failed(let stop) where stop.code == claimLock:
            // Hearth's own code, before Plaid was asked anything: no Plaid code to name.
            return Said(
                title: "Nothing was connected",
                sentence: "Hearth could not start a connection because of a file in its own data folder, so nothing reached Plaid or your bank.",
                next: .again)
        case .failed(let stop):
            let said =
                stop.code.map { "Plaid stopped with \($0), so nothing was connected." }
                ?? "Plaid stopped on an error, so nothing was connected."
            return Said(
                title: "Nothing was connected",
                sentence: said + (stop.request.map { " Its request was \($0)." } ?? ""), next: .again)
        case .expired:
            return Said(
                title: "Nothing was connected",
                sentence: "The page expired before the connection was finished, so nothing was connected.", next: .again)
        case .noKeys:
            return Said(
                title: "No Plaid account yet",
                sentence: firstRun
                    ? "Each household brings its own Plaid account. Enter its keys above, then connect a bank."
                    : "Each household brings its own Plaid account. Enter its keys in Settings, then connect a bank.",
                next: firstRun ? .done : .keys)
        case .noSlot:
            return Said(
                title: "No connections left",
                sentence: "Your Plaid account has no connections left, so nothing was started. Raise its limit in Plaid's dashboard first.",
                next: .done)
        case .signedOut:
            return Said(
                title: "Signed out",
                sentence: "You were signed out while connecting, so nothing was connected. Sign in again, then connect a bank.",
                next: .done)
        case .unknown:
            return Said(
                title: "Nothing was connected",
                sentence: "Hearth could not tell how the connection ended. If you finished at your bank, it shows in Settings, Banks.",
                next: .done)
        }
    }

    /// The member's sign-in was not taken, so nothing was asked of Plaid.
    public static func notSignedIn(_ outcome: SignInOutcome?) -> Said {
        Said(
            title: "Nothing was connected",
            sentence: outcome == .throttled
                ? "Too many sign-ins were tried just now. Wait a minute, then connect a bank."
                : "Hearth could not sign you in to connect a bank. Sign out and in again, then connect a bank.",
            next: .done)
    }

    /// `hearth link` could not start, or ended without saying how the connection ended.
    public static func stopped(waiting: Bool) -> Said {
        Said(
            title: "Nothing was heard",
            sentence: waiting
                ? "Hearth stopped before it heard how the connection went. Finish connecting picks it up where it was."
                : "Hearth stopped before it heard how the connection went.",
            next: .again)
    }

    /// The seeded sample, to which no bank can be connected.
    public static let sample = Said(
        title: "Not in the sample",
        sentence: "The sample's banks are invented, so no bank can be connected to it.", next: .done)

    private static func plaid(_ stop: PlaidStop) -> String {
        switch (stop.code, stop.request) {
        case (let code?, let request?): " Plaid said \(code), request \(request)."
        case (let code?, nil): " Plaid said \(code)."
        case (nil, let request?): " Plaid's request was \(request)."
        case (nil, nil): ""
        }
    }
}
