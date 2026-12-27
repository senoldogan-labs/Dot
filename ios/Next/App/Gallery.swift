import DotEngine
#if DEBUG
import DotLook
import SwiftUI

/// The gallery's pages; `-DotNextGallery <page>` opens one at launch (debug builds) for screenshots without taps.
enum GalleryPage: String, CaseIterable, Identifiable, Sendable {
    case tokens
    case rows
    case controls
    case feedback
    case transcript
    case choiceDelivery
    case helpers
    case chrome
    case symbols
    case liveCard

    var id: String { rawValue }

    var title: String {
        switch self {
        case .tokens: String(localized: "Colour and type", comment: "Component gallery (debug builds): a heading or sample text")
        case .rows: String(localized: "Rows and sections", comment: "Component gallery (debug builds): a heading or sample text")
        case .controls: String(localized: "Buttons, chips, status", comment: "Component gallery (debug builds): a heading or sample text")
        case .feedback: String(localized: "Empty, loading, notices, toast", comment: "Component gallery (debug builds): a heading or sample text")
        case .transcript: String(localized: "Transcript", comment: "Component gallery (debug builds): a heading or sample text")
        case .choiceDelivery: String(localized: "What should I research?", comment: "Component gallery (debug builds): a heading or sample text")
        case .helpers: String(localized: "Helpers and background work", comment: "Component gallery (debug builds): a heading or sample text")
        case .chrome: String(localized: "Composer and floating control", comment: "Component gallery (debug builds): a heading or sample text")
        case .symbols: String(localized: "Symbols", comment: "Component gallery (debug builds): a heading or sample text")
        case .liveCard: String(localized: "Live Activity", comment: "Component gallery (debug builds): a heading or sample text")
        }
    }
}

