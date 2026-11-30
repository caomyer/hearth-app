import HearthKit
import SwiftUI

/// The window: the choice of books, signing in, or the books themselves.
struct RootView: View {
    let session: Session

    var body: some View {
        Group {
            switch session.screen {
            case .starting:
                Color.clear
            case .choosing(let offersSetup):
                StartView(session: session, offersSetup: offersSetup)
            case .opening:
                Waiting(text: "Opening your books", identifier: "session.opening")
            case .signIn(let problem):
                SignInView(session: session, problem: DebugLaunch.signInProblem ?? problem)
            case .open(let books):
                if let desk = session.desk {
                    BooksView(desk: desk, isSample: books == .sample)
                        // New books, or the same ones from an engine started again, are a new view
                        // with its own screens, never the last one's kept on.
                        .id(ObjectIdentifier(desk))
                } else {
                    Waiting(text: "Opening your books", identifier: "session.opening")
                }
            case .unavailable(.engineMissing):
                Unavailable(
                    title: "Hearth could not start",
                    detail: "Its engine is missing from the app. Install Hearth again.")
            case .unavailable(.engineStopped):
                Unavailable(title: "Hearth's engine stopped", detail: "Quit Hearth and open it again.")
            case .unavailable(.newer):
                Unavailable(title: "A newer Hearth opened this household", detail: ReviewWords.newer)
            case .unavailable(.notHousehold):
                Unavailable(title: "This is not a household", detail: ReviewWords.notHousehold)
            case .unavailable(.noKey):
                Unavailable(title: "This household's key is missing", detail: ReviewWords.noKey)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Palette.background)
        .toolbarBackground(Palette.background, for: .windowToolbar)
        .navigationTitle("Hearth")
        // Here, never on the window group's content: the group's own type names the window's
        // saved frame and its restored state, and a type private to a file is named by where it
        // was loaded, a different name each launch, so no window would ever be restored to.
        .keepsItsWindowOnScreen()
        .task {
            // A debug build asked for a size draws the window at it once the window is up.
            if DebugLaunch.windowSize != nil {
                try? await Task.sleep(for: .milliseconds(300))
                DebugLaunch.applyWindowSize()
            }
        }
        .task {
            if let books = DebugLaunch.books {
                await session.choose(books)
            } else {
                await session.start()
            }
        }
    }
}

/// Says, on every screen, that the figures are not anyone's real money.
struct SampleBanner: View {
    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "sparkles")
            Text("Sample household. Every figure and name is invented.")
            Spacer()
        }
        .font(.callout)
        .foregroundStyle(Palette.warning)
        .padding(.horizontal, 28)
        .padding(.vertical, 8)
        // Kept to its own bounds: a background reaches into the safe area by default, which on
        // the Mac runs under the sidebar's glass and tinted its first row.
        .background(Palette.warningBackground, ignoresSafeAreaEdges: [])
        .accessibilityIdentifier("sample.banner")
    }
}

/// A screen with nothing to show, and one sentence saying why.
struct Unavailable: View {
    let title: String
    let detail: String
    /// Under something else on the screen, as a journal with nothing to list is under its
    /// account's head: it takes the room left, and asks for little, so a short window still
    /// fits the head above it.
    var compact = false

    var body: some View {
        VStack(spacing: 6) {
            Text(title).font(.title3.weight(.semibold)).foregroundStyle(Palette.ink)
            Text(detail).foregroundStyle(Palette.ink2)
        }
        .multilineTextAlignment(.center)
        .padding(compact ? 12 : 40)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("unavailable")
    }
}
