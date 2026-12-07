@preconcurrency import AVFoundation
import Speech

enum ListenerError: LocalizedError {
    case microphoneDenied
    case unsupportedAudio

    var errorDescription: String? {
        switch self {
        case .microphoneDenied:
            return "Microphone access is off. Turn it on in System Settings → Privacy & Security → Microphone."
        case .unsupportedAudio:
            return "Couldn't set up the microphone for speech recognition."
        }
    }
}

/// Live speech-to-text with Apple's on-device SpeechAnalyzer: nothing leaves the Mac, and the
/// recognition model runs in a system service rather than in this app's memory.
@MainActor
final class SpeechListener {
    /// Called with what's been heard so far: partial text while you speak, then the final text.
    var onText: ((_ text: String, _ isFinal: Bool) -> Void)?
    private(set) var isRunning = false

    private let gate = MicGate()
    private var audioEngine: AVAudioEngine?
    private var analyzer: SpeechAnalyzer?
    private var input: AsyncStream<AnalyzerInput>.Continuation?
    private var results: Task<Void, Never>?

    /// While muted, microphone audio is dropped, so the assistant never hears its own voice.
    var muted: Bool {
        get { gate.muted }
        set { gate.muted = newValue }
    }

    func start() async throws {
        guard !isRunning else { return }
        guard await AVCaptureDevice.requestAccess(for: .audio) else { throw ListenerError.microphoneDenied }

        let transcriber = Self.makeTranscriber(live: true)
        try await Self.installModel(for: transcriber)
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) else {
            throw ListenerError.unsupportedAudio
        }
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        let (stream, input) = AsyncStream<AnalyzerInput>.makeStream()
        try await analyzer.start(inputSequence: stream)

        results = Task { @MainActor [weak self] in
            do {
                for try await result in transcriber.results {
                    self?.onText?(String(result.text.characters), result.isFinal)
                }
            } catch {}
        }

        let audioEngine = AVAudioEngine()
        let mic = audioEngine.inputNode
        let micFormat = mic.outputFormat(forBus: 0)
        guard let converter = AVAudioConverter(from: micFormat, to: format) else { throw ListenerError.unsupportedAudio }
        mic.installTap(onBus: 0, bufferSize: 4096, format: micFormat,
                       block: Self.makeTap(converter: converter, format: format, gate: gate, input: input))
        audioEngine.prepare()
        try audioEngine.start()

        self.audioEngine = audioEngine
        self.analyzer = analyzer
        self.input = input
        isRunning = true
    }

    func stop() async {
        guard isRunning else { return }
        isRunning = false
        audioEngine?.inputNode.removeTap(onBus: 0)
        audioEngine?.stop()
        audioEngine = nil
        input?.finish()
        input = nil
        try? await analyzer?.finalizeAndFinishThroughEndOfInput()  // flush the last words
        analyzer = nil
    }

    /// Transcribes an audio file; used by `UIAutomate --transcribe` to test recognition.
    static func transcribe(file: URL) async throws -> String {
        let transcriber = makeTranscriber(live: false)
        try await installModel(for: transcriber)
        let audio = try AVAudioFile(forReading: file)
        let analyzer = try await SpeechAnalyzer(inputAudioFile: audio, modules: [transcriber], finishAfterFile: true)
        var text = ""
        for try await result in transcriber.results where result.isFinal {
            text += String(result.text.characters)
        }
        _ = analyzer
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private static func makeTranscriber(live: Bool) -> SpeechTranscriber {
        SpeechTranscriber(locale: Locale(identifier: "en-US"),
                          transcriptionOptions: [],
                          reportingOptions: live ? [.volatileResults, .fastResults] : [],
                          attributeOptions: [])
    }

    /// The English model is downloaded by macOS the first time; after that this is instant.
    private static func installModel(for transcriber: SpeechTranscriber) async throws {
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
            try await request.downloadAndInstall()
        }
    }

    /// Runs on the audio thread, so it's built outside the main actor.
    nonisolated private static func makeTap(
        converter: AVAudioConverter,
        format: AVAudioFormat,
        gate: MicGate,
        input: AsyncStream<AnalyzerInput>.Continuation
    ) -> AVAudioNodeTapBlock {
        return { buffer, _ in
            guard !gate.muted, let converted = convert(buffer, with: converter, to: format) else { return }
            input.yield(AnalyzerInput(buffer: converted))
        }
    }

    nonisolated private static func convert(
        _ buffer: AVAudioPCMBuffer, with converter: AVAudioConverter, to format: AVAudioFormat
    ) -> AVAudioPCMBuffer? {
        let ratio = format.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 1
        guard let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { return nil }
        var consumed = false
        var error: NSError?
        converter.convert(to: output, error: &error) { _, status in
            if consumed {
                status.pointee = .noDataNow
                return nil
            }
            consumed = true
            status.pointee = .haveData
            return buffer
        }
        return error == nil && output.frameLength > 0 ? output : nil
    }
}

/// A flag shared with the audio thread.
final class MicGate: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false

    var muted: Bool {
        get { lock.withLock { value } }
        set { lock.withLock { value = newValue } }
    }
}
