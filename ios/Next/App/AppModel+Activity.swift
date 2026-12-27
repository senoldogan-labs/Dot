import DotEngine
import Foundation

// The Activity tab's part of the app's adapter (item 1826). Its reads and writes go through Settings' `read` and
// `write` (`SettingsKit.swift`): the same API, the same failure words.

extension AppModel {
    /// The one way a run opens a chat (item 2845): a push, a link and a row of Activity all come here. A root thread
    /// (the chat at the top of the run's delegations, which an Activity row names) is that thread; otherwise the run is read
    /// from the Mac and so are the runs that delegated it, up to the one no run started, and its thread is the one. A
    /// task's thread opens the chat it is a task of, at the task's line (item 4046): the thread's tasks name that chat. A
    /// chat of the list is no task's, so its root thread reads nothing: no list holds a task's thread. An older push or
    /// link, and the lock-screen card, carry only the run's id: a chat of the list whose latest run it is opens with
    /// nothing read either (item 4334). Why not, when the Mac cannot be reached (`.unreachable`, which the callers offer
    /// to retry) or refuses.
    func resolveRun(_ run: String, rootThread: String?) async -> Result<RunTarget, SettingsFailureBox> {
        let named: RunTarget? = runTarget(rootThread: rootThread ?? listedChat(of: run, in: list.rows), chain: [])
        if let named, list.rows.contains(where: { $0.summary.id == named.thread }) { return .success(named) }
        return await write { api throws(DaemonRequestError) in
            var top: String = run
            let target: RunTarget
            if let named {
                target = named
            } else {
                var chain: [RunRecord] = [try await api.runHead(run).run]
                while let parent = chain.last?.parentRunId, chain.count < runChainLimit {
                    do throws(DaemonRequestError) {
                        chain.append(try await api.runHead(parent).run)
                    } catch {
                        // A run above that the Mac no longer has (404) ends the climb at the run below it; any other
                        // failure (no answer, a server error, a limit) fails the whole open, to be tried again.
                        guard error.statusCode == 404 else { throw error }
                        break
                    }
                }
                guard let climbed: RunTarget = runTarget(rootThread: nil, chain: chain) else {
                    throw DaemonRequestError.undecodable(path: "/api/runs/\(run)", detail: "no run")
                }
                target = climbed
                top = chain.last?.id ?? run
            }
            do throws(DaemonRequestError) {
                return target.inItsChat(try await api.tasks(of: target.thread), run: top)
            } catch {
                // A thread the Mac no longer has (404): its chat screen says that it was deleted.
                guard error.statusCode == 404 else { throw error }
                return target
            }
        }
    }

    /// The moment "while you were away" reads from: the one any device marked, or, on the first visit from any device,
    /// now (marked for every device), so that the card never pours out history (the web's `away.js`).
    func awayMoment() async -> Loadable<Double> {
        switch await read({ api throws(DaemonRequestError) in try await api.awayRead() }) {
        case .loaded(let marked):
            if let at = marked.readAt { return .loaded(at) }
            return await read { api throws(DaemonRequestError) in
                try await api.markAwayRead(until: Date().timeIntervalSince1970).readAt ?? Date().timeIntervalSince1970
            }
        case .loading: return .loading
        case .failed(let failure): return .failed(failure)
        }
    }
}

extension AppModel {
    /// The whole "while you were away" card, as Activity's tab and a new chat's day read it (items 466, 3553): from
    /// `awayMoment()`, so the first visit from any device marks the moment and shows nothing.
    func awayCard() async -> Loadable<AwayView?> {
        switch await awayMoment() {
        case .loaded(let since):
            switch await read({ api throws(DaemonRequestError) in try await api.away(since: since) }) {
            case .loaded(let view): return .loaded(view)
            case .loading: return .loading
            case .failed(let failure): return .failed(failure)
            }
        case .loading: return .loading
        case .failed(let failure): return .failed(failure)
        }
    }

    /// The moment any device last marked "while you were away" read, without marking it: `nil` before any did (an
    /// agent's profile, which shows a part of the card, never writes the Dot-wide moment).
    func awayMarked() async -> Loadable<Double?> {
        switch await read({ api throws(DaemonRequestError) in try await api.awayRead() }) {
        case .loaded(let marked): return .loaded(marked.readAt)
        case .loading: return .loading
        case .failed(let failure): return .failed(failure)
        }
    }
}

/// How a Send or a Discard of a draft went.
enum DraftOutcome: Equatable {
    /// The daemon took it: the draft as it stands now (`sent`, `discarded`, or `failed` with the application's words).
    case answered(DraftView)
    /// 409: it no longer waits (sent or discarded on the Mac or another screen).
    case answeredElsewhere
    case failed(SettingsFailure)
}

extension AppModel {
    /// Sends or discards a draft with `call`; a 409 is told apart, as the draft was answered elsewhere.
    func settleDraft(_ call: (DaemonAPI) async throws(DaemonRequestError) -> DraftView) async -> DraftOutcome {
        guard let api: DaemonAPI = settingsAPI else { return .failed(.unreachable) }
        do throws(DaemonRequestError) {
            return .answered(try await call(api))
        } catch {
            logger.warning("a draft could not be settled error=\(String(describing: error), privacy: .public)")
            return error.statusCode == 409 ? .answeredElsewhere : .failed(settingsFailure(error))
        }
    }
}
