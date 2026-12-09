import XCTest

/// After the first run, as a person does it, on its throwaway household (`-firstRun books`, over
/// `hearth demo --bridge --from-zero --dir`), whose banks are hearth's stand-in for Plaid: a
/// Plaid account's keys entered in Settings, a bank connected and whose its accounts are said in
/// the same sheet, and accounts a bank brought in later said whose from Accounts' line. No call
/// reaches Plaid; the keys are the stand-in's invented ones.
final class AfterConnectTests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    /// A household whose keys were skipped: connecting says there is no Plaid account and leads
    /// to Settings, where the keys are entered, the secret in a secure field and both gone once
    /// saved; with hearth allowed to ask, a bank connected asks whose its accounts are next, in
    /// the same sheet, and they are then on Accounts with their balances.
    @MainActor
    func testKeysEnteredInSettingsThenABankConnectedIsSaidWhoseAndItsBalancesShow() {
        let app = XCUIApplication()
        app.launchArguments += ["-firstRun", "books:unkeyed", "-startScreen", "accounts", "-askAboutLedger", "NO"]
        app.launch()
        let connect = app.buttons["accounts.connect"]
        XCTAssertTrue(connect.waitForExistence(timeout: 120), "Accounts offers no way to connect a bank")
        connect.click()
        waitForTitle("No Plaid account yet", in: app)
        XCTAssertTrue(said(in: app).contains("in Settings"), "no keys said \(said(in: app))")
        app.buttons["connect.keys"].click()

        // Settings, Banks, with the form open.
        let clientID = app.textFields["settings.plaid.clientID"]
        XCTAssertTrue(clientID.waitForExistence(timeout: 30), "the no-keys button did not open the keys' form")
        clientID.click()
        clientID.typeText("demo-invented-id")
        let secret = app.secureTextFields["settings.plaid.secret"]
        XCTAssertTrue(secret.exists, "the secret is not typed into a secure field")
        secret.click()
        secret.typeText("demo-invented-secret")
        app.buttons["settings.plaid.save"].click()
        let own = app.descendants(matching: .any)["settings.plaid.own"].firstMatch
        XCTAssertTrue(own.waitForExistence(timeout: 30), "the Plaid account entered is not said")
        let entered = own.staticTexts.matching(NSPredicate(format: "label CONTAINS 'entered by Avery Quill' OR value CONTAINS 'entered by Avery Quill'"))
        XCTAssertTrue(entered.firstMatch.exists, "the account does not say who entered it")
        XCTAssertFalse(app.secureTextFields["settings.plaid.secret"].exists, "the form stayed open with the keys in it")

        // Asking the banks allowed, above the Plaid account, the pane scrolled back up to it:
        // the engine starts again, approved for it.
        let transactions = app.descendants(matching: .any)["settings.transactions"].firstMatch
        XCTAssertTrue(transactions.waitForExistence(timeout: 10))
        app.scrollViews.containing(.any, identifier: "settings.transactions").firstMatch.scroll(byDeltaX: 0, deltaY: 2000)
        let hittable = expectation(for: NSPredicate(format: "isHittable == true"), evaluatedWith: transactions)
        wait(for: [hittable], timeout: 10)
        transactions.click()
        let on = expectation(for: NSPredicate(format: "exists == true AND value == 1"), evaluatedWith: transactions)
        wait(for: [on], timeout: 90)
        app.typeKey("w", modifierFlags: .command)

        XCTAssertTrue(connect.waitForExistence(timeout: 90))
        let enabled = expectation(for: NSPredicate(format: "isEnabled == true"), evaluatedWith: connect)
        wait(for: [enabled], timeout: 90)
        connect.click()
        confirm(in: app)
        let lakeside = app.buttons["connect.bank.ins_lakeside"]
        XCTAssertTrue(lakeside.waitForExistence(timeout: 60), "the stand-in's banks were not offered")
        lakeside.click()

        // Whose its accounts are follows on, in the same sheet, once the bridge has them.
        let save = app.buttons["claim.save"]
        XCTAssertTrue(save.waitForExistence(timeout: 150), "whose the new bank's accounts are was not asked")
        XCTAssertTrue(app.descendants(matching: .any)["connect.sheet"].firstMatch.exists, "it was not asked in the same sheet")
        let ledgers = app.textFields.matching(NSPredicate(format: "identifier BEGINSWITH 'claim.whose.ledger.'"))
        XCTAssertEqual(ledgers.count, 2, "Lakeside's two accounts are not both asked about")
        save.click()

        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: app.descendants(matching: .any)["connect.sheet"].firstMatch)
        wait(for: [gone], timeout: 30)
        let rows = app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH 'accounts.row.'"))
        let listed = expectation(for: NSPredicate(format: "count >= 2"), evaluatedWith: rows)
        wait(for: [listed], timeout: 90)
        let balance = app.staticTexts.matching(NSPredicate(format: "label CONTAINS '2,410.55' OR value CONTAINS '2,410.55'"))
        XCTAssertTrue(balance.firstMatch.waitForExistence(timeout: 60), "the checking account's balance is not shown")
        XCTAssertFalse(app.descendants(matching: .any)["accounts.unclaimed"].firstMatch.exists, "Accounts still says some are nobody's")
    }

    /// A bank connected while hearth may not ask brings its accounts in once asking is allowed,
    /// which starts the engine again: the books open to find them nobody's, and Accounts says
    /// so in one quiet line, never a sheet of its own. Its button asks whose they are; a ledger
    /// name the books cannot keep is refused under its field, and nothing is written, until it
    /// is put right.
    @MainActor
    func testAccountsSaysWhoseABanksAccountsAreOnceTheyArriveAndARefusedLedgerNameIsSaidUnderIt() {
        let app = XCUIApplication()
        app.launchArguments += ["-firstRun", "books", "-startScreen", "accounts", "-askAboutLedger", "NO"]
        app.launch()
        let connect = app.buttons["accounts.connect"]
        XCTAssertTrue(connect.waitForExistence(timeout: 120), "Accounts offers no way to connect a bank")
        connect.click()
        confirm(in: app)
        let juniper = app.buttons["connect.bank.ins_juniper"]
        XCTAssertTrue(juniper.waitForExistence(timeout: 60), "the stand-in's banks were not offered")
        juniper.click()
        waitForTitle("Bank connected", in: app)
        app.buttons["connect.settings"].click()
        let transactions = app.descendants(matching: .any)["settings.transactions"].firstMatch
        XCTAssertTrue(transactions.waitForExistence(timeout: 20), "Settings did not open on Banks")
        transactions.click()
        let on = expectation(for: NSPredicate(format: "exists == true AND value == 1"), evaluatedWith: transactions)
        wait(for: [on], timeout: 90)
        app.typeKey("w", modifierFlags: .command)

        let line = app.descendants(matching: .any)["accounts.unclaimed"].firstMatch
        XCTAssertTrue(line.waitForExistence(timeout: 150), "Accounts does not say the new bank's account is nobody's")
        XCTAssertFalse(app.descendants(matching: .any)["claim.sheet"].firstMatch.exists, "a sheet opened on its own")
        let said = app.staticTexts["accounts.unclaimed.said"]
        XCTAssertEqual(said.value as? String ?? said.label, "1 account at Juniper Brokerage is not yours or anyone's yet.")
        app.buttons["accounts.unclaimed.sayWhose"].click()

        let ledger = app.textFields.matching(NSPredicate(format: "identifier BEGINSWITH 'claim.whose.ledger.'")).firstMatch
        XCTAssertTrue(ledger.waitForExistence(timeout: 20), "the sheet does not ask where the books keep it")
        let proposed = ledger.value as? String ?? ""
        XCTAssertTrue(proposed.hasPrefix("Assets:"), "the ledger name proposed is \(proposed)")
        retype(ledger, "Assets:juniper brokerage", in: app)
        let save = app.buttons["claim.save"]
        save.click()
        let refused = app.staticTexts.matching(NSPredicate(format: "identifier BEGINSWITH 'claim.refused.ledger.'")).firstMatch
        XCTAssertTrue(refused.waitForExistence(timeout: 30), "a ledger name the books cannot keep was not refused under it")
        XCTAssertTrue(app.descendants(matching: .any)["claim.sheet"].firstMatch.exists, "the sheet closed on a refusal")
        XCTAssertTrue(line.exists, "the account was said whose on a refusal")

        // Put right, it is said.
        retype(ledger, proposed, in: app)
        save.click()
        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: app.descendants(matching: .any)["claim.sheet"].firstMatch)
        wait(for: [gone], timeout: 30)
        let away = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: line)
        wait(for: [away], timeout: 30)
        let rows = app.descendants(matching: .any).matching(NSPredicate(format: "identifier CONTAINS[c] 'accounts.row.Juniper'"))
        XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 90), "the account said whose is not on Accounts")
    }

    @MainActor
    private func retype(_ field: XCUIElement, _ text: String, in app: XCUIApplication) {
        field.click()
        app.typeKey("a", modifierFlags: .command)
        field.typeText(text)
    }

    /// The first click's confirmation, confirmed.
    @MainActor
    private func confirm(in app: XCUIApplication) {
        let yes = app.buttons["Connect"]
        XCTAssertTrue(yes.waitForExistence(timeout: 30), "the first click did not say what it spends")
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
