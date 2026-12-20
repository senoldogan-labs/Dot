import DotEngine
import Foundation

// The chat's settings sheet (PLAN §24, owner-refs/ref-model-picker-1/2.png), its pure rules: which models show in which
// group and order, what a pick of a model does to the level and the speed, and the owner's favourites and hidden models
// kept on this phone (the web keeps its favourites in the browser the same way, `modelpicker.js`).

/// What the sheet edits: the chat's choices (`PATCH /threads/{id}` for a chat that exists, `POST /runs` for a new one),
/// and for the next message alone "plan first" and a choice for one message (`once`, `ultrathink` or `ultracode`, item
/// 251; `nil` for none).
struct ChatSettingsDraft: Equatable, Sendable {
    var choices: ChatChoices
    var planFirst: Bool
    var once: String?
}

/// The modes a message may ask for (`ChatMode`), as the web's composer offers them (`MESSAGE_MODES`, choices.js): Auto
/// first (item 495: the message's own words settle it), then each mode by name, with the web's words.
enum ChatModeChoice: String, CaseIterable, Sendable {
    case auto
    case task
    case chat
    case research

    var title: String {
        switch self {
        case .auto: String(localized: "Auto", comment: "Chat mode: the message's own words settle the mode")
        case .task: String(localized: "Task", comment: "Chat mode: Dot does the job on the Mac")
        case .chat: String(localized: "Chat", comment: "Chat mode: Dot talks it through")
        case .research: String(localized: "Research", comment: "Chat mode: Dot looks things up and changes nothing")
        }
    }

    var hint: String {
        switch self {
        case .auto: String(localized: "Dot decides: it only looks when you ask it to look, and otherwise does the job", comment: "Chat mode Auto, its hint")
        case .task: String(localized: "Do the job from start to finish on this Mac", comment: "Chat mode Task, its hint")
        case .chat: String(localized: "Talk it through; Dot still uses apps and files when that helps", comment: "Chat mode Chat, its hint")
        case .research: String(localized: "Look things up and report back. Changes nothing", comment: "Chat mode Research, its hint")
        }
    }

    var systemImage: String {
        switch self {
        case .auto: "sparkles"
        case .task: "target"
        case .chat: "bubble.left"
        case .research: "magnifyingglass"
        }
    }

    /// The mode a chat's choices hold; a mode this app does not know reads as Auto.
    static func of(_ choices: ChatChoices) -> ChatModeChoice { ChatModeChoice(rawValue: choices.mode) ?? .auto }
}

/// The models a run of a mode can start on (the web's `modeGroups`): a task, research or Auto needs a model that calls
/// tools; a chat takes any model that chats.
enum RunModels: Sendable {
    case tools
    case chat

    static func of(_ choices: ChatChoices) -> RunModels { choices.mode == "chat" ? .chat : .tools }

    func admits(_ option: ModelOption) -> Bool {
        switch self {
        case .tools: option.tools != false
        case .chat: true
        }
    }
}

/// The choices after the owner picked a mode (the web's `pickMode`): a chat leaves goal mode to the daemon, and a model
/// that only chats goes back to the daemon's main for any other mode (`dropChatOnlyModel`), with the level and speed
/// that model then has (the configured level, standard speed).
func choosing(_ mode: ChatModeChoice, in choices: ChatChoices, providers: [ProviderModels]) -> ChatChoices {
    let next: ChatChoices = choices.with(mode: mode.rawValue)
    guard mode != .chat, let ref = next.model else { return next }
    let option: ModelOption? = providers.filter { $0.error == nil }.flatMap(\.models).first { $0.ref == ref }
    guard let option, !RunModels.tools.admits(option) else { return next }
    return next.with(model: nil, effort: nil).with(speed: "standard")
}

/// The choice for one message the model offers, else `nil` (the web's `onceFor`: a choice the new model lacks is put
/// away, not kept for another model).
func fittingOnce(_ once: String?, efforts: [String]) -> String? {
    guard let once, let choice = OneMessage(rawValue: once) else { return nil }
    return OneMessage.offered(efforts: efforts).contains(choice) ? choice.rawValue : nil
}

