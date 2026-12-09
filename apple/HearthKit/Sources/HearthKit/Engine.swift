import Foundation

/// How to start hearth's engine: a program, and what to tell it.
public struct EngineCommand: Sendable, Equatable {
    public var executable: URL
    public var arguments: [String]
    /// The engine's whole environment. Nothing of the app's own is passed on unless named here.
    public var environment: [String: String]

    public init(executable: URL, arguments: [String], environment: [String: String] = [:]) {
        self.executable = executable
        self.arguments = arguments
        self.environment = environment
    }
}

/// What an ask is given to narrow it, or an action what it is done to, as the engine reads it
/// (`hearth.native.doorway`): an account's id, a day, a number of entries, or the rows a
/// decision showed, each with what it showed of it. Only text and whole numbers ever cross.
public enum Asked: Sendable, Hashable {
    case text(String)
    case number(Int)
    /// Ids, each with text: the rows a decision showed.
    case table([String: String])
    /// Several pieces of text: the categories a statement's line adds up.
    case list([String])
    /// Names, each with several pieces of text: the ledger's accounts, each with its owners.
    case lists([String: [String]])
    /// Yes or no: the one part of a split that takes the rest.
    case flag(Bool)
    /// Nothing: a word set back to the row's own.
    case nothing
    /// Several things, each by its name: what a change to an entry sets.
    case object([String: Asked])
    /// Several of those: the parts of a split.
    case objects([[String: Asked]])

    var json: Any {
        switch self {
        case .text(let text): text
        case .number(let number): number
        case .table(let table): table
        case .list(let list): list
        case .lists(let lists): lists
        case .flag(let flag): flag
        case .nothing: NSNull()
        case .object(let object): object.mapValues(\.json)
        case .objects(let objects): objects.map { $0.mapValues(\.json) }
        }
    }
}

/// Everything an ask is given, by the name the engine reads it by.
public typealias Given = [String: Asked]

/// Something that answers when asked for a screen: the engine, or a stand-in for it in tests.
public protocol Asking: Sendable {
    func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> Answer<Content>
}

extension Asking {
    /// A screen asked for as it is, narrowed by nothing.
    public func ask<Content: Decodable & Sendable>(
        _ screen: String, as content: Content.Type = Content.self
    ) async throws -> Answer<Content> {
        try await ask(screen, with: [:], as: content)
    }
}

/// Something the app can ask to do something, not only to show something: the engine, or a
/// stand-in for it in tests.
public protocol Acting: Asking {
    /// Asks hearth to do `action` to what `given` names: a sync, which it does in the
    /// background and a screen follows, or a review decision, which it makes there and then.
    func act(_ action: String, with given: Given) async throws -> ActResult
}

extension Acting {
    /// An action that takes nothing, told only its outcome.
    public func act(_ action: String) async throws -> ActOutcome {
        try await act(action, with: [:]).outcome
    }
}

/// What the engine says when the app signs in or out (`hearth.native.bridge.Outcome`).
public enum SignInOutcome: String, Decodable, Sendable, CaseIterable {
    case signedIn = "signed_in"
    /// The username or the password is wrong. The engine never says which.
    case rejected
    /// Too many recent failures, for this username or from this app.
    case throttled
    /// The password is a one-time password, changed in hearth's web pages before the app may
    /// use it. The engine stays signed out.
    case mustChangePassword = "must_change_password"
    case signedOut = "signed_out"
    /// The household was last opened by a newer hearth, which this one refuses to open.
    case newer
    /// The data folder's database is no hearth household at all.
    case notHousehold = "not_household"
    /// The household's key is missing, so the engine opens nothing.
    case noKey = "no_key"
}

/// A running engine the app can sign in to, ask, and stop: the engine, or a stand-in for it.
public protocol Bridging: Acting {
    /// Signs in as a member. Whoever was signed in before is not any more, whatever the outcome.
    func signIn(username: String, password: String) async throws -> SignInOutcome
    func signOut() async throws
    func stop() async
}

