import AppKit
import PairCore
import SwiftUI

/// The window's one panel: the engine's state, the pairing code, the Mac-only grants and the paired phones.
struct PairPanel: View {
    let model: PairModel
    @State private var copied: Bool = false
    @State private var removing: PairedPhone?

    private var words: Words { model.words }

    var body: some View {
        VStack(spacing: 18) {
            header
            stopControl
            if let place: SetupPlace = model.setup.place, model.engine == .up {
                SetupScreen(setup: model.setup, passwords: model.passwords, place: place)
            } else {
                if model.engine == .up {
                    FaceKeyCard(model: model.faceKeys)
                }
                center
                if let failure: StepFailure = model.failure {
                    failureCard(failure)
                }
                if let grants = model.grants, let pane = firstMissingPane(grants), model.engine == .up {
                    grantRow(pane: pane, count: grants.missingCount)
                }
                if model.engine == .up {
                    phoneList
                    setupRow
                }
            }
            if let problem: String = model.problem {
                Text(problem)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(3)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("pair.problem")
            }
        }
        .padding(22)
        .frame(width: 360)
        .glassEffect(.regular, in: .rect(cornerRadius: 32))
        .padding(12)
        .confirmationDialog(
            removing.map { "\(words.remove) \($0.name)?" } ?? "",
            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
            presenting: removing
        ) { phone in
            Button(words.remove, role: .destructive) {
                let id: String = phone.id
                model.act { try await $0.removePhone(id: id) }
            }
            Button(words.cancel, role: .cancel) {}
        } message: { _ in
            Text(words.removeAsk)
        }
    }

    // MARK: Header

    private var statusText: String {
        switch model.engine {
        case .unknown: words.checking
        case .up: runningLine(words: words, phones: model.phones.count)
        case .notRunning: words.engineDown
        case .failing: words.engineFailing
        }
    }

    private var lampColor: Color {
        switch model.engine {
        case .unknown: .secondary
        case .up: .green
        case .notRunning: .red
        case .failing: .orange
        }
    }

