import DotEngine
import XCTest

@testable import DotNext

/// The chat's settings sheet (PLAN §24) and Settings › Voice (PLAN §25), their pure rules: which models show where and in
/// what order, what a pick of a model does to the level and the speed, and which microphone voice input takes.
final class ChatSettingsAndVoiceTests: XCTestCase {
    private func providers() throws -> [ProviderModels] {
        let option: (String, String, String) -> String = { ref, label, extra in
            #"{"ref":"\#(ref)","label":"\#(label)","efforts":["low","medium","high"],"default_effort":"medium"\#(extra)}"#
        }
        let json: String = "["
            + #"{"provider":"claude_code","models":[\#(option("claude_code:sonnet", "Sonnet 5.5", #","tools":true"#)),\#(option("claude_code:opus", "Opus 5.5", #","tools":true,"fast_mode":true"#))],"error":null},"#
            + #"{"provider":"ollama","models":[\#(option("ollama:gemma", "gemma4", #","tools":true,"free":true"#)),\#(option("ollama:embed", "embed", #","tools":false"#))],"error":null},"#
            + #"{"provider":"openai","models":[],"error":"no key"}"#
            + "]"
        return try JSONDecoder().decode([ProviderModels].self, from: Data(json.utf8))
    }

    /// Item 3809: a failed go says why; a go that ended early says so; else dictation says nothing over the composer.
    func testDictationSaysWhyItFailedElseWhyItEndedEarly() {
        XCTAssertEqual(dictationNotice(phase: .failed("No microphone."), notice: "Ended early."), "No microphone.")
        XCTAssertEqual(dictationNotice(phase: .idle, notice: "Ended early."), "Ended early.")
        XCTAssertNil(dictationNotice(phase: .recording, notice: nil))
    }

    func testGroupsLeaveOutFailedProvidersAndToollessModelsAndFloatFavourites() throws {
        let marks: ModelMarks = ModelMarks(favourites: ["claude_code:opus"], hidden: [])
        let groups: [ModelGroup] = modelGroups(try providers(), use: .tools, marks: marks, defaultRef: "claude_code:sonnet", chosenRef: nil, showsHidden: false, query: "", filter: .all)
        XCTAssertEqual(groups.map(\.provider), ["claude_code", "ollama"], "a provider that failed to list is left out")
        XCTAssertEqual(groups[0].rows.map(\.option.ref), ["claude_code:opus", "claude_code:sonnet"], "the favourite floats up")
        XCTAssertEqual(groups[0].rows.map(\.isDefault), [false, true])
        XCTAssertEqual(groups[1].rows.map(\.option.ref), ["ollama:gemma"], "a model without tools cannot run a task")
    }

