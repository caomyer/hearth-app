import AppKit
import SwiftUI

extension View {
    /// Keeps the window this view is in wholly on its screen when it first opens: no wider or
    /// taller than the screen leaves room for, and moved in from any edge it would hang over.
    ///
    /// The window opens at its default size (`HearthApp`), or the frame it was last closed at,
    /// either of which can be larger than a small screen, or a screen the window was last on
    /// before a display was unplugged. AppKit keeps a window's title bar below the menu bar but
    /// lets it run past the screen's sides: on a 1024-point screen a window 1,180 points wide
    /// opened centred, its sidebar under the leading edge and its toolbar's last control past
    /// the trailing one, where neither a person nor a test could click them.
    func keepsItsWindowOnScreen() -> some View {
        background(OnScreen())
    }
}

private struct OnScreen: NSViewRepresentable {
    func makeNSView(context: Context) -> Fitter { Fitter() }
    func updateNSView(_ view: Fitter, context: Context) {}

    final class Fitter: NSView {
        private var fitted = false

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            guard !fitted, let window else { return }
            fitted = true
            Self.fit(window)
            // And once more after the window has taken any frame it restores.
            DispatchQueue.main.async { [weak window] in
                if let window { Self.fit(window) }
            }
        }

        /// The window's frame, at most as large as its screen's visible frame and at least its
        /// own least size, moved wholly into it.
        static func fit(_ window: NSWindow) {
            guard let visible = (window.screen ?? NSScreen.main)?.visibleFrame else { return }
            var frame = window.frame
            let least = window.minSize
            frame.size.width = max(least.width, min(frame.width, visible.width))
            frame.size.height = max(least.height, min(frame.height, visible.height))
            frame.origin.x = max(visible.minX, min(frame.minX, visible.maxX - frame.width))
            frame.origin.y = max(visible.minY, min(frame.minY, visible.maxY - frame.height))
            if frame != window.frame {
                window.setFrame(frame, display: true)
            }
        }
    }
}
