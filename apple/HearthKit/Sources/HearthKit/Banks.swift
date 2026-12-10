import Foundation

/// How fresh the viewer's own banks are, and where the engine's syncs stand: the `banks`
/// screen (`hearth.native.doorway.banks`). Only the viewer's own connections are ever in it;
/// another member's never are, nor anything they answered.
public struct Banks: Decodable, Sendable, Equatable {
    /// What the engine was started approved to ask, by hearth's names: `read`, `holdings`,
    /// `activity`. Empty when the person allowed nothing.
    public let asking: [String]
    /// Whether the engine is asking the banks right now.
    public let running: Bool
    /// When the last sync this engine ran ended, its recompute included.
    public let finishedAt: Date?
    /// What stopped that sync before it could ask every connection, when something did.
    public let stopped: Trouble?
    public let banks: [Bank]

    public init(
        asking: [String], running: Bool, finishedAt: Date?, stopped: Trouble?, banks: [Bank]
    ) {
        self.asking = asking
        self.running = running
        self.finishedAt = finishedAt
        self.stopped = stopped
        self.banks = banks
    }

    /// When the viewer's banks were last asked and answered in full: the newest of them.
    public var updatedAt: Date? { banks.compactMap(\.syncedAt).max() }
}

/// One of the viewer's own connections.
public struct Bank: Decodable, Sendable, Equatable, Identifiable {
    /// The viewer's own token for it (`common.bank`), the one thing `hearth link`'s
    /// `sign_in_again` is sent to name it; nil for a connection nothing can sign in again, and
    /// from an older engine. It reads differently to each member and is never decoded here.
    public let token: String?
    public let institution: String
    /// When its bank was last asked and answered in full.
    public let syncedAt: Date?
    /// Its bank wants its member to sign in again, which its "Sign In Again" does.
    public let needsSignIn: Bool
    /// A sign-in again started from the app for it waits to be finished, and can still be.
    public let signInWaiting: Bool
    /// How many new transactions the engine's last sync brought from it; nil when the engine
    /// has not asked it.
    public let added: Int?
    /// What went wrong the last time the engine asked it.
    public let trouble: Trouble?
    /// The viewer's accounts it feeds, by id and name; empty from an older engine.
    public let accounts: [AccountRef]

    public var id: String { token ?? institution }

    public init(
        token: String? = nil, institution: String, syncedAt: Date?, needsSignIn: Bool, signInWaiting: Bool = false,
        added: Int?, trouble: Trouble?, accounts: [AccountRef] = []
    ) {
        self.token = token
        self.institution = institution
        self.syncedAt = syncedAt
        self.needsSignIn = needsSignIn
        self.signInWaiting = signInWaiting
        self.added = added
        self.trouble = trouble
        self.accounts = accounts
    }

    /// Whether its bank wants its member to sign in again: as hearth's record says, or as the
    /// engine's last sync of it was told.
    public var wantsSignIn: Bool { needsSignIn || trouble == .signIn }

    /// Whether it can be signed in to again from the app: it wants it, and the engine told a
    /// token to name it by.
    public var canSignInAgain: Bool { wantsSignIn && token != nil }

    private enum CodingKeys: String, CodingKey {
        case token = "id"
        case institution, syncedAt, needsSignIn, signInWaiting, added, trouble, accounts
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        token = try container.decodeIfPresent(String.self, forKey: .token)
        institution = try container.decode(String.self, forKey: .institution)
        syncedAt = try container.decodeIfPresent(Date.self, forKey: .syncedAt)
        needsSignIn = try container.decode(Bool.self, forKey: .needsSignIn)
        signInWaiting = try container.decodeIfPresent(Bool.self, forKey: .signInWaiting) ?? false
        added = try container.decodeIfPresent(Int.self, forKey: .added)
        trouble = try container.decodeIfPresent(Trouble.self, forKey: .trouble)
        accounts = try container.decodeIfPresent([AccountRef].self, forKey: .accounts) ?? []
    }
}

extension Banks {
    /// The viewer's bank of that token, if they still have it.
    public func bank(token: String) -> Bank? { banks.first { $0.token == token } }

