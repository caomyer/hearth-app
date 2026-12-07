import HearthKit
import SwiftUI

/// A row nobody has reviewed yet, as Transactions shows it above its editor
/// (`.lavish/hearth-whole.html`, `#transactions?i=tx:u11`): that it waits, the way to it in
/// Review, why it is suggested as it is, and its decision, made through the member's own review
/// desk as Review makes it (`Decisions`); once made, what it was, with its Undo while it is the
/// last. Anything else about it, a category of the person's own choosing among them, is the
/// editor's under it, whose save reviews it too.
struct NotReviewedCard: View {
    let desk: Desk
    let id: String
    /// Told once a decision is made here, so the editor under it reads the row afresh.
    let decided: () -> Void

    @Environment(Navigator.self) private var navigator
    @State private var model: ScreenModel<ReviewDetail>?

    private var detail: ReviewDetail? { model?.content }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let detail {
                switch detail.decision {
                case .waiting:
                    waiting(detail)
                case .reviewed:
                    settled("Reviewed: booked as \(detail.booked?.label ?? "chosen").")
                case .excluded:
                    settled("Excluded: not a transaction. It books nothing.")
                case .elsewhere:
                    settled("Hearth does not see the other side of this one. Say where the money went in Review, under Where did it go?")
                }
            } else if model?.state == .missing {
                settled("This transaction is no longer waiting for you.")
            } else {
                Text("Opening its review")
                    .font(.system(size: 12.5))
                    .foregroundStyle(Palette.ink3)
                    .accessibilityIdentifier("review.detail.loading")
            }
            if let notice = desk.decisions.notice, desk.decisions.answered > 0 {
                InlineNotice(notice: notice, decisions: desk.decisions)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.lineStrong, lineWidth: 1))
        .task(id: desk.decisions.answered) {
            if model == nil { model = desk.reviewRow(id) }
            await model?.refresh()
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.detail")
    }

    @ViewBuilder
    private func waiting(_ detail: ReviewDetail) -> some View {
        let row = detail.row
        HStack(spacing: 8) {
            Circle().fill(Palette.warningLine).frame(width: 7, height: 7).accessibilityHidden(true)
            Text("Not reviewed yet")
                .font(.system(size: 12.5, weight: .semibold))
                .foregroundStyle(Palette.ink)
            Spacer(minLength: 8)
            Button("Open in Review") {
                desk.review.selection = .row(row.id)
                navigator.place = .review
            }
            .buttonStyle(SmallButtonStyle())
            .help("Decide it in Review, with every key")
            .accessibilityIdentifier("review.open")
        }
        if let why = ReviewWords.reason(row, before: detail.before) ?? (row.suggested == nil ? "\(ReviewWords.noSuggestion)." : nil) {
            WhyLine(text: why, help: ReviewWords.reasonHelp(row))
                .padding(.top, -6)
        }
        HStack(spacing: 8) {
            if row.isReconciling {
                decide("Confirm") { .accept(row) }
            } else if let suggested = row.suggested {
                decide("Accept as \(suggested.label)") { .settling(row, to: .category(suggested)) }
            }
            if row.excludable, !row.isReconciling {
                Button("Not a transaction") { make(.exclude(row)) }
                    .buttonStyle(SmallButtonStyle())
                    .disabled(desk.decisions.isDeciding)
                    .accessibilityIdentifier("review.exclude")
            }
        }
        .padding(.top, 2)
    }

    private func decide(_ title: String, _ decision: @escaping () -> Decision) -> some View {
        Button(title) { make(decision()) }
            .buttonStyle(SmallPrimaryButtonStyle())
            .disabled(desk.decisions.isDeciding)
            .accessibilityIdentifier("review.decide")
    }

    private func make(_ decision: Decision) {
        Task {
            await desk.decisions.make(decision)
            decided()
        }
    }

    private func settled(_ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: "checkmark.circle")
                .foregroundStyle(Palette.favourable)
                .accessibilityHidden(true)
            Text(text)
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink2)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("review.detail.settled")
        }
    }
}
