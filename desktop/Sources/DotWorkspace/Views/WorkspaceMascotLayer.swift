import DotEngine
import DotLook
import SwiftUI

struct WorkspaceMascotAnchors: PreferenceKey {
    static var defaultValue: [WorkspaceMascotPlacement: Anchor<CGRect>] { [:] }

    static func reduce(
        value: inout [WorkspaceMascotPlacement: Anchor<CGRect>],
        nextValue: () -> [WorkspaceMascotPlacement: Anchor<CGRect>]
    ) {
        value.merge(nextValue()) { _, new in new }
    }
}

struct WorkspaceMascotSpace: View {
    let place: WorkspaceMascotPlacement

    var body: some View {
        Color.clear.frame(height: place.reservedHeight)
            .anchorPreference(key: WorkspaceMascotAnchors.self, value: .bounds) { [place: $0] }
            .accessibilityHidden(true)
    }
}

extension WorkspaceMascotPlacement {
    var size: CGFloat {
        switch self {
        case .sidebar: 80
        case .emptyChat: 108
        case .activeChat: 40
        }
    }

    var reservedHeight: CGFloat {
        switch self {
        case .sidebar: 104
        case .emptyChat: 142
        case .activeChat: 58
        }
    }

    var safeInset: CGFloat { self == .sidebar ? 14 : 0 }
}

private struct WorkspaceMascotAnchor: Equatable {
    let place: WorkspaceMascotPlacement
    let center: CGPoint
}

private struct WorkspaceMascotPlay: Equatable {
    let state: DotEngine.MascotState
    let id: String
}

/// This overlay never moves a player between subtrees. Only its measured center and size change.
struct WorkspaceMascotLayer: View {
    let place: WorkspaceMascotPlacement
    let rect: CGRect?
    let input: WorkspaceMascotInput
    let connected: Bool

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var anchor: WorkspaceMascotAnchor?
    @State private var playback = WorkspaceMascotPlayback()
    @State private var shown = WorkspaceMascotPlay(state: .idle, id: "idle")
    @State private var shownSince = Date.now

    private var nextAnchor: WorkspaceMascotAnchor? {
        rect.map { WorkspaceMascotAnchor(place: place, center: CGPoint(x: $0.midX, y: $0.midY)) }
    }

    private var target: WorkspaceMascotPlay {
        let reaction = playback.reactions.next
        let cue = input.cue
        let state = mascotState(for: MascotSignal(
            isConnected: connected, isVoiceActive: cue?.voice == true, hasPendingApproval: cue?.approval == true,
            interactiveWork: cue?.interactiveWork, hasScheduledRun: cue?.hasScheduledRun == true,
            scheduledWork: cue?.scheduledWork, streamedCharacters: cue?.written ?? 0, reaction: reaction))
        return WorkspaceMascotPlay(state: state, id: mascotPlayID(state: state, reaction: reaction))
    }

    var body: some View {
        let displayedAnchor = anchor ?? nextAnchor
        let displayedPlace = displayedAnchor?.place ?? place
        let requested = target
        MascotView(
            state: MascotClip(rawValue: shown.state.rawValue) ?? .idle, playID: shown.id, size: displayedPlace.size,
            safeInset: displayedPlace.safeInset, onClipEnd: { playback.ended($0) })
            .position(displayedAnchor?.center ?? .zero)
            .opacity(displayedAnchor == nil ? 0 : 1)
            .accessibilityHidden(displayedAnchor == nil)
            .onChange(of: nextAnchor, initial: true) { _, next in
                guard let next else { return }
                if let anchor, anchor.place != next.place, !reduceMotion {
                    withAnimation(.easeInOut(duration: 0.22)) { self.anchor = next }
                } else {
                    anchor = next
                }
            }
            .onChange(of: input.cue, initial: true) { _, next in playback.observe(next) }
            .task(id: requested) { await display(requested) }
    }

    private func display(_ next: WorkspaceMascotPlay) async {
        let decision = MascotDwell.next(
            displayedPlayID: shown.id, shownSince: shownSince, target: next.state, targetPlayID: next.id, now: .now)
        if case .holdUntil(let date) = decision {
            do {
                try await Task.sleep(for: .seconds(max(0, date.timeIntervalSinceNow)))
            } catch {
                return
            }
        }
        guard !Task.isCancelled, shown != next else { return }
        shown = next
        shownSince = .now
        playback.shown(next.id)
    }
}

struct WorkspaceIconLabel: View {
    let title: LocalizedStringKey
    let icon: DotIcon

    init(_ title: LocalizedStringKey, _ icon: DotIcon) {
        self.title = title
        self.icon = icon
    }

    var body: some View {
        Label { Text(title) } icon: { icon.view(size: 16) }
    }
}
