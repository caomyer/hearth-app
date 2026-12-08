import Foundation

/// The wire of `hearth link`, the one short-lived process the app starts for one click on
/// "Connect a bank" (`hearth.native.linking`, `docs/native.md`, "Connecting a bank from the
/// app"): every line the app writes to it and every line it reads back, and nothing else knows
/// its shape. One sign-in, then one `connect`, told `opening` and then one final outcome under
/// the same number; with hearth's stand-in for Plaid, the invented bank the person chose.
public enum LinkWire {
    /// The number the one sign-in is sent under.
    public static let signInNumber = 1
    /// The number the one `connect` is sent under, and every answer to it is told under.
    public static let connectNumber = 2
    /// The first number a stand-in's choice is sent under; each after it takes the next.
    public static let firstChoiceNumber = 3

    /// The member's sign-in. The password is written to the process's pipe and kept by neither
    /// side, as a bridge's sign-in is.
    public static func signIn(_ credential: Credential) -> Data {
        line([
            "id": signInNumber,
            "sign_in": ["username": credential.username, "password": credential.password],
        ])
    }

    /// The one act: connect a bank for the member signed in.
    public static var connect: Data { line(["id": connectNumber, "act": "connect"]) }

    /// What the person chose in the stand-in's sheet: one of its invented banks, by its id, or
    /// nil for closing Link without signing in anywhere.
    public static func choose(_ bank: String?, number: Int) -> Data {
        line(["id": number, "choose": bank.map { $0 as Any } ?? NSNull()])
    }

    /// What one line the process wrote says, or nil for a line this app cannot read at all.
    public static func read(_ line: Data) -> LinkHeard? {
        guard let told = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else {
            return nil
        }
        guard let number = told["id"] as? Int else {
            // A line it could not read itself, which is a fault of this app's.
            return .refused
        }
        let outcome = told["outcome"] as? String
        switch number {
        case signInNumber:
            guard let outcome else { return .refused }
            return .signedIn(SignInOutcome(rawValue: outcome) ?? .signedOut)
        case connectNumber:
            guard let outcome else { return .refused }
            if outcome == "opening" {
                return .opening(LinkOpening(told))
            }
            return .ended(LinkOutcome(outcome, told))
        default:
            return .chose(number: number, taken: outcome == "chosen")
        }
    }

    private static func line(_ request: [String: Any]) -> Data {
        // Keys in one order, so the same request is always the same line.
        var data = (try? JSONSerialization.data(withJSONObject: request, options: [.sortedKeys])) ?? Data()
        data.append(0x0A)
        return data
    }
}

/// One thing `hearth link` told the app.
public enum LinkHeard: Equatable, Sendable {
    /// What the one sign-in came to.
    case signedIn(SignInOutcome)
    /// Plaid's Hosted Link is ready, or the stand-in's banks are offered.
    case opening(LinkOpening)
    /// The connection's one final outcome.
    case ended(LinkOutcome)
    /// A stand-in's choice was taken, or not, for a bank it does not offer.
    case chose(number: Int, taken: Bool)
    /// A line was refused as malformed, which is a fault of this app's.
    case refused
}

/// An invented bank the stand-in for Plaid offers in place of Plaid's own page.
public struct StandInBank: Equatable, Sendable, Identifiable {
    public let name: String
    public let id: String

    public init(name: String, id: String) {
        self.name = name
        self.id = id
    }
}

/// Link opened: the address of Plaid's Hosted Link for the person's own browser, or, with the
/// stand-in, the invented banks to choose from; and whether it is a session begun before,
/// finished now rather than another begun.
public struct LinkOpening: Equatable, Sendable {
    public let url: URL?
    public let banks: [StandInBank]
    public let resumed: Bool

    public init(url: URL?, banks: [StandInBank] = [], resumed: Bool = false) {
        self.url = url
        self.banks = banks
        self.resumed = resumed
    }

    init(_ told: [String: Any]) {
        // Only an address Plaid hosts on the web is ever opened.
        let url = (told["url"] as? String).flatMap(URL.init(string:)).flatMap { $0.scheme == "https" ? $0 : nil }
        let banks = (told["banks"] as? [[String: Any]] ?? []).compactMap { bank -> StandInBank? in
            guard let name = bank["name"] as? String, let id = bank["id"] as? String else { return nil }
            return StandInBank(name: name, id: id)
        }
        self.init(url: url, banks: banks, resumed: told["resumed"] as? Bool ?? false)
    }

    /// Whether it is the stand-in's, which opens no browser.
    public var isStandIn: Bool { url == nil }
}

/// Plaid's error code and its request id, each nil where Plaid gave none.
public struct PlaidStop: Equatable, Sendable {
    public let code: String?
    public let request: String?

    public init(code: String? = nil, request: String? = nil) {
        self.code = code
        self.request = request
    }
}

/// How a connection ended, in the engine's words (`hearth.native.linking.Linked`).
public enum LinkOutcome: Equatable, Sendable {
    /// The bank is connected and recorded; the bridge brings its history in when it may read.
    case connected
    /// Link closed before the person signed in anywhere: nothing made, no connection used.
    case closed
    /// Link closed after a bank's own sign-in opened, or later: Plaid may count a connection.
    case left(PlaidStop)
    /// Link, or Plaid when asked, stopped on an error.
    case failed(PlaidStop)
    /// The address expired before the session ended.
    case expired
    /// The member has no Plaid account to connect through.
    case noKeys
    /// Their Plaid account has no connection left.
    case noSlot
    /// The member was signed out everywhere meanwhile.
    case signedOut
    /// An outcome this app does not know yet: nothing is assumed of it.
    case unknown(String)

    init(_ outcome: String, _ told: [String: Any]) {
        let stop = PlaidStop(code: told["code"] as? String, request: told["request"] as? String)
        switch outcome {
        case "connected": self = .connected
        case "closed": self = .closed
        case "left": self = .left(stop)
        case "failed": self = .failed(stop)
        case "expired": self = .expired
        case "no_keys": self = .noKeys
        case "no_slot": self = .noSlot
        case "signed_out": self = .signedOut
        default: self = .unknown(outcome)
        }
    }
}
