import DotEngine
import SwiftUI

/// Where a held note came from: the kind of task that proposed it.
private func waitingOriginWords(_ origin: String) -> String {
    switch origin {
    case "schedule": String(localized: "Scheduled task", comment: "Memory waiting notes: a scheduled task proposed it")
    case "watcher": String(localized: "Watcher", comment: "Memory waiting notes: a watcher's task proposed it")
    case "helper": String(localized: "Helper", comment: "Memory waiting notes: a helper proposed it")
    default: String(localized: "Task", comment: "New schedule mode: do the job")
    }
}

/// The notes scheduled tasks, watchers' tasks and helpers held back for the owner (item 1865): each with its words
/// whole, where it came from, and Save or Dismiss.
struct WaitingNotesSection: View {
    let notes: [WaitingNote]
    /// The note whose decision is on its way.
    let deciding: String?
    let save: (WaitingNote) -> Void
    let dismiss: (WaitingNote) -> Void
    @Environment(\.locale) private var locale: Locale

    var body: some View {
        GroupedSection(header: String(localized: "Proposed notes", comment: "Memory: notes tasks held back for the owner"), footer: nil) {
            ForEach(notes) { note in card(note) }
        }
    }

    private func card(_ note: WaitingNote) -> some View {
        VStack(alignment: .leading, spacing: Space.s) {
            Text(note.text).textRole(.body).foregroundStyle(Tone.text)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text([waitingOriginWords(note.origin), Date(timeIntervalSince1970: note.at).formatted(.relative(presentation: .named).locale(locale))].joined(separator: " · "))
                Text(note.goal).lineLimit(2)
            }
            .textRole(.footnote).foregroundStyle(Tone.secondary)
            if note.tainted {
                Text(String(localized: "From outside content", comment: "Memory proposal: the run had read outside content")).textRole(.label).foregroundStyle(Tone.warn)
                    .padding(.horizontal, Space.xs).padding(.vertical, 2).background(Tone.attentionFill, in: Capsule())
            }
            HStack(spacing: Space.s) {
                Button(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits")) { save(note) }
                    .buttonStyle(PrimaryButtonStyle())
                    .accessibilityIdentifier("memory.waiting.save")
                Button(String(localized: "memory.waiting.dismiss", defaultValue: "Dismiss", comment: "Memory: a held note is not saved")) { dismiss(note) }
                    .buttonStyle(SecondaryButtonStyle())
                    .accessibilityIdentifier("memory.waiting.dismiss")
            }
            .disabled(deciding == note.id)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(Space.groupedGutter)
        .accessibilityElement(children: .contain)
    }
}
