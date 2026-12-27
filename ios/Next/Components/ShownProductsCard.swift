import DotEngine
import SwiftUI
import UIKit

// Products a run compared (`show_cards`, kind "products", item 2123), drawn as the web's `products.js` draws them: a row
// of cards that scrolls sideways and stops on a card, the next one peeking in at the edge. Each card is its photo on the
// paper a store's photo is shot on, the title on two lines, the price and the store with its icon. A tap opens the
// product's sheet (`ProductSheet`, item 2124). Photos are the images the daemon stored, read by name with the key.

/// The row of a products card. Its height is fixed by its cards', so the lazy transcript never measures it twice.
struct ShownProductsCard: View {
    let products: ShownProducts
    /// Sends a question about a product to this chat (the sheet's box); whether it went.
    let ask: (String) async -> Bool
    @State private var opened: ProductSheetOpening?

    var body: some View {
        ScrollView(.horizontal) {
            // At most 12 cards, all laid out at once so that each is there for VoiceOver and the tests.
            HStack(alignment: .top, spacing: Space.s) {
                ForEach(products.items) { item in
                    Button {
                        opened = ProductSheetOpening(index: item.id, at: .now)
                    } label: {
                        ProductTile(item: item)
                    }
                    .buttonStyle(ProductPress())
                    .accessibilityLabel(
                        String(
                            localized: "\(item.title), \(productPrice(item.price, currency: item.currency, locale: .current)), \(item.store)",
                            comment: "VoiceOver: a product card in the chat; the arguments are its title, price and store"))
                    .accessibilityHint(String(localized: "Opens the product", comment: "VoiceOver hint of a product card in the chat"))
                    .accessibilityIdentifier("productTile")
                }
            }
            .scrollTargetLayout()
        }
        .scrollTargetBehavior(.viewAligned)
        .scrollIndicators(.hidden)
        // The next card is seen to the screen's edge, as the strip of pictures is.
        .scrollClipDisabled()
        .contentMargins(.horizontal, 0, for: .scrollContent)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(products.title)
        .accessibilityIdentifier("shownProducts")
        .sheet(item: $opened) { opening in
            ProductSheet(products: products, opening: opening, ask: ask)
        }
    }
}

/// Which product a tap opened, and when (the sheet logs how long it took to show).
struct ProductSheetOpening: Identifiable, Equatable {
    let index: Int
    let at: Date
    var id: Int { index }
}

/// A product's card in the row: photo, two lines of title, price (and the run's note), the store at the foot.
private struct ProductTile: View {
    let item: ShownProducts.Item

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ProductPhoto(name: item.image)
                .frame(width: Self.width, height: Self.width * 3 / 4)
                .clipped()
            VStack(alignment: .leading, spacing: Space.xxs) {
                // Two lines held even for a short title, so that every card of the row is as tall.
                Text(item.title)
                    .textRole(.label).fontWeight(.semibold).foregroundStyle(Tone.text)
                    .lineLimit(2, reservesSpace: true)
                    .multilineTextAlignment(.leading)
                HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                    Text(productPrice(item.price, currency: item.currency, locale: .current))
                        .textRole(.label).monospacedDigit().foregroundStyle(Tone.text)
                    if let note = item.note {
                        Text(note).textRole(.caption).foregroundStyle(Tone.secondary).lineLimit(1)
                    }
                }
                ProductStore(item: item, side: 18)
                    .padding(.top, Space.xs)
            }
            .padding(Space.m - 1.75)
            .frame(width: Self.width, alignment: .leading)
        }
        .background(Tone.chatCard, in: rounded(Radius.section - 4))
        .clipShape(rounded(Radius.section - 4))
        .contentShape(rounded(Radius.section - 4))
    }

    /// The card's width: two in sight on a phone's width with the next one peeking in.
    static let width: CGFloat = 220
}

/// A card pressed sinks a little, as a system button does.
private struct ProductPress: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.97 : 1)
            .animation(reduceMotion ? nil : .spring(response: 0.25, dampingFraction: 0.8), value: configuration.isPressed)
    }
}

/// A product's photo on white paper, fit inside; a quiet frame with a photo glyph when it has none or it did not load.
struct ProductPhoto: View {
    let name: String?
    @Environment(AppModel.self) private var model: AppModel
    @State private var image: UIImage?
    @State private var missing: Bool = false

    var body: some View {
        ZStack {
            if let image {
                Tone.paper
                Image(uiImage: image).resizable().scaledToFit().padding(Space.s)
            } else {
                Tone.nested
                if missing || name == nil {
                    Image(systemName: "photo").font(.title3).foregroundStyle(Tone.glyph)
                }
            }
        }
        .accessibilityHidden(true)
        .task(id: name) {
            guard let name else { return }
            image = await model.image(named: name)
            missing = image == nil
        }
    }
}

/// The store: its icon (the one the run saved, else the store's own site icon, else its first letter) and its name.
struct ProductStore: View {
    let item: ShownProducts.Item
    let side: CGFloat
    @Environment(AppModel.self) private var model: AppModel
    @State private var saved: UIImage?

    var body: some View {
        HStack(spacing: Space.xs) {
            mark.frame(width: side, height: side).clipShape(rounded(side * 0.22))
            Text(item.store).textRole(.caption).foregroundStyle(Tone.secondary).lineLimit(1)
        }
        .task(id: item.storeIcon) {
            guard let name = item.storeIcon else { return }
            saved = await model.image(named: name)
        }
    }

    @ViewBuilder private var mark: some View {
        if let saved {
            Image(uiImage: saved).resizable().scaledToFill()
        } else if let site: UIImage = SiteIconBook.shared.icon(for: item.url, side: side, fetches: model.engine != nil) {
            Image(uiImage: site).resizable().scaledToFill()
        } else {
            Text(String(item.store.trimmingCharacters(in: .whitespaces).prefix(1)).uppercased())
                .font(.system(size: side * 0.55, weight: .semibold)).foregroundStyle(Tone.text)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Tone.nested)
        }
    }
}
