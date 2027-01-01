import AVFoundation
import Foundation
import Observation
import UIKit
import os

/// Where the camera stands in "Show Dot" (item 2844): the call screen's camera button opens a capture view, one photo is
/// taken and sent to the Mac, and the camera is off again. One state at a time, so that a second tap, a shutter pressed
/// twice or an answer that comes after the call ended can do nothing.
enum ShowDotPhase: Equatable {
    case closed
    /// The first tap: the system is asking for the camera.
    case asking
    /// The capture view is open and the camera runs.
    case previewing
    /// The shutter was pressed; the photo is not in yet.
    case taking
    /// The photo is on its way to the Mac; the camera is off.
    case sending
}

/// What the system says of the camera.
enum CameraPermission: Equatable {
    case undetermined
    case granted
    case denied
}

/// Why capture stops before the photo is sent: the app left the screen (the background, the lock, a sheet over it), the
/// call ended, the camera was interrupted (another app, Control Center, a call), or the owner closed the view.
enum ShowDotStop: Equatable {
    case leftScreen
    case callEnded
    case interrupted
    case closed
}

/// What the model does next, which it does and the machine never does.
enum ShowDotAction: Equatable {
    case none
    case askPermission
    case startCamera
    case takePhoto
    case stopCamera
    case stopCameraAndSend
    case explainDenied
}

/// The states of "Show Dot" and the way between them, pure: every event says what to do, and an event that does not fit
/// the state does nothing (a tap while the camera is open, an answer of the system's after the call ended).
struct ShowDotMachine: Equatable {
    private(set) var phase: ShowDotPhase = .closed

    /// Whether the camera is on now: the only phases in which capture must be stopped by whatever ends the call.
    var cameraRunning: Bool { phase == .previewing || phase == .taking }

    /// The "Show Dot" button: asks for the camera only when the system has not been asked yet, and never again after it.
    mutating func tap(_ permission: CameraPermission) -> ShowDotAction {
        guard phase == .closed else { return .none }
        switch permission {
        case .undetermined:
            phase = .asking
            return .askPermission
        case .granted:
            phase = .previewing
            return .startCamera
        case .denied:
            return .explainDenied
        }
    }

    /// The answer to the system's question.
    mutating func permissionAnswered(granted: Bool) -> ShowDotAction {
        guard phase == .asking else { return .none }
        if granted {
            phase = .previewing
            return .startCamera
        }
        phase = .closed
        return .explainDenied
    }

    mutating func shutter() -> ShowDotAction {
        guard phase == .previewing else { return .none }
        phase = .taking
        return .takePhoto
    }

    /// The camera gave a photo, or none: either way the camera is off from here, one photo is all it is on for.
    mutating func photoTaken(_ taken: Bool) -> ShowDotAction {
        guard phase == .taking else { return .none }
        phase = taken ? .sending : .closed
        return taken ? .stopCameraAndSend : .stopCamera
    }

    mutating func sent() {
        guard phase == .sending else { return }
        phase = .closed
    }

    /// Whatever stops it: the camera is stopped when it runs, and what waits on the system or the Mac is let go of.
    mutating func stop(_ why: ShowDotStop) -> ShowDotAction {
        guard phase != .closed else { return .none }
        let running: Bool = cameraRunning
        phase = .closed
        return running ? .stopCamera : .none
    }
}

/// "Show Dot" on the call screen (item 2844): the machine above, the camera it drives, and what is said to the owner. It
/// does not live video: one photo, taken when the owner presses the shutter, goes to the Mac through the one upload route
/// of attachments and is named on the Talk socket (`TalkSession.show(photo:)`), where the daemon puts it in the chat and
/// tells the voice. Whatever ends the call, leaves the screen or interrupts the camera stops it (`stop`).
@MainActor
@Observable
final class ShowDot {
    private(set) var phase: ShowDotPhase = .closed
    /// Why nothing was shown (no permission, the camera would not open, the photo did not reach the Mac), said on the
    /// call screen until the next try.
    private(set) var notice: String?

    /// Whether the camera runs, so that the shutter has a picture to take.
    private(set) var ready: Bool = false

