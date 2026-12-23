import DotEngine
import SwiftUI
import UIKit
import WebKit
import os

/// A page of the daemon's web app opened inside DotNext, for what has no native page yet outside Settings (the Mac's
/// live screen of Activity, the Agents tab until its wave; Settings opens none, PLAN §26): the page `#<route>` of the
/// paired Mac, signed in with this phone's key. The page is made only once the address proved it holds the key
/// (`/api/proof`, item 2957), as every request of the app with the key waits for; then a script puts the key where the
/// page keeps it (`localStorage["dot.token"]`, api.js) before the page's own scripts run, on the Mac's origin only, and
/// the page proves the daemon again before it sends it. The store is in memory alone, so the key leaves with the page.
/// Only the Mac's own origin loads here; any other address opens in Safari.
struct WebSettingsPage: View {
    /// A page of the web app.
    struct Target: Hashable, Sendable {
        let tab: String
        let title: String

        init(tab: String, title: String) {
            self.tab = tab
            self.title = title
        }

        /// The page's hash route: a settings tab (`vault` → `/settings/vault`) or a page of its own (`/watch`, `/agents`).
        var route: String { tab.hasPrefix("/") ? tab : "/settings/\(tab)" }
    }

    let target: Target
    @Environment(AppModel.self) private var model: AppModel
    @State private var loading: Bool = true
    @State private var problem: String?
    /// How many times the address was asked to prove itself (the page opened, Try again, the page's process died).
    @State private var proofs: Int = 0
    /// How many times the page was loaded after a proof: the web view loads only on a proof that passed.
    @State private var loads: Int = 0
    /// Whether the address proved it holds the key at its latest ask: the web view, which is handed the key, lives only
    /// while it has, and is torn down when a later proof fails.
    @State private var proven: Bool = false

    var body: some View {
        Group {
            if let api = model.settingsAPI {
                ZStack {
                    if proven {
                        DaemonWebView(
                            api: api, route: target.route, reloads: loads, loading: $loading, problem: $problem, reprove: { proofs += 1 })
                            .opacity(problem == nil ? 1 : 0)
                    }
                    if let problem {
                        EmptyState(
                            title: String(localized: "The page did not open", comment: "Web settings page: the load failed"), systemImage: "wifi.exclamationmark",
                            detail: problem, actionTitle: String(localized: "Try again", comment: "Settings: repeats a read or write that failed")
                        ) {
                            self.problem = nil
                            proofs += 1
                        }
                    } else if loading {
                        ProgressView().controlSize(.large).tint(Tone.secondary)
                    }
                }
                .task(id: proofs) { await prove(api) }
            } else {
                EmptyState(
                    title: String(localized: "Not paired with a Mac", comment: "A call that needs the Mac when this phone is not paired"), systemImage: "desktopcomputer",
                    detail: String(localized: "Pair this phone first.", comment: "Web settings page: no Mac to open"), actionTitle: nil, action: {})
            }
        }
        .background(Tone.ground)
        .navigationTitle(target.title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) { WebMark() }
        }
    }

    /// The address proves it holds the key before the page, which is handed the key, is made or loaded again (item
    /// 2957); a proof that fails tears the page down, so no reload hands the key to what answers there now.
    private func prove(_ api: DaemonAPI) async {
        loading = true
        // A proof kept from before is not enough: the page is handed the key, and Try again or a page process that died
        // may follow a name that moved, so each making or loading of the page asks the address afresh.
        await api.connectionBroke()
        do throws(DaemonRequestError) {
            try await api.proveDaemon()
            proven = true
            problem = nil
            loads += 1
        } catch {
            proven = false
            loading = false
            problem = failureWords(settingsFailure(error))
        }
    }
}

/// Where a navigation of the web page may go: the Mac's own origin loads; an http(s) address elsewhere opens in Safari;
/// anything else is blocked (pure, tested).
enum WebNavigation: Equatable {
    case allow
    case openExternally
    case block
}

func decideWebNavigation(url: URL, origin: URL) -> WebNavigation {
    if url.scheme == origin.scheme, url.host()?.lowercased() == origin.host()?.lowercased(), url.port == origin.port { return .allow }
    if url.scheme == "about" { return .allow }
    if url.scheme == "https" || url.scheme == "http" || url.scheme == "mailto" { return .openExternally }
    return .block
}

