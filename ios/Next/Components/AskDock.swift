import DotEngine
import DotLook
import SwiftUI
import UniformTypeIdentifiers

/// What the dock asks the screen to do.
struct AskDockActions {
    /// Answers an ask: allow or deny, with a note (a question's answer), and "always in this chat".
    let decide: (_ ask: Ask, _ approve: Bool, _ note: String, _ remember: Bool) -> Void
    /// Answers a question with the files that go with it (item 4423).
    let answer: (_ ask: Ask, _ note: String, _ files: [OutgoingAttachment]) -> Void
    /// "Allow Dot to do this payment" on a hand-off's card (item 2965): Face ID, then Dot makes that one click.
    let allowPayment: (_ ask: Ask) -> Void
    /// "Everything on LinkedIn" (item 4371): Face ID, then Dot has a free hand on the site of the ask's step.
    let openSite: (_ ask: Ask) -> Void
    /// Opens the page of a human check for the owner, who is ready to pass it (item 4080), and shows them the Mac.
    let openCheck: (_ ask: Ask) -> Void
    /// Sends a secret to its own route; the value is held only in the field. `keep`: the Mac keeps it for later (item 4079).
    let giveSecret: (_ ask: Ask, _ value: String, _ keep: Bool) -> Void
    /// Sends every field of a card of several secrets together (item 2040), in the card's order; `keep` as above.
    let giveSecrets: (_ ask: Ask, _ answers: [(name: String, value: String)], _ keep: Bool) -> Void
    /// An ask stands open before the owner, the one shown of those the dock holds (item 3620: a typed yes may answer it).
    let showed: (_ id: String) -> Void
    /// Lets an ask that ended elsewhere go.
    let dismiss: (_ id: String) -> Void
    /// Stops the run at work; `nil` when nothing can be stopped.
    let stop: (() -> Void)?
}

/// The same ask is floating chrome in chat but ordinary content in the viewer sheet.
enum AskDockPlacement: ViewModifier {
    case floating, sheet

    @ViewBuilder func body(content: Content) -> some View {
        switch self {
        case .floating: content.composerGlass(in: rounded(Radius.composer))
        case .sheet: content.background(Tone.chatCard, in: rounded(Radius.composer))
        }
    }
}

