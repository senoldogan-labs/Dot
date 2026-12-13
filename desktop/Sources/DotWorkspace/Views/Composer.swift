import DotEngine
import DotLook
import SwiftUI
import UniformTypeIdentifiers

struct NewChat: View {
    let model: Workspace
    let recipient: Recipient
    let showsMascot: Bool
    @Environment(\.locale) private var locale

    var body: some View {
        let target = Destination.compose(recipient)
        let draft = model.draft(for: target)
        ScrollView {
            VStack(spacing: 24) {
                if showsMascot { WorkspaceMascotSpace(place: .emptyChat) }
                Text(recipient == .dot ? "What can I help with?" : "Message \(recipient.name)")
                    .dotType(.screenTitle)
                    .multilineTextAlignment(.center)
                Composer(model: model, draft: draft, target: target, running: nil)
                if recipient == .dot {
                    // Kept in the layout while typing so the composer does not jump when they fade.
                    let idle = draft.text.isEmpty && draft.files.isEmpty
                    VStack(alignment: .leading, spacing: 2) {
                        suggestion("Summarize a document", draft) { DotIcon.fileText.view(size: 16) }
                        suggestion("Plan my week", draft) { DotIcon.calendar.view(size: 16) }
                        suggestion("Find a file on my Mac", draft) { Image(systemName: "folder").accessibilityHidden(true) }
                    }
                    .frame(maxWidth: 420)
                    .opacity(idle ? 1 : 0)
                    .allowsHitTesting(idle)
                    .accessibilityHidden(!idle)
                    .animation(.easeOut(duration: 0.15), value: idle)
                }
            }
            .padding(.horizontal, 28).padding(.vertical, 30)
            .frame(maxWidth: 760)
            .frame(maxWidth: .infinity)
            .containerRelativeFrame(.vertical) { height, _ in max(430, height) }
        }
        .scrollBounceBehavior(.basedOnSize)
        .navigationTitle(Text(verbatim: recipient == .dot ? "Dot" : recipient.name))
    }

