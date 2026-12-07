import AppKit
import SwiftUI

struct Entry: Identifiable, Equatable {
    enum Kind { case task, thought, action, failed, done, stopped, error }
    let id = UUID()
    let kind: Kind
    let text: String
}

struct ApprovalRequest: Equatable {
    let id: Int
    let action: String
    let risk: String
}

/// What a sentence heard in live mode means.
enum LiveIntent: Equatable {
    case stopListening, stop, yes, no, task(String), nothing

    private static let stopWords: Set = ["stop", "cancel", "abort", "halt"]
    private static let yesWords: Set = ["yes", "yeah", "yep", "sure", "allow", "ok", "okay"]
    private static let noWords: Set = ["no", "nope", "nah", "deny", "don"]  // "don't" splits into "don", "t"

    static func parse(_ said: String, awaitingAnswer: Bool) -> LiveIntent {
        let words = said.lowercased().components(separatedBy: CharacterSet.letters.inverted).filter { !$0.isEmpty }
        let phrase = words.joined(separator: " ")
        guard let first = words.first else { return .nothing }
        if phrase.contains("stop listening") || phrase.contains("go to sleep") { return .stopListening }
        let short = words.count <= 4
        if stopWords.contains(first) || (short && !stopWords.isDisjoint(with: words)) || phrase.contains("never mind") {
            return .stop
        }
        if awaitingAnswer {
            if short && !noWords.isDisjoint(with: words) { return .no }
            if short && (!yesWords.isDisjoint(with: words) || phrase.contains("go ahead") || phrase.contains("do it")) {
                return .yes
            }
            return .nothing
        }
        return .task(said.trimmingCharacters(in: .whitespacesAndNewlines))
    }
}

/// Everything the floating assistant shows and does. The screen work happens in the engine.
@MainActor
final class AssistantModel: ObservableObject {
    @Published private(set) var expanded = false
    @Published var prompt = ""
    @Published private(set) var entries: [Entry] = []
    @Published private(set) var running = false
    @Published private(set) var dictating = false
    @Published private(set) var live = false
    @Published private(set) var speaking = false
    @Published private(set) var heard = ""  // what live mode is hearing right now
    @Published private(set) var approval: ApprovalRequest?
    @Published var notice: String?
    @Published private(set) var modelName = ""

    var onExpandedChange: ((Bool) -> Void)?
    var onRunStarted: (() -> Void)?
    var onRunEnded: (() -> Void)?

    static let accessibilityNotice =
        "Allow UI Automate under System Settings → Privacy & Security → Accessibility, so it can read and click the screen."

    private let engine = Engine()
    private let listener = SpeechListener()
    private let voice = Voice()
    private var dictationText = ""  // finished sentences while dictating
    private var utterance = ""  // finished sentences in live mode, not yet acted on
    private var utteranceTimer: Timer?
    private var silenceTimer: Timer?
    private var lastRestart = Date.distantPast

    var statusText: String {
        if approval != nil { return "Needs your OK" }
        if running { return "Working…" }
        if live { return speaking ? "Speaking…" : "Live" }
        if dictating { return "Listening…" }
        return modelName
    }

    func start() {
        engine.onEvent = { [weak self] event in self?.handle(event) }
        engine.start()
        listener.onText = { [weak self] text, isFinal in self?.hear(text, isFinal: isFinal) }
        voice.onFinish = { [weak self] in self?.finishedSpeaking() }
    }

    func shutdown() {
        engine.quit()
    }

    func setExpanded(_ value: Bool) {
        guard value != expanded else { return }
        expanded = value
        onExpandedChange?(value)
        if value {
            engine.send(["type": "warm_up"])  // load the model while you type
        }
    }

    // MARK: Tasks

    func runPrompt() {
        let task = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !task.isEmpty, !running else { return }
        if dictating { stopDictation() }
        prompt = ""
        run(task)
    }

    func stop() {
        engine.send(["type": "stop"])
        approval = nil
    }

    func answer(_ allow: Bool) {
        guard let request = approval else { return }
        engine.send(["type": "approval", "id": request.id, "allow": allow])
        approval = nil
    }

    private func run(_ task: String) {
        entries.append(Entry(kind: .task, text: task))
        running = true
        onRunStarted?()
        engine.send(["type": "run", "task": task])
    }

    // MARK: Engine events

