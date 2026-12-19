#if DEBUG
    import DotEngine
    import SwiftUI
    import UIKit

    /// A fixture-only receipt. Both ends are on the app's monotonic media clock; XCTest only drives and collects.
    @MainActor @Observable
    final class VaultOpenMeter {
        static let shared = VaultOpenMeter(clock: { CACurrentMediaTime() })
        static let enabled: Bool = ProcessInfo.processInfo.arguments.contains("-DotNextVaultMeter")
            && UserDefaults.standard.string(forKey: "DotNextScene") == SettingsFixture.vaultMany.rawValue
        static let slowPage: Bool = enabled && ProcessInfo.processInfo.arguments.contains("-DotNextSlowVault")
        @ObservationIgnored private(set) var round: Int = 0
        @ObservationIgnored private var start: CFTimeInterval?
        @ObservationIgnored private var readsBefore: Int = 0
        @ObservationIgnored private var logins: Set<String> = []
        @ObservationIgnored private var firstRows: Int = 0
        @ObservationIgnored private var elapsed: CFTimeInterval?
        private(set) var drawnRound: Int?
        private(set) var receipt: (round: Int, line: String)?
        private let clock: () -> CFTimeInterval
        init(clock: @escaping () -> CFTimeInterval) { self.clock = clock }
        /// The real Passwords NavigationLink (including accessibility activation) is changing the stack.
        func transition(from: [SettingsPage], to: [SettingsPage]) {
            if from == [.access], to == [.access, .vault] {
                start = clock()
                round += 1
                readsBefore = VaultFixture.listReads
                logins.removeAll(keepingCapacity: true)
                firstRows = 0
                elapsed = nil
                drawnRound = nil
                receipt = nil
            } else if from == [.access, .vault], to != from {
                if to == [.access], let elapsed {
                    let total: Int = VaultFixture.listReads
                    receipt = (round, "\(round) \(elapsed) \(firstRows) \(total - readsBefore) \(total) \(logins.count)")
                }
                start = nil
                drawnRound = nil
            }
        }
        func madeLogin(_ id: String) {
            guard start != nil else { return }
            logins.insert(id)
        }
        func drew(round ticket: Int, at timestamp: CFTimeInterval) {
            guard ticket == round, let start, timestamp > start, elapsed == nil else { return }
            firstRows = logins.count
            elapsed = timestamp - start
            drawnRound = ticket
        }
    }

    extension GroupedSection {
        /// Only the populated login group's real header gets a marker, and only in this measured fixture.
        func probeVaultHeader(_ kind: VaultKind, count: Int) -> Self {
            guard VaultOpenMeter.enabled, kind == .login, count == 198 else { return self }
            var marked = self
            marked.debugHeaderProbe = AnyView(VaultHeaderStamp(round: VaultOpenMeter.shared.round).allowsHitTesting(false).accessibilityHidden(true))
            return marked
        }
    }

    /// The frame after UIKit drew the marker behind the real header. onAppear, row construction or an API
    /// completion can all precede this. This is a display-frame proxy, not an optical measurement of the screen.
    private struct VaultHeaderStamp: UIViewRepresentable {
        let round: Int
        func makeUIView(context: Context) -> Marker {
            let marker = Marker()
            marker.isOpaque = false
            marker.backgroundColor = .clear
            return marker
        }
        func updateUIView(_ view: Marker, context: Context) {
            if view.round != round {
                view.stop()
                view.round = round
                view.setNeedsDisplay()
            }
        }
        static func dismantleUIView(_ view: Marker, coordinator: Void) { view.stop() }

        final class Marker: UIView {
            var round: Int = 0
            private var link: CADisplayLink?
            private var drawnAt: CFTimeInterval = 0
            override func didMoveToWindow() {
                super.didMoveToWindow()
                if window == nil { stop() } else { setNeedsDisplay() }
            }
            override func draw(_ rect: CGRect) {
                guard window != nil, !bounds.isEmpty, round > 0, link == nil,
                      VaultOpenMeter.shared.drawnRound != round else { return }
                UIColor.label.withAlphaComponent(0.01).setFill()
                UIRectFill(CGRect(x: 0, y: 0, width: 1, height: 1))
                drawnAt = CACurrentMediaTime()
                let next = CADisplayLink(target: self, selector: #selector(frame(_:)))
                link = next
                next.add(to: .main, forMode: .common)
            }
            @objc private func frame(_ link: CADisplayLink) {
                guard let window, round == VaultOpenMeter.shared.round else { stop(); return }
                // During the push the destination's model-layer bounds can already be on screen while the
                // presented header is still off its edge. Check the presentation tree when available.
                let visible: Bool
                if let shown = layer.presentation(), let surface = window.layer.presentation() {
                    visible = shown.convert(shown.bounds, to: surface).intersects(surface.bounds)
                } else {
                    visible = convert(bounds, to: window).intersects(window.bounds)
                }
                guard link.timestamp >= drawnAt, visible else { return }
                stop()
                VaultOpenMeter.shared.drew(round: round, at: link.timestamp)
            }
            func stop() { link?.invalidate(); link = nil }
        }
    }

    /// An independent debug accessibility readout; reading it does not refresh the list or set either timestamp.
    struct VaultOpenReadout: View {
        var body: some View {
            let meter = VaultOpenMeter.shared
            Group {
                if let round = meter.drawnRound {
                    Text(verbatim: "drawn").accessibilityIdentifier("debug.vault.drawn.\(round)")
                } else if let receipt = meter.receipt {
                    Text(verbatim: receipt.line).accessibilityIdentifier("debug.vault.open.\(receipt.round)")
                }
            }
            .font(.system(size: 1)).opacity(0.01)
        }
    }
#endif
