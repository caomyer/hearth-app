import AppKit
import HearthKit
import SwiftUI

/// A place in the books the sidebar leads to.
enum Place: Hashable {
    /// Home: net worth, and what needs the person.
    case overview
    case review
    /// Spending: what a month cost, by the household's groups and categories.
    case spending
    case transactions
    /// Investments: what the investment accounts hold.
    case holdings
    /// Reports: the books read as a business reads its own.
    case statements
    case accounts
    /// Categories: how the household's categories read, by section and group.
    case categories
    case account(String)

    /// The place's name, as the sidebar, the toolbar and the Go menu say it.
    var name: String {
        switch self {
        case .overview: "Home"
        case .review: "Review"
        case .spending: "Spending"
        case .transactions: "Transactions"
        case .holdings: "Investments"
        case .statements: "Reports"
        case .accounts: "Accounts"
        case .categories: "Categories"
        case .account: "Account"
        }
    }
}

/// Where the window is in the books: the place, what the journal is narrowed to, and which
/// statement is open. Back returns to exactly this, not only to the screen.
struct Location: Equatable, Sendable {
    var place: Place
    var journal: JournalFilter
    var tab: StatementsModel.Tab
    /// The days Statements covers and how it values holdings, which a net worth opening its
    /// balance sheet changes, so Back returns to the period and valuation it was on.
    var period: JournalFilter.Period = .yearToDate
    var valuation: Valuation = .market
}

/// Where the window is in the books, where it has been, and the way anything on screen takes it
/// elsewhere: an account's name opens the account, a category opens the journal narrowed to it.
/// The one place navigation lives, so the sidebar, a click through a figure, the Go menu's keys
/// and Back and Forward all move the window the same way and are retraced alike.
@MainActor
@Observable
final class Navigator {
    /// The place the sidebar shows chosen. Set from anywhere, it is recorded, so Back returns.
    var place: Place? = .overview {
        didSet {
            keepsSidebar = choosingByKey
            guard !retracing, let left = oldValue, left != place else { return }
            history.visit(from: location(at: left), to: location)
        }
    }
    /// Whether the window came to its place by a key pressed in the sidebar's list, as an
    /// arrow moves through it. The sidebar then keeps the keyboard, so the next arrow moves on
    /// through the places, as Mail's, Finder's and Notes' sidebars do. Any other way there, a
    /// click, the Go menu, Command and a number, Back or Forward, gives the keyboard to the
    /// screen's list (`ScreenList`).
    @ObservationIgnored private(set) var keepsSidebar = false
    @ObservationIgnored private var choosingByKey = false
    /// The list of the screen the window is on, which Right or Tab in the sidebar moves the
    /// keyboard into, and Left or Shift-Tab in it moves the keyboard back out of.
    @ObservationIgnored private(set) var list: ScreenList?
    /// The sidebar's own list, which Left or Shift-Tab in a screen's list gives the keyboard.
    @ObservationIgnored weak var sidebar: NSTableView?
    let desk: Desk
    private(set) var history = History<Location>()
    @ObservationIgnored private var retracing = false
    @ObservationIgnored private var pages: [String: AccountScreen] = [:]
    /// The sheet open over the books for an account kept by hand: a new transaction, a count,
    /// or naming one hearth does not see.
    var byHand: ByHandAsk?
    /// Whether the toolbar's Banks popover is open: Home's Needs you list opens it too.
    var banksShown = false
    /// Whether the sheet saying whose the member's connected accounts nobody has claimed yet
    /// are is open over the books, as Accounts' line opens it.
    var claimShown = false
    /// The category Spending opens beside its list, by its ledger name, as Home's top
    /// categories lead there; taken once Spending has it.
    var spendingFocus: String?
    /// The category Categories opens beside its list, by its ledger name, as Spending's
    /// Edit Category leads there; taken once Categories has it.
    var categoriesFocus: String?
    /// The row of the journal Transactions chooses once it is in, by its position, as Home's
    /// latest rows open there; taken once the journal has it.
    var journalFocus: JournalFocus?

