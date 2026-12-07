import HearthKit
import SwiftUI

/// The rows of the viewer's own ledger marked for review that Review cannot hold
/// (`docs/review.md`): a quiet list under the queue, each by its day, words, amount and
/// account, with the engine's reason in a sentence. Nothing in it is decided here; the one
/// thing to do is see the row in Transactions, where it has a place there.
extension ReviewQueue {
    /// What the engine says Review cannot hold, as a debug build may be asked to draw it
    /// (`DebugLaunch.reviewNotHeld`).
    var unheld: [NotHeld] {
        (notHeld ?? []) + DebugLaunch.reviewNotHeld
    }
}

extension ReviewQueue.NotHeld {
    /// Whether the row is one of the journal's, so Transactions can show it: one that moves
    /// money, on a day, on an account the viewer is told.
    var hasPlace: Bool { date != nil && account != nil && amount != nil }
}

/// The heading of the list, and how many it holds.
struct NotHeldHeading: View {
    let count: Int

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(ReviewWords.notHeldTitle)
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
            Spacer(minLength: 4)
            Text(count.formatted())
                .fontWeight(.medium)
                .monospacedDigit()
        }
        .font(.system(size: 11, weight: .semibold))
        .foregroundStyle(Palette.ink3)
        .padding(.horizontal, 8)
        .padding(.top, 14)
        .padding(.bottom, 3)
        .help("Rows of your ledger marked for review that Review cannot hold. Each is in the books as written; change it in your ledger to bring it here.")
        .accessibilityAddTraits(.isHeader)
        .accessibilityIdentifier("review.notHeld.heading")
    }
}

/// One row Review cannot hold: its words and amount, its day and account, why, and where it
/// is in Transactions.
struct NotHeldRow: View {
    let row: ReviewQueue.NotHeld
    let books: String
    let asOf: Day?
    @Environment(Navigator.self) private var navigator

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(ReviewWords.notHeldTitle(row))
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Palette.ink2)
                    .lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if let amount = ReviewWords.notHeldAmount(row, books: books) {
                    Text(amount)
                        .font(.system(size: 13))
                        .monospacedDigit()
                        .foregroundStyle(Palette.ink2)
                        .fixedSize()
                }
            }
            if let place = ReviewWords.notHeldWhere(row, asOf: asOf) {
                Text(place)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .lineLimit(1)
            }
            if let why = row.why {
                Text(why.unorphaned)
                    .font(.system(size: 12))
                    .foregroundStyle(Palette.ink3)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 2)
            }
            if row.hasPlace, let account = row.account, let day = row.date {
                Button("Show in Transactions") {
                    navigator.show(rowsOf: account, on: day, words: row.payee)
                }
                .buttonStyle(LinkButtonStyle())
                .padding(.top, 4)
                .accessibilityIdentifier("review.notHeld.show")
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 7)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(alignment: .bottom) { Rectangle().fill(Palette.line).frame(height: 1).padding(.horizontal, 8) }
        .help(row.file.map { "In your ledger's \($0)" } ?? "")
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.notHeld.row")
    }
}

extension DebugLaunch {
    /// `-reviewNotHeld YES`: Review drawn with one row it cannot hold beside whatever the
    /// engine says, an invented row of the sample's card, so its list and its end can be looked
    /// at on the sample, whose own ledger holds none (`ReviewQueue.unheld`). It decides nothing.
    static var reviewNotHeld: [ReviewQueue.NotHeld] {
        #if DEBUG
            guard UserDefaults.standard.bool(forKey: "reviewNotHeld") else { return [] }
            return [
                ReviewQueue.NotHeld(
                    file: "main.beancount", date: Day("2026-11-08"), payee: "Lantern Noodle Bar",
                    amount: Money(Decimal(string: "-36.10")!), currency: "USD",
                    account: AccountRef(id: "debug-not-held", name: "Rewards card"),
                    why: "It is marked for review with a review-id but no review-group, so Review cannot hold it. It is in the books as it is written, not reviewed.")
            ]
        #else
            return []
        #endif
    }
}

/// The list on its own, as the end of Review shows it where the queue is not beside it.
struct NotHeldList: View {
    let rows: [ReviewQueue.NotHeld]
    let books: String
    let asOf: Day?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            NotHeldHeading(count: rows.count)
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                NotHeldRow(row: row, books: books, asOf: asOf)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.notHeld")
    }
}
