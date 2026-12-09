import AppKit
import HearthKit
import SwiftUI

/// The Banks item's panel, in a window of its own hanging off the books' window, as a popover
/// does, but laid under the toolbar with its trailing edge inward from the window's, as the
/// mock draws it, rather than centred on the item and past the window's edge.
///
/// A window of its own, so its first click acts whatever window has the keyboard, as a
/// popover's does. It closes when the books' window takes the keyboard back (a click
/// anywhere else in it), with Escape, or as the window goes elsewhere (`BooksView`).
struct BanksPanelHost: NSViewRepresentable {
    @Bindable var navigator: Navigator
    let session: Session
    let isSample: Bool

    func makeNSView(context: Context) -> NSView { NSView() }

    func updateNSView(_ view: NSView, context: Context) {
        let shown = navigator.banksShown
        DispatchQueue.main.async {
            if shown {
                context.coordinator.show(over: view.window, navigator: navigator, session: session, isSample: isSample)
            } else {
                context.coordinator.hide()
            }
        }
    }

    static func dismantleNSView(_ view: NSView, coordinator: Coordinator) {
        coordinator.hide()
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    @MainActor
    final class Coordinator {
        private var panel: Panel?
        private var watching: [NSObjectProtocol] = []

        /// The panel's distance from the toolbar above it and from the window's trailing edge.
        private static let gap: CGFloat = 6
        private static let inset: CGFloat = 12

        func show(over parent: NSWindow?, navigator: Navigator, session: Session, isSample: Bool) {
            guard let parent else { return }
            if let panel {
                place(panel, over: parent)
                return
            }
            let content = BanksPanel(
                model: navigator.desk.sync, isSample: isSample, session: session,
                close: { navigator.banksShown = false }
            ) {
                navigator.settingsAsked += 1
            }
            .background {
                // Escape closes it, as it closes a popover.
                Button("Close") { navigator.banksShown = false }
                    .keyboardShortcut(.cancelAction)
                    .hidden()
            }
            let host = NSHostingView(rootView: content)
            let size = host.fittingSize
            let panel = Panel(
                contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless],
                backing: .buffered, defer: false)
            panel.contentView = host
            panel.isOpaque = false
            panel.backgroundColor = .clear
            panel.hasShadow = true
            panel.appearance = parent.effectiveAppearance
            panel.isReleasedWhenClosed = false
            self.panel = panel
            place(panel, over: parent)
            parent.addChildWindow(panel, ordered: .above)
            panel.makeKey()
            let center = NotificationCenter.default
            watching = [
                // Laid out again as the window or what it says changes size.
                center.addObserver(forName: NSWindow.didResizeNotification, object: parent, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { if let panel = self?.panel { self?.place(panel, over: parent) } }
                },
                center.addObserver(forName: NSView.frameDidChangeNotification, object: host, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { if let panel = self?.panel { self?.place(panel, over: parent) } }
                },
                // A click anywhere else in the window gives it the keyboard back, and closes the
                // panel; a click on the Banks item itself then reopens nothing (`SyncControl`).
                center.addObserver(forName: NSWindow.didResignKeyNotification, object: panel, queue: .main) { _ in
                    MainActor.assumeIsolated {
                        guard navigator.banksShown, NSApp.keyWindow === parent || NSApp.keyWindow == nil else { return }
                        navigator.banksClosedAt = .now
                        navigator.banksShown = false
                    }
                },
            ]
            host.postsFrameChangedNotifications = true
        }

        func hide() {
            for each in watching { NotificationCenter.default.removeObserver(each) }
            watching = []
            guard let panel else { return }
            panel.parent?.removeChildWindow(panel)
            panel.orderOut(nil)
            self.panel = nil
        }

        /// Under the toolbar, its trailing edge inward from the window's.
        private func place(_ panel: Panel, over parent: NSWindow) {
            let size = panel.contentView?.fittingSize ?? panel.frame.size
            let content = parent.contentLayoutRect
            let top = parent.frame.minY + content.maxY - Self.gap
            let origin = NSPoint(x: parent.frame.maxX - Self.inset - size.width, y: top - size.height)
            panel.setFrame(NSRect(origin: origin, size: size), display: true)
        }
    }

    /// A borderless panel that takes the keyboard, so Escape reaches it.
    final class Panel: NSPanel {
        override var canBecomeKey: Bool { true }
    }
}