    /// A row of the journal by its position in the journal of its own day.
    struct JournalFocus: Equatable {
        let position: Int
        let day: Day
    }
    /// Counts the times the Banks panel asked for Settings, which the books' window opens.
    var settingsAsked = 0
    /// When a click elsewhere last closed the Banks panel: a click on the Banks item itself
    /// closes it so, and must not open it again at once.
    @ObservationIgnored var banksClosedAt: Date?

    init(desk: Desk, place: Place = .overview) {
        self.desk = desk
        self.place = place
    }

    /// Where the window is now.
    var location: Location { location(at: place ?? .overview) }

    private func location(at place: Place) -> Location {
        Location(
            place: place, journal: desk.transactions.filter, tab: desk.statements.tab,
            period: desk.statements.period, valuation: desk.statements.valuation)
    }

    func go(to place: Place) {
        self.place = place
    }

    /// A place the sidebar's list chose, by the event that chose it: a key pressed in the
    /// sidebar leaves it the keyboard, a click gives it to the place's list.
    func choose(fromSidebar place: Place?, by event: NSEvent?) {
        choosingByKey = event?.type == .keyDown
        self.place = place
        choosingByKey = false
    }

    /// A screen's list, shown: the one Right or Tab in the sidebar now moves the keyboard into.
    func shown(_ list: ScreenList) {
        self.list = list
    }

    /// A screen's list, gone, unless another has been shown since.
    func gone(_ owner: AnyHashable) {
        if list?.owner == owner { list = nil }
    }

    /// The keyboard back in the sidebar, on the place it has chosen.
    func focusSidebar() {
        guard let sidebar, let window = sidebar.window else { return }
        window.makeFirstResponder(sidebar)
    }

    func open(_ account: AccountRef) {
        place = .account(account.id)
    }

    /// File › New Transaction: on the account the window is on, or the journal is narrowed
    /// to, when it is one kept by hand; else on the first that is, with a choice of the others.
    func addTransaction() {
        if case .account(let id)? = place {
            byHand = .add(account: id)
        } else {
            byHand = .add(account: desk.transactions.filter.account?.id)
        }
    }

    /// The journal, narrowed to `category` over the period it already covers.
    func show(_ category: CategoryRef) {
        let period = desk.transactions.filter.period
        narrow(to: JournalFilter(period: period, category: category))
    }

    /// The journal, narrowed to one account's rows of one day, and to the words given: where a
    /// row named by those alone, as one Review cannot hold, is found.
    func show(rowsOf account: AccountRef, on day: Day, words: String?) {
        narrow(to: JournalFilter(period: .range(from: day, to: day), account: account, text: words ?? ""))
    }

    /// One row of the journal, as Home's latest rows open it: the journal of its own day,
    /// that row chosen at its position.
    func show(_ entry: Entry) {
        journalFocus = JournalFocus(position: entry.position, day: entry.date)
        narrow(to: JournalFilter(period: .range(from: entry.date, to: entry.date)))
    }

    /// A category on Categories, opened beside its list.
    func edit(category name: String) {
        categoriesFocus = name
        place = .categories
    }

    /// The journal, narrowed to exactly the rows a statement's figure adds up, over its days.
    func show(_ rows: JournalFilter.StatementRows, from: Day, to: Day) {
        narrow(to: JournalFilter(period: .range(from: from, to: to), statement: rows))
    }

    /// A statement's tab, from anywhere: Statements opened on it, and Back returning to the tab
    /// before.
    func show(_ tab: StatementsModel.Tab) {
        let from = location
        retracing = true
        place = .statements
        desk.statements.tab = tab
        retracing = false
        history.visit(from: from, to: location)
    }

