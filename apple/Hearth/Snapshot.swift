import AppKit
import Foundation

/// `-snapshot <path>` in a debug build: once the screen asked for is in, nothing on it has been
/// working out the books for three seconds (or `-snapshotAfter <seconds>` have passed, 60 unless
/// said), the window is drawn to a PNG at `path` and the app quits, so every state can be looked
/// at beside a copy of the app someone is using, without a click and without the screen. A
/// Release build reads none of it.
///
/// A list with a chosen row is given the keyboard first, as the click that chose it would, and
/// its row drawn emphasised, so a selected row is the accent it is in the front window, not the
/// grey of a window behind another; the sidebar, whose glass the window server draws, is drawn
/// again from its own list. A popover or a sheet over the window,
/// such as the sync control's account of the banks or a row's category chooser, is drawn over it
/// where it stands; any other window, such as Settings, is written beside it, named for its
/// title: `path` with `-settings` before its extension.
enum Snapshot {
    static var path: String? {
        #if DEBUG
            UserDefaults.standard.string(forKey: "snapshot")
        #else
            nil
        #endif
    }

    /// The longest to wait for the screen, in seconds: `-snapshotAfter`, or 60.
    private static var longest: Double {
        let given = UserDefaults.standard.double(forKey: "snapshotAfter")
        return given > 0 ? given : 60
    }

    /// How many "Working out the books" and the like are on screen; the window is drawn once
    /// none has been for a while.
    @MainActor static var waiting = 0
    @MainActor private static var started = Date()
    @MainActor private static var settled: Date?
    @MainActor private static var ticker: Timer?

    /// Called once at launch: draws the windows once nothing on screen has waited for three
    /// seconds, or the longest wait is over, and quits.
    @MainActor
    static func arrange() {
        #if DEBUG
            guard let path else { return }
            started = Date()
            ticker = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { _ in
                MainActor.assumeIsolated {
                    let now = Date()
                    let windowUp = NSApplication.shared.windows.contains { $0.isVisible && $0.styleMask.contains(.resizable) }
                    if waiting > 0 || !windowUp || now.timeIntervalSince(started) < 4 {
                        settled = nil
                    } else if settled == nil {
                        settled = now
                        focusSelection()
                    }
                    let quiet = settled.map { now.timeIntervalSince($0) >= 3 } ?? false
                    guard quiet || now.timeIntervalSince(started) >= longest else { return }
                    ticker?.invalidate()
                    write(to: URL(fileURLWithPath: path))
                    NSApplication.shared.terminate(nil)
                }
            }
        #endif
    }

    @MainActor
    private static func write(to url: URL) {
        let shown = NSApplication.shared.windows.filter { $0.isVisible && $0.frame.width > 40 }
        guard let main = shown.first(where: { $0.styleMask.contains(.resizable) && $0.identifier?.rawValue.contains("Settings") != true && $0.title != "Settings" })
        else {
            FileHandle.standardError.write(Data("snapshot: no window to draw\n".utf8))
            return
        }
        let over = shown.filter { $0 !== main && main.frame.intersects($0.frame) && isOver($0, main) }
        let beside = shown.filter { $0 !== main && !over.contains($0) }
        save(composite(main, over: over), to: url)
        for window in beside {
            let name = window.title.isEmpty ? "window" : window.title.lowercased().replacingOccurrences(of: " ", with: "-")
            let stem = url.deletingPathExtension().lastPathComponent
            let other = url.deletingLastPathComponent().appendingPathComponent("\(stem)-\(name).png")
            save(composite(window, over: []), to: other)
        }
    }

    /// A popover, a sheet or a panel hanging off the window, rather than a window of its own.
    @MainActor
    private static func isOver(_ window: NSWindow, _ main: NSWindow) -> Bool {
        window.level.rawValue > main.level.rawValue || window.parent === main || main.attachedSheet === window
            || window is NSPanel || window.className.contains("Popover")
    }

