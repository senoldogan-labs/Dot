import Foundation
import UserNotifications

/// This phone's own notice that something the owner sent is still on it (item 3901): the app was closed or the phone
/// locked before the Mac could be reached, and nothing goes until Dot is opened. It names no words of a message.
enum UnsentNotice {
    static let id: String = "unsent"

    static func show() async {
        let content: UNMutableNotificationContent = UNMutableNotificationContent()
        content.title = String(localized: "Not sent yet", comment: "Unsent notice: a message, answer or stop is still on the phone")
        content.body = String(
            localized: "Something you did has not reached the Mac. Open Dot to send it, or to see why it did not go.",
            comment: "Unsent notice: what sends what waits on the phone")
        content.sound = .default
        // The pairing alone, with no chat to open: a tap opens Dot, which sends what waits.
        content.userInfo = PhonePush.noticeInfo(route: "", key: PhonePush.pairedKey)
        do {
            let dressed: UNNotificationContent = await NoticeFace.dressed(content)
            try await UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: id, content: dressed, trigger: nil))
        } catch {
            PhonePush.log.error("the unsent notice failed error=\(error.localizedDescription, privacy: .public)")
        }
    }

    /// Dot is open again and sends what waits.
    static func clear() {
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [id])
    }
}
