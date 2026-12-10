import AppKit
import HearthKit
import SwiftUI

@main
struct HearthApp: App {
    @State private var session = HearthApp.session()

    init() {
        // One window on one set of books: no tabs, so the View menu offers no Show Tab Bar
        // or Show All Tabs, and Window no Merge All Windows.
        NSWindow.allowsAutomaticWindowTabbing = false
        // The theme the person chose, unless a debug build is asked to draw one way.
        Theme.applySaved()
        DebugLaunch.applyAppearance()
        AccountsLaunch.forget()
        Snapshot.arrange()
        // An inspector a slide left short, as the display fell asleep, is set at its width when
        // the display wakes.
        InspectorSettle.watch()
    }

    var body: some Scene {
        WindowGroup {
            RootView(session: session)
                .frame(minWidth: InspectorFit.window, minHeight: 560)
                .tint(Palette.accent)
        }
        .defaultSize(width: 1180, height: 740)
        .commands {
            // One window on one set of books: there is no second document to open, only other
            // books to open in it.
            CommandGroup(replacing: .newItem) {
                NewTransactionCommand()
                Divider()
                Button("Open Your Books") { Task { await session.choose(.own) } }
                    .disabled(!session.setup.isPresent || session.books == .own)
                Button("Open the Sample") { Task { await session.choose(.sample) } }
                    .disabled(session.books == .sample)
                Divider()
                Button("Sign Out") { Task { await session.signOut() } }
                    .disabled(!session.isSignedIn)
            }
            GoMenu()
            UndoCommands()
            ReviewMenu()
            // Hearth has no help book, so the Help menu's own "Hearth Help" would only say help
            // is not available: it lists every key instead.
            CommandGroup(replacing: .help) {
                KeysCommand()
            }
        }

        // Every key the app answers to, as Fava's "?" lists its own.
        Window("Keyboard Shortcuts", id: KeysWindow.id) {
            KeysWindow()
        }
        .windowResizability(.contentSize)
        // Opened from Help alone, not listed again in the Window menu.
        .commandsRemoved()

        Settings {
            SettingsView(session: session)
                .tint(Palette.accent)
        }
    }

    /// The session over this Mac's household: hearth's own data directory, or the one the
    /// app's environment names (`HEARTH_DATA_DIR`), as a test does to open a household of its own.
    private static func session() -> Session {
        let home = NSHomeDirectory()
        let setup =
            DebugLaunch.firstRunSetup ?? Setup.from(environment: ProcessInfo.processInfo.environment, home: home)
        let resources = Bundle.main.resourceURL
        let credentials = DebugLaunch.credentials ?? Keychain()
        // A debug build's first run founds the sample's throwaway household, never one here.
        let throwaway = DebugLaunch.firstRun != nil
        return Session(
            setup: setup, defaults: DebugLaunch.firstRunDefaults ?? .standard, credentials: credentials,
            which: { setup in
                // The throwaway household, once founded in its folder, is signed in to again,
                // as when its engine starts again approved for more.
                if throwaway {
                    let founded = DebugLaunch.firstRunDirectory.map {
                        Setup(dataDirectory: $0.appendingPathComponent("household")).isPresent
                    }
                    return founded == true ? .signIn : .found
                }
                guard let resources else { throw Engine.Failure.stopped }
                return try await Engine.which(
                    .which(setup: setup, in: resources, home: home, temporary: NSTemporaryDirectory()))
            },
            founder: { consent in
                guard let resources else { throw Engine.Failure.stopped }
                return try Engine.launch(
                    .founding(
                        setup: setup, consent: consent, sample: throwaway, connected: DebugLaunch.firstRunConnected,
                        needsSignIn: DebugLaunch.firstRunNeedsSignIn, directory: DebugLaunch.firstRunDirectory,
                        in: resources, home: home,
                        temporary: NSTemporaryDirectory()))
            },
            // One `hearth link` per click on "Connect a bank", never for the seeded sample; the
            // first run's throwaway household's through the demo's own stand-in for Plaid.
            link: LinkLauncher(
                available: { $0 == .own },
                start: { _ in
                    guard let resources else { throw Engine.Failure.stopped }
                    let temporary = NSTemporaryDirectory()
                    if let directory = DebugLaunch.firstRunDirectory {
                        return try LinkProcess.launch(
                            .demoLink(directory: directory, in: resources, home: home, temporary: temporary))
                    }
                    return try LinkProcess.launch(.link(setup: setup, in: resources, home: home, temporary: temporary))
                },
                open: { NSWorkspace.shared.open($0) })
        ) { books, consent in
            guard let resources else { throw Engine.Failure.stopped }
            // The first run's throwaway household, started again approved for what the person
            // allowed since, is the one it founded, opened again.
            if books == .own, let directory = DebugLaunch.firstRunDirectory {
                return try Engine.launch(
                    .founding(
                        setup: setup, consent: consent, sample: true, directory: directory, in: resources, home: home,
                        temporary: NSTemporaryDirectory()))
            }
            let command = EngineCommand.bundled(
                books, setup: setup, consent: consent, firstReview: DebugLaunch.firstReview,
                sampleAsOf: DebugLaunch.sampleAsOf, sampleAs: DebugLaunch.sampleAs,
                sampleMany: DebugLaunch.sampleMany, sampleSetAside: DebugLaunch.sampleSetAside,
                in: resources, home: home, temporary: NSTemporaryDirectory())
            return try Engine.launch(command)
        }
    }
}

