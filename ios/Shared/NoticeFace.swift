import Foundation
import Intents
import OSLog
import UserNotifications

/// Dot's face on a notification, where iOS puts the picture of who writes (item 4344), with the app's icon small beside it.
/// The words stay as they are: the title stands where a sender's name does.
enum NoticeFace {
    private static let log: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "notice")

    /// `content` as a message of Dot's; as it came when iOS does not take it so, as a notice counts for more than its look.
    static func dressed(_ content: UNNotificationContent) async -> UNNotificationContent {
        guard let url: URL = Bundle.main.url(forResource: "DotNotice", withExtension: "png"), let picture: Data = try? Data(contentsOf: url) else {
            log.error("Dot's face is not in the bundle")
            return content
        }
        let sender: INPerson = INPerson(
            personHandle: INPersonHandle(value: "dot", type: .unknown), nameComponents: nil,
            displayName: title(content, bundle: .main), image: INImage(imageData: picture), contactIdentifier: nil, customIdentifier: "dot")
        // No words of the notice go to the system's store of conversations.
        let intent: INSendMessageIntent = INSendMessageIntent(
            recipients: nil, outgoingMessageType: .outgoingMessageText, content: nil, speakableGroupName: nil,
            conversationIdentifier: "dot", serviceName: nil, sender: sender, attachments: nil)
        do {
            return try content.updating(from: intent)
        } catch {
            log.error("a notice goes without Dot's face error=\(error.localizedDescription, privacy: .public)")
            return content
        }
    }

    /// The title as it is read: a push names a key of the app's strings (`title-loc-key`), whose words are looked up here,
    /// unless the title was written on the phone since.
    static func title(_ content: UNNotificationContent, bundle: Bundle) -> String {
        let alert: [String: Any]? = (content.userInfo["aps"] as? [String: Any])?["alert"] as? [String: Any]
        guard let key: String = alert?["title-loc-key"] as? String, content.title.isEmpty || content.title == key else {
            return content.title.isEmpty ? "Dot" : content.title
        }
        return bundle.localizedString(forKey: key, value: key, table: nil)
    }
}
