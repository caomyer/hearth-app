import Testing

@testable import HearthKit

@Suite("What Review's keys did, recorded for a test that waited in vain")
@MainActor
struct KeyRecordTests {
    @Test("nothing is recorded unless asked for, and only the latest lines are kept")
    func recorded() {
        let record = KeyRecord()
        record.note("edit menu: Undo to Review")
        #expect(record.lines.isEmpty)
        record.on = true
        for n in 1...45 { record.note("line \(n)") }
        #expect(record.lines.count == 40)
        #expect(record.lines.first == "line 6")
        #expect(record.said.hasSuffix("line 44\nline 45"))
    }
}
