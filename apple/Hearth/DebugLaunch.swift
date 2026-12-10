import AppKit
import Foundation
import HearthKit
import os

/// Ways to open a debug build straight onto a screen and a state, so each can be looked at
/// without a click: `-openBooks sample|own`, `-startScreen <screen>` (see `StartScreen`),
/// `-showSync YES`, `-signInProblem <problem>`, `-windowSize <width>x<height>` (with the sidebar at
/// the width it opens at, or `-sidebarWidth <points>`),
/// `-appearance light|dark`, `-firstReview YES` for a sample none of whose two years is
/// reviewed yet, `-sampleAsOf YYYY-MM-DD` for the sample as it stood that day, `-sampleAs <username>` to see
/// it as another of its members, `-sampleMany YES` for a sample of a hundred accounts more,
/// `-sampleSetAside <days>` for a sample with that many last days waiting for review, and, for a
/// household's own books, `-signInAs <username>` with the password in the environment's
/// `HEARTH_SIGN_IN_PASSWORD`; `-ledgerSheet <step>` with `-ledgerFile <path>` (see
/// `LedgerLaunch`); `-askAboutLedger NO`. A Release build reads none of them.
enum DebugLaunch {
    /// Draws the app light or dark whatever the Mac is set to, so each screen can be looked at
    /// both ways.
    @MainActor
    static func applyAppearance() {
        #if DEBUG
            switch UserDefaults.standard.string(forKey: "appearance") {
            case "dark": NSApplication.shared.appearance = NSAppearance(named: .darkAqua)
            case "light": NSApplication.shared.appearance = NSAppearance(named: .aqua)
            default: break
            }
        #endif
    }

