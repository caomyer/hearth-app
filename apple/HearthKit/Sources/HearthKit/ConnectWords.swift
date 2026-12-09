import Foundation

/// How connecting a bank, or signing in to one again, says where it is: a title, one plain
/// sentence, and what to do next, around the engine's own outcome and Plaid's own code, never
/// jargon around them.
public enum ConnectWords {
    /// What the person can do next once an act has ended.
    public enum Next: Equatable, Sendable {
        /// Close the sheet: nothing else to do.
        case done
        /// The same act again: another connection, or the same bank's sign-in.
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

    /// What else of the member's is still open when the engine says `busy`.
    public enum Elsewhere: Equatable, Sendable {
        /// A new connection, begun earlier.
        case connecting
        /// Signing in again to that bank, begun earlier.
        case signingIn(String)
    }

    /// The one `failed` code that is hearth's own, not Plaid's: it could not use the member's
    /// claim lock in its data folder, so Plaid was never asked (`docs/native.md`, "The wire").
    public static let claimLock = "HEARTH_CLAIM_LOCK"

    /// The native confirmation before the first connection on a household: what it spends.
    public static func confirmation(_ account: PlaidAccounts.Account) -> String {
        "Connecting a bank uses one of your Plaid account's connections (\(account.remaining) of \(account.allowance) left)."
    }

    /// The native confirmation's title before the first sign-in again on a household.
    public static func confirmationTitle(_ bank: SigningIn) -> String {
        "Sign in to \(bank.institution) again?"
    }

    /// The native confirmation before the first sign-in again on a household: what it asks of
    /// Plaid, and that it spends no connection.
    public static func confirmation(_ bank: SigningIn) -> String {
        "Hearth asks Plaid to open \(bank.institution)'s own sign-in in your browser, once, for this bank alone. It uses none of your Plaid account's connections, and hearth never sees your password."
    }

    /// What a bank's own button says: signing in to it again, or finishing the sign-in begun.
    public static func signInButton(waiting: Bool) -> String {
        waiting ? "Finish Signing In" : "Sign In Again\u{2026}"
    }

    /// What the sheet says while `hearth link` starts and asks for Link.
    public static func starting(_ act: LinkAct) -> (title: String, detail: String) {
        switch act {
        case .connect: ("Starting a connection", "Asking Plaid for your bank's sign-in.")
        case .signInAgain(let bank): ("Opening \(bank.institution)'s sign-in", "Asking Plaid for your bank's sign-in.")
        }
    }

    /// What the sheet says once the stand-in's bank is chosen, or Link is closed in it.
    public static func choosing(_ act: LinkAct, closing: Bool) -> String {
        if closing { return "Closing Link" }
        return act.kind == .signInAgain ? "Signing you in" : "Connecting your bank"
    }

    /// While Link is open in the person's browser.
    public static func browser(resumed: Bool, act: LinkAct = .connect) -> String {
        switch act {
        case .connect:
            resumed
                ? "The connection you began earlier is still open in your browser. Finish it there, at your bank's own sign-in; hearth never sees your password."
                : "Your bank's own sign-in is open in your browser. Finish there; hearth never sees your password."
        case .signInAgain(let bank):
            resumed
                ? "The sign-in to \(bank.institution) you began earlier is still open in your browser. Finish it there; hearth never sees your password."
                : "\(bank.institution)'s own sign-in is open in your browser. Sign in there and it works again; hearth never sees your password."
        }
    }

    /// The stand-in's sheet's title.
    public static func standInTitle(_ act: LinkAct) -> String {
        act.signingIn.map { "Sign in to \($0.institution)" } ?? "Choose a bank"
    }

    /// While the stand-in for Plaid offers its invented banks.
    public static let standIn = "These banks are invented, and nothing reaches Plaid or a bank. Choose one to connect it."

    /// While the stand-in for Plaid offers the invented bank to sign in to again.
    public static let standInSignIn = "This bank is invented, and nothing reaches Plaid or a bank. Choose it to sign in again."

    /// How an act ended, for the person: `asks` says whether hearth may ask the banks for new
    /// transactions, so a bank's history comes on its own; `firstRun` whether the first run's
    /// Banks step, which offers that switch in place, is where it is said; `elsewhere` what else
    /// is still open, as far as the screens say, when the engine said `busy`.
    public static func ended(
        _ outcome: LinkOutcome, act: LinkAct = .connect, asks: Bool, firstRun: Bool = false,
        elsewhere: Elsewhere? = nil
    ) -> Said {
        if let bank = act.signingIn {
            return signedIn(outcome, bank: bank.institution, asks: asks, elsewhere: elsewhere)
        }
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
        case .busy:
            let open =
                switch elsewhere {
                case .signingIn(let bank)?: "Signing in to \(bank) again, which you began earlier, is still open."
                case .connecting?, nil: "Signing in to one of your banks again, which you began earlier, is still open."
                }
            return Said(
                title: "Another sign-in is still open",
                sentence: open + " Finish it, or wait for it to run out, then connect a bank. Nothing was asked of Plaid.",
                next: .done)
        case .missing, .notNeeded:
            return Said(
                title: "Nothing was connected",
                sentence: "Hearth did not take the request, so nothing reached Plaid or your bank.", next: .done)
        case .unknown:
            return Said(
                title: "Nothing was connected",
                sentence: "Hearth could not tell how the connection ended. If you finished at your bank, it shows in Settings, Banks.",
                next: .done)
        }
    }

