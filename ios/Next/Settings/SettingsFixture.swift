#if DEBUG
    import DotEngine
    import Foundation
    import Synchronization
    import os

    /// Settings' fixtures (debug builds only): a daemon served from memory through a `URLProtocol`, so the pages read
    /// it with the real `DaemonAPI` and the real decoding (the contract's JSON), for the screenshot harness and the UI
    /// tests (`-DotNextScene settings-…`). The shipped app reads the paired Mac only (§20).
    enum SettingsFixture: String, CaseIterable {
        case root = "settings-home"
        /// What Dot can reach (item 2623).
        case access = "settings-access"
        case search = "settings-search"
        case connection = "settings-mac"
        case connectionDoctor = "settings-mac-doctor"
        case diagnosis = "settings-diagnosis"
        case notifications = "settings-notifications"
        case profile = "settings-profile"
        case general = "settings-general"
        case startScreen = "settings-start-screen"
        case appearance = "settings-appearance"
        case chat = "settings-chat"
        /// Chat scrolled to its Reactions section at the page's end (item 3566).
        case chatReactions = "settings-chat-reactions"
        case voice = "settings-voice"
        case schedules = "settings-schedules"
        case scheduleEdit = "settings-schedule-edit"
        /// New scheduled task, scrolled to the run choices at the sheet's end (item 3563).
        case scheduleNew = "settings-schedule-new"
        case scheduleWritePending = "settings-schedule-write-pending"
        case scheduleWriteRefused = "settings-schedule-write-refused"
        case scheduleDefaultsReadFailure = "settings-schedule-defaults-read-failure"
        case rules = "settings-rules"
        /// Saved rules of each kind a phone may change one way, the other, or not at all (item 3856).
        case rulesSaved = "settings-rules-saved"
        case activityPartial = "activity-partial"
        case memory = "settings-memory"
        /// Memory with notes that scheduled tasks and watchers held back (item 3856).
        case memoryWaiting = "settings-memory-waiting"
        /// Memory's own pages (item 4132): the notes that wait for the owner's yes, and what Dot knows about them.
        case memoryYes = "settings-memory-yes"
        case memoryAbout = "settings-memory-about"
        case saved = "settings-saved"
        case savedWriteFailure = "settings-saved-write-failure"
        case memoryTrash = "settings-memory-trash"
        case vault = "settings-vault"
        case vaultEmpty = "settings-vault-empty"
        /// Passwords with the two kept keys alone (item 4079), so their section shows at every text size.
        case vaultKeys = "settings-vault-keys"
        /// Access over a vault of 200 items: the UI test opens the page from its Passwords row and measures the open.
        case vaultMany = "settings-vault-many"
        case agents = "settings-agents"
        case agentsOrdersReadFailure = "settings-agents-orders-read-failure"
        case agentsOrdersWriteFailure = "settings-agents-orders-write-failure"
        case keys = "settings-keys"
        case key = "settings-key"
        case channels = "settings-channels"
        case webSearch = "settings-web-search"
        /// The browser page, whose Sign in row opens the sign-in sheet on the fixture's session (item 3646).
        case browser = "settings-browser"
        case plugins = "settings-plugins"
        /// The gallery on the Installed filter (item 3614): the installed plugins and the others Dot reads.
        case pluginsInstalled = "settings-plugins-installed"
        /// One gallery plugin's own page (item 3614), opened from the list.
        case pluginsPage = "settings-plugins-page"
        case skillsElsewhere = "settings-skills-elsewhere"
        /// Skills elsewhere with the first skill's fold open and the next shut (item 3564): the chevron of each fold
        /// sits inside its row, turning as the fold opens.
        case skillsElsewhereOpen = "settings-skills-elsewhere-open"
        case speed = "settings-speed"
        case licences = "settings-licences"
        case system = "settings-system"
        case stopped = "settings-stopped"
        case offline = "settings-offline"
        case keyRefused = "settings-key-refused"
        /// Connecting at first, then the Mac refuses the key (`AppModel.showSettingsFixture`): a pair link opened
        /// meanwhile waits for the refusal (item 2187).
        case keyRefusedLate = "settings-key-refused-late"
        case maintenance = "settings-maintenance"
        case connectApps = "settings-connect-apps"
        case connectAppsDetail = "settings-connect-apps-detail"
        /// GitHub's detail in Connect apps, with its read-only switch (item 2113).
        case connectAppsGitHub = "settings-connect-apps-github"
        /// The key sheet of GitHub, disconnected, and of Gmail with Google's steps (item 4010).
        case connectAppsGitHubKey = "settings-connect-apps-github-key"
        case connectAppsGmailKey = "settings-connect-apps-gmail-key"
        /// Gmail's detail while Google lacks the address the sign-in comes back to (item 4135).
        case connectAppsGmailAddress = "settings-connect-apps-gmail-address"
        case connectAppsOffline = "settings-connect-apps-offline"
        /// Connect apps with a plugin's server that waits for the owner's approval (item 3735).
        case connectAppsWaiting = "settings-connect-apps-waiting"
        /// Usage on a Mac that never answers: the page's loading state, measured to stand centred (item 1904).
        case loading = "settings-loading"
        case pairing = "pairing"
        case pairingLink = "pairing-link"

        static let host: DaemonHost = DaemonHost(name: "macbook-air.tail0a1b2.ts.net", origin: URL(string: "https://macbook-air.tail0a1b2.ts.net")!)

        /// What the fixture daemon does with every request.
        var behaviour: FixtureBehaviour {
            switch self {
            case .offline, .connectAppsOffline: .unreachable
            case .keyRefused, .keyRefusedLate: .keyRefused
            case .stopped: .stopped
            case .loading: .silent
            case .plugins, .pluginsInstalled, .pluginsPage: .pluginGallery
            case .activityPartial: .activityPartial
            case .connectionDoctor: .doctorFailures
            case .scheduleWritePending: .scheduleWritePending
            case .scheduleWriteRefused: .scheduleWriteRefused
            case .scheduleDefaultsReadFailure: .scheduleDefaultsReadFailure
            case .agentsOrdersReadFailure: .ordersReadFailure
            case .agentsOrdersWriteFailure: .ordersWriteFailure
            default: .normal
            }
        }

        /// The page the scene opens in Settings' stack.
        var page: SettingsPage? {
            switch self {
            case .root, .search, .stopped, .activityPartial: nil
            case .access, .vaultMany: .access
            case .connection, .connectionDoctor, .diagnosis, .offline, .keyRefused, .keyRefusedLate: .mac
            case .notifications: .notifications
            case .profile: .profile
            case .general, .startScreen: .general
            case .appearance: .appearance
            case .chat, .chatReactions: .chat
            case .voice: .voice
            case .schedules, .scheduleEdit, .scheduleNew, .scheduleDefaultsReadFailure, .scheduleWritePending, .scheduleWriteRefused: .schedules
            case .rules, .rulesSaved: .rules
            case .memory, .memoryWaiting: .memory
            case .memoryYes: .memoryWaiting
            case .memoryAbout: .memoryAbout
            case .memoryTrash: .memoryTrash
            case .vault, .vaultEmpty, .vaultKeys: .vault
            case .saved, .savedWriteFailure: .saved
            case .agents, .agentsOrdersReadFailure, .agentsOrdersWriteFailure: .agents
            case .keys: .keys
            case .key: .key("OPENROUTER_API_KEY")
            case .channels: .channels
            case .webSearch: .webSearch
            case .browser: .browser
            case .plugins, .pluginsInstalled, .pluginsPage: .plugins
            case .skillsElsewhere, .skillsElsewhereOpen: .skillsElsewhere
            case .speed: .speed
            case .licences: .licences
            case .system: .system
            case .maintenance: .maintenance
            case .loading: .usage
            case .pairing, .pairingLink, .connectApps, .connectAppsDetail, .connectAppsGitHub, .connectAppsGitHubKey, .connectAppsGmailKey, .connectAppsGmailAddress, .connectAppsOffline,
                .connectAppsWaiting: nil
            }
        }

        /// Whether the scene opens Connect apps (item 1862), and on which service.
        var connectAppsOpening: ConnectAppsOpening {
            switch self {
            case .connectApps, .connectAppsOffline, .connectAppsWaiting: .list
            case .connectAppsDetail: .detail("notion")
            case .connectAppsGitHub: .detail("github")
            case .connectAppsGitHubKey: .key("github")
            case .connectAppsGmailKey: .key("gmail")
            case .connectAppsGmailAddress: .detail("gmail")
            default: .closed
            }
        }

        var start: SettingsStart {
            SettingsStart(path: self == .pluginsPage ? [.plugins, .plugin("reports")] : page.map { [$0] } ?? [],
                          query: self == .search ? "approvals" : "",
                          editsFirstSchedule: self == .scheduleEdit || self == .scheduleDefaultsReadFailure,
                          createsSchedule: self == .scheduleNew, opensChatAtReactions: self == .chatReactions,
                          connectApps: connectAppsOpening,
                          opensSkillFold: self == .skillsElsewhereOpen, showsInstalledPlugins: self == .pluginsInstalled)
        }

        func api() -> DaemonAPI {
            let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
            configuration.protocolClasses = [FixtureDaemonProtocol.self]
            FixtureDaemonProtocol.behaviour = behaviour
            if self == .plugins || self == .pluginsInstalled || self == .pluginsPage { FixtureDaemonProtocol.galleryNotesInstalled.withLock { $0 = false } }
            if self == .activityPartial { FixtureDaemonProtocol.readActivityParts.withLock { $0.removeAll() } }
            FixtureDaemonProtocol.ownerLines.withLock { $0 = (["I answer mail in the morning."], 0) }
            FixtureDaemonProtocol.firstDoctorRead.withLock { $0 = true }
            FixtureDaemonProtocol.webResearchOn = true
            FixtureDaemonProtocol.pluginServerWaits = self == .connectAppsWaiting
            FixtureDaemonProtocol.githubDisconnected = self == .connectAppsGitHubKey
            FixtureDaemonProtocol.gmailLacksAddress = self == .connectAppsGmailAddress
            FixtureDaemonProtocol.scoutApprovals = "ask"
            FixtureDaemonProtocol.scoutEffort = "high"
            FixtureDaemonProtocol.scoutTools = ["message_agent", "read_file", "web_fetch", "old_action"]
            DecisionsFixture.seed(scene: self)
            SavedFixture.seed(failOnce: self == .savedWriteFailure)
            VaultFixture.seed(count: self == .vaultMany ? 200 : self == .vaultEmpty || self == .vaultKeys ? 0 : 3, keys: self == .vaultEmpty ? 0 : 2)
            let session: URLSession = URLSession(configuration: configuration)
            return DaemonAPI(host: Self.host, key: "phone.0123456789ab." + String(repeating: "A", count: 43), session: session, streamSession: session)
        }

        var transport: Transport {
            switch self {
            case .offline, .connectAppsOffline: .offline
            case .keyRefused: .keyRefused
            case .keyRefusedLate: .connecting
            default: .up
            }
        }
    }

    enum FixtureBehaviour: Sendable {
        case normal
        case pluginGallery
        case unreachable
        case keyRefused
        case stopped
        case doctorFailures
        case scheduleDefaultsReadFailure
        case scheduleWritePending
        case scheduleWriteRefused
        case activityPartial
        case ordersReadFailure
        case ordersWriteFailure
        /// A read of a page never ends: its answer trickles a space every two seconds, so it never times out either (the
        /// health and proof checks are answered).
        case silent
    }

    /// Serves the fixture daemon. Every answer is the JSON the daemon's routes give (`server/views.py`).
    /// Fixture only (previews and UI tests, never a live daemon): the statics below are set by the launching test
    /// and read whole by `startLoading`, which is what `@unchecked` covers here.
    final class FixtureDaemonProtocol: URLProtocol, @unchecked Sendable {
        nonisolated(unsafe) static var behaviour: FixtureBehaviour = .normal
        static let ownerLines = Mutex((lines: ["I answer mail in the morning."], writes: 0))
        static let firstDoctorRead = Mutex(true)
        static let readActivityParts = Mutex<Set<String>>([])
        static let galleryNotesInstalled = Mutex(false)
        static let beforeNextGalleryReply = Mutex<(@Sendable () -> Void)?>(nil)
        private static let deferredRestart = OSAllocatedUnfairLock(initialState: false)
        /// What the phone changed in the scheduled tasks: the page reads the list and the offers again after a change
        /// (item 3995), so the fixture's Mac keeps what it was told, as the daemon does.
        private static let scheduleChanges = Mutex((offerAnswered: false, plantsMade: false))
        /// Whether the note about the owner saved from a page was said to be right (item 2297).
        nonisolated(unsafe) static var aboutChecked: Bool = false
        /// Whether Start fresh left the team Desk's main chat (item 2650).
        nonisolated(unsafe) static var deskFresh: Bool = false
        /// Scout's approvals and effort as its page last picked them (item 3613); reset with each scene.
        nonisolated(unsafe) static var scoutApprovals: String? = "ask"
        nonisolated(unsafe) static var scoutEffort: String? = "high"
        /// Scout's named actions as its actions page last saved them (item 3628): at the scene's start every offered
        /// action and a name no longer offered beside them; reset with each scene. Empty is every action.
        nonisolated(unsafe) static var scoutTools: [String] = ["message_agent", "read_file", "web_fetch", "old_action"]
        /// Whether Dot's built-in web research server is switched on in Connect apps (item 3397).
        nonisolated(unsafe) static var webResearchOn: Bool = true
        /// Whether a plugin's server waits for the owner's approval in the listing (item 3735).
        nonisolated(unsafe) static var pluginServerWaits: Bool = false
        /// Whether GitHub's connected app is not there, as after its Disconnect (item 4010).
        nonisolated(unsafe) static var githubDisconnected: Bool = false
        /// Whether Gmail's sign-in waits on Google's page with the owner's client lacking its return address (item 4135).
        nonisolated(unsafe) static var gmailLacksAddress: Bool = false
        /// Developer mode as the fixture's Mac keeps it (item 3020): the phone's copy as the test launched it
        /// (`-developerMode YES`), then what a switch in Settings › General sent.
        nonisolated(unsafe) static var developerMode: Bool = UserDefaults.standard.bool(forKey: PrefKey.developerMode)
        /// A task's first line on the fixture's Mac (item 4411), then what the switch in Settings › Chat sent.
        nonisolated(unsafe) static var firstWords: Bool = true
        private static let reactionsLock = NSLock()
        nonisolated(unsafe) private static var reactions: ReactionsConfig?
        /// `[memory] embed_enabled` as the fixture's Mac keeps it (item 3398).
        nonisolated(unsafe) static var memoryEmbeddings: Bool = true

        private static let grantLock = NSLock()
        nonisolated(unsafe) private static var checkedGrants = false

        /// The first read finds one missing grant; a later GET sees the owner's change on the Mac.
        private static func permissions() -> String {
            let checked = grantLock.withLock {
                defer { checkedGrants = true }
                return checkedGrants
            }
            let panes = checked ? "[]" : #"["accessibility"]"#
            return #"""
            {"program":"/Applications/Dot.app","accessibility":true,"input_events":\#(checked),"screen_recording":true,
             "panes":\#(panes),"titles":{"accessibility":"Accessibility","screen_recording":"Screen & System Audio Recording",
             "input_monitoring":"Input Monitoring","automation":"Automation","full_disk_access":"Full Disk Access"},"service":true,"service_problem":null}
            """#
        }

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        /// The `silent` behaviour's keep-alive: a space every two seconds, so the request never times out and never ends.
        private var trickle: DispatchSourceTimer?

        override func stopLoading() {
            trickle?.cancel()
            trickle = nil
        }

        override func startLoading() {
            let path: String = request.url?.path() ?? ""
            let method: String = request.httpMethod ?? "GET"
            let behaviour: FixtureBehaviour = Self.behaviour
            if behaviour == .unreachable {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotFindHost))
                return
            }
            let scheduleWrite = (method == "POST" && path == "/api/schedules") || (method == "PATCH" && path == "/api/schedules/sch_brief")
            if scheduleWrite && behaviour == .scheduleWriteRefused {
                send(code: 422, body: #"{"message":"The schedule was not saved.","context":{}}"#)
                return
            }
            if (behaviour == .silent && path != "/api/health" && path != "/api/proof") || (scheduleWrite && behaviour == .scheduleWritePending) {
                let response: HTTPURLResponse = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!
                client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
                let timer: DispatchSourceTimer = DispatchSource.makeTimerSource(queue: .global())
                timer.schedule(deadline: .now() + 2, repeating: 2)
                timer.setEventHandler { [weak self] in
                    guard let self else { return }
                    self.client?.urlProtocol(self, didLoad: Data(" ".utf8))
                }
                timer.resume()
                trickle = timer
                return
            }
            let reactions: (Int, String)? = path == "/api/reactions/settings" && behaviour != .keyRefused && ["GET", "POST"].contains(method)
                ? reactionSettings(write: method == "POST", defaults: answer(method: "GET", path: path, behaviour: behaviour).1) : nil
            let (code, body): (Int, String) = reactions ?? answer(method: method, path: path, behaviour: behaviour)
            send(code: code, body: body)
        }

        private func send(code: Int, body: String) {
            let response: HTTPURLResponse = HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }

        private let storedRule: String = #"{"id":"rule_example","enabled":true,"behavior":"ask","tool_glob":"shell","match_regex":"rm","description":"Ask before deleting a file.","never_decided_by":null}"#

        /// The body the request sent: a `URLProtocol` is handed it as a stream.
        private func sentBody() -> Data? {
            if let body: Data = request.httpBody { return body }
            guard let stream: InputStream = request.httpBodyStream else { return nil }
            stream.open()
            defer { stream.close() }
            var data: Data = Data()
            var buffer: [UInt8] = [UInt8](repeating: 0, count: 4096)
            while stream.hasBytesAvailable {
                let count: Int = stream.read(&buffer, maxLength: buffer.count)
                if count <= 0 { break }
                data.append(buffer, count: count)
            }
            return data
        }

        private func reactionSettings(write: Bool, defaults: String) -> (Int, String)? {
            let fields: [String: JSONValue] = (try? JSONDecoder().decode([String: JSONValue].self, from: sentBody() ?? Data())) ?? [:]
            return Self.reactionsLock.withLock {
                if write {
                    guard let current = Self.reactions ?? (try? JSONDecoder().decode(ReactionsConfig.self, from: Data(defaults.utf8))) else { return (500, "{}") }
                    if fields["key"]?.string == "follow_ups", let enabled: Bool = fields["value"]?.bool {
                        Self.reactions = current.with(followUps: enabled)
                    } else if let key = fields["key"]?.string.flatMap(ReactionSettingsKey.init(rawValue:)),
                        let choice = fields["value"]?.string.flatMap(ReactionAfterRun.init(rawValue:))
                    {
                        Self.reactions = current.with(key, after: choice)
                    } else { return (422, #"{"message":"Invalid reaction setting"}"#) }
                }
                guard let saved = Self.reactions else { return nil }
                guard let bytes = try? JSONEncoder().encode(saved) else { return (500, "{}") }
                return (200, String(decoding: bytes, as: UTF8.self))
            }
        }

        private static let fullDoctorFinished = OSAllocatedUnfairLock(initialState: false)

        private static func gallery(notesInstalled: Bool) -> String {
            #"""
            {"plugins":[
             {"id":"reports","name":"Reports","does":"Writes reports","publisher":"Dot","official":true,"category":"product","skills":["write-reports","weekly-summary"],"licence":"MIT","featured":true,"stars":1280,"added":"2026-11-20","logo":null,"homepage":"https://github.com/dot/reports/tree/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","repository":"dot/reports","commit":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","installed_commit":"dddddddddddddddddddddddddddddddddddddddd","state":"outdated","revertible":true},
             {"id":"notes","name":"Notes","does":"Organizes notes","publisher":"Team Notes","category":"writing","featured":true,"stars":640,"added":"2026-12-01","repository":"team/notes","commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
              "state":"\#(notesInstalled ? "installed" : "available")","revertible":false},
             {"id":"internal-comms","name":"Team updates","does":"Drafts a newsletter","category":"writing","state":"available","revertible":false},
             {"id":"superpowers","name":"Project tools","does":"Plans work","category":"development","state":"available","revertible":false},
             {"id":"calendar","name":"Calendar","does":"Reads your week","publisher":"Dot","category":"data","featured":false,"stars":210,"added":"2026-12-10","repository":"dot/calendar","commit":"cccccccccccccccccccccccccccccccccccccccc","state":"available","revertible":false}
            ],"others":[
             {"name":"Local tools","description":"Your own scripts","servers":1,"own":true},
             {"name":"Design kit","description":"From your Mac's config","servers":0,"own":false}
            ]}
            """#
        }

        private struct LineUpdate: Decodable { let lines: [String] }

        private func ownerLineReply(method: String, now: Double) -> (Int, String) {
            if method == "PUT" {
                Self.ownerLines.withLock { $0.writes += 1 }
                guard let body = sentBody(), let update = try? JSONDecoder().decode(LineUpdate.self, from: body) else {
                    return (422, #"{"message":"The request must include lines.","context":{}}"#)
                }
                Self.ownerLines.withLock { $0.lines = update.lines }
            }
            let section = OwnerSection(ownerLines: Self.ownerLines.withLock { $0.lines }, updatedAt: now)
            guard let body = try? JSONEncoder().encode(section) else { return (500, "{}") }
            return (200, String(decoding: body, as: UTF8.self))
        }

        private func answer(method: String, path: String, behaviour: FixtureBehaviour) -> (Int, String) {
            if path == "/api/health" { return (200, #"{"ok":true,"version":"0.2.0","notifications":"ok","awake":"holding"}"#) }
            if path == "/api/proof" {
                let nonce: String = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "nonce" }?.value ?? ""
                return (200, #"{"proof":"\#(expectedProof(key: "phone.0123456789ab." + String(repeating: "A", count: 43), nonce: nonce))"}"#)
            }
            if behaviour == .keyRefused { return (401, #"{"message":"a valid bearer token is required","context":{}}"#) }
            let now: Double = Date().timeIntervalSince1970
            if behaviour == .activityPartial, method == "GET" {
                switch path {
                case "/api/activity": return (200, #"{"waiting":[],"working":[],"ended_delegated":[],"recent":[],"due":[],"generated_at":1}"#)
                case "/api/brief":
                    return (200, #"{"enabled":false,"time":"08:00","days":"every","custom":false,"lines":[],"zone":"UTC","last_status":"","accounts":0}"#)
                case "/api/plugin-scout": return (200, #"{"proposals":[]}"#)
                case "/api/drafts", "/api/watchers":
                    if Self.readActivityParts.withLock({ $0.insert(path).inserted }) {
                        return (503, #"{"message":"Section unavailable","context":{}}"#)
                    }
                    return (200, "[]")
                default: break
                }
            }
            if let decided: (Int, String) = DecisionsFixture.answer(method: method, path: path, body: sentBody) { return decided }
            switch (method, path) {
            case ("GET", "/api/status"):
                if behaviour == .scheduleDefaultsReadFailure { return (503, #"{"message":"Could not read the schedule defaults.","context":{}}"#) }
                return (200, status(engaged: behaviour == .stopped))
            case ("GET", "/api/failsafe"): return (200, #"{"engaged":\#(behaviour == .stopped),"cancelled_runs":[]}"#)
            case ("DELETE", "/api/failsafe"): return (200, #"{"engaged":false,"cancelled_runs":[]}"#)
            case ("POST", "/api/queue/q1/steer"), ("POST", "/api/queue/q2/steer"):
                return (409, #"{"message":"no run works on the chat to steer"}"#)
            case ("GET", "/api/assistant"), ("PUT", "/api/assistant"):
                if method == "PUT", let body = sentBody(), let change = try? JSONDecoder().decode(DeveloperModeChange.self, from: body) {
                    Self.developerMode = change.developerMode
                }
                if method == "PUT", let body = sentBody(), let change = try? JSONDecoder().decode(FirstWordsChange.self, from: body) {
                    Self.firstWords = change.firstWords
                }
                return (200, #"{"name":"Dot","owner":"Şenol","mac_name":"MacBook Air","introduced":true,"developer_mode":\#(Self.developerMode),"first_words":\#(Self.firstWords)}"#)
            case ("GET", "/api/repair"), ("POST", "/api/repair/look"):
                let lookedAt = method == "POST" ? "1700000002.5" : "null"
                return (200, #"{"time":"off","least_seen":3,"looked_at":\#(lookedAt),"problems":[{"id":"prb_open","kind":"daemon","title":"Dot paused","evidence":["Synthetic log entry"],"count":3,"first_at":1700000000.5,"last_at":1700000001.5,"open":true,"note":""},{"id":"prb_settled","kind":"stall","title":"Earlier pause","evidence":[],"count":1,"first_at":1700000000.5,"last_at":1700000000.5,"open":false,"note":"No longer seen."}]}"#)
            case ("GET", "/api/phone"):
                return (
                    200,
                    #"{"addresses":["https://macbook-air.tail0a1b2.ts.net/"],"tailnet":{"installed":true,"running":true,"name":"macbook-air.tail0a1b2.ts.net","served":true,"reached":true,"written":true,"problem":null},"keep_awake":true}"#
                )
            case ("GET", "/api/payments/keys"):
                return (200, #"{"phones":[],"pending":[],"passkeys":[{"id":"test-passkey","label":"The confirmed test passkey","origin":"https://macbook-air.tail0a1b2.ts.net","created_at":1795990000,"confirmed_by":"0123456789ab"}]}"#)
            case ("GET", "/api/phone/push-settings"), ("PUT", "/api/phone/push-settings"):
                return (200, #"{"needs_you":true,"ready":true,"done":false}"#)
            case ("GET", "/api/models"): return (200, models)
            case ("GET", "/api/policy/free"): return (200, #"{"free":false}"#)
            case ("GET", "/api/policy/sites"): return (200, #"[{"site":"linkedin.com","since":1700000000.0}]"#)
            case ("DELETE", "/api/policy/sites/linkedin.com"): return (200, "[]")
            case ("GET", "/api/policy/yeses"):
                return (200, #"[{"id":"apr_yes","chat":"LinkedIn Agent","summary":"click 'Connect'","site":"www.linkedin.com","since":1700000000.0},{"id":"apr_mail","chat":"Press mails","summary":"Run: ./send.sh in ~/press","site":null,"since":1690000000.0}]"#)
            case ("DELETE", "/api/policy/yeses/apr_yes"), ("DELETE", "/api/policy/yeses/apr_mail"): return (200, "[]")
            case ("GET", "/api/shell/sandbox"): return (200, #"{"sandbox":false}"#)
            case ("PUT", "/api/shell/sandbox"): return (200, #"{"sandbox":true}"#)
            case ("GET", "/api/judge"): return (200, #"{"provider":"none","key_name":"GOOGLE_API_KEY","key_set":true}"#)
            case ("PUT", "/api/judge"):
                // The write answers with what it kept, as the daemon's does: on is `gemini`, off is `none`.
                let fields: [String: JSONValue] = (try? JSONDecoder().decode([String: JSONValue].self, from: sentBody() ?? Data())) ?? [:]
                return (200, #"{"provider":"\#(fields["provider"]?.string ?? "none")","key_name":"GOOGLE_API_KEY","key_set":true}"#)
            case ("POST", "/api/attachments/secret"): return (201, #"{"id":"att_1_ab"}"#)
            case ("GET", "/api/channels"), ("POST", "/api/channels/imessage/poll"):
                return (200, #"{"imessage":{"on":true,"handles":["+358401234567"],"problem":null,"chat_run_id":null},"progress":true}"#)
            case ("POST", "/api/channels/progress"):
                return (200, #"{"imessage":{"on":true,"handles":["+358401234567"],"problem":null,"chat_run_id":null},"progress":false}"#)
            case ("POST", "/api/phone/awake"):
                return (
                    200,
                    #"{"addresses":["https://macbook-air.tail0a1b2.ts.net/"],"tailnet":{"installed":true,"running":true,"name":"macbook-air.tail0a1b2.ts.net","served":true,"reached":true,"written":true,"problem":null},"keep_awake":false}"#
                )
            case ("GET", "/api/web/search"): return (200, webSearch(["web_research", "brave_api"]))
            case ("PUT", "/api/web/search/exa-free"): return (200, webSearch(["web_research", "brave_api"]).replacingOccurrences(of: #""exa_free":false"#, with: #""exa_free":true"#))
            case ("PUT", "/api/web/search/order"): return (200, webSearch(["brave_api", "web_research"]))
            case ("POST", "/api/web/search/keys/brave_api"), ("DELETE", "/api/web/search/keys/brave_api"): return (200, webSearch(["web_research", "brave_api"]))
            case ("POST", let route) where route.hasPrefix("/api/web/search/try/"):
                return (200, #"{"engine":"web_research","ok":true,"seconds":1.4,"titles":["Dot — an agent for your Mac","Dot on GitHub"],"error":null}"#)
            case ("GET", "/api/memories/owner"), ("PUT", "/api/memories/owner"):
                return ownerLineReply(method: method, now: now)
            case ("GET", "/api/memories/embeddings"), ("PUT", "/api/memories/embeddings"):
                if method == "PUT", let body = sentBody(),
                    let object = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
                    let on = object["embed_enabled"] as? Bool
                {
                    Self.memoryEmbeddings = on
                }
                return (200, #"{"embed_enabled":\#(Self.memoryEmbeddings),"active":true,"restart_needed":\#(!Self.memoryEmbeddings)}"#)
            case ("GET", "/api/skills/learned"): return (200, learnedSkills(shared: false, resting: true))
            case ("PUT", "/api/skills/learned/learned-invoices"): return (200, learnedSkills(shared: true, resting: true))
            case ("POST", "/api/skills/learned/learned-flights/wake"): return (200, learnedSkills(shared: false, resting: false))
            case ("DELETE", let route) where route.hasPrefix("/api/skills/learned/"): return (200, #"{"items":[],"rest_days":60}"#)
            case ("GET", let route) where route.hasSuffix("/offered"):
                return (200, #"{"server":"notion","tools":[{"name":"search","description":"Searches the pages of the workspace"},{"name":"fetch","description":"Reads one page"},{"name":"create_page","description":"Writes a new page"}],"allow":["search","fetch"]}"#)
            case ("PUT", "/api/mcp/servers/notion/allow"):
                return (200, #"{"name":"notion","origin":"connected","address":"https://mcp.notion.com/mcp","service":"notion","state":"ready","tools":["search"],"error":null,"link":null,"signs_in":true,"mark":null,"picks_tools":true,"plugin":null}"#)
            case ("GET", "/api/skills/elsewhere"): return (200, elsewhere(added: false))
            case ("PUT", "/api/skills/elsewhere"): return (200, elsewhere(added: true))
            case ("GET", "/api/diagnostics/speed"):
                return (
                    200,
                    #"{"window":"24h","since":\#(now - 86400),"until":\#(now),"runs":14,"rows":[{"stage":"model","name":"claude_code:sonnet · step","n":212,"p50":4.2,"p95":11.8,"p99":19.0,"max":31.5,"over_3s":140},{"stage":"tool","name":"shell","n":88,"p50":0.4,"p95":2.1,"p99":6.0,"max":9.8,"over_3s":3}]}"#
                )
            case ("GET", "/api/diagnostics/daily"):
                return (200, dailyFixture(now: now))
            case ("GET", "/api/licences"):
                return (
                    200,
                    #"{"packages":[{"name":"fastapi","version":"0.121.0","licence":"MIT","url":"https://fastapi.tiangolo.com"}],"bundled":[],"tools":[{"name":"Google Chrome","does":"Dot's browser","where":"/Applications/Google Chrome.app","licence":"Proprietary","url":"https://www.google.com/chrome/"}]}"#
                )
            case ("POST", "/api/plugin-gallery/notes") where behaviour == .pluginGallery:
                let wasInstalled = Self.galleryNotesInstalled.withLock { installed in
                    let previous = installed
                    installed = true
                    return previous
                }
                if wasInstalled { return (409, #"{"message":"Dot already has a plugin named notes","context":{}}"#) }
                return (200, Self.gallery(notesInstalled: true))
            case ("GET", "/api/plugin-gallery") where behaviour == .pluginGallery:
                let beforeReply = Self.beforeNextGalleryReply.withLock { callback in
                    defer { callback = nil }
                    return callback
                }
                beforeReply?()
                return (200, Self.gallery(notesInstalled: Self.galleryNotesInstalled.withLock { $0 }))
            case ("GET", "/api/plugin-gallery"):
                return (200, #"{"plugins":[{"id":"reports","name":"Reports","does":"Writes reports","state":"updated","revertible":true}],"others":[]}"#)
            case ("GET", "/api/rules"): return (200, "[\(storedRule)]")
            case ("GET", "/api/rules/usage"):
                return (200, #"{"rules":[{"rule_id":"rule_example","decides":2}],"partial":false,"problem":null}"#)
            case ("POST", "/api/rules/draft"):
                return (200, #"{"behavior":"ask","tool_glob":"shell","match_regex":"rm","description":"Ask before deleting a file."}"#)
            case ("POST", "/api/rules/preview"):
                return (200, #"{"scanned":10,"fits":3,"would_decide":2,"partial":false,"problem":null}"#)
            case ("POST", "/api/rules"): return (201, storedRule)
            case ("GET", "/api/memories"): return (200, memories(now: now))
            // Access (item 2623): a row of each kind of state the Mac words; the iPhone's rows are read from iOS.
            case ("GET", "/api/access"):
                return (
                    200,
                    #"{"rows":[{"id":"plugins","state":"added","count":25,"mode":null},{"id":"memory","state":"notes","count":42,"mode":null},{"id":"asks","state":"mode","count":null,"mode":"ask"},{"id":"mail","state":"on_mac","count":null,"mode":null},{"id":"calendar","state":"connected","count":null,"mode":null},{"id":"contacts","state":"connect","count":null,"mode":null},{"id":"passwords","state":"items","count":3,"mode":null},{"id":"devices","state":"added","count":1,"mode":null},{"id":"browser","state":"own_chrome","count":null,"mode":null},{"id":"location","state":"while_open","count":null,"mode":null}],"to_check":1,"phone":{"name":"iPhone","at":\#(now - 120),"stale":false}}"#
                )
            case ("PUT", "/api/phone/access"): return (204, "")
            case ("GET", "/api/memories/about-you"): return (200, aboutYou(now: now))
            case ("POST", "/api/memories/mem_about/vouch"):
                Self.aboutChecked = true
                return (200, #"{"id":"mem_about","content":"Şenol studies software engineering at the University of Oulu.","tags":["owner"],"created_at":\#(now - 86400),"updated_at":\#(now),"source_run":"run_about","agent_id":null,"used_count":0,"last_used_at":null,"expires_at":null,"replaced_by":null,"tainted":false,"merged_into":null,"merged_from":[],"pinned_at":null,"rested_at":null,"edited_by":"owner","proposed":null,"kind":"profile"}"#)
            case ("GET", "/api/memories/trash"): return (200, trash(now: now))
            case ("GET", "/api/agents/ag_scout/deletion"):
                return (200, #"{"revision":"fixture","messages":[{"id":"q1","text":"Keep the first draft.","attachments":0},{"id":"q2","text":"Read the revised draft.","attachments":0}]}"#)
            case ("GET", "/api/agents"): return (200, agents(now: now))
            // The home search's finds for the `n2-search-finds` scene (item 3577): one message and one file of the fixture chat.
            case ("GET", "/api/threads/search"):
                return (200, #"[{"thread_id":"thr_fixture","seq":7,"kind":"m","ref":"user","snippet":"Book me the dentist for next week, [afternoons] if you can."}]"#)
            // The Library (items 4118 and 4149): media, a shown page and files over three days.
            case ("GET", "/api/library"):
                return (200, libraryJSON(now: now))
            // In-memory receipt for n2-task-files, only for the picture's own reference.
            case ("POST", "/api/threads/thr_lane_file/gallery/save"):
                guard let body = sentBody(),
                    let fields = try? JSONDecoder().decode([String: String].self, from: body),
                    fields == ["run_id": "run_lane_file", "source": "path", "source_ref": "made-a.png"]
                else { return (404, #"{"detail":"No matching fixture picture"}"#) }
                return (200, #"{"id":"saved_lane","thread_id":"thr_lane_file","title":"made-a.png","kind":"file","revision":1,"page_id":"","created_at":1,"updated_at":1}"#)
            // A chat's gallery (item 3781): one file the fixture chat's first run made.
            case ("GET", _) where path.hasPrefix("/api/threads/") && path.hasSuffix("/gallery"):
                return (
                    200,
                    #"{"items":[{"id":"gal_notes","kind":"file","name":"ci-notes.md","size":2048,"at":\#(now - 2900),"run_id":"run_a","message_id":"r:run_a","source":"path","source_ref":"~/Desktop/ci-notes.md","thumbnail_url":null,"download_url":null}],"next_before":null}"#
                )
            case ("GET", "/api/threads/search/files"):
                return (200, #"[{"thread_id":"thr_fixture","run_id":"run_a","kind":"made","name":"ci-notes.md","path":"~/Desktop/ci-notes.md","attachment_id":null,"at":\#(now - 2900)}]"#)
            // Today's handoffs (item 3857), the newest without its answer yet.
            case ("GET", "/api/team"):
                return (
                    200,
                    #"{"messages":[{"run_id":"run_h1","parent_run_id":"run_lead","from_id":"dot","from_name":"Dot","to_id":"ag_scout","to_name":"Scout","message":"Find **three** cafés near the market square with a site of their own.","reply":"Three found, each with an address and a site.","status":"done","ts":\#(now - 5400),"finished_at":\#(now - 5100)},{"run_id":"run_h2","parent_run_id":"run_lead","from_id":"ag_scout","from_name":"Scout","to_id":"ag_writer","to_name":"Writer","message":"Draft a short mail to the first café.","reply":null,"status":"running","ts":\#(now - 300),"finished_at":null}]}"#
                )
            // A group chat (item 2285): the team Desk, Scout and Writer.
            case ("GET", "/api/teams"):
                return (
                    200,
                    #"[{"record":{"id":"team_desk","name":"Desk","purpose":"","hidden_at":\#(Self.hiddenAt(now: now))},"members":[{"id":"ag_scout","name":"Scout","look":null},{"id":"ag_writer","name":"Writer","look":null}],"home":\#(Self.deskFresh ? "null" : deskChat("thr_desk1", "Leads in Oulu", "Twelve leads, three checked.", now - 1800))}]"#
                )
            // The group chat's profile (item 2289): Desk's bots, two of its chats, the work of its bots and one routine;
            // its main chat the newer one until Start fresh (item 2650).
            case ("GET", "/api/teams/team_desk"):
                let main: String = deskChat("thr_desk1", "Leads in Oulu", "Twelve leads, three checked.", now - 1800)
                return (
                    200,
                    #"{"record":{"id":"team_desk","name":"Desk","purpose":"Finds leads and writes to them","agents":["ag_scout","ag_writer"],"created_at":\#(now - 864000),"ready_team":null},"members":[\#(agent("ag_scout", "Scout", "Finds leads and checks them", now: now, effort: nil, approvals: nil, tools: Self.scoutTools)),\#(agent("ag_writer", "Writer", "Drafts the mails", now: now, effort: nil, approvals: nil, tools: []))],"chats":[\#(main),\#(deskChat("thr_desk2", "Mail to the café", "The draft is ready.", now - 90000))],"home":\#(Self.deskFresh ? "null" : main)}"#
                )
            case ("POST", "/api/teams/team_desk/fresh"):
                let left: String = Self.deskFresh ? "null" : #""thr_desk1""#
                Self.deskFresh = true
                return (200, #"{"team_id":"team_desk","left":\#(left)}"#)
            case ("POST", "/api/work-orders/wo_1/answer") where behaviour == .ordersWriteFailure:
                return (422, #"{"message":"This work order is no longer waiting for you.","context":{}}"#)
            case ("GET", "/api/work-orders"):
                if behaviour == .ordersReadFailure {
                    return (503, #"{"message":"The work orders could not be read.","context":{}}"#)
                }
                let status: String = behaviour == .ordersWriteFailure ? "escalated" : "assigned"
                return (
                    200,
                    #"[{"order":{"id":"wo_1","agent_id":"ag_scout","title":"Check the twelve leads","brief":"Check each lead's site.","acceptance":"A line per lead.","objective_id":"obj_1","status":"\#(status)","attempts":0,"run_ids":[],"run_id":"run_lead","thread_id":"thr_desk1","lead_run_id":"run_lead","due_at":null,"tainted":false,"note":"","created_at":\#(now - 3600),"updated_at":\#(now - 3600)},"agent_name":"Scout","objective_title":"Ten clients in Oulu"}]"#
                )
            case ("GET", "/api/objectives"):
                return (
                    200,
                    #"[{"id":"obj_1","title":"Ten clients in Oulu","why":"The pipeline needs them.","measure":"Ten signed.","status":"active","notes":[],"tainted":false,"created_at":\#(now - 864000),"updated_at":\#(now - 3600),"workflow":{"sources":"","rules":"","evidence":"","exceptions":"","next_step":"","record":"","next_step_tainted":false}}]"#
                )
            case ("GET", "/api/runs/run_lead"):
                return (200, #"{"run":{"id":"run_lead","thread_id":"thr_desk1","parent_run_id":null,"goal":"Check leads","mode":"task","model":"fixture","status":"done","created_at":1,"result":"Three checked.","source":"ui"}}"#)
            case ("GET", "/api/tools"):
                return (200, #"["message_agent","read_file","web_fetch"]"#)
            case ("GET", _) where path.hasPrefix("/api/agents/"):
                return (200, #"{"record":\#(agent("ag_scout", "Scout", "Finds leads and checks them", now: now, effort: Self.scoutEffort, approvals: Self.scoutApprovals, tools: Self.scoutTools)),"runs":[],"messages":[],"learned":{"skills":[]},"usage":null,"work":null,"home":\#(fixtureChat("thr_scout", "Leads in Oulu", "Twelve leads, three checked.", now - 1800, actor: "ag_scout"))}"#)
            case ("PUT", _) where path.hasPrefix("/api/agents/"):
                // A bot page pick kept (item 3613): the record back with the fields the page sent.
                let fields: [String: Any] = (sentBody().flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }) ?? [:]
                Self.scoutApprovals = fields["approvals"] as? String
                Self.scoutEffort = fields["effort"] as? String
                // No tools field is every action (item 3628); the named ones stand as sent.
                Self.scoutTools = fields["tools"] as? [String] ?? []
                let record: [String: Any] = [
                    "id": "ag_scout", "name": fields["name"] ?? "Scout", "role": fields["role"] ?? "",
                    "instructions": fields["instructions"] ?? "", "effort": fields["effort"] ?? NSNull(),
                    "approvals": fields["approvals"] ?? NSNull(), "tools": fields["tools"] ?? [],
                    "created_at": now - 864000, "updated_at": now, "look": fields["look"] ?? NSNull(),
                    "paused_at": NSNull(), "refuses": fields["refuses"] ?? "",
                ]
                let data: Data = (try? JSONSerialization.data(withJSONObject: record)) ?? Data()
                return (200, String(decoding: data, as: UTF8.self))
            case ("GET", "/api/usage"): return (200, usage(now: now))
            case ("GET", "/api/schedules"): return (200, schedules(now: now))
            case ("GET", "/api/schedules/results"): return (200, "[]")
            // The offer to run the client mail only when the inboxes changed (item 2362).
            case ("GET", "/api/schedule-offers"):
                if Self.scheduleChanges.withLock({ $0.offerAnswered }) { return (200, "[]") }
                return (200, #"[{"schedule_id":"sch_mail","name":"Client mail check","quiet":5,"looked":6,"sources":["mail"],"kind":"mail"}]"#)
            case ("POST", "/api/schedule-offers/sch_mail/watch"):
                Self.scheduleChanges.withLock { $0.offerAnswered = true }
                return (200, schedule("sch_mail", "Client mail check", "0 */2 * * *", true, now + 1800, now - 5400, "failed", 2, "Every 2 hours", now: now))
            case ("POST", "/api/schedule-offers/sch_mail/dismiss"):
                Self.scheduleChanges.withLock { $0.offerAnswered = true }
                return (204, "")
            case ("POST", "/api/schedules"):
                Self.scheduleChanges.withLock { $0.plantsMade = true }
                return (201, plants(now: now))
            case ("GET", let route) where route.hasPrefix("/api/schedules/") && route.hasSuffix("/firings"):
                let run: (String, String, Double, String) -> String = { id, status, at, result in
                    #"{"run":{"id":"\#(id)","thread_id":"thr_brief","goal":"Morning brief","mode":"task","model":"claude_code:sonnet","status":"\#(status)","created_at":\#(at),"finished_at":\#(at + 240),"result":"\#(result)","parent_run_id":null,"source":"schedule","effort":null},"chat_title":"Morning brief"}"#
                }
                return (200, "[" + run("run_f2", "done", now - 83160, "Three mails need you.\\nThe rest are filed.") + "," + run("run_f1", "failed", now - 169560, "") + "]")
            // History reads the schedule itself with its runs (item 4202): the list's row of that id.
            case ("GET", let route) where route.hasPrefix("/api/schedules/"):
                let id: String = String(route.dropFirst("/api/schedules/".count))
                let rows: [[String: Any]]? = (try? JSONSerialization.jsonObject(with: Data(schedules(now: now).utf8))) as? [[String: Any]]
                guard let row = rows?.first(where: { ($0["record"] as? [String: Any])?["id"] as? String == id }),
                    let data: Data = try? JSONSerialization.data(withJSONObject: row)
                else { return (404, #"{"detail":"Not Found"}"#) }
                return (200, String(decoding: data, as: UTF8.self))
            case ("GET", "/api/rules"): return (200, rules)
            case ("GET", "/api/memories/proposed"): return (200, proposed(now: now))
            case ("GET", "/api/memories/search"): return (200, "[]")
            case ("GET", "/api/plugins"): return (200, connectPlugins)
            case ("GET", "/api/connections"): return (200, connectConnections)
            case ("GET", "/api/mcp/servers"): return (200, connectServers)
            case ("GET", "/api/vault"):
                return (200, #"{"cli":"/opt/homebrew/bin/op","app":true,"connected":true,"vaults":[{"id":"v1","name":"Shared with Dot","logins":12}],"error":null}"#)
            case ("GET", "/api/accounts"):
                return (200, #"[{"id":"google","name":"Google","configured":true,"client_names":["Dot"],"accounts":[{"address":"senol@example.com","connected_at":\#(now - 86400)}]},{"id":"microsoft","name":"Microsoft","configured":false,"client_names":[],"accounts":[]}]"#)
            case ("POST", let route) where route.hasPrefix("/api/connections/"):
                return (200, #"{"id":"\#(route.split(separator: "/").last ?? "")","kind":"mac","name":"Mail","does":"x","state":"not_asked","step":"ask","waiting":true}"#)
            case ("DELETE", let route) where route.hasPrefix("/api/mcp/servers/"): return (200, connectServers)
            case ("PUT", "/api/mcp/servers/github/read-only"):
                return (200, #"{"name":"github","origin":"connected","address":"https://api.githubcopilot.com/mcp/","service":"github","state":"ready","tools":["get_me"],"error":null,"link":null,"signs_in":false,"mark":null,"picks_tools":true,"plugin":null,"owner_client":false,"read_only":true}"#)
            case ("PUT", "/api/mcp/servers/web-research/switch"):
                if let data = sentBody(), let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let on = json["on"] as? Bool {
                    Self.webResearchOn = on
                }
                return (200, connectServers)
            case ("GET", "/api/reactions/settings"):
                return (200, #"{"follow_ups":true,"follow_ups_per_hour":20,"hold_minutes":30,"good":"feedback","love":"feedback","wrong":"follow_up","again":"follow_up","explain":"follow_up","hold":"follow_up"}"#)
            case ("GET", "/api/desktop/permissions"): return (200, Self.permissions())
            case ("GET", "/api/system/service"):
                let waiting = Self.deferredRestart.withLock { $0 }
                return (200, #"""
                {"state":"running","installed":true,"running_as_service":true,"job_label":"dev.dotagent.dot",
                 "job_loaded":true,"last_exit":"0","watchdog_label":"dev.dotagent.watchdog","watchdog_loaded":true,
                 "watchdog_state":"running","restart_waiting":\#(waiting),"restart_state":null,"reason":null}
                """#)
            case ("GET", "/api/system/backups"):
                return (200, #"{"state":"ok","last_made_at":1797500000,"kept":1,"copies":[{"name":"dot-20261217-093320.sqlite3.gz","made_at":1797500000,"size":65536}],"recovery":"Restore the database on the Mac.","problem":null}"#)
            case ("GET", "/api/doctor"):
                if behaviour == .doctorFailures, Self.firstDoctorRead.withLock({ first in
                    defer { first = false }
                    return first
                }) {
                    return (200, #"[{"name":"Google Chrome","ok":true,"required":true,"detail":"Chrome is installed."},{"name":"backups","ok":false,"required":false,"detail":"No backup yet."},{"name":"main","ok":false,"required":true,"detail":"Main model key is missing."}]"#)
                }
                return (200, #"[{"name":"Google Chrome","ok":true,"required":true,"detail":"Chrome is installed."}]"#)
            case ("GET", "/api/system/restart/when-idle"), ("POST", "/api/system/restart/when-idle"):
                return Self.deferredRestart.withLock { waiting in
                    let already = method == "POST" && waiting
                    if method == "POST" { waiting = true }
                    return (200, #"{"waiting":\#(waiting),"already":\#(already),"message":"Fixture restart status"}"#)
                }
            case ("POST", "/api/system/restart"): return (200, #"{"restarting":true}"#)
            case ("GET", "/api/diagnostics/health"):
                return (200, #"{"read_at":\#(now),"started":14,"done":14,"failed":0,"tool_calls":88,"tool_errors":1,"schedule_failures":0,"skipping_schedules":0,"stalls":0,"stuck":0,"unclean_starts":0,"watchdog_restarts":0,"log_errors":0,"outliers":0,"worse_count":0}"#)
            case ("GET", "/api/diagnostics/logs"):
                return (200, #"{"folder":"/tmp/logs","files":[{"name":"dotx.log","bytes":48,"modified_at":1}]}"#)
            case ("GET", "/api/diagnostics/logs/dotx.log"):
                return (200, #"{"name":"dotx.log","lines":["Dot is ready","A routine finished"]}"#)
            case ("GET", "/api/browser"):
                return (200, #"{"mode":"own","enabled":true,"connected":true,"signing_in":false,"raise_window":false,"remote_input":false,"debug_port":0,"profile":"default","profiles":[{"name":"default","kind":"default"},{"name":"work","kind":"added"}],"look":{"fit_window":true,"viewport_width":1280,"viewport_height":720,"appearance":"system","zoom":100}}"#)
            // Opening the sign-in window (item 3646): the sheet casts the session; no picture follows in the
            // fixture, so the sheet stands on its toolbar, its keyboard button and its problem line.
            case ("POST", "/api/browser/sign-in"):
                return (200, #"{"mode":"own","enabled":true,"connected":true,"signing_in":true,"sign_in_session_id":"fixture","raise_window":false,"remote_input":false,"debug_port":0,"profile":"default","profiles":[{"name":"default","kind":"default"},{"name":"work","kind":"added"}],"look":{"fit_window":true,"viewport_width":1280,"viewport_height":720,"appearance":"system","zoom":100}}"#)
            case ("POST", "/api/doctor/full"), ("GET", "/api/doctor/full"):
                return Self.fullDoctorFinished.withLock { finished in
                    if method == "POST" { finished = true }
                    return (200, finished
                        ? #"{"state":"done","ran_at":22,"started_at":20,"checks":[{"name":"Browser","ok":true,"required":true,"detail":"A fresh browser started."}],"problem":null}"#
                        : #"{"state":"never","ran_at":null,"started_at":null,"checks":[],"problem":null}"#)
                }
            case ("GET", "/api/diagnostics/programs"):
                return (
                    200,
                    #"{"programs":[{"name":"Claude Code","command":"claude","path":"/opt/homebrew/bin/claude","version":"2.1.331","support":"supported","why":"measured with Dot (items 1580 to 1582)"},{"name":"OpenCode","command":"opencode","path":"/opt/homebrew/bin/opencode","version":"1.19.5","support":"unknown","why":"Dot keeps no list of the OpenCode versions it was measured on"}]}"#
                )
            case ("GET", "/api/updates"):
                return (
                    200,
                    #"{"app_version":"0.2.0","checked_at":\#(now - 3600),"policy":{"auto":true,"time":"04:30","skip":[]},"programs":[],"pinned":[{"name":"a","used_by":"Dot","pinned":"1","newest":"1","pending":false,"why":"pinned"}],"rows":[],"mac_handoff":"Installing is done on the Mac.","problem":null}"#
                )
            case ("PUT", "/api/agent/resume"): return (200, #"{"resume":"off","resume_within_s":3600}"#)
            case ("GET", "/api/phone/metrics"):
                return (
                    200,
                    #"{"days":7,"reports":9,"last_at":\#(now - 3600),"app_version":"1.0 (42)","foreground_min":96.5,"cpu_s":212.4,"hang_s":1.8,"launch_ms":412.0,"peak_memory_mb":184.2,"disk_writes_mb":38.0,"cellular_mb":21.3,"wifi_mb":64.0,"crashes":0,"hang_reports":2,"cpu_exceptions":0,"disk_write_exceptions":0,"open_min":88.0,"dot_in_mb":7.4,"dot_out_mb":1.2,"requests":412,"reconnects":3,"redraws_per_min":96.0,"messages_timed":23,"messages_untimed":4,"answer_p50_ms":2400,"answer_p95_ms":8100,"early_line_p50_ms":350,"early_line_p95_ms":900,"launch_frame_p50_ms":700,"launch_frame_p95_ms":1300,"launch_chat_p50_ms":1900,"launch_chat_p95_ms":3400}"#
                )
            case ("POST", "/api/phone/metrics"): return (204, "")
            // A file an answer names (backlog LF1): its facts and text, and its open on the Mac.
            case ("GET", "/api/files/preview"):
                let query = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
                let named = query.first { $0.name == "path" }?.value ?? ""
                if named == "row-note.md" {
                    guard let thread = query.first(where: { $0.name == "thread" })?.value, ["thr_fixture", "thr_lane_file"].contains(thread)
                    else { return (404, #"{"detail":"No matching fixture file"}"#) }
                    let words = "Copy from " + thread
                    return (200, #"{"path":"/fixture/\#(thread)/row-note.md","name":"row-note.md","size":\#(words.utf8.count),"modified":1,"opens":false,"preview":{"kind":"text","text":"\#(words)","cut":false}}"#)
                }
                return (200, FileFixture.preview(path: named.isEmpty ? "/Users/owner/Desktop/ci-notes.md" : named, now: now))
            case ("POST", "/api/files/open"): return (204, "")
            // What a chat's runs changed (item 2017): a new Python file, a file changed in two hunks, a new Markdown
            // file, a new JSON file on one line and a picture, which has no diff.
            case ("GET", let route) where route.hasPrefix("/api/runs/") && route.hasSuffix("/changes"): return (200, Self.runChanges)
            default:
                if let url = request.url, let saved = SavedFixture.answer(method: method, url: url) { return saved }
                return KeyFixture.answer(method: method, path: path)
                    ?? VaultFixture.answer(method: method, path: path, body: sentBody()) ?? (404, #"{"detail":"Not Found"}"#)
            }
        }

        /// The changes the "This chat" sheet shows in its fixture (`GET /api/runs/{id}/changes`).
        static let runChanges: String = #"{"files": [{"path": "/Users/owner/Library/Application Support/Dot/workspace/mem_prune_lib.py", "created": true, "gone": false, "added": 24, "removed": 0, "diff": "@@ -0,0 +1,24 @@\n+import json, os, re\n+\n+WS = os.path.expanduser(\"~/Library/Application Support/Dot/workspace\")\n+NOTES = json.load(open(os.path.join(WS, \"memory-dump-2026-11-27.json\")))\n+\n+\n+def parse_plan(path):\n+    \"\"\"The ids each part of the plan names.\"\"\"\n+    plan = {}\n+    current = None\n+    ids = re.compile(r\"\\b[0-9a-f]{6}\\b\")\n+    for line in open(os.path.join(WS, path)).read().splitlines():\n+        match = re.match(r\"^## ([A-D])\\.\", line)\n+        if match:\n+            current = match.group(1)\n+            plan.setdefault(current, [])\n+            continue\n+        if current is not None:\n+            plan[current].extend(ids.findall(line))  # every id on the line\n+    return plan\n+\n+\n+if __name__ == \"__main__\":\n+    print(len(parse_plan(\"memory-prune-2026-11-27-v2.md\")), 42)\n", "note": null, "changes": 1, "changed_at": 1}, {"path": "/Users/owner/Projects/site/app.py", "created": false, "gone": false, "added": 3, "removed": 2, "diff": "@@ -3,7 +3,8 @@ import sys\n \n \n def main() -> int:\n-    count = 1\n+    count = 2\n+    print(\"pruned\", count)\n     return count\n \n \n@@ -40,4 +41,4 @@ def report(notes):\n     for note in notes:\n-        print(note)\n+        print(note[\"id\"], note[\"title\"])\n     return len(notes)\n", "note": null, "changes": 2, "changed_at": 2}, {"path": "/Users/owner/Library/Application Support/Dot/workspace/memory-prune-2026-11-27.md", "created": true, "gone": false, "added": 12, "removed": 0, "diff": "@@ -0,0 +1,12 @@\n+# Memory prune\n+\n+Keep **12** notes, merge 4, delete the rest.\n+\n+## Delete\n+\n+- `a1b2c3` old CI note\n+- `d4e5f6` a duplicate of the deploy note\n+\n+```sh\n+dotx memory trash a1b2c3\n+```\n", "note": null, "changes": 1, "changed_at": 3}, {"path": "/Users/owner/Library/Application Support/Dot/workspace/memprune/doneq.json", "created": true, "gone": false, "added": 1, "removed": 0, "diff": "@@ -0,0 +1 @@\n+{\"done\":[\"a1b2c3\",\"d4e5f6\"],\"left\":12,\"merged\":{\"ci\":[\"0f1e2d\",\"3c4b5a\"]}}\n", "note": null, "changes": 1, "changed_at": 4}, {"path": "/Users/owner/Desktop/prune-chart.png", "created": true, "gone": false, "added": 0, "removed": 0, "diff": "", "note": "a binary file", "changes": 1, "changed_at": 5}], "added": 40, "removed": 2}"#

        /// A part of the daemon's real catalogue (`connections/directory.py`): its sections in its order, Featured full.
        private var connectPlugins: String {
            let rows: [(String, String, String, String?, String?, [String], String)] = [
                ("google", "Google", "popular", "google-icon.svg", nil, ["web:google"], "Gmail, Google Calendar and Drive, in Dot's browser."),
                ("notion", "Notion", "popular", "notion-icon.svg", nil, ["mcp:notion", "web:notion"], "Search, read and write your Notion pages and databases."),
                ("github", "GitHub", "popular", "github-icon.svg", nil, ["mcp:github", "web:github"], "Read and work on your repositories, issues, pull requests and actions."),
                ("slack", "Slack", "popular", "slack-icon.svg", nil, ["web:slack"], "Your workspaces' channels and messages, in Dot's browser."),
                ("linear", "Linear", "popular", "linear-icon.svg", nil, ["mcp:linear"], "Find, create and update issues, projects and comments in Linear."),
                ("microsoft-365", "Microsoft 365", "popular", "microsoft-icon.svg", nil, ["web:microsoft"], "Outlook, OneDrive and Office on the web, in Dot's browser."),
                ("gmail", "Gmail", "communication", "gmail-icon.svg", "mail", ["mcp:gmail"], "Search and read your mail, write drafts, send, label and file messages in Gmail."),
                ("mail", "Mail", "popular", nil, "mail", ["mac:mail"], "Reads, sorts and writes your email."),
                ("calendar", "Calendar", "popular", nil, "calendar", ["mac:calendar"], "Reads your events and adds new ones."),
                ("1password", "1Password", "passwords", "1password.svg", nil, ["vault:1password"], "Fills your logins into pages on their own sites."),
                ("sentry", "Sentry", "code", "sentry-icon.svg", nil, ["mcp:sentry"], "Look into errors, issues and releases in Sentry."),
                ("cloudflare", "Cloudflare", "code", "cloudflare-icon.svg", nil, ["mcp:cloudflare"], "Work with your Cloudflare account: Workers, DNS, logs and the rest."),
                ("vercel", "Vercel", "code", "vercel-icon.svg", nil, ["mcp:vercel"], "Look into your Vercel projects, their deployments and logs."),
                ("figma", "Figma", "design", "figma.svg", nil, ["mcp:figma"], "Read your Figma files and their frames, components and comments."),
                ("linkedin", "LinkedIn", "communication", "linkedin-icon.svg", nil, ["web:linkedin"], "Your profile, messages and posts, in Dot's browser."),
                ("todoist", "Todoist", "productivity", "todoist-icon.svg", nil, ["mcp:todoist"], "Read and manage your tasks and projects in Todoist."),
                ("granola", "Granola", "productivity", nil, nil, ["mcp:granola"], "Read your Granola meeting notes and transcripts."),
                ("notes", "Notes", "mac", nil, "pencil", ["mac:notes"], "Finds, writes and files your notes."),
                ("reminders", "Reminders", "mac", nil, "list", ["mac:reminders"], "Keeps your to-dos and lists."),
            ]
            let listings: [String] = rows.map { id, name, section, logo, glyph, ways, does in
                let shown: [String] = ways.map { way in
                    let parts: [Substring] = way.split(separator: ":")
                    let how: String = wayHow(String(parts[0]))
                    return #"{"kind":"\#(parts[0])","ref":"\#(parts[1])","how":"\#(how)","data":"Stays between your Mac and \#(name).","does":"\#(does)"}"#
                }
                return #"{"id":"\#(id)","name":"\#(name)","section":"\#(section)","does":"\#(does)","logo":\#(logo.map { "\"\($0)\"" } ?? "null"),"glyph":\#(glyph.map { "\"\($0)\"" } ?? "null"),"ways":[\#(shown.joined(separator: ","))]}"#
            }
            return #"{"plugins":[\#(listings.joined(separator: ","))]}"#
        }

        private func wayHow(_ kind: String) -> String {
            switch kind {
            case "mcp": "A connected app of its own: you sign in on the service's page with your account, and Dot keeps the sign-in."
            case "mac": "Dot controls it once macOS lets it (Privacy & Security › Automation)."
            case "web": "Dot works in it in its own browser, once you have signed in there."
            case "vault": "A vault of yours, Shared with Dot, and a service account that only reads it: Connect makes both with the 1Password command-line program, through the 1Password app, which asks you first; or paste a service account key you made."
            default: "Dot reads and writes the files it keeps in sync in a folder of this Mac."
            }
        }

        private var connectConnections: String {
            let app: (String, String, String, String?) -> String = { id, kind, state, step in
                #"{"id":"\#(id)","kind":"\#(kind)","name":"\#(id)","does":"x","state":"\#(state)","step":\#(step.map { "\"\($0)\"" } ?? "null"),"waiting":false}"#
            }
            let apps: [String] = [
                app("mail", "mac", "allowed", nil), app("calendar", "mac", "not_asked", "ask"), app("notes", "mac", "allowed", nil), app("reminders", "mac", "refused", "settings"),
                app("google", "web", "signed_out", "sign_in"), app("notion", "web", "signed_out", "sign_in"), app("github", "web", "signed_in", nil),
                app("slack", "web", "signed_out", "sign_in"), app("microsoft", "web", "signed_out", "sign_in"), app("linkedin", "web", "signed_out", "sign_in"),
            ]
            return #"{"apps":[\#(apps.joined(separator: ","))],"browser_mode":"own","headless":false,"runner":"Dot"}"#
        }

        private var connectServers: String {
            let builtinState: String = Self.webResearchOn ? "ready" : "disabled"
            let builtinTools: String = Self.webResearchOn ? #"["web_scrape","web_extract","web_map"]"# : "[]"
            let waiting: String = Self.pluginServerWaits
                ? #"{"server":"reports-files","plugin":"reports","folder":"/Users/senol/.dot/plugins/reports","command":"node /Users/senol/.dot/plugins/reports/server.js","cwd":"/Users/senol/.dot/workspace","url":null,"env":[{"name":"REPORTS_KEY","value":"${REPORTS_KEY}"}],"headers":[],"secrets":["REPORTS_KEY"],"digest":"5f0c"}"#
                : ""
            let github: String = Self.githubDisconnected
                ? ""
                : #"{"name":"github","origin":"connected","address":"https://api.githubcopilot.com/mcp/","service":"github","state":"ready","tools":["get_me"],"error":null,"link":null,"signs_in":false,"mark":null,"picks_tools":true,"plugin":null,"owner_client":false,"read_only":false},"#
            let gmail: String = Self.gmailLacksAddress
                ? #"{"name":"gmail","origin":"connected","address":"https://gmailmcp.example.test/mcp","service":"gmail","state":"signing_in","tools":[],"error":null,"link":"https://accounts.google.com/o/oauth2/v2/auth?state=fixture","signs_in":true,"mark":null,"picks_tools":false,"plugin":null,"google_return":{"address":"https://macbook-air.tail0a1b2.ts.net/oauth/callback","clients_page":"https://console.cloud.google.com/auth/clients","refused":true}},"#
                : ""
            return #"{"servers":[{"name":"notion","origin":"connected","address":"https://mcp.notion.com/mcp","service":"notion","state":"ready","tools":["search","fetch"],"error":null,"link":null,"signs_in":true,"mark":null,"picks_tools":true,"plugin":null},"#
                + github
                + gmail
                + #"{"name":"sentry","origin":"connected","address":"https://mcp.sentry.dev/mcp","service":"sentry","state":"signing_in","tools":[],"error":null,"link":null,"signs_in":true,"mark":null,"picks_tools":false,"plugin":null},"#
                + #"{"name":"web-research","origin":"builtin","address":"python -P -m web_scraper.mcp_server","service":null,"state":"\#(builtinState)","tools":\#(builtinTools),"error":null,"link":null,"signs_in":false,"mark":null,"picks_tools":false,"plugin":null}],"#
                + #""services":[{"id":"notion","added":false},{"id":"linear","added":false},{"id":"sentry","added":false},"#
                + #"{"added":false,"phone":false,"phone_add":true,"mac_only":null,"notice":null,"steps":[],"redirect":null,"id":"github","signs_in":false,"secrets":[{"name":"GITHUB_PAT","label":"Personal access key","help":"https://github.com/settings/personal-access-tokens","set":false}]},"#
                + #"{"added":false,"phone":false,"phone_add":true,"mac_only":null,"notice":"Google asks for an OAuth client of your own. You make it once, on one page; it works for your Google account alone, and the same client connects Gmail, Drive and Calendar. Already made one? Add the address of step 2 to it and paste its ID and secret here; no new project is needed.","steps":[{"text":"Open Google's setup page, choose Create a new project and give the client a name.","link":"https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp&clientType=web&isAgent=true","redirect":false},{"text":"Under Authorized redirect URIs, choose Add URI and paste this address.","link":null,"redirect":true},{"text":"Agree to Google's policy, then choose Continue.","link":null,"redirect":false},{"text":"Copy the client ID and the client secret into the two fields below.","link":null,"redirect":false}],"redirect":"https://dot-mac.tail1234.ts.net/oauth/callback","own_client_page":"https://console.cloud.google.com/auth/clients","id":"gmail","signs_in":true,"secrets":[{"name":"CLIENT_ID","label":"OAuth client ID","help":"https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp&clientType=web&isAgent=true","set":false},{"name":"CLIENT_SECRET","label":"OAuth client secret","help":"https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp&clientType=web&isAgent=true","set":false}]}],"#
                + #""waiting":[\#(waiting)]}"#
        }

        private var modelsConfig: String {
            #"{"main":"claude_code:sonnet","search":"","effort":"medium","helpers":[],"standby":["ollama:gemma4:cloud"],"helper_cooldown_s":60}"#
        }

        private func status(engaged: Bool) -> String {
            #"{"version":"0.2.0","uptime_s":93600,"active_runs":["run_a","run_b"],"pending_approvals":1,"scheduler_running":\#(!engaged),"failsafe_engaged":\#(engaged),"approvals":"yolo","goal_mode":true,"schedule_history_runs":5,"schedule_same_chat":false,"schedule_stop_after_failures":5,"schedule_notify":"always","models":\#(modelsConfig),"resume":{"resume":"safe","resume_within_s":3600}}"#
        }

        /// Day by day on the Speed page (item 2305): 14 days that end today, each with the numbers the page shows, the
        /// first four not counted (no `runs` row), today's counted so far.
        private func dailyFixture(now: Double) -> String {
            let calendar: Calendar = Calendar(identifier: .gregorian)
            let today: Date = Date(timeIntervalSince1970: now)
            let format: DateFormatter = DateFormatter()
            format.calendar = calendar
            format.locale = Locale(identifier: "en_US_POSIX")
            format.dateFormat = "yyyy-MM-dd"
            let days: [String] = (0..<14).reversed().map { back in format.string(from: calendar.date(byAdding: .day, value: -back, to: today)!) }
            var rows: [String] = []
            for (index, day) in days.enumerated() where index >= 4 {
                let wave: Double = sin(Double(index))
                let values: [(String, String, Double, Int)] = [
                    ("runs", "", 40 + 10 * wave, 40), ("first_text_p50", "", 3.2 - 0.12 * Double(index) + 0.3 * wave, 30),
                    ("first_token_p50", "", 2.1 + 0.3 * wave, 900), ("run_done_p50", "", 95 + 20 * wave, 30),
                    ("gap_daemon_p95", "", 0.22 + 0.03 * wave, 1000), ("daemon_ready_max", "", 6.5 + wave, 1),
                    ("achieved_share", "", 0.62 + 0.015 * Double(index), 40), ("ending", "stopped", Double(Int(4 + 3 * wave)), 4),
                    ("retries", "", Double(Int(2 + 2 * wave)), 2), ("steers", "", Double(Int(5 + 3 * wave)), 5),
                    ("questions", "", Double(Int(9 + 5 * wave)), 9), ("stalls", "", Double(Int(5 + 4 * wave)), 5),
                    ("tool_errors", "", 180 + 40 * wave, 5000), ("tokens_per_done", "", 3_900_000 - 90_000 * Double(index), 30),
                    ("cache_share", "", 0.88 + 0.01 * wave, 3000),
                ]
                rows += values.map { name, dim, value, n in #"{"day":"\#(day)","name":"\#(name)","dim":"\#(dim)","value":\#(value),"n":\#(n)}"# }
            }
            return #"{"days":[\#(days.map { "\"\($0)\"" }.joined(separator: ","))],"today":"\#(days.last!)","rows":[\#(rows.joined(separator: ","))]}"#
        }

        /// The skills and connected apps of other agents (item 2212): one skill to add, one Dot reads already, a server
        /// the Mac alone adds.
        /// A bot's learned skill that can be shared and one of Dot's own that rests (item 3858).
        private func learnedSkills(shared: Bool, resting: Bool) -> String {
            #"{"items":[{"name":"learned-invoices","description":"Files the month's invoices by client","kind":"invoices","retired":false,"agent_id":"ag_scout","shared":\#(shared),"resting":false},{"name":"learned-flights","description":"Finds a flight and holds it","kind":"flights","retired":false,"agent_id":null,"shared":false,"resting":\#(resting)}],"rest_days":60}"#
        }

        private func elsewhere(added: Bool) -> String {
            #"{"skills":[{"agent":"Claude Code","name":"pdf-forms","description":"Fills PDF forms","folder":"/Users/x/.claude/skills/pdf-forms","used":false,"added":\#(added),"refusal":null},{"agent":"Codex","name":"review","description":"Reviews a diff","folder":"/Users/x/.codex/skills/review","used":true,"added":false,"refusal":null}],"servers":[{"agent":"Claude Code","name":"linear","transport":"http","reaches":"mcp.linear.app","used":false,"added":false,"refusal":null}],"problems":[],"gone":[]}"#
        }

        /// Web search with `order` on (item 2210): web-research and Brave's API, Tavily off and waiting for its key.
        private func webSearch(_ order: [String]) -> String {
            let about: [String: (String, String, String?)] = [
                "web_research": ("web-research", "The server that comes with Dot: DuckDuckGo, Google read in a browser like a person's, and Yahoo, each result with its date. No key.", nil),
                "brave_api": ("Brave Search API", "Brave's own index; the free plan has a monthly allowance.", "BRAVE_API_KEY"),
                "tavily": ("Tavily", "A search made for agents, with a short answer of each page; a monthly allowance.", "TAVILY_API_KEY"),
            ]
            let engine: (String, Bool) -> String = { name, on in
                let (label, words, key) = about[name] ?? (name, "", nil)
                let set: Bool = name == "brave_api"
                let keyName: String = key.map { "\"\($0)\"" } ?? "null"
                let needs: String = name == "tavily" ? "\"a key\"" : "null"
                return #"{"engine":"\#(name)","label":"\#(label)","about":"\#(words)","on":\#(on),"ready":\#(name != "tavily"),"needs":\#(needs),"key_name":\#(keyName),"key_source":\#(set ? "\"env_file\"" : "null"),"key_saved":\#(set),"key_tail":"\#(set ? "8f2a" : "")"}"#
            }
            let rows: [String] = order.map { engine($0, true) } + ["web_research", "brave_api", "tavily"].filter { !order.contains($0) }.map { engine($0, false) }
            return #"{"saved":true,"engines":[\#(rows.joined(separator: ","))],"exa_free":false}"#
        }

        private var models: String {
            let option: (String, String) -> String = { ref, label in
                #"{"ref":"\#(ref)","label":"\#(label)","vision":true,"tools":true,"thinking":true,"efforts":\#(ref == "claude_code:opus" ? #"["low","medium","high","xhigh","max"]"# : #"["low","medium","high"]"#),"default_effort":"medium","fast_mode":\#(ref == "claude_code:opus"),"free":\#(ref.hasPrefix("ollama"))}"#
            }
            return "["
                + #"{"provider":"claude_code","models":[\#(option("claude_code:sonnet", "Sonnet 5.5")),\#(option("claude_code:opus", "Opus 5.5"))],"error":null},"#
                + #"{"provider":"opencode_go","models":[\#(option("opencode_go:deepseek-v4.1-flash", "DeepSeek V4.1 Flash")),\#(option("opencode_go:kimi-k3", "Kimi K3"))],"error":null},"#
                + #"{"provider":"ollama","models":[\#(option("ollama:gemma4:cloud", "Gemma 4 Cloud")),\#(option("ollama:qwen3:cloud", "Qwen 3 Cloud"))],"error":null}"#
                + "]"
        }

        private func note(_ id: String, _ content: String, _ tags: String, now: Double, used: Int) -> String {
            #"{"id":"\#(id)","content":"\#(content)","tags":\#(tags),"created_at":\#(now - 900000),"updated_at":\#(now - 90000),"source_run":null,"agent_id":null,"used_count":\#(used),"last_used_at":\#(now - 7200),"expires_at":null,"replaced_by":null,"tainted":false,"merged_into":null,"merged_from":[],"pinned_at":null,"rested_at":null,"edited_by":"owner","proposed":null}"#
        }

        private func trash(now: Double) -> String {
            let one: (String, String, String, Double) -> String = { id, content, tags, ago in
                #"{"record":\#(self.note(id, content, tags, now: now, used: 2)),"trashed_at":\#(now - ago),"purged_at":\#(now - ago + 30 * 86400)}"#
            }
            let items: [String] = [
                one("mem_t1", "Oulu cafés list their hours on Facebook, not a site.", "[\"fact\"]", 7200),
                one("mem_t2", "The old invoice folder was ~/Documents/Invoices-2025.", "[\"work\"]", 3 * 86400),
            ]
            return #"{"items":[\#(items.joined(separator: ","))],"total":2,"trash_days":30}"#
        }

        private func memories(now: Double) -> String {
            let items: [String] = [
                note("mem_1", "Şenol prefers short answers in Turkish.", "[\"owner\",\"preference\"]", now: now, used: 40),
                note("mem_2", "Invoices live in ~/Documents/Invoices.", "[\"work\"]", now: now, used: 12),
                note("mem_3", "Oulu cafés list their hours on Facebook, not a site.", "[\"fact\"]", now: now, used: 4),
                note("mem_4", "The CI gate runs with -n 4 on this Mac.", "[\"fact\",\"dot\"]", now: now, used: 9),
            ]
            return #"{"total":4,"items":[\#(items.joined(separator: ","))],"resting":[],"rested":{},"scores":{},"agents":{},"to_check":\#(Self.aboutChecked ? 0 : 1)}"#
        }

        /// The notes about the owner (item 2297): one a task saved from a page, which waits for Right until it is said,
        /// and one fact.
        private func aboutYou(now: Double) -> String {
            let one: (String, String, String, Bool, Double) -> String = { id, content, kind, tainted, ago in
                #"{"id":"\#(id)","content":"\#(content)","tags":["owner"],"created_at":\#(now - ago),"updated_at":\#(now - ago),"source_run":"run_about","agent_id":null,"used_count":0,"last_used_at":null,"expires_at":null,"replaced_by":null,"tainted":\#(tainted),"merged_into":null,"merged_from":[],"pinned_at":null,"rested_at":null,"edited_by":null,"proposed":null,"kind":"\#(kind)"}"#
            }
            let notes: [String] = [
                one("mem_about", "Şenol studies software engineering at the University of Oulu.", "profile", !Self.aboutChecked, 86400),
                one("mem_site", "Şenol's company site runs on Vercel.", "fact", false, 172800),
            ]
            return #"{"notes":[\#(notes.joined(separator: ","))],"to_check":\#(Self.aboutChecked ? 0 : 1)}"#
        }


        /// A chat of the team Desk as the daemon lists it (`ThreadSummary`).
        private func deskChat(_ id: String, _ title: String, _ last: String, _ at: Double) -> String {
            fixtureChat(id, title, last, at, actor: "team_desk")
        }

        /// A finished chat of `actor`, a bot or a team.
        private func fixtureChat(_ id: String, _ title: String, _ last: String, _ at: Double, actor: String) -> String {
            #"{"id":"\#(id)","title":"\#(title)","source":"phone","created_at":\#(at - 3600),"updated_at":\#(at),"pinned_at":null,"run_count":1,"latest_run_id":"run_\#(id)","latest_status":"done","latest_created_at":\#(at - 600),"unread":false,"actor_id":"\#(actor)","last_message":"\#(last)","last_role":"assistant"}"#
        }

        private func agent(_ id: String, _ name: String, _ role: String, now: Double, effort: String?, approvals: String?, tools: [String]) -> String {
            let effortJSON: String = effort.map { "\"\($0)\"" } ?? "null"
            let approvalsJSON: String = approvals.map { "\"\($0)\"" } ?? "null"
            let toolsJSON: String = "[" + tools.map { "\"\($0)\"" }.joined(separator: ",") + "]"
            return #"{"id":"\#(id)","name":"\#(name)","role":"\#(role)","instructions":"Work carefully and say what you checked.","effort":\#(effortJSON),"approvals":\#(approvalsJSON),"tools":\#(toolsJSON),"created_at":\#(now - 864000),"updated_at":\#(now - 86400),"made_by":null,"look":null,"paused_at":null,"refuses":"","hidden_at":\#(id == "dot" ? "null" : Self.hiddenAt(now: now))}"#
        }

        /// When the owner hid the fixture's bots and team: only in `n2-home-hidden`, the home with nothing but Dot in it (item 4166).
        private static func hiddenAt(now: Double) -> String {
            UserDefaults.standard.string(forKey: "DotNextScene") == ChatFixture.homeHidden.rawValue ? "\(now - 86400)" : "null"
        }

        private func agents(now: Double) -> String {
            let one: (String, String, String) -> String = { id, name, role in
                #"{"record":\#(self.agent(id, name, role, now: now, effort: nil, approvals: nil, tools: id == "ag_scout" ? Self.scoutTools : [])),"latest":null,"latest_title":null,"home":null}"#
            }
            return "[" + [one("dot", "Dot", ""), one("ag_scout", "Scout", "Finds leads and checks them"), one("ag_writer", "Writer", "Drafts the mails")].joined(separator: ",") + "]"
        }

        private func usage(now: Double) -> String {
            let days: [String] = (0..<7).map { offset in
                let day: String = Date(timeIntervalSince1970: now - Double(6 - offset) * 86400).formatted(.iso8601.year().month().day())
                let tokens: Int = [55, 234, 668, 1058, 2423, 1800, 1312][offset] * 1_000_000
                return #"{"day":"\#(day)","runs":\#(20 + offset * 7),"steps":\#(400 + offset * 90),"input_tokens":\#(tokens - tokens / 40),"output_tokens":\#(tokens / 40),"minutes":\#(60 + offset * 30)}"#
            }
            return #"{"days":[\#(days.joined(separator: ","))],"windows":[{"kind":"five_hour","status":"allowed","utilization":0.62,"resets_at":\#(now + 5400),"seen_at":\#(now - 60)},{"kind":"seven_day","status":"allowed","utilization":0.41,"resets_at":\#(now + 3 * 86400),"seen_at":\#(now - 60)}]}"#
        }

        private func schedule(_ id: String, _ name: String, _ cron: String?, _ enabled: Bool, _ next: Double?, _ last: Double?, _ status: String, _ failed: Int, _ when: String, now: Double) -> String {
            let record: String =
                #"{"id":"\#(id)","name":"\#(name)","cron":\#(cron.map { "\"\($0)\"" } ?? "null"),"run_at":null,"goal":"\#(name): look and tell me what changed.","mode":"task","enabled":\#(enabled),"created_at":\#(now - 864000),"last_run_at":\#(last.map { String($0) } ?? "null"),"next_run_at":\#(next.map { String($0) } ?? "null"),"thread_id":null,"last_status":"\#(status)","options":{"model":null,"effort":null,"speed":null,"approvals":null,"goal_mode":null,"timezone":null,"history_runs":null,"same_chat":null,"stop_after_failures":null,"notify":null,"agent_id":null,"skills":[],"from_outside":false},"runs_failed_in_row":\#(failed),"skipped_in_row":0}"#
            return #"{"record":\#(record),"when":"\#(when)","next_local":null,"last_local":null,"run_at_input":null,"zone":"Europe/Helsinki","agent":null,"brief":false,"ran_once":false}"#
        }

        private func plants(now: Double) -> String {
            schedule("sch_plants", "Water the plants", "0 9 * * *", true, now + 7200, nil, "never", 0, "Every day at 09:00", now: now)
        }

        private func schedules(now: Double) -> String {
            let one: (String, String, String?, Bool, Double?, Double?, String, Int, String) -> String = { id, name, cron, enabled, next, last, status, failed, when in
                self.schedule(id, name, cron, enabled, next, last, status, failed, when, now: now)
            }
            let all: [String] =
                [
                    one("sch_brief", "Morning brief", "0 8 * * *", true, now + 3240, now - 83160, "done", 0, "Every day at 08:00"),
                    // Two of its times ran nothing (item 3732): its History says why.
                    one("sch_mail", "Client mail check", "0 */2 * * *", true, now + 1800, now - 5400, "failed", 2, "Every 2 hours")
                        .replacingOccurrences(
                            of: #""ran_once":false}"#,
                            with: #""ran_once":false,"notes":[{"at":\#(now - 12600),"status":"skipped: the previous task was still going"},{"at":\#(now - 93600),"status":"skipped: the emergency stop is engaged"}]}"#
                        ),
                    one("sch_ci", "CI follow-up", "30 9 * * 1-5", false, nil, now - 3 * 86400, "done", 0, "Weekdays at 09:30"),
                    // Its runs go on in a chat of the team Desk: the group chat's Routines (item 2289).
                    // Its last time started no task (item 3720): the row and its History say so.
                    one("sch_week", "Weekly review", "0 18 * * 5", true, now + 2 * 86400, now - 5 * 86400, "failed to fire: the time zone cannot be read", 0, "Fridays at 18:00")
                        .replacingOccurrences(of: #""thread_id":null"#, with: #""thread_id":"thr_desk1""#),
                    // A command each time, with no model (item 2323): its command and its last result.
                    one("sch_games", "Daily games", "0 9 * * *", true, now + 7200, now - 79200, "failed", 1, "Every day at 09:00")
                        .replacingOccurrences(
                            of: #""from_outside":false}"#,
                            with: #""from_outside":false,"command":{"command":"./run-daily.sh","cwd":"~/linkedin-games","timeout_s":300}}"#
                        )
                        .replacingOccurrences(of: #""ran_once":false}"#, with: #""ran_once":false,"last_result":"[exit 1 in 4.2s]\nError: the page did not load."}"#),
                ] + (Self.scheduleChanges.withLock({ $0.plantsMade }) ? [plants(now: now)] : [])
            return "[" + all.joined(separator: ",") + "]"
        }

        private var rules: String {
            let one: (String, Int, Bool, String, String, String) -> String = { id, position, enabled, behavior, glob, description in
                #"{"id":"\#(id)","position":\#(position),"enabled":\#(enabled),"behavior":"\#(behavior)","tool_glob":"\#(glob)","match_regex":"","description":"\#(description)","created_at":0,"never_decided_by":null}"#
            }
            return "["
                + [
                    one("r1", 1, true, "ask", "mail_send", "Ask before sending any mail"),
                    one("r2", 2, true, "allow", "browser_*", "Use the browser without asking"),
                    one("r3", 3, true, "handoff", "pay_*", "Hand payments to me"),
                    one("r4", 4, false, "preapproved", "shell", "Run tests in ~/Desktop/Dot"),
                ].joined(separator: ",") + "]"
        }

        private func libraryJSON(now: Double) -> String {
            let items: URLComponents? = request.url.flatMap { URLComponents(url: $0, resolvingAgainstBaseURL: false) }
            let shelf: String = items?.queryItems?.first { $0.name == "shelf" }?.value ?? "all"
            let query: String = items?.queryItems?.first { $0.name == "q" }?.value?.lowercased() ?? ""
            func row(_ id: String, _ kind: String, _ name: String, _ source: String, _ shelf: String, at: Double) -> String {
                let thumbnail: String = kind == "image" ? #""/api/files/thumbnail?item_id=\#(id)""# : "null"
                return #"{"id":"\#(id)","kind":"\#(kind)","name":"\#(name)","size":1200,"at":\#(at),"run_id":"run_a","message_id":"r:run_a","source":"\#(source)","source_ref":"\#(name)","thumbnail_url":\#(thumbnail),"view_url":null,"download_url":"/api/files/download?item_id=\#(id)","thread_id":"thr_fixture","thread_title":"Leads in Oulu","shelf":"\#(shelf)","pinned":\#(id == "lib_page")}"#
            }
            let day: Double = 86_400
            let all: [String] = [
                row("lib_photo", "image", "harbour.png", "attachment", "media", at: now - 100),
                row("lib_page", "file", "The plan", "page", "links", at: now - 200),
                row("lib_notes", "file", "notes.md", "path", "files", at: now - 300),
                row("lib_video", "video", "walk-along-the-quay-in-the-evening-light.mp4", "attachment", "media", at: now - day),
                row("lib_sound", "file", "voice-note.m4a", "attachment", "media", at: now - day - 60),
                row("lib_sheet", "file", "budget.xlsx", "path", "files", at: now - 9 * day),
            ]
            let kept: [String] = all.filter { json in
                (shelf == "all" || json.contains("\"shelf\":\"\(shelf)\"")) && (query.isEmpty || json.lowercased().contains(query))
            }
            return #"{"items":[\#(kept.joined(separator: ","))],"next_before":null}"#
        }

        private func proposed(now: Double) -> String {
            #"[{"id":"mem_1","content":"Şenol prefers short answers in Turkish.","tags":["owner"],"created_at":\#(now - 900000),"updated_at":\#(now - 90000),"source_run":null,"agent_id":null,"used_count":40,"last_used_at":null,"expires_at":null,"replaced_by":null,"tainted":false,"merged_into":null,"merged_from":[],"pinned_at":\#(now - 900000),"rested_at":null,"edited_by":"owner","proposed":{"content":"Şenol prefers short answers in Turkish, with the commands written out in full.","tags":["owner"],"run_id":"run_q","tainted":true,"at":\#(now - 3600)}}]"#
        }
    }
#endif
