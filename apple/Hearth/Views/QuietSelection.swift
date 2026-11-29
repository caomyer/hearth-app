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

        /// And again whenever the list is laid out anew, as when an inspector opens beside it
        /// and SwiftUI draws it with a table of its own.
        override func layout() {
            super.layout()
            quieten()
        }

        /// Turns off the highlight of the list this view is the background of: the nearest
        /// table whose scroll view holds this view's middle, never another list's, as the
        /// sidebar's or an inspector's that a wider search would meet first.
        func quieten() {
            guard window != nil else { return }
            let middle = convert(NSPoint(x: bounds.midX, y: bounds.midY), to: nil)
            var level: NSView? = superview
            while let view = level {
                for table in Self.tables(in: view) {
                    let shown = table.enclosingScrollView ?? table
                    if shown.convert(shown.bounds, to: nil).contains(middle) {
                        table.selectionHighlightStyle = .none
                        return
                    }
                }
                level = view.superview
            }
        }

        /// Every table under `view`, an outline's too: which is this list's is told by where it
        /// is, so the sidebar's outline, which holds no point of the list, is never taken.
        private static func tables(in view: NSView) -> [NSTableView] {
            if let table = view as? NSTableView { return [table] }
            return view.subviews.flatMap(tables)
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
            guard table == nil, let found = tableDrawnHere() else {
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
    }
}
