import DotEngine
import XCTest

@testable import DotNext

@MainActor
final class LiveRegistrationTests: XCTestCase {
    private func token(_ byte: UInt8) throws -> PhonePushToken {
        try XCTUnwrap(PhonePushToken(Data(repeating: byte, count: 32)))
    }

    func testFailedPostIsRetriedWithoutAnotherTokenAndRotationIsSentOnce() async throws {
        let first = try token(1)
        let rotated = try token(2)
        var posts: [PhonePushToken] = []
        var delays: [Duration] = []
        let registration = LiveRegistration<PhonePushToken>(pause: { delays.append($0) }) { token in
            posts.append(token)
            return posts.count == 1 ? .retry : .accepted
        }
        registration.set(first)
        await registration.work?.value
        registration.set(first)
        registration.retry()
        registration.set(rotated)
        await registration.work?.value
        XCTAssertEqual(posts, [first, first, rotated])
        XCTAssertEqual(delays, [.seconds(1)])
    }

    func testLongOutageDoesNotLatchAndTheDelayIsBounded() async throws {
        var delays: [Duration] = []
        var tries = 0
        let registration = LiveRegistration<PhonePushToken>(pause: { delays.append($0) }) { _ in
            tries += 1
            return tries <= 8 ? .retry : .accepted
        }
        registration.set(try token(1))
        await registration.work?.value
        XCTAssertEqual(tries, 9)
        XCTAssertEqual(delays, [1, 2, 4, 8, 16, 32, 60, 60].map { .seconds($0) })
    }

    func testNetworkReturnWakesTheUnansweredPost() async throws {
        let first = try token(1)
        var posts: [PhonePushToken] = []
        var resting = false
        let registration = LiveRegistration<PhonePushToken>(pause: { _ in
            resting = true
            await LiveRegistration<PhonePushToken>.sleep(for: .seconds(60))
        }) { value in
            posts.append(value)
            return posts.count == 1 ? .retry : .accepted
        }
        defer { registration.stop() }
        registration.set(first)
        await until { resting }
        registration.retry()
        await until { posts.count == 2 }
        XCTAssertEqual(posts, [first, first])
    }

    func testRotationReplacesTheSleepingPostAndStopIgnoresOldUpdates() async throws {
        let first = try token(1)
        let rotated = try token(2)
        var posts: [PhonePushToken] = []
        var resting = false
        let registration = LiveRegistration<PhonePushToken>(pause: { _ in
            resting = true
            await LiveRegistration<PhonePushToken>.sleep(for: .seconds(60))
        }) { value in
            posts.append(value)
            return value == first ? .retry : .accepted
        }
        defer { registration.stop() }
        registration.set(first)
        await until { resting }
        registration.set(rotated)
        await until { posts.count == 2 }
        registration.stop()
        registration.set(first)
        registration.retry()
        await registration.work?.value
        XCTAssertEqual(posts, [first, rotated])
    }

    func testRefusalWaitsForAWakeAndDoesNotSpin() async throws {
        var tries = 0
        let registration = LiveRegistration<PhonePushToken>(pause: { _ in XCTFail("A refusal must not spin") }) { _ in
            tries += 1
            return tries == 1 ? .refused : .accepted
        }
        registration.set(try token(1))
        await registration.work?.value
        XCTAssertEqual(tries, 1)
        registration.retry()
        await registration.work?.value
        XCTAssertEqual(tries, 2)
    }

    func testFailedRotationRetiresBothPossibleTokensButNotANewerCardsToken() async throws {
        let first = try token(1)
        let rotated = try token(2)
        let replacement = try token(3)
        // The rotation failed before storing, its answer was lost after storing, or another card took its place.
        for storedAtEnd in [first, rotated, replacement] {
            var stored: PhonePushToken?
            let history = CardTokenHistory()
            _ = await history.post(first) { stored = first; return .accepted }
            _ = await history.post(rotated) {
                if storedAtEnd == rotated { stored = rotated }
                return .retry
            }
            if storedAtEnd == replacement { stored = replacement }
            var tried: [PhonePushToken] = []
            let end = history.end(previous: nil, post: nil, current: rotated) { value in
                tried.append(value)
                if stored == value { stored = nil }
            }
            await end.value
            XCTAssertEqual(tried, [rotated, first])
            XCTAssertEqual(stored, storedAtEnd == replacement ? replacement : nil)
        }
    }

    func testRetirementWaitsForAnInFlightPostAndDoesNotStartItAgain() async throws {
        let first = try token(1)
        let history = CardTokenHistory()
        let (replies, reply) = AsyncStream<Void>.makeStream()
        var posting = false
        var stored: PhonePushToken?
        var deletes: [PhonePushToken] = []
        let registration = LiveRegistration<PhonePushToken>(pause: { _ in XCTFail("No retry after retirement") }) { value in
            await history.post(value) {
                posting = true
                for await _ in replies { break }
                stored = value
                return .retry
            }
        }
        registration.set(first)
        await until { posting }
        let end = history.end(previous: nil, post: registration.finish(), current: first) { value in
            deletes.append(value)
            if stored == value { stored = nil }
        }
        XCTAssertTrue(deletes.isEmpty)
        reply.yield(())
        reply.finish()
        await end.value
        XCTAssertEqual(deletes, [first])
        XCTAssertNil(stored)
    }

    private func until(_ condition: () -> Bool) async {
        for _ in 0..<10_000 where !condition() { await Task.yield() }
        XCTAssertTrue(condition())
    }
}
