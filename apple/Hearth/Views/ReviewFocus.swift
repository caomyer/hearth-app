import HearthKit
import SwiftUI

/// The row in front: Review's heading and where the person is in the queue, the row's card (or
/// the end, once nothing waits), the legend of the keys that matter most, and whatever a key
/// opened over it.
struct ReviewFocusPane: View {
    let desk: Desk
    let ui: ReviewUI
    var focus: FocusState<ReviewFocus?>.Binding
    let queue: ReviewQueue
    let compact: Bool

    private var review: ReviewModel { desk.review }

    var body: some View {
        VStack(spacing: 0) {
            // The screen's name is the toolbar's; where the person is in the queue stands at the
            // right, over the row.
            HStack(alignment: .center, spacing: 16) {
                Spacer(minLength: 0)
                ReviewProgress(review: review, queue: queue)
            }
            .padding(.horizontal, 32)
            .padding(.top, compact ? 10 : 14)
            .padding(.bottom, compact ? 4 : 6)
            stage
            // Room for what was just done, while it is said, so it never covers a row's text.
            if ReviewToast.shows(desk.decisions.notice, review: review, ui: ui) {
                Color.clear
                    .frame(height: ReviewLayout.toastRoom)
                    .accessibilityHidden(true)
            }
            ReviewLegend(review: review, ui: ui)
                .frame(height: ReviewLayout.legendHeight)
        }
        .animation(.easeOut(duration: 0.18), value: ReviewToast.shows(desk.decisions.notice, review: review, ui: ui))
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Palette.surface)
        .focusable()
        .focusEffectDisabled()
        .focused(focus, equals: .flow)
        .onKeyPress(keys: [.downArrow, .upArrow]) { press in
            guard ui.open == nil else { return .ignored }
            review.move(press.key == .downArrow ? 1 : -1)
            return .handled
        }
        .onExitCommand { ReviewActions(desk: desk, ui: ui).run(.escape) }
        .overlay(alignment: .bottom) {
            ReviewToast(decisions: desk.decisions, review: review, ui: ui)
                .padding(.bottom, ReviewLayout.legendHeight + ReviewLayout.toastGap)
        }
        .overlay { overlays }
        .overlay(alignment: .topTrailing) {
            if ui.history {
                SittingPopover(review: review, ui: ui)
                    .padding(.top, 4)
                    .padding(.trailing, 12)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.focus")
    }

    @ViewBuilder
    private var stage: some View {
        if let row = review.selectedRow {
            ScrollView {
                ReviewCard(desk: desk, ui: ui, focus: focus, row: row, compact: compact)
                    .frame(maxWidth: ReviewLayout.cardWidth)
                    .frame(maxWidth: .infinity)
                    .padding(.horizontal, 32)
                    .padding(.top, 6)
                    .padding(.bottom, 16)
                    .id(row.id)
                    .transition(.asymmetric(insertion: .move(edge: .trailing).combined(with: .opacity), removal: .opacity))
            }
            .scrollIndicators(.automatic)
            .frame(maxHeight: .infinity)
        } else {
            ScrollView {
                ReviewEnd(review: review, queue: queue, listsNotHeld: !(ui.railShown && !ui.listing))
                    .frame(maxWidth: 520)
                    .frame(maxWidth: .infinity)
                    .padding(.top, 56)
                    .padding(.horizontal, 32)
                    // Room under the last line to scroll it clear of the notice over the legend.
                    .padding(.bottom, 64)
            }
            // A line cut by the foot, as on a small window, fades out instead of sitting sliced.
            .overlay(alignment: .bottom) {
                LinearGradient(colors: [Palette.surface.opacity(0), Palette.surface], startPoint: .top, endPoint: .bottom)
                    .frame(height: 24)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
            .frame(maxHeight: .infinity)
        }
    }

    @ViewBuilder
    private var overlays: some View {
        switch ui.open {
        case .sheet:
            if let group = review.offer, let act = ui.act(for: group) {
                ZStack(alignment: .top) {
                    Color.black.opacity(0.18).ignoresSafeArea()
                        .onTapGesture { ui.close() }
                    GroupSheet(review: review, ui: ui, group: group, act: act)
                        .frame(width: 560)
                }
            }
        case .help:
            ZStack {
                Color.black.opacity(0.18)
                    .onTapGesture { ui.close() }
                ReviewHelp(ui: ui)
                    .padding(.horizontal, 60)
                    .padding(.vertical, 40)
            }
        default:
            EmptyView()
        }
    }
}

/// How much of the whole queue is done, in words and as a bar: rows decided of rows decided and
/// waiting, so what is left is what the sidebar and the queue's foot say wait, wherever in the
/// queue the row in front is; with the queue narrowed to one merchant, how many of theirs are left.
struct ReviewProgress: View {
    let review: ReviewModel
    let queue: ReviewQueue

    var body: some View {
        HStack(spacing: 10) {
            label
                .font(.system(size: 12))
                .foregroundStyle(Palette.ink2)
                .monospacedDigit()
                .lineLimit(1)
            GeometryReader { proxy in
                ZStack(alignment: .leading) {
                    Capsule().fill(Palette.track)
                    Capsule()
                        .fill(Palette.favourable)
                        .frame(width: proxy.size.width * fraction)
                }
            }
            .frame(width: 150, height: 6)
        }
        .accessibilityElement(children: .ignore)
        // How many wait first, as the queue's foot says it, so it is said wherever the queue is.
        .accessibilityLabel("\(queue.remaining.rows.formatted()) waiting, \(spoken)")
        .accessibilityIdentifier("review.progress")
    }

    private var progress: ReviewQueue.Progress {
        queue.progress ?? ReviewQueue.Progress(of: queue.total, reviewed: queue.reviewed)
    }

    private var fraction: CGFloat {
        progress.of > 0 ? CGFloat(progress.reviewed) / CGFloat(progress.of) : 0
    }

    @ViewBuilder
    private var label: some View {
        if review.query.merchantOf != nil, let row = review.selectedRow {
            Text("\(review.ahead.count.formatted()) left from \(row.title)")
        } else {
            Text("\(Text(progress.reviewed.formatted()).fontWeight(.semibold).foregroundStyle(Palette.ink)) of \(progress.of.formatted()) reviewed")
        }
    }

    private var spoken: String {
        "\(progress.reviewed) of \(progress.of) reviewed"
    }
}

/// The keys that matter most for what is in front, at the window's foot; every key is under ?.
struct ReviewLegend: View {
    let review: ReviewModel
    let ui: ReviewUI

    var body: some View {
        HStack(spacing: 14) {
            ForEach(Array(keys.enumerated()), id: \.offset) { _, key in
                entry(key.keys, key.says)
            }
            Spacer(minLength: 0)
            ForEach(Array(trailing.enumerated()), id: \.offset) { _, key in
                entry(key.keys, key.says)
            }
        }
        .font(.system(size: 12))
        .foregroundStyle(Palette.ink3)
        .lineLimit(1)
        .padding(.horizontal, 20)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Palette.bar)
        .overlay(alignment: .top) { Rectangle().fill(Palette.line).frame(height: 1) }
        .clipped()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.legend")
    }

    private func entry(_ keys: [String], _ says: String) -> some View {
        HStack(spacing: 5) {
            HStack(spacing: 0) {
                ForEach(keys, id: \.self) { Keycap($0) }
            }
            Text(says)
        }
        .fixedSize()
    }

    private typealias Key = (keys: [String], says: String)

    private var keys: [Key] {
        switch ui.open {
        case .split:
            return [(["\u{2318}\u{21A9}"], "Save and review"), (["Tab"], "Next field"), (["esc"], "Cancel")]
        case .search:
            // As the list's own hint says it: with nothing chosen, Return books nothing.
            var chosenSays = "Book it and go on"
            if ui.open == .search(.group), let size = review.offer?.rows.count {
                chosenSays = "See all \(size.formatted()) first"
            }
            let returnSays = ui.searchChosen ? chosenSays : ReviewUI.chooseFirst
            return [(["\u{2191}", "\u{2193}"], "Choose"), (["\u{21A9}"], returnSays), (["esc"], "Back")]
        case .note:
            return [(["\u{21A9}"], "Save"), (["esc"], "Cancel")]
        case .leaving:
            return [(["\u{21A9}"], "Leave it"), (["esc"], "Cancel")]
        default:
            break
        }
        guard let row = review.selectedRow else {
            var ended: [Key] = []
            if !review.later.isEmpty { ended.append((["\u{21A9}"], "Review the skipped")) }
            return ended + [(["U"], "Undo"), (["H"], "History")]
        }
        if ui.listing {
            return [
                (["\u{21A9}"], "Accept"), (["C"], "Category"), (["A"], "Accept group"), (["J", "K"], "Move"),
                (["U"], "Undo"),
            ]
        }
        let first: Key = (["\u{21A9}"], ReviewSays.returnSays(for: row, review: review))
        // Only the keys the row in front takes, as the Review menu enables them: as many numbers
        // as it offers answers, C where a category may be chosen, A where there is a group.
        var middle: [Key] = []
        if row.elsewhere {
            middle = [(ReviewAnswers.elsewhere(row, review: review).indices.map { String($0 + 1) }, "Answer")]
        } else if review.canChooseForSelected {
            middle = [(["C"], "Category")]
        }
        let group: [Key] = review.offer != nil ? [(["A"], "Group")] : []
        return [first] + middle + group + [(["J", "K"], "Move"), (["S"], "Skip"), (["U"], "Undo")]
    }

    private var trailing: [Key] {
        switch ui.open {
        case .note, .leaving: return []
        case .split, .search: return [(["?"], "Every key")]
        default: break
        }
        if review.selectedRow == nil { return [(["?"], "Every key")] }
        return [(["L"], ui.listing ? "Back to the row" : "List"), (["?"], "Every key")]
    }
}

/// What the row in front's Return says it does.
enum ReviewSays {
    @MainActor
    static func returnSays(for row: ReviewRow, review: ReviewModel) -> String {
        if review.changedUnder != nil { return "Next" }
        if ReviewKind.isDifference(row) { return "Confirm" }
        if row.elsewhere {
            if case .account = ReviewAnswers.elsewhere(row, review: review).first { return "Move it there" }
            return "Choose"
        }
        if row.suggested == nil { return "Choose" }
        return "Accept"
    }
}

/// What the last decision did, in a quiet notice over the legend, with its Undo: never what the
/// desk refused, which the row in front says in place.
struct ReviewToast: View {
    let decisions: Decisions
    let review: ReviewModel
    let ui: ReviewUI
    @State private var shown: Notice?

