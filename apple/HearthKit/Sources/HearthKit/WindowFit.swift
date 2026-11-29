import CoreGraphics

/// Where a window goes so it is wholly on its screen: no larger than the screen leaves room
/// for, never smaller than the window's own least size, and moved in from any edge it would
/// hang over. In the screen's coordinates, whichever way up they run.
public enum WindowFit {
    public static func frame(_ frame: CGRect, least: CGSize, visible: CGRect) -> CGRect {
        var fitted = frame
        fitted.size.width = max(least.width, min(frame.width, visible.width))
        fitted.size.height = max(least.height, min(frame.height, visible.height))
        fitted.origin.x = max(visible.minX, min(frame.minX, visible.maxX - fitted.width))
        fitted.origin.y = max(visible.minY, min(frame.minY, visible.maxY - fitted.height))
        return fitted
    }
}
