import SwiftUI

/// Makes `change`, which opens or closes an inspector, without animating it. An inspector's slide
/// runs on the display's frames: on a display that is asleep, as under a snapshot or a test run
/// at night, it never moves, and the inspector stays at no width past the window's edge, its
/// editor laid out and never seen. Opened at once it takes its column whatever the display does.
@MainActor
func atOnce(_ change: () -> Void) {
    var still = Transaction()
    still.disablesAnimations = true
    withTransaction(still, change)
}
