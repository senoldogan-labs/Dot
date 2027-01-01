import DotEngine
import SwiftUI
import UIKit

// A held message stands sharp over the dimmed, blurred chat with its reactions over it and its menu under it (item
// 2449), as the web's `messagesheet.js`.

/// One row of a held message's menu: what it says, its glyph, and what it does once the menu has closed.
struct FocusAction: Identifiable {
    let title: String
    let systemImage: String
    let enabled: Bool
    /// Why a greyed row is greyed, in a line under it; `nil` for none.
    let note: String?
    let run: () -> Void

    var id: String { title }
}

/// The reactions a held answer of Dot's offers: those that stand on it, and what a press of one does.
struct FocusReactions {
    let on: Set<String>
    let toggle: (ReactionKind) -> Void
}

extension EnvironmentValues {
    /// Whether an answer's words take a hold as a selection: not in the chat, where a hold opens the message's focus
    /// (item 2449) and Select text is in its menu, as the owner's message and the web on a phone (`messagesheet.js`).
    @Entry var wordsSelectable: Bool = true
}

/// The answer's words, selectable by a hold unless a hold opens the message's focus (`wordsSelectable`).
struct SelectableWords: ViewModifier {
    @Environment(\.wordsSelectable) private var selectable: Bool

    func body(content: Content) -> some View {
        if selectable {
            content.textSelection(.enabled)
        } else {
            content.textSelection(.disabled)
        }
    }
}

/// Where the held message stood, by reference: the row writes it as it moves, which draws nothing, and a hold reads it.
@MainActor
final class HeldFrame {
    var rect: CGRect = .zero
}

/// The message a hold opened, at the place it stood.
struct HeldMessage: Identifiable {
    let id: UUID
    let frame: CGRect
}

/// What a held message offers.
struct FocusMenu {
    /// The menu's first line (when the message was sent); `nil` for none.
    var header: String?
    var reactions: FocusReactions?
    let actions: [FocusAction]
}

/// Holding a message opens its focus (item 2449): a long press, felt as a medium tap, or VoiceOver's "Message actions".
/// The menu's action runs once the focus has closed, so that a sheet or a dialog it opens has the screen to itself.
struct MessageFocus<Preview: View>: ViewModifier {
    /// Whether the message is the owner's: its reactions and menu stand at the right.
    let mine: Bool
    /// Made while the message is held and not with its row, which it drew again for every change of the chat (item 4457).
    let menu: () -> FocusMenu
    @ViewBuilder let preview: () -> Preview
    @State private var frame: HeldFrame = HeldFrame()
    @State private var held: HeldMessage?
    @State private var then: (() -> Void)?
    @State private var holds: Int = 0

    func body(content: Content) -> some View {
        content
            .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { rect in frame.rect = rect }
            .gesture(HoldPress { open() })
            .haptic(.medium, trigger: holds)
            .accessibilityAction(named: Text(String(localized: "Message actions", comment: "VoiceOver action: opens a message's reactions and menu"))) { open() }
            .fullScreenCover(item: $held, onDismiss: {
                let action: (() -> Void)? = then
                then = nil
                action?()
            }) { shown in
                let menu: FocusMenu = menu()
                MessageFocusView(
                    held: shown.frame, mine: mine, header: menu.header, reactions: menu.reactions, actions: menu.actions, preview: preview(),
                    close: { action in
                        then = action
                        withTransaction(Transaction(animation: nil).disablingAnimations()) { held = nil }
                    }
                )
                .presentationBackground(.clear)
            }
    }

    private func open() {
        holds += 1
        withTransaction(Transaction(animation: nil).disablingAnimations()) { held = HeldMessage(id: UUID(), frame: frame.rect) }
    }
}

extension Transaction {
    /// The transaction with the presentation's own slide turned off: the focus appears in place.
    func disablingAnimations() -> Transaction {
        var copy: Transaction = self
        copy.disablesAnimations = true
        return copy
    }
}

