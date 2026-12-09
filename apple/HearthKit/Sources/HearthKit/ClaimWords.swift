import Foundation

/// How Accounts, and the sheet after a bank is connected, say that some of the member's
/// connected accounts are nobody's yet, around the engine's own `whose` answer.
public enum ClaimWords {
    /// The sheet's heading and the line under it, as the first run's Whose step says them.
    public static let title = "Whose is each account"
    public static let lede =
        "This decides who sees it. A nickname is what hearth calls it everywhere; the ledger name is where the books keep it."
    /// Under the accounts: what cannot be taken back.
    public static let fixed = "Once said, whose an account is cannot be changed."

    /// Accounts' quiet line: "2 accounts at Lakeside Bank are not yours or anyone's yet.", every
    /// bank they are at named, in the order the engine lists them; nil while none waits.
    public static func waiting(_ unsaid: [WhoseAccounts.Account]) -> String? {
        guard !unsaid.isEmpty else { return nil }
        var banks: [String] = []
        for account in unsaid where !banks.contains(account.institution) {
            banks.append(account.institution)
        }
        let at = and(banks)
        return unsaid.count == 1
            ? "1 account at \(at) is not yours or anyone's yet."
            : "\(unsaid.count) accounts at \(at) are not yours or anyone's yet."
    }

    /// What the line's button says: "Say Whose It Is", "Say Whose They Are".
    public static func sayWhose(_ unsaid: [WhoseAccounts.Account]) -> String {
        unsaid.count == 1 ? "Say Whose It Is\u{2026}" : "Say Whose They Are\u{2026}"
    }

    /// While a bank just connected is being asked for its accounts.
    public static let arriving = "Bringing in its accounts"

    /// "A", "A and B", "A, B and C".
    private static func and(_ names: [String]) -> String {
        switch names.count {
        case 0: ""
        case 1: names[0]
        default: names.dropLast().joined(separator: ", ") + " and " + names[names.count - 1]
        }
    }
}
