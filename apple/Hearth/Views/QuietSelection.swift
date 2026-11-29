import AppKit
import SwiftUI

extension View {
    /// The list keeps its selection, its keyboard and its accessibility, but draws no highlight
    /// of its own: its chosen row is drawn on the design's pale accent ground by the row itself
    /// (`listRowBackground`), so no word in it goes unreadable on the system's saturated blue.
    func quietSelection() -> some View {
        background(QuietSelection())
    }
}

/// Finds the table a SwiftUI list is drawn with and turns its highlight off.
private struct QuietSelection: NSViewRepresentable {
    func makeNSView(context: Context) -> Finder { Finder() }
    func updateNSView(_ view: Finder, context: Context) { view.quieten() }

    final class Finder: NSView {
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            quieten()
            // The list's table may only be made after this view is in the window.
            DispatchQueue.main.async { [weak self] in self?.quieten() }
        }

        func quieten() {
            var level: NSView? = superview
            while let view = level {
                if let table = Self.table(in: view) {
                    table.selectionHighlightStyle = .none
                    // The list's keys are its own (Space shows a chosen entry's sides, Review's
                    // letters decide): typing never jumps to a row by its first letters, which
                    // would take Space before the list ever saw it.
                    table.allowsTypeSelect = false
                    return
                }
                level = view.superview
            }
        }

        private static func table(in view: NSView) -> NSTableView? {
            if let table = view as? NSTableView, !(table is NSOutlineView) { return table }
            for child in view.subviews {
                if let found = table(in: child) { return found }
            }
            return nil
        }
    }
}

extension View {
    /// A table's chosen row drawn on the design's pale accent ground, as a list's is, instead
    /// of the system's saturated blue: a statement's figures keep their own colours, so on the
    /// blue they would go unreadable. Its selection and keyboard are the table's own.
    func quietTableSelection() -> some View {
        background(QuietTableSelection())
    }
}

/// Finds the table a SwiftUI table is drawn with, turns its highlight off, and paints its
/// chosen rows itself whenever its selection changes or its rows are drawn anew.
private struct QuietTableSelection: NSViewRepresentable {
    func makeNSView(context: Context) -> Painter { Painter() }
    func updateNSView(_ view: Painter, context: Context) { view.attach() }

    final class Painter: NSView {
        private weak var table: NSTableView?
        private var observers: [NSObjectProtocol] = []

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            attach()
            // The table may only be made after this view is in the window.
            DispatchQueue.main.async { [weak self] in self?.attach() }
        }

        func attach() {
            guard table == nil, let found = Self.table(near: self) else {
                paint()
                return
            }
            table = found
            found.selectionHighlightStyle = .none
            let centre = NotificationCenter.default
            observers.append(
                centre.addObserver(
                    forName: NSTableView.selectionDidChangeNotification, object: found, queue: .main
                ) { [weak self] _ in MainActor.assumeIsolated { self?.paint() } })
            if let clip = found.enclosingScrollView?.contentView {
                clip.postsBoundsChangedNotifications = true
                observers.append(
                    centre.addObserver(
                        forName: NSView.boundsDidChangeNotification, object: clip, queue: .main
                    ) { [weak self] _ in MainActor.assumeIsolated { self?.paint() } })
            }
            paint()
        }

        private func paint() {
            guard let table else { return }
            let chosen = table.selectedRowIndexes
            let ground = NSColor(Palette.accentBackground)
            table.enumerateAvailableRowViews { row, index in
                row.backgroundColor = chosen.contains(index) ? ground : .clear
            }
        }

        isolated deinit {
            for observer in observers { NotificationCenter.default.removeObserver(observer) }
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