    /// The balance sheet a net worth is (`Lead.sheet`): Statements on its balance sheet, over
    /// the days the lead names.
    func showSheet(_ given: [String: String]) {
        guard let from = given["from"].flatMap({ Day($0) }), let to = given["to"].flatMap({ Day($0) })
        else { return }
        let valuation = given["valuation"].flatMap(Valuation.init(rawValue:)) ?? desk.statements.valuation
        // A net worth on one day is the sheet's end on that day, whatever day it starts: the
        // year so far to it, as Statements opens on, rather than a day against itself.
        // And the year so far by its own name, as the Summary it may come from says it, rather
        // than as the days it happens to be.
        let period: JournalFilter.Period
        let yearStart = Day(year: to.year, month: 1, day: 1)
        if from == to || from == yearStart, to == desk.statements.asOf ?? desk.overview.content?.asOf {
            period = .yearToDate
        } else if from == to {
            period = .range(from: yearStart, to: to)
        } else {
            period = .range(from: from, to: to)
        }
        let before = location
        retracing = true
        place = .statements
        desk.statements.tab = .balanceSheet
        retracing = false
        var after = location
        after.period = period
        after.valuation = valuation
        history.visit(from: before, to: after)
        Task { await desk.statements.choose(period, valuation: valuation) }
    }

    /// A balance an account held at the end of `day` (`Lead.parts`): the account's own page,
    /// its journal from its opening through that day, which with its opening make the balance
    /// up, said first in words.
    func showBalance(of account: AccountRef, on day: Day, figure: Money, exchanged: Money? = nil) {
        place = .account(account.id)
        let page = page(for: account.id, named: account.name)
        Task {
            if case .ready = page.account.state {} else { _ = await page.account.refresh() }
            guard case .ready(let content) = page.account.state else { return }
            var filter = page.journal.filter
            filter.period = .range(from: content.opening?.day ?? day, to: day)
            filter.balance = JournalFilter.BalanceOn(
                account: account.name, day: day, figure: figure, opening: content.opening,
                exchanged: exchanged)
            await page.journal.apply(filter)
        }
    }

    /// The journal under `filter`, as one step Back undoes whole.
    private func narrow(to filter: JournalFilter) {
        let from = location
        retracing = true
        place = .transactions
        retracing = false
        history.visit(from: from, to: Location(place: .transactions, journal: filter, tab: from.tab))
        Task { await desk.transactions.apply(filter) }
    }

    func goBack() {
        guard let to = history.goBack(from: location) else { return }
        retrace(to)
    }

    func goForward() {
        guard let to = history.goForward(from: location) else { return }
        retrace(to)
    }

    /// The window put back where it was: the place, its statement and its journal's filter.
    private func retrace(_ to: Location) {
        retracing = true
        place = to.place
        desk.statements.tab = to.tab
        retracing = false
        if to.journal != desk.transactions.filter {
            Task { await desk.transactions.apply(to.journal) }
        }
        if to.period != desk.statements.period || to.valuation != desk.statements.valuation {
            Task { await desk.statements.choose(to.period, valuation: to.valuation) }
        }
    }

    /// One account's own page, made the first time it is opened and kept while the books are.
    func page(for id: String, named name: String) -> AccountScreen {
        if let page = pages[id] { return page }
        let page = AccountScreen(
            account: desk.account(id), journal: desk.journal(of: AccountRef(id: id, name: name)))
        pages[id] = page
        return page
    }
}

/// A screen's list, as the sidebar's keys reach it: how the keyboard moves into it, choosing
/// its first row when none is chosen, and whether something within it has the keyboard.
struct ScreenList {
    let owner: AnyHashable
    let enter: @MainActor () -> Void
    let holds: @MainActor (NSResponder?) -> Bool
    /// Whether Left is the list's own on its chosen row, as an outline's is on a row that is
    /// open or beneath another: it closes the row, or goes up to its parent. Left gives the
    /// keyboard back to the sidebar only where the list does not keep it, from a closed row at
    /// the top of an outline, or anywhere in a flat list (`SidebarKeys`).
    var keepsLeft: @MainActor () -> Bool = { false }
}

/// What an account's page asks the engine: the account, and its own journal.
struct AccountScreen {
    let account: ScreenModel<AccountPage>
    let journal: JournalModel
}

