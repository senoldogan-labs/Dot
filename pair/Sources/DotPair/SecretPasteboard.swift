import AppKit

/// A password on the pasteboard: marked as concealed so that clipboard managers keep no copy and as Dot's own so that
/// the engine reads it to no task, kept to this Mac, and taken off after `keptFor` or when the app quits, unless
/// something else was copied meanwhile.
@MainActor
final class SecretPasteboard {
    static let concealed = NSPasteboard.PasteboardType("org.nspasteboard.ConcealedType")
    /// `SAVED_PASSWORD_TYPE` of `src/dotagent/desktop/input.py`.
    static let savedPassword = NSPasteboard.PasteboardType("dev.dotagent.saved-password")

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
        // The marks first: whoever reads the board between two of these lines finds no unmarked password.
        board.setData(Data(), forType: Self.concealed)
        board.setString("1", forType: Self.savedPassword)
        board.setString(secret, forType: .string)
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