    /// Whether a notice comes up here: what the desk refused, or a row decided under the
    /// person, is said on the row instead; and none once the person has moved on from the row
    /// it was said over (`ToastLife`).
    static func shows(_ notice: Notice?, review: ReviewModel, ui: ReviewUI) -> Bool {
        guard let notice, !ui.toast.gone else { return false }
        return !(notice.tone == .problem && (review.refusal != nil || review.changedUnder != nil))
    }

    var body: some View {
        Group {
            // What the desk refused, or a row decided under the person, is said on the row.
            if let notice = shown, Self.shows(notice, review: review, ui: ui) {
                HStack(spacing: 10) {
                    Image(systemName: notice.tone == .done ? "checkmark" : "exclamationmark.triangle")
                        .font(.system(size: 12, weight: .bold))
                        .foregroundStyle(notice.tone == .done ? Palette.favourable : Palette.warning)
                        .accessibilityHidden(true)
                    Text(notice.text)
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .accessibilityIdentifier("review.notice")
                    if notice.tone == .done, review.sitting.canUndo {
                        Button {
                            Task { await review.undo() }
                        } label: {
                            HStack(spacing: 6) {
                                Text("Undo").fontWeight(.semibold)
                                Keycap("\u{2318}Z", onInk: true)
                            }
                            .foregroundStyle(Palette.surface)
                            .padding(.leading, 10)
                            .overlay(alignment: .leading) {
                                Rectangle().fill(Palette.surface.opacity(0.3)).frame(width: 1)
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Undo")
                        .accessibilityIdentifier("review.undo")
                    }
                }
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.surface)
                .padding(.leading, 12)
                .padding(.trailing, 8)
                .padding(.vertical, 8)
                .background(RoundedRectangle(cornerRadius: 10).fill(Palette.ink))
                .shadow(color: .black.opacity(0.18), radius: 20, y: 12)
                .shadow(color: .black.opacity(0.10), radius: 3, y: 2)
                .padding(.horizontal, 24)
                .transition(.opacity.combined(with: .offset(y: 8)))
            }
        }
        .animation(.easeOut(duration: 0.18), value: shown)
        .frame(height: ReviewLayout.toastRoom - 2 * ReviewLayout.toastGap)
        .onChange(of: decisions.notice, initial: true) { _, notice in
            // A refusal is said in place, on the row; only what was done comes up here, and
            // stays until the person moves on from the row it is over, or decides again.
            if let notice, notice.tone == .problem, review.refusal != nil {
                shown = nil
                return
            }
            shown = notice
        }
    }
}
