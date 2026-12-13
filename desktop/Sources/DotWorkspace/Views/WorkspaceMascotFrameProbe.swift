import AppKit
import SwiftUI

/// The split view can give its columns different hosting views. Their probes and the overlay probe
/// report into the same AppKit window space without forwarding a SwiftUI preference between hosts.
struct WorkspaceMascotFrameProbe: NSViewRepresentable {
    let frame: WorkspaceMascotFrame
    let input: WorkspaceMascotInput

    func makeNSView(context: Context) -> Probe {
        let probe = Probe(frame: .zero)
        probe.configure(frame, input: input)
        return probe
    }

    func updateNSView(_ probe: Probe, context: Context) {
        probe.configure(frame, input: input)
    }

    static func dismantleNSView(_ probe: Probe, coordinator: ()) {
        probe.detach()
    }

    final class Probe: NSView {
        private var slot: WorkspaceMascotFrame?
        private weak var input: WorkspaceMascotInput?
        private var reportID = UUID()
        private var pendingReport: Task<Void, Never>?

        func configure(_ slot: WorkspaceMascotFrame, input: WorkspaceMascotInput) {
            if self.slot != slot || self.input !== input {
                detach()
                self.slot = slot
                self.input = input
                observeFrames()
            }
            reportSoon()
        }

        func detach() {
            stopReporting()
            input = nil
            slot = nil
        }

        private func stopReporting() {
            NotificationCenter.default.removeObserver(self)
            pendingReport?.cancel()
            pendingReport = nil
            let retiring = reportID
            reportID = UUID()
            if let slot, let input {
                Task { @MainActor in input.retire(slot, probe: retiring) }
            }
        }

        override func viewWillMove(toWindow newWindow: NSWindow?) {
            if window !== newWindow { stopReporting() }
            super.viewWillMove(toWindow: newWindow)
        }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observeFrames()
            reportSoon()
        }

        override func viewDidMoveToSuperview() {
            super.viewDidMoveToSuperview()
            observeFrames()
            reportSoon()
        }

        override func layout() {
            super.layout()
            reportSoon()
        }

        private func observeFrames() {
            let notices = NotificationCenter.default
            notices.removeObserver(self)
            guard input != nil, let window else { return }
            // The column can move on a divider drag without the spacer itself being laid out again.
            var ancestor: NSView? = self
            while let view = ancestor {
                notices.addObserver(self, selector: #selector(frameChanged(_:)),
                                    name: NSView.frameDidChangeNotification, object: view)
                notices.addObserver(self, selector: #selector(frameChanged(_:)),
                                    name: NSView.boundsDidChangeNotification, object: view)
                ancestor = view.superview
            }
            notices.addObserver(self, selector: #selector(frameChanged(_:)),
                                name: NSWindow.didResizeNotification, object: window)
        }

        @objc private func frameChanged(_ notification: Notification) { reportSoon() }

        private func reportSoon() {
            guard pendingReport == nil, window != nil, input != nil else { return }
            // Read after AppKit's current layout pass, rather than mutating SwiftUI during updateNSView.
            pendingReport = Task { @MainActor [weak self] in
                guard !Task.isCancelled, let self else { return }
                self.pendingReport = nil
                guard let window = self.window, let slot = self.slot else { return }
                self.input?.report(self.convert(self.bounds, to: nil), frame: slot,
                                   window: ObjectIdentifier(window), probe: self.reportID)
            }
        }
    }
}
