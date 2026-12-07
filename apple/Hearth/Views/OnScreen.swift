import AppKit
import HearthKit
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

struct OnScreen: NSViewRepresentable {
    func makeNSView(context: Context) -> Fitter { Fitter() }
    func updateNSView(_ view: Fitter, context: Context) {}

    final class Fitter: NSView {
        private var fitted = false

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            guard !fitted, let window else { return }
            fitted = true
            // Once the window has taken any frame it restores, and never while its content is
            // being laid out, as it is when this view joins it.
            DispatchQueue.main.async { [weak window] in
                if let window { Self.fit(window) }
            }
        }

        /// The window's frame, at most as large as its screen's visible frame and at least its
        /// own least size, moved wholly into it.
        static func fit(_ window: NSWindow) {
            // A debug build asked for a size holds the window at it (`DebugLaunch.windowSize`):
            // fitted to a smaller screen after the size was set, a slow launch drew it narrower
            // than it was asked to be.
            guard DebugLaunch.windowSize == nil else { return }
            guard let visible = (window.screen ?? NSScreen.main)?.visibleFrame else { return }
            let frame = WindowFit.frame(window.frame, least: window.minSize, visible: visible)
            if frame != window.frame {
                window.setFrame(frame, display: true)
            }
        }
    }
}
