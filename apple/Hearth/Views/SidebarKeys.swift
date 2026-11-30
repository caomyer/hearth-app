import AppKit
import SwiftUI

/// The keys that move the keyboard between the sidebar and the screen's list, as in Mail,
/// Finder and Notes: Right or Tab in the sidebar moves it into the list, choosing the list's
/// first row when none is chosen; Left or Shift-Tab in the list moves it back. The arrows up
/// and down in the sidebar stay the sidebar's own, moving through the places (`Navigator`).
/// None of them is read in a field, a sheet, or on a screen with no list.
struct SidebarKeys: NSViewRepresentable {
    let navigator: Navigator

    static let left: UInt16 = 123
    static let right: UInt16 = 124
    static let tab: UInt16 = 48

    func makeNSView(context: Context) -> Watcher { Watcher() }

    func updateNSView(_ view: Watcher, context: Context) {
        view.navigator = navigator
    }

    final class Watcher: NSView {
        weak var navigator: Navigator?
        private var monitor: Any?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let monitor { NSEvent.removeMonitor(monitor) }
            monitor = nil
            guard window != nil else { return }
            // The sidebar's table may only be made after this view is in the window.
            DispatchQueue.main.async { [weak self] in self?.findSidebar() }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                // A local monitor is called on the main thread, with the event it is to pass on.
                nonisolated(unsafe) let pressed = event
                let taken = MainActor.assumeIsolated { self?.moves(pressed) ?? false }
                return taken ? nil : event
            }
        }

        private func findSidebar() {
            guard let navigator, let table = tableDrawnHere() else { return }
            navigator.sidebar = table
        }

        /// Moves the keyboard for `event`, if it is one of the keys that do, and says so.
        private func moves(_ event: NSEvent) -> Bool {
            guard let navigator, let window, event.window === window, window.attachedSheet == nil,
                let list = navigator.list
            else { return false }
            if navigator.sidebar == nil { findSidebar() }
            let held = event.modifierFlags.intersection([.command, .option, .control, .shift])
            let responder = window.firstResponder
            if inSidebar(responder), held.isEmpty,
                event.keyCode == SidebarKeys.right || event.keyCode == SidebarKeys.tab
            {
                list.enter()
                return true
            }
            let back =
                (event.keyCode == SidebarKeys.left && held.isEmpty)
                || (event.keyCode == SidebarKeys.tab && held == .shift)
            // Left on an outline's open row, or one beneath another, is the outline's own.
            let kept = event.keyCode == SidebarKeys.left && list.keepsLeft()
            if back, !kept, !(responder is NSText), list.holds(responder) {
                navigator.focusSidebar()
                return true
            }
            return false
        }

        private func inSidebar(_ responder: NSResponder?) -> Bool {
            guard let sidebar = navigator?.sidebar else { return false }
            var level = responder as? NSView
            while let view = level {
                if view === sidebar { return true }
                level = view.superview
            }
            return false
        }

        isolated deinit {
            if let monitor { NSEvent.removeMonitor(monitor) }
        }
    }
}
