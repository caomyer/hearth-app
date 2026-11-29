import AppKit
import SwiftUI
import os

let probe = Logger(subsystem: "dev.hearth.probe", category: "keys")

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
    /// Whether the list has a chosen row for the keys to act on, as SwiftUI knows it; a table
    /// whose own chosen row SwiftUI may not have been told of says so itself (`press`).
    let active: Bool
    /// The key, and the row the table itself has chosen, by its place in the table, or nil.
    let press: (UInt16, Int?) -> Void

    func makeNSView(context: Context) -> Watcher { Watcher() }

    func updateNSView(_ view: Watcher, context: Context) {
        view.keys = keys
        view.active = active
        view.press = press
    }

    final class Watcher: NSView {
        var keys: Set<UInt16> = []
        var active = false
        var press: (UInt16, Int?) -> Void = { _, _ in }
        private var monitor: Any?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let monitor { NSEvent.removeMonitor(monitor) }
            monitor = nil
            probe.log("watcher \(ObjectIdentifier(self).hashValue, privacy: .public) window=\(self.window != nil, privacy: .public) keys=\(String(describing: self.keys.sorted()), privacy: .public)")
            guard window != nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                // A local monitor is called on the main thread, with the event it is to pass on.
                nonisolated(unsafe) let pressed = event
                let taken = MainActor.assumeIsolated {
                    guard let self, self.takes(pressed) else { return false }
                    let row = self.tableDrawnHere()?.selectedRow
                    self.press(pressed.keyCode, row.flatMap { $0 >= 0 ? $0 : nil })
                    return true
                }
                return taken ? nil : event
            }
        }

        private func takes(_ event: NSEvent) -> Bool {
            let verdict = decide(event)
            let table = tableDrawnHere()
            let responder = window?.firstResponder
            var chain = ""
            var level = responder as? NSView
            while let v = level, chain.count < 600 { chain += String(describing: type(of: v)) + ">"; level = v.superview }
            probe.log("""
                key \(event.keyCode, privacy: .public) watcher=\(ObjectIdentifier(self).hashValue, privacy: .public) \
                keys=\(String(describing: self.keys.sorted()), privacy: .public) active=\(self.active, privacy: .public) \
                table=\(table.map { String(describing: type(of: $0)) } ?? "nil", privacy: .public) \
                selectedRow=\(table?.selectedRow ?? -2, privacy: .public) \
                sameWindow=\(event.window === self.window, privacy: .public) key=\(self.window?.isKeyWindow ?? false, privacy: .public) \
                sheet=\(self.window?.attachedSheet != nil, privacy: .public) \
                hidden=\(self.isHiddenOrHasHiddenAncestor, privacy: .public) \
                frame=\(String(describing: self.convert(self.bounds, to: nil)), privacy: .public) \
                responder=\(responder.map { String(describing: type(of: $0)) } ?? "nil", privacy: .public) \
                chain=\(chain, privacy: .public) verdict=\(verdict, privacy: .public)
                """)
            return verdict
        }

        private func decide(_ event: NSEvent) -> Bool {
            guard active || (tableDrawnHere()?.selectedRow ?? -1) >= 0,
                keys.contains(event.keyCode), let window, event.window === window,
                window.attachedSheet == nil,
                event.modifierFlags.intersection(.deviceIndependentFlagsMask).isEmpty
            else { return false }
            switch window.firstResponder {
            case let view as NSView where isOurs(view):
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

        /// Whether `view` is the table drawn under this one, or within it.
        private func isOurs(_ view: NSView) -> Bool {
            var level: NSView? = view
            while let candidate = level {
                if let table = candidate as? NSTableView { return table.isDrawn(under: self) }
                level = candidate.superview
            }
            return false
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
        return root.tables().first { $0.isDrawn(under: self) }
    }

    private func tables() -> [NSTableView] {
        if isHidden { return [] }
        if let table = self as? NSTableView { return [table] }
        return subviews.flatMap { $0.tables() }
    }
}

extension NSTableView {
    /// Whether this table is shown where `view` is: a table a hidden tab keeps, or one beside
    /// it, never is.
    func isDrawn(under view: NSView) -> Bool {
        guard !isHiddenOrHasHiddenAncestor, window != nil, window === view.window else { return false }
        let here = view.convert(view.bounds, to: nil)
        let shown = enclosingScrollView ?? self
        return shown.convert(shown.bounds, to: nil).contains(CGPoint(x: here.midX, y: here.midY))
    }
}
