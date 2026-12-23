import DotEngine
import SwiftUI
import WebKit
import os

struct ShownPageCard: View {
    let page: ShownPage
    /// Writes the words of a choice the owner tapped on the page (item 658) into the message box; nothing is sent.
    let answer: (String) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var fullScreen: Bool = false
    @State private var height: CGFloat = 160

    var body: some View {
        if let host: DaemonHost = model.pageHost {
            let url: URL = page.url(on: host)
            PageSurface(url: url, fittedHeight: $height, answer: nil) {
                ZStack {
                    Button {
                        fullScreen = true
                    } label: {
                        Image(systemName: "arrow.up.left.and.arrow.down.right")
                            .font(.body)
                            .frame(width: Metric.hit, height: Metric.hit)
                            .background(Tone.card, in: rounded(Radius.inner))
                            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topTrailing)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(Tone.text)
                    .accessibilityLabel(
                        String(localized: "Full screen", comment: "Opens a page shown in the chat full screen")
                    )
                    .accessibilityHint(page.title)
                    .accessibilityIdentifier("shownPage.open")
                    // Beside the full-screen mark (item 2870): the page is put on the Saved list from here.
                    SavePageButton(page: page)
                        .padding(.trailing, Metric.hit + Space.xs)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topTrailing)
                }
            }
            .fullScreenCover(isPresented: $fullScreen) {
                FullScreenPage(page: page, url: url) { words in
                    fullScreen = false
                    answer(words)
                }
            }
            .id(url)
        }
    }
}

private struct FullScreenPage: View {
    let page: ShownPage
    let url: URL
    let answer: (String) -> Void
    @Environment(\.dismiss) private var dismiss: DismissAction

    var body: some View {
        NavigationStack {
            PageSurface(url: url, fittedHeight: nil, answer: answer) { EmptyView() }
                .navigationTitle(page.title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(role: .close) {
                            dismiss()
                        } label: { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                        .accessibilityIdentifier("shownPage.close")
                    }
                    ToolbarItem(placement: .primaryAction) { SavePageButton(page: page) }
                }
        }
        .tint(Tone.text)
    }
}

private enum PageLoad: Equatable {
    case loading
    case ready
    case failed
}

/// The sandboxed page viewer: the chat's card and full screen use it, and so does a saved page's (item 2870). Full size
/// (no fitted height) a link of the page opens in Safari's in-app view, as an answer's does, and a choice of the page
/// goes to `answer`; where no chat stands behind the page there is none, and a tap on a choice does nothing.
struct PageSurface<Overlay: View>: View {
    let url: URL
    let fittedHeight: Binding<CGFloat>?
    let answer: ((String) -> Void)?
    @ViewBuilder let overlay: () -> Overlay
    @State private var load: PageLoad = .loading
    @State private var attempt: Int = 0
    @State private var openedLink: OpenedLink?
    @Environment(\.colorScheme) private var scheme: ColorScheme
    @Environment(\.appTheme) private var theme: AppTheme
    @Environment(\.colorSchemeContrast) private var contrast: ColorSchemeContrast
    @Environment(\.dynamicTypeSize) private var type: DynamicTypeSize

    init(
        url: URL, fittedHeight: Binding<CGFloat>?, answer: ((String) -> Void)?,
        @ViewBuilder overlay: @escaping () -> Overlay
    ) {
        self.url = url
        self.fittedHeight = fittedHeight
        self.answer = answer
        self.overlay = overlay
    }

