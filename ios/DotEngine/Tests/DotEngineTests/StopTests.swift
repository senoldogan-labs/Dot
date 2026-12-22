import Foundation
import XCTest

@testable import DotEngine

/// Item 3606: `Supervisor.stop()` cancels and awaits every task it started, so nothing writes to the engine's folder
/// after it returns, and a request that never answers does not hold it open.
final class StopTests: XCTestCase {
    /// Holds the list write inside the store until released.
    private final class Gate: @unchecked Sendable {
        private let condition = NSCondition()
        private let entered: AsyncStream<Void>.Continuation
        private var released = false

        init(_ entered: AsyncStream<Void>.Continuation) { self.entered = entered }

        func beforeWrite(_ file: URL) {
            guard file.lastPathComponent == "list.json" else { return }
            entered.yield(())
            condition.lock()
            while !released { condition.wait() }
            condition.unlock()
        }

        func release() {
            condition.lock()
            released = true
            condition.broadcast()
            condition.unlock()
        }
    }

    private func waitForSignal(_ stream: AsyncStream<Void>) async -> Bool {
        await withTaskGroup(of: Bool.self) { group in
            group.addTask { for await _ in stream { return true }; return false }
            group.addTask { try? await Task.sleep(for: .seconds(5)); return false }
            let first: Bool = await group.next() ?? false
            group.cancelAll()
            return first
        }
    }

    func testStopWaitsForAnInFlightCacheWriteAndNoWriteFollows() async throws {
        let folder: URL = scratchFolder()
        let daemon: FakeDaemon = FakeDaemon(version: "1.0")
        let (entered, enteredContinuation): (AsyncStream<Void>, AsyncStream<Void>.Continuation) = AsyncStream.makeStream(of: Void.self)
        let gate: Gate = Gate(enteredContinuation)
        let clock: ManualClock = ManualClock(at: 1_800_000_000)
        let link: LinkWatcher = LinkWatcher(initial: .up)
        let api: DaemonAPI = daemon.api()
        let cache = SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: { gate.beforeWrite($0) })
        let store: SyncStore = SyncStore(cache: cache, clock: clock)
        let outbox: Outbox = Outbox(
            directory: folder.appending(path: "outbox", directoryHint: .isDirectory), api: api, link: link, clock: clock,
            policy: .delivery, jitter: { 0 }, maySend: { _ in true })
        let supervisor: Supervisor = Supervisor(
            api: api, store: store, outbox: outbox, shares: ShareInbox.under(folder), link: link, clock: clock, jitter: { 0 })
        addTeardownBlock {
            gate.release()
            await supervisor.stop()
            try FileManager.default.removeItem(at: folder)
        }
        await store.daemon(DaemonIdentity(version: "1.0", store: "store_3606"))
        await supervisor.showMoreChats(limit: 50)
        let reached: Bool = await waitForSignal(entered)
        XCTAssertTrue(reached, "the list read reached the cache write")
        let stopper: Task<Void, Never> = Task { await supervisor.stop() }
        var awaiting: Bool = false
        for _ in 0..<1000 {
            if await supervisor.isAwaitingTasks {
                awaiting = true
                break
            }
            await Task.yield()
        }
        gate.release()
        if awaiting { await stopper.value }
        XCTAssertTrue(awaiting, "stop() waited for the read task blocked in its write")
        let listURL: URL = folder.appending(path: "cache/list.json")
        let before: Data = try Data(contentsOf: listURL)
        clock.advance(10)
        await supervisor.showMoreChats(limit: 500)
        await settle()
        XCTAssertEqual(try Data(contentsOf: listURL), before, "no write follows stop()")
        XCTAssertEqual(daemon.count("GET", "/api/threads/view"), 1, "no read starts after stop()")
    }

    func testStopReturnsWhileAStreamRequestNeverAnswers() async throws {
        let folder: URL = scratchFolder()
        let daemon: FakeDaemon = FakeDaemon(version: "1.0")
        daemon.parkRequests(endingIn: ["/api/threads/stream"])
        let rig: Rig = Rig(daemon: daemon, folder: folder)
        addTeardownBlock {
            daemon.releaseParked()
            await rig.supervisor.stop()
            try FileManager.default.removeItem(at: folder)
        }
        await rig.supervisor.start()
        for _ in 0..<500 where daemon.parkedCount != 1 {
            try await Task.sleep(for: .milliseconds(10))
        }
        XCTAssertTrue(daemon.parkedCount == 1, "the list stream request is waiting for an answer")
        let (done, doneContinuation): (AsyncStream<Void>, AsyncStream<Void>.Continuation) = AsyncStream.makeStream(of: Void.self)
        let stopper: Task<Void, Never> = Task {
            await rig.supervisor.stop()
            doneContinuation.yield(())
        }
        let returned: Bool = await waitForSignal(done)
        if !returned { daemon.releaseParked() }
        XCTAssertTrue(returned, "stop() returned while the stream request had no answer: it cancelled the reader")
        if returned { await stopper.value }
    }
}