/// The books, open: the places you can go on the left, the place you are on the right.
struct BooksView: View {
    let isSample: Bool
    @State private var navigator: Navigator
    @State private var openedStart = false
    /// The sidebar shown from the start, whatever the screen: a window a small screen narrows
    /// keeps its places, as View, Show Sidebar can still hide them.
    @State private var columns = NavigationSplitViewVisibility.all
    @Environment(\.undoManager) private var undoManager
    @Environment(\.openSettings) private var openSettings
    @Environment(Session.self) private var session

    init(desk: Desk, isSample: Bool) {
        self.isSample = isSample
        // The first run's closing step may ask for Review; anything else opens on Home.
        let landing: Place = desk.landing == .review ? .review : .overview
        _navigator = State(initialValue: Navigator(desk: desk, place: StartScreen.requested ?? landing))
    }

    var body: some View {
        NavigationSplitView(columnVisibility: $columns) {
            Sidebar(navigator: navigator)
                // Eight places and no more, so one width that fits the longest with Review's
                // count: drawn wider, it is never wider than every screen's narrowest fit at
                // the smallest window was measured against (`Sidebar.widest`).
                .navigationSplitViewColumnWidth(
                    min: Sidebar.narrowest, ideal: Sidebar.width, max: Sidebar.widest)
                // The toolbar holds Back and Forward, the screen's name and the Banks item,
                // and nothing else; View, Show Sidebar still shows or hides it.
                .toolbar(removing: .sidebarToggle)
        } detail: {
            VStack(spacing: 0) {
                if isSample {
                    SampleBanner()
                }
                detail
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .background(Palette.surface)
            // How the banks stand, opened from the toolbar's Banks item, under the toolbar and
            // inward from the window's trailing edge, as the mock draws it.
            .background(BanksPanelHost(navigator: navigator, session: session, isSample: isSample))
            .onChange(of: navigator.place) { navigator.banksShown = false }
            .modifier(KeysRecorded())
            // The window says where the person is, as every Mac window does.
            .navigationTitle(title)
            // The banner is the first thing under the toolbar, and the toolbar would otherwise
            // take its colour.
            .toolbarBackground(Palette.surface, for: .windowToolbar)
            .toolbarBackgroundVisibility(.visible, for: .windowToolbar)
            .toolbar {
                // Back and Forward, as in a browser, through everything the window has shown.
                ToolbarItemGroup(placement: .navigation) {
                    Button {
                        navigator.goBack()
                    } label: {
                        Label("Back", systemImage: "chevron.left")
                    }
                    .disabled(!navigator.history.canGoBack)
                    .help("Back (\u{2318}[)")
                    .accessibilityIdentifier("go.back")
                    Button {
                        navigator.goForward()
                    } label: {
                        Label("Forward", systemImage: "chevron.right")
                    }
                    .disabled(!navigator.history.canGoForward)
                    .help("Forward (\u{2318}])")
                    .accessibilityIdentifier("go.forward")
                }
                // On every screen of the books, and nothing else beside it: how fresh the banks
                // are, what needs the person, and asking them again.
                BanksItem(navigator: navigator, isSample: isSample)
            }
        }
        .sheet(item: $navigator.byHand) { ask in
            ByHandSheetView(ask: ask, desk: navigator.desk) { navigator.byHand = nil }
                .environment(navigator)
        }
        .sheet(isPresented: $navigator.claimShown) {
            if let claiming = navigator.desk.claiming {
                ClaimSheet(claiming: claiming) { navigator.claimShown = false }
            }
        }
        .environment(navigator)
        .environment(navigator.desk.whose)
        .focusedSceneValue(\.navigator, navigator)
        .sheet(isPresented: ledgerShown) {
            LedgerSheet(flow: navigator.desk.ledger) { navigator.place = .overview }
                .interactiveDismissDisabled()
        }
        .task {
            // Asked once, after signing in, of someone who may bring a ledger in; a debug build
            // asked to open on one of the ledger's sheets opens it instead.
            if let sheet = LedgerLaunch.requested {
                await LedgerLaunch.open(sheet, flow: navigator.desk.ledger)
            } else if !isSample, DebugLaunch.asksAboutLedger {
                await navigator.desk.ledger.askOnce()
            }
        }
        .task { await navigator.desk.overview.watch() }
        // Home's row of three and its top categories, the books' own month.
        .task { await navigator.desk.spending.watch() }
        .task { await navigator.desk.accounts.watch() }
        // Home and Accounts under a choice of whose money, kept current while one is chosen.
        .task(id: navigator.desk.whose.chosen) {
            guard navigator.desk.whose.narrows else { return }
            await navigator.desk.narrowedOverview.watch()
        }
        .task(id: navigator.desk.whose.chosen) {
            guard navigator.desk.whose.narrows else { return }
            await navigator.desk.narrowedAccounts.watch()
        }
        .task {
            // A debug build asked to open under a choice of whose money chooses it, by its
            // label, once an answer has offered it.
            guard let label = StartScreen.whose else { return }
            for _ in 0..<600 {
                if let choice = navigator.desk.whose.choices.first(where: { $0.label == label }) {
                    await navigator.desk.whose.choose(choice)
                    return
                }
                try? await Task.sleep(for: .milliseconds(100))
            }
        }
        .task { await navigator.desk.sync.watch() }
        .task {
            // A debug build asked to open on Settings opens it over the books.
            if StartScreen.settings { openSettings() }
        }
        .onChange(of: navigator.settingsAsked) {
            // Settings, as the Banks panel asked, opened from the books' own window on Banks;
            // then the panel goes away.
            SettingsRoute.shared.pane = .banks
            openSettings()
            navigator.banksShown = false
        }
        .task {
            // A debug build asked for a size draws the sidebar at the width it opens at, once
            // the books' split is up.
            if DebugLaunch.windowSize != nil {
                try? await Task.sleep(for: .milliseconds(400))
                DebugLaunch.applySidebarWidth()
            }
            // A debug build asked to click a figure clicks it once its screen is in.
            if let click = DebugClick.requested { await DebugClick.perform(click, navigator: navigator) }
        }
        .onChange(of: navigator.desk.decisions.notice) { _, notice in
            KeyRecord.shared.note("notice: \(notice?.text ?? "none")")
            offerUndo(notice, decisions: navigator.desk.decisions)
        }
        .onChange(of: navigator.place) {
            offerUndo(navigator.desk.decisions.notice, decisions: navigator.desk.decisions)
        }
        .onChange(of: navigator.desk.accounts.content?.groups) { _, groups in
            // A debug build asked to name an account opens the sheet once the accounts are in.
            if !openedStart, groups != nil, StartScreen.byHand == "name" {
                openedStart = true
                navigator.byHand = .name
            }
            // A debug build asked to open on an account by name opens it once it is listed.
            guard !openedStart, let name = StartScreen.account,
                let found = groups?.flatMap(\.accounts).first(where: { $0.name == name })
            else { return }
            openedStart = true
            navigator.place = .account(found.id)
            // And on one of its sheets, where it asks for one.
            switch StartScreen.byHand {
            case "new": navigator.byHand = .add(account: found.id)
            case "count":
                Task {
                    await navigator.desk.kept.refresh()
                    if case .ready(let kept) = navigator.desk.kept.state,
                        let account = kept.accounts.first(where: { $0.id == found.id })
                    {
                        navigator.byHand = .count(account, today: kept.asOf)
                    }
                }
            default: break
            }
        }

    }

    /// Edit > Undo, and Command-Z: in Review, a step back through this sitting's own decisions,
    /// newest first, each taking back exactly one, offered for as long as Review is on screen,
    /// whatever the sitting knows yet: the step asks the engine, and says when there is nothing
    /// to take back. Elsewhere, exactly the last decision while it is the last, as the Undo
    /// beside it does. Never an Undo of an Undo.
    private func offerUndo(_ notice: Notice?, decisions: Decisions) {
        guard let undoManager else { return }
        undoManager.removeAllActions(withTarget: decisions)
        let review = navigator.desk.review
        let inReview = navigator.place == .review
        guard notice?.ruling != nil || inReview else { return }
        undoManager.registerUndo(withTarget: decisions) { decisions in
            Task { @MainActor in
                KeyRecord.shared.note("window undo stack: the decision's Undo (in Review \(inReview))")
                if inReview {
                    await review.undo()
                } else {
                    await decisions.undo()
                }
            }
        }
        undoManager.setActionName(notice?.undoes ?? "Review Decision")
    }

    /// The place the window is on, as its title: the screen, or the account by its name.
    private var title: String {
        switch navigator.place ?? .overview {
        case .account(let id): navigator.desk.accounts.content?.account(id)?.name ?? "Account"
        case let place: place.name
        }
    }

    /// Whether the ledger's sheet is up: while its flow has a step.
    private var ledgerShown: Binding<Bool> {
        let flow = navigator.desk.ledger
        return Binding(get: { flow.step != nil }, set: { shown in if !shown { flow.close() } })
    }

    @ViewBuilder
    private var detail: some View {
        switch navigator.place ?? .overview {
        case .overview:
            OverviewView(model: navigator.desk.home, isSample: isSample)
        case .spending:
            SpendingView(model: navigator.desk.spendingMonth)
        case .categories:
            CategoriesView(model: navigator.desk.categories)
        case .review:
            ReviewView(desk: navigator.desk)
                .id("review")
        case .transactions:
            TransactionsView(model: navigator.desk.transactions, accounts: navigator.desk.accountsShown.content)
                .id("transactions")
        case .holdings:
            HoldingsView(model: navigator.desk.holdings)
        case .statements:
            StatementsView(model: navigator.desk.statements)
        case .accounts:
            AccountsView(model: navigator.desk.accountsShown)
        case .account(let id):
            let name = navigator.desk.accounts.content?.account(id)?.name ?? ""
            AccountView(screen: navigator.page(for: id, named: name))
                .id(id)
        }
    }
}

/// The places in the books, and nothing else: every account is on Accounts, which says when
/// one of them needs its owner.
struct Sidebar: View {
    @Bindable var navigator: Navigator
    /// Whether the list has been drawn once (`chosen`).
    @State private var up = false