/// The held message over the dimmed, blurred chat: its reactions over it, its menu under it, the group moved only as
/// far as the screen needs (`focusPlacement`). A press on the dim closes it, so does VoiceOver's escape.
struct MessageFocusView<Preview: View>: View {
    let held: CGRect
    let mine: Bool
    let header: String?
    let reactions: FocusReactions?
    let actions: [FocusAction]
    let preview: Preview
    /// Closes the focus, then runs `action` (`nil` for none).
    let close: ((() -> Void)?) -> Void
    @State private var barHeight: CGFloat = 0
    @State private var menuHeight: CGFloat = 0
    @State private var shown: Bool = false
    /// "What each reaction does" lists them with their words in the menu's place.
    @State private var meanings: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    private static var edge: CGFloat { 12 }
    private static var gap: CGFloat { 8 }

    var body: some View {
        ZStack {
            Rectangle().fill(.ultraThinMaterial)
                .overlay(Color.black.opacity(0.18))
                .opacity(shown ? 1 : 0)
                .ignoresSafeArea()
                .contentShape(Rectangle())
                .onTapGesture { leave(nil) }
                .accessibilityElement()
                .accessibilityLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"))
                .accessibilityAddTraits(.isButton)
                .accessibilityAction { leave(nil) }
            GeometryReader { proxy in
                group(in: proxy)
            }
        }
        .accessibilityAction(.escape) { leave(nil) }
        .onAppear {
            withAnimation(reduceMotion ? .easeOut(duration: 0.12) : .spring(response: 0.3, dampingFraction: 0.82)) { shown = true }
        }
    }

    private func group(in proxy: GeometryProxy) -> some View {
        let origin: CGPoint = proxy.frame(in: .global).origin
        let width: CGFloat = proxy.size.width
        let place: FocusPlacement = focusPlacement(
            top: held.minY, height: held.height, bar: reactions == nil ? 0 : barHeight, menu: menuHeight, gap: Self.gap,
            viewTop: origin.y + Self.edge, viewBottom: origin.y + proxy.size.height - Self.edge)
        // The group spans the message's side: from its left edge for Dot's, to its right edge for yours.
        let left: CGFloat = mine ? Self.edge : max(Self.edge, held.minX - origin.x)
        let right: CGFloat = mine ? min(width - Self.edge, held.maxX - origin.x) : width - Self.edge
        let alignment: HorizontalAlignment = mine ? .trailing : .leading
        return VStack(alignment: alignment, spacing: Self.gap) {
            if let reactions {
                bar(reactions)
                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { barHeight = settledHeight($0, was: barHeight) }
                    .scaleEffect(shown || reduceMotion ? 1 : 0.9, anchor: mine ? .bottomTrailing : .bottomLeading)
                    .opacity(shown ? 1 : 0)
            }
            preview
                .frame(width: held.width, height: max(0, place.messageHeight), alignment: .top)
                .clipped()
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            menu
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { menuHeight = settledHeight($0, was: menuHeight) }
                .scaleEffect(shown || reduceMotion ? 1 : 0.9, anchor: mine ? .topTrailing : .topLeading)
                .opacity(shown ? 1 : 0)
        }
        .frame(width: max(0, right - left), alignment: Alignment(horizontal: alignment, vertical: .top))
        .offset(x: left, y: CGFloat(place.top) - origin.y)
        // The group waits for its parts' heights before it is seen, so that it never stands at a wrong place first.
        .opacity(menuHeight > 0 ? 1 : 0)
    }

