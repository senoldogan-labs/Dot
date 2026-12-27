import DotEngine
import SwiftUI
import UIKit
import UserNotifications

/// What one diagnosis found, with what the report needs.
struct DiagnosisRun: Sendable, Equatable {
    let probe: DiagnosisProbe
    let diagnosis: Diagnosis
    let trace: String
    let at: Date
}

extension AppModel {
    /// Probes the way to the Mac hop by hop (research G2 #5): the link, `/api/health` without the key, `/api/proof`
    /// (without the key), then `/api/status` with it, and only when the daemon proved it holds the key. The engine's
    /// own reads and streams wait at the same proof before the key goes out (item 2957).
    func diagnoseConnection() async -> DiagnosisRun? {
        guard let api: DaemonAPI = settingsAPI else { return nil }
        let link: LinkState = engine?.link.state ?? .up
        let trace: String = traceId(random: UInt64.random(in: 0...UInt64.max))
        guard link.online else {
            let probe: DiagnosisProbe = DiagnosisProbe(link: link, health: .notRun, status: .notRun, proof: .notRun)
            return DiagnosisRun(probe: probe, diagnosis: diagnose(probe), trace: trace, at: .now)
        }
        let health: ProbeAnswer = await api.probeHealth()
        var proof: ProofOutcome = .notRun
        var status: ProbeAnswer = .notRun
        if case .answered(let code, _) = health, (200..<300).contains(code) {
            proof = await api.proveKey(nonce: proofNonce())
            if proof == .proven { status = await api.probeStatus() }
        }
        let probe: DiagnosisProbe = DiagnosisProbe(link: link, health: health, status: status, proof: proof)
        return DiagnosisRun(probe: probe, diagnosis: diagnose(probe), trace: trace, at: .now)
    }
}

/// The name of a hop.
func hopTitle(_ hop: DiagnosisHop) -> String {
    switch hop {
    case .phone: String(localized: "This iPhone's network", comment: "Diagnosis hop: the phone's own Wi-Fi or cellular link")
    case .tailnet: String(localized: "Tailscale on this iPhone", comment: "Diagnosis hop: the tailnet name resolves")
    case .mac: String(localized: "The Mac", comment: "Diagnosis hop: the Mac answers on the tailnet")
    case .daemon: String(localized: "Dot on the Mac", comment: "Diagnosis hop: Dot's daemon answers")
    case .key: String(localized: "This phone's key", comment: "Diagnosis hop: the daemon takes the phone's key")
    }
}

/// What to do about a failed hop, in one line.
func problemWords(_ problem: HopProblem) -> String {
    switch problem {
    case .noNetwork: String(localized: "No network. Turn off Airplane Mode or join Wi-Fi.", comment: "Diagnosis: the phone has no link")
    case .nameNotFound:
        String(localized: "The Mac's name on your Tailscale network cannot be found. Open Tailscale on this iPhone and connect.", comment: "Diagnosis: the ts.net name is unknown: Tailscale is off on the phone")
    case .macSilent:
        String(localized: "Nothing answers. The Mac may sleep, be off, or have Tailscale off.", comment: "Diagnosis: the Mac does not answer")
    case .daemonNotListening: String(localized: "The Mac answers but Dot does not. Start Dot on the Mac.", comment: "Diagnosis: nothing listens on Dot's port")
    case .insecure: String(localized: "The secure connection failed. Check the secure certificate in Tailscale on the Mac.", comment: "Diagnosis: TLS failed")
    case .daemonError(let code): String(localized: "Dot answered with an error (code \(code)). Look at Dot on the Mac.", comment: "Diagnosis: the daemon answered with an error")
    case .keyRefused: String(localized: "The Mac refused this phone's key. Pair again with a new code.", comment: "Diagnosis: the key was refused")
    case .proofMismatch:
        String(localized: "This address did not prove it holds this phone's key, so the key was not sent. Pair again.", comment: "Diagnosis: the proof did not match")
    case .daemonTooOld: String(localized: "Update Dot on your Mac.", comment: "Diagnosis: the Mac's Dot is too old")
    case .proofUnanswered:
        String(localized: "Your Mac did not answer the check of this phone's key, so the key was not sent. Check again in a moment.", comment: "Diagnosis: the proof request got no answer")
    case .other(let code): String(localized: "Failed with code \(code).", comment: "Diagnosis: an unclassified failure; the argument is the code")
    }
}

