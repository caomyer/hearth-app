import AppKit
import SwiftUI

/// Keys pressed while the list or table this view is the background of has the keyboard, or
/// nothing in its window does: Space and Return on its chosen row. A list on the Mac takes
/// these for itself before any SwiftUI key handler or a menu's key sees them, so they are read
/// as they reach the window, and never in a field, a sheet or another list; Return also while
/// a control keeps the keyboard, which Space would press.
///
/// It is the screen's list (`ScreenList`). It takes the keyboard when it is shown, unless the
/// person is arrowing through the sidebar, which keeps it (`Navigator.keepsSidebar`); when
/// Right or Tab in the sidebar moves the keyboard in (`SidebarKeys`); and whenever a click
/// lands in it: a click on a row's own words chooses the row but leaves the keyboard wherever
/// it was, the sidebar's list say, and the row a person sees chosen is the one the keys act
/// on. It never takes it from a field being typed in or from a sheet.
struct ListKey: NSViewRepresentable {
    static let space: UInt16 = 49
    static let returnKey: UInt16 = 36
    static let left: UInt16 = 123
    static let right: UInt16 = 124

    let keys: Set<UInt16>
    /// Whether the list has a chosen row for the keys to act on, as SwiftUI knows it; a table
    /// whose own chosen row SwiftUI may not have been told of says so itself (`press`).
    let active: Bool
    /// The key, and the row the table itself has chosen, by its place in the table, or nil.
    let press: (UInt16, Int?) -> Void
    /// Chooses the list's first row, as moving the keyboard in from the sidebar does when no
    /// row is chosen.
    var first: () -> Void = {}
    /// Whether Left is the list's own on its chosen row (`ScreenList.keepsLeft`): a table that
    /// draws a tree of its own says so, and reads Left among its `keys`, which it is pressed
    /// with only then.
    var keepsLeft: () -> Bool = { false }
    /// Whether the table is an outline, whose own Left and Right open and close its rows: Left
    /// is then its own on a row that is open or beneath another.
    var outline = false
    @Environment(Navigator.self) private var navigator: Navigator?

    init(
        keys: Set<UInt16>, active: Bool, first: @escaping () -> Void = {},
        keepsLeft: @escaping () -> Bool = { false }, outline: Bool = false,
        press: @escaping (UInt16, Int?) -> Void
    ) {
        self.keys = keys
        self.active = active
        self.first = first
        self.keepsLeft = keepsLeft
        self.outline = outline
        self.press = press
    }

    func makeNSView(context: Context) -> Watcher { Watcher() }

    func updateNSView(_ view: Watcher, context: Context) {
        view.keys = keys
        view.active = active
        view.press = press
        view.first = first
        view.keepsLeft = keepsLeft
        view.outline = outline
        view.navigator = navigator
    }

    final class Watcher: NSView {
        var keys: Set<UInt16> = []
        var active = false
        var press: (UInt16, Int?) -> Void = { _, _ in }
        var first: () -> Void = {}
        var keepsLeft: () -> Bool = { false }
        var outline = false
        weak var navigator: Navigator?
        private var monitors: [Any] = []

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            for monitor in monitors { NSEvent.removeMonitor(monitor) }
            monitors = []
            guard window != nil else {
                navigator?.gone(ObjectIdentifier(self))
                return
            }
            monitors = [keyMonitor(), clickMonitor()].compactMap { $0 }
            // Its table may only be made after this view is in the window.
            DispatchQueue.main.async { [weak self] in self?.arrive() }
        }

        /// Shown: the screen's list, with the keyboard, unless the sidebar keeps it.
        private func arrive() {
            guard window != nil else { return }
            navigator?.shown(
                ScreenList(
                    owner: ObjectIdentifier(self),
                    enter: { [weak self] in self?.enter() },
                    holds: { [weak self] responder in
                        (responder as? NSView).map { self?.isOurs($0) ?? false } ?? false
                    },
                    keepsLeft: { [weak self] in self?.keepsOwnLeft() ?? false }))
            if navigator?.keepsSidebar != true { takeKeyboard(byClick: false) }
        }

        /// Whether Left is the list's own on its chosen row: an outline's, on a row that is open
        /// or beneath another, as NSOutlineView closes the one and goes up from the other; or
        /// what the list says of a tree it draws itself.
        private func keepsOwnLeft() -> Bool {
            guard outline else { return keepsLeft() }
            guard let outline = tableDrawnHere() as? NSOutlineView, outline.selectedRow >= 0,
                let item = outline.item(atRow: outline.selectedRow)
            else { return false }
            return outline.isItemExpanded(item) || outline.parent(forItem: item) != nil
        }

        /// The keyboard moved in from the sidebar, onto the chosen row or the first.
        private func enter() {
            guard let window, let table = tableDrawnHere() else { return }
            window.makeFirstResponder(table)
            if !active, table.selectedRow < 0 { first() }
        }

        private func keyMonitor() -> Any? {
            NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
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

        /// A click in the list, wherever in it, leaves the list holding the keyboard once the
        /// click has done what it does: chosen a row, pressed a row's button, or put the
        /// keyboard in a field of its own, which keeps it. It takes it from a field outside the
        /// list, the search field above it say: the click is the person choosing the row.
        private func clickMonitor() -> Any? {
            NSEvent.addLocalMonitorForEvents(matching: .leftMouseDown) { [weak self] event in
                nonisolated(unsafe) let clicked = event
                MainActor.assumeIsolated {
                    guard let self, self.lands(clicked) else { return }
                    DispatchQueue.main.async { [weak self] in self?.takeKeyboard(byClick: true) }
                }
                return event
            }
        }

        private func lands(_ click: NSEvent) -> Bool {
            guard let window, click.window === window, let table = tableDrawnHere() else { return false }
            let shown = table.enclosingScrollView ?? table
            return shown.convert(shown.bounds, to: nil).contains(click.locationInWindow)
        }

        /// The list takes the keyboard, unless a sheet is open, or the list or something within
        /// it has it already. Shown, it leaves a field being typed in alone, as narrowing the
        /// list draws it anew while the person types; clicked, it takes it from any field
        /// outside it.
        private func takeKeyboard(byClick clicked: Bool) {
            guard let window, window.attachedSheet == nil, let table = tableDrawnHere() else { return }
            switch window.firstResponder {
            case let view as NSView where isOurs(view): return
            case is NSText where !clicked: return
            default: window.makeFirstResponder(table)
            }
        }

        private func takes(_ event: NSEvent) -> Bool {
            guard active || (tableDrawnHere()?.selectedRow ?? -1) >= 0,
                keys.contains(event.keyCode), let window, event.window === window,
                // Left is the list's only where it keeps it; elsewhere it is the sidebar's.
                event.keyCode != ListKey.left || keepsOwnLeft(),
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
            for monitor in monitors { NSEvent.removeMonitor(monitor) }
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
