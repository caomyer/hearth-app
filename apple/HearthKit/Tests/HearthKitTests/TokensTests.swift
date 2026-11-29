import Testing

@testable import HearthKit

/// The design asks 4.5 to 1 of any text against what it is drawn on (`design/hearth.css`).
struct TokensTests {
    /// A chosen row is drawn on the accent's own ground, never the system's selection blue, so
    /// every colour a row's words are drawn in stays legible on it, light and dark.
    @Test(arguments: Tokens.rowText)
    func everyWordOfAChosenRowIsLegible(_ text: Tokens.Pair) {
        let ground = Tokens.accentBackground
        #expect(Tokens.contrast(text.light, ground.light) >= 4.5)
        #expect(Tokens.contrast(text.dark, ground.dark) >= 4.5)
    }

    /// And on the surface and in a panel set into it, which inset panels are drawn on.
    @Test(arguments: Tokens.rowText)
    func everyWordIsLegibleOnTheSurfaceAndInAPanel(_ text: Tokens.Pair) {
        for ground in [Tokens.surface, Tokens.sunk] {
            #expect(Tokens.contrast(text.light, ground.light) >= 4.5)
            #expect(Tokens.contrast(text.dark, ground.dark) >= 4.5)
        }
    }

    /// A panel in the dark is lighter than the surface it is on, never a hole in it.
    @Test func aPanelIsRaisedInTheDark() {
        #expect(Tokens.sunk.dark > Tokens.surface.dark)
    }

    @Test func contrastIsWCAGs() {
        #expect(abs(Tokens.contrast(0x000000, 0xFFFFFF) - 21) < 0.01)
        #expect(abs(Tokens.contrast(0x2851C4, 0xFFFFFF) - 6.9) < 0.1)
    }
}
