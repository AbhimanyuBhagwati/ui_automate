import SwiftUI

struct AssistantView: View {
    @ObservedObject var model: AssistantModel

    var body: some View {
        Group {
            if model.expanded {
                PanelView(model: model)
            } else {
                OrbView(model: model)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
    }
}

// MARK: - Orb

struct OrbView: View {
    @ObservedObject var model: AssistantModel
    @State private var breathing = false
    @State private var spinning = false

    var body: some View {
        ZStack {
            Circle().fill(model.tint)
            if model.running {
                Circle()
                    .trim(from: 0, to: 0.28)
                    .stroke(.white.opacity(0.9), style: StrokeStyle(lineWidth: 3, lineCap: .round))
                    .padding(4)
                    .rotationEffect(.degrees(spinning ? 360 : 0))
                    .animation(.linear(duration: 1).repeatForever(autoreverses: false), value: spinning)
                    .onAppear { spinning = true }
                    .onDisappear { spinning = false }
            }
            Image(systemName: model.symbol)
                .font(.system(size: 22, weight: .semibold))
                .foregroundStyle(.white)
        }
        .frame(width: 56, height: 56)
        .scaleEffect(breathing ? 1.05 : 0.96)
        .animation(.easeInOut(duration: model.live ? 0.7 : 2.2).repeatForever(autoreverses: true), value: breathing)
        .shadow(color: .black.opacity(0.25), radius: 5, y: 2)
        .padding(10)
        .contentShape(Circle())
        .gesture(WindowDragGesture())
        .onTapGesture { model.setExpanded(true) }
        .onAppear { breathing = true }
        .help("UI Automate (⌃⌥Space)")
        .accessibilityElement()
        .accessibilityLabel("Open assistant")
        .accessibilityAddTraits(.isButton)
    }
}

extension AssistantModel {
    var tint: Color {
        if approval != nil { return .orange }
        if live { return .green }
        if dictating { return .red }
        return .accentColor
    }

    var symbol: String {
        if approval != nil { return "hand.raised.fill" }
        if running { return "cursorarrow.motionlines" }
        if live { return "waveform" }
        if dictating { return "mic.fill" }
        return "sparkles"
    }
}

// MARK: - Panel

struct PanelView: View {
    @ObservedObject var model: AssistantModel
    @FocusState private var typing: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            if let notice = model.notice {
                NoticeView(text: notice) { model.notice = nil }
            }
            transcript
            if let request = model.approval {
                ApprovalCard(request: request, answer: model.answer)
            }
            if model.live {
                LiveBar(heard: model.heard, speaking: model.speaking)
            }
            inputRow
        }
        .padding(14)
        .frame(width: FloatingPanel.panelSize.width, height: FloatingPanel.panelSize.height)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).strokeBorder(.separator, lineWidth: 0.5))
        .onAppear { typing = true }
    }

    private var header: some View {
        HStack(spacing: 8) {
            Circle().fill(model.tint).frame(width: 9, height: 9).accessibilityHidden(true)
            Text("Assistant").font(.headline)
            Text(model.statusText).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            Spacer()
            Button { model.setExpanded(false) } label: {
                Image(systemName: "chevron.down").frame(width: 22, height: 22)
            }
            .buttonStyle(.borderless)
            .help("Shrink to the orb")
            .accessibilityLabel("Shrink to the orb")
        }
        .contentShape(Rectangle())
        .gesture(WindowDragGesture())
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                if model.entries.isEmpty {
                    Text("Type what you want done, or press the mic and say it.\nTry “Open Finder and go to Downloads”.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.top, 4)
                }
                LazyVStack(alignment: .leading, spacing: 7) {
                    ForEach(model.entries) { entry in
                        EntryRow(entry: entry).id(entry.id)
                    }
                }
            }
            .frame(maxHeight: .infinity)
            .onChange(of: model.entries.count) {
                if let last = model.entries.last {
                    withAnimation { proxy.scrollTo(last.id, anchor: .bottom) }
                }
            }
        }
    }

    private var inputRow: some View {
        HStack(spacing: 8) {
            TextField(model.dictating ? "Listening…" : "Tell me what to do", text: $model.prompt)
                .textFieldStyle(.plain)
                .focused($typing)
                .onSubmit { model.runPrompt() }
                .padding(.horizontal, 10)
                .padding(.vertical, 8)
                .background(RoundedRectangle(cornerRadius: 10).fill(.background.opacity(0.7)))
                .accessibilityLabel("Task")
            RoundButton(symbol: model.dictating ? "mic.fill" : "mic", active: model.dictating, tint: .red,
                        help: model.dictating ? "Stop dictating" : "Speak a prompt") { model.toggleDictation() }
            RoundButton(symbol: "waveform", active: model.live, tint: .green,
                        help: model.live ? "Stop live mode" : "Go live: talk, and it acts") { model.toggleLive() }
            if model.running {
                RoundButton(symbol: "stop.fill", active: true, tint: .red, help: "Stop") { model.stop() }
            } else {
                RoundButton(symbol: "arrow.up", active: !model.prompt.isEmpty, tint: .accentColor, help: "Run") {
                    model.runPrompt()
                }
            }
        }
    }
}

