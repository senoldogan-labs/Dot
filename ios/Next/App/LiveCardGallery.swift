#if DEBUG
import ActivityKit
import CoreText
import DotEngine
import SwiftUI
import UserNotifications

/// The Live Activity in its states, for pictures (item 4336): iOS draws the real one only outside the app. The parts are the
/// widget's own; the Island's black shapes around them are drawn here. `-DotNextLiveCard 1` also starts a real one, and shows a
/// notification a moment later (items 4343 and 4344).
struct LiveCardGallery: View {
    init() {
        // The widget's own Info.plist names the font; the app needs it on this page alone.
        if let font: URL = Bundle.main.url(forResource: LiveMascot.font, withExtension: "ttf") { CTFontManagerRegisterFontsForURL(font as CFURL, .process, nil) }
    }

    var body: some View {
        // The page's own cards would keep a slow simulator busy beside the real one.
        if UserDefaults.standard.bool(forKey: "DotNextLiveCard") {
            Text(verbatim: "Live Activity").task { await Self.startCard() }
        } else {
            cards
        }
    }

    private static func startCard() async {
        UserDefaults(suiteName: nextAppGroup)?.set(true, forKey: DotFleetAttributes.detailAllowed)
        for old in Activity<DotFleetAttributes>.activities { await old.end(nil, dismissalPolicy: .immediate) }
        do {
            let center: UNUserNotificationCenter = .current()
            let allowed: Bool = try await center.requestAuthorization(options: [.alert, .sound])
            _ = try Activity.request(attributes: DotFleetAttributes(fleetId: fleetActivityId), content: ActivityContent(state: states[0].1, staleDate: nil))
            guard allowed else { return }
            let content: UNMutableNotificationContent = UNMutableNotificationContent()
            (content.title, content.body) = (String(localized: "A task is done"), String(localized: "Open Dot to see it."))
            let later: UNTimeIntervalNotificationTrigger = UNTimeIntervalNotificationTrigger(timeInterval: 60, repeats: false)
            try await center.add(UNNotificationRequest(identifier: "gallery", content: await NoticeFace.dressed(content), trigger: later))
        } catch {
            PhonePush.log.error("the gallery's card failed error=\(error.localizedDescription, privacy: .public)")
        }
    }

    private var cards: some View {
        ForEach(Self.states, id: \.0) { name, state in
            let card: LiveCard = LiveCard(state)
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(verbatim: name).textRole(.footnote).foregroundStyle(Tone.secondary)
                HStack {
                    LiveMascot(card: card, stale: false, size: LiveMascot.small)
                    Spacer()
                    LiveCompact(card: card, stale: false).font(.body)
                }
                .padding(.horizontal, 10).frame(width: 230, height: 37).background(.black, in: Capsule()).environment(\.colorScheme, .dark)
                VStack(spacing: 6) {
                    HStack(spacing: 12) {
                        LiveMascot(card: card, stale: false, size: 48)
                        LiveLead(card: card, stale: false, tone: LiveTone(dark: true))
                        LiveSign(card: card, stale: false, tone: LiveTone(dark: true), clock: 58).font(.title3.weight(.medium)).foregroundStyle(.secondary)
                            .dynamicTypeSize(...liveTextMost)
                    }
                    LiveOthers(card: card, limit: 2, tone: LiveTone(dark: true))
                }
                .padding(20).background(.black, in: rounded(40)).environment(\.colorScheme, .dark)
                LiveLockCard(card: card, stale: false).background(Tone.card, in: rounded(24))
            }
        }
    }

    private static func row(_ id: String, _ title: String, _ status: String, _ kind: String, _ line: String, _ ago: Double) -> DotFleetAttributes.Row {
        DotFleetAttributes.Row(runId: id, title: title, agent: "", status: status, kind: kind, line: line, startedAt: Date().timeIntervalSince1970 - ago)
    }

    private static let states: [(String, DotFleetAttributes.ContentState)] = [
        ("1", .init(active: 1, rows: [row("a", "Haftalık satış raporu", "working", "browsing", "Browsing the web", 84)])),
        ("2", .init(active: 4, rows: [
            row("a", "Haftalık satış raporu", "working", "browsing", "Browsing the web", 84),
            row("b", "Uçak bileti karşılaştırması ve otel önerileri", "waiting", "waiting", "Waiting for you", 3_900),
            row("c", "Fatura klasörünü düzenle", "working", "command", "Running a command", 20),
        ])),
        ("3", .init(active: 0, rows: [row("a", "Haftalık satış raporu", "done", "done", "Done", 84)])),
        ("4", .init(active: 0, rows: [row("a", "Haftalık satış raporu", "failed", "failed", "Failed", 84)])),
        ("6", .init(active: 1, rows: [row("a", "Haftalık satış raporu", "working", "writing", "Writing files", 84)])),
        ("7", .init(active: 1, rows: [row("a", "Haftalık satış raporu", "working", "mac", "Using your Mac", 84)])),
        ("8", .init(active: 1, rows: [row("a", "Haftalık satış raporu", "working", "helpers", "Working with helpers", 84)])),
        ("9", .init(active: 1, rows: [row("a", "Haftalık satış raporu", "working", "thinking", "Thinking", 84)])),
        ("5", DotFleetAttributes.ContentState(active: 3, rows: [
            row("a", "x", "working", "browsing", "Browsing the web", 84), row("b", "y", "working", "command", "Running a command", 9),
            row("c", "z", "working", "command", "Running a command", 9),
        ]).generic),
    ]
}
#endif
