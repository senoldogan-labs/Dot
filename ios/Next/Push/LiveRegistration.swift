enum LivePostReply: Equatable { case accepted, retry, refused }

/// Registers the latest ActivityKit value with one Mac. ActivityKit need not emit a value twice, so waiting for the
/// next event after a failed post could leave a card frozen for the rest of its life.
@MainActor
final class LiveRegistration<Value: Equatable & Sendable> {
    private let send: @MainActor (Value) async -> LivePostReply
    private let pause: @MainActor (Duration) async -> Void
    private var wanted: Value?
    private var confirmed: Value?
    private var wakes = 0
    private var stopped = false
    private var timer: Task<Void, Never>?
    private(set) var work: Task<Void, Never>?

    init(pause: @escaping @MainActor (Duration) async -> Void, send: @escaping @MainActor (Value) async -> LivePostReply) {
        self.pause = pause
        self.send = send
    }

    static func sleep(for delay: Duration) async {
        do { try await Task.sleep(for: delay) } catch is CancellationError { return } catch {
            preconditionFailure("Task.sleep throws only CancellationError: \(error)")
        }
    }

    func set(_ value: Value?) {
        guard !stopped, value != wanted else { return }
        wanted = value
        retry()
    }

    func retry() {
        guard !stopped else { return }
        wakes += 1
        timer?.cancel()
        guard work == nil, let wanted, wanted != confirmed else { return }
        work = Task { await run() }
    }

    /// On card retirement, the send already on its way is allowed to answer before its token is removed.
    func finish() -> Task<Void, Never>? {
        stopped = true
        timer?.cancel()
        return work
    }

    /// Unpairing must not wait for an outstanding request.
    @discardableResult
    func stop() -> Task<Void, Never>? {
        let pending = finish()
        pending?.cancel()
        return pending
    }

    private func run() async {
        defer { work = nil }
        var failures = 0
        while !stopped, !Task.isCancelled, let value = wanted, value != confirmed {
            let seen = wakes
            // A request without an answer may have arrived: do not assume the previous value still holds on the Mac.
            confirmed = nil
            let reply = await send(value)
            guard !stopped else { return }
            if reply == .accepted { confirmed = value }
            if seen != wakes || reply == .accepted {
                failures = 0
                continue
            }
            guard reply == .retry else { return }
            let delay = DeviceRegistration.retryDelay(failures: failures)
            let wait = Task { await pause(delay) }
            timer = wait
            await wait.value
            timer = nil
            failures = seen == wakes ? min(failures + 1, 6) : 0
        }
    }
}
