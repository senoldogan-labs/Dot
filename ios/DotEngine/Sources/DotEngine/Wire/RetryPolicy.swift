import Foundation

/// How a request that failed for the network's sake is tried again: how many tries, the wait between them (exponential
/// from `base`, at most `cap`, half of it fixed and half of it a random share so that a phone and a Mac waking together
/// do not step on each other), and the most time all the waits may take together.
public struct RetryPolicy: Sendable, Equatable {
    public var attempts: Int
    public var base: Double
    public var cap: Double
    /// Seconds the waits and the tries may take together; a read that cannot be had in this time is the cache's.
    public var budget: Double

    /// A read: three tries over about ten seconds, then the screen keeps what it has.
    public static let read: RetryPolicy = RetryPolicy(attempts: 3, base: 0.4, cap: 3, budget: 20)
    /// A request that is tried once (a screen that has its own button to try again).
    public static let once: RetryPolicy = RetryPolicy(attempts: 1, base: 0, cap: 0, budget: 0)
    /// What the outbox sends: tried again for as long as the message is wanted, never faster than every half minute.
    public static let delivery: RetryPolicy = RetryPolicy(attempts: Int.max, base: 1, cap: 30, budget: Double.infinity)

    /// The wait after the `failure`-th failure (1 for the first). `jitter` is a number in 0...1 (a random one in use).
    public func wait(afterFailure failure: Int, jitter: Double) -> Duration {
        guard cap > 0 else { return .zero }
        let grown: Double = min(cap, base * pow(2, Double(max(0, failure - 1))))
        let seconds: Double = grown / 2 + grown / 2 * min(1, max(0, jitter))
        return .milliseconds(Int(seconds * 1000))
    }
}
