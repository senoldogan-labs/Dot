import DotEngine
import SwiftUI

// Describe what you need, the phone's half of item 2684 (item 2688): the box at the head of the ready-made bots, the
// one-job bot's questions, and the new bot's form its answers open.

/// The longest sentence the daemon reads (`template_match.NEED_CHARS`), as the web's box caps it.
private let needChars: Int = 500

/// The questions of a one-job bot a sentence proposed (item 2688), and the new bot's form its answers open.
private struct OneJobAsk: Identifiable {
    let id: UUID = UUID()
    let need: String
    let name: String
    let questions: [String]
}

private struct OneJobPrefill: Identifiable {
    let id: UUID = UUID()
    let name: String
    let does: String
}

/// At the head of the ready-made bots the owner writes in a sentence what they want a bot for, and Dot's fast model
/// answers with the two or three bots of the gallery that fit, each over its own row with a line on why, whose page
/// makes it as any template's does; **Make a bot for just this** asks the model's questions (three at most) and opens
/// the new bot's form with the proposed name and with the sentence and the answers as what it should do. Nothing is
/// made but by that form's Create.
struct NeedBox: View {
    let shelf: TemplateShelf
    let made: (AgentRecord) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    @State private var need: String = ""
    @State private var found: FoundNeed?
    @State private var looking: Bool = false
    @State private var problem: SettingsFailure?
    @State private var asking: OneJobAsk?
    /// What the questions were answered with, kept until their sheet has closed, so the form opens over its dismissal.
    @State private var answered: OneJobPrefill?
    @State private var prefill: OneJobPrefill?

    /// The sentence a match answered, as it was sent: the field may be edited after Find bots.
    private struct FoundNeed: Equatable {
        let need: String
        let match: TemplateMatch
    }

    private var sentence: String { need.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var findWords: String { String(localized: "Find bots", comment: "Templates: asks the fast model for the bots that fit the sentence (item 2688)") }
    private var lookingWords: String { String(localized: "Looking for the bots that fit…", comment: "Templates: the box waits on the fast model") }
    private var noneFits: String {
        String(localized: "None of the ready-made bots fits this. Make one for just this job.", comment: "Templates: the match found no ready-made bot")
    }

    var body: some View {
        // A stack of its own, so that the two sheets belong to the box and not to each of its parts (a Group's
        // modifiers reach every child).
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            box
            if let problem { FailureBanner(failure: problem, macPlace: agentsOnTheMac, retry: nil) }
            if let found { results(found) }
        }
        .sheet(item: $asking, onDismiss: presentAnswered) { ask in
            NeedAnswersSheet(ask: ask, close: { asking = nil }) { answers in
                answered = OneJobPrefill(name: ask.name, does: oneJobBrief(need: ask.need, questions: ask.questions, answers: answers))
                asking = nil
            }
        }
        .sheet(item: $prefill) { fill in
            NewBotSheet(
                name: fill.name, does: fill.does,
                made: { record in
                    prefill = nil
                    made(record)
                }, close: { prefill = nil })
        }
    }

    /// The box itself: the title and the hint, the sentence's field and Find bots.
    private var box: some View {
        GroupedSection(
            header: String(localized: "Describe what you need", comment: "Templates: the box at the head of the ready-made bots, which takes a sentence (item 2688)"),
            footer: String(
                localized: "Say in a sentence what you want a bot for, and Dot picks the ready-made bots that fit, or makes one for just that job.",
                comment: "Templates: what the sentence does")
        ) {
            VStack(alignment: .leading, spacing: 0) {
                TextField(
                    String(localized: "For example: every morning, tell me which emails need a reply", comment: "Templates: an example sentence for the box"),
                    text: $need, axis: .vertical
                )
                .textRole(.body)
                .lineLimit(2...5)
                .padding(Space.groupedGutter)
                .accessibilityIdentifier("templates.need")
                // The web's box caps the sentence at the length the daemon reads; a long paste is cut, not refused.
                .onChange(of: need) { _, typed in if typed.count > needChars { need = String(typed.prefix(needChars)) } }
                Button { Task { await find() } } label: {
                    HStack(spacing: Space.xs) {
                        if looking { ProgressView() } else { Image(systemName: "sparkles") }
                        Text(looking ? lookingWords : findWords)
                            .lineLimit(1)
                        Spacer(minLength: 0)
                    }
                    .textRole(.body)
                    .frame(maxWidth: .infinity, minHeight: Metric.row, alignment: .leading)
                    .padding(.horizontal, Space.groupedGutter)
                    .contentShape(Rectangle())
                }
                .buttonStyle(RowPressStyle())
                .foregroundStyle(sentence.isEmpty || looking ? Tone.secondary : Tone.text)
                .disabled(sentence.isEmpty || looking)
                .accessibilityIdentifier("templates.need.find")
            }
        }
    }

