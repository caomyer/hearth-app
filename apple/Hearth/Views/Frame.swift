import AppKit
import HearthKit
import SwiftUI

/// The frame every screen of the books shares (`.lavish/hearth-whole.html`, "Why it changed"):
/// one scope bar in the same place at the top, the screen's own content, and one grey footnote
/// for its caveats at the foot. The toolbar and the sidebar are the window's (`BooksView`).
///
/// A caveat is told to the footnote from anywhere in the content with `.footnote(_:)`, so a
/// tab or a table that alone knows what it leaves out says so where every screen says it.
struct ScreenFrame<Scope: View, Content: View>: View {
    @ViewBuilder let scope: Scope
    @ViewBuilder let content: Content
    @State private var sentences: [FootnoteSentence] = []

    var body: some View {
        VStack(spacing: 0) {
            scope
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .onPreferenceChange(FootnoteKey.self) { [$sentences] said in
                    MainActor.assumeIsolated { $sentences.wrappedValue = said }
                }
            Footnote(sentences: sentences)
        }
        .background(Palette.surface)
    }
}

/// The measures the frame is drawn by, from the mock's own.
enum FrameMetrics {
    static let scopeHeight: CGFloat = 40
    /// A page's margin at its sides, which the scope bar's first control and the footnote's
    /// words line up with.
    static let margin: CGFloat = 28
    /// A page's margin above its first line.
    static let top: CGFloat = 22
}

// MARK: - The footnote

/// One line of a screen's footnote, and what accessibility knows it by.
struct FootnoteLine: Equatable {
    let text: String
    var identifier: String? = nil
}

private struct FootnoteKey: PreferenceKey {
    static let defaultValue: [FootnoteSentence] = []
    static func reduce(value: inout [FootnoteSentence], nextValue: () -> [FootnoteSentence]) {
        value += nextValue()
    }
}

extension View {
    /// Says these sentences in the footnote of the screen this is on, each saying whether it
    /// may give way where the footnote is narrow (`FootnoteSentence.Kind`).
    func footnote(sentences: [FootnoteSentence]) -> some View {
        preference(key: FootnoteKey.self, value: sentences)
    }

    /// Says these caveats in the footnote of the screen this is on, every sentence of them one
    /// that never gives way.
    func footnote(_ lines: [FootnoteLine]) -> some View {
        preference(key: FootnoteKey.self, value: lines.flatMap { FrameWords.caveats($0.text, identifier: $0.identifier) })
    }

    /// Says these caveats in the footnote of the screen this is on.
    func footnote(_ lines: [String]) -> some View {
        footnote(lines.map { FootnoteLine(text: $0) })
    }
}

/// The grey caveats at a screen's foot: when its figures were worked out, what rests on rows
/// nobody has reviewed, what a total leaves out. Laid in lines as wide as the footnote is
/// (`FrameWords.footnoteLines`): a sentence that says a figure is incomplete never gives way
/// and is never cut, the footnote taking another line instead; the moment, then what only
/// explains, give way first. Each line is one line of text, never a paragraph that wraps,
/// which the window would measure as a word to a line when it works out how short it may be.
///
/// Its width is the frame's to give, never its words' to ask: it asks for no width at all, so
/// nothing it says can widen the window or the split it is in, and the lines are laid out
/// again only when the width it was given, or what it says, changes, never as it is drawn.
struct Footnote: View {
    let sentences: [FootnoteSentence]
    /// The width the frame gives the footnote's words, once it is known.
    @State private var width: Double = 0
    /// Its sentences laid in lines that width wide.
    @State private var lines: [FootnoteDrawn] = []

    var body: some View {
        if !sentences.isEmpty {
            VStack(alignment: .leading, spacing: 2) {
                ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                    Text(line.text)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .lineLimit(1)
                        .accessibilityIdentifier(line.identifier ?? "footnote")
                }
            }
            // Whatever it says, it asks for no width: the frame gives it its own.
            .frame(minWidth: 0, maxWidth: .infinity, minHeight: 30, alignment: .leading)
            .clipped()
            .onGeometryChange(for: Double.self) { Double($0.size.width) } action: { width = $0 }
            .onChange(of: width, initial: true) { layOut() }
            .onChange(of: sentences) { layOut() }
            .padding(.horizontal, FrameMetrics.margin)
            .padding(.vertical, lines.count > 1 ? 6 : 0)
            .background(Palette.surface)
            .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
        }
    }

    /// The lines, for the width given; nothing until the frame has given one, so the footnote
    /// never stands taller than its words need while the window settles.
    private func layOut() {
        let laid = width >= 1 ? FrameWords.footnoteLines(sentences, width: width, measure: Self.measure) : []
        if laid != lines { lines = laid }
    }

    /// How wide a line is drawn, in the footnote's own font.
    static func measure(_ text: String) -> Double {
        Double(NSAttributedString(string: text, attributes: [.font: NSFont.systemFont(ofSize: 12)]).size().width) + 2
    }
}