    /// The width the sidebar opens at, and every snapshot draws it at (`DebugLaunch`).
    static let width: CGFloat = 200
    static let narrowest: CGFloat = 180
    /// The widest it may be dragged: the width every screen's narrowest fit was measured
    /// against at the smallest window.
    static let widest: CGFloat = InspectorFit.sidebar

    /// Everything waiting on the viewer, those waiting to be told where their money went
    /// among them, as the pages' own count is.
    private var waiting: Int { navigator.desk.overview.content?.review.waiting ?? 0 }

    /// The member signed in, by what the engine calls them (`you`), or, from an older one,
    /// the name it gives their own part of the household.
    private var member: String? {
        let overview = navigator.desk.overview.content
        return overview?.you ?? overview?.netWorth.parts.first(where: \.yours)?.name
    }

    /// Whether an account the viewer may see needs them: its bank to be signed in to again.
    private var needsYou: Bool {
        navigator.desk.accounts.content?.groups.contains { $0.accounts.contains(where: \.attention) } ?? false
    }

    var body: some View {
        // Three quiet groups and no account's name: every account is on Accounts.
        List(selection: chosen) {
            Section {
                Label(Place.overview.name, systemImage: "house")
                    .tag(Place.overview)
                    .accessibilityIdentifier("sidebar.overview")
                Label(Place.review.name, systemImage: "checklist")
                    .badge(waiting)
                    .tag(Place.review)
                    .accessibilityIdentifier("sidebar.review")
            }
            Section {
                Label(Place.spending.name, systemImage: "chart.pie")
                    .tag(Place.spending)
                    .accessibilityIdentifier("sidebar.spending")
                Label(Place.transactions.name, systemImage: "list.bullet.rectangle")
                    .tag(Place.transactions)
                    .accessibilityIdentifier("sidebar.transactions")
                Label(Place.holdings.name, systemImage: "chart.line.uptrend.xyaxis")
                    .tag(Place.holdings)
                    .accessibilityIdentifier("sidebar.holdings")
                Label(Place.statements.name, systemImage: "doc.text")
                    .tag(Place.statements)
                    .accessibilityIdentifier("sidebar.statements")
            }
            Section {
                AccountsPlace(needsYou: needsYou, chosen: navigator.place == .accounts)
                    .tag(Place.accounts)
                    .accessibilityIdentifier("sidebar.accounts")
                Label(Place.categories.name, systemImage: "tag")
                    .tag(Place.categories)
                    .accessibilityIdentifier("sidebar.categories")
            }
        }
        .listStyle(.sidebar)
        // The member signed in, and Settings, at the sidebar's foot.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            SidebarFoot(member: member)
        }
        .onAppear {
            // After the pass that first draws the list's rows.
            DispatchQueue.main.async { up = true }
        }
        // Right or Tab moves the keyboard into the screen's list, Left or Shift-Tab back.
        .background(SidebarKeys(navigator: navigator))
    }

