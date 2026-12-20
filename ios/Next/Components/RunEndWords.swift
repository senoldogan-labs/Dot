import DotEngine
import Foundation

/// The words at the end of a failed run (item 3594), chosen from what the Mac sends. Pure: an ordinary failure shows
/// the plain line first, a result nothing verified says so with what to check before trying again, and the raw record
/// text stands behind one closed Details fold. `symbol` is never a success mark (`exclamationmark.triangle` /
/// `questionmark.circle`), `plain` is the Mac's `failure_reason` or nil, `advice` the unverified check line or nil,
/// and `record` the raw text unless empty or repeating the plain words.
struct FailedEndWords: Equatable {
    let title: String
    let symbol: String
    let plain: String?
    let advice: String?
    let record: String?
    let verified: Bool
}

/// The words of a failed run's end card from what the Mac sends (item 3594); `nil` for any other end, which keeps its own drawing.
func failedEndWords(
    status: String, endReason: String?, failureReason: String?, detail: String, cutOff: Bool
) -> FailedEndWords? {
    guard status == "failed", !cutOff, !endedPartial(status: status, endReason: endReason) else { return nil }
    let recorded: String = detail.trimmingCharacters(in: .whitespacesAndNewlines)
    let daemon: String? = nonEmpty(failureReason)
    if endedUnverified(status: status, endReason: endReason) {
        let title: String =
            endReason == unmetEvidence
            ? String(localized: "Not verified: the evidence is not enough", comment: "Notice at the end of a run whose goal check did not see the goal reached (item 2502)")
            : String(localized: "Not verified: Dot could not confirm all of it", comment: "Notice at the end of a run whose acts the record never showed to hold, or whose end Dot's check did not accept (items 2096 and 2249)")
        let advice: String = String(localized: "Check what already exists before you try again.", comment: "End of a run nothing verified: what to do before trying again (item 3594)")
        let repeatsReason: Bool = daemon.map { recorded == $0 } ?? false
        let record: String? = recorded.isEmpty || recorded == title || repeatsReason ? nil : recorded
        return FailedEndWords(title: title, symbol: "questionmark.circle", plain: nil, advice: advice, record: record, verified: false)
    }
    let title: String = String(localized: "The task failed", comment: "Notice at the end of a failed run")
    let plain: String? = daemon == title ? nil : daemon
    let repeatsPlain: Bool = plain.map { recorded == $0 } ?? false
    let record: String? = recorded.isEmpty || recorded == title || repeatsPlain ? nil : recorded
    return FailedEndWords(title: title, symbol: "exclamationmark.triangle", plain: plain, advice: nil, record: record, verified: true)
}

/// `text` trimmed, or `nil` when nothing is left. Pure.
private func nonEmpty(_ text: String?) -> String? {
    guard let trimmed: String = text?.trimmingCharacters(in: .whitespacesAndNewlines), !trimmed.isEmpty else { return nil }
    return trimmed
}
