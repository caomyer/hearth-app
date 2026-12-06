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

    /// How long after an inspector opens or closes the window is held at the width it had:
    /// longer than any slide takes, so a window the split view widens or narrows as it ends is
    /// put back too.
    public static let settleAfter = 0.6
}

extension InspectorFit {
    /// Whether an inspector shown, not folded away, is narrower than its least: what a slide
    /// the display stopped halfway leaves, its column at no width past the window's edge.
    public static func stuck(width: CGFloat, least: CGFloat, collapsed: Bool) -> Bool {
        !collapsed && least > 0 && width < least
    }
}
