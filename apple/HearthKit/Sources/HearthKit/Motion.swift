import CoreGraphics

/// Whether an inspector slides open beside its screen, or opens at once.
///
/// A slide runs on the display's frames. With the display asleep none come, and a slide begun
/// never moves: the inspector stays at no width past the window's edge. A debug build drawing a
/// snapshot draws a frame no display ever shows. And a person who asked the Mac to reduce motion
/// is shown none. Otherwise an inspector slides, as a Mac's does.
public enum Motion {
    public static func slides(displayAsleep: Bool, drawingSnapshot: Bool, reduceMotion: Bool) -> Bool {
        !(displayAsleep || drawingSnapshot || reduceMotion)
    }

    /// How long after a slide begins its inspector is looked at again (`InspectorFit.stuck`):
    /// longer than any slide takes, so one the display stopped halfway, by falling asleep as it
    /// ran, is found and set at its width.
    public static let settleAfter = 0.6
}

extension InspectorFit {
    /// Whether an inspector shown, not folded away, is narrower than its least: what a slide
    /// the display stopped halfway leaves, its column at no width past the window's edge.
    public static func stuck(width: CGFloat, least: CGFloat, collapsed: Bool) -> Bool {
        !collapsed && least > 0 && width < least
    }
}