/// Hearth's engine, running as a process of its own.
///
/// The engine is hearth's Python (`hearth bridge`). The app writes it one request a line and
/// reads one reply a line (`hearth.native.stdio`). It opens no port, and it ends when the app
/// closes its end of the pipe, which the system does for the app if the app dies.
public actor Engine: Founding {
    public enum Failure: Error, Equatable {
        /// The engine is not running: it was stopped, it exited, or it never started.
        case stopped
        /// The engine refused a request as malformed, which is a fault in the app.
        case refused
    }

    private let process: Process
    private let requests: FileHandle
    private var nextID = 1
    private var waiting: [Int: CheckedContinuation<Data, any Error>] = [:]
    private var stopped = false

    /// Starts the engine and begins listening for its replies.
    public static func launch(_ command: EngineCommand) throws -> Engine {
        // Writing to an engine that has exited must be an error the app can show, not the
        // signal that would end the app.
        signal(SIGPIPE, SIG_IGN)
        let process = Process()
        process.executableURL = command.executable
        process.arguments = command.arguments
        process.environment = command.environment
        let requests = Pipe()
        let replies = Pipe()
        process.standardInput = requests
        process.standardOutput = replies
        // What the engine says for a person goes where the app's own log goes.
        process.standardError = FileHandle.standardError
        try process.run()
        let engine = Engine(process: process, requests: requests.fileHandleForWriting)
        let lines = replies.fileHandleForReading
        Task.detached {
            await engine.listen(to: lines)
        }
        return engine
    }

    private init(process: Process, requests: FileHandle) {
        self.process = process
        self.requests = requests
    }

    public func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type = Content.self
    ) async throws -> Answer<Content> {
        var request: [String: Any] = ["ask": screen]
        if !given.isEmpty {
            request["with"] = given.mapValues(\.json)
        }
        let line = try await send(request)
        return try replyDecoder().decode(Reply<Content>.self, from: line).answer
    }

    /// The password is written to the engine's pipe and kept by neither side.
    public func signIn(username: String, password: String) async throws -> SignInOutcome {
        let line = try await send(["sign_in": ["username": username, "password": password]])
        return try replyDecoder().decode(Signed.self, from: line).outcome
    }

    public func signOut() async throws {
        _ = try await send(["sign_out": true])
    }

    public func act(_ action: String, with given: Given) async throws -> ActResult {
        var request: [String: Any] = ["act": action]
        if !given.isEmpty {
            request["with"] = given.mapValues(\.json)
        }
        let line = try await send(request)
        return try replyDecoder().decode(ActResult.self, from: line)
    }

    /// The password is written to the engine's pipe and kept by neither side.
    public func found(name: String, username: String, password: String) async throws -> Settled {
        let line = try await send(["found": ["name": name, "username": username, "password": password]])
        return try replyDecoder().decode(Settled.self, from: line)
    }

    /// A secret given is written to the engine's pipe and kept by neither side.
    public func keep(_ action: String, with given: Given) async throws -> Settled {
        let line = try await send(["act": action, "with": given.mapValues(\.json)])
        return try replyDecoder().decode(Settled.self, from: line)
    }

    /// Closes the app's end, which is how the engine is told to finish.
    public func stop() {
        guard !stopped else { return }
        try? requests.close()
        finish()
    }

    private func send(_ request: [String: Any]) async throws -> Data {
        guard !stopped else { throw Failure.stopped }
        let id = nextID
        nextID += 1
        // Keys in one order, so the same request is always the same line.
        var line = try JSONSerialization.data(
            withJSONObject: request.merging(["id": id]) { $1 }, options: [.sortedKeys])
        line.append(0x0A)
        return try await withCheckedThrowingContinuation { continuation in
            waiting[id] = continuation
            do {
                try requests.write(contentsOf: line)
            } catch {
                waiting[id] = nil
                continuation.resume(throwing: Failure.stopped)
            }
        }
    }

    private func listen(to replies: FileHandle) async {
        do {
            for try await line in replies.bytes.lines {
                receive(Data(line.utf8))
            }
        } catch {
            // A broken pipe is the engine having gone, which `finish` reports.
        }
        finish()
    }

    private func receive(_ line: Data) {
        guard let reply = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else {
            return
        }
        guard let id = reply["id"] as? Int else {
            // A reply to no request is the engine refusing a line it could not read. The app
            // sends one request at a time per line, so whichever is oldest was the one.
            if let oldest = waiting.keys.min() {
                waiting.removeValue(forKey: oldest)?.resume(throwing: Failure.refused)
            }
            return
        }
        waiting.removeValue(forKey: id)?.resume(returning: line)
    }

    private func finish() {
        stopped = true
        let unanswered = waiting.values
        waiting = [:]
        for continuation in unanswered {
            continuation.resume(throwing: Failure.stopped)
        }
    }
}

extension EngineCommand {
    /// The engine an app carries in its resources (`apple/scripts/bundle-engine.sh`): its own
    /// Python, run in isolated mode so that nothing on this Mac changes what it imports, and
    /// told to write no bytecode, since the bundle is sealed by its signature.
    ///
    /// The engine is given a home, a place for temporary files, a text encoding and whatever
    /// `environment` adds, and nothing else of the app's environment.
    public static func bundled(
        in resources: URL, hearth arguments: [String], home: String, temporary: String,
        environment: [String: String] = [:]
    ) -> EngineCommand {
        let engine = resources.appendingPathComponent("engine")
        let base = ["HOME": home, "TMPDIR": temporary, "LC_ALL": "en_US.UTF-8"]
        return EngineCommand(
            executable: engine.appendingPathComponent("python/bin/python3.14"),
            arguments: ["-I", "-B", engine.appendingPathComponent("main.py").path] + arguments,
            environment: base.merging(environment) { $1 })
    }