/// What the next message goes with as its choice for one message: the one armed in the chat's settings, else the one its
/// words name (item 259) when the model offers it; `nil` for none.
func messageOnce(armed: String?, typed text: String, efforts: [String]) -> String? {
    armed ?? fittingOnce(OneMessage.typed(in: text)?.rawValue, efforts: efforts)
}

/// A choice for one message by name, with what it does, as the web's `ONE_MESSAGE` says it.
func oneMessageTitle(_ choice: OneMessage) -> String {
    switch choice {
    case .ultrathink: String(localized: "Ultrathink", comment: "Choice for one message: the model's Max reasoning for this message only")
    case .ultracode: String(localized: "Ultracode", comment: "Choice for one message: Extra high, its parts given to helpers")
    }
}

func oneMessageHint(_ choice: OneMessage) -> String {
    switch choice {
    case .ultrathink: String(localized: "Max reasoning for this message only", comment: "Choice for one message Ultrathink, its hint")
    case .ultracode:
        String(
            localized: "Extra high for this message only, its independent parts given to helpers that work at the same time",
            comment: "Choice for one message Ultracode, its hint")
    }
}

/// The search's filter button: every model, the favourites alone, or the free ones.
enum ModelFilter: String, CaseIterable, Sendable {
    case all
    case favourites
    case free
}

/// One model row of the sheet.
struct ModelRow: Equatable, Sendable, Identifiable {
    let option: ModelOption
    let isDefault: Bool
    let isFavourite: Bool
    let isHidden: Bool
    var id: String { option.ref }
}

/// One provider's group: its models, favourites first, then in the daemon's order.
struct ModelGroup: Equatable, Sendable, Identifiable {
    let provider: String
    let rows: [ModelRow]
    var id: String { provider }
}

/// What the owner keeps on this phone about the models: the favourites (☆) and the hidden ones, by reference.
struct ModelMarks: Equatable, Sendable {
    var favourites: [String]
    var hidden: [String]

    static let favouritesKey: String = "models.favourites"
    static let hiddenKey: String = "models.hidden"

    static func read(_ defaults: UserDefaults) -> ModelMarks {
        ModelMarks(favourites: defaults.stringArray(forKey: favouritesKey) ?? [], hidden: defaults.stringArray(forKey: hiddenKey) ?? [])
    }

    func write(_ defaults: UserDefaults) {
        defaults.set(favourites, forKey: Self.favouritesKey)
        defaults.set(hidden, forKey: Self.hiddenKey)
    }

    /// The same marks with `ref` starred or unstarred.
    func togglingFavourite(_ ref: String) -> ModelMarks {
        ModelMarks(favourites: favourites.contains(ref) ? favourites.filter { $0 != ref } : favourites + [ref], hidden: hidden)
    }

    func togglingHidden(_ ref: String) -> ModelMarks {
        ModelMarks(favourites: favourites, hidden: hidden.contains(ref) ? hidden.filter { $0 != ref } : hidden + [ref])
    }
}

/// The groups the sheet shows. Only the models `use` admits (a task needs tools, a chat any model; a daemon that does
/// not say keeps the model); a provider that failed to list or lists none is left out. Hidden models are left out unless the owner
/// manages them (or one is the chat's model now); the search keeps a model whose name or reference holds every word;
/// the filter keeps the favourites or the free ones. Favourites come first in their group.
func modelGroups(
    _ providers: [ProviderModels], use: RunModels, marks: ModelMarks, defaultRef: String?, chosenRef: String?, showsHidden: Bool, query: String,
    filter: ModelFilter
) -> [ModelGroup] {
    // Folded as Settings' search folds (case, accents, the Turkish dotless i); a word may match the provider's name.
    let words: [String] = searchWords(query)
    return providers.compactMap { provider in
        guard provider.error == nil else { return nil }
        let providerWords: [String] = searchWords(providerTitle(provider.provider) + " " + provider.provider)
        let rows: [ModelRow] = provider.models.compactMap { option in
            guard use.admits(option) else { return nil }
            let hidden: Bool = marks.hidden.contains(option.ref)
            if hidden, !showsHidden, option.ref != chosenRef { return nil }
            let text: [String] = providerWords + searchWords(option.label + " " + option.ref)
            guard words.allSatisfy({ word in text.contains { $0.hasPrefix(word) } }) else { return nil }
            let favourite: Bool = marks.favourites.contains(option.ref)
            switch filter {
            case .all: break
            case .favourites: if !favourite { return nil }
            case .free: if option.free != true { return nil }
            }
            return ModelRow(option: option, isDefault: option.ref == defaultRef, isFavourite: favourite, isHidden: hidden)
        }
        guard !rows.isEmpty else { return nil }
        let ordered: [ModelRow] = rows.filter(\.isFavourite) + rows.filter { !$0.isFavourite }
        return ModelGroup(provider: provider.provider, rows: ordered)
    }
}

