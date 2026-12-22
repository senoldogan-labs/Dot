#if DEBUG
    import DotEngine
    import Foundation
    import Synchronization

    /// A page and a file in the same chat. Deletion changes subsequent reads until the next fixture launch.
    enum SavedFixture {
        private struct State: Sendable {
            var outputs: [SavedOutput] = []
            var failOnce = false
        }

        private static let state = Mutex(State())

        static func seed(failOnce: Bool) {
            let outputs = [
                SavedOutput(id: "saved_plan", threadId: "thr_one", title: "Plan", pinnedAt: 12, createdAt: 10, updatedAt: 11,
                            revision: 2, pageId: "page_" + String(repeating: "a", count: 24)),
                SavedOutput(id: "saved_file", threadId: "thr_one", title: "Notes.txt", kind: "file", pinnedAt: nil, createdAt: 10,
                            updatedAt: 10, revision: 1, pageId: "")
            ]
            state.withLock { $0 = State(outputs: outputs, failOnce: failOnce) }
        }

        static func answer(method: String, url: URL) -> (Int, String)? {
            let path = url.path()
            if method == "GET", path == "/api/saved" {
                let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
                let query = items.first { $0.name == "q" }?.value ?? ""
                let page = items.first { $0.name == "page_id" }?.value
                let rows = state.withLock { value in
                    value.outputs.filter {
                        (query.isEmpty || $0.title.localizedCaseInsensitiveContains(query)) && (page == nil || $0.pageId == page)
                    }
                }
                guard let data = try? JSONEncoder().encode(rows) else { return (500, "{}") }
                return (200, String(decoding: data, as: UTF8.self))
            }
            guard method == "DELETE", path.hasPrefix("/api/saved/") else { return nil }
            let id = String(path.dropFirst("/api/saved/".count))
            return state.withLock { value in
                guard let index = value.outputs.firstIndex(where: { $0.id == id }) else {
                    return (404, #"{"message":"saved output not found","context":{}}"#)
                }
                if value.failOnce {
                    value.failOnce = false
                    return (503, #"{"message":"Removal unavailable","context":{}}"#)
                }
                value.outputs.remove(at: index)
                return (204, "")
            }
        }
    }
#endif
