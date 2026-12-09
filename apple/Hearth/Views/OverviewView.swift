import HearthKit
import SwiftUI

/// Home: the household's net worth and how it got here, beside what needs the person, in the
/// frame every screen shares. The books' view keeps it current, as the sidebar's count reads
/// it on every screen.
/// Net worth opens beside it what it is made of.
struct OverviewView: View {
    let model: OverviewModel
    let isSample: Bool
    /// Whether what net worth is made of is beside the page.
    @State private var madeOfShown = false
    @State private var resting = false
    @State private var openedStart = false

    var body: some View {
        frame
            .modifier(SettlesInspector(resting: $resting, shown: madeOfShown))
            .inspector(isPresented: Binding(get: { !resting && madeOfShown }, set: { if !$0 { madeOfShown = false } })) {
                if let overview = model.content {
                    NetWorthInspector(overview: overview) { madeOfShown = false }
                        .inspectorColumnWidth(
                            min: InspectorFit.journal.least, ideal: InspectorFit.journal.opens,
                            max: InspectorFit.journal.most)
                }
            }
            .onChange(of: model.content != nil, initial: true) {
                // A debug build asked to open Home with it beside the page opens it once the
                // figures are in.
                if model.content != nil, StartScreen.homeNetWorth, !openedStart {
                    openedStart = true
                    openingInspector { madeOfShown = true }
                }
            }
    }

    private var frame: some View {
        ScreenFrame {
            ScopeBar(whose: .narrows(model.content?.whose), say: model.content.map { FrameWords.monthSoFar($0.asOf) }) {
                ScopeGreyed(symbol: "calendar", text: "This month")
                    .help("Home shows this month. Choosing another period is coming.")
                    .accessibilityIdentifier("scope.period")
            }
        } content: {
            switch model.state {
            case .starting, .loading:
                Waiting(text: "Working out the books", identifier: "overview.loading")
            case .signedOut:
                // Gone the moment the engine says so; the window moves on to signing in.
                Color.clear
            case .ready(let overview):
                if overview.connected {
                    Home(overview: overview, isSample: isSample, madeOfShown: $madeOfShown)
                } else {
                    Unavailable(
                        title: "No accounts yet",
                        detail: "Net worth appears once an account is in the books.")
                }
            case .failed(let summary):
                Unavailable(title: "The books could not be worked out", detail: summary)
            case .missing:
                Unavailable(title: "Nothing to show", detail: "There is nothing for you here.")
            case .stopped:
                Unavailable(
                    title: "Hearth's engine stopped", detail: "Quit hearth and open it again.")
            }
        }
    }
}

private struct Home: View {
    let overview: Overview
    let isSample: Bool
    @Binding var madeOfShown: Bool
    /// Whether tax is counted as spending, as the person chose in Reports.
    @AppStorage(TaxInSpending.key) private var withTax = false
    @Environment(Navigator.self) private var navigator

