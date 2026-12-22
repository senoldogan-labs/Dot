import AppKit

/// A password on the pasteboard: marked as concealed so that clipboard managers keep no copy, kept to this Mac, and
/// taken off after `keptFor` or when the app quits, unless something else was copied meanwhile.
@MainActor
final class SecretPasteboard {
    static let concealed = NSPasteboard.PasteboardType("org.nspasteboard.ConcealedType")

    private let board: NSPasteboard
    private let keptFor: Duration
    /// The pasteboard's count while it holds what was put here.
    private var mine: Int?
    private var clearing: Task<Void, Never>?

    init(board: NSPasteboard, keptFor: Duration) {
        self.board = board
        self.keptFor = keptFor
        NotificationCenter.default.addObserver(
            forName: NSApplication.willTerminateNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.clear() }
        }
    }

    func put(_ secret: String) {
        clearing?.cancel()
        board.prepareForNewContents(with: .currentHostOnly)
        board.setString(secret, forType: .string)
        board.setData(Data(), forType: Self.concealed)
        mine = board.changeCount
        clearing = Task {
            do { try await Task.sleep(for: keptFor) } catch { return }
            clear()
        }
    }

    func clear() {
        guard let held: Int = mine, board.changeCount == held else { return }
        board.clearContents()
        mine = nil
    }
}
