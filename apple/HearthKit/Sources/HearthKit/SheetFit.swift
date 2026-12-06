import CoreGraphics

/// Which of the balance sheet's columns its table draws in the width it has, so no figure is
/// ever cut and the table never scrolls sideways where it can be helped.
///
/// Every column is drawn when they all fit beside the accounts' names at their narrowest.
/// When they do not, Change goes first: it is the end less the start, both of which stay.
/// When they still do not fit without it, the names give up what the figures need, below
/// their narrowest, and are cut at their end; a figure is never cut, and the table scrolls
/// sideways only when not even that is enough.
public enum SheetFit {
    public struct Drawn: Equatable, Sendable {
        /// The figure columns drawn, in their order.
        public let columns: [SheetColumn]
        /// The narrowest the names column may be drawn.
        public let names: CGFloat

        public var hidesChange: Bool { !columns.contains(.change) }

        public init(columns: [SheetColumn], names: CGFloat) {
            self.columns = columns
            self.names = names
        }
    }

    /// The columns drawn of `widths` (each figure column's own width, in the table's order) in
    /// `available` points, beside names at least `names` wide, each column after the names
    /// `spacing` from the one before.
    public static func drawn(
        _ widths: [(column: SheetColumn, width: CGFloat)],
        available: CGFloat, names: CGFloat, spacing: CGFloat
    ) -> Drawn {
        func needs(_ kept: [(column: SheetColumn, width: CGFloat)]) -> CGFloat {
            kept.reduce(0) { $0 + $1.width + spacing }
        }
        if needs(widths) + names <= available {
            return Drawn(columns: widths.map(\.column), names: names)
        }
        let kept = widths.filter { $0.column != .change }
        let left = available - needs(kept)
        return Drawn(columns: kept.map(\.column), names: max(0, min(names, left)))
    }

    /// How many of an income statement's period columns its table draws, newest first, in
    /// `available` points: its total always, then each period whole while it fits beside names
    /// `names` wide, so the table never cuts a column at its edge; those left out are the
    /// oldest, and are said under it. `periods` are their widths in the order drawn.
    public static func periods(
        total: CGFloat, periods: [CGFloat], available: CGFloat, names: CGFloat, spacing: CGFloat
    ) -> Int {
        var used = names + total + spacing
        var shown = 0
        for width in periods {
            used += width + spacing
            guard used <= available else { break }
            shown += 1
        }
        return shown
    }
}