// MARK: - The scope bar

/// How holdings are valued, where a screen's answer can be asked either way.
enum ValuationSlot {
    /// Chosen here: the binding is true at cost.
    case live(atCost: Binding<Bool>, identifier: String)
    /// Drawn in its place, greyed, where the screen cannot honour it yet.
    case greyed
}

/// Whose money a screen shows (`docs/native.md`, "Whose money").
enum WhoseSlot {
    /// A screen whose answer takes `whose`: the menu its answer told, nil while it is asked.
    case narrows(WhoseTold?)
    /// A screen that is one thing already, which no choice narrows: greyed, saying whose money
    /// it is of in the engine's words, or nothing where it has said none.
    case fixed(String?)
}

/// The one scope bar, in the same place on every screen: the period, whose money, and where
/// investments are valued, Market value or Cost; then anything the screen narrows by, and at
/// the right what the screen covers. A slot a screen cannot honour yet is drawn in its place,
/// greyed, never left out, so nothing moves from screen to screen.
struct ScopeBar<Period: View, Extra: View>: View {
    let whose: WhoseSlot
    var valuation: ValuationSlot?
    var say: String?
    @ViewBuilder let period: Period
    @ViewBuilder let extra: Extra

    var body: some View {
        HStack(spacing: 8) {
            period
            WhoseControl(slot: whose)
            if let valuation {
                Rectangle().fill(Palette.lineStrong).frame(width: 1, height: 18).padding(.horizontal, 4)
                ValuationSwitch(slot: valuation)
            }
            extra
            Spacer(minLength: 8)
            if let say {
                // Whole or not at all: where an inspector leaves the bar too narrow, what the
                // screen covers is said by the screen itself.
                ViewThatFits(in: .horizontal) {
                    Text(say)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink3)
                        .lineLimit(1)
                        .fixedSize()
                        .accessibilityIdentifier("scope.say")
                    Color.clear.frame(width: 0, height: 0)
                }
                .layoutPriority(-1)
            }
        }
        .padding(.leading, FrameMetrics.margin)
        .padding(.trailing, 16)
        .frame(height: FrameMetrics.scopeHeight)
        // It asks for no least width of its own: a screen beside an inspector is given what
        // is left (`InspectorFit`), and a least width here would be added to the inspector's
        // and the sidebar's, the split view then laying the window out wider than itself.
        .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
        .clipped()
        .background(Palette.surface)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1) }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("scope")
    }
}

extension ScopeBar where Extra == EmptyView {
    init(
        whose: WhoseSlot, valuation: ValuationSlot? = nil, say: String? = nil, @ViewBuilder period: () -> Period
    ) {
        self.init(whose: whose, valuation: valuation, say: say, period: period, extra: { EmptyView() })
    }
}

/// Whose money, as the scope bar's second control: a menu of the choices the engine offers,
/// in its order and its words, on every screen that narrows; greyed on one that does not.
/// The choice is the app's one (`Whose`), so it stands from screen to screen and back.
private struct WhoseControl: View {
    let slot: WhoseSlot
    @Environment(Whose.self) private var whose: Whose?

    var body: some View {
        switch slot {
        case .narrows(let told):
            // While the screen is asked, the choices as the engine last told them; before any
            // answer has told them, nothing, as no label is the app's to make up.
            if let whose, let shown = told ?? lastTold(whose), let current = shown.current {
                ScopeMenu(symbol: "person.2", text: current.label, identifier: "scope.whose") {
                    Picker("Whose money", selection: chosen(shown, whose)) {
                        ForEach(shown.choices) { choice in
                            Text(choice.label).tag(choice.key)
                        }
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                }
                .help("Whose money: \(current.label)")
            }
        case .fixed(let label):
            if let label {
                ScopeGreyed(symbol: "person.2", text: label)
                    .help("Whose money: \(label). Nothing here narrows by whose.")
                    .accessibilityIdentifier("scope.whose")
            }
        }
    }

    private func lastTold(_ whose: Whose) -> WhoseTold? {
        guard let current = whose.current else { return nil }
        return WhoseTold(chosen: current.key, choices: whose.choices)
    }

    private func chosen(_ shown: WhoseTold, _ whose: Whose) -> Binding<String> {
        Binding(
            get: { shown.chosen },
            set: { key in
                guard let choice = shown.choices.first(where: { $0.key == key }) else { return }
                Task { await whose.choose(choice) }
            })
    }
}

/// Market value or Cost, as a segmented control, or greyed where the screen cannot honour it.
private struct ValuationSwitch: View {
    let slot: ValuationSlot

