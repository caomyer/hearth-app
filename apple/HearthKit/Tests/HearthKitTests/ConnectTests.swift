import Foundation
import Testing

@testable import HearthKit

/// `hearth link` for tests: what the app wrote, and lines told back as a script says, one
/// step at a time, so every point of a connection can be looked at and cancelled.
final class ScriptedLink: LinkChannel, @unchecked Sendable {
    let lines: AsyncStream<Data>
    private let continuation: AsyncStream<Data>.Continuation
    private let lock = NSLock()
    private var _written: [[String: Any]] = []
    private var _ends = 0

    init() {
        (lines, continuation) = AsyncStream.makeStream(of: Data.self)
    }

    var written: [[String: Any]] { lock.withLock { _written } }
    var ends: Int { lock.withLock { _ends } }

    func write(_ line: Data) {
        let told = (try? JSONSerialization.jsonObject(with: line) as? [String: Any]) ?? [:]
        lock.withLock { _written.append(told) }
    }

    func end() {
        lock.withLock { _ends += 1 }
        continuation.finish()
    }

    /// The process tells the app one line.
    func tell(_ json: String) {
        continuation.yield(Data(json.utf8))
    }

    /// The process dies without a word more.
    func die() {
        continuation.finish()
    }
}

/// The bridge's `setup` and `plaid`, as the engine answers them, with a connection waiting or not.
actor Standing: Asking {
    var waiting = false
    var hasKeys = true

    func wait(_ on: Bool) { waiting = on }
    func noKeys() { hasKeys = false }

    func ask<Content: Decodable & Sendable>(
        _ screen: String, with given: Given, as content: Content.Type
    ) async throws -> Answer<Content> {
        let name = screen == "setup" ? "setup" : "plaid"
        let reply = try JSONSerialization.jsonObject(with: try fixture(name)) as! [String: Any]
        var answer = reply["answer"] as! [String: Any]
        if screen == "setup" {
            answer["link_waiting"] = waiting
        } else if !hasKeys {
            answer["own"] = NSNull()
            answer["household"] = NSNull()
            answer["using"] = NSNull()
        }
        let data = try JSONSerialization.data(withJSONObject: answer)
        return try replyDecoder().decode(Answer<Content>.self, from: data)
    }
}

@MainActor
final class LinkHarness {
    let standing = Standing()
    var links: [ScriptedLink] = []
    var opened: [URL] = []
    var confirmed = false
    var signInConfirmed = false
    var connections = 0
    /// Every act a bank was connected or signed in again by.
    var connectedBy: [LinkAct] = []
    /// The `banks` screen as the bridge last told it, and how often it was asked again.
    var banks: Banks?
    var banksAsked = 0
    var books: Books? = .own
    var startFails = false
    var credential: Credential? = Credential(username: "avery", password: "an invented passphrase")
    lazy var flow = ConnectFlow(
        launcher: LinkLauncher(
            available: { $0 == .own },
            start: { [weak self] _ in
                guard let self, !self.startFails else { throw Engine.Failure.stopped }
                let link = ScriptedLink()
                self.links.append(link)
                return link
            },
            open: { [weak self] in self?.opened.append($0) }),
        books: { [weak self] in self?.books },
        asking: { [weak self] in self?.standing },
        banks: { [weak self] in self?.banks },
        refreshBanks: { [weak self] in self?.banksAsked += 1 },
        credential: { [weak self] in self?.credential },
        confirmed: { [weak self] kind in
            guard let self else { return false }
            return kind == .connect ? self.confirmed : self.signInConfirmed
        },
        rememberConfirmed: { [weak self] kind in
            if kind == .connect { self?.confirmed = true } else { self?.signInConfirmed = true }
        },
        connected: { [weak self] act in
            self?.connections += 1
            self?.connectedBy.append(act)
        })

    var link: ScriptedLink { links.last! }

    /// Lets the flow take in what it was told.
    func settle(until done: () -> Bool = { false }) async {
        for _ in 0..<200 {
            await Task.yield()
            if done() { return }
        }
    }