    /// The place chosen here, told how: the event choosing it is the one being handled.
    ///
    /// Nothing is chosen until the list is up. A row SwiftUI draws as chosen while it first
    /// draws the list never hears that it is no longer chosen: moved from it any way but a
    /// click, as a figure clicked through moves it, its words stayed bold beside the row chosen
    /// in a window behind another. Chosen once the list is up, it is chosen as any place is.
    private var chosen: Binding<Place?> {
        Binding(
            get: { up ? navigator.place : nil },
            set: { if up { navigator.choose(fromSidebar: $0, by: NSApp.currentEvent) } })
    }
}

/// Accounts in the sidebar, with a mark when an account on it needs its owner; the account's
/// row on Accounts says which, and what to do.
private struct AccountsPlace: View {
    let needsYou: Bool
    /// Whether the row is the chosen one, drawn on the selection's blue.
    let chosen: Bool

    var body: some View {
        HStack(spacing: 6) {
            Label("Accounts", systemImage: "building.columns")
            Spacer(minLength: 6)
            if needsYou {
                // On the chosen row, a white disc with the mark in the selection's blue: amber
                // on that blue would not read.
                Image(systemName: "exclamationmark.circle.fill")
                    .symbolRenderingMode(chosen ? .palette : .monochrome)
                    .foregroundStyle(chosen ? Palette.accent : Palette.warning, .white)
                    .help("An account needs you: its bank asks to be signed in to again")
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(needsYou ? "Accounts, an account needs you" : "Accounts")
    }
}

/// The sidebar's foot: the member signed in, and a gear; either opens Settings, its own
/// window.
private struct SidebarFoot: View {
    let member: String?
    @Environment(\.openSettings) private var openSettings

    var body: some View {
        Button {
            // The member's own: who is in the household, and what they see.
            SettingsRoute.shared.pane = .household
            openSettings()
        } label: {
            HStack(spacing: 9) {
                if let member {
                    Text(member.prefix(1).uppercased())
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 20, height: 20)
                        .background(Circle().fill(Palette.who1))
                        .accessibilityHidden(true)
                    Text(member)
                        .font(.system(size: 13))
                        .foregroundStyle(Palette.ink)
                        .lineLimit(1)
                }
                Spacer(minLength: 4)
                Image(systemName: "gearshape")
                    .font(.system(size: 13))
                    .foregroundStyle(Palette.ink3)
            }
            .padding(.horizontal, 9)
            .frame(height: 34)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 10)
        .padding(.bottom, 10)
        .help("Settings")
        .accessibilityLabel(member.map { "\($0), Settings" } ?? "Settings")
        .accessibilityIdentifier("sidebar.settings")
    }
}

/// The toolbar's Banks status item, on the toolbar's own capsule as Back and Forward are;
/// when a bank needs the person, on its own amber capsule instead, never one inside the other,
/// whose two outlines would run side by side at its ends.
private struct BanksItem: ToolbarContent {
    @Bindable var navigator: Navigator
    let isSample: Bool