    /// What the sentence found: its picks over the shelf's own rows, or that none fits, and Make a bot for just this.
    @ViewBuilder private func results(_ found: FoundNeed) -> some View {
        let picked: [PickedTemplate] = pickedTemplates(found.match, shelf: shelf)
        if picked.isEmpty {
            Text(noneFits)
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .padding(.horizontal, Space.xs)
                .accessibilityIdentifier("templates.need.none")
        } else {
            GroupedSection(header: nil, footer: nil) {
                ForEach(picked) { pick in pickRow(pick) }
            }
        }
        Button { makeOne(found) } label: {
            HStack(spacing: Space.xs) {
                Image(systemName: "plus")
                Text(String(localized: "Make a bot for just this", comment: "Templates: opens the new bot's form filled from the sentence (item 2688)"))
            }
            .frame(maxWidth: .infinity)
        }
        .buttonStyle(SecondaryButtonStyle())
        .accessibilityIdentifier("templates.need.make")
    }

    /// A pick: the template's face, name and role, its line on why, and a tap that opens its page as the gallery's rows do.
    private func pickRow(_ pick: PickedTemplate) -> some View {
        NavigationLink {
            BotTemplatePage(template: pick.template, made: made).pushedPageChrome(clearPushes)
        } label: {
            HStack(spacing: Space.s) {
                BotFace(id: pick.template.id, look: pick.template.look, size: 32).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(pick.template.name).textRole(.body).foregroundStyle(Tone.text)
                    Text(pick.template.role).textRole(.footnote).foregroundStyle(Tone.secondary)
                    Text(pick.why).textRole(.footnote).foregroundStyle(Tone.secondary).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: Space.s)
                Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
            }
            .padding(.leading, Space.groupedGutter).padding(.trailing, Space.s).padding(.vertical, Space.s)
            .frame(minHeight: Metric.rowWithDescription)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("templates.need.pick.\(pick.template.id)")
    }

    /// Find bots: one call of the fast model through the Mac, its answers said here as any other failure.
    @MainActor private func find() async {
        let said: String = sentence
        let language: String = AppModel.ownerLanguage
        guard !said.isEmpty, !looking else { return }
        looking = true
        problem = nil
        // A new search's answer replaces the last one; a failure no longer stands under picks that answered another
        // sentence.
        found = nil
        switch await model.write({ api throws(DaemonRequestError) in
            try await api.matchTemplates(need: said, language: language)
        }) {
        case .success(let match): found = FoundNeed(need: said, match: match)
        case .failure(let box): problem = box.failure
        }
        looking = false
    }

    /// Make a bot for just this: its questions first (none: the sentence alone is the brief), then the form.
    private func makeOne(_ found: FoundNeed) {
        if found.match.questions.isEmpty {
            prefill = OneJobPrefill(name: found.match.name, does: oneJobBrief(need: found.need, questions: [], answers: []))
            return
        }
        asking = OneJobAsk(need: found.need, name: found.match.name, questions: found.match.questions)
    }

    /// The form opens once the questions' sheet has closed, not over it.
    private func presentAnswered() {
        guard let answered else { return }
        prefill = answered
        self.answered = nil
    }
}

/// The one-job bot's questions (item 2688): the sentence they are for, a field per question and the line that no secret
/// goes here; Continue hands the answers back, and the new bot's form opens filled. Nothing is made here.
private struct NeedAnswersSheet: View {
    let ask: OneJobAsk
    let close: () -> Void
    let continued: ([String]) -> Void
    @State private var answers: [String]

    init(ask: OneJobAsk, close: @escaping () -> Void, continued: @escaping ([String]) -> Void) {
        self.ask = ask
        self.close = close
        self.continued = continued
        _answers = State(initialValue: ask.questions.map { _ in "" })
    }

    var body: some View {
        NavigationStack {
            SettingsScroll(title: String(localized: "A bot for just this", comment: "Templates: the sheet of the one-job bot's questions (item 2688)")) {
                GroupedSection(header: nil, footer: nil) {
                    Text(ask.need)
                        .textRole(.footnote).foregroundStyle(Tone.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(Space.groupedGutter)
                        .accessibilityIdentifier("needJob.need")
                }
                GroupedSection(
                    header: String(localized: "A few questions", comment: "Templates: the one-job bot's questions"),
                    footer: String(
                        localized: "Never type a password, a code, a card number or an account number here.",
                        comment: "Templates: what the one-job bot's questions never ask for")
                ) {
                    ForEach(ask.questions.indices, id: \.self) { index in
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(ask.questions[index]).textRole(.footnote).foregroundStyle(Tone.secondary)
                            TextField(String(localized: "Your answer", comment: "Template: the field of an answer"), text: $answers[index], axis: .vertical)
                                .textRole(.body)
                                .lineLimit(1...4)
                                // The web caps an answer at the sentence's length too.
                                .onChange(of: answers[index]) { _, typed in
                                    if typed.count > needChars { answers[index] = String(typed.prefix(needChars)) }
                                }
                                .accessibilityIdentifier("needJob.question.\(index)")
                        }
                        .padding(Space.groupedGutter)
                    }
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(role: .close, action: close) { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(role: .confirm) {
                        continued(answers)
                    } label: { AppLabel(String(localized: "Continue", comment: "The one-job bot's questions: goes on to the new bot's form"), systemImage: "checkmark", textStyle: .body) }
                    .accessibilityIdentifier("needJob.continue")
                }
            }
        }
        .presentationDetents([.large])
    }
}
