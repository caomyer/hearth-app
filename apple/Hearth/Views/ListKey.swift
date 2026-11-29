import AppKit
import SwiftUI

/// Keys pressed while the list or table this view is the background of has the keyboard, or
/// nothing in its window does: Space and Return on its chosen row. A list on the Mac takes
/// these for itself before any SwiftUI key handler or a menu's key sees them, so they are read
/// as they reach the window, and never in a field, a button, a sheet or another list.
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
                let table = Self.table(near: self)
            else { return false }
            // The list, or anything within it, has the keyboard; or nothing in the window does.
            switch window.firstResponder {
            case let view as NSView: return view === table || view.isDescendant(of: table)
            case let responder: return responder === window || responder == nil
            }
        }

        isolated deinit {
            if let monitor { NSEvent.removeMonitor(monitor) }
        }

        /// The nearest table above this view: the one it is the background of.
        private static func table(near view: NSView) -> NSTableView? {
            var level: NSView? = view.superview
            while let view = level {
                if let table = table(in: view) { return table }
                level = view.superview
            }
            return nil
        }

        private static func table(in view: NSView) -> NSTableView? {
            if let table = view as? NSTableView { return table }
            for child in view.subviews {
                if let found = table(in: child) { return found }
            }
            return nil
        }
    }
}
