import DotEngine
import SwiftUI
import UIKit
import os

// A product's sheet (item 2124), as the web's `products.js` draws one: Close, the store and Share float over the photo;
// the photo large, the title, the run's note, the price, "Open in store" (the product's page in Safari's in-app view:
// opening a page buys nothing); a box at the foot that asks the chat about this product, the product riding on the
// message as a "> quote" (item 1972), shown over the box as it will be sent, so that Dot knows which one is meant. A
// swipe goes to the card's other products.

let productsLogger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "products")

struct ProductSheet: View {
    let products: ShownProducts
    let opening: ProductSheetOpening
    /// Sends the message to this chat; whether it went.
    let ask: (String) async -> Bool
    @State private var current: Int
    @State private var words: String = ""
    @State private var sending: Bool = false
    @State private var failed: Bool = false
    @State private var store: OpenedLink?
    @FocusState private var typing: Bool
    @Environment(\.dismiss) private var dismiss: DismissAction

    init(products: ShownProducts, opening: ProductSheetOpening, ask: @escaping (String) async -> Bool) {
        self.products = products
        self.opening = opening
        self.ask = ask
        _current = State(initialValue: opening.index)
    }

    private var item: ShownProducts.Item { products.items[min(current, products.items.count - 1)] }

    var body: some View {
        TabView(selection: $current) {
            ForEach(products.items) { item in
                ProductPage(item: item, open: { store = OpenedLink(url: item.url) })
                    .tag(item.id)
            }
        }
        .tabViewStyle(.page(indexDisplayMode: .never))
        // The pager's own name: given to the whole sheet (after its head and foot), it overrode theirs on iOS 26, and the
        // ask box, the quote and Close were all "productSheet" in the accessibility tree.
        .accessibilityIdentifier("productSheet")
        .ignoresSafeArea(edges: .top)
        .overlay(alignment: .top) { head }
        .safeAreaInset(edge: .bottom, spacing: 0) { foot }
        .background(Tone.sheet)
        .presentationDragIndicator(.visible)
        .presentationBackground(Tone.sheet)
        .sheet(item: $store) { link in SafariSheet(url: link.url).ignoresSafeArea() }
        .onAppear {
            let shown: Int = Int(Date.now.timeIntervalSince(opening.at) * 1000)
            productsLogger.info("product sheet shown milliseconds=\(shown, privacy: .public) products=\(products.items.count, privacy: .public)")
        }
    }

    /// Close, the store of the product in sight, Share: on glass over the photo.
    private var head: some View {
        HStack(spacing: Space.s) {
            Button { dismiss() } label: {
                Image(systemName: "xmark").font(.system(.body, weight: .semibold)).foregroundStyle(Tone.text)
                    .frame(width: Metric.hit, height: Metric.hit)
                    .interactiveGlass(in: Circle())
            }
            .accessibilityLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"))
            .accessibilityIdentifier("productSheet.close")
            Spacer(minLength: 0)
            ProductStore(item: item, side: 22)
                .padding(.horizontal, Space.m)
                .frame(minHeight: Metric.hit)
                .background(Tone.glassFallback, in: Capsule())
                .accessibilityElement(children: .combine)
            Spacer(minLength: 0)
            ShareLink(item: item.url, subject: Text(item.title)) {
                Image(systemName: "square.and.arrow.up").font(.system(.body, weight: .semibold)).foregroundStyle(Tone.text)
                    .frame(width: Metric.hit, height: Metric.hit)
                    .interactiveGlass(in: Circle())
            }
            .accessibilityLabel(String(localized: "Share", comment: "Long press on a link or a file preview: the share sheet"))
        }
        .floatingControlGroup(spacing: Space.s)
        .padding(.horizontal, Space.gutter)
        .padding(.top, Space.l)
    }

