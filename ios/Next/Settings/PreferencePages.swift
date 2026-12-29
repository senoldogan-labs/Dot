import DotEngine
import DotLook
import Observation
import SwiftUI
import UIKit

// MARK: Profile

/// Settings › Profile: the owner’s and Dot’s names and the paired Mac.
struct ProfilePage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var assistant: Loadable<AssistantView> = .loading
    @State private var dotName: String = ""
    @State private var ownerName: String = ""
    @State private var problem: SettingsFailure?
    @State private var saving: Bool = false

    var body: some View {
        SettingsScroll(title: String(localized: "Profile", comment: "Settings: the owner’s profile page")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: assistant, retry: { Task { await load() } }) { _ in
                GroupedSection(
                    header: String(localized: "Names", comment: "Profile section: Dot's and the owner's names"),
                    footer: String(localized: "Dot uses these names in chats, on the Mac and in messages it sends for you.", comment: "Profile: footer under the names")
                ) {
                    nameField(String(localized: "Dot's name", comment: "Profile: the assistant's shown name"), text: $dotName)
                    nameField(String(localized: "Your name", comment: "Profile: the owner's name"), text: $ownerName)
                }
            }
            if let macName = model.macName {
                GroupedSection(header: nil, footer: nil) {
                    ListRow(
                        systemImage: "desktopcomputer", title: String(localized: "Paired Mac", comment: "Profile: label of the read-only paired Mac name"),
                        description: macName, accessory: .none)
                }
            }
        }
        .task { await load() }
    }

    private func nameField(_ title: String, text: Binding<String>) -> some View {
        HStack(spacing: Space.s) {
            Text(title).textRole(.body).foregroundStyle(Tone.text)
            Spacer(minLength: Space.s)
            TextField(title, text: text)
                .multilineTextAlignment(.trailing)
                .textRole(.body).foregroundStyle(Tone.secondary)
                .submitLabel(.done)
                .onSubmit { Task { await save() } }
                .disabled(saving)
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, Space.s)
        .frame(minHeight: Metric.row)
    }

    private func load() async {
        assistant = await model.read { api throws(DaemonRequestError) in try await api.assistant() }
        if let value = assistant.value {
            dotName = value.name
            ownerName = value.owner
        }
    }

    private func save() async {
        guard let before = assistant.value,
            let change: AssistantChange = .edited(name: dotName, owner: ownerName, since: before)
        else { return }
        saving = true
        switch await model.write({ api throws(DaemonRequestError) in try await api.changeAssistant(change) }) {
        case .success(let saved):
            assistant = .loaded(saved)
            // The answer holds what another device changed; the next save compares with these.
            dotName = saved.name
            ownerName = saved.owner
            problem = nil
        case .failure(let box):
            dotName = before.name
            ownerName = before.owner
            problem = box.failure
        }
        saving = false
    }
}

// MARK: General

/// Settings › General: the language, timestamps, confirmations, dictation, and developer mode (item 3020), which the Mac
/// keeps for the web and the phone alike. A message sent while a run works steers it (item 2946), so there is no
/// follow-up choice.
struct GeneralPage: View {
    @Environment(AppModel.self) private var model: AppModel
    /// Why developer mode could not be switched; the switch then shows the Mac's value again.
    @State private var developerProblem: SettingsFailure?
    @State private var switchingDeveloper: Bool = false
    @AppStorage(PrefKey.timestampFormat) private var timestampRaw: String = TimestampFormat.system.rawValue
    @AppStorage(PrefKey.confirmDelete) private var confirmDelete: Bool = true
    @AppStorage(PrefKey.shakeToReport) private var shakeToReport: Bool = true
    @AppStorage(TranscribeOn.key) private var transcribeOnRaw: String = TranscribeOn.device.rawValue
    @AppStorage(PrefKey.dictationLanguage) private var dictationRaw: String = DictationLanguage.app.rawValue
    @AppStorage(PrefKey.sendKey) private var sendKeyRaw: String = SendKey.modEnter.rawValue
    @AppStorage(PrefKey.startScreen) private var startScreenRaw: String = StartScreenChoice.chats.rawValue
    @State private var appLanguage: AppLanguage = AppLanguage.chosen(.standard)
    @Environment(\.locale) private var locale: Locale