    /// The books to open at once, instead of the ones chosen last time.
    static var books: Books? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "openBooks").flatMap(Books.init(rawValue:))
        #else
            nil
        #endif
    }

    /// Whether the sample is the one a first import leaves: two years, none of it reviewed
    /// (`hearth demo --first-review`), to look at Review the size of a real first import.
    static var firstReview: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "firstReview")
        #else
            false
        #endif
    }

    /// How many of the sample's last days wait for review, instead of its last week (`hearth
    /// demo --set-aside`), as a demonstration of Review wants more of it: `-sampleSetAside 21`.
    static var sampleSetAside: Int? {
        #if DEBUG
            let days = UserDefaults.standard.integer(forKey: "sampleSetAside")
            return days > 0 ? days : nil
        #else
            nil
        #endif
    }

    /// The day the sample stands on, instead of today (`hearth demo --as-of`), so what waits
    /// in its Review is the same whichever day it is opened, as the UI tests need.
    static var sampleAsOf: Day? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "sampleAsOf").flatMap(Day.init)
        #else
            nil
        #endif
    }

    /// Whether the sample holds a hundred and more accounts more, nested several levels deep,
    /// some closed and some empty (`hearth demo --many-accounts`), to look at Accounts the size
    /// of a long-kept ledger.
    static var sampleMany: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "sampleMany")
        #else
            false
        #endif
    }

    /// The member of the sample to see it as, instead of its first (`hearth demo --as`), so a
    /// joint account can be looked at as its other owner sees it.
    static var sampleAs: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "sampleAs")
        #else
            nil
        #endif
    }

    /// A sign-in to hand the engine instead of the one in the Keychain, which is left alone; for
    /// a first run, none, and the founder's kept in memory for this run alone.
    static var credentials: (any CredentialStore)? {
        #if DEBUG
            if firstRun != nil { return GivenSignIn(nil) }
            guard let username = UserDefaults.standard.string(forKey: "signInAs"),
                let password = ProcessInfo.processInfo.environment["HEARTH_SIGN_IN_PASSWORD"]
            else { return nil }
            return GivenSignIn(Credential(username: username, password: password))
        #else
            nil
        #endif
    }

    /// The first run, opened at a step on a household of its own that nothing on this Mac holds:
    /// the sample's throwaway one (`hearth demo --bridge --from-zero`), whose banks are hearth's
    /// stand-in for Plaid, pressed through to the step as a person would with invented names and
    /// keys. `-firstRun welcome`, `household`, `partner` (a partner added, seen from the
    /// household step again), `banks`, or `saved` (keys saved); with the founder's invented banks
    /// connected once founded (`--connected`), `connected` (the banks step listing them),
    /// `whose`, `categories`, `ready` and `books` (through it into the books); with none, `whose:none`, `categories:none` and
    /// `ready:none`; or a refusal of the engine's: `household:name`, `household:username`,
    /// `household:password`, `partner:taken`, `banks:malformed`, `whose:name` (a name too long),
    /// `whose:malformed` (a ledger name the books cannot keep) or `whose:twice` (two accounts kept
    /// at one ledger name).
    static var firstRun: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "firstRun")
        #else
            nil
        #endif
    }

    /// Whether the first run's throwaway household has its founder's invented banks connected
    /// once it is founded (`hearth demo --bridge --from-zero --connected`).
    static var firstRunConnected: Bool {
        guard let state = firstRun else { return false }
        return ["connected", "whose", "categories", "ready", "books"].contains(state)
            || ["whose:name", "whose:malformed", "whose:twice"].contains(state)
    }

    /// `-needsSignIn YES`: with the founder's invented banks connected as the first run's
    /// household is founded, the last of them then wants its member to sign in again
    /// (`hearth demo --bridge --from-zero --connected --needs-sign-in`).
    static var firstRunNeedsSignIn: Bool {
        #if DEBUG
            firstRunConnected && UserDefaults.standard.bool(forKey: "needsSignIn")
        #else
            false
        #endif
    }

    enum FirstRunPress {
        case primary, back
        /// What the person typed on the whose step, as `firstRunFill` says it.
        case fill
    }

    /// What a person typed on the way to the step: invented, and never a launch argument.
    struct FirstRunFill {
        var name = ""
        var username = ""
        var password = ""
        var partnerName: String?
        var partnerUsername: String?
        var clientID = ""
        var secret = ""
        /// On the whose step, by the order the accounts are listed: what each is called, and
        /// where the books keep it, as typed; the ledger names `whose` proposed are given.
        var whose: (_ proposed: [String]) -> (names: [Int: String], ledgers: [Int: String]) = { _ in ([:], [:]) }
    }

    static var firstRunFill: FirstRunFill {
        // At the welcome nothing is typed yet, so a test types every field as a person would.
        guard let state = firstRun, state != "welcome" else { return FirstRunFill() }
        var fill = FirstRunFill(name: "Avery Quill", username: "avery", password: "an invented passphrase")
        if firstRunConnected {
            // A partner, so an account may be joint.
            (fill.partnerName, fill.partnerUsername) = ("Blake Fenn", "blake")
        }
        switch state {
        case "household:name": fill.name = " "
        case "household:username": fill.username = "A"
        case "household:password": fill.password = "short"
        case "partner", "household:partner": (fill.partnerName, fill.partnerUsername) = ("Blake Fenn", "blake")
        // The founder's own username, which the household holds already.
        case "partner:taken": (fill.partnerName, fill.partnerUsername) = ("Blake Fenn", "avery")
        case "saved", "whose:none", "categories:none", "ready:none":
            (fill.clientID, fill.secret) = ("demo-invented-id", "demo-invented-secret")
        case "banks:malformed": (fill.clientID, fill.secret) = ("not a client id", "not a secret")
        case "whose:name":
            fill.whose = { _ in ([0: String(repeating: "Everyday ", count: 10)], [:]) }
        case "whose:malformed":
            fill.whose = { _ in ([:], [1: "Assets:Lakeside savings"]) }
        case "whose:twice":
            fill.whose = { proposed in ([:], proposed.isEmpty ? [:] : [1: proposed[0]]) }
        default: break
        }
        return fill
    }

    /// The presses that reach the step asked for, from the welcome: once a launch, so a first
    /// run taken up again, as its engine starts again approved for more, is not pressed on.
    @MainActor static var firstRunPresses: [FirstRunPress] {
        guard !pressed else { return [] }
        pressed = true
        return presses
    }

    @MainActor private static var pressed = false

    private static var presses: [FirstRunPress] {
        let toBanks: [FirstRunPress] = [.primary, .primary]
        let saved = toBanks + [.primary]
        // With banks connected as founded, the keys are saved already: on from the banks.
        let toWhose = toBanks + [.primary]
        return switch firstRun {
        case "household", "household:partner": [.primary]
        case "household:name", "household:username", "household:password", "partner:taken", "banks", "connected": toBanks
        case "partner": [.primary, .primary, .back]
        case "saved", "banks:malformed": saved
        case "whose": toWhose
        case "whose:name", "whose:malformed", "whose:twice": toWhose + [.fill, .primary]
        case "categories": toWhose + [.primary]
        case "ready": toWhose + [.primary, .primary]
        // Through the closing step into the books, on the household the first run founded.
        case "books": toWhose + [.primary, .primary, .primary]
        // Its keys skipped, and so no bank: on through every step into the books.
        case "books:unkeyed": toBanks + [.primary, .primary, .primary, .primary]
        case "whose:none": saved + [.primary]
        case "categories:none": saved + [.primary, .primary]
        case "ready:none": saved + [.primary, .primary, .primary]
        default: []
        }
    }

    /// For a first run: a folder of its own, which the throwaway household never writes in,
    /// so nothing the app remembers of it is kept under a folder anyone uses.
    static let firstRunSetup: Setup? = firstRun.map { _ in
        Setup(dataDirectory: FileManager.default.temporaryDirectory.appendingPathComponent("hearth-first-run-\(UUID().uuidString)"))
    }

    /// For a first run: the empty folder the throwaway household is founded in
    /// (`hearth demo --bridge --from-zero --dir`), so `hearth demo --link` can connect a bank to
    /// it and its engine can be started again; made at launch and removed as the app quits.
    static let firstRunDirectory: URL? = firstRun.map { _ in
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(
            "hearth-demo-\(UUID().uuidString)", isDirectory: true)
        try? FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        NotificationCenter.default.addObserver(
            forName: NSApplication.willTerminateNotification, object: nil, queue: nil
        ) { _ in
            LinkProcess.endAll()
            // Removed once the engines over it have ended, which they do only once the app has
            // gone and closed their end: by a process of its own, which outlives the app.
            let removing = Process()
            removing.executableURL = URL(fileURLWithPath: "/bin/sh")
            removing.arguments = ["-c", "sleep 10; rm -rf -- \"$0\"", directory.path]
            removing.standardOutput = FileHandle.nullDevice
            removing.standardError = FileHandle.nullDevice
            try? removing.run()
        }
        return directory
    }

    /// For a first run: what the app remembers, kept apart from a real launch's and forgotten
    /// at each launch.
    nonisolated(unsafe) static let firstRunDefaults: UserDefaults? = firstRun.map { _ in
        let name = "dev.hearth.first-run-debug"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return defaults
    }

    /// A ledger file to read in place of the one the open panel would ask for, so its sheets
    /// can be looked at, and tested, without a panel.
    static var ledgerFile: URL? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "ledgerFile").map { URL(fileURLWithPath: $0) }
        #else
            nil
        #endif
    }

    /// Whether an admin is asked once if they keep a ledger; `-askAboutLedger NO` leaves the
    /// question out, as a test about something else does.
    static var asksAboutLedger: Bool {
        #if DEBUG
            // A launch argument's NO arrives as text, which bool(forKey:) reads and a cast does not.
            UserDefaults.standard.object(forKey: "askAboutLedger") == nil
                || UserDefaults.standard.bool(forKey: "askAboutLedger")
        #else
            true
        #endif
    }

    /// `-settingsScrolled YES`: each Settings pane, once it is drawn, scrolled to its end, so
    /// what stops at the toolbar's foot can be looked at.
    static var settingsScrolled: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "settingsScrolled")
        #else
            false
        #endif
    }

    /// Whether the sync control opens how the banks stand once it knows, as a click on it does.
    static var showSync: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "showSync")
        #else
            false
        #endif
    }

    /// A refusal for the sign-in screen to say, whatever the engine said, so each can be looked
    /// at without being earned: `rejected`, `throttled`, `mustChangePassword` or
    /// `savedSignInFailed`.
    static var signInProblem: Session.SignInProblem? {
        #if DEBUG
            switch UserDefaults.standard.string(forKey: "signInProblem") {
            case "rejected": .rejected
            case "throttled": .throttled
            case "mustChangePassword": .mustChangePassword
            case "savedSignInFailed": .savedSignInFailed
            default: nil
            }
        #else
            nil
        #endif
    }

    /// `-forceSlide YES`: an inspector slides open even with the display asleep or a snapshot
    /// being drawn, so a snapshot can show that a slide the display stopped is set at its width
    /// (`InspectorSettle`).
    static var forceSlide: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "forceSlide")
        #else
            false
        #endif
    }

    /// `-openAtOnce YES`: an inspector opens at once, as it does with the display asleep, a
    /// snapshot being drawn or motion reduced, so a UI test with the display awake can see that
    /// path keep the window's size too (`Motion.slides`).
    static var openAtOnce: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "openAtOnce")
        #else
            false
        #endif
    }

    /// The size to draw the window at, its frame's, such as `1000x600` for the smallest.
    static var windowSize: CGSize? {
        #if DEBUG
            guard let given = UserDefaults.standard.string(forKey: "windowSize") else { return nil }
            let parts = given.split(separator: "x").compactMap { Double($0) }
            guard parts.count == 2 else { return nil }
            return CGSize(width: parts[0], height: parts[1])
        #else
            nil
        #endif
    }

    /// Puts the window at the size asked for, keeping its top left where it is.
    @MainActor
    static func applyWindowSize() {
        #if DEBUG
            guard let size = windowSize,
                let window = NSApplication.shared.windows.first(where: { $0.styleMask.contains(.resizable) && $0.isVisible })
            else { return }
            // A size asked for is this run's alone: the window's saved frame is left as it was,
            // so the next launch, and the next test, opens as it would have.
            window.setFrameAutosaveName("")
            var frame = window.frame
            frame.origin.y = frame.maxY - size.height
            frame.size = size
            // Wholly on its screen, whatever frame it was restored at: a window hanging off a
            // small screen's edge is not one whose layout can be looked at.
            if let visible = window.screen?.visibleFrame {
                frame.origin.x = max(visible.minX, min(frame.minX, visible.maxX - frame.width))
                frame.origin.y = max(visible.minY, min(frame.minY, visible.maxY - frame.height))
            }
            window.setFrame(frame, display: true)
            // The sidebar at its own width, never the one remembered from someone's last
            // dragging of it, and remembered by no one after: a state looked at twice is drawn
            // the same both times.
            if let split = sidebarSplit(in: window.contentView) {
                split.autosaveName = nil
                split.setPosition(sidebarWidth, ofDividerAt: 0)
            }
            // And held there, as a window on a screen too small for it to grow is: content that
            // asks for more than it is given then shows here as it would there, never hidden by
            // a window that quietly grew.
            window.maxSize = window.frame.size
            window.contentMaxSize = window.contentLayoutRect.size
        #endif
    }

    /// The split view between the sidebar and the screen beside it.
    @MainActor
    private static func sidebarSplit(in view: NSView?) -> NSSplitView? {
        guard let view else { return nil }
        if let split = view as? NSSplitView, split.isVertical, split.arrangedSubviews.count >= 2 { return split }
        for child in view.subviews {
            if let found = sidebarSplit(in: child) { return found }
        }
        return nil
    }
}

