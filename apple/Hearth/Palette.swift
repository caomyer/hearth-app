import AppKit
import HearthKit
import SwiftUI

/// Hearth's colours, from its design system (`design/hearth.css`) through `Tokens`: the same
/// values, light and dark, so the app and the pages read as one product. Dark is its own
/// measured set, not an inversion.
enum Palette {
    static let ink = colour(Tokens.ink)
    static let ink2 = colour(Tokens.ink2)
    static let ink3 = colour(Tokens.ink3)
    static let line = colour(Tokens.line)
    static let lineStrong = colour(Tokens.lineStrong)
    /// The boundary of a control a person types into.
    static let control = colour(Tokens.control)
    static let background = colour(Tokens.background)
    static let surface = colour(Tokens.surface)
    /// A panel set into the surface: raised from the dark surface rather than a hole in it.
    static let sunk = colour(Tokens.sunk)
    /// Blue is reserved for "you can act on this"; it never encodes data.
    static let accent = colour(Tokens.accent)
    /// Text on an accent button.
    static let onAccent = colour(Tokens.onAccent)
    /// The ground of a chosen row and of a chip that is on.
    static let accentBackground = colour(Tokens.accentBackground)
    /// Favourable and unfavourable, not up and down, and never without a glyph and a word.
    static let favourable = colour(Tokens.favourable)
    static let unfavourable = colour(Tokens.unfavourable)
    /// Errors share unfavourable's red, on their own tint.
    static let errorBackground = colour(Tokens.errorBackground)
    static let warning = colour(Tokens.warning)
    static let warningBackground = colour(Tokens.warningBackground)
    static let chartLine = colour(Tokens.chartLine)
    static let chartGrid = colour(Tokens.chartGrid)
    static let bar = colour(Tokens.bar)
    static let track = colour(Tokens.track)
    static let selection = colour(Tokens.selection)
    static let who1 = colour(Tokens.who1)
    static let who2 = colour(Tokens.who2)
    static let warningLine = colour(Tokens.warningLine)
    static let sidebar = colour(Tokens.sidebar)
    static let dataBar = colour(Tokens.dataBar)
    static let dataBarPale = colour(Tokens.dataBarPale)
    static let privacy = colour(Tokens.privacy)
    /// The classes of asset the allocation draws, and cash.
    static let series = Tokens.series.map(colour)
    static let seriesCash = colour(Tokens.seriesCash)

    private static func colour(_ pair: Tokens.Pair) -> Color {
        Color(
            nsColor: NSColor(name: nil) { appearance in
                let isDark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
                return NSColor(hex: isDark ? pair.dark : pair.light)
            })
    }
}

extension NSColor {
    fileprivate convenience init(hex: UInt32) {
        self.init(
            srgbRed: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
            blue: CGFloat(hex & 0xFF) / 255, alpha: 1)
    }
}