/// The report "Copy diagnostics" puts on the pasteboard: what was tried, what each hop gave, and the trace id; never
/// the key.
func diagnosisReport(_ run: DiagnosisRun, host: String, appVersion: String, system: String) -> String {
    func answer(_ probe: ProbeAnswer) -> String {
        switch probe {
        case .answered(let code, let millis): "HTTP \(code) in \(millis) ms"
        case .transport(let code, let millis): "no answer (URLError \(code)) after \(millis) ms"
        case .notRun: "not tried"
        }
    }
    let hops: [String] = run.diagnosis.hops.map { hop, result in
        let word: String
        switch result {
        case .passed: word = "ok"
        case .failed(let problem): word = "FAILED: \(problemWords(problem))"
        case .unknown: word = "not reached"
        }
        return "- \(hop.rawValue): \(word)"
    }
    return ([
        "Dot Next connection diagnosis",
        "trace: \(run.trace)",
        "at: \(run.at.formatted(.iso8601))",
        "app: \(appVersion) · \(system)",
        "mac: \(host)",
        "link: \(run.probe.link.online ? run.probe.link.interface : "offline")",
        "GET /api/health: \(answer(run.probe.health))",
        "GET /api/proof: \(String(describing: run.probe.proof))",
        "GET /api/status: \(answer(run.probe.status))",
    ] + hops).joined(separator: "\n")
}

/// One read of `GET /api/doctor` on the Mac, with when the phone received it.
struct QuickDoctorRun: Sendable {
    let checks: [SystemCheck]
    let at: Date
}

/// The quick-doctor rows that need a look (pure): required failures first, then optional warnings; passing checks
/// (`ok == true`) are left out.
func quickDoctorFailures(_ checks: [SystemCheck]) -> [SystemCheck] {
    checks.filter { !$0.ok && $0.required } + checks.filter { !$0.ok && !$0.required }
}

/// When the Mac's quick setup checks were read, in the chosen clock format and `locale` (pure).
func quickDoctorCheckedWords(_ at: Date, format: TimestampFormat, locale: Locale) -> String {
    let time: String = clockWords(at, format: format, locale: locale)
    return String(
        localized: "Checked at \(time)", bundle: wordsBundle(locale), locale: locale,
        comment: "This Mac: when the quick setup checks ran; the argument is the time")
}

