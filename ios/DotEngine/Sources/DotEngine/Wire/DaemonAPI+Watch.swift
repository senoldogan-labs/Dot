import Foundation
import Synchronization

// Watching from the phone (items 1837-1839): the Mac's screen, a run's browser cast, and the takeover of a run's page.

extension DaemonAPI {
    /// The Mac's screen as H.264 frames, in chunks as the network hands them (`GET /api/screen/live?quality=`); read
    /// them with `splitLiveFrames`. A Mac without Screen Recording answers 4xx/5xx with its reason.
    public func screenLive(quality: WatchQuality) -> AsyncThrowingStream<Data, any Error> {
        chunks(path: "/api/screen/live", query: [URLQueryItem(name: "quality", value: quality.rawValue), URLQueryItem(name: "notices", value: "1")], accept: "application/octet-stream")
    }

    /// The run's browser tab as Chrome paints it, in chunks of its event stream (`GET /api/runs/{id}/screencast`); read
    /// them with `SSEParser` and `castFrame(of:)`. Ends when the run ends.
    public func screencast(run: String) -> AsyncThrowingStream<Data, any Error> {
        chunks(path: "/api/runs/\(run)/screencast", query: [], accept: "text/event-stream")
    }

    /// Holds the run at its next step for the owner to use its page from this phone (`/takeover/screen`, item 470):
    /// nothing comes to the front of the Mac. 409 when `[browser] remote_input` is off or the run is not active.
    public func takeOverOnScreen(run: String) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/runs/\(run)/takeover/screen", body: nil)
    }

    /// Gives the run back: it goes on and is told the page may have changed.
    public func handBack(run: String) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/runs/\(run)/handback", body: nil)
    }

    /// The owner's taps, scrolls and keys on the held run's page, in order (at most `remoteBatchLimit` events).
    public func sendInput(run: String, events: [RemoteInputEvent]) async throws(DaemonRequestError) -> RemoteInputResult {
        try await send("POST", "/api/runs/\(run)/input", body: Self.json(RemoteInputBatch(events: events)))
    }

    /// A long answer read in the chunks the network hands over, on a session of its own made from the stream session's
    /// configuration (so a test's stand-in daemon answers it too). Cancelling the reader ends the request. A status other
    /// than 2xx is thrown as `DaemonRequestError.status` with the start of its body.
    func chunks(path: String, query: [URLQueryItem], accept: String) -> AsyncThrowingStream<Data, any Error> {
        receiveChunks(path: path, query: query, accept: accept, headers: [:], opened: { _ in nil }, chunk: { $0 })
    }

    func receiveChunks<Part: Sendable>(
        path: String, query: [URLQueryItem], accept: String, headers: [String: String],
        buffering: AsyncThrowingStream<Part, any Error>.Continuation.BufferingPolicy = .unbounded,
        opened: @escaping @Sendable (HTTPURLResponse) -> Part?, chunk: @escaping @Sendable (Data) -> Part
    ) -> AsyncThrowingStream<Part, any Error> {
        var built: URLRequest = request(method: "GET", path: path, query: query, body: nil)
        built.setValue(accept, forHTTPHeaderField: "Accept")
        for (name, value) in headers { built.setValue(value, forHTTPHeaderField: name) }
        built.timeoutInterval = 3600
        let configuration: URLSessionConfiguration = streamSession.configuration
        return AsyncThrowingStream(Part.self, bufferingPolicy: buffering) { continuation in
            // Falling behind must end and resynchronize the stream, not silently lose a piece of a frame.
            let deliver: @Sendable (Part) -> Void = { part in
                if case .dropped = continuation.yield(part) {
                    continuation.finish(throwing: DaemonRequestError.transport(
                        path: path, underlying: URLError(.dataLengthExceedsMaximum)
                    ))
                }
            }
            let receiver: ChunkReceiver = ChunkReceiver(
                path: path, opened: { if let part = opened($0) { deliver(part) } },
                chunk: { deliver(chunk($0)) }, finish: { continuation.finish(throwing: $0) }
            ) { [api = self] error in
                await api.lost(error, path: path)
            }
            let session: URLSession = URLSession(configuration: configuration, delegate: receiver, delegateQueue: nil)
            let task: URLSessionDataTask = session.dataTask(with: built)
            // The key on the request goes out only once the host has proved it holds it (item 2957).
            let gate: Task<Void, Never> = Task { [api = self] in
                do {
                    try await api.proveDaemon()
                } catch {
                    continuation.finish(throwing: error)
                    session.invalidateAndCancel()
                    return
                }
                if Task.isCancelled {
                    session.invalidateAndCancel()
                    return
                }
                task.resume()
            }
            continuation.onTermination = { _ in
                gate.cancel()
                task.cancel()
                session.invalidateAndCancel()
            }
        }
    }
}

/// Hands a data task's chunks to a stream, and its end or failure. The delegate of one session, called on its queue.
final class ChunkReceiver: NSObject, URLSessionDataDelegate, Sendable {
    private let path: String
    private let opened: @Sendable (HTTPURLResponse) -> Void
    private let chunk: @Sendable (Data) -> Void
    private let finish: @Sendable ((any Error)?) -> Void
    /// What a transfer that got no answer is to the reader, once the connection's proof was dropped (`DaemonAPI.lost`).
    private let lost: @Sendable (URLError) async -> DaemonRequestError
    // The refused answer's code and body, set on the session's serial delegate queue only.
    private struct Held {
        var refusedCode: Int?
        var refusedBody: Data = Data()
    }

    private let held: Mutex<Held> = Mutex(Held(refusedCode: nil))

    init(
        path: String, opened: @escaping @Sendable (HTTPURLResponse) -> Void,
        chunk: @escaping @Sendable (Data) -> Void, finish: @escaping @Sendable ((any Error)?) -> Void,
        lost: @escaping @Sendable (URLError) async -> DaemonRequestError
    ) {
        self.path = path
        self.finish = finish
        self.opened = opened
        self.chunk = chunk
        self.lost = lost
    }

    func urlSession(
        _ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
        completionHandler: @escaping @Sendable (URLSession.ResponseDisposition) -> Void
    ) {
        guard let http = response as? HTTPURLResponse else {
            finish(DaemonRequestError.transport(path: path, underlying: URLError(.badServerResponse)))
            completionHandler(.cancel)
            return
        }
        if !(200..<300).contains(http.statusCode) {
            held.withLock { $0.refusedCode = http.statusCode }
        } else {
            opened(http)
        }
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        let refused: Bool = held.withLock { held in
            guard held.refusedCode != nil else { return false }
            if held.refusedBody.count < 2000 { held.refusedBody.append(data.prefix(2000 - held.refusedBody.count)) }
            return true
        }
        if refused { return }
        chunk(data)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?) {
        let refused: (Int, Data)? = held.withLock { held in held.refusedCode.map { ($0, held.refusedBody) } }
        if let (code, body) = refused {
            finish(DaemonRequestError.status(path: path, code: code, body: String(decoding: body, as: UTF8.self)))
        } else if let error = error as? URLError, error.code == .cancelled {
            finish(nil)
        } else if let error {
            // The proof is dropped before the reader hears of the failure, so its next request proves the host again.
            let failure: URLError = (error as? URLError) ?? URLError(.unknown)
            Task { [finish, lost] in finish(await lost(failure)) }
        } else {
            finish(nil)
        }
        session.finishTasksAndInvalidate()
    }
}