extension DebugLaunch {
    /// With a size asked for, the books' sidebar at the width it opens at, never one a person
    /// dragged it to in an earlier launch, and not kept for the next, so every snapshot draws
    /// alike (`apple/scripts/snapshots.sh`).
    @MainActor
    static func applySidebarWidth() {
        #if DEBUG
            guard windowSize != nil,
                let window = NSApplication.shared.windows.first(where: { $0.styleMask.contains(.resizable) && $0.isVisible }),
                let split = window.contentView.flatMap(splitView)
            else { return }
            split.autosaveName = nil
            split.setPosition(sidebarWidth, ofDividerAt: 0)
        #endif
    }

    /// The width a debug launch draws the sidebar at: the one it opens at, or another it may
    /// be dragged to, its widest say, asked for with `-sidebarWidth`.
    @MainActor
    static var sidebarWidth: CGFloat {
        let asked = UserDefaults.standard.double(forKey: "sidebarWidth")
        return asked > 0 ? min(max(asked, Sidebar.narrowest), Sidebar.widest) : Sidebar.width
    }

    /// The split view the books are drawn in, the sidebar its first pane.
    @MainActor
    private static func splitView(in view: NSView) -> NSSplitView? {
        if let split = view as? NSSplitView, split.isVertical { return split }
        for subview in view.subviews {
            if let found = splitView(in: subview) { return found }
        }
        return nil
    }
}