    var body: some View {
        switch slot {
        case .live(let atCost, let identifier):
            picker(atCost)
                .accessibilityIdentifier(identifier)
        case .greyed:
            picker(.constant(false))
                .disabled(true)
                .help("How investments are valued does not change anything here.")
                .accessibilityIdentifier("scope.valuation")
        }
    }

    private func picker(_ atCost: Binding<Bool>) -> some View {
        Picker("Value investments", selection: atCost) {
            Text("Market value").tag(false)
            Text("Cost").tag(true)
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .controlSize(.small)
        .fixedSize()
    }
}

/// A slot of the scope bar a screen cannot honour yet, drawn in its place and greyed: what it
/// stands at, and no way to change it.
struct ScopeGreyed: View {
    let symbol: String
    let text: String

    var body: some View {
        ScopePill(symbol: symbol, text: text, greyed: true)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(text)
            .accessibilityValue(text)
            .accessibilityAddTraits(.isStaticText)
    }
}

/// A menu of the scope bar, drawn as the mock's pop-up: its symbol, what it is set to, and
/// the up and down chevron.
struct ScopeMenu<Items: View>: View {
    let symbol: String
    let text: String
    let identifier: String
    @ViewBuilder let items: Items

    var body: some View {
        Menu {
            items
        } label: {
            ScopePill(symbol: symbol, text: text, greyed: false)
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityLabel(text)
        .accessibilityValue(text)
        .accessibilityIdentifier(identifier)
    }
}

/// The face of a scope bar's slot.
struct ScopePill: View {
    let symbol: String
    let text: String
    let greyed: Bool

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: symbol)
                .font(.system(size: 11))
                .foregroundStyle(Palette.ink3)
            Text(text)
                .font(.system(size: 12.5))
                .foregroundStyle(greyed ? Palette.ink3 : Palette.ink)
                .lineLimit(1)
            if !greyed {
                Image(systemName: "chevron.up.chevron.down")
                    .font(.system(size: 8, weight: .semibold))
                    .foregroundStyle(Palette.ink3)
            }
        }
        .padding(.leading, 8)
        .padding(.trailing, greyed ? 8 : 6)
        .frame(height: 24)
        .background(RoundedRectangle(cornerRadius: 6).fill(greyed ? Palette.sunk : Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(greyed ? Palette.line : Palette.lineStrong, lineWidth: 1))
        .contentShape(RoundedRectangle(cornerRadius: 6))
        .fixedSize()
    }
}

// MARK: - The headline block

/// One headline a screen: a plain label, one big figure, at most one comparison.
struct Headline<Figure: View>: View {
    let label: String
    var comparison: HeadlineComparison?
    @ViewBuilder let figure: Figure

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !label.isEmpty {
                Text(label)
                    .font(.system(size: 13))
                    .foregroundStyle(Palette.ink2)
            }
            figure
                .padding(.top, 2)
            if let comparison {
                HStack(spacing: 6) {
                    Text(comparison.change)
                        .fontWeight(.semibold)
                        .foregroundStyle(comparison.tone.colour)
                        .monospacedDigit()
                    Text(comparison.against)
                        .foregroundStyle(Palette.ink2)
                }
                .font(.system(size: 13))
                .padding(.top, 2)
                .accessibilityElement(children: .combine)
            }
        }
    }
}

/// A headline's one comparison: a change against something, its words coloured good or bad
/// for the household, never up or down, then what it is against in plain ink: "Up $12,711"
/// "since Nov 1".
struct HeadlineComparison {
    let change: String
    let tone: Tone
    let against: String

    enum Tone {
        case favourable, unfavourable, neither

        var colour: Color {
            switch self {
            case .favourable: Palette.favourable
            case .unfavourable: Palette.unfavourable
            case .neither: Palette.ink2
            }
        }
    }
}

