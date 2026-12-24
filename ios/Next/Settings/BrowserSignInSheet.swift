import DotEngine
import SwiftUI
import UIKit
// Signing in to sites from the phone (item 3496): the Mac's sign-in window cast full-screen, the owner's taps,
// scrolls and typing sent to it, Done closing it gracefully. Only the host is shown; what is typed is kept nowhere.
@MainActor
@Observable
final class SignInControl: CanvasControl, KeyTaker {
    private(set) var host: String = ""
    private(set) var closed: Bool = false {
        didSet { if closed { keys?.forget() } }
    }
    @ObservationIgnored weak var keys: KeyCatcherView?
    private(set) var problem: String?
    private(set) var pictureSize: CGSize = CGSize(width: 16, height: 10)
    @ObservationIgnored let picture: UIImageView = {
        let view: UIImageView = UIImageView()
        view.contentMode = .scaleAspectFit
        view.backgroundColor = .black
        return view
    }()
    @ObservationIgnored private var api: DaemonAPI?
    @ObservationIgnored private var session: String
    @ObservationIgnored private var queue: [RemoteInputEvent] = []
    @ObservationIgnored private var sending: Bool = false
    @ObservationIgnored private var flushTask: Task<Void, Never>?
    @ObservationIgnored private var castTask: Task<Void, Never>?
    @ObservationIgnored private var pageWidth: Double = 1280
    @ObservationIgnored private var pressed: PictureFraction?
    init(session: String) { self.session = session }
    func start(api: DaemonAPI) {
        self.api = api
        guard castTask == nil else { return }
        let session: String = session
        castTask = Task { [weak self] in
            var parser: SSEParser = SSEParser()
            do {
                for try await chunk in api.signInScreencast(session: session) {
                    guard let self, !closed else { return }
                    for frame in parser.feed(chunk).compactMap(signInFrame(of:)) { show(frame) }
                }
                // The cast ends when the window closes (idle close, Chrome quit): say so at once, not at the next tap.
                if !Task.isCancelled { self?.closed = true }
            } catch let error as DaemonRequestError {
                self?.refused(error)
            } catch {
                if !Task.isCancelled { self?.problem = String(localized: "Your Mac could not be reached.", comment: "Sign-in: the cast got no answer") }
            }
        }
    }
    func stop() {
        castTask?.cancel()
        castTask = nil
        flushTask?.cancel()
    }
    func reopen(api: DaemonAPI) async {
        do throws(DaemonRequestError) {
            let opened: BrowserSettingsView = try await api.openBrowserProfileForSignIn()
            guard let fresh: String = opened.signInSessionId else { closed = true; return }
            stop()
            session = fresh
            closed = false
            problem = nil
            start(api: api)
        } catch {
            refused(error)
        }
    }
    func move(_ move: SignInMove) {
        guard let api, !closed else { return }
        // What waits was said for the page that is left now.
        keys?.forget()
        let session: String = session
        Task { [weak self] in
            do throws(DaemonRequestError) {
                let taken: SignInResult = try await api.moveSignIn(session: session, move)
                self?.host = taken.host
                self?.pageWidth = Double(max(taken.width, 1))
            } catch {
                self?.refused(error)
            }
        }
    }
    func finish() async -> Bool {
        guard let api else { return false }
        keys?.sendAndForget()
        do throws(DaemonRequestError) {
            _ = try await api.finishSignIn(session: session)
            stop()
            return true
        } catch {
            refused(error)
            return error.statusCode == 409
        }
    }
    private func show(_ frame: SignInFrame) {
        host = frame.host
        guard let image: UIImage = UIImage(data: frame.jpeg) else { return }
        picture.image = image
        if image.size != pictureSize { pictureSize = image.size }
    }
    private func refused(_ error: DaemonRequestError) {
        queue.removeAll()
        keys?.forget()
        if error.statusCode == 409 {
            closed = true
            stop()
        } else {
            problem = error.detail.isEmpty ? String(localized: "Your Mac could not be reached.", comment: "Sign-in: a request got no answer") : error.detail
        }
    }
    // MARK: The canvas's touches and the keyboard
    func tap(at place: PictureFraction, clicks: Int) {
        keys?.sendAndForget()
        send(tapEvents(at: place, button: .left, clicks: clicks, modifiers: []), now: true)
    }
    func scroll(by points: CGVector, at place: PictureFraction, drawnWidth: CGFloat) {
        let wheel = scrollFor(dx: Double(points.dx), dy: Double(points.dy), drawnWidth: Double(drawnWidth), pageWidth: pageWidth)
        guard wheel.dx != 0 || wheel.dy != 0 else { return }
        keys?.sendAndForget()
        send([.wheel(place, dx: wheel.dx, dy: wheel.dy)], now: false)
    }
    func press(_ state: UIGestureRecognizer.State, at place: PictureFraction, travel: CGFloat) {
        switch state {
        case .began:
            keys?.sendAndForget()
            pressed = place
            send([.move(place), .down(place, button: .left, clicks: 1, modifiers: [])], now: true)
        case .changed:
            pressed = place
            send([.move(place)], now: false)
        case .ended, .cancelled, .failed:
            let at: PictureFraction = pressed ?? place
            pressed = nil
            send([.up(at, button: .left, clicks: 1, modifiers: [])], now: true)
        default:
            break
        }
    }
    func type(_ key: String) { send(textEvents(key), now: false) }
    func write(_ change: FieldChange) { send(pageChangeEvents(change), now: false) }
    func enter() { send([.key(RowKey.enter.pageName)], now: true) }
    func backspace() { send([.key(RowKey.delete.pageName)], now: true) }
    private func send(_ events: [RemoteInputEvent], now: Bool) {
        guard !closed, !events.isEmpty else { return }
        queue += events
        if now {
            flush()
        } else if flushTask == nil {
            flushTask = Task { [weak self] in
                try? await Task.sleep(for: .milliseconds(50))
                self?.flushTask = nil
                self?.flush()
            }
        }
    }
    private func flush() {
        guard !sending, !queue.isEmpty, let api else { return }
        sending = true
        let batch: [RemoteInputEvent] = Array(queue.prefix(remoteBatchLimit))
        queue.removeFirst(batch.count)
        let session: String = session
        Task { [weak self] in
            do throws(DaemonRequestError) {
                let taken: SignInResult = try await api.sendSignInInput(session: session, events: batch)
                self?.host = taken.host
                self?.pageWidth = Double(max(taken.width, 1))
            } catch {
                self?.refused(error)
            }
            self?.sending = false
            self?.flush()
        }
    }
}
struct BrowserSignInSheet: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var control: SignInControl
    @State private var address: String = ""
    @State private var typing: Bool = false
    @FocusState private var addressing: Bool
    let finished: () -> Void
    init(session: String, finished: @escaping () -> Void) {
        _control = State(initialValue: SignInControl(session: session))
        self.finished = finished
    }
    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: Space.xs) {
                Button { control.move(.back) } label: {
                    Symbol(name: "chevron.left", context: .toolbar).frame(width: Metric.hit, height: Metric.hit).contentShape(Rectangle())
                }
                .accessibilityLabel(String(localized: "Back", comment: "Sign-in: the page before"))
                .accessibilityIdentifier("signIn.back")
                Button { control.move(.reload) } label: {
                    Symbol(name: "arrow.clockwise", context: .toolbar).frame(width: Metric.hit, height: Metric.hit).contentShape(Rectangle())
                }
                .accessibilityLabel(String(localized: "Reload", comment: "Sign-in: load the page again"))
                .accessibilityIdentifier("signIn.reload")
                TextField(control.host.isEmpty ? String(localized: "Address", comment: "Sign-in: where to go") : control.host, text: $address)
                    .textRole(.body)
                    .foregroundStyle(Tone.text)
                    .focused($addressing)
                    .frame(minHeight: Metric.hit)
                    // The field itself is as tall as its words: a tap in the rest of its 44 pt opens it too.
                    .contentShape(Rectangle())
                    .onTapGesture { addressing = true }
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                    .submitLabel(.go)
                    .onSubmit {
                        let typed: String = address.trimmingCharacters(in: .whitespacesAndNewlines)
                        address = ""
                        if !typed.isEmpty { control.move(.address(typed)) }
                    }
                    .accessibilityIdentifier("signIn.address")
                Button(String(localized: "Done", comment: "Sign-in: close the window, keeping the sign-in")) {
                    Task { if await control.finish() { finished(); dismiss() } }
                }
                .textRole(.body)
                .fontWeight(.semibold)
                .foregroundStyle(Tone.text)
                .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                .contentShape(Rectangle())
                .accessibilityIdentifier("signIn.done")
            }
            .padding(.horizontal, Space.s)
            .padding(.vertical, Space.xxs)
            if control.closed {
                VStack(spacing: Space.s) {
                    Text(String(localized: "The sign-in window closed.", comment: "Sign-in: the window is gone"))
                        .textRole(.body).foregroundStyle(Tone.text).multilineTextAlignment(.center)
                    Button(String(localized: "Open it again", comment: "Sign-in: open the window again")) {
                        if let api: DaemonAPI = model.settingsAPI { Task { await control.reopen(api: api) } }
                    }
                    .textRole(.body).foregroundStyle(Tone.text)
                    .frame(minWidth: Metric.hit, minHeight: Metric.hit).contentShape(Rectangle())
                    Button(String(localized: "Close", comment: "Sign-in: leave the sheet")) { finished(); dismiss() }
                        .textRole(.body).foregroundStyle(Tone.text)
                        .frame(minWidth: Metric.hit, minHeight: Metric.hit).contentShape(Rectangle())
                }
                .padding(Space.gutter)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                LiveCanvasView(
                    picture: control.picture, pictureSize: control.pictureSize, control: control, spokenValue: control.host, onWatchTap: {},
                    fitToken: 0)
                    .overlay(alignment: .bottomTrailing) {
                        Button { typing.toggle() } label: {
                            Symbol(name: "keyboard", context: .toolbar)
                                .foregroundStyle(Tone.text)
                                .frame(width: Metric.hit, height: Metric.hit)
                                .background(Tone.overMedia, in: Circle())
                                .contentShape(Circle())
                        }
                        .padding(Space.s)
                        .accessibilityLabel(String(localized: "Type on the page", comment: "Sign-in: show the keyboard for the page"))
                        .accessibilityIdentifier("signIn.keyboard")
                    }
                    .background { KeyCatcher(active: typing, taker: control).frame(width: 1, height: 1).opacity(0.01) }
            }
            if let problem: String = control.problem {
                Text(problem).textRole(.footnote).foregroundStyle(Tone.failure)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Space.gutter).padding(.vertical, Space.s)
                    .accessibilityIdentifier("signIn.problem")
            }
        }
        // The cast stands on black in either appearance (item 3646), so the sheet draws in the dark look over it;
        // in the light look its words and controls were the root's near-black tint on black. The preferred scheme
        // flips the whole presentation, status bar and keyboard with it, and the tint is set here too, as the
        // root's was resolved for the appearance outside.
        .foregroundStyle(Tone.text)
        .tint(Tone.text)
        .background(Color.black.ignoresSafeArea())
        .preferredColorScheme(.dark)
        .task { if let api: DaemonAPI = model.settingsAPI { control.start(api: api) } }
        .onDisappear { control.stop() }
    }
}
