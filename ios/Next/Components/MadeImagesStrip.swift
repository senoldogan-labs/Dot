import SwiftUI

/// The pictures a run made, in one strip under its final answer once it ended (item 2432, the owner's report of
/// 2026-12-02: they stood only inside the folded steps). They stand side by side at one height (`ThumbSize`, item 3999)
/// and are swiped sideways, each a tap away from the whole picture. The strip is lazy: a thumbnail past its edge is not
/// made, and one reads its picture once it shows.
struct MadeImagesStrip: View {
    let names: [String]

    var body: some View {
        if madeImagesStandAsStack(names) {
            // The gallery holds what a run made, so this stack can be saved; what a run saw is not in it (item 4362).
            RunPictureStack(names: names).modifier(GalleryBubbleMenu(source: .path, refs: names))
        } else {
            ScrollView(.horizontal) {
                LazyHStack(spacing: Space.xs) {
                    ForEach(names, id: \.self) { name in
                        DaemonImageThumb(
                            name: name, label: String(localized: "A picture Dot made", comment: "VoiceOver: a picture the run made, in the strip under its answer"), size: .made)
                            .modifier(GalleryBubbleMenu(source: .path, refs: [name]))
                    }
                }
            }
            .frame(height: ThumbSize.made.height)
            .scrollIndicators(.hidden)
            .scrollClipDisabled()
            .accessibilityElement(children: .contain)
            .accessibilityLabel(String(localized: "Pictures Dot made", comment: "VoiceOver: the strip of the pictures a run made, under its answer"))
        }
    }
}
