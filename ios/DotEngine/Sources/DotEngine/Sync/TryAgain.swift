import Foundation

/// Which of the Stops a chat shows as under way the Mac has definitely refused (item 4199), by the runs they were asked
/// of: these can be asked again. A Stop that only waits for the connection is refused by nobody and stays. A refused Stop
/// of the whole chat takes back every one. Pure.
public func stopsRefused(of asked: Set<String>, by refused: [RefusedDoing]) -> Set<String> {
    refused.reduce(into: []) { back, doing in
        switch doing.action {
        case .stopChat: back = asked
        case .stop(let run, _), .stopHelper(_, let run, _): if asked.contains(run) { back.insert(run) }
        default: break
        }
    }
}

/// Whether a file's message was not looked for to the end (item 4199): the chat still has earlier pages and holds no run
/// of the file's, so a page could not be read and nothing says that the message is gone. Pure.
public func messageUnread(run: String, in chat: ChatProjection?) -> Bool {
    guard let chat else { return true }
    return chat.hasEarlier && !chat.heldRuns.contains { $0.id == run }
}
