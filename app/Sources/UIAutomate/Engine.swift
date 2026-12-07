import Foundation

/// The Python engine (`python -m ui_automate serve`): it scans the screen, asks the model and clicks.
/// Commands go in as JSON lines on its stdin; events come back as JSON lines on its stdout.
@MainActor
final class Engine {
    var onEvent: (([String: Any]) -> Void)?

    private var process: Process?
    private var input: FileHandle?
    private var buffer = Data()
    private var quitting = false

    func start() {
        let root = Self.engineRoot
        let process = Process()
        process.executableURL = URL(fileURLWithPath: root + "/.venv/bin/python")
        process.arguments = ["-m", "ui_automate", "serve"]
        process.currentDirectoryURL = URL(fileURLWithPath: root)
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONUNBUFFERED"] = "1"
        process.environment = environment

        let stdin = Pipe()
        let stdout = Pipe()
        process.standardInput = stdin
        process.standardOutput = stdout
        process.standardError = Self.logFile() ?? FileHandle.nullDevice
        stdout.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            DispatchQueue.main.async { self?.received(data) }
        }
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { self?.exited() }
        }
        do {
            try process.run()
        } catch {
            onEvent?(["event": "error", "message": "Couldn't start the engine in \(root): \(error.localizedDescription)"])
            return
        }
        self.process = process
        input = stdin.fileHandleForWriting
    }

    func send(_ command: [String: Any]) {
        guard let input, var data = try? JSONSerialization.data(withJSONObject: command) else { return }
        data.append(0x0A)
        try? input.write(contentsOf: data)
    }

    func quit() {
        quitting = true
        try? input?.close()  // the engine exits when its stdin closes
        process?.terminate()
    }

    private func received(_ data: Data) {
        buffer.append(data)
        while let newline = buffer.firstIndex(of: 0x0A) {
            let line = buffer.subdata(in: buffer.startIndex..<newline)
            buffer.removeSubrange(buffer.startIndex...newline)
            if let event = try? JSONSerialization.jsonObject(with: line) as? [String: Any] {
                onEvent?(event)
            }
        }
    }

    private func exited() {
        process = nil
        input = nil
        buffer.removeAll()
        if !quitting {
            onEvent?(["event": "engine_exit"])
        }
    }

    /// The ui_automate project folder, written into Info.plist by build.sh.
    static var engineRoot: String {
        if let root = ProcessInfo.processInfo.environment["UIA_ENGINE_ROOT"] { return root }
        if let root = Bundle.main.object(forInfoDictionaryKey: "UIAEngineRoot") as? String { return root }
        return FileManager.default.currentDirectoryPath
    }

    /// Engine errors and tracebacks go to ~/Library/Logs/UIAutomate/engine.log.
    private static func logFile() -> FileHandle? {
        let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/UIAutomate")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let file = folder.appendingPathComponent("engine.log")
        if !FileManager.default.fileExists(atPath: file.path) {
            FileManager.default.createFile(atPath: file.path, contents: nil)
        }
        let handle = try? FileHandle(forWritingTo: file)
        _ = try? handle?.seekToEnd()
        return handle
    }
}
