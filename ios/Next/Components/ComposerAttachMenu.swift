import SwiftUI

/// The + menu: a glass panel of rows, each a circular glyph and its name, standing over the composer (item 4127).
/// The actions themselves are `composerAttachActions` from the + sheet of item 4116, so the names stay the same.
struct ComposerAttachMenu: View {
    let actions: [ComposerAttachAction]
    let pick: (ComposerAttachAction) -> Void
    @ScaledMetric(relativeTo: .body) private var iconSide: CGFloat = 32

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(actions) { action in
                Button {
                    pick(action)
                } label: {
                    HStack(spacing: Space.s) {
                        Symbol(name: action.systemImage, context: .toolbar)
                            .foregroundStyle(Tone.text)
                            .frame(width: iconSide, height: iconSide)
                            .background(Tone.nested, in: Circle())
                        Text(action.title)
                            .textRole(.body)
                            .foregroundStyle(Tone.text)
                            .lineLimit(2)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                    }
                    .padding(.horizontal, Space.m)
                    .padding(.vertical, Space.xs)
                    .frame(minHeight: Metric.hit)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(action.title)
            }
        }
        .padding(.vertical, Space.xs)
        .frame(maxWidth: .infinity, alignment: .leading)
        .composerGlass(in: rounded(Radius.bubble))
        .accessibilityIdentifier("composer.attachMenu")
    }
}