/// The iPhone’s Devices page: this Mac and iPhone, the proof of the key, the hop-by-hop diagnosis with Copy
/// diagnostics, the Mac's quick setup checks, and this phone's key.
struct MacPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    /// Where the middle of a row's first line stands over its baseline: the mark of a check is centred on it.
    @ScaledMetric(relativeTo: .body) private var firstLineMiddle: CGFloat = 6
    @AppStorage(PrefKey.timestampFormat) private var timestampFormatRaw: String = TimestampFormat.system.rawValue
    @State private var run: DiagnosisRun?
    @State private var diagnosing: Bool = false
    @State private var doctor: Loadable<QuickDoctorRun> = .loading
    @State private var recheckingDoctor: Bool = false
    @State private var setup: Loadable<PhoneSetupView> = .loading
    @State private var health: HealthView?
    @State private var devices: Loadable<AccessView> = .loading
    @State private var forgetAsked: Bool = false
    @State private var toast: ToastMessage?
    @State private var switchingAwake: Bool = false
    @State private var awakeProblem: SettingsFailure?

    var body: some View {
        SettingsScroll(title: String(localized: "Devices", comment: "Access row: the phones paired with Dot")) {
            if model.transport == .notYourDot {
                FailureBanner(failure: .notYourDot, retry: nil)
            } else if model.transport == .keyRefused || run?.diagnosis.firstFailure?.1.refusesTheKey == true {
                FailureBanner(failure: .keyRefused, retry: nil)
            }
            // First, while a key waits: a refused Face ID sends the owner here to read its code (item 3947).
            // Together, so that no gap stands above This Mac while no key waits.
            VStack(alignment: .leading, spacing: 0) {
                PendingPaymentKeysSection()
                GroupedSection(
                    header: String(localized: "This Mac", comment: "Settings row: the paired Mac"),
                    footer: String(localized: "Manages pairing and device access.", comment: "Devices: what the Mac can manage")
                ) {
                    ListRow(systemImage: "link", title: String(localized: "Status", comment: "This Mac: the link's state"), description: nil, accessory: .detail(transportWord(model.transport)))
                        .accessibilityIdentifier("devices.macStatus")
                    if let at = model.lastContact {
                        ListRow(systemImage: "clock", title: String(localized: "Last connected", comment: "Devices: last successful connection to the Mac"), description: nil, accessory: .detail(Date(timeIntervalSince1970: at).formatted()))
                    }
                    ListRow(systemImage: "network", title: String(localized: "Address", comment: "This Mac: the Mac's tailnet address"), description: nil, accessory: .detail(host))
                        .contextMenu {
                            Button { UIPasteboard.general.string = host } label: { AppMenuLabel(String(localized: "Copy", comment: "Context menu: copies the text"), systemImage: "doc.on.doc") }
                        }
                    if let name = model.macName {
                        ListRow(systemImage: "desktopcomputer", title: String(localized: "Name", comment: "This Mac: the Mac's name"), description: nil, accessory: .detail(name))
                    }
                    if let health {
                        ListRow(systemImage: "info.circle", title: String(localized: "Dot version", comment: "This Mac: the daemon's version"), description: nil, accessory: .detail(health.version))
                    }
                    ListRow(systemImage: "checkmark.seal", title: String(localized: "Proof of key", comment: "This Mac: whether the Mac proved it holds the phone's key"), description: proofWords, accessory: .none)
                }
            }
            GroupedSection(
                header: String(localized: "This iPhone", comment: "Devices: the phone that is using Dot Next"),
                footer: String(localized: "View or remove paired phones in Dot Pair on your Mac.", comment: "Devices: the Mac manages the list and revokes keys")
            ) {
                ListRow(systemImage: "iphone", title: String(localized: "Phones paired with Dot", comment: "Access: the line under Devices"), description: nil, accessory: .detail(pairedWords))
                    .accessibilityIdentifier("devices.pairedCount")
                ListRow(systemImage: "key", title: String(localized: "Phone access", comment: "Devices: the phone's access level"), description: String(localized: "Can use Dot when connected. Only the Mac manages paired phones.", comment: "Devices: scope of a paired phone"), accessory: .none)
                SectionActionRow(
                    title: String(localized: "Disconnect this iPhone", comment: "Devices: forget this phone’s local pairing"), systemImage: "iphone.slash",
                    destructive: true
                ) { forgetAsked = true }
                .accessibilityIdentifier("devices.disconnect")
                .confirmationDialog(String(localized: "Disconnect this iPhone? It forgets the address and key. To revoke access, remove it in Dot Pair on your Mac.", comment: "Devices: confirmation of local disconnect, not revocation"), isPresented: $forgetAsked, titleVisibility: .visible) {
                    Button(String(localized: "Disconnect", comment: "Devices: confirm forgetting this phone’s local key"), role: .destructive) { Task { await model.forget() } }
                        .accessibilityIdentifier("devices.disconnect.confirm")
                }
            }
            diagnosisSection
            quickDoctorSection
            if case .loaded(let phone) = setup {
                GroupedSection(
                    header: String(localized: "Tailscale on the Mac", comment: "This Mac section: the Mac's tailnet"),
                    footer: phone.tailnet.problem
                ) {
                    ListRow(systemImage: "point.3.connected.trianglepath.dotted", title: String(localized: "Tailscale", comment: "This Mac: Tailscale on the Mac"), description: nil, accessory: .detail(phone.tailnet.running ? String(localized: "Running", comment: "This Mac: Tailscale runs") : String(localized: "Off", comment: "This Mac: Tailscale is off")))
                    ListRow(systemImage: "lock", title: String(localized: "Served over a secure connection", comment: "This Mac: Dot is served on the tailnet"), description: nil, accessory: .detail(phone.tailnet.served ? String(localized: "Yes", comment: "A yes value") : String(localized: "No", comment: "A no value")))
                    ToggleRow(
                        systemImage: "cup.and.saucer", title: String(localized: "Keep the Mac awake while it charges", comment: "This Mac: the switch that keeps the Mac awake while it charges (item 2209)"),
                        description: nil, isOn: Binding(get: { phone.keepAwake }, set: { on in Task { await switchAwake(on) } }), footnote: nil)
                        .disabled(switchingAwake)
                        .accessibilityIdentifier("mac.keepAwake")
                }
            }
            if let awakeProblem { FailureBanner(failure: awakeProblem, retry: nil) }
            PaymentPasskeysSection()
        }
        .task {
            devices = await model.read { api throws(DaemonRequestError) in try await api.access() }
        }
        .task {
            await loadDoctor(announce: false)
        }
        .task {
            await diagnoseNow()
            setup = await model.read { api throws(DaemonRequestError) in try await api.phoneSetup() }
            health = await model.read { api throws(DaemonRequestError) in try await api.health() }.value
        }
        .toastHost($toast, seconds: 2) { _ in }
    }

    private var pairedWords: String {
        if case .loading = devices { return "…" }
        guard let row = devices.value?.row(.devices) else {
            return String(localized: "Unknown", comment: "Devices: the phone count is not available")
        }
        return accessWords(row.state, count: row.count, mode: row.mode)
    }

    private var host: String { model.host?.name ?? model.settingsAPI?.host.name ?? "—" }

    private var timestampFormat: TimestampFormat { TimestampFormat(rawValue: timestampFormatRaw) ?? .system }

    private var isDoctorLoading: Bool {
        if case .loading = doctor { return true }
        return false
    }

    private var proofWords: String {
        switch run?.probe.proof {
        case .proven: String(localized: "Your Mac proved it holds this phone's key.", comment: "This Mac: the proof matched")
        case .mismatch: String(localized: "This address did not prove it holds this phone's key; the key was not sent.", comment: "This Mac: the proof did not match")
        case .unsupported: String(localized: "This Dot cannot prove it holds the key; update Dot on your Mac.", comment: "This Mac: the daemon has no proof route")
        case .unanswered: String(localized: "Your Mac did not answer the check of this phone's key.", comment: "This Mac: the proof request got no answer")
        case .notRun, nil: String(localized: "Not checked yet.", comment: "This Mac: the proof was not asked")
        }
    }

    @ViewBuilder private var diagnosisSection: some View {
        GroupedSection(
            header: String(localized: "Connection", comment: "This Mac section: the hop-by-hop diagnosis"),
            footer: run.map { String(localized: "Checked at \(clockWords($0.at, format: TimestampFormat.current(.standard), locale: .current)) · trace \($0.trace)", comment: "This Mac: when the diagnosis ran and its trace id") }
        ) {
            if let run {
                ForEach(run.diagnosis.hops, id: \.0) { hop, result in hopRow(hop, result) }
            } else {
                ListRow(systemImage: nil, title: String(localized: "Checking each hop…", comment: "This Mac: the diagnosis is running"), description: nil, accessory: .none)
            }
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Space.s) { diagnosisButtons }
                VStack(alignment: .leading, spacing: Space.s) { diagnosisButtons }
            }
            .padding(Space.groupedGutter)
        }
    }

    @ViewBuilder private var diagnosisButtons: some View {
                Button { Task { await diagnoseNow() } } label: { AppLabel(String(localized: "Check again", comment: "This Mac: runs the diagnosis again"), systemImage: "arrow.clockwise", textStyle: .body) }
                    .buttonStyle(SecondaryButtonStyle())
                    .disabled(diagnosing)
                Button {
                    guard let run else { return }
                    UIPasteboard.general.string = diagnosisReport(run, host: host, appVersion: appVersionWords(), system: "iOS \(UIDevice.current.systemVersion)")
                    toast = ToastMessage(id: UUID(), text: String(localized: "Diagnostics copied", comment: "Toast: the diagnosis report is on the pasteboard"), systemImage: "checkmark.circle", actionTitle: nil)
                } label: { AppLabel(String(localized: "Copy diagnostics", comment: "This Mac: copies the diagnosis report"), systemImage: "doc.on.doc", textStyle: .body) }
                .buttonStyle(SecondaryButtonStyle())
                .disabled(run == nil)
    }

    @ViewBuilder private var quickDoctorSection: some View {
        GroupedSection(
            header: String(localized: "Setup checks", comment: "This Mac section: the Mac's quick setup checks"),
            footer: String(localized: "Runs Dot's quick checks on your Mac. For the full browser launch check, run dotx doctor on your Mac.", comment: "This Mac: what the quick setup checks cover and where the full check runs")
        ) {
            switch doctor {
            case .loading:
                ListRow(systemImage: nil, title: String(localized: "Checking setup on your Mac…", comment: "This Mac: the quick setup checks are running"), description: nil, accessory: .none)
                    .accessibilityIdentifier("devices.doctor.loading")
            case .failed(.unreachable):
                ListRow(
                    systemImage: "wifi.slash",
                    title: String(localized: "Can't check setup while your Mac is unreachable", comment: "This Mac: quick setup checks cannot run because the Mac did not answer"),
                    description: String(localized: "Connect to your Mac above, then tap Recheck.", comment: "This Mac: what to do when quick setup checks cannot reach the Mac"),
                    accessory: .none)
                    .accessibilityIdentifier("devices.doctor.unreachable")
            case .failed(let failure):
                ListRow(
                    systemImage: "exclamationmark.triangle",
                    title: failureWords(failure),
                    description: nil, accessory: .none)
                    .accessibilityIdentifier("devices.doctor.failure")
            case .loaded(let doctorRun):
                let issues: [SystemCheck] = quickDoctorFailures(doctorRun.checks)
                if issues.isEmpty {
                    ListRow(systemImage: "checkmark.circle", title: String(localized: "All quick checks passed", comment: "This Mac: every quick setup check on the Mac passed"), description: nil, accessory: .none)
                        .accessibilityIdentifier("devices.doctor.allPassed")
                } else {
                    ForEach(Array(issues.enumerated()), id: \.offset) { _, check in doctorRow(check) }
                }
                Text(quickDoctorCheckedWords(doctorRun.at, format: timestampFormat, locale: locale))
                    .textRole(.footnote)
                    .foregroundStyle(Tone.secondary)
                    .tabularNumbers()
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Space.groupedGutter)
                    .padding(.top, Space.xs)
                    .accessibilityIdentifier("devices.doctor.checkedAt")
            }
            HStack(spacing: Space.s) {
                Button(String(localized: "Recheck", comment: "This Mac: runs the quick setup checks again"), systemImage: "arrow.clockwise") {
                    Task { await loadDoctor(announce: true) }
                }
                .buttonStyle(SecondaryButtonStyle())
                .disabled(recheckingDoctor || isDoctorLoading)
                .accessibilityIdentifier("devices.doctor.recheck")
                Spacer(minLength: 0)
            }
            .padding(Space.groupedGutter)
        }
    }

    private func doctorRow(_ check: SystemCheck) -> some View {
        let symbol: String = check.required ? "xmark.circle.fill" : "exclamationmark.circle.fill"
        let tone: Color = check.required ? Tone.failure : Tone.warn
        let status: String = check.required
            ? String(localized: "Failing", comment: "Health checks: a required check failed")
            : String(localized: "Warning", comment: "This Mac: an optional setup check warned")
        return HStack(alignment: .firstTextBaseline, spacing: Space.s) {
            Symbol(name: symbol, context: .feedback).foregroundStyle(tone).frame(minWidth: Metric.iconSlot)
                .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + firstLineMiddle }
            VStack(alignment: .leading, spacing: Space.xxs) {
                if dynamicTypeSize.isAccessibilitySize {
                    Text(verbatim: check.name).textRole(.body).foregroundStyle(Tone.text)
                    Text(status).textRole(.footnote).fontWeight(.medium).foregroundStyle(tone)
                } else {
                    HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                        Text(verbatim: check.name).textRole(.body).foregroundStyle(Tone.text)
                        Spacer(minLength: Space.xs)
                        Text(status).textRole(.footnote).fontWeight(.medium).foregroundStyle(tone)
                    }
                }
                Text(verbatim: check.detail).textRole(.footnote).foregroundStyle(Tone.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, Space.s)
        .frame(minHeight: Metric.rowWithDescription)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("devices.doctor.row.\(check.name)")
    }

    private func hopRow(_ hop: DiagnosisHop, _ result: HopResult) -> some View {
        let (symbol, tone, words): (String, Color, String?) =
            switch result {
            case .passed: ("checkmark.circle.fill", Tone.secondary, nil)
            case .failed(let problem): ("xmark.circle.fill", Tone.failure, problemWords(problem))
            case .unknown: ("circle.dashed", Tone.tertiary, String(localized: "Not reached", comment: "Diagnosis: a hop after the failing one"))
            }
        return HStack(alignment: .firstTextBaseline, spacing: Space.s) {
            Symbol(name: symbol, context: .feedback).foregroundStyle(tone).frame(minWidth: Metric.iconSlot)
                .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + firstLineMiddle }
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(hopTitle(hop)).textRole(.body).foregroundStyle(Tone.text)
                if let words { Text(words).textRole(.footnote).foregroundStyle(result == .unknown ? Tone.tertiary : Tone.text) }
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, Space.s)
        .frame(minHeight: Metric.row)
        .accessibilityElement(children: .combine)
    }

    private func switchAwake(_ on: Bool) async {
        switchingAwake = true
        switch await model.write({ api throws(DaemonRequestError) in try await api.setKeepAwake(on) }) {
        case .success(let saved):
            setup = .loaded(saved)
            awakeProblem = nil
        case .failure(let box): awakeProblem = box.failure
        }
        switchingAwake = false
    }

    private func loadDoctor(announce: Bool) async {
        guard !recheckingDoctor else { return }
        recheckingDoctor = true
        switch await model.read({ api throws(DaemonRequestError) in try await api.systemChecks() }) {
        case .loaded(let checks):
            doctor = .loaded(QuickDoctorRun(checks: checks, at: .now))
            if announce {
                toast = ToastMessage(
                    id: UUID(),
                    text: String(localized: "Setup rechecked", comment: "Toast: the Mac's quick setup checks ran again"),
                    systemImage: "checkmark.circle", actionTitle: nil)
            }
        case .failed(let failure):
            doctor = .failed(failure)
            if announce {
                toast = ToastMessage(
                    id: UUID(), text: failureWords(failure),
                    systemImage: "exclamationmark.triangle", actionTitle: nil)
            }
        case .loading:
            doctor = .loading
        }
        recheckingDoctor = false
    }

    private func diagnoseNow() async {
        diagnosing = true
        run = await model.diagnoseConnection()
        diagnosing = false
    }
}

