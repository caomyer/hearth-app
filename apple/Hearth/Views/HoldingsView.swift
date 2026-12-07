import Charts
import HearthKit
import SwiftUI

/// Investments (`.lavish/hearth-whole.html`, `#investments`): what the investment accounts the
/// viewer may see hold, under one headline, grouped by account in the one row style: each
/// holding's units, the price it is valued at and the day that price is of, its value and what
/// it has gained. An old price is marked on its own row and said once in the footnote; another
/// member's positions are one locked line. Choosing a holding shows where its price came from,
/// and its history, in the one inspector. Read-only: no price or lot is changed here.
///
/// Above the holdings, what they are worth by class of asset, as the engine adds them up
/// (`AllocationSection`).
struct HoldingsView: View {
    let model: ScreenModel<Holdings>

    @Environment(Navigator.self) private var navigator
    /// The holding beside the list, by its account and its symbol.
    @State private var selected: HoldingKey?
    @State private var openedStart = false
    /// Whether the inspector is shut for a moment, to be shown again at once (`SettlesInspector`).
    @State private var resting = false
    @AppStorage("holdings.atCost") private var atCost = false

    var body: some View {
        ScreenFrame {
            ScopeBar(
                valuation: .live(atCost: $atCost, identifier: "holdings.basis"),
                say: model.content.map { "As of \(Figures.date($0.asOf))" }
            ) {
                // What is held is what is held today, whatever period another screen is on.
                ScopeGreyed(symbol: "calendar", text: "As of today")
                    .help("Investments shows what is held today.")
                    .accessibilityIdentifier("scope.period")
            }
        } content: {
            content
                .footnote(footnote)
        }
        .task { await model.watch() }
        .modifier(SettlesInspector(resting: $resting, shown: selected != nil))
        .inspector(isPresented: inspecting) {
            if let selected, let holdings = model.content, let found = holdings.find(selected) {
                PriceDetail(
                    desk: navigator.desk, held: found.held, account: found.account,
                    currency: holdings.currency
                ) {
                    self.selected = nil
                }
                .id(selected)
                // Opened at its narrowest, so that beside the list's narrowest fit and the
                // sidebar it fits the smallest window: an inspector given more takes it from
                // the sidebar, which is then cut. It can be drawn wider.
                .inspectorColumnWidth(
                    min: InspectorFit.holdings.least, ideal: InspectorFit.holdings.opens,
                    max: InspectorFit.holdings.most)
            }
        }
        .onChange(of: model.content) { _, holdings in
            // A holding no longer held, or no longer the viewer's to see, is not shown.
            if let selected, holdings?.find(selected) == nil { self.selected = nil }
            // A debug build asked to open on a holding opens it once it is listed.
            guard !openedStart, let symbol = StartScreen.holding, let holdings else { return }
            openedStart = true
            openingInspector {
                selected = holdings.accounts.lazy.flatMap { account in
                    account.held.map { HoldingKey(account: account.id, symbol: $0.symbol) }
                }.first { $0.symbol == symbol }
            }
        }
    }

    private var inspecting: Binding<Bool> {
        Binding(get: { !resting && selected != nil }, set: { shown in if !shown { selected = nil } })
    }

    /// When the prices are of, what is marked and left out, and where the prices came from,
    /// the last known to accessibility as the prices' provenance.
    private var footnote: [FootnoteLine] {
        guard let holdings = model.content else { return [] }
        let lines = InvestmentsWords.footnote(holdings, atCost: atCost)
        return lines.enumerated().map { index, line in
            FootnoteLine(text: line, identifier: index == 0 ? "holdings.priced" : "holdings.provenance")
        }
    }

    @ViewBuilder
    private var content: some View {
        switch model.state {
        case .starting, .loading:
            Waiting(text: "Working out the books", identifier: "holdings.loading")
        case .signedOut:
            Color.clear
        case .failed(let summary):
            Unavailable(title: "The books could not be worked out", detail: summary)
        case .missing:
            Unavailable(title: "Nothing to show", detail: "There are no holdings for you here.")
        case .stopped:
            Unavailable(title: "Hearth's engine stopped", detail: "Quit Hearth and open it again.")
        case .ready(let holdings):
            HoldingsList(holdings: holdings, atCost: atCost, selected: $selected)
        }
    }
}

