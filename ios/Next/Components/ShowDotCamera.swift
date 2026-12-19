// AVCaptureSession predates Sendable. Its blocking start and stop calls share one serial queue.
@preconcurrency import AVFoundation
import SwiftUI
import os

/// The camera of "Show Dot" (item 2844): the rear camera, one photo as a JPEG, and nothing else. It never takes the app's
/// audio session: Talk's `.playAndRecord` / `.voiceChat` session, with the system's echo cancellation, stays as the call
/// set it (`automaticallyConfiguresApplicationAudioSession` is off, and the session has no audio input at all).
///
/// The session is configured once and runs only between `start` and `stop`; `ShowDot` stops it when the photo is taken
/// and whenever the call ends, the app leaves the screen or the camera is interrupted.
@MainActor
final class ShowDotCamera: NSObject, AVCapturePhotoCaptureDelegate {
    let session: AVCaptureSession = AVCaptureSession()
    private let sessionQueue = DispatchQueue(label: "dev.dotagent.phone.next.camera", qos: .userInitiated)
    private let output: AVCapturePhotoOutput = AVCapturePhotoOutput()
    private var device: AVCaptureDevice?
    private var configured: Bool = false
    private var rotation: AVCaptureDevice.RotationCoordinator?
    private weak var preview: AVCaptureVideoPreviewLayer?
    private var pending: CheckedContinuation<Data?, Never>?
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "show-dot")

    override init() {
        super.init()
        // Before the session has an input: the call's audio session is not the camera's to configure.
        session.automaticallyConfiguresApplicationAudioSession = false
    }

    /// Opens the rear camera and starts the session; `false` when the phone has none or it will not open.
    func start() async -> Bool {
        guard configure() else { return false }
        let session: AVCaptureSession = session
        return await withCheckedContinuation { (done: CheckedContinuation<Bool, Never>) in
            sessionQueue.async {
                if !session.isRunning { session.startRunning() }
                done.resume(returning: session.isRunning)
            }
        }
    }

    /// Stops the session, and lets go of a photo that was being taken: it comes back as none.
    func stop() {
        let session: AVCaptureSession = session
        sessionQueue.async { if session.isRunning { session.stopRunning() } }
        finish(nil)
    }

    /// One photo from the camera as a JPEG, the way up the phone is held; `nil` when none comes.
    func takePhoto() async -> Data? {
        guard pending == nil, session.isRunning else { return nil }
        if let angle: CGFloat = rotation?.videoRotationAngleForHorizonLevelCapture,
            let connection: AVCaptureConnection = output.connection(with: .video), connection.isVideoRotationAngleSupported(angle)
        {
            connection.videoRotationAngle = angle
        }
        let settings: AVCapturePhotoSettings = AVCapturePhotoSettings(format: [AVVideoCodecKey: AVVideoCodecType.jpeg])
        return await withCheckedContinuation { (done: CheckedContinuation<Data?, Never>) in
            pending = done
            output.capturePhoto(with: settings, delegate: self)
        }
    }

    /// The preview layer's rotation follows the way the phone is held, and so does the photo's. The view may come before
    /// the camera is configured, so the coordinator is made when both are there.
    func follow(_ layer: AVCaptureVideoPreviewLayer) {
        preview = layer
        followPreview()
    }

    private func followPreview() {
        guard let device, let preview else { return }
        let coordinator: AVCaptureDevice.RotationCoordinator = AVCaptureDevice.RotationCoordinator(device: device, previewLayer: preview)
        rotation = coordinator
        if let connection: AVCaptureConnection = preview.connection {
            let angle: CGFloat = coordinator.videoRotationAngleForHorizonLevelPreview
            if connection.isVideoRotationAngleSupported(angle) { connection.videoRotationAngle = angle }
        }
    }

    nonisolated func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: (any Error)?) {
        let data: Data? = error == nil ? photo.fileDataRepresentation() : nil
        Task { @MainActor in self.finish(data) }
    }

    private func finish(_ data: Data?) {
        guard let waiting: CheckedContinuation<Data?, Never> = pending else { return }
        pending = nil
        waiting.resume(returning: data)
    }

    /// The rear camera in, the photo output on, once.
    private func configure() -> Bool {
        if configured { return true }
        guard let camera: AVCaptureDevice = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back) else { return false }
        do {
            let input: AVCaptureDeviceInput = try AVCaptureDeviceInput(device: camera)
            session.beginConfiguration()
            defer { session.commitConfiguration() }
            session.sessionPreset = .photo
            guard session.canAddInput(input), session.canAddOutput(output) else { return false }
            session.addInput(input)
            session.addOutput(output)
        } catch {
            logger.error("show dot could not open the rear camera error=\(String(describing: error), privacy: .public)")
            return false
        }
        device = camera
        configured = true
        followPreview()
        return true
    }
}

/// The capture view's picture: the camera's preview layer, filled.
struct ShowDotPreview: UIViewRepresentable {
    let camera: ShowDotCamera

    func makeUIView(context: Context) -> PreviewView {
        let view: PreviewView = PreviewView()
        view.previewLayer.session = camera.session
        view.previewLayer.videoGravity = .resizeAspectFill
        camera.follow(view.previewLayer)
        return view
    }

    func updateUIView(_ view: PreviewView, context: Context) {}

    final class PreviewView: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }

        var previewLayer: AVCaptureVideoPreviewLayer {
            guard let layer = layer as? AVCaptureVideoPreviewLayer else { preconditionFailure("layerClass makes it a preview layer") }
            return layer
        }
    }
}
