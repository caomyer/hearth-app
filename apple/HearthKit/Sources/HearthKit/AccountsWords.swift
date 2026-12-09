import Foundation

/// What Accounts says in the frame every screen shares (`.lavish/hearth-whole.html`,
/// `#accounts`): each account's last update, and a state in its place only when something is
/// wrong; and an account's own page, its notes shortened to the footnote.
public enum AccountsWords {
    /// How a line of the list is drawn: quietly, plainly, as something the person may want to
    /// see to, or as a problem.
    public enum Tone: Sendable, Equatable {
        case quiet, plain, warning, problem
    }

    /// What an account's Last updated says: when its data was brought up to date, or in its
    /// place what is wrong, the whole of it in its help: a bank to sign in to again, a balance
    /// that does not match its bank, a difference waiting to be confirmed, a balance not known.
    public static func updated(_ account: Account, asOf: Day, currency: String, locale: Locale = .current) -> (
        text: String, tone: Tone, help: String?
    ) {
        if account.closed { return ("Closed", .quiet, nil) }
        let status = account.status(asOf: asOf, currency: currency, locale: locale)
        if account.attention {
            return ("Sign in again", .warning, account.attentionText)
        }
        switch account.standing {
        case .failed:
            return (account.shortStatus, .problem, status)
        case .notKnown:
            return (account.shortStatus, .warning, account.reason ?? status)
        case .arriving:
            return (account.shortStatus, .quiet, status)
        case .unchecked where account.reconciling || account.counting:
            return (account.shortStatus, .warning, status)
        default:
            break
        }
        guard let updated = account.lastUpdated(asOf: asOf, locale: locale) else {
            // An account hearth never sees, or one whose balance is not shared: no day to say,
            // and nothing wrong.
            return ("", .quiet, nil)
        }
        return (updated, account.behind ? .warning : .plain, account.behind ? account.freshness(asOf: asOf, locale: locale) : nil)
    }

    /// What is said in grey beside an account's name, its owners being the owner pill's: its
    /// bank and last digits, and what kind of account one hearth does not see is.
    /// Beneath a place called by its bank (`AccountTree.Row.bank`), the bank is not said again.
    public static func aside(_ account: Account, under bank: String? = nil) -> String? {
        let place =
            account.institution != nil && account.institution == bank
            ? account.mask.map { "••\u{00A0}\($0)" } : account.whereAbouts
        let parts = [place, account.unseenKind].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// Above an account's balance on its own page, where it is: "Northfield Bank", "Kept by
    /// hand", or what kind of account one hearth does not see is.
    public static func eyebrow(_ account: Account, kept: Bool) -> String? {
        if kept { return "Kept by hand" }
        return [account.institution, account.unseenKind].compactMap { $0 }.first
    }
}
