import SwiftUI

/// The pieces the row editor (`EntryEditorView`) lays itself out with in the one inspector's
/// shape (`.lavish/hearth-whole.html`, `#transactions?i=tx:u11`): a part with its heading, a
/// field with its label beside it, and what may not change, locked.

/// A part of the editor: its heading, a lock after it where what is under it may not change,
/// and what is under it.
struct EditorSection<Content: View>: View {
    let title: String
    var locked = false
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(title)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Palette.ink2)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 0)
                if locked {
                    Image(systemName: "lock")
                        .font(.system(size: 10.5))
                        .foregroundStyle(Palette.ink3)
                        .help("Not yours to change")
                        .accessibilityLabel("Not yours to change")
                }
            }
            content
        }
        .padding(.top, 16)
    }
}

/// A field with its label beside it, as the inspector lays its fields out.
struct FormRow<Content: View>: View {
    let title: String
    let content: Content

    init(title: String, @ViewBuilder content: () -> Content) {
        self.title = title
        self.content = content()
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(title)
                .font(.system(size: 12.5))
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
                .frame(width: 72, alignment: .leading)
            content
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// What may not change, shown as a field would show it, on a sunk ground with a lock.
struct Locked: View {
    let text: String

    var body: some View {
        HStack(spacing: 6) {
            Text(text)
                .font(.system(size: 12.5))
                .monospacedDigit()
                .foregroundStyle(Palette.ink2)
                .lineLimit(1)
                .textSelection(.enabled)
            Spacer(minLength: 0)
            Image(systemName: "lock")
                .font(.system(size: 10))
                .foregroundStyle(Palette.ink3)
                .accessibilityHidden(true)
        }
        .padding(.horizontal, 8)
        .frame(height: 26)
        .background(RoundedRectangle(cornerRadius: 6).fill(Palette.sunk))
        .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Palette.line, lineWidth: 1))
    }
}