    var body: some View {
        SettingsScroll(title: String(localized: "General", comment: "Settings row")) {
            // Small titled groups of one to three short rows (item 3618, as on Chat): a choice's explanation is the
            // footnote under its card, a switch's the footnote under its row, never squeezed beside the switch. No
            // explanation is lost, only moved.
            GroupedSection(
                header: String(localized: "Language", comment: "General section: the app's language"),
                footer: appLanguage.isSpoken(running: Bundle.main.preferredLocalizations.first ?? "")
                    ? String(localized: "Applies only to Dot Next.", comment: "General: footer under the language")
                    : String(localized: "Applies only to Dot Next. Dot Next opens in it the next time it starts.", comment: "General: footer once another language is chosen")
            ) {
                ForEach(AppLanguage.allCases, id: \.self) { language in
                    RadioRow(title: language.title, description: nil, isSelected: appLanguage == language) {
                        appLanguage = language
                        language.keep(.standard)
                    }
                    .accessibilityIdentifier("general.language.\(language.rawValue)")
                }
            }
            GroupedSection(
                header: String(localized: "Start screen", comment: "General: where Dot Next opens on a cold start (item 3619)"),
                footer: String(localized: "Dot opens here on a cold start. A link or a notification still opens first.", comment: "General: footer under the start screen choice (item 3619)")) {
                ForEach(StartScreenChoice.allCases, id: \.self) { choice in
                    RadioRow(title: choice.title, description: nil, isSelected: StartScreenChoice.chosen(startScreenRaw) == choice) { startScreenRaw = choice.rawValue }.accessibilityIdentifier("general.startScreen.\(choice.rawValue)")
                }
            }
            GroupedSection(
                header: String(localized: "Messages", comment: "General section: how a message is sent (item 3542)"),
                footer: String(localized: "Applies to a hardware keyboard. On a touch screen Return always breaks a line, and the round send button sends.", comment: "General: footer under the send key (item 3542)")
            ) {
                VStack(alignment: .leading, spacing: 0) {
                    Text(String(localized: "Send with", comment: "General › Messages: the key that sends (item 3542)"))
                        .textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.secondary)
                        .padding(.horizontal, Space.groupedGutter).padding(.top, Space.s)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(SendKey.allCases, id: \.self) { choice in
                        RadioRow(title: choice.title, description: choice.detail, isSelected: sendKeyRaw == choice.rawValue) { sendKeyRaw = choice.rawValue }
                            .accessibilityIdentifier("general.sendKey.\(choice.rawValue)")
                    }
                }
            }
            GroupedSection(
                header: String(localized: "Timestamps", comment: "General section: how clocks read"),
                footer: String(localized: "How the time of day reads in chats and lists.", comment: "General: footer under the timestamps (item 3618)")
            ) {
                ForEach(TimestampFormat.allCases, id: \.self) { format in
                    RadioRow(title: format.title, description: clockWords(sampleTime, format: format, locale: locale), isSelected: timestampRaw == format.rawValue) { timestampRaw = format.rawValue }
                }
            }
            GroupedSection(header: String(localized: "Confirmations", comment: "General section: which actions ask first"), footer: nil) {
                ToggleRow(
                    systemImage: "trash", title: String(localized: "Ask before deleting a chat", comment: "General: confirm deleting a chat"), description: nil,
                    isOn: $confirmDelete,
                    footnote: String(localized: "Off: deleting a chat asks nothing and deletes it at once.", comment: "General: what asking before deleting does (item 3618)"))
            }
            GroupedSection(header: String(localized: "Problems", comment: "General section: reporting a problem (item 3138)"), footer: nil) {
                ToggleRow(
                    systemImage: "iphone.radiowaves.left.and.right",
                    title: String(localized: "Shake to report a problem", comment: "General: shaking opens a problem report (item 3138)"),
                    description: nil, isOn: $shakeToReport,
                    footnote: String(localized: "Shaking the iPhone opens a report with a picture of the screen.", comment: "General: what shake to report does (item 3138)"))
                    .accessibilityIdentifier("general.shakeToReport")
            }
            GroupedSection(
                header: String(localized: "Voice", comment: "General section: dictation"),
                footer: TranscribeOn.chosen(transcribeOnRaw).dictationNotice
            ) {
                ForEach(DictationLanguage.allCases, id: \.self) { language in
                    RadioRow(title: language.title, description: nil, isSelected: dictationRaw == language.rawValue) { dictationRaw = language.rawValue }
                }
            }
            if let developerProblem {
                FailureBanner(failure: developerProblem, retry: nil)
            }
            GroupedSection(header: String(localized: "Advanced", comment: "General section: developer mode (item 3020)"), footer: nil) {
                ToggleRow(
                    systemImage: "hammer", title: String(localized: "Developer mode", comment: "General: shows the technical controls too (item 3020)"),
                    description: nil,
                    isOn: Binding(get: { model.developerMode }, set: { on in switchDeveloperMode(on) }),
                    footnote: String(
                        localized: "Shows the technical controls too: health and version details, Problems, Diagnostics, Speed, a task's cost and model, and a chat's mode, goal mode, plan first, reasoning and fast mode. Kept on your Mac.",
                        comment: "General: what developer mode shows (item 3020)"))
                    .disabled(switchingDeveloper)
                    .accessibilityIdentifier("general.developerMode")
            }
        }
        .task { await model.readDeveloperMode() }
    }

    /// Developer mode switched on the Mac (item 3020): the switch moves at once, then follows the Mac's answer; a
    /// refusal puts it back and says why.
    private func switchDeveloperMode(_ on: Bool) {
        let before: Bool = model.developerMode
        model.developerMode = on
        Task {
            switchingDeveloper = true
            switch await model.write({ api throws(DaemonRequestError) in try await api.setDeveloperMode(on) }) {
            case .success(let saved):
                model.keep(saved)
                developerProblem = nil
            case .failure(let box):
                model.developerMode = before
                developerProblem = box.failure
            }
            switchingDeveloper = false
        }
    }

    private var sampleTime: Date { Calendar.current.date(bySettingHour: 14, minute: 5, second: 0, of: .now) ?? .now }
}

// MARK: Appearance

/// Settings › Appearance (the owner's reference shots): the look as three previews, the themes for a light screen
/// and a dark one (items 2282 and 3552, sliders of the same cards since item 2325), the app icon (item 2970) and how Dot's
/// messages stand (item 2283), the list row density (item 3554), the text size with a live preview, a font and a size
/// for the chat, the chat list and the details (item 2779), the tool calls in chat (four modes, D9), response
/// streaming, the reading width on a wide screen.
struct AppearancePage: View {
    @Environment(AppModel.self) private var model: AppModel
    @AppStorage(PrefKey.colorScheme) private var schemeRaw: String = ColorSchemeChoice.system.rawValue
    @AppStorage(PrefKey.theme) private var themeRaw: String = AppTheme.standard.rawValue
    @AppStorage(PrefKey.themeDark) private var themeDarkRaw: String?
    @AppStorage(PrefKey.dotMessageStyle) private var messageStyleRaw: String = DotMessageStyle.bubble.rawValue
    @AppStorage(PrefKey.rowDensity) private var densityRaw: String = ListDensity.comfortable.rawValue
    @Environment(\.colorSchemeContrast) private var shownContrast: ColorSchemeContrast
    @AppStorage(PrefKey.textSize) private var sizeRaw: String = TextSizeChoice.system.rawValue
    @AppStorage(PrefKey.toolCallMode) private var toolModeRaw: String?
    @AppStorage(PrefKey.responseStreaming) private var streaming: Bool = ChatStreaming.shipped
    @AppStorage(PrefKey.readingWidth) private var widthRaw: String = ReadingWidth.standard.rawValue
    @AppStorage(PrefKey.terminalFontSize) private var terminalSize: Double = 0
    @AppStorage(PrefKey.codeFontSize) private var codeSize: Double = 0
    @AppStorage(PrefKey.codeWordBreak) private var wordBreak: Bool = true
    @Environment(\.dynamicTypeSize) private var systemSize: DynamicTypeSize