/// How Accounts opens in a debug build, so each of its states can be drawn without a click:
/// `-accountsFilter <words>` narrowed to those words, `-accountsShowQuiet YES` with closed and
/// empty accounts shown, `-accountsCollapsed YES` with every parent closed. None of them is
/// remembered. `-accountsForget YES` forgets what was.
enum AccountsLaunch {
    static var filter: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "accountsFilter")
        #else
            nil
        #endif
    }

    static var showsQuiet: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "accountsShowQuiet")
        #else
            false
        #endif
    }

    static var collapsed: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "accountsCollapsed")
        #else
            false
        #endif
    }

    /// `-accountsForget YES`: which places were closed, for every household, forgotten before
    /// the books open, so a test starts from a tree with everything open.
    static func forget() {
        #if DEBUG
            let defaults = UserDefaults.standard
            guard defaults.bool(forKey: "accountsForget") else { return }
            for key in defaults.dictionaryRepresentation().keys where key.hasPrefix("accounts closed ") {
                defaults.removeObject(forKey: key)
            }
        #endif
    }
}

/// The screen to open the books on, and what to open on it, from `-startScreen`:
///
/// - `overview`, `review`, `transactions`, `holdings`, `accounts`;
/// - `review:where`, Review's "Where did it go?";
/// - `review:row:<payee>`, Review on that row, and `review:choose:<payee>` with its category
///   chooser open;
/// - `transaction:<payee>`, Transactions with that entry open, beside its review when it waits
///   for one;
/// - `edit:<payee>`, Transactions with that entry open in its editor;
/// - `transactions:find:<words>`, Transactions narrowed to those words;
/// - `holding:<symbol>`, Holdings with that holding's price beside the list;
/// - `statements`, and `statements:<tab>` on its `summary`, `income`, `balance` or `years` tab;
/// - `account:<name>`, that account's page;
/// - `settings`, the Overview with the Settings window open over it, and `settings:<pane>` on
///   its `household`, `banks`, `data` (or `ledger`) or `appearance` pane.
///
/// An account, a holding, a row or an entry is found by its name once its screen is in.
enum StartScreen {
    private static var given: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "startScreen").map(canonical)
        #else
            nil
        #endif
    }

    /// A screen by the name a person reads, `home`, `investments`, `investment:<symbol>`,
    /// `reports` and `reports:<tab>`, as the name it had before, which every other name here
    /// is written in; the old names still work as they always did.
    private static func canonical(_ named: String) -> String {
        let renamed = [("home", "overview"), ("investments", "holdings"), ("investment:", "holding:"), ("reports", "statements")]
        for (new, old) in renamed where named == new || (new.hasSuffix(":") && named.hasPrefix(new)) || named.hasPrefix(new + ":") {
            return old + named.dropFirst(new.count)
        }
        return named
    }

    /// What follows `prefix` in the start screen asked for, when it starts so.
    private static func named(_ prefix: String) -> String? {
        guard let given, given.hasPrefix(prefix) else { return nil }
        return String(given.dropFirst(prefix.count))
    }

    static var requested: Place? {
        switch given {
        case let named? where named == "overview" || named == "settings" || named.hasPrefix("settings:"): .overview
        case let named? where named == "spending" || named.hasPrefix("spending:"): .spending
        case let named? where named == "categories" || named.hasPrefix("categories:"): .categories
        case let named? where named.hasPrefix("review"): .review
        case let named? where named.hasPrefix("transaction"): .transactions
        case let named? where named.hasPrefix("edit:"): .transactions
        case let named? where named.hasPrefix("holding"): .holdings
        case let named? where named.hasPrefix("statements"): .statements
        case let named? where named.hasPrefix("account"): .accounts
        default: nil
        }
    }

    /// Whether Home opens with what its net worth is made of beside it: `home:networth`.
    static var homeNetWorth: Bool { given == "overview:networth" }

    /// Whether the Settings window opens over the books.
    static var settings: Bool { given == "settings" || given?.hasPrefix("settings:") == true }

    /// The pane the Settings window opens on: `settings:household`, `settings:banks`,
    /// `settings:data` or `settings:appearance`, and `settings:ledger`, the Data pane, by the
    /// name its ledger's pane had.
    static var settingsPane: SettingsPane? {
        guard let pane = named("settings:") else { return nil }
        return pane == "ledger" ? .data : SettingsPane(rawValue: pane)
    }

    /// Whether Review opens on the first row "Where did it go?" asks.
    static var elsewhere: Bool { given == "review:where" }

    /// The row Review opens on, by its payee, and whether its category chooser opens with it.
    static var reviewRow: (payee: String, choosing: Bool)? {
        if let payee = named("review:row:") { return (payee, false) }
        if let payee = named("review:choose:") { return (payee, true) }
        if let payee = named("review:edit:") { return (payee, false) }
        return nil
    }

    /// The entry Transactions opens, by its payee.
    static var transaction: String? { named("transaction:") }

    /// The entry Transactions opens in its editor, by its payee.
    @MainActor static var editing: String? { named("edit:") ?? editingAfterReview }

    /// The entry Review's last step asked Transactions to open in its editor
    /// (`-reviewState ...,transactions:<payee>`), once Review has decided what it was asked to.
    @MainActor static var editingAfterReview: String?

    /// Whether Review opens its row in the editor, from `review:edit:<payee>`.
    static var reviewEditing: Bool { named("review:edit:") != nil }

    /// A state the editor opens in, so each can be looked at without typing:
    /// `-editState split` with the row split in two, `warning` with a note on a row moved onto
    /// an account another member owns, `refused` saying a refusal of the engine's.
    static var editState: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "editState")
        #else
            nil
        #endif
    }

    /// The sheet of an account kept by hand to open over the books: `-byHand new` or `count`
    /// on the account `account:<name>` opens, `name` over Accounts.
    static var byHand: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "byHand")
        #else
            nil
        #endif
    }

    /// What a sheet of an account kept by hand is drawn holding: `-byHandState typed` with what
    /// a person would have typed into it.
    static var countState: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "byHandState")
        #else
            nil
        #endif
    }

    /// The words Transactions is narrowed to.
    static var transactionWords: String? { named("transactions:find:") }

    /// The holding to show the price of once Holdings is in, by its symbol.
    static var holding: String? { named("holding:") }

    /// The category Spending opens beside its list once it is in, by its name: `spending:<category>`.
    static var spendingCategory: String? { named("spending:") }

    /// The category Categories opens beside its list once it is in, by its label:
    /// `categories:<category>`.
    static var categoriesCategory: String? { named("categories:") }

    /// The account to open once the accounts are known, by its name.
    static var account: String? { named("account:") }

    /// Whose money to open the books under, by the label the engine gives the choice, from
    /// `-whose <label>`, chosen once an answer has offered it.
    static var whose: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "whose")
        #else
            nil
        #endif
    }

    /// What Review opens with over its row, so each state can be looked at without typing:
    /// `-reviewState` `search:<words>`, `accounts`, `sheet`, `split`, `note:<words>`, `history`,
    /// `help`, `list`, `entry`, `refusal:<category>` (that category chosen, as a person would),
    /// `end` (every row skipped, so the end shows what was left), `hidden` (the queue folded
    /// away), or `transactions:<payee>` (Transactions opened on that row in its editor, as a
    /// person goes on to it, so a row decided in the steps before shows its history in one
    /// launch); `answer` (A on a row "Where did it go?" asks: the search of the one answer for
    /// all its group), `answer:<label>` (that answer chosen, so the sheet shows the rows it will
    /// answer), `group` (the group settled as its sheet would) and `undo` (Undo, as U); and
    /// `-reviewNotice <words>` says a notice as a decision would.
    static var reviewState: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "reviewState")
        #else
            nil
        #endif
    }

    /// What Categories does as it opens, as a person would, so a group can be looked at on the
    /// sample, which has none: `-categoriesState group:<Group>:<Category>,<Category>,...`, a
    /// group of spending made and those categories, by label, put in it. Underscores are
    /// spaces.
    static var categoriesState: (group: String, categories: [String])? {
        #if DEBUG
            guard let state = UserDefaults.standard.string(forKey: "categoriesState"), state.hasPrefix("group:")
            else { return nil }
            let parts = state.dropFirst("group:".count).split(separator: ":", maxSplits: 1).map {
                $0.replacingOccurrences(of: "_", with: " ")
            }
            guard parts.count == 2 else { return nil }
            return (parts[0], parts[1].split(separator: ",").map(String.init))
        #else
            nil
        #endif
    }

    /// `-categoriesRename <Category>:<Name>[:undo]`: Categories, as it opens, renames that
    /// category, by label, and with `undo` takes the rename back from its history, as a person
    /// would. Underscores are spaces.
    static var categoriesRename: (category: String, name: String, undo: Bool)? {
        #if DEBUG
            guard let given = UserDefaults.standard.string(forKey: "categoriesRename") else { return nil }
            let parts = given.replacingOccurrences(of: "_", with: " ").split(separator: ":").map(String.init)
            guard parts.count >= 2 else { return nil }
            return (parts[0], parts[1], parts.count > 2 && parts[2] == "undo")
        #else
            nil
        #endif
    }

    /// `-categoriesKind <Category>:<kind>`: Categories, as it opens, says that category, by
    /// label, counts as that kind (`spending`, `tax`, `not-spending`, ...), as a person would,
    /// and the books are worked out again. Underscores are spaces.
    static var categoriesKind: (category: String, kind: String)? {
        #if DEBUG
            guard let given = UserDefaults.standard.string(forKey: "categoriesKind") else { return nil }
            let parts = given.replacingOccurrences(of: "_", with: " ").split(separator: ":").map(String.init)
            guard parts.count == 2 else { return nil }
            return (parts[0], parts[1])
        #else
            nil
        #endif
    }

    /// `-categoriesMerge <Category>:<Into>`: Categories, as it opens, merges that category
    /// into the other, both by label, as a person would, and the books are worked out again;
    /// `<Category>:<Into>:ask` only asks, its editor showing what a merge does before Merge.
    /// Underscores are spaces.
    static var categoriesMerge: (category: String, into: String, ask: Bool)? {
        #if DEBUG
            guard let given = UserDefaults.standard.string(forKey: "categoriesMerge") else { return nil }
            let parts = given.replacingOccurrences(of: "_", with: " ").split(separator: ":").map(String.init)
            guard parts.count == 2 || (parts.count == 3 && parts[2] == "ask") else { return nil }
            return (parts[0], parts[1], parts.count == 3)
        #else
            nil
        #endif
    }

    /// `-categoriesNew open` has Categories, as it opens, open its New Category form;
    /// `-categoriesNew <section>|<name>[|<label>]` fills it in so, the name being what follows
    /// the section's root, and makes it, as a person
    /// would, the engine saying beside its field any refusal. Underscores are spaces.
    static var categoriesNew: (section: String, name: String, label: String)? {
        #if DEBUG
            guard let given = UserDefaults.standard.string(forKey: "categoriesNew") else { return nil }
            if given == "open" { return ("spending", "", "") }
            let parts = given.replacingOccurrences(of: "_", with: " ").split(separator: "|", omittingEmptySubsequences: false)
                .map(String.init)
            guard parts.count == 2 || parts.count == 3 else { return nil }
            return (parts[0], parts[1], parts.count == 3 ? parts[2] : "")
        #else
            nil
        #endif
    }

    /// `-categoriesRemove <Category>`: once that category, by label, opens beside the list, its
    /// Remove is pressed, as a person would. Underscores are spaces.
    static var categoriesRemove: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "categoriesRemove")?.replacingOccurrences(of: "_", with: " ")
        #else
            nil
        #endif
    }

    /// `-categoriesStart open` has Categories, as it opens, open Start from a set;
    /// `-categoriesStart <way>:ask` opens it on that way, and `-categoriesStart <way>` starts
    /// from it, as a person would, whatever the engine says of it.
    static var categoriesStart: (way: String?, ask: Bool)? {
        #if DEBUG
            guard let given = UserDefaults.standard.string(forKey: "categoriesStart") else { return nil }
            if given == "open" { return (nil, true) }
            let parts = given.split(separator: ":").map(String.init)
            guard parts.count == 1 || (parts.count == 2 && parts[1] == "ask") else { return nil }
            return (parts[0], parts.count == 2)
        #else
            nil
        #endif
    }

    /// `-recordKeys YES`: what Review's keys and its Undo did is recorded (`KeyRecord`), and
    /// told to accessibility as `debug.keys`, for a UI test that waited in vain to say why.
    static var recordsKeys: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "recordKeys")
        #else
            false
        #endif
    }

    static var reviewNotice: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "reviewNotice")
        #else
            nil
        #endif
    }

    /// Opens Review as a debug build was asked: on a row by its payee, and in a state.
    @MainActor
    static func openReview(review: ReviewModel, ui: ReviewUI, desk: Desk, navigator: Navigator) {
        Task { @MainActor in
            // Once the queue is in.
            for _ in 0..<100 where review.queue == nil {
                try? await Task.sleep(for: .milliseconds(100))
            }
            guard let queue = review.queue else { return }
            if let (payee, choose) = reviewRow {
                // The row of that payee's own group first, as a person would come to it.
                let found =
                    queue.rows.first(where: { $0.title == payee && $0.groupTitle == payee })
                    ?? queue.rows.first(where: { $0.title == payee || $0.title.hasPrefix(payee) })
                if let row = found {
                    review.selection = .row(row.id)
                    if choose { ui.openSearch(.categories) }
                    if reviewEditing { ui.open = .edit }
                }
            } else if elsewhere, let row = queue.rows.first(where: \.elsewhere) {
                review.selection = .row(row.id)
            }
            guard let state = reviewState else {
                if let notice = reviewNotice { desk.decisions.say(Notice(text: notice, tone: .done)) }
                return
            }
            // Each step in turn: `decide:3,history` accepts the first three rows, then opens
            // what this sitting decided.
            for step in state.split(separator: ",").map(String.init) {
                await reviewStep(step, review: review, ui: ui, desk: desk, queue: queue, navigator: navigator)
            }
            if let notice = reviewNotice { desk.decisions.say(Notice(text: notice, tone: .done)) }
        }
    }

    @MainActor
    private static func reviewStep(
        _ state: String, review: ReviewModel, ui: ReviewUI, desk: Desk, queue: ReviewQueue, navigator: Navigator
    ) async {
        // The row's own detail and editor, which most states draw from.
        if let id = review.selectedRow?.id {
            await ui.front(id, desk: desk).load()
        }
        let (name, words) = state.split(separator: ":", maxSplits: 1).map(String.init).splitPair
        switch name {
        case "search":
            ui.openSearch(.categories)
            ui.typed = words ?? ""
        case "accounts": ui.openSearch(.accounts)
        case "sheet": ui.open = .sheet
        case "split": ReviewActions(desk: desk, ui: ui).run(.split)
        case "note":
            ReviewActions(desk: desk, ui: ui).run(.note)
            ui.note = words ?? ""
        case "history":
            ui.history = true
            await review.sitting.refresh()
        case "help": ui.open = .help
        case "leaving": ReviewActions(desk: desk, ui: ui).run(.leave)
        case "list": ui.listing = true
        case "entry": ui.entryShown = true
        case "hidden": ui.railChosen = false
        case "end":
            // Every row skipped for later, one at a time as S does, so the end says what is left.
            for _ in 0..<(review.queue?.rows.count ?? 0) where review.selectedRow != nil {
                review.skip()
            }
        case "changed":
            // The row of that payee a joint owner decided, booked as they booked it from a screen
            // shown before they did, as a person would whose joint owner decided it meanwhile:
            // found in Transactions, read as the engine tells it, and the engine answers that it
            // changed. Review then shows it as it is now.
            guard let words else { break }
            var filter = desk.transactions.filter
            filter.text = words
            await desk.transactions.apply(filter)
            // A bank's row opens in the editor by its review id.
            guard let id = desk.transactions.entries.first(where: { $0.payee == words })?.entry else { break }
            let detail = desk.reviewRow(id)
            _ = await detail.refresh()
            guard let found = detail.content, let booked = found.booked else { break }
            await review.book(found.row.shown(saying: "as-shown-before"), to: .category(booked))
        case "rail": ReviewActions(desk: desk, ui: ui).run(.rail)
        case "find":
            ReviewActions(desk: desk, ui: ui).run(.find)
            ui.find = words ?? ""
        case "decide":
            // The rows in front accepted as suggested, one after another, as Return would.
            for _ in 0..<(Int(words ?? "1") ?? 1) {
                guard let row = review.selectedRow, row.suggested != nil else { break }
                await review.accept(row)
            }
        case "group":
            // The group settled as its sheet would: as suggested, or with the answer chosen.
            if let group = review.offer, let act = ui.act(for: group) {
                ui.close()
                await review.settle(group, as: act)
            }
        case "answer":
            // A, as a person presses it: a group "Where did it go?" asks opens the search of
            // its one answer; with `answer:<label>`, that answer chosen, as a click on it
            // would, so the sheet shows every row it will answer.
            ReviewActions(desk: desk, ui: ui).run(.group, isARepeat: false)
            ui.typed = words ?? ""
            if let words, let group = review.offer, let asks = group.where {
                let accounts = asks.accounts.map(Destination.account) + (asks.learned.map { [.account($0.account)] } ?? [])
                let categories = asks.categories.map(Destination.category)
                    + (ui.front(review.selectedRow?.id ?? "", desk: desk).detail.content?.categories.map { .category($0.ref) } ?? [])
                if let chosen = (accounts + categories).first(where: { $0.label == words }) {
                    ui.close()
                    ui.groupAnswer = chosen
                    ui.open = .sheet
                }
            }
        case "undo":
            await review.undo()
        case "leave":
            if let row = review.selectedRow {
                let names = ui.front(row.id, desk: desk).editor.draft?.entry.account?.sharedWith ?? []
                await review.leave(row, note: words, for: names)
            }
        case "skip": review.skip()
        case "refusal":
            // A category by its name as a person would choose it, or words typed that name none,
            // which the engine refuses as it would a person's.
            guard let row = review.selectedRow, let words else { break }
            if let category = ui.front(row.id, desk: desk).detail.content?.categories.first(where: { $0.label == words }) {
                if category.open {
                    await review.book(row, to: .category(category.ref))
                } else {
                    review.say(refusal: ReviewWords.closedCategory(category.label, on: Figures.day(row.date, asOf: queue.asOf)))
                }
            } else {
                await review.book(row, to: .typed(words))
            }
        case "transactions":
            // Once what came before is decided: Transactions, the row open in its editor.
            guard let words else { break }
            editingAfterReview = words
            navigator.go(to: .transactions)
        default:
            FileHandle.standardError.write(Data("-reviewState \(state) is no state of Review\n".utf8))
        }
    }

    /// What Statements is first asked for besides its tab: `-statementsPeriod <year>`,
    /// `-statementsValuation cost` and `-statementsColumns quarter|year`, as a person would
    /// choose them at the top of the page.
    static var statementsYear: Int? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "statementsPeriod").flatMap(Int.init)
        #else
            nil
        #endif
    }

    static var statementsValuation: Valuation? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "statementsValuation").flatMap(Valuation.init(rawValue:))
        #else
            nil
        #endif
    }

    static var statementsColumns: Columns? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "statementsColumns").flatMap(Columns.init(rawValue:))
        #else
            nil
        #endif
    }

    /// The tab of Statements to open on: `summary`, `income`, `balance` or `years`. Any other
    /// name opens the Summary and says so in the log.
    static var statementsTab: StatementsModel.Tab? {
        guard let tab = named("statements:") else { return nil }
        guard let found = StatementsModel.Tab(rawValue: tab) else {
            let known = StatementsModel.Tab.allCases.map(\.rawValue).joined(separator: ", ")
            let said = "-startScreen statements:\(tab) is no tab of Reports; the tabs are \(known)"
            Logger(subsystem: "dev.hearth.Hearth", category: "launch").error("\(said, privacy: .public)")
            // And on standard error, where whoever launched the build is looking.
            FileHandle.standardError.write(Data((said + "\n").utf8))
            return nil
        }
        return found
    }
}

