import Foundation
@preconcurrency import UserNotifications

/// iOS can expire the extension as the settings callback arrives. Either path completes the alert once. What goes out wears
/// Dot's face (item 4344), but for an alert whose time ran out.
private final class AlertDelivery: @unchecked Sendable {
    private let lock = NSLock()
    private let original: UNNotificationContent
    private var send: ((UNNotificationContent) -> Void)?

    init(_ original: UNNotificationContent, send: @escaping (UNNotificationContent) -> Void) {
        self.original = original
        self.send = send
    }

    /// The time iOS gives is over: the alert goes as it came.
    func expire() { taken()?(original) }

    func finish(_ preview: PrivateTaskPreview? = nil, enrollment: PreviewEnrollment? = nil) async {
        let plain: UNNotificationContent = await NoticeFace.dressed(original)
        guard let preview, let changed = original.mutableCopy() as? UNMutableNotificationContent else {
            taken()?(plain)
            return
        }
        preview.write(into: changed)
        let shown: UNNotificationContent = await NoticeFace.dressed(changed)
        guard let handler = taken() else { return }
        // Opt-out or re-pairing can win while opening or marking the old envelope. Never display that generation.
        guard let enrollment, PreviewKeyStore.read() == enrollment else {
            handler(plain)
            return
        }
        handler(shown)
    }

    private func taken() -> ((UNNotificationContent) -> Void)? {
        lock.withLock {
            let handler = send
            send = nil
            return handler
        }
    }
}

final class NotificationService: UNNotificationServiceExtension, @unchecked Sendable {
    private let lock = NSLock()
    private var active: AlertDelivery?

    override func didReceive(
        _ request: UNNotificationRequest,
        withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void
    ) {
        let delivery = AlertDelivery(request.content, send: contentHandler)
        lock.withLock { active = delivery }
        let info = request.content.userInfo
        guard let route = info["route"] as? String, let envelope = PrivatePreviewEnvelope(userInfo: info) else {
            Task { await delivery.finish() }
            return
        }
        UNUserNotificationCenter.current().getNotificationSettings { settings in
            let now = Int(Date().timeIntervalSince1970)
            guard settings.showPreviewsSetting == .whenAuthenticated,
                let key = PreviewKeyStore.read(),
                let preview = envelope.opened(enrollment: key, route: route, now: now),
                PreviewKeyStore.accept(envelope, now: now)
            else {
                Task { await delivery.finish() }
                return
            }
            Task { await delivery.finish(preview, enrollment: key) }
        }
    }

    override func serviceExtensionTimeWillExpire() {
        lock.withLock { active }?.expire()
    }
}
