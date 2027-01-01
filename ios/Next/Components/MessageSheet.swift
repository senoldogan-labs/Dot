import AVFoundation
import DotEngine
import NaturalLanguage
import Observation
import SwiftUI
import UIKit
import os

/// Reads a text aloud with the iPhone's own voice (web `readaloud.js`, item 574) or one of Dot's (item 4311), in the
/// language the owner chose or the one the text is written in (item 4134): one text at a time; nothing leaves the phone.
@MainActor
@Observable
final class ReadAloud: NSObject, AVSpeechSynthesizerDelegate {
    static let shared: ReadAloud = ReadAloud()
    /// The id of the message being read, `nil` when nothing is.
    private(set) var reading: String?
    /// Why the last sample of a voice was not heard, until the next one.
    private(set) var failure: String?
    /// One of Dot's voices holds the loudspeaker.
    @ObservationIgnored private var sounding: Bool = false
    @ObservationIgnored private let synthesizer: AVSpeechSynthesizer = AVSpeechSynthesizer()
    /// The loudspeaker of Dot's own voices; none until one of them says something (item 4477).
    @ObservationIgnored private(set) var mouth: OwnMouth?
    @ObservationIgnored private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "read-aloud")

    /// The app has one, `shared`; a test makes its own.
    override init() {
        super.init()
        synthesizer.delegate = self
        // A chat's first message makes this. The first audio engine of a launch takes the system 0.13 to 0.25 s, whoever asks for it, and
        // the next ones a millisecond: that part is paid here, away from the main thread, so that no tap on Dictate, Talk or Read aloud
        // waits for it either (item 4477).
        Task.detached(priority: .utility) { _ = AVAudioEngine().mainMixerNode }
    }

    /// Reads `text`, or stops it when it is being read; `failed` is told in the owner's words why nothing is heard.
    func toggle(_ text: String, id: String, failed: @escaping @MainActor (String) -> Void) {
        if reading == id {
            stop()
            return
        }
        stop()
        reading = id
        if let own = SpeechVoices.own(Self.language(toRead: text)) {
            speak(text, own: own, failed: failed)
            return
        }
        let utterance: AVSpeechUtterance = AVSpeechUtterance(string: text)
        utterance.voice = Self.voice(toRead: text)
        synthesizer.speak(utterance)
    }

    func stop() {
        synthesizer.stopSpeaking(at: .immediate)
        quiet()
        failure = nil
    }

    /// Nothing is read any more: the loudspeaker, the voice's memory and other apps' sound are let go.
    private func quiet() {
        reading = nil
        guard sounding else { return }
        sounding = false
        mouth?.close()
        do {
            try AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        } catch {
            logger.error("the audio session stayed open error=\(String(describing: error), privacy: .public)")
        }
    }

    /// With one of Dot's voices, over other apps' sound, which is only made quieter meanwhile.
    private func speak(_ words: String, own: OwnVoice, failed: @escaping @MainActor (String) -> Void) {
        let session: AVAudioSession = .sharedInstance()
        sounding = true
        do {
            try session.setCategory(.playback, mode: .spokenAudio, options: [.duckOthers])
            try session.setActive(true)
        } catch {
            ended(own, failure: error, failed: failed)
            return
        }
        let mouth: OwnMouth = mouth ?? OwnMouth()
        self.mouth = mouth
        mouth.speak(words, voice: own, rate: 1, began: {}) { [weak self] failure in self?.ended(own, failure: failure, failed: failed) }
    }

    private func ended(_ own: OwnVoice, failure: (any Error)?, failed: @MainActor (String) -> Void) {
        quiet()
        guard let failure else { return }
        logger.error("reading aloud failed voice=\(own.rawValue, privacy: .public) error=\(String(describing: failure), privacy: .public)")
        failed(String(localized: "The voice \(own.name) could not speak. Choose another one in Settings › Voice.", comment: "Read aloud, or a sample of a voice: one of Dot's own voices failed; the argument is its name"))
    }

    /// Says one sentence in the voice the owner is choosing; a message being read stops.
    func sample(_ words: String, voice: String) {
        stop()
        if let own = OwnVoice(id: voice) {
            speak(words, own: own) { [weak self] why in self?.failure = why }
            return
        }
        let utterance: AVSpeechUtterance = AVSpeechUtterance(string: words)
        utterance.voice = AVSpeechSynthesisVoice(identifier: voice)
        synthesizer.speak(utterance)
    }

    /// The language `text` is read in, by the owner's choice (item 4134).
    static func language(toRead text: String) -> String {
        readingLanguage(SpeechVoices.choice(.standard), guessed: language(of: text))
    }

    /// The voice that reads `text`: the system's for the exact tag recognised while that decides (`scriptTag`), else
    /// this iPhone's choice for the language.
    private static func voice(toRead text: String) -> AVSpeechSynthesisVoice? {
        let choice: SpokenLanguage = SpeechVoices.choice(.standard)
        let guessed: String = language(of: text)
        if let tag = scriptTag(choice, guessed: guessed) { return AVSpeechSynthesisVoice(language: tag) }
        return SpeechVoices.voice(readingLanguage(choice, guessed: guessed))
    }

    /// The BCP 47 tag of the text's dominant language ("tr", "en"), the app's own when it cannot be told.
    static func language(of text: String) -> String {
        let recognizer: NLLanguageRecognizer = NLLanguageRecognizer()
        recognizer.processString(text)
        return recognizer.dominantLanguage?.rawValue ?? Locale.current.language.languageCode?.identifier ?? "en"
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        Task { @MainActor in self.reading = nil }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        // Not while one of Dot's voices reads the next message already.
        Task { @MainActor in if !self.synthesizer.isSpeaking, !self.sounding { self.reading = nil } }
    }
}

