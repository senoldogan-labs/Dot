import Foundation

/// How the command of a schedule's firing ended (item 3806). The daemon keeps it as the run's result: a first line such
/// as "[exit 1 in 5.3s]" (`tools/shell.py` `_ENDINGS`) and the output under it.
public struct CommandEnding: Sendable, Equatable {
    public enum Way: Sendable, Equatable {
        case exited(code: Int)
        /// Stopped at its time limit, its processes gone.
        case killed(afterSeconds: Int)
        /// Past its time limit, its processes not confirmed gone yet.
        case stopping(afterSeconds: Int)
    }

    public let way: Way
    /// What it printed, without the line of its end.
    public let output: String

    public init(way: Way, output: String) {
        self.way = way
        self.output = output
    }
}

/// How `run`'s command ended; `nil` for a run that is no command schedule's firing (`scheduler/command.py`
/// `command_goal` writes the goal) or whose result does not open with the line of a command's end. Pure.
public func commandEnding(of run: RunRecord) -> CommandEnding? { commandEnding(of: run, result: run.result) }

/// The same with the result an event of the run carries, which arrives before the stored run does. Pure.
func commandEnding(of run: RunRecord, result: String) -> CommandEnding? {
    guard routineSources.contains(run.source), run.goal.hasPrefix("Run the command") else { return nil }
    let parts: [Substring] = result.split(separator: "\n", maxSplits: 1, omittingEmptySubsequences: false)
    guard let way: CommandEnding.Way = commandWay(String(parts[0])) else { return nil }
    return CommandEnding(way: way, output: parts.count > 1 ? parts[1].trimmingCharacters(in: .whitespacesAndNewlines) : "")
}

private func commandWay(_ line: String) -> CommandEnding.Way? {
    if let found = line.wholeMatch(of: #/\[exit (-?\d+) in [\d.]+s\]/#), let code: Int = Int(found.1) { return .exited(code: code) }
    if let found = line.wholeMatch(of: #/\[timed out after (\d+)s and was killed\]/#), let seconds: Int = Int(found.1) {
        return .killed(afterSeconds: seconds)
    }
    if let found = line.wholeMatch(of: #/\[timed out after (\d+)s; its processes are not confirmed gone yet.*\]/#), let seconds: Int = Int(found.1) {
        return .stopping(afterSeconds: seconds)
    }
    return nil
}

/// The words of `result` the chat shows as the run's answer. A command's are what it printed: the line of its exit code is
/// the record's, not the owner's, and a failed command's whole output waits behind the end's Details (item 3806). Pure.
func saidByRun(_ run: RunRecord, result: String, done: Bool) -> String {
    guard let command: CommandEnding = commandEnding(of: run, result: result) else { return result }
    return done ? command.output : ""
}

/// Whether `run` is a command that printed nothing: its end is then said ("The task ended"), or the routine's row would
/// stand with nothing under it (item 3806). Pure.
func endedSilently(_ run: RunRecord, result: String) -> Bool {
    commandEnding(of: run, result: result)?.output.isEmpty == true
}
