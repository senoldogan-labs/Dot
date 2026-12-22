import AppIntents
import DotEngine
import Foundation
import os

// MARK: Ask Dot (item 3607)

/// What the intent could not do, in the words the system shows; the words themselves are never repeated.
enum AskDotFailure: Error, CustomLocalizedStringResourceConvertible {
    case askAgain
    case notPaired
    case keychain
    case noStorage
    case notKept

    var localizedStringResource: LocalizedStringResource {
        switch self {
        case .askAgain: LocalizedStringResource("What do you want to ask Dot?", comment: "Ask Dot intent: asks for the words")
        case .notPaired: LocalizedStringResource("Dot Next is not paired with a Mac.", comment: "Take back intent: no pairing")
        case .keychain: LocalizedStringResource("Dot Next could not read its key; open it once and try again.", comment: "Take back intent: the key could not be read")
        case .noStorage: LocalizedStringResource("Dot Next's storage is not there. Reinstall Dot Next.", comment: "Share sheet: the app group is missing")
        case .notKept: LocalizedStringResource("This iPhone could not keep the message. Free some space, then try again.", comment: "Share sheet: writing the message failed")
        }
    }
}

/// Asks Dot in one gesture, without opening the app (item 3607): the words start a new chat on the Mac through
/// the share sheet's keep-and-deliver route (`POST /api/runs`), so offline they wait for the app to adopt under
/// the same key and a refusal for good stays as "Not sent". Spoken words start work on the Mac, so the phone
/// must be unlocked, as for the approval buttons (item 3603).
struct AskDotIntent: AppIntent {
    static let title: LocalizedStringResource = LocalizedStringResource("Ask Dot", comment: "Ask Dot intent: its title")
    static let description: IntentDescription = IntentDescription(
        LocalizedStringResource("Starts a new chat with Dot from your words.", comment: "Ask Dot intent: what it does"))
    static let openAppWhenRun: Bool = false
    static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

    @Parameter(
        title: LocalizedStringResource("Your words", comment: "Ask Dot intent: the words parameter"),
        requestValueDialog: IntentDialog(LocalizedStringResource("What do you want to ask Dot?", comment: "Ask Dot intent: asks for the words")))
    var words: String

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "ask")
        let inbox: ShareInbox? = ShareInbox.inGroup()
        let api: DaemonAPI?
        var pairing: AskDotPairing = .paired
        do {
            api = try AppModel.pairedAPI()
            if api == nil { pairing = .notPaired }
        } catch {
            api = nil
            pairing = .keyUnreadable
        }
        if inbox == nil { pairing = .noStorage }
        let text: String
        switch askDot(words: words, pairing: pairing, delivery: .notTried) {
        case .keepAndSend(let kept): text = kept
        case .askAgain: throw AskDotFailure.askAgain
        case .fail(.notPaired): throw AskDotFailure.notPaired
        case .fail(.keyUnreadable): throw AskDotFailure.keychain
        case .fail(.noStorage), .fail(.paired): throw AskDotFailure.noStorage
        case .sayAsked, .sayKept, .sayRefusedKept: throw AskDotFailure.notKept
        }
        guard let inbox, let api else { throw AskDotFailure.noStorage }
        let kept: SharedSend
        do {
            kept = try inbox.keep(id: newMessageKey(), target: .newChat(agent: nil), text: text, files: [], now: Date().timeIntervalSince1970, pairing: PairingMark(api: api))
        } catch {
            logger.error("an Ask Dot message could not be kept: error=\(String(describing: error), privacy: .public)")
            throw AskDotFailure.notKept
        }
        let delivery: AskDotDelivery
        do {
            delivery = try await deliver(kept, inbox: inbox, api: api, clock: SystemClock(), keepRefused: true) ? .sent : .keptForTheApp
        } catch {
            delivery = keptForTheApp(error) == nil ? .refusedKept : .keptForTheApp
            logger.notice("Ask Dot not sent: key=\(kept.id, privacy: .public) status=\(error.statusCode ?? 0, privacy: .public)")
        }
        logger.info("Ask Dot: key=\(kept.id, privacy: .public) delivery=\(String(describing: delivery), privacy: .public)")
        switch askDot(words: words, pairing: .paired, delivery: delivery) {
        case .sayAsked:
            return .result(dialog: IntentDialog(LocalizedStringResource("Asked Dot.", comment: "Ask Dot intent: sent")))
        case .sayRefusedKept:
            return .result(dialog: IntentDialog(LocalizedStringResource(
                "Dot refused it. It stays in Dot Next as Not sent.", comment: "Ask Dot intent: refused, kept for the app")))
        default:
            return .result(dialog: IntentDialog(LocalizedStringResource(
                "Kept. Dot Next sends it when your Mac is reachable.", comment: "Ask Dot intent: kept for the app")))
        }
    }
}
