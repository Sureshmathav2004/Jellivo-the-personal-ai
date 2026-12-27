import SwiftUI

struct RemoteView: View {
    @Environment(Link.self) private var link
    @Environment(\.verticalSizeClass) private var height
    @State private var typed = ""
    @State private var rightClick = false
    @State private var keyboardToLaptop = false
    @State private var settings = false
    @FocusState private var typing: Bool

    var body: some View {
        let wide = height == .compact
        let layout = wide ? AnyLayout(HStackLayout(spacing: 0)) : AnyLayout(VStackLayout(spacing: 0))
        layout {
            VStack(spacing: 0) {
                if !wide { top }
                LaptopScreen(rightClick: $rightClick)
                    .aspectRatio(link.picture.map { $0.size.width / $0.size.height } ?? 16 / 9, contentMode: .fit)
                keys
            }
            VStack(spacing: 0) {
                if wide { top }
                conversation
                questions
                bottom
            }
            .frame(maxWidth: wide ? 300 : .infinity)
        }
        .background(Color.night.ignoresSafeArea())
        .sheet(isPresented: $settings) { SettingsView() }
    }

    private var top: some View {
        HStack {
            Text(link.status).foregroundStyle(Color.dim).lineLimit(2).frame(maxWidth: .infinity, alignment: .leading)
            Button { link.send(["t": "eyes", "on": !link.seesScreen]) } label: {
                Image(systemName: link.seesScreen ? "eye" : "eye.slash").frame(width: 44, height: 44)
            }
            .accessibilityLabel(link.seesScreen ? "The AI sees your screen. Hide it" : "Your screen is hidden from the AI. Show it")
            Button { settings = true } label: { Image(systemName: "gearshape").frame(width: 44, height: 44) }
                .accessibilityLabel("Settings")
        }
        .padding(.leading, 16).padding(.trailing, 6)
    }

    private var keys: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                key("Esc", "esc"); key("Tab", "tab"); key("Switch app", "alt+tab"); key("Start", "win")
                key("Copy", "ctrl+c"); key("Paste", "ctrl+v"); key("⌫", "backspace"); key("Enter", "enter")
                Button("Right-click") { rightClick.toggle() }.buttonStyle(KeyStyle(on: rightClick))
            }
            .padding(.horizontal, 14).padding(.vertical, 8)
        }
    }

    private func key(_ name: String, _ keys: String) -> some View {
        Button(name) { link.send(["t": "keys", "keys": keys]) }.buttonStyle(KeyStyle(on: false))
    }

    private var conversation: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 12) {
                if link.lines.isEmpty {
                    Text("Tap the circle and talk. Tap the picture to click, use two fingers to scroll, pinch to zoom.").foregroundStyle(Color.dim)
                }
                ForEach(link.lines) { line in
                    Text(line.text)
                        .font(line.who == .ai ? .title3 : line.who == .note ? .footnote : .body)
                        .foregroundStyle(line.who == .ai ? Color.white : line.who == .note ? Color.sun : Color.dim)
                        .textSelection(.enabled)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 18).padding(.vertical, 10)
        }
        .defaultScrollAnchor(.bottom)
        .scrollDismissesKeyboard(.interactively)
    }

    private var questions: some View {
        ForEach(link.asks) { ask in
            VStack(alignment: .leading, spacing: 10) {
                Text(ask.title).font(.headline)
                if !ask.detail.isEmpty {
                    ScrollView { Text(ask.detail).font(.footnote.monospaced()).frame(maxWidth: .infinity, alignment: .leading) }
                        .frame(maxHeight: 120).fixedSize(horizontal: false, vertical: true)
                }
                HStack {
                    Button { link.answer(ask, allow: false) } label: { Text("Don’t").frame(maxWidth: .infinity, minHeight: 32) }
                        .buttonStyle(.bordered).tint(.night)
                    Button { link.answer(ask, allow: true) } label: { Text("Allow").foregroundStyle(.white).frame(maxWidth: .infinity, minHeight: 32) }
                        .buttonStyle(.borderedProminent).tint(.night)
                }
            }
            .foregroundStyle(Color.night)
            .padding(14).background(.white, in: .rect(cornerRadius: 14)).padding(.horizontal, 14).padding(.bottom, 8)
        }
    }

    private var bottom: some View {
        VStack(spacing: 10) {
            if !typing {
                Button { link.talking ? link.stopTalking() : link.startTalking() } label: { Orb(on: link.talking, level: link.level) }
                    .buttonStyle(.plain)
                    .disabled(!link.connected)
                    .accessibilityLabel(link.talking ? "Stop talking" : "Start talking")
            }
            HStack(spacing: 8) {
                Button { keyboardToLaptop.toggle() } label: {
                    Image(systemName: keyboardToLaptop ? "keyboard.fill" : "text.bubble").frame(width: 44, height: 44)
                }
                .accessibilityLabel(keyboardToLaptop ? "Typing goes to the laptop. Switch to the AI" : "Typing goes to the AI. Switch to the laptop")
                TextField(keyboardToLaptop ? "Type on the laptop" : "Type a request", text: $typed)
                    .focused($typing)
                    .submitLabel(.send)
                    .padding(.horizontal, 14).frame(minHeight: 44)
                    .background(Color.deep, in: .rect(cornerRadius: 10))
                    .onSubmit {
                        let text = typed
                        typed = ""
                        guard !text.isEmpty else { return }
                        if keyboardToLaptop { link.send(["t": "type", "text": text]); typing = true } else { link.say(text) }
                    }
                Button("Stop") { link.send(["t": "stop"]) }.buttonStyle(KeyStyle(on: false))
            }
        }
        .padding(.horizontal, 12).padding(.bottom, 10)
    }
}

struct KeyStyle: ButtonStyle {
    let on: Bool
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.subheadline).padding(.horizontal, 13).frame(minHeight: 40)
            .foregroundStyle(on ? Color.night : .white)
            .background(on ? Color.sun : configuration.isPressed ? Color.rim : Color.deep, in: .rect(cornerRadius: 10))
    }
}

struct Orb: View {
    let on: Bool
    let level: Float
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        Circle()
            .fill(on ? AnyShapeStyle(LinearGradient(stops: [.init(color: .sun, location: 0.5), .init(color: .ember, location: 0.5)],
                                                    startPoint: .top, endPoint: .bottom)) : AnyShapeStyle(Color.rim))
            .frame(width: 60, height: 60)
            .scaleEffect(1 + CGFloat(min(level * 1.8, 1)) * (still ? 0.1 : 0.4))
            .animation(.linear(duration: 0.08), value: level)
            .frame(width: 88, height: 88)
            .contentShape(.circle)
    }
}

/// The live picture. One finger taps and drags, two fingers scroll, a pinch zooms.
struct LaptopScreen: View {
    @Environment(Link.self) private var link
    @Binding var rightClick: Bool

    var body: some View {
        ZStack {
            Color.black
            TouchScreen(picture: link.picture, pointer: link.pointer, rightClick: rightClick) { message in
                link.send(message)
                if message["t"] as? String == "tap" { rightClick = false }
            }
            if let why = link.noPicture {
                Text(why).padding().frame(maxWidth: .infinity, maxHeight: .infinity).background(.black.opacity(0.75))
            } else if link.picture == nil {
                ProgressView()
            }
        }
        .clipped()
        .accessibilityLabel("Laptop screen")
    }
}