/// The models at the top of the sheet: the chosen one, then the ones picked last (newest first), each once, only those
/// the daemon still offers and the groups would show (those `use` admits; a hidden one only while hidden models are managed, or when
/// it is the chosen one); at most `limit`.
func recentRows(
    _ providers: [ProviderModels], use: RunModels, recent: [String], chosenRef: String?, defaultRef: String?, marks: ModelMarks, showsHidden: Bool,
    limit: Int
) -> [ModelRow] {
    let offered: [String: ModelOption] = Dictionary(
        providers.filter { $0.error == nil }.flatMap(\.models).map { ($0.ref, $0) }, uniquingKeysWith: { first, _ in first })
    var seen: Set<String> = []
    let refs: [String] = ([chosenRef].compactMap { $0 } + recent).filter { seen.insert($0).inserted }
    return refs.compactMap { ref in
        guard let option = offered[ref], use.admits(option) else { return nil }
        let hidden: Bool = marks.hidden.contains(ref)
        if hidden, !showsHidden, ref != chosenRef { return nil }
        return ModelRow(option: option, isDefault: ref == defaultRef, isFavourite: marks.favourites.contains(ref), isHidden: hidden)
    }
    .prefix(limit).map { $0 }
}

/// The providers that listed no model, with the daemon's reason (no key, not installed, refused).
func failedProviders(_ providers: [ProviderModels]) -> [(provider: String, why: String)] {
    providers.compactMap { provider in provider.error.map { (provider.provider, $0) } }
}

/// What a new chat keeps on this phone until it is changed again, as the web keeps it in the browser (`HOME_KEPT`,
/// `views/runs.js`): a reasoning level per model, fast mode, an approval mode and goal mode. The new chat's own choices
/// (its mode, model, choice for one message and plan first) are not here: they ride with its draft (`PhoneDraft`), per
/// bot or team, and are put away once a message goes. Nothing here is sent to the Mac as a setting; the values only
/// open a new chat, and go with its first message as that chat's choices. Unpairing clears them with the drafts: they
/// hold a permission choice.
struct StandingChoices: Equatable, Sendable {
    var efforts: [String: String] = [:]
    var speed: String = "standard"
    var approvals: String?
    var goalMode: Bool?

    private static let effortPrefix: String = "effort."
    private static let speedKey: String = "speed"
    private static let approvalsKey: String = "approvals"
    private static let goalModeKey: String = "goalMode"

    static func read(_ defaults: UserDefaults) -> StandingChoices {
        var efforts: [String: String] = [:]
        for (key, value) in defaults.dictionaryRepresentation() where key.hasPrefix(effortPrefix) {
            if let level = value as? String, !level.isEmpty { efforts[String(key.dropFirst(effortPrefix.count))] = level }
        }
        let approvals: String? = defaults.string(forKey: approvalsKey)
        return StandingChoices(
            efforts: efforts, speed: defaults.string(forKey: speedKey) == "fast" ? "fast" : "standard",
            approvals: approvals.flatMap { ApprovalChoice(rawValue: $0) }?.rawValue,
            goalMode: defaults.object(forKey: goalModeKey) as? Bool)
    }