    /// The dots of the card's products and the box that asks about the product in sight.
    private var foot: some View {
        VStack(spacing: Space.s) {
            if products.items.count > 1 {
                HStack(spacing: Space.xxs + 1) {
                    ForEach(products.items) { dot in
                        Capsule().fill(dot.id == current ? Tone.text : Tone.glyph.opacity(0.5))
                            .frame(width: dot.id == current ? 16 : 6, height: 6)
                    }
                }
                .animation(.easeOut(duration: 0.2), value: current)
                .accessibilityElement()
                .accessibilityLabel(
                    String(
                        localized: "Product \(current + 1) of \(products.items.count)",
                        comment: "VoiceOver: which product of a card's products is shown; the arguments are its place and the count"))
            }
            if failed {
                Text(String(localized: "The question was not sent. Try again.", comment: "Product sheet: the question about the product did not reach the Mac"))
                    .textRole(.caption).foregroundStyle(Tone.failure)
            }
            VStack(alignment: .leading, spacing: 0) {
                // What rides on the message as its quote, shown as it will be sent, for the product in sight.
                QuoteBlock(quote: productQuoteShown(item, locale: .current))
                    .padding(.horizontal, Space.m)
                    .padding(.top, Space.s)
                    .accessibilityIdentifier("productSheet.quote")
            HStack(alignment: .bottom, spacing: Space.xs) {
                TextField(
                    String(localized: "Ask about this product", comment: "Placeholder of the box at the foot of a product's sheet"), text: $words,
                    axis: .vertical
                )
                .textRole(.body).foregroundStyle(Tone.text).tint(Tone.text)
                .lineLimit(1...4)
                .focused($typing)
                .submitLabel(.send)
                .onSubmit(send)
                .padding(.vertical, Space.s)
                .padding(.leading, Space.m)
                .accessibilityIdentifier("productSheet.ask")
                Button(action: send) {
                    Image(systemName: "arrow.up").font(.system(.body, weight: .semibold))
                        .foregroundStyle(blank ? Tone.tertiary : Tone.onAction)
                        .frame(width: Metric.sendDisc + 4, height: Metric.sendDisc + 4)
                        .background(blank ? Tone.nested : Tone.action, in: Circle())
                }
                .disabled(blank || sending)
                .padding(Space.xxs + 2)
                .accessibilityLabel(String(localized: "Send", comment: "VoiceOver: the composer's send button"))
                .accessibilityIdentifier("productSheet.send")
            }
            }
            .interactiveGlass(in: rounded(Radius.composer))
        }
        .padding(.horizontal, Space.gutter)
        .padding(.top, Space.s)
        .padding(.bottom, Space.xs)
    }

    private var blank: Bool { words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    private func send() {
        guard !blank, !sending else { return }
        let text: String = productQuestion(item, words: words, locale: .current)
        sending = true
        failed = false
        Task {
            defer { sending = false }
            guard await ask(text) else {
                failed = true
                return
            }
            words = ""
            UIImpactFeedbackGenerator(style: .light).impactOccurred()
            dismiss()
        }
    }
}

/// One product of the sheet: the photo large, then its words and "Open in store".
private struct ProductPage: View {
    let item: ShownProducts.Item
    let open: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                ProductPhoto(name: item.image)
                    .frame(maxWidth: .infinity)
                    .aspectRatio(1, contentMode: .fit)
                    .padding(.top, Space.xxl + Metric.hit)
                    .background(item.image == nil ? Tone.nested : Tone.paper)
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text(item.title).textRole(.title).foregroundStyle(Tone.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if let note = item.note {
                        Text(note).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                    Text(productPrice(item.price, currency: item.currency, locale: .current))
                        .textRole(.headline).monospacedDigit().foregroundStyle(Tone.text)
                        .padding(.top, Space.s)
                    Button(action: open) {
                        AppLabel(String(localized: "Open in store", comment: "Product sheet: opens the product's page in the browser; buys nothing"), systemImage: "arrow.up.right", textStyle: .body)
                            .labelStyle(TrailingIconLabel())
                            .textRole(.body).fontWeight(.semibold).foregroundStyle(Tone.onAction)
                            .frame(maxWidth: .infinity, minHeight: Metric.hit + 6)
                            .background(Tone.action, in: rounded(Radius.inner + 2))
                    }
                    .padding(.top, Space.m)
                    .accessibilityIdentifier("productSheet.open")
                }
                .padding(.horizontal, Space.gutter + Space.xxs)
                .padding(.top, Space.l)
                .padding(.bottom, Space.xl)
            }
        }
        .scrollIndicators(.hidden)
        .scrollBounceBehavior(.basedOnSize)
    }
}

/// A label with its icon after its words ("Open in store ↗").
private struct TrailingIconLabel: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: Space.xs) {
            configuration.title
            configuration.icon.font(.system(.subheadline, weight: .semibold))
        }
    }
}
