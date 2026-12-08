import XCTest

/// Connecting a bank from the app, as a person does it, on the first run's throwaway household
/// (`-firstRun`, over `hearth demo --bridge --from-zero --dir`), whose banks are hearth's
/// stand-in for Plaid: each click starts `hearth demo --link`, which offers the stand-in's
/// invented banks in the app's own sheet and opens no browser. No call reaches Plaid.
final class ConnectBankTests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    /// The first run's household, its books open on Accounts.
    @MainActor
    private func accounts() -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments += ["-firstRun", "books", "-startScreen", "accounts", "-askAboutLedger", "NO"]
        app.launch()
        return app
    }

    /// From Accounts: the first click says what it spends, once; the stand-in's banks are
    /// offered; one is connected, and with asking off the sheet says its history comes once
    /// asking is on, and leads to Settings, where turning it on brings its accounts in.
    @MainActor
    func testAccountsConnectsABankAndItsAccountsArriveOnceAskingIsOn() {
        let app = accounts()
        let connect = app.buttons["accounts.connect"]
        XCTAssertTrue(connect.waitForExistence(timeout: 90), "Accounts offers no way to connect a bank")
        XCTAssertEqual(connect.label, "Connect a bank")
        connect.click()

        confirm(in: app)
        let juniper = app.buttons["connect.bank.ins_juniper"]
        XCTAssertTrue(juniper.waitForExistence(timeout: 60), "the stand-in's banks were not offered")
        juniper.click()
        waitForTitle("Bank connected", in: app)
        XCTAssertTrue(said(in: app).contains("in Settings"), "connected with asking off said \(said(in: app))")

        app.buttons["connect.settings"].click()
        let transactions = app.descendants(matching: .any)["settings.transactions"].firstMatch
        XCTAssertTrue(transactions.waitForExistence(timeout: 20), "Settings did not open on Banks")
        let card = app.descendants(matching: .any)["settings.bank.Juniper Brokerage"].firstMatch
        XCTAssertTrue(card.waitForExistence(timeout: 30), "the bank connected is not among the connections")
        transactions.click()

        // The engine starts again, approved to ask, and takes the new bank up: its history in.
        let updated = card.staticTexts.matching(NSPredicate(format: "value BEGINSWITH 'Updated' OR label BEGINSWITH 'Updated'"))
        XCTAssertTrue(updated.firstMatch.waitForExistence(timeout: 90), "the new bank was not brought in once asking was on")
        app.typeKey("w", modifierFlags: .command)

        // After the first time, the button is plain: no confirmation, straight to the banks.
        connect.click()
        XCTAssertTrue(juniper.waitForExistence(timeout: 60), "a second connection did not offer the banks")
        XCTAssertFalse(app.buttons["Connect"].exists, "what connecting spends was asked again")
        app.buttons["connect.cancel"].click()
    }

    /// From the first run's Banks step: another bank connected, then the step's own switch,
    /// Settings' "Ask your banks for new transactions", turned on, which starts the engine again
    /// and takes the first run up where it was; Whose then lists the new bank's accounts.
    @MainActor
    func testTheFirstRunConnectsABankAndWhoseListsItsAccounts() {
        let app = XCUIApplication()
        app.launchArguments += ["-firstRun", "connected", "-askAboutLedger", "NO"]
        app.launch()

        let banks = app.descendants(matching: .any).matching(identifier: "firstRun.bank")
        XCTAssertTrue(banks.firstMatch.waitForExistence(timeout: 60), "the banks connected are not listed")
        XCTAssertEqual(banks.count, 2)
        let add = app.buttons["firstRun.connect"]
        XCTAssertEqual(add.label, "Add another bank")
        add.click()
        confirm(in: app)
        let juniper = app.buttons["connect.bank.ins_juniper"]
        XCTAssertTrue(juniper.waitForExistence(timeout: 60), "the stand-in's banks were not offered")
        juniper.click()
        waitForTitle("Bank connected", in: app)
        app.buttons["connect.done"].click()

        // Listed, its accounts not in yet while hearth may not ask.
        let listed = expectation(for: NSPredicate(format: "count == 3"), evaluatedWith: banks)
        wait(for: [listed], timeout: 30)
        let asking = app.descendants(matching: .any)["firstRun.transactions"].firstMatch
        XCTAssertTrue(asking.waitForExistence(timeout: 10), "the banks step does not offer to ask the banks")
        XCTAssertEqual(asking.value as? Int, 0, "asking was on before anyone turned it on")
        asking.click()

        // The engine starts again, approved, and the first run stays on the Banks step.
        let on = expectation(for: NSPredicate(format: "exists == true AND value == 1"), evaluatedWith: asking)
        wait(for: [on], timeout: 90)
        let place = app.descendants(matching: .any)["firstRun.place"].firstMatch
        XCTAssertEqual(place.value as? String ?? place.label, "Step 3 of 6")

        app.buttons["firstRun.continue"].click()
        let rows = app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH 'firstRun.whose.ledger.'"))
        XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 60), "the whose step did not follow")
        // Lakeside's two and Pinecone's one, then Juniper's.
        let all = expectation(for: NSPredicate(format: "count > 3"), evaluatedWith: rows)
        wait(for: [all], timeout: 90)
    }

    /// Cancel while Link is open ends `hearth link`, and leaves its session to be finished: the
    /// button then reads "Finish connecting", and finishing it asks nothing first and sends the
    /// one `connect`, which takes up that session rather than open another, so no connection is
    /// spent twice. Each `hearth demo --link` is a stand-in for Plaid of its own, which cannot
    /// finish a session another began, so the engine says it expired and forgets it, and the
    /// button is plain again.
    @MainActor
    func testACancelledConnectionIsFinishedRatherThanBegunAgain() {
        let app = accounts()
        let connect = app.buttons["accounts.connect"]
        XCTAssertTrue(connect.waitForExistence(timeout: 90))
        connect.click()
        confirm(in: app)
        let juniper = app.buttons["connect.bank.ins_juniper"]
        XCTAssertTrue(juniper.waitForExistence(timeout: 60))
        app.buttons["connect.cancel"].click()
        XCTAssertFalse(app.descendants(matching: .any)["connect.sheet"].firstMatch.waitForExistence(timeout: 2))

        let finish = expectation(for: NSPredicate(format: "label == 'Finish connecting'"), evaluatedWith: connect)
        wait(for: [finish], timeout: 30)
        connect.click()
        waitForTitle("Nothing was connected", in: app)
        XCTAssertFalse(app.buttons["Connect"].exists, "finishing asked what it spends")
        XCTAssertTrue(said(in: app).contains("expired"), "finishing said \(said(in: app))")
        app.buttons["connect.done"].click()
        let plain = expectation(for: NSPredicate(format: "label == 'Connect a bank'"), evaluatedWith: connect)
        wait(for: [plain], timeout: 30)
    }

    /// Closing Link without choosing a bank is told as nothing connected, with Try Again; a
    /// household with no Plaid account is refused before anything opens, saying where keys go.
    @MainActor
    func testClosingLinkAndHavingNoKeysAreSaidPlainly() {
        let app = accounts()
        let connect = app.buttons["accounts.connect"]
        XCTAssertTrue(connect.waitForExistence(timeout: 90))
        connect.click()
        confirm(in: app)
        let close = app.buttons["connect.closeLink"]
        XCTAssertTrue(close.waitForExistence(timeout: 60))
        close.click()
        waitForTitle("Nothing was connected", in: app)
        XCTAssertTrue(said(in: app).contains("no connection was used"), "closed said \(said(in: app))")
        XCTAssertTrue(app.buttons["connect.again"].exists, "closed offers no way to try again")
        app.buttons["connect.done"].click()
        app.terminate()

        // A first run whose keys were skipped, through to its books.
        let unkeyed = XCUIApplication()
        unkeyed.launchArguments += ["-firstRun", "banks", "-startScreen", "accounts", "-askAboutLedger", "NO"]
        unkeyed.launch()
        let next = unkeyed.buttons["firstRun.continue"]
        XCTAssertTrue(unkeyed.textFields["firstRun.clientID"].waitForExistence(timeout: 60))
        // Skipped, then Whose, the categories and the closing step, each on.
        for step in ["Step 4 of 6", "Step 5 of 6", "Step 6 of 6"] {
            next.click()
            let place = unkeyed.descendants(matching: .any)["firstRun.place"].firstMatch
            let reached = expectation(for: NSPredicate(format: "value == %@ OR label == %@", step, step), evaluatedWith: place)
            wait(for: [reached], timeout: 60)
            if step == "Step 5 of 6" {
                XCTAssertTrue(unkeyed.buttons["starters.way.simple"].waitForExistence(timeout: 60))
            }
        }
        let enabled = expectation(for: NSPredicate(format: "isEnabled == true"), evaluatedWith: next)
        wait(for: [enabled], timeout: 60)
        next.click()
        let connectUnkeyed = unkeyed.buttons["accounts.connect"]
        XCTAssertTrue(connectUnkeyed.waitForExistence(timeout: 60), "Accounts offers no way to connect a bank")
        connectUnkeyed.click()
        waitForTitle("No Plaid account yet", in: unkeyed)
        XCTAssertTrue(said(in: unkeyed).contains("its own Plaid account"), "no keys said \(said(in: unkeyed))")
        unkeyed.buttons["connect.done"].click()
    }

    /// The seeded sample's banks are invented, and no bank can be connected to it: one
    /// sentence, and nothing runs.
    @MainActor
    func testTheSampleSaysNoBankCanBeConnectedToIt() {
        let app = XCUIApplication()
        app.launchArguments += [
            "-openBooks", "sample", "-startScreen", "accounts", "-askAboutLedger", "NO", "-sampleAsOf", "2026-11-20",
        ]
        app.launch()
        let connect = app.buttons["accounts.connect"]
        XCTAssertTrue(connect.waitForExistence(timeout: 60))
        connect.click()
        waitForTitle("Not in the sample", in: app)
        XCTAssertEqual(said(in: app), "The sample's banks are invented, so no bank can be connected to it.")
        app.buttons["connect.done"].click()
    }

    /// The first click's confirmation, said in the engine's figures, confirmed.
    @MainActor
    private func confirm(in app: XCUIApplication) {
        let yes = app.buttons["Connect"]
        XCTAssertTrue(yes.waitForExistence(timeout: 30), "the first click did not say what it spends")
        let message = app.staticTexts.matching(
            NSPredicate(
                format: "value BEGINSWITH 'Connecting a bank uses one of' OR label BEGINSWITH 'Connecting a bank uses one of'")
        ).firstMatch
        XCTAssertTrue(message.exists, "the confirmation does not say what connecting spends")
        yes.click()
    }

    @MainActor
    private func waitForTitle(_ title: String, in app: XCUIApplication) {
        let heading = app.staticTexts["connect.title"]
        let said = expectation(for: NSPredicate(format: "value == %@ OR label == %@", title, title), evaluatedWith: heading)
        wait(for: [said], timeout: 60)
    }

    @MainActor
    private func said(in app: XCUIApplication) -> String {
        let said = app.staticTexts["connect.said"]
        return said.value as? String ?? said.label
    }
}