struct GalleryIndex: View {
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    var body: some View {
        List(GalleryPage.allCases) { page in
            NavigationLink(page.title) { GalleryPageView(page: page).pushedPageChrome(clearPushes) }
                .listRowBackground(Tone.card)
        }
        .pageGround()
        .navigationTitle(String(localized: "Gallery", comment: "Component gallery (debug builds): a heading or sample text"))
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// One page of the gallery: every component of the page in its states, on the page ground.
struct GalleryPageView: View {
    let page: GalleryPage

    var body: some View {
        Group {
            switch page {
            case .symbols: SymbolSampleSheet()
            case .chrome: ChromeGallery()
            default:
                ScrollView {
                    VStack(alignment: .leading, spacing: Space.groupedGutter) {
                        switch page {
                        case .tokens: TokensGallery()
                        case .rows: RowsGallery()
                        case .controls: ControlsGallery()
                        case .feedback: FeedbackGallery()
                        case .transcript: TranscriptGallery()
                        case .choiceDelivery: ChoiceGallery(deliveryWalk: true)
                        case .helpers: HelpersGallery()
                        case .liveCard: LiveCardGallery()
                        case .chrome, .symbols: EmptyView()
                        }
                    }
                    .padding(.horizontal, Space.gutter)
                    .padding(.vertical, Space.groupedGutter)
                    .readableColumn()
                }
            }
        }
        .background(Tone.ground)
        .navigationTitle(page.title)
        .navigationBarTitleDisplayMode(.inline)
    }
}

private struct Swatch: View {
    let name: String
    let fill: Color

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            // A hairline on the swatch only, so a surface shows on the card it would otherwise match (gallery only).
            rounded(Radius.inner).fill(fill).frame(height: 44)
            Text(name).textRole(.caption).foregroundStyle(Tone.secondary)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(name)
    }
}

private struct TokensGallery: View {
    var body: some View {
        GroupedSection(header: String(localized: "Surfaces (no strokes)", comment: "Component gallery (debug builds): a heading or sample text"), footer: String(localized: "Ground · card and grouped · nested and pressed · sheet · opaque glass for Reduce Transparency.", comment: "Component gallery (debug builds): a heading or sample text")) {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 92), spacing: Space.s)], spacing: Space.s) {
                Swatch(name: String(localized: "ground", comment: "Component gallery (debug builds): the name of a surface colour token"), fill: Tone.ground)
                Swatch(name: String(localized: "card", comment: "Component gallery (debug builds): the name of a surface colour token"), fill: Tone.card)
                Swatch(name: String(localized: "nested", comment: "Component gallery (debug builds): the name of a surface colour token"), fill: Tone.nested)
                Swatch(name: String(localized: "sheet", comment: "Component gallery (debug builds): the name of a surface colour token"), fill: Tone.sheet)
                Swatch(name: String(localized: "glass fallback", comment: "Component gallery (debug builds): the name of a surface colour token"), fill: Tone.glassFallback)
            }
            .padding(Space.groupedGutter)
        }
        GroupedSection(header: String(localized: "Ink", comment: "Component gallery (debug builds): a heading or sample text"), footer: String(localized: "Ink is the only accent. Amber means it waits on you; red means it failed.", comment: "Component gallery (debug builds): a heading or sample text")) {
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(String(localized: "Primary words", comment: "Component gallery (debug builds): a heading or sample text")).textRole(.body).foregroundStyle(Tone.text)
                Text(String(localized: "Secondary words", comment: "Component gallery (debug builds): a heading or sample text")).textRole(.body).foregroundStyle(Tone.secondary)
                Text(String(localized: "Tertiary words", comment: "Component gallery (debug builds): a heading or sample text")).textRole(.body).foregroundStyle(Tone.tertiary)
                Text(String(localized: "Waiting on you", comment: "Component gallery (debug builds): a heading or sample text")).textRole(.body).foregroundStyle(Tone.warn)
                Text(String(localized: "Failed", comment: "Component gallery (debug builds): a heading or sample text")).textRole(.body).foregroundStyle(Tone.failure)
                HStack(spacing: Space.xs) {
                    Image(systemName: "chevron.right").foregroundStyle(Tone.glyph)
                    Text(String(localized: "glyph (3:1)", comment: "Component gallery (debug builds): a heading or sample text")).textRole(.caption).foregroundStyle(Tone.tertiary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Space.groupedGutter)
        }
        GroupedSection(header: String(localized: "Type roles", comment: "Component gallery (debug builds): a heading or sample text"), footer: String(localized: "System font, scaled with Dynamic Type; body 16/23.", comment: "Component gallery (debug builds): a heading or sample text")) {
            VStack(alignment: .leading, spacing: Space.xs) {
                ForEach(TypeRole.allCases, id: \.self) { role in
                    Text(verbatim: "\(role.rawValue) \(Int(role.points.size))/\(Int(role.points.lineHeight)) · 12:04")
                        .textRole(role)
                        .tabularNumbers()
                        .foregroundStyle(Tone.text)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Space.groupedGutter)
        }
        GroupedSection(header: String(localized: "DotType roles", comment: "Component gallery (debug builds): a heading or sample text"), footer: String(localized: "Named by meaning; today's points, body 16/23.", comment: "Component gallery (debug builds): a heading or sample text")) {
            VStack(alignment: .leading, spacing: Space.xs) {
                ForEach(DotType.allCases, id: \.self) { role in
                    Text(verbatim: "\(role.rawValue) \(Int(role.points.size))/\(Int(role.points.lineHeight))")
                        .dotRole(role)
                        .foregroundStyle(Tone.text)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Space.groupedGutter)
        }
    }
}

private struct RowsGallery: View {
    @State private var notify: Bool = true
    @State private var haptics: Bool = false
    @State private var choice: String = String(localized: "System", comment: "Component gallery (debug builds): a heading or sample text")

    var body: some View {
        GroupedSection(header: String(localized: "List rows", comment: "Component gallery (debug builds): a heading or sample text"), footer: String(localized: "49 pt, 63 with a description; no separators inside a section.", comment: "Component gallery (debug builds): a heading or sample text")) {
            ListRow(systemImage: "desktopcomputer", title: String(localized: "This Mac", comment: "Component gallery (debug builds): a heading or sample text"), description: nil, accessory: .detailAndChevron("mac.tailnet.ts.net"))
            ListRow(systemImage: "bell", title: String(localized: "Notifications", comment: "Component gallery (debug builds): a heading or sample text"), description: String(localized: "Needs you, questions, done", comment: "Component gallery (debug builds): a heading or sample text"), accessory: .chevron)
            ListRow(systemImage: "info.circle", title: String(localized: "Version", comment: "Component gallery (debug builds): a heading or sample text"), description: nil, accessory: .detail("0.1.0 (1)"))
            ListRow(systemImage: nil, title: String(localized: "A row with no glyph", comment: "Component gallery (debug builds): a heading or sample text"), description: nil, accessory: .none)
        }
        // A section that offers an experimental feature (item 2492).
        GroupedSection(header: String(localized: "This Mac", comment: "Component gallery (debug builds): a heading or sample text"), footer: nil, experimental: true) {
            ListRow(systemImage: "iphone", title: String(localized: "A row with no glyph", comment: "Component gallery (debug builds): a heading or sample text"), description: nil, accessory: .none)
        }
        GroupedSection(header: String(localized: "Toggles", comment: "Component gallery (debug builds): a heading or sample text"), footer: nil) {
            ToggleRow(systemImage: "bell.badge", title: String(localized: "Needs you", comment: "Component gallery (debug builds): a heading or sample text"), description: String(localized: "An approval or a question waits.", comment: "Component gallery (debug builds): a heading or sample text"), isOn: $notify, footnote: nil)
            ToggleRow(systemImage: "hand.tap", title: String(localized: "Haptics while text streams", comment: "Component gallery (debug builds): a heading or sample text"), description: nil, isOn: $haptics, footnote: nil)
        }
        GroupedSection(header: String(localized: "Appearance", comment: "Component gallery (debug builds): a heading or sample text"), footer: String(localized: "Only the checkmark marks the chosen row.", comment: "Component gallery (debug builds): a heading or sample text")) {
            ForEach([String(localized: "System", comment: "Component gallery (debug builds): a heading or sample text"), String(localized: "Light", comment: "Component gallery (debug builds): a heading or sample text"), String(localized: "Dark", comment: "Component gallery (debug builds): a heading or sample text")], id: \.self) { option in
                RadioRow(title: option, description: nil, isSelected: choice == option) { choice = option }
            }
        }
    }
}

private struct ControlsGallery: View {
    @State private var filter: String = String(localized: "All", comment: "Component gallery (debug builds): a heading or sample text")

    var body: some View {
        GroupedSection(header: String(localized: "Buttons", comment: "Component gallery (debug builds): a heading or sample text"), footer: String(localized: "Ink primary · neutral secondary · red words on a neutral fill.", comment: "Component gallery (debug builds): a heading or sample text")) {
            VStack(alignment: .leading, spacing: Space.s) {
                Button(String(localized: "Allow once", comment: "Component gallery (debug builds): a heading or sample text"), action: {}).buttonStyle(PrimaryButtonStyle())
                Button(String(localized: "Deny", comment: "Component gallery (debug builds): a heading or sample text"), action: {}).buttonStyle(SecondaryButtonStyle())
                Button(String(localized: "Delete chat", comment: "Component gallery (debug builds): a heading or sample text"), role: .destructive, action: {}).buttonStyle(DestructiveButtonStyle())
                Button(String(localized: "Disabled", comment: "Component gallery (debug builds): a heading or sample text"), action: {}).buttonStyle(PrimaryButtonStyle()).disabled(true)
                Button(action: {}) {
                    Text(String(localized: "Allow once", comment: "Component gallery (debug builds): a heading or sample text"))
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(PrimaryButtonStyle())
            }
            .padding(Space.groupedGutter)
        }
        GroupedSection(header: String(localized: "Chips", comment: "Component gallery (debug builds): a heading or sample text"), footer: nil) {
            ScrollView(.horizontal) {
                HStack(spacing: Space.xs) {
                    ForEach([String(localized: "All", comment: "Component gallery (debug builds): a heading or sample text"), String(localized: "Needs you", comment: "Component gallery (debug builds): a heading or sample text"), String(localized: "Working", comment: "Component gallery (debug builds): a heading or sample text"), String(localized: "Settled", comment: "Component gallery (debug builds): a heading or sample text")], id: \.self) { name in
                        Chip(title: name, systemImage: nil, isSelected: filter == name) { filter = name }
                    }
                    Chip(title: String(localized: "Default · medium", comment: "Component gallery (debug builds): a heading or sample text"), systemImage: "cpu", isSelected: false) {}
                }
                .padding(.horizontal, Space.groupedGutter)
            }
            .scrollIndicators(.hidden)
        }
        GroupedSection(header: String(localized: "Status words", comment: "Component gallery (debug builds): a heading or sample text"), footer: String(localized: "The order is the priority when several hold.", comment: "Component gallery (debug builds): a heading or sample text")) {
            VStack(alignment: .leading, spacing: Space.s) {
                ForEach(ChatStatus.allCases, id: \.self) { StatusWord(status: $0) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Space.groupedGutter)
        }
        GroupedSection(header: String(localized: "Agents", comment: "Component gallery (debug builds): a heading or sample text"), footer: String(localized: "Dot wears its face; another agent a neutral disc.", comment: "Component gallery (debug builds): a heading or sample text")) {
            HStack(spacing: Space.m) {
                DotFace(size: 36)
                AgentAvatar(size: 36)
                SpeakerLine(agent: "Dot")
                SpeakerLine(agent: "Research")
            }
            .padding(Space.groupedGutter)
        }
    }
}

private struct FeedbackGallery: View {
    @State private var toast: ToastMessage? = ToastMessage(
        id: UUID(), text: String(localized: "Removed from the queue", comment: "Component gallery (debug builds): a heading or sample text"), systemImage: "checkmark.circle", actionTitle: String(localized: "Undo", comment: "Component gallery (debug builds): a heading or sample text"))

    var body: some View {
        Notice(tone: .info, message: String(localized: "Offline · saved 4 min ago", comment: "Component gallery (debug builds): a heading or sample text"), dismiss: nil)
        Notice(tone: .warn, message: String(localized: "Dot waits for you in 2 chats", comment: "Component gallery (debug builds): a heading or sample text"), dismiss: {})
        Notice(tone: .failure, message: String(localized: "The Mac refused this phone's key. Pair again.", comment: "Component gallery (debug builds): a heading or sample text"), dismiss: {})
        GroupedSection(header: String(localized: "Empty", comment: "Component gallery (debug builds): a heading or sample text"), footer: nil) {
            EmptyState(
                title: String(localized: "No chats yet", comment: "Component gallery (debug builds): a heading or sample text"), systemImage: "bubble.left.and.bubble.right",
                detail: String(localized: "Ask Dot for anything: a task, a lesson, an errand on the Mac.", comment: "Dot's empty chat (and the component gallery): what to ask Dot"), actionTitle: String(localized: "New chat", comment: "Component gallery (debug builds): a heading or sample text"),
                action: {})
        }
        GroupedSection(header: String(localized: "Welcome of an empty Dot", comment: "Component gallery (debug builds): a heading or sample text"), footer: nil) {
            VStack(spacing: Space.s) {
                DotFace(size: 56)
                WelcomeMessage(text: welcomeWords(name: "Dot"))
            }
            .padding(Space.groupedGutter)
        }
        GroupedSection(header: String(localized: "Loading", comment: "Component gallery (debug builds): a heading or sample text"), footer: nil) {
            LoadingState(message: String(localized: "Reading your chats…", comment: "Component gallery (debug builds): a heading or sample text")).frame(height: 160)
        }
        Color.clear.frame(height: 72)
            .toastHost($toast, seconds: 600) { _ in }
    }
}

private struct TranscriptGallery: View {
    var body: some View {
        UserBubble(text: String(localized: "Why does the parser test fail only on CI?", comment: "Component gallery (debug builds): a heading or sample text"))
        UserBubble(text: String(localized: "Short one", comment: "Component gallery (debug builds): a heading or sample text"))
        SpeakerLine(agent: "Dot")
        ToolGroup(summary: String(localized: "Worked for 2m 14s · 5 steps · 1 failed", comment: "Component gallery (debug builds): a heading or sample text"), calls: Samples.toolCalls, startsOpen: true)
        ToolGroup(summary: String(localized: "Worked for 48s · 4 steps", comment: "Component gallery (debug builds): a heading or sample text"), calls: Samples.computerUse, startsOpen: false)
        HelperGroup(helpers: Samples.helpers, open: { _ in })
        AnswerText(text: Samples.answer())
        CodeBlock(language: "python", code: Samples.code)
        ChoiceGallery(deliveryWalk: false)
    }
}

/// The choice card (item 2457): open, with its options lettered, and folded to each of its ends (item 2689): the option
/// chosen, an answer written in the chat, asked again, closed by the run with its reason, and ended another way.
private struct ChoiceGallery: View {
    let deliveryWalk: Bool
    init(deliveryWalk: Bool) { self.deliveryWalk = deliveryWalk }
    @State private var tapped = false
    @State private var endedOnMac = false
    private let question: String = String(localized: "What should I research?", comment: "Component gallery (debug builds): a heading or sample text")
    private let choices: [AskOption] = [
        AskOption(label: String(localized: "New jobs in Oulu and remote", comment: "Component gallery (debug builds): a heading or sample text"), detail: "", recommended: false),
        AskOption(label: String(localized: "New launch channels for Gistsmith", comment: "Component gallery (debug builds): a heading or sample text"), detail: "", recommended: false),
        AskOption(label: String(localized: "Agent projects like Dot", comment: "Component gallery (debug builds): a heading or sample text"), detail: "", recommended: false),
    ]

    private func entry(phase: AskPhase) -> DockEntry? {
        let record: ApprovalRecord = ApprovalRecord(
            id: "apr_gallery", runId: "run_gallery", createdAt: 0, status: "left", tool: "ask_user", summary: question, severity: "question",
            args: ["question": .string(question), "mid_run": .bool(true), "options": .array(choices.map { .object(["label": .string($0.label)]) })],
            note: nil, keptUntil: nil, decidedBy: nil)
        return choiceEntries(
            dockEntries(asks: [record], chatRuns: ["run_gallery"], outbox: [], online: true, local: [record.id: phase], shown: [], decided: [:], answeredHere: [])
        )["apr_gallery"]
    }

    var body: some View {
        if deliveryWalk {
            ChoiceCard(
                anchor: AskAnchor(id: "ask:apr_gallery", approvalId: "apr_gallery", severity: "question", summary: question,
                    status: endedOnMac ? "approved" : "left", decider: endedOnMac ? .elsewhere : nil,
                    note: endedOnMac ? choices[1].label : "", choices: choices, decidedBy: nil),
                entry: endedOnMac ? nil : entry(phase: tapped ? .queuedOffline : .pending),
                reply: endedOnMac ? .tooLate : tapped ? .attempted : nil, waiting: nil,
                decide: { _, _, _ in tapped = true })
            if tapped && !endedOnMac {
                Button(action: { endedOnMac = true }) { Image(systemName: "chevron.right") }
                    .accessibilityLabel(String(localized: "Next", comment: "Moves to the next step"))
                    .accessibilityIdentifier("choiceGallery.macEnded")
            }
        } else {
            examples
        }
    }

    @ViewBuilder private var examples: some View {
        ChoiceCard(
            anchor: AskAnchor(id: "ask:apr_gallery", approvalId: "apr_gallery", severity: "question", summary: question, status: "left", decider: nil, note: "", choices: choices,
                decidedBy: nil),
            entry: entry(phase: .pending), reply: nil, waiting: nil, decide: { _, _, _ in })
        ChoiceCard(
            anchor: AskAnchor(
                id: "ask:apr_gallery_done", approvalId: "apr_gallery_done", severity: "question", summary: question, status: "approved", decider: .thisPhone,
                note: choices[1].label, choices: choices, decidedBy: nil),
            entry: nil, reply: nil, waiting: nil, decide: { _, _, _ in })
        ended("chat", status: "approved", decidedBy: QuestionCardDeciders.chat, note: String(localized: "Look at agent projects first", comment: "Component gallery (debug builds): a heading or sample text"))
        ended("replaced", status: "expired", decidedBy: QuestionCardDeciders.replaced, note: "")
        ended("closed", status: "expired", decidedBy: QuestionCardDeciders.agent, note: String(localized: "I found it in your notes", comment: "Component gallery (debug builds): a heading or sample text"))
        ended("expired", status: "expired", decidedBy: nil, note: "")
    }

    /// A card that ended without a press on it, folded as its status and who decided say.
    private func ended(_ id: String, status: String, decidedBy: String?, note: String) -> ChoiceCard {
        ChoiceCard(
            anchor: AskAnchor(
                id: "ask:apr_gallery_\(id)", approvalId: "apr_gallery_\(id)", severity: "question", summary: question, status: status, decider: nil,
                note: note, choices: choices, decidedBy: decidedBy),
            entry: nil, reply: nil, waiting: nil, decide: { _, _, _ in })
    }
}

private struct ChromeGallery: View {
    @State private var empty: String = ""
    @State private var voice: VoiceInput = VoiceInput()
    @State private var long: String =
        String(localized: "Book the dentist for next week, afternoons if you can, and tell me the price before you pay anything.", comment: "Component gallery (debug builds): a heading or sample text")

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                Text(String(localized: "Composer at rest", comment: "Component gallery (debug builds): a heading or sample text")).textRole(.footnote).foregroundStyle(Tone.secondary)
                ComposerView(text: $empty, attachments: .constant([]), quote: .constant(nil), placeholder: String(localized: "Message Dot", comment: "Component gallery (debug builds): a heading or sample text"), buttons: composerButtons(hasContent: !empty.isEmpty, runActive: false, editing: false), perform: { _ in }, model: ModelChoice(ref: "default", label: "Opus 5.5", mode: .auto, effort: "medium", once: nil, fast: true), openSettings: {}, suggestions: .none, voice: voice)
                Text(String(localized: "Composer expanded", comment: "Component gallery (debug builds): a heading or sample text")).textRole(.footnote).foregroundStyle(Tone.secondary)
                ComposerView(text: $long, attachments: .constant([]), quote: .constant(nil), placeholder: String(localized: "Message Dot", comment: "Component gallery (debug builds): a heading or sample text"), buttons: composerButtons(hasContent: !long.isEmpty, runActive: false, editing: false), perform: { _ in }, model: ModelChoice(ref: "default", label: "Opus 5.5", mode: .auto, effort: "medium", once: nil, fast: true), openSettings: {}, suggestions: .none, voice: voice)
                Text(String(localized: "Floating control", comment: "Component gallery (debug builds): a heading or sample text")).textRole(.footnote).foregroundStyle(Tone.secondary)
                FloatingWorkingControl(link: nil, showsScrollToBottom: true, openStatus: {}, scrollToBottom: {})
                FloatingWorkingControl(link: LinkLine(lastContact: 0), showsScrollToBottom: true, openStatus: {}, scrollToBottom: {})
                FloatingWorkingControl(link: LinkLine(lastContact: nil), showsScrollToBottom: false, openStatus: {}, scrollToBottom: {})
            }
            .padding(.horizontal, Space.gutter)
            .padding(.vertical, Space.groupedGutter)
        }
    }
}