/// One holding of one account: a security held in two accounts is two holdings.
struct HoldingKey: Hashable {
    let account: String
    let symbol: String
}

extension Holdings {
    fileprivate func find(_ key: HoldingKey) -> (account: HeldAccount, held: Held)? {
        guard let account = accounts.first(where: { $0.id == key.account }),
            let held = account.held.first(where: { $0.symbol == key.symbol && !$0.isCash })
        else { return nil }
        return (account, held)
    }
}

/// The columns, as wide as their widest figure, so every account's rows line up.
private enum Column {
    static let units: CGFloat = 92
    static let price: CGFloat = 76
    static let from: CGFloat = 156
    static let value: CGFloat = 116
    static let gain: CGFloat = 100
    static let spacing: CGFloat = 12
    /// The narrowest a holding's name is given before the columns beside it give way.
    static let name: CGFloat = 120
    /// A row's own room inside its edges (`RowStyle`).
    static let inside: CGFloat = 16
}

/// How many columns the list is wide enough for. Narrower, the day a price is of goes first,
/// an old one then marked by its clock beside the price; narrower still, the units, which the
/// holding's inspector says. The price, the value and the gain always stay.
private enum Fit: Comparable {
    case narrow, medium, wide

    init(width: CGFloat) {
        // A name is given more room before a column is added beside it than it keeps once the
        // columns are all there, so a holding's name is read whole wherever the room allows.
        let always = Column.price + Column.value + Column.gain + 3 * Column.spacing + Column.inside
        if width >= always + 200 + Column.units + Column.from + 2 * Column.spacing {
            self = .wide
        } else if width >= always + 160 + Column.units + Column.spacing {
            self = .medium
        } else {
            self = .narrow
        }
    }

    /// The narrowest the list is drawn, its margins included.
    static let narrowest: CGFloat = {
        let narrowest =
            Column.name + Column.price + Column.value + Column.gain + 3 * Column.spacing + Column.inside
            + 2 * FrameMetrics.margin
        // Beside its price at the least window, with the sidebar at its widest.
        assert(InspectorFit.fits(narrowest, beside: InspectorFit.holdings))
        return narrowest
    }()

    var units: Bool { self != .narrow }
    var from: Bool { self == .wide }
}

extension EnvironmentValues {
    /// How many columns the holdings list is wide enough for.
    @Entry fileprivate var fit = Fit.wide
}

/// The width a list is given, never what it would like to be: measured on a space of its own,
/// with the list laid over it, so no column drawn at an earlier width can ask for more. That
/// space asks for no least width either: a least width here is what the inspector's split view
/// adds the inspector's own to, and the sidebar's width that the list runs under with it, and
/// on a screen too small for the window to grow its content was laid out that wide and centred
/// over both edges, the sidebar off the leading one (a test runner's 1024-point screen).
private struct Measured<Content: View>: View {
    var alignment: Alignment = .center
    @ViewBuilder let content: (Fit) -> Content
    /// Nothing until the window says: a list first drawn narrow never asks the window for more.
    @State private var width: CGFloat = 0

    var body: some View {
        Color.clear
            .frame(minWidth: 0, idealWidth: Fit.narrowest, maxWidth: .infinity, maxHeight: .infinity)
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            .overlay(alignment: alignment) {
                content(Fit(width: width - 2 * FrameMetrics.margin))
                    .environment(\.fit, Fit(width: width - 2 * FrameMetrics.margin))
            }
            .clipped()
    }
}

private struct HoldingsList: View {
    let holdings: Holdings
    let atCost: Bool
    @Binding var selected: HoldingKey?

