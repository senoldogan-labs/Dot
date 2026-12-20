import DotEngine
import PhotosUI
import SwiftUI
import UIKit

/// The problem report a shake opens (item 3138): the owner's words, the pictures (the screen that was shaken, more
/// screens shaken after it, or pictures from Photos, up to five) and Send. Closing it keeps the draft for the next shake;
/// Discard throws it away.
struct ReportSheet: View {
    let draft: ReportDraft
    let api: DaemonAPI?
    @State private var picked: [PhotosPickerItem] = []
    @FocusState private var writing: Bool

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Space.groupedGutter) {
                    if let sent: ProblemReportView = draft.sent {
                        ReportSentView(id: sent.id, close: { draft.discard() })
                    } else {
                        words
                        pictures
                        if let failure: String = draft.failure {
                            Text(String(localized: "Could not send: \(failure)", comment: "Problem report: the send failed, with the reason (item 3138)"))
                                .textRole(.footnote).foregroundStyle(Tone.failure)
                                .accessibilityIdentifier("report.failure")
                        }
                    }
                }
                .padding(.horizontal, Space.gutter)
                .padding(.vertical, Space.groupedGutter)
            }
            .background(Tone.ground)
            .navigationTitle(String(localized: "Report a problem", comment: "Problem report sheet: its title (item 3138)"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { toolbar }
        }
        .onChange(of: picked) { _, items in add(items) }
    }

    private var words: some View {
        GroupedSection(header: nil, footer: nil) {
            TextField(
                String(localized: "What happened?", comment: "Problem report: the prompt in the owner's words box, and its VoiceOver label (item 3138)"),
                text: Binding(get: { draft.text }, set: { draft.text = $0 }), axis: .vertical
            )
            .lineLimit(4...10)
            .focused($writing)
            .textRole(.body)
            .padding(Space.groupedGutter)
            .accessibilityLabel(String(localized: "What happened?", comment: "Problem report: the prompt in the owner's words box, and its VoiceOver label (item 3138)"))
            .accessibilityIdentifier("report.text")
        }
    }

    private var pictures: some View {
        GroupedSection(
            header: String(localized: "Pictures", comment: "Problem report: header above the screen pictures (item 3138)"),
            footer: String(
                localized: "Shake the iPhone on another screen to add a picture of it. The report and its pictures are kept on your Mac.",
                comment: "Problem report: how to add screens, and where the report goes (item 3138)")
        ) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: Space.s) {
                    ForEach(draft.pictures) { picture in
                        thumbnail(picture)
                    }
                    if !draft.isFull {
                        PhotosPicker(selection: $picked, maxSelectionCount: maxReportPictures - draft.pictures.count, matching: .screenshots) {
                            Image(systemName: "plus")
                                .font(.title2)
                                .foregroundStyle(Tone.secondary)
                                .frame(width: 84, height: 150)
                                .background(Tone.ground, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        }
                        .accessibilityLabel(String(localized: "Add from Photos", comment: "Problem report: adds pictures from the photo library (item 3138)"))
                        .accessibilityIdentifier("report.addPhotos")
                    }
                }
                .padding(Space.groupedGutter)
            }
        }
    }

    private func thumbnail(_ picture: ReportPicture) -> some View {
        Image(uiImage: picture.image)
            .resizable()
            .scaledToFill()
            .frame(width: 84, height: 150)
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(alignment: .topTrailing) {
                Button {
                    draft.remove(picture.id)
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .symbolRenderingMode(.palette)
                        .foregroundStyle(.white, .black.opacity(0.6))
                        .font(.title3)
                }
                .padding(4)
                .accessibilityLabel(String(localized: "Remove picture", comment: "Problem report: removes one picture (item 3138)"))
            }
            .accessibilityIdentifier("report.picture")
    }

    @ToolbarContentBuilder private var toolbar: some ToolbarContent {
        ToolbarItem(placement: .cancellationAction) {
            Button(String(localized: "Close", comment: "Problem report: closes the sheet and keeps the draft (item 3138)")) {
                if draft.sent != nil { draft.discard() } else { draft.shown = false }
            }
            .accessibilityIdentifier("report.close")
        }
        if draft.sent == nil {
            ToolbarItem(placement: .destructiveAction) {
                Button(String(localized: "Discard", comment: "Problem report: throws the draft away (item 3138)"), role: .destructive) {
                    draft.discard()
                }
                .disabled(draft.sending)
                .accessibilityIdentifier("report.discard")
            }
            ToolbarItem(placement: .confirmationAction) {
                if draft.sending {
                    ProgressView()
                } else {
                    Button(String(localized: "Send", comment: "Problem report: sends the report to the Mac (item 3138)")) {
                        guard let api else { return }
                        writing = false
                        Task { await draft.send(api: api) }
                    }
                    .disabled(api == nil || (draft.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && draft.pictures.isEmpty))
                    .accessibilityIdentifier("report.send")
                }
            }
        }
    }

    /// Pictures picked in Photos join the report as JPEGs, in the order picked.
    private func add(_ items: [PhotosPickerItem]) {
        guard !items.isEmpty else { return }
        picked = []
        Task {
            for item in items {
                do {
                    guard let data: Data = try await item.loadTransferable(type: Data.self),
                        let jpeg: Data = UIImage(data: data)?.jpegData(compressionQuality: 0.8)
                    else {
                        draft.failure = String(localized: "A picture from Photos could not be read.", comment: "Problem report: a picked picture is unreadable (item 3138)")
                        continue
                    }
                    draft.add(jpeg: jpeg, screen: "")
                } catch {
                    draft.failure = String(localized: "A picture from Photos could not be read.", comment: "Problem report: a picked picture is unreadable (item 3138)")
                }
            }
        }
    }
}

