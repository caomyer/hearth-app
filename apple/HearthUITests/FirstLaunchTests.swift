import XCTest

/// The whole chain, as a person meets it: the signed app starts the Python engine it carries,
/// the engine works out the books, and the app shows a net worth.
///
/// Each test points the app at a data directory of its own (`HEARTH_DATA_DIR`), so nothing it
/// remembers, and no household on the Mac that runs it, is part of the test.
final class FirstLaunchTests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    /// A Mac with no hearth on it begins its first run, whose welcome offers the sample, and the
    /// sample shows a net worth. The engine says the folder needs founding (`--which`), and the
    /// one started to found it writes nothing, as nothing was founded.
    @MainActor
    func testTheSampleShowsNetWorthFromTheEngineItCarries() {
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = "/var/empty/no-hearth-\(UUID().uuidString)"
        app.launch()

        let sample = app.buttons["start.sample"]
        XCTAssertTrue(sample.waitForExistence(timeout: 20), "the first run offered no sample")
        XCTAssertFalse(app.buttons["start.setup"].exists, "a setup was offered where there is none")
        sample.click()
        app.buttons["firstRun.continue"].click()

        let netWorth = app.descendants(matching: .any)["overview.netWorth"].firstMatch
        XCTAssertTrue(netWorth.waitForExistence(timeout: 60), "no net worth appeared within a minute")
        let figure = text(of: netWorth)
        XCTAssertNotNil(
            figure.wholeMatch(of: /\$\d{1,3}(,\d{3})+/), "\(figure) is not a total in whole dollars")
        XCTAssertTrue(app.staticTexts["sample.banner"].exists || app.otherElements["sample.banner"].exists)
        let freshness = text(of: app.staticTexts["overview.freshness"])
        XCTAssertTrue(freshness.hasPrefix("Figures as of "), "\(freshness) does not say when it was computed")
    }

    /// A household hearth already keeps on this Mac opens in place once a member signs in, and
    /// opens again on the next launch with the sign-in saved in the Keychain, until they sign out.
    ///
    /// The household is the invented one `tests/native/on_disk.py` writes, which CI makes and
    /// names to the test runner (`TEST_RUNNER_HEARTH_FIXTURE_DATA_DIR`, with its members'
    /// password in `TEST_RUNNER_HEARTH_FIXTURE_PASSWORD`).
    @MainActor
    func testAHouseholdOnThisMacOpensForAMemberWhoSignsIn() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let household = environment["HEARTH_FIXTURE_DATA_DIR"],
            let password = environment["HEARTH_FIXTURE_PASSWORD"]
        else {
            throw XCTSkip("no fixture household was made for this run")
        }
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = household
        // Not about a ledger: the question an admin is asked once would stand over it.
        app.launchArguments += ["-askAboutLedger", "NO"]
        app.launch()

        let setup = app.buttons["start.setup"]
        XCTAssertTrue(setup.waitForExistence(timeout: 20), "the start sheet did not offer the setup")
        XCTAssertTrue(app.buttons["start.sample"].exists)
        setup.click()

        let username = app.textFields["signIn.username"]
        XCTAssertTrue(username.waitForExistence(timeout: 60), "no sign-in appeared")
        signIn(app, username: "avery", password: "not the password at all")
        let problem = app.descendants(matching: .any)["signIn.problem"].firstMatch
        XCTAssertTrue(problem.waitForExistence(timeout: 30), "a wrong password was not refused")
        XCTAssertFalse(app.descendants(matching: .any)["overview.netWorth"].firstMatch.exists)

        signIn(app, username: nil, password: password)
        assertNetWorth(in: app)
        assertTransactionsAndAnAccount(in: app)

        // Opened again, the saved sign-in is handed to the engine without asking.
        app.terminate()
        app.launch()
        assertNetWorth(in: app)

        app.menuBarItems["File"].click()
        app.menuItems["Sign Out"].click()
        XCTAssertTrue(username.waitForExistence(timeout: 20), "signing out did not ask who is signing in")
        XCTAssertFalse(app.descendants(matching: .any)["overview.netWorth"].firstMatch.exists)
    }

    /// Asking the banks is off until the person turns it on, and then the sync control brings
    /// the sample's banks up to date, all of them hearth's stand-in for Plaid, and says when.
    @MainActor
    func testTheSyncControlAsksTheBanksOnceAllowed() {
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = "/var/empty/no-hearth-\(UUID().uuidString)"
        app.launch()
        let sample = app.buttons["start.sample"]
        XCTAssertTrue(sample.waitForExistence(timeout: 20), "the first run offered no sample")
        sample.click()
        app.buttons["firstRun.continue"].click()

        let status = app.buttons["sync.status"]
        XCTAssertTrue(status.waitForExistence(timeout: 60), "the toolbar has no sync control")
        // The sample's bank that wants a sign-in needs the person, as one of their own would;
        // asking off is their own choice, and offers no sync.
        XCTAssertEqual(status.label, "1 bank needs you")
        XCTAssertEqual(status.value as? String, "Needs you", "a bank to sign in to was not drawn as needing the person")
        XCTAssertFalse(app.buttons["sync.now"].exists, "a sync was offered that may not run")

        // Its popover leads to Settings, where asking is switched on.
        status.click()
        app.buttons["sync.settings"].click()
        let transactions = app.descendants(matching: .any)["settings.transactions"].firstMatch
        XCTAssertTrue(transactions.waitForExistence(timeout: 20), "Settings did not open on Banks")
        XCTAssertEqual(transactions.value as? Int, 0, "asking was on before anyone turned it on")
        transactions.click()
        app.typeKey("w", modifierFlags: .command)

        // The engine starts again, approved, syncs as it starts, and then may be asked again.
        let now = updateNow(in: app)
        XCTAssertTrue(
            now.exists && now.isEnabled,
            "no way to ask the banks; the Banks item says \(status.exists ? status.label : "nothing")")
        now.click()
        let bank = app.descendants(matching: .any)["sync.bank.Northfield Bank"].firstMatch
        XCTAssertTrue(bank.waitForExistence(timeout: 90), "the sync did not say how it went")
        let line = text(of: bank)
        XCTAssertTrue(line.contains("Updated today"), "\(line) does not say the bank was updated today")
        XCTAssertTrue(line.contains("new transaction"), "\(line) says nothing of what arrived")
        // Updated, and still saying what needs the person: the sample's bank to sign in to.
        XCTAssertEqual(status.label, "1 bank needs you", "the Banks item says \(status.label)")
        let signIn = app.descendants(matching: .any).matching(identifier: "sync.trouble").firstMatch
        XCTAssertTrue(text(of: signIn).contains("sign in again from here"), "a bank to sign in to was not said")
    }

    /// A household whose vault key is not in this Mac's Keychain is told so in words, not shown
    /// a sync that seems to work. The fixture sealed its bank's keys under a key it kept in memory
    /// alone, so no Keychain anywhere holds it.
    @MainActor
    func testAHouseholdWhoseKeysTheKeychainCannotGiveIsToldSo() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let household = environment["HEARTH_FIXTURE_DATA_DIR"],
            let password = environment["HEARTH_FIXTURE_PASSWORD"]
        else {
            throw XCTSkip("no fixture household was made for this run")
        }
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = household
        // Not about a ledger: the question an admin is asked once would stand over it.
        app.launchArguments += ["-askAboutLedger", "NO"]
        app.launchEnvironment["HEARTH_SIGN_IN_PASSWORD"] = password
        app.launchArguments += ["-openBooks", "own", "-signInAs", "avery"]
        app.launch()

        let status = app.buttons["sync.status"]
        XCTAssertTrue(status.waitForExistence(timeout: 60), "the toolbar has no sync control")
        XCTAssertEqual(status.label, "Not asking your banks")
        // Opened straight onto its books, nothing has clicked the window yet: a click in it
        // would first make it the key window, as on any Mac, rather than press what it is on.
        app.activate()
        status.click()
        let settings = app.buttons["sync.settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 10), "the Banks panel did not open")
        settings.click()
        let transactions = app.descendants(matching: .any)["settings.transactions"].firstMatch
        if !transactions.waitForExistence(timeout: 20) {
            // Where everything was, to say what the click on Open Settings met.
            print(app.debugDescription)
        }
        XCTAssertTrue(transactions.exists, "Settings did not open on Banks")
        transactions.click()
        app.typeKey("w", modifierFlags: .command)

        let now = updateNow(in: app)
        XCTAssertTrue(now.exists && now.isEnabled, "no way to ask the banks")
        now.click()
        let trouble = app.descendants(matching: .any).matching(identifier: "sync.trouble").firstMatch
        XCTAssertTrue(trouble.waitForExistence(timeout: 90), "what went wrong was not said")
        XCTAssertTrue(text(of: trouble).contains("Keychain"), "\(text(of: trouble)) does not name the Keychain")

        // Left as it was found, for the household's other test.
        app.typeKey(",", modifierFlags: .command)
        XCTAssertTrue(transactions.waitForExistence(timeout: 20))
        transactions.click()
        app.typeKey("w", modifierFlags: .command)
    }

    /// The Banks panel's Open Settings acts on its first click, as a person's would, with
    /// nothing having brought the app forward first: the window opens straight onto its books,
    /// the toolbar's Banks item is clicked, then the button.
    @MainActor
    func testTheBanksPanelsOpenSettingsActsOnAFirstClick() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let household = environment["HEARTH_FIXTURE_DATA_DIR"],
            let password = environment["HEARTH_FIXTURE_PASSWORD"]
        else {
            throw XCTSkip("no fixture household was made for this run")
        }
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = household
        app.launchArguments += ["-askAboutLedger", "NO"]
        app.launchEnvironment["HEARTH_SIGN_IN_PASSWORD"] = password
        app.launchArguments += ["-openBooks", "own", "-signInAs", "avery"]
        app.launch()

        let status = app.buttons["sync.status"]
        XCTAssertTrue(status.waitForExistence(timeout: 60), "the toolbar has no sync control")
        status.click()
        let settings = app.buttons["sync.settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 10), "the Banks panel did not open on the first click")
        settings.click()
        let transactions = app.descendants(matching: .any)["settings.transactions"].firstMatch
        if !transactions.waitForExistence(timeout: 20) {
            print(app.debugDescription)
        }
        XCTAssertTrue(transactions.exists, "Open Settings did not act on its first click")
        // Nothing changed: Settings closed as it was found.
        app.typeKey("w", modifierFlags: .command)
    }

    /// Review, as a member works through it: the Overview says what waits and leads there; the
    /// row in front offers its group, which is one decision, and its sheet shows every row before
    /// one accept settles them, the Overview's banner following; one row found by its merchant
    /// is booked against another category from the search under its decision, and Undo takes
    /// exactly that back. The fixture's bank sent two market rows Plaid filed as groceries
    /// (`tests/native/on_disk.py`).
    @MainActor
    func testReviewSettlesAGroupAndARowAndTakesTheLastBack() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let household = environment["HEARTH_FIXTURE_DATA_DIR"],
            let password = environment["HEARTH_FIXTURE_PASSWORD"]
        else {
            throw XCTSkip("no fixture household was made for this run")
        }
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = household
        // Not about a ledger: the question an admin is asked once would stand over it.
        app.launchArguments += ["-askAboutLedger", "NO"]
        app.launchEnvironment["HEARTH_SIGN_IN_PASSWORD"] = password
        app.launchArguments += ["-openBooks", "own", "-signInAs", "avery"]
        app.launch()

        let banner = app.staticTexts["overview.review.count"]
        XCTAssertTrue(banner.waitForExistence(timeout: 60), "the Overview did not say what waits in Review")
        let waiting = try XCTUnwrap(count(in: text(of: banner)), "\(text(of: banner)) is not a count")
        app.buttons["overview.review"].click()

        let remaining = progress(in: app)
        XCTAssertTrue(remaining.waitForExistence(timeout: 30), "Review did not open")
        // One queue: the fixture's one transfer, which asks where it went, is in it too.
        waitFor(remaining, toBegin: "\(waiting) waiting")
        // The queue opens on its largest group, which one decision settles, offered from its row.
        let offer = app.buttons["review.offer.accept"]
        XCTAssertTrue(offer.waitForExistence(timeout: 20), "the row in front offers no group")
        offer.click()
        let accept = app.buttons["review.sheet.accept"]
        XCTAssertTrue(accept.waitForExistence(timeout: 10), "the group's rows were not shown before its accept")
        XCTAssertTrue(app.staticTexts["Accept all 2 as Groceries?"].exists, "the sheet does not say what it accepts")
        accept.click()
        waitFor(remaining, toBegin: "\(waiting - 2) waiting")
        let notice = app.staticTexts["review.notice"]
        waitFor(notice, toSay: "Accepted 2 as Groceries.")

        app.descendants(matching: .any)["sidebar.overview"].firstMatch.click()
        waitFor(banner, toSay: "\(waiting - 2) transactions to review")

        app.descendants(matching: .any)["sidebar.review"].firstMatch.click()
        XCTAssertTrue(remaining.waitForExistence(timeout: 30))
        // Plaid gave the bookshop's row no category: found by its merchant, it is in front.
        // Command-F brings the queue, folded away or not, and its field takes the keyboard.
        app.typeKey("f", modifierFlags: .command)
        let find = app.textFields["review.find"]
        XCTAssertTrue(find.waitForExistence(timeout: 10), "the queue has no field to find a merchant")
        app.typeText("Quill")
        let payee = app.staticTexts["review.payee"]
        waitFor(payee, toSay: "Quill Bookshop")
        app.buttons["review.typer"].click()
        let search = app.textFields["review.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 10), "the search under the decision did not open")
        // A row with nothing suggested has nothing chosen for it: Down chooses the first
        // category the member's own rows use, and Return books it and moves on.
        search.typeKey(.downArrow, modifierFlags: [])
        search.typeText("\r")
        waitFor(remaining, toBegin: "\(waiting - 3) waiting")
        XCTAssertTrue(text(of: notice).hasPrefix("Booked Quill Bookshop as "), "\(text(of: notice)) is not what was decided")

        app.buttons["review.undo"].click()
        waitFor(remaining, toBegin: "\(waiting - 2) waiting")
        waitFor(notice, toSay: "Taken back. That transaction is waiting for review again.")
    }

    /// "Where did it go?", asked in the same flow: the transfer the fixture's bank sent to an
    /// account nobody connected is found by its words, answered as someone else's with a
    /// category, which takes it out of the queue, and Undo puts it back as it was, for the
    /// household's other tests.
    @MainActor
    func testWhereDidItGoAnswersAGroupAndTakesItBack() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let household = environment["HEARTH_FIXTURE_DATA_DIR"],
            let password = environment["HEARTH_FIXTURE_PASSWORD"]
        else {
            throw XCTSkip("no fixture household was made for this run")
        }
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = household
        // Not about a ledger: the question an admin is asked once would stand over it.
        app.launchArguments += ["-askAboutLedger", "NO"]
        app.launchEnvironment["HEARTH_SIGN_IN_PASSWORD"] = password
        app.launchArguments += ["-openBooks", "own", "-signInAs", "avery", "-startScreen", "review"]
        app.launch()

        let remaining = progress(in: app)
        XCTAssertTrue(remaining.waitForExistence(timeout: 60), "Review did not open")
        let waiting = try XCTUnwrap(count(in: remaining.label))
        app.typeKey("f", modifierFlags: .command)
        XCTAssertTrue(app.textFields["review.find"].waitForExistence(timeout: 10), "Command-F found no field")
        app.typeText("SAV")
        // Nothing is chosen for the person: the account they would name is not named yet, so
        // the answers are another account of theirs, or someone else.
        let someoneElse = app.buttons["review.elsewhere.2"]
        XCTAssertTrue(someoneElse.waitForExistence(timeout: 30), "the transfer does not ask where it went")
        XCTAssertTrue(app.buttons["review.elsewhere.1"].exists)
        someoneElse.click()
        let search = app.textFields["review.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 10), "someone else's offered no category")
        XCTAssertTrue(app.descendants(matching: .any)["review.option.Groceries"].firstMatch.exists)
        search.typeText("Groceries\r")

        let notice = app.staticTexts["review.notice"]
        XCTAssertTrue(notice.waitForExistence(timeout: 30), "what the answer did was not said")
        XCTAssertTrue(text(of: notice).hasPrefix("Booked "), "\(text(of: notice)) is not what was answered")
        waitFor(remaining, toBegin: "\(waiting - 1) waiting")

        app.buttons["review.undo"].click()
        waitFor(notice, toSay: "Taken back. That transaction is waiting for review again.")
        waitFor(remaining, toBegin: "\(waiting) waiting")
    }

    /// The queue from the keyboard alone, as the Review menu offers it: the arrows and J and K
    /// move, C opens the search and typing narrows it, Return books and moves on, Command-Z
    /// steps back, Return accepts as suggested, S skips for later, Return at the end brings the
    /// skipped back, and X excludes. The sample, as it stood on `sampleDay`, waits on two rows:
    /// Kibble Co, and Greenleaf Market, which the import was unsure of.
    @MainActor
    func testTheQueueIsWorkedFromTheKeyboard() {
        let app = sample(startingOn: "review", extra: ["-recordKeys", "YES"])
        offered = "nothing sent yet"

        let remaining = progress(in: app)
        XCTAssertTrue(remaining.waitForExistence(timeout: 60), "Review did not open")
        waitFor(remaining, toBegin: "2 waiting", telling: app)
        let payee = app.staticTexts["review.payee"]
        XCTAssertTrue(payee.waitForExistence(timeout: 20), "no row is in front")
        waitFor(payee, toSay: "Kibble Co", telling: app)

        // The row has the keyboard as Review opens.
        app.typeKey(.downArrow, modifierFlags: [])
        waitFor(payee, toSay: "Greenleaf Market", telling: app)
        app.typeKey("k", modifierFlags: [])
        waitFor(payee, toSay: "Kibble Co", telling: app)
        // The record can be read, and holds the keys the app was given, so a failure further
        // on says what happened rather than nothing.
        let record = app.descendants(matching: .any)["debug.keys"].firstMatch
        XCTAssertTrue(record.exists, "the keys are not recorded")
        XCTAssertTrue(text(of: record).contains("key k:"), "the record does not hold the keys given: \(text(of: record))")
        app.typeKey("j", modifierFlags: [])
        waitFor(payee, toSay: "Greenleaf Market", telling: app)

        // C opens the search, typing narrows it, and Return books what is chosen and goes on.
        app.typeKey("c", modifierFlags: [])
        let search = app.textFields["review.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 10), "C did not open the search")
        app.typeText("pets")
        XCTAssertTrue(
            app.descendants(matching: .any)["review.option.Pets"].firstMatch.waitForExistence(timeout: 10),
            "typing lost the category")
        XCTAssertFalse(app.descendants(matching: .any)["review.option.Groceries"].firstMatch.exists, "typing narrowed nothing")
        app.typeKey(.return, modifierFlags: [])
        waitFor(remaining, toBegin: "1 waiting", telling: app)
        let notice = app.staticTexts["review.notice"]
        waitFor(notice, toSay: "Booked Greenleaf Market as Pets.", telling: app)
        // Edit > Undo names what it takes back.
        XCTAssertTrue(
            app.menuBars.menuItems["Undo Review Decision"].waitForExistence(timeout: 10),
            "Edit > Undo does not name the decision")
        // What the screen offered as Command-Z was sent, for the record when it has no effect:
        // the notice's Undo shows only while this sitting has something to take back.
        offered = "the notice's Undo \(app.buttons["review.undo"].exists ? "shown" : "not shown")"
        app.typeKey("z", modifierFlags: .command)
        waitFor(remaining, toBegin: "2 waiting", telling: app)
        waitFor(notice, toSay: "Taken back. That transaction is waiting for review again.", telling: app)
        // The row taken back is in front again.
        waitFor(payee, toSay: "Greenleaf Market", telling: app)

        // Return accepts as suggested.
        app.typeKey("k", modifierFlags: [])
        waitFor(payee, toSay: "Kibble Co", telling: app)
        app.typeKey(.return, modifierFlags: [])
        waitFor(remaining, toBegin: "1 waiting", telling: app)
        waitFor(notice, toSay: "Accepted Kibble Co as Pets.", telling: app)

        // S leaves the last row for later: the end says what is left, Return brings it back,
        // and X excludes it.
        waitFor(payee, toSay: "Greenleaf Market", telling: app)
        app.typeKey("s", modifierFlags: [])
        XCTAssertTrue(app.staticTexts["review.caughtUp"].waitForExistence(timeout: 30), "the end did not come")
        app.typeKey(.return, modifierFlags: [])
        waitFor(payee, toSay: "Greenleaf Market", telling: app)
        app.typeKey("x", modifierFlags: [])
        waitFor(notice, toSay: "Marked as not a transaction. It books nothing.", telling: app)
        XCTAssertTrue(app.staticTexts["review.caughtUp"].waitForExistence(timeout: 30), "nothing said all is done")
        app.typeKey("z", modifierFlags: .command)
        waitFor(notice, toSay: "Taken back. That transaction is waiting for review again.", telling: app)
        waitFor(remaining, toBegin: "1 waiting", telling: app)
    }

    /// Choosing another category with the pointer: the search under the decision lists the
    /// categories the member's own rows use (the sample's Avery uses Groceries and Pets) and
    /// offers any other typed in full; a click takes it, and the row books there.
    @MainActor
    func testAnotherCategoryIsChosenFromTheChooser() {
        let app = sample(startingOn: "review")

        XCTAssertTrue(progress(in: app).waitForExistence(timeout: 60), "Review did not open")
        // The sample's guess, found by its merchant, is in front.
        app.typeKey("f", modifierFlags: .command)
        XCTAssertTrue(app.textFields["review.find"].waitForExistence(timeout: 10), "Command-F found no field")
        app.typeText("Greenleaf")
        waitFor(app.staticTexts["review.payee"], toSay: "Greenleaf Market")
        app.buttons["review.typer"].click()
        let search = app.textFields["review.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 10), "the search offered nothing")
        XCTAssertTrue(
            app.descendants(matching: .any)["review.option.Pets"].firstMatch.waitForExistence(timeout: 10),
            "a category the member uses is not offered")
        search.typeText("Expenses:Garden")
        let typed = app.descendants(matching: .any)["review.option.typed"].firstMatch
        XCTAssertTrue(typed.waitForExistence(timeout: 10), "a full name typed was not offered")
        XCTAssertFalse(app.descendants(matching: .any)["review.option.Pets"].firstMatch.exists, "typing narrowed nothing")
        typed.click()

        waitFor(app.staticTexts["review.notice"], toSay: "Booked Greenleaf Market as Garden.")
        waitFor(progress(in: app), toBegin: "1 waiting")
    }

    /// Statements opens on the Summary: net worth in whole dollars, why it changed adding up to
    /// the balance sheet, and spending opening the journal onto exactly its rows.
    @MainActor
    func testStatementsSummaryAddsUpAndOpensItsRows() {
        let app = sample(startingOn: "statements")

        // A button where it opens its balance sheet, and its figure is its label either way.
        let netWorth = app.descendants(matching: .any)["statements.netWorth"].firstMatch
        XCTAssertTrue(netWorth.waitForExistence(timeout: 60), "the summary did not open")
        let figure = text(of: netWorth)
        XCTAssertNotNil(figure.wholeMatch(of: /\$\d{1,3}(,\d{3})+/), "\(figure) is not a total in whole dollars")
        let adds = app.descendants(matching: .any)["statements.why.difference"].firstMatch
        XCTAssertTrue(adds.waitForExistence(timeout: 20), "why net worth changed is not shown")
        XCTAssertTrue(
            text(of: adds).contains("Matches the balance sheet") || adds.label.contains("Matches the balance sheet"),
            "\(text(of: adds)) does not say it matches the balance sheet")

        app.buttons["statements.spending"].click()
        XCTAssertTrue(
            app.buttons["Remove Spending, in Reports"].waitForExistence(timeout: 30),
            "the journal was not narrowed to the summary's spending")
    }

    /// The balance sheet lists every account the viewer's statements read, each opening its
    /// page.
    @MainActor
    func testTheBalanceSheetOpensAnAccount() {
        let app = sample(startingOn: "statements:balance")

        let sheet = app.descendants(matching: .any)["statements.sheet"].firstMatch
        XCTAssertTrue(sheet.waitForExistence(timeout: 60), "the balance sheet did not open")
        let checking = sheet.buttons["Everyday checking"].firstMatch
        XCTAssertTrue(checking.waitForExistence(timeout: 60), "the balance sheet did not list the account")
        checking.click()
        let balance = app.staticTexts["account.balance"]
        XCTAssertTrue(balance.waitForExistence(timeout: 30), "the account did not open from the balance sheet")
    }

    /// A cell of the income statement opens its rows, the journal's first line making the
    /// cell up again over its column's days; Back returns to the income statement.
    @MainActor
    func testAnIncomeStatementCellOpensItsRowsAndBackReturns() {
        let app = sample(startingOn: "statements:income")

        // The latest month, November, the year's eleventh column: always drawn, where the
        // oldest months are left out of a narrow window whole.
        let cell = app.descendants(matching: .any)["statements.cell.Income.10"].firstMatch
        XCTAssertTrue(cell.waitForExistence(timeout: 60), "the income statement did not show its income")
        let figure = text(of: cell)
        cell.click()
        let summary = app.staticTexts["journal.summary"]
        XCTAssertTrue(summary.waitForExistence(timeout: 30), "the cell did not open its rows")
        let said = expectation(
            for: NSPredicate(format: "value BEGINSWITH 'Income, ' OR label BEGINSWITH 'Income, '"),
            evaluatedWith: summary)
        wait(for: [said], timeout: 30)
        XCTAssertTrue(text(of: summary).contains(" transaction"), "\(text(of: summary)) does not count the rows of \(figure)")

        app.typeKey("[", modifierFlags: .command)
        XCTAssertTrue(cell.waitForExistence(timeout: 30), "Back did not return to the income statement")
    }

    /// An account's balance on the balance sheet opens its page, its rows from its opening to
    /// that day, said first as the balance made up again; Back returns to the balance sheet.
    @MainActor
    func testABalanceSheetLineOpensItsAccountToThatDay() {
        let app = sample(startingOn: "statements:balance")

        let balance = app.descendants(matching: .any)["statements.sheet.balance"].firstMatch
        XCTAssertTrue(balance.waitForExistence(timeout: 60), "the balance sheet showed no balance to open")
        balance.click()
        let summary = app.staticTexts["journal.summary"]
        XCTAssertTrue(summary.waitForExistence(timeout: 30), "the balance did not open its account")
        let said = expectation(
            for: NSPredicate(format: "value CONTAINS ' since its money stood at ' OR label CONTAINS ' since its money stood at '"),
            evaluatedWith: summary)
        wait(for: [said], timeout: 30)

        app.typeKey("[", modifierFlags: .command)
        XCTAssertTrue(
            app.descendants(matching: .any)["statements.sheet"].firstMatch.waitForExistence(timeout: 30),
            "Back did not return to the balance sheet")
    }

    /// The summary's net worth opens the balance sheet it is; Back returns to the Summary on
    /// the period it was on.
    @MainActor
    func testNetWorthOpensItsBalanceSheetAndBackReturnsToTheSummary() {
        let app = sample(startingOn: "statements")

        let netWorth = app.buttons["statements.netWorth"]
        XCTAssertTrue(netWorth.waitForExistence(timeout: 60), "the summary's net worth does not open anything")
        netWorth.click()
        let sheet = app.descendants(matching: .any)["statements.sheet"].firstMatch
        XCTAssertTrue(sheet.waitForExistence(timeout: 30), "net worth did not open the balance sheet")

        app.typeKey("[", modifierFlags: .command)
        XCTAssertTrue(netWorth.waitForExistence(timeout: 30), "Back did not return to the Summary")
        let period = app.descendants(matching: .any)["statements.period"].firstMatch
        XCTAssertTrue(period.waitForExistence(timeout: 10))
        XCTAssertTrue(text(of: period).hasSuffix(" so far"), "\(text(of: period)) is not the period the Summary was on")
    }

    /// Whose money is chosen once, in the scope bar, from the choices the engine offers in its
    /// own words: Mine narrows Home's net worth, and stands on another screen and on Back.
    @MainActor
    func testWhoseMoneyIsChosenOnceForEveryScreen() {
        let app = sample(startingOn: "overview")
        let netWorth = app.descendants(matching: .any)["overview.netWorth"].firstMatch
        XCTAssertTrue(netWorth.waitForExistence(timeout: 60), "the books did not open")
        let whole = text(of: netWorth)
        let whose = app.descendants(matching: .any)["scope.whose"].firstMatch
        XCTAssertTrue(whose.waitForExistence(timeout: 30), "Home's scope bar offers no choice of whose money")
        waitFor(whose, toSay: "Everything I can see")

        whose.click()
        for label in ["Everything I can see", "Mine", "Joint"] {
            XCTAssertTrue(app.menuItems[label].waitForExistence(timeout: 10), "the menu does not offer \(label)")
        }
        app.menuItems["Mine"].click()
        waitFor(whose, toSay: "Mine")
        let deadline = Date().addingTimeInterval(30)
        while text(of: netWorth) == whole, Date() < deadline {
            RunLoop.current.run(until: Date().addingTimeInterval(0.5))
        }
        let mine = text(of: netWorth)
        XCTAssertNotEqual(mine, whole, "Mine did not narrow Home's net worth")

        // Another screen is of the same choice.
        app.typeKey("3", modifierFlags: .command)
        XCTAssertTrue(app.staticTexts["journal.summary"].waitForExistence(timeout: 30), "Command-3 did not open Transactions")
        waitFor(whose, toSay: "Mine")

        // Back: Home, still of Mine.
        app.typeKey("[", modifierFlags: .command)
        XCTAssertTrue(netWorth.waitForExistence(timeout: 30), "Back did not return to Home")
        waitFor(whose, toSay: "Mine")
        waitFor(netWorth, toSay: mine)
    }

    /// An unreviewed row of the member's own, opened from Transactions, is decided beside the
    /// journal; what was done and its Undo stay there after the row is no longer unreviewed.
    @MainActor
    func testTransactionsDecidesAnUnreviewedRow() {
        // What the journal asked and showed is recorded, to be said if the row never goes.
        let app = sample(startingOn: "transactions", extra: ["-recordKeys", "YES"])

        let unreviewed = app.buttons["journal.show.unreviewed"]
        XCTAssertTrue(unreviewed.waitForExistence(timeout: 60), "the journal did not open")
        unreviewed.click()
        // Narrowed, and drawn so, before a row is chosen: the sample's two rows waiting, and
        // nothing of the whole journal under them.
        let summary = app.staticTexts["journal.summary"]
        let narrowed = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value BEGINSWITH '2 entries' OR label BEGINSWITH '2 entries'"), object: summary)
        if XCTWaiter().wait(for: [narrowed], timeout: 30) != .completed {
            let record = app.descendants(matching: .any)["debug.keys"].firstMatch
            XCTFail(
                "Not reviewed did not narrow the journal: it says \(summary.exists ? text(of: summary) : "nothing"); "
                    + "what the journal asked and showed:\n\(record.exists ? text(of: record) : "no record")")
            return
        }
        let market = app.staticTexts.matching(
            NSPredicate(format: "identifier == 'journal.payee' AND value == 'Greenleaf Market'")
        ).firstMatch
        XCTAssertTrue(market.waitForExistence(timeout: 30), "the unreviewed row is not listed")
        market.click()

        // Its editor opens beside the journal, the row's review above what may be changed:
        // that it waits, and its decision.
        let decide = app.buttons["review.decide"]
        XCTAssertTrue(decide.waitForExistence(timeout: 30), "the row's review did not open beside the journal")
        waitFor(decide, toSay: "Accept as Groceries")
        XCTAssertTrue(app.staticTexts["Not reviewed yet"].exists, "the row does not say it waits")
        XCTAssertTrue(app.textFields["editor.payee"].exists, "the row's editor is not under its review")
        XCTAssertFalse(app.buttons["review.skip"].exists, "Skip is the queue's, not the journal's")
        decide.click()

        let settled = app.staticTexts["review.detail.settled"]
        XCTAssertTrue(settled.waitForExistence(timeout: 30), "the detail did not say what was decided")
        waitFor(settled, toSay: "Reviewed: booked as Groceries.")
        let notice = app.staticTexts["review.notice"]
        waitFor(notice, toSay: "Accepted Greenleaf Market as Groceries.")
        // Reviewed now, it leaves the unreviewed journal once the books are recomputed with the
        // decision in them; its detail and Undo stay.
        waitUntilGone(market, from: app)
        XCTAssertTrue(notice.exists, "the decision's notice went with the row")

        app.buttons["review.undo"].click()
        waitFor(notice, toSay: "Taken back. That transaction is waiting for review again.")
        waitFor(decide, toSay: "Accept as Groceries")
        XCTAssertTrue(market.waitForExistence(timeout: 30), "the row taken back is not unreviewed again")
    }

    /// Holdings totals what the member may see at market value and at cost; a holding chosen
    /// shows where its price came from and its history, and an account's name opens it.
    @MainActor
    func testHoldingsShowsWhereEachPriceComesFrom() {
        let app = sample(startingOn: "holdings")

        let total = app.staticTexts["holdings.total"]
        XCTAssertTrue(total.waitForExistence(timeout: 60), "Holdings did not open")
        XCTAssertNotNil(
            text(of: total).firstMatch(of: /\$\d{1,3}(,\d{3})+$/), "\(text(of: total)) is not a total in whole dollars")
        XCTAssertTrue(text(of: app.staticTexts["holdings.gain"]).hasSuffix(" gain"))

        // The lots the sample bought, at what they cost, whatever the prices did since.
        app.radioButtons["Cost"].click()
        waitFor(app.staticTexts["holdings.basisLabel"], toSay: "Investments you can see, at cost")
        XCTAssertEqual(text(of: total), "$235,860")
        app.radioButtons["Market value"].click()
        waitFor(app.staticTexts["holdings.basisLabel"], toSay: "Investments you can see, at market value")

        app.descendants(matching: .any)["holdings.row.BIDX"].firstMatch.click()
        let source = app.descendants(matching: .any)["price.source"].firstMatch
        XCTAssertTrue(source.waitForExistence(timeout: 30), "the holding's price was not shown beside the list")
        XCTAssertTrue(
            app.descendants(matching: .any)["price.chart"].firstMatch.waitForExistence(timeout: 30),
            "the price's history was not drawn")
        XCTAssertEqual(text(of: app.staticTexts["price.title"]), "Bond Index")
        // Its value made up again under it: units at the price that values them.
        XCTAssertTrue(text(of: app.staticTexts["price.value"]).hasPrefix("$"), "the holding's value is not its figure")
        let made = text(of: app.staticTexts["price.madeOf"])
        XCTAssertTrue(made.contains(" units at $") && made.hasSuffix(" close"), "\(made) does not make the value up")

        app.buttons["holdings.account.Joint brokerage"].click()
        let name = app.staticTexts["account.name"]
        XCTAssertTrue(name.waitForExistence(timeout: 30), "the account did not open")
        XCTAssertEqual(text(of: name), "Joint brokerage")
    }

    /// At the smallest window, the queue folds away and the row in front keeps its merchant
    /// and its amount whole; and a holding's price opened beside Holdings leaves the sidebar
    /// whole, rather than taking its leading edge.
    @MainActor
    func testTheSmallestWindowCutsNothing() {
        let app = sample(startingOn: "review", size: "1000x560")
        let amount = app.staticTexts["review.amount"]
        XCTAssertTrue(amount.waitForExistence(timeout: 60), "no row is in front")
        let reviewed = app.windows.firstMatch.frame
        XCTAssertLessThanOrEqual(amount.frame.maxX, reviewed.maxX, "the amount runs past the window")
        XCTAssertFalse(app.descendants(matching: .any)["review.rail"].firstMatch.exists, "the queue did not fold away")
        XCTAssertTrue(app.staticTexts["review.payee"].exists, "the merchant is not shown")
        app.terminate()

        // A Statements tab's table scrolls within itself; it never widens the window.
        let statements = sample(startingOn: "statements:balance", size: "1000x560")
        let sheet = statements.descendants(matching: .any)["statements.sheet"].firstMatch
        XCTAssertTrue(sheet.waitForExistence(timeout: 60), "the balance sheet did not open")
        let shown = statements.windows.firstMatch.frame
        let itsSidebar = statements.outlines.firstMatch.frame
        let sheetFrames = "window \(shown), sidebar \(itsSidebar), the sheet \(sheet.frame)"
        // A table's frame reaches a point past the view that holds it on either side.
        XCTAssertGreaterThanOrEqual(itsSidebar.minX, shown.minX - 1, "the sidebar was cut: \(sheetFrames)")
        XCTAssertLessThanOrEqual(sheet.frame.maxX, shown.maxX + 1, "the sheet runs past the window: \(sheetFrames)")
        statements.terminate()

        let holdings = sample(startingOn: "holding:BIDX", size: "1000x560")
        let source = holdings.descendants(matching: .any)["price.source"].firstMatch
        XCTAssertTrue(source.waitForExistence(timeout: 60), "the holding's price was not shown beside the list")
        // Every frame here is in the screen's coordinates, as the accessibility tree gives them.
        let window = holdings.windows.firstMatch.frame
        let sidebar = holdings.outlines.firstMatch.frame
        let overview = holdings.descendants(matching: .any)["sidebar.overview"].firstMatch.frame
        let panel = holdings.staticTexts["price.title"].frame
        let total = holdings.staticTexts["holdings.total"].frame
        let screen = XCUIScreen.main.screenshot().image.size
        let banner = holdings.descendants(matching: .any)["sample.banner"].firstMatch.frame
        let frames =
            "screen \(screen), window \(window), sidebar \(sidebar), its Overview \(overview), "
            + "the banner \(banner), the list's total \(total), the panel's title \(panel)"
        if sidebar.minX < window.minX - 1 || panel.maxX > window.maxX {
            // Every element and its frame, to say which one is wider than the window.
            print(holdings.windows.firstMatch.debugDescription)
        }
        XCTAssertTrue(
            window.minX >= 0 && window.maxX <= screen.width, "the window is not wholly on its screen: \(frames)")
        XCTAssertGreaterThanOrEqual(sidebar.minX, window.minX - 1, "the sidebar was cut at its leading edge: \(frames)")
        XCTAssertGreaterThan(overview.minX, sidebar.minX, "the sidebar's rows were cut: \(frames)")
        XCTAssertGreaterThan(total.minX, overview.maxX, "the list is under the sidebar: \(frames)")
        XCTAssertGreaterThan(panel.minX, total.minX, "the panel is not beside the list: \(frames)")
        XCTAssertLessThanOrEqual(panel.maxX, window.maxX, "the panel runs past the window: \(frames)")
    }

    /// An inspector opened beside a screen, a row's editor, its review or a holding's price,
    /// takes its room from the screen beside it: the window keeps the size it was given, whether
    /// the inspector slides open or opens at once (as with the display asleep, a snapshot being
    /// drawn or motion reduced), at the least size the window is drawn and a larger one.
    @MainActor
    func testAnInspectorKeepsTheWindowsSize() {
        let inspectors = [
            ("edit:Greenleaf Market", "editor.payee"),
            ("transaction:Greenleaf Market", "review.decide"),
            ("holding:BIDX", "price.source"),
        ]
        // Every case is run and said, so one failing tells what the others did.
        continueAfterFailure = true
        for size in ["1000x640", "1200x760"] {
            let parts = size.split(separator: "x").compactMap { Double($0) }
            for (screen, shown) in inspectors {
                for atOnce in [false, true] {
                    let app = sample(startingOn: screen, size: size, extra: ["-openAtOnce", atOnce ? "YES" : "NO"])
                    let inspector = app.descendants(matching: .any)[shown].firstMatch
                    let how = "\(screen) at \(size), \(atOnce ? "at once" : "sliding")"
                    guard inspector.waitForExistence(timeout: 60) else {
                        // Where everything is, to say whether the inspector opened at all.
                        print("no inspector: \(how), window \(app.windows.firstMatch.frame)")
                        print(app.windows.firstMatch.debugDescription)
                        XCTFail("no inspector: \(how), window \(app.windows.firstMatch.frame)")
                        app.terminate()
                        continue
                    }
                    // Past any slide, and past the window's own resizing, were it to resize.
                    Thread.sleep(forTimeInterval: 1.5)
                    // Still there: never closed and opened anew behind the person's back.
                    XCTAssertTrue(inspector.exists, "the inspector went away once open: \(how)")
                    guard inspector.exists else {
                        app.terminate()
                        continue
                    }
                    let window = app.windows.firstMatch.frame
                    XCTAssertEqual(window.width, parts[0], accuracy: 0.5, "the window's width changed: \(how)")
                    // Its height as asked, or as much of it as the screen has room for: a CI
                    // runner's screen is shorter than 760.
                    XCTAssertLessThanOrEqual(window.height, parts[1] + 0.5, "the window grew taller: \(how)")
                    XCTAssertGreaterThan(inspector.frame.minX, window.minX, "the inspector is not in the window: \(how)")
                    XCTAssertLessThanOrEqual(inspector.frame.maxX, window.maxX + 1, "the inspector runs past the window: \(how)")
                    app.terminate()
                }
            }
        }
    }

    /// The Go menu's keys move the window between places, and Back and Forward retrace every
    /// step, a click through a category among them, with the journal as it was at each.
    @MainActor
    func testTheKeysGoPlacesAndBackRetracesThem() {
        let app = sample(startingOn: "overview")
        XCTAssertTrue(app.descendants(matching: .any)["overview.netWorth"].firstMatch.waitForExistence(timeout: 60), "the books did not open")

        app.typeKey("5", modifierFlags: .command)
        // A button where it opens its balance sheet, and its figure is its label either way.
        let netWorth = app.descendants(matching: .any)["statements.netWorth"].firstMatch
        XCTAssertTrue(netWorth.waitForExistence(timeout: 30), "Command-5 did not open Statements")

        app.typeKey("3", modifierFlags: .command)
        let summary = app.staticTexts["journal.summary"]
        XCTAssertTrue(summary.waitForExistence(timeout: 30), "Command-3 did not open Transactions")
        waitFor(summary, toSay: text(of: summary))
        let whole = text(of: summary)

        let groceries = app.descendants(matching: .any)["link.category.Groceries"].firstMatch
        XCTAssertTrue(groceries.waitForExistence(timeout: 30), "no category to click through")
        groceries.click()
        let token = app.descendants(matching: .any)["journal.token"].firstMatch
        XCTAssertTrue(token.waitForExistence(timeout: 30), "the category did not narrow the journal")

        // Back: the journal as it was, all of it.
        app.typeKey("[", modifierFlags: .command)
        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: token)
        wait(for: [gone], timeout: 30)
        waitFor(summary, toSay: whole)

        // Back again: Statements; Forward: the whole journal, then Groceries again.
        app.typeKey("[", modifierFlags: .command)
        XCTAssertTrue(netWorth.waitForExistence(timeout: 30), "Back did not return to Statements")
        app.typeKey("]", modifierFlags: .command)
        XCTAssertTrue(summary.waitForExistence(timeout: 30), "Forward did not return to Transactions")
        app.buttons["go.forward"].click()
        XCTAssertTrue(token.waitForExistence(timeout: 30), "Forward did not narrow to Groceries again")
    }

    /// A chosen row of the journal is drawn on the accent's own pale ground, never the system's
    /// selection blue, so its account, its "suggested" and its sides stay legible on it; this
    /// reads the pixels the window draws, in front, as the person sees it.
    @MainActor
    func testTheChosenRowStaysLegible() {
        for look in ["light", "dark"] {
            let app = sample(startingOn: "transaction:Greenleaf Market", size: "1000x640", extra: ["-appearance", look])
            let rows = app.descendants(matching: .any).matching(identifier: "journal.entry")
            XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 60), "the journal did not open")
            let decide = app.buttons["review.decide"]
            XCTAssertTrue(decide.waitForExistence(timeout: 30), "the chosen row's detail did not open")
            let chosen = rows.allElementsBoundByIndex.first { $0.staticTexts["Greenleaf Market"].exists }
            guard let chosen else {
                XCTFail("Greenleaf Market is not listed")
                return
            }
            let shares = Colours(of: chosen.screenshot().image)
            XCTAssertLessThan(shares.selectionBlue, 0.02, "\(look): the chosen row is drawn on the system's blue")
            XCTAssertGreaterThan(shares.paleAccent, 0.3, "\(look): the chosen row is not drawn on the accent's ground")
            app.terminate()
        }
    }

    /// The income statement's total and its latest month are on screen at the smallest windows
    /// people use, never run off the right edge with the account names left on screen.
    @MainActor
    func testTheIncomeStatementShowsItsTotalAtEveryWidth() {
        for size in ["1000x640", "1200x760"] {
            let app = sample(startingOn: "statements:income", size: size)
            let table = app.descendants(matching: .any)["statements.income"].firstMatch
            XCTAssertTrue(table.waitForExistence(timeout: 60), "the income statement did not open at \(size)")
            let window = app.windows.firstMatch.frame
            // Net income is the statement's line under every income and expense account, below
            // the fold of a small window, where the table draws no row and so says it has no
            // frame: scrolled to, as a person scrolls to it.
            let net = app.descendants(matching: .any)["statements.net.total"].firstMatch
            XCTAssertTrue(net.waitForExistence(timeout: 30), "no net income at \(size)")
            var scrolls = 0
            while scrolls < 20, net.frame.isEmpty || net.frame.maxY > table.frame.maxY {
                table.scroll(byDeltaX: 0, deltaY: -200)
                scrolls += 1
            }
            // Net income's total, and its latest month: November, the year's eleventh column.
            for column in ["total", "10"] {
                let cell = app.descendants(matching: .any)["statements.net.\(column)"].firstMatch
                XCTAssertTrue(cell.waitForExistence(timeout: 30), "no net income in column \(column) at \(size)")
                XCTAssertFalse(cell.frame.isEmpty, "\(column) is not drawn at \(size)")
                XCTAssertLessThanOrEqual(cell.frame.maxY, table.frame.maxY, "\(column) is below the table at \(size)")
                XCTAssertLessThanOrEqual(cell.frame.maxX, window.maxX, "\(column) runs off the window at \(size)")
                XCTAssertGreaterThan(cell.frame.minX, window.minX, "\(column) is not in the window at \(size)")
            }
            app.terminate()
        }
    }

    /// An account's page tells what it held over time, beside its journal with its running
    /// balance, and a brokerage's page what it holds, in place of a journal with nothing in it.
    @MainActor
    func testAnAccountsPageShowsItsBalanceOverTimeAndWhatItHolds() {
        let app = sample(startingOn: "account:Everyday checking")
        let chart = app.descendants(matching: .any)["account.history"].firstMatch
        XCTAssertTrue(chart.waitForExistence(timeout: 60), "the account's balance over time is not drawn")
        let heads = app.descendants(matching: .any)["journal.runningHeads"].firstMatch
        XCTAssertTrue(heads.waitForExistence(timeout: 30), "the running balance has no column head")
        let balances = app.descendants(matching: .any).matching(identifier: "journal.balance")
        XCTAssertTrue(balances.firstMatch.waitForExistence(timeout: 30), "no running balance is shown")
        // The newest entry's running balance is the balance the page shows.
        let shown = text(of: app.staticTexts["account.balance"])
        let newest = text(of: balances.firstMatch).replacingOccurrences(of: "Balance ", with: "")
        XCTAssertTrue(shown.contains(newest), "\(newest) is not the balance \(shown)")
        app.terminate()

        let brokerage = sample(startingOn: "account:Individual brokerage")
        let held = brokerage.descendants(matching: .any)["account.held"].firstMatch
        XCTAssertTrue(held.waitForExistence(timeout: 60), "the brokerage's page does not show what it holds")
        XCTAssertTrue(
            brokerage.descendants(matching: .any)["holdings.row.TMIX"].firstMatch.waitForExistence(timeout: 30),
            "the brokerage's holdings are not listed")
    }

    /// Return opens what a list or a table has chosen: an account, a statement's row; Space
    /// shows an entry's sides, and hides them again. A list has the keyboard once it is shown,
    /// and a click anywhere in it gives it the keyboard back, wherever the keyboard was: the
    /// window opens with the sidebar's list holding it.
    @MainActor
    func testReturnAndSpaceOpenWhatIsChosen() {
        let accounts = sample(startingOn: "accounts")
        XCTAssertTrue(
            accounts.descendants(matching: .any)["accounts.row.Everyday checking"].firstMatch
                .waitForExistence(timeout: 60), "Accounts did not open")
        // The first row is Cash, and beneath it Everyday checking, all the sample's Avery holds
        // in cash, which the outline folds into one row.
        accounts.typeKey(.downArrow, modifierFlags: [])
        accounts.typeKey(.downArrow, modifierFlags: [])
        accounts.typeKey(.return, modifierFlags: [])
        XCTAssertTrue(
            accounts.staticTexts["account.balance"].waitForExistence(timeout: 30),
            "Return did not open the chosen account")
        accounts.terminate()

        // A reviewed entry, so no review opens beside the journal to take the keyboard.
        let journal = sample(startingOn: "transaction:Example Employer")
        let side = journal.descendants(matching: .any)["journal.side"].firstMatch
        XCTAssertTrue(side.waitForExistence(timeout: 60), "the chosen entry's sides are not shown")
        // The chosen entry clicked again, so the list has the keyboard; it stays chosen.
        journal.staticTexts.matching(identifier: "journal.payee")
            .matching(NSPredicate(format: "value == %@ OR label == %@", "Example Employer", "Example Employer"))
            .firstMatch.click()
        XCTAssertTrue(side.waitForExistence(timeout: 10), "clicking the chosen entry closed it")
        journal.typeKey(" ", modifierFlags: [])
        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: side)
        wait(for: [gone], timeout: 30)
        journal.typeKey(" ", modifierFlags: [])
        XCTAssertTrue(side.waitForExistence(timeout: 30), "Space did not show the entry's sides again")
        journal.terminate()

        let statements = sample(startingOn: "statements:income")
        let table = statements.descendants(matching: .any)["statements.income"].firstMatch
        XCTAssertTrue(table.waitForExistence(timeout: 60), "the income statement did not open")
        let groceries = table.staticTexts["Groceries"].firstMatch
        XCTAssertTrue(groceries.waitForExistence(timeout: 30), "Groceries is not a row of the statement")
        groceries.click()
        // The row is chosen before Return is pressed: what Return opens is the chosen row's.
        let chosen = table.descendants(matching: .outlineRow)
            .containing(NSPredicate(format: "label == %@ OR value == %@", "Groceries", "Groceries"))
            .matching(NSPredicate(format: "selected == true")).firstMatch
        XCTAssertTrue(chosen.waitForExistence(timeout: 10), "clicking Groceries did not choose its row")
        statements.typeKey(.return, modifierFlags: [])
        XCTAssertTrue(
            statements.buttons["Remove Groceries, in Reports"].waitForExistence(timeout: 30),
            "Return did not open the chosen row's transactions")
        statements.terminate()

        // With no click at all, the statement has the keyboard once it is shown: the arrow
        // chooses its first row, Income, never the sidebar's next place.
        let shown = sample(startingOn: "statements:income")
        let income = shown.descendants(matching: .any)["statements.income"].firstMatch
        XCTAssertTrue(income.waitForExistence(timeout: 60), "the income statement did not open")
        XCTAssertTrue(income.staticTexts["Groceries"].firstMatch.waitForExistence(timeout: 30))
        shown.typeKey(.downArrow, modifierFlags: [])
        let first = income.descendants(matching: .outlineRow)
            .matching(NSPredicate(format: "selected == true")).firstMatch
        XCTAssertTrue(first.waitForExistence(timeout: 10), "the arrow chose no row of the statement")
        shown.typeKey(.return, modifierFlags: [])
        XCTAssertTrue(
            shown.buttons["Remove Income, in Reports"].waitForExistence(timeout: 30),
            "Return did not open the row the arrow chose")
    }

    /// Words typed to narrow the journal stay typed while it narrows, the list never taking the
    /// keyboard from the field; a click on a row it leaves then gives the list the keyboard, so
    /// Space and Return act on that row and type nothing into the field.
    @MainActor
    func testAClickOnARowAfterTypingGivesTheListTheKeyboard() {
        let app = sample(startingOn: "transactions")
        let search = app.textFields["journal.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 60), "the journal has no field for words")
        let market = payee("Greenleaf Market", in: app)
        XCTAssertTrue(market.waitForExistence(timeout: 30), "the journal did not list a known row")
        search.click()
        search.typeText("Exam")
        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: market)
        wait(for: [gone], timeout: 30)
        // Narrowed, and drawn anew, while the field still has the keyboard.
        search.typeText("ple")
        waitFor(search, toSay: "Example")
        let employer = payee("Example Employer", in: app)
        XCTAssertTrue(employer.waitForExistence(timeout: 30), "narrowing lost the row it was for")
        employer.click()
        let side = app.descendants(matching: .any)["journal.side"].firstMatch
        XCTAssertTrue(side.waitForExistence(timeout: 30), "clicking the row did not choose it")
        app.typeKey(" ", modifierFlags: [])
        let hidden = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: side)
        wait(for: [hidden], timeout: 30)
        app.typeKey(.return, modifierFlags: [])
        XCTAssertTrue(side.waitForExistence(timeout: 30), "Return did not show the row's sides again")
        // Neither key was typed into the field.
        waitFor(search, toSay: "Example")
    }

    /// The arrows in the sidebar move through the places and keep the keyboard there, as in
    /// Mail, Finder and Notes: no screen passed through takes it, not even one whose list
    /// takes it on arriving any other way (Review, Transactions, Statements, Accounts).
    @MainActor
    func testArrowsInTheSidebarMoveThroughThePlaces() {
        let app = sample(startingOn: "statements:income")
        let income = app.descendants(matching: .any)["statements.income"].firstMatch
        XCTAssertTrue(income.waitForExistence(timeout: 60), "the income statement did not open")
        XCTAssertTrue(income.staticTexts["Groceries"].firstMatch.waitForExistence(timeout: 30))
        // Left gives the statement's keyboard back to the sidebar.
        app.typeKey(.leftArrow, modifierFlags: [])
        for _ in 0..<5 { app.typeKey(.upArrow, modifierFlags: []) }
        waitForPlace(app, "Home")
        for _ in 0..<4 { app.typeKey(.downArrow, modifierFlags: []) }
        waitForPlace(app, "Investments")
        for _ in 0..<3 { app.typeKey(.downArrow, modifierFlags: []) }
        waitForPlace(app, "Categories")
        // Categories is the last place: the sidebar lists no account, so Down goes nowhere,
        // and the sidebar still has the keyboard: Up is Accounts, whose Right moves it into
        // the tree, on its first account, which Return opens.
        app.typeKey(.downArrow, modifierFlags: [])
        waitForPlace(app, "Categories")
        app.typeKey(.upArrow, modifierFlags: [])
        waitForPlace(app, "Accounts")
        app.typeKey(.rightArrow, modifierFlags: [])
        app.typeKey(.return, modifierFlags: [])
        XCTAssertTrue(
            app.staticTexts["account.balance"].waitForExistence(timeout: 30),
            "Right and Return from the sidebar on Accounts did not open the first account")
    }

    /// Right or Tab in the sidebar moves the keyboard into the screen's list, onto its first
    /// row when none is chosen; Left or Shift-Tab moves it back.
    @MainActor
    func testTheKeyboardMovesBetweenTheSidebarAndAList() {
        let app = sample(startingOn: "statements:income")
        let income = app.descendants(matching: .any)["statements.income"].firstMatch
        XCTAssertTrue(income.waitForExistence(timeout: 60), "the income statement did not open")
        XCTAssertTrue(income.staticTexts["Groceries"].firstMatch.waitForExistence(timeout: 30))
        app.typeKey(.leftArrow, modifierFlags: [])
        app.typeKey(.downArrow, modifierFlags: [])
        waitForPlace(app, "Accounts")
        app.typeKey(.upArrow, modifierFlags: [])
        waitForPlace(app, "Reports")
        app.typeKey(.rightArrow, modifierFlags: [])
        XCTAssertTrue(
            chosenRow(of: income).waitForExistence(timeout: 10), "Right chose no row of the statement")
        app.typeKey(.return, modifierFlags: [])
        XCTAssertTrue(
            app.buttons["Remove Income, in Reports"].waitForExistence(timeout: 30),
            "Return after Right did not open the statement's first row")

        // Back to the statement, whose list has the keyboard; Shift-Tab to the sidebar, Down
        // to Accounts, and Tab into its list, onto its first account.
        app.typeKey("[", modifierFlags: .command)
        XCTAssertTrue(income.waitForExistence(timeout: 30), "Back did not return to the statement")
        app.typeKey(.tab, modifierFlags: .shift)
        app.typeKey(.downArrow, modifierFlags: [])
        waitForPlace(app, "Accounts")
        app.typeKey(.tab, modifierFlags: [])
        app.typeKey(.return, modifierFlags: [])
        XCTAssertTrue(
            app.staticTexts["account.balance"].waitForExistence(timeout: 30),
            "Return after Tab did not open the first account")
    }

    /// Arriving any way but an arrow in the sidebar gives the screen's list the keyboard: a
    /// click in the sidebar, Command and a number, Back. Statements keeps the tab it was on, so
    /// each arrival is at the income statement, whose rows are a list; its Summary is not one.
    @MainActor
    func testArrivingOtherwiseGivesTheListTheKeyboard() {
        let app = sample(startingOn: "statements:income")
        let income = app.descendants(matching: .any)["statements.income"].firstMatch
        XCTAssertTrue(income.waitForExistence(timeout: 60), "the income statement did not open")
        let overview = app.descendants(matching: .any)["sidebar.overview"].firstMatch
        XCTAssertTrue(overview.waitForExistence(timeout: 30), "the sidebar is not shown")
        overview.click()
        waitForPlace(app, "Home")
        app.descendants(matching: .any)["sidebar.statements"].firstMatch.click()
        XCTAssertTrue(
            income.waitForExistence(timeout: 30), "a click in the sidebar did not open the statement")
        XCTAssertTrue(income.staticTexts["Groceries"].firstMatch.waitForExistence(timeout: 30))
        // The arrow chooses the statement's first row, never the sidebar's next place.
        app.typeKey(.downArrow, modifierFlags: [])
        XCTAssertTrue(
            chosenRow(of: income).waitForExistence(timeout: 10),
            "after a click in the sidebar, the arrow chose no row of the statement")
        waitForPlace(app, "Reports")

        app.typeKey("1", modifierFlags: .command)
        waitForPlace(app, "Home")
        app.typeKey("5", modifierFlags: .command)
        XCTAssertTrue(income.waitForExistence(timeout: 30), "Command-5 did not open the statement")
        XCTAssertTrue(income.staticTexts["Groceries"].firstMatch.waitForExistence(timeout: 30))
        app.typeKey(.downArrow, modifierFlags: [])
        XCTAssertTrue(
            chosenRow(of: income).waitForExistence(timeout: 10),
            "after Command-5, the arrow chose no row of the statement")
        waitForPlace(app, "Reports")

        app.typeKey("6", modifierFlags: .command)
        waitForPlace(app, "Accounts")
        app.typeKey("[", modifierFlags: .command)
        XCTAssertTrue(income.waitForExistence(timeout: 30), "Back did not return to the statement")
        XCTAssertTrue(income.staticTexts["Groceries"].firstMatch.waitForExistence(timeout: 30))
        app.typeKey(.downArrow, modifierFlags: [])
        XCTAssertTrue(
            chosenRow(of: income).waitForExistence(timeout: 10),
            "after Back, the arrow chose no row of the statement")
        waitForPlace(app, "Reports")
    }

    /// A chosen row of a statement's table.
    @MainActor
    private func chosenRow(of table: XCUIElement) -> XCUIElement {
        table.descendants(matching: .outlineRow).matching(NSPredicate(format: "selected == true")).firstMatch
    }

    /// Accounts is an outline on the Mac, a hundred accounts and more, the system's own: its
    /// rows are an outline's, chosen as the outline chooses them; Right opens a row and Left
    /// closes it, then goes up to the row it is beneath, and from a closed row at the top
    /// gives the keyboard to the sidebar; what is closed is remembered; the filter narrows to
    /// what is typed, Down lands on the first match and Return opens it; Back returns to the
    /// tree as it was left, scrolled to that account.
    @MainActor
    func testTheAccountsTreeIsAnOutlineOnTheMac() {
        let app = sample(
            startingOn: "accounts", size: "1200x760", extra: ["-sampleMany", "YES", "-accountsForget", "YES"])
        let tree = app.descendants(matching: .any)["accounts.tree"].firstMatch
        let checking = app.descendants(matching: .any)["accounts.row.Everyday checking"].firstMatch
        XCTAssertTrue(checking.waitForExistence(timeout: 90), "Accounts did not open on the large sample")
        let avery = tree.outlineRows.containing(.any, identifier: "accounts.parent.Cash:Assets:Avery").firstMatch
        let cash = tree.outlineRows.containing(.any, identifier: "accounts.group.Cash").firstMatch
        XCTAssertTrue(avery.exists, "the sample's Avery is not a row of the outline")
        XCTAssertTrue(cash.exists, "Cash is not a row of the outline")
        let chosen = NSPredicate(format: "selected == true")
        let gone = NSPredicate(format: "exists == false")

        // The outline has the keyboard once it is in: Down chooses its first row, Cash, and
        // Down again Avery, beneath it. Left closes Avery; Right opens it again.
        app.typeKey(.downArrow, modifierFlags: [])
        wait(for: [expectation(for: chosen, evaluatedWith: cash)], timeout: 20)
        app.typeKey(.downArrow, modifierFlags: [])
        wait(for: [expectation(for: chosen, evaluatedWith: avery)], timeout: 20)
        app.typeKey(.leftArrow, modifierFlags: [])
        wait(for: [expectation(for: gone, evaluatedWith: checking)], timeout: 20)
        app.typeKey(.rightArrow, modifierFlags: [])
        XCTAssertTrue(checking.waitForExistence(timeout: 20), "Right did not open Avery")
        // Left closes it; Left again goes up to Cash; Left closes Cash; and from a closed row
        // at the top, Left gives the keyboard to the sidebar, whose Up moves to Statements.
        app.typeKey(.leftArrow, modifierFlags: [])
        wait(for: [expectation(for: gone, evaluatedWith: checking)], timeout: 20)
        app.typeKey(.leftArrow, modifierFlags: [])
        wait(for: [expectation(for: chosen, evaluatedWith: cash)], timeout: 20)
        app.typeKey(.leftArrow, modifierFlags: [])
        wait(for: [expectation(for: gone, evaluatedWith: avery)], timeout: 20)
        app.typeKey(.leftArrow, modifierFlags: [])
        app.typeKey(.upArrow, modifierFlags: [])
        waitForPlace(app, "Reports")

        // Accounts again: Cash as it was left, closed and chosen. Right opens it, and Avery
        // beneath it is still closed until Down and Right open it.
        app.typeKey("6", modifierFlags: .command)
        waitForPlace(app, "Accounts")
        XCTAssertTrue(cash.waitForExistence(timeout: 30))
        wait(for: [expectation(for: chosen, evaluatedWith: cash)], timeout: 20)
        XCTAssertFalse(avery.exists, "Cash was not remembered closed")
        app.typeKey(.rightArrow, modifierFlags: [])
        XCTAssertTrue(avery.waitForExistence(timeout: 20), "Right did not open Cash")
        XCTAssertFalse(checking.exists, "Avery was not remembered closed")
        app.typeKey(.downArrow, modifierFlags: [])
        wait(for: [expectation(for: chosen, evaluatedWith: avery)], timeout: 20)
        app.typeKey(.rightArrow, modifierFlags: [])
        XCTAssertTrue(checking.waitForExistence(timeout: 20), "Right did not open Avery")

        // Avery is a place of Cash and of Investments both, and each is its own row: closing
        // Cash's leaves Investments' open and not chosen; Investments' chosen is the one
        // chosen again after going away and coming Back.
        let investing = tree.outlineRows.containing(.any, identifier: "accounts.parent.Investments:Assets:Avery").firstMatch
        let brokerage = app.descendants(matching: .any)["accounts.row.Individual brokerage"].firstMatch
        XCTAssertTrue(investing.exists, "Investments' Avery is not a row of the outline")
        app.typeKey(.leftArrow, modifierFlags: [])
        wait(for: [expectation(for: gone, evaluatedWith: checking)], timeout: 20)
        XCTAssertTrue(brokerage.exists, "closing Cash's Avery closed Investments' too")
        XCTAssertFalse(investing.isSelected, "Investments' Avery is chosen with Cash's")
        // A click on the row's own words, which are where it can be clicked.
        app.descendants(matching: .any)["accounts.parent.Investments:Assets:Avery"].firstMatch.click()
        wait(for: [expectation(for: chosen, evaluatedWith: investing)], timeout: 20)
        XCTAssertFalse(avery.isSelected, "Cash's Avery is chosen with Investments'")
        app.typeKey("1", modifierFlags: .command)
        waitForPlace(app, "Home")
        app.typeKey("[", modifierFlags: .command)
        waitForPlace(app, "Accounts")
        wait(for: [expectation(for: chosen, evaluatedWith: investing)], timeout: 20)
        XCTAssertFalse(avery.isSelected, "Back chose Cash's Avery for Investments'")
        XCTAssertTrue(brokerage.exists, "Investments' Avery did not stay open")
        XCTAssertFalse(checking.exists, "Cash's Avery did not stay closed")
        // Cash's Avery open again, for what follows: Back brought Investments' Avery to the
        // middle, far down, so the outline is scrolled up to its top, where Cash's Avery is, to
        // click it (a positive scroll is up, as the test runner's own scrolls into view show).
        let averyWords = app.descendants(matching: .any)["accounts.parent.Cash:Assets:Avery"].firstMatch
        tree.scroll(byDeltaX: 0, deltaY: 5000)
        waitInView(averyWords, of: tree, in: app, "scrolling up did not bring Avery into view")
        averyWords.click()
        wait(for: [expectation(for: chosen, evaluatedWith: avery)], timeout: 20)
        app.typeKey(.rightArrow, modifierFlags: [])
        XCTAssertTrue(checking.waitForExistence(timeout: 20), "Right did not open Avery")

        // The filter: typed, then Down onto the first match, then Return opens it.
        let filter = app.textFields["accounts.filter"]
        filter.click()
        filter.typeText("Lot8")
        let lot = app.descendants(matching: .any)["accounts.row.Avery Property Lot8"].firstMatch
        let lotRow = tree.outlineRows.containing(.any, identifier: "accounts.row.Avery Property Lot8").firstMatch
        XCTAssertTrue(lot.waitForExistence(timeout: 20), "the filter did not find the account")
        XCTAssertFalse(checking.exists, "the filter left an account it does not match")
        filter.typeKey(.downArrow, modifierFlags: [])
        wait(for: [expectation(for: chosen, evaluatedWith: lotRow)], timeout: 20)
        app.typeKey(.return, modifierFlags: [])
        let name = app.staticTexts["account.name"]
        XCTAssertTrue(name.waitForExistence(timeout: 30), "Return did not open the account")
        waitFor(name, toSay: "Avery Property Lot8")
        // Where the ledger keeps it is never shown on its page, only offered in its name's help.
        XCTAssertFalse(app.staticTexts["account.ledger"].exists, "a ledger path is shown on the account's page")

        // Back: the whole tree, as it was left open, on the account it was left from, far
        // down, brought into view.
        app.typeKey("[", modifierFlags: .command)
        waitForPlace(app, "Accounts")
        XCTAssertTrue(lot.waitForExistence(timeout: 30), "Back did not return to the account's row")
        wait(for: [expectation(for: chosen, evaluatedWith: lotRow)], timeout: 20)
        XCTAssertTrue(checking.exists, "Back lost what was open")
        waitInView(lot, of: tree, in: app, "Back did not bring the account's row into view")
        app.terminate()
    }

    /// Waits for `row` of `outline` to be in view, where a click lands on it; if it never is,
    /// says where it was against what showed, with the window's whole hierarchy, so a failure
    /// explains itself.
    @MainActor
    private func waitInView(
        _ row: XCUIElement, of outline: XCUIElement, in app: XCUIApplication, _ message: String,
        timeout: TimeInterval = 20
    ) {
        let inView = expectation(for: NSPredicate(format: "hittable == true"), evaluatedWith: row)
        guard XCTWaiter().wait(for: [inView], timeout: timeout) != .completed else { return }
        let scroll = app.scrollViews.containing(.any, identifier: outline.identifier).firstMatch
        let place = """
            row \(row.identifier): \(row.exists ? "\(row.frame)" : "not there")
            outline: \(outline.frame)
            what shows of it (its scroll view): \(scroll.exists ? "\(scroll.frame)" : "not found")
            window: \(app.windows.firstMatch.frame)
            """
        let said = XCTAttachment(string: place)
        said.name = "Where the row was"
        said.lifetime = .keepAlways
        add(said)
        let hierarchy = XCTAttachment(string: app.debugDescription)
        hierarchy.name = "The window's hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)
        // The log is where a failure on CI is read: the outline's own part of the hierarchy.
        print("\(message)\n\(place)\n\(outline.debugDescription)")
        XCTFail("\(message)\n\(place)")
    }

    /// The Banks popover's Update now, once the engine may ask the banks and is not asking
    /// them already: the popover opened from the toolbar's item, and again when an engine
    /// started anew, its books' window drawn afresh, closed it.
    @MainActor
    private func updateNow(in app: XCUIApplication, timeout: TimeInterval = 90) -> XCUIElement {
        let status = app.buttons["sync.status"]
        let now = app.buttons["sync.now"]
        let deadline = Date.now.addingTimeInterval(timeout)
        while Date.now < deadline {
            if now.exists, now.isEnabled { return now }
            if !now.exists, !app.buttons["sync.settings"].exists, status.exists, status.isHittable {
                status.click()
            }
            _ = now.waitForExistence(timeout: 1)
        }
        return now
    }

    /// Waits until the window's title, which says where the window is, is `title`.
    @MainActor
    private func waitForPlace(_ app: XCUIApplication, _ title: String, timeout: TimeInterval = 30) {
        let there = expectation(for: NSPredicate(format: "title == %@", title), evaluatedWith: app.windows.firstMatch)
        wait(for: [there], timeout: timeout)
    }

    /// An account kept by hand, from its naming to its first count and a transaction added by
    /// hand, on the sample, which starts afresh at every launch: a cash jar is named on
    /// Accounts, opens, is counted, and stands on its count; File › New Transaction opens on it,
    /// Return adds nothing until there is an amount and a category, and Escape closes it.
    @MainActor
    func testAnAccountKeptByHandIsNamedCountedAndAddedTo() {
        let app = sample(startingOn: "accounts")
        let name = app.buttons["accounts.name"]
        XCTAssertTrue(name.waitForExistence(timeout: 60), "Accounts offers no naming")
        name.click()

        let field = app.textFields["name.name"]
        XCTAssertTrue(field.waitForExistence(timeout: 30), "the naming sheet did not open")
        app.radioButtons.matching(NSPredicate(format: "label BEGINSWITH 'Cash'")).firstMatch.click()
        field.click()
        field.typeText("Zq Jar")
        app.buttons["name.save"].click()

        // Named, it opens, kept by hand: it may be counted and added to.
        let count = app.buttons["account.count"]
        XCTAssertTrue(count.waitForExistence(timeout: 60), "the account named did not open as kept by hand")
        XCTAssertEqual(text(of: app.staticTexts["account.name"]), "Zq Jar")
        count.click()
        let balance = app.textFields["count.balance"]
        XCTAssertTrue(balance.waitForExistence(timeout: 30), "the count did not open")
        balance.click()
        balance.typeText("20.00")
        app.buttons["count.save"].click()
        let refusal = app.descendants(matching: .any)["count.refusal"].firstMatch
        XCTAssertTrue(
            balance.waitForNonExistence(timeout: 60),
            "the count was not saved: \(refusal.exists ? text(of: refusal) : "no refusal said")")
        // Its standing is said in the element's value or its label, as `text(of:)` reads it.
        let standing = app.descendants(matching: .any)["account.standing"].firstMatch
        let counted = Date().addingTimeInterval(60)
        while !text(of: standing).hasPrefix("As you counted it on"), Date() < counted {
            Thread.sleep(forTimeInterval: 0.5)
        }
        XCTAssertTrue(
            text(of: standing).hasPrefix("As you counted it on"), "\(text(of: standing)) is not as counted")

        // File › New Transaction (Command-N), on the account the window is on.
        app.menuBarItems["File"].click()
        let menuItem = app.menuItems["New Transaction…"]
        XCTAssertTrue(menuItem.waitForExistence(timeout: 10), "File has no New Transaction")
        XCTAssertTrue(menuItem.isEnabled, "New Transaction is not offered on an account kept by hand")
        menuItem.click()
        let sheet = app.sheets.firstMatch
        XCTAssertTrue(sheet.waitForExistence(timeout: 30), "New Transaction did not open")
        let save = sheet.buttons["Add Transaction"]
        XCTAssertTrue(
            save.waitForExistence(timeout: 30),
            "New Transaction says only: \(sheet.staticTexts.allElementsBoundByIndex.map(\.label))")
        XCTAssertFalse(save.isEnabled, "a transaction with no amount could be added")
        XCTAssertTrue(
            sheet.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'Zq Jar' OR value CONTAINS 'Zq Jar'")).firstMatch.exists,
            "New Transaction did not open on the account the window is on")
        app.typeKey(.escape, modifierFlags: [])
        XCTAssertTrue(sheet.waitForNonExistence(timeout: 30), "Escape did not close New Transaction")
    }

    /// Spending says the month by category; a category opens beside the list with the rows it
    /// is made of, which open in Transactions, narrowed to exactly them.
    @MainActor
    func testSpendingOpensACategorysRows() {
        let app = sample(startingOn: "spending:Housing")
        let total = app.staticTexts["spending.total"]
        XCTAssertTrue(total.waitForExistence(timeout: 60), "Spending did not open")
        XCTAssertNotNil(text(of: total).firstMatch(of: /\$\d/), "\(text(of: total)) is not a total")
        let show = app.buttons["spending.inspector.transactions"]
        XCTAssertTrue(show.waitForExistence(timeout: 30), "the category did not open beside the list")
        show.click()
        let summary = app.staticTexts["journal.summary"]
        XCTAssertTrue(summary.waitForExistence(timeout: 30), "Show in Transactions did not open the journal")
        XCTAssertTrue(app.buttons["Remove Housing, in Reports"].waitForExistence(timeout: 30), "the journal is not narrowed to the category")
    }

    /// Every screen stands at CI's window and at the least window Hearth allows, with its
    /// inspector open where it has one, and moving through the places by their keys: the app
    /// keeps running, and the footnote says what each figure rests on, whatever gives way.
    @MainActor
    func testEveryScreenStandsAtTheLeastWindowItsCaveatsSaid() {
        // Each screen opened, what its footnote must say, if anything, and what shows it is in.
        let screens: [(start: String, caveat: String?, shown: String)] = [
            ("overview:networth", "not reviewed yet", "overview.inspector.title"),
            ("spending:Groceries", "not reviewed yet", "spending.inspector.edit"),
            ("categories:Groceries", "Without", "categories.inspector.title"),
            ("transaction:Greenleaf Market", nil, "transactions.list"),
            ("holding:BIDX", nil, "price.title"),
        ]
        for size in ["1024x674", "1000x560"] {
            // At the least window, the screens whose footnote says what a figure rests on.
            for (index, screen) in screens.enumerated() where size == "1024x674" || screen.caveat != nil {
                let app = sample(startingOn: screen.start, size: size)
                let shown = app.descendants(matching: .any)[screen.shown].firstMatch
                XCTAssertTrue(shown.waitForExistence(timeout: 60), "\(screen.start) at \(size) did not open")
                if let caveat = screen.caveat {
                    let said = app.staticTexts.matching(
                        NSPredicate(format: "(identifier CONTAINS 'footnote' OR identifier CONTAINS 'freshness' OR identifier CONTAINS 'asOf') AND (value CONTAINS %@ OR label CONTAINS %@)", caveat, caveat)
                    ).firstMatch
                    if !said.waitForExistence(timeout: 20) { print(app.debugDescription) }
                    XCTAssertTrue(said.exists, "\(screen.start) at \(size): the footnote does not say \(caveat)")
                }
                // Through every place by its key and back, the window settling at each, from
                // the first screen of each size, with its inspector open.
                for key in index == 0 ? ["1", "2", "3", "4", "5", "6", "1"] : [] {
                    app.typeKey(key, modifierFlags: .command)
                    RunLoop.current.run(until: Date().addingTimeInterval(0.8))
                    XCTAssertEqual(app.state, .runningForeground, "\(screen.start) at \(size): the app stopped after Command-\(key)")
                }
                app.terminate()
            }
        }
    }

    /// How a category counts changes the books: the screen says they are being worked out and
    /// shows the figures once they are, and "as its name says" gives them back.
    @MainActor
    func testACategoryCountsAsAnotherKindAndBack() {
        let app = sample(startingOn: "categories:Groceries")
        let total = app.staticTexts["categories.total"]
        XCTAssertTrue(total.waitForExistence(timeout: 60), "Categories did not open")
        let before = text(of: total)
        let kind = app.descendants(matching: .any)["categories.inspector.kind"].firstMatch
        XCTAssertTrue(kind.waitForExistence(timeout: 30), "Groceries has no Counts as")
        kind.click()
        let notSpending = app.menuItems["Not spending"]
        XCTAssertTrue(notSpending.waitForExistence(timeout: 10), "Counts as offers no Not spending")
        notSpending.click()

        // Once the books are worked out again, what counts as spending is less by Groceries,
        // and who decided says so.
        let set = app.staticTexts["categories.inspector.kindSet"]
        let deadline = Date().addingTimeInterval(90)
        while text(of: total) == before || text(of: set) != "Set by a member", Date() < deadline {
            XCTAssertFalse(app.staticTexts["categories.inspector.kindRefused"].exists, "the kind was refused")
            RunLoop.current.run(until: Date().addingTimeInterval(0.5))
        }
        XCTAssertNotEqual(text(of: total), before, "spending did not change once the books were worked out")
        XCTAssertEqual(text(of: set), "Set by a member")
        XCTAssertFalse(
            app.descendants(matching: .any)["categories.recomputing"].firstMatch.exists,
            "the books still say they are being worked out")

        kind.click()
        let named = app.menuItems["As Its Name Says"]
        XCTAssertTrue(named.waitForExistence(timeout: 10), "Counts as offers no way back")
        named.click()
        let back = Date().addingTimeInterval(90)
        while text(of: total) != before, Date() < back {
            RunLoop.current.run(until: Date().addingTimeInterval(0.5))
        }
        XCTAssertEqual(text(of: total), before, "as its name says did not give the books back")
    }

    /// A category opened from Spending is opened on Categories, beside its list.
    @MainActor
    func testSpendingsEditCategoryOpensItInCategories() {
        let app = sample(startingOn: "spending:Housing")
        let edit = app.buttons["spending.inspector.edit"]
        XCTAssertTrue(edit.waitForExistence(timeout: 60), "the category did not open beside Spending's list")
        edit.click()
        let title = app.staticTexts["categories.inspector.title"]
        if !title.waitForExistence(timeout: 30) {
            // Where everything was, to say what the click on Edit Category met.
            print(app.debugDescription)
        }
        XCTAssertTrue(title.exists, "Edit Category did not open Categories beside the category")
        XCTAssertEqual(text(of: title), "Housing")
    }

    /// A category is renamed from beside the list; a name no name may be is refused in a
    /// sentence beside the field, and Undo in its history takes the rename back.
    @MainActor
    func testACategoryIsRenamedRefusedAndTakenBack() {
        let app = sample(startingOn: "categories:Groceries")
        let field = app.textFields["categories.inspector.name"]
        XCTAssertTrue(field.waitForExistence(timeout: 60), "Groceries did not open beside the list")
        type("", into: field, in: app)
        let refused = app.staticTexts["categories.inspector.name.refused"]
        XCTAssertTrue(refused.waitForExistence(timeout: 20), "an empty name was not refused in words")
        XCTAssertTrue(text(of: refused).contains("at least one letter"), "it said \(text(of: refused))")

        type("Food shop", into: field, in: app)
        let renamed = app.descendants(matching: .any)["categories.category.Food shop"].firstMatch
        XCTAssertTrue(renamed.waitForExistence(timeout: 20), "the list does not read the new name")
        XCTAssertFalse(refused.exists, "the refusal stayed after a name that was saved")

        let undo = app.buttons["categories.inspector.undo"].firstMatch
        XCTAssertTrue(undo.waitForExistence(timeout: 20), "the rename has no Undo in its history")
        reveal(undo, in: app)
        undo.click()
        let back = app.descendants(matching: .any)["categories.category.Groceries"].firstMatch
        if !back.waitForExistence(timeout: 20) {
            print(app.debugDescription)
        }
        XCTAssertTrue(back.exists, "Undo did not take the rename back")
    }

    /// Coffee merged into Dining, after what a merge does is said: Dining opens, including
    /// Coffee, whose row leaves the list once the books are worked out; Undo in Dining's
    /// history gives Coffee back.
    @MainActor
    func testACategoryIsMergedIntoAnotherAndTakenBack() {
        let app = sample(startingOn: "categories:Coffee")
        let merge = app.descendants(matching: .any)["categories.inspector.merge"].firstMatch
        XCTAssertTrue(merge.waitForExistence(timeout: 60), "Coffee has no Merge into")
        reveal(merge, in: app)
        merge.click()
        let dining = app.menuItems["Dining"]
        XCTAssertTrue(dining.waitForExistence(timeout: 10), "Merge into offers no Dining")
        dining.click()
        XCTAssertTrue(
            app.staticTexts["categories.inspector.mergeNotice"].waitForExistence(timeout: 10),
            "the merge was not explained before it was made")
        let confirm = app.buttons["categories.inspector.mergeConfirm"]
        reveal(confirm, in: app)
        confirm.click()

        let includes = app.staticTexts["categories.inspector.includes"]
        let coffee = app.descendants(matching: .any)["categories.category.Coffee"].firstMatch
        let deadline = Date().addingTimeInterval(90)
        while !includes.exists || coffee.exists, Date() < deadline {
            XCTAssertFalse(app.staticTexts["categories.inspector.mergeRefused"].exists, "the merge was refused")
            RunLoop.current.run(until: Date().addingTimeInterval(0.5))
        }
        XCTAssertEqual(text(of: app.staticTexts["categories.inspector.title"]), "Dining")
        XCTAssertEqual(text(of: includes), "Includes Coffee")
        XCTAssertFalse(coffee.exists, "Coffee is still listed once merged")

        let undo = app.buttons["categories.inspector.undo"].firstMatch
        XCTAssertTrue(undo.waitForExistence(timeout: 20), "the merge has no Undo in Dining's history")
        reveal(undo, in: app)
        undo.click()
        if !coffee.waitForExistence(timeout: 90) {
            print(app.debugDescription)
        }
        XCTAssertTrue(coffee.exists, "Undo did not give Coffee back")
    }

    /// A category is made from the list's head by the name a member types after its section's
    /// root: it is listed and opens beside the list, where, made in hearth with nothing booked
    /// to it, it is removed, and over the list it says so.
    @MainActor
    func testACategoryIsMadeShownAndRemoved() {
        let app = sample(startingOn: "categories")
        let new = app.buttons["categories.newCategory"]
        XCTAssertTrue(new.waitForExistence(timeout: 60), "Categories offers no New Category")
        new.click()
        let name = app.textFields["categories.newCategory.name"]
        XCTAssertTrue(name.waitForExistence(timeout: 10), "New Category asks for no name")
        XCTAssertEqual(text(of: app.staticTexts["categories.newCategory.root"]), "Expenses:")
        type("Hobbies", into: name, in: app)

        let listed = app.descendants(matching: .any)["categories.category.Hobbies"].firstMatch
        let title = app.staticTexts["categories.inspector.title"]
        let deadline = Date().addingTimeInterval(90)
        while !(listed.exists && title.exists && text(of: title) == "Hobbies"), Date() < deadline {
            XCTAssertFalse(app.staticTexts["categories.newCategory.refused"].exists, "the category was refused")
            RunLoop.current.run(until: Date().addingTimeInterval(0.5))
        }
        XCTAssertTrue(listed.exists, "the category made is not listed")
        XCTAssertEqual(text(of: title), "Hobbies", "the category made did not open beside the list")

        let remove = app.buttons["categories.inspector.remove"]
        XCTAssertTrue(remove.waitForExistence(timeout: 10), "a category made in hearth offers no Remove")
        reveal(remove, in: app)
        remove.click()
        let notice = app.staticTexts["categories.notice.text"]
        XCTAssertTrue(notice.waitForExistence(timeout: 30), "nothing said the category was removed")
        XCTAssertEqual(text(of: notice), "Removed Hobbies")
        XCTAssertFalse(app.staticTexts["categories.inspector.removeRefused"].exists, "the removal was refused")
        let gone = Date().addingTimeInterval(90)
        while listed.exists, Date() < gone {
            RunLoop.current.run(until: Date().addingTimeInterval(0.5))
        }
        XCTAssertFalse(listed.exists, "the category removed is still listed")
    }

    /// Home's net worth opens what it is made of beside it, whose groups open the balance
    /// sheet.
    @MainActor
    func testHomesNetWorthOpensWhatItIsMadeOf() {
        let app = sample(startingOn: "overview")
        let netWorth = app.descendants(matching: .any)["overview.netWorth"].firstMatch
        XCTAssertTrue(netWorth.waitForExistence(timeout: 60), "no net worth appeared within a minute")
        netWorth.click()
        let cash = app.buttons["overview.inspector.group.Cash"]
        XCTAssertTrue(cash.waitForExistence(timeout: 20), "net worth did not open what it is made of")
        cash.click()
        let sheet = app.descendants(matching: .any)["statements.sheet"].firstMatch
        XCTAssertTrue(sheet.waitForExistence(timeout: 30), "a group of net worth did not open the balance sheet")

    }

    /// Home's latest rows are the five the answer sent, in its order, each drawn once: the
    /// sample's two of Nov 21 and one each of Nov 15, 13 and 11, whose places in the journal of
    /// their own days repeat. Each opens Transactions on its own day with itself chosen.
    @MainActor
    func testHomesLatestRowsAreTheAnswersEachOpeningItsOwn() {
        let app = sample(startingOn: "overview")
        let payees = ["Greenleaf Market", "Kibble Co", "Example Employer", "Northside Parking", "Paws Clinic"]
        let first = app.buttons["overview.latest.row.0"]
        XCTAssertTrue(first.waitForExistence(timeout: 60), "Home lists no latest rows")
        let drawn = (0..<5).map { app.buttons["overview.latest.row.\($0)"].label }
        XCTAssertEqual(drawn.map { $0.components(separatedBy: ", ").first ?? "" }, payees, "Home drew \(drawn)")
        XCTAssertFalse(app.buttons["overview.latest.row.5"].exists, "Home drew more rows than the answer sent")

        for (index, payee) in payees.enumerated() {
            let row = app.buttons["overview.latest.row.\(index)"]
            XCTAssertTrue(row.waitForExistence(timeout: 30), "Back did not return to Home's latest rows")
            // The page scrolled until the row is wholly above the footnote, as a person would
            // scroll to it in a window too short to show it.
            let page = app.scrollViews.containing(.button, identifier: "overview.latest.row.0").firstMatch
            let foot = app.staticTexts["overview.freshness"].firstMatch
            var tries = 0
            var step: CGFloat = -80
            while foot.exists, row.frame.maxY > foot.frame.minY - 4, tries < 12 {
                let before = row.frame.maxY
                page.scroll(byDeltaX: 0, deltaY: step)
                // Whichever way a wheel's sign scrolls here, the row is to move up.
                if row.frame.maxY > before { step = -step }
                tries += 1
            }
            row.click()
            let chosen = app.descendants(matching: .any)["transactions.list"].firstMatch
                .descendants(matching: .any)
                .matching(NSPredicate(format: "selected == true"))
                .containing(NSPredicate(format: "label == %@ OR value == %@", payee, payee)).firstMatch
            if !chosen.waitForExistence(timeout: 30) {
                print(app.debugDescription)
            }
            XCTAssertTrue(chosen.exists, "\(payee) did not open in Transactions chosen")
            app.typeKey("[", modifierFlags: .command)
        }
    }

    /// Scrolls the inspector until `element` can be clicked, as a person scrolls to it in a
    /// window too short to show it.
    @MainActor
    private func reveal(_ element: XCUIElement, in app: XCUIApplication) {
        let scroll = app.scrollViews["inspector.scroll"].firstMatch
        var tries = 0
        var step: CGFloat = -80
        while !element.isHittable, scroll.exists, tries < 12 {
            let before = element.frame.minY
            scroll.scroll(byDeltaX: 0, deltaY: step)
            // Whichever way a wheel's sign scrolls here, the element is to move up.
            if element.frame.minY > before { step = -step }
            tries += 1
        }
    }

    /// Replaces what a field holds with `words` and presses Return, the field given the
    /// keyboard first, however many clicks the window takes to give it.
    @MainActor
    private func type(_ words: String, into field: XCUIElement, in app: XCUIApplication) {
        field.click()
        if (field.value(forKey: "hasKeyboardFocus") as? Bool) != true { field.click() }
        app.typeKey("a", modifierFlags: .command)
        app.typeKey(.delete, modifierFlags: [])
        if !words.isEmpty { app.typeText(words) }
        app.typeKey(.return, modifierFlags: [])
    }

    /// The window opens wholly on its screen at its default size, however small the screen: on
    /// a 1024-point screen a window wider than it once opened centred, its sidebar under the
    /// leading edge and its toolbar's last control past the trailing one.
    @MainActor
    func testTheWindowOpensWhollyOnItsScreen() {
        let app = sample(startingOn: "overview")
        let sidebar = app.descendants(matching: .any)["sidebar.overview"].firstMatch
        guard sidebar.waitForExistence(timeout: 60) else {
            // Where everything is, to say whether the books opened without their sidebar.
            print(app.debugDescription)
            XCTFail("the books did not open, or opened without the sidebar")
            return
        }
        let screen = XCUIScreen.main.screenshot().image.size
        let window = app.windows.firstMatch.frame
        XCTAssertGreaterThanOrEqual(window.minX, 0, "the window hangs off the leading edge: \(window)")
        XCTAssertLessThanOrEqual(window.maxX, screen.width, "the window hangs off the trailing edge: \(window)")
        XCTAssertLessThanOrEqual(window.maxY, screen.height, "the window hangs off the bottom: \(window)")
        XCTAssertTrue(sidebar.isHittable, "the sidebar cannot be clicked")
        // The toolbar's last item is drawn once the banks have answered, which can be a moment
        // after the sidebar: waited for, then held to being on the screen.
        let banks = app.buttons["sync.status"]
        let shown = expectation(for: NSPredicate(format: "isHittable == true"), evaluatedWith: banks)
        if XCTWaiter().wait(for: [shown], timeout: 30) != .completed {
            XCTFail("the toolbar's Banks item cannot be clicked: \(banks.exists ? "\(banks.frame)" : "not there")")
        }
    }

    /// The day the sample stands on for the tests that work its Review. The sample is drawn
    /// back from the day it is opened, so what waits in it changes from day to day; on this day
    /// Avery's queue is Kibble Co, a group of one, and Greenleaf Market, a guess.
    private let sampleDay = "2026-11-22"

    /// The sample as it stood on `sampleDay`, opened straight onto a screen, in a data
    /// directory of no household's.
    @MainActor
    private func sample(startingOn screen: String, size: String? = nil, extra: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = "/var/empty/no-hearth-\(UUID().uuidString)"
        app.launchArguments += ["-openBooks", "sample", "-sampleAsOf", sampleDay, "-startScreen", screen]
        if let size { app.launchArguments += ["-windowSize", size] }
        app.launchArguments += extra
        app.launch()
        return app
    }

    /// The first whole number in a piece of text.
    /// How many rows wait in Review, as the progress beside the row in front says it, which is
    /// there whether the queue beside it is shown or folded away.
    @MainActor
    private func progress(in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any)["review.progress"].firstMatch
    }

    private func count(in text: String) -> Int? {
        text.firstMatch(of: /\d[\d,]*/).flatMap { Int($0.output.replacingOccurrences(of: ",", with: "")) }
    }

    /// Waits until what `element` says begins with `words`, as Review's progress says how many
    /// wait before where the row in front is.
    @MainActor
    private func waitFor(_ element: XCUIElement, toBegin words: String, timeout: TimeInterval = 30) {
        let said = expectation(for: NSPredicate(format: "label BEGINSWITH %@", words + ","), evaluatedWith: element)
        wait(for: [said], timeout: timeout)
    }

    /// What the keyboard test's screen offered as it last sent Command-Z (`waitFor(_:toSay:toBegin:telling:)`).
    private var offered = ""

    /// Waits until `element` says `words`, or begins with them: one that never does fails
    /// saying what it read instead and what each key did meanwhile, as `app`, launched with
    /// `-recordKeys YES`, recorded it (`KeyRecord`), so the failure names its cause.
    @MainActor
    private func waitFor(
        _ element: XCUIElement, toSay words: String? = nil, toBegin start: String? = nil, telling app: XCUIApplication,
        timeout: TimeInterval = 30
    ) {
        let predicate =
            start.map { NSPredicate(format: "label BEGINSWITH %@", $0 + ",") }
            ?? NSPredicate(format: "value == %@ OR label == %@", words ?? "", words ?? "")
        let said = XCTNSPredicateExpectation(predicate: predicate, object: element)
        guard XCTWaiter().wait(for: [said], timeout: timeout) != .completed else { return }
        let read = element.exists ? text(of: element) : "nothing, being gone"
        let record = app.descendants(matching: .any)["debug.keys"].firstMatch
        // Read as any text is: its value, else its label.
        let keys = record.exists ? text(of: record) : "no record"
        // 4 is running in the foreground (`XCUIApplication.State`).
        XCTFail(
            "\(element) never said \(words ?? start ?? ""): it read \(read), the app's state \(app.state.rawValue), and before Command-Z \(offered). What the keys did:\n\(keys)")
    }

    /// Waits until a row of the journal is gone from it, as it goes once the books are recomputed
    /// with what was decided: on a runner whose every look at the window takes seconds, the
    /// recompute that brings it can take most of a minute, so it is given two. At each look
    /// the journal's own count of what waits, and its summary, are noted beside whether the row
    /// is still there, so a row the journal still lists after its count dropped (a list that
    /// was not drawn again) is told apart from a journal not asked again; and the window's
    /// whole tree is printed when it never goes.
    @MainActor
    private func waitUntilGone(_ row: XCUIElement, from app: XCUIApplication, timeout: TimeInterval = 120) {
        let start = Date()
        var looks: [String] = []
        while true {
            let there = row.exists
            let elapsed = Int(Date().timeIntervalSince(start))
            let chip = app.buttons["journal.show.unreviewed"]
            let waiting = chip.exists ? "\(chip.value ?? "no value")" : "no chip"
            let summary = app.staticTexts["journal.summary"]
            let said = summary.exists ? text(of: summary) : "no summary"
            // The sidebar's count is the Overview's, asked again as the recompute ends.
            let review = app.descendants(matching: .any)["sidebar.review"].firstMatch
            let sidebar = review.exists ? "\(review.value ?? "") \(review.label)" : "no sidebar"
            looks.append("\(elapsed)s: row \(there ? "listed" : "gone"), Not reviewed \(waiting), sidebar \(sidebar), \(said)")
            if !there {
                print("The row went after \(elapsed)s:\n" + looks.joined(separator: "\n"))
                return
            }
            if Date().timeIntervalSince(start) > timeout { break }
            Thread.sleep(forTimeInterval: 1)
        }
        print(app.windows.firstMatch.debugDescription)
        let record = app.descendants(matching: .any)["debug.keys"].firstMatch
        let journal = record.exists ? text(of: record) : "no record"
        XCTFail(
            "the row never left the journal; at each look:\n" + looks.joined(separator: "\n")
                + "\nWhat the journal asked and showed:\n" + journal)
    }

    /// Waits until `element` says `words`.
    @MainActor
    private func waitFor(_ element: XCUIElement, toSay words: String, timeout: TimeInterval = 30) {
        let said = expectation(
            for: NSPredicate(format: "value == %@ OR label == %@", words, words), evaluatedWith: element)
        wait(for: [said], timeout: timeout)
    }

    /// The first run is the window's own, so the app quits from it as from anywhere else.
    @MainActor
    func testTheAppQuitsFromTheStartScreen() {
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = "/var/empty/no-hearth-\(UUID().uuidString)"
        app.launch()
        XCTAssertTrue(app.buttons["start.sample"].waitForExistence(timeout: 20), "no start screen")

        app.menuBarItems["Hearth"].click()
        app.menuItems["Quit Hearth"].click()

        XCTAssertTrue(app.wait(for: .notRunning, timeout: 20), "the app did not quit from its start screen")
    }

    /// The journal lists the household's rows, narrows to words, and an account opens from
    /// Accounts with its balance to the cent.
    @MainActor
    private func assertTransactionsAndAnAccount(in app: XCUIApplication) {
        app.descendants(matching: .any)["sidebar.transactions"].firstMatch.click()
        let market = payee("Cobble Street Market", in: app)
        XCTAssertTrue(market.waitForExistence(timeout: 30), "the journal did not list a known row")
        XCTAssertTrue(payee("Quill Bookshop", in: app).exists)

        // The words are typed above the journal, where they stay said; never in the toolbar.
        let search = app.textFields["journal.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 20), "the journal has no field for words")
        search.click()
        search.typeText("quill")
        let gone = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: market)
        wait(for: [gone], timeout: 20)
        XCTAssertTrue(payee("Quill Bookshop", in: app).exists, "narrowing lost the row it was for")

        app.descendants(matching: .any)["sidebar.accounts"].firstMatch.click()
        let row = app.descendants(matching: .any)["accounts.row.Everyday checking"].firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 30), "Accounts does not list the account")
        row.click()
        let balance = app.staticTexts["account.balance"]
        XCTAssertTrue(balance.waitForExistence(timeout: 30), "the account did not open")
        XCTAssertEqual(text(of: balance), "$3,250.40")
        let standing = app.descendants(matching: .any)["account.standing"].firstMatch
        XCTAssertTrue(text(of: standing).hasPrefix("Matches bank"), "\(text(of: standing)) is not a match")
        app.descendants(matching: .any)["sidebar.overview"].firstMatch.click()
    }

    /// A row of the journal, by its payee.
    @MainActor
    private func payee(_ name: String, in app: XCUIApplication) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "identifier == 'journal.payee' AND value == %@", name)).firstMatch
    }

    @MainActor
    private func signIn(_ app: XCUIApplication, username: String?, password: String) {
        if let username {
            let field = app.textFields["signIn.username"]
            field.click()
            field.typeText(username)
        }
        let secret = app.secureTextFields["signIn.password"]
        secret.click()
        secret.typeText(password + "\r")
    }

    /// An admin of a household with no ledger is asked once whether they keep one, checks its
    /// file, brings it in, says whose each of its accounts is, one of them held with the other
    /// member, matches each connected account to the ledger's, and lands on the Overview with
    /// the books the ledger and the banks make together.
    ///
    /// The household is a second copy of the one `tests/native/on_disk.py` writes, with the
    /// ledger it writes beside it from what its bank sent (`--ledger`), which CI names to the
    /// test runner (`TEST_RUNNER_HEARTH_FIXTURE_LEDGER_DATA_DIR`, `..._LEDGER`). The file is
    /// handed over by `-ledgerFile` in place of the open panel.
    @MainActor
    func testALedgerIsBroughtInAndItsAccountsMatched() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let household = environment["HEARTH_FIXTURE_LEDGER_DATA_DIR"],
            let ledger = environment["HEARTH_FIXTURE_LEDGER"],
            let password = environment["HEARTH_FIXTURE_PASSWORD"]
        else {
            throw XCTSkip("no fixture household with a ledger was made for this run")
        }
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = household
        app.launchEnvironment["HEARTH_SIGN_IN_PASSWORD"] = password
        app.launchArguments += [
            "-openBooks", "own", "-signInAs", "avery", "-ledgerFile", ledger, "-windowSize", "1180x740",
        ]
        app.launch()

        let element = { (identifier: String) in app.descendants(matching: .any)[identifier].firstMatch }
        XCTAssertTrue(element("ledger.yes").waitForExistence(timeout: 90), "nobody was asked about a ledger")
        element("ledger.continue").click()

        let summary = element("ledger.summary")
        XCTAssertTrue(summary.waitForExistence(timeout: 60), "the ledger's check did not appear")
        XCTAssertTrue(text(of: summary).contains("entries"), "\(text(of: summary)) does not count its entries")
        XCTAssertTrue(element("ledger.unused").exists, "the lines hearth does not use were not said")
        element("ledger.continue").click()

        XCTAssertTrue(element("ledger.once").waitForExistence(timeout: 20), "bringing it in was not confirmed first")
        element("ledger.bringIn").click()

        // Whose each of the ledger's accounts is: each starts as Avery's, and the holiday
        // savings, which the ledger alone keeps, is made Avery's and Blake's.
        let assign = element("ledger.assign")
        XCTAssertTrue(assign.waitForExistence(timeout: 120), "whose the accounts are was not asked")
        XCTAssertTrue(element("ledger.setAll.Assets:Larkspur").exists, "a group could not be set at once")
        let holiday = element("ledger.owner.Assets:Larkspur:Holiday")
        XCTAssertEqual(holiday.value as? String, "Yours")
        holiday.click()
        app.menuItems["Joint, you and Blake"].click()
        XCTAssertEqual(holiday.value as? String, "Joint, you and Blake")
        assign.click()

        let match = element("ledger.match")
        XCTAssertTrue(match.waitForExistence(timeout: 120), "matching did not follow the import")
        XCTAssertTrue(element("ledger.account.Everyday checking").exists)
        match.click()

        let matched = element("ledger.matched")
        XCTAssertTrue(matched.waitForExistence(timeout: 120), "what was matched was not said")
        XCTAssertTrue(text(of: matched).contains("3 of 3 accounts matched"), "it says \(text(of: matched))")
        element("ledger.openBooks").click()

        XCTAssertTrue(element("ledger.sheet").waitForNonExistence(timeout: 20), "the sheet stayed up")
        // The household's own, and the holiday savings Avery holds with Blake now, once the
        // books are worked out again behind the sheet, as they are after each act.
        let netWorth = app.descendants(matching: .any)["overview.netWorth"].firstMatch
        XCTAssertTrue(netWorth.waitForExistence(timeout: 60), "no net worth appeared within a minute")
        let deadline = Date().addingTimeInterval(90)
        while text(of: netWorth) != "$21,288", Date() < deadline {
            RunLoop.current.run(until: Date().addingTimeInterval(1))
        }
        XCTAssertEqual(text(of: netWorth), "$21,288")
    }

    /// The household's own net worth: the fixture's, in whole dollars, with no sample banner.
    @MainActor
    private func assertNetWorth(in app: XCUIApplication) {
        let netWorth = app.descendants(matching: .any)["overview.netWorth"].firstMatch
        XCTAssertTrue(netWorth.waitForExistence(timeout: 60), "no net worth appeared within a minute")
        XCTAssertEqual(text(of: netWorth), "$21,038")
        XCTAssertFalse(app.staticTexts["sample.banner"].exists || app.otherElements["sample.banner"].exists)
    }

    /// What a piece of text says. On macOS the accessibility tree carries a SwiftUI `Text`'s
    /// string as its value and leaves its label empty, so the label is only a fallback.
    @MainActor
    private func text(of element: XCUIElement) -> String {
        if let value = element.value as? String, !value.isEmpty {
            return value
        }
        return element.label
    }
}
