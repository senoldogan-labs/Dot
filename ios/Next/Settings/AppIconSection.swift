import SwiftUI
import UIKit

/// The app icons this iPhone can wear (item 2970), chosen in Settings › Appearance › App icon: the default, a cream hexagon
/// face on graphite (`AppIcon`), and two alternate icons of the asset catalogue, Dot's mascot on cream (`AppIcon-Mascot`,
/// item 4361) and the plush face on brown (`AppIcon-Plush`). Dot's notices wear the same face (`NoticeFace`).
/// `scripts/render_icons.py` draws the pictures shown here and theirs from the same masters.
enum AppIconChoice: String, CaseIterable {
    case minimal
    case mascot
    case plush

    /// The alternate icon's name in the asset catalogue; nil is the app's own icon.
    var alternateName: String? {
        switch self {
        case .minimal: nil
        case .mascot: "AppIcon-Mascot"
        case .plush: "AppIcon-Plush"
        }
    }

    /// The picture of the icon the choice shows (an image set: an app icon set cannot be drawn by name).
    var preview: String {
        switch self {
        case .minimal: "AppIconPreview-Minimal"
        case .mascot: "AppIconPreview-Mascot"
        case .plush: "AppIconPreview-Plush"
        }
    }

    var title: String {
        switch self {
        case .minimal: String(localized: "appIcon.minimal", defaultValue: "Minimal", comment: "App icon choice: the default icon, a cream hexagon face on dark grey")
        case .mascot: String(localized: "Mascot", comment: "App icon choice: Dot's mascot, a small plush figure in a blue hood")
        case .plush: String(localized: "Plush", comment: "App icon choice: a soft, furry cream face on brown")
        }
    }

    /// The choice the system's alternate icon name stands for; an unknown name is the default's.
    static func of(alternateName: String?) -> AppIconChoice {
        allCases.first { $0.alternateName == alternateName } ?? .minimal
    }
}

/// Settings › Appearance › App icon (item 2970): a card for each icon, its picture over its name, the one on the Home
/// Screen ringed. iOS keeps the choice and says so in an alert of its own when it changes the icon.
struct AppIconSection: View {
    @State private var chosen: AppIconChoice = AppIconChoice.of(alternateName: UIApplication.shared.alternateIconName)
    @State private var failure: String?

    var body: some View {
        GroupedSection(
            header: String(localized: "App icon", comment: "Appearance section: which icon Dot Next wears on the Home Screen"),
            footer: failure ?? String(localized: "On this iPhone's Home Screen, and the face on Dot's notifications.", comment: "Appearance: footer of the app icon choice")
        ) {
            HStack(spacing: Space.s) {
                ForEach(AppIconChoice.allCases, id: \.self) { choice in card(choice) }
                Spacer(minLength: 0)
            }
            .padding(Space.groupedGutter)
        }
    }

    private func card(_ choice: AppIconChoice) -> some View {
        let selected: Bool = chosen == choice
        return Button {
            Task { await choose(choice) }
        } label: {
            VStack(spacing: Space.xs) {
                Image(choice.preview)
                    .resizable()
                    .frame(width: 60, height: 60)
                    .clipShape(RoundedRectangle(cornerRadius: 13.5, style: .continuous))
                    .accessibilityHidden(true)
                Text(choice.title).textRole(.footnote).fontWeight(selected ? .semibold : .regular).foregroundStyle(selected ? Tone.text : Tone.secondary)
            }
            .padding(Space.s)
            .frame(minWidth: 96)
            .overlay {
                if selected { rounded(Radius.section).strokeBorder(Tone.text, lineWidth: 2) }
            }
            .contentShape(rounded(Radius.section))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(choice.title)
        .accessibilityAddTraits(selected ? [.isSelected, .isButton] : .isButton)
        .accessibilityIdentifier("app-icon-\(choice.rawValue)")
    }

    /// Ask iOS to wear `choice`; what it refuses is said under the cards, with its reason.
    private func choose(_ choice: AppIconChoice) async {
        guard choice != chosen else { return }
        do {
            try await UIApplication.shared.setAlternateIconName(choice.alternateName)
            chosen = choice
            NoticeFace.wear(choice.rawValue)
            failure = nil
        } catch {
            failure = String(
                localized: "The icon could not be changed: \(error.localizedDescription)",
                comment: "Appearance: the app icon change failed; the system's reason follows")
        }
    }
}
