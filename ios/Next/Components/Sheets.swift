import DotEngine
import DotLook
import SwiftUI

/// Dot wherever it stands as someone (items 2983 and 4108): the mascot's round portrait, at rest also while Dot works,
/// which the row's own words say. A mark beside symbols and words is a sign, not a person: the drawn disc, in the shape
/// and colour once saved for Dot or the ink circle of this app's mark. Agents other than Dot get a neutral disc with a
/// symbol; never a hue taken from an id.
struct DotFace: View {
    let size: CGFloat
    /// A mark beside symbols and words (item 3970): the small treatment at every text size (`BotFaceDrawing.mark`).
    var mark: Bool = false
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        if mark {
            BotFaceDrawing(id: dotAgentId, look: model.look(of: dotAgentId), size: size, pose: .rest, mark: true)
        } else {
            DotPortrait(size: size)
        }
    }
}

/// The sizes the portrait is cut at, smallest first; `scripts/dot_portraits.swift` cuts the same ones.
let dotPortraitSizes: [Int] = [16, 20, 28, 32, 44, 72, 132]

/// The asset a portrait of `size` points draws (pure): the smallest cut that holds it, else the largest.
func dotPortraitName(size: CGFloat) -> String {
    "DotPortrait\(dotPortraitSizes.first { CGFloat($0) >= size } ?? dotPortraitSizes[dotPortraitSizes.count - 1])"
}

/// The mascot's round portrait (item 4108): the head of DotLook's still on a quiet ground, cut and scaled ahead of time,
/// so a row draws no large picture and loads no clip. Under 32 points the face fills the circle.
struct DotPortrait: View {
    let size: CGFloat

    var body: some View {
        Image(decorative: dotPortraitName(size: size))
            .resizable()
            .frame(width: size, height: size)
            .background(Tone.nested, in: Circle())
            .accessibilityHidden(true)
    }
}

/// Another agent's avatar: the nested disc with a symbol in the secondary ink.
struct AgentAvatar: View {
    let size: CGFloat

    var body: some View {
        ZStack {
            Circle().fill(Tone.nested)
            Image(systemName: "person.crop.circle")
                .font(.system(size: size * 0.5, weight: .regular))
                .foregroundStyle(Tone.secondary)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The title of a root (Dot for the chats, Tasks, Settings; item 3810): large, at the left of the navigation bar, in the
/// bar's own row, so nothing stands empty above it. The chats' has Dot's mark before the word (`marked`, item 4065). The
/// bar's centred title gives way to it; the page still sets `navigationTitle`, which names the page to VoiceOver and to
/// a pushed page's back button.
struct RootTitle: ToolbarContent {
    let title: String
    let marked: Bool

    var body: some ToolbarContent {
        ToolbarItem(placement: .topBarLeading) {
            HStack(spacing: Space.xs) {
                if marked { DotFace(size: 28, mark: true).accessibilityHidden(true) }
                Text(title)
                    .modifier(RootTitleType()).foregroundStyle(Tone.text)
                    .lineLimit(1).fixedSize()
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityIdentifier("root.title")
            }
        }
        .sharedBackgroundVisibility(.hidden)
        ToolbarItem(placement: .principal) { Color.clear.frame(width: 1, height: 1).accessibilityHidden(true) }
            .sharedBackgroundVisibility(.hidden)
    }
}

/// Keep the leading title at Dot's usual size while letting SwiftUI scale a title font itself.
private struct RootTitleType: ViewModifier {
    @Environment(\.dynamicTypeSize) private var size: DynamicTypeSize
    @Environment(\.textFace) private var face: TextFace

    func body(content: Content) -> some View {
        let role = TypeRole.largeTitle
        // At Large, the system's title is 28 pt; Dot's is 26 pt.
        let font = Font.system(role.textStyle, design: face.design, weight: role.weight)
            .scaled(by: role.points.size / 28)
        return content.font(font).lineSpacing(ResolvedTypeRole(role, size: size, face: face).leading)
    }
}

/// The sheet recipe (plan §2, review S5): the sheet's own ground, the grabber, inline title. An inspector closes only
/// (✕ leading); an edit has ✕ leading and an ink ✓ trailing (the system's confirmation placement draws it prominent).
struct SheetChrome: ViewModifier {
    let title: String
    let close: () -> Void

    func body(content: Content) -> some View {
        NavigationStack {
            content
                .scrollContentBackground(.hidden)
                .background(Tone.sheet)
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(role: .close, action: close) { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                    }
                }
        }
        .environment(\.clearNestedPushes, false)
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Tone.sheet)
        .tint(Tone.text)
    }
}

/// The edit variant: ✕ cancels, the ink ✓ confirms; while there are unsaved edits a drag does not dismiss.
struct EditSheetChrome: ViewModifier {
    let title: String
    let isDirty: Bool
    let cancel: () -> Void
    let confirm: () -> Void