    var body: some View {
        Measured { fit in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    HoldingsHead(holdings: holdings, atCost: atCost)
                    if let allocation = holdings.allocation, !allocation.classes.isEmpty || (allocation.unpriced ?? 0) > 0 {
                        AllocationSection(allocation: allocation, currency: holdings.currency, columns: fit == .wide ? 4 : 2)
                            .padding(.top, 20)
                    }
                    SectionHead(title: "Holdings", sub: "By account")
                        .padding(.top, 26)
                        .padding(.bottom, 6)
                    if holdings.accounts.isEmpty {
                        Text("No investment positions in the accounts you can see.")
                            .foregroundStyle(Palette.ink2)
                            .rowStyle(.row)
                            .accessibilityIdentifier("holdings.none")
                    } else {
                        ColumnHeads(atCost: atCost)
                        ForEach(holdings.accounts) { account in
                            AccountHoldings(account: account, holdings: holdings, atCost: atCost, selected: $selected)
                        }
                        TotalLine(holdings: holdings, atCost: atCost)
                    }
                    ForEach(holdings.withheld) { withheld in
                        LockedLine(text: withheld.sentence, identifier: "holdings.withheld")
                    }
                }
                .font(.system(size: 13))
                .padding(.horizontal, FrameMetrics.margin)
                .padding(.top, FrameMetrics.top)
                .padding(.bottom, 24)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

/// The headline: what the figure is, the figure, and its one comparison, the gain not yet
/// realised.
private struct HoldingsHead: View {
    let holdings: Holdings
    let atCost: Bool

    private var totals: Holdings.Totals { holdings.totals }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(InvestmentsWords.label(atCost: atCost))
                .font(.system(size: 13))
                .foregroundStyle(Palette.ink2)
                .accessibilityIdentifier("holdings.basisLabel")
            // Not made selectable, as Home's figure is: this one changes with the scope bar's
            // switch, and must read as what it says now.
            HeadlineFigure(text: Holdings.total(totals, atCost: atCost, currency: holdings.currency))
                .padding(.top, 2)
                .accessibilityIdentifier("holdings.total")
            let gain = InvestmentsWords.gain(totals, currency: holdings.currency)
            HStack(spacing: 6) {
                Text(gain.change)
                    .fontWeight(.semibold)
                    .monospacedDigit()
                    .foregroundStyle(colour(gain.direction))
                    .accessibilityIdentifier("holdings.gain")
                Text(gain.against)
                    .foregroundStyle(Palette.ink2)
            }
            .font(.system(size: 13))
            .padding(.top, 2)
        }
    }

    private func colour(_ direction: Figures.Direction) -> Color {
        switch direction {
        case .up: Palette.favourable
        case .down: Palette.unfavourable
        case .none: Palette.ink2
        }
    }
}

private struct ColumnHeads: View {
    let atCost: Bool
    @Environment(\.fit) private var fit

    var body: some View {
        HStack(spacing: Column.spacing) {
            Text("Holding").frame(maxWidth: .infinity, alignment: .leading)
            if fit.units {
                Text("Units").frame(width: Column.units, alignment: .trailing)
            }
            Text("Price").frame(width: Column.price, alignment: .trailing)
            if fit.from {
                Text("Price from").frame(width: Column.from, alignment: .leading)
            }
            Text(atCost ? "Cost" : "Value").frame(width: Column.value, alignment: .trailing)
            Text("Gain").frame(width: Column.gain, alignment: .trailing)
        }
        .rowStyle(.head)
        .accessibilityElement(children: .contain)
    }
}

/// One account: its name, which opens it, whose it is, its totals, and what it holds.
private struct AccountHoldings: View {
    let account: Holdings.HeldAccount
    let holdings: Holdings
    let atCost: Bool
    @Binding var selected: HoldingKey?

    @Environment(Navigator.self) private var navigator
    @Environment(\.fit) private var fit

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: Column.spacing) {
                HStack(spacing: 8) {
                    Button(account.name) {
                        navigator.open(AccountRef(id: account.id, name: account.name))
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                    .help("Open \(account.name)")
                    .accessibilityIdentifier("holdings.account.\(account.name)")
                    if account.whose != nil {
                        OwnerPill(owners: account.owners, members: navigator.desk.members)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if account.known {
                    Text(InvestmentsWords.total(account.totals, atCost: atCost, currency: holdings.currency))
                        .monospacedDigit()
                        .foregroundStyle(Palette.ink)
                        .frame(width: Column.value, alignment: .trailing)
                        .accessibilityIdentifier("holdings.account.total.\(account.name)")
                    Text(InvestmentsWords.gain(account.totals.gain))
                        .monospacedDigit()
                        .foregroundStyle(GainColour.of(account.totals.gain))
                        .frame(width: Column.gain, alignment: .trailing)
                }
            }
            .font(.system(size: 13, weight: .semibold))
            .rowStyle(.group)
            if let absence = account.absence {
                NotKnown(account: account, absence: absence)
            }
            ForEach(account.held) { held in
                let key = HoldingKey(account: account.id, symbol: held.symbol)
                HoldingRow(held: held, currencyOf: holdings.currency, atCost: atCost, chosen: selected == key) {
                    openingInspector { selected = held.isCash ? nil : key }
                }
            }
        }
    }
}

