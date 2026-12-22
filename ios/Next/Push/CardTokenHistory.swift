import DotEngine

/// Only this card's tokens, held until it ends. An unanswered rotation can mean either the old token or the new one
/// is on the Mac. Deleting by phone or by run instead could take the next card's registration.
@MainActor
final class CardTokenHistory {
    private var possible: [PhonePushToken] = []
    private var ending: Task<Void, Never>?

    private func remember(_ token: PhonePushToken) {
        if possible.last != token, !possible.contains(token) { possible.append(token) }
    }

    func post(_ token: PhonePushToken, _ send: @MainActor () async -> LivePostReply) async -> LivePostReply {
        remember(token)
        return await send()
    }

    func end(
        previous: Task<Void, Never>?, post: Task<Void, Never>?, current: PhonePushToken?,
        forget: @escaping @MainActor (PhonePushToken) async -> Void
    ) -> Task<Void, Never> {
        if let ending { return ending }
        let task = Task {
            await previous?.value
            await post?.value
            if let current { remember(current) }
            for token in possible.reversed() { await forget(token) }
            possible.removeAll()
        }
        ending = task
        return task
    }
}
