import CoreGraphics
import HearthKit
import Testing

@Suite("A window wholly on its screen")
struct WindowFitTests {
    /// A test runner's screen: 1024 by 768, less a 25-point menu bar.
    let small = CGRect(x: 0, y: 0, width: 1024, height: 743)
    let least = CGSize(width: 1000, height: 588)

    @Test("the default window, centred on a small screen over both sides, is narrowed onto it")
    func defaultSizeOnASmallScreen() {
        // As the runner opened it: 1,180 wide, 78 points over each side.
        let opened = CGRect(x: -78, y: 2, width: 1180, height: 740)
        let fitted = WindowFit.frame(opened, least: least, visible: small)
        #expect(fitted == CGRect(x: 0, y: 2, width: 1024, height: 740))
        #expect(small.contains(fitted))
    }

    @Test("a window that fits is left where it is")
    func aWindowThatFits() {
        let opened = CGRect(x: 10, y: 20, width: 1000, height: 640)
        #expect(WindowFit.frame(opened, least: least, visible: small) == opened)
    }

    @Test("a window last on a screen that is gone is moved onto this one, its size kept")
    func aWindowOffTheScreen() {
        let opened = CGRect(x: 1800, y: -300, width: 1000, height: 640)
        let fitted = WindowFit.frame(opened, least: least, visible: small)
        #expect(fitted == CGRect(x: 24, y: 0, width: 1000, height: 640))
    }

    @Test("never below the window's least size, even on a screen smaller still")
    func neverBelowItsLeastSize() {
        let tiny = CGRect(x: 0, y: 0, width: 800, height: 500)
        let fitted = WindowFit.frame(CGRect(x: 0, y: 0, width: 1180, height: 740), least: least, visible: tiny)
        #expect(fitted.size == least)
        #expect(fitted.minX == 0)
    }
}