    func write(_ defaults: UserDefaults) {
        for key in defaults.dictionaryRepresentation().keys where key.hasPrefix(Self.effortPrefix) {
            if efforts[String(key.dropFirst(Self.effortPrefix.count))] == nil { defaults.removeObject(forKey: key) }
        }
        for (ref, level) in efforts { defaults.set(level, forKey: Self.effortPrefix + ref) }
        defaults.set(speed, forKey: Self.speedKey)
        if let approvals { defaults.set(approvals, forKey: Self.approvalsKey) } else { defaults.removeObject(forKey: Self.approvalsKey) }
        if let goalMode { defaults.set(goalMode, forKey: Self.goalModeKey) } else { defaults.removeObject(forKey: Self.goalModeKey) }
    }

    static func erase(_ defaults: UserDefaults) {
        for key in defaults.dictionaryRepresentation().keys where key.hasPrefix(effortPrefix) { defaults.removeObject(forKey: key) }
        for key in [speedKey, approvalsKey, goalModeKey] { defaults.removeObject(forKey: key) }
    }

    /// What a new chat opens with: its draft's own choices over the standing ones, a fresh chat on Auto and the
    /// daemon's model. A level the model no longer offers, a choice for one message it lacks and fast mode on a model
    /// without it are left out, as the web leaves them; a model that only chats goes back to the daemon's main for
    /// any other mode. Until the models are read the kept values stand as kept.
    func opening(with draft: PhoneDraft, providers: [ProviderModels], defaultModel: String?) -> ChatSettingsDraft {
        let mode: ChatModeChoice = draft.mode.flatMap(ChatModeChoice.init(rawValue:)) ?? .auto
        func option(_ ref: String?) -> ModelOption? { providers.filter { $0.error == nil }.flatMap(\.models).first { $0.ref == ref } }
        var model: String? = draft.model
        var chosen: ModelOption? = option(model ?? defaultModel)
        // A model the daemon no longer offers goes back to its main, once some provider listed its models; until
        // then, and while every provider failed, the kept model stands.
        if model != nil, chosen == nil, providers.contains(where: { $0.error == nil && !$0.models.isEmpty }) {
            model = nil
            chosen = option(defaultModel)
        }
        if mode != .chat, model != nil, chosen?.tools == false {
            model = nil
            chosen = option(defaultModel)
        }
        let kept: String? = (model ?? defaultModel).flatMap { efforts[$0] }
        let effort: String? = chosen.map { option in kept.flatMap { option.efforts.contains($0) ? $0 : nil } } ?? kept
        let once: String? = chosen.map { fittingOnce(draft.once, efforts: $0.efforts) } ?? draft.once.flatMap(OneMessage.init(rawValue:))?.rawValue
        let choices: ChatChoices = ChatChoices(
            mode: mode.rawValue, model: model, effort: effort, speed: chosen.map { $0.fastMode == true ? speed : "standard" } ?? speed,
            // Goal mode and plan first stand in a chat too, though a chat sends neither: switching the mode in the
            // sheet shows them again instead of clearing what was kept.
            approvals: approvals, goalMode: goalMode)
        return ChatSettingsDraft(choices: choices, planFirst: draft.planFirst == true, once: once)
    }

    /// The choices with this model's kept level and the standing speed, for a model picked in a new chat's sheet:
    /// the web reads the level saved for the model picked, so picking one never overwrites its kept level with the
    /// level carried over, and a fast-capable model picked after one without it keeps fast mode.
    func applying(to choices: ChatChoices, model option: ModelOption) -> ChatChoices {
        let kept: String? = efforts[option.ref].flatMap { option.efforts.contains($0) && $0 != option.defaultEffort ? $0 : nil }
        return choices.with(model: choices.model, effort: kept).with(speed: option.fastMode == true ? speed : "standard")
    }

