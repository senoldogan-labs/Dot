import DotEngine
import SwiftUI

/// The Mac's emergency stop as a page last read it (items 3946 and 4131).
struct FailsafeRead {
    /// Set by a read (`take`) and by the owner's own press, which an answer already on its way must not undo.
    var state: Loadable<FailsafeState> = .loading { didSet { asked += 1 } }
    /// A count of the reads asked for and the changes made since: an answer counts only while its own is the newest.
    private(set) var asked: Int = 0

    mutating func ask() -> Int {
        asked += 1
        return asked
    }

    /// The answer of the read `number`. A failure leaves what an earlier read said.
    mutating func take(_ read: Loadable<FailsafeState>, asked number: Int) {
        guard number == asked, read.value != nil || state.value == nil else { return }
        state = read
    }
}

/// What makes a page read the stop again.
struct FailsafeWake: Equatable {
    let working: [String]
    let wake: ActivityWake
    let returns: Int
}

/// Reads the stop in a task of its own (item 3946): a page's own task is cancelled while the system changes the tab.
@MainActor func readFailsafe(_ read: Binding<FailsafeRead>, on model: AppModel) {
    let number: Int = read.wrappedValue.ask()
    Task {
        let state: Loadable<FailsafeState> = await model.read { api throws(DaemonRequestError) in try await api.failsafe() }
        read.wrappedValue.take(state, asked: number)
    }
}

/// The Mac's emergency stop on the phone: while it holds, what holds and how to release it. Chats shows it at its top
/// and Settings at its foot, each in place of Stop everything (items 3905 and 4131).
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
                .accessibilityIdentifier("releaseStop")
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
                AppLabel(String(localized: "Stop everything", comment: "The button that stops every task at work"), systemImage: "stop.circle", textStyle: .body)
            }
            .buttonStyle(DestructiveButtonStyle())
            .disabled(stopping)
            .accessibilityIdentifier("stopEverything")
            .confirmationDialog(
                String(localized: "Stop everything?", comment: "Confirmation of stopping every task at work"),
                isPresented: $asks, titleVisibility: .visible
            ) {
                Button(String(localized: "Stop everything", comment: "The button that stops every task at work"), role: .destructive) {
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
        FailureBanner(failure: failure, retry: nil)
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