/// A headline's figure: 32 points on a screen's own head, 24 where it heads a section.
struct HeadlineFigure: View {
    let text: String
    var size: CGFloat = 32

    var body: some View {
        Text(text)
            .font(.system(size: size, weight: .semibold))
            .tracking(size * -0.02)
            .monospacedDigit()
            .foregroundStyle(Palette.ink)
            .lineLimit(1)
    }
}

// MARK: - Sections

/// A section's heading: its name, what it covers, and at the right where it leads.
struct SectionHead: View {
    let title: String
    var sub: String?
    var link: Link?
    /// Shorter ways to say `sub`, longest first, drawn where it does not fit whole, so it is
    /// never cut mid-word; what they leave out is in the heading's help.
    var shorter: [String] = []

    struct Link {
        let title: String
        let identifier: String
        let action: () -> Void
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(title)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(Palette.ink)
                .accessibilityAddTraits(.isHeader)
                .layoutPriority(1)
            if let sub {
                if shorter.isEmpty {
                    subText(sub)
                } else {
                    ViewThatFits(in: .horizontal) {
                        ForEach(Array(([sub] + shorter).enumerated()), id: \.offset) { _, said in
                            subText(said).fixedSize(horizontal: true, vertical: false)
                        }
                        subText(shorter.last ?? sub)
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(sub)
                }
            }
            Spacer(minLength: 8)
            if let link {
                Button(link.title, action: link.action)
                    .buttonStyle(LinkButtonStyle())
                    .accessibilityIdentifier(link.identifier)
                    .layoutPriority(1)
            }
        }
    }
}

extension SectionHead {
    fileprivate func subText(_ said: String) -> some View {
        Text(said)
            .font(.system(size: 12))
            .foregroundStyle(Palette.ink3)
            .lineLimit(1)
            .truncationMode(.tail)
    }
}

/// Where something leads, said as a link: the accent, and a chevron after it.
struct LinkButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 3) {
            configuration.label
            Image(systemName: "chevron.right")
                .font(.system(size: 8.5, weight: .semibold))
        }
        .font(.system(size: 12.5))
        .foregroundStyle(Palette.accent)
        .lineLimit(1)
        .fixedSize()
        .opacity(configuration.isPressed ? 0.7 : 1)
        .contentShape(Rectangle())
    }
}

/// The small bordered button a row offers its one action with.
struct SmallButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .medium))
            .foregroundStyle(isEnabled ? Palette.ink : Palette.ink3)
            .lineLimit(1)
            .fixedSize()
            .padding(.horizontal, 9)
            .frame(height: 24)
            .background(
                RoundedRectangle(cornerRadius: 6)
                    .fill(configuration.isPressed ? Palette.sunk : Palette.surface)
                    .shadow(color: .black.opacity(0.06), radius: 0.75, y: 0.5))
            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Palette.lineStrong, lineWidth: 1))
            .contentShape(RoundedRectangle(cornerRadius: 6))
    }
}

// MARK: - Needs you

/// The one "Needs you" list: an amber dot, one line, one button a row. With nothing waiting it
/// says so on one green line, never an empty box.
struct NeedsYouList<Rows: View>: View {
    @ViewBuilder let rows: Rows

    var body: some View {
        VStack(spacing: 0) {
            Group(subviews: rows) { subviews in
                ForEach(Array(subviews.enumerated()), id: \.offset) { index, row in
                    if index > 0 { Rectangle().fill(Palette.line).frame(height: 1) }
                    row
                }
            }
        }
        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.surface))
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.line, lineWidth: 1))
    }
}

/// One thing that waits on the person, and the one thing to do about it.
struct NeedsYouRow: View {
    let text: String
    var identifier: String?
    /// Green rather than amber: the line that says nothing waits.
    var settled = false
    var action: Action?

    struct Action {
        let title: String
        let identifier: String
        let help: String?
        /// Whether it cannot be done just now, as while another is under way.
        let disabled: Bool
        let run: () -> Void

        init(
            _ title: String, identifier: String, help: String? = nil, disabled: Bool = false,
            run: @escaping () -> Void
        ) {
            self.title = title
            self.identifier = identifier
            self.help = help
            self.disabled = disabled
            self.run = run
        }
    }