    var body: some ToolbarContent {
        if #available(macOS 26, *) {
            item.sharedBackgroundVisibility(navigator.desk.sync.needsAttention(sample: isSample) ? .hidden : .automatic)
        } else {
            item
        }
    }

    private var item: some ToolbarContent {
        ToolbarItem(placement: .primaryAction) {
            SyncControl(
                model: navigator.desk.sync, isSample: isSample, shown: $navigator.banksShown,
                closedAt: { navigator.banksClosedAt })
        }
    }
}

/// The glyph and colour that go with what a balance rests on, never without its words.
enum StandingMark {
    static func symbol(_ standing: Account.Standing) -> String {
        switch standing {
        case .matches, .holdings, .checked: "checkmark.circle"
        case .unchecked: "minus.circle"
        case .notKnown: "clock"
        case .arriving: "arrow.down.circle"
        case .unseen: "eye.slash"
        case .failed: "exclamationmark.triangle"
        case .withheld: "lock"
        }
    }

    static func colour(_ standing: Account.Standing) -> Color {
        switch standing {
        case .matches, .holdings, .checked: Palette.favourable
        case .failed: Palette.unfavourable
        case .notKnown, .arriving: Palette.warning
        case .unchecked, .unseen, .withheld: Palette.ink3
        }
    }
}

