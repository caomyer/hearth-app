import CoreGraphics
import Testing

@testable import HearthKit

@Suite("What fits beside an inspector")
struct InspectorFitTests {
    @Test("at the least window, with the sidebar at its widest, each screen fits beside its inspector at its least")
    func leastWindow() {
        // What each screen is drawn at least, as the app computes it: the journal's date,
        // marker, payee and amount with their spacing and margins (`JournalFit.narrowest`), and
        // Holdings' name beside a price and a gain (`Fit.narrowest`). The app asserts the same
        // of its own figures where it computes them.
        let journal: CGFloat = 438  // 74 + 12 + 8 + 12 + 160 + 12 + 104 + 2 × 28
        let holdings: CGFloat = 496  // 120 + 140 + 136 + 2 × 14 + 16 + 56
        #expect(InspectorFit.beside(InspectorFit.journal) == 460)
        #expect(InspectorFit.fits(journal, beside: InspectorFit.journal))
        #expect(InspectorFit.fits(holdings, beside: InspectorFit.holdings))
    }

    @Test("an inspector opens within its own least and most")
    func widths() {
        for widths in [InspectorFit.journal, InspectorFit.holdings] {
            #expect(widths.least <= widths.opens)
            #expect(widths.opens <= widths.most)
        }
    }

    @Test("a screen wider than what is left beside an inspector does not fit")
    func tooWide() {
        #expect(!InspectorFit.fits(InspectorFit.beside(InspectorFit.journal) + 1, beside: InspectorFit.journal))
    }
}