/// The owner's message's actions (web `messagesheet.js`, items 1064 and 2449): held, the message stands sharp over the
/// dimmed chat (`MessageFocus`) with its menu under it: when it was sent, Quote, Copy, Select text, Read aloud and Edit
/// from here (item 282). Edit from here asks first whether the files the later runs changed go back too, is offered only
/// where the chat can go back to before the message, and is greyed while a run works (the daemon refuses a rewind then).
/// The message's words and files come back to the composer (item 3535); a file that cannot is named in the toast.
struct OwnerMessageActions: ViewModifier {
    let item: String
    let text: String
    let thread: String
    /// Puts a rewound message's words and files in the composer (item 3535): whether they are in for good, so
    /// the rewind's note may end (item 3531), and the names of the files left out, for the toast.
    let toComposer: (RewindView) async -> (kept: Bool, leftOut: [String])
    /// Puts the message's words in the composer as a quote (item 1972).
    let quote: (String) -> Void
    let tell: (ToastMessage) -> Void
    @Environment(AppModel.self) private var model: AppModel
    /// A task's sheet has no message box for the words of Edit from here (item 4046).
    @Environment(\.taskSheet) private var taskSheet: TaskSheetHost?
    @State private var selecting: Bool = false
    @State private var confirming: Bool = false
    @State private var rewinding: Bool = false
    @State private var failure: String?
    private let speaker: ReadAloud = ReadAloud.shared

    private var view: ThreadView? { model.chat(thread)?.view }
    private var run: RunRecord? { runOfOwnerMessage(item).flatMap { id in view?.runs.first { $0.id == id } } }
    private var working: Bool { run.map { model.chat(thread)?.rewindWaits(for: $0) ?? false } ?? false }