    /// The engine an app carries, over the books `books` names: the invented household,
    /// signed in as its first member, or the household whose data is in `setup`, which says
    /// nothing until the app signs in as one of its members. It may ask the banks for what
    /// `consent` allows and nothing else, which the engine itself enforces. With
    /// `firstReview`, the invented household is the one a first import leaves: two years of
    /// history, none of it reviewed (`hearth demo --first-review`). With `sampleAsOf`, it is
    /// the invented household as it stood that day, the same whichever day it is opened
    /// (`hearth demo --as-of`). With `sampleAs`, it is signed in as that member of the invented
    /// household instead of its first (`hearth demo --as`). With `sampleMany`, it holds a
    /// hundred and more accounts more (`hearth demo --many-accounts`). With `sampleSetAside`, its
    /// last that many days wait for review instead of its last week (`hearth demo --set-aside`).
    public static func bundled(
        _ books: Books, setup: Setup, consent: Consent = .nothing, firstReview: Bool = false,
        sampleAsOf: Day? = nil, sampleAs: String? = nil, sampleMany: Bool = false,
        sampleSetAside: Int? = nil, in resources: URL,
        home: String,
        temporary: String
    ) -> EngineCommand {
        switch books {
        case .sample:
            bundled(
                in: resources,
                hearth: ["demo", "--bridge"] + (firstReview ? ["--first-review"] : [])
                    + (sampleAsOf.map { ["--as-of", $0.iso] } ?? [])
                    + (sampleAs.map { ["--as", $0] } ?? []) + (sampleMany ? ["--many-accounts"] : [])
                    + (sampleSetAside.map { ["--set-aside", String($0)] } ?? [])
                    + consent.arguments,
                home: home, temporary: temporary)
        case .own:
            bundled(
                in: resources, hearth: ["bridge"] + consent.arguments, home: home, temporary: temporary,
                environment: ["HEARTH_DATA_DIR": setup.dataDirectory.path])
        }
    }

    /// The engine an app carries, asked which start `setup`'s data directory needs and
    /// starting none (`hearth bridge --which`). It writes nothing at all.
    public static func which(setup: Setup, in resources: URL, home: String, temporary: String) -> EngineCommand {
        bundled(
            in: resources, hearth: ["bridge", "--which"], home: home, temporary: temporary,
            environment: ["HEARTH_DATA_DIR": setup.dataDirectory.path])
    }

    /// The engine an app carries, to found a household where `--which` said one may be:
    /// `hearth bridge --found` over `setup`'s data directory, or, with `sample`, a throwaway
    /// one whose banks are hearth's stand-in for Plaid (`hearth demo --bridge --from-zero`).
    /// It writes nothing until a household is founded through it. The sample's, `connected`,
    /// connects the founder's invented banks once it is founded (`--connected`), the last of
    /// them then wanting its member to sign in again with `needsSignIn` (`--needs-sign-in`);
    /// given a `directory`, it founds its household there (`--dir`), or opens again the one it
    /// founded there before, so `hearth demo --link` can connect a bank to it, or sign one in
    /// again, and its engine can be started again, approved for more.
    public static func founding(
        setup: Setup, consent: Consent = .nothing, sample: Bool = false, connected: Bool = false,
        needsSignIn: Bool = false, directory: URL? = nil, in resources: URL, home: String, temporary: String
    ) -> EngineCommand {
        if sample {
            return bundled(
                in: resources,
                hearth: ["demo", "--bridge", "--from-zero"] + (connected ? ["--connected"] : [])
                    + (connected && needsSignIn ? ["--needs-sign-in"] : [])
                    + (directory.map { ["--dir", $0.path] } ?? []) + consent.arguments,
                home: home, temporary: temporary)
        }
        return bundled(
            in: resources, hearth: ["bridge", "--found"] + consent.arguments, home: home, temporary: temporary,
            environment: ["HEARTH_DATA_DIR": setup.dataDirectory.path])
    }
}

extension Engine {
    /// Runs `command`, which says which start a data directory needs on one line and exits
    /// (`hearth bridge --which`), and reads what it said; nil when it said nothing it ever says.
    public static func which(_ command: EngineCommand) async throws -> StartFor? {
        let process = Process()
        process.executableURL = command.executable
        process.arguments = command.arguments
        process.environment = command.environment
        let said = Pipe()
        process.standardOutput = said
        process.standardInput = FileHandle.nullDevice
        process.standardError = FileHandle.standardError
        // One short line, which the pipe holds whole until it is read once the engine ends.
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, any Error>) in
            process.terminationHandler = { _ in continuation.resume() }
            do {
                try process.run()
            } catch {
                process.terminationHandler = nil
                continuation.resume(throwing: error)
            }
        }
        let output = (try? said.fileHandleForReading.readToEnd()) ?? Data()
        guard process.terminationStatus == 0, let line = String(data: output, encoding: .utf8) else { return nil }
        return StartFor(line: line)
    }
}