private struct HelpersGallery: View {
    var body: some View {
        GroupedSection(header: String(localized: "Helpers", comment: "Title of the sheet of a chat's helpers"), footer: nil) {
            VStack(spacing: 0) {
                ForEach(Samples.helpers(now: .now), id: \.runId) { helper in
                    HelperRowView(line: helperRowLineWithStep(helperRowFacts(helper, stopsAsked: []), agents: []), open: {}, stop: {})
                }
            }
            .padding(.horizontal, Space.groupedGutter)
        }
        GroupedSection(header: String(localized: "Background work", comment: "Title of the sheet of what still works for a chat"), footer: nil) {
            VStack(spacing: 0) {
                ForEach(Samples.backgroundWork) { work in BackgroundWorkRow(work: work, open: {}) }
            }
            .padding(.horizontal, Space.groupedGutter)
        }
    }
}

/// The sample chat of wave N0, kept as the gallery's fixture (the shipped chat is `ChatScreen`, on the store).
struct SampleChatScreen: View {
    let chat: SampleChat
    @State private var draft: String = ""
    @State private var voice: VoiceInput = VoiceInput()
    @State private var panel: ChatPanel?

    init(chat: SampleChat, initialPanel: ChatPanel?) {
        self.chat = chat
        _panel = State(initialValue: initialPanel)
    }

