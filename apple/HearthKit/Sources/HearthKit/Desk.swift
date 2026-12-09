import Foundation
import Observation

/// The screens of the books while they are open to someone, each asking the one engine: the
/// Overview, the accounts the Accounts tree shows and the sidebar marks, Review, the
/// journal, Holdings, Statements, and each account's own page as it is opened.
@MainActor
@Observable
public final class Desk {
    /// Whose money the screens of the books show, one choice for them all.
    public let whose: Whose
    /// The household's net worth and what waits, of everything the viewer may see whatever is
    /// chosen: what the sidebar counts, whom the owner pill colours, and Home under everything.
    public let overview: OverviewModel
    /// Home under a choice of whose money, asked only while one is chosen (`home`).
    public let narrowedOverview: OverviewModel
    /// Every account the viewer may see, whatever is chosen: the sidebar's, the toolbar's
    /// title's and Settings'.
    public let accounts: ScreenModel<Accounts>
    /// The Accounts screen under a choice of whose money, asked only while one is chosen
    /// (`accountsShown`).
    public let narrowedAccounts: ScreenModel<Accounts>
    public let transactions: JournalModel
    /// The sync control every screen shows in the toolbar.
    public let sync: SyncModel
    /// Every review decision, wherever it is made, and the one an Undo takes back.
    public let decisions: Decisions
    public let review: ReviewModel
    /// The rows whose other side hearth does not see, answered a group at a time.
    public let whereItWent: ScreenModel<WherePage>
    /// What the investment accounts the viewer may see hold, under the choice of whose money.
    public let holdings: ScreenModel<Holdings>
    /// The same of everything the viewer may see, as Settings says whose positions are
    /// withheld, asked only while a choice narrows `holdings`.
    public let wholeHoldings: ScreenModel<Holdings>
    /// The books read the way a business reads its own: Summary, the income statement, the
    /// balance sheet and year by year.
    public let statements: StatementsModel
    /// Bringing the household's ledger in, and matching accounts to it.
    public let ledger: LedgerFlow
    /// The viewer's accounts kept by hand, and how they may name another one.
    public let kept: ScreenModel<KeptScreen>
    /// The books' own month of spending, as Home's row of three and top categories read it.
    public let spending: ScreenModel<Spending>
    /// The month the Spending screen is on, which its scope bar changes.
    public let spendingMonth: ScreenModel<Spending>
    /// The household's categories, as the viewer is told of them.
    public let categories: ScreenModel<Categories>
    /// How the household started its categories, and each way it may start.
    public let starters: ScreenModel<Starters>
    /// How the categories read: each act display alone, never a recompute.
    public private(set) var categoryDesk: CategoryDesk!
    /// Saying whose the member's own connected accounts nobody has claimed yet are, as a bank
    /// connected after the first run leaves them; nil over an engine that takes no act on the
    /// household itself.
    public let claiming: Claiming?
    /// Entering or replacing a Plaid account's keys, as Settings' Banks does; nil as `claiming`.
    public let keys: KeyEntry?
    /// True while a bank just connected is asked for until the bridge has taken it up.
    public private(set) var bringingIn = false

    /// The places of the Accounts tree the person closed (`AccountTree.key`), remembered for
    /// this household as they change.
    public var closedPlaces: Set<String> {
        didSet { rememberClosedPlaces(closedPlaces.sorted()) }
    }

    /// The row of the Accounts tree last chosen, so Back returns to it, scrolled to.
    @ObservationIgnored public var accountsChosen: String?

    /// Where the books open: Home, or Review where the first run's closing step asked for it.
    @ObservationIgnored public var landing: FirstRunLanding = .home

    private let engine: any Asking
    private let acting: any Acting
    @ObservationIgnored private let rememberClosedPlaces: ([String]) -> Void
    private let signedOut: @MainActor () -> Void
    @ObservationIgnored private let pause: @Sendable (Duration) async throws -> Void
    @ObservationIgnored private var journals: [() -> JournalModel?] = []
    @ObservationIgnored private var pages: [() -> ScreenModel<AccountPage>?] = []

