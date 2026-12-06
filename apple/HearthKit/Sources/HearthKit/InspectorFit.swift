import CoreGraphics

/// What fits beside an inspector in the narrowest window Hearth allows: the window's least
/// width, the sidebar at its widest, and each inspector's own widths, which the app's views
/// take from here, so the rule a test proves is the one the app draws by.
///
/// At the least window, 1000 wide, with the sidebar dragged to its widest, 240, and an
/// inspector at its narrowest, what is left beside it is still at least the narrowest its
/// screen is drawn (`fits`): the journal's 438 beside the editor's 300, and Holdings' list
/// beside its price's 240. A window wider than that has more for the list; one the person
/// widens past the screen's room keeps the inspector and gives the list less, never less than
/// its narrowest, and the window never draws narrower than its least.
public enum InspectorFit {
    /// The least width the window is drawn at (`HearthApp`).
    public static let window: CGFloat = 1000
    /// The widest the sidebar may be dragged (`Sidebar.widest`).
    public static let sidebar: CGFloat = 240

    /// The widths an inspector is drawn at: its least, the one it opens at, and its most.
    public struct Widths: Sendable, Equatable {
        public let least: CGFloat
        public let opens: CGFloat
        public let most: CGFloat
    }

    /// The journal's inspector: a row's editor, or its review.
    public static let journal = Widths(least: 300, opens: 320, most: 440)
    /// Holdings' inspector: where a holding's price comes from. It opens at its least, so that
    /// beside the list's narrowest and the widest sidebar it fits the least window.
    public static let holdings = Widths(least: 240, opens: 240, most: 420)

    /// What a screen has beside the sidebar at its widest and `inspector` at its least, in the
    /// least window.
    public static func beside(_ inspector: Widths) -> CGFloat {
        window - sidebar - inspector.least
    }

    /// Whether a screen drawn no narrower than `narrowest` fits beside `inspector` in every
    /// window Hearth allows.
    public static func fits(_ narrowest: CGFloat, beside inspector: Widths) -> Bool {
        narrowest <= beside(inspector)
    }
}
