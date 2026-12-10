import Foundation

/// What the engine says when asked for a screen (`hearth.native.doorway`).
public enum Answer<Content: Decodable & Sendable>: Decodable, Sendable {
    /// The screen's figures.
    case ready(Content)
    /// The books have not been computed yet.
    case loading
    /// The last recompute failed and there are no earlier books to show.
    case failed(summary: String)
    /// There is no such screen, or none this viewer may see. The engine does not say which.
    case missing
    /// Nobody is signed in to the engine, so it says nothing about the household: not even
    /// whether the screen exists.
    case signedOut

    private enum CodingKeys: String, CodingKey {
        case state, summary
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let state = try container.decode(String.self, forKey: .state)
        switch state {
        case "ready": self = .ready(try Content(from: decoder))
        case "loading": self = .loading
        case "failed": self = .failed(summary: try container.decode(String.self, forKey: .summary))
        case "missing": self = .missing
        case "signed_out": self = .signedOut
        // A household whose key went missing while the app ran: what it says is all there is.
        case "no_key": self = .failed(summary: try container.decode(String.self, forKey: .summary))
        default:
            throw DecodingError.dataCorruptedError(
                forKey: .state, in: container, debugDescription: "an answer in no known state: \(state)")
        }
    }
}

extension Answer: Equatable where Content: Equatable {}

/// One line from the engine: the answer to the request with the same number.
struct Reply<Content: Decodable & Sendable>: Decodable {
    let id: Int
    let answer: Answer<Content>
}

/// The engine's reply to signing in or out.
struct Signed: Decodable {
    let id: Int
    let outcome: SignInOutcome
}

/// The engine's reply to an action: its outcome, and for a review decision, what it decided
/// (`hearth.native.common.Decided`).
public struct ActResult: Decodable, Sendable, Equatable {
    public let outcome: ActOutcome
    /// The decision an Undo would take back, when one was recorded.
    /// The decision an Undo would take back, as an opaque token (`hearth.told`).
    public let ruling: String?
    /// How many rows it decided, or for an Undo, took back.
    public let rows: Int
    /// How many of the rows shown it left waiting, because they changed since.
    public let changed: Int
    /// Of `changed`, the rows of a decision of several a balance check of the household's
    /// ledger held back; 0 from an engine that does not tell it.
    public var checked: Int = 0
    /// The entry an act made or changed, by its id.
    public let entry: String?
    /// The account an act named, by its id.
    public let account: String?
    /// The leave an act made, as the viewer is told it: an opaque token `undo_leave` takes.
    public let leave: String?
    /// Why it was not saved: the engine's word, and a sentence for the person.
    public let refused: Refusal?
    /// An act on how categories read, as the viewer is told it: the token `undo_category` takes.
    public var act: String? = nil
    /// The group a new group act made, by its id.
    public var group: String? = nil

    public struct Refusal: Decodable, Sendable, Equatable {
        public let why: String
        public let said: String
        /// Which of several accounts an act was given the refusal is about, by the ids they
        /// were given (`claim_accounts`): every one it is true of, so its sentence is said
        /// beside each, the one the person just changed among them.
        public var accounts: [String] = []

        public init(why: String, said: String, accounts: [String] = []) {
            self.why = why
            self.said = said
            self.accounts = accounts
        }

        private enum CodingKeys: String, CodingKey { case why, said, accounts }

        public init(from decoder: any Decoder) throws {
            let found = try decoder.container(keyedBy: CodingKeys.self)
            why = try found.decode(String.self, forKey: .why)
            said = try found.decode(String.self, forKey: .said)
            accounts = try found.decodeIfPresent([String].self, forKey: .accounts) ?? []
        }
    }

    public init(
        outcome: ActOutcome, ruling: String? = nil, rows: Int = 0, changed: Int = 0,
        entry: String? = nil, account: String? = nil, leave: String? = nil, refused: Refusal? = nil,
        checked: Int = 0
    ) {
        self.outcome = outcome
        self.ruling = ruling
        self.rows = rows
        self.changed = changed
        self.checked = checked
        self.entry = entry
        self.account = account
        self.leave = leave
        self.refused = refused
    }

    private enum CodingKeys: String, CodingKey {
        case outcome, ruling, rows, changed, checked, entry, account, leave, refused, act, group
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        outcome = try container.decode(ActOutcome.self, forKey: .outcome)
        ruling = try container.decodeIfPresent(String.self, forKey: .ruling)
        rows = try container.decodeIfPresent(Int.self, forKey: .rows) ?? 0
        changed = try container.decodeIfPresent(Int.self, forKey: .changed) ?? 0
        checked = try container.decodeIfPresent(Int.self, forKey: .checked) ?? 0
        entry = try container.decodeIfPresent(String.self, forKey: .entry)
        account = try container.decodeIfPresent(String.self, forKey: .account)
        leave = try container.decodeIfPresent(String.self, forKey: .leave)
        refused = try container.decodeIfPresent(Refusal.self, forKey: .refused)
        act = try container.decodeIfPresent(String.self, forKey: .act)
        group = try container.decodeIfPresent(String.self, forKey: .group)
    }
}

/// The decoder every reply goes through: the engine writes snake_case keys and UTC moments to
/// the second.
func replyDecoder() -> JSONDecoder {
    let decoder = JSONDecoder()
    decoder.keyDecodingStrategy = .convertFromSnakeCase
    decoder.dateDecodingStrategy = .iso8601
    return decoder
}