    var body: some View {
        SettingsScroll(title: String(localized: "Appearance", comment: "Settings row")) {
            VStack(alignment: .leading, spacing: Space.xs) {
                sectionLabel(String(localized: "Color scheme", comment: "Appearance section: light, dark or system"))
                HStack(spacing: Space.s) {
                    ForEach(ColorSchemeChoice.allCases, id: \.self) { choice in schemeCard(choice) }
                }
                .fixedSize(horizontal: false, vertical: true)
            }
            VStack(alignment: .leading, spacing: Space.xs) {
                sectionLabel(String(localized: "Theme in light mode", comment: "Appearance section: the theme a light screen draws (item 3552)"))
                ThemeSlider(
                    selected: picks.light, variant: lightVariant, idPrefix: "theme", sameTitle: nil, sameTheme: picks.light,
                    choose: { theme in if let theme { chooseLight(theme) } })
            }
            VStack(alignment: .leading, spacing: Space.xs) {
                sectionLabel(String(localized: "Theme in dark mode", comment: "Appearance section: the theme a dark screen draws (item 3552)"))
                ThemeSlider(
                    selected: picks.dark, variant: darkVariant, idPrefix: "theme-dark",
                    sameTitle: String(localized: "Same as light", comment: "Appearance: a dark screen draws the light theme (item 3552)"),
                    sameTheme: picks.light, choose: chooseDark)
            }
            AppIconSection()
            GroupedSection(
                header: String(localized: "Dot's messages", comment: "Appearance section: whether Dot's messages stand in a bubble"),
                footer: String(localized: "Plain puts Dot's words on the page at the full width, with no bubble.", comment: "Appearance: footer of Dot's messages")
            ) {
                ForEach(DotMessageStyle.allCases, id: \.self) { style in
                    RadioRow(title: style.title, description: nil, isSelected: messageStyleRaw == style.rawValue) { messageStyleRaw = style.rawValue }
                        .accessibilityIdentifier("dot-messages-\(style.rawValue)")
                }
            }
            GroupedSection(
                header: String(localized: "Lists", comment: "Appearance section: how close the rows of a list stand (item 3554)"),
                footer: String(localized: "Kept on this phone. Every row stays at least 44 pt tall, so it stays easy to tap.", comment: "Appearance: footer of the list density (item 3554)")
            ) {
                ForEach(ListDensity.allCases, id: \.self) { density in
                    RadioRow(title: density.title, description: density.detail, isSelected: densityRaw == density.rawValue) {
                        densityRaw = density.rawValue
                    }
                    .accessibilityIdentifier("list-density-\(density.rawValue)")
                }
            }
            textSection
            // The chat, the chat list and the details each have a font and a size (item 2779), as the web's Appearance has.
            ForEach(TextArea.allCases, id: \.self) { area in
                TextAreaSection(
                    area: area,
                    footer: area == .details
                        ? String(localized: "Each area follows the text size above until you move its size. Only the iPhone's own fonts are offered.", comment: "Appearance: footer of the three text areas")
                        : nil)
            }
            terminalSection
            codeSection
            GroupedSection(
                header: String(localized: "Steps in chat", comment: "Settings section: how much of the work log a chat shows"),
                footer: String(
                    localized: "Hide the commands, edits and searches bots run. Hide successful keeps failures. Zen shows only final answers. Approvals, questions, and errors always show. With Hide all and Zen, one line under the last message says what Dot is doing; tap it for the steps.",
                    comment: "Footer of the tool calls setting (UI-STANDARD 14:25, item 1769)")
            ) {
                let picked: DotEngine.ToolCallMode = .picked(toolModeRaw, developerMode: model.developerMode)
                ForEach(DotEngine.ToolCallMode.allCases, id: \.self) { mode in
                    RadioRow(title: mode.title, description: nil, isSelected: picked == mode) { toolModeRaw = mode.rawValue }
                }
            }
            GroupedSection(header: String(localized: "Answers", comment: "Appearance section: how answers appear"), footer: nil) {
                ToggleRow(
                    systemImage: "text.word.spacing", title: String(localized: "Response streaming", comment: "Settings switch: answers appear word by word as written"),
                    description: String(localized: "On: words appear as Dot writes them. Off: an answer appears once it is whole.", comment: "Description of the response streaming switch"),
                    isOn: $streaming, footnote: nil)
            }
            GroupedSection(
                header: String(localized: "Reading width", comment: "Appearance section: how wide prose runs on iPad"),
                footer: String(localized: "On iPad and other wide windows; a phone uses its whole width.", comment: "Appearance: footer of the reading width")
            ) {
                ForEach(ReadingWidth.allCases, id: \.self) { width in
                    RadioRow(
                        title: width.title, description: String(localized: "\(width.charactersPerLine) characters a line", comment: "Appearance: a reading width's measure"),
                        isSelected: widthRaw == width.rawValue
                    ) { widthRaw = width.rawValue }
                }
            }
        }
    }

    /// The themes picked for a light screen and a dark one (item 3552).
    private var picks: ThemePicks { ThemePicks(lightRaw: themeRaw, darkRaw: themeDarkRaw) }

    /// Each slider previews its own look, whatever is on screen; Increase Contrast still steps both.
    private var lightVariant: PaletteVariant { shownContrast == .increased ? .lightIncreased : .light }
    private var darkVariant: PaletteVariant { shownContrast == .increased ? .darkIncreased : .dark }

    /// The light pick, kept; a dark pick that names the same theme goes, so dark follows light again (the web's
    /// `keepPicks`), and a different dark pick stands.
    private func chooseLight(_ theme: AppTheme) {
        themeRaw = theme.rawValue
        if picks.dark == theme { themeDarkRaw = nil }
    }

    /// The dark pick, kept; `nil` (Same as light) and the light pick itself both clear it, so dark follows light.
    private func chooseDark(_ theme: AppTheme?) {
        themeDarkRaw = theme == picks.light ? nil : theme?.rawValue
    }