/// What every account listed adds up to.
private struct TotalLine: View {
    let holdings: Holdings
    let atCost: Bool

    var body: some View {
        HStack(spacing: Column.spacing) {
            Text("Investments you can see")
                .frame(maxWidth: .infinity, alignment: .leading)
            Text(InvestmentsWords.total(holdings.totals, atCost: atCost, currency: holdings.currency))
                .monospacedDigit()
                .frame(width: Column.value, alignment: .trailing)
            Text(InvestmentsWords.gain(holdings.totals.gain))
                .monospacedDigit()
                .foregroundStyle(GainColour.of(holdings.totals.gain))
                .frame(width: Column.gain, alignment: .trailing)
        }
        .rowStyle(.total)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("holdings.totalLine")
    }
}

/// What one account holds, on its own page: its holdings as Investments lists them, under the
/// same column heads, so its balance above is seen to be what they add up to. A holding opens
/// Investments, where its price's source and history are.
struct AccountHeld: View {
    let account: Holdings.HeldAccount
    let currency: String

    @Environment(Navigator.self) private var navigator

    var body: some View {
        Measured(alignment: .top) { _ in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    SectionHead(title: "Holdings", sub: "As its brokerage last reported. Hearth holds none of its trades or dividends yet.")
                        .padding(.bottom, 6)
                    if let absence = account.absence {
                        NotKnown(account: account, absence: absence)
                    } else {
                        ColumnHeads(atCost: false)
                        ForEach(account.held) { held in
                            HoldingRow(held: held, currencyOf: currency, atCost: false, chosen: false) {
                                if !held.isCash { navigator.go(to: .holdings) }
                            }
                            .help(held.isCash ? "" : "Show in Investments")
                        }
                    }
                }
                .font(.system(size: 13))
                .padding(.horizontal, FrameMetrics.margin)
                .padding(.vertical, 18)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .accessibilityIdentifier("account.held")
    }
}

/// An account whose holdings are not known: what it holds is not nothing, and its owner is
/// told why, with the way to let Hearth read them where that is what it waits on.
private struct NotKnown: View {
    let account: Holdings.HeldAccount
    let absence: String

    @Environment(Navigator.self) private var navigator
    @Environment(\.openSettings) private var openSettings

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "clock")
                .foregroundStyle(Palette.warning)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                Text(absence).foregroundStyle(Palette.ink2)
                    .fixedSize(horizontal: false, vertical: true)
                if notReading {
                    HStack(spacing: 8) {
                        Text("Hearth is not reading what your brokerages hold. You can let it in Settings.")
                            .foregroundStyle(Palette.ink3)
                            .fixedSize(horizontal: false, vertical: true)
                        Button("Open Settings") {
                            SettingsRoute.shared.pane = .banks
                            openSettings()
                        }
                            .buttonStyle(SmallButtonStyle())
                    }
                    .font(.system(size: 12))
                }
            }
            Spacer(minLength: 0)
        }
        .lineLimit(nil)
        .padding(.vertical, 8)
        .rowStyle(.row)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("holdings.notKnown.\(account.name)")
    }

    /// The owner's brokerage waits to be asked what it holds, and this engine may not ask.
    private var notReading: Bool {
        guard account.why == "investment", let banks = navigator.desk.sync.banks else { return false }
        return !banks.asking.contains("holdings")
    }
}