    func body(content: Content) -> some View {
        NavigationStack {
            content
                .scrollContentBackground(.hidden)
                .background(Tone.sheet)
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(role: .cancel, action: cancel) { AppLabel(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), systemImage: "xmark", textStyle: .body) }
                    }
                    ToolbarItem(placement: .confirmationAction) {
                        Button(role: .confirm, action: confirm) { AppLabel(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"), systemImage: "checkmark", textStyle: .body) }
                            .disabled(!isDirty)
                    }
                }
        }
        .environment(\.clearNestedPushes, false)
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Tone.sheet)
        .interactiveDismissDisabled(isDirty)
        .tint(Tone.text)
    }
}

extension View {
    func inspectorSheet(title: String, close: @escaping () -> Void) -> some View {
        modifier(SheetChrome(title: title, close: close))
    }

    func editSheet(title: String, isDirty: Bool, cancel: @escaping () -> Void, confirm: @escaping () -> Void)
        -> some View
    {
        modifier(EditSheetChrome(title: title, isDirty: isDirty, cancel: cancel, confirm: confirm))
    }

    /// A grouped page's column on a wide screen: at most 700 pt, centred (iPad regular width), the full width on a
    /// phone. Prose inside a chat uses `ProseColumn` instead.
    func readableColumn() -> some View {
        frame(maxWidth: 700).frame(maxWidth: .infinity)
    }

    /// A page's ground behind a scrolling grouped page.
    func pageGround() -> some View {
        scrollContentBackground(.hidden).background(Tone.ground)
    }
}

/// The icon sample sheet (review S4): every symbol the app uses, grouped by context, each in its context's one weight.
struct SymbolSampleSheet: View {
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                ForEach(SymbolContext.allCases, id: \.self) { context in
                    GroupedSection(header: context.title, footer: nil) {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 52), spacing: Space.xs)], spacing: Space.s) {
                            ForEach(context.symbols, id: \.self) { name in
                                Symbol(name: name, context: context)
                                    .foregroundStyle(context == .chevron ? Tone.glyph : Tone.text)
                                    .frame(width: Metric.hit, height: Metric.hit)
                                    .accessibilityHidden(false)
                                    .accessibilityLabel(name)
                            }
                        }
                        .padding(Space.groupedGutter)
                    }
                }
                GroupedSection(header: String(localized: "Dot icons", comment: "Component gallery (debug builds): the icon set heading"), footer: nil) {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 52), spacing: Space.xs)], spacing: Space.s) {
                        ForEach(DotIcon.allCases, id: \.self) { icon in
                            icon.view(size: 24)
                                .foregroundStyle(Tone.text)
                                .frame(width: Metric.hit, height: Metric.hit)
                                .accessibilityLabel(Text(icon.rawValue))
                        }
                    }
                    .padding(Space.groupedGutter)
                }
            }
            .padding(.horizontal, Space.gutter)
            .padding(.vertical, Space.groupedGutter)
        }
    }
}