    var body: some View {
        Group {
            if load == .failed {
                VStack(spacing: Space.xxs) {
                    Text(String(localized: "Page couldn't load.", comment: "A page in the chat failed to load"))
                        .textRole(.footnote)
                        .foregroundStyle(Tone.secondary)
                    Button(String(localized: "Retry", comment: "Retries loading a page shown in the chat")) {
                        load = .loading
                        attempt += 1
                    }
                    .frame(minHeight: Metric.hit)
                }
                .padding(Space.s)
            } else {
                PageWebView(
                    url: url, height: fittedHeight, load: $load,
                    tokens: ShownPageStyle.rule(scheme: scheme, theme: theme, contrast: contrast, type: type), tapped: tapped
                )
                .id(attempt)
                .allowsHitTesting(fittedHeight == nil)
                .accessibilityHidden(fittedHeight != nil)
                .frame(height: fittedHeight?.wrappedValue)
                .overlay {
                    if load == .loading {
                        ProgressView()
                    } else {
                        overlay()
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: fittedHeight == nil ? .infinity : nil)
        .background(Tone.ground)
        .sheet(item: $openedLink) { link in SafariSheet(url: link.url).ignoresSafeArea() }
    }

    private func tapped(_ tap: PageTap) {
        switch tap {
        case .link(let url): openedLink = OpenedLink(url: url)
        case .answer(let words): answer?(words)
        }
    }
}

/// SwiftUI creates the web view only when the lazy transcript row is realised. Its stable identity lets WebKit keep
/// its document through scrolls, transcript updates and theme changes; only an explicit retry creates it again.
private struct PageWebView: UIViewRepresentable {
    let url: URL
    let height: Binding<CGFloat>?
    @Binding var load: PageLoad
    /// The phone's look as the page's CSS variables (item 2681), painted into its own `#dot-theme` style.
    let tokens: String
    let tapped: (PageTap) -> Void
    @Environment(\.colorScheme) private var scheme: ColorScheme

    func makeCoordinator() -> PageNavigation {
        PageNavigation(url: url, height: height, load: $load, tokens: tokens, tapped: tapped)
    }

    func makeUIView(context: Context) -> WKWebView {
        let configuration: WKWebViewConfiguration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        configuration.dataDetectorTypes = []
        // The page's look goes in as its document ends (item 2681): a script of
        // WebKit's, in its isolated client world, which writes CSS variables into the page's own style element. The page's
        // address, sandbox and policy are untouched.
        configuration.userContentController.addUserScript(
            WKUserScript(
                source: ShownPageStyle.script(rule: tokens), injectionTime: .atDocumentEnd, forMainFrameOnly: true,
                in: .defaultClient))
        let content: WKUserContentController = configuration.userContentController
        if height == nil {
            // Read in the same isolated world: a page's scripts can neither send a tap nor see that it is heard.
            content.add(context.coordinator, contentWorld: .defaultClient, name: PageTap.handler)
            content.addUserScript(
                WKUserScript(source: PageTap.script, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: .defaultClient))
        } else {
            content.add(context.coordinator, contentWorld: .defaultClient, name: "dotPageHeight")
            content.addUserScript(
                WKUserScript(
                    source: Self.measurement, injectionTime: .atDocumentEnd, forMainFrameOnly: true,
                    in: .defaultClient))
        }
        let web: WKWebView = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.isScrollEnabled = height == nil
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.overrideUserInterfaceStyle = scheme == .dark ? .dark : .light
        // The card's web view stays in the tree under the full-screen viewer, so both hold the page's links: the
        // viewer's own is named for the tests that act inside it.
        web.accessibilityIdentifier = height == nil ? "shownPage.viewer" : "shownPage.card"
        context.coordinator.open(in: web)
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {
        let style: UIUserInterfaceStyle = scheme == .dark ? .dark : .light
        if web.overrideUserInterfaceStyle != style { web.overrideUserInterfaceStyle = style }
        // A theme, scheme, contrast or text size changed while the page stands: paint it again.
        context.coordinator.paint(tokens, in: web)
    }

    static func dismantleUIView(_ web: WKWebView, coordinator: PageNavigation) {
        web.navigationDelegate = nil
        web.uiDelegate = nil
        for name in ["dotPageHeight", PageTap.handler] {
            web.configuration.userContentController.removeScriptMessageHandler(forName: name, contentWorld: .defaultClient)
        }
        web.stopLoading()
    }

    // The page's inner height, within bounds. Coalesce layout notifications and stop sending once capped.
    // This script and its numeric-only channel live in WebKit's isolated client world, out of reach of page scripts.
    private static let measurement: String = """
        (() => {
            const root = document.documentElement;
            let seen = 0;
            let queued = false;
            const observer = new ResizeObserver(() => {
                if (queued) return;
                queued = true;
                requestAnimationFrame(() => {
                    queued = false;
                    const size = root.scrollHeight > root.clientHeight ? root.scrollHeight : root.getBoundingClientRect().height;
                    const height = Math.min(2000, Math.max(80, Math.ceil(size)));
                    if (height === seen) return;
                    seen = height;
                    window.webkit.messageHandlers.dotPageHeight.postMessage(height);
                });
            });
            observer.observe(root);
            if (document.body) observer.observe(document.body);
        })();
        """
}

/// The only document admitted is the first successful HTML response at the exact page URL, with an enforced
/// sandbox for scripts alone.
@MainActor
private final class PageNavigation: NSObject, WKNavigationDelegate, WKUIDelegate,
    WKScriptMessageHandler
{
    private static let logger: Logger = Logger(
        subsystem: "dev.dotagent.phone.next", category: "shown-page")
    private let url: URL
    private let height: Binding<CGFloat>?
    private let load: Binding<PageLoad>
    private var tokens: String
    private let tapped: (PageTap) -> Void
    private var initial: WKNavigation?
    private var requested: Bool = false
    private var accepted: Bool = false
    /// The accepted document finished loading, so its `#dot-theme` style exists to paint.
    private var finished: Bool = false

    init(url: URL, height: Binding<CGFloat>?, load: Binding<PageLoad>, tokens: String, tapped: @escaping (PageTap) -> Void) {
        self.url = url
        self.height = height
        self.load = load
        self.tokens = tokens
        self.tapped = tapped
    }

    /// Paints the phone's look into the page's `#dot-theme` style when it changes, and nothing else. Before the document has finished there is no style to paint.
    func paint(_ tokens: String, in web: WKWebView) {
        guard tokens != self.tokens else { return }
        // The latest is kept even before the page has finished, so that the whole document's finish paints it.
        self.tokens = tokens
        guard finished else { return }
        paintNow(in: web)
    }

    /// Runs the paint in the same client world the document's script runs in, so a page cannot shadow its globals; a
    /// paint WebKit refuses is logged, and the page keeps the look it had.
    private func paintNow(in web: WKWebView) {
        web.evaluateJavaScript(ShownPageStyle.script(rule: tokens), in: nil, in: .defaultClient) { result in
            switch result {
            case .success(let painted as Bool) where painted: break
            case .success: Self.logger.error("The page's look was not painted: it has no dot-theme style")
            case .failure(let error):
                Self.logger.error("The page's look was not painted: \(error.localizedDescription, privacy: .public)")
            }
        }
    }

    func open(in web: WKWebView) {
        initial = web.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10))
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async
        -> WKNavigationActionPolicy
    {
        // A link within the page scrolls it: the document stays, so nothing new is loaded.
        if accepted, action.targetFrame?.isMainFrame == true, action.navigationType == .linkActivated,
            PageTap.isInside(action.request.url, page: url)
        {
            return .allow
        }
        guard !requested, action.targetFrame?.isMainFrame != false, action.request.url == url else {
            if accepted, action.navigationType == .linkActivated {
                Self.logger.notice("A link tried to leave a shown page")
            }
            return .cancel
        }
        requested = true
        return .allow
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse) async
        -> WKNavigationResponsePolicy
    {
        guard !accepted, navigationResponse.isForMainFrame else { return .cancel }
        guard let response: HTTPURLResponse = navigationResponse.response as? HTTPURLResponse,
            response.url == url, response.statusCode == 200, response.mimeType == "text/html",
            let policy: String = response.value(forHTTPHeaderField: "Content-Security-Policy"),
            policy.split(separator: ";").contains(where: {
                $0.split(whereSeparator: \.isWhitespace) == ["sandbox", "allow-scripts"]
            })
        else {
            Self.logger.error(
                "The page response was refused status=\((navigationResponse.response as? HTTPURLResponse)?.statusCode ?? 0)"
            )
            load.wrappedValue = .failed
            return .cancel
        }
        accepted = true
        return .allow
    }

    func webView(_ webView: WKWebView, didReceiveServerRedirectForProvisionalNavigation navigation: WKNavigation!) {
        guard navigation === initial else { return }
        Self.logger.error("The page address redirected")
        webView.stopLoading()
        load.wrappedValue = .failed
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        if accepted, navigation === initial { load.wrappedValue = .ready }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard accepted, navigation === initial else { return }
        // The document is whole: the style element exists, so the latest look can be painted even if it changed while
        // the page was loading.
        finished = true
        paintNow(in: webView)
    }

    func webView(
        _ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
        withError error: Error
    ) {
        if navigation === initial { fail(error) }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if navigation === initial { fail(error) }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        Self.logger.error("The page's WebKit process stopped")
        load.wrappedValue = .failed
    }

    private func fail(_ error: Error) {
        guard (error as? URLError)?.code != .cancelled else { return }
        Self.logger.error(
            "The page did not load error=\(error.localizedDescription, privacy: .private)")
        load.wrappedValue = .failed
    }

    func webView(
        _ webView: WKWebView, decideMediaCapturePermissionsFor origin: WKSecurityOrigin,
        initiatedBy frame: WKFrameInfo, type: WKMediaCaptureType
    ) async -> WKPermissionDecision {
        .deny
    }

    func webView(
        _ webView: WKWebView, requestDeviceOrientationAndMotionPermissionFor origin: WKSecurityOrigin,
        initiatedByFrame frame: WKFrameInfo
    ) async -> WKPermissionDecision {
        .deny
    }

    func userContentController(
        _ controller: WKUserContentController, didReceive message: WKScriptMessage
    ) {
        guard accepted, message.frameInfo.isMainFrame else { return }
        if message.name == PageTap.handler {
            if let tap: PageTap = PageTap.read(message.body) { tapped(tap) }
            return
        }
        guard let measured: Double = message.body as? Double, measured.isFinite,
            let height: Binding<CGFloat> = height
        else { return }
        let fitted: CGFloat = min(2000, max(80, measured.rounded(.up)))
        if fitted != height.wrappedValue { height.wrappedValue = fitted }
    }
}