    var body: some View {
        HStack(spacing: 12) {
            Circle()
                .fill(settled ? Palette.favourable : Palette.warningLine)
                .frame(width: 8, height: 8)
                .accessibilityHidden(true)
            Text(text)
                .font(.system(size: 13))
                .foregroundStyle(Palette.ink)
                .lineLimit(1)
                .truncationMode(.tail)
                .help(text)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier(identifier ?? "needsYou.row")
            if let action {
                Button(action.title, action: action.run)
                    .buttonStyle(SmallButtonStyle())
                    .disabled(action.disabled)
                    .help(action.help ?? "")
                    .accessibilityIdentifier(action.identifier)
            }
        }
        .padding(.leading, 14)
        .padding(.trailing, 10)
        .frame(minHeight: 42)
    }
}

// MARK: - Rows

/// The one row style: 32 points at least, 8 inside its edges, a hairline under it.
struct RowStyle: ViewModifier {
    enum Kind {
        /// A row of a list.
        case row
        /// The heads of a list's columns.
        case head
        /// A group's own line, heading the rows under it.
        case group
        /// A total, ruled above.
        case total
    }

    let kind: Kind

    func body(content: Content) -> some View {
        content
            .font(font)
            .foregroundStyle(kind == .head || kind == .group ? (kind == .head ? Palette.ink3 : Palette.ink2) : Palette.ink)
            .lineLimit(1)
            .padding(.horizontal, 8)
            .padding(.top, kind == .group ? 6 : 0)
            .frame(maxWidth: .infinity, minHeight: height, alignment: .leading)
            .overlay(alignment: .bottom) {
                if kind != .total {
                    Rectangle().fill(kind == .row ? Palette.line : Palette.lineStrong).frame(height: 1)
                }
            }
            .overlay(alignment: .top) {
                if kind == .total { Rectangle().fill(Palette.lineStrong).frame(height: 1) }
            }
    }

    private var height: CGFloat {
        switch kind {
        case .row, .total: 32
        case .head: 26
        case .group: 34
        }
    }

    private var font: Font {
        switch kind {
        case .row: .system(size: 13)
        case .head: .system(size: 11.5, weight: .semibold)
        case .group: .system(size: 12, weight: .semibold)
        case .total: .system(size: 13, weight: .semibold)
        }
    }
}

extension View {
    /// Drawn as the one row style says.
    func rowStyle(_ kind: RowStyle.Kind = .row) -> some View {
        modifier(RowStyle(kind: kind))
    }
}

/// The one category chip: a category's short name on a quiet ground; a row with none yet is
/// dashed, and a split is outlined.
struct CategoryChip: View {
    let name: String
    var kind = Kind.category

    enum Kind {
        case category, none, split
    }

    var body: some View {
        Text(kind == .none ? "No category yet" : name)
            .font(.system(size: 12))
            .foregroundStyle(kind == .none ? Palette.ink3 : Palette.ink2)
            .lineLimit(1)
            .truncationMode(.tail)
            .padding(.horizontal, 8)
            .frame(height: 20)
            .background(RoundedRectangle(cornerRadius: 5).fill(kind == .category ? Palette.sunk : Color.clear))
            .overlay {
                switch kind {
                case .category: EmptyView()
                case .none:
                    RoundedRectangle(cornerRadius: 5)
                        .strokeBorder(Palette.lineStrong, style: StrokeStyle(lineWidth: 1, dash: [3, 2]))
                case .split:
                    RoundedRectangle(cornerRadius: 5).strokeBorder(Palette.lineStrong, lineWidth: 1)
                }
            }
    }
}

/// The one way to say whose: each owner's mark, overlapping, and their name, or "Joint".
struct OwnerPill: View {
    let owners: [String]
    /// The members in the order their marks are coloured: the viewer first.
    var members: [String] = []

    var body: some View {
        HStack(spacing: 5) {
            // Overlapping, as the mock's, each mark still read as its own.
            HStack(spacing: -5) {
                ForEach(Array(owners.prefix(2).enumerated()), id: \.offset) { index, owner in
                    Circle()
                        .fill(colour(owner, at: index))
                        .frame(width: 12, height: 12)
                        .overlay(Circle().strokeBorder(Palette.sunk, lineWidth: 1.5))
                }
            }
            Text(owners.count > 1 ? "Joint" : owners.first ?? "")
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
        }
        .padding(.leading, 4)
        .padding(.trailing, 8)
        .frame(height: 20)
        .background(Capsule().fill(Palette.sunk))
        .help(owners.formatted(.list(type: .and)))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(owners.count > 1 ? "Joint, \(owners.formatted(.list(type: .and)))" : owners.first ?? "")
    }

