import AppKit
import DotEngine
import SwiftUI
import WebKit

/// Called by the desktop shell's main-thread web view callback. The shell still owns
/// its original window, its permission delegates, notifications and the app lifecycle.
@_cdecl("dot_workspace")
@MainActor public func dotWorkspace(
    _ view: UnsafeMutableRawPointer, _ action: UnsafePointer<CChar>, _ base: UnsafePointer<CChar>,
    _ home: UnsafePointer<CChar>, _ language: UnsafePointer<CChar>
) {
    let host = WindowHost.shared
    host.locale = Locale(identifier: String(cString: language))
    let command = String(cString: action)
    switch command {
    case "connect", "open":
        let web = Unmanaged<WKWebView>.fromOpaque(view).takeUnretainedValue()
        let folder = URL(filePath: String(cString: home), directoryHint: .isDirectory)
        host.connect(web, origin: String(cString: base), home: folder)
        if command == "open" {
            web.window?.orderOut(nil)
            host.show()
        }
    case "new":
        host.model?.compose(.dot)
        host.show()
    case "show": host.show()
    case "disconnect": host.disconnect()
    case "language": break
    default: assertionFailure("Unexpected window command")
    }
}

@Observable @MainActor
final class WindowHost: NSObject, NSWindowDelegate {
    static let shared = WindowHost()
    var locale = Locale(identifier: "en")
    private(set) var model: Workspace?
    private(set) var problem: String?
    @ObservationIgnored private weak var web: WKWebView?
    @ObservationIgnored private var window: NSWindow?
    @ObservationIgnored private var connection: Task<Void, Never>?
    @ObservationIgnored private var listener: Task<Void, Never>?

    private var presentFull: @MainActor (String) -> Void {
        { [weak self] path in self?.openFull(path) }
    }

    func connect(_ web: WKWebView, origin: String, home: URL) {
        self.web = web
        problem = nil
        connection?.cancel()
        let previous = listener
        previous?.cancel()
        connection = Task {
            await previous?.value
            guard !Task.isCancelled else { return }
            do {
                let service = try Connection(origin: origin, home: home)
                let engine = try await service.engine()
                guard !Task.isCancelled else { return }
                let session = Workspace(engine: engine, present: presentFull)
                if let model { session.restoreEditor(from: model) }
                session.visible = window?.isVisible == true
                model = session
                listener = Task { await session.listen() }
            } catch {
                problem = error.localizedDescription
            }
        }
    }

    func show() {
        let target = window ?? makeWindow()
        model?.visible = true
        if target.isMiniaturized { target.deminiaturize(nil) }
        target.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    private func makeWindow() -> NSWindow {
        let root = NSHostingController(rootView: WorkspaceRoot(host: self))
        root.sizingOptions = []
        let panel = NSWindow(contentViewController: root)
        panel.styleMask = [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView]
        panel.title = "Dot"
        panel.toolbarStyle = .unified
        panel.setContentSize(NSSize(width: 1120, height: 760))
        panel.minSize = NSSize(width: 680, height: 500)
        panel.center()
        panel.setFrameAutosaveName("DotWorkspace")
        panel.isReleasedWhenClosed = false
        panel.delegate = self
        window = panel
        return panel
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        model?.visible = false
        sender.orderOut(nil)
        return false
    }

    func windowDidMiniaturize(_ notification: Notification) { model?.visible = false }
    func windowDidDeminiaturize(_ notification: Notification) { model?.visible = true }

    func disconnect() {
        connection?.cancel()
        listener?.cancel()
        model?.visible = false
        if window?.isVisible == true {
            window?.orderOut(nil)
            openFull("")
        }
    }

    /// Keep the application session inside its original, restricted web view. The
    /// fragment is a value passed to WebKit, never interpolated into executable code.
    func openFull(_ fragment: String) {
        guard let web, let full = web.window else {
            problem = localized("The full interface is unavailable. Reopen Dot.", in: locale)
            return
        }
        if full.isMiniaturized { full.deminiaturize(nil) }
        full.makeKeyAndOrderFront(nil)
        guard fragment.hasPrefix("#/") else { return }
        Task {
            do {
                _ = try await web.callAsyncJavaScript(
                    "if (!location.hash.startsWith('#token=')) location.hash = route",
                    arguments: ["route": fragment], in: nil, contentWorld: .page)
            } catch {
                model?.notice = error.localizedDescription
            }
        }
    }
}

private struct WorkspaceRoot: View {
    let host: WindowHost

    var body: some View {
        Group {
            if let problem = host.problem {
                ContentUnavailableView {
                    Label("Could not open Dot", systemImage: "exclamationmark.triangle")
                } description: {
                    Text(problem)
                } actions: {
                    Button("Open full interface") { host.openFull("") }
                }
            } else if let model = host.model {
                WorkspaceView(model: model).id(ObjectIdentifier(model))
            } else {
                ProgressView("Opening Dot…").frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .environment(\.locale, host.locale)
    }
}
