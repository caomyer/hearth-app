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
    /// Plaid account's keys are saved; with no bank connected, the whose step has nothing to ask,
    /// the categories start from a set, and the closing step leads to Home.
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
        // No bank is connected yet: the step offers to connect one, and goes on without.
        let connect = app.buttons["firstRun.connect"]
        XCTAssertTrue(connect.waitForExistence(timeout: 30), "the banks step offers no way to connect a bank")
        XCTAssertEqual(connect.label, "Connect a bank")
        next.click()

        // Whose: nothing waits to be said, so it goes on.
        let none = app.descendants(matching: .any)["firstRun.whose.none"].firstMatch
        XCTAssertTrue(none.waitForExistence(timeout: 60), "the whose step did not follow the banks")
        next.click()

        // The categories start from the set picked, here the second.
        let detailed = app.buttons["starters.way.detailed"]
        XCTAssertTrue(detailed.waitForExistence(timeout: 60), "the categories step did not follow")
        detailed.click()
        next.click()

        let ready = app.descendants(matching: .any)["firstRun.ready.said"].firstMatch
        XCTAssertTrue(ready.waitForExistence(timeout: 60), "the closing step did not follow the categories")
        XCTAssertEqual(next.label, "Go to Home")
        // Back to the categories: started, and nothing may be picked again.
        app.buttons["firstRun.back"].click()
        XCTAssertTrue(detailed.waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["starters.way.simple"].isEnabled, "a way may be picked after the categories started")
        next.click()
        XCTAssertTrue(ready.waitForExistence(timeout: 30))
        next.click()

        let sidebar = app.descendants(matching: .any)["sidebar.transactions"].firstMatch
        XCTAssertTrue(sidebar.waitForExistence(timeout: 60), "the books of the household founded did not open")
        XCTAssertFalse(app.descendants(matching: .any)["firstRun"].firstMatch.exists)
        // Quit, so the sample's engine, which ends with the app's input, goes with it.
        app.terminate()
    }

    /// With the founder's invented banks connected: the banks step lists them; a ledger name the
    /// books cannot keep is refused in the engine's words under that account's field and nothing
    /// is said; one another account was proposed is refused under both; once put right, the accounts are said whose, one of them joint; the categories
    /// start; the closing step counts what waits, and leads to Review.
    @MainActor
    func testWhoseEachAccountIsIsSaidAndTheBooksOpenOnReview() {
        let app = XCUIApplication()
        app.launchArguments += ["-firstRun", "connected", "-askAboutLedger", "NO"]
        app.launch()

        let bank = app.descendants(matching: .any)["firstRun.bank"].firstMatch
        XCTAssertTrue(bank.waitForExistence(timeout: 60), "the banks connected are not listed")
        XCTAssertEqual(app.descendants(matching: .any).matching(identifier: "firstRun.bank").count, 2)
        let next = app.buttons["firstRun.continue"]
        next.click()

        let rows = app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH 'firstRun.whose.ledger.'"))
        XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 60), "the whose step did not follow")
        XCTAssertEqual(rows.count, 3)
        let ledger = rows.element(boundBy: 1)
        let account = String(ledger.identifier.dropFirst("firstRun.whose.ledger.".count))
        ledger.click()
        ledger.typeKey("a", modifierFlags: .command)
        ledger.typeText("Assets:Lakeside savings")
        next.click()

        let refused = app.staticTexts["firstRun.refused.ledger.\(account)"]
        XCTAssertTrue(refused.waitForExistence(timeout: 30), "the ledger name was not refused beside its field")
        XCTAssertTrue((refused.value as? String ?? refused.label).hasPrefix("Use names joined by colons"))
        XCTAssertEqual(rows.count, 3, "a refused claim said some account's owners")

        // The first account's ledger name, given to this one too: refused under both, the one
        // just typed among them.
        let first = rows.element(boundBy: 0)
        let firstAccount = String(first.identifier.dropFirst("firstRun.whose.ledger.".count))
        ledger.click()
        ledger.typeKey("a", modifierFlags: .command)
        ledger.typeText(first.value as? String ?? "")
        next.click()
        let twice = "Another account on this page goes here too, or inside or above it. Each needs its own."
        let alsoRefused = app.staticTexts["firstRun.refused.ledger.\(firstAccount)"]
        XCTAssertTrue(alsoRefused.waitForExistence(timeout: 30), "the account whose name it took was not told so")
        XCTAssertEqual(alsoRefused.value as? String ?? alsoRefused.label, twice)
        XCTAssertTrue(refused.exists, "a ledger name given twice was not refused where it was typed")
        XCTAssertEqual(refused.value as? String ?? refused.label, twice)

        ledger.click()
        ledger.typeKey("a", modifierFlags: .command)
        ledger.typeText("Assets:Joint:LakesideSavings")
        app.buttons["firstRun.whose.owners.\(account).\(jointKey(app, account))"].click()
        next.click()

        let simple = app.buttons["starters.way.simple"]
        XCTAssertTrue(simple.waitForExistence(timeout: 60), "the categories step did not follow the claim")
        XCTAssertFalse(refused.exists)
        // Back: the accounts are said, and whose each is shown as the engine words it.
        app.buttons["firstRun.back"].click()
        let owners = app.staticTexts["firstRun.whose.owners.\(account)"]
        XCTAssertTrue(owners.waitForExistence(timeout: 30))
        XCTAssertEqual(owners.value as? String ?? owners.label, "Joint with Blake Fenn")
        next.click()
        XCTAssertTrue(simple.waitForExistence(timeout: 30))
        next.click()

        let waiting = app.descendants(matching: .any)["firstRun.ready.total"].firstMatch
        XCTAssertTrue(waiting.waitForExistence(timeout: 60), "the closing step counts nothing")
        XCTAssertEqual(next.label, "Review them now")
        XCTAssertTrue(app.buttons["firstRun.home"].exists, "Home is not offered beside Review")
        next.click()

        let payee = app.staticTexts["review.payee"]
        XCTAssertTrue(payee.waitForExistence(timeout: 60), "the books did not open on Review")
        XCTAssertFalse(app.descendants(matching: .any)["firstRun"].firstMatch.exists)
        // Quit, so the sample's engine, which ends with the app's input, goes with it.
        app.terminate()
    }

    /// The key of the choice the whose step offers `account` that is not its first, the joint one.
    @MainActor
    private func jointKey(_ app: XCUIApplication, _ account: String) -> String {
        let prefix = "firstRun.whose.owners.\(account)."
        let choices = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", prefix))
        return String(choices.element(boundBy: 1).identifier.dropFirst(prefix.count))
    }

    @MainActor
    private func type(_ text: String, into field: XCUIElement) {
        field.click()
        field.typeText(text)
    }
}