/// Edit > Undo and Redo while Review's keys are live: Undo is Review's own, a step back through
/// this sitting's decisions, named as the decision it takes back, and asked of Review directly,
/// never of whatever the window's undo stack last took in. Anywhere else, and in a field being
/// typed in, Edit > Undo and Redo are the system's own, named by the responder chain as it
/// knows them, so a field undoes its typing and a decision elsewhere is taken back as the Undo
/// beside it offers (`BooksView.offerUndo`).
private struct UndoCommands: Commands {
    @FocusedValue(\.reviewCommands) private var review

    var body: some Commands {
        if let review, !review.closing {
            CommandGroup(replacing: .undoRedo) {
                Button(review.undoTitle) {
                    let responder = NSApp.keyWindow?.firstResponder.map { String(describing: type(of: $0)) } ?? "none"
                    KeyRecord.shared.note("edit menu: Undo to Review (first responder \(responder))")
                    review.run(.undo)
                }
                .keyboardShortcut("z", modifiers: .command)
                Button("Redo") { NSApp.sendAction(Selector(("redo:")), to: nil, from: nil) }
                    .keyboardShortcut("z", modifiers: [.command, .shift])
                    .disabled(true)
            }
        }
    }
}

/// The Review menu: every key of Review, as a command. They act only while the row or the
/// queue has the keyboard; elsewhere they are shown without effect, so a letter typed in a field
/// is only ever a letter. Command-Z is Edit > Undo, which steps back through this sitting.
private struct ReviewMenu: Commands {
    @FocusedValue(\.reviewCommands) private var review

