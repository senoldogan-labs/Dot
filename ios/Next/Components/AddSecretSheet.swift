import DotEngine
import SwiftUI

/// Adds a key, a token or a password to the message being written (item 4421). The value goes to the Mac at once, which
/// holds it for the chat's commands for a day; the message, its draft and this phone keep its name alone.
struct AddSecretSheet: View {
    /// The names of the secrets already on the message.
    let taken: [String]
    let added: (OutgoingAttachment) -> Void

    @Environment(AppModel.self) private var app: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var value: String = ""
    @State private var name: String = ""
    /// The name is what the owner typed, no longer what the value suggested.
    @State private var named: Bool = false
    @State private var showsValue: Bool = false
    @State private var working: Bool = false
    @State private var problem: String?
    @FocusState private var focused: Field?

    private enum Field { case value, name }

    var body: some View {
        NavigationStack {
            SettingsScroll(title: String(localized: "Add a secret", comment: "Composer: the sheet that adds a key or a password to a message")) {
                GroupedSection(
                    header: String(localized: "Value", comment: "Add a secret: the field of the key or password itself"),
                    footer: String(localized: "It stays out of the chat. Your Mac holds it for 24 hours, for this chat's commands alone.", comment: "Add a secret: what happens to the value")
                ) {
                    HStack(spacing: Space.xs) {
                        valueField
                            .textRole(.body).autocorrectionDisabled().textInputAutocapitalization(.never).privacySensitive()
                            .focused($focused, equals: .value).submitLabel(.next).onSubmit { focused = .name }
                            .accessibilityIdentifier("secret.value")
                        Button { showsValue.toggle() } label: {
                            Image(pen: showsValue ? "eye.slash" : "eye").foregroundStyle(Tone.secondary).frame(width: Metric.hit, height: Metric.hit)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(
                            showsValue
                                ? String(localized: "Hide the value", comment: "VoiceOver: hides the secret being typed")
                                : String(localized: "Show the value", comment: "VoiceOver: shows the secret being typed"))
                    }
                    .padding(.leading, Space.groupedGutter).frame(minHeight: Metric.row)
                }
                GroupedSection(
                    header: String(localized: "Name", comment: "Add a secret: the field of the name its commands read it by"),
                    footer: problem ?? nameProblem
                ) {
                    TextField(String("API_KEY"), text: $name)
                        .textRole(.body).autocorrectionDisabled().textInputAutocapitalization(.characters)
                        .focused($focused, equals: .name).submitLabel(.done).onSubmit { Task { await add() } }
                        .padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
                        .accessibilityIdentifier("secret.name")
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                        .disabled(working)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button { Task { await add() } } label: { AppLabel(String(localized: "Add to message", comment: "Add a secret: puts it on the message"), systemImage: "checkmark", textStyle: .body) }
                        .disabled(!ready)
                        .accessibilityIdentifier("secret.add")
                }
            }
        }
        .presentationDetents([.medium, .large])
        .interactiveDismissDisabled(working)
        .onAppear { focused = .value }
        .onDisappear { value = "" }
        .onChange(of: value) { _, now in
            problem = nil
            if !named { name = pastedSecret(now).name ?? "" }
        }
        .onChange(of: name) { _, now in
            problem = nil
            let clean: String = secretName(now)
            if clean != now { name = clean }
            if focused == .name { named = !clean.isEmpty }
        }
    }

    @ViewBuilder private var valueField: some View {
        let hint: String = String(localized: "Paste the secret", comment: "Add a secret: the value field's placeholder")
        if showsValue { TextField(hint, text: $value) } else { SecureField(hint, text: $value) }
    }

    private var ready: Bool {
        !working && !pastedSecret(value).value.isEmpty && isSecretName(name) && !taken.contains(name)
    }

    private var nameProblem: String? {
        if taken.contains(name) { return String(localized: "This message already carries a secret of this name.", comment: "Add a secret: the name is taken") }
        return String(localized: "Dot's commands read the value by this name.", comment: "Add a secret: what the name is for")
    }

    private func add() async {
        guard ready else { return }
        guard let api: DaemonAPI = app.settingsAPI else {
            problem = failureWords(.unreachable)
            return
        }
        working = true
        defer { working = false }
        do {
            let sent: OutgoingAttachment = try await api.addSecret(name: name, value: pastedSecret(value).value)
            // Emptied before the sheet goes: iOS offers to save a filled secure field that leaves the screen.
            value = ""
            added(sent)
            dismiss()
        } catch {
            problem = addSecretFailureWords(error)
        }
    }
}

/// What was pasted as a secret: a line `API_KEY=value` (with or without `export` and quotes) names itself, and a key of
/// a well-known shape is given its usual name. Only capitals with an underscore are such a name: a password may hold a
/// `=` of its own. Pure.
func pastedSecret(_ pasted: String) -> (name: String?, value: String) {
    let line: String = pasted.trimmingCharacters(in: .whitespacesAndNewlines)
    if let match = line.wholeMatch(of: /(?:export\s+)?([A-Z][A-Z0-9]*_[A-Z0-9_]+)=(\S.*)/) {
        let value: Substring = match.2
        let quoted: Bool = value.count > 2 && value.first == value.last && (value.first == "\"" || value.first == "'")
        return (String(match.1), String(quoted ? value.dropFirst().dropLast() : value))
    }
    return (keyPrefixes.first { line.hasPrefix($0.prefix) }?.name, line)
}

/// How the keys of well-known services begin, the longer beginnings first, and the name each usually has.
private let keyPrefixes: [(prefix: String, name: String)] = [
    ("sk-ant-", "ANTHROPIC_API_KEY"), ("sk-or-", "OPENROUTER_API_KEY"), ("sk-", "OPENAI_API_KEY"), ("ghp_", "GITHUB_TOKEN"),
    ("github_pat_", "GITHUB_TOKEN"), ("AIza", "GOOGLE_API_KEY"), ("gsk_", "GROQ_API_KEY"), ("xai-", "XAI_API_KEY"), ("hf_", "HF_TOKEN"),
    ("sk_live_", "STRIPE_SECRET_KEY"), ("sk_test_", "STRIPE_SECRET_KEY"), ("npm_", "NPM_TOKEN"), ("lin_api_", "LINEAR_API_KEY"),
]

/// A key that one edit put into a message (item 4422).
struct PastedKey: Equatable, Sendable {
    let name: String
    let value: String
    /// All that was pasted, and the words before and after the paste.
    let pasted: String
    let before: String
    let giving: String

