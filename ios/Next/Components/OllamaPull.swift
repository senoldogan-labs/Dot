import DotEngine
import SwiftUI

/// The Ollama on the Mac in a model list (item 2203, the web's `ollamapull.js`): its section stays whenever its server
/// answered, with "No chat model on this Mac's Ollama — pull one" when it has none the list offers, each model the
/// Mac's configuration names that it lacks as "Not on this Mac" with a Pull, then "Pull a model…". A pull opens
/// `OllamaPullSheet`; once a model is pulled, `pulled()` reads the models again.
struct OllamaPullCard: View {
    let section: OllamaPullSection
    let pulled: () -> Void
    @State private var asking: OllamaPullAsk?

    var body: some View {
        InsetSection(header: String(localized: "Ollama on this Mac", comment: "Model picker section: the Mac's Ollama, what it lacks and its Pull")) {
            if section.noChatModel {
                Text(String(localized: "No chat model on this Mac's Ollama — pull one.", comment: "Model picker: the Mac's Ollama answered but has no model that can chat"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary)
                    .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("ollamaPull.noChatModel")
            }
            ForEach(section.missing, id: \.self) { name in missingRow(name) }
            Button { asking = OllamaPullAsk(name: "") } label: {
                HStack(spacing: Space.s) {
                    Image(systemName: "arrow.down.circle").foregroundStyle(Tone.text).frame(minWidth: Metric.iconSlot).accessibilityHidden(true)
                    Text(String(localized: "Pull a model…", comment: "Model picker: opens the sheet that pulls a model into the Mac's Ollama"))
                        .textRole(.body).foregroundStyle(Tone.text)
                    Spacer(minLength: Space.xs)
                }
                .padding(.horizontal, Space.groupedGutter)
                .frame(minHeight: Metric.row)
                .contentShape(Rectangle())
            }
            .buttonStyle(RowPressStyle())
            .accessibilityIdentifier("ollamaPull.other")
        }
        .sheet(item: $asking) { ask in
            OllamaPullSheet(name: ask.name, missing: section.missing, pulled: pulled)
        }
    }

    /// A model the configuration names that the Mac lacks: its name, "Not on this Mac", and its Pull.
    private func missingRow(_ name: String) -> some View {
        HStack(spacing: Space.s) {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(verbatim: name).textRole(.body).foregroundStyle(Tone.text).lineLimit(2)
                Text(String(localized: "Not on this Mac", comment: "Model picker: a model the Mac's configuration names that its Ollama no longer has"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary)
            }
            Spacer(minLength: Space.xs)
            Button(String(localized: "Pull", comment: "Model picker: pulls a model into the Mac's Ollama")) { asking = OllamaPullAsk(name: name) }
                .buttonStyle(SecondaryButtonStyle())
                .accessibilityLabel(String(localized: "Pull \(name)", comment: "VoiceOver: pulls a model into the Mac's Ollama; the argument is its name"))
                .accessibilityIdentifier("ollamaPull.missing")
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, Space.xs)
        .frame(minHeight: Metric.rowWithDescription)
    }
}

/// The name a pull sheet opens with ("" to type one).
struct OllamaPullAsk: Identifiable {
    let name: String
    var id: String { name }
}

/// The pull of a model into the Mac's Ollama: the name, typed or picked from the suggested ones, and once Pull is
/// pressed the progress the Mac reads from Ollama, until the model is pulled (the sheet closes and the models are read
/// again) or why not. The pull runs on the Mac: closing the sheet does not stop it.
struct OllamaPullSheet: View {
    let missing: [String]
    let pulled: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var name: String
    @State private var pull: OllamaPull?
    @State private var problem: String?
    @State private var pulling: Bool = false

