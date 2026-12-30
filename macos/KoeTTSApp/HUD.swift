import Cocoa

func waveform(_ heights: [CGFloat]) -> NSImage {
    let image = NSImage(size: NSSize(width: 20, height: 18), flipped: false) { _ in
        NSColor.black.setFill()
        for (index, height) in heights.enumerated() {
            let rect = NSRect(x: 3 + CGFloat(index) * 5.5, y: 9 - height / 2, width: 3, height: height)
            NSBezierPath(roundedRect: rect, xRadius: 1.5, yRadius: 1.5).fill()
        }
        return true
    }
    image.isTemplate = true
    return image
}

final class HUD {
    let panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: false)
    private let label = NSTextField(labelWithString: "")
    private let bars = NSImageView()
    private var dismissal: DispatchWorkItem?

    init() {
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.level = .floating
        panel.ignoresMouseEvents = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient]
        let effect = NSVisualEffectView()
        effect.material = .hudWindow
        effect.state = .active
        effect.wantsLayer = true
        effect.layer?.cornerRadius = 22
        effect.layer?.masksToBounds = true
        panel.contentView = effect
        label.font = .systemFont(ofSize: 14, weight: .medium)
        effect.addSubview(bars)
        effect.addSubview(label)
    }

    func show(_ message: String, speaking: Bool = false, brief: Bool = false) {
        dismissal?.cancel()
        label.stringValue = message
        label.sizeToFit()
        bars.isHidden = !speaking
        bars.frame = NSRect(x: 16, y: 13, width: 20, height: 18)
        bars.image = waveform([6, 18, 12])
        label.setFrameOrigin(NSPoint(x: speaking ? 44 : 20, y: (44 - label.frame.height) / 2))
        let width = label.frame.maxX + 20
        let screen = NSScreen.screens.first { $0.frame.contains(NSEvent.mouseLocation) } ?? NSScreen.main
        guard let frame = screen?.visibleFrame else { return }
        panel.setFrame(NSRect(x: frame.midX - width / 2, y: frame.minY + 40, width: width, height: 44), display: true)
        panel.orderFrontRegardless()
        if brief {
            let work = DispatchWorkItem { [weak self] in self?.panel.orderOut(nil) }
            dismissal = work
            DispatchQueue.main.asyncAfter(deadline: .now() + 2.2, execute: work)
        }
    }
}
