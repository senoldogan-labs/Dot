#if DEBUG
    import DotLook
    import SwiftUI

    /// A synthetic owner-only card, injected by a debug chat scene, not an ordinary ask.
    enum MemoryCorrectionFixture: String, Sendable {
        case preview = "memory_correction"
        case committed, stale
    }

    extension EnvironmentValues {
        @Entry var memoryCorrectionFixture: MemoryCorrectionFixture? = nil
    }

    private struct SelectedNote: Identifiable {
        let id: String
        let scope: String
        let old: String
    }

    /// The displayed values belong to the already prepared offer for the exact target in its own scope.
    private struct CorrectionPreviewFixture {
        let event: String
        let target: String
        let scope: String
        let old: String
        let new: String
    }

    private struct CommittedFixture {
        let event: String
        let predecessor: String
        let successor: String
        let predecessorVersion: String
        let successorVersion: String
    }

    /// Independently read after commit. A receipt without matching versions cannot establish the current words.
    private struct ReadbackNote {
        let id: String
        let version: String
        let words: String
        let replacedBy: String?
        let restedAt: Double?
    }

    struct MemoryCorrectionCard: View {
        let scene: MemoryCorrectionFixture
        @Binding var folded: Bool
        @State private var selected: String?

        private let notes = [
            SelectedNote(id: "office", scope: "Kişisel · Ofis konumu", old: "Ofis: Kadıköy"),
            SelectedNote(id: "team", scope: "Ekip · Ofis konumu", old: "Ofis: Kadıköy"),
        ]
        private let previews = [
            CorrectionPreviewFixture(event: "sample-event", target: "office", scope: "Kişisel · Ofis konumu", old: "Ofis: Kadıköy", new: "Ofis: Beşiktaş"),
            CorrectionPreviewFixture(event: "sample-team-event", target: "team", scope: "Ekip · Ofis konumu", old: "Ofis: Kadıköy", new: "Ofis: Üsküdar"),
        ]
        private let receipt = CommittedFixture(event: "sample-event", predecessor: "office", successor: "office-new",
                                               predecessorVersion: "office-v2", successorVersion: "office-new-v1")
        private let before = ReadbackNote(id: "office", version: "office-v2", words: "Ofis: Kadıköy",
                                          replacedBy: "office-new", restedAt: 12)
        private var after: ReadbackNote {
            ReadbackNote(id: "office-new", version: scene == .stale ? "office-new-v2" : "office-new-v1",
                         words: "Ofis: Beşiktaş", replacedBy: nil, restedAt: nil)
        }

        var body: some View {
            DisclosureGroup(isExpanded: Binding(get: { !folded }, set: { folded = !$0 })) {
                ScrollView {
                    VStack(alignment: .leading, spacing: Space.s) {
                        switch scene {
                        case .preview: review
                        case .committed, .stale:
                            if previews.contains(where: { $0.event == receipt.event && $0.target == receipt.predecessor }),
                               before.id == receipt.predecessor, after.id == receipt.successor, before.id != after.id,
                               before.version == receipt.predecessorVersion, after.version == receipt.successorVersion,
                               before.replacedBy == after.id, before.restedAt != nil, after.replacedBy == nil, after.restedAt == nil {
                                committed(after.words)
                            } else {
                                Text(String(localized: "Saved note could not be verified", comment: "Memory correction: committed note no longer matches the receipt"))
                                    .font(.footnote)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .scrollBounceBehavior(.basedOnSize)
                .frame(maxHeight: 340)
                .fixedSize(horizontal: false, vertical: true)
            } label: {
                Text(String(localized: "Memory correction", comment: "Title of the owner's memory correction card"))
                    .dotRole(.sheetTitle)
            }
        }

        @ViewBuilder private var review: some View {
            if let note = notes.first(where: { $0.id == selected }),
               let shown = previews.first(where: { $0.target == note.id && $0.scope == note.scope && $0.old == note.old }) {
                Text(verbatim: note.scope).textRole(.caption)
                LabeledContent {
                    Text(verbatim: shown.old)
                } label: {
                    Text(String(localized: "Now", comment: "Memory proposal: the note's words as they stand"))
                }
                LabeledContent {
                    Text(verbatim: shown.new)
                } label: {
                    Text(String(localized: "Proposed", comment: "Memory proposal: the run's words"))
                }
                Text(String(localized: "Confirming replaces only this note.", comment: "Memory correction: effect of a confirmed replacement"))
                    .font(.footnote).foregroundStyle(Tone.secondary)
                // No action until the paired device can prove a press for this exact offer.
                Button(String(localized: "Update note", comment: "Memory correction: replaces the selected note")) {}
                    .buttonStyle(PrimaryButtonStyle()).disabled(true).accessibilityIdentifier("correction.confirm")
                Button(String(localized: "Choose a note", comment: "Memory correction: pick the exact note to replace")) { selected = nil }
            } else {
                Text(String(localized: "Choose a note", comment: "Memory correction: pick the exact note to replace"))
                ForEach(notes) { note in
                    Button { selected = note.id } label: {
                        VStack(alignment: .leading) {
                            Text(verbatim: note.old)
                            Text(verbatim: note.scope).font(.footnote).foregroundStyle(Tone.secondary)
                        }.frame(maxWidth: .infinity, alignment: .leading).frame(minHeight: Metric.hit)
                    }
                    .accessibilityIdentifier("correction.pick." + note.id)
                }
            }
        }

        private func committed(_ words: String) -> some View {
            VStack(alignment: .leading, spacing: Space.s) {
                Text(String(localized: "Note updated", comment: "Memory correction: shown only from a committed receipt"))
                Text(verbatim: words)
                Button(String(localized: "Undo", comment: "Memory correction: undo this committed replacement")) {}
                    .disabled(true).accessibilityIdentifier("correction.undo")
            }
        }
    }
#endif