/// The ask dock (plan §13 B1, §20): one bounded, collapsible panel in the composer's place with every ask waiting, a
/// count, a stable order and Previous/Next; approvals, questions, hand-offs and secrets share it. Stop stays in it
/// while the run can be stopped. The composer's draft lives on beneath it, untouched.
///
/// The dock stands on the screen's foot, so what must not move under the thumb is at its end (item 3967): the arrows, Skip
/// and Next or Submit. Above them the dock is as tall as the ask it shows, never as tall as the tallest one, and begins with the
/// ask's own words: that Dot waits is plain from the question, and nothing says it (item 4236, the owner's report).
struct AskDock: View {
    let entries: [DockEntry]
    /// Who the chat is with (Dot, an agent): a step on a known service is asked for by name.
    let actor: String
    let actions: AskDockActions
    /// Whether an ask that comes opens a folded dock: not while the owner writes in the box under it (item 3645).
    let unfoldsForNew: Bool
    @Binding var folded: Bool
    let placement: AskDockPlacement
    @State private var current: String?
    /// What was picked and written for each question, kept while the owner pages between them (§21: one Submit).
    @State private var drafts: [String: QuestionDraft] = [:]
    /// The files picked for each question (item 4423), and the questions one is still being made ready for.
    @State private var files: [String: [ComposerAttachment]] = [:]
    @State private var preparing: Set<String> = []
    /// The way to the next question after a pick (item 4269), which waits until the mark was seen.
    @State private var goingOn: Task<Void, Never>?
    /// The asks' scroll: back at the top whenever the shown ask changes (paging, or an answered ask leaving), so that a
    /// short ask never shows from where a tall one was scrolled to.
    @State private var scroll: ScrollPosition = ScrollPosition(edge: .top)
    /// Whether the ask's first line is in sight.
    @State private var atTop: Bool = true
    /// The height of the ask shown, once laid out; the dock's scroll takes no more than that.
    @State private var askHeight: CGFloat?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.accessibilityVoiceOverEnabled) private var speaks: Bool

    /// The drafts as they answer: files alone are an answer, in the words a message with files alone has.
    private var answers: [String: QuestionDraft] { answersWithFiles(drafts, filed: Set(files.filter { !$0.value.isEmpty }.keys), words: attachmentMessage()) }
    private var submittable: [(ask: Ask, answer: String)] { submittedAnswers(entries, drafts: answers) }
    /// The questions still to answer: Submit sends them together once each has an answer (item 2001).
    private var openQuestions: Int { entries.filter { $0.ask.kind == .question && $0.phase.answerable }.count }
    /// The question to go on to from the one shown, once that one has its answer; `nil` when none is left without one.
    private var following: String? {
        guard let question, submittable.contains(where: { $0.ask.id == question.id }) else { return nil }
        return nextQuestion(after: question.id, entries: entries, drafts: answers)
    }
    /// The question the dock shows; `nil` while it shows another kind of ask.
    private var question: DockEntry? { entries.indices.contains(index) && entries[index].ask.kind == .question ? entries[index] : nil }

    private var index: Int {
        guard let current, let at = entries.firstIndex(where: { $0.id == current }) else { return 0 }
        return at
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.s) {
            if folded {
                foldedLine
            } else {
                if entries.indices.contains(index) {
                    ScrollView {
                        // Every ask stays laid out, what was typed in it with it; the shown one alone takes room.
                        ZStack(alignment: .topLeading) {
                            ForEach(entries) { entry in
                                let shown: Bool = entry.id == entries[index].id
                                AskCard(
                                    entry: entry, actor: actor, allowAll: allowAllGroup(shown: entry, entries: entries), actions: actions,
                                    draft: Binding(get: { drafts[entry.id] ?? .empty }, set: { take($0, for: entry) }),
                                    files: Binding(get: { files[entry.id] ?? [] }, set: { files[entry.id] = $0 }),
                                    preparing: Binding(
                                        get: { preparing.contains(entry.id) },
                                        set: { if $0 { preparing.insert(entry.id) } else { preparing.remove(entry.id) } })
                                )
                                .frame(height: shown ? nil : 0, alignment: .top)
                                .opacity(shown ? 1 : 0)
                                .allowsHitTesting(shown)
                                .accessibilityHidden(!shown)
                            }
                        }
                        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { askHeight = $0 }
                    }
                    .scrollPosition($scroll)
                    .scrollBounceBehavior(.basedOnSize)
                    // The dock is bounded (B1) and scrolls inside; at the accessibility sizes it may take more of the screen.
                    // Its words give way to the room there is: at their own height with the keyboard up, the dock ran under
                    // the chat's head and its Submit under the keyboard.
                    .frame(maxHeight: min(dynamicTypeSize.isAccessibilitySize ? 560 : 420, askHeight ?? .infinity))
                    .fixedSize(horizontal: false, vertical: askHeight == nil)
                    // The ask's own words are the dock's heading (item 4236); the arrow that folds it stands beside them, and
                    // goes while they are scrolled away, as it would stand on what comes after them.
                    .onScrollGeometryChange(for: Bool.self) { $0.contentOffset.y + $0.contentInsets.top < Space.xs } action: { _, top in atTop = top }
                    .overlay(alignment: .topTrailing) { foldButton.opacity(atTop ? 1 : 0).allowsHitTesting(atTop) }
                }
                foot
            }
        }
        .padding(Space.m)
        .modifier(placement)
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: folded)
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: index)
        .onChange(of: entries.indices.contains(index) ? entries[index].id : nil) { scroll.scrollTo(edge: .top) }
        .onChange(of: !folded && entries.indices.contains(index) ? entries[index].id : nil, initial: true) { _, id in
            if let id { actions.showed(id) }
        }
        .onChange(of: entries.map(\.id)) { old, new in
            // A new ask unfolds the dock: something new to answer. The one being read stays the one shown.
            if unfoldsForNew, new.count > old.count, Set(new).subtracting(old).isEmpty == false { folded = false }
            if let current, !new.contains(current) { self.current = askShown(afterLeaving: current, before: old, now: new) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(localized: "Dot asked you", comment: "VoiceOver: the ask dock"))
        .accessibilityIdentifier("ask.dock")
    }

    /// The dock folded to one line: what was asked, how many wait, and the way back.
    private var foldedLine: some View {
        Button { folded = false } label: {
            HStack(spacing: Space.s) {
                // The mark of the service the step is on, as on the open card (item 4369).
                if entries.indices.contains(index), let service = entries[index].ask.service {
                    ServiceMark(service: service)
                }
                Text(entries.indices.contains(index) ? askWords(entries[index].ask, actor: actor) : "")
                    .textRole(.body).foregroundStyle(Tone.text).lineLimit(1)
                Spacer(minLength: 0)
                if entries.count > 1 { count }
                Text(String(localized: "Answer", comment: "Agents: answer a work order")).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.action)
            }
            .frame(minHeight: Metric.hit).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(String(localized: "Show what Dot asked", comment: "Ask dock: unfolds it"))
        .accessibilityValue(foldedWords)
    }

    /// What VoiceOver reads of the folded line: the ask, and which of how many it is.
    private var foldedWords: String {
        guard entries.indices.contains(index) else { return "" }
        let words: String = askWords(entries[index].ask, actor: actor)
        return entries.count > 1 ? "\(words), \(countWords)" : words
    }

    private var countWords: String {
        String(localized: "\(index + 1) / \(entries.count)", comment: "Ask dock: which ask is shown, \"1 / 3\"; the arguments are its place and the count")
    }

    private var count: some View {
        Text(countWords)
            .textRole(.label).foregroundStyle(Tone.secondary).tabularNumbers().lineLimit(1).fixedSize()
    }

    /// Under the ask: what answers a question, the arrows with the count between them, and Stop. The arrows begin the last
    /// row whatever is shown, so they stay under the thumb (item 3967). At the accessibility sizes each stands alone.
    @ViewBuilder private var foot: some View {
        let several: Bool = entries.count > 1
        if dynamicTypeSize.isAccessibilitySize {
            VStack(alignment: .leading, spacing: Space.xs) {
                if let question { submit; skip(question.ask) }
                if several { pager }
                if let stop = actions.stop { stopButton(stop) }
            }
        } else if let question {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Space.xs) {
                    if several { pager }
                    if let stop = actions.stop { stopButton(stop) }
                    Spacer(minLength: 0)
                    skip(question.ask)
                    submit
                }
                VStack(spacing: Space.xs) {
                    HStack(spacing: Space.xs) {
                        Spacer(minLength: 0)
                        skip(question.ask)
                        submit
                    }
                    if several || actions.stop != nil { arrowsAndStop }
                }
            }
        } else if several || actions.stop != nil {
            arrowsAndStop
        }
    }

    private var arrowsAndStop: some View {
        HStack(spacing: Space.xs) {
            if entries.count > 1 { pager }
            Spacer(minLength: 0)
            if let stop = actions.stop { stopButton(stop) }
        }
    }

    // Each control takes the touch on its whole 44 pt frame: a plain button is hit only where its glyph draws, so Next
    // and Previous were an 8.7 × 15 pt chevron whose middle (where a tap at its centre lands) draws nothing.
    private var pager: some View {
        HStack(spacing: 0) {
            Button { move(-1) } label: { Symbol(name: "chevron.left", context: .toolbar).frame(width: Metric.hit, height: Metric.hit).contentShape(Rectangle()) }
                .buttonStyle(.plain).disabled(index == 0).opacity(index == 0 ? 0.35 : 1)
                .accessibilityLabel(String(localized: "Previous ask", comment: "Ask dock: shows the ask before"))
            count
            Button { move(1) } label: { Symbol(name: "chevron.right", context: .toolbar).frame(width: Metric.hit, height: Metric.hit).contentShape(Rectangle()) }
                .buttonStyle(.plain).disabled(index >= entries.count - 1).opacity(index >= entries.count - 1 ? 0.35 : 1)
                .accessibilityLabel(String(localized: "Next ask", comment: "Ask dock: shows the ask after"))
        }
        .foregroundStyle(Tone.secondary)
        .padding(.leading, -Space.s)
    }

    /// Stops the whole task: a small word beside the answers, never as wide as they are.
    private func stopButton(_ stop: @escaping () -> Void) -> some View {
        Button(action: stop) {
            AppLabel(String(localized: "Stop", comment: "Composer and ask dock: stops the run at work"), systemImage: "stop.fill", textStyle: .footnote)
                .textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.failure).lineLimit(1).fixedSize()
                .padding(.horizontal, Space.m).frame(minHeight: 34).background(Tone.nested, in: Capsule())
                .frame(minHeight: Metric.hit).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityHint(String(localized: "Stops the whole task", comment: "VoiceOver hint of Stop: stops the whole task (ask dock and composer)"))
    }

    /// Lets the question shown go without an answer.
    private func skip(_ ask: Ask) -> some View {
        Button(String(localized: "Skip", comment: "Ask dock: skips a question or a kept step")) { actions.decide(ask, false, "", false) }
            .textRole(.body).fontWeight(.medium).foregroundStyle(Tone.secondary)
            .padding(.horizontal, Space.xs)
            .frame(minHeight: Metric.hit).contentShape(Rectangle())
            .buttonStyle(.plain)
            .accessibilityLabel(String(localized: "Skip this question", comment: "Ask dock: skips one question without an answer"))
            .accessibilityIdentifier("ask.skip")
    }

    /// Of several questions, Next while one has no answer (item 4269); then, and for a question alone, one Submit (§21), ink
    /// when there is something to go on with.
    @ViewBuilder private var submit: some View {
        if openQuestions > 1, submittable.count < openQuestions { nextButton } else { submitButton }
    }

    private var nextButton: some View {
        Button { if let following { show(following) } } label: {
            Text(String(localized: "Next", comment: "Ask dock: goes on to the next question without an answer")).lineLimit(1)
        }
        .buttonStyle(PrimaryButtonStyle())
        .disabled(following == nil)
        .accessibilityIdentifier("ask.next")
    }

    // Every question answered first (item 2001): one Submit sends them all, none is left behind unanswered.
    private var submitButton: some View {
        Button {
            for (ask, answer) in submittable {
                let sent: [OutgoingAttachment] = (files[ask.id] ?? []).compactMap(\.outgoing)
                if sent.isEmpty { actions.decide(ask, true, answer, false) } else { actions.answer(ask, answer, sent) }
            }
        } label: {
            Text(
                openQuestions > 1
                    ? String(localized: "Submit answers", comment: "Ask dock: sends the answers of every question at once")
                    : String(localized: "Submit answer", comment: "Ask dock: sends the answer of the question")
            )
            .lineLimit(1)
        }
        .buttonStyle(PrimaryButtonStyle())
        .disabled(submittable.isEmpty || !preparing.isEmpty)
        .accessibilityIdentifier("ask.submit")
    }

    private var foldButton: some View {
        Button { folded = true } label: {
            Image(pen: "chevron.down").font(.system(.footnote, weight: .semibold)).foregroundStyle(Tone.secondary)
                .frame(width: AskDock.foldCircle, height: AskDock.foldCircle).background(Tone.nested, in: Circle())
                .frame(width: Metric.hit, height: Metric.hit).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        // The circle stands on the dock's corner, its target around it.
        .offset(x: (Metric.hit - AskDock.foldCircle) / 2, y: -(Metric.hit - AskDock.foldCircle) / 2)
        .accessibilityLabel(String(localized: "Fold what Dot asked", comment: "Ask dock: folds it to its header"))
    }

    /// The circle of the arrow that folds the dock, which an ask's first line leaves room for.
    fileprivate static let foldCircle: CGFloat = 30

    private func move(_ step: Int) {
        show(entries[min(max(0, index + step), entries.count - 1)].id)
    }

    private func show(_ id: String) {
        goingOn?.cancel()
        current = id
    }

    /// Keeps the answer of `entry`; a pick that answers it whole leads to the next question (item 4269), the arrow back.
    /// With several options to pick, or words to write, only the owner knows when it is whole: Next is theirs. VoiceOver
    /// would lose its place on the card, so there Next is theirs too.
    private func take(_ draft: QuestionDraft, for entry: DockEntry) {
        let picked: Bool = !entry.ask.multiple && !draft.chosen.isEmpty && draft.chosen != drafts[entry.id]?.chosen
        drafts[entry.id] = draft
        goingOn?.cancel()
        guard picked, !speaks, let next = nextQuestion(after: entry.id, entries: entries, drafts: answers) else { return }
        goingOn = Task {
            try? await Task.sleep(for: AskDock.markSeen)
            if !Task.isCancelled { current = next }
        }
    }

    /// How long a picked option's mark stands before the next question comes.
    private static let markSeen: Duration = .milliseconds(280)
}

