import DotEngine
import SwiftUI

/// The full interface owns actions that require special proof or protected input.
func canRespondHere(_ ask: Ask) -> Bool {
    ask.kind != .secret && !ask.isPayment && ask.allowablePayment == nil
}

func reviewText(_ text: String) -> String {
    text.unicodeScalars.map { scalar in
        let properties = scalar.properties
        if properties.isDefaultIgnorableCodePoint || properties.generalCategory == .format {
            return String(format: "<U+%04X>", scalar.value)
        }
        return String(scalar)
    }.joined()
}

struct AskPanel: View {
    let model: Workspace
    let thread: String
    let entry: DockEntry
    let live: Bool
    let count: Int
    @State private var draft = QuestionDraft.empty
    @State private var submitting = false

    private var ask: Ask { entry.ask }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Label("Needs you · \(count)", systemImage: "exclamationmark.circle.fill")
                    .foregroundStyle(.orange).fontWeight(.semibold)
                Spacer()
                Button("Review in full chat") { model.present("#/runs/\(ask.runId)") }
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 8) {
                    Text(reviewText(ask.text)).font(.headline).textSelection(.enabled)
                    if !ask.target.isEmpty {
                        Text(reviewText(ask.target)).font(.body.monospaced()).textSelection(.enabled)
                    }
                    if !ask.flags.isEmpty { Text(ask.flags.joined(separator: " · ")).foregroundStyle(.secondary) }
                    if canRespondHere(ask) && ask.kind == .question { question }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 140).scrollBounceBehavior(.basedOnSize)
            if canRespondHere(ask) {
                HStack {
                    if !live { Text("Waiting for a live connection…").foregroundStyle(.secondary) }
                    Spacer()
                    Button("Decline", role: .destructive) { send(.decision(approval: ask.id, run: ask.runId, thread: thread, approve: false, note: "", remember: false)) }
                    if ask.kind == .question {
                        let answer = submittedAnswers([entry], drafts: [ask.id: draft]).first?.answer
                        Button("Submit") {
                            if let answer { accept(answer) }
                        }.disabled(answer == nil).buttonStyle(.borderedProminent)
                    } else {
                        Button(ask.kind == .handoff ? "I did it" : "Allow once") { accept("") }
                            .buttonStyle(.borderedProminent)
                    }
                }.disabled(!live || submitting || !entry.phase.answerable)
            }
        }
        .padding(14).background(.orange.opacity(0.08), in: .rect(cornerRadius: 12))
    }

    private var question: some View {
        Group {
            ForEach(shownOptions(ask.options), id: \.label) { option in
                Button {
                    draft = draft.picking(option.label, multiple: ask.multiple)
                } label: {
                    HStack {
                        Image(systemName: draft.chosen.contains(option.label) ? "checkmark.circle.fill" : "circle")
                        Text(reviewText(option.label))
                        if option.recommended { Text("Recommended").foregroundStyle(.secondary) }
                    }
                }.buttonStyle(.plain)
                if !option.detail.isEmpty { Text(reviewText(option.detail)).font(.callout).foregroundStyle(.secondary) }
            }
            TextField("Your answer", text: $draft.written, axis: .vertical)
        }
    }

    private func accept(_ note: String) {
        send(.decision(approval: ask.id, run: ask.runId, thread: thread, approve: true, note: note, remember: false))
    }

    private func send(_ action: OutboxItem.Action) {
        submitting = true
        Task {
            await model.perform(action)
            submitting = false
        }
    }
}
