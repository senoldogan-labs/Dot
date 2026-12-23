import DotEngine
import LocalAuthentication
import SwiftUI

// MARK: Free mode from the phone (item 2126)

/// Whether the owner's answer to Face ID or the passcode lets the switch go on (pure): a cancel by the owner, the app or
/// the system is no failure to show, every other error is.
func faceIDCancelled(_ error: Error) -> Bool {
    guard let refusal = error as? LAError else { return false }
    return [LAError.Code.userCancel, .appCancel, .systemCancel].contains(refusal.code)
}

/// What switching free mode on from this phone means, said before it is done (item 2126, the owner's word of
/// 2026-11-28): no task asks anything, a payment included; the owner confirms with Face ID or the passcode, and only then
/// the phone sends the switch with `confirmed` (the daemon takes a phone's switch on with it alone, item 2125). The Mac
/// shows a notification. Switching it off is the Rules page's one tap, never this sheet.
struct FreeModeSheet: View {
    let switched: (FreeModeView) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false

    var body: some View {
        NavigationStack {
            SettingsScroll(title: String(localized: "Switch on free mode?", comment: "Free mode sheet: its title")) {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                GroupedSection(
                    header: String(localized: "No task asks you anything but a payment", comment: "Free mode sheet: what free mode means, its header"),
                    footer: String(
                        localized: "It holds in every chat and every mode, from the next step, until you switch it off here, with one tap. Your Mac shows a notification that this phone switched it on.",
                        comment: "Free mode sheet: how long it holds, how it is switched off, and that the Mac is told")
                ) {
                    ListRow(systemImage: "creditcard", title: String(localized: "Every payment still waits for your yes", comment: "Free mode sheet: payments are still asked about (item 2140)"), description: nil, accessory: .none)
                    ListRow(
                        systemImage: "mic",
                        title: String(
                            localized: "A task you started by voice still waits for your tap before it sends, posts, puts live or deletes",
                            comment: "Free mode sheet: a task started by voice still asks before its outward steps (item 2652)"),
                        description: nil, accessory: .none)
                    ListRow(
                        systemImage: "paperplane", title: String(localized: "Sends mail and messages for you", comment: "Free mode sheet: mail and messages go out unasked"), description: nil,
                        accessory: .none)
                    ListRow(
                        systemImage: "globe", title: String(localized: "Posts and puts projects live by itself", comment: "Free mode sheet: posts and releases go out unasked"), description: nil,
                        accessory: .none)
                    ListRow(
                        systemImage: "list.bullet.rectangle", title: String(localized: "Records why it would have asked", comment: "Free mode sheet: each step is recorded"), description: nil,
                        accessory: .none)
                }
                Button(String(localized: "Switch on", comment: "Free mode sheet: confirms with Face ID or the passcode, then switches it on")) { Task { await confirm() } }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(busy)
                    .accessibilityHint(String(localized: "Asks for Face ID or your passcode first.", comment: "Free mode sheet: the switch asks Face ID first"))
                    .accessibilityIdentifier("freeMode.switchOn")
                if busy { ProgressView() }
            }
            .disabled(busy)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits")) { dismiss() }.disabled(busy)
                }
            }
        }
        .presentationDetents([.large])
        .interactiveDismissDisabled(busy)
    }

    private func confirm() async {
        busy = true
        defer { busy = false }
        let context: LAContext = LAContext()
        do {
            _ = try await context.evaluatePolicy(
                .deviceOwnerAuthentication,
                localizedReason: String(localized: "Switch on free mode.", comment: "Face ID prompt: why the free mode switch asks"))
        } catch {
            if !faceIDCancelled(error) { problem = .other(error.localizedDescription) }
            return
        }
        switch await model.write({ api throws(DaemonRequestError) in try await api.switchFreeModeOnConfirmed() }) {
        case .success(let free):
            switched(free)
            dismiss()
        case .failure(let box): problem = box.failure
        }
    }
}