/// The address of a route of the web app on the Mac (`/settings/vault` → `https://<Mac>/#/settings/vault`).
func webAddress(origin: URL, route: String) -> URL {
    var components: URLComponents = URLComponents(url: origin, resolvingAgainstBaseURL: false) ?? URLComponents()
    components.path = "/"
    components.fragment = route
    return components.url ?? origin
}

/// The script that hands the page this phone's key before its own scripts run: it writes the key only on the Mac's
/// own origin (a page of any other origin gets nothing), as JSON so no character of it is read as script.
func keyScript(origin: URL, key: String) -> String {
    let json: (String) -> String = { text in
        do {
            return String(decoding: try JSONEncoder().encode(text), as: UTF8.self)
        } catch {
            preconditionFailure("a String always encodes as JSON: \(error)")
        }
    }
    let expected: String = origin.absoluteString.hasSuffix("/") ? String(origin.absoluteString.dropLast()) : origin.absoluteString
    return "if (location.origin === \(json(expected))) { try { localStorage.setItem(\"dot.token\", \(json(key))); } catch (e) {} }"
}

struct DaemonWebView: UIViewRepresentable {
    let api: DaemonAPI
    let route: String
    let reloads: Int
    @Binding var loading: Bool
    @Binding var problem: String?
    /// Asks the address to prove itself again, which loads the page again once it has: never a reload without a proof.
    let reprove: @MainActor () -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(origin: api.host.origin, route: route, loading: $loading, problem: $problem, reprove: reprove)
    }

    func makeUIView(context: Context) -> WKWebView {
        let configuration: WKWebViewConfiguration = WKWebViewConfiguration()
        // A store of its own in memory: the key the page keeps lives as long as this page, never in a shared store.
        configuration.websiteDataStore = .nonPersistent()
        configuration.applicationNameForUserAgent = "Mobile/15E148 DotNext"
        configuration.userContentController.addUserScript(
            WKUserScript(source: keyScript(origin: api.host.origin, key: api.key), injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let view: WKWebView = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.isOpaque = false
        view.backgroundColor = .clear
        #if DEBUG
            view.isInspectable = true
        #endif
        context.coordinator.lastReloads = reloads
        view.load(URLRequest(url: webAddress(origin: api.host.origin, route: route)))
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {
        guard reloads != context.coordinator.lastReloads else { return }
        context.coordinator.lastReloads = reloads
        view.load(URLRequest(url: webAddress(origin: api.host.origin, route: route)))
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        let origin: URL
        let route: String
        @Binding var loading: Bool
        @Binding var problem: String?
        let reprove: @MainActor () -> Void
        var lastReloads: Int = 0
        private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "web")

        init(origin: URL, route: String, loading: Binding<Bool>, problem: Binding<String?>, reprove: @escaping @MainActor () -> Void) {
            self.origin = origin
            self.route = route
            self.reprove = reprove
            _loading = loading
            _problem = problem
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction) async -> WKNavigationActionPolicy {
            guard let url: URL = navigationAction.request.url else { return .cancel }
            switch decideWebNavigation(url: url, origin: origin) {
            case .allow: return .allow
            case .openExternally:
                await UIApplication.shared.open(url)
                return .cancel
            case .block:
                logger.warning("web settings navigation blocked scheme=\(url.scheme ?? "", privacy: .public)")
                return .cancel
            }
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            loading = false
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: any Error) { report(error) }
        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: any Error) { report(error) }

        /// The page's process died: the page is loaded again only after the address proved itself again (item 2957).
        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { reprove() }

        func webView(
            _ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures
        ) -> WKWebView? {
            if let url: URL = navigationAction.request.url {
                switch decideWebNavigation(url: url, origin: origin) {
                case .allow: webView.load(navigationAction.request)
                case .openExternally: UIApplication.shared.open(url)
                case .block: break
                }
            }
            return nil
        }

        private func report(_ error: any Error) {
            let nsError: NSError = error as NSError
            if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled { return }
            if nsError.domain == "WebKitErrorDomain" && nsError.code == 102 { return }
            logger.error("web settings load failed domain=\(nsError.domain, privacy: .public) code=\(nsError.code)")
            loading = false
            problem = nsError.localizedDescription
        }
    }
}
