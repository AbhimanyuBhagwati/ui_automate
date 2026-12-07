import AppKit

// `UIAutomate --transcribe file.wav` checks speech recognition without a microphone.
let arguments = CommandLine.arguments
if let flag = arguments.firstIndex(of: "--transcribe"), flag + 1 < arguments.count {
    let file = URL(fileURLWithPath: arguments[flag + 1])
    Task {
        do {
            print(try await SpeechListener.transcribe(file: file))
            exit(0)
        } catch {
            print("error: \(error)")
            exit(1)
        }
    }
    dispatchMain()
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.accessory)  // no Dock icon: it lives in the floating orb and the menu bar
    app.run()
}
