import AppKit
import SwiftUI

/// A borderless window that floats above other apps on every Space without taking focus from them,
/// like Spotlight. It's either the small orb or the open panel.
final class FloatingPanel: NSPanel {
    static let orbSize = NSSize(width: 76, height: 76)
    static let panelSize = NSSize(width: 380, height: 460)

    /// Off while a task runs, so keystrokes reach the app being operated instead of this panel.
    private var acceptsKeyboard = true

    init<Content: View>(rootView: Content) {
        super.init(contentRect: NSRect(origin: .zero, size: Self.orbSize),
                   styleMask: [.nonactivatingPanel, .borderless, .fullSizeContentView],
                   backing: .buffered, defer: false)
        isFloatingPanel = true
        level = .floating
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false  // the SwiftUI views draw their own
        hidesOnDeactivate = false
        isMovableByWindowBackground = true
        let host = FirstClickHostingView(rootView: rootView)
        host.sizingOptions = []  // the window decides the size
        contentView = host
    }

    override var canBecomeKey: Bool { acceptsKeyboard }
    override var canBecomeMain: Bool { false }

    func placeInCorner() {
        guard let visible = NSScreen.main?.visibleFrame else { return }
        setFrameOrigin(NSPoint(x: visible.maxX - frame.width - 24, y: visible.minY + 24))
    }

    /// Grow into the panel or shrink back to the orb, keeping the bottom-right corner in place.
    func setExpanded(_ expanded: Bool) {
        let size = expanded ? Self.panelSize : Self.orbSize
        var target = NSRect(x: frame.maxX - size.width, y: frame.minY, width: size.width, height: size.height)
        if let visible = (screen ?? NSScreen.main)?.visibleFrame {
            target.origin.x = min(max(target.minX, visible.minX + 8), visible.maxX - size.width - 8)
            target.origin.y = min(max(target.minY, visible.minY + 8), visible.maxY - size.height - 8)
        }
        setFrame(target, display: true, animate: true)
        if expanded && acceptsKeyboard {
            makeKey()
        }
    }

    /// While a task runs: give the keyboard back to the app in front.
    func releaseKeyboard() {
        acceptsKeyboard = false
        resignKey()
        NSWorkspace.shared.frontmostApplication?.activate()
    }

    func acceptKeyboard() {
        acceptsKeyboard = true
    }
}

/// Without this, the first click on an unfocused floating window only focuses it.
final class FirstClickHostingView<Content: View>: NSHostingView<Content> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}