    func body(content: Content) -> some View {
        content
            .modifier(
                MessageFocus(mine: true, menu: { FocusMenu(header: run.map { sentWords($0.createdAt) }, actions: actions(run: run)) }) {
                    OwnerMessage(text: text)
                }
            )
            .sheet(isPresented: $selecting) {
                ScrollView {
                    Text(text).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(Space.gutter)
                }
                .inspectorSheet(title: String(localized: "Select text", comment: "Owner's message menu: opens the message's words to select a part"), close: { selecting = false })
            }
            .confirmationDialog(
                String(localized: "Edit from here?", comment: "Title of the confirmation of Edit from here"), isPresented: $confirming, titleVisibility: .visible
            ) {
                Button(String(localized: "Keep the file changes", comment: "Edit from here: rewinds the chat and leaves the files as they are")) { rewind(.keep) }
                Button(String(localized: "Also undo the file changes", comment: "Edit from here: rewinds the chat and puts the files back"), role: .destructive) { rewind(.revert) }
            } message: {
                Text(String(localized: "Take this chat back to before this message. Your message and its files go back in the message box.", comment: "Edit from here: what it does"))
            }
            .alert(
                String(localized: "Edit from here did not work", comment: "Alert title: a rewind failed"),
                isPresented: Binding(get: { failure != nil }, set: { if !$0 { failure = nil } }), presenting: failure
            ) { _ in
                Button(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), role: .cancel) { failure = nil }
            } message: { words in
                Text(verbatim: words)
            }
    }

    private func actions(run: RunRecord?) -> [FocusAction] {
        var rows: [FocusAction] = [
            FocusAction(
                title: String(localized: "Quote", comment: "Message menu and VoiceOver action: puts the message in the composer as a quote"),
                systemImage: "arrowshape.turn.up.left", enabled: true, note: nil, run: { quote(text) }),
            FocusAction(
                title: String(localized: "Copy the text", comment: "Owner's message menu: copies its words"), systemImage: "doc.on.doc", enabled: true, note: nil,
                run: {
                    UIPasteboard.general.string = text
                    tell(ToastMessage(id: UUID(), text: String(localized: "Copied", comment: "Code block header after a copy"), systemImage: "checkmark", actionTitle: nil))
                }),
            FocusAction(
                title: String(localized: "Select text", comment: "Owner's message menu: opens the message's words to select a part"), systemImage: "selection.pin.in.out",
                enabled: true, note: nil, run: { selecting = true }),
            readAloudAction(text: text, item: item, speaker: speaker, tell: tell),
        ]
        if taskSheet == nil, let run, ownerMessageOffer(run: run, chatWorking: false).canRewind {
            rows.append(
                FocusAction(
                    title: String(localized: "Edit from here", comment: "Owner's message menu: takes the chat back to before this message"),
                    systemImage: "arrow.uturn.backward", enabled: !working && !rewinding,
                    note: working ? String(localized: "Stop the task at work to edit from here.", comment: "Owner's message menu: why Edit from here is greyed") : nil,
                    run: { confirming = true }))
        }
        return rows
    }

    private func sentWords(_ at: Double) -> String {
        String(
            localized: "Sent \(Date(timeIntervalSince1970: at).formatted(date: .abbreviated, time: .shortened))",
            comment: "Owner's message menu header: when it was sent; the argument is the date and time")
    }

    private func rewind(_ files: RewindFiles) {
        guard let run else { return }
        rewinding = true
        Task {
            let outcome: Result<RewindView, SettingsFailureBox> = await model.editFromHere(run: run, files: files)
            rewinding = false
            switch outcome {
            case .success(let cut):
                let (kept, leftOut) = await toComposer(cut)
                if kept { model.endRewind(run: run.id) } else { model.releaseRewind(run: run.id) }
                tell(ToastMessage(id: UUID(), text: rewoundWords(cut) + leftOutWords(leftOut), systemImage: "arrow.uturn.backward", actionTitle: nil))
            case .failure(let box):
                failure = failureWords(box.failure)
            }
        }
    }
}

/// Read aloud, or Stop reading while the message `item` is read, for a held message's menu.
@MainActor
func readAloudAction(text: String, item: String, speaker: ReadAloud, tell: @escaping (ToastMessage) -> Void) -> FocusAction {
    let reading: Bool = speaker.reading == item
    return FocusAction(
        title: reading
            ? String(localized: "Stop reading", comment: "Message menu: stops reading the message aloud")
            : String(localized: "Read aloud", comment: "Message menu: reads the message aloud"),
        systemImage: reading ? "stop.circle" : "speaker.wave.2", enabled: true, note: nil,
        run: {
            speaker.toggle(text, id: item) { why in tell(ToastMessage(id: UUID(), text: why, systemImage: "exclamationmark.triangle", actionTitle: nil)) }
        })
}

/// Dot's answer's actions (web `messagesheet.js`, item 2449): held, the answer stands sharp over the dimmed chat
/// (`MessageFocus`) with the reactions over it, when the daemon takes one on it (item 586: its run and its message key),
/// and its menu under it: Quote, Copy, Select text, Read aloud and, on a run's finished answer, New chat from here (web
/// `messagesheet.js`, item 2864): a chat of its own with the same bot, that holds this chat up to and including the
/// answer, opened in place; this chat stays as it was. The tap's key is kept until the call went through, so a tap sent
/// again after a failure makes one chat.
struct AnswerMessageActions: ViewModifier {
    let item: String
    let text: String
    let thread: String
    let reactions: () -> FocusReactions?
    let quote: (String) -> Void
    let tell: (ToastMessage) -> Void
    /// Opens the chat the answer started.
    let openChat: (String) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var selecting: Bool = false
    @State private var keys: BranchKeys = BranchKeys()
    @State private var starting: Bool = false
    @State private var failure: String?
    private let speaker: ReadAloud = ReadAloud.shared

