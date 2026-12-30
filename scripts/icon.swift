import Cocoa

for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = size * scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
                                      bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                                      isPlanar: false, colorSpaceName: .deviceRGB,
                                      bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        let unit = CGFloat(pixels) / 32
        NSGraphicsContext.current!.cgContext.scaleBy(x: unit, y: unit)
        NSColor(white: 0.11, alpha: 1).setFill()
        NSBezierPath(roundedRect: NSRect(x: 1, y: 1, width: 30, height: 30),
                     xRadius: 7, yRadius: 7).fill()
        NSColor.white.setFill()
        for (x, height): (CGFloat, CGFloat) in [(10, 6), (16, 18), (22, 12)] {
            let rect = NSRect(x: x - 1.7, y: 16 - height / 2, width: 3.4, height: height)
            NSBezierPath(roundedRect: rect, xRadius: 1.7, yRadius: 1.7).fill()
        }
        NSGraphicsContext.restoreGraphicsState()
        let name = "icon_\(size)x\(size)" + (scale == 2 ? "@2x" : "") + ".png"
        let path = URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent(name)
        try bitmap.representation(using: .png, properties: [:])!.write(to: path)
    }
}
