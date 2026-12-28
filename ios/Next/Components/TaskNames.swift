import DotEngine
import SwiftUI

// A task an answer names by its run's id (item 4372) is drawn as its chat: the face of the bot whose chat it is, then
// the chat's title, underlined, a tap opening it (`AnswerBody`). `answerInline` marks the ids, `ReferenceText` draws a
// name in an id's place once the Mac said it, and the words stay as written until then and where it cannot say it, so
// the answer's own words, which Copy and Share take, keep the id.

/// The run's id that words of an answer name.
enum TaskRunKey: AttributedStringKey {
    typealias Value = String
    static let name: String = "dotTaskRun"
}

extension EnvironmentValues {
    /// Whether the words drawn name their tasks: a message's, once it is whole (`AnswerBody`), not a file's preview.
    @Entry var namesTasks: Bool = false
}

/// The ids `text` marks as tasks' runs, in order (pure).
func taskRuns(_ text: AttributedString) -> [String] {
    text.runs[\.taskRun].compactMap { $0.0 }
}

/// `text` with every marked id that `names` has a name for drawn as that name: the chat's title as a link to the run,
/// after its bot's face, in the words' own face where the id stood in a code span. Any other id stays as written. Pure.
func namedTasks(_ text: AttributedString, names: [String: TaskName]) -> AttributedString {
    var named: AttributedString = text
    for (id, range) in text.runs[\.taskRun].reversed() {
        guard let id, let name: TaskName = names[id], let url: URL = PhoneRunLink.url(forRun: id) else { continue }
        var label: AttributedString = AttributedString(name.title, attributes: text.runs[range.lowerBound].attributes)
        label.inlinePresentationIntent = label.inlinePresentationIntent?.subtracting(.code)
        label.link = url
        label.underlineStyle = .single
        label.referenceMark = .bot(name.agent ?? dotAgentId)
        named.replaceSubrange(range, with: label)
    }
    return named
}

/// The names of the tasks answers name (item 4372), kept while the app runs. The Mac is asked once about an id it
/// answered for, whether it knew it or not; a question that failed is asked again when words are drawn again.
@MainActor @Observable final class TaskNameBook {
    static let shared: TaskNameBook = TaskNameBook()
    private(set) var names: [String: TaskName] = [:]
    /// The ids being asked about, and those answered.
    @ObservationIgnored private var asked: Set<String> = []

    /// How many of `ids` have their name: a table's cells measure by it (`TableMeasureKey`).
    func named(_ ids: [String]) -> Int {
        ids.filter { names[$0] != nil }.count
    }

    /// Asks the Mac, in one request for each `taskNamesPerAsk` of them, about those of `ids` not asked about yet.
    func ask(_ ids: [String], api: DaemonAPI) {
        let wanted: [String] = ids.filter { !asked.contains($0) }
        guard !wanted.isEmpty else { return }
        asked.formUnion(wanted)
        // A task of its own: a row that scrolls out of sight does not cancel the question.
        Task {
            for start in stride(from: 0, to: wanted.count, by: taskNamesPerAsk) {
                let batch: [String] = Array(wanted[start..<min(start + taskNamesPerAsk, wanted.count)])
                do throws(DaemonRequestError) {
                    // A Mac with no names to say (before item 4372) is asked again later: it may be updated meanwhile.
                    guard let said: [TaskName] = try await api.taskNames(ids: batch) else {
                        asked.subtract(wanted[start...])
                        return
                    }
                    for name in said { names[name.id] = name }
                } catch {
                    asked.subtract(wanted[start...])
                    answersLogger.info("the Mac did not say what tasks are called ids=\(batch.count, privacy: .public) error=\(String(describing: error), privacy: .public)")
                    return
                }
            }
        }
    }
}

/// Asks the Mac what the tasks `ids` of the words it stands on are called: when they are drawn, when they change and
/// when the Mac is reached again.
struct AsksAboutTasks: ViewModifier {
    let ids: [String]
    @Environment(AppModel.self) private var model: AppModel?

    private struct Question: Hashable {
        let ids: [String]
        let online: Bool
    }

    func body(content: Content) -> some View {
        content.task(id: Question(ids: ids, online: !ids.isEmpty && model?.online == true)) {
            guard !ids.isEmpty, let api: DaemonAPI = model?.settingsAPI else { return }
            TaskNameBook.shared.ask(ids, api: api)
        }
    }
}
