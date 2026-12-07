import AppKit
import ApplicationServices
import Carbon.HIToolbox
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private let model = AssistantModel()
    private var panel: FloatingPanel!
    private var statusItem: NSStatusItem!
    private var hotkey: Hotkey?
    private var permissionCheck: Timer?

    func applicationDidFinishLaunching(_ notification: Notification) {
        panel = FloatingPanel(rootView: AssistantView(model: model))
        model.onExpandedChange = { [weak self] expanded in self?.panel.setExpanded(expanded) }
        model.onRunStarted = { [weak self] in self?.panel.releaseKeyboard() }
        model.onRunEnded = { [weak self] in self?.panel.acceptKeyboard() }
        panel.placeInCorner()
        panel.orderFrontRegardless()

        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        statusItem.button?.image = NSImage(systemSymbolName: "sparkles", accessibilityDescription: "UI Automate")
        let menu = NSMenu()
        menu.addItem(NSMenuItem(title: "Show assistant  ⌃⌥Space", action: #selector(showAssistant), keyEquivalent: ""))
        menu.addItem(.separator())
        menu.addItem(NSMenuItem(title: "Quit UI Automate", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))
        menu.items.first?.target = self
        statusItem.menu = menu

        hotkey = Hotkey(keyCode: kVK_Space, modifiers: controlKey | optionKey) { [weak self] in
            Task { @MainActor in self?.toggleAssistant() }
        }

        checkAccessibility(prompt: true)
        model.start()
    }

    func applicationWillTerminate(_ notification: Notification) {
        model.shutdown()
    }

    @objc private func showAssistant() {
        panel.orderFrontRegardless()
        model.setExpanded(true)
    }

    private func toggleAssistant() {
        if model.expanded {
            model.setExpanded(false)
        } else {
            showAssistant()
        }
    }

    /// Reading and clicking other apps needs Accessibility access. macOS shows its own prompt once;
    /// until it's granted, the panel explains what to switch on, and clears that once it's done.
    private func checkAccessibility(prompt: Bool) {
        let options = ["AXTrustedCheckOptionPrompt": prompt] as CFDictionary
        guard !AXIsProcessTrustedWithOptions(options) else { return }
        model.notice = AssistantModel.accessibilityNotice
        permissionCheck = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] timer in
            Task { @MainActor in
                guard AXIsProcessTrusted() else { return }
                timer.invalidate()
                if self?.model.notice == AssistantModel.accessibilityNotice { self?.model.notice = nil }
            }
        }
    }
}