/// One holding, one line: chosen, it shows where its price came from beside the list. An old
/// price is marked here, on its own row: the day it is of in amber, or, where that column has
/// given way, a clock beside the price.
private struct HoldingRow: View {
    let held: Holdings.Held
    /// The books' currency, as every amount on the screen is in.
    let currencyOf: String
    let atCost: Bool
    let chosen: Bool
    let choose: () -> Void
    @Environment(\.fit) private var fit

    private var marked: Bool { !held.isCash && held.freshness != .current }

    var body: some View {
        HStack(spacing: Column.spacing) {
            // Its ticker beside its name where both fit whole; else its name alone, which the
            // inspector heads with its ticker.
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(held.title).foregroundStyle(Palette.ink)
                    if let ticker = held.ticker, !held.isCash {
                        Text(ticker)
                            .font(.system(size: 11.5))
                            .foregroundStyle(Palette.ink3)
                    }
                }
                .fixedSize()
                Text(held.title).foregroundStyle(Palette.ink).truncationMode(.tail)
            }
            .lineLimit(1)
            .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            if fit.units {
                Text(held.isCash ? "" : Figures.units(held.units))
                    .monospacedDigit()
                    .frame(width: Column.units, alignment: .trailing)
            }
            price.frame(width: Column.price, alignment: .trailing)
            if fit.from {
                Text(InvestmentsWords.priceFrom(held))
                    .font(.system(size: 12))
                    .foregroundStyle(marked ? Palette.warning : Palette.ink3)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .frame(width: Column.from, alignment: .leading)
                    .accessibilityIdentifier("holdings.priceFrom")
            }
            value.frame(width: Column.value, alignment: .trailing)
            gain.frame(width: Column.gain, alignment: .trailing)
        }
        .rowStyle(.row)
        .background(chosen ? Palette.accentBackground : Color.clear)
        .contentShape(Rectangle())
        .onTapGesture(perform: choose)
        .help(marked ? InvestmentsWords.priceFrom(held) : "")
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(held.isCash ? [] : [.isButton])
        .accessibilityAddTraits(chosen ? [.isSelected] : [])
        .accessibilityAction(.default, choose)
        .accessibilityIdentifier("holdings.row.\(held.symbol)")
    }

    @ViewBuilder
    private var price: some View {
        if held.isCash {
            Text("")
        } else if let price = InvestmentsWords.price(held) {
            HStack(spacing: 4) {
                if marked && !fit.from {
                    Image(systemName: "clock")
                        .font(.system(size: 11))
                        .accessibilityLabel(InvestmentsWords.priceFrom(held))
                }
                Text(price).monospacedDigit()
            }
            .foregroundStyle(marked && !fit.from ? Palette.warning : Palette.ink)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("holdings.price")
        } else {
            Label("None", systemImage: "exclamationmark.triangle")
                .labelStyle(TrailingGlyph())
                .font(.system(size: 12))
                .foregroundStyle(Palette.warning)
                .help(InvestmentsWords.priceFrom(held))
                .accessibilityIdentifier("holdings.price")
        }
    }

    @ViewBuilder
    private var value: some View {
        Group {
            if atCost {
                if let cost = held.cost {
                    Text(Figures.cents(cost, currency: currencyOf)).monospacedDigit()
                } else {
                    Text("No cost").font(.system(size: 12)).foregroundStyle(Palette.ink3)
                }
            } else if let value = held.value {
                Text(Figures.cents(value, currency: currencyOf)).monospacedDigit()
            } else {
                Text("Not counted").font(.system(size: 12)).foregroundStyle(Palette.warning)
            }
        }
        .accessibilityIdentifier("holdings.value")
    }

    @ViewBuilder
    private var gain: some View {
        if let gain = InvestmentsWords.rowGain(held), let money = held.gain {
            Text(gain)
                .monospacedDigit()
                .foregroundStyle(GainColour.of(money))
                .accessibilityIdentifier("holdings.gainOf")
        } else if held.isCash {
            // Cash gains nothing: none to say, never a zero.
            Text("")
        } else {
            // No gain is shown against a cost or a value that is not known: never one against zero.
            Text(InvestmentsWords.noGain(held))
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .accessibilityIdentifier("holdings.gainOf")
        }
    }
}

/// A glyph after its words, as a figure's flag reads in a right-aligned column.
private struct TrailingGlyph: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 4) {
            configuration.icon.accessibilityHidden(true)
            configuration.title
        }
    }
}

