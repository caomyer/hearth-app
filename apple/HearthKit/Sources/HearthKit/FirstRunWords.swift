import Foundation

/// How the first run says what the engine told it: labels around the engine's own figures and
/// words, never a sentence of the app's about the household.
public enum FirstRunWords {
    /// Hearth's own words for a folder another user of the Mac owns (`hearth.datadir.NOT_OURS_SAID`).
    public static let notOurs =
        "This folder belongs to another user of this Mac, so Hearth cannot keep it private. Choose a folder of your own."
    /// Hearth's own words for a folder holding hearth data but no household
    /// (`hearth.datadir.NOT_EMPTY_SAID`).
    public static let notEmpty = "This folder already holds hearth data but no household. Choose an empty folder."

    /// Where the first run is: "Step 2 of 3", counting the steps this app has.
    public static func place(of step: FirstRunStep) -> String {
        "Step \(step.rawValue) of \(FirstRunStep.allCases.count)"
    }

    /// A Plaid environment as the engine names it, as a label.
    public static func environment(_ name: String) -> String {
        switch name {
        case "production": "Production"
        case "sandbox": "Sandbox"
        // hearth's stand-in for Plaid, whose banks are invented.
        case "demo": "Invented banks"
        default: name
        }
    }

    /// The environments a Plaid account may be in, exactly as the engine's `plaid` screen
    /// offers them and in its order, each with its label: never one the engine did not offer.
    public static func environments(_ plaid: PlaidAccounts) -> [(value: String, title: String)] {
        plaid.environments.map { ($0, environment($0)) }
    }

    /// A Plaid account entered, as the engine tells it: its environment, how many connections
    /// it has left, and who entered it.
    public static func plaid(_ account: PlaidAccounts.Account) -> String {
        let left = account.remaining == 1 ? "1 connection left" : "\(account.remaining) connections left"
        return "\(environment(account.environment)), \(left), entered by \(account.registeredBy)"
    }

    /// What the Plaid account is to the person: their own, or the household's.
    public static func whose(_ using: String?) -> String {
        using == "household" ? "The household's Plaid account" : "Your Plaid account"
    }
}
