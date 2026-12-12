import DotEngine
import SwiftUI

struct MessageRow: View, Equatable {
    let item: TranscriptItem
    let open: () -> Void

    // A row belongs to one chat (the parent is keyed by thread). New deltas only
    // change the active rows. Completed markdown and disclosure state stay intact.
    nonisolated static func == (lhs: Self, rhs: Self) -> Bool { lhs.item == rhs.item }

    var body: some View {
        Group {
            switch item {
            case .owner(_, let text, let delivery, let files):
                VStack(alignment: .trailing, spacing: 6) {
                    if !text.isEmpty {
                        Text(text).textSelection(.enabled).padding(.horizontal, 15).padding(.vertical, 11)
                            .background(.tint.opacity(0.10), in: .rect(cornerRadius: 16))
                    }
                    ForEach(files, id: \.id) { file in
                        Button(file.name, systemImage: "doc", action: open).buttonStyle(.borderless)
                    }
                    if let delivery { Text(deliveryLabel(delivery)).font(.caption).foregroundStyle(.secondary) }
                }.padding(.leading, 50).frame(maxWidth: .infinity, alignment: .trailing)
            case .answer(_, let text, let writing, let end):
                VStack(alignment: .leading, spacing: 9) {
                    Answer(text: text)
                    if !writing { answerTools(text, end) }
                }
            case .firstWords(_, let text):
                Text(text.isEmpty ? "Looking into it…" : text).foregroundStyle(.secondary)
            case .note(_, let text), .taskResult(_, let text): Text(text).textSelection(.enabled)
            case .thought(_, let text, _): disclosure("Thinking", text)
            case .automation(_, let title, let prompt): disclosure(title, prompt)
            case .helperReport(_, let report): disclosure(report.agentName ?? "Helper", report.report)
            case .workReport(_, let report): disclosure("\(report.agent) · \(report.orderTitle)", report.report)
            case .modelSwitched(_, let from, let to, let reason): disclosure("\(from) → \(to)", reason)
            case .agentEnded(_, let name, let status): Label("\(name) · \(status)", systemImage: "person")
            case .jobReplay(_, let steps, let duration, let stopped, let reason):
                disclosure("Replayed \(steps) steps · \(Int(duration))s", stopped == nil ? "" : reason)
            case .decision(let approval):
                Label(reviewText(approval.summary) + " · " + approval.status, systemImage: "checkmark.shield")
                    .foregroundStyle(.secondary).textSelection(.enabled)
            case .work(let fold): WorkGroup(fold: fold, open: open)
            case .tool(let tool):
                DisclosureGroup {
                    VStack(alignment: .leading) {
                        Text(tool.args).textSelection(.enabled)
                        if !tool.output.isEmpty {
                            ScrollView { Text(tool.output).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }
                                .frame(maxHeight: 220)
                        }
                        if !tool.images.isEmpty { Button("Open screenshots", action: open) }
                    }.font(.body.monospaced())
                } label: {
                    Label(tool.tool + " " + tool.target, systemImage: tool.state == .failed ? "xmark.circle" : "terminal")
                        .foregroundStyle(tool.state == .failed ? Color.red : Color.secondary).lineLimit(2)
                }
            case .plan(_, let steps):
                VStack(alignment: .leading, spacing: 7) {
                    ForEach(Array(steps.enumerated()), id: \.offset) { _, step in
                        Label(step.text, systemImage: planIcon(step.status))
                            .foregroundStyle(step.status == "done" ? .secondary : .primary)
                    }
                }
            case .chart(_, let chart): ChartCard(chart: chart)
            case .page(_, let page): Button(page.title, systemImage: "doc.richtext", action: open)
            case .images(_, let names): Button("View images · \(names.count)", systemImage: "photo.stack", action: open)
            case .action(_, let action): Button(action.target, systemImage: "arrow.up.forward.app", action: open)
            case .products(_, let products):
                Button(products.title, systemImage: "bag", action: open)
                ForEach(products.items, id: \.id) { product in
                    Text("\(product.title) · \(product.price.formatted()) \(product.currency)")
                }
            case .posts(_, let posts):
                ForEach(posts.posts) { post in
                    disclosure(post.author.handleText, post.text)
                }
                Button("Open posts", action: open)
            case .scopeAdded(_, let scope):
                Button("\(scope.program) · \(scope.hosts.joined(separator: ", "))", systemImage: "globe", action: open)
            case .ended(_, let status, let detail):
                Label(detail.isEmpty ? status.capitalized : detail, systemImage: "info.circle")
                    .textSelection(.enabled).foregroundStyle(.secondary)
            case .limit(_, let reset):
                Label("Usage limit reached", systemImage: "clock")
                if let reset { Text(Date(timeIntervalSince1970: reset), style: .relative) }
            }
        }
        .font(.system(size: 15))
    }

    private func answerTools(_ text: String, _ end: Double?) -> some View {
        HStack(spacing: 12) {
            Button("Copy", systemImage: "doc.on.doc") { copyText(text) }.help("Copy answer")
            Button("Show steps", systemImage: "list.bullet.rectangle", action: open).help("Show steps in full chat")
            if let end { Text(Date(timeIntervalSince1970: end), style: .time) }
        }.buttonStyle(.plain).labelStyle(.iconOnly).font(.caption).foregroundStyle(.secondary)
    }

    private func disclosure(_ title: String, _ text: String) -> some View {
        DisclosureGroup(title) {
            Text(text).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
        }.foregroundStyle(.secondary)
    }

    private func planIcon(_ status: String) -> String {
        switch status {
        case "done": "checkmark.circle.fill"
        case "in_progress": "circle.dotted"
        case "failed", "stopped": "xmark.circle"
        case "skipped": "minus.circle"
        default: "circle"
        }
    }

    private func deliveryLabel(_ delivery: Delivery) -> LocalizedStringKey {
        switch delivery {
        case .offline: "Offline"
        case .sending: "Sending…"
        case .held, .queued: "Queued"
        case .sentToRun, .delivered: "Sent"
        case .readsAfterStep: "After this step"
        case .seen: "Seen"
        case .rejected: "Not sent"
        }
    }
}

private struct WorkGroup: View {
    let fold: WorkFold
    let open: () -> Void
    @State private var expanded: Bool

    init(fold: WorkFold, open: @escaping () -> Void) {
        self.fold = fold
        self.open = open
        _expanded = State(initialValue: fold.startsOpen)
    }

    var body: some View {
        DisclosureGroup("Worked for \(fold.seconds)s · \(fold.items.count) steps", isExpanded: $expanded) {
            LazyVStack(alignment: .leading, spacing: 10) {
                ForEach(fold.items) { child in MessageRow(item: child, open: open) }
            }.padding(.top, 8)
        }.font(.callout)
    }
}
