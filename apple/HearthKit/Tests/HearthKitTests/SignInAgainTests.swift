import Foundation
import Testing

@testable import HearthKit

private let pinecone = SigningIn(token: "pinecone-token", institution: "Pinecone Card")
private let lakeside = SigningIn(token: "lakeside-token", institution: "Lakeside Bank")

/// The `banks` screen with Pinecone Card wanting a sign-in, a sign-in of it waiting or not, and
/// Lakeside Bank's waiting or not.
private func banks(pineconeWaiting: Bool = false, pineconeWants: Bool = true, lakesideWaiting: Bool = false) -> Banks {
    Banks(
        asking: [], running: false, finishedAt: nil, stopped: nil,
        banks: [
            Bank(
                token: lakeside.token, institution: "Lakeside Bank", syncedAt: nil, needsSignIn: lakesideWaiting,
                signInWaiting: lakesideWaiting, added: nil, trouble: nil),
            Bank(
                token: pinecone.token, institution: "Pinecone Card", syncedAt: nil, needsSignIn: pineconeWants,
                signInWaiting: pineconeWaiting, added: nil, trouble: nil),
        ])
}

@MainActor
struct SignInAgainTests {
    @Test func theBanksScreenTellsEachBanksTokenAndASignInWaiting() throws {
        guard case .ready(let found) = try replyDecoder().decode(Reply<Banks>.self, from: fixture("banks")).answer else {
            Issue.record("the banks fixture was not read")
            return
        }
        // Each bank's `id` as the fixture writes it, read as plain JSON.
        let raw = try JSONSerialization.jsonObject(with: fixture("banks")) as! [String: Any]
        let fixtureTokens = ((raw["answer"] as! [String: Any])["banks"] as! [[String: Any]]).compactMap { $0["id"] as? String }
        #expect(fixtureTokens.count == 2)
        #expect(found.banks.map(\.token) == fixtureTokens)
        #expect(found.banks.map(\.signInWaiting) == [false, false])
        #expect(found.banks.map(\.canSignInAgain) == [false, true])
        #expect(found.bank(token: fixtureTokens[1])?.institution == "Wrenfield Brokerage")
        #expect(found.bank(feeding: "Wn4bYs2HuJ6oDfGi")?.institution == "Wrenfield Brokerage")
        #expect(SigningIn(found.banks[1]) == SigningIn(token: fixtureTokens[1], institution: "Wrenfield Brokerage"))

        // A connection hearth holds no Item of has no token, and an older engine tells neither.
        let older = #"""
            {"state":"ready","asking":[],"running":false,"finished_at":null,"stopped":null,
             "banks":[{"id":null,"institution":"Cedar Card","synced_at":null,"needs_sign_in":true,"added":null,"trouble":null},
                      {"institution":"Northfield Bank","synced_at":null,"needs_sign_in":true,"added":null,"trouble":null}]}
            """#
        guard case .ready(let old) = try decode(older, as: Banks.self) else {
            Issue.record("an older banks screen was not read")
            return
        }
        #expect(old.banks.map(\.token) == [nil, nil])
        #expect(old.banks.allSatisfy { !$0.signInWaiting && !$0.canSignInAgain })
        #expect(SigningIn(old.banks[0]) == nil)
        // Each is still told apart by its institution.
        #expect(old.banks.map(\.id) == ["Cedar Card", "Northfield Bank"])
    }

    @Test func theAppWritesExactlyTheEnginesSignInAgain() throws {
        let line = LinkWire.signInAgain("pinecone-token")
        #expect(line.last == 0x0A)
        let told = try JSONSerialization.jsonObject(with: line) as! [String: Any]
        #expect(told["id"] as? Int == 2)
        #expect(told["act"] as? String == "sign_in_again")
        #expect((told["with"] as? [String: String]) == ["bank": "pinecone-token"])
        #expect(told.count == 3)
        #expect(LinkWire.line(for: .signInAgain(pinecone)) == line)
        #expect(LinkWire.line(for: .connect) == LinkWire.connect)
    }

    @Test func aSignInAgainSendsItsOneActAndEndsConnected() async {
        let h = LinkHarness()
        h.signInConfirmed = true
        h.banks = banks()
        await h.flow.begin(.signInAgain(pinecone))
        #expect(h.flow.act == .signInAgain(pinecone))
        await h.settle { !h.links.isEmpty && !h.link.written.isEmpty }
        h.link.tell(#"{"id":1,"outcome":"signed_in"}"#)
        await h.settle { h.link.written.count == 2 }
        #expect(h.link.written[1]["act"] as? String == "sign_in_again")
        #expect((h.link.written[1]["with"] as? [String: String]) == ["bank": pinecone.token])
        h.link.tell(realOpening)
        await h.settle { if case .opening = h.flow.phase { true } else { false } }
        #expect(h.opened == [URL(string: "https://hosted.plaid.com/link/abc")!])
        h.link.tell(#"{"id":2,"outcome":"connected"}"#)
        await h.ended(.connected)
        #expect(h.connectedBy == [.signInAgain(pinecone)], "the screens were not asked again as for a sign-in")
        #expect(h.link.ends >= 1)
        // The banks were asked again once it ended, so the bank's row says how it stands.
        await h.settle { h.banksAsked >= 2 }
        #expect(h.banksAsked >= 2)
    }

    @Test func theStandInsOneBankIsChosenToSignInAgain() async {
        let h = LinkHarness()
        h.signInConfirmed = true
        h.banks = banks()
        await h.flow.begin(.signInAgain(pinecone))
        await h.settle { !h.links.isEmpty && !h.link.written.isEmpty }
        h.link.tell(#"{"id":1,"outcome":"signed_in"}"#)
        await h.settle { h.link.written.count == 2 }
        h.link.tell(#"{"id":2,"outcome":"opening","resumed":false,"banks":[{"name":"Pinecone Card","id":"ins_pinecone"}]}"#)
        await h.settle { if case .opening = h.flow.phase { true } else { false } }
        #expect(h.opened.isEmpty, "the stand-in opened a browser")
        h.flow.choose("ins_pinecone")
        #expect(h.link.written[2]["choose"] as? String == "ins_pinecone")
        h.link.tell(#"{"id":3,"outcome":"chosen"}"#)
        h.link.tell(#"{"id":2,"outcome":"closed"}"#)
        await h.ended(.closed)
        #expect(h.connections == 0)
    }

    @Test func theFirstSignInAgainSaysWhatItAsksOnceAHouseholdApartFromConnecting() async {
        let h = LinkHarness()
        h.confirmed = true
        h.banks = banks()
        await h.flow.begin(.signInAgain(pinecone))
        #expect(h.flow.phase == .confirming(.signInAgain(pinecone)))
        #expect(h.links.isEmpty, "a process started before the person confirmed")
        #expect(ConnectWords.confirmationTitle(pinecone) == "Sign in to Pinecone Card again?")
        let said = ConnectWords.confirmation(pinecone)
        #expect(said.contains("Pinecone Card"))
        #expect(said.contains("none of your Plaid account's connections"))
        #expect(!said.contains("\u{2014}"))
        h.flow.confirm()
        #expect(h.signInConfirmed)
        #expect(h.links.count == 1)
        h.flow.cancel()
        // After that it is plain, for this bank and any other.
        await h.flow.begin(.signInAgain(lakeside))
        #expect(h.flow.phase == .starting)
        h.flow.cancel()

        // Confirming a sign-in again is not confirming what connecting spends.
        let other = LinkHarness()
        other.signInConfirmed = true
        await other.flow.begin()
        guard case .confirming(.connect) = other.flow.phase else {
            Issue.record("connecting was not confirmed on its own: \(other.flow.phase)")
            return
        }
        other.flow.cancel()
        #expect(!other.confirmed)
    }

    @Test func aWaitingSignInIsFinishedWithoutAskingFirst() async {
        let h = LinkHarness()
        h.banks = banks(pineconeWaiting: true)
        await h.flow.refresh()
        #expect(h.flow.signInWaiting(pinecone))
        #expect(!h.flow.signInWaiting(lakeside))
        #expect(ConnectWords.signInButton(waiting: true) == "Finish Signing In")
        #expect(ConnectWords.signInButton(waiting: false) == "Sign In Again\u{2026}")
        await h.flow.begin(.signInAgain(pinecone))
        #expect(h.flow.phase == .starting, "finishing a sign-in asked what it asks first")
        #expect(h.flow.actWaiting)
        #expect(ConnectWords.again(h.flow.act, waiting: h.flow.actWaiting) == "Finish Signing In")
        await h.settle { !h.link.written.isEmpty }
        h.link.tell(#"{"id":1,"outcome":"signed_in"}"#)
        await h.settle { h.link.written.count == 2 }
        h.link.tell(#"{"id":2,"outcome":"opening","url":"https://hosted.plaid.com/link/abc","resumed":true}"#)
        await h.settle { if case .opening = h.flow.phase { true } else { false } }
        #expect(h.flow.phase == .opening(LinkOpening(url: URL(string: "https://hosted.plaid.com/link/abc"), resumed: true)))
        h.flow.cancel()
        #expect(h.link.ends == 1)
    }

    @Test func eachOutcomeBeforeAnythingOpensEndsIt() async {
        for (word, outcome) in [
            ("busy", LinkOutcome.busy), ("not_needed", .notNeeded), ("missing", .missing), ("no_keys", .noKeys),
        ] {
            let h = LinkHarness()
            h.signInConfirmed = true
            h.banks = banks()
            await h.flow.begin(.signInAgain(pinecone))
            await h.settle { !h.links.isEmpty && !h.link.written.isEmpty }
            h.link.tell(#"{"id":1,"outcome":"signed_in"}"#)
            await h.settle { h.link.written.count == 2 }
            h.link.tell(#"{"id":2,"outcome":"\#(word)"}"#)
            await h.ended(outcome)
            #expect(h.opened.isEmpty)
            #expect(h.connections == 0)
            #expect(h.link.ends >= 1)
        }
    }

    @Test func busySaysWhatElseIsOpenAsTheScreensSayIt() async {
        // Signing in again while a new connection waits.
        let connecting = LinkHarness()
        connecting.signInConfirmed = true
        connecting.banks = banks()
        await connecting.standing.wait(true)
        await connecting.flow.refresh()
        connecting.flow.drawn(.ended(.busy), act: .signInAgain(pinecone))
        #expect(connecting.flow.elsewhere == .connecting)

        // Signing in again while another bank's sign-in waits.
        let other = LinkHarness()
        other.banks = banks(lakesideWaiting: true)
        other.flow.drawn(.ended(.busy), act: .signInAgain(pinecone))
        #expect(other.flow.elsewhere == .signingIn("Lakeside Bank"))
        // Its own waiting sign-in is never what else is open.
        let own = LinkHarness()
        own.banks = banks(pineconeWaiting: true)
        own.flow.drawn(.ended(.busy), act: .signInAgain(pinecone))
        #expect(own.flow.elsewhere == nil)

        // Connecting while a sign-in waits.
        let connect = LinkHarness()
        connect.banks = banks(pineconeWaiting: true)
        connect.flow.drawn(.ended(.busy))
        #expect(connect.flow.elsewhere == .signingIn("Pinecone Card"))

        let busy = ConnectWords.ended(.busy, act: .signInAgain(pinecone), asks: true, elsewhere: .connecting)
        #expect(busy.title == "Another sign-in is still open")
        #expect(
            busy.sentence
                == "A connection you began earlier is still open. Finish it, or wait for it to run out, then sign in to Pinecone Card again. Nothing was asked of Plaid."
        )
        #expect(busy.next == .done)
        let busyConnect = ConnectWords.ended(.busy, asks: true, elsewhere: .signingIn("Pinecone Card"))
        #expect(
            busyConnect.sentence
                == "Signing in to Pinecone Card again, which you began earlier, is still open. Finish it, or wait for it to run out, then connect a bank. Nothing was asked of Plaid."
        )
    }

    @Test func eachEndOfASignInSaysOnePlainSentenceAndTheNextStep() {
        let act = LinkAct.signInAgain(pinecone)
        let asked = ConnectWords.ended(.connected, act: act, asks: true)
        #expect(asked.title == "Pinecone Card is working again")
        #expect(asked.sentence == "You signed in at your bank. Hearth asks it for new transactions now.")
        #expect(asked.next == .done)
        let unasked = ConnectWords.ended(.connected, act: act, asks: false)
        #expect(unasked.sentence.contains("in Settings"))
        #expect(unasked.next == .settings)
        let closed = ConnectWords.ended(.closed, act: act, asks: true)
        #expect(closed.title == "Not signed in")
        #expect(closed.sentence == "Link closed before you signed in, so nothing changed. Pinecone Card still needs you to sign in again.")
        #expect(closed.next == .again)
        let left = ConnectWords.ended(.left(PlaidStop(code: "USER_ABANDONED", request: "a1b2c3")), act: act, asks: true)
        #expect(left.sentence.hasSuffix("Plaid said USER_ABANDONED, request a1b2c3."))
        #expect(left.next == .again)
        let failed = ConnectWords.ended(.failed(PlaidStop(code: "INSTITUTION_DOWN", request: "a1b2c3")), act: act, asks: true)
        #expect(failed.sentence == "Plaid stopped with INSTITUTION_DOWN, so Pinecone Card is not signed in yet. Its request was a1b2c3.")
        let lock = ConnectWords.ended(.failed(PlaidStop(code: ConnectWords.claimLock)), act: act, asks: true)
        #expect(!lock.sentence.contains(ConnectWords.claimLock))
        #expect(ConnectWords.ended(.expired, act: act, asks: true).sentence.hasPrefix("The page expired before you finished signing in."))
        let notNeeded = ConnectWords.ended(.notNeeded, act: act, asks: true)
        #expect(notNeeded.title == "Already signed in")
        #expect(notNeeded.next == .done)
        let missing = ConnectWords.ended(.missing, act: act, asks: true)
        #expect(missing.sentence.hasPrefix("Hearth no longer holds that connection to Pinecone Card"))
        let noKeys = ConnectWords.ended(.noKeys, act: act, asks: true)
        #expect(noKeys.sentence.contains("no longer yours"))
        #expect(noKeys.next == .done)
        #expect(ConnectWords.again(act, waiting: false) == "Try Again")
        #expect(ConnectWords.stopped(waiting: true, act: act).sentence.contains("Finish Signing In"))
        #expect(ConnectWords.notSignedIn(.rejected, act: act).sentence.contains("sign in to your bank again"))
        #expect(ConnectWords.sample(act).sentence == "The sample's banks are invented, so none of them can be signed in to again.")
        #expect(ConnectWords.sample(.connect) == ConnectWords.sample)
        #expect(ConnectWords.standInTitle(act) == "Sign in to Pinecone Card")
        #expect(ConnectWords.browser(resumed: false, act: act).hasPrefix("Pinecone Card's own sign-in is open in your browser."))
        #expect(ConnectWords.starting(act).title == "Opening Pinecone Card's sign-in")
        let every: [LinkOutcome] = [
            .connected, .closed, .left(PlaidStop()), .failed(PlaidStop()), .expired, .noKeys, .noSlot, .signedOut, .busy,
            .notNeeded, .missing, .unknown("x"),
        ]
        for outcome in every {
            for asks in [false, true] {
                #expect(!ConnectWords.ended(outcome, act: act, asks: asks).sentence.contains("\u{2014}"))
                #expect(!ConnectWords.ended(outcome, asks: asks).sentence.contains("\u{2014}"))
            }
        }
        // Connecting is told its new outcomes too, never as a sign-in.
        #expect(ConnectWords.ended(.missing, asks: true).title == "Nothing was connected")
        #expect(ConnectWords.ended(.busy, asks: true).sentence.contains("then connect a bank"))
    }

    @Test func theSampleSignsInNothingAndStartsNothing() async {
        let h = LinkHarness()
        h.books = .sample
        await h.flow.begin(.signInAgain(pinecone))
        #expect(h.flow.phase == .sample)
        #expect(h.flow.act.kind == .signInAgain)
        #expect(h.links.isEmpty)
    }

    @Test func theBanksSayWhoNeedsASignInAndHowToStartIt() {
        let found = banks()
        let notes = found.notes()
        #expect(notes.first == Banks.Note(text: "Pinecone Card needs a sign-in.", needsYou: true, signIn: pinecone))
        // The sample's are invented: nothing to start.
        #expect(found.notes(sample: true).allSatisfy { $0.signIn == nil })
    }
}
