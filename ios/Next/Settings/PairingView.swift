import DotEngine
import DotLook
import SwiftUI
import UIKit

/// The first run (PLAN §4.3, the lead's order of 2026-11-25): Dot's face, a title and one line; the primary way is the
/// camera on the code Dot Pair shows on the Mac (`dotnext://pair?host=…&code=…`, which fills both and pairs on
/// one tap; the address code fills the address alone), the second way the typed code. A link opened from elsewhere waits
/// for the same one tap. Each failure says what to do, and the last address is remembered. On a Mac (item 4412) the
/// fields stand at once and there is no scan: the camera does not see the Mac's own screen, and Dot Pair's Copy link
/// fills both.
struct PairingView: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var address: String = UserDefaults.standard.string(forKey: "lastPairAddress") ?? ""
    @State private var code: String = ""
    @State private var typing: Bool = ProcessInfo.processInfo.isiOSAppOnMac
    @State private var working: Bool = false
    @State private var problem: PairingProblem?
    @State private var scanning: Bool = false
    @FocusState private var focus: Field?

    enum Field: Hashable {
        case address
        case code
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: Space.xl) {
                    // What just happened comes before how to pair (item 3884).
                    if model.tapNotOpened {
                        Notice(
                            tone: .info,
                            message: String(
                                localized: "Pair this iPhone with your Mac first. The link or notification you tapped was not opened.",
                                comment: "Pairing screen: a tap made while not paired is not kept"),
                            dismiss: { model.dismissTapNotOpened() })
                    }
                    VStack(spacing: Space.m) {
                        DotFace(size: 72)
                        Text(String(localized: "Pair with your Mac", comment: "Title of the pairing screen")).dotRole(.screenTitle).foregroundStyle(Tone.text)
                            .multilineTextAlignment(.center)
                        Text(String(localized: "Open Dot Pair on your Mac for a code.", comment: "Pairing screen: the one line under the title"))
                            .textRole(.body).foregroundStyle(Tone.secondary).multilineTextAlignment(.center)
                    }
                    .padding(.top, Space.xxl)
                    if let waiting = model.pairingStartWaiting, case .link(let host, let linkCode) = waiting {
                        linkCard(host: host, code: linkCode)
                    } else {
                        ways
                    }
                    if let problem { problemBlock(problem) }
                }
                .padding(Space.gutter)
                .readableColumn()
            }
            .scrollDismissesKeyboard(.interactively)
            .background(Tone.ground)
            .sheet(isPresented: $scanning) {
                QRScanSheet { start in
                    switch start {
                    case .link: model.pairingStartWaiting = start
                    case .address(let host):
                        address = host.name
                        typing = true
                        focus = .code
                    }
                }
            }
            .onChange(of: model.pairingStartWaiting) { _, start in takeAddress(start) }
            // A link opened before this screen came (a refused key forgotten for it, item 2187) is taken as it appears.
            .onAppear { takeAddress(model.pairingStartWaiting) }
            // Dot Pair's whole link pasted where the address goes (item 4412) is the link opened.
            .onChange(of: address) { _, typed in
                guard let start = pairingStart(typed), case .link(let host, _) = start else { return }
                address = host.name
                problem = nil
                model.pairingStartWaiting = start
            }
            .toolbar(.hidden, for: .navigationBar)
        }
    }

    /// An address-only start fills the address and opens the fields; a link with a code stays for its card.
    private func takeAddress(_ start: PairingStart?) {
        guard case .address(let host) = start else { return }
        address = host.name
        typing = true
        model.pairingStartWaiting = nil
    }

    /// The two ways: scan (primary) and type (secondary, which opens the fields).
    @ViewBuilder private var ways: some View {
        VStack(spacing: Space.s) {
            if !ProcessInfo.processInfo.isiOSAppOnMac {
                Button { scanning = true } label: { AppLabel(String(localized: "Scan the code on your Mac", comment: "Pairing screen: the primary way, the camera on the Mac's code"), systemImage: "qrcode.viewfinder", textStyle: .body).frame(maxWidth: .infinity) }
                    .buttonStyle(PrimaryButtonStyle())
            }
            if !typing {
                Button {
                    typing = true
                    focus = address.isEmpty ? .address : .code
                } label: {
                    Text(String(localized: "Enter the code", comment: "Pairing screen: the second way, typing the address and the code")).frame(maxWidth: .infinity)
                }
                .buttonStyle(SecondaryButtonStyle())
            }
        }
        if typing {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                GroupedSection(
                    header: String(localized: "Your Mac's address", comment: "Pairing screen section: the Mac's address"),
                    footer: ProcessInfo.processInfo.isiOSAppOnMac
                        ? String(localized: "In Dot Pair, choose Copy link and paste it here.", comment: "Pairing screen on a Mac: where the address is")
                        : String(localized: "Scan the QR code in Dot Pair to fill in the .ts.net address.", comment: "Pairing screen: where the address is")
                ) {
                    TextField(String(localized: "mac.your-tailnet.ts.net", comment: "Pairing screen: placeholder of the Mac's address field"), text: $address)
                        .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL).textContentType(.URL)
                        .focused($focus, equals: .address).submitLabel(.next).onSubmit { focus = .code }
                        .textRole(.body).padding(Space.groupedGutter)
                        .accessibilityLabel(String(localized: "The Mac's address", comment: "VoiceOver: the pairing screen's address field"))
                }
                GroupedSection(
                    header: String(localized: "Sign-in code", comment: "Pairing screen section: the 8-character code"),
                    footer: String(localized: "8 letters and digits, good for 10 minutes and once.", comment: "Pairing screen: what the code is")
                ) {
                    TextField(String(localized: "7KQ2-M9XD", comment: "Pairing screen: placeholder of the code field"), text: $code)
                        .textInputAutocapitalization(.characters).autocorrectionDisabled().textContentType(.oneTimeCode)
                        .font(.system(.title3, design: .monospaced))
                        .focused($focus, equals: .code).submitLabel(.go).onSubmit { Task { await pair(address: address, code: code) } }
                        .padding(Space.groupedGutter)
                        .accessibilityLabel(String(localized: "Sign-in code", comment: "Pairing screen section: the 8-character code"))
                }
                Button {
                    Task { await pair(address: address, code: code) }
                } label: {
                    HStack(spacing: Space.s) {
                        if working { ProgressView().tint(Tone.onAction) }
                        Text(working ? String(localized: "Pairing…", comment: "Pairing screen: the pairing is under way") : String(localized: "Pair", comment: "Pairing screen: the button that pairs the phone"))
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(working || address.trimmingCharacters(in: .whitespaces).isEmpty || normalizedPairingCode(code) == nil)
            }
        }
    }

    /// A pair link (scanned or opened) waits for one tap.
    private func linkCard(host: DaemonHost, code linkCode: String) -> some View {
        VStack(spacing: Space.m) {
            VStack(spacing: Space.xxs) {
                Text(host.name).textRole(.headline).foregroundStyle(Tone.text).multilineTextAlignment(.center)
                Text(String(localized: "Code \(String(linkCode.prefix(4)))-\(String(linkCode.suffix(4)))", comment: "Pairing screen: the code a link carries"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary).monospaced()
            }
            .frame(maxWidth: .infinity)
            .padding(Space.l)
            .background(Tone.card, in: rounded(Radius.section))
            Button {
                Task { await pair(address: host.origin.absoluteString, code: linkCode) }
            } label: {
                HStack(spacing: Space.s) {
                    if working { ProgressView().tint(Tone.onAction) }
                    Text(working ? String(localized: "Pairing…", comment: "Pairing screen: the pairing is under way") : String(localized: "Pair with this Mac", comment: "Pairing screen: one tap pairs with a link's Mac"))
                }
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(PrimaryButtonStyle())
            .disabled(working)
            Button {
                model.pairingStartWaiting = nil
                problem = nil
            } label: {
                Text(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits")).frame(maxWidth: .infinity)
            }
            .buttonStyle(SecondaryButtonStyle())
            .disabled(working)
        }
    }

    private func problemBlock(_ problem: PairingProblem) -> some View {
        VStack(alignment: .leading, spacing: Space.s) {
            Notice(tone: .failure, message: pairingWords(problem), dismiss: { self.problem = nil })
            if case .reach(.nameNotFound) = problem {
                Button { openTailscale() } label: {
                    Text(String(localized: "Open Tailscale", comment: "Pairing screen: opens the Tailscale app")).frame(maxWidth: .infinity)
                }
                    .buttonStyle(SecondaryButtonStyle())
            }
        }
    }

    /// Tailscale's app, or its App Store page when it is not on this iPhone.
    private func openTailscale() {
        guard let app = URL(string: "tailscale://"), let store = URL(string: "https://apps.apple.com/app/tailscale/id1470499037") else { return }
        UIApplication.shared.open(app) { opened in
            if !opened { UIApplication.shared.open(store) }
        }
    }

    private func pair(address: String, code: String) async {
        guard !working else { return }
        working = true
        problem = await model.pair(address: address, code: code)
        working = false
        UINotificationFeedbackGenerator().notificationOccurred(problem == nil ? .success : .error)
    }
}

/// What to do about a failed pairing, in one line.
func pairingWords(_ problem: PairingProblem) -> String {
    switch problem {
    case .address(.notHTTPS):
        String(localized: "The address must start with https://, or have no prefix at all.", comment: "Pairing error: not https")
    case .address(.notTailnet(let host)):
        ProcessInfo.processInfo.isiOSAppOnMac
            ? String(localized: "\(host) is not a .ts.net address. Copy the link in Dot Pair.", comment: "Pairing error on a Mac: the address is not under ts.net; the argument is the host")
            : String(localized: "\(host) is not a .ts.net address. Scan the QR code in Dot Pair.", comment: "Pairing error: the address is not under ts.net; the argument is the host")
    case .address(.hasPort), .address(.hasPath), .address(.hasCredentials), .address(.malformed), .address(.empty), .address(.notBuildHost):
        String(localized: "Type your Mac's address on your Tailscale network, like mac.your-tailnet.ts.net.", comment: "Pairing error: the address is not a tailnet address")
    case .pairing(.malformedCode): String(localized: "The code is 8 letters and digits.", comment: "Pairing error: the code has the wrong length")
    case .pairing(.codeWrong):
        String(localized: "Wrong code, or the code is used or out of date. Check Dot Pair on your Mac.", comment: "Pairing error: the daemon gives the same refusal for a wrong, used or out-of-date code")
    case .pairing(.codeRefused(let triesLeft)):
        String(localized: "Wrong code. Check Dot Pair on your Mac. Tries left: \(triesLeft).", comment: "Pairing error: an older daemon said the code was wrong and tries are left; the argument is how many")
    case .pairing(.codeGone):
        String(localized: "That code no longer works. Use the new code in Dot Pair on your Mac.", comment: "Pairing error: an older daemon said the code is used, used up or out of date")
    case .pairing(.tooManyTries):
        String(localized: "Too many tries. Wait a minute, then try again.", comment: "Pairing error: wrong tries backed off the source or the daemon for a short while")
    case .pairing(.networkFailed):
        String(localized: "This iPhone has no network connection. Check Wi-Fi or mobile data and Tailscale, then try again.", comment: "Pairing error: this phone has no network")
    case .pairing(.daemonFault):
        String(localized: "Dot on your Mac answered with a fault. Try again; if it stays, restart Dot on your Mac.", comment: "Pairing error: Dot on the Mac faulted")
    case .pairing(.tooManyPhones):
        String(localized: "Phone limit reached. Remove a phone in Dot Pair on your Mac, then try again.", comment: "Pairing error: the Mac holds keys for as many phones as it takes")
    case .pairing(.daemonTooOld):
        String(localized: "Update Dot on your Mac: it is too old for this app.", comment: "Pairing error: the Mac's Dot lacks the sync calls")
    case .pairing(.notYourDot):
        String(localized: "This address did not prove this phone's key", comment: "The saved address did not prove it holds this phone's key, so the key was not sent: moved, or this phone was removed on the Mac")
    case .pairing(.unreachable):
        String(localized: "Your Mac could not be reached. Check that it is on and connected to your Tailscale network.", comment: "Pairing error: no answer from the Mac")
    case .pairing(.keychain):
        String(localized: "The key could not be kept on this phone.", comment: "Pairing error: the Keychain refused to keep the key")
    case .reach(let hop): problemWords(hop)
    }
}