/// The app's version and build, as About shows them.
func appVersionWords() -> String {
    let info: [String: Any] = Bundle.main.infoDictionary ?? [:]
    return "\(info["CFBundleShortVersionString"] as? String ?? "?") (\(info["CFBundleVersion"] as? String ?? "?"))"
}

/// What iOS keeps from the owner of Dot's notifications (item 3744).
enum NoticeFlaw: Equatable {
    case off, noBanners, noPreviews
}

/// The first of them in iOS's own settings: with no permission nothing comes, with the banners off a notice only stands
/// in Notification Centre, and with previews never shown the private ones are not seen.
func noticeFlaw(
    permission: UNAuthorizationStatus, banners: UNNotificationSetting, previews: UNShowPreviewsSetting, privatePreviews: Bool
) -> NoticeFlaw? {
    if permission == .denied { return .off }
    guard permission == .authorized else { return nil }
    if banners == .disabled { return .noBanners }
    return privatePreviews && previews == .never ? .noPreviews : nil
}

func noticeFlawWords(_ flaw: NoticeFlaw) -> String {
    switch flaw {
    case .off:
        String(localized: "Notifications are off for Dot Next in iOS Settings.", comment: "Notifications: the OS permission is denied")
    case .noBanners:
        String(localized: "Banners are off for Dot Next in iOS Settings, so you can miss a notification.", comment: "Notifications: iOS shows no banners of the app")
    case .noPreviews:
        String(localized: "Previews are off for Dot Next in iOS Settings, so you do not see the private ones.", comment: "Notifications: Private task previews are on, but iOS hides every preview")
    }
}