    /// Items 3759 and 3761: a list that failed in part still brings the models it knows, and says what failed.
    func testTheModelsThatCameWithAnErrorAreOffered() throws {
        let part: [ProviderModels] = try JSONDecoder().decode(
            [ProviderModels].self,
            from: Data(#"[{"provider":"ollama","models":[{"ref":"ollama:gemma","label":"gemma4","efforts":[],"tools":true}],"error":"Some models could not be read."}]"#.utf8))
        let none: ModelMarks = ModelMarks(favourites: [], hidden: [])
        XCTAssertEqual(
            modelGroups(part, use: .tools, marks: none, defaultRef: nil, chosenRef: nil, showsHidden: false, query: "", filter: .all).flatMap(\.rows).map(\.option.ref),
            ["ollama:gemma"])
        XCTAssertEqual(
            recentRows(part, use: .tools, recent: ["ollama:gemma"], chosenRef: nil, defaultRef: nil, marks: none, showsHidden: false, limit: 4).map(\.option.ref),
            ["ollama:gemma"])
        XCTAssertEqual(failedProviders(part).map(\.why), ["Some models could not be read."])
    }

    func testHiddenModelsShowOnlyWhileManagedOrChosenAndTheSearchAndFilterNarrow() throws {
        let marks: ModelMarks = ModelMarks(favourites: [], hidden: ["claude_code:sonnet"])
        let all: [ProviderModels] = try providers()
        XCTAssertEqual(modelGroups(all, use: .tools, marks: marks, defaultRef: nil, chosenRef: nil, showsHidden: false, query: "", filter: .all)[0].rows.map(\.option.ref), ["claude_code:opus"])
        XCTAssertEqual(modelGroups(all, use: .tools, marks: marks, defaultRef: nil, chosenRef: nil, showsHidden: true, query: "", filter: .all)[0].rows.map(\.isHidden), [true, false], "the daemon's order, the hidden one dimmed")
        XCTAssertEqual(modelGroups(all, use: .tools, marks: marks, defaultRef: nil, chosenRef: "claude_code:sonnet", showsHidden: false, query: "", filter: .all)[0].rows.count, 2, "the chat's own model stays")
        XCTAssertEqual(modelGroups(all, use: .tools, marks: marks, defaultRef: nil, chosenRef: nil, showsHidden: false, query: "OPUS 5", filter: .all).flatMap(\.rows).map(\.option.ref), ["claude_code:opus"])
        XCTAssertEqual(modelGroups(all, use: .tools, marks: marks, defaultRef: nil, chosenRef: nil, showsHidden: false, query: "", filter: .free).flatMap(\.rows).map(\.option.ref), ["ollama:gemma"])
        XCTAssertEqual(modelGroups(all, use: .tools, marks: ModelMarks(favourites: ["ollama:gemma"], hidden: []), defaultRef: nil, chosenRef: nil, showsHidden: false, query: "", filter: .favourites).map(\.provider), ["ollama"])
    }

    func testTheSearchFindsAProviderByNameAndFoldsTurkishLetters() throws {
        let all: [ProviderModels] = try providers()
        let none: ModelMarks = ModelMarks(favourites: [], hidden: [])
        XCTAssertEqual(modelGroups(all, use: .tools, marks: none, defaultRef: nil, chosenRef: nil, showsHidden: false, query: "claude code", filter: .all).map(\.provider), ["claude_code"])
        XCTAssertEqual(modelGroups(all, use: .tools, marks: none, defaultRef: nil, chosenRef: nil, showsHidden: false, query: "GEMMA", filter: .all).flatMap(\.rows).map(\.option.ref), ["ollama:gemma"])
        XCTAssertEqual(modelGroups(all, use: .tools, marks: none, defaultRef: nil, chosenRef: nil, showsHidden: false, query: "ÖPÜS", filter: .all).flatMap(\.rows).map(\.option.ref), ["claude_code:opus"], "accents folded")
    }

    func testTheCurrentAndRecentModelsComeFirstOnceEach() throws {
        let all: [ProviderModels] = try providers()
        let none: ModelMarks = ModelMarks(favourites: [], hidden: [])
        let rows: [ModelRow] = recentRows(
            all, use: .tools, recent: ["ollama:gemma", "claude_code:opus", "gone:model", "ollama:embed"], chosenRef: "claude_code:opus", defaultRef: nil, marks: none,
            showsHidden: false, limit: 4)
        XCTAssertEqual(rows.map(\.option.ref), ["claude_code:opus", "ollama:gemma"], "the chosen first, each once; a model gone or without tools left out")
        let hiding: ModelMarks = ModelMarks(favourites: [], hidden: ["ollama:gemma", "claude_code:opus"])
        let hidden: [ModelRow] = recentRows(
            all, use: .tools, recent: ["ollama:gemma"], chosenRef: "claude_code:opus", defaultRef: nil, marks: hiding, showsHidden: false, limit: 4)
        XCTAssertEqual(hidden.map(\.option.ref), ["claude_code:opus"], "a hidden model leaves the recent ones, the chosen one stays")
        XCTAssertEqual(
            recentRows(all, use: .tools, recent: ["ollama:gemma"], chosenRef: nil, defaultRef: nil, marks: hiding, showsHidden: true, limit: 4).map(\.isHidden), [true],
            "while hidden models are managed it shows, marked")
        XCTAssertEqual(failedProviders(all).map(\.provider), ["openai"])
        XCTAssertEqual(failedProviders(all).map(\.why), ["no key"])
        XCTAssertEqual(RecentModels.adding("a", to: ["b", "a", "c"]), ["a", "b", "c"])
    }

    /// A chat takes any model that chats; a task, research or Auto one that calls tools (the web's `modeGroups`, item 2204).
    func testAChatOffersTheModelsWithoutToolsToo() throws {
        let all: [ProviderModels] = try providers()
        let none: ModelMarks = ModelMarks(favourites: [], hidden: [])
        let chat: [ModelGroup] = modelGroups(all, use: .chat, marks: none, defaultRef: nil, chosenRef: nil, showsHidden: false, query: "", filter: .all)
        XCTAssertEqual(chat.first { $0.provider == "ollama" }?.rows.map(\.option.ref), ["ollama:gemma", "ollama:embed"])
        XCTAssertEqual(
            recentRows(all, use: .chat, recent: ["ollama:embed"], chosenRef: nil, defaultRef: nil, marks: none, showsHidden: false, limit: 4).map(\.option.ref),
            ["ollama:embed"])
        XCTAssertEqual(RunModels.of(ChatChoices.daemons.with(mode: "chat")), .chat)
        XCTAssertEqual(RunModels.of(ChatChoices.daemons), .tools, "Auto may become a task")
    }

    /// A mode picked in the chat's settings (the web's `pickMode`, item 2204): a chat drops goal mode, and a model that
    /// only chats goes back to the daemon's main for any other mode.
    func testPickingAModeDropsWhatItCannotRunOn() throws {
        let all: [ProviderModels] = try providers()
        let chatOnEmbed: ChatChoices = ChatChoices.daemons.with(mode: "chat").with(model: "ollama:embed", effort: "low")
        let task: ChatChoices = choosing(.task, in: chatOnEmbed, providers: all)
        XCTAssertEqual(task.mode, "task")
        XCTAssertNil(task.model, "a model without tools cannot run a task: the daemon's main")
        XCTAssertNil(task.effort)
        let opus: ChatChoices = ChatChoices.daemons.with(model: "claude_code:opus", effort: "high").with(speed: "fast").with(goalMode: false)
        XCTAssertEqual(choosing(.research, in: opus, providers: all), opus.with(mode: "research"), "a model with tools stays, with its level and speed")
        XCTAssertNil(choosing(.chat, in: opus, providers: all).goalMode, "a chat has no goal mode")
        XCTAssertEqual(ChatModeChoice.of(ChatChoices.daemons.with(mode: "later")), .auto, "a mode this app does not know reads as Auto")
    }

    /// The choice for one message (item 251): only one the model offers, armed in the settings or named by a word.
    func testTheChoiceForOneMessageFitsTheModel() {
        let levels: [String] = ["low", "high", "xhigh", "max"]
        XCTAssertEqual(fittingOnce("ultrathink", efforts: levels), "ultrathink")
        XCTAssertNil(fittingOnce("ultrathink", efforts: ["low", "high", "xhigh"]), "a model without Max offers no Ultrathink")
        XCTAssertNil(fittingOnce("later", efforts: levels))
        XCTAssertEqual(messageOnce(armed: nil, typed: "ultracode this", efforts: levels), "ultracode", "the word arms it")
        XCTAssertEqual(messageOnce(armed: "ultrathink", typed: "ultracode this", efforts: levels), "ultrathink", "the one armed wins")
        XCTAssertNil(messageOnce(armed: nil, typed: "ultracode this", efforts: ["low"]), "a word the model cannot do arms nothing")
    }

    func testPickingAModelKeepsALevelItHasAndDropsFastModeItLacks() throws {
        let models: [ModelOption] = try providers().flatMap(\.models)
        let opus: ModelOption = try XCTUnwrap(models.first { $0.ref == "claude_code:opus" })
        let sonnet: ModelOption = try XCTUnwrap(models.first { $0.ref == "claude_code:sonnet" })
        let fastHigh: ChatChoices = ChatChoices.daemons.with(model: opus.ref, effort: "high").with(speed: "fast")
        let moved: ChatChoices = picking(sonnet, in: fastHigh)
        XCTAssertEqual(moved.model, "claude_code:sonnet")
        XCTAssertEqual(moved.effort, "high", "a level the model has is kept")
        XCTAssertEqual(moved.speed, "standard", "no fast mode on a model without it")
        XCTAssertEqual(picking(opus, in: ChatChoices.daemons.with(model: nil, effort: "max")).effort, "medium", "a level it lacks becomes its default")
        XCTAssertEqual(picking(opus, in: fastHigh).speed, "fast")
    }

    /// The owner's phone (2026-11-28): an OpenCode model showed no OpenCode icon; every OpenCode provider wears its mark.
    func testAModelOfAFamilyWithNoMarkOnAGatewayWearsANeutralSymbolButOpenCodeWearsItsOwnMark() {
        XCTAssertEqual(modelMark(ref: "opencode_go:deepseek-v4.1-flash", provider: "opencode_go"), .asset("provider-opencode_go"))
        XCTAssertEqual(modelMark(ref: "opencode:kimi-k3-free", provider: "opencode"), .asset("provider-opencode_go"))
        XCTAssertEqual(modelMark(ref: "openrouter:deepseek/deepseek-v4.1-flash-1017", provider: "openrouter"), .symbol("sparkles"))
        XCTAssertEqual(modelMark(ref: "ollama:qwen3:32b", provider: "ollama"), .symbol("sparkles"))
        XCTAssertEqual(modelMark(ref: "anthropic:claude-opus-5-5", provider: "anthropic"), .asset("provider-anthropic"))
        XCTAssertEqual(modelMark(ref: "openrouter:openai/gpt-5.5", provider: "openrouter"), .asset("provider-openrouter"))
        XCTAssertEqual(modelMark(ref: "ollama:gemma4:cloud", provider: "ollama"), .asset("provider-ollama"))
    }

    /// A new chat opens on the choices last kept (item 3582): its draft's own over the standing level per model,
    /// fast mode, approvals and goal mode, as the web opens its home; what the model lacks is left out.
    func testANewChatOpensOnTheChoicesLastKept() throws {
        let all: [ProviderModels] = try providers()
        let standing: StandingChoices = StandingChoices(
            efforts: ["claude_code:opus": "high", "claude_code:sonnet": "low"], speed: "fast", approvals: "ask", goalMode: false)
        let draft: PhoneDraft = PhoneDraft(words: "look", mode: "research", model: "claude_code:opus", once: "ultrathink", planFirst: true)
        let opened: ChatSettingsDraft = standing.opening(with: draft, providers: all, defaultModel: "claude_code:sonnet")
        XCTAssertEqual(opened.choices.mode, "research")
        XCTAssertEqual(opened.choices.model, "claude_code:opus")
        XCTAssertEqual(opened.choices.effort, "high", "the level kept for that model")
        XCTAssertEqual(opened.choices.speed, "fast")
        XCTAssertEqual(opened.choices.approvals, "ask")
        XCTAssertEqual(opened.choices.goalMode, false)
        XCTAssertTrue(opened.planFirst)
        XCTAssertNil(opened.once, "a choice for one message the model lacks is put away")
        XCTAssertEqual(standing.opening(with: draft, providers: [], defaultModel: nil).once, "ultrathink", "until the models are read it stands")
        let fresh: ChatSettingsDraft = standing.opening(with: PhoneDraft(), providers: all, defaultModel: "claude_code:sonnet")
        XCTAssertEqual(fresh.choices.mode, "auto", "a fresh chat starts on Auto")
        XCTAssertNil(fresh.choices.model, "and the daemon's model")
        XCTAssertEqual(fresh.choices.effort, "low", "with the level kept for it")
        XCTAssertEqual(fresh.choices.speed, "standard", "fast mode only on a model that has it")
        let chat: ChatSettingsDraft = standing.opening(
            with: PhoneDraft(mode: "chat", model: "ollama:embed", planFirst: true), providers: all, defaultModel: "claude_code:sonnet")
        XCTAssertEqual(chat.choices.model, "ollama:embed", "a chat takes a model that only chats")
        XCTAssertEqual(chat.choices.goalMode, false, "the kept goal mode stands through a chat, which sends none")
        XCTAssertTrue(chat.planFirst, "and the kept plan first")
        let gone: ChatSettingsDraft = standing.opening(
            with: PhoneDraft(model: "gone:model", once: "ultrathink"), providers: all, defaultModel: "claude_code:sonnet")
        XCTAssertNil(gone.choices.model, "a model the daemon no longer offers goes back to its main")
        XCTAssertEqual(gone.choices.effort, "low")
        XCTAssertNil(gone.once)
        let task: ChatSettingsDraft = standing.opening(
            with: PhoneDraft(mode: "task", model: "ollama:embed"), providers: all, defaultModel: "claude_code:sonnet")
        XCTAssertNil(task.choices.model, "a task on a model without tools goes back to the daemon's main")
        XCTAssertEqual(task.choices.effort, "low")
    }

    /// Confirming a new chat's settings keeps the standing choices (item 3582): a level left to the model and
    /// "Dot's setting" are kept as none, and what the pick could not show never erases a kept value.
    func testConfirmingKeepsTheStandingChoicesWithoutErasingWhatWasNotShown() throws {
        let all: [ProviderModels] = try providers()
        let standing: StandingChoices = StandingChoices(
            efforts: ["claude_code:opus": "high", "claude_code:sonnet": "low"], speed: "fast", approvals: "ask", goalMode: false)
        func picked(_ choices: ChatChoices) -> ChatSettingsDraft { ChatSettingsDraft(choices: choices, planFirst: false, once: nil) }
        let defaults: ChatChoices = ChatChoices.daemons.with(model: "claude_code:opus", effort: "medium").with(speed: "standard")
        let cleared: StandingChoices = standing.keeping(picked(defaults), providers: all, defaultModel: "claude_code:sonnet")
        XCTAssertNil(cleared.efforts["claude_code:opus"], "the model's own default level is kept as none")
        XCTAssertEqual(cleared.efforts["claude_code:sonnet"], "low", "another model's level stands")
        XCTAssertEqual(cleared.speed, "standard")
        XCTAssertNil(cleared.approvals, "\"Dot's setting\" clears the kept approvals")
        XCTAssertNil(cleared.goalMode, "goal mode left to the Mac is kept as none")
        let noFast: ChatChoices = ChatChoices.daemons.with(model: "claude_code:sonnet", effort: "high").with(approvals: "yolo").with(goalMode: true)
        let kept: StandingChoices = standing.keeping(picked(noFast), providers: all, defaultModel: "claude_code:sonnet")
        XCTAssertEqual(kept.speed, "fast", "a model without fast mode does not erase it")
        XCTAssertEqual(kept.efforts["claude_code:sonnet"], "high")
        XCTAssertEqual(kept.approvals, "yolo")
        XCTAssertEqual(kept.goalMode, true)
        let chat: StandingChoices = standing.keeping(picked(ChatChoices.daemons.with(mode: "chat")), providers: all, defaultModel: "claude_code:sonnet")
        XCTAssertEqual(chat.goalMode, false, "chat mode does not erase the kept goal mode")
        let models: [ModelOption] = all.flatMap(\.models)
        let sonnet: ModelOption = try XCTUnwrap(models.first { $0.ref == "claude_code:sonnet" })
        let opus: ModelOption = try XCTUnwrap(models.first { $0.ref == "claude_code:opus" })
        let carried: ChatChoices = ChatChoices.daemons.with(model: sonnet.ref, effort: "high").with(speed: "fast")
        XCTAssertEqual(standing.applying(to: carried, model: sonnet).effort, "low", "a model picked opens on its kept level")
        XCTAssertEqual(standing.applying(to: carried, model: sonnet).speed, "standard")
        XCTAssertEqual(standing.applying(to: carried.with(model: opus.ref, effort: "low"), model: opus).effort, "high")
        XCTAssertEqual(standing.applying(to: carried.with(model: opus.ref, effort: "low").with(speed: "standard"), model: opus).speed, "fast",
                       "the standing speed stands on a model that has it")
    }

    func testTheStandingChoicesRoundTripAndErase() throws {
        let suite: String = UUID().uuidString
        let defaults: UserDefaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let standing: StandingChoices = StandingChoices(efforts: ["a:b": "high"], speed: "fast", approvals: "ask", goalMode: false)
        standing.write(defaults)
        XCTAssertEqual(StandingChoices.read(defaults), standing)
        StandingChoices().write(defaults)
        XCTAssertEqual(StandingChoices.read(defaults), StandingChoices(), "cleared values are removed, not kept")
        standing.write(defaults)
        StandingChoices.erase(defaults)
        XCTAssertEqual(StandingChoices.read(defaults), StandingChoices(), "unpairing clears them")
    }

    func testTheMarksToggle() {
        let none: ModelMarks = ModelMarks(favourites: [], hidden: [])
        XCTAssertEqual(none.togglingFavourite("a").favourites, ["a"])
        XCTAssertEqual(none.togglingFavourite("a").togglingFavourite("a").favourites, [])
        XCTAssertEqual(none.togglingHidden("b").hidden, ["b"])
    }

    // MARK: Voice

    private let built: MicPort = MicPort(uid: "Built-In", name: "iPhone Microphone", kind: .builtIn)
    private let car: MicPort = MicPort(uid: "BT-CAR", name: "Toyota Touch&Go", kind: .bluetooth)
    private let pods: MicPort = MicPort(uid: "BT-PODS", name: "AirPods", kind: .bluetooth)
    private let usb: MicPort = MicPort(uid: "USB-1", name: "USB Mic", kind: .wired)

    func testTheFirstConnectedMicrophoneOfTheOrderIsTaken() {
        XCTAssertEqual(preferredMic([built, pods], order: MicSlot.initial), pods, "Other Bluetooth is above the built-in one")
        XCTAssertEqual(preferredMic([built, pods, usb], order: MicSlot.initial), usb, "Other wired is first")
        XCTAssertEqual(preferredMic([built], order: MicSlot.initial), built)
        let builtFirst: [MicSlot] = [.builtIn, .otherWired, .otherBluetooth, .carPlay]
        XCTAssertEqual(preferredMic([built, pods], order: builtFirst), built, "the owner's order wins")
        XCTAssertNil(preferredMic([], order: MicSlot.initial))
    }

    func testAMicrophoneIsLearnedByNameAboveItsKindAndANamedOneIsNotOther() {
        let learned: [MicSlot] = learning(car, into: MicSlot.initial)
        XCTAssertEqual(learned, [.otherWired, .named(uid: "BT-CAR", name: "Toyota Touch&Go", kind: .bluetooth), .otherBluetooth, .builtIn, .carPlay])
        XCTAssertEqual(learning(car, into: learned), learned, "learned once")
        XCTAssertEqual(learning(built, into: MicSlot.initial), MicSlot.initial, "the built-in one has its own place")
        // The car below the built-in microphone: AirPods (Other Bluetooth) are still taken first, the car is not.
        let carLast: [MicSlot] = [.otherWired, .otherBluetooth, .builtIn, .named(uid: "BT-CAR", name: "Toyota Touch&Go", kind: .bluetooth), .carPlay]
        XCTAssertEqual(preferredMic([built, car], order: carLast), built, "a named microphone is not one of Other")
        XCTAssertEqual(preferredMic([built, car, pods], order: carLast), pods)
        XCTAssertEqual(forgetting("BT-CAR", in: carLast), MicSlot.initial)
    }

    func testTheOrderIsKeptAcrossLaunches() throws {
        let defaults: UserDefaults = try XCTUnwrap(UserDefaults(suiteName: "voice-test-\(UUID().uuidString)"))
        XCTAssertEqual(MicSlot.read(defaults), MicSlot.initial)
        let order: [MicSlot] = learning(usb, into: [.builtIn, .otherWired, .otherBluetooth, .carPlay])
        MicSlot.write(order, defaults)
        XCTAssertEqual(MicSlot.read(defaults), order)
        XCTAssertEqual(TranscribeOn.current(defaults), .device, "this phone until the owner picks the Mac")
    }

    func testDictationNoticeUsesTheSameStoredChoiceAsRecording() throws {
        let name = "dictation-route-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        XCTAssertEqual(TranscribeOn.current(defaults), .device)
        for (raw, expected) in [("device", TranscribeOn.device), ("mac", .mac), ("unknown", .device)] {
            defaults.set(raw, forKey: TranscribeOn.key)
            XCTAssertEqual(TranscribeOn.current(defaults), expected)
            XCTAssertEqual(TranscribeOn.chosen(raw), expected)
        }
        XCTAssertEqual(TranscribeOn.device.dictationNotice, String(localized: "Dictation writes your words on this iPhone; no audio leaves it."))
        XCTAssertEqual(TranscribeOn.mac.dictationNotice, String(localized: "With Mac dictation, audio goes to your paired Mac for transcription."))
    }

    func testARecognizerErrorIsNotAPause() {
        let silence: RecognizerError = RecognizerError(domain: "kAFAssistantErrorDomain", code: 1110, detail: "No speech detected")
        let broken: RecognizerError = RecognizerError(domain: "kAFAssistantErrorDomain", code: 1101, detail: "Local speech recognition failed")
        XCTAssertEqual(voiceSegmentNext(final: true, error: nil, quietRuns: 0, limit: 3), .goOn, "a pause goes on")
        XCTAssertEqual(voiceSegmentNext(final: false, error: silence, quietRuns: 2, limit: 3), .goOn, "a silence goes on a few times")
        XCTAssertEqual(voiceSegmentNext(final: false, error: silence, quietRuns: 3, limit: 3), .stopQuiet, "then the go ends")
        XCTAssertEqual(voiceSegmentNext(final: false, error: broken, quietRuns: 0, limit: 3), .stopFailed, "a failure ends it at once")
    }

    func testTheClockTheLanguageTagAndTheLevels() {
        XCTAssertEqual(recordingClock(7), "0:07")
        XCTAssertEqual(recordingClock(102), "1:42")
        XCTAssertEqual(languageTag(Locale(identifier: "tr-TR")), "tr-TR")
        XCTAssertEqual(languageTag(Locale(identifier: "tr")), "tr-TR")
        XCTAssertEqual(languageTag(Locale(identifier: "en-US")), "en-US")
        XCTAssertEqual(micLevel(rms: 0), 0)
        XCTAssertEqual(micLevel(rms: 1), 1)
        XCTAssertEqual(micLevel(rms: 0.001), 0, accuracy: 0.05, "-60 dB is silence")
    }

    private func run(_ id: String, parent: String?, model: String, mode: String = "task") -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_\(id)", goal: "g", mode: mode, model: model, status: "running", createdAt: 1, finishedAt: nil,
            result: "", parentRunId: parent, source: "ui", effort: "medium", inputTokens: nil, outputTokens: nil, approvals: nil,
            followsReaction: nil)
    }