    /// The bank that feeds that account of the viewer's, if any.
    public func bank(feeding account: String) -> Bank? {
        banks.first { $0.accounts.contains { $0.id == account } }
    }
}

/// What kept an ask of a bank from bringing anything in (`hearth.connections.Trouble`).
public enum Trouble: String, Decodable, Sendable, CaseIterable {
    /// The bank wants its member to sign in to it again.
    case signIn = "sign_in"
    /// Plaid could not be reached at all.
    case unreachable
    /// The connection's token or its Plaid account's keys could not be opened from the Keychain.
    case keys
    /// Plaid answered with an error of its own.
    case refused
    /// Anything else; `hearth.log` says what.
    case failed
}

/// What the engine says when asked to do something (`hearth.native.bridge.Acted`).
public enum ActOutcome: String, Sendable, CaseIterable {
    case started
    /// It was already being done: a sync was running.
    case running
    /// The engine was started approved for nothing the action asks.
    case notAllowed = "not_allowed"
    /// There is no such action, it was given something it does not take, or what it names is
    /// not there for this viewer. The engine does not say which.
    case missing
    case signedOut = "signed_out"
    /// Every row shown was accepted as suggested.
    case accepted
    /// Saved under the category chosen.
    case booked
    /// Moved to the account of the viewer's own they chose.
    case moved
    /// Not a transaction: it books nothing.
    case excluded
    /// The decision was taken back.
    case undone
    /// Some of what was shown changed since, and was left waiting; the rest, if any, decided.
    case changed
    /// The group is not one kind of transaction, so it is not accepted all at once.
    case notOneDecision = "not_one_decision"
    /// A row of the group has nothing suggested, or waits to be told where its money went, so
    /// an accept would apply no answer: nothing was saved. Such a group is answered, never
    /// accepted.
    case unanswered
    /// The name typed is not a full account name.
    case notAnAccount = "not_an_account"
    /// A row goes only to a category or one of the viewer's own accounts.
    case notYours = "not_yours"
    /// That account's balance is its bank's, so only the bank's rows go in it.
    case banksAccount = "banks_account"
    /// Its bank counts the row in the balance it reports, so it cannot be left out.
    case banksRow = "banks_row"
    /// The books hold that category, but close it before a row's day or keep it for another
    /// currency, so no row may be booked there.
    case notOpen = "not_open"
    /// The household's ledger checks the balance of an account the decision would change, so
    /// it was not saved.
    case checked
    /// The connected account is matched to the ledger's account chosen.
    case matched
    /// The match was refused by the check that offered it, as something changed since; or an
    /// account said to be someone's was claimed since it was shown.
    case refused
    /// Each of the ledger's accounts named is now owned by the members said.
    case assigned
    /// The entry is changed as asked.
    case amended
    /// The entry is made by hand.
    case entered
    /// The entry is back as the ledger or the bank had it, or, made by hand, taken away.
    case putBack = "put_back"
    /// The count is saved; where it and the books disagree waits in Review.
    case counted
    /// The account hearth does not see is named.
    case named
    /// The row is left for its other owners, waiting for them all; it decided nothing.
    case left
    /// Nobody else reviews the row, so there is nobody to leave it for.
    case notShared = "not_shared"
    /// The household was last opened by a newer hearth, so this one refuses to open it and
    /// does nothing asked of it (`hearth.db.Newer`).
    case newer
    /// The data folder's database is no hearth household at all (`hearth.db.NotHousehold`).
    case notHousehold = "not_household"
    /// The household's key is missing, so the engine opens nothing (`hearth.db.KeyMissing`).
    case noKey = "no_key"
    /// It stopped on an error the engine did not expect, which it does not say.
    case failed
    /// An outcome this app does not know yet, from a newer engine: nothing is assumed of it.
    case unknown
}

extension ActOutcome: Decodable {
    /// An outcome this app does not know is read as `unknown`, rather than failing the reply:
    /// the app then says it cannot tell what became of the decision, and shows Review afresh.
    public init(from decoder: any Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = Self(rawValue: raw).flatMap { $0 == .unknown ? nil : $0 } ?? .unknown
    }

    /// Every outcome the engine may send; `unknown` is the app's own.
    public static var told: [ActOutcome] { allCases.filter { $0 != .unknown } }
}