    /// The width of the column Needs you is in, the mock's own.
    private static let side: CGFloat = 372
    /// The least the net worth column is drawn at beside it.
    private static let least: CGFloat = 320
    /// The width the page's columns have, inside its margins.
    @State private var width: CGFloat = 1000

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                // The month in three figures, from the spending answer, once it is in.
                if let spending {
                    VStack(alignment: .leading, spacing: 8) {
                        SectionHead(
                            title: SpendingWords.monthChoice(spending.period.from, asOf: spending.asOf) == "This month"
                                ? "\(FrameWords.monthName(spending.period.from)) so far"
                                : SpendingWords.monthYear(spending.period.from),
                            sub: Figures.span(from: spending.period.from, to: spending.period.to)
                                .replacingOccurrences(of: ", \(spending.period.to.year)", with: ""))
                        MonthTiles(spending: spending)
                    }
                }
                // Side by side where both columns have their room; narrower, as beside an
                // inspector, net worth first, as what was opened beside it, and what needs the
                // person under it.
                if width >= Self.side + 32 + Self.least {
                    HStack(alignment: .top, spacing: 32) {
                        main.frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                        side.frame(width: Self.side, alignment: .leading)
                    }
                } else {
                    VStack(alignment: .leading, spacing: 26) {
                        main
                        side
                    }
                }
            }
            .padding(.horizontal, FrameMetrics.margin)
            .onGeometryChange(for: CGFloat.self) { $0.size.width - 2 * FrameMetrics.margin } action: { width = $0 }
            .padding(.top, FrameMetrics.top)
            .padding(.bottom, 28)
        }
        // A scroll view asks for the width its content would like as its least; Home asks for
        // none, so a small screen narrows it rather than fold the sidebar away.
        .frame(minWidth: 0, maxWidth: .infinity)
        .footnote(sentences: footnote)
        .task(id: overview.computedAt) {
            // Which prices are older is the holdings' to say, asked for only when one is.
            if overview.netWorth.stalePrices > 0 { await navigator.desk.holdings.refresh() }
        }
    }

    /// Net worth, and the latest rows under it.
    private var main: some View {
        VStack(alignment: .leading, spacing: 26) {
            NetWorthSection(overview: overview, madeOfShown: $madeOfShown)
            if let latest = overview.latest, !latest.isEmpty {
                LatestRows(entries: latest, currency: overview.currency, asOf: overview.asOf)
            }
        }
    }

    /// What needs the person, and the month's top categories under it.
    private var side: some View {
        VStack(alignment: .leading, spacing: 26) {
            NeedsYou(overview: overview, isSample: isSample)
            if let spending {
                TopCategories(spending: spending)
            }
        }
    }

    /// The books' own month of spending, while the engine answers it.
    private var spending: Spending? { navigator.desk.spending.content }

    /// When the figures were worked out, and what they rest on and leave out, the first line
    /// known to accessibility as the figures' freshness.
    private var footnote: [FootnoteSentence] {
        FrameWords.homeFootnote(overview, withTax: withTax && overview.taxed, spending: spending)
    }
}

/// Net worth: whose and on what day, the figure, its one comparison, and how it got here.
private struct NetWorthSection: View {
    let overview: Overview
    @Binding var madeOfShown: Bool
    @Environment(Navigator.self) private var navigator

    private var worth: Overview.NetWorth { overview.netWorth }

    /// The balance sheet the figure is, where the engine says it is one.
    private var sheet: [String: String]? {
        if worth.isKnown, case .sheet(let given, _) = worth.leads?["value"] { given } else { nil }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionHead(
                title: "Net worth",
                sub: FrameWords.netWorthSub(worth, asOf: overview.asOf),
                link: sheet.map { given in
                    SectionHead.Link(title: "Balance sheet", identifier: "overview.balanceSheet") {
                        navigator.showSheet(given)
                    }
                },
                shorter: Array(FrameWords.netWorthSubs(worth, asOf: overview.asOf).dropFirst())
            )
            .help(worth.label())
            Headline(label: "", comparison: comparison) { figure }
                .padding(.top, 2)
            if overview.history.count > 1 {
                NetWorthChart(points: overview.history, currency: overview.currency)
                    .frame(minWidth: 0)
                    .padding(.top, 10)
            }
        }
    }

    @ViewBuilder
    private var figure: some View {
        if worth.isKnown, sheet != nil || worth.madeOf != nil {
            // Net worth opens beside it what it is made of, whose lines lead on.
            Button { openingInspector { madeOfShown.toggle() } } label: { known }
                .buttonStyle(.plain)
                .help("What makes up this number")
                .accessibilityIdentifier("overview.netWorth")
        } else if worth.isKnown {
            known
        } else {
            Text("Not known yet")
                .font(.system(size: 24, weight: .semibold))
                .foregroundStyle(Palette.ink2)
                .accessibilityIdentifier("overview.netWorth")
        }
    }

    private var known: some View {
        HeadlineFigure(text: Figures.total(worth.value, currency: overview.currency), size: 24)
            .textSelection(.enabled)
            // Drawn anew when it changes: selectable text keeps what accessibility first read
            // of it, so a figure that changed under it was still read out as the old one.
            .id(worth.value)
            // And said from the moment it is drawn: selectable text tells accessibility its
            // words only once it has laid them out, so the figure read the instant it
            // appeared was read as nothing.
            .accessibilityValue(Figures.total(worth.value, currency: overview.currency))
            .accessibilityIdentifier("overview.netWorth")
    }

    /// One comparison, as every headline has at most: since the month began.
    private var comparison: HeadlineComparison? {
        guard worth.isKnown, let since = worth.sinceMonthStart else { return nil }
        let tone: HeadlineComparison.Tone =
            switch Figures.direction(since) {
            case .up: .favourable
            case .down: .unfavourable
            case .none: .neither
            }
        return HeadlineComparison(
            change: FrameWords.change(since, currency: overview.currency), tone: tone,
            against: "since \(FrameWords.monthStart(overview.asOf))")
    }
}

