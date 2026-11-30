import Foundation

/// Where a list scrolls to bring one of its rows to the middle of what shows, or as near it as
/// the rows allow: never above the first row, never past the last. A list that is shorter
/// than its window does not scroll at all.
public enum Centring {
    /// The scroll offset, from the list's top, that centres a row whose middle is at `rowMidY`
    /// in a list `rowsHeight` tall, shown in a view `viewHeight` tall of which `insetTop` (the
    /// column heads, say) and `insetBottom` are covered.
    public static func offset(
        rowMidY: Double, rowsHeight: Double, viewHeight: Double, insetTop: Double = 0,
        insetBottom: Double = 0
    ) -> Double {
        let shown = viewHeight - insetTop - insetBottom
        let lowest = -insetTop
        let highest = max(lowest, rowsHeight - viewHeight + insetBottom)
        return min(max(rowMidY - shown / 2 - insetTop, lowest), highest)
    }
}
