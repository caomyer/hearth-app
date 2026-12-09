import XCTest

/// Signing in to a bank again from the app, as a person does it, on the first run's throwaway
/// household whose last invented bank, Pinecone Card, wants its member to sign in again
/// (`-firstRun books -needsSignIn YES`, over `hearth demo --bridge --from-zero --connected
/// --needs-sign-in --dir`): each click starts `hearth demo --link`, whose stand-in for Plaid
/// offers that one bank in the app's own sheet and opens no browser. No call reaches Plaid.
final class SignInAgainTests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    @MainActor
    private func launch(_ screen: String) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments += [
            "-firstRun", "books", "-needsSignIn", "YES", "-startScreen", screen, "-askAboutLedger", "NO",
        ]
        app.launch()
        return app
    }

    /// From the bank's row in Settings, Banks: the first click says what it asks of Plaid, the
    /// stand-in's one bank is offered, and signing in there leaves it working again, its row
    /// no longer asking for a sign-in, and with asking off the sheet says its new transactions
    /// come once asking is on.
    @MainActor
    func testABankIsSignedInAgainFromItsRowInSettings() {
        let app = launch("settings:banks")
        let card = app.descendants(matching: .any)["settings.bank.Pinecone Card"].firstMatch
        XCTAssertTrue(card.waitForExistence(timeout: 90), "the bank that wants a sign-in is not among the connections")
        let needed = card.descendants(matching: .any)["settings.bank.signInNeeded"].firstMatch
        XCTAssertTrue(needed.waitForExistence(timeout: 30), "its row does not say it needs a sign-in")
        let signIn = card.buttons["settings.signIn"]
        XCTAssertTrue(signIn.exists, "its row offers no way to sign in again")
        XCTAssertEqual(signIn.label, "Sign In Again\u{2026}")
        // Only the bank that wants it offers it.
        let lakeside = app.descendants(matching: .any)["settings.bank.Lakeside Bank"].firstMatch
        XCTAssertFalse(lakeside.buttons["settings.signIn"].exists, "a working bank offers a sign-in")
        signIn.click()

        confirm(in: app)
        let pinecone = app.buttons["connect.bank.ins_pinecone"]
        XCTAssertTrue(pinecone.waitForExistence(timeout: 60), "the stand-in's bank was not offered")
        XCTAssertEqual(title(in: app), "Sign in to Pinecone Card")
        pinecone.click()
        waitForTitle("Pinecone Card is working again", in: app)
        XCTAssertTrue(said(in: app).contains("in Settings"), "signed in with asking off said \(said(in: app))")
        app.buttons["connect.done"].click()

        // The screens asked again: its row no longer asks for a sign-in.
        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: signIn)
        wait(for: [gone], timeout: 60)
        XCTAssertFalse(needed.exists, "its row still says it needs a sign-in")
    }

    /// From Home's Needs you: closing Link without signing in says the bank still needs the
    /// person, with Try Again, which asks nothing first the second time; Cancel while Link is
    /// open leaves that sign-in to finish, so the line's button reads "Finish Signing In", and
    /// finishing it asks nothing either. Each `hearth demo --link` is a stand-in for Plaid of its
    /// own, which cannot finish a session another began, so the engine says it expired and
    /// forgets it, and the button reads "Sign In Again…" again.
    @MainActor
    func testClosingLinkLeavesTheBankToSignInToAndACancelledOneIsFinished() {
        let app = launch("home")
        let line = app.staticTexts.matching(identifier: "overview.bank").firstMatch
        XCTAssertTrue(line.waitForExistence(timeout: 90), "Home does not say a bank needs the person")
        XCTAssertEqual(line.value as? String ?? line.label, "Pinecone Card needs a sign-in")
        let signIn = app.buttons["overview.bank.signIn"]
        XCTAssertTrue(signIn.waitForExistence(timeout: 30), "Home's line offers no way to sign in again")
        XCTAssertEqual(signIn.label, "Sign In Again\u{2026}")
        signIn.click()

        confirm(in: app)
        let close = app.buttons["connect.closeLink"]
        XCTAssertTrue(close.waitForExistence(timeout: 60), "the stand-in's bank was not offered")
        close.click()
        waitForTitle("Not signed in", in: app)
        XCTAssertTrue(said(in: app).hasSuffix("Pinecone Card still needs you to sign in again."), "closed said \(said(in: app))")
        let again = app.buttons["connect.again"]
        XCTAssertEqual(again.label, "Try Again")
        again.click()

        // The second time asks nothing first: straight to the bank.
        let pinecone = app.buttons["connect.bank.ins_pinecone"]
        XCTAssertTrue(pinecone.waitForExistence(timeout: 60), "trying again did not offer the bank")
        XCTAssertFalse(app.buttons["Sign In Again"].exists, "what signing in asks was asked again")
        app.buttons["connect.cancel"].click()
        XCTAssertFalse(app.descendants(matching: .any)["connect.sheet"].firstMatch.waitForExistence(timeout: 2))

        let finish = expectation(for: NSPredicate(format: "label == 'Finish Signing In'"), evaluatedWith: signIn)
        wait(for: [finish], timeout: 30)
        signIn.click()
        waitForTitle("Not signed in", in: app)
        XCTAssertFalse(app.buttons["Sign In Again"].exists, "finishing asked what it asks")
        XCTAssertTrue(said(in: app).contains("expired"), "finishing said \(said(in: app))")
        app.buttons["connect.done"].click()
        let plain = expectation(for: NSPredicate(format: "label == 'Sign In Again\u{2026}'"), evaluatedWith: signIn)
        wait(for: [plain], timeout: 30)
    }

    /// The first click's confirmation, said for the bank, confirmed.
    @MainActor
    private func confirm(in app: XCUIApplication) {
        let yes = app.buttons["Sign In Again"]
        XCTAssertTrue(yes.waitForExistence(timeout: 30), "the first click did not say what it asks")
        let message = app.staticTexts.matching(
            NSPredicate(
                format: "value BEGINSWITH 'Hearth asks Plaid to open Pinecone Card' OR label BEGINSWITH 'Hearth asks Plaid to open Pinecone Card'")
        ).firstMatch
        XCTAssertTrue(message.exists, "the confirmation does not say what signing in again asks")
        yes.click()
    }

    @MainActor
    private func waitForTitle(_ title: String, in app: XCUIApplication) {
        let heading = app.staticTexts["connect.title"]
        let said = expectation(for: NSPredicate(format: "value == %@ OR label == %@", title, title), evaluatedWith: heading)
        wait(for: [said], timeout: 60)
    }

    @MainActor
    private func title(in app: XCUIApplication) -> String {
        let heading = app.staticTexts["connect.title"]
        return heading.value as? String ?? heading.label
    }

    @MainActor
    private func said(in app: XCUIApplication) -> String {
        let said = app.staticTexts["connect.said"]
        return said.value as? String ?? said.label
    }
}
