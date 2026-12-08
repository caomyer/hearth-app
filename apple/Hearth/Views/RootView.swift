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
            case .choosing:
                StartView(session: session)
            case .firstRun:
                if let run = session.firstRun {
                    FirstRunView(run: run)
                        // Taken up afresh, a first run is a new view, never the last one's kept on.
                        .id(ObjectIdentifier(run))
                } else {
                    Color.clear
                }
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
                    detail: "Its engine is missing from the app. Install hearth again.")
            case .unavailable(.engineStopped):
                Unavailable(title: "Hearth's engine stopped", detail: "Quit hearth and open it again.")
            case .unavailable(.newer):
                RefusedHousehold(session: session, refusal: .newer)
            case .unavailable(.notHousehold):
                RefusedHousehold(session: session, refusal: .notHousehold)
            case .unavailable(.noKey):
                RefusedHousehold(session: session, refusal: .noKey)
            case .unavailable(.notOurs):
                RefusedHousehold(session: session, refusal: .notOurs)
            case .unavailable(.notEmpty):
                RefusedHousehold(session: session, refusal: .notEmpty)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        // Connecting a bank, from Accounts, Settings or the first run, is drawn over the window.
        .modifier(ConnectHost(session: session))
        .environment(session)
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

/// A household this copy of Hearth refuses to open, and what to do about it: a newer Hearth
/// wrote it, so this copy is updated before it opens it; or the folder holds no household at
/// all. Nothing of it was opened or changed, and the screen says so.
struct RefusedHousehold: View {
    enum Refusal {
        case newer
        case notHousehold
        case noKey
        case notOurs
        case notEmpty
    }

    let session: Session
    let refusal: Refusal

    var body: some View {
        VStack(spacing: 0) {
            Image(systemName: symbol)
                .font(.system(size: 26, weight: .regular))
                .foregroundStyle(Palette.warning)
                .frame(width: 56, height: 56)
                .background(Circle().fill(Palette.warningBackground))
                .padding(.bottom, 14)
                .accessibilityHidden(true)
            Text(title)
                .font(.system(size: 22, weight: .semibold))
                .tracking(-0.3)
                .foregroundStyle(Palette.ink)
                .accessibilityIdentifier("refused.title")
            Text(said)
                .font(.system(size: 13))
                .foregroundStyle(Palette.ink2)
                .multilineTextAlignment(.center)
                .lineSpacing(3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
                .accessibilityIdentifier("refused.detail")
            VStack(alignment: .leading, spacing: 10) {
                ForEach(Array(steps.enumerated()), id: \.offset) { index, step in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text("\(index + 1)")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(Palette.accent)
                            .frame(width: 20, height: 20)
                            .background(Circle().fill(Palette.accentBackground))
                        Text(step)
                            .font(.system(size: 13))
                            .foregroundStyle(Palette.ink)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 12).fill(Palette.sunk))
            .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Palette.line, lineWidth: 1))
            .padding(.top, 22)
            HStack(spacing: 10) {
                Button("Open the Sample") { Task { await session.choose(.sample) } }
                    .buttonStyle(SecondaryButtonStyle())
                    .accessibilityIdentifier("refused.sample")
                Button("Quit Hearth") { NSApp.terminate(nil) }
                    .buttonStyle(PrimaryButtonStyle())
                    .keyboardShortcut(.defaultAction)
                    .accessibilityIdentifier("refused.quit")
            }
            .padding(.top, 20)
        }
        .frame(maxWidth: 460)
        .padding(40)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("refused")
    }

    private var symbol: String {
        switch refusal {
        case .newer: "arrow.down.app"
        case .notHousehold: "folder.badge.questionmark"
        case .noKey: "key"
        case .notOurs: "person.crop.circle.badge.xmark"
        case .notEmpty: "folder.badge.questionmark"
        }
    }

    private var title: String {
        switch refusal {
        case .newer: "A newer hearth opened this household"
        case .notHousehold: "This folder holds no household"
        case .noKey: "This household's key is missing"
        case .notOurs: "This folder is another user's"
        case .notEmpty: "This folder holds no household"
        }
    }

    /// The engine's own sentence, then that nothing was changed.
    private var said: String {
        let engine =
            switch refusal {
            case .newer: ReviewWords.newer
            case .notHousehold: ReviewWords.notHousehold
            case .noKey: ReviewWords.noKey
            case .notOurs: FirstRunWords.notOurs
            case .notEmpty: FirstRunWords.notEmpty
            }
        return "\(engine) Nothing in it was opened or changed."
    }

    private var steps: [String] {
        switch refusal {
        case .newer:
            [
                "Quit this copy of hearth.",
                "Install the newest hearth, from wherever this copy came from.",
                "Open hearth again: your books open as the newer copy left them.",
            ]
        case .noKey:
            [
                "Quit hearth.",
                "Put the household's folder back from your latest backup: its key is kept in its database, and hearth never makes another.",
                "Open hearth again on the folder restored.",
            ]
        case .notHousehold:
            [
                "Quit hearth.",
                "Check the folder hearth is set to keep the household in, and move the file that is there now aside.",
                "Open hearth again on the folder your household is kept in.",
            ]
        case .notOurs:
            [
                "Quit hearth.",
                "Sign in to this Mac as the user the folder belongs to, or move the folder aside.",
                "Open hearth again: an empty folder begins a new household.",
            ]
        case .notEmpty:
            [
                "Quit hearth.",
                "Move what is in the folder hearth keeps its household in aside.",
                "Open hearth again: an empty folder begins a new household.",
            ]
        }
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
