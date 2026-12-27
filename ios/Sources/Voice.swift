@preconcurrency import AVFoundation

/// Microphone out, speech in, with Apple's echo cancellation so you can interrupt while it talks.
final class Voice: @unchecked Sendable {
    enum Problem: LocalizedError {
        case notAllowed, noMicrophone
        var errorDescription: String? {
            switch self {
            case .notAllowed: "Allow the microphone in Settings > Apps > Personal AI, then try again."
            case .noMicrophone: "The microphone isn’t available right now. Another call may be using it."
            }
        }
    }

    private let speech = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 24_000, channels: 1, interleaved: false)!
    private let wire = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000, channels: 1, interleaved: true)!
    private let queue = DispatchQueue(label: "voice")
    private var engine: AVAudioEngine?
    private var player: AVAudioPlayerNode?
    private var watchers: [NSObjectProtocol] = []

    func start(heard: @escaping @Sendable (Data) -> Void, level: @escaping @Sendable (Float) -> Void,
               ended: @escaping @Sendable () -> Void) async throws {
        guard await AVAudioApplication.requestRecordPermission() else { throw Problem.notAllowed }
        try queue.sync { try self.open(heard: heard, level: level, ended: ended) }
    }

    private func open(heard: @escaping @Sendable (Data) -> Void, level: @escaping @Sendable (Float) -> Void,
                      ended: @escaping @Sendable () -> Void) throws {
        close()
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .voiceChat, options: [.defaultToSpeaker, .allowBluetoothHFP])
        try session.setPreferredIOBufferDuration(0.02)
        try session.setActive(true)

        let engine = AVAudioEngine(), player = AVAudioPlayerNode()
        try engine.inputNode.setVoiceProcessingEnabled(true)
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: speech)

        let input = engine.inputNode.outputFormat(forBus: 0)
        // Voice processing can offer several channels. The first is the cleaned-up voice.
        guard input.sampleRate > 0, input.channelCount > 0,
              let mono = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: input.sampleRate, channels: 1, interleaved: false),
              let converter = AVAudioConverter(from: mono, to: wire) else { throw Problem.noMicrophone }
        let wire = wire
        engine.inputNode.installTap(onBus: 0, bufferSize: AVAudioFrameCount(input.sampleRate / 25), format: input) { buffer, _ in
            guard let source = buffer.floatChannelData, let voice = AVAudioPCMBuffer(pcmFormat: mono, frameCapacity: buffer.frameLength) else { return }
            voice.frameLength = buffer.frameLength
            voice.floatChannelData![0].update(from: source[0], count: Int(buffer.frameLength))
            var peak: Float = 0
            for i in stride(from: 0, to: Int(buffer.frameLength), by: 8) { peak = max(peak, abs(source[0][i])) }
            level(peak)

            let room = AVAudioFrameCount(Double(buffer.frameLength) * 16_000 / mono.sampleRate) + 32
            guard let out = AVAudioPCMBuffer(pcmFormat: wire, frameCapacity: room) else { return }
            nonisolated(unsafe) var given = false
            converter.convert(to: out, error: nil) { _, state in
                state.pointee = given ? .noDataNow : .haveData
                defer { given = true }
                return given ? nil : voice
            }
            guard out.frameLength > 0, let samples = out.int16ChannelData else { return }
            var packet = Data([1])
            packet.append(Data(bytes: samples[0], count: Int(out.frameLength) * 2))
            heard(packet)
        }
        engine.prepare()
        try engine.start()
        player.play()
        self.engine = engine
        self.player = player

        // A phone call takes the microphone. Headphones coming or going change its format: start again.
        let centre = NotificationCenter.default
        watchers = [
            centre.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: nil) { note in
                if note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt == AVAudioSession.InterruptionType.began.rawValue { ended() }
            },
            centre.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil) { [weak self] _ in
                guard let self else { return }
                self.queue.async {
                    guard self.engine != nil else { return }
                    do { try self.open(heard: heard, level: level, ended: ended) } catch { ended() }
                }
            },
        ]
    }

    func play(_ pcm: Data) {
        queue.async { [self] in
            let count = pcm.count / 2
            guard let player, engine?.isRunning == true, count > 0,
                  let buffer = AVAudioPCMBuffer(pcmFormat: speech, frameCapacity: AVAudioFrameCount(count)) else { return }
            buffer.frameLength = AVAudioFrameCount(count)
            let out = buffer.floatChannelData![0]
            pcm.withUnsafeBytes { raw in
                for i in 0..<count { out[i] = Float(Int16(littleEndian: raw.loadUnaligned(fromByteOffset: i * 2, as: Int16.self))) / 32768 }
            }
            player.scheduleBuffer(buffer)
        }
    }

    /// Stop speaking at once: you started talking.
    func hush() {
        queue.async { [self] in
            guard engine?.isRunning == true else { return }
            player?.stop()
            player?.play()
        }
    }

    func stop() {
        queue.async { [self] in
            close()
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    private func close() {
        watchers.forEach(NotificationCenter.default.removeObserver)
        watchers = []
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        engine = nil
        player = nil
    }
}