    /// The standing choices after the owner confirmed a new chat's settings. A level left to the model (none picked,
    /// or its own default) is kept as none, so a later change of the model's default still applies; picking "Dot's
    /// setting" clears the kept approvals the same way. What the pick could not show never erases a kept value: fast
    /// mode on a model without it, goal mode in chat mode, and the level of a model with none to choose (or not read).
    func keeping(_ picked: ChatSettingsDraft, providers: [ProviderModels], defaultModel: String?) -> StandingChoices {
        var next: StandingChoices = self
        let ref: String? = picked.choices.model ?? defaultModel
        let option: ModelOption? = providers.flatMap(\.models).first { $0.ref == ref }
        if let ref, let option, option.efforts.count >= 2 {
            if let effort = picked.choices.effort, effort != option.defaultEffort, option.efforts.contains(effort) {
                next.efforts[ref] = effort
            } else {
                next.efforts[ref] = nil
            }
        }
        if option?.fastMode == true { next.speed = picked.choices.speed }
        next.approvals = picked.choices.approvals
        if picked.choices.mode != "chat" { next.goalMode = picked.choices.goalMode }
        return next
    }
}

/// The models picked last, newest first, kept on the phone.
enum RecentModels {
    static let key: String = "models.recent"

    static func read(_ defaults: UserDefaults) -> [String] { defaults.stringArray(forKey: key) ?? [] }

    /// The list after `ref` was picked: first, once, at most eight.
    static func adding(_ ref: String, to recent: [String]) -> [String] {
        Array(([ref] + recent.filter { $0 != ref }).prefix(8))
    }
}

/// The model a run of these choices uses: the one picked, else the daemon's main.
func effectiveModel(_ choices: ChatChoices, defaultRef: String?) -> String? { choices.model ?? defaultRef }

/// The choices a chat's next follow-up starts with: those kept for it, else what its last run of its own ran on
/// (`ownRuns`): in a helper's own chat that is the helper's run, which has a parent (item 2290: a helper's chat showed and
/// sent the daemon's default model, though the helper ran on another).
func followUpChoices(kept: ChatChoices?, runs: [RunRecord], helperRunIds: [String]) -> ChatChoices {
    if let kept { return kept }
    let last: RunRecord? = ownRuns(in: runs, helperRunIds: helperRunIds).last
    return ChatChoices.daemons.with(model: last?.model, effort: last?.effort)
}

/// The choices after the owner picked a model: its own default level when the level held is not one it has, standard
/// speed when it has no fast mode.
func picking(_ option: ModelOption, in choices: ChatChoices) -> ChatChoices {
    let effort: String? =
        if let held = choices.effort, option.efforts.contains(held) { held } else { option.efforts.count < 2 ? nil : option.defaultEffort }
    let picked: ChatChoices = choices.with(model: option.ref, effort: effort)
    return option.fastMode == true ? picked : picked.with(speed: "standard")
}

/// The approval modes a chat can run under (`[policy] approvals`, strictest first), as the web's run modes name them.
/// Free mode is the owner's switch for all of Dot (item 922), not a chat's choice, so it is not here.
enum ApprovalChoice: String, CaseIterable, Sendable {
    case supervised
    case ask
    case auto
    case yolo

    var title: String {
        switch self {
        case .supervised: String(localized: "Supervised", comment: "Approval mode: the owner approves every change")
        case .ask: String(localized: "Auto-accept edits", comment: "Approval mode: edits go ahead, the rest is asked")
        case .auto: String(localized: "Auto", comment: "Approval mode: a second AI answers for the owner")
        case .yolo: String(localized: "Ask only to pay", comment: "Approval mode yolo: asks only before a payment")
        }
    }

    var hint: String {
        switch self {
        case .supervised: String(localized: "You approve every change: files, commands, clicks, messages", comment: "Approval mode supervised, its hint")
        case .ask: String(localized: "Edits and everyday work go ahead; Dot asks you about the rest", comment: "Approval mode ask, its hint")
        case .auto: String(localized: "A second AI answers for you; you are asked only what it is unsure about", comment: "Approval mode auto, its hint")
        case .yolo: String(localized: "Dot asks only before a payment. A task you started by voice also waits for your tap before it sends, posts, puts live or deletes", comment: "Approval mode yolo, its hint")
        }
    }
}

