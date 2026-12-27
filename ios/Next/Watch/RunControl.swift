import DotEngine
import Foundation
import Observation
import UIKit
import os

// Taking a run's page over from the phone (item 1840), as the web's "Use it here" (`computer.js`, `control.js`): the run
// is held at its next step without anything coming to the front of the Mac (`/takeover/screen`), the owner's taps,
// drags, presses and keys go to the page (`/input`, in order, one batch at a time), and Hand back lets the run go on.
// The page is used with the Mac's trackpad and row of keys (item 4090), with a pointer of the phone's own, as a page
// shows none. What the daemon refuses is said in its own words: `[browser] remote_input` off, a step still going, a run
// given back elsewhere.

/// The owner's hold of one run's page from this phone.
@MainActor
@Observable
final class RunControl: HandControl {
    enum Phase: Equatable {
        case watching
        case taking
        case held
        case givingBack
    }

    let run: String
    private(set) var phase: Phase = .watching {
        didSet { if phase != oldValue { keys?.forget() } }
    }
    @ObservationIgnored weak var keys: KeyCatcherView?
    /// Why the last input of this hold did nothing: a step still ends, or a key no chord takes.
    private(set) var note: String? {
        didSet { if note != oldValue { noteTask?.cancel(); noteTask = nil } }
    }
    /// Takes away a note that stands its time, whatever the page takes meanwhile (item 4175); `nil` for any other.
    @ObservationIgnored private var noteTask: Task<Void, Never>?
    static let busyNote: String = String(
        localized: "Dot is finishing a step; try again in a moment.", comment: "Takeover: the page is busy with the run's last step (web computer.js)")
    /// Why the daemon refused the takeover or the input, in its words.
    private(set) var refusal: String?
    /// Bumped on each change the owner should feel (taken, given back), and when a finger is ready to drag.
    private(set) var feel: Int = 0
    private(set) var armed: Int = 0
    private(set) var latches: KeyLatches = KeyLatches()
    @ObservationIgnored private var api: DaemonAPI?
    @ObservationIgnored private var queue: [RemoteInputEvent] = []
    /// Typing waits for a press since the page refused a correction (item 4210), as `MacControlQueue.typingBlocked`.
    @ObservationIgnored private var typingBlocked: Bool = false
    /// The batch on its way, until its answer.
    @ObservationIgnored private var sending: Task<Void, Never>?
    @ObservationIgnored private var flushTask: Task<Void, Never>?
    /// The page's size in CSS pixels, from the daemon's last answer; 1280 by 800 until then.
    @ObservationIgnored private var pageWidth: Double = 1280
    @ObservationIgnored private var pageHeight: Double = 800
    /// Whether the Mac said it takes a correction as a whole (item 4175), which it does with its answers.
    @ObservationIgnored private var macCorrects: Bool = false
    /// The phone's pointer on the page: where the trackpad clicks.
    @ObservationIgnored private var pointer: PagePointer = PagePointer(place: PictureFraction(x: 0.5, y: 0.5), drag: nil)
    @ObservationIgnored private weak var canvas: LiveCanvas?
    /// The press the picture holds down now, with the modifiers it began with.
    @ObservationIgnored private var pressed: (place: PictureFraction, modifiers: [MacModifier])?
    @ObservationIgnored private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "takeover")

    init(run: String) {
        self.run = run
    }

    /// Whether the owner's touches go to the page now.
    var controlling: Bool { phase == .held }
    /// Whether the run is this phone's, though it is being given back.
    var holding: Bool { phase == .held || phase == .givingBack }
    var notice: String? { refusal ?? note }

    /// Follows the run's own record: a hold that ended elsewhere (the web, the Mac, the run's end) ends it here, and a
    /// hold made on another screen is one this phone can use.
    func follow(_ hold: RunHold, active: Bool) {
        switch (hold, phase) {
        case (.free, .held), (.free, .givingBack):
            drop()
        case (.held, .watching):
            phase = .held
        default:
            break
        }
        if !active, phase != .watching { drop() }
    }

    /// The hold is over: nothing waits to be sent, and nothing is pressed or latched.
    private func drop() {
        phase = .watching
        queue.removeAll()
        typingBlocked = false
        pointer = PagePointer(place: pointer.place, drag: nil)
        pressed = nil
        latches = KeyLatches()
        note = nil
    }

    func takeOver(api: DaemonAPI) async {
        guard phase == .watching else { return }
        self.api = api
        phase = .taking
        refusal = nil
        do {
            try await api.takeOverOnScreen(run: run)
            phase = .held
            feel += 1
        } catch {
            phase = .watching
            refusal = refusalWords(error)
            logger.warning("takeover refused run=\(self.run, privacy: .public) status=\(error.statusCode ?? 0, privacy: .public)")
        }
    }

    func handBack(api: DaemonAPI) async {
        guard phase == .held else { return }
        // What still waits in the keyboard's field and here goes first, as the Mac takes no input once the page is given
        // back (item 4330). Nothing new is taken meanwhile (`send`), and each batch has its request's own time limit.
        keys?.sendAndForget()
        phase = .givingBack
        flush()
        while let batch: Task<Void, Never> = sending { await batch.value }
        // A batch the Mac refused, or an end of the hold heard meanwhile, leaves nothing to give back.
        guard phase == .givingBack else { return }
        do {
            try await api.handBack(run: run)
            drop()
            feel += 1
        } catch {
            // Given back elsewhere already: the run goes on either way.
            if error.statusCode == 409 {
                drop()
                refusal = nil
            } else {
                phase = .held
                refusal = refusalWords(error)
                queue.removeAll()
            }
        }
    }

    func use(api: DaemonAPI) { self.api = api }

    func clearNotice() {
        refusal = nil
        note = nil
    }

    /// Back, Forward or Reload of the page.
    func go(_ step: PageStep) {
        keys?.sendAndForget()
        send([.go(step)], now: true)
    }

    // MARK: Modifiers and keys

    func latch(_ modifier: MacModifier) {
        keys?.sendAndForget()
        latches = latches.tapped(modifier, atMs: Int(ProcessInfo.processInfo.systemUptime * 1000))
    }

    /// The modifiers of one key or click, which lets go of those tapped once.
    private func using() -> [MacModifier] {
        let now: [MacModifier] = latches.down
        latches = latches.used
        return now
    }

    func press(_ key: RowKey) {
        keys?.sendAndForget()
        chord(key.pageName)
    }

    private func chord(_ name: String) { send([.key(pageChord(name, modifiers: using()))], now: true) }

    /// One key typed on the phone's keyboard; with a modifier latched, it is a chord.
    func type(_ key: String) {
        let typing: (parts: [TypedPart], after: KeyLatches) = latches.typing(key)
        latches = typing.after
        for part in typing.parts {
            switch part {
            case .text(let words):
                send(textEvents(words), now: false)
            case .chord(let character, let modifiers):
                // A shortcut writes nothing: the keyboard's field no longer says what stands at the page's caret.
                keys?.forget()
                guard let name: String = pageChordKey(of: character) else {
                    note = MacControl.words(.noSuchKey)
                    continue
                }
                send([.key(pageChord(name, modifiers: modifiers))], now: true)
            }
        }
    }

    func write(_ change: FieldChange) {
        latches = latches.used
        send(macCorrects ? pageCorrectionEvents(change) : pageChangeEvents(change), now: false)
    }

    func enter() { chord(RowKey.enter.pageName) }

    func backspace() {
        // With ⌘, ⌥ or ⌃ down, Delete erases more than the one character the keyboard's field lost.
        if latches.down.contains(where: { $0 != .shift }) { keys?.forget() }
        chord(RowKey.delete.pageName)
    }

    // MARK: Fingers on the picture

    func attached(to canvas: LiveCanvas) {
        self.canvas = canvas
        canvas.show(pointer: holding ? pointer.place : nil)
    }

    private func point(_ place: PictureFraction) {
        pointer = PagePointer(place: place, drag: pointer.drag)
        canvas?.show(pointer: place)
    }

    private func click(at place: PictureFraction, button: RemoteButton, clicks: Int) {
        keys?.sendAndForget()
        point(place)
        canvas?.pulsePointer()
        send(tapEvents(at: place, button: button, clicks: clicks, modifiers: using()), now: true)
    }

    func tap(at place: PictureFraction, clicks: Int) { click(at: place, button: .left, clicks: clicks) }
    func secondTap(at place: PictureFraction) { click(at: place, button: .right, clicks: 1) }

    func scroll(by points: CGVector, at place: PictureFraction, drawnWidth: CGFloat) {
        let wheel = scrollFor(dx: Double(points.dx), dy: Double(points.dy), drawnWidth: Double(drawnWidth), pageWidth: pageWidth)
        guard wheel.dx != 0 || wheel.dy != 0 else { return }
        keys?.sendAndForget()
        point(place)
        send([.wheel(place, dx: wheel.dx, dy: wheel.dy)], now: false)
    }

    func press(_ state: UIGestureRecognizer.State, at place: PictureFraction, travel: CGFloat) {
        switch state {
        case .began:
            keys?.sendAndForget()
            let modifiers: [MacModifier] = using()
            pressed = (place, modifiers)
            point(place)
            canvas?.pulsePointer()
            send([.move(place), .down(place, button: .left, clicks: 1, modifiers: modifiers)], now: true)
        case .changed:
            guard let held = pressed else { return }
            pressed = (place, held.modifiers)
            point(place)
            send([.move(place)], now: false)
        case .ended, .cancelled, .failed:
            // Never left down: let go where the finger was last.
            guard let held = pressed else { return }
            pressed = nil
            point(held.place)
            send([.up(held.place, button: .left, clicks: 1, modifiers: held.modifiers)], now: true)
        default:
            break
        }
    }

    // MARK: Fingers on the trackpad

    func pad(_ actions: [PadAction]) {
        for action in actions {
            switch action {
            case .click, .rightClick, .dragBegan, .scroll: keys?.sendAndForget()
            case .move, .armed, .dragEnded, .scrollEnded: break
            }
            let step: PagePadStep = pagePad(action, pointer: pointer, width: pageWidth, height: pageHeight, modifiers: latches.down)
            pointer = step.pointer
            if step.usedModifiers {
                latches = latches.used
                canvas?.pulsePointer()
            }
            canvas?.show(pointer: pointer.place)
            switch action {
            case .armed:
                armed += 1
            case .move:
                canvas?.reveal(pointer.place)
                send(step.events, now: false)
            case .scroll:
                send(step.events, now: false)
            case .click, .rightClick, .dragBegan, .dragEnded, .scrollEnded:
                send(step.events, now: true)
            }
        }
    }

    // MARK: Sending

    private func send(_ events: [RemoteInputEvent], now: Bool) {
        guard phase == .held, !events.isEmpty else { return }
        for event in events {
            if event.isPointerPress { typingBlocked = false }
            if typingBlocked && event.isKeyboard {
                keys?.forget()
                note = MacControl.words(.wordsElsewhere)
            } else {
                queue.append(event)
            }
        }
        if now {
            flush()
        } else if flushTask == nil {
            // Moves, scrolls and text wait 50 ms to go with the next, as the web's do.
            flushTask = Task { [weak self] in
                try? await Task.sleep(for: .milliseconds(50))
                self?.flushTask = nil
                self?.flush()
            }
        }
    }

    private func flush() {
        guard sending == nil, !queue.isEmpty, let api else { return }
        let batch: [RemoteInputEvent] = Array(queue.prefix(remoteBatchLimit))
        queue.removeFirst(batch.count)
        let run: String = run
        sending = Task { [weak self] in
            do throws(DaemonRequestError) {
                let taken: RemoteInputResult = try await api.sendInput(run: run, events: batch)
                self?.pageWidth = Double(max(taken.width, 1))
                self?.pageHeight = Double(max(taken.height, 1))
                self?.macCorrects = taken.corrects == true
                if taken.leftOut == true {
                    // Tapped and typed while Back waited, on the page being left (item 4205).
                    self?.queue.removeAll()
                    self?.keys?.forget()
                }
                // A batch the page took ends what was said of the last one: the page is the owner's again.
                if self?.noteTask == nil { self?.note = nil }
            } catch {
                self?.refused(error)
            }
            self?.sending = nil
            self?.flush()
        }
    }

    #if DEBUG
        /// Held with no daemon behind it, for the screenshot harness.
        func holdSample() { phase = .held }
        /// A step still ending, as the harness shows it.
        func busySample() { note = Self.busyNote }
    #endif

    private func refused(_ error: DaemonRequestError) {
        keys?.forget()
        // Refused on the way to a hand-back: the page stays the owner's, with what is said below.
        if phase == .givingBack { phase = .held }
        if error.statusCode == 409, error.detail.contains("nothing was corrected") {
            // What waits to be typed would go to another field, also on a Mac that does not leave it out itself.
            typingBlocked = true
            queue.removeAll { $0.isKeyboard || $0.isPointerPress }
            note = MacControl.words(.wordsElsewhere)
            noteTask?.cancel()
            noteTask = Task { [weak self] in
                do { try await Task.sleep(for: .seconds(4)) } catch { return }
                self?.note = nil
            }
            return
        }
        queue.removeAll()
        if error.statusCode == 409, error.detail.contains("still going") {
            note = Self.busyNote
            return
        }
        if error.statusCode == 409, error.detail.contains("not taken over") {
            drop()
            return
        }
        refusal = refusalWords(error)
    }

    private func refusalWords(_ error: DaemonRequestError) -> String {
        if error.detail.contains("remote_input") {
            return String(
                localized: "Browser control is off. In Dot Next, open Settings › Access › Browser and turn on Use the page from the screen while I hold the task.",
                comment: "Takeover refused: where the iPhone can change the browser control setting")
        }
        if error.refusedToAPhone {
            return String(localized: "Your Mac does not let a phone do this.", comment: "Takeover refused to a phone's key")
        }
        return error.detail.isEmpty ? feedReason(error) : error.detail
    }
}
