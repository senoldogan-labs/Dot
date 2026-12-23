import DotEngine
import Foundation
import UserNotifications

/// The notices of the Mac that stand on the lock screen and in Notification Centre (item 3744): one goes once its chat
/// was read or its step was answered, wherever that was.
enum DeliveredNotices {
    /// What is known of one: its run, and the approval it asks for.
    struct Notice: Equatable, Sendable {
        let id: String
        let run: String?
        let approval: String?
    }

    /// Those of a chat the owner reads: the ones of its runs.
    static func read(_ notices: [Notice], runs: Set<String>) -> [String] {
        notices.filter { $0.run.map(runs.contains) ?? false }.map(\.id)
    }

    /// Those that ask for a step that waits no more.
    static func settled(_ notices: [Notice], waiting: (String) async -> Bool) async -> [String] {
        var settled: [String] = []
        for notice in notices {
            guard let approval: String = notice.approval, await !waiting(approval) else { continue }
            settled.append(notice.id)
        }
        return settled
    }

    static func removeRead(runs: Set<String>) async {
        remove(read(await standing(), runs: runs))
    }

    static func remove(approval: String) async {
        remove(await standing().filter { $0.approval == approval }.map(\.id))
    }

    /// Asks the Mac for each step a notice still offers to answer. One that cannot be read counts as waiting.
    static func removeSettled(api: DaemonAPI) async {
        remove(await settled(await standing()) { approval in
            do throws(DaemonRequestError) {
                let status: String = try await api.approval(approval).status
                return status == "pending" || status == "left"
            } catch {
                return error.statusCode != 404
            }
        })
    }

    /// Nothing of a Mac the phone left stays, nor the count on the app's icon.
    static func forgetMac() {
        let centre: UNUserNotificationCenter = .current()
        centre.removeAllDeliveredNotifications()
        setIconCount(0)
    }

    static func setIconCount(_ count: Int) {
        UNUserNotificationCenter.current().setBadgeCount(count) { error in
            guard let error else { return }
            PhonePush.log.error("the badge could not be set count=\(count, privacy: .public) error=\(error.localizedDescription, privacy: .public)")
        }
    }

    private static func remove(_ ids: [String]) {
        guard !ids.isEmpty else { return }
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: ids)
    }

    private static func standing() async -> [Notice] {
        await UNUserNotificationCenter.current().deliveredNotifications().map { delivered in
            let content: UNNotificationContent = delivered.request.content
            let approval: String? = content.userInfo["approval_id"] as? String
            return Notice(
                id: delivered.request.identifier,
                run: (content.userInfo["route"] as? String).flatMap(PhoneRunLink.run(inRoute:)),
                approval: approval.flatMap { PhonePush.isApprovalId($0) ? $0 : nil })
        }
    }
}
