import Testing

@testable import HearthKit

@Suite("Whether an inspector slides")
struct MotionTests {
    @Test("an inspector slides only with the display awake, no snapshot being drawn and motion not reduced")
    func slides() {
        #expect(Motion.slides(displayAsleep: false, drawingSnapshot: false, reduceMotion: false))
        for asleep in [false, true] {
            for snapshot in [false, true] {
                for reduce in [false, true] where asleep || snapshot || reduce {
                    #expect(!Motion.slides(displayAsleep: asleep, drawingSnapshot: snapshot, reduceMotion: reduce))
                }
            }
        }
    }

    @Test("an inspector is stuck when it is shown narrower than its least")
    func stuck() {
        // What a slide the display stopped leaves: a column of no width.
        #expect(InspectorFit.stuck(width: 0, least: InspectorFit.journal.least, collapsed: false))
        #expect(InspectorFit.stuck(width: 120, least: InspectorFit.journal.least, collapsed: false))
        // At its least, or wider, it is where it should be.
        #expect(!InspectorFit.stuck(width: 300, least: InspectorFit.journal.least, collapsed: false))
        #expect(!InspectorFit.stuck(width: 320, least: InspectorFit.journal.least, collapsed: false))
        // Folded away, or with no least of its own, it is no inspector left short.
        #expect(!InspectorFit.stuck(width: 0, least: InspectorFit.journal.least, collapsed: true))
        #expect(!InspectorFit.stuck(width: 0, least: -1, collapsed: false))
    }

    @Test("a slide is looked at again after it would have ended")
    func settleAfter() {
        #expect(Motion.settleAfter > 0.25)
        #expect(Motion.settleAfter < 2)
    }
}
