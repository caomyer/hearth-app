import AppKit
import HearthKit
import SwiftUI

/// Makes `change`, which opens or closes an inspector, sliding as a Mac's does, or at once
/// where a slide could not be drawn or should not be (`Motion.slides`): the display asleep, a
/// snapshot being drawn, or the person asking the Mac to reduce motion. A slide that the
/// display stops halfway, by falling asleep as it runs, is shown again at once when the
/// display wakes (`InspectorSettle`). Either way the window keeps its size, and the list gives
/// the inspector its room (`SettlesInspector`).
@MainActor
func openingInspector(_ change: () -> Void) {
    let slides = Motion.slides(
        displayAsleep: CGDisplayIsAsleep(CGMainDisplayID()) != 0 && !DebugLaunch.forceSlide,
        drawingSnapshot: Snapshot.path != nil && !DebugLaunch.forceSlide,
        reduceMotion: NSWorkspace.shared.accessibilityDisplayShouldReduceMotion || DebugLaunch.openAtOnce)
    if slides {
        change()
        InspectorSettle.later()
    } else {
        withTransaction(still, change)
    }
}

/// A change made with nothing animated.
@MainActor
private var still: Transaction {
    var transaction = Transaction()
    transaction.disablesAnimations = true
    return transaction
}

/// Finds an inspector a slide left narrower than its least, as the display fell asleep while
/// it ran, and has its screen show it again at once (`SettlesInspector`): once a slide's time
/// has passed, and whenever the display wakes. While the display stays asleep nothing, the
/// slide nor its undoing, can move, and nobody sees it; once it wakes, frames run again and the
/// inspector is shown again at once, so the person sees it at its width. Only an inspector
/// found stuck is shown again, so one a person has open, and is typing in, is never touched.
@MainActor
enum InspectorSettle {
    /// Posted when an inspector is found stuck: the screen it belongs to shows it again.
    static let stuck = Notification.Name("hearth.inspectorStuck")

    private static var watching: (any NSObjectProtocol)?

    /// Settles inspectors whenever the display wakes, from launch on.
    static func watch() {
        guard watching == nil else { return }
        watching = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.screensDidWakeNotification, object: nil, queue: .main
        ) { _ in
            MainActor.assumeIsolated { settle() }
        }
    }

    /// The window an inspector opens in: the books' one window.
    static var window: NSWindow? {
        NSApplication.shared.keyWindow ?? NSApplication.shared.mainWindow
            ?? NSApplication.shared.windows.first { $0.isVisible && $0.styleMask.contains(.resizable) }
    }

    /// Keeps the window as wide as it is now, as an inspector is about to open or close, once
    /// the split view has laid it out. Opened with nothing animated, the split view makes the
    /// inspector's room by widening the window rather than taking it from the list beside it,
    /// and closing, it narrows the window again: the window is put back at the width the person
    /// gave it, its left edge where it was, and the list gives way (`InspectorFit`).
    static func holdWindow() {
        guard let window else { return }
        let width = window.frame.width
        for delay in [0.0, 0.1, 0.3, Motion.settleAfter] {
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) {
                MainActor.assumeIsolated {
                    var frame = window.frame
                    guard frame.width != width else { return }
                    frame.size.width = width
                    window.setFrame(frame, display: true)
                }
            }
        }
    }

    static func later() {
        DispatchQueue.main.asyncAfter(deadline: .now() + Motion.settleAfter) {
            MainActor.assumeIsolated { settle() }
        }
    }

    static func settle() {
        let found = NSApplication.shared.windows.contains { window in
            window.contentView.map(isStuck) ?? false
        }
        if found { NotificationCenter.default.post(name: stuck, object: nil) }
    }

    private static func isStuck(_ view: NSView) -> Bool {
        // The column the split view gives the inspector: its content may be laid out wider
        // than the column it was given, which is what a person sees.
        if let split = view as? NSSplitView, let controller = split.delegate as? NSSplitViewController,
            zip(controller.splitViewItems, split.arrangedSubviews).contains(where: { item, column in
                item.behavior == .inspector
                    && InspectorFit.stuck(
                        width: column.frame.width, least: item.minimumThickness,
                        collapsed: item.isCollapsed)
            })
        {
            return true
        }
        return view.subviews.contains(where: isStuck)
    }
}

/// A screen's inspector, kept in the window as the person sized it: the window keeps its width
/// as it opens or closes, however it opens (`InspectorSettle.holdWindow`), and an inspector found
/// stuck is shown again at once, closed and opened in one moment with nothing animated, so it
/// takes its column.
struct SettlesInspector: ViewModifier {
    @Binding var resting: Bool
    /// Whether the screen's inspector is shown.
    let shown: Bool

    func body(content: Content) -> some View {
        content
            .onChange(of: shown) { _, _ in InspectorSettle.holdWindow() }
            .onReceive(NotificationCenter.default.publisher(for: InspectorSettle.stuck)) { _ in
                withTransaction(still) { resting = true }
                // Shut long enough for the split view to fold the stuck column away, then
                // opened at once.
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
                    MainActor.assumeIsolated { withTransaction(still) { resting = false } }
                }
            }
    }
}