    init(name: String, missing: [String], pulled: @escaping () -> Void) {
        self.missing = missing
        self.pulled = pulled
        _name = State(initialValue: name)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Space.xl) {
                    Text(String(localized: "Dot asks the Ollama on your Mac to download the model. A cloud model (its name ends in cloud) runs on ollama.com and takes little room.", comment: "Pull sheet: what a pull does"))
                        .textRole(.footnote).foregroundStyle(Tone.secondary)
                    TextField(String(localized: "Model name", comment: "Pull sheet: the field of the model's name"), text: $name)
                        .textRole(.body).foregroundStyle(Tone.text)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        .padding(.horizontal, Space.m).frame(minHeight: Metric.row)
                        .background(Tone.card, in: rounded(Radius.section))
                        .disabled(pulling)
                        .accessibilityIdentifier("ollamaPull.name")
                    InsetSection(header: String(localized: "Suggested models", comment: "Pull sheet: the names it offers")) {
                        ForEach(ollamaPullSuggestions(missing), id: \.self) { one in
                            Button { name = one } label: {
                                HStack {
                                    Text(verbatim: one).textRole(.body).foregroundStyle(Tone.text)
                                    Spacer(minLength: Space.xs)
                                    Image(systemName: "checkmark").foregroundStyle(Tone.text).opacity(ollamaPullName(name) == one ? 1 : 0).accessibilityHidden(true)
                                }
                                .padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row).contentShape(Rectangle())
                            }
                            .buttonStyle(RowPressStyle())
                            .disabled(pulling)
                            .accessibilityAddTraits(ollamaPullName(name) == one ? [.isSelected] : [])
                        }
                    }
                    if let pull { progress(pull) }
                    if let problem { Notice(tone: .failure, message: problem, dismiss: nil).accessibilityIdentifier("ollamaPull.problem") }
                }
                .padding(.horizontal, Space.gutter)
                .padding(.vertical, Space.s)
                .readableColumn()
            }
            .background(Tone.sheet)
            .navigationTitle(String(localized: "Pull a model into Ollama", comment: "Title of the sheet that pulls a model into the Mac's Ollama"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes the sheet"), systemImage: "xmark", textStyle: .body) }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button { Task { await start() } } label: { AppLabel(String(localized: "Pull", comment: "Model picker: pulls a model into the Mac's Ollama"), systemImage: "arrow.down", textStyle: .body) }
                        .disabled(pulling || ollamaPullName(name).isEmpty)
                        .accessibilityIdentifier("ollamaPull.start")
                }
            }
        }
        .presentationDetents([.large])
        .presentationBackground(Tone.sheet)
        .tint(Tone.text)
    }

    /// Ollama's step and, once the part's size is known, how far it has come.
    private func progress(_ pull: OllamaPull) -> some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            if let fraction = ollamaPullFraction(pull) {
                ProgressView(value: fraction)
            } else {
                ProgressView().frame(maxWidth: .infinity, alignment: .leading)
            }
            Text(verbatim: pull.status).textRole(.footnote).foregroundStyle(Tone.secondary).tabularNumbers()
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("ollamaPull.progress")
    }

    /// Ask the Mac to pull the model, then read the progress until it ends.
    private func start() async {
        let asked: String = ollamaPullName(name)
        pulling = true
        problem = nil
        defer { pulling = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.pullOllamaModel(asked) }) {
        case .failure(let box):
            problem = failureWords(box.failure, macPlace: String(localized: "Settings › AI services", comment: "Where on the Mac: the AI services page"))
            return
        case .success(let started):
            pull = started
        }
        while let now = pull, !now.done {
            // The sheet closed: the pull goes on on the Mac, and nothing is left to show it.
            do { try await Task.sleep(for: .milliseconds(700)) } catch { return }
            switch await model.read({ api throws(DaemonRequestError) in try await api.ollamaPulls() }) {
            case .loaded(let pulls):
                // The Mac's Dot restarted since: the pull is no longer its own to tell.
                guard let found = pulls.first(where: { $0.model == now.model }) else {
                    problem = String(localized: "Your Mac no longer knows of the pull of \(asked). Pull it again.", comment: "Pull sheet: the Mac's Dot restarted and lost the pull; the argument is the model")
                    return
                }
                pull = found
            case .failed(let failure):
                problem = failureWords(failure, macPlace: String(localized: "Settings › AI services", comment: "Where on the Mac: the AI services page"))
                return
            case .loading: break
            }
        }
        if let error = pull?.error {
            // The bar of a pull that broke would read as one still going: the failure is said alone.
            pull = nil
            problem = String(localized: "\(asked) could not be pulled: \(error)", comment: "Pull sheet: the pull failed; the first argument is the model, the second Ollama's words")
            return
        }
        pulled()
        dismiss()
    }
}
