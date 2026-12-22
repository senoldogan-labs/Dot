import DotEngine
import Foundation
import os

/// What a device post says of Private task previews (item 3725). A post without the key tells the Mac they are off, so
/// while the switch shows on nothing is sent until the key can be had.
enum PreviewClaim: Equatable {
    case off
    case key(Data)
    /// The phone is locked, the link is not HTTPS, or a key removal that failed is still to be tried again.
    case notYet
    /// The unlocked phone could not make or read its key.
    case noKey

    /// `shownOn`: the switch shows on (`PreviewKeyStore.readsOn`). `enrolls`: its key may be renewed. `readable`: the phone
    /// is unlocked, as the key needs. A link that is not HTTPS never carries the key.
    static func of(shownOn: Bool, enrolls: Bool, https: Bool, readable: Bool, key: () -> Data?) -> PreviewClaim {
        guard shownOn else { return .off }
        guard enrolls, https, readable else { return .notYet }
        return key().map(PreviewClaim.key) ?? .noKey
    }
}

/// This phone's registration with the Mac, which also carries the choice of Private task previews. It is posted until
/// the Mac answers: one try at a time, each reading the choice anew, so that the last choice wins.
@MainActor
final class DeviceRegistration {
    /// The place of the last post among this phone's (`x-dot-post-order` on the Mac), kept across launches.
    static let lastOrder: String = "devicePostOrder"

    /// The paired Mac: what to claim now, and one request with its place among this phone's.
    struct Link {
        let claim: @MainActor () -> PreviewClaim
        let send: @MainActor (PhonePushToken, Data?, Int) async throws(DaemonRequestError) -> Void
    }

    private let defaults: UserDefaults
    private let pause: @Sendable (Duration) async throws -> Void
    private var link: Link?
    private var token: PhonePushToken?
    private var posted: PhonePushToken?
    private var choice: Int = 0
    private var wakes: Int = 0
    private var waiting: Task<Void, Never>?
    private(set) var work: Task<Void, Never>?

    init(defaults: UserDefaults, pause: @escaping @Sendable (Duration) async throws -> Void) {
        self.defaults = defaults
        self.pause = pause
    }

    /// Seconds to wait after `failures` earlier tries in a row: 1, 2, 4 and so on, then every minute.
    nonisolated static func retryDelay(failures: Int) -> Duration {
        .seconds(min(60, 1 << min(failures, 6)))
    }

    func connect(_ link: Link) {
        self.link = link
        retry()
    }

    func received(_ token: PhonePushToken) {
        self.token = token
        retry()
    }

    /// The switch changed: the Mac has confirmed nothing of it, whatever was being sent before.
    func choiceChanged() {
        choice += 1
        defaults.set(false, forKey: PreviewKeyStore.confirmed)
        defaults.set(false, forKey: PreviewKeyStore.keyFailed)
        postAgain()
    }

    /// Posts even what the Mac answered before, as on a return to the app.
    func postAgain() {
        posted = nil
        retry()
    }

    /// Tries at once what the Mac has not answered, as when the network returns.
    func retry() {
        wakes += 1
        waiting?.cancel()
        guard work == nil, link != nil, let token, token != posted else { return }
        work = Task { await postUntilAnswered() }
    }

    /// The link is gone. A request already on its way may still arrive; its answer is not taken (item 2187).
    func disconnect() {
        work?.cancel()
        waiting?.cancel()
        work = nil
        link = nil
        posted = nil
        defaults.set(false, forKey: PreviewKeyStore.confirmed)
        defaults.set(false, forKey: PreviewKeyStore.keyFailed)
    }

    private func postUntilAnswered() async {
        var failures: Int = 0
        while !Task.isCancelled, let link, let token, token != posted {
            let seen: Int = wakes
            let again: Bool = await postOnce(link, token)
            if Task.isCancelled { return }
            if seen == wakes && token != posted {
                // A refusal is the Mac's answer: the same request waits for a return to the app or to the network.
                guard again else { break }
                await rest(Self.retryDelay(failures: failures))
            }
            failures = seen == wakes ? failures + 1 : 0
        }
        if !Task.isCancelled { work = nil }
    }

    /// A higher number for each post, so that the Mac refuses one given up here and delivered after a later one. Taken
    /// from the clock, since an app installed anew starts with no last place while the Mac may still know this phone.
    private func nextOrder() -> Int {
        let order: Int = max(defaults.integer(forKey: Self.lastOrder) + 1, Int(Date().timeIntervalSince1970 * 1_000))
        defaults.set(order, forKey: Self.lastOrder)
        return order
    }

    /// One try; `false` when the same request would be refused again.
    private func postOnce(_ link: Link, _ token: PhonePushToken) async -> Bool {
        let asked: Int = choice
        let key: Data?
        switch link.claim() {
        case .off: key = nil
        case .key(let held): key = held
        case .notYet:
            PhonePush.log.warning("Push registration waits for the preview key")
            return true
        case .noKey:
            PhonePush.log.error("Push registration has no preview key: the keychain did not keep one")
            defaults.set(true, forKey: PreviewKeyStore.keyFailed)
            return true
        }
        defaults.set(false, forKey: PreviewKeyStore.keyFailed)
        do throws(DaemonRequestError) {
            try await link.send(token, key, nextOrder())
        } catch {
            PhonePush.log.warning(
                "Push registration failed operation=device token status=\(error.statusCode ?? 0) retry=\(error.isRetryable)")
            guard let kept: Int = error.keptOrder else { return error.isRetryable }
            // The Mac keeps a higher place than this phone knows of: its clock was ahead once, or the app was installed
            // anew. The next try goes past it, or the choice would wait for the clock to catch up.
            defaults.set(max(kept, defaults.integer(forKey: Self.lastOrder)), forKey: Self.lastOrder)
            return true
        }
        if !Task.isCancelled && asked == choice {
            posted = token
            defaults.set(key != nil, forKey: PreviewKeyStore.confirmed)
        }
        return true
    }

    private func rest(_ delay: Duration) async {
        let pause: @Sendable (Duration) async throws -> Void = self.pause
        let timer: Task<Void, Never> = Task {
            do { try await pause(delay) } catch is CancellationError { return } catch {
                preconditionFailure("Task.sleep throws only CancellationError: \(error)")
            }
        }
        waiting = timer
        await timer.value
    }
}
