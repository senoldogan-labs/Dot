import AppKit
import PairCore
import SwiftUI
import UniformTypeIdentifiers

/// "Saved passwords" (item 3881): take in a CSV export, and read one saved password at a time.
struct PasswordsSetup: View {
    @Bindable var passwords: PasswordsModel

    private var words: PasswordWords { passwords.words.passwords }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            importCard
            list
            if let problem: String = passwords.problem {
                Text(problem)
                    .font(.callout)
                    .foregroundStyle(.orange)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("passwords.problem")
            }
        }
        .task { await passwords.read() }
        .onReceive(NotificationCenter.default.publisher(for: NSWindow.didResignKeyNotification)) { _ in
            passwords.focusLost()
        }
        .onDisappear { passwords.leave() }
    }

    private var importCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            PlainWords(text: words.importWhy)
            Button(passwords.importing ? words.importing : words.importFile, action: choose)
                .disabled(passwords.busy)
                .accessibilityIdentifier("passwords.import")
            if let done: ImportedFile = passwords.imported {
                Divider()
                ForEach(importLines(done.report, words: words), id: \.self) { line in
                    Text(line).font(.callout).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                }
                if done.trashed {
                    PlainWords(text: words.inTrash)
                } else {
                    PlainWords(text: words.stillPlain)
                    Button(words.moveToTrash) { passwords.moveToTrash() }
                        .accessibilityIdentifier("passwords.trash")
                }
            }
        }
        .buttonStyle(.bordered)
        .setupCard()
    }

    private func choose() {
        let panel: NSOpenPanel = NSOpenPanel()
        panel.allowedContentTypes = [.commaSeparatedText, .plainText]
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let file: URL = panel.url else { return }
        Task { await passwords.importFile(file) }
    }

    @ViewBuilder private var list: some View {
        if let records: [VaultRecord] = passwords.records {
            if logins(records, matching: "").isEmpty {
                PlainWords(text: words.none)
            } else {
                TextField(words.search, text: $passwords.search)
                    .textFieldStyle(.roundedBorder)
                    .autocorrectionDisabled()
                    .accessibilityIdentifier("passwords.search")
                let matching: [VaultRecord] = logins(records, matching: passwords.search)
                if matching.isEmpty {
                    PlainWords(text: passwords.words.apps.nothingFound)
                }
                if matching.count > 3 {
                    ScrollView { rows(matching) }.frame(height: 260)
                } else {
                    rows(matching)
                }
                PlainWords(text: words.hiddenAgain)
            }
        } else if passwords.problem == nil {
            ProgressView().frame(maxWidth: .infinity)
        }
    }

    private func rows(_ records: [VaultRecord]) -> some View {
        LazyVStack(spacing: 8) {
            ForEach(records) { record in row(record) }
        }
    }

    private func row(_ record: VaultRecord) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(record.website ?? record.label).font(.callout).lineLimit(1).truncationMode(.middle)
                    if let username: String = record.username {
                        Text(username).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                    }
                }
                Spacer(minLength: 0)
                if passwords.shown?.id != record.id {
                    Button(words.show) { Task { await passwords.show(record) } }
                        .disabled(passwords.busy)
                        .accessibilityIdentifier("passwords.show")
                }
            }
            if let shown: ShownPassword = passwords.shown, shown.id == record.id {
                Text(shown.value)
                    .font(.body.monospaced())
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("passwords.value")
                HStack(spacing: 8) {
                    Button(passwords.words.apps.copy) { passwords.copy() }
                        .accessibilityIdentifier("passwords.copy")
                    Button(words.hide) { passwords.hide() }
                        .accessibilityIdentifier("passwords.hide")
                }
                if passwords.copied { PlainWords(text: words.copied) }
            }
        }
        .buttonStyle(.bordered)
        .setupCard()
    }
}
