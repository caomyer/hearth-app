import AppKit
import SwiftUI

/// Whether the list it is the background of shows a scroll bar that takes room, as one does
/// where scroll bars always show and the list is longer than the window: its rows then keep
/// that room out of their margin, and otherwise do not, so the words of a short list and a
/// long one end on the same margin.
struct ScrollerShown: NSViewRepresentable {
    @Binding var shown: Bool

    func makeNSView(context: Context) -> Watcher {
        let view = Watcher()
        view.changed = { found in
            if shown != found { shown = found }
        }
        return view
    }

    func updateNSView(_ view: Watcher, context: Context) {
        view.changed = { found in
            if shown != found { shown = found }
        }
        view.look()
    }

    final class Watcher: NSView {
        var changed: (Bool) -> Void = { _ in }
        private var watching: NSView?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            DispatchQueue.main.async { [weak self] in self?.look() }
        }

        /// The list's scroll bar, now: shown and taking room.
        func look() {
            guard let table = tableDrawnHere(), let scroll = table.enclosingScrollView else { return }
            if watching !== table {
                watching = table
                table.postsFrameChangedNotifications = true
                NotificationCenter.default.addObserver(
                    self, selector: #selector(moved), name: NSView.frameDidChangeNotification, object: table)
                scroll.contentView.postsFrameChangedNotifications = true
                NotificationCenter.default.addObserver(
                    self, selector: #selector(moved), name: NSView.frameDidChangeNotification, object: scroll.contentView)
            }
            let takesRoom = scroll.scrollerStyle == .legacy
            let longer = table.frame.height > scroll.contentView.bounds.height + 0.5
            changed(takesRoom && longer && scroll.hasVerticalScroller)
        }

        @objc private func moved() {
            look()
        }

        deinit {
            NotificationCenter.default.removeObserver(self)
        }
    }
}