    /// The capture view's camera, made as it is first opened: each chat's screen has this ready for a call from its opening on (item
    /// 4479). Its session stays configured for the next time and is stopped between them.
    @ObservationIgnored private(set) lazy var camera: ShowDotCamera = ShowDotCamera()
    /// Takes the photo's JPEG to the Mac and answers whether it got there (`TalkSession.show(photo:)`).
    @ObservationIgnored var deliver: (@MainActor (Data) async -> Bool)?
    @ObservationIgnored private var machine: ShowDotMachine = ShowDotMachine()
    @ObservationIgnored private var observers: [NSObjectProtocol] = []
    @ObservationIgnored private var working: Task<Void, Never>?
    @ObservationIgnored private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "show-dot")

    /// Whether the capture view is on the screen.
    var isCapturing: Bool { phase == .previewing || phase == .taking }

    /// The button's tap.
    func tap() {
        notice = nil
        perform(machine.tap(Self.permission()))
    }

    func shutter() {
        perform(machine.shutter())
    }

    /// The owner's ✕ on the capture view, the call's end, the app leaving the screen: capture stops and nothing is sent.
    func stop(_ why: ShowDotStop) {
        guard machine.phase != .closed else { return }
        working?.cancel()
        working = nil
        perform(machine.stop(why))
        if why == .interrupted {
            notice = String(localized: "The camera closed because something else took it. Tap Show Dot to try again.", comment: "Call screen: the camera was interrupted (another app, a call) while Show Dot was open")
        }
    }

    // MARK: Doing

    /// Does what the machine, which has moved already, says is next, and shows its phase.
    private func perform(_ action: ShowDotAction) {
        defer { phase = machine.phase }
        switch action {
        case .none: break
        case .askPermission:
            working = Task { await ask() }
        case .startCamera:
            working = Task { await start() }
        case .takePhoto:
            working = Task { await take() }
        case .stopCamera, .stopCameraAndSend:
            release()
        case .explainDenied:
            notice = String(localized: "Dot needs the camera to see what you show it. Allow it in Settings › Privacy & Security › Camera.", comment: "Call screen: the camera permission was refused or is off when the owner tapped Show Dot")
        }
    }

    private func ask() async {
        let granted: Bool = await AVCaptureDevice.requestAccess(for: .video)
        guard !Task.isCancelled, machine.phase == .asking else { return }
        perform(machine.permissionAnswered(granted: granted))
    }

    private func start() async {
        guard !Task.isCancelled, machine.phase == .previewing else { return }
        let opened: Bool = await camera.start()
        // Closing the preview already queued a stop. A late start must not stop a newer preview.
        guard !Task.isCancelled, machine.phase == .previewing else { return }
        guard opened else {
            logger.error("show dot could not open the rear camera")
            notice = String(localized: "The camera could not be opened. Try again.", comment: "Call screen: Show Dot could not open the camera")
            perform(machine.stop(.closed))
            return
        }
        ready = true
        listen()
    }

    private func take() async {
        let jpeg: Data? = await camera.takePhoto()
        guard !Task.isCancelled, machine.phase == .taking else { return }
        let action: ShowDotAction = machine.photoTaken(jpeg != nil)
        perform(action)
        guard action == .stopCameraAndSend, let jpeg else {
            notice = String(localized: "The photo could not be taken. Try again.", comment: "Call screen: the camera gave no photo for Show Dot")
            return
        }
        working = Task { await send(jpeg) }
    }

    /// The photo at the size every photo of a message goes at (about 1,600 px), through the same route, then named to the
    /// voice's session.
    private func send(_ jpeg: Data) async {
        let sized: Data? = await Task.detached(priority: .userInitiated) {
            ImageSizing.decoded(jpeg, longest: ImageSizing.upload)?.jpegData(compressionQuality: ImageSizing.quality)
        }.value
        guard !Task.isCancelled, machine.phase == .sending else { return }
        var delivered: Bool = false
        if let sized, let deliver { delivered = await deliver(sized) }
        guard !Task.isCancelled, machine.phase == .sending else { return }
        machine.sent()
        phase = machine.phase
        if !delivered {
            notice = String(localized: "The photo did not reach your Mac. Tap Show Dot to try again.", comment: "Call screen: the photo for Show Dot could not be sent to the Mac")
        }
    }

    /// The camera off, and no longer listened to.
    private func release() {
        ready = false
        camera.stop()
        for observer in observers { NotificationCenter.default.removeObserver(observer) }
        observers = []
    }

    /// An interruption of the camera (another app took it, a call, Control Center) stops it as the audio session's does.
    private func listen() {
        let center: NotificationCenter = NotificationCenter.default
        observers = [
            center.addObserver(forName: AVCaptureSession.wasInterruptedNotification, object: camera.session, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.stop(.interrupted) }
            }
        ]
    }

    private static func permission() -> CameraPermission {
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized: .granted
        case .notDetermined: .undetermined
        case .denied, .restricted: .denied
        @unknown default: .denied
        }
    }
}