/// Where a holding's price came from and when, every price Hearth holds of it, and what its
/// gain is made of, in the one inspector.
private struct PriceDetail: View {
    let held: Holdings.Held
    let account: Holdings.HeldAccount
    let currency: String
    let close: () -> Void
    /// Asked once for the holding it was made for, and kept while it is shown.
    @State private var model: ScreenModel<PriceHistory>

    init(desk: Desk, held: Holdings.Held, account: Holdings.HeldAccount, currency: String, close: @escaping () -> Void) {
        self.held = held
        self.account = account
        self.currency = currency
        self.close = close
        _model = State(initialValue: desk.priceHistory(held.symbol))
    }

    var body: some View {
        InspectorShell(
            eyebrow: "In \(account.name)",
            title: held.title,
            titleAside: held.ticker,
            figure: held.value.map { Figures.cents($0, currency: currency) } ?? "Not counted",
            sub: InvestmentsWords.madeOf(held, currency: currency),
            identifiers: .init(title: "price.title", figure: "price.value", sub: "price.madeOf"),
            close: close
        ) {
            history
            source
            lots
            gain
        }
        .font(.system(size: 13))
        .task { await model.watch() }
    }

    /// Where its price came from: who reported it, for which day, and when Hearth fetched it;
    /// an old one in amber, saying its value may be off.
    private var source: some View {
        VStack(alignment: .leading, spacing: 0) {
            InspectorHead(title: "Where its price came from")
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if held.freshness != .current {
                    Image(systemName: held.price == nil ? "exclamationmark.triangle" : "clock")
                        .font(.system(size: 11))
                        .accessibilityHidden(true)
                }
                Text(InvestmentsWords.source(held, currency: currency).unorphaned)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .font(.system(size: 12.5))
            .foregroundStyle(held.freshness == .current ? Palette.ink2 : Palette.warning)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("price.source")
            if let price = held.price, !price.isLedgers {
                Fact(name: "Fetched", value: Figures.moment(price.fetchedAt), identifier: "price.fetched")
                    .padding(.top, 6)
            }
        }
    }

    /// Its lots in this account, as the engine tells them; nothing while they are asked for,
    /// or where it tells none of this account.
    @ViewBuilder
    private var lots: some View {
        if !held.isCash, let found = model.content?.lots?.first(where: { $0.account.id == account.id }) {
            HoldingLots(lots: found, held: held, currency: currency)
        }
    }

    /// What its gain is made of: its value, less its cost, as the engine gave each.
    @ViewBuilder
    private var gain: some View {
        if let value = held.value, let cost = held.cost, let gain = held.gain {
            Makeup(
                title: "Gain",
                rows: [
                    .init(label: "Value", amount: Figures.cents(value, currency: currency)),
                    .init(label: "Cost", amount: Figures.cents(Money(-cost.amount), currency: currency)),
                ],
                total: .init(label: "Gain not yet realised", amount: Figures.exact(gain, currency: currency, signed: true)))
        } else {
            InspectorHead(title: "Gain")
            Text(held.value == nil ? "Without a price it has no value, so no gain." : "The books hold no cost for it, so no gain.")
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink3)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder
    private var history: some View {
        switch model.state {
        case .starting, .loading:
            InspectorHead(title: "Price")
            ProgressView().controlSize(.small)
        case .ready(let found):
            PriceChart(history: found, title: HoldingsText.chartTitle(held.ticker ?? held.title))
        case .missing, .failed, .signedOut, .stopped:
            InspectorHead(title: "Price")
            Text("Its price history is not available.")
                .foregroundStyle(Palette.ink3)
        }
    }
}

/// A part of the inspector's heading, as "What makes up this number" is headed.
private struct InspectorHead: View {
    let title: String

    var body: some View {
        Text(title)
            .font(.system(size: 12, weight: .semibold))
            .foregroundStyle(Palette.ink2)
            .padding(.top, 16)
            .padding(.bottom, 6)
            .accessibilityAddTraits(.isHeader)
    }
}

private struct Fact: View {
    let name: String
    let value: String
    let identifier: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(name).foregroundStyle(Palette.ink3).frame(width: 56, alignment: .leading)
            Text(value).foregroundStyle(Palette.ink2).fixedSize(horizontal: false, vertical: true)
        }
        .font(.system(size: 12.5))
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(identifier)
    }
}