struct RoundButton: View {
    let symbol: String
    let active: Bool
    let tint: Color
    let help: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(active ? .white : .primary)
                .frame(width: 32, height: 32)
                .background(Circle().fill(active ? tint : Color.primary.opacity(0.08)))
        }
        .buttonStyle(.plain)
        .help(help)
        .accessibilityLabel(help)
    }
}

struct EntryRow: View {
    let entry: Entry

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 7) {
            Image(systemName: icon).foregroundStyle(color).frame(width: 16).accessibilityHidden(true)
            Text(entry.text)
                .font(entry.kind == .task ? .body.weight(.medium) : (entry.kind == .thought ? .callout : .body))
                .foregroundStyle(entry.kind == .thought ? .secondary : .primary)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var icon: String {
        switch entry.kind {
        case .task: return "text.bubble"
        case .thought: return "ellipsis"
        case .action: return "cursorarrow.click"
        case .failed: return "xmark.circle"
        case .done: return "checkmark.circle.fill"
        case .stopped: return "stop.circle"
        case .error: return "exclamationmark.triangle"
        }
    }

    private var color: Color {
        switch entry.kind {
        case .task, .action: return .accentColor
        case .thought: return .secondary
        case .failed, .error: return .red
        case .done: return .green
        case .stopped: return .orange
        }
    }
}

struct ApprovalCard: View {
    let request: ApprovalRequest
    let answer: (Bool) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label("Allow this?", systemImage: "hand.raised.fill").font(.headline).foregroundStyle(.orange)
            Text(request.action)
            Text(request.risk).font(.caption).foregroundStyle(.secondary)
            HStack {
                Spacer()
                Button("Don't allow") { answer(false) }
                Button("Allow") { answer(true) }.buttonStyle(.borderedProminent)
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color.orange.opacity(0.12)))
    }
}

struct LiveBar: View {
    let heard: String
    let speaking: Bool
    @State private var pulsing = false

    var body: some View {
        HStack(spacing: 8) {
            HStack(spacing: 3) {
                ForEach(0..<4, id: \.self) { i in
                    Capsule()
                        .fill(Color.green)
                        .frame(width: 3, height: pulsing && !speaking ? CGFloat([14, 20, 10, 16][i]) : 5)
                        .animation(.easeInOut(duration: 0.45).repeatForever().delay(Double(i) * 0.1), value: pulsing)
                }
            }
            .frame(height: 20)
            .accessibilityHidden(true)
            .onAppear { pulsing = true }
            Text(speaking ? "Speaking…" : (heard.isEmpty ? "Listening. Say a task, or “stop”." : heard))
                .font(.callout)
                .foregroundStyle(heard.isEmpty ? .secondary : .primary)
                .lineLimit(2)
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color.green.opacity(0.1)))
    }
}

struct NoticeView: View {
    let text: String
    let dismiss: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 6) {
                Text(text).font(.callout)
                if text == AssistantModel.accessibilityNotice {
                    Button("Open Accessibility settings") {
                        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!)
                    }
                    .buttonStyle(.link)
                }
            }
            Spacer()
            Button(action: dismiss) { Image(systemName: "xmark") }.buttonStyle(.borderless).accessibilityLabel("Dismiss")
        }
        .padding(8)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color.orange.opacity(0.12)))
    }
}