    /// Item 2290: a chat with no kept choices follows up on what its own last run ran on; in a helper's own chat that is
    /// the helper's run, which has a parent, never the daemon's default.
    func testAFollowUpStartsWithWhatTheChatsOwnRunRanOn() {
        let helper: RunRecord = run("run_h", parent: "run_main", model: "opencode_go:glm-5.3-flash")
        XCTAssertEqual(followUpChoices(kept: nil, runs: [helper], helperRunIds: []).model, "opencode_go:glm-5.3-flash", "a helper's own chat")
        let main: RunRecord = run("run_main", parent: nil, model: "anthropic:claude-sonnet-5-5")
        XCTAssertEqual(
            followUpChoices(kept: nil, runs: [main, helper], helperRunIds: ["run_h"]).model, "anthropic:claude-sonnet-5-5",
            "the parent's chat follows its own run, not a helper's")
        let kept: ChatChoices = ChatChoices.daemons.with(model: "openai:gpt-6.2-sol", effort: nil)
        XCTAssertEqual(followUpChoices(kept: kept, runs: [main], helperRunIds: []).model, "openai:gpt-6.2-sol", "what is kept for the chat wins")
    }

    /// Item 2881: a chat starts on Auto. The mode its run ran in is what its words settled (research for "just look"), or a
    /// notice's Chat, no pick of the owner's, so a chat that keeps no choices follows up on Auto; a new chat starts on Auto;
    /// a mode the owner picked for the chat, which the daemon keeps, stays.
    func testAChatStartsOnAutoUnlessTheOwnerPickedAModeForIt() {
        for ran in ["task", "research", "chat"] {
            let past: RunRecord = run("run_a", parent: nil, model: "anthropic:claude-sonnet-5-5", mode: ran)
            XCTAssertEqual(
                ChatModeChoice.of(followUpChoices(kept: nil, runs: [past], helperRunIds: [])), .auto, "no choices kept, the run ran in \(ran)")
        }
        XCTAssertEqual(ChatModeChoice.of(ChatChoices.daemons), .auto, "a new chat")
        let main: RunRecord = run("run_main", parent: nil, model: "anthropic:claude-sonnet-5-5")
        for picked in [ChatModeChoice.chat, .research, .task] {
            let kept: ChatChoices = ChatChoices.daemons.with(mode: picked.rawValue)
            XCTAssertEqual(
                ChatModeChoice.of(followUpChoices(kept: kept, runs: [main], helperRunIds: [])), picked, "\(picked.rawValue) picked by hand is kept")
        }
        XCTAssertEqual(ChatModeChoice.of(followUpChoices(kept: ChatChoices.daemons, runs: [main], helperRunIds: [])), .auto, "Auto kept")
    }

    func testTheWordsHeardGoAfterWhatWasTyped() {
        XCTAssertEqual(DictationText.merged(base: "", heard: " merhaba "), "merhaba")
        XCTAssertEqual(DictationText.merged(base: "Hi ", heard: "there"), "Hi there")
        XCTAssertEqual(DictationText.merged(base: "list:\n", heard: "milk"), "list:\nmilk")
    }
}