extension FocusedValues {
    /// The navigator of the window in front, for the Go menu.
    @Entry var navigator: Navigator?
}

/// What Review's keys did, in a debug build asked for it (`-recordKeys YES`), for a UI test to
/// read when one had no effect: told to accessibility as `debug.keys`, drawn as good as not at
/// all. Nothing at all in a release build.
private struct KeysRecorded: ViewModifier {
    func body(content: Content) -> some View {
        #if DEBUG
            content
                .overlay(alignment: .bottomLeading) {
                    if KeyRecord.shared.on {
                        Text(KeyRecord.shared.said)
                            .font(.system(size: 1))
                            .opacity(0.01)
                            .frame(width: 1, height: 1)
                            .allowsHitTesting(false)
                            // Its words as its label: a Text's own are told as its value.
                            .accessibilityLabel(KeyRecord.shared.said.isEmpty ? "nothing recorded" : KeyRecord.shared.said)
                            .accessibilityIdentifier("debug.keys")
                    }
                }
                .onAppear {
                    KeyRecord.shared.on = StartScreen.recordsKeys
                    if KeyRecord.shared.on { KeysArriving.watch() }
                }
        #else
            content
        #endif
    }
}

#if DEBUG
    /// Every key the app is given, as it arrives and before anything acts on it: which key,
    /// whether the app is active with a key window, who has the keyboard, and Edit > Undo's
    /// title and whether it is enabled then. A key the record has no line for never reached
    /// the app at all.
    @MainActor
    private enum KeysArriving {
        static var watching: Any?

        static func watch() {
            guard watching == nil else { return }
            watching = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
                KeyRecord.shared.note(said(event))
                return event
            }
        }

        private static func said(_ event: NSEvent) -> String {
            let key = event.charactersIgnoringModifiers ?? "?"
            let command = event.modifierFlags.contains(.command) ? "Command-" : ""
            let window = NSApp.keyWindow
            let responder = window?.firstResponder.map { String(describing: type(of: $0)) } ?? "none"
            let undo = NSApp.mainMenu.flatMap(undoItem)
            let menu = undo.map { "Edit menu item \"\($0.title)\", enabled \($0.isEnabled) as last validated" } ?? "no Undo item"
            return "key \(command)\(key): app active \(NSApp.isActive), key window \(window != nil), first responder \(responder), \(menu)"
        }

        /// The menu item Command-Z is, wherever it is in the menu bar.
        private static func undoItem(in menu: NSMenu) -> NSMenuItem? {
            for item in menu.items {
                if item.keyEquivalent == "z", item.keyEquivalentModifierMask == .command { return item }
                if let found = item.submenu.flatMap(undoItem) { return found }
            }
            return nil
        }
    }
#endif
