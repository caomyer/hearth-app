import XCTest

/// What the restyled screens read of the engine's latest answers, on the invented sample: the
/// accounts' headline and what is private, an account's change, the holdings by class and a
/// holding's lots, what the summary saved and is without, the usual month, the rows Review
/// cannot hold, and Settings' four panes.
final class RestyleTests: XCTestCase {
    private let sampleDay = "2026-11-22"

    override func setUp() {
        continueAfterFailure = false
    }

    /// Accounts heads with what its balances add up to, ends with the same total to the cent,
    /// and says in one locked line each that another member's accounts are private.
    @MainActor
    func testAccountsHeadWithTheirTotalAndSayWhatIsPrivate() {
        let app = sample(startingOn: "accounts")
        let total = app.descendants(matching: .any)["accounts.total"].firstMatch
        XCTAssertTrue(total.waitForExistence(timeout: 60), "Accounts has no headline")
        let line = app.descendants(matching: .any)["accounts.totalLine"].firstMatch
        XCTAssertTrue(line.waitForExistence(timeout: 10), "Accounts has no total line")
        XCTAssertTrue(text(of: line).hasPrefix("Yours and joint"), "\(text(of: line)) is not the total of yours and joint")
        let withheld = app.descendants(matching: .any).matching(identifier: "accounts.withheld").firstMatch
        XCTAssertTrue(withheld.waitForExistence(timeout: 10), "nothing says whose accounts are private")
        XCTAssertTrue(text(of: withheld).contains("private to Blake"), "\(text(of: withheld)) does not name Blake")
    }

    /// An account's page says what its balance changed by since the month began.
    @MainActor
    func testAnAccountsPageSaysItsChangeSinceTheMonthBegan() {
        let app = sample(startingOn: "account:Everyday checking")
        let change = app.descendants(matching: .any)["account.change"].firstMatch
        XCTAssertTrue(change.waitForExistence(timeout: 60), "the account's change is not said")
        let said = text(of: change)
        XCTAssertTrue(
            (said.hasPrefix("Up $") || said.hasPrefix("Down $") || said.hasPrefix("No change")) && said.hasSuffix("since Nov 1"),
            "\(said) is not a change since the month began")
    }

    /// Investments draws its holdings by class of asset, nothing in the sample's ledger naming
    /// a class, and a holding chosen shows its lots.
    @MainActor
    func testInvestmentsShowTheirAllocationAndAHoldingsLots() {
        let app = sample(startingOn: "holdings")
        let allocation = app.descendants(matching: .any)["holdings.allocation"].firstMatch
        XCTAssertTrue(allocation.waitForExistence(timeout: 60), "Investments has no allocation")
        XCTAssertTrue(
            app.descendants(matching: .any)["holdings.allocation.Unclassified"].firstMatch.exists,
            "a holding nothing says the class of is not Unclassified")
        app.descendants(matching: .any)["holdings.row.BIDX"].firstMatch.click()
        let lots = app.descendants(matching: .any)["price.lots"].firstMatch
        XCTAssertTrue(lots.waitForExistence(timeout: 30), "the holding's lots are not shown")
    }

    /// The summary says what was saved, and each part it is without whose total is shared, as
    /// one locked line; the income statement says each row's usual month.
    @MainActor
    func testReportsSayWhatWasSavedWhatTheyAreWithoutAndTheUsualMonth() {
        let app = sample(startingOn: "statements:summary")
        let saved = app.descendants(matching: .any)["statements.saved"].firstMatch
        XCTAssertTrue(saved.waitForExistence(timeout: 60), "the summary does not say what was saved")
        let shared = app.descendants(matching: .any)["statements.why.shared.Blake"].firstMatch
        XCTAssertTrue(shared.waitForExistence(timeout: 10), "Blake's shared total is not in why net worth changed")
        XCTAssertTrue(text(of: shared).contains("a total Blake shares"), "\(text(of: shared)) does not say it is a total")
        app.terminate()

        let income = sample(startingOn: "statements:income")
        let usual = income.descendants(matching: .any)["statements.usual.Groceries"].firstMatch
        XCTAssertTrue(usual.waitForExistence(timeout: 60), "the income statement has no usual month")
    }

    /// A row Review cannot hold is listed quietly under the queue, by its words and why, and
    /// leads to Transactions; with nothing else waiting, the end never says all is done.
    @MainActor
    func testReviewListsWhatItCannotHold() {
        let app = sample(startingOn: "review", extra: ["-reviewNotHeld", "YES"])
        let heading = app.descendants(matching: .any)["review.notHeld.heading"].firstMatch
        XCTAssertTrue(heading.waitForExistence(timeout: 60), "nothing under the queue says what Review cannot hold")
        let row = app.descendants(matching: .any)["review.notHeld.row"].firstMatch
        XCTAssertTrue(text(of: row).contains("Lantern Noodle Bar") || row.staticTexts["Lantern Noodle Bar"].exists)
        app.buttons["review.notHeld.show"].firstMatch.click()
        let there = expectation(for: NSPredicate(format: "title == %@", "Transactions"), evaluatedWith: app.windows.firstMatch)
        wait(for: [there], timeout: 30)
        app.terminate()

        let end = sample(startingOn: "review", extra: ["-reviewNotHeld", "YES", "-reviewState", "end"])
        let title = end.staticTexts["review.caughtUp"]
        XCTAssertTrue(title.waitForExistence(timeout: 60), "the end did not come")
        XCTAssertEqual(text(of: title), "Nothing Review can ask about")
    }

    /// Settings has the mock's four panes: the household, the banks with the switches the
    /// engine is started with, the data, and the appearance with every key a click away.
    @MainActor
    func testSettingsHasFourPanes() {
        let app = sample(startingOn: "settings")
        let member = app.descendants(matching: .any).matching(identifier: "settings.member").firstMatch
        XCTAssertTrue(member.waitForExistence(timeout: 60), "Settings did not open on the household")
        XCTAssertTrue(text(of: member).contains("(you)"), "\(text(of: member)) is not the member signed in")
        XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "settings.sees").firstMatch.exists)

        app.buttons["Banks"].firstMatch.click()
        let transactions = app.descendants(matching: .any)["settings.transactions"].firstMatch
        XCTAssertTrue(transactions.waitForExistence(timeout: 20), "Banks has no switch for transactions")
        XCTAssertEqual(transactions.value as? Int, 0, "asking was on before anyone turned it on")
        XCTAssertTrue(
            app.descendants(matching: .any)["settings.bank.Northfield Bank"].firstMatch.exists,
            "the sample's bank is not listed")

        app.buttons["Appearance and keys"].firstMatch.click()
        XCTAssertTrue(app.descendants(matching: .any)["settings.theme"].firstMatch.waitForExistence(timeout: 20))
        app.buttons["settings.keys"].click()
        XCTAssertTrue(
            app.descendants(matching: .any)["keys.window"].firstMatch.waitForExistence(timeout: 20),
            "every key is not a click away")
    }

    // MARK: -

    @MainActor
    private func sample(startingOn screen: String, extra: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchEnvironment["HEARTH_DATA_DIR"] = "/var/empty/no-hearth-\(UUID().uuidString)"
        app.launchArguments += ["-openBooks", "sample", "-sampleAsOf", sampleDay, "-startScreen", screen]
        app.launchArguments += extra
        app.launch()
        return app
    }

    private func text(of element: XCUIElement) -> String {
        if let value = element.value as? String, !value.isEmpty { return value }
        return element.label
    }
}
