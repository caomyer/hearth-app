import XCTest

/// A first run as a person meets it, on the sample's throwaway household (`-firstRun`, over
/// `hearth demo --bridge --from-zero`), whose banks are hearth's stand-in for Plaid: nothing of
/// this Mac's is founded, and every name and key typed is invented.
final class FirstRunTests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    /// The welcome leads to the household step; a password the engine refuses is said in its
    /// words beside the field, which is cleared; the household is founded with a partner, the
    /// Plaid account's keys are saved, and the books open on the household founded.
    @MainActor
    func testAFirstRunFoundsAHouseholdSavesItsKeysAndOpensItsBooks() {
        let app = XCUIApplication()
        app.launchArguments += ["-firstRun", "welcome", "-askAboutLedger", "NO"]
        app.launch()

        let banks = app.buttons["firstRun.choice.banks"]
        XCTAssertTrue(banks.waitForExistence(timeout: 30), "the first run did not open on its welcome")
        XCTAssertTrue(app.buttons["start.sample"].exists, "the welcome offers no sample")
        banks.click()
        let next = app.buttons["firstRun.continue"]
        next.click()

        let name = app.textFields["firstRun.name"]
        XCTAssertTrue(name.waitForExistence(timeout: 10), "the household step did not follow")
        type("Avery Quill", into: name)
        type("avery", into: app.textFields["firstRun.username"])
        let password = app.secureTextFields["firstRun.password"]
        type("short", into: password)
        next.click()

        let refused = app.staticTexts["firstRun.refused.password"]
        XCTAssertTrue(refused.waitForExistence(timeout: 30), "a short password was not refused")
        XCTAssertEqual(refused.value as? String ?? refused.label, "Use at least 12 characters.")
        XCTAssertEqual(password.value as? String ?? "", "", "the password refused was kept in its field")

        type("an invented passphrase", into: password)
        app.buttons["firstRun.partner.now"].click()
        type("Blake Fenn", into: app.textFields["firstRun.partnerName"])
        type("blake", into: app.textFields["firstRun.partnerUsername"])
        next.click()

        let clientID = app.textFields["firstRun.clientID"]
        XCTAssertTrue(clientID.waitForExistence(timeout: 30), "the banks step did not follow the founding")
        type("demo-invented-id", into: clientID)
        type("demo-invented-secret", into: app.secureTextFields["firstRun.secret"])
        next.click()

        let saved = app.descendants(matching: .any)["firstRun.keysSaved"].firstMatch
        XCTAssertTrue(saved.waitForExistence(timeout: 30), "the keys were not said to be saved")
        // Back to the household step: founded, with its partner, and no way back past it.
        app.buttons["firstRun.back"].click()
        let partner = app.descendants(matching: .any)["firstRun.partner.added"].firstMatch
        XCTAssertTrue(partner.waitForExistence(timeout: 10), "the partner added is not shown")
        XCTAssertFalse(app.buttons["firstRun.back"].isEnabled, "Back leads past a household founded")
        next.click()
        XCTAssertTrue(saved.waitForExistence(timeout: 10))
        next.click()

        let sidebar = app.descendants(matching: .any)["sidebar.transactions"].firstMatch
        XCTAssertTrue(sidebar.waitForExistence(timeout: 60), "the books of the household founded did not open")
        XCTAssertFalse(app.descendants(matching: .any)["firstRun"].firstMatch.exists)
    }

    @MainActor
    private func type(_ text: String, into field: XCUIElement) {
        field.click()
        field.typeText(text)
    }
}
