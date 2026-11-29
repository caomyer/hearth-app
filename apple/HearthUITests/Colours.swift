import AppKit

/// What share of an image's pixels are of two kinds of colour: the system's saturated selection
/// blue, and the pale accent ground a chosen row is drawn on (`design/hearth.css`, `--accent-bg`,
/// light and dark).
struct Colours {
    let selectionBlue: Double
    let paleAccent: Double

    init(of image: NSImage) {
        var rect = NSRect(origin: .zero, size: image.size)
        guard let cg = image.cgImage(forProposedRect: &rect, context: nil, hints: nil),
            let context = CGContext(
                data: nil, width: cg.width, height: cg.height, bitsPerComponent: 8, bytesPerRow: cg.width * 4,
                space: CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else {
            selectionBlue = 0
            paleAccent = 0
            return
        }
        context.draw(cg, in: CGRect(x: 0, y: 0, width: cg.width, height: cg.height))
        guard let data = context.data else {
            selectionBlue = 0
            paleAccent = 0
            return
        }
        let pixels = data.bindMemory(to: UInt8.self, capacity: cg.width * cg.height * 4)
        var blue = 0
        var pale = 0
        let total = cg.width * cg.height
        for index in 0..<total {
            let (r, g, b) = (Int(pixels[index * 4]), Int(pixels[index * 4 + 1]), Int(pixels[index * 4 + 2]))
            if b > 180, r < 70, g < 150, b - r > 120 { blue += 1 }
            if Colours.near(r, g, b, 0xEA, 0xEF, 0xFB) || Colours.near(r, g, b, 0x1D, 0x27, 0x42) { pale += 1 }
        }
        selectionBlue = Double(blue) / Double(max(total, 1))
        paleAccent = Double(pale) / Double(max(total, 1))
    }

    private static func near(_ r: Int, _ g: Int, _ b: Int, _ r2: Int, _ g2: Int, _ b2: Int) -> Bool {
        abs(r - r2) <= 8 && abs(g - g2) <= 8 && abs(b - b2) <= 8
    }
}
