import DotEngine
import SwiftUI

/// The Mac's emergency stop as a page last read it (items 3946, 4131 and 4147).
struct FailsafeRead {
    /// Set by a read (`take`) and by the owner's own press, which an answer already on its way must not undo.
    var state: Loadable<FailsafeState> = .loading { didSet { changes += 1 } }
    /// A count of the changes made: an answer counts only while none was made since it was asked for.
    private var changes: Int = 0
    /// One read is on its way at a time, and whatever asks meanwhile is owed one more after it, so that slow answers
    /// under many updates still land.
    private var reading: Bool = false
    private var owed: Bool = false

    /// The number to read under, or `nil` while a read is on its way.
    mutating func ask() -> Int? {
        if reading {
            owed = true
            return nil
        }
        reading = true
        return changes
    }

    /// The answer of the read `number`; a failure leaves what an earlier read said. True when one more read is owed.
    mutating func take(_ read: Loadable<FailsafeState>, asked number: Int) -> Bool {
        if number == changes, read.value != nil || state.value == nil { state = read }
        let again: Bool = owed
        reading = false
        owed = false
        return again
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
    guard let number: Int = read.wrappedValue.ask() else { return }
    Task {
        let state: Loadable<FailsafeState> = await model.read { api throws(DaemonRequestError) in try await api.failsafe() }
        if read.wrappedValue.take(state, asked: number) { readFailsafe(read, on: model) }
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
