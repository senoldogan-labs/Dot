import DotEngine
import SwiftUI

/// Cancels stale reads on navigation. Coalesce bursts of lifecycle changes, and
/// preserve scroll position by keeping the page in place across refreshes.
struct RemoteContent<Value: Sendable, Content: View>: View {
    let revision: Int
    let load: @Sendable () async throws -> Value
    @ViewBuilder let content: (Value) -> Content
    @State private var value: Value?
    @State private var issue: String?
    @State private var attempt = 0

    var body: some View {
        VStack(spacing: 0) {
            if let issue {
                HStack {
                    Text(issue).textSelection(.enabled)
                    Button("Try again") { attempt += 1 }
                }.padding()
            }
            if let value { content(value) }
            else if issue == nil { ProgressView() }
        }
        .task(id: [revision, attempt]) {
            do {
                if value != nil { try await Task.sleep(for: .milliseconds(300)) }
                let next = try await load()
                guard !Task.isCancelled else { return }
                value = next
                issue = nil
            } catch {
                if !Task.isCancelled { issue = String(describing: error) }
            }
        }
    }
}

struct ActivityPage: View {
    let model: Workspace

    var body: some View {
        RemoteContent(revision: model.heard, load: { try await model.engine.api.activity() }) { activity in
            if activity.isEmpty {
                ContentUnavailableView("No activity today", systemImage: "waveform.path.ecg")
            } else {
                List {
                    section("Needs you", "exclamationmark.circle", activity.waiting)
                    section("Working", "waveform", activity.working)
                    section("Up next", "calendar", activity.due)
                    section("Earlier today", "clock", activity.recent)
                    section("Delegated", "person.2", activity.endedDelegated)
                }.listStyle(.inset)
            }
        }
        .localTitle("Activity")
    }

    @ViewBuilder private func section(_ title: LocalizedStringKey, _ symbol: String, _ items: [ActivityRow]) -> some View {
        if !items.isEmpty {
            Section(title) {
                ForEach(items) { row in
                    Button {
                        if let thread = row.rootThreadId ?? row.threadId { model.destination = .thread(thread) }
                        else { model.present(row.href) }
                    } label: {
                        HStack(spacing: 12) {
                            Image(systemName: symbol).frame(width: 24).foregroundStyle(.tint)
                            VStack(alignment: .leading, spacing: 4) {
                                Text(row.title).font(.headline)
                                if !row.detail.isEmpty { Text(row.detail).lineLimit(2).foregroundStyle(.secondary) }
                            }
                            Spacer()
                            Text(Date(timeIntervalSince1970: row.since), style: .time).foregroundStyle(.secondary)
                            Image(systemName: "chevron.right").foregroundStyle(.tertiary)
                        }.padding(.vertical, 8).contentShape(Rectangle())
                    }.buttonStyle(.plain)
                }
            }
        }
    }
}

struct RoutinesPage: View {
    let model: Workspace
    @State private var refresh = 0
    @State private var changing: Set<String> = []

    var body: some View {
        RemoteContent(revision: model.heard + refresh, load: { try await model.engine.api.schedules() }) { schedules in
            if schedules.isEmpty {
                ContentUnavailableView("No routines yet", systemImage: "calendar")
            } else {
                List(schedules) { schedule in
                    HStack(spacing: 16) {
                        Image(systemName: "calendar.badge.clock").font(.title2).foregroundStyle(.tint)
                        VStack(alignment: .leading, spacing: 4) {
                            Text(schedule.record.name).font(.headline)
                            Text(schedule.when).foregroundStyle(.secondary)
                            if let next = schedule.nextLocal, schedule.record.enabled {
                                Text("Next run · \(next)").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                        Spacer()
                        if let id = schedule.record.threadId {
                            Button("Open chat") { model.destination = .thread(id) }
                        }
                        Button("Edit") { model.present("#/settings/schedules?schedule=\(schedule.id)") }
                        Toggle("Enabled", isOn: Binding(
                            get: { schedule.record.enabled },
                            set: { enabled in change(schedule.id, to: enabled) }
                        )).toggleStyle(.switch).labelsHidden().disabled(changing.contains(schedule.id))
                    }.padding(.vertical, 10)
                }.listStyle(.inset)
            }
        }
        .localTitle("Routines")
        .toolbar { Button("Manage routines", systemImage: "calendar.badge.plus") { model.present("#/settings/schedules") } }
    }

    private func change(_ id: String, to enabled: Bool) {
        changing.insert(id)
        Task {
            defer { changing.remove(id) }
            do {
                _ = try await model.engine.api.setSchedule(id, enabled: enabled)
                refresh += 1
            } catch { model.notice = String(describing: error) }
        }
    }
}

private struct Directory: Sendable {
    let agents: [AgentSummary]
    let teams: [TeamSummary]

    static func fetch(_ api: DaemonAPI) async throws -> Self {
        async let agents = api.agents()
        async let teams = api.teams()
        return try await Self(agents: agents, teams: teams)
    }
}

struct AgentsPage: View {
    let model: Workspace

    var body: some View {
        RemoteContent(revision: model.heard, load: { try await Directory.fetch(model.engine.api) }) { directory in
            List {
                Section("Agents") {
                    ForEach(directory.agents.filter { $0.record.hiddenAt == nil && !$0.teamOnly }, id: \.record.id) { item in
                        let agent = item.record
                        row(agent.id == dotAgentId ? .dot : .agent(id: agent.id, name: agent.name),
                            symbol: "person.crop.circle", description: agent.role, chat: item.home)
                    }
                }
                if !directory.teams.isEmpty {
                    Section("Teams") {
                        ForEach(directory.teams, id: \.record.id) { item in
                            row(.team(id: item.record.id, name: item.record.name), symbol: "person.2.circle",
                                description: item.record.purpose ?? "", chat: item.home ?? item.latest)
                        }
                    }
                }
            }.listStyle(.inset)
        }
        .localTitle("Agents")
        .toolbar { Button("Manage agents", systemImage: "person.badge.plus") { model.present("#/settings/agents") } }
    }

    private func row(_ recipient: Recipient, symbol: String, description: String, chat: ThreadSummary?) -> some View {
        HStack(spacing: 12) {
            Image(systemName: symbol).font(.largeTitle).foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 4) {
                Text(recipient.name).font(.headline)
                if !description.isEmpty { Text(description).lineLimit(2).foregroundStyle(.secondary) }
            }
            Spacer()
            if let chat { Button("Continue") { model.destination = .thread(chat.id) } }
            Button("New chat") { model.compose(recipient) }
        }.padding(.vertical, 10)
    }
}
