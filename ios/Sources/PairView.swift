@preconcurrency import AVFoundation
import SwiftUI
import UIKit

struct PairView: View {
    @Environment(Link.self) private var link
    @State private var typed = ""
    @State private var wrong = false
    @State private var cameraAllowed = true

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Connect to your laptop").font(.largeTitle.bold())
            Text("On the laptop, open Settings and choose “Show pairing code”. Tailscale must be on, on both devices.").foregroundStyle(Color.dim)
            Group {
                if cameraAllowed { Scanner(found: pair) } else {
                    Text("Allow the camera in Settings > Apps > Personal AI, or paste the link below.").padding()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color.deep).clipShape(.rect(cornerRadius: 16))
            TextField("Or paste the link", text: $typed)
                .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                .padding(12).background(Color.deep, in: .rect(cornerRadius: 10))
                .onSubmit { pair(typed) }
            if wrong { Text("That isn’t a pairing code from your laptop.").foregroundStyle(Color.sun) }
        }
        .padding(20)
        .background(Color.night.ignoresSafeArea())
        .task { cameraAllowed = await AVCaptureDevice.requestAccess(for: .video) }
    }

    private func pair(_ text: String) { wrong = !link.pair(with: text) }
}

struct SettingsView: View {
    @Environment(Link.self) private var link
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                Section("Laptop") {
                    LabeledContent("Address", value: link.address?.host ?? "None")
                    Button("Disconnect this phone", role: .destructive) { dismiss(); link.forgetLaptop() }
                }
                Section {
                    Text("Say “Talk to my laptop with Personal AI” to Siri, or choose it for the Action button in Settings.")
                }
            }
            .navigationTitle("Settings")
            .toolbar { Button("Done") { dismiss() } }
        }
    }
}

struct Scanner: UIViewRepresentable {
    let found: @MainActor (String) -> Void

    func makeUIView(context: Context) -> ScannerView { ScannerView(found: found) }
    func updateUIView(_ view: ScannerView, context: Context) {}
    static func dismantleUIView(_ view: ScannerView, coordinator: ()) { view.stop() }
}

final class ScannerView: UIView, @preconcurrency AVCaptureMetadataOutputObjectsDelegate {
    override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
    private let session = AVCaptureSession()
    private let queue = DispatchQueue(label: "camera")
    private let found: @MainActor (String) -> Void
    private var last = ""

    init(found: @escaping @MainActor (String) -> Void) {
        self.found = found
        super.init(frame: .zero)
        guard let camera = AVCaptureDevice.default(for: .video), let input = try? AVCaptureDeviceInput(device: camera),
              session.canAddInput(input) else { return }
        session.addInput(input)
        let output = AVCaptureMetadataOutput()
        guard session.canAddOutput(output) else { return }
        session.addOutput(output)
        output.setMetadataObjectsDelegate(self, queue: .main)
        output.metadataObjectTypes = [.qr]
        if let preview = layer as? AVCaptureVideoPreviewLayer {
            preview.session = session
            preview.videoGravity = .resizeAspectFill
        }
        let session = session
        queue.async { session.startRunning() }
    }

    @available(*, unavailable) required init?(coder: NSCoder) { fatalError() }

    func stop() {
        let session = session
        queue.async { session.stopRunning() }
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject], from connection: AVCaptureConnection) {
        guard let text = (objects.first as? AVMetadataMachineReadableCodeObject)?.stringValue, text != last else { return }
        last = text
        found(text)
    }
}
