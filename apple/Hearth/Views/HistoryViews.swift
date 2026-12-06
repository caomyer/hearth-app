import HearthKit
import SwiftUI

/// A row's or an entry's history, newest first: who did what and when, and beneath each
/// change what it set, as it was and as it is after it, as far as the viewer may be told.
struct HistoryList: View {
    let history: [EditableEntry.Change]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            // Newest first: the engine tells it oldest first, and its tokens have no order.
            ForEach(history.reversed()) { change in
                VStack(alignment: .leading, spacing: 2) {
                    Text(EntryWords.change(change))
                        .font(.system(size: 12))
                        .foregroundStyle(change.standing ? Palette.ink2 : Palette.ink3)
                    ForEach(Array(HistoryWords.lines(change).enumerated()), id: \.offset) { _, line in
                        Text(line)
                            .font(.system(size: 11.5))
                            .foregroundStyle(Palette.ink3)
                            .monospacedDigit()
                            .padding(.leading, 10)
                    }
                    if let said = HistoryWords.leave(change) {
                        Text(said)
                            .font(.system(size: 11.5))
                            .italic()
                            .foregroundStyle(Palette.ink3)
                            .padding(.leading, 10)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("history.change")
            }
        }
    }
}