    private var view: ThreadView? { model.chat(thread)?.view }
    /// The run whose final answer this is, when a chat can be started from it.
    private var branchRun: RunRecord? {
        guard let id: String = runOfFinalAnswer(item), let view, let run: RunRecord = view.runs.first(where: { $0.id == id }),
            canStartChat(from: run, in: view.thread)
        else { return nil }
        return run
    }

    func body(content: Content) -> some View {
        content
            .environment(\.wordsSelectable, false)
            .modifier(
                MessageFocus(mine: false, menu: { FocusMenu(reactions: reactions(), actions: actions) }) {
                    DotBubble(blank: false) { AnswerBody(markdown: text, writing: false) }
                }
            )
            .sheet(isPresented: $selecting) {
                SelectableAnswer(markdown: text)
                .inspectorSheet(title: String(localized: "Select text", comment: "Owner's message menu: opens the message's words to select a part"), close: { selecting = false })
            }
            .alert(
                String(localized: "New chat from here did not work", comment: "Alert title: starting a chat from an answer failed"),
                isPresented: Binding(get: { failure != nil }, set: { if !$0 { failure = nil } }), presenting: failure
            ) { _ in
                Button(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), role: .cancel) { failure = nil }
            } message: { words in
                Text(verbatim: words)
            }
    }

    private var actions: [FocusAction] {
        var rows: [FocusAction] = baseActions
        if let run: RunRecord = branchRun {
            rows.append(
                FocusAction(
                    title: String(localized: "New chat from here", comment: "Answer menu: starts a chat of its own from this answer, with the chat before it"),
                    systemImage: "arrow.triangle.branch", enabled: !starting, note: nil, run: { startChat(from: run.id) }))
        }
        return rows
    }

    private func startChat(from run: String) {
        starting = true
        let key: String = keys.key(for: run)
        Task {
            let outcome: Result<BranchedChat, SettingsFailureBox> = await model.newChatFromHere(thread: thread, run: run, key: key)
            starting = false
            switch outcome {
            case .success(let made):
                keys.done(run)
                openChat(made.threadId)
            case .failure(let box):
                failure = failureWords(box.failure)
            }
        }
    }

    private var baseActions: [FocusAction] {
        [
            FocusAction(
                title: String(localized: "Quote", comment: "Message menu and VoiceOver action: puts the message in the composer as a quote"),
                systemImage: "arrowshape.turn.up.left", enabled: true, note: nil, run: { quote(text) }),
            FocusAction(
                title: String(localized: "Copy", comment: "Code block header button that copies the code"), systemImage: "doc.on.doc", enabled: true, note: nil,
                run: {
                    UIPasteboard.general.string = text
                    tell(ToastMessage(id: UUID(), text: String(localized: "Copied", comment: "Code block header after a copy"), systemImage: "checkmark", actionTitle: nil))
                }),
            FocusAction(
                title: String(localized: "Select text", comment: "Owner's message menu: opens the message's words to select a part"), systemImage: "selection.pin.in.out",
                enabled: true, note: nil, run: { selecting = true }),
            readAloudAction(text: text, item: item, speaker: speaker, tell: tell),
        ]
    }
}

/// What a rewind did, in one line: the files it took back and those it left (each says why on the web).
func rewoundWords(_ cut: RewindView) -> String {
    if !cut.left.isEmpty {
        return String(
            localized: "Back to before your message. Some files changed since and were left as they are.",
            comment: "Toast after Edit from here or Retry when some files could not be put back")
    }
    if !cut.reverted.isEmpty {
        return String(localized: "Back to before your message, the files put back.", comment: "Toast after Edit from here or Retry that put files back")
    }
    return String(localized: "Back to before your message.", comment: "Toast after Edit from here or Retry with no file to put back")
}

/// The sentence a rewind's toast gains when a file of the message could not be put back in the composer (item 3535),
/// naming it; nothing when every file came back. It leads with its space, to stand after the toast's own words.
func leftOutWords(_ names: [String]) -> String {
    guard !names.isEmpty else { return "" }
    if names.count == 1 {
        return " " + String(localized: "One file could not be put back: \(names[0])", comment: "Toast after Edit from here or Retry: a file of the message was left out of the composer; the argument is its name")
    }
    return " " + String(localized: "These files could not be put back: \(names.joined(separator: ", "))", comment: "Toast after Edit from here or Retry: files of the message were left out of the composer; the argument is their names")
}
