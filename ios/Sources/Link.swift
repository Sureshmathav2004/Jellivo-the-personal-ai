import Observation
import SwiftUI
import UIKit

struct Line: Identifiable, Equatable {
    enum Who { case you, ai, note }
    let id = UUID()
    let who: Who
    var text: String
}

struct Ask: Identifiable, Equatable {
    let id: Int
    let title: String
    let detail: String
}

/// The connection to the laptop, and everything the screens show.
@MainActor @Observable
final class Link {
    static let shared = Link()

    private(set) var address = Pairing.load()
    private(set) var status = "Connecting…"
    private(set) var connected = false
    private(set) var picture: UIImage?
    private(set) var noPicture: String?
    private(set) var pointer = CGPoint(x: -1, y: -1)
    private(set) var lines: [Line] = []
    private(set) var asks: [Ask] = []
    private(set) var seesScreen = true
    private(set) var talking = false
    private(set) var level: Float = 0

    @ObservationIgnored private var socket: URLSessionWebSocketTask?
    @ObservationIgnored private var running: Task<Void, Never>?
    @ObservationIgnored private var open: [String: UUID] = [:]
    @ObservationIgnored private var talkSoon = false
    @ObservationIgnored private var visible = true
    @ObservationIgnored private let voice = Voice()

    // MARK: pairing

    func pair(with link: String) -> Bool {
        guard let new = Pairing(link: link) else { return false }
        new.save()
        address = new
        start()
        return true
    }

    func forgetLaptop() {
        stopTalking()
        running?.cancel()
        running = nil
        socket?.cancel()
        Pairing.erase()
        address = nil
        picture = nil
        lines = []
    }

    // MARK: connection

    func foreground() {
        visible = true
        if running == nil { start() } else { watch() }
    }

    func background() {
        visible = false
        if talking { send(["t": "view", "on": false]) } else {
            running?.cancel()
            running = nil
            socket?.cancel(with: .goingAway, reason: nil)
        }
    }

    private func start() {
        running?.cancel()
        guard let address, let url = address.socket else { return }
        running = Task {
            var wait = 0.5
            while !Task.isCancelled {
                status = "Connecting…"
                let task = URLSession.shared.webSocketTask(with: url)
                task.maximumMessageSize = 8 << 20
                socket = task
                task.resume()
                send(["t": "hello", "token": address.token])
                do {
                    while true {
                        switch try await task.receive() {
                        case .string(let text): handle(text)
                        case .data(let data): await handle(data)
                        @unknown default: break
                        }
                        if connected { wait = 0.5 }
                    }
                } catch {
                    connected = false
                    if Task.isCancelled { return }
                    if task.closeCode.rawValue == 4401 {
                        stopTalking(tell: false)
                        status = "Your laptop disconnected this phone. Scan its code again."
                        return
                    }
                    status = "Can’t reach your laptop. Is it awake, and is Tailscale on?"
                }
                try? await Task.sleep(for: .seconds(wait))
                wait = min(wait * 2, 8)
            }
        }
    }

    func send(_ message: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: message), let text = String(data: data, encoding: .utf8) else { return }
        socket?.send(.string(text)) { _ in }
    }

    private func watch() {
        guard visible, connected else { return }
        let screen = UIApplication.shared.connectedScenes.compactMap { ($0 as? UIWindowScene)?.screen }.first
        let pixels = (screen?.nativeBounds.height ?? 1600) * 0.75 // sharp enough to zoom into
        send(["t": "view", "on": true, "width": Int(min(pixels, 1920))])
    }

    private func handle(_ data: Data) async {
        guard let kind = data.first else { return }
        let body = Data(data.dropFirst())
        if kind == 2 {
            voice.play(body)
        } else if kind == 3 {
            let decoded = await Task.detached(priority: .userInitiated) { UIImage(data: body)?.preparingForDisplay() }.value
            if let decoded { picture = decoded; noPicture = nil }
            send(["t": "seen"]) // ready for the next one
        }
    }

    private func handle(_ text: String) {
        guard let m = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any], let kind = m["t"] as? String else { return }
        switch kind {
        case "welcome":
            connected = true
            status = "Ready"
            asks = []
            seesScreen = m["eyes"] as? Bool ?? true
            if m["has_key"] as? Bool == false { note("Add your AI key on the laptop first, under Settings.") }
            watch()
            if talking { send(["t": "voice", "on": true]) }
            if talkSoon { talkSoon = false; startTalking() }
        case "status":
            let words = ["connecting": "Connecting to the AI…", "ready": "Ready", "listening": "Listening", "asleep": "Resting",
                         "stopped": "Stopped", "offline": "Can’t reach the AI"]
            let state = m["state"] as? String ?? ""
            status = state == "working" ? (m["detail"] as? String ?? "Working") : (words[state] ?? state)
        case "caption":
            caption(m["who"] as? String ?? "ai", (m["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines))
        case "caption_end": open[m["who"] as? String ?? ""] = nil
        case "hush": voice.hush()
        case "eyes": seesScreen = m["on"] as? Bool ?? true
        case "voice_off":
            stopTalking(tell: false)
            note(m["why"] as? String ?? "Voice is off.")
        case "ask":
            guard let id = m["id"] as? Int else { return }
            asks.append(Ask(id: id, title: m["title"] as? String ?? "", detail: m["detail"] as? String ?? ""))
            UINotificationFeedbackGenerator().notificationOccurred(.warning)
        case "ask_done": asks.removeAll { $0.id == m["id"] as? Int }
        case "cursor": pointer = CGPoint(x: m["x"] as? Double ?? -1, y: m["y"] as? Double ?? -1)
        case "screen_off": noPicture = "No picture: \(m["why"] as? String ?? "unknown reason")"
        case "need_key": note("The AI key on the laptop is missing or was refused. Check Settings there.")
        case "error": note(m["text"] as? String ?? "Something went wrong.")
        default: break
        }
    }

    // MARK: conversation

    private func caption(_ who: String, _ text: String) {
        if let id = open[who], let i = lines.firstIndex(where: { $0.id == id }) {
            lines[i].text = text
        } else {
            let line = Line(who: who == "ai" ? .ai : .you, text: text)
            open[who] = line.id
            lines.append(line)
        }
        if lines.count > 80 { lines.removeFirst(lines.count - 80) }
    }

    func note(_ text: String) { lines.append(Line(who: .note, text: text)) }

    func say(_ text: String) {
        lines.append(Line(who: .you, text: text))
        send(["t": "say", "text": text])
    }

    func answer(_ ask: Ask, allow: Bool) { send(["t": "answer", "id": ask.id, "allow": allow]) }

    // MARK: voice

    func talkWhenReady() {
        if connected { startTalking() } else { talkSoon = true }
    }

    func startTalking() {
        guard !talking else { return }
        Task {
            do {
                guard let socket else { return }
                try await voice.start(
                    heard: { packet in socket.send(.data(packet)) { _ in } },
                    level: { [weak self] value in Task { @MainActor in self?.level = value } },
                    ended: { [weak self] in Task { @MainActor in self?.stopTalking() } })
                talking = true
                UIApplication.shared.isIdleTimerDisabled = true
                send(["t": "voice", "on": true])
            } catch {
                note(error.localizedDescription)
            }
        }
    }

    func stopTalking(tell: Bool = true) {
        guard talking else { return }
        talking = false
        level = 0
        voice.stop()
        UIApplication.shared.isIdleTimerDisabled = false
        if tell { send(["t": "voice", "on": false]) }
        if !visible { background() }
    }
}