    /// `ledgerAsked` says whether this member was asked on this Mac if they keep a ledger,
    /// and `rememberLedgerAsked` keeps that they were; `reviewOrder` is the order Review was
    /// put in last on this Mac, which `rememberReviewOrder` keeps.
    public init(
        engine: any Acting, signedOut: @escaping @MainActor () -> Void = {},
        pause: @escaping @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) },
        ledgerAsked: @escaping () -> Bool = { true }, rememberLedgerAsked: @escaping () -> Void = {},
        closedPlaces: [String] = [], rememberClosedPlaces: @escaping ([String]) -> Void = { _ in },
        reviewOrder: ReviewOrder = .size, rememberReviewOrder: @escaping @MainActor (ReviewOrder) -> Void = { _ in }
    ) {
        self.engine = engine
        self.acting = engine
        self.closedPlaces = Set(closedPlaces)
        self.rememberClosedPlaces = rememberClosedPlaces
        self.signedOut = signedOut
        self.pause = pause
        let whose = Whose()
        self.whose = whose
        overview = OverviewModel(engine: engine, hears: whose, pause: pause, signedOut: signedOut)
        narrowedOverview = OverviewModel(engine: engine, whose: whose, pause: pause, signedOut: signedOut)
        accounts = ScreenModel(engine: engine, screen: "accounts", hears: whose, pause: pause, signedOut: signedOut)
        narrowedAccounts = ScreenModel(
            engine: engine, screen: "accounts", whose: whose, pause: pause, signedOut: signedOut)
        transactions = JournalModel(engine: engine, whose: whose, pause: pause, signedOut: signedOut)
        sync = SyncModel(engine: engine, pause: pause, signedOut: signedOut)
        decisions = Decisions(engine: engine, signedOut: signedOut)
        review = ReviewModel(
            engine: engine, decisions: decisions, order: reviewOrder, remember: rememberReviewOrder, whose: whose,
            pause: pause, signedOut: signedOut)
        whereItWent = ScreenModel(engine: engine, screen: "where", pause: pause, signedOut: signedOut)
        holdings = ScreenModel(engine: engine, screen: "holdings", whose: whose, pause: pause, signedOut: signedOut)
        wholeHoldings = ScreenModel(engine: engine, screen: "holdings", pause: pause, signedOut: signedOut)
        statements = StatementsModel(engine: engine, whose: whose, pause: pause, signedOut: signedOut)
        ledger = LedgerFlow(
            engine: engine, asked: ledgerAsked, remember: rememberLedgerAsked, pause: pause,
            signedOut: signedOut)
        kept = ScreenModel(engine: engine, screen: "kept", pause: pause, signedOut: signedOut)
        spending = ScreenModel(engine: engine, screen: "spending", whose: whose, pause: pause, signedOut: signedOut)
        spendingMonth = ScreenModel(
            engine: engine, screen: "spending", whose: whose, pause: pause, signedOut: signedOut)
        categories = ScreenModel(
            engine: engine, screen: "categories", whose: whose, pause: pause, signedOut: signedOut)
        starters = ScreenModel(engine: engine, screen: "starters", pause: pause, signedOut: signedOut)
        if let keeping = engine as? any Keeping {
            claiming = Claiming(
                engine: keeping,
                whose: ScreenModel(engine: engine, screen: "whose", pause: pause, signedOut: signedOut))
            keys = KeyEntry(engine: keeping)
        } else {
            claiming = nil
            keys = nil
        }
        let transactions = transactions
        journals = [{ transactions }]
        categoryDesk = CategoryDesk(engine: engine, signedOut: signedOut) { [weak self] in await self?.relabelled(pause: pause) }
        decisions.whenDecided { [weak self] in await self?.decided(pause: pause) }
        // What the ledger's steps change is in the books too, once they are worked out again.
        ledger.whenChanged { [weak self] in await self?.decided(pause: pause) }
        whose.whenChanged { [weak self] in await self?.chosen() }
        // Accounts said to be someone's are in the books once they are worked out again.
        claiming?.whenClaimed { [weak self] in await self?.claimed(pause: pause) }
    }

    /// Home's figures: everything's, or under a choice of whose money, the narrowed ones once
    /// they have answered under it. Until then what was on screen stays, as it does while a
    /// screen asks for another period, and says whose money it is of.
    public var home: OverviewModel {
        narrowed(narrowedOverview, else: overview)
    }

    /// The Accounts screen's accounts, and those the journal may be narrowed to, as `home`.
    public var accountsShown: ScreenModel<Accounts> {
        narrowed(narrowedAccounts, else: accounts)
    }

    /// What Settings says whose positions are withheld from: everything the viewer may see.
    public var householdHoldings: ScreenModel<Holdings> {
        holdings.content?.whose?.current?.isEverything == false ? wholeHoldings : holdings
    }

    private func narrowed<Content: Screen & Narrowed>(
        _ narrowed: ScreenModel<Content>, else whole: ScreenModel<Content>
    ) -> ScreenModel<Content> {
        guard let chosen = whose.chosen, narrowed.content?.whose?.chosen == chosen else { return whole }
        return narrowed
    }

    /// After another choice of whose money: every screen that narrows asked again, all at
    /// once, those not asked yet left to ask when they are shown. The journal and Review keep
    /// an account they are narrowed to only where the choice holds it, as their account menus
    /// then offer only those.
    private func chosen() async {
        if whose.narrows {
            // First, as the journal's account is kept by what it lists.
            await narrowedAccounts.refresh()
        }
        let held = { [whose, narrowedAccounts] (id: String) in
            !whose.narrows || narrowedAccounts.content?.account(id) != nil
        }
        var filter = transactions.filter
        if let account = filter.account, !held(account.id) {
            filter.account = nil
        }
        var query = review.query
        if let account = query.account, !held(account.value) {
            query.account = nil
        }
        let others = journals.dropFirst().compactMap { $0() }.filter { $0.whose != nil && $0.state != .starting }
        // Each asked as its own task on the main actor, so the screen in front never waits on
        // the others' answers.
        var asks: [Task<Void, Never>] = []
        func ask(_ refresh: @escaping @MainActor () async -> Void) {
            asks.append(Task { @MainActor in await refresh() })
        }
        if whose.narrows {
            let overview = narrowedOverview
            ask { await overview.refresh() }
        }
        for screen in [spending, spendingMonth] where screen.state != .starting {
            ask { await screen.refresh() }
        }
        let categories = categories
        if categories.state != .starting { ask { await categories.refresh() } }
        let holdings = holdings
        if holdings.state != .starting { ask { await holdings.refresh() } }
        let statements = statements
        ask { await statements.refresh() }
        let review = review
        if query != review.query {
            ask { await review.apply(query) }
        } else if review.state != .starting {
            ask { await review.reload() }
        }
        let transactions = transactions
        if filter != transactions.filter {
            ask { await transactions.apply(filter) }
        } else if transactions.state != .starting {
            ask { await transactions.reload() }
        }
        for journal in others {
            ask { await journal.reload() }
        }
        for asked in asks {
            await asked.value
        }
    }

    /// One account's own page: its balance and what it rests on.
    public func account(_ id: String) -> ScreenModel<AccountPage> {
        let page = ScreenModel<AccountPage>(engine: engine, screen: "account", given: ["id": .text(id)], signedOut: signedOut)
        pages.append { [weak page] in page }
        return page
    }

    /// A transaction not made yet, on `account`, one of the viewer's accounts kept by hand.
    public func newEntry(on account: Kept, kept: [Kept], today: Day) -> EntryEditor {
        EntryEditor(newOn: account, kept: kept, today: today, engine: acting, decisions: decisions)
    }

    /// Counting an account kept by hand, or naming one hearth does not see.
    public func byHand() -> ByHandSheet {
        ByHandSheet(decisions: decisions)
    }

    /// One account's journal, which every filter of it keeps to that account.
    public func journal(of account: AccountRef) -> JournalModel {
        let journal = JournalModel(engine: engine, pinned: account, signedOut: signedOut)
        journals.append { [weak journal] in journal }
        return journal
    }

    /// The journal narrowed to `filter`, on its own, as an inspector lists the rows a figure
    /// is made of.
    public func journal(narrowedTo filter: JournalFilter) -> JournalModel {
        let journal = JournalModel(engine: engine, filter: filter, whose: whose, signedOut: signedOut)
        journals.append { [weak journal] in journal }
        return journal
    }

    /// Where one security's price comes from, and its history, as Holdings shows it beside a
    /// holding.
    public func priceHistory(_ symbol: String) -> ScreenModel<PriceHistory> {
        ScreenModel(engine: engine, screen: "price_history", given: ["symbol": .text(symbol)], signedOut: signedOut)
    }

    /// The editor of one row, by the id the journal gives it (`Entry.entry`), whatever kind
    /// of row it is. What it saves is a decision as any other, with the one Undo.
    public func editor(_ id: String) -> EntryEditor {
        EntryEditor(id: id, engine: acting, decisions: decisions)
    }

    /// One row's detail, as Review and Transactions show it.
    public func reviewRow(_ id: String) -> ScreenModel<ReviewDetail> {
        ScreenModel(engine: engine, screen: "review_row", given: ["id": .text(id)], signedOut: signedOut)
    }

    /// A bank was just connected by `hearth link`, which records it and syncs nothing: the
    /// bridge takes it up and, where it may ask the banks, brings its accounts and history in.
    /// The banks are asked again every second until the new one is listed with its accounts
    /// and no sync runs, for a minute at most, then every screen as after a decision.
    ///
    /// A new bank's accounts feed nothing until whose they are is said, so the banks list
    /// none for it: once the bridge may ask the banks, the member's connected accounts nobody
    /// has claimed (`whose`) are asked for too, and the wait ends once more of them are listed,
    /// so whose they are can be asked at once.
    public func newBank() async {
        bringingIn = true
        defer { bringingIn = false }
        let before = sync.banks?.banks.count ?? 0
        let unsaid = claiming?.unsaid.count ?? 0
        for _ in 0..<60 {
            await sync.refresh()
            if let banks = sync.banks, !banks.asking.isEmpty, let claiming {
                await claiming.whose.refresh()
                if claiming.unsaid.count > unsaid, !banks.running { break }
            }
            if let banks = sync.banks, banks.banks.count > before, !banks.running,
                banks.asking.isEmpty || banks.banks.allSatisfy({ !$0.accounts.isEmpty })
            {
                break
            }
            do {
                try await pause(.seconds(1))
            } catch {
                return
            }
        }
        await accounts.refresh()
        await decided(pause: pause)
    }

    /// The member just signed in to `bank` again through `hearth link`, which marks its
    /// connection working and syncs nothing: the bridge takes it up and, where it may ask the
    /// banks, syncs it at once. The banks are asked again every second until the bank no longer
    /// wants a sign-in and, where the bridge may ask, its sync has ended, for a minute at most,
    /// then every screen as after a decision, as after a bank is connected.
    public func signedInAgain(_ bank: SigningIn) async {
        let before = sync.banks?.bank(token: bank.token)?.syncedAt
        for _ in 0..<60 {
            await sync.refresh()
            if let banks = sync.banks, !banks.running {
                let now = banks.bank(token: bank.token)
                // Gone from the banks altogether is as settled as it will be.
                guard let now else { break }
                if !now.wantsSignIn, banks.asking.isEmpty || now.syncedAt != before || now.trouble != nil { break }
            }
            do {
                try await pause(.seconds(1))
            } catch {
                return
            }
        }
        await accounts.refresh()
        await decided(pause: pause)
    }

    /// Whose some connected accounts are was just said: the banks, which list the accounts
    /// each feeds, at once, and every screen as after a decision, as the books are worked out
    /// again with the accounts in them.
    private func claimed(pause: @escaping @Sendable (Duration) async throws -> Void) async {
        await sync.refresh()
        await decided(pause: pause)
    }

    /// After a decision, beside the queue, which asks again itself: the rows seen from one side
    /// and the counts at once, as the desk has them; the figures and journals as the recompute
    /// the decision started brings them.
    private func decided(pause: @escaping @Sendable (Duration) async throws -> Void) async {
        if whereItWent.state != .starting {
            await whereItWent.refresh()
        }
        await overview.refresh()
        if whose.narrows { await narrowedOverview.refresh() }
        if kept.state != .starting {
            await kept.refresh()
        }
        // The whole and, while a choice narrows Home and Accounts, the narrowed.
        let overviews = whose.narrows ? [overview, narrowedOverview] : [overview]
        let accounts = whose.narrows ? [accounts, narrowedAccounts] : [accounts]
        let journals = journals.compactMap { $0() }
        let pages = pages.compactMap { $0() }
        Task {
            for overview in overviews {
                await Self.follow(pause: pause) { await overview.refresh() }
            }
            for accounts in accounts where accounts.state != .starting {
                await Self.follow(pause: pause) { await accounts.refresh() }
            }
            for page in pages where page.state != .starting {
                await Self.follow(pause: pause) { await page.refresh() }
            }
            for journal in journals {
                KeyRecord.shared.note("journal: followed after a decision (\(journal.state))")
                guard journal.state == .ready else { continue }
                await Self.follow(pause: pause) { await journal.refresh() }
            }
        }
    }

    /// After an act on the categories: every screen that reads a category's label, asked again
    /// at once, a display act starting no recompute.
    ///
    /// A kind, a forget, a merge or an Undo of one changes the books, and the engine works them out
    /// again: every screen on hand then asks again while it does, so what changed shows the
    /// moment the books are ready, and a screen says it is being worked out until then
    /// (`recomputing`), never showing the figures from before as current.
    private func relabelled(pause: @escaping @Sendable (Duration) async throws -> Void) async {
        await categories.refresh()
        // Whether the household has started, which a set chosen or taken back changes.
        if starters.state != .starting {
            await starters.refresh()
        }
        for screen in [spending, spendingMonth] where screen.state != .starting {
            await screen.refresh()
        }
        await overview.refresh()
        // Asked for afresh, never only asked whether anything changed: a label changes no
        // books, so their moment, the rows they list and their counts all stay as they were.
        for journal in journals.compactMap({ $0() }) where journal.state == .ready {
            await journal.reload()
        }
        let categories = categories
        Task { await Self.follow(pause: pause) { await categories.refresh() } }
        let holdings = holdings
        for screen in [spending, spendingMonth] where screen.state != .starting {
            Task { await Self.follow(pause: pause) { await screen.refresh() } }
        }
        if holdings.state != .starting {
            Task { await Self.follow(pause: pause) { await holdings.refresh() } }
        }
        await decided(pause: pause)
    }

    /// Asks again while the books are being recomputed, so what a decision changed shows the
    /// moment they are ready, then leaves the screen to its own pace.
    private static func follow(
        pause: @Sendable (Duration) async throws -> Void, _ refresh: () async -> Duration?
    ) async {
        for _ in 0..<200 {
            guard let wait = await refresh(), wait < .seconds(1) else { return }
            do {
                try await pause(wait)
            } catch {
                return
            }
        }
    }
}
