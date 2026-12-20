import AppIntents
import DotEngine

// MARK: Take my iPhone back (item 2335)

/// What the intent could not do, in the words Siri or Shortcuts shows.
enum TakeBackFailure: Error, CustomLocalizedStringResourceConvertible {
    case notPaired
    case keychain
    case unreachable

    var localizedStringResource: LocalizedStringResource {
        switch self {
        case .notPaired: LocalizedStringResource("Dot Next is not paired with a Mac.", comment: "Take back intent: no pairing")
        case .keychain: LocalizedStringResource("Dot Next could not read its key; open it once and try again.", comment: "Take back intent: the key could not be read")
        case .unreachable: LocalizedStringResource("Your Mac did not answer; lock the iPhone to take it back.", comment: "Take back intent: the daemon did not answer")
        }
    }
}

/// Ends the hold of the task that uses this iPhone, from Siri, the Action button, Control Center or a Shortcut, with the
/// phone locked or not: it only gives the phone back. No intent hands the phone over, since a task holding the phone
/// could run one (roadmap item 2333).
struct TakePhoneBackIntent: AppIntent {
    static let title: LocalizedStringResource = LocalizedStringResource("Take My Phone Back from Dot", comment: "Intent: its title")
    static let description: IntentDescription = IntentDescription(
        LocalizedStringResource("Ends the hold of the task that uses this phone.", comment: "Intent: what it does"))
    static let openAppWhenRun: Bool = false
    static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let api: DaemonAPI?
        do {
            api = try AppModel.pairedAPI()
        } catch {
            throw TakeBackFailure.keychain
        }
        guard let api else { throw TakeBackFailure.notPaired }
        do {
            _ = try await api.takePhoneBack()
        } catch {
            throw TakeBackFailure.unreachable
        }
        return .result(dialog: IntentDialog(LocalizedStringResource("Your iPhone is yours again.", comment: "Take back intent: done")))
    }
}

struct DotNextShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: TakePhoneBackIntent(),
            phrases: ["Take my phone back from \(.applicationName)"],
            shortTitle: LocalizedStringResource("Take Phone Back", comment: "Shortcut: its short title"),
            systemImageName: "hand.raised")
        // Both phrases ride in the source list (item 3607): there is no AppShortcuts string catalog in this app
        // (the take-back phrase is source-only too, and the string sync leaves the extracted shortcuts out), so
        // the Turkish phrase is a phrase of its own rather than a localization of the English one.
        AppShortcut(
            intent: AskDotIntent(),
            phrases: ["Ask \(.applicationName)", "\(.applicationName)'e sor"],
            shortTitle: LocalizedStringResource("Ask Dot", comment: "Ask Dot intent: its title"),
            systemImageName: "text.bubble")
    }
}