/// The report kept on the Mac (item 3560): a card that thanks the owner, names the report and says nothing more is
/// needed, with its own full-width Close under the words (the toolbar's Close stays too). The check bounces once and
/// the words fade up one after another; under Reduce Motion the card stands still, whole from the first frame.
struct ReportSentView: View {
    let id: String
    let close: () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @ScaledMetric(relativeTo: .largeTitle) private var check: CGFloat = 48
    @State private var shown: Bool = false
    @State private var bounces: Int = 0

    var body: some View {
        VStack(spacing: Space.s) {
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: check))
                .foregroundStyle(Tone.live)
                .symbolEffect(.bounce, options: .speed(2), value: bounces)
                .accessibilityHidden(true)
            Text(String(localized: "Thank you.", comment: "Problem report: thanks after the report was kept on the Mac (item 3560)"))
                .textRole(.headline).foregroundStyle(Tone.text)
                .modifier(FadeUp(shown: shown, delay: 0, reduceMotion: reduceMotion))
            Text(String(localized: "Report \(id) saved on your Mac.", comment: "Problem report: the kept report's id (item 3138)"))
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .textSelection(.enabled)
                .modifier(FadeUp(shown: shown, delay: 0.08, reduceMotion: reduceMotion))
            Text(
                String(
                    localized: "It stays on your Mac — nothing else is needed from you.",
                    comment: "Problem report: the kept report needs nothing more from the owner (item 3560)")
            )
            .textRole(.footnote).foregroundStyle(Tone.secondary)
            .modifier(FadeUp(shown: shown, delay: 0.16, reduceMotion: reduceMotion))
            Button(action: close) {
                Text(String(localized: "Close", comment: "Problem report: closes the sheet and keeps the draft (item 3138)"))
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(PrimaryButtonStyle())
            .padding(.top, Space.s)
            .accessibilityIdentifier("report.close")
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .padding(Space.xl)
        .background(Tone.card, in: rounded(Radius.section))
        .accessibilityIdentifier("report.sent")
        .onAppear {
            guard !reduceMotion else { return }
            shown = true
            bounces += 1
        }
    }
}

/// One line of the sent card fading up into place (item 3560): the enter token's 0.20 s after its stagger delay, or
/// standing whole at once under Reduce Motion.
private struct FadeUp: ViewModifier {
    let shown: Bool
    let delay: Double
    let reduceMotion: Bool

    func body(content: Content) -> some View {
        let visible: Bool = shown || reduceMotion
        content
            .opacity(visible ? 1 : 0)
            .offset(y: visible ? 0 : Space.s)
            .animation(
                reduceMotion ? nil : .easeOut(duration: MotionToken.enter.seconds).delay(delay),
                value: shown)
    }
}
