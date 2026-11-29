import AppKit
import SwiftUI

/// Keys pressed while the list or table this view is the background of has the keyboard, or
/// nothing in its window does: Space and Return on its chosen row. A list on the Mac takes
/// these for itself before any SwiftUI key handler or a menu's key sees them, so they are read
/// as they reach the window, and never in a field, a sheet or another list; Return also while
/// a control keeps the keyboard, which Space would press.
struct ListKey: NSViewRepresentable {
    static let space: UInt16 = 49
    static let returnKey: UInt16 = 36

    let keys: Set<UInt16>
    /// Whether the list has a chosen row for the keys to act on.
    let active: Bool
    let press: (UInt16) -> Void

    func makeNSView(context: Context) -> Watcher { Watcher() }

    func updateNSView(_ view: Watcher, context: Context) {
        view.keys = keys
        view.active = active
        view.press = press
    }

    final class Watcher: NSView {
        var keys: Set<UInt16> = []
        var active = false
        var press: (UInt16) -> Void = { _ in }
        private var monitor: Any?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let monitor { NSEvent.removeMonitor(monitor) }
            monitor = nil
            guard window != nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                // A local monitor is called on the main thread, with the event it is to pass on.
                nonisolated(unsafe) let pressed = event
                let taken = MainActor.assumeIsolated {
                    guard let self, self.takes(pressed) else { return false }
                    self.press(pressed.keyCode)
                    return true
                }
                return taken ? nil : event
            }
        }

        private func takes(_ event: NSEvent) -> Bool {
            guard active, keys.contains(event.keyCode), let window, event.window === window,
                window.attachedSheet == nil,
                event.modifierFlags.intersection(.deviceIndependentFlagsMask).isEmpty,
                let table = tableDrawnHere()
            else { return false }
            switch window.firstResponder {
            case let view as NSView where view === table || view.isDescendant(of: table):
                // The list, or anything within it, has the keyboard.
                return true
            case let responder where responder === window || responder == nil:
                // Nothing in the window has the keyboard.
                return true
            case is NSText:
                // Typing in a field is typing.
                return false
            case is NSTableView:
                // Another list has the keyboard, and the key is its own.
                return false
            default:
                // A control has the keyboard, as one clicked last keeps it while a click on a
                // table's row lands on the row's own content: Space is the control's own on
                // the Mac, as it presses it, but Return goes to the chosen row.
                return event.keyCode == ListKey.returnKey
            }
        }

        isolated deinit {
            if let monitor { NSEvent.removeMonitor(monitor) }
        }
    }
}

extension NSView {
    /// The table this view is the background of: the one drawn where it is. Found by place,
    /// not by walking up from the view, as a search of an ancestor that holds the sidebar too
    /// can find the sidebar's list first.
    func tableDrawnHere() -> NSTableView? {
        guard let root = window?.contentView else { return nil }
        let here = convert(bounds, to: nil)
        let centre = CGPoint(x: here.midX, y: here.midY)
        return root.tables().first { table in
            let shown = table.enclosingScrollView ?? table
            return shown.convert(shown.bounds, to: nil).contains(centre)
        }
    }

    private func tables() -> [NSTableView] {
        if let table = self as? NSTableView { return [table] }
        return subviews.flatMap { $0.tables() }
    }
}