/// What needs the person, one line and one button each: rows waiting in Review, a bank to
/// sign in to again or an update that went wrong, a price older than it should be.
private struct NeedsYou: View {
    let overview: Overview
    let isSample: Bool
    @Environment(Navigator.self) private var navigator
    @Environment(Session.self) private var session

    private var desk: Desk { navigator.desk }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHead(title: "Needs you")
            NeedsYouList {
                if overview.review.waiting > 0 {
                    NeedsYouRow(
                        text: waitingWords, identifier: "overview.review.count",
                        action: .init("Review", identifier: "overview.review") { navigator.place = .review })
                }
                ForEach(banks, id: \.self) { line in
                    NeedsYouRow(text: line.text, identifier: "overview.bank", action: action(line))
                }
                ForEach(prices, id: \.self) { line in
                    NeedsYouRow(
                        text: line, identifier: "overview.stale",
                        action: .init("Show", identifier: "overview.stale.show") { navigator.place = .holdings })
                }
                if overview.review.waiting == 0, banks.isEmpty, prices.isEmpty {
                    NeedsYouRow(text: "Nothing needs you", identifier: "overview.settled", settled: true)
                }
            }
        }
    }

    private var waitingWords: String {
        "\(ReviewWords.transactions(overview.review.waiting)) to review"
    }

    /// One line of what the banks need of the person, and the bank to sign in to again, where
    /// the line is that and the app can start it.
    private struct BankLine: Hashable {
        let text: String
        var signIn: SigningIn?
    }

    /// What the banks need of the person, as the toolbar's item says it, each one line: a bank
    /// to sign in to again by its name, the sample's invented one among them.
    private var banks: [BankLine] {
        guard let banks = desk.sync.banks else { return [] }
        var lines: [BankLine] = []
        for bank in banks.banksToSignIn {
            // Beside its button, which says the rest, the line is short enough not to be cut.
            let signIn = isSample ? nil : SigningIn(bank)
            lines.append(
                BankLine(
                    text: signIn == nil
                        ? "\(bank.institution) needs you to sign in again" : "\(bank.institution) needs a sign-in",
                    signIn: signIn))
        }
        let signIn = Set(banks.banksToSignIn.map(\.institution))
        for note in banks.notes(sample: isSample) where note.needsYou {
            // A bank to sign in to is said above, by its name alone.
            if note.signIn != nil || signIn.contains(where: { note.text.hasPrefix("\($0) needs you to sign in") }) {
                continue
            }
            lines.append(BankLine(text: note.text))
        }
        return lines
    }

    /// The one thing to do about a line: a bank of the person's own to sign in to again is
    /// signed in to from here, in one click, as from its row in Settings; anything else, and
    /// the sample's invented bank, opens how the banks stand.
    private func action(_ line: BankLine) -> NeedsYouRow.Action {
        guard let bank = line.signIn, let flow = session.connect else {
            return .init("Show", identifier: "overview.bank.show", help: "How your banks stand") {
                navigator.banksShown = true
            }
        }
        let waiting = flow.signInWaiting(bank)
        return .init(
            ConnectWords.signInButton(waiting: waiting), identifier: "overview.bank.signIn",
            help: waiting
                ? "Finish signing in to \(bank.institution) in your browser"
                : "Sign in to \(bank.institution) again in your browser, through Plaid",
            disabled: flow.isRunning || session.isRestarting
        ) {
            ConnectHost.showBooks()
            Task { await flow.begin(.signInAgain(bank)) }
        }
    }

    /// Each holding valued at a price older than its source should lag, by its name, once the
    /// holdings are in; until then, how many, as the net worth says.
    private var prices: [String] {
        let stale = overview.netWorth.stalePrices
        guard stale > 0 else { return [] }
        if let holdings = desk.holdings.content {
            var seen = Set<String>()
            let named = holdings.accounts.flatMap(\.held).compactMap(FrameWords.stale).filter { seen.insert($0).inserted }
            if !named.isEmpty { return named }
        }
        return [stale == 1 ? "One price is older than it should be" : "\(stale.formatted()) prices are older than they should be"]
    }
}
