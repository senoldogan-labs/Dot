import DotEngine
import SwiftUI

/// The line at the top of a chat that was started from an answer (item 2864; the web's `.branch-origin`): "From <the chat
/// it came from>", whose tap opens that chat. The source's name is its name now, as the daemon reads it.
struct BranchOriginLink: View {
    let origin: BranchOrigin
    let open: (BranchOrigin) -> Void

    var body: some View {
        Button { open(origin) } label: {
            HStack(spacing: Space.xxs) {
                Image(pen: "arrow.triangle.branch").imageScale(.small).accessibilityHidden(true)
                Text(String(localized: "From \(origin.title)", comment: "Top of a chat that was started from an answer of another: the line that opens that chat; the argument is its name"))
                    .textRole(.footnote).lineLimit(1)
            }
            .foregroundStyle(Tone.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .buttonStyle(.plain)
        .accessibilityHint(String(localized: "Opens the chat this one was started from", comment: "VoiceOver hint of the line at the top of a chat started from an answer"))
    }
}