    private func bar(_ reactions: FocusReactions) -> some View {
        HStack(spacing: 0) {
            ForEach(ReactionKind.allCases) { reaction in
                let on: Bool = reactions.on.contains(reaction.rawValue)
                Button {
                    leave { reactions.toggle(reaction) }
                } label: {
                    Text(verbatim: reaction.emoji).font(.title2)
                        .frame(width: Metric.hit, height: Metric.hit)
                        .background(on ? Tone.nested : Color.clear, in: Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(reaction.meaning)
                .accessibilityAddTraits(on ? .isSelected : [])
            }
            Button {
                meanings.toggle()
            } label: {
                Image(pen: "ellipsis").font(.system(.body, weight: .semibold))
                    .foregroundStyle(meanings ? Tone.text : Tone.secondary)
                    .frame(width: Metric.hit, height: Metric.hit)
                    .background(Tone.nested, in: Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(String(localized: "What each reaction does", comment: "Held answer: the button that lists the reactions with what each does"))
            .accessibilityAddTraits(meanings ? .isSelected : [])
        }
        .padding(Space.xxs)
        .background(Tone.card, in: Capsule())
    }

    private var menu: some View {
        VStack(alignment: .leading, spacing: 0) {
            if meanings, let reactions {
                ForEach(ReactionKind.allCases, id: \.self) { reaction in
                    menuRow(
                        icon: Text(verbatim: reaction.emoji).font(.body), title: reaction.meaning, enabled: true, note: nil,
                        selected: reactions.on.contains(reaction.rawValue)
                    ) { leave { reactions.toggle(reaction) } }
                }
            } else {
                if let header {
                    Text(header).textRole(.label).foregroundStyle(Tone.tertiary)
                        .padding(.horizontal, Space.l).padding(.top, Space.s).padding(.bottom, Space.xxs)
                }
                ForEach(actions, id: \.id) { action in
                    menuRow(
                        icon: AppGlyph(name: action.systemImage, size: 20), title: action.title, enabled: action.enabled, note: action.note,
                        selected: false
                    ) { leave(action.run) }
                }
            }
        }
        .frame(width: 288, alignment: .leading)
        .background(Tone.card, in: rounded(Radius.section))
    }

    private func menuRow<Icon: View>(icon: Icon, title: String, enabled: Bool, note: String?, selected: Bool, act: @escaping () -> Void) -> some View {
        Button(action: act) {
            HStack(alignment: .firstTextBaseline, spacing: Space.s) {
                icon.iconSlot()
                VStack(alignment: .leading, spacing: Space.hair) {
                    Text(title).textRole(.body).foregroundStyle(enabled ? Tone.text : Tone.tertiary).multilineTextAlignment(.leading)
                    if let note { Text(note).textRole(.label).foregroundStyle(Tone.tertiary) }
                }
                Spacer(minLength: 0)
                if selected { Image(pen: "checkmark").font(.footnote.weight(.semibold)).foregroundStyle(Tone.secondary) }
            }
            .padding(.horizontal, Space.l)
            .padding(.vertical, Space.xs)
            .frame(minHeight: Metric.hit + Space.xxs)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!enabled)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    /// Fades the group out, then closes the focus and runs `action`.
    private func leave(_ action: (() -> Void)?) {
        guard shown else { return }
        if reduceMotion {
            close(action)
            return
        }
        withAnimation(.easeOut(duration: 0.14)) { shown = false } completion: { close(action) }
    }
}

/// A long press of a message as a UIKit recognizer on the message's own view, so that it sees the touches that begin on
/// its text, and lets the chat's scroll and the swipe to quote run beside it: a finger that moves before the hold is the
/// scroll's, and the press fails. The text's own gestures (its selection, the menu of a hold, a link's tap) wait for the
/// press to fail, so a hold opens the message's focus alone and a tap still reaches a link once the finger lifts.
struct HoldPress: UIGestureRecognizerRepresentable {
    let began: () -> Void

    @MainActor
    final class Coordinator: NSObject, UIGestureRecognizerDelegate {
        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
            !isTextGesture(other)
        }

        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldBeRequiredToFailBy other: UIGestureRecognizer) -> Bool {
            isTextGesture(other)
        }

        /// A gesture of a text view's own (selection, its menu, a link), not a scroll.
        private func isTextGesture(_ other: UIGestureRecognizer) -> Bool {
            other.view is UITextView && !(other is UIPanGestureRecognizer)
        }
    }

    func makeCoordinator(converter: CoordinateSpaceConverter) -> Coordinator { Coordinator() }

    func makeUIGestureRecognizer(context: Context) -> UILongPressGestureRecognizer {
        let press: UILongPressGestureRecognizer = UILongPressGestureRecognizer()
        press.minimumPressDuration = 0.4
        // The web's hold lets a finger move 10 px before it is a scroll (`messagesheet.js` `SLOP_PX`).
        press.allowableMovement = 10
        press.delegate = context.coordinator
        return press
    }

    func handleUIGestureRecognizerAction(_ press: UILongPressGestureRecognizer, context: Context) {
        if press.state == .began { began() }
    }
}
