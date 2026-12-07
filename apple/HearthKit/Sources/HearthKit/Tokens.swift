import Foundation

/// The design system's colours (`design/hearth.css`), light and dark, as numbers: the app's
/// `Palette` draws with them, and the tests hold every pair of text and ground the app draws to
/// the contrast the design asks of it.
public enum Tokens {
    public struct Pair: Sendable, Equatable {
        public let light: UInt32
        public let dark: UInt32
    }

    public static let ink = Pair(light: 0x1B1B19, dark: 0xECECE8)
    public static let ink2 = Pair(light: 0x4F4F4A, dark: 0xB9B9B2)
    public static let ink3 = Pair(light: 0x6A6A64, dark: 0x99998F)
    public static let line = Pair(light: 0xE2E2DC, dark: 0x33332F)
    public static let lineStrong = Pair(light: 0xCFCFC8, dark: 0x46463F)
    public static let control = Pair(light: 0x84847D, dark: 0x7B7B73)
    public static let background = Pair(light: 0xF6F6F3, dark: 0x121211)
    public static let surface = Pair(light: 0xFFFFFF, dark: 0x1C1C1A)
    /// A panel set into the surface, as a group of figures or a notice is.
    public static let sunk = Pair(light: 0xEFEFEB, dark: 0x252522)
    public static let accent = Pair(light: 0x2851C4, dark: 0x8EACFF)
    public static let onAccent = Pair(light: 0xFFFFFF, dark: 0x10162B)
    /// The ground of a chosen row and a chip that is on.
    public static let accentBackground = Pair(light: 0xEAEFFB, dark: 0x1D2742)
    public static let favourable = Pair(light: 0x16703E, dark: 0x5FCF8D)
    public static let unfavourable = Pair(light: 0xB3261E, dark: 0xFF8F84)
    public static let errorBackground = Pair(light: 0xFBEBE9, dark: 0x3A1D1A)
    public static let warning = Pair(light: 0x8A5100, dark: 0xF1B55A)
    public static let warningBackground = Pair(light: 0xFCF1DA, dark: 0x33280F)
    public static let chartLine = Pair(light: 0x1B1B19, dark: 0xECECE8)
    public static let chartGrid = Pair(light: 0xEBEBE6, dark: 0x2C2C29)
    /// The ground of a bar of the window's own, as the legend under Review is: a shade off the
    /// surface, as the toolbar's is.
    public static let bar = Pair(light: 0xF4F4F1, dark: 0x161615)
    /// The track a progress bar runs in, strong enough to see in either appearance.
    public static let track = Pair(light: 0xD6D6CF, dark: 0x4A4A43)
    /// The chosen option of a menu-like list a person types into, as the system's selection is.
    public static let selection = Pair(light: 0x2851C4, dark: 0x3459C9)
    /// The two marks that stand for a joint account's owners, side by side.
    public static let who1 = Pair(light: 0x2A78D6, dark: 0x3987E5)
    public static let who2 = Pair(light: 0xEB6834, dark: 0xD95926)

    /// The dot of something that waits on the person, and the edge of the banks' status when
    /// a bank needs them: the warning's own amber, lighter than its words.
    public static let warningLine = Pair(light: 0xD9A441, dark: 0xC48A2E)
    /// The ground of the sidebar, a shade off the surface (`.lavish/hearth-whole.html`).
    public static let sidebar = Pair(light: 0xFAFAF8, dark: 0x1F1F1D)
    /// A bar that is data: a figure drawn as a length, and the area under a line.
    public static let dataBar = Pair(light: 0x5F7FD6, dark: 0x7D9CF0)
    /// The paler bar of a group, under the bars of what is in it.
    public static let dataBarPale = Pair(light: 0xC9D4F1, dark: 0x2C3A63)
    /// The classes of asset Investments' allocation draws, in the order the engine lists them
    /// (`.lavish/hearth-whole.html`, `--s-us`, `--s-intl`, `--s-bond`), then two more.
    public static let series: [Pair] = [
        Pair(light: 0x2851C4, dark: 0x7D9CF0),
        Pair(light: 0x1D8A84, dark: 0x3FB8B0),
        Pair(light: 0x7A64B8, dark: 0xA993E6),
        Pair(light: 0xB5487A, dark: 0xE08AB0),
        Pair(light: 0x6E7A2A, dark: 0xB3C26B),
    ]
    /// Cash, in the allocation (`--s-cash`).
    public static let seriesCash = Pair(light: 0xA3A39B, dark: 0x7B7B73)
    /// The lock of what is private to another member.
    public static let privacy = Pair(light: 0x5D4A8C, dark: 0xBBA9EF)

    /// Every colour words are drawn in inside a list's row.
    public static let rowText: [Pair] = [ink, ink2, ink3, accent, favourable, unfavourable, warning]

    /// WCAG's contrast ratio between two colours, from 1 to 21.
    public static func contrast(_ one: UInt32, _ other: UInt32) -> Double {
        let (a, b) = (luminance(one), luminance(other))
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }

    private static func luminance(_ hex: UInt32) -> Double {
        func channel(_ shift: UInt32) -> Double {
            let value = Double((hex >> shift) & 0xFF) / 255
            return value <= 0.03928 ? value / 12.92 : pow((value + 0.055) / 1.055, 2.4)
        }
        return 0.2126 * channel(16) + 0.7152 * channel(8) + 0.0722 * channel(0)
    }
}