#if DEBUG
    /// A sign-in given at launch, kept in memory for this run alone.
    private actor GivenSignIn: CredentialStore {
        private var kept: Credential?

        init(_ credential: Credential?) {
            kept = credential
        }

        func read(for household: String) async throws -> Credential? { kept }
        func save(_ credential: Credential, for household: String) async throws { kept = credential }
        func forget(for household: String) async throws { kept = nil }
    }
#endif

/// The ledger's sheet to open the books on, from `-ledgerSheet`, each reached through the engine
/// as a person reaches it, with the file `-ledgerFile` names:
///
/// - `question`, "Do you keep a beancount ledger?";
/// - `check`, what the file holds, or why it cannot be brought in;
/// - `confirm`, the confirmation after the check;
/// - `bringingIn`, the import's progress, drawn without starting one;
/// - `waiting`, waiting on a ledger someone else is bringing in, drawn without one;
/// - `booksFailed`, a ledger in whose books could not be worked out, drawn without one;
/// - `refused`, the file's refusal as an import that was refused says it;
/// - `bringIn`, the file checked, confirmed and brought in for real, then whose its accounts are;
/// - `assign`, the same: whose each of the ledger's accounts is, as an import leaves it;
/// - `matching`, the file brought in for real, each of its accounts said to be its importer's,
///   then matching;
/// - `done`, the same, every account matched as proposed, and what is matched then.
enum LedgerLaunch {
    enum Sheet: String {
        case question, check, confirm, bringingIn, waiting, refused, booksFailed, bringIn, assign, matching, done
    }