/// Writes the notification switches one at a time (item 4200, `PushChoices`). Kept by the model, not the page, so that
/// a choice made just before the page is left still reaches the Mac, and a page opened meanwhile shows it.
@MainActor
@Observable
final class PushSwitches {
    private(set) var choices: PushChoices?
    private(set) var problem: SettingsFailure?

    func read(_ settings: PushSettings) {
        choices = choices?.read(settings) ?? PushChoices(confirmed: settings)
        problem = nil
    }

    func choose(_ key: WritableKeyPath<PushSettings, Bool>, _ on: Bool, model: AppModel) {
        choices = choices?.choosing(key, on)
        Task { await write(model) }
    }

    private func write(_ model: AppModel) async {
        while let due: PushSettings = choices?.due {
            choices = choices?.sending(due)
            switch await model.write({ api throws(DaemonRequestError) in try await api.changePushSettings(due) }) {
            case .success(let saved):
                choices = choices?.answered(saved)
                problem = nil
            case .failure(let box):
                choices = choices?.refused()
                problem = box.failure
            }
        }
    }
}

/// Settings › Notifications: the kinds of push this phone gets (`/api/phone/push-settings`, a phone's key only); a
/// switch is flipped at once and shows the Mac's word again when the Mac refuses it.
struct NotificationsPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @AppStorage(PreviewKeyStore.setting) private var privatePreviews = false
    @AppStorage(PreviewKeyStore.revocationPending) private var previewRevocationPending = false
    @AppStorage(PreviewKeyStore.confirmed) private var previewsConfirmed = false
    @AppStorage(PreviewKeyStore.keyFailed) private var previewKeyFailed = false
    @AppStorage(PrefKey.tellEvenInOpenChat) private var tellEvenInOpenChat = false

    private var privatePreviewBinding: Binding<Bool> {
        Binding(get: { privatePreviews || previewRevocationPending }, set: { enabled in
            PreviewKeyStore.changePreference(enabled)
            model.refreshPrivateTaskPreviews()
        })
    }
    @State private var state: Loadable<PushSettings> = .loading
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @State private var flaw: NoticeFlaw?

    var body: some View {
        SettingsScroll(title: String(localized: "Notifications", comment: "Settings row")) {
            if let flaw {
                VStack(alignment: .leading, spacing: Space.s) {
                    Notice(tone: .warn, message: noticeFlawWords(flaw), dismiss: nil)
                    Button(String(localized: "Open iOS Settings", comment: "Opens the app's page in iOS Settings")) {
                        if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                    }
                    .buttonStyle(SecondaryButtonStyle())
                }
            }
            if let problem = model.pushSwitches.problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: state, retry: { Task { await load() } }) { settings in
                GroupedSection(
                    header: String(localized: "Tell me when", comment: "Notifications section: the kinds of push"),
                    footer: String(localized: "Your Mac remembers which task notifications to send to this phone.", comment: "Notifications footer: these preferences belong to this phone")
                ) {
                    ToggleRow(
                        systemImage: "exclamationmark.bubble", title: String(localized: "Dot needs you", comment: "Push kind: an approval or a question waits"),
                        description: String(localized: "Approvals and questions that wait on you", comment: "Push kind description"), isOn: binding(settings, \.needsYou), footnote: nil)
                    ToggleRow(
                        systemImage: "tray.full", title: String(localized: "Ready for you", comment: "Push kind: a draft, the brief or a watcher's find"),
                        description: String(localized: "Drafts, briefs and what Dot tells you on its own", comment: "Push kind description"), isOn: binding(settings, \.ready), footnote: nil)
                    ToggleRow(
                        systemImage: "checkmark.circle", title: String(localized: "Done, failed or blocked", comment: "Push kind: a task ended"),
                        description: String(localized: "A task you started ended", comment: "Push kind description"), isOn: binding(settings, \.done), footnote: nil)
                }
                GroupedSection(
                    header: nil,
                    footer: String(localized: "On the lock screen a notification stays generic, and the Live Activity shows no names. In iPhone Settings, previews must be set to When Unlocked.", comment: "Notifications: what private previews need and leave out")
                ) {
                    ToggleRow(
                        systemImage: "bell.badge",
                        title: String(localized: "Tell me even in the open chat", comment: "Notifications: show a run's alert while its chat is on screen"),
                        description: nil,
                        isOn: $tellEvenInOpenChat, footnote: nil)
                    ToggleRow(
                        systemImage: "lock.shield",
                        title: String(localized: "Private task previews", comment: "Notifications: display a private preview"),
                        description: String(localized: "Names the bot and the outcome while the phone is unlocked.", comment: "Notifications: requirement for private previews"),
                        isOn: privatePreviewBinding,
                        footnote: PreviewKeyStore.stillSending(
                            on: privatePreviews, revocationPending: previewRevocationPending, keyFailed: previewKeyFailed,
                            confirmed: previewsConfirmed)
                            ? String(localized: "Still being sent to your Mac.", comment: "Notifications: the Mac has not confirmed Private task previews yet")
                            : nil)
                    if previewKeyFailed {
                        Notice(
                            tone: .warn,
                            message: String(localized: "Dot could not make the key for private previews, so your Mac was not told of them. Turn this off for plain notifications.", comment: "Notifications: the keychain kept no private preview key"),
                            dismiss: nil)
                    }
                    if previewRevocationPending {
                        Notice(
                            tone: .warn,
                            message: String(localized: "Dot could not turn off private previews. Try again, or set Show Previews to Never in iPhone Settings.", comment: "Notifications: unable to remove the private preview key"),
                            dismiss: nil)
                    }
                }
            }
        }
        .task { await load() }
        // Again when the owner comes back from iOS Settings, or turns the previews on here.
        .task(id: [scenePhase == .active, privatePreviews]) {
            guard scenePhase == .active else { return }
            let settings: UNNotificationSettings = await UNUserNotificationCenter.current().notificationSettings()
            flaw = noticeFlaw(
                permission: settings.authorizationStatus, banners: settings.alertSetting,
                previews: settings.showPreviewsSetting, privatePreviews: privatePreviews)
        }
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.pushSettings() }
        if let settings: PushSettings = state.value { model.pushSwitches.read(settings) }
    }

    private func binding(_ settings: PushSettings, _ key: WritableKeyPath<PushSettings, Bool>) -> Binding<Bool> {
        Binding(
            get: { model.pushSwitches.choices?.wanted[keyPath: key] ?? settings[keyPath: key] },
            set: { on in model.pushSwitches.choose(key, on, model: model) })
    }
}