    private func suggestion<Icon: View>(_ prompt: String, _ draft: Draft, @ViewBuilder icon: () -> Icon) -> some View {
        let label = localized(prompt, in: locale)
        return Button {
            draft.text = label + " "
            model.focusRequest += 1
        } label: {
            HStack(spacing: 12) {
                icon().foregroundStyle(.secondary).frame(width: 20)
                Text(label).dotType(.body)
                Spacer()
                DotIcon.arrowUp.view(size: 14).rotationEffect(.degrees(-45)).foregroundStyle(.secondary)
            }
            .padding(.vertical, 8).padding(.horizontal, 12).contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
}

struct Composer: View {
    let model: Workspace
    @Bindable var draft: Draft
    let target: Destination
    let running: String?
    @FocusState private var focused: Bool
    @State private var picking = false
    @State private var choosingModel = false
    @State private var targeted = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if !draft.files.isEmpty { attachments }
            TextField("Message Dot", text: $draft.text, axis: .vertical)
                .textFieldStyle(.plain)
                .dotType(.body)
                .lineLimit(2...9).padding(.horizontal, 4)
                .focused($focused)
                .onKeyPress(keys: [.return], phases: .down) { key in
                    guard key.modifiers.isEmpty else { return .ignored }
                    submit(running)
                    return .handled
                }
            HStack(spacing: 12) {
                Button("Add files", systemImage: "paperclip") { picking = true }
                    .keyboardShortcut("u", modifiers: [.command, .shift])
                    .labelStyle(.iconOnly).help("Add files (⇧⌘U)")
                if target.thread == nil { options }
                Spacer(minLength: 0)
                if let running, let thread = target.thread {
                    Button("Stop", systemImage: "stop.fill") {
                        Task { await model.perform(.stop(run: running, thread: thread)) }
                    }.help("Stop this task")
                    if draft.ready {
                        Button { submit(nil) } label: { WorkspaceIconLabel("Queue", .fileText) }
                            .help("Send when this task ends")
                    }
                }
                Button { submit(running) } label: {
                    DotIcon.arrowUp.view(size: 18).frame(width: 22, height: 24)
                }
                .buttonStyle(.borderedProminent).buttonBorderShape(.roundedRectangle(radius: 9))
                .disabled(!draft.ready).keyboardShortcut(.return, modifiers: .command)
                .accessibilityLabel(running == nil ? "Send" : "Send into current task")
                .help("Send (Return)  •  New line (Shift Return)")
            }.buttonStyle(.borderless)
        }
        .disabled(draft.submitting)
        .padding(14)
        .background(.regularMaterial, in: .rect(cornerRadius: 18))
        .overlay {
            RoundedRectangle(cornerRadius: 18)
                .strokeBorder(targeted ? Color.accentColor : Color.primary.opacity(focused ? 0.21 : 0.09), lineWidth: targeted ? 2 : 1)
        }
        .shadow(color: .black.opacity(0.06), radius: 10, y: 4)
        .onAppear { focused = true }
        .onChange(of: model.focusRequest) { focused = true }
        .fileImporter(isPresented: $picking, allowedContentTypes: [.data], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls): add(urls)
            case .failure(let error): model.notice = error.localizedDescription
            }
        }
        .dropDestination(for: URL.self) { urls, _ in
            guard !draft.submitting, urls.allSatisfy(\.isFileURL) else { return false }
            add(urls)
            return true
        } isTargeted: { targeted = $0 }
    }

    @ViewBuilder private var options: some View {
        Menu {
            Picker("Mode", selection: $draft.mode) {
                Text("Automatic").tag("auto")
                Text("Task").tag("task")
                Text("Research").tag("research")
                Text("Chat").tag("chat")
            }
            Divider()
            Toggle("Plan first", isOn: $draft.planFirst)
        } label: {
            WorkspaceIconLabel(modeName(draft.mode), draft.planFirst ? .listChecks : .settings)
        }
        .menuStyle(.borderlessButton).fixedSize()
        Button { choosingModel = true } label: {
            Group {
                if let chosen = draft.model { Text(verbatim: chosen) } else { Text("Default model") }
            }.lineLimit(1).truncationMode(.middle)
        }
        .popover(isPresented: $choosingModel) { ModelPicker(api: model.engine.api, selected: $draft.model) }
    }

    private func modeName(_ mode: String) -> LocalizedStringKey {
        switch mode {
        case "task": "Task"
        case "research": "Research"
        case "chat": "Chat"
        default: "Automatic"
        }
    }

    private var attachments: some View {
        ScrollView(.horizontal) {
            HStack {
                ForEach(draft.files, id: \.self) { url in
                    HStack {
                        DotIcon.fileText.view(size: 16)
                        Text(url.lastPathComponent).dotType(.rowSubtitle).lineLimit(1).truncationMode(.middle).frame(maxWidth: 165)
                        Button { draft.files.removeAll { $0 == url } } label: { WorkspaceIconLabel("Remove", .x) }
                            .labelStyle(.iconOnly).buttonStyle(.plain)
                    }
                    .padding(7).background(.quaternary, in: .rect(cornerRadius: 7))
                }
            }
        }
    }

    private func add(_ urls: [URL]) {
        let next = draft.files + urls.filter { !draft.files.contains($0) }
        guard next.count <= OutgoingAttachment.maximumCount else {
            model.notice = AttachmentError.tooMany.localizedDescription
            return
        }
        draft.files = next
        focused = true
    }

    private func submit(_ run: String?) {
        guard draft.ready else { return }
        Task { await model.send(draft, to: target, steering: run) }
    }
}

private struct ModelPicker: View {
    let api: DaemonAPI
    @Binding var selected: String?
    @Environment(\.dismiss) private var dismiss
    @State private var search = ""

    var body: some View {
        VStack {
            TextField("Find a model", text: $search)
            RemoteContent(revision: 0, load: { try await api.models() }) { providers in
                List {
                    option(Text("Default model"), nil)
                    ForEach(providers, id: \.provider) { provider in
                        Section(provider.provider) {
                            if let error = provider.error { Text(error).foregroundStyle(.secondary) }
                            ForEach(provider.models.filter {
                                $0.tools != false && (search.isEmpty || $0.label.localizedStandardContains(search))
                            }, id: \.ref) { model in option(Text(verbatim: model.label), model.ref) }
                        }
                    }
                }
            }
        }.padding().frame(width: 330, height: 390)
    }

    private func option(_ title: Text, _ value: String?) -> some View {
        Button {
            selected = value
            dismiss()
        } label: {
            HStack {
                title
                Spacer()
                if selected == value { DotIcon.check.view(size: 16) }
            }.contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
}
