import SwiftUI

/// What the composer's + menu can offer on this phone (item 4127). Photos and files are always there; the
/// camera, a document scan and a paste wait on the device and the clipboard.
enum ComposerAttachAction: String, Equatable, Hashable, Sendable, CaseIterable {
    case photos
    case camera
    case scan
    case files
    case paste
}

/// The + menu's rows, in the order they stand. Pure.
func composerAttachActions(camera: Bool, scan: Bool, paste: Bool) -> [ComposerAttachAction] {
    var actions: [ComposerAttachAction] = [.photos]
    if camera { actions.append(.camera) }
    if scan { actions.append(.scan) }
    actions.append(.files)
    if paste { actions.append(.paste) }
    return actions
}

extension ComposerAttachAction {
    var title: String {
        switch self {
        case .photos: String(localized: "Photos and videos", comment: "Composer + menu: opens the photo library")
        case .camera: String(localized: "Camera", comment: "Composer + menu: takes a photo or records a video")
        case .scan: String(localized: "Scan a document", comment: "Composer + menu: scans paper pages")
        case .files: String(localized: "Files", comment: "Composer + menu: picks documents or other files")
        case .paste: String(localized: "Paste image", comment: "Composer + menu: adds the image on the clipboard")
        }
    }

    var symbol: String {
        switch self {
        case .photos: "photo.on.rectangle"
        case .camera: "camera"
        case .scan: "doc.viewfinder"
        case .files: "folder"
        case .paste: "doc.on.clipboard"
        }
    }
}

/// The + menu: a glass panel of rows, each a circular glyph and its name, standing over the composer.
struct ComposerAttachMenu: View {
    let actions: [ComposerAttachAction]
    let pick: (ComposerAttachAction) -> Void
    @ScaledMetric(relativeTo: .body) private var iconSide: CGFloat = 32

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(actions, id: \.self) { action in
                Button {
                    pick(action)
                } label: {
                    HStack(spacing: Space.s) {
                        Symbol(name: action.symbol, context: .toolbar)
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
