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
