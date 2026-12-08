import Foundation

/// Something one connection is spoken over: `hearth link`, a process of its own, or a stand-in
/// for it in tests. Lines go in one at a time and come back one at a time, until it ends.
public protocol LinkChannel: AnyObject, Sendable {
    /// Writes one line. A process that has gone takes nothing, which is no error here: its
    /// end is heard as its lines ending.
    func write(_ line: Data)
    /// Every line it writes, until it ends; asked for once.
    var lines: AsyncStream<Data> { get }
    /// Ends it: closes the app's end, which it takes as the app going, and stops it if it has
    /// not gone a moment later. Never leaves one running.
    func end()
}

extension EngineCommand {
    /// `hearth link` for the household in `setup`'s data directory, approved for exactly one
    /// connection and reading its bank, and given nothing else: no token, key or password is
    /// ever an argument (`docs/native.md`, "`hearth link`").
    public static func link(setup: Setup, in resources: URL, home: String, temporary: String) -> EngineCommand {
        bundled(
            in: resources, hearth: ["link", "--approve-plaid", "link", "--approve-plaid", "read"],
            home: home, temporary: temporary, environment: [Setup.variable: setup.dataDirectory.path])
    }

    /// The demo's `hearth link`, over the household `hearth demo --bridge --from-zero --dir`
    /// founded in `directory`, whose stand-in for Plaid offers invented banks and opens no browser.
    public static func demoLink(directory: URL, in resources: URL, home: String, temporary: String) -> EngineCommand {
        bundled(in: resources, hearth: ["demo", "--link", "--dir", directory.path], home: home, temporary: temporary)
    }
}

/// `hearth link`, running: one process per click, which the app ends on cancel, on closing the
/// window and on quitting, and which ends by itself once its connection has ended.
public final class LinkProcess: LinkChannel, @unchecked Sendable {
    private let process: Process
    private let input: FileHandle
    public let lines: AsyncStream<Data>
    private let lock = NSLock()
    private var ended = false

    /// Every one running, so quitting ends them all.
    nonisolated(unsafe) private static var running: [ObjectIdentifier: LinkProcess] = [:]
    private static let runningLock = NSLock()

    /// Starts `command` and begins reading what it writes.
    public static func launch(_ command: EngineCommand) throws -> LinkProcess {
        // Writing to a process that has gone must be nothing, not the signal that ends the app.
        signal(SIGPIPE, SIG_IGN)
        let process = Process()
        process.executableURL = command.executable
        process.arguments = command.arguments
        process.environment = command.environment
        let input = Pipe()
        let output = Pipe()
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.standardError
        let (lines, continuation) = AsyncStream.makeStream(of: Data.self)
        let linked = LinkProcess(process: process, input: input.fileHandleForWriting, lines: lines)
        process.terminationHandler = { _ in linked.forget() }
        _ = endedOnQuit
        try process.run()
        runningLock.withLock { running[ObjectIdentifier(linked)] = linked }
        let reading = output.fileHandleForReading
        Task.detached {
            do {
                for try await line in reading.bytes.lines {
                    continuation.yield(Data(line.utf8))
                }
            } catch {
                // A broken pipe is the process having gone, heard as its lines ending.
            }
            continuation.finish()
        }
        return linked
    }

    private init(process: Process, input: FileHandle, lines: AsyncStream<Data>) {
        self.process = process
        self.input = input
        self.lines = lines
    }

    public func write(_ line: Data) {
        lock.withLock {
            guard !ended else { return }
            try? input.write(contentsOf: line)
        }
    }

    public func end() {
        let first = lock.withLock {
            defer { ended = true }
            return !ended
        }
        guard first else { return }
        // Its standard input closing is the app going: it revokes its session and exits.
        try? input.close()
        let process = process
        DispatchQueue.global().asyncAfter(deadline: .now() + 3) {
            if process.isRunning { process.terminate() }
        }
    }

    /// Ends every `hearth link` still running at once, as the app quits: by a signal, on which
    /// each revokes its session all the same.
    public static func endAll() {
        let all = runningLock.withLock { Array(running.values) }
        for linked in all {
            linked.lock.withLock {
                linked.ended = true
                try? linked.input.close()
            }
            if linked.process.isRunning { linked.process.terminate() }
        }
    }

    /// Whether the process is still running.
    public var isRunning: Bool { process.isRunning }

    /// Quitting the app ends every one still running, once the first has started.
    private static let endedOnQuit: Void = {
        NotificationCenter.default.addObserver(
            forName: Notification.Name("NSApplicationWillTerminateNotification"), object: nil, queue: nil
        ) { _ in endAll() }
    }()

    private func forget() {
        Self.runningLock.withLock { Self.running[ObjectIdentifier(self)] = nil }
    }
}
