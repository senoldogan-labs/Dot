import DotEngine
import SwiftUI

/// The Mac's emergency stop on the phone: while it holds, what holds and how to release it. Settings shows it at its top
/// and the Tasks root in place of Stop everything (item 3905).
struct EverythingStopped: View {
    @Binding var failsafe: Loadable<FailsafeState>
    @Environment(AppModel.self) private var model: AppModel
    @State private var releasing: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        if failsafe.value?.engaged == true {
            VStack(alignment: .leading, spacing: Space.s) {
                Notice(tone: .warn, message: String(localized: "Everything is stopped: no task starts, and schedules wait until you start tasks again.", comment: "Settings: the emergency stop holds"), dismiss: nil)
                Button {
                    Task {
                        releasing = true
                        problem = await setFailsafe($failsafe, on: model) { api throws(DaemonRequestError) in try await api.releaseFailsafe() }
                        releasing = false
                    }
                } label: { AppLabel(String(localized: "Release the stop", comment: "Settings: lets Dot work again after the emergency stop"), systemImage: "play.circle", textStyle: .body) }
                .buttonStyle(SecondaryButtonStyle())
                .disabled(releasing)
            }
        }
        if let problem { StopProblem(failure: problem) }
    }
}

/// Stop everything (item 3905): asks once, then the Mac stops every task and starts none until the stop is released.
/// It goes to the Mac at once or says that it could not: a stop kept for later would stop other work than the owner saw.
struct StopEverythingButton: View {
    @Binding var failsafe: Loadable<FailsafeState>
    @Environment(AppModel.self) private var model: AppModel
    @State private var asks: Bool = false
    @State private var stopping: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.s) {
            Button { asks = true } label: {
                AppLabel(String(localized: "Stop everything", comment: "Tasks: the button that stops every task at work"), systemImage: "stop.circle", textStyle: .body)
            }
            .buttonStyle(DestructiveButtonStyle())
            .disabled(stopping)
            .accessibilityIdentifier("home.tasks.stopEverything")
            .confirmationDialog(
                String(localized: "Stop everything?", comment: "Confirmation of stopping every task at work"),
                isPresented: $asks, titleVisibility: .visible
            ) {
                Button(String(localized: "Stop everything", comment: "Tasks: the button that stops every task at work"), role: .destructive) {
                    Task {
                        stopping = true
                        problem = await setFailsafe($failsafe, on: model) { api throws(DaemonRequestError) in try await api.engageFailsafe() }
                        stopping = false
                    }
                }
            } message: {
                Text(String(
                    localized: "Every task stops now. No task or schedule starts until you release the stop.",
                    comment: "Confirmation of stopping every task at work: what happens"))
            }
            if let problem { StopProblem(failure: problem) }
        }
    }
}

private struct StopProblem: View {
    let failure: SettingsFailure

    var body: some View {
        FailureBanner(failure: failure, macPlace: String(localized: "Settings › System", comment: "Where on the Mac: the System page"), retry: nil)
    }
}

/// Engages or releases the stop and keeps what the Mac answers; what went wrong, when something did.
@MainActor private func setFailsafe(
    _ failsafe: Binding<Loadable<FailsafeState>>, on model: AppModel,
    call: @escaping @Sendable (DaemonAPI) async throws(DaemonRequestError) -> FailsafeState
) async -> SettingsFailure? {
    switch await model.write(call) {
    case .success(let state):
        failsafe.wrappedValue = .loaded(state)
        return nil
    case .failure(let box): return box.failure
    }
}
