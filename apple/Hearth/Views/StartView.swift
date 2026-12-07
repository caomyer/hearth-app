import HearthKit
import SwiftUI

/// Which books to open where hearth keeps a household on this Mac: the household is offered
/// first, beside the sample, and nothing about it is said before someone signs in to it. Where no
/// household is yet, the first run is shown instead (`FirstRunView`).
///
/// It is the window's own content, as signing in is, not a sheet: a sheet is modal, and a
/// window with a modal sheet over it cannot be closed or quit until the sheet is answered.
struct StartView: View {
    let session: Session

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Hearth is already set up on this Mac")
                .font(.system(size: 17, weight: .semibold))
                .foregroundStyle(Palette.ink)
            Text("Open your household's books and sign in as yourself.")
                .foregroundStyle(Palette.ink2)
            HStack(spacing: 8) {
                Button("Try a sample instead") { choose(.sample) }
                    .buttonStyle(QuietButtonStyle())
                    .accessibilityIdentifier("start.sample")
                Spacer()
                Button("Use this setup") { choose(.own) }
                    .buttonStyle(PrimaryButtonStyle())
                    .keyboardShortcut(.defaultAction)
                    .accessibilityIdentifier("start.setup")
            }
            .padding(.top, 6)
        }
        .font(.system(size: 13))
        .padding(20)
        .frame(width: 400, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.surface))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Palette.line, lineWidth: 1))
        .padding(.top, 120)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("start")
    }

    private func choose(_ books: Books) {
        Task { await session.choose(books) }
    }
}
