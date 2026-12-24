import DotEngine
import Foundation

/// The words at the end of a failed run (item 3594), chosen from what the Mac sends. Pure: an ordinary failure shows
/// the plain line first, a result nothing verified says so with what to check before trying again, and the raw record
/// text stands behind one closed Details fold. `plain` is the Mac's `failure_reason` in the app's language or nil,
/// `advice` the unverified check line or nil, and `record` the raw text unless empty or repeating the plain words; of a
/// result nothing verified, the check's reason alone (`checkReason`).
struct FailedEndWords: Equatable {
    let title: String
    let plain: String?
    let advice: String?
    let record: String?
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
        let record: String? = recorded == title || repeatsReason ? nil : checkReason(recorded)
        return FailedEndWords(title: title, plain: nil, advice: advice, record: record)
    }
    let title: String = String(localized: "The task failed", comment: "Notice at the end of a failed run")
    let plain: String? = daemon == title ? nil : daemon
    let repeatsPlain: Bool = plain.map { recorded == $0 } ?? false
    let record: String? = recorded.isEmpty || recorded == title || repeatsPlain ? nil : recorded
    return FailedEndWords(title: title, plain: plain.map(failureReasonWords), advice: nil, record: record)
}

/// The goal check's reason from the note the Mac recorded (item 4040): without the daemon's fixed English openings
/// (`agent/loop.py`), which stood in front of a reason written in the owner's language. `nil` when nothing else is said.
/// Pure.
func checkReason(_ note: String) -> String? {
    let openings: [String] = [
        "^the evidence is not sufficient(\\. |$)",
        "^the goal cannot be reached from here\\. ",
        "^the goal is still not reached after [0-9]+ rounds of further work\\. ",
        "^the goal is not reached, and the run's limit is reached\\. ",
    ]
    var reason: String = note
    for opening: String in openings {
        reason = reason.replacingOccurrences(of: opening, with: "", options: .regularExpression)
    }
    return nonEmpty(reason)
}

/// What a failed command schedule says (item 3806): how the command ended in words, never its raw "[exit 1 in 5.3s]", with
/// its output behind Details. Pure.
func commandEndWords(_ ending: CommandEnding) -> FailedEndWords {
    let plain: String =
        switch ending.way {
        case .exited(let code):
            String(localized: "The command ended with exit code \(code).", comment: "End of a scheduled command that failed; the argument is its exit code")
        case .killed(let seconds):
            String(localized: "The command ran longer than \(seconds) seconds and was stopped.", comment: "End of a scheduled command that was stopped at its time limit; the argument is the limit")
        case .stopping(let seconds):
            String(localized: "The command ran longer than \(seconds) seconds, and Dot is still stopping it.", comment: "End of a scheduled command stopped at its time limit whose processes are not gone yet; the argument is the limit")
        }
    return FailedEndWords(
        title: String(localized: "The task failed", comment: "Notice at the end of a failed run"), plain: plain, advice: nil,
        record: nonEmpty(ending.output))
}

/// The Mac's line of why a run failed, in the app's language: the fixed sentences of `store/endings.py`
/// (`_FAILURE_LINES`, `_service_line`, `FAILURE_UNRECORDED`), which come in English (item 3806). `test_endings.py` fails
/// when one of them is missing here. Any other line is the run's own words and stays as it is. Pure.
func failureReasonWords(_ line: String) -> String {
    switch line {
    case "Not verified: Dot could not confirm all of it.":
        String(localized: "Not verified: Dot could not confirm all of it.", comment: "Why a run failed: Dot could not confirm its result")
    case "Not verified: the evidence is not enough.":
        String(localized: "Not verified: the evidence is not enough.", comment: "Why a run failed: the goal check did not see enough evidence")
    case "Partly done: an outcome the request asked for was not delivered.":
        String(localized: "Partly done: an outcome the request asked for was not delivered.", comment: "Why a run failed: part of the request is missing")
    case "The model declined this task.":
        String(localized: "The model declined this task.", comment: "Why a run failed: its model refused the task")
    case "Dot restarted while this task worked.":
        String(localized: "Dot restarted while this task worked.", comment: "Run end card: a restart of Dot cut the run off")
    case "The command that drove this run died while it was active.":
        String(localized: "The command that drove this run died while it was active.", comment: "Why a run failed: the Terminal command that drove it died")
    case "The run failed without a recorded reason.":
        String(localized: "The run failed without a recorded reason.", comment: "Why a run failed: nothing was recorded")
    case "Dot could not connect to the AI service. Check the connection, then send a message here to go on.":
        String(localized: "Dot could not connect to the AI service. Check the connection, then send a message here to go on.", comment: "Why a run failed: no connection to the model's service")
    case "The AI service didn't accept its key. Check it in Settings › AI services, then send another message here to continue.":
        String(localized: "The AI service didn't accept its key. Check it in Settings › AI services, then send another message here to continue.", comment: "Why a run failed: the model service refused the key")
    case "The account reached its limit for now. Send a message here later to go on, or choose another model.":
        String(localized: "The account reached its limit for now. Send a message here later to go on, or choose another model.", comment: "Why a run failed: the account's rate or usage limit")
    case "The account's balance or plan does not pay for this model. Top it up on the service's site, or choose another model, then send a message here to go on.":
        String(localized: "The account's balance or plan does not pay for this model. Top it up on the service's site, or choose another model, then send a message here to go on.", comment: "Why a run failed: the account cannot pay for the model")
    case "Your Claude plan reached its limit for now. Continue here after it resets, or choose another model.":
        String(localized: "Your Claude plan reached its limit for now. Continue here after it resets, or choose another model.", comment: "Why a run failed: the usage limit of the owner's Claude plan")
    case "The service had a fault of its own. Send a message here in a while to go on.":
        String(localized: "The service had a fault of its own. Send a message here in a while to go on.", comment: "Why a run failed: the model service had an error")
    case "The service refused the request. Choose another model, or send a message here later to go on.":
        String(localized: "The service refused the request. Choose another model, or send a message here later to go on.", comment: "Why a run failed: the model service refused the request")
    default: line
    }
}

/// `text` trimmed, or `nil` when nothing is left. Pure.
private func nonEmpty(_ text: String?) -> String? {
    guard let trimmed: String = text?.trimmingCharacters(in: .whitespacesAndNewlines), !trimmed.isEmpty else { return nil }
    return trimmed
}

/// When a task that the plan's limit ended goes on by itself (item 4066): the time, and the day when it is not today.
func goesOnWords(at moment: Date, now: Date, format: TimestampFormat, locale: Locale) -> String {
    let clock: String = clockWords(moment, format: format, locale: locale)
    guard !Calendar.current.isDate(moment, inSameDayAs: now) else {
        return String(localized: "Dot goes on by itself at \(clock).", comment: "Usage limit card: when the task goes on by itself; the argument is the clock time")
    }
    let day: String = moment.formatted(Date.FormatStyle(locale: locale).weekday(.wide))
    return String(
        localized: "Dot goes on by itself on \(day) at \(clock).",
        comment: "Usage limit card: when the task goes on by itself on another day; the arguments are the weekday and the clock time")
}