/// One ask in the dock: its title, its words whole (never cut at a dash), why, what it acts on in a code box, and the
/// controls of its kind; its phase under them.
struct AskCard: View {
    let entry: DockEntry
    let actor: String
    /// The steps "Allow all" answers with this one, each by its own decision (`allowAllGroup`); empty when it is alone.
    let allowAll: [Ask]
    let actions: AskDockActions
    @Binding var draft: QuestionDraft
    @Binding var files: [ComposerAttachment]
    @Binding var preparing: Bool
    @State private var secret: String = ""
    @FocusState private var secretFocused: Bool
    /// The box of a card of several secrets being typed in, by field name, so Return can move to the next one.
    @FocusState private var secretFieldFocused: String?
    /// The values of a card of several secrets while they are typed (item 2040): in memory, emptied once sent.
    @State private var secrets: [String: String] = [:]
    /// What the card says of each file field: the file picked (its name and size) or why it was not taken.
    @State private var fileWords: [String: String] = [:]
    /// The file field whose picker is open.
    @State private var choosingFile: String?
    /// The id fields the owner chose to see as they type.
    @State private var revealed: Set<String> = []
    /// Keep for later (item 4079): off for every new card, as the card's own state goes with it.
    @State private var keep: Bool = false

    private var ask: Ask { entry.ask }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.s) {
            Group {
                if let service = ask.service {
                    serviceHead(service)
                } else if ask.kind == .question {
                    questionHead
                } else {
                    kindHead
                }
            }
            // The arrow that folds the dock stands beside the first line.
            .padding(.trailing, AskDock.foldCircle)
            if let host = ask.checkHost {
                Text(String(localized: "Dot could not pass the check on \(host) and went on with the rest of the work.", comment: "Ask dock: a human check left to the owner; the argument is the site"))
                    .textRole(.body).foregroundStyle(Tone.text).fixedSize(horizontal: false, vertical: true)
            } else if let login = ask.signIn {
                Text(signInTitle(login)).textRole(.body).fontWeight(.semibold).foregroundStyle(Tone.text).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            } else if !ask.text.isEmpty, ask.kind != .question {
                // A question is the dock's heading; any other ask's words follow the heading of its kind (item 3967).
                Text(ask.text).textRole(.body).foregroundStyle(ask.service == nil ? Tone.text : Tone.secondary).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if ask.tiedToNoSite {
                Text(String(localized: "This chat's commands can read what you type here. It is tied to no website.", comment: "Ask dock: the first line of a secret card, Dot's own: it is no website's sign-in card"))
                    .textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text).fixedSize(horizontal: false, vertical: true)
            }
            if !ask.why.isEmpty {
                Text(ask.why).textRole(.footnote).foregroundStyle(Tone.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if !ask.target.isEmpty {
                CodeBlock(
                    language: String(localized: "What it acts on", comment: "Ask dock: the header of the box with the command or path"),
                    code: reviewedApprovalText(ask.target), copyText: ask.target
                )
            }
            if let words = askPhaseWords(entry.phase) { phaseLine(words) }
            if canAnswer { controls }
        }
    }

    /// Whether the card takes an answer now: a waiting or retrying ask, and a secret card whose value was refused.
    private var canAnswer: Bool {
        if entry.phase.answerable { return true }
        guard ask.kind == .secret else { return false }
        if case .refused = entry.phase { return true }
        return false
    }

    /// A step on a known service's page (the owner's look of 2026-11-28): the service's mark and name, then whom it
    /// allows to do what there, in the title's weight; the step's own words follow in the quiet ink.
    private func serviceHead(_ service: KnownService) -> some View {
        VStack(alignment: .leading, spacing: Space.s) {
            HStack(spacing: Space.xs) {
                ServiceMark(service: service)
                Text(verbatim: service.name).textRole(.body).fontWeight(.semibold).foregroundStyle(Tone.text)
                if ask.fromHelper {
                    Text(String(localized: "· a helper asks", comment: "Ask dock: the ask is a helper's")).textRole(.label).foregroundStyle(Tone.secondary)
                }
            }
            .accessibilityElement(children: .combine)
            Text(serviceQuestion(actor: actor, service: service, action: serviceAction(ask.flags)))
                .textRole(.headline).foregroundStyle(Tone.text).fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
        }
    }

    /// The question itself, under what it is about in the Mac's one or two words.
    private var questionHead: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            if !ask.topic.isEmpty {
                HStack(spacing: Space.xs) {
                    Text(ask.topic)
                    if ask.fromHelper { Text(String(localized: "· a helper asks", comment: "Ask dock: the ask is a helper's")) }
                }
                .textRole(.footnote).foregroundStyle(Tone.secondary)
            } else if ask.fromHelper {
                Text(String(localized: "A helper asks", comment: "Ask dock: over a helper's question that has no topic"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary)
            }
            Text(ask.text).textRole(.headline).foregroundStyle(Tone.text).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true).accessibilityAddTraits(.isHeader)
        }
    }

    private var kindHead: some View {
        HStack(spacing: Space.xs) {
            Text(askTitle(ask)).textRole(.headline).foregroundStyle(Tone.text)
            if ask.fromHelper {
                Text(String(localized: "· a helper asks", comment: "Ask dock: the ask is a helper's")).textRole(.label).foregroundStyle(Tone.secondary)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    @ViewBuilder private var controls: some View {
        switch ask.kind {
        case .approval where ask.kept:
            stacked(
                primary: String(localized: "Allow once", comment: "Ask dock: allows this step once"),
                approve: { actions.decide(ask, true, "", false) }, extra: nil,
                deny: (String(localized: "Skip", comment: "Ask dock: skips a question or a kept step"), { actions.decide(ask, false, "", false) }), primaryEnabled: true)
        case .approval:
            // Item 3620 slice C1: the card offers its three choices in the open — Allow once, Deny and, where policy
            // lets the step hold, Always allow — instead of hiding the standing way in the arrow menu (the owner's
            // look of 2026-11-28, relabelled by item 3586). Stacked full width where one line does not fit (a small
            // phone, Turkish, the accessibility sizes).
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Space.xs) {
                    Spacer(minLength: 0)
                    denyStep.fixedSize()
                    if ask.rememberable || ask.site != nil { alwaysButton.fixedSize() }
                    allowButton.fixedSize()
                }
                VStack(spacing: Space.xs) {
                    allowButton
                    if ask.rememberable || ask.site != nil { alwaysButton }
                    denyStep
                }
            }
        case .handoff where ask.checkHost != nil:
            Text(String(localized: "When you are ready, the page opens in a Chrome window on your Mac. Pass the check there, or from here on the Mac's screen.", comment: "Ask dock: what the button of a human check left to the owner does"))
                .textRole(.footnote).foregroundStyle(Tone.secondary).fixedSize(horizontal: false, vertical: true)
            stacked(
                primary: String(localized: "I'm ready, open it", comment: "Ask dock: opens the page of a human check on the Mac for the owner to pass"), approve: { actions.openCheck(ask) }, extra: nil,
                deny: (String(localized: "Skip", comment: "Ask dock: skips a question or a kept step"), { actions.decide(ask, false, "", false) }), primaryEnabled: true)
        case .handoff:
            Text(String(localized: "Do this step yourself on your Mac (Dot's window comes to the front and Dot waits), then tap I did it.", comment: "Ask dock: finish this hand-off on the Mac, then acknowledge it here"))
                .textRole(.footnote).foregroundStyle(Tone.secondary).fixedSize(horizontal: false, vertical: true)
            if let pays = ask.allowablePayment { allowPaymentOffer(pays) }
            stacked(
                primary: String(localized: "I did it", comment: "Ask dock: says a handed-over step is done"), approve: { actions.decide(ask, true, "", false) }, extra: nil,
                deny: (String(localized: "Skip this step", comment: "Ask dock: skips a handed-over step"), { actions.decide(ask, false, "", false) }), primaryEnabled: true)
        case .question:
            question
        case .secret:
            if let login = ask.signIn { signInCard(login) } else if ask.secretFields.isEmpty { secretField } else { secretFieldsCard }
        }
    }

    /// The hand-off of one payment click Dot may make itself (item 2965): what is paid as far as Dot read it, and the
    /// choice, which asks Face ID and has Dot click that one button, once; the next payment asks again.
    private func allowPaymentOffer(_ pays: AllowablePayment) -> some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            Text(String(localized: "Pays \(pays.amount) on \(pays.host)", comment: "Ask dock: the amount and the site of a payment Dot may make, the arguments"))
                .textRole(.footnote).fontWeight(.semibold)
            Text(String(localized: "Button: \(pays.button)", comment: "Ask dock: the button of the payment Dot may click, the argument"))
                .textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(2)
            Button(String(localized: "Allow Dot to do this payment", comment: "Ask dock: lets Dot make one payment click after Face ID")) { actions.allowPayment(ask) }
                .buttonStyle(PrimaryButtonStyle())
                .accessibilityIdentifier("ask.allowPayment")
            Text(String(localized: "You confirm with Face ID. Dot clicks this one button, once; the next payment asks you again.", comment: "Ask dock: what allowing a payment does"))
                .textRole(.caption).foregroundStyle(Tone.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    /// What answers a question: its options and a line for an own answer, in one group as the app's lists are (item
    /// 4236). A pick is a filled mark, never a colour alone; Skip and Submit are the dock's.
    private var question: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            if ask.multiple {
                Text(String(localized: "Choose one or more, then send them.", comment: "Ask dock: a question that takes several options")).textRole(.footnote).foregroundStyle(Tone.secondary)
            }
            VStack(spacing: 0) {
                ForEach(shownOptions(ask.options), id: \.label) { option in
                    optionRow(option)
                    // From where the words of the rows begin.
                    Rectangle().fill(Tone.separator).frame(height: Metric.hair)
                        .iconSlotIndent().padding(.leading, Space.m + Space.s - Space.xs)
                }
                writtenRow
                Rectangle().fill(Tone.separator).frame(height: Metric.hair)
                    .iconSlotIndent().padding(.leading, Space.m + Space.s - Space.xs)
                QuestionFiles(files: $files, preparing: $preparing)
            }
            .background(Tone.nested, in: rounded(Radius.section - Space.xxs))
        }
    }

    private func optionRow(_ option: AskOption) -> some View {
        let picked: Bool = draft.chosen.contains(option.label)
        let mark: String = ask.multiple ? (picked ? "checkmark.square.fill" : "square") : (picked ? "checkmark.circle.fill" : "circle")
        return Button {
            draft = draft.picking(option.label, multiple: ask.multiple)
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: Space.s) {
                Image(pen: mark).font(.system(.title3, weight: picked ? .semibold : .regular))
                    .foregroundStyle(picked ? Tone.action : Tone.tertiary).iconSlot().accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(option.recommended ? String(localized: "\(option.label) (Recommended)", comment: "Ask dock: the option Dot recommends; the argument is its label") : option.label)
                        .textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                    if !option.detail.isEmpty {
                        Text(option.detail).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                }
                // Whole at every text size.
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, Space.m).padding(.vertical, Space.s)
            .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(picked ? .isSelected : [])
        .accessibilityIdentifier("ask.option")
    }

    /// The last line of the group: an answer in the owner's own words.
    private var writtenRow: some View {
        // From the top: a field that grows tells no first baseline. The pencil is a word of its own line, as tall as the
        // field's first.
        HStack(alignment: .top, spacing: Space.s) {
            if !ask.options.isEmpty {
                Text(Image(pen: "pencil")).textRole(.body).foregroundStyle(draft.written.isEmpty ? Tone.tertiary : Tone.action)
                    .iconSlot().accessibilityHidden(true)
            }
            TextField(
                ask.options.isEmpty ? String(localized: "Your answer", comment: "Ask dock: the field of a question's answer") : String(localized: "Or write your own answer", comment: "Ask dock: the field beside a question's options"),
                text: $draft.written, axis: .vertical
            )
            .textRole(.body).lineLimit(1...5)
            .accessibilityIdentifier("ask.written")
            .accessibilityLabel(String(localized: "Your answer", comment: "Ask dock: the field of a question's answer"))
        }
        .padding(.horizontal, Space.m).padding(.vertical, Space.s)
        .frame(minHeight: Metric.hit)
    }

    private var secretField: some View {
        let value: String = secret.trimmingCharacters(in: .whitespacesAndNewlines)
        let short: Bool = !value.isEmpty && value.count < secretLeastCharacters
        let save: () -> Void = {
            actions.giveSecret(ask, value, keeps([value]))
            secret = ""
        }
        return VStack(alignment: .leading, spacing: Space.xs) {
            SecureField(ask.text, text: $secret)
                .textContentType(.password).textInputAutocapitalization(.never).autocorrectionDisabled()
                .focused($secretFocused)
                // With the keyboard up the card may have no room for its button: Return saves too.
                .submitLabel(.send).onSubmit { if value.count >= secretLeastCharacters { save() } }
                .textRole(.body).padding(Space.s).frame(minHeight: Metric.hit).background(Tone.nested, in: rounded(Radius.inner))
                .accessibilityLabel(ask.text)
            secretNote(keeping: keeps([value]))
            keepSwitch(values: [value])
            if short {
                Text(String(localized: "Use at least \(secretLeastCharacters) characters so Dot can hide the secret if a command prints it. A short code (an SMS code, a PIN) can go as a message, which Dot sees.", comment: "Ask dock: a secret that is too short; the argument is the least length"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary).fixedSize(horizontal: false, vertical: true)
                Button {
                    actions.decide(ask, false, value, false)
                    secret = ""
                } label: {
                    Text(String(localized: "Send as a message", comment: "Ask dock: sends a short code in words instead of as a secret")).frame(maxWidth: .infinity)
                }
                .buttonStyle(SecondaryButtonStyle())
            }
            stacked(
                primary: String(localized: "Save securely", comment: "Ask dock: sends a secret to the Mac"),
                approve: save, extra: nil,
                deny: (String(localized: "Decline", comment: "Ask dock: refuses to give a secret"), { actions.decide(ask, false, "", false) }),
                primaryEnabled: value.count >= secretLeastCharacters)
        }
    }

    /// A card of several secrets (item 2040), as the web's: each field's words and the name its commands read it as, a box
    /// that shows no letter (a secret), one that shows them (an id the owner copies), or a key file picked on the phone
    /// (read once as text, sent, and let go); Save securely once every field holds a value the card holds.
    private var secretFieldsCard: some View {
        VStack(alignment: .leading, spacing: Space.s) {
            ForEach(ask.secretFields) { field in
                VStack(alignment: .leading, spacing: Space.xxs) {
                    HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                        Text(field.label).textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text)
                        Text(verbatim: "$" + field.name).textRole(.label).foregroundStyle(Tone.tertiary).lineLimit(1).truncationMode(.middle)
                    }
                    .accessibilityElement(children: .combine)
                    secretInput(field)
                }
            }
            secretNote(keeping: keeps(typedValues))
            keepSwitch(values: typedValues)
            stacked(
                primary: String(localized: "Save securely", comment: "Ask dock: sends a secret to the Mac"),
                approve: saveSecrets, extra: nil,
                deny: (String(localized: "Decline", comment: "Ask dock: refuses to give a secret"), {
                    secrets = [:]
                    fileWords = [:]
                    actions.decide(ask, false, "", false)
                }),
                primaryEnabled: secretFieldsReady(ask.secretFields, values: secrets))
        }
        .fileImporter(
            isPresented: Binding(get: { choosingFile != nil }, set: { if !$0 { choosingFile = nil } }),
            allowedContentTypes: [.data, .text], allowsMultipleSelection: false
        ) { result in
            guard let name = choosingFile, let field = ask.secretFields.first(where: { $0.name == name }) else { return }
            choosingFile = nil
            take(result, for: field)
        }
    }

    /// A card for a website's login (item 4378): the account's name in a box that shows it, the password in one that
    /// does not, no name a command would read it by, and where it goes. Its title names the site.
    private func signInCard(_ login: SignInAsk) -> some View {
        VStack(alignment: .leading, spacing: Space.s) {
            ForEach(ask.secretFields) { field in
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(signInFieldName(field)).textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text)
                        .accessibilityHidden(true)
                    signInInput(field)
                }
            }
            signInNote(login, keeping: keeps(typedValues))
            keepSwitch(values: typedValues)
            stacked(
                primary: String(localized: "Save securely", comment: "Ask dock: sends a secret to the Mac"),
                approve: saveSecrets, extra: nil,
                deny: (String(localized: "Decline", comment: "Ask dock: refuses to give a secret"), {
                    secrets = [:]
                    actions.decide(ask, false, "", false)
                }),
                primaryEnabled: secretFieldsReady(ask.secretFields, values: secrets))
        }
    }

    @ViewBuilder private func signInInput(_ field: SecretField) -> some View {
        let binding: Binding<String> = Binding(get: { secrets[field.name] ?? "" }, set: { secrets[field.name] = $0 })
        Group {
            if field.kind == .text {
                TextField(signInFieldName(field), text: binding).textContentType(.username)
            } else {
                SecureField(signInFieldName(field), text: binding).textContentType(.password)
            }
        }
        .textInputAutocapitalization(.never).autocorrectionDisabled()
        .focused($secretFieldFocused, equals: field.name)
        .submitLabel(secretSubmitLabel(field)).onSubmit { secretReturn(field) }
        .textRole(.body).padding(Space.s).frame(minHeight: Metric.hit).background(Tone.nested, in: rounded(Radius.inner))
        .accessibilityLabel(signInFieldName(field)).accessibilityIdentifier("secret.field." + field.name)
    }

    /// Where the login goes, with the account when the card knows it.
    private func signInTitle(_ login: SignInAsk) -> String {
        login.username.isEmpty
            ? String(localized: "Sign in to \(login.site)", comment: "Ask dock: the title of a website's sign-in card; the argument is the site")
            : String(localized: "Sign in to \(login.site) as \(login.username)", comment: "Ask dock: the title of a website's sign-in card; the arguments are the site and the account's name")
    }

    private func signInFieldName(_ field: SecretField) -> String {
        field.kind == .text
            ? String(localized: "Username", comment: "Ask dock: the box for the account's name on a website's sign-in card")
            : String(localized: "Password", comment: "Vault form: a login's password")
    }

    /// Where a website's login goes.
    private func signInNote(_ login: SignInAsk, keeping: Bool) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(
                keeping
                    ? String(localized: "Saved to your passwords on your Mac, and filled like your other saved ones.", comment: "Ask dock: where a website's login kept for later goes")
                    : String(localized: "Dot types this into \(login.site) alone. It is not kept on this phone.", comment: "Ask dock: where a website's login goes; the argument is the site"))
            // The limit the Mac's own line names (`card_details` in agent/sign_ins.py), kept or not.
            Text(String(localized: "Your Mac holds it for 24 hours. In that time a command of a task that asks only to pay, or of free mode, could read it.", comment: "Ask dock: who could read a website's login typed on the card"))
        }
        .textRole(.label).foregroundStyle(Tone.tertiary).fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func secretInput(_ field: SecretField) -> some View {
        let binding: Binding<String> = Binding(get: { secrets[field.name] ?? "" }, set: { secrets[field.name] = $0 })
        switch field.kind {
        case .secret:
            SecureField(field.label, text: binding)
                .textContentType(.password).textInputAutocapitalization(.never).autocorrectionDisabled()
                .focused($secretFieldFocused, equals: field.name)
                .submitLabel(secretSubmitLabel(field)).onSubmit { secretReturn(field) }
                .textRole(.body).padding(Space.s).frame(minHeight: Metric.hit).background(Tone.nested, in: rounded(Radius.inner))
                .accessibilityLabel(field.label).accessibilityIdentifier("secret.field." + field.name)
        case .text:
            // An id's box shows no letter at first either: the run chose the kind, and an injected one could ask for a
            // password as an "id"; the owner reveals it with the eye (the security review of item 2040).
            HStack(spacing: 0) {
                Group {
                    if revealed.contains(field.name) {
                        TextField(field.label, text: binding)
                    } else {
                        SecureField(field.label, text: binding)
                    }
                }
                .textInputAutocapitalization(.never).autocorrectionDisabled()
                .focused($secretFieldFocused, equals: field.name)
                .submitLabel(secretSubmitLabel(field)).onSubmit { secretReturn(field) }
                .textRole(.body).padding(Space.s).frame(minHeight: Metric.hit)
                .accessibilityLabel(field.label).accessibilityIdentifier("secret.field." + field.name)
                Button {
                    if revealed.contains(field.name) { revealed.remove(field.name) } else { revealed.insert(field.name) }
                } label: {
                    Image(pen: revealed.contains(field.name) ? "eye.slash" : "eye").frame(width: Metric.hit, height: Metric.hit)
                }
                .buttonStyle(.plain).foregroundStyle(Tone.secondary)
                .accessibilityLabel(
                    revealed.contains(field.name)
                        ? String(localized: "Hide", comment: "Ask dock: hides an id typed on a card of secrets")
                        : String(localized: "Show", comment: "Ask dock: shows an id typed on a card of secrets"))
                .accessibilityIdentifier("secret.reveal." + field.name)
            }
            .background(Tone.nested, in: rounded(Radius.inner))
        case .file:
            HStack(spacing: Space.s) {
                Button {
                    choosingFile = field.name
                } label: {
                    AppLabel(String(localized: "Choose a file", comment: "Ask dock: picks the key file a card of secrets asks for"), systemImage: "doc.badge.plus", textStyle: .body)
                }
                .buttonStyle(SecondaryButtonStyle())
                .accessibilityIdentifier("secret.file." + field.name)
                Text(fileWords[field.name] ?? String(localized: "No file chosen", comment: "Ask dock: a card's file field before a file is picked"))
                    .textRole(.label).foregroundStyle(Tone.secondary).lineLimit(2)
            }
        }
    }

    private var typedValues: [String] { ask.secretFields.map { secrets[$0.name] ?? "" } }

    /// Whether the card's answer says to keep `values` (item 4079): the switch on, on a card that offers it, and each
    /// value short enough for the Mac to keep.
    private func keeps(_ values: [String]) -> Bool {
        guard keep, let offer = ask.keep else { return false }
        return keepFits(values, most: offer.most)
    }

    /// Where what is typed goes.
    private func secretNote(keeping: Bool) -> some View {
        Text(
            keeping
                ? String(localized: "Kept in your Mac's Keychain. Later chats can use it, never read it.", comment: "Ask dock: where a secret kept for later goes")
                : String(localized: "Sent once to your Mac, held for this chat's commands; never kept on this phone.", comment: "Ask dock: where a secret goes")
        )
        .textRole(.label).foregroundStyle(Tone.tertiary).fixedSize(horizontal: false, vertical: true)
    }

    /// The card's one switch, Keep for later (item 4079), where the Mac offers it; a value too long to keep turns it off.
    @ViewBuilder private func keepSwitch(values: [String]) -> some View {
        if let offer = ask.keep {
            let fits: Bool = keepFits(values, most: offer.most)
            VStack(alignment: .leading, spacing: 0) {
                Toggle(isOn: $keep) {
                    Text(
                        offer.replaces
                            ? String(localized: "Keep for later, in place of the saved one", comment: "Ask dock: the switch that keeps a secret for later chats, where one of its name is kept already")
                            : String(localized: "Keep for later", comment: "Ask dock: the switch that keeps a secret for later chats")
                    )
                    .textRole(.body).foregroundStyle(Tone.text).fixedSize(horizontal: false, vertical: true)
                }
                .toggleStyle(InkSwitchStyle())
                .frame(minHeight: Metric.hit)
                .disabled(!fits)
                .accessibilityIdentifier("secret.keep")
                if !fits {
                    Text(String(localized: "Too long to keep.", comment: "Ask dock: under the switch, a value longer than the Mac keeps"))
                        .textRole(.footnote).foregroundStyle(Tone.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            .onChange(of: fits) { _, now in if !now { keep = false } }
            #if DEBUG
                // `-DotNextKeepOn YES`: the screenshots show the card with its switch on.
                .onAppear { if UserDefaults.standard.bool(forKey: "DotNextKeepOn") { keep = true } }
            #endif
        }
    }

    /// Sends every field of the card together and lets the values go, as Save securely does.
    private func saveSecrets() {
        actions.giveSecrets(ask, ask.secretFields.map { (name: $0.name, value: secrets[$0.name] ?? "") }, keeps(typedValues))
        secrets = [:]
        fileWords = [:]
    }

    /// The Return key of a box on the card: Send on the last box that takes typing, Next on the ones before it.
    private func secretSubmitLabel(_ field: SecretField) -> SubmitLabel {
        ask.secretFields.last(where: { $0.kind != .file })?.name == field.name ? .send : .next
    }

    /// Return in a box (item 3990): in the last box that takes typing it saves once every field is filled, as Save
    /// securely does (with the keyboard up the card may have no room for its button); in an earlier box it moves to
    /// the next box that takes typing. A last box on a card not yet ready does nothing, as the one secret's does.
    private func secretReturn(_ field: SecretField) {
        if secretReturnSaves(field, fields: ask.secretFields, values: secrets) {
            saveSecrets()
            return
        }
        let typed: [SecretField] = ask.secretFields.filter { $0.kind != .file }
        if let at = typed.firstIndex(where: { $0.name == field.name }), at + 1 < typed.count {
            secretFieldFocused = typed[at + 1].name
        }
    }

    /// Reads the key file the owner picked for `field`, once, as text: taken when it is text and no longer than the field
    /// holds; else the card says why and the field stays empty. The file's access is let go at once.
    private func take(_ result: Result<[URL], any Error>, for field: SecretField) {
        secrets[field.name] = nil
        guard case .success(let urls) = result, let url = urls.first else { return }
        let opened: Bool = url.startAccessingSecurityScopedResource()
        defer { if opened { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else {
            fileWords[field.name] = String(localized: "\(url.lastPathComponent) could not be read", comment: "Ask dock: a picked key file that could not be read; the argument is its name")
            return
        }
        guard data.count <= field.most else {
            fileWords[field.name] = String(localized: "\(url.lastPathComponent) is too large for a card: a key file is a few KB at most.", comment: "Ask dock: a picked file larger than a card's field holds; the argument is its name")
            return
        }
        // A key in PEM alone (the daemon refuses any other): a JSON or an .env holds its secret in a form no mask reaches.
        guard let text = String(data: data, encoding: .utf8), !text.contains("\u{0}"), text.contains("-----BEGIN ") else {
            fileWords[field.name] = String(localized: "\(url.lastPathComponent) is not a key in PEM: pick the key file itself (.p8, .pem, .key).", comment: "Ask dock: a picked file that is no key in PEM; the argument is its name")
            return
        }
        secrets[field.name] = text
        fileWords[field.name] = String(localized: "\(url.lastPathComponent) · \(data.count) bytes", comment: "Ask dock: the key file picked; the arguments are its name and size")
    }

    /// Denies the step, which is what Not now always did: the daemon resolves it as denied (item 3586).
    private var denyStep: some View {
        Button { actions.decide(ask, false, "", false) } label: {
            Text(String(localized: "Deny", comment: "Ask dock: denies the step")).frame(maxWidth: .infinity)
        }
        .buttonStyle(SecondaryButtonStyle())
        .accessibilityIdentifier("ask.deny")
    }

    /// Always allow (item 3620 slice C1): the standing way as its own button, shown only where policy lets the step
    /// hold (`rememberable`); its spoken label keeps the scope the short words drop — steps of this kind go without
    /// asking in this chat (item 866).
    @ViewBuilder private var alwaysButton: some View {
        if let site = ask.site {
            alwaysMenu(site)
        } else {
            Button { actions.decide(ask, true, "", true) } label: {
                Text(String(localized: "Always allow", comment: "Ask dock: allows steps of this kind in this chat without asking")).frame(maxWidth: .infinity)
            }
            .buttonStyle(SecondaryButtonStyle())
            .accessibilityLabel(String(localized: "Always allow in this chat", comment: "Ask dock: allows steps of this kind in this chat without asking"))
            .accessibilityIdentifier("ask.always")
        }
    }

    /// Always allow for a step on a page (item 4371): how far the yes goes is picked in a menu, this kind of step in this
    /// chat where policy lets it hold, or everything on the site in every chat, which asks Face ID.
    private func alwaysMenu(_ site: String) -> some View {
        SteadyMenu(drawn: [ask.id, site, ask.rememberable ? "kind" : ""]) {
            if ask.rememberable {
                Button { actions.decide(ask, true, "", true) } label: {
                    AppMenuLabel(String(localized: "Steps like this, in this chat", comment: "Ask dock menu: allows steps of this kind in this chat without asking"), systemImage: "checkmark.circle")
                }
            }
            Button { actions.openSite(ask) } label: {
                AppMenuLabel(String(localized: "Everything on \(siteName(site))", comment: "Ask dock menu: a free hand on one site, in every chat; the argument is the site"), systemImage: "globe")
                Text(String(localized: "In every chat: sends, posts, deletes", comment: "Ask dock menu: what a free hand on a site lets Dot do there without asking"))
            }
            .accessibilityLabel(
                String(
                    localized: "Everything on \(siteName(site)), in every chat: sends, posts, deletes",
                    comment: "VoiceOver: the ask dock menu's free hand on one site; the argument is the site"))
        } face: {
            HStack(spacing: Space.xs) {
                Text(String(localized: "Always allow", comment: "Ask dock: allows steps of this kind in this chat without asking"))
                Image(pen: "chevron.down").font(.system(.footnote, weight: .semibold)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
            }
            .frame(maxWidth: .infinity)
        }
        .equatable()
        .menuStyle(.button)
        .buttonStyle(SecondaryButtonStyle())
        .accessibilityIdentifier("ask.always")
    }

    /// Allows once, in ink (item 3586: the label names the scope), and with other steps of the run waiting that may
    /// hold, the arrow beside it holds Allow all, which sends each one's own decision. Each of those steps is in the
    /// dock to page through before.
    private var allowButton: some View {
        HStack(spacing: 0) {
            Button { actions.decide(ask, true, "", false) } label: {
                Text(String(localized: "Allow once", comment: "Ask dock: allows this step once"))
                    .padding(.leading, Space.xl).padding(.trailing, allowAll.isEmpty ? Space.xl : Space.m)
                    .frame(maxWidth: .infinity, minHeight: Metric.hit)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("ask.primary")
            if !allowAll.isEmpty {
                Rectangle().fill(Tone.onAction.opacity(0.3)).frame(width: 1, height: 20).accessibilityHidden(true)
                SteadyMenu(drawn: allowAll.map(\.id)) {
                    Button {
                        for each in allowAll { actions.decide(each, true, "", false) }
                    } label: {
                        AppMenuLabel(String(localized: "Allow all", comment: "Ask dock menu: allows every waiting step of the run that may hold"), systemImage: "checkmark.circle")
                        Text(String(localized: "Approve \(allowAll.count) actions", comment: "Ask dock menu: how many steps Allow all approves; the argument is the count"))
                    }
                    // The subtitle is drawn but iOS 26 leaves a menu item's subtitle out of the accessibility tree:
                    // VoiceOver hears the count in the label before it allows them all.
                    .accessibilityLabel(
                        String(
                            localized: "Allow all, approve \(allowAll.count) actions",
                            comment: "VoiceOver: the ask dock menu's Allow all with how many steps it approves; the argument is the count"))
                } face: {
                    Image(pen: "chevron.down").font(.system(.body, weight: .semibold))
                        .frame(width: Metric.hit, height: Metric.hit).contentShape(Rectangle())
                }
                .equatable()
                .accessibilityLabel(String(localized: "More ways to allow", comment: "Ask dock: opens Allow all"))
                .accessibilityIdentifier("ask.allowMore")
            }
        }
        .textRole(.body).fontWeight(.medium)
        .foregroundStyle(Tone.onAction)
        .background(Tone.action, in: Capsule())
    }

    /// The buttons stacked full width (thumb reach, R-c #7): the yes in ink, then the others.
    private func stacked(primary: String, approve: @escaping () -> Void, extra: (String, () -> Void)?, deny: (String, () -> Void), primaryEnabled: Bool) -> some View {
        VStack(spacing: Space.xs) {
            Button(action: approve) { Text(primary).frame(maxWidth: .infinity) }.buttonStyle(PrimaryButtonStyle()).disabled(!primaryEnabled)
                .accessibilityIdentifier("ask.primary")
            if let extra { Button(action: extra.1) { Text(extra.0).frame(maxWidth: .infinity) }.buttonStyle(SecondaryButtonStyle()) }
            Button(action: deny.1) { Text(deny.0).frame(maxWidth: .infinity) }.buttonStyle(SecondaryButtonStyle())
        }
    }

    @ViewBuilder private func phaseLine(_ words: String) -> some View {
        HStack(spacing: Space.xs) {
            if entry.phase == .submitting { ProgressView().controlSize(.small) }
            Text(words).textRole(.footnote).foregroundStyle(isFailure ? Tone.failure : Tone.secondary).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            switch entry.phase {
            case .answeredElsewhere, .expired, .refused:
                Button(String(localized: "Dismiss", comment: "Ask dock: lets an ask that ended go")) { actions.dismiss(ask.id) }.textRole(.footnote).fontWeight(.medium)
                    .frame(minHeight: Metric.hit)
            default: EmptyView()
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var isFailure: Bool {
        switch entry.phase {
        case .refused, .retry, .faceNotTrusted: true
        default: false
        }
    }
}

/// A known service's logo at the words' size, in the ink (the PluginLogos of `ConnectAppsSheet`).
struct ServiceMark: View {
    let service: KnownService
    @ScaledMetric(relativeTo: .body) private var side: CGFloat = 20

    var body: some View {
        Image(service.logoAsset).renderingMode(.template).resizable().scaledToFit()
            .frame(width: side, height: side).foregroundStyle(Tone.text).accessibilityHidden(true)
    }
}

/// What an ask asks, in one line: the question, whom a step on a known service allows to do what, or its kind.
func askWords(_ ask: Ask, actor: String) -> String {
    if ask.kind == .question { return ask.text }
    guard let service = ask.service else { return askTitle(ask) }
    return serviceQuestion(actor: actor, service: service, action: serviceAction(ask.flags))
}

/// The question a step on a known service asks: whom it allows to do what there.
func serviceQuestion(actor: String, service: KnownService, action: ServiceAction) -> String {
    switch action {
    case .post:
        String(localized: "Allow \(actor) to post on \(service.name)?", comment: "Ask dock: a post on a service; the arguments are the bot's name and the service's")
    case .message:
        String(localized: "Allow \(actor) to send a message on \(service.name)?", comment: "Ask dock: a message on a service; the arguments are the bot's name and the service's")
    case .act:
        String(localized: "Allow \(actor) to act on \(service.name)?", comment: "Ask dock: another step on a service; the arguments are the bot's name and the service's")
    }
}
