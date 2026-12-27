import DotEngine
import SwiftUI
import WebKit
import os

/// A page Dot made, as a file in the chat (item 4346): its mark and its name, and a tap opens it full size.
struct ShownPageCard: View {
    let page: ShownPage
    /// Writes the words of a choice the owner tapped on the page (item 658) into the message box; nothing is sent.
    let answer: (String) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var open: Bool = false

    var body: some View {
        if let host: DaemonHost = model.pageHost {
            Button { open = true } label: {
                HStack(spacing: Space.s) {
                    Image(systemName: "doc.richtext")
                        .font(.title3)
                        .foregroundStyle(Tone.text)
                        .frame(width: Metric.hit, height: Metric.hit)
                        .background(Tone.card, in: rounded(Radius.inner))
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 0) {
                        Text(verbatim: page.title).textRole(.body).foregroundStyle(Tone.text).lineLimit(2)
                            .multilineTextAlignment(.leading)
                        Text(String(localized: "Page", comment: "Library: VoiceOver names a row's kind"))
                            .textRole(.label).foregroundStyle(Tone.secondary)
                    }
                    Spacer(minLength: 0)
                    Image(systemName: "chevron.right").font(.footnote).foregroundStyle(Tone.secondary).accessibilityHidden(true)
                }
                .padding(Space.s)
                .frame(maxWidth: 320, alignment: .leading)
                .background(Tone.nested, in: rounded(Radius.bubble))
                .contentShape(rounded(Radius.bubble))
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("shownPage.open")
            .frame(maxWidth: .infinity, alignment: .leading)
            .fullScreenCover(isPresented: $open) {
                FullScreenPage(page: page, url: page.url(on: host)) { words in
                    open = false
                    answer(words)
                }
            }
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
            PageSurface(url: url, answer: answer)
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

/// The sandboxed page viewer, full size: a page of the chat, a saved one (item 2870) and one of the gallery. A link of the
/// page opens in Safari's in-app view, as an answer's does, and a choice of the page goes to `answer`; where no chat
/// stands behind the page there is none, and a tap on a choice does nothing.
struct PageSurface: View {
    let url: URL
    let answer: ((String) -> Void)?
    @State private var load: PageLoad = .loading
    @State private var attempt: Int = 0
    @State private var openedLink: OpenedLink?
    @Environment(\.colorScheme) private var scheme: ColorScheme
    @Environment(\.appTheme) private var theme: AppTheme
    @Environment(\.colorSchemeContrast) private var contrast: ColorSchemeContrast
    @Environment(\.dynamicTypeSize) private var type: DynamicTypeSize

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
                    url: url, load: $load,
                    tokens: ShownPageStyle.rule(scheme: scheme, theme: theme, contrast: contrast, type: type), tapped: tapped
                )
                .id(attempt)
                .overlay { if load == .loading { ProgressView() } }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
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

/// Its stable identity lets WebKit keep its document through theme changes; only an explicit retry creates it again.
private struct PageWebView: UIViewRepresentable {
    let url: URL
    @Binding var load: PageLoad
    /// The phone's look as the page's CSS variables (item 2681), painted into its own `#dot-theme` style.
    let tokens: String
    let tapped: (PageTap) -> Void
    @Environment(\.colorScheme) private var scheme: ColorScheme

    func makeCoordinator() -> PageNavigation {
        PageNavigation(url: url, load: $load, tokens: tokens, tapped: tapped)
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
        // Read in the same isolated world: a page's scripts can neither send a tap nor see that it is heard.
        content.add(context.coordinator, contentWorld: .defaultClient, name: PageTap.handler)
        for source in [PageTap.script, Self.sides] {
            content.addUserScript(
                WKUserScript(source: source, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: .defaultClient))
        }
        let web: WKWebView = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.overrideUserInterfaceStyle = scheme == .dark ? .dark : .light
        web.accessibilityIdentifier = "shownPage.viewer"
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
        web.configuration.userContentController.removeScriptMessageHandler(forName: PageTap.handler, contentWorld: .defaultClient)
        web.stopLoading()
    }

    /// Lays a page out for the phone: its tables over the full width (item 4360), and its words off the screen's edges (item 4346): a page written for the chat's own column has no margin of
    /// its own. Where its words begin is read from the layout, so a row that slides in is not taken for one at the edge,
    /// and a page with a margin is left as it is. Words placed by hand (`absolute`, `fixed`: a hover's box, a chart's
    /// label) would not move with the margin and do not count. Read again once the page's scripts have drawn.
    private static let sides: String = """
        (() => {
            const edge = \(Int(Space.gutter));
            const start = (element) => {
                let left = parseFloat(getComputedStyle(element).paddingLeft) + element.clientLeft;
                for (let at = element; at instanceof HTMLElement; at = at.offsetParent) {
                    if (/absolute|fixed/.test(getComputedStyle(at).position)) return edge;
                    left += at.offsetLeft;
                }
                return left;
            };
            const keep = () => {
                const body = document.body;
                const words = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
                let nearest = edge;
                for (let looked = 0; looked < 500 && words.nextNode(); looked += 1) {
                    const holder = words.currentNode.parentElement;
                    if (words.currentNode.data.trim() === "" || !(holder instanceof HTMLElement) || holder.offsetWidth === 0) continue;
                    const left = start(holder);
                    if (left >= 0) nearest = Math.min(nearest, left);
                }
                if (nearest >= edge) return;
                const own = getComputedStyle(body);
                body.style.setProperty("box-sizing", "border-box", "important");
                for (const [side, has] of [["padding-left", own.paddingLeft], ["padding-right", own.paddingRight]])
                    body.style.setProperty(side, `${parseFloat(has) + edge - nearest}px`, "important");
            };
            // A table is a block of its own, so that a wide one scrolls (`routes_pages.py`); one with room to spare stood in
            // a corner of that block with its columns side by side. Such a one is marked, and the same style sheet draws a
            // marked one as the table it is, over the full width: a rule, which any rule of the page's own beats. Measured
            // without the mark each time a size changes, so a table that is filled later or loses its room scrolls again.
            const lay = () => {
                const tables = document.querySelectorAll("table");
                for (const table of tables) table.removeAttribute("data-dot-spread");
                const roomy = [...tables].filter((table) => table.clientWidth > 0 && table.scrollWidth <= table.clientWidth);
                for (const table of roomy) table.setAttribute("data-dot-spread", "");
                for (const table of tables) sizes.observe(table);
            };
            const sizes = new ResizeObserver(lay);
            const settle = () => { keep(); lay(); };
            settle();
            sizes.observe(document.body);
            window.addEventListener("load", settle);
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
    private let load: Binding<PageLoad>
    private var tokens: String
    private let tapped: (PageTap) -> Void
    private var initial: WKNavigation?
    private var requested: Bool = false
    private var accepted: Bool = false
    /// The accepted document finished loading, so its `#dot-theme` style exists to paint.
    private var finished: Bool = false

    init(url: URL, load: Binding<PageLoad>, tokens: String, tapped: @escaping (PageTap) -> Void) {
        self.url = url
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
        guard accepted, message.frameInfo.isMainFrame, let tap: PageTap = PageTap.read(message.body) else { return }
        tapped(tap)
    }
}
