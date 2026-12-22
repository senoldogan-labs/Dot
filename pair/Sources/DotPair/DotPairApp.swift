import AppKit
import PairCore
import SwiftUI

/// Dot Pair (item 3137): one floating glass window that pairs a phone with Dot and does what only the Mac can: its
/// grants, and the setups of item 3859. Everything else is done from Dot Next; the work runs in the engine on this Mac.
@main
struct DotPairApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @State private var model: PairModel = PairModel(
        client: EngineClient(home: dotHome(), session: URLSession(configuration: .ephemeral)),
        words: words(languages: Locale.preferredLanguages)
    )

    var body: some Scene {
        Window("Dot", id: "pair") {
            PairPanel(model: model)
                .onAppear { model.start() }
                .containerBackground(.clear, for: .window)
        }
        .windowStyle(.plain)
        .windowResizability(.contentSize)
        .windowBackgroundDragBehavior(.enabled)
        .defaultPosition(.center)
    }
}

/// Closing the window quits the app: it has nothing to do without it.
final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