    /// Begun and signed in, Link opening as `opening` says.
    func opened(_ opening: String) async {
        confirmed = true
        await flow.begin()
        await settle { !self.links.isEmpty && !self.link.written.isEmpty }
        link.tell(#"{"id":1,"outcome":"signed_in"}"#)
        await settle { self.link.written.count == 2 }
        link.tell(opening)
        await settle { if case .opening = self.flow.phase { true } else { false } }
    }

    func ended(_ outcome: LinkOutcome) async {
        await settle { self.flow.phase == .ended(outcome) }
    }
}

let realOpening = #"{"id":2,"outcome":"opening","url":"https://hosted.plaid.com/link/abc","resumed":false}"#
let standInOpening =
    #"{"id":2,"outcome":"opening","resumed":false,"banks":[{"name":"Lakeside Bank","id":"ins_lakeside"},{"name":"Pinecone Credit Union","id":"ins_pinecone"}]}"#

@MainActor
struct ConnectFlowTests {
    @Test func theWireIsReadAsTheEngineWritesIt() throws {
        #expect(LinkWire.read(Data(#"{"id":1,"outcome":"signed_in"}"#.utf8)) == .signedIn(.signedIn))
        #expect(LinkWire.read(Data(#"{"id":1,"outcome":"throttled"}"#.utf8)) == .signedIn(.throttled))
        #expect(
            LinkWire.read(Data(realOpening.utf8))
                == .opening(LinkOpening(url: URL(string: "https://hosted.plaid.com/link/abc"))))
        #expect(
            LinkWire.read(Data(#"{"id":2,"outcome":"failed","code":"INSTITUTION_DOWN","request":"a1b2c3"}"#.utf8))
                == .ended(.failed(PlaidStop(code: "INSTITUTION_DOWN", request: "a1b2c3"))))
        #expect(
            LinkWire.read(Data(#"{"id":2,"outcome":"left","code":null,"request":null}"#.utf8)) == .ended(.left(PlaidStop())))
        for (word, outcome) in [
            ("connected", LinkOutcome.connected), ("closed", .closed), ("expired", .expired),
            ("no_keys", .noKeys), ("no_slot", .noSlot), ("signed_out", .signedOut), ("busy", .busy),
            ("not_needed", .notNeeded), ("missing", .missing), ("later", .unknown("later")),
        ] {
            #expect(LinkWire.read(Data(#"{"id":2,"outcome":"\#(word)"}"#.utf8)) == .ended(outcome))
        }
        #expect(LinkWire.read(Data(#"{"id":3,"outcome":"chosen"}"#.utf8)) == .chose(number: 3, taken: true))
        #expect(LinkWire.read(Data(#"{"id":3,"outcome":"missing"}"#.utf8)) == .chose(number: 3, taken: false))
        #expect(LinkWire.read(Data(#"{"error":"bad_request"}"#.utf8)) == .refused)
        #expect(LinkWire.read(Data("not json".utf8)) == nil)
        // Only an address on the web is ever opened.
        let local = #"{"id":2,"outcome":"opening","url":"file:///etc/hosts","resumed":false}"#
        #expect(LinkWire.read(Data(local.utf8)) == .opening(LinkOpening(url: nil)))
        let stand = try #require(LinkWire.read(Data(standInOpening.utf8)))
        guard case .opening(let opening) = stand else { Issue.record("not opening"); return }
        #expect(opening.isStandIn)
        #expect(opening.banks.map(\.id) == ["ins_lakeside", "ins_pinecone"])
    }

    @Test func theAppWritesExactlyTheEnginesRequests() throws {
        let signIn = try JSONSerialization.jsonObject(
            with: LinkWire.signIn(Credential(username: "avery", password: "pw"))) as! [String: Any]
        #expect(signIn["id"] as? Int == 1)
        #expect((signIn["sign_in"] as? [String: String]) == ["username": "avery", "password": "pw"])
        let connect = try JSONSerialization.jsonObject(with: LinkWire.connect) as! [String: Any]
        #expect(connect["id"] as? Int == 2)
        #expect(connect["act"] as? String == "connect")
        #expect(connect.count == 2)
        let chose = try JSONSerialization.jsonObject(with: LinkWire.choose("ins_lakeside", number: 3)) as! [String: Any]
        #expect(chose["choose"] as? String == "ins_lakeside")
        let closed = try JSONSerialization.jsonObject(with: LinkWire.choose(nil, number: 4)) as! [String: Any]
        #expect(closed["choose"] is NSNull)
        #expect(LinkWire.connect.last == 0x0A)
    }

    @Test func aConnectionOpensTheBrowserAndEndsConnected() async {
        let h = LinkHarness()
        await h.opened(realOpening)
        // Signed in with the member's own sign-in, then the one act.
        #expect(h.link.written[0]["sign_in"] != nil)
        #expect(h.link.written[1]["act"] as? String == "connect")
        #expect(h.opened == [URL(string: "https://hosted.plaid.com/link/abc")!])
        #expect(h.flow.isRunning)
        h.flow.reopen()
        #expect(h.opened.count == 2)
        h.link.tell(#"{"id":2,"outcome":"connected"}"#)
        await h.ended(.connected)
        #expect(h.connections == 1)
        #expect(h.link.ends >= 1, "the process was left running")
        #expect(!h.flow.isRunning)
        h.flow.dismiss()
        #expect(h.flow.phase == .idle)
    }

    @Test func everyFinalOutcomeIsAState() async {
        let finals: [(String, LinkOutcome)] = [
            (#"{"id":2,"outcome":"closed"}"#, .closed),
            (#"{"id":2,"outcome":"left","code":"USER_ABANDONED","request":null}"#, .left(PlaidStop(code: "USER_ABANDONED"))),
            (#"{"id":2,"outcome":"failed","code":"INSTITUTION_DOWN","request":"a1b2c3"}"#,
             .failed(PlaidStop(code: "INSTITUTION_DOWN", request: "a1b2c3"))),
            (#"{"id":2,"outcome":"expired"}"#, .expired),
        ]
        for (line, outcome) in finals {
            let h = LinkHarness()
            await h.opened(realOpening)
            h.link.tell(line)
            await h.ended(outcome)
            #expect(h.flow.phase == .ended(outcome))
            #expect(h.connections == 0)
            #expect(h.link.ends >= 1)
        }
    }

    @Test func noKeysAndNoSlotEndItBeforeAnythingOpens() async {
        for (word, outcome) in [("no_keys", LinkOutcome.noKeys), ("no_slot", .noSlot)] {
            let h = LinkHarness()
            h.confirmed = true
            await h.flow.begin()
            await h.settle { !h.links.isEmpty && !h.link.written.isEmpty }
            h.link.tell(#"{"id":1,"outcome":"signed_in"}"#)
            await h.settle { h.link.written.count == 2 }
            h.link.tell(#"{"id":2,"outcome":"\#(word)"}"#)
            await h.ended(outcome)
            #expect(h.opened.isEmpty)
        }
    }

    @Test func theFirstClickSaysWhatItSpendsOnceAHousehold() async {
        let h = LinkHarness()
        await h.flow.begin()
        guard case .confirming(.connect(let account)) = h.flow.phase else {
            Issue.record("the first click started without saying what it spends: \(h.flow.phase)")
            return
        }
        #expect(h.links.isEmpty, "a process started before the person confirmed")
        #expect(
            ConnectWords.confirmation(account)
                == "Connecting a bank uses one of your Plaid account's connections (10 of 10 left).")
        h.flow.confirm()
        #expect(h.confirmed)
        #expect(h.links.count == 1)
        h.flow.cancel()
        // After that the button is plain.
        await h.flow.begin()
        #expect(h.flow.phase == .starting)
        #expect(h.links.count == 2)
    }

    @Test func withoutKeysNothingIsConfirmedAndTheEngineSaysSo() async {
        let h = LinkHarness()
        await h.standing.noKeys()
        await h.flow.begin()
        #expect(h.flow.phase == .starting)
        #expect(!h.confirmed)
    }

    @Test func aWaitingConnectionIsFinishedNotBegunAgain() async {
        let h = LinkHarness()
        await h.standing.wait(true)
        await h.flow.refresh()
        #expect(h.flow.waiting)
        #expect(h.flow.buttonTitle == "Finish connecting")
        // Finishing spends nothing new, so nothing is confirmed first.
        await h.flow.begin()
        #expect(h.flow.phase == .starting)
        await h.settle { !h.link.written.isEmpty }
        h.link.tell(#"{"id":1,"outcome":"signed_in"}"#)
        await h.settle { h.link.written.count == 2 }
        #expect(h.link.written[1]["act"] as? String == "connect")
        h.link.tell(#"{"id":2,"outcome":"opening","url":"https://hosted.plaid.com/link/abc","resumed":true}"#)
        await h.settle { if case .opening = h.flow.phase { true } else { false } }
        #expect(h.flow.phase == .opening(LinkOpening(url: URL(string: "https://hosted.plaid.com/link/abc"), resumed: true)))
        await h.standing.wait(false)
        h.link.tell(#"{"id":2,"outcome":"connected"}"#)
        await h.ended(.connected)
        await h.settle { !h.flow.waiting }
        #expect(h.flow.buttonTitle == "Connect a bank")
    }

    @Test func aSessionThatConnectedMeanwhileIsToldConnectedAtOnce() async {
        let h = LinkHarness()
        await h.standing.wait(true)
        await h.flow.begin()
        await h.settle { !h.links.isEmpty && !h.link.written.isEmpty }
        h.link.tell(#"{"id":1,"outcome":"signed_in"}"#)
        await h.settle { h.link.written.count == 2 }
        h.link.tell(#"{"id":2,"outcome":"connected"}"#)
        await h.ended(.connected)
        #expect(h.opened.isEmpty)
        #expect(h.connections == 1)
    }

    @Test func theStandInsBankIsChosenAndConnected() async {
        let h = LinkHarness()
        await h.opened(standInOpening)
        #expect(h.opened.isEmpty, "the stand-in opened a browser")
        h.flow.choose("ins_nowhere")
        #expect(h.link.written.count == 2, "a bank not offered was sent")
        h.flow.choose("ins_lakeside")
        #expect(h.link.written[2]["id"] as? Int == 3)
        #expect(h.link.written[2]["choose"] as? String == "ins_lakeside")
        guard case .choosing(_, let bank) = h.flow.phase else {
            Issue.record("not choosing: \(h.flow.phase)")
            return
        }
        #expect(bank == "ins_lakeside")
        h.link.tell(#"{"id":3,"outcome":"chosen"}"#)
        h.link.tell(#"{"id":2,"outcome":"connected"}"#)
        await h.ended(.connected)
    }

    @Test func closingTheStandInsLinkIsClosed() async {
        let h = LinkHarness()
        await h.opened(standInOpening)
        h.flow.choose(nil)
        #expect(h.link.written[2]["choose"] is NSNull)
        h.link.tell(#"{"id":3,"outcome":"chosen"}"#)
        h.link.tell(#"{"id":2,"outcome":"closed"}"#)
        await h.ended(.closed)
    }

    @Test func aChoiceRefusedIsOfferedAgain() async {
        let h = LinkHarness()
        await h.opened(standInOpening)
        h.flow.choose("ins_lakeside")
        h.link.tell(#"{"id":3,"outcome":"missing"}"#)
        await h.settle { if case .opening = h.flow.phase { true } else { false } }
        guard case .opening = h.flow.phase else {
            Issue.record("a refused choice was not offered again: \(h.flow.phase)")
            return
        }
        h.flow.choose("ins_pinecone")
        #expect(h.link.written[3]["id"] as? Int == 4)
    }

    @Test func cancelEndsTheProcessAtEveryPoint() async {
        // While confirming: nothing was started.
        let confirming = LinkHarness()
        await confirming.flow.begin()
        confirming.flow.cancel()
        #expect(confirming.flow.phase == .idle)
        #expect(confirming.links.isEmpty)
        #expect(!confirming.confirmed, "cancel counted as confirming")

        // While signing in.
        let starting = LinkHarness()
        starting.confirmed = true
        await starting.flow.begin()
        await starting.settle { !starting.links.isEmpty }
        starting.flow.cancel()
        #expect(starting.link.ends == 1)
        #expect(starting.flow.phase == .idle)
        // What the process says after it was let go is not heard.
        starting.link.tell(#"{"id":1,"outcome":"signed_in"}"#)
        await starting.settle()
        #expect(starting.flow.phase == .idle)

        // While Link is open, and while a stand-in's choice is heard.
        for choosing in [false, true] {
            let h = LinkHarness()
            await h.opened(choosing ? standInOpening : realOpening)
            if choosing { h.flow.choose("ins_lakeside") }
            h.flow.cancel()
            #expect(h.link.ends == 1)
            #expect(h.flow.phase == .idle)
            h.link.tell(#"{"id":2,"outcome":"connected"}"#)
            await h.settle()
            #expect(h.flow.phase == .idle)
            #expect(h.connections == 0)
        }
    }

    @Test func aProcessThatDiesIsStopped() async {
        for point in 0..<3 {
            let h = LinkHarness()
            h.confirmed = true
            await h.flow.begin()
            await h.settle { !h.links.isEmpty && !h.link.written.isEmpty }
            if point > 0 {
                h.link.tell(#"{"id":1,"outcome":"signed_in"}"#)
                await h.settle { h.link.written.count == 2 }
            }
            if point > 1 {
                h.link.tell(realOpening)
                await h.settle { if case .opening = h.flow.phase { true } else { false } }
            }
            h.link.die()
            await h.settle { h.flow.phase == .stopped }
            #expect(h.flow.phase == .stopped, "died at \(point): \(h.flow.phase)")
            #expect(!h.flow.isRunning)
        }
        let unstarted = LinkHarness()
        unstarted.confirmed = true
        unstarted.startFails = true
        await unstarted.flow.begin()
        #expect(unstarted.flow.phase == .stopped)
    }

    @Test func aSecondClickWhileOneIsOpenIsRefused() async {
        let h = LinkHarness()
        await h.opened(realOpening)
        #expect(await h.flow.begin() == false)
        #expect(h.links.count == 1, "a second process was started")
        #expect(h.flow.phase == .opening(LinkOpening(url: URL(string: "https://hosted.plaid.com/link/abc"))))
    }

    @Test func aSignInNotTakenEndsIt() async {
        let h = LinkHarness()
        h.confirmed = true
        await h.flow.begin()
        await h.settle { !h.links.isEmpty && !h.link.written.isEmpty }
        h.link.tell(#"{"id":1,"outcome":"rejected"}"#)
        await h.settle { h.flow.phase == .notSignedIn(.rejected) }
        #expect(h.flow.phase == .notSignedIn(.rejected))
        #expect(h.link.ends == 1)
        #expect(h.link.written.count == 1, "connect was sent signed out")

        let none = LinkHarness()
        none.confirmed = true
        none.credential = nil
        await none.flow.begin()
        await none.settle { none.flow.phase == .notSignedIn(nil) }
        #expect(none.flow.phase == .notSignedIn(nil))
        #expect(none.link.written.isEmpty)
    }

    @Test func theSampleConnectsNothingAndStartsNothing() async {
        let h = LinkHarness()
        h.books = .sample
        await h.flow.begin()
        #expect(h.flow.phase == .sample)
        #expect(h.links.isEmpty)
        #expect(ConnectWords.sample.sentence == "The sample's banks are invented, so no bank can be connected to it.")
    }

    @Test func eachEndSaysOnePlainSentenceAndTheNextStep() {
        #expect(ConnectWords.ended(.connected, asks: true).next == .done)
        let unasked = ConnectWords.ended(.connected, asks: false)
        #expect(unasked.next == .settings)
        #expect(unasked.sentence.contains("Settings"))
        #expect(ConnectWords.ended(.connected, asks: false, firstRun: true).next == .done)
        let failed = ConnectWords.ended(.failed(PlaidStop(code: "INSTITUTION_DOWN", request: "a1b2c3")), asks: true)
        #expect(failed.sentence == "Plaid stopped with INSTITUTION_DOWN, so nothing was connected. Its request was a1b2c3.")
        // Hearth's own lock, not Plaid's: said plainly, never as a code of Plaid's.
        let line = #"{"id":2,"outcome":"failed","code":"HEARTH_CLAIM_LOCK","request":null}"#
        guard case .ended(let lock)? = LinkWire.read(Data(line.utf8)) else {
            Issue.record("the lock's failure was not read as an end")
            return
        }
        #expect(lock == .failed(PlaidStop(code: "HEARTH_CLAIM_LOCK")))
        let locked = ConnectWords.ended(lock, asks: true)
        #expect(
            locked.sentence
                == "Hearth could not start a connection because of a file in its own data folder, so nothing reached Plaid or your bank."
        )
        #expect(!locked.sentence.contains("HEARTH_CLAIM_LOCK"))
        #expect(locked.next == .again)
        #expect(ConnectWords.ended(.closed, asks: true).next == .again)
        #expect(ConnectWords.ended(.expired, asks: true).next == .again)
        #expect(ConnectWords.ended(.noKeys, asks: true).sentence.contains("its own Plaid account"))
        for outcome in [LinkOutcome.connected, .closed, .left(PlaidStop()), .failed(PlaidStop()), .expired, .noKeys, .noSlot, .signedOut, .unknown("x")] {
            #expect(!ConnectWords.ended(outcome, asks: false).sentence.contains("\u{2014}"))
        }
    }
}
