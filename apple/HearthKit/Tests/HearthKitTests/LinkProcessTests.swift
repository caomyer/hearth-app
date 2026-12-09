import Foundation
import Testing

@testable import HearthKit

/// `hearth link` as a process: a shell that answers as the stand-in's does, so the app's own end
/// of a real pipe is checked, and that no process is ever left running.
@MainActor
@Suite(.serialized)
struct LinkProcessTests {
    private static let script = """
        while IFS= read -r line; do
          case "$line" in
            *sign_in_again*) echo '{"id":2,"outcome":"opening","resumed":false,"banks":[{"name":"Pinecone Card","id":"ins_pinecone"}]}' ;;
            *sign_in*) echo '{"id":1,"outcome":"signed_in"}' ;;
            *choose*) echo '{"id":3,"outcome":"chosen"}'; echo '{"id":2,"outcome":"connected"}' ;;
            *connect*) echo '{"id":2,"outcome":"opening","resumed":false,"banks":[{"name":"Lakeside Bank","id":"ins_lakeside"}]}' ;;
          esac
        done
        """

    private final class Started: @unchecked Sendable {
        var process: LinkProcess?
    }

    private func flow(_ started: Started) -> ConnectFlow {
        ConnectFlow(
            launcher: LinkLauncher(
                available: { _ in true },
                start: { _ in
                    let process = try LinkProcess.launch(
                        EngineCommand(executable: URL(fileURLWithPath: "/bin/sh"), arguments: ["-c", Self.script]))
                    started.process = process
                    return process
                },
                open: { _ in }),
            books: { .own }, asking: { nil },
            credential: { Credential(username: "avery", password: "an invented passphrase") },
            confirmed: { _ in true }, rememberConfirmed: { _ in })
    }

    private func gone(_ process: LinkProcess?) async -> Bool {
        for _ in 0..<100 {
            if process?.isRunning == false { return true }
            try? await Task.sleep(for: .milliseconds(50))
        }
        return false
    }

    private func reached(_ flow: ConnectFlow, _ test: (ConnectFlow.Phase) -> Bool) async -> Bool {
        for _ in 0..<100 {
            if test(flow.phase) { return true }
            try? await Task.sleep(for: .milliseconds(50))
        }
        return false
    }

    private func opening(_ phase: ConnectFlow.Phase) -> Bool {
        if case .opening = phase { true } else { false }
    }

    @Test func aConnectionOverAPipeEndsItsProcess() async {
        let started = Started()
        let flow = flow(started)
        await flow.begin()
        #expect(await reached(flow, opening))
        flow.choose("ins_lakeside")
        #expect(await reached(flow) { $0 == .ended(.connected) })
        #expect(await gone(started.process), "the process was left running once it had ended")
    }

    @Test func aSignInAgainOverAPipeSendsItsOneActAndEndsItsProcess() async {
        let started = Started()
        let flow = flow(started)
        await flow.begin(.signInAgain(SigningIn(token: "K7QW2M4XRT5PZB3N", institution: "Pinecone Card")))
        #expect(await reached(flow, opening))
        guard case .opening(let opening) = flow.phase else { return }
        #expect(opening.banks.map(\.id) == ["ins_pinecone"])
        flow.choose("ins_pinecone")
        #expect(await reached(flow) { $0 == .ended(.connected) })
        #expect(await gone(started.process), "the process was left running once it had ended")
    }

    @Test func cancelEndsTheProcess() async {
        let started = Started()
        let flow = flow(started)
        await flow.begin()
        #expect(await reached(flow, opening))
        #expect(started.process?.isRunning == true)
        flow.cancel()
        #expect(await gone(started.process), "cancel left the process running")
    }

    @Test func quittingEndsEveryOne() async {
        let started = Started()
        let flow = flow(started)
        await flow.begin()
        #expect(await reached(flow, opening))
        NotificationCenter.default.post(name: Notification.Name("NSApplicationWillTerminateNotification"), object: nil)
        #expect(await gone(started.process), "quitting left the process running")
        #expect(await reached(flow) { $0 == .stopped })
    }
}
