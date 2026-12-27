import AppIntents
import SwiftUI

@main
struct PersonalAIApp: App {
    @State private var link = Link.shared
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            Group {
                if link.address == nil { PairView() } else { RemoteView() }
            }
            .environment(link)
            .preferredColorScheme(.dark)
            .tint(.sun)
        }
        .onChange(of: phase) { _, now in
            // The picture stops in the background to save data. A voice conversation carries on.
            switch now {
            case .active: link.foreground()
            case .background: link.background()
            default: break
            }
        }
    }
}

/// "Talk to my laptop" for Siri, Shortcuts and the Action button.
struct TalkIntent: AppIntent {
    static let title: LocalizedStringResource = "Talk to my laptop"
    static let openAppWhenRun = true

    @MainActor func perform() async throws -> some IntentResult {
        Link.shared.talkWhenReady()
        return .result()
    }
}

struct Shortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: TalkIntent(), phrases: ["Talk to my laptop with \(.applicationName)"],
                    shortTitle: "Talk to my laptop", systemImageName: "waveform")
    }
}

extension Color {
    static let night = Color(red: 0.063, green: 0.110, blue: 0.173)
    static let deep = Color(red: 0.102, green: 0.165, blue: 0.243)
    static let rim = Color(red: 0.184, green: 0.263, blue: 0.357)
    static let dim = Color(red: 0.647, green: 0.710, blue: 0.780)
    static let sun = Color(red: 0.965, green: 0.698, blue: 0.420)
    static let ember = Color(red: 0.878, green: 0.408, blue: 0.353)
}