/// A reasoning level's name (`off`, `low`, …, `max`) as the sheet says it.
func effortTitle(_ effort: String) -> String {
    switch effort {
    case "off": String(localized: "Off", comment: "Reasoning level: none")
    case "on": String(localized: "On", comment: "Reasoning level: on, no levels")
    case "minimal": String(localized: "Minimal", comment: "Reasoning level")
    case "low": String(localized: "Low", comment: "Reasoning level")
    case "medium": String(localized: "Medium", comment: "Reasoning level")
    case "high": String(localized: "High", comment: "Reasoning level")
    case "xhigh": String(localized: "Extra high", comment: "Reasoning level")
    case "max": String(localized: "Max", comment: "Reasoning level")
    default: effort.capitalized
    }
}

/// A provider's name as the group header says it, the web's own (`providers.js` LABELS); the daemon's id otherwise.
func providerTitle(_ provider: String) -> String {
    switch provider {
    case "openai": "OpenAI"
    case "anthropic": "Anthropic"
    case "opencode_go": "OpenCode Go"
    case "openrouter": "OpenRouter"
    case "google": "Google"
    case "antigravity": "Google Antigravity"
    case "opencode": "OpenCode"
    case "claude_code": "Claude Code"
    case "ollama": "Ollama"
    case "typesafe": "TypeSafe"
    default: provider
    }
}

/// The provider a model reference belongs to: the group of the daemon's list that holds it, else the reference's own
/// prefix ("claude_code:opus" → "claude_code"; a reference with none: empty, which wears the generic mark).
func providerOfModel(_ ref: String, in options: [ProviderModels]) -> String {
    if let group = options.first(where: { $0.models.contains { $0.ref == ref } }) { return group.provider }
    return ref.contains(":") ? String(ref.split(separator: ":", maxSplits: 1)[0]) : ""
}

/// A model's name without its provider's name in front ("Anthropic · Opus 5.5", "Claude Code: Opus" and "Anthropic / Opus"
/// give "Opus 5.5" and "Opus"): the provider's mark stands beside it. Only a separator ends the provider's name: ":", "/" or
/// "·", or a dash with a space on both sides. A label that does not start so ("Mistral Large", "Mistral-Large" of the
/// provider Mistral are models' own names), or is no more than the provider's name, is kept (pure).
func modelNameWithoutProvider(_ label: String, provider: String) -> String {
    let title: String = providerTitle(provider)
    guard !title.isEmpty, let range = label.range(of: title, options: [.anchored, .caseInsensitive]) else { return label }
    let afterName: Substring = label[range.upperBound...]
    let tail: Substring = afterName.drop { $0 == " " }
    guard let mark = tail.first else { return label }
    let spaced: Bool = afterName.first == " " && tail.dropFirst().first == " "
    let separates: Bool = "·:/".contains(mark) || (spaced && "-–—".contains(mark))
    guard separates else { return label }
    let rest: Substring = tail.dropFirst().drop { $0 == " " }
    return rest.isEmpty ? label : String(rest)
}

/// What the expanded composer's chip says in grey after the model's name: the mode when one is named, then its level (or
/// the choice for one message armed, which stands for the level of the next message, as on the web's Reasoning pill) and
/// "Fast" when fast mode is on ("Research · Medium Fast"); `nil` when none (pure).
func chipDetail(mode: ChatModeChoice, effort: String?, once: String?, fast: Bool) -> String? {
    let boost: String? = once.flatMap(OneMessage.init(rawValue:)).map(oneMessageTitle)
    let level: [String] = [boost ?? effort.map(effortTitle), fast ? String(localized: "Fast", comment: "The composer's model chip: fast mode is on") : nil].compactMap { $0 }
    // The mode when one is named, as the web's phone pill says it (item 1121); Auto, the words' own, is not said.
    let parts: [String] = [mode == .auto ? nil : mode.title, level.isEmpty ? nil : level.joined(separator: " ")].compactMap { $0 }
    return parts.isEmpty ? nil : parts.joined(separator: " · ")
}