/// A security's price, each close Hearth holds of it, on a pale ground under its line. The
/// heading says what it is; the line is the data and carries no colour of its own.
private struct PriceChart: View {
    let history: PriceHistory
    let title: String
    /// How wide the chart's plot is drawn, which decides how many dates its axis can say.
    @State private var plotWidth: CGFloat = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            InspectorHead(title: "Price")
            if history.closes.count > 1 {
                Chart(history.closes, id: \.day) { close in
                    AreaMark(x: .value("Day", close.day.date()), yStart: .value("Low", low), yEnd: .value("Price", value(close)))
                        .foregroundStyle(Palette.accentBackground)
                    LineMark(x: .value("Day", close.day.date()), y: .value("Price", value(close)))
                        .foregroundStyle(Palette.chartLine)
                        .lineStyle(StrokeStyle(lineWidth: 1.5))
                }
                .chartYScale(domain: .automatic(includesZero: false))
                .chartYAxis {
                    AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { mark in
                        AxisGridLine().foregroundStyle(Palette.chartGrid)
                        AxisValueLabel {
                            if let amount = mark.as(Double.self) {
                                Text(amount.formatted(.currency(code: history.currency).precision(.fractionLength(0...2))))
                                    .foregroundStyle(Palette.ink3)
                            }
                        }
                    }
                }
                .chartXAxis {
                    // At most three labels, the year wherever one starts, and only as many as
                    // the plot's width holds without two touching.
                    let ticks = ChartTicks.spaced(
                        history.closes.map(\.day), most: 3, width: plotWidth, measure: AxisLabel.width)
                    AxisMarks(values: ticks.map { $0.date() }) { value in
                        AxisValueLabel(anchor: value.index == 0 ? .topLeading : .top) {
                            Text(ChartTicks.label(ticks[value.index], isFirst: value.index == 0))
                                .foregroundStyle(Palette.ink3)
                        }
                    }
                }
                .chartOverlay { proxy in
                    // The plot's width read here, on the main actor, so no closure the
                    // geometry calls elsewhere holds the chart's proxy.
                    let width = proxy.plotSize.width
                    Color.clear.onChange(of: width, initial: true) { _, now in plotWidth = now }
                }
                .frame(height: 120)
                .accessibilityLabel(title)
                .accessibilityIdentifier("price.chart")
            }
            Text(summary)
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
                .accessibilityIdentifier("price.summary")
        }
    }

    /// The floor the pale ground is drawn from: the lowest close, so the ground follows the
    /// line rather than reach down to a zero the scale does not show.
    private var low: Double {
        history.closes.map(value).min() ?? 0
    }

    /// How many closes, over which days, and from where.
    private var summary: String {
        guard let first = history.closes.first, let last = history.closes.last else {
            return "Hearth holds no price of it yet."
        }
        let sources = Set(history.closes.map(\.source)).sorted().map(Holdings.source)
        let from = "\(sources.count == 1 ? "Source" : "Sources"): \(sources.joined(separator: "; "))."
        if history.closes.count == 1 {
            return "Hearth holds one close of it, for \(Figures.day(first.day, asOf: history.asOf)). \(from)"
        }
        let span = Figures.span(from: first.day, to: last.day)
        return "\(history.closes.count.formatted()) closes, \(span). \(from)".unorphaned
    }

    /// A chart places marks by a binary number; the figures people read never pass through one.
    private func value(_ close: PriceHistory.Close) -> Double {
        NSDecimalNumber(decimal: close.price.amount).doubleValue
    }
}

/// How wide a chart's axis draws a label of its dates, so `ChartTicks.spaced` can keep any two
/// from touching: the axis's own small system font, with a point to spare.
enum AxisLabel {
    static func width(_ label: String) -> CGFloat {
        let font = NSFont.systemFont(ofSize: NSFont.smallSystemFontSize)
        return ceil((label as NSString).size(withAttributes: [.font: font]).width) + 1
    }
}