    /// `words` without what was pasted: as they were, or, edited since, without its first standing. Pure.
    func takenOut(of words: String) -> String {
        if words == giving { return before }
        guard let at: Range<String.Index> = words.range(of: pasted) else { return words }
        return words.replacingCharacters(in: at, with: "")
    }
}

/// Why the Mac did not take a secret, in the owner's language.
func addSecretFailureWords(_ error: DaemonRequestError) -> String {
    error.contextReason == nil ? failureWords(settingsFailure(error)) : secretRefusalWords(error)
}

/// The key one edit put into `before`, giving `now`: a paste that is a key of a well-known service and nothing else, alone
/// or as `NAME=key`. A question in the middle of an ordinary paste costs more than a key missed, so the key must be long
/// and look random: letters of both cases and a digit. Typing never comes here, as it adds a letter at a time. Pure.
func keyPasted(into before: String, giving now: String) -> PastedKey? {
    guard now.utf8.count >= before.utf8.count + 30 else { return nil }
    let start: String.Index = zip(before.indices, now.indices).first { before[$0] != now[$1] }?.1
        ?? now.index(now.startIndex, offsetBy: before.count)
    let length: Int = now.count - before.count
    guard length > 0, let end: String.Index = now.index(start, offsetBy: length, limitedBy: now.endIndex), String(now[..<start]) + now[end...] == before
    else { return nil }
    let words: String = String(now[start..<end])
    let pasted: (name: String?, value: String) = pastedSecret(words)
    guard let name: String = pasted.name, keyPrefixes.contains(where: { pasted.value.hasPrefix($0.prefix) }), pasted.value.count >= 30,
        pasted.value.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }),
        pasted.value.contains(where: \.isLowercase), pasted.value.contains(where: \.isUppercase) || pasted.value.hasPrefix("sk-or-"), pasted.value.contains(where: \.isNumber)
    else { return nil }
    return PastedKey(name: name, value: pasted.value, pasted: words, before: before, giving: now)
}

/// `name`, or with the first number after it that no secret of the message has. Pure.
func freeSecretName(_ name: String, taken: Set<String>) -> String {
    guard taken.contains(name) else { return name }
    return (2...).lazy.map { "\(name)_\($0)" }.first { !taken.contains($0) } ?? name
}

/// `typed` as a name may be: capitals, digits and underscores. Pure.
func secretName(_ typed: String) -> String {
    String(typed.uppercased(with: Locale(identifier: "en_US_POSIX")).map { $0 == " " || $0 == "-" ? "_" : $0 }.filter { $0 == "_" || ($0.isASCII && ($0.isLetter || $0.isNumber)) })
}

/// Whether the Mac takes `name` (`held_secrets.checked_name`; the names a shell reads are its own to refuse). Pure.
func isSecretName(_ name: String) -> Bool {
    name.wholeMatch(of: /[A-Z][A-Z0-9_]{1,63}/) != nil
}
