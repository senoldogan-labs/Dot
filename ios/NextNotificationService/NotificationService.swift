import Foundation
@preconcurrency import UserNotifications

/// iOS can expire the extension as the settings callback arrives. Either path completes the alert once.
private final class AlertDelivery: @unchecked Sendable {
    private let lock = NSLock()
    private let original: UNNotificationContent
    private var send: ((UNNotificationContent) -> Void)?

    init(_ original: UNNotificationContent, send: @escaping (UNNotificationContent) -> Void) {
        self.original = original
        self.send = send
    }

    func finish(_ preview: PrivateTaskPreview? = nil, enrollment: PreviewEnrollment? = nil) {
        let handler = lock.withLock {
            let handler = send
            send = nil
            return handler
        }
        guard let handler else { return }
        guard let preview, let changed = original.mutableCopy() as? UNMutableNotificationContent else {
            handler(original)
            return
        }
        preview.write(into: changed)
        // Opt-out or re-pairing can win while opening or marking the old envelope. Never display that generation.
        guard let enrollment, PreviewKeyStore.read() == enrollment else {
            handler(original)
            return
        }
        handler(changed)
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
            delivery.finish()
            return
        }
        UNUserNotificationCenter.current().getNotificationSettings { settings in
            let now = Int(Date().timeIntervalSince1970)
            guard settings.showPreviewsSetting == .whenAuthenticated,
                let key = PreviewKeyStore.read(),
                let preview = envelope.opened(enrollment: key, route: route, now: now),
                PreviewKeyStore.accept(envelope, now: now)
            else {
                delivery.finish()
                return
            }
            delivery.finish(preview, enrollment: key)
        }
    }

    override func serviceExtensionTimeWillExpire() {
        lock.withLock { active }?.finish()
    }
}