    private func handle(_ event: [String: Any]) {
        func text(_ key: String) -> String { event[key] as? String ?? "" }
        switch text("event") {
        case "ready":
            modelName = text("model")
            if event["trusted"] as? Bool == false { notice = Self.accessibilityNotice }
        case "step":
            if !text("thought").isEmpty { entries.append(Entry(kind: .thought, text: text("thought"))) }
        case "action":
            entries.append(Entry(kind: .action, text: text("action")))
        case "failed":
            entries.append(Entry(kind: .failed, text: text("error")))
        case "approval":
            approval = ApprovalRequest(id: event["id"] as? Int ?? 0, action: text("action"), risk: text("risk"))
            setExpanded(true)
            if live { say("Should I \(text("action"))? Say yes or no.") }
        case "done":
            entries.append(Entry(kind: .done, text: text("summary")))
            if live { say(Self.short(text("summary"))) }
        case "stopped":
            entries.append(Entry(kind: .stopped, text: text("reason")))
            if live { say(text("reason")) }
        case "error":
            entries.append(Entry(kind: .error, text: text("message")))
            if live { say(Self.short(text("message"))) }
        case "idle":
            running = false
            approval = nil
            onRunEnded?()
        case "engine_exit":
            running = false
            approval = nil
            onRunEnded?()
            entries.append(Entry(kind: .error, text: "The engine stopped unexpectedly; restarting it. Details are in ~/Library/Logs/UIAutomate/engine.log."))
            if Date().timeIntervalSince(lastRestart) > 5 {  // don't spin if it keeps crashing
                lastRestart = Date()
                engine.start()
            }
        default:
            break
        }
    }

    // MARK: Dictation: speech fills the text box, you check it and press Run

    func toggleDictation() {
        if dictating {
            stopDictation()
            return
        }
        if live { toggleLive() }
        dictationText = prompt.isEmpty ? "" : prompt + " "
        dictating = true
        Task {
            do { try await listener.start() } catch { dictating = false; notice = error.localizedDescription }
        }
    }

    private func stopDictation() {
        dictating = false
        silenceTimer?.invalidate()
        Task { await listener.stop() }
    }

    // MARK: Live mode: say a task, hear the result, say "stop" anytime

    func toggleLive() {
        if live {
            live = false
            heard = ""
            utterance = ""
            utteranceTimer?.invalidate()
            voice.stop()
            Task { await listener.stop() }
            return
        }
        if dictating { stopDictation() }
        live = true
        Task {
            do {
                try await listener.start()
                say("I'm listening.")
            } catch {
                live = false
                notice = error.localizedDescription
            }
        }
    }

    private func hear(_ text: String, isFinal: Bool) {
        if dictating {
            if isFinal { dictationText += text + " " }
            prompt = dictationText + (isFinal ? "" : text)
            // Stop by itself after a pause, leaving the text for you to check.
            silenceTimer?.invalidate()
            silenceTimer = Timer.scheduledTimer(withTimeInterval: 2.5, repeats: false) { [weak self] _ in
                Task { @MainActor in
                    guard let self, self.dictating else { return }
                    self.prompt = self.prompt.trimmingCharacters(in: .whitespaces)
                    self.stopDictation()
                }
            }
            return
        }
        guard live, !speaking else { return }
        if isFinal { utterance += text + " " }
        heard = utterance + (isFinal ? "" : text)
        // A short pause after the last words means the sentence is complete.
        utteranceTimer?.invalidate()
        utteranceTimer = Timer.scheduledTimer(withTimeInterval: isFinal ? 0.8 : 1.6, repeats: false) { [weak self] _ in
            Task { @MainActor in self?.sentenceEnded() }
        }
    }

    private func sentenceEnded() {
        let said = utterance.trimmingCharacters(in: .whitespacesAndNewlines)
        guard live, !said.isEmpty else { return }
        utterance = ""
        heard = ""
        switch LiveIntent.parse(said, awaitingAnswer: approval != nil) {
        case .stopListening:
            toggleLive()
        case .stop:
            if running { stop() }
        case .yes:
            answer(true)
        case .no:
            answer(false)
        case .task(let task):
            if running {
                say("I'm still on the last task. Say stop to cancel it.")
            } else {
                run(task)
            }
        case .nothing:
            if approval != nil { say("Say yes or no.") }
        }
    }

    private func say(_ text: String) {
        speaking = true
        listener.muted = true  // don't hear ourselves
        voice.say(text)
    }

    private func finishedSpeaking() {
        // A short tail so the end of our own voice isn't taken as a command.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
            guard let self, !self.voice.isSpeaking else { return }
            self.listener.muted = false
            self.speaking = false
        }
    }

    private static func short(_ text: String) -> String {
        text.count <= 160 ? text : String(text.prefix(157)) + "…"
    }
}
