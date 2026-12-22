import Foundation
import Synchronization

/// One bounded GET, either in memory for a preview or directly to disk for a saved file.
public enum BoundedMedia {
    public static let pictureBytes: Int = 30 * 1024 * 1024
    typealias Output = (bytes: Data, count: Int)

    public static func bytes(for request: URLRequest, on session: URLSession, limit: Int) async throws(MediaSaveFailure) -> Data {
        try await transfer(request, on: session, to: nil, limit: limit).bytes
    }

    static func transfer(_ request: URLRequest, on session: URLSession, to file: URL?, limit: Int) async throws(MediaSaveFailure) -> Output {
        let cancellation = TransferCancellation()
        let result: Result<Output, MediaSaveFailure> = await withTaskCancellationHandler {
            await withCheckedContinuation { continuation in
                let receiver = MediaReceiver(file: file, path: request.url?.path ?? "", limit: limit, done: continuation)
                // The task's own delegate, so that the transfers share the session's connections and its limit of them.
                let task = session.dataTask(with: request)
                task.delegate = receiver
                cancellation.start(task)
            }
        } onCancel: { cancellation.cancel() }
        return try result.get()
    }
}

/// Cancellation can precede installation of the data task. The result still comes from its delegate after cleanup.
private final class TransferCancellation: Sendable {
    private let state = Mutex<(task: URLSessionDataTask?, cancelled: Bool)>((nil, false))

    func start(_ task: URLSessionDataTask) {
        state.withLock {
            $0.task = task
            if $0.cancelled { task.cancel() } else { task.resume() }
        }
    }

    func cancel() {
        state.withLock {
            $0.cancelled = true
            $0.task?.cancel()
        }
    }
}

/// All mutable fields are touched on the session's delegate queue, which is serial. Chunks go to the sink before returning;
/// there is no second unbounded queue between the network and a slow disk.
private final class MediaReceiver: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    private let file: URL?
    private let path: String
    private let limit: Int
    private let done: CheckedContinuation<Result<BoundedMedia.Output, MediaSaveFailure>, Never>
    private var bytes = Data()
    private var count = 0
    private var handle: FileHandle?
    private var ownsFile = false
    private var status: Int?
    private var failure: MediaSaveFailure?

    init(file: URL?, path: String, limit: Int, done: CheckedContinuation<Result<BoundedMedia.Output, MediaSaveFailure>, Never>) {
        (self.file, self.path, self.limit, self.done) = (file, path, limit, done)
    }

    func urlSession(
        _ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
        completionHandler: @escaping @Sendable (URLSession.ResponseDisposition) -> Void
    ) {
        guard let http = response as? HTTPURLResponse else {
            failure = .request(.transport(path: path, underlying: URLError(.badServerResponse)))
            return completionHandler(.cancel)
        }
        guard (200..<300).contains(http.statusCode) else {
            status = http.statusCode
            return completionHandler(.allow)
        }
        guard limit >= 0, http.expectedContentLength <= Int64(limit) else {
            failure = .tooLarge(limit: limit)
            return completionHandler(.cancel)
        }
        do {
            if let file {
                try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
                // Never truncate an existing file or remove it after a failed transfer.
                try Data().write(to: file, options: .withoutOverwriting)
                ownsFile = true
                handle = try FileHandle(forWritingTo: file)
            }
            completionHandler(.allow)
        } catch {
            failure = diskError(error)
            completionHandler(.cancel)
        }
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive piece: Data) {
        guard failure == nil else { return }
        if status != nil {
            bytes.append(piece.prefix(2000 - bytes.count))
            if bytes.count == 2000 { dataTask.cancel() }
            return
        }
        guard piece.count <= limit - count else {
            failure = .tooLarge(limit: limit)
            dataTask.cancel()
            return
        }
        do {
            if let handle { try handle.write(contentsOf: piece) } else { bytes.append(piece) }
            count += piece.count
        } catch {
            failure = diskError(error)
            dataTask.cancel()
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?) {
        if let status {
            failure = .request(.status(path: path, code: status, body: String(decoding: bytes, as: UTF8.self)))
        } else if failure == nil, let error {
            let cause = (error as? URLError) ?? URLError(.unknown)
            failure = cause.code == .cancelled ? .cancelled : .request(.transport(path: path, underlying: cause))
        } else if failure == nil, !(task.response is HTTPURLResponse) {
            failure = .request(.transport(path: path, underlying: URLError(.badServerResponse)))
        }
        do { try handle?.close() } catch { failure = diskError(error) }
        if let failure {
            if ownsFile, let file {
                do { try FileManager.default.removeItem(at: file) } catch {
                    return done.resume(returning: .failure(diskError(error)))
                }
            }
            done.resume(returning: .failure(failure))
        } else {
            done.resume(returning: .success((bytes, count)))
        }
    }

    private func diskError(_ error: any Error) -> MediaSaveFailure {
        .request(.undecodable(path: file?.path ?? path, detail: "the phone could not keep the file: \(error)"))
    }
}