    private var header: some View {
        HStack(spacing: 12) {
            Circle()
                .fill(lampColor)
                .frame(width: 10, height: 10)
                .shadow(color: lampColor.opacity(0.8), radius: 5)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text("Dot").font(.title3.weight(.semibold))
                    Text(Host.current().localizedName ?? "")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }
                Text(statusText)
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .accessibilityIdentifier("pair.status")
            }
            Spacer(minLength: 0)
            Button {
                NSApp.terminate(nil)
            } label: {
                Image(systemName: "xmark").font(.body.weight(.semibold)).frame(width: 30, height: 30)
            }
            .buttonStyle(.glass)
            .buttonBorderShape(.circle)
            .help(words.close)
            .accessibilityLabel(words.close)
            .accessibilityIdentifier("pair.close")
        }
    }

    /// Always reachable from this Mac, even if pairing or the phone's connection is unavailable.
    @ViewBuilder private var stopControl: some View {
        VStack(alignment: .leading, spacing: 6) {
            switch model.stop {
            case .confirming:
                Text(words.stopAsk).font(.callout)
                HStack {
                    Button(words.cancel) { model.cancelStop() }
                    Button(words.stopAll, role: .destructive) { Task { await model.confirmStop() } }
                        .accessibilityIdentifier("pair.confirmStop")
                }
            case .sending:
                ProgressView(words.stopping)
            case .idle, .confirmed, .failed:
                Button(words.stopAll) { model.requestStop() }
                    .accessibilityIdentifier("pair.stopAll")
                if case .confirmed(let at) = model.stop {
                    Text(String(format: words.stopConfirmed, at.formatted(date: .omitted, time: .shortened))).font(.caption)
                } else if case .failed(let reason) = model.stop {
                    Text(reason).font(.callout).textSelection(.enabled)
                        .accessibilityIdentifier("pair.stopError")
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// What the last press could not do, and Tailscale's page when that is what it waits for.
    private func failureCard(_ failure: StepFailure) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(failure.message)
                .font(.callout)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("pair.failure")
            if let page: URL = failure.page {
                Button(words.allowTailscale) { NSWorkspace.shared.open(page) }
                    .buttonStyle(.glassProminent)
                    .accessibilityIdentifier("pair.allowTailscale")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: Center

    @ViewBuilder private var center: some View {
        switch model.step {
        case .checking:
            ProgressView().controlSize(.large).frame(height: 160)
        case .engineDown:
            stepCard(symbol: "power", why: words.engineDown, action: words.startEngine) { model.startEngine() }
        case .engineFailing:
            stepCard(symbol: "exclamationmark.triangle", why: words.engineFailing, action: words.restartEngine) {
                model.restartEngine()
            }
        case .installTailscale:
            stepCard(symbol: "arrow.down.app", why: words.installTailscaleWhy, action: words.installTailscale) {
                model.act { try await $0.openTailscale() }
            }
        case .signInTailscale:
            stepCard(symbol: "person.crop.circle", why: words.signInTailscaleWhy, action: words.signInTailscale) {
                model.act { try await $0.openTailscale() }
            }
        case .setUpTailscale:
            stepCard(symbol: "network", why: words.setUpWhy, action: words.setUp) {
                model.act { try await $0.setUpTailscale() }
            }
        case .restartEngine:
            stepCard(symbol: "arrow.clockwise", why: words.restartNeeded, action: words.restartEngine) {
                model.act { try await $0.restart() }
            }
        case .ready:
            if let phone: PairedPhone = model.justPaired {
                pairedCard(phone)
            } else {
                codeCard
            }
        }
    }

    private func stepCard(symbol: String, why: String, action: String, run: @escaping () -> Void) -> some View {
        VStack(spacing: 14) {
            Image(systemName: symbol)
                .font(.system(size: 34, weight: .regular))
                .foregroundStyle(.secondary)
                .frame(width: 72, height: 72)
                .glassEffect(.regular, in: .circle)
            Text(why)
                .font(.callout)
                .multilineTextAlignment(.center)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Button(action: run) {
                Text(action)
                    .opacity(model.busy ? 0 : 1)
                    .overlay { if model.busy { ProgressView().controlSize(.small) } }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 4)
            }
            .buttonStyle(.glassProminent)
            .controlSize(.large)
            .disabled(model.busy)
            .accessibilityIdentifier("pair.step")
        }
        .padding(.vertical, 8)
    }

    private var codeCard: some View {
        VStack(spacing: 12) {
            ZStack {
                RoundedRectangle(cornerRadius: 26, style: .continuous).fill(.white)
                if let link: String = model.link, let image: NSImage = qrImage(link, side: 196) {
                    Image(nsImage: image)
                        .interpolation(.none)
                        .resizable()
                        .frame(width: 196, height: 196)
                        .accessibilityIdentifier("pair.qr")
                } else {
                    ProgressView()
                }
            }
            .frame(width: 228, height: 228)
            Text(words.scanWithCamera)
                .font(.callout)
                .foregroundStyle(.secondary)
            if let code: PairingCode = model.code {
                HStack(spacing: 8) {
                    Text(code.code)
                        .font(.system(.title3, design: .rounded).weight(.semibold))
                        .tracking(2)
                        .textSelection(.enabled)
                        .accessibilityIdentifier("pair.code")
                    Text(clockText(seconds: model.secondsLeft))
                        .font(.callout.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }
            GlassEffectContainer(spacing: 10) {
                HStack(spacing: 10) {
                    Button {
                        Task { await model.issueCode() }
                    } label: {
                        Label(words.newCode, systemImage: "arrow.clockwise").frame(maxWidth: .infinity)
                    }
                    .accessibilityIdentifier("pair.newCode")
                    Button {
                        guard let link: String = model.link else { return }
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(link, forType: .string)
                        copied = true
                        Task {
                            try? await Task.sleep(for: .seconds(2))
                            copied = false
                        }
                    } label: {
                        Label(copied ? words.copied : words.copyLink, systemImage: copied ? "checkmark" : "link")
                            .frame(maxWidth: .infinity)
                    }
                    .accessibilityIdentifier("pair.copyLink")
                }
                .buttonStyle(.glass)
                .foregroundStyle(.primary)
                .controlSize(.large)
            }
        }
    }

    private func pairedCard(_ phone: PairedPhone) -> some View {
        VStack(spacing: 12) {
            Image(systemName: "checkmark")
                .font(.system(size: 44, weight: .semibold))
                .foregroundStyle(.green)
                .frame(width: 110, height: 110)
                .glassEffect(.regular.tint(.green.opacity(0.25)), in: .circle)
            Text(words.paired).font(.title3.weight(.semibold))
            Text(phone.name).font(.callout).foregroundStyle(.secondary)
        }
        .frame(height: 260)
        .accessibilityIdentifier("pair.paired")
    }

    // MARK: Grants and phones

    private func grantRow(pane: String, count: Int) -> some View {
        HStack(spacing: 10) {
            Image(systemName: "rectangle.dashed.badge.record").foregroundStyle(.orange)
            Text(count == 1 ? words.oneMissingGrant : words.missingGrants.replacingOccurrences(of: "%d", with: String(count)))
                .font(.callout)
            Spacer(minLength: 0)
            Button(words.grant) {
                model.act { try await $0.askGrant(pane: pane) }
            }
            .buttonStyle(.glass)
            .accessibilityIdentifier("pair.grant")
        }
        .padding(12)
        .glassEffect(.regular, in: .rect(cornerRadius: 18))
    }

    /// The way to the things only this Mac can set up, under the pairing part.
    private var setupRow: some View {
        Button {
            model.setup.show(.list)
        } label: {
            HStack(spacing: 10) {
                Image(systemName: "gearshape").foregroundStyle(.secondary)
                Text(words.setup.title).font(.callout)
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            }
            .padding(12)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 18))
        .accessibilityIdentifier("pair.setup")
    }

    private var phoneList: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(words.phones)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            if model.phones.isEmpty {
                Text(words.noPhones).font(.callout).foregroundStyle(.secondary)
            }
            ForEach(model.phones) { phone in
                HStack(spacing: 10) {
                    Image(systemName: "iphone").foregroundStyle(.secondary)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(phone.name).font(.callout).lineLimit(1)
                        if let used: Double = phone.lastUsedAt {
                            Text(Date(timeIntervalSince1970: used), style: .relative)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                    Spacer(minLength: 0)
                    Button {
                        removing = phone
                    } label: {
                        Image(systemName: "minus.circle")
                    }
                    .buttonStyle(.borderless)
                    .foregroundStyle(.secondary)
                    .help(words.remove)
                    .accessibilityLabel(words.remove)
                }
                .accessibilityIdentifier("pair.phone")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
