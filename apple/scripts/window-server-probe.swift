// Whether the window server answers, asked by a process that is not Hearth: the main display
// and how many windows are on screen. CI's apple job compiles it once and runs it, with a time
// limit, whenever the UI tests stop making progress (apple/scripts/ui-tests.sh): if this does
// not answer either, the runner's window server is stalled, whatever Hearth is doing.
import CoreGraphics
import Foundation

let display = CGMainDisplayID()
let windows = (CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]])?.count ?? -1
print("window server answered: display \(display), \(windows) windows on screen")
