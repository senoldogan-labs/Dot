import PairCore
import SwiftUI

/// A phone's Face ID that waits (item 3947): trusted here while no phone's is, or when it is
/// the key of a phone that was paired again, else approved on the trusted phone.
struct FaceKeyCard: View {
    let model: FaceKeyModel

    private var words: FaceWords { model.words.faces }

    var body: some View {
        if model.card != nil || model.trustedName != nil || model.problem != nil {
            VStack(alignment: .leading, spacing: 10) {
                Label(words.title, systemImage: "faceid")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                content
                if let name: String = model.trustedName {
                    line(words.trusted.replacingOccurrences(of: "%@", with: name), identifier: "face.trusted")
                }
                if let problem: String = model.problem {
                    line(problem, identifier: "face.problem")
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .glassEffect(.regular, in: .rect(cornerRadius: 18))
        }
    }

    @ViewBuilder private var content: some View {
        switch model.card {
        case .trust(let offers):
            ForEach(offers) { offer in
                offered(offer)
            }
        case .approveOnPhone(let offers, let approvers):
            line(
                words.approveOnPhone.replacingOccurrences(of: "%1$@", with: namesWithCodes(offers))
                    .replacingOccurrences(of: "%2$@", with: approvers.joined(separator: ", ")),
                identifier: "face.approveOnPhone"
            )
        case .pairAgain(let offers):
            line(words.pairAgain.replacingOccurrences(of: "%@", with: names(offers)), identifier: "face.pairAgain")
        case .noApprover(let offers):
            line(words.noApprover.replacingOccurrences(of: "%@", with: names(offers)), identifier: "face.noApprover")
        case nil:
            EmptyView()
        }
    }

    private func offered(_ offer: FaceOffer) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(offer.name).font(.title3.weight(.semibold)).lineLimit(1)
            Text(
                words.waitingSince.replacingOccurrences(
                    of: "%@",
                    with: Date(timeIntervalSince1970: offer.key.addedAt).formatted(date: .abbreviated, time: .shortened))
            )
            .font(.caption)
            .foregroundStyle(.secondary)
            if let code: String = offer.code {
                trustable(offer, code: code)
            } else {
                line(words.notAKey, identifier: "face.notAKey")
            }
        }
    }

    /// The code to compare with the phone's, above the button that trusts its key.
    @ViewBuilder private func trustable(_ offer: FaceOffer, code: String) -> some View {
        Text(code)
            .font(.system(.title, design: .monospaced).weight(.semibold))
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .textSelection(.enabled)
            .accessibilityIdentifier("face.code")
        line(words.notTrusted, identifier: "face.notTrusted")
        Button {
            Task { await model.trust(offer) }
        } label: {
            Text(words.trust).frame(maxWidth: .infinity).padding(.vertical, 4)
        }
        .buttonStyle(.glassProminent)
        .controlSize(.large)
        .disabled(model.busy)
        .accessibilityIdentifier("face.trust")
    }

    /// The code goes with the name where another phone approves: that phone shows it too.
    private func namesWithCodes(_ offers: [FaceOffer]) -> String {
        offers.map { offer in offer.code.map { "\(offer.name) (\($0))" } ?? offer.name }.joined(separator: ", ")
    }

    private func names(_ offers: [FaceOffer]) -> String {
        offers.map(\.name).joined(separator: ", ")
    }

    private func line(_ text: String, identifier: String) -> some View {
        Text(text)
            .font(.callout)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier(identifier)
    }
}
