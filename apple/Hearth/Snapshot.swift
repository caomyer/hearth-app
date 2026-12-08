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
                    if UserDefaults.standard.bool(forKey: "snapshotMenus") { writeMenus(beside: URL(fileURLWithPath: path)) }
                    // AppKit does not quit while a window has a sheet up, and a sheet with a
                    // text field the keyboard is in leaves the text input system's own windows
                    // behind, which hold the quit back too. Drawn, every sheet is ended and the
                    // app asked to quit; if it has not within a second, it exits, as nothing of
                    // a snapshot's is left to save.
                    for window in NSApplication.shared.windows {
                        if let sheet = window.attachedSheet { window.endSheet(sheet) }
                    }
                    NSApplication.shared.terminate(nil)
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1) { exit(0) }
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

    /// With `-snapshotMenus YES`, the menu bar as it stands, every menu's items as titled, one
    /// a line and indented under its menu, written beside the picture as `<path>-menus.txt`:
    /// so what AppKit and SwiftUI add to the menus of their own can be read without the screen.
    @MainActor
    private static func writeMenus(beside url: URL) {
        guard let bar = NSApplication.shared.mainMenu else { return }
        var lines: [String] = []
        func walk(_ menu: NSMenu, depth: Int) {
            // As opening it would: AppKit and SwiftUI fill some menus only then.
            menu.delegate?.menuNeedsUpdate?(menu)
            menu.delegate?.menuWillOpen?(menu)
            menu.update()
            for item in menu.items {
                let title = item.isSeparatorItem ? "---" : item.title
                lines.append(String(repeating: "  ", count: depth) + title + (item.isHidden ? " (hidden)" : ""))
                if let sub = item.submenu { walk(sub, depth: depth + 1) }
            }
        }
        walk(bar, depth: 0)
        let stem = url.deletingPathExtension().lastPathComponent
        let file = url.deletingLastPathComponent().appendingPathComponent("\(stem)-menus.txt")
        try? lines.joined(separator: "\n").appending("\n").write(to: file, atomically: true, encoding: .utf8)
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
        if #available(macOS 26.0, *) { glass(in: view, onto: rep) }
        return rep
    }

    /// Liquid glass draws through the window server, out of a view's own drawing's reach, so the
    /// window's drawing leaves the sidebar and the toolbar's buttons empty. Each glass is drawn
    /// again here where it stands on screen, as the colour it reads as over the window, with its
    /// content over it: the sidebar's lists, a button's icon and words.
    @available(macOS 26.0, *)
    @MainActor
    private static func glass(in view: NSView, onto rep: NSBitmapImageRep) {
        guard let window = view.window, let context = NSGraphicsContext(bitmapImageRep: rep) else { return }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        defer { NSGraphicsContext.restoreGraphicsState() }
        // The bitmap is the frame view's, in points; the glass's frame, laid out by its layer
        // rather than its view, is taken from where the window says it is on screen.
        func placed(_ glass: NSView) -> NSRect {
            let screen = glass.accessibilityFrame()
            guard screen.width > 0 else { return glass.convert(glass.bounds, to: view) }
            return view.convert(window.convertFromScreen(screen), from: nil)
        }
        window.effectiveAppearance.performAsCurrentDrawingAppearance {
            for glass in view.all(NSGlassEffectView.self) where !glass.isHidden && glass.alphaValue > 0 {
                let rect = placed(glass)
                guard rect.width > 0, rect.height > 0 else { continue }
                if glass.frame.height > 60 {
                    // The sidebar: the window's own ground under it, and its lists drawn again.
                    // A pane of glass with no list, as an inspector, the window drew already.
                    let lists = glass.all(NSTableView.self)
                    guard !lists.isEmpty else { continue }
                    NSColor.windowBackgroundColor.setFill()
                    rect.fill()
                    let dark = window.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
                    // What stands in the glass beside its lists, as the member and Settings at
                    // the sidebar's foot: drawn whole first, the lists over it.
                    if let content = glass.contentView,
                        let drawn = content.bitmapImageRepForCachingDisplay(in: content.bounds)
                    {
                        content.cacheDisplay(in: content.bounds, to: drawn)
                        let shown = dark ? vibrant(drawn, dark: true) : drawn
                        shown.draw(
                            in: content.convert(content.bounds, to: view), from: .zero, operation: .sourceOver,
                            fraction: 1, respectFlipped: true, hints: nil)
                    }
                    for list in lists {
                        let at = list.convert(list.visibleRect, to: view)
                        guard let drawn = list.bitmapImageRepForCachingDisplay(in: list.visibleRect) else { continue }
                        list.cacheDisplay(in: list.visibleRect, to: drawn)
                        let shown = dark ? vibrant(drawn, dark: true) : drawn
                        shown.draw(in: at, from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
                    }
                } else if let content = glass.contentView {
                    // A toolbar button: a capsule, and what it says over it.
                    let radius = min(rect.height, rect.width) / 2
                    let shape = NSBezierPath(roundedRect: rect.insetBy(dx: 0.5, dy: 0.5), xRadius: radius, yRadius: radius)
                    NSColor.controlBackgroundColor.setFill()
                    shape.fill()
                    NSColor.separatorColor.setStroke()
                    shape.stroke()
                    guard let drawn = content.bitmapImageRepForCachingDisplay(in: content.bounds) else { continue }
                    content.cacheDisplay(in: content.bounds, to: drawn)
                    let inside = NSRect(
                        x: rect.midX - content.bounds.width / 2, y: rect.midY - content.bounds.height / 2,
                        width: content.bounds.width, height: content.bounds.height)
                    let dark = window.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
                    vibrant(drawn, dark: dark).draw(
                        in: inside, from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
                }
            }
            // The window's own buttons stand over the sidebar's glass, so they are drawn again
            // over what was drawn for it.
            for kind in [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton] {
                guard let button = window.standardWindowButton(kind), !button.isHidden,
                    let drawn = button.bitmapImageRepForCachingDisplay(in: button.bounds)
                else { continue }
                button.cacheDisplay(in: button.bounds, to: drawn)
                drawn.draw(
                    in: button.convert(button.bounds, to: view), from: .zero, operation: .sourceOver, fraction: 1,
                    respectFlipped: true, hints: nil)
            }
        }
    }

    /// Glass's words and symbols as the window server draws them. Drawn by the view alone, out of
    /// the glass's reach, a vibrant label comes out in the other appearance's grey, which the
    /// glass then blends to the label colour the person reads: in the dark every grey darker
    /// than the middle is turned to the dark label colour, in the light every grey lighter than
    /// it to the light one. Every colour, the chosen row's accent and a warning's amber, and
    /// every grey already on the readable side, is left as it is.
    private static func vibrant(_ rep: NSBitmapImageRep, dark: Bool) -> NSBitmapImageRep {
        guard let image = rep.cgImage,
            let context = CGContext(
                data: nil, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4,
                space: CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
            let data = context.data
        else { return rep }
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        let pixels = data.bindMemory(to: UInt8.self, capacity: image.width * image.height * 4)
        for index in 0..<(image.width * image.height) {
            let at = index * 4
            let alpha = Int(pixels[at + 3])
            guard alpha > 0 else { continue }
            let (r, g, b) = (Int(pixels[at]), Int(pixels[at + 1]), Int(pixels[at + 2]))
            guard max(r, g, b) - min(r, g, b) < 24 else { continue }
            // Unpremultiplied, on the unreadable side of the middle: drawn as the label colour.
            let darker = max(r, g, b) * 255 < 128 * alpha
            guard darker == dark else { continue }
            let (grey, blue) = dark ? (0xEC, 0xE8) : (0x4F, 0x4A)
            pixels[at] = UInt8(clamping: grey * alpha / 255)
            pixels[at + 1] = UInt8(clamping: grey * alpha / 255)
            pixels[at + 2] = UInt8(clamping: blue * alpha / 255)
        }
        guard let made = context.makeImage() else { return rep }
        let result = NSBitmapImageRep(cgImage: made)
        result.size = rep.size
        return result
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