    private func sectionLabel(_ text: String) -> some View {
        Text(text).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.secondary).padding(.horizontal, Space.xs).accessibilityAddTraits(.isHeader)
    }

    /// A look as the reference draws it: a small phone in that look, its name under it; the chosen one ringed in the ink.
    private func schemeCard(_ choice: ColorSchemeChoice) -> some View {
        PreviewCard(title: choice.title, selected: schemeRaw == choice.rawValue, select: { schemeRaw = choice.rawValue }) {
            SchemePreview(choice: choice, light: picks.light, dark: picks.dark ?? picks.light)
        }
        .accessibilityIdentifier("scheme-\(choice.rawValue)")
    }

    private var size: TextSizeChoice { TextSizeChoice(rawValue: sizeRaw) ?? .system }

    /// What a command said, as a tool's detail shows it (item 1769, after another coding agent's Appearance): a preview, and a size of its
    /// own instead of the text size's.
    private var terminalSection: some View {
        GroupedSection(header: String(localized: "Terminal", comment: "Appearance section: how a command's output is drawn"), footer: nil) {
            Text(verbatim: "$ swift test\nBuilding for debugging...\nTest Suite 'All tests' passed\n  Executed 128 tests, with 0 failures (0.42 s)")
                .dotRole(.code).modifier(MonoSize(points: terminalSize)).foregroundStyle(Tone.secondary)
                .frame(maxWidth: .infinity, alignment: .leading).padding(Space.s)
                .background(Tone.nested, in: rounded(Radius.inner))
                .padding(Space.groupedGutter)
                .accessibilityLabel(String(localized: "Preview of a command's output", comment: "VoiceOver: the terminal preview in Appearance"))
            customSize(systemImage: "apple.terminal", points: $terminalSize)
        }
    }

    /// Code and diffs in answers (item 1769): a preview, a size of their own, and whether a long line wraps.
    private var codeSection: some View {
        GroupedSection(header: String(localized: "Code and diffs", comment: "Appearance section: how code blocks are drawn"), footer: nil) {
            CodeBlock(language: "swift", code: "func greet(_ user: User) -> String {\n    \"Hello, \\(user.name) <\\(user.email)>\" // shows how a long line behaves\n}")
                .padding(Space.groupedGutter)
            customSize(systemImage: "chevron.left.forwardslash.chevron.right", points: $codeSize)
            ToggleRow(
                systemImage: "text.alignleft", title: String(localized: "Word break", comment: "Appearance: long lines of code wrap"),
                description: String(localized: "On: a long line wraps. Off: it scrolls sideways.", comment: "Appearance: what word break does"), isOn: $wordBreak, footnote: nil)
        }
    }

    /// A switch for a monospaced size of its own and, when on, its slider in points (10 to 18).
    @ViewBuilder private func customSize(systemImage: String, points: Binding<Double>) -> some View {
        ToggleRow(
            systemImage: systemImage, title: String(localized: "Custom font size", comment: "Appearance: a monospaced size of its own"), description: nil,
            isOn: Binding(get: { points.wrappedValue > 0 }, set: { points.wrappedValue = $0 ? 13 : 0 }), footnote: nil)
        if points.wrappedValue > 0 {
            HStack(spacing: Space.s) {
                Text(verbatim: "A").font(.system(size: 12, design: .monospaced)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
                Slider(value: points, in: 10...18, step: 1)
                    .tint(Tone.text)
                    .accessibilityLabel(String(localized: "Custom font size", comment: "Appearance: a monospaced size of its own"))
                    .accessibilityValue(String(localized: "\(Int(points.wrappedValue)) pt", comment: "Appearance: the body text's size in points"))
                Text(verbatim: "A").font(.system(size: 19, design: .monospaced)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
                Text(String(localized: "\(Int(points.wrappedValue)) pt", comment: "Appearance: the body text's size in points")).textRole(.footnote).foregroundStyle(Tone.secondary).tabularNumbers()
            }
            .padding(.horizontal, Space.groupedGutter)
            .padding(.vertical, Space.s)
        }
    }

    private var textSection: some View {
        let followsPhone: Binding<Bool> = Binding(get: { size == .system }, set: { sizeRaw = $0 ? TextSizeChoice.system.rawValue : TextSizeChoice.large.rawValue })
        let shown: TextSizeChoice = size == .system ? .large : size
        let index: Binding<Double> = Binding(
            get: { Double(TextSizeChoice.steps.firstIndex(of: shown) ?? 3) },
            set: { sizeRaw = TextSizeChoice.steps[Int($0.rounded())].rawValue })
        return GroupedSection(header: String(localized: "Text", comment: "Appearance section: the text size"), footer: nil) {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(String(localized: "The quick brown fox jumps over the lazy dog.", comment: "Appearance: the text size's live preview sentence"))
                    .textRole(.body).foregroundStyle(Tone.text)
                Text(String(localized: "Messages, labels, and headings scale with this size.", comment: "Appearance: under the preview sentence"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary)
            }
            .dynamicTypeSize(size.dynamicTypeSize ?? systemSize)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Space.groupedGutter)
            .animation(.default, value: sizeRaw)
            ToggleRow(systemImage: "iphone", title: String(localized: "Use the iPhone's text size", comment: "Appearance: follow Dynamic Type"), description: nil, isOn: followsPhone, footnote: nil)
            if size != .system {
                VStack(spacing: Space.xs) {
                    HStack {
                        Symbol(name: "textformat.size", context: .row).foregroundStyle(Tone.text).frame(minWidth: Metric.iconSlot)
                        Text(String(localized: "Text size", comment: "Appearance: the text size slider")).textRole(.body).foregroundStyle(Tone.text)
                        Spacer()
                        Text(String(localized: "\(shown.bodyPoints) pt", comment: "Appearance: the body text's size in points")).textRole(.footnote).foregroundStyle(Tone.secondary).tabularNumbers()
                    }
                    HStack(spacing: Space.s) {
                        Text(verbatim: "A").font(.system(size: 13)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
                        Slider(value: index, in: 0...Double(TextSizeChoice.steps.count - 1), step: 1)
                            .tint(Tone.text)
                            .accessibilityLabel(String(localized: "Text size", comment: "Appearance: the text size slider"))
                            .accessibilityValue(String(localized: "\(shown.bodyPoints) pt", comment: "Appearance: the body text's size in points"))
                        Text(verbatim: "A").font(.system(size: 22)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
                    }
                }
                .padding(.horizontal, Space.groupedGutter)
                .padding(.vertical, Space.s)
            }
        }
    }
}

/// The themes on one line (item 2325): a card each, the cards of the look above in their design (a small phone in the
/// theme, in the slider's own look, its name under it, the chosen one ringed), scrolled sideways and snapping to the
/// page's gutter. The dark slider (item 3552) leads with a Same as light card, ringed while no dark pick is kept; the
/// light slider has none, and its `selected` is never `nil`. The slider runs to the screen's edges, so a card past the
/// right one peeks out and reads as more to scroll; the chosen card stands second when the page opens (the first when
/// it is the first), its neighbour before it in sight. A tap on a card cut by an edge brings it whole into view, at
/// once under Reduce Motion. VoiceOver reads a button per card, its name and "selected", and scrolls the slider as it
/// moves on.
struct ThemeSlider: View {
    /// The chosen theme, or `nil` while the Same as light card is the chosen one.
    let selected: AppTheme?
    /// The look every card draws its theme in: the light slider's light, the dark slider's dark.
    let variant: PaletteVariant
    /// The cards' accessibility ids start with it (`theme-…`, `theme-dark-…`), and the slider's is it plus `-slider`.
    let idPrefix: String
    /// The leading card's name when the slider has one (Same as light), else `nil`.
    let sameTitle: String?
    /// The theme the leading card previews, in this slider's look: the light pick, in dark.
    let sameTheme: AppTheme
    /// A card tapped: its theme, or `nil` for the leading card.
    let choose: (AppTheme?) -> Void
    @State private var position: ScrollPosition = ScrollPosition(idType: String.self)
    /// The cards wholly in sight, by id, which a tap leaves where they are.
    @State private var whole: Set<String> = []
    /// Whether the owner's finger moved the slider: until then the chosen card is placed again each time the slider's
    /// width changes.
    @State private var ownerMoved: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    var body: some View {
        ScrollView(.horizontal) {
            HStack(alignment: .top, spacing: Space.s) {
                if let sameTitle {
                    card(title: sameTitle, theme: sameTheme, chosen: selected == nil, id: "same") { choose(nil) }
                }
                ForEach(AppTheme.allCases, id: \.self) { theme in
                    card(title: theme.title, theme: theme, chosen: selected == theme, id: theme.rawValue) { choose(theme) }
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .scrollTargetLayout()
        }
        .scrollTargetBehavior(.viewAligned)
        .scrollIndicators(.hidden)
        .contentMargins(.horizontal, Space.gutter, for: .scrollContent)
        .padding(.horizontal, -Space.gutter)
        .scrollPosition($position)
        // The chosen card is placed by its offset, from the slider's width, once the slider has one, and again if that
        // width changes before the owner moves the slider. iOS 26 laid the cards out at the screen's width first and at
        // the column's after, and `scrollTo(id:anchor: .leading)` kept what it found on the first: the chosen theme's
        // neighbour stood at the right edge and the chosen one half past it (ios.yml run 48135454002,
        // `testTheSliderOpensOnTheChosenThemeInTheGutter`). The slider's own width stays the column's throughout.
        .onScrollGeometryChange(for: Int.self) { geometry in
            Int(geometry.containerSize.width.rounded())
        } action: { _, width in
            if !ownerMoved { placeChosen(sliderWidth: CGFloat(width)) }
        }
        .onScrollPhaseChange { _, phase in
            if phase == .interacting { ownerMoved = true }
        }
        .onScrollTargetVisibilityChange(idType: String.self, threshold: 0.99) { shown in whole = Set(shown) }
        .accessibilityIdentifier("\(idPrefix)-slider")
    }

    /// One card: a small phone in `theme`, in this slider's look, ringed while chosen. Its scroll id is `id`, its
    /// accessibility id the prefix and `id`.
    private func card(title: String, theme: AppTheme, chosen: Bool, id: String, select: @escaping () -> Void) -> some View {
        PreviewCard(title: title, selected: chosen, select: { tap(id: id, select: select) }) {
            PhonePreview(palette: Palette.of(theme, variant))
        }
        .containerRelativeFrame(.horizontal) { length, _ in ThemeSlider.cardWidth(length) }
        .accessibilityIdentifier("\(idPrefix)-\(id)")
        .id(id)
    }

    /// Where card `id` stands in the row: the leading card first when there is one, then the themes in their order.
    private func index(of id: String) -> Int {
        if id == "same" { return 0 }
        return (sameTitle == nil ? 0 : 1) + (AppTheme.allCases.firstIndex { $0.rawValue == id } ?? 0)
    }

    /// The chosen card's place in the row.
    private var chosenIndex: Int { selected.map { index(of: $0.rawValue) } ?? 0 }

    /// A card's width in a slider `length` wide (its gutters left out): two and a half cards in sight on a phone, so the
    /// third is cut half way by the edge whatever the phone's width, and no wider than the web's widest card (156).
    static func cardWidth(_ length: CGFloat) -> CGFloat {
        min(156, (length - 2 * Space.s) / 2.5)
    }

    /// The scroll offset that stands card `index` on the page's gutter in a slider `sliderWidth` wide: the cards before
    /// it with their spacing, less the gutter the row's margin keeps before the first. Pure.
    static func offset(ofCard index: Int, sliderWidth: CGFloat) -> CGFloat {
        CGFloat(index) * (cardWidth(sliderWidth) + Space.s) - Space.gutter
    }

    /// The card that stands first when card `index` is to be in sight with its neighbour before it: that neighbour, or
    /// the card itself when it is the first.
    static func leading(showing index: Int) -> Int { max(0, index - 1) }

    /// The chosen card second, its neighbour before it on the gutter (the first card when it is the first, as Same as
    /// light chosen opens at the start), in a slider `sliderWidth` wide.
    private func placeChosen(sliderWidth: CGFloat) {
        position.scrollTo(x: ThemeSlider.offset(ofCard: ThemeSlider.leading(showing: chosenIndex), sliderWidth: sliderWidth))
    }

    /// A card tapped: the choice is kept, and a card cut by an edge comes whole into view.
    private func tap(id: String, select: () -> Void) {
        select()
        guard !whole.contains(id) else { return }
        let shownIndexes: [Int] = whole.map { index(of: $0) }
        let tapped: Int = index(of: id)
        // Cut by the right edge: it comes in second, its neighbour before it; cut by the left: it comes in first.
        let target: Int = tapped > (shownIndexes.max() ?? tapped) ? ThemeSlider.leading(showing: tapped) : tapped
        let targetID: String = target == 0 && sameTitle != nil ? "same" : AppTheme.allCases[target - (sameTitle == nil ? 0 : 1)].rawValue
        withAnimation(reduceMotion ? nil : .smooth) { position.scrollTo(id: targetID, anchor: .leading) }
    }
}

/// A card of Appearance's choices (item 2325): a small phone above its name, on the card's surface, the chosen one
/// ringed in the ink. The look's three cards and the themes' slider are this card. It fills the width and height it is
/// given; its name wraps between words, and grows with the text size up to AX1.
struct PreviewCard<Preview: View>: View {
    let title: String
    let selected: Bool
    let select: () -> Void
    @ViewBuilder let preview: () -> Preview

    var body: some View {
        Button(action: select) {
            VStack(spacing: Space.s) {
                preview().frame(width: 52, height: 84)
                Text(title).textRole(.footnote).fontWeight(selected ? .semibold : .regular).foregroundStyle(selected ? Tone.text : Tone.secondary)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    // Past AX1 a word ("Sistem") is wider than a card and would break inside itself; a long press shows
                    // the name large instead.
                    .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                    .accessibilityIdentifier("appearance.previewTitle")
            }
            .padding(.horizontal, Space.xs)
            .padding(.vertical, Space.m)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .background(Tone.card, in: rounded(Radius.section))
            .overlay {
                if selected { rounded(Radius.section).strokeBorder(Tone.text, lineWidth: 2) }
            }
            .contentShape(rounded(Radius.section))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
        .accessibilityAddTraits(selected ? [.isSelected, .isButton] : .isButton)
        .accessibilityShowsLargeContentViewer()
    }
}

/// A tiny phone in a look, in that look's theme (item 3552): Light the light pick, Dark the dark pick, the system one
/// split down the middle, the light pick on the left and the dark pick on the right.
struct SchemePreview: View {
    let choice: ColorSchemeChoice
    let light: AppTheme
    let dark: AppTheme

    var body: some View {
        switch choice {
        case .light: PhonePreview(palette: Palette.of(light, .light))
        case .dark: PhonePreview(palette: Palette.of(dark, .dark))
        case .system:
            ZStack {
                PhonePreview(palette: Palette.of(light, .light))
                PhonePreview(palette: Palette.of(dark, .dark)).mask(alignment: .trailing) { Rectangle().frame(width: 26) }
            }
        }
    }
}

/// A tiny phone drawn in one palette, 52 by 84: a title, two lines of an answer, the owner's message on the card, and
/// the composer with its send button in the action colour, which is what tells most themes apart.
struct PhonePreview: View {
    let palette: Palette

    var body: some View {
        RoundedRectangle(cornerRadius: 12, style: .continuous)
            .fill(colour(palette.ground))
            .overlay(alignment: .top) {
                VStack(alignment: .leading, spacing: 5) {
                    Capsule().fill(colour(palette.text)).frame(width: 22, height: 4)
                    Capsule().fill(colour(palette.nested)).frame(width: 30, height: 6)
                    Capsule().fill(colour(palette.nested)).frame(width: 18, height: 6)
                    Spacer(minLength: 0)
                    HStack {
                        Spacer()
                        Capsule().fill(colour(palette.card)).frame(width: 24, height: 10)
                    }
                    HStack(spacing: 3) {
                        Capsule().fill(colour(palette.card)).frame(height: 9)
                        Circle().fill(colour(palette.action)).frame(width: 9, height: 9)
                    }
                    Capsule().fill(colour(palette.secondary)).frame(width: 14, height: 3).frame(maxWidth: .infinity)
                }
                .padding(7)
            }
            .overlay { RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(colour(palette.nested), lineWidth: 2) }
            .accessibilityHidden(true)
    }

    private func colour(_ rgb: RGB) -> Color { Color(uiColor: UIColor(rgb: rgb)) }
}

// MARK: Chat

/// Settings › Chat: the touch feedback, and what the reactions under Dot's answers do (`/api/reactions/settings`).
struct ChatSettingsPage: View {
    /// Opens scrolled to the Reactions section at the page's end (the debug scene, item 3566).
    var opensAtReactions: Bool = false
    @Environment(AppModel.self) private var model: AppModel
    @AppStorage(PrefKey.haptics) private var haptics: Bool = true
    @AppStorage(PrefKey.showSteps) private var showSteps: Bool = true
    @AppStorage(PrefKey.showMascot) private var showMascot: Bool = true
    @AppStorage(PrefKey.mascotSize) private var mascotSize: MascotSize = .medium
    @AppStorage(PrefKey.showAutoLines) private var showAutoLines: Bool = false
    @AppStorage(PrefKey.showWorkTime) private var showWorkTime: Bool = false
    @AppStorage(PrefKey.showHomeDay) private var showHomeDay: Bool = false
    @AppStorage(PrefKey.movingFaces) private var movingFaces: Bool = true
    @AppStorage(PrefKey.foldSteps) private var foldSteps: Bool = true
    /// The Mac's switch of a task's first line (item 4411); `nil` until the Mac says, and on a Mac before the switch,
    /// where the row is left out.
    @State private var firstWords: Bool?
    @State private var switchingFirstWords: Bool = false
    @State private var firstWordsProblem: SettingsFailure?
    private var reactions: ReactionPreferences { model.reactionPreferences }

    var body: some View {
        SettingsScroll(title: String(localized: "Chat", comment: "Settings row: chat preferences"), opensAtEnd: opensAtReactions) {
            // Small titled groups of one to three one-line rows (item 3618): each switch's long explanation is its
            // footnote under the row, not a description squeezed beside the switch. No explanation is lost, only moved.
            GroupedSection(header: String(localized: "Feel", comment: "Chat settings section: haptics"), footer: nil) {
                ToggleRow(
                    systemImage: "hand.tap", title: String(localized: "Haptics", comment: "Chat settings: touch feedback"),
                    description: nil, isOn: $haptics,
                    footnote: String(localized: "A light tap when you copy, swipe or send, and when an answer comes", comment: "Chat settings: what haptics do"))
            }
            GroupedSection(
                header: String(localized: "Steps", comment: "Chat settings section: a task's steps in a chat"),
                footer: String(localized: "Override Show steps in This chat.", comment: "Chat settings: footer of Show steps (item 1915)")
            ) {
                ToggleRow(
                    systemImage: "list.bullet.indent", title: String(localized: "Show steps", comment: "Settings switch: a chat shows its runs' tool calls and thoughts (item 1915)"),
                    description: nil, isOn: $showSteps,
                    footnote: String(localized: "Off: hide steps during and after tasks. Messages and status stay visible.", comment: "Description of the Show steps switch (item 1915)"))
                .accessibilityIdentifier("settings.showSteps")
                ToggleRow(
                    systemImage: "chevron.up.chevron.down", title: String(localized: "Fold steps", comment: "Settings switch: a finished task's steps start folded (item 3575)"),
                    description: nil, isOn: $foldSteps,
                    footnote: String(
                        localized: "A finished task's steps start folded under its \"Worked for …\" line; off, they start open. A stretch with a failed step starts open either way. Kept on this phone.",
                        comment: "Description of the Fold steps switch (item 3575)"))
                .accessibilityIdentifier("settings.foldSteps")
                ToggleRow(
                    systemImage: "clock", title: String(localized: "Show working time", comment: "Settings switch: a finished task keeps its Worked for line in Hide all (item 3541)"),
                    description: nil, isOn: $showWorkTime,
                    footnote: String(
                        localized: "In Hide all, a finished task keeps its \"Worked for 2m 14s\" line, which opens the steps. Off, as it starts, the answer stands alone. Kept on this phone.",
                        comment: "Description of the Show working time switch (item 3541)"))
                .accessibilityIdentifier("settings.showWorkTime")
            }
            GroupedSection(header: String(localized: "Messages", comment: "Chat settings section: what a chat shows"), footer: nil) {
                ToggleRow(
                    systemImage: "face.smiling", title: String(localized: "Show Dot in chats", comment: "Settings switch: Dot's mascot in the header of a chat with Dot (item 3009)"),
                    description: nil, isOn: $showMascot,
                    footnote: String(localized: "Shows Dot and its status at the top of chats with Dot.", comment: "Description of the Show Dot in chats switch (item 3009)"))
                .accessibilityIdentifier("settings.showMascot")
                if showMascot { MascotSizeRow(size: $mascotSize) }
                ToggleRow(
                    systemImage: "checkmark.shield", title: String(localized: "Show what ran without asking", comment: "Settings switch: a line for each action the reviewer approved (item 3541)"),
                    description: nil, isOn: $showAutoLines,
                    footnote: String(
                        localized: "A line for each action the reviewer approved. Off, as it starts, the chat leaves them out; a refusal still shows, and a step let through without asking shows no line. Kept on this phone.",
                        comment: "Description of the Show what ran without asking switch (item 3541)"))
                .accessibilityIdentifier("settings.showAutoLines")
                ToggleRow(
                    systemImage: "face.smiling", title: String(localized: "Moving faces", comment: "Settings switch: Dot's mascot and the bots' faces move while they work (item 3548)"),
                    description: nil, isOn: $movingFaces,
                    footnote: String(localized: "Off: Dot's mascot and every bot's face stand still, as they do under Reduce Motion.", comment: "Description of the Moving faces switch (item 3548)"))
                .accessibilityIdentifier("settings.movingFaces")
                if let firstWords {
                    ToggleRow(
                        systemImage: "text.bubble", title: String(localized: "Say a first line at once", comment: "Settings switch: a quick line before a task's own words (item 4411)"),
                        description: nil, isOn: Binding(get: { firstWords }, set: { on in switchFirstWords(to: on, from: firstWords) }),
                        footnote: String(
                            localized: "Before a task starts, a quick model call says in one line what Dot looks at first. It sees your message and the exchange before it, not Dot's tools. Off: you see Dot's own words first. Kept on your Mac.",
                            comment: "Description of the Say a first line at once switch (item 4411)"))
                    .disabled(switchingFirstWords)
                    .accessibilityIdentifier("settings.firstWords")
                }
            }
            if let firstWordsProblem { FailureBanner(failure: firstWordsProblem, retry: nil) }
            GroupedSection(header: String(localized: "Today", comment: "Chat settings section: the day in a new chat and on Home"), footer: nil) {
                ToggleRow(
                    systemImage: "sun.max", title: String(localized: "Show the day in a new chat", comment: "Settings switch: a new chat with Dot shows the day (item 3553)"),
                    description: nil, isOn: $showHomeDay,
                    footnote: String(
                        localized: "Over the composer of a new chat with Dot, one line of what is going on today; under it, what Dot did while you were away, then what waits for you, what works, what is due today and what ended. Off, as it starts, a new chat is Dot's greeting and the composer alone. Kept on this phone.",
                        comment: "Description of the Show the day in a new chat switch (item 3553)"))
                .accessibilityIdentifier("settings.showHomeDay")
            }
            if let problem = reactions.problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: reactions.state, retry: { reactions.load(model) }) { config in
                GroupedSection(
                    header: String(localized: "Reactions", comment: "Chat settings section: what reactions do"),
                    footer: String(localized: "These choices apply after a task ends. Turn on follow-ups to change them; when off, reactions are kept as feedback. ✋ can still hold an active task, and 📌 keeps a note.", comment: "Chat settings: when reaction choices apply and why they can be disabled")
                ) {
                    ToggleRow(
                        systemImage: "arrowshape.turn.up.left", title: String(localized: "Reactions start a follow-up", comment: "Chat settings: reactions make Dot act"),
                        description: nil,
                        isOn: Binding(get: { reactions.state.value?.followUps ?? config.followUps }, set: { reactions.setFollowUps($0, model: model) }), footnote: nil)
                        .accessibilityIdentifier("reactions.followUps")
                        .disabled(reactions.busy)
                    ForEach(ReactionSettingsKey.allCases, id: \.self) { key in
                        ReactionChoiceRow(key: key, selection: Binding(
                            get: { reactions.state.value?[key] ?? config[key] },
                            set: { if let value = ReactionAfterRun(rawValue: $0) { reactions.set(key, to: value, model: model) } }))
                    }
                    .disabled(!config.followUps || reactions.busy)
                }
            }
        }
        .task { reactions.load(model) }
        .task { firstWords = await model.readAssistant().value?.firstWords }
        .onDisappear { reactions.closed() }
    }

    /// The switch moves at once, then follows the Mac's answer; a refusal puts it back and says why.
    private func switchFirstWords(to on: Bool, from before: Bool) {
        firstWords = on
        switchingFirstWords = true
        Task {
            switch await model.write({ api throws(DaemonRequestError) in try await api.setFirstWords(on) }) {
            case .success(let saved):
                firstWords = saved.firstWords
                firstWordsProblem = nil
            case .failure(let box):
                firstWords = before
                firstWordsProblem = box.failure
            }
            switchingFirstWords = false
        }
    }
}

/// Settings › Chat › Size (item 4064), under Show Dot in chats while it is on: its three choices side by side, under
/// the words of the row above.
private struct MascotSizeRow: View {
    @Binding var size: MascotSize
    @Environment(\.listDensity) private var density: ListDensity

    var body: some View {
        let title: String = String(localized: "Size", comment: "Settings › Chat: how large Dot's mascot stands (item 4064)")
        VStack(alignment: .leading, spacing: Space.xs) {
            // VoiceOver reads the word before the choices: a segmented picker speaks its segments alone.
            Text(title).textRole(.body).foregroundStyle(Tone.text)
            Picker(title, selection: $size) {
                ForEach(MascotSize.allCases, id: \.self) { choice in Text(choice.title).tag(choice) }
            }
            .pickerStyle(.segmented)
            .accessibilityIdentifier("settings.mascotSize")
        }
        .iconSlotIndent()
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, density.metrics.padding)
    }
}

/// One row per server reaction (item 3566): the emoji and name on the left, the choice on the right at the one
/// aligned edge every menu row shares, showing the chosen value; a tap opens the two choices in full words.
private struct ReactionChoiceRow: View {
    let key: ReactionSettingsKey
    @Binding var selection: String

    var body: some View {
        MenuPickerRow(
            title: "\(label.emoji) \(label.name)",
            choices: [
                MenuChoice(
                    value: ReactionAfterRun.followUp.rawValue,
                    title: String(localized: "Start a follow-up", comment: "Reaction setting: start a new task after reacting to an ended task")),
                MenuChoice(
                    value: ReactionAfterRun.feedback.rawValue,
                    title: String(localized: "Keep as feedback", comment: "Reaction setting: record the reaction without starting a task")),
            ],
            selection: $selection)
            .accessibilityIdentifier("reactions.after.\(key.rawValue)")
    }

    private var label: (emoji: String, name: String) {
        switch key {
        case .good: ("👍", String(localized: "Good", comment: "Reaction setting row: thumbs up"))
        case .love: ("❤️", String(localized: "Love", comment: "Reaction setting row: heart"))
        case .wrong: ("👎", String(localized: "Wrong", comment: "Reaction setting row: thumbs down"))
        case .again: ("🔁", String(localized: "Do it again", comment: "Reaction setting row: ask to do it again"))
        case .explain: ("❓", String(localized: "Explain", comment: "Reaction setting row: ask why"))
        case .hold: ("✋", String(localized: "Hold", comment: "Reaction setting row: raised hand"))
        }
    }
}

/// All seven controls write one full-config response; serialize reads and writes across views so a late reply cannot
/// overwrite a newer choice. In particular, a page opened during a write must not read the daemon's tentative state.
@MainActor
@Observable
final class ReactionPreferences {
    private(set) var state: Loadable<ReactionsConfig> = .loading
    private(set) var problem: SettingsFailure?
    private(set) var busy: Bool = false

    func load(_ model: AppModel) {
        guard !busy else { return }
        busy = true
        state = .loading
        problem = nil
        // The read belongs to these settings, not to the view that can be closed and opened again meanwhile.
        Task {
            defer { busy = false }
            state = await model.read { api throws(DaemonRequestError) in try await api.reactionSettings() }
        }
    }

    func closed() { if !busy { state = .loading; problem = nil } }

    func setFollowUps(_ on: Bool, model: AppModel) {
        guard !busy, let before = state.value, before.followUps != on else { return }
        save(before.with(followUps: on), replacing: before, model: model) { api throws(DaemonRequestError) in
            try await api.setReactionsFollowUps(on)
        }
    }

    func set(_ key: ReactionSettingsKey, to value: ReactionAfterRun, model: AppModel) {
        guard !busy, let before = state.value, before.followUps, before[key] != value.rawValue else { return }
        save(before.with(key, after: value), replacing: before, model: model) { api throws(DaemonRequestError) in
            try await api.setReactionSetting(key, value: value)
        }
    }

    private func save(
        _ next: ReactionsConfig, replacing before: ReactionsConfig, model: AppModel,
        write: @escaping (DaemonAPI) async throws(DaemonRequestError) -> ReactionsConfig
    ) {
        busy = true
        state = .loaded(next)
        problem = nil
        Task {
            defer { busy = false }
            switch await model.write(write) {
            case .success(let saved): state = .loaded(saved)
            case .failure(let box): state = .loaded(before); problem = box.failure
            }
        }
    }
}
