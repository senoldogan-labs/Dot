import SwiftUI

/// Where reading the page of runs before those a chat holds stands ("Load earlier activity").
enum EarlierLoad: Equatable {
    case idle
    case loading
    case failed
}

/// The quiet pill above a long chat's oldest turn that reads the page of runs before it (as the reference app's "Load earlier
/// activity", and the web's `.load-earlier`): centred, in the secondary words, a hairline around it. While the page is
/// read it says so and takes no tap; a failed read says so, and a tap tries again.
struct LoadEarlierPill: View {
    let state: EarlierLoad
    let load: () -> Void

    var body: some View {
        Button(action: load) {
            HStack(spacing: Space.xs) {
                if state == .loading {
                    ProgressView().controlSize(.mini)
                } else {
                    Image(systemName: state == .failed ? "arrow.clockwise" : "chevron.up").imageScale(.small)
                }
                Text(words).textRole(.footnote)
            }
            .foregroundStyle(Tone.secondary)
            .padding(.horizontal, Space.m)
            .frame(minHeight: Metric.hit)
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .disabled(state == .loading)
        .frame(maxWidth: .infinity)
        .accessibilityIdentifier("chat.loadEarlier")
    }

    private var words: String {
        switch state {
        case .idle: String(localized: "Load earlier activity", comment: "Pill above a long chat's oldest message: reads the messages before it")
        case .loading: String(localized: "Loading earlier activity…", comment: "The load-earlier pill while the older messages are read")
        case .failed: String(localized: "Earlier activity could not be loaded. Try again", comment: "The load-earlier pill after the read failed; a tap tries again")
        }
    }
}