    static var requested: Sheet? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "ledgerSheet").flatMap(Sheet.init(rawValue:))
        #else
            nil
        #endif
    }

    @MainActor
    static func open(_ sheet: Sheet, flow: LedgerFlow) async {
        let file = DebugLaunch.ledgerFile ?? URL(fileURLWithPath: "/nowhere/household.beancount")
        switch sheet {
        case .question:
            flow.begin(at: .question)
        case .check:
            await flow.check(file)
        case .confirm:
            await flow.check(file)
            flow.confirm()
        case .bringingIn:
            flow.begin(at: .bringingIn(file))
        case .waiting:
            flow.begin(at: .waitingForAnother)
        case .booksFailed:
            flow.begin(at: .inButBooksFailed)
        case .refused:
            await flow.check(file)
            if case .checked(_, let check) = flow.step {
                flow.begin(at: .notBroughtIn(check.refused))
            }
        case .bringIn, .assign:
            await flow.check(file)
            flow.confirm()
            await flow.bringIn()
        case .matching:
            await broughtInAndAssigned(file, flow: flow)
        case .done:
            // Reached for real: the file checked, brought in, its accounts said to be the
            // importer's, every account matched as the ledger proposes, and then what is matched.
            await broughtInAndAssigned(file, flow: flow)
            if case .matching = flow.step {
                await flow.match()
            }
        }
    }

    /// The file checked, confirmed, brought in, and each of its accounts said to be whose it
    /// starts as, as a person who confirms every step reaches matching.
    @MainActor
    private static func broughtInAndAssigned(_ file: URL, flow: LedgerFlow) async {
        await flow.check(file)
        flow.confirm()
        await flow.bringIn()
        if case .assigning = flow.step {
            await flow.assign()
        }
    }
}

extension Array where Element == String {
    /// The first of two, and the second if there is one.
    fileprivate var splitPair: (String, String?) {
        (first ?? "", count > 1 ? self[1] : nil)
    }
}