/// What the composer's model chip draws for a model (item 1992): its provider's mark, except for a model of a family this
/// app has no mark of that OpenRouter or Ollama host (DeepSeek, Kimi, GLM, Qwen, MiniMax), which wore the gateway's mark:
/// those get a neutral symbol. OpenCode's own providers (`opencode`, `opencode_go`) always wear OpenCode's mark, whatever
/// model they serve (the owner, 2026-11-28: the chip of an OpenCode model showed no OpenCode icon).
enum ModelMark: Equatable {
    case asset(String)
    case symbol(String)
}

func modelMark(ref: String, provider: String) -> ModelMark {
    let gateways: Set<String> = ["openrouter", "ollama"]
    let name: String = (ref.split(separator: ":", maxSplits: 1).last.map(String.init) ?? ref).split(separator: "/").last.map(String.init) ?? ref
    let families: [String] = ["deepseek", "kimi", "glm", "qwen", "minimax"]
    if gateways.contains(provider), families.contains(where: { name.lowercased().hasPrefix($0) }) { return .symbol("sparkles") }
    return .asset(providerMarkAsset(provider))
}

/// The asset of a provider's mark (`Resources/Assets.xcassets/provider-*`, the web's `static/icons/providers`): Zen's
/// free models wear OpenCode Go's, the Claude plan Anthropic's, Antigravity Google's; the rest the generic one.
func providerMarkAsset(_ provider: String) -> String {
    switch provider {
    case "anthropic", "claude_code": "provider-anthropic"
    case "openai": "provider-openai"
    case "google", "antigravity": "provider-google"
    case "opencode", "opencode_go": "provider-opencode_go"
    case "openrouter": "provider-openrouter"
    case "ollama": "provider-ollama"
    default: "provider-generic"
    }
}

/// The Ollama on the Mac in a model list (item 2203): shown whenever its server answered, though it has no model the list
/// offers, with the models the Mac's configuration names that it lacks, each with a Pull.
struct OllamaPullSection: Equatable, Sendable {
    /// It has no model that can use actions: the list says so above its Pull.
    let noChatModel: Bool
    let missing: [String]
}

/// The provider id of Ollama, as the daemon names it.
let ollamaProvider: String = "ollama"

/// What a model list shows under the Ollama on the Mac, or `nil` when it did not answer, is not on the Mac, or the
/// daemon is too old to say (pure).
func ollamaPullSection(_ providers: [ProviderModels]) -> OllamaPullSection? {
    guard let ollama = providers.first(where: { $0.provider == ollamaProvider }), ollama.pull == true, ollama.error == nil else { return nil }
    return OllamaPullSection(noChatModel: !ollama.models.contains { $0.tools != false }, missing: ollama.missing ?? [])
}

/// The names the pull sheet offers besides the missing ones (the web's `SUGGESTED_PULLS`): one cloud model served by
/// ollama.com through the Mac's Ollama, and two small ones that run on the Mac, each able to use actions.
let suggestedOllamaPulls: [String] = ["gemma4:cloud", "qwen3:8b", "gpt-oss:20b"]

/// The missing models first, then the suggested ones, each once (pure).
func ollamaPullSuggestions(_ missing: [String]) -> [String] {
    var seen: Set<String> = []
    return (missing + suggestedOllamaPulls).filter { seen.insert($0).inserted }
}

/// The name a pull asks for: what was typed, trimmed, without the provider's `ollama:` (pure).
func ollamaPullName(_ typed: String) -> String {
    let trimmed: String = typed.trimmingCharacters(in: .whitespacesAndNewlines)
    return trimmed.hasPrefix("\(ollamaProvider):") ? String(trimmed.dropFirst(ollamaProvider.count + 1)) : trimmed
}

/// How far the part a pull downloads has come, 0 to 1, or `nil` while no size is known (pure).
func ollamaPullFraction(_ pull: OllamaPull) -> Double? {
    pull.total > 0 ? min(1, Double(pull.completed) / Double(pull.total)) : nil
}
