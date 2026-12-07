import XCTest

/// Review's rows the sample has none of, on the household `tests.native.unusual` writes: each
/// decided as a person would decide it, and taken back, so the household is as it was for the
/// next test. Skipped where no such household was made for the run.
final class UnusualRowsTests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    /// A count that disagrees with the books is confirmed with Return, and Undo puts it back.
    @MainActor
    func testACountsDifferenceIsConfirmedAndTakenBack() throws {
        let app = try household(on: "review:row:Difference with your count")
        waitFor(app.staticTexts["review.payee"], toSay: "Your count of Zq Cash jar")
        try decideAndTakeBack(app) { app.typeKey(.return, modifierFlags: []) }
    }

    /// The imported ledger's difference with the bank is confirmed with Return, and taken back.
    @MainActor
    func testACarriedAccountsDifferenceIsConfirmedAndTakenBack() throws {
        let app = try household(on: "review:row:The imported ledger")
        // Titled by who disagrees, as the mock titles it.
        waitFor(app.staticTexts["review.payee"], toSay: "Your ledger and Zq Carry Bank")
        try decideAndTakeBack(app) { app.typeKey(.return, modifierFlags: []) }
    }

    /// A card payment like ones answered before offers that answer first: Return moves it there.
    @MainActor
    func testACardPaymentIsMovedWhereItsLikeWent() throws {
        let app = try household(on: "review:row:Payment to Zq Pipit")
        let learned = app.buttons["review.elsewhere.1"]
        XCTAssertTrue(learned.waitForExistence(timeout: 30), "the payment does not ask where it went")
        XCTAssertTrue(learned.label.contains("Zq Pipit store card"), "\(learned.label) is not what was learned")
        try decideAndTakeBack(app) { app.typeKey(.return, modifierFlags: []) }
    }

    /// A joint row the other owner left says so, with their note, and is still decided here.
    @MainActor
    func testARowLeftByTheOtherOwnerSaysSoAndIsDecidedHere() throws {
        let app = try household(on: "review:row:Zq Hardware Ibis")
        let joint = app.staticTexts["review.joint"]
        XCTAssertTrue(joint.waitForExistence(timeout: 30), "the row says nothing of its owners")
        XCTAssertTrue(text(of: joint).hasPrefix("Blake left this for you"), "\(text(of: joint)) does not say who left it")
        XCTAssertTrue(text(of: joint).contains("Zq yours, the hardware run"), "the note is not said")
        try decideAndTakeBack(app) {
            // Booked as the card's other row was, chosen from the search C opens.
            app.typeKey("c", modifierFlags: [])
            XCTAssertTrue(app.textFields["review.search"].waitForExistence(timeout: 10), "C did not open the search")
            app.typeText("Home")
            XCTAssertTrue(
                app.descendants(matching: .any)["review.option.Home"].firstMatch.waitForExistence(timeout: 10),
                "what the card's other row was booked as is not offered")
            app.typeKey(.return, modifierFlags: [])
        }
    }

    /// A row the other owner decided after it was shown: nothing of the person's is kept, it is
    /// shown as it is now, and Return goes on without deciding anything.
    @MainActor
    func testARowDecidedUnderThePersonKeepsNothingOfTheirs() throws {
        let app = try household(on: "review", state: "changed:Zq Hardware Heron")
        let changed = app.descendants(matching: .any)["review.changed"].firstMatch
        XCTAssertTrue(changed.waitForExistence(timeout: 30), "the row decided meanwhile is not said to be")
        // Who decided it is said once the row's history is in, which names them.
        let named = expectation(
            for: NSPredicate(format: "label BEGINSWITH %@", "Blake decided this since Hearth showed it"), evaluatedWith: changed)
        wait(for: [named], timeout: 30)
        let progress = app.descendants(matching: .any)["review.progress"].firstMatch
        let waiting = try XCTUnwrap(count(in: progress.label))
        app.typeKey(.return, modifierFlags: [])
        let payee = app.staticTexts["review.payee"]
        let moved = expectation(
            for: NSPredicate(format: "label != %@", "Zq Hardware Heron"), evaluatedWith: payee)
        wait(for: [moved], timeout: 30)
        XCTAssertFalse(changed.exists, "the row decided meanwhile is still in front")
        XCTAssertEqual(count(in: progress.label), waiting, "going on decided something")
    }

    /// What hearth learned of a merchant is forgotten, once it is said what that does, and
    /// listed as forgotten once the books are worked out again; Undo learns it back.
    @MainActor
    func testARuleIsForgottenAndLearnedBack() throws {
        let app = try household(on: "categories:Home")
        let forget = app.buttons["categories.inspector.forget"].firstMatch
        XCTAssertTrue(forget.waitForExistence(timeout: 60), "Home's rule offers no Forget")
        // Scrolled to, as a person scrolls the inspector in a window too short to show it.
        let scroll = app.scrollViews["inspector.scroll"].firstMatch
        var step: CGFloat = -80
        for _ in 0..<12 where !forget.isHittable {
            let before = forget.frame.minY
            scroll.scroll(byDeltaX: 0, deltaY: step)
            if forget.frame.minY > before { step = -step }
        }
        forget.click()
        // Before the first forget on this Mac, what it does, said once.
        let confirm = app.buttons["categories.inspector.forgetConfirm"]
        if confirm.waitForExistence(timeout: 5) {
            XCTAssertTrue(app.staticTexts["categories.inspector.forgetExplained"].exists, "the forget was not explained")
            confirm.click()
        }
        let undo = app.buttons["categories.forgotten.undo"].firstMatch
        XCTAssertTrue(undo.waitForExistence(timeout: 90), "the forgotten rule was not listed once the books were worked out")
        undo.click()
        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: undo)
        wait(for: [gone], timeout: 90)
        XCTAssertTrue(forget.waitForExistence(timeout: 90), "Undo did not learn the rule back")
    }

    // MARK: Helpers

    /// The household opened as Avery on `screen`, with a debug `state` of Review, if one was made.
    @MainActor
    private func household(on screen: String, state: String? = nil) throws -> XCUIApplication {
        guard let folder = ProcessInfo.processInfo.environment["HEARTH_UNUSUAL_DATA_DIR"] else {
            throw XCTSkip("no household of unusual rows was made for this run")
        }
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = folder
        // The invented password `tests.conftest.password_of` gives Avery.
        app.launchEnvironment["HEARTH_SIGN_IN_PASSWORD"] = "avery-invented-passphrase"
        app.launchArguments += ["-askAboutLedger", "NO", "-openBooks", "own", "-signInAs", "avery"]
        app.launchArguments += ["-startScreen", screen]
        if let state { app.launchArguments += ["-reviewState", state] }
        app.launch()
        return app
    }

    /// `decide` takes the row in front out of what waits; Undo puts it back.
    @MainActor
    private func decideAndTakeBack(_ app: XCUIApplication, _ decide: () -> Void) throws {
        let progress = app.descendants(matching: .any)["review.progress"].firstMatch
        XCTAssertTrue(progress.waitForExistence(timeout: 30), "Review did not open")
        let waiting = try XCTUnwrap(count(in: progress.label))
        decide()
        waitFor(progress, toBegin: "\(waiting - 1) waiting")
        app.typeKey("z", modifierFlags: .command)
        waitFor(progress, toBegin: "\(waiting) waiting")
        waitFor(app.staticTexts["review.notice"], toSay: "Taken back. That transaction is waiting for review again.")
    }

    private func count(in text: String) -> Int? {
        text.firstMatch(of: /\d[\d,]*/).flatMap { Int($0.output.replacingOccurrences(of: ",", with: "")) }
    }

    @MainActor
    private func text(of element: XCUIElement) -> String {
        if let value = element.value as? String, !value.isEmpty { return value }
        return element.label
    }

    @MainActor
    private func waitFor(_ element: XCUIElement, toSay words: String, timeout: TimeInterval = 30) {
        let said = expectation(for: NSPredicate(format: "value == %@ OR label == %@", words, words), evaluatedWith: element)
        wait(for: [said], timeout: timeout)
    }

    @MainActor
    private func waitFor(_ element: XCUIElement, toBegin words: String, timeout: TimeInterval = 30) {
        let said = expectation(for: NSPredicate(format: "label BEGINSWITH %@", words + ","), evaluatedWith: element)
        wait(for: [said], timeout: timeout)
    }
}
