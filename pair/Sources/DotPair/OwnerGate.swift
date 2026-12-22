import AppKit
import LocalAuthentication

/// What stands between a press and a password on the screen: the owner at this Mac.
struct OwnerGate {
    /// Asks for Touch ID or the Mac's password; `false` when the owner closed the question.
    let unlock: @MainActor (_ reason: String) async throws -> Bool
    /// Brings Dot Pair back in front after macOS's question; `false` when it is not there.
    let frontmost: @MainActor () async -> Bool

    static var mac: OwnerGate {
        OwnerGate(
            unlock: { try await askOwner(reason: $0) },
            frontmost: {
                NSApp.activate()
                for _ in 0..<20 where !NSApp.isActive {
                    do { try await Task.sleep(for: .milliseconds(50)) } catch { return false }
                }
                return NSApp.isActive
            }
        )
    }
}

private func askOwner(reason: String) async throws -> Bool {
    do {
        return try await LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason)
    } catch let error as LAError where error.code == .userCancel || error.code == .appCancel
        || error.code == .systemCancel {
        return false
    }
}
