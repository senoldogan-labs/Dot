import DotEngine
import DotLook
import SwiftUI
import UIKit

/// Home and the open chat share the same last look at what deleting this bot would remove.
struct BotDeletionSheet: View {
    let record: AgentRecord
    let deleted: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var review: Loadable<BotDeletionReview> = .loading
    @State private var readFrom: UUID?
    @State private var reading = UUID()
    @State private var removing = false

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Space.groupedGutter) {
                    Text(String(localized: "Its chats stay, as Dot's. Its face, role and instructions go, and its schedules are switched off.", comment: "Confirmation of deleting a bot: what happens"))
                        .textRole(.body).foregroundStyle(Tone.secondary)
                    switch review {
                    case .loading:
                        LoadingState(message: String(localized: "Checking unsent messages…", comment: "Delete bot: queue review in progress"))
                    case .failed(let failure):
                        FailureBanner(failure: failure, retry: { reading = UUID() })
                    case .loaded(let snapshot):
                        let count = snapshot.messages.count
                        if count > 0 {
                            Text(count == 1
                                ? String(localized: "1 unsent message will be deleted. It won’t be sent to another bot.", comment: "Delete bot: one addressed message will be discarded")
                                : String(localized: "\(count) unsent messages will be deleted. They won’t be sent to another bot.", comment: "Delete bot: count of addressed messages to discard"))
                                .textRole(.body).fontWeight(.semibold).foregroundStyle(Tone.text)
                                .accessibilityIdentifier("botDeletion.warning")
                            ForEach(snapshot.messages) { message in
                                VStack(alignment: .leading, spacing: Space.xs) {
                                    if let text = message.copyText {
                                        Text(verbatim: text).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled)
                                        Button(String(localized: "Copy", comment: "Change sheet: copies the change's text")) {
                                            UIPasteboard.general.string = text
                                        }
                                        .buttonStyle(ChipButtonStyle())
                                        .accessibilityIdentifier("botDeletion.copy.\(message.id)")
                                    }
                                    if message.attachments > 0 {
                                        Text(String(localized: "Attachments: \(message.attachments)", comment: "Delete bot: number of attachments in one queued message"))
                                            .textRole(.footnote).foregroundStyle(Tone.secondary)
                                    }
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, Space.groupedGutter)
                                .padding(.top, Space.s)
                                .padding(.bottom, message.copyText == nil ? Space.s : Space.xxs)
                                .background(Tone.card, in: rounded(Radius.section))
                            }
                        } else {
                            Text(String(localized: "No unsent messages for this bot.", comment: "Delete bot: queue was read and contains no addressed messages"))
                                .textRole(.body).foregroundStyle(Tone.secondary)
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(Space.gutter)
                .readableColumn()
            }
            .background(Tone.ground)
            // At the foot, apart from the messages: beside their Copy buttons it read as one more of them (item 4207).
            .safeAreaInset(edge: .bottom) {
                if let snapshot: BotDeletionReview = review.value {
                    Button(String(localized: "Delete", comment: "Confirmation button that deletes a chat"), role: .destructive) {
                        confirm(snapshot)
                    }
                    .buttonStyle(DestructiveButtonStyle())
                    .disabled(removing || readFrom != model.pairedEpoch)
                    .accessibilityIdentifier("botDeletion.confirm")
                    .padding(.vertical, Space.s)
                    .frame(maxWidth: .infinity)
                    .modifier(FloatingFootGround(ground: Tone.ground))
                }
            }
            .navigationTitle(String(localized: "Delete \(record.name)?", comment: "Confirmation of deleting a bot; the argument is its name"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), role: .cancel) { dismiss() }
                        .disabled(removing)
                }
            }
        }
        .interactiveDismissDisabled(removing)
        .task(id: [reading, model.pairedEpoch]) {
            let epoch = model.pairedEpoch
            review = .loading
            let result = await model.read { api throws(DaemonRequestError) in try await api.agentDeletionReview(record.id) }
            guard !Task.isCancelled, epoch == model.pairedEpoch else { return }
            readFrom = epoch
            review = result
        }
    }

    private func confirm(_ snapshot: BotDeletionReview) {
        guard !removing, readFrom == model.pairedEpoch else { return }
        removing = true
        Task {
            guard readFrom == model.pairedEpoch else { removing = false; dismiss(); return }
            let failure = await model.deleteBot(record.id, revision: snapshot.revision)
            removing = false
            guard readFrom == model.pairedEpoch else { dismiss(); return }
            if let failure {
                // Retry reads a new preview; it never repeats the delete.
                review = .failed(failure)
            } else {
                dismiss()
                deleted()
            }
        }
    }
}

#if DEBUG
/// The real review sheet over the Settings fixture. Cancel and reopen to check no row disappeared.
struct BotDeletionScene: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var showsReview = true

    var body: some View {
        Group {
            if let bot = model.bots.first(where: { $0.id == "ag_scout" }) {
                Button(String(localized: "Delete…", comment: "Context menu of a chat: asks before deleting")) { showsReview = true }
                    .sheet(isPresented: $showsReview) { BotDeletionSheet(record: bot.record, deleted: {}) }
            } else {
                Tone.ground
            }
        }
        .task { await model.loadAgents() }
    }
}
#endif