    @MainActor
    private static func image(of window: NSWindow) -> NSBitmapImageRep? {
        guard let view = window.contentView?.superview ?? window.contentView else { return nil }
        for effect in view.all(NSVisualEffectView.self) {
            effect.blendingMode = .withinWindow
            effect.state = .active
        }
        for row in view.all(NSTableRowView.self) where row.isSelected {
            row.isEmphasized = true
        }
        view.layoutSubtreeIfNeeded()
        view.displayIfNeeded()
        guard let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: rep)
        if #available(macOS 26.0, *) { sidebar(in: view, onto: rep) }
        return rep
    }

    /// The sidebar is liquid glass, which draws its content through the window server, out of a
    /// view's own drawing's reach, so the window's drawing leaves it empty. Its content is drawn
    /// again here, over the colour the glass reads as, where it stands.
    @available(macOS 26.0, *)
    @MainActor
    private static func sidebar(in view: NSView, onto rep: NSBitmapImageRep) {
        guard let context = NSGraphicsContext(bitmapImageRep: rep) else { return }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        defer { NSGraphicsContext.restoreGraphicsState() }
        for glass in view.all(NSGlassEffectView.self) where !glass.isHidden && glass.frame.height > 60 {
            for list in glass.all(NSTableView.self) {
                let rect = list.convert(list.visibleRect, to: view)
                guard let drawn = list.bitmapImageRepForCachingDisplay(in: list.visibleRect) else { continue }
                list.cacheDisplay(in: list.visibleRect, to: drawn)
                drawn.draw(in: rect, from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
            }
        }
    }

    /// The window, with whatever hangs over it drawn where it stands on the screen.
    @MainActor
    private static func composite(_ main: NSWindow, over: [NSWindow]) -> NSBitmapImageRep? {
        guard let base = image(of: main), let baseImage = base.cgImage else { return nil }
        guard !over.isEmpty else { return base }
        let scale = CGFloat(base.pixelsWide) / main.frame.width
        guard
            let context = CGContext(
                data: nil, width: base.pixelsWide, height: base.pixelsHigh, bitsPerComponent: 8, bytesPerRow: 0,
                space: CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return base }
        context.draw(baseImage, in: CGRect(x: 0, y: 0, width: base.pixelsWide, height: base.pixelsHigh))
        for window in over {
            // The popover's own content, without the frame and shadow around it.
            guard let content = window.contentView,
                let drawn = content.bitmapImageRepForCachingDisplay(in: content.bounds)
            else { continue }
            content.cacheDisplay(in: content.bounds, to: drawn)
            guard let image = drawn.cgImage else { continue }
            let onScreen = window.convertToScreen(content.convert(content.bounds, to: nil))
            // Both frames are in screen points, whose origin is at the bottom left, as a bitmap
            // context's is.
            let rect = CGRect(
                x: (onScreen.minX - main.frame.minX) * scale, y: (onScreen.minY - main.frame.minY) * scale,
                width: onScreen.width * scale, height: onScreen.height * scale)
            let path = CGPath(roundedRect: rect, cornerWidth: 12 * scale, cornerHeight: 12 * scale, transform: nil)
            context.saveGState()
            context.setShadow(offset: CGSize(width: 0, height: -2 * scale), blur: 12 * scale, color: CGColor(gray: 0, alpha: 0.25))
            context.addPath(path)
            var fill = CGColor(gray: 1, alpha: 1)
            window.effectiveAppearance.performAsCurrentDrawingAppearance { fill = NSColor.windowBackgroundColor.cgColor }
            context.setFillColor(fill)
            context.fillPath()
            context.restoreGState()
            context.saveGState()
            context.addPath(path)
            context.clip()
            context.draw(image, in: rect)
            context.restoreGState()
        }
        guard let combined = context.makeImage() else { return base }
        return NSBitmapImageRep(cgImage: combined)
    }

    /// A list with a row chosen has the keyboard, as it has after the click that chose it, so
    /// its row is drawn in the accent, as in the front window.
    @MainActor
    private static func focusSelection() {
        for window in NSApplication.shared.windows where window.isVisible {
            guard let view = window.contentView,
                let table = view.all(NSTableView.self).last(where: { $0.selectedRow >= 0 && !($0 is NSOutlineView) })
            else { continue }
            window.makeFirstResponder(table)
            for row in view.all(NSTableRowView.self) where row.isSelected {
                row.isEmphasized = true
            }
        }
    }

    private static func save(_ rep: NSBitmapImageRep?, to url: URL) {
        guard let data = rep?.representation(using: .png, properties: [:]) else { return }
        try? data.write(to: url)
    }
}

extension NSView {
    /// Every view of a kind beneath this one, this one among them.
    fileprivate func all<Kind: NSView>(_ kind: Kind.Type) -> [Kind] {
        var found: [Kind] = []
        if let this = self as? Kind { found.append(this) }
        for child in subviews { found += child.all(kind) }
        return found
    }
}

