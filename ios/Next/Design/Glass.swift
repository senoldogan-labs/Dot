import SwiftUI

/// Liquid Glass for floating controls (navigation, search, ask, composer and call islands) and for the chat list's
/// filters (item 4065). Under Reduce Transparency the glass becomes the opaque `glassFallback` fill; pages and cards
/// never use this.
struct FloatingGlass<S: Shape>: ViewModifier {
    let shape: S
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency: Bool

    /// The whole of the glass takes the touch: the effect takes none by itself, so a button answered only on its words or
    /// its glyph, and a touch beside them went to what lies under the glass (item 4090).
    func body(content: Content) -> some View {
        if reduceTransparency {
            content.background(Tone.glassFallback, in: shape).contentShape(shape)
        } else {
            content.glassEffect(.regular.interactive(), in: shape).contentShape(shape)
        }
    }
}

/// `View.behindGlass(in:)`.
struct GlassBehind<S: Shape>: ViewModifier {
    let shape: S
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency: Bool

    func body(content: Content) -> some View {
        content.contentShape(shape).background {
            if reduceTransparency {
                shape.fill(Tone.glassFallback)
            } else {
                shape.fill(Tone.glassFallback.opacity(composerFill)).glassEffect(.regular, in: shape)
            }
        }
    }
}

/// How opaque the composer's fill under its glass is (item 2756): enough that the transcript's text under it no longer
/// reads, little enough that the glass still tints with what scrolls under it.
let composerFill: Double = 0.88

extension View {
    /// One system material sampling group for neighbouring floating controls.
    func floatingControlGroup(spacing: CGFloat) -> some View {
        GlassEffectContainer(spacing: spacing) { self }
    }

    /// Glass that answers a touch (the composer, a capsule segment, the scroll-to-bottom circle).
    func interactiveGlass<S: Shape>(in shape: S) -> some View {
        modifier(FloatingGlass(shape: shape))
    }

    /// The composer's glass (item 2756): the interactive glass over the floating chrome's fill at `composerFill`, so that
    /// its own words (the field, its placeholder) read over the transcript scrolling under it. Clear glass let the
    /// transcript's text show through ("Message the team" over a message, the owner's report of 2026-12-07); the edge
    /// and the touch stay the glass's.
    func composerGlass<S: Shape>(in shape: S) -> some View {
        background(Tone.glassFallback.opacity(composerFill), in: shape).interactiveGlass(in: shape)
    }

    /// The composer's look for a panel that holds menus (the asks dock): the glass lies behind the panel's content and
    /// answers no touch. Glass around the content took the tap on an item of a menu opened from it (item 4423).
    func behindGlass<S: Shape>(in shape: S) -> some View {
        modifier(GlassBehind(shape: shape))
    }
}