    var body: some Commands {
        CommandMenu("Review") {
            let live = review.map { !$0.closing } ?? false
            let row = live && (review?.hasRow ?? false)
            Button(review?.acceptTitle ?? "Accept") { review?.run(.accept) }
                .keyboardShortcut(.return, modifiers: [])
                .disabled(!live)
            Button("Type a Category\u{2026}") { review?.run(.category) }
                .keyboardShortcut("c", modifiers: [])
                .disabled(!row || review?.canChoose != true)
            ForEach(1...3, id: \.self) { number in
                Button("Answer \(number)") { review?.run(.answer(number)) }
                    .keyboardShortcut(KeyEquivalent(Character("\(number)")), modifiers: [])
                    .disabled(!row || (review?.answers ?? 0) < number)
            }
            Button(review?.groupTitle ?? "Accept the Group\u{2026}") { review?.run(.group) }
                .keyboardShortcut("a", modifiers: [])
                .disabled(!row || review?.canGroup != true)
            Button("Split into Parts\u{2026}") { review?.run(.split) }
                .keyboardShortcut("s", modifiers: .shift)
                .disabled(!row || review?.canSplit != true)
            Button("Between My Accounts\u{2026}") { review?.run(.between) }
                .keyboardShortcut("t", modifiers: [])
                .disabled(!row || review?.canSplit != true)
            Button("Not a Transaction") { review?.run(.exclude) }
                .keyboardShortcut("x", modifiers: [])
                .disabled(!row || review?.canExclude != true)
            Button("Note\u{2026}") { review?.run(.note) }
                .keyboardShortcut("n", modifiers: [])
                .disabled(!row)
            Button("Edit Payee and Description\u{2026}") { review?.run(.edit) }
                .keyboardShortcut("e", modifiers: [])
                .disabled(!row)
            Divider()
            Button("Next") { review?.run(.next) }
                .keyboardShortcut("j", modifiers: [])
                .disabled(!live)
            Button("Previous") { review?.run(.previous) }
                .keyboardShortcut("k", modifiers: [])
                .disabled(!live)
            Button("Skip for Later") { review?.run(.skip) }
                .keyboardShortcut("s", modifiers: [])
                .disabled(!row)
            Button("Leave for the Other Owner") { review?.run(.leave) }
                .keyboardShortcut("f", modifiers: [])
                .disabled(!row || review?.canLeave != true)
            Button("Undo Last Decision") { review?.run(.undo) }
                .keyboardShortcut("u", modifiers: [])
                .disabled(!live)
            Button("This Sitting") { review?.run(.history) }
                .keyboardShortcut("h", modifiers: [])
                .disabled(review == nil)
            Divider()
            Button("Only This Merchant") { review?.run(.merchant) }
                .keyboardShortcut("m", modifiers: [])
                .disabled(!live || review?.canScope != true)
            Menu("Order") {
                ForEach(ReviewOrder.offered, id: \.self) { order in
                    Button(order.title) { review?.run(.order(order)) }
                }
            }
            .disabled(!live)
            Button("Find a Merchant") { review?.run(.find) }
                .keyboardShortcut("f", modifiers: .command)
                .disabled(review == nil)
            Button(review?.listing == true ? "Show the Row" : "Show the List") { review?.run(.list) }
                .keyboardShortcut("l", modifiers: [])
                .disabled(!live)
            Button(review?.railShown == false ? "Show the Queue" : "Hide the Queue") { review?.run(.rail) }
                .keyboardShortcut("\\", modifiers: [])
                .disabled(!live)
            Button("Show the Entry") { review?.run(.entry) }
                .keyboardShortcut("b", modifiers: [])
                .disabled(!row)
            Button("Every Key") { review?.run(.help) }
                .keyboardShortcut("/", modifiers: .shift)
                .disabled(review == nil)
        }
    }
}

/// The Go menu: Back and Forward, and every place of the books and tab of Statements by a key,
/// moving the window in front through its navigator, as the sidebar and a click do.
private struct GoMenu: Commands {
    @FocusedValue(\.navigator) private var navigator

    var body: some Commands {
        CommandMenu("Go") {
            Button("Back") { navigator?.goBack() }
                .keyboardShortcut("[", modifiers: .command)
                .disabled(navigator?.history.canGoBack != true)
            Button("Forward") { navigator?.goForward() }
                .keyboardShortcut("]", modifiers: .command)
                .disabled(navigator?.history.canGoForward != true)
            Divider()
            ForEach(Array(KeysWindow.places.enumerated()), id: \.offset) { index, place in
                Button(place.name) { navigator?.go(to: place.place) }
                    .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: .command)
                    .disabled(navigator == nil)
            }
            Divider()
            ForEach(Array(StatementsModel.Tab.allCases.enumerated()), id: \.offset) { index, tab in
                Button("Reports: \(tab.title)") { navigator?.show(tab) }
                    .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: [.command, .option])
                    .disabled(navigator == nil)
            }
        }
    }
}

/// File › New Transaction…: one by hand, on an account kept by hand (Command-N).
private struct NewTransactionCommand: View {
    @FocusedValue(\.navigator) private var navigator

    var body: some View {
        Button("New Transaction…") { navigator?.addTransaction() }
            .keyboardShortcut("n", modifiers: .command)
            .disabled(navigator == nil || navigator?.byHand != nil)
    }
}

/// Help > Keyboard Shortcuts.
private struct KeysCommand: View {
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Button("Keyboard Shortcuts") { openWindow(id: KeysWindow.id) }
    }
}