    private func colour(_ owner: String, at index: Int) -> Color {
        let place = members.firstIndex(of: owner) ?? index
        return place % 2 == 0 ? Palette.who1 : Palette.who2
    }
}

// MARK: - The inspector

/// The one inspector, on the right of every screen that has one: a close button, a title
/// block of what was chosen, and under it what it is made of.
struct InspectorShell<Body: View>: View {
    let eyebrow: String
    var title: String?
    /// Said in grey after the title: a holding's ticker.
    var titleAside: String? = nil
    var figure: String?
    var sub: String?
    /// What accessibility knows the title, the figure and the line under it by.
    var identifiers = Identifiers()
    let close: () -> Void

    struct Identifiers {
        var title: String? = nil
        var figure: String? = nil
        var sub: String? = nil
    }
    @ViewBuilder let content: Body

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                Text(eyebrow)
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(Palette.ink3)
                    .lineLimit(1)
                    .padding(.trailing, 28)
                if let title {
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Text(title)
                            .font(.system(size: 16, weight: .semibold))
                            .foregroundStyle(Palette.ink)
                            .lineLimit(1)
                            .help(title)
                            .accessibilityAddTraits(.isHeader)
                            .accessibilityIdentifier(identifiers.title ?? "inspector.title")
                        if let titleAside {
                            Text(titleAside)
                                .font(.system(size: 16))
                                .foregroundStyle(Palette.ink3)
                                .lineLimit(1)
                        }
                    }
                    .padding(.top, 3)
                    .padding(.trailing, 20)
                }
                if let figure {
                    Text(figure)
                        .font(.system(size: 24, weight: .semibold))
                        .tracking(-0.36)
                        .monospacedDigit()
                        .foregroundStyle(Palette.ink)
                        .padding(.top, 4)
                        .accessibilityIdentifier(identifiers.figure ?? "inspector.figure")
                }
                if let sub {
                    // Two lines at most, its whole in its help: above the part that scrolls, a
                    // line that wraps freely is measured as a word to a line when the window
                    // works out how short it may be, and would make the window taller than
                    // itself.
                    Text(sub)
                        .font(.system(size: 12))
                        .foregroundStyle(Palette.ink2)
                        .lineLimit(2)
                        .help(sub)
                        .padding(.top, 3)
                        .accessibilityIdentifier(identifiers.sub ?? "inspector.sub")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 18)
            .padding(.top, 16)
            .padding(.bottom, 14)
            .overlay(alignment: .topTrailing) {
                Button(action: close) {
                    Image(systemName: "xmark")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(Palette.ink3)
                        .frame(width: 22, height: 22)
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .help("Close")
                .accessibilityLabel("Close")
                .accessibilityIdentifier("inspector.close")
                .padding(12)
            }
            Rectangle().fill(Palette.line).frame(height: 1)
            ScrollView {
                VStack(alignment: .leading, spacing: 0) { content }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 18)
                    .padding(.top, 4)
                    .padding(.bottom, 18)
            }
            .accessibilityIdentifier("inspector.scroll")
        }
        .background(Palette.surface)
    }
}

/// "What makes up this number": the rows a figure adds up, each as the engine gave it, and a
/// total that is the figure itself.
struct Makeup: View {
    var title = "What makes up this number"
    let rows: [Line]
    var total: Line?

    struct Line: Identifiable {
        let label: String
        let amount: String
        var id: String { label }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(title)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Palette.ink2)
                .padding(.top, 16)
                .padding(.bottom, 4)
                .accessibilityAddTraits(.isHeader)
            ForEach(rows) { row in
                line(row).rowStyle(.row)
            }
            if let total {
                line(total).rowStyle(.total)
            }
        }
    }

    private func line(_ line: Line) -> some View {
        HStack {
            Text(line.label).lineLimit(1)
            Spacer(minLength: 8)
            Text(line.amount).monospacedDigit()
        }
        .font(.system(size: 12.5))
        .padding(.horizontal, -6)
    }
}

/// A screen that is not built yet, said plainly in the frame and nothing else.
struct ComingScreen: View {
    let sentence: String
    let identifier: String

    var body: some View {
        ScreenFrame {
            ScopeBar(whose: .fixed(nil)) {
                ScopeGreyed(symbol: "calendar", text: "This month")
            }
        } content: {
            Text(sentence)
                .font(.system(size: 13))
                .foregroundStyle(Palette.ink2)
                .padding(.horizontal, FrameMetrics.margin)
                .padding(.top, FrameMetrics.top)
                .accessibilityIdentifier(identifier)
        }
    }
}