    /// How signing in again to `bank` ended.
    private static func signedIn(_ outcome: LinkOutcome, bank: String, asks: Bool, elsewhere: Elsewhere?) -> Said {
        let still = "\(bank) still needs you to sign in again."
        switch outcome {
        case .connected:
            return Said(
                title: "\(bank) is working again",
                sentence: asks
                    ? "You signed in at your bank. Hearth asks it for new transactions now."
                    : "You signed in at your bank. Its new transactions come once you let hearth ask your banks for them, in Settings.",
                next: asks ? .done : .settings)
        case .closed:
            return Said(
                title: "Not signed in",
                sentence: "Link closed before you signed in, so nothing changed. \(still)", next: .again)
        case .left(let stop):
            return Said(
                title: "Not signed in",
                sentence: "Link was closed before your bank finished signing you in. \(still)" + plaid(stop),
                next: .again)
        case .failed(let stop) where stop.code == claimLock:
            return Said(
                title: "Not signed in",
                sentence: "Hearth could not start signing you in because of a file in its own data folder, so nothing reached Plaid or your bank.",
                next: .again)
        case .failed(let stop):
            let said =
                stop.code.map { "Plaid stopped with \($0), so \(bank) is not signed in yet." }
                ?? "Plaid stopped on an error, so \(bank) is not signed in yet."
            return Said(
                title: "Not signed in",
                sentence: said + (stop.request.map { " Its request was \($0)." } ?? ""), next: .again)
        case .expired:
            return Said(
                title: "Not signed in",
                sentence: "The page expired before you finished signing in. \(still)", next: .again)
        case .busy:
            let open =
                switch elsewhere {
                case .connecting?: "A connection you began earlier is still open."
                case .signingIn(let other)?: "Signing in to \(other) again, which you began earlier, is still open."
                case nil: "Something you began earlier, a connection or another bank's sign-in, is still open."
                }
            return Said(
                title: "Another sign-in is still open",
                sentence: open + " Finish it, or wait for it to run out, then sign in to \(bank) again. Nothing was asked of Plaid.",
                next: .done)
        case .notNeeded:
            return Said(
                title: "Already signed in",
                sentence: "\(bank) does not need you to sign in again, so nothing was asked of Plaid.", next: .done)
        case .missing:
            return Said(
                title: "Not signed in",
                sentence: "Hearth no longer holds that connection to \(bank), so nothing was asked of Plaid. Settings, Banks shows your banks as they are now.",
                next: .done)
        case .noKeys:
            return Said(
                title: "Not signed in",
                sentence: "\(bank) was connected through a Plaid account that is no longer yours, so hearth cannot ask Plaid to sign you in again. Nothing was asked of Plaid.",
                next: .done)
        case .noSlot:
            // Signing in again uses no connection, so the engine never says this of it.
            return Said(
                title: "Not signed in",
                sentence: "Your Plaid account has no connections left, so nothing was started. \(still)", next: .done)
        case .signedOut:
            return Said(
                title: "Signed out",
                sentence: "You were signed out while signing in to your bank, so nothing changed. Sign in to hearth again, then try once more.",
                next: .done)
        case .unknown:
            return Said(
                title: "Not signed in",
                sentence: "Hearth could not tell how signing in ended. If you finished at your bank, Settings, Banks shows it working again.",
                next: .done)
        }
    }

    /// The member's sign-in was not taken, so nothing was asked of Plaid.
    public static func notSignedIn(_ outcome: SignInOutcome?, act: LinkAct = .connect) -> Said {
        let what = act.kind == .signInAgain ? "sign in to your bank again" : "connect a bank"
        return Said(
            title: act.kind == .signInAgain ? "Not signed in" : "Nothing was connected",
            sentence: outcome == .throttled
                ? "Too many sign-ins were tried just now. Wait a minute, then \(what)."
                : "Hearth could not sign you in to \(what). Sign out and in again, then \(what).",
            next: .done)
    }

    /// `hearth link` could not start, or ended without saying how the act ended.
    public static func stopped(waiting: Bool, act: LinkAct = .connect) -> Said {
        if act.kind == .signInAgain {
            return Said(
                title: "Nothing was heard",
                sentence: waiting
                    ? "Hearth stopped before it heard how signing in went. Finish Signing In picks it up where it was."
                    : "Hearth stopped before it heard how signing in went.",
                next: .again)
        }
        return Said(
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

    /// The seeded sample, none of whose banks can be signed in to again.
    public static let sampleSignIn = Said(
        title: "Not in the sample",
        sentence: "The sample's banks are invented, so none of them can be signed in to again.", next: .done)

    /// The seeded sample's words for `act`.
    public static func sample(_ act: LinkAct) -> Said {
        act.kind == .signInAgain ? sampleSignIn : sample
    }

    /// What the second try says: the same act, finishing it where a session of it waits.
    public static func again(_ act: LinkAct, waiting: Bool) -> String {
        switch act {
        case .connect: waiting ? "Finish Connecting" : "Try Again"
        case .signInAgain: waiting ? "Finish Signing In" : "Try Again"
        }
    }

    private static func plaid(_ stop: PlaidStop) -> String {
        switch (stop.code, stop.request) {
        case (let code?, let request?): " Plaid said \(code), request \(request)."
        case (let code?, nil): " Plaid said \(code)."
        case (nil, let request?): " Plaid's request was \(request)."
        case (nil, nil): ""
        }
    }
}