    @Environment(\.horizontalSizeClass) private var sizeClass: UserInterfaceSizeClass?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.m) {
                UserBubble(text: String(localized: "Book me the dentist for next week, afternoons if you can.", comment: "Sample owner message in the placeholder screen of wave N0"))
                SpeakerLine(agent: "Dot")
                ToolGroup(summary: String(localized: "Worked for 2m 14s · 4 steps", comment: "Work-log group summary (sample)"), calls: Samples.computerUse, startsOpen: true)
                HelperGroup(helpers: Samples.helpers, open: { _ in })
                AnswerText(text: Samples.booking())
                Notice(tone: .warn, message: String(localized: "Dot waits for you: pay the 20 € deposit?", comment: "Sample notice: Dot waits for a payment approval"), dismiss: nil)
            }
            .frame(maxWidth: proseWidth)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, Space.gutter)
            .padding(.vertical, Space.m)
        }
        .defaultScrollAnchor(.bottom)
        .scrollDismissesKeyboard(.interactively)
        .background(Tone.ground)
        .navigationTitle(chat.title)
        .navigationSubtitle(subtitle)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(sizeClass == .regular ? .automatic : .hidden, for: .tabBar)
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button { panel = .files } label: { AppLabel(String(localized: "Changes and files", comment: "Chat header quick panel: what the run changed"), systemImage: "folder", textStyle: .body) }
                Button {
                    panel = .agents
                } label: { AppLabel(String(localized: "Helpers", comment: "Chat header quick panel: the chat's helpers"), systemImage: "person.2", textStyle: .body) }
                Button { panel = .screen } label: { AppLabel(String(localized: "The Mac's screen", comment: "Chat header quick panel: the Mac's live screen"), systemImage: "desktopcomputer", textStyle: .body) }
            }
        }
        .sheet(item: $panel) { panel in
            switch panel {
            case .agents: AgentsSheet(helpers: Samples.helpers(now: .now), close: { self.panel = nil })
            case .files, .queue, .inspector, .model, .plan, .tasks, .chats, .gallery, .taskResult:
                EmptyState(
                    title: String(localized: "No changes yet", comment: "Changes panel empty state"), systemImage: "folder",
                    detail: String(localized: "Files the task changes show here.", comment: "Changes panel empty state detail"),
                    actionTitle: nil, action: {}
                )
                .inspectorSheet(
                    title: String(localized: "Changes and files", comment: "Chat header quick panel: what the run changed"),
                    close: { self.panel = nil })
            case .screen:
                EmptyState(
                    title: String(localized: "See and use the Mac", comment: "Activity screen row: opens the Mac's live screen, which the phone can also control"),
                    systemImage: "desktopcomputer",
                    detail: String(localized: "The live screen comes in a later version.", comment: "Mac screen panel placeholder"),
                    actionTitle: nil, action: {}
                )
                .inspectorSheet(
                    title: String(localized: "The Mac's screen", comment: "Chat header quick panel: the Mac's live screen"),
                    close: { self.panel = nil })
            }
        }
        .safeAreaInset(edge: .bottom) {
            VStack(alignment: .trailing, spacing: Space.xs) {
                FloatingWorkingControl(link: nil, showsScrollToBottom: true, openStatus: {}, scrollToBottom: {})
                    .frame(maxWidth: .infinity, alignment: .center)
                ComposerView(text: $draft, attachments: .constant([]), quote: .constant(nil), placeholder: String(localized: "Message Dot", comment: "Placeholder of the composer"), buttons: composerButtons(hasContent: !draft.isEmpty, runActive: false, editing: false), perform: { _ in }, model: ModelChoice(ref: "default", label: "Opus 5.5", mode: .auto, effort: "medium", once: nil, fast: true), openSettings: {}, suggestions: .none, voice: voice)
            }
            .frame(maxWidth: proseWidth)
            .padding(.horizontal, Space.s)
            .padding(.bottom, Space.xs)
        }
    }

    /// Who and where (plan §18): the agent and the Mac.
    private var subtitle: String { [chat.agent, Samples.macName].joined(separator: " · ") }

    /// The reading column: about 68 characters of the body font on a wide screen, the full width on a phone.
    private var proseWidth: CGFloat? {
        guard sizeClass == .regular else { return nil }
        return ProseColumn.width(charactersPerLine: ProseColumn.target, font: ProseColumn.bodyFont(dynamicTypeSize))
    }
}

#endif
