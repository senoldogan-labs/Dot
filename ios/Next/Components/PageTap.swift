import Foundation

/// What a tap on a page shown full size asks of the app (item 3923). A page's own scripts have no way to Dot: this is
/// read by a script in WebKit's isolated client world, from a tap of the owner's finger alone.
enum PageTap: Equatable {
    /// A link to another page: it opens in the in-app browser, as a link of an answer does.
    case link(URL)
    /// A choice the page offers (`data-answer`, item 658): its words, for the message box. Nothing is sent.
    case answer(String)

    static let handler: String = "dotPageTap"
    /// The most characters of a choice that go to the message box.
    static let mostWords: Int = 2_000

    /// The tap a message of the script tells, or nil: a choice with no words, or a link that is no web address.
    static func read(_ body: Any) -> PageTap? {
        guard let told: [String: String] = body as? [String: String] else { return nil }
        if let said: String = told["answer"] {
            let words: String = said.trimmingCharacters(in: .whitespacesAndNewlines)
            return words.isEmpty ? nil : .answer(String(words.prefix(mostWords)))
        }
        guard let address: String = told["link"], let url: URL = URL(string: address),
            let scheme: String = url.scheme?.lowercased(), ["http", "https"].contains(scheme), url.host() != nil
        else { return nil }
        return .link(url)
    }

    /// Whether `url` is a place inside the page at `page`: the same address with a fragment.
    static func isInside(_ url: URL?, page: URL) -> Bool {
        guard let url, url.fragment() != nil, var parts: URLComponents = URLComponents(url: url, resolvingAgainstBaseURL: false)
        else { return false }
        parts.fragment = nil
        return parts.url == page
    }

    /// The nearest choice or link under the finger. A click a script made, or one the page's own scripts took, and a
    /// link within the page stay the page's.
    static let script: String = """
        (() => {
            window.addEventListener("click", (event) => {
                if (!event.isTrusted || event.defaultPrevented) return;
                const hit = event.composedPath().find((node) =>
                    node instanceof Element && node.matches("[data-answer], a[href], area[href]"));
                if (hit === undefined) return;
                const tell = (told) => {
                    event.preventDefault();
                    window.webkit.messageHandlers.dotPageTap.postMessage(told);
                };
                const answer = hit.getAttribute("data-answer");
                if (answer !== null) {
                    if (answer.trim() !== "") tell({ answer });
                    return;
                }
                let url;
                try { url = new URL(hit.getAttribute("href"), document.baseURI); } catch { return; }
                if (!/^https?:$/.test(url.protocol)) return;
                if (url.href.split("#")[0] === location.href.split("#")[0]) return;
                tell({ link: url.href });
            });
        })();
        """
}
