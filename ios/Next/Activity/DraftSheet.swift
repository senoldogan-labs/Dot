import DotEngine
import SwiftUI

/// A draft a run wrote (item 314), as its card in a chat: to whom, the subject and the words, which the owner may
/// change before Send. Nothing goes out before Send, and then Mail or Messages gets what the sheet holds; a send the
/// application refused says why and can be sent again; Discard drops it. Both ask first. `settled` names a draft that
/// no longer waits (sent, discarded, answered elsewhere), for the list to drop it. While it is sent or discarded the
/// sheet stands still and says which of the two is under way (item 3695).
struct DraftSheet: View {
    let draft: DraftView
    let actions: ActivityActions
    let settled: (String) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var subject: String = ""
    @State private var words: String = ""
    @State private var work: DraftWork?
    @State private var askingSend: Bool = false
    @State private var askingDiscard: Bool = false
    @State private var askingClose: Bool = false
    @State private var problem: SettingsFailure?
    /// What the application said of the last send, when it refused it.
    @State private var refusal: String?

    private var isMail: Bool { draft.channel != "message" }
    private var dirty: Bool { subject != draft.subject || words != draft.body }
    private var recipients: String { draft.to.joined(separator: ", ") }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                if let problem { FailureBanner(failure: problem, macPlace: activityMacPlace, retry: nil) }
                if let refusal {
                    Notice(tone: .failure, message: String(localized: "Not sent: \(refusal)", comment: "Draft: the application refused the send; its words"), dismiss: nil)
                }
                GroupedSection(header: nil, footer: nil) {
                    ListRow(systemImage: isMail ? "envelope" : "message", title: String(localized: "To \(recipients)", comment: "Draft: its recipients"), description: nil, accessory: .none)
                    if isMail && !draft.cc.isEmpty {
                        ListRow(systemImage: nil, title: String(localized: "Cc \(draft.cc.joined(separator: ", "))", comment: "Draft: its copies"), description: nil, accessory: .none)
                    }
                }
                if isMail {
                    GroupedSection(header: String(localized: "Subject", comment: "Draft: the subject of a mail"), footer: nil) {
                        TextField(String(localized: "Subject", comment: "Draft: the subject of a mail"), text: $subject).textRole(.body).padding(Space.groupedGutter)
                            .disabled(work != nil)
                    }
                }
                GroupedSection(header: String(localized: "Words", comment: "Draft: the body of a mail or a message"), footer: nil) {
                    TextField(String(localized: "Words", comment: "Draft: the body of a mail or a message"), text: $words, axis: .vertical)
                        .lineLimit(4...20).textRole(.body).padding(Space.groupedGutter)
                        .disabled(work != nil)
                }
                VStack(spacing: Space.s) {
                    Button { askingSend = true } label: {
                        WorkingLabel(
                            title: isMail ? String(localized: "Send with Mail", comment: "Draft: sends the mail") : String(localized: "Send with Messages", comment: "Draft: sends the message"),
                            working: work == .sending ? DraftWork.sending.words : nil)
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(work != nil || words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    Button { askingDiscard = true } label: {
                        WorkingLabel(
                            title: String(localized: "Discard", comment: "Edit sheet: throws the changes away"),
                            working: work == .discarding ? DraftWork.discarding.words : nil)
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(DestructiveButtonStyle())
                    .disabled(work != nil)
                    Button {
                        dismiss()
                        actions.openRun(draft.runId, nil)
                    } label: {
                        Text(String(localized: "Open its chat", comment: "Draft: opens the chat of the run that wrote it")).frame(maxWidth: .infinity)
                    }
                    .buttonStyle(SecondaryButtonStyle())
                    .disabled(work != nil)
                }
            }
            .padding(.horizontal, Space.gutter)
            .padding(.vertical, Space.groupedGutter)
        }
        .fullSheet(title: isMail ? String(localized: "Mail", comment: "Draft: an email") : String(localized: "Message", comment: "Draft: an iMessage"), busy: work != nil) {
            if dirty { askingClose = true } else { dismiss() }
        }
        .interactiveDismissDisabled(dirty || work != nil)
        .confirmationDialog(
            String(localized: "Send this to \(recipients) now?", comment: "Draft: asks before sending; the argument is the recipients"), isPresented: $askingSend,
            titleVisibility: .visible
        ) {
            Button(String(localized: "Send", comment: "Draft: sends it")) { Task { await send() } }
        }
        .confirmationDialog(String(localized: "Discard this draft?", comment: "Draft: asks before discarding"), isPresented: $askingDiscard, titleVisibility: .visible) {
            Button(String(localized: "Discard", comment: "Edit sheet: throws the changes away"), role: .destructive) { Task { await discard() } }
        }
        .confirmationDialog(String(localized: "Discard your changes?", comment: "Edit sheet: cancel with unsaved changes"), isPresented: $askingClose, titleVisibility: .visible) {
            Button(String(localized: "Discard", comment: "Edit sheet: throws the changes away"), role: .destructive) { dismiss() }
        }
        .onAppear {
            subject = draft.subject
            words = draft.body
            refusal = draft.status == "failed" ? draft.error : nil
        }
    }

    private func send() async {
        begin(.sending)
        defer { work = nil }
        let sent: DraftWords = DraftWords(to: draft.to, cc: isMail ? draft.cc : [], subject: isMail ? subject : "", body: words)
        settle(await model.settleDraft { api throws(DaemonRequestError) in try await api.sendDraft(draft.id, words: sent) })
    }

    private func discard() async {
        begin(.discarding)
        defer { work = nil }
        settle(await model.settleDraft { api throws(DaemonRequestError) in try await api.discardDraft(draft.id) })
    }

    /// What the last try came to goes with the next one, so that the same refusal is said again.
    private func begin(_ next: DraftWork) {
        work = next
        problem = nil
        refusal = nil
        AccessibilityNotification.Announcement(next.words).post()
    }

    private func settle(_ outcome: DraftOutcome) {
        switch outcome {
        case .answered(let after) where after.status == "sent" || after.status == "discarded":
            settled(draft.id)
            actions.say(
                after.status == "sent"
                    ? String(localized: "Sent.", comment: "Draft: it went out") : String(localized: "Draft discarded.", comment: "Draft: it was dropped"),
                after.status == "sent" ? "paperplane" : "trash")
            dismiss()
        case .answered(let after):
            refusal = after.error ?? after.status
            problem = nil
        case .answeredElsewhere:
            settled(draft.id)
            actions.say(String(localized: "This draft was answered elsewhere.", comment: "Draft: it was sent or discarded on another screen"), "checkmark")
            dismiss()
        case .failed(let failure): problem = failure
        }
    }
}

/// What the Mac is doing with the draft.
private enum DraftWork {
    case sending, discarding

    var words: String {
        switch self {
        case .sending: String(localized: "Sending…", comment: "Draft card state: on its way")
        case .discarding: String(localized: "Discarding…", comment: "Draft: it is being dropped")
        }
    }
}

extension View {
    /// The inspector's chrome (✕ leading, inline title, the sheet's ground) at full height: a draft's and a proposal's
    /// actions stand at their foot, which a middle height leaves under the fold on a small phone. ✕ waits while the
    /// sheet is `busy`.
    func fullSheet(title: String, busy: Bool, close: @escaping () -> Void) -> some View {
        NavigationStack {
            scrollContentBackground(.hidden)
                .background(Tone.sheet)
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(role: .close, action: close) { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                            .disabled(busy)
                    }
                }
        }
        .presentationDetents([.large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Tone.sheet)
        .tint(Tone.text)
    }
}
