import DotEngine
import SwiftUI

/// The Mac is the authority on whether a restart is pending. A confirmed request does not prove a restart happened.
struct SystemDeferredRestart: View {
    let immediateBusy: Bool
    let refresh: Int
    @Binding var sending: Bool
    let serviceChanged: () async -> Void
    @Environment(AppModel.self) private var model
    @Environment(\.scenePhase) private var phase
    @State private var state: Loadable<RestartWhenIdleView> = .loading
    @State private var confirming = false
    @State private var refusal: SettingsFailure?
    @State private var requestUnconfirmed = false
    @State private var alreadyRequested = false
    @State private var readID = 0
    @State private var readAfterSend = false

    private struct ReadbackKey: Equatable {
        let live: Bool
        let refresh: Int
    }

    private var live: Bool { model.transport == .up && phase == .active }
    private var canRequest: Bool { live && !sending && !immediateBusy && state.value?.waiting == false }
    private var title: String { String(localized: "Restart when idle", comment: "System: ask Dot to restart after its work") }
    private var place: String { String(localized: "Settings › System", comment: "Where on the Mac: the System page") }

    var body: some View {
        Button { confirming = true } label: {
            ListRow(systemImage: "clock.arrow.circlepath", title: title, description: nil, accessory: .none)
        }
        .buttonStyle(RowPressStyle())
        .disabled(!canRequest)
        .accessibilityIdentifier("system.restartWhenIdle")
        .confirmationDialog(
            String(localized: "Restart when idle?", comment: "System: confirm a deferred restart"),
            isPresented: $confirming, titleVisibility: .visible
        ) {
            Button(title, role: .destructive) { Task { await schedule() } }
                .accessibilityIdentifier("system.confirmRestartWhenIdle")
            Button(String(localized: "Cancel", comment: "Cancels the confirmation"), role: .cancel) {}
        } message: {
            Text(String(localized: "Dot will restart when its tasks and background work finish.", comment: "System: what a deferred restart waits for"))
        }
        .task(id: ReadbackKey(live: live, refresh: refresh)) { await read() }

        if state.value?.waiting == true && live {
            let words = alreadyRequested
                ? String(localized: "A restart was already waiting for Dot to be idle.", comment: "System: another request was already waiting; this one scheduled nothing new")
                : String(localized: "A restart is waiting for Dot to be idle.", comment: "System: the Mac says a deferred restart is waiting")
            Notice(tone: .info, message: words, dismiss: nil)
                .accessibilityIdentifier("system.restartWhenIdleWaiting")
        }
        if requestUnconfirmed && state.value?.waiting != true {
            Notice(tone: .warn, message: String(localized: "Dot did not confirm the restart request.", comment: "System: the restart request lost its connection before any answer"), dismiss: nil)
        }
        if let refusal {
            FailureBanner(failure: refusal, macPlace: place, retry: nil)
                .accessibilityIdentifier("system.restartWhenIdleRefused")
        } else if case .failed(let failure) = state {
            FailureBanner(failure: failure, macPlace: place, retry: { Task { await read() } })
                .accessibilityIdentifier("system.restartWhenIdleReadFailed")
        }
    }

    private func read() async {
        readID += 1
        let id = readID
        confirming = false
        if sending { readAfterSend = true; return }
        state = .loading
        guard live else { return }
        let current = await model.read { api throws(DaemonRequestError) in try await api.restartWhenIdleState() }
        guard !Task.isCancelled, id == readID, live else { return }
        state = current
        if current.value?.waiting == false { alreadyRequested = false }
        if current.value?.waiting == true { requestUnconfirmed = false }
    }

    private func schedule() async {
        guard canRequest else { return }
        sending = true
        refusal = nil
        requestUnconfirmed = false
        let answer = await model.write { api throws(DaemonRequestError) in try await api.requestRestartWhenIdle() }
        sending = false
        switch answer {
        case .success(let receipt):
            state = .loaded(receipt)
            alreadyRequested = receipt.already
            await serviceChanged()
        case .failure(let box):
            if box.failure == .unreachable { requestUnconfirmed = true }
            else { refusal = plainRefusal(box.failure) }
            // A lost answer may have scheduled the restart. Read its status; never repeat the POST on our own.
            readAfterSend = true
        }
        if readAfterSend {
            readAfterSend = false
            await read()
        }
    }

    private func plainRefusal(_ failure: SettingsFailure) -> SettingsFailure {
        guard case .other(let words) = failure else { return failure }
        if words.hasPrefix("the service is not installed") || words.hasPrefix("Dot was not started the way") {
            return .other(String(localized: "Set up Dot to start automatically on your Mac first.", comment: "System: the Mac refused a deferred restart without a managed Dot service"))
        }
        if words.hasPrefix("Dot could not tell whether it starts again") {
            return .other(String(localized: "Dot could not verify it can restart automatically. It was not stopped.", comment: "System: the Mac could not check that Dot can start again"))
        }
        return failure
    }
}
