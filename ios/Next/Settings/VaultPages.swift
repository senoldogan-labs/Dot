import DotEngine
import SwiftUI

// MARK: Vault (item 2118)

/// How a card's brand is written (the web's `BRAND_NAMES`).
func vaultBrandName(_ brand: String?) -> String {
    switch brand {
    case "visa": "Visa"
    case "mastercard": "Mastercard"
    case "amex": String(localized: "American Express", comment: "Vault: a card brand")
    case "discover": "Discover"
    case "diners": String(localized: "Diners Club", comment: "Vault: a card brand")
    case "jcb": "JCB"
    case "unionpay": "UnionPay"
    case "maestro": "Maestro"
    case "mir": "Mir"
    case "troy": "Troy"
    default: String(localized: "Card", comment: "Vault: a card of no known brand")
    }
}

/// What an item is called in its row, and the line under that (the web's `rowWords`): a login by its site over its
/// username, a card by its nickname (else its brand and last four) over its brand and last four, a contact by its label
/// over the first three of its details.
func vaultRowWords(_ item: VaultItem) -> (title: String, sub: String) {
    switch item.kind {
    case .login:
        return (item.label, item.username ?? String(localized: "No username", comment: "Vault: a login saved without a username"))
    case .card:
        let card: String = "\(vaultBrandName(item.brand)) •••• \(item.last4 ?? "")"
        if let nickname = item.nickname, !nickname.isEmpty { return (nickname, card) }
        return (card, String(localized: "Card", comment: "Vault: a card of no known brand"))
    case .contact:
        let details: [String] = vaultContactFields.compactMap { item.fields[$0] }.filter { !$0.isEmpty }
        return (item.label, details.prefix(3).joined(separator: " · "))
    }
}

/// A group's header: its kind and how many it holds.
func vaultGroupTitle(_ kind: VaultKind, count: Int) -> String {
    switch kind {
    case .login: String(localized: "Logins · \(count)", comment: "Vault: the header of the logins; the argument is how many")
    case .card: String(localized: "Cards · \(count)", comment: "Vault: the header of the cards; the argument is how many")
    case .contact: String(localized: "Contacts · \(count)", comment: "Vault: the header of the contacts; the argument is how many")
    }
}

func vaultKindSymbol(_ kind: VaultKind) -> String {
    switch kind {
    case .login: "key"
    case .card: "creditcard"
    case .contact: "person.text.rectangle"
    }
}

/// The form a vault sheet shows: a new item of a kind, or a saved one to change.
enum VaultForm: Identifiable, Hashable {
    case new(VaultKind)
    case edit(VaultItem)

    var id: String {
        switch self {
        case .new(let kind): "new-\(kind.rawValue)"
        case .edit(let item): item.id
        }
    }
}

/// Settings › Access › Passwords: the logins, cards and contact details Dot keeps on the Mac, grouped by
/// kind, with a search; + adds a login, a card or a contact; a row opens its form to change or delete it. A secret goes
/// one way: what is typed here is kept in the Mac's Keychain and never read back to the phone (the daemon shows a
/// saved one to the Mac's own page alone). Importing a CSV export stays on the Mac.
/// Under them, the keys kept from secret cards (item 4079), which the phone only lists and deletes.
struct VaultPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var state: Loadable<VaultContents> = .loading
    @State private var askedKey: SavedKey?
    /// When a key's row last moved under a swipe: the tap its release makes is the swipe's own.
    @State private var swiped: Date?
    @State private var reads = PageReads()
    @State private var query: String = ""
    @State private var form: VaultForm?
    @State private var asked: VaultItem?
    @State private var problem: SettingsFailure?
    @State private var notice: String?

    var body: some View {
        SettingsScroll(title: String(localized: "Vault", comment: "Settings row: Dot's logins, cards and contact details")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            if let notice {
                Text(notice).textRole(.footnote).foregroundStyle(Tone.secondary).frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, Space.groupedGutter)
                    .accessibilityIdentifier("vault.notice")
            }
            LoadedPage(state: state, retry: { Task { await load() } }) { contents in
                let listing: VaultListing = contents.listing
                if listing.items.isEmpty && contents.keys.isEmpty {
                    EmptyState(
                        title: String(localized: "Nothing saved yet", comment: "Vault: no item"), systemImage: "lock",
                        detail: String(localized: "Add a login, a card or contact details with New item.", comment: "Vault: how an item is added"), actionTitle: nil, action: {}
                    ).fillsScrollPage()
                } else {
                    let found: [VaultItem] = listing.items.filter { item in
                        let words: (title: String, sub: String) = vaultRowWords(item)
                        return vaultItemMatches(item, query: query, shown: [words.title, words.sub, vaultBrandName(item.brand)])
                    }
                    let keys: [SavedKey] = contents.keys.filter { savedKeyMatches($0, query: query) }
                    if found.isEmpty && keys.isEmpty {
                        SearchEmptyState(query: query)
                    } else {
                        ForEach(vaultGroups(found)) { group in
                            GroupedSection(header: vaultGroupTitle(group.kind, count: group.items.count), footer: nil) {
                                LazyVStack(spacing: 0) {
                                    ForEach(group.items) { item in row(item) }
                                }
                            }
                            #if DEBUG
                                .probeVaultHeader(group.kind, count: group.items.count)
                            #endif
                        }
                        if !keys.isEmpty { keysSection(keys) }
                    }
                    Text(
                        String(
                            localized: "Dot never sees a password, a saved card's number, its expiry or its security code. What you type here is kept in your Mac's Keychain and is never shown on this phone; to read a saved password, or to import passwords from a CSV file, open Dot Pair on your Mac, under Set up on this Mac.",
                            comment: "Vault: the footnote under the list")
                    )
                    .textRole(.footnote).foregroundStyle(Tone.tertiary).padding(.horizontal, Space.groupedGutter)
                }
            }
        }
        .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: String(localized: "Search the vault", comment: "Vault: the search field's placeholder"))
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Menu {
                    Button { form = .new(.login) } label: { AppMenuLabel(String(localized: "Login", comment: "Vault: a new login"), systemImage: vaultKindSymbol(.login)) }
                    Button { form = .new(.card) } label: { AppMenuLabel(String(localized: "Card", comment: "Vault: a new card"), systemImage: vaultKindSymbol(.card)) }
                    Button { form = .new(.contact) } label: { AppMenuLabel(String(localized: "Contact", comment: "Vault: new contact details"), systemImage: vaultKindSymbol(.contact)) }
                } label: {
                    AppLabel(String(localized: "New item", comment: "Vault: adds a login, a card or a contact"), systemImage: "plus", textStyle: .body)
                }
                .accessibilityIdentifier("vault.new")
            }
        }
        .sheet(item: $form) { form in
            VaultFormSheet(form: form, save: { draft in await save(draft, form: form) }, remove: { item in await remove(item) })
        }
        .confirmationDialog(asked.map { vaultDeleteTitle($0.kind) } ?? "", isPresented: Binding(get: { asked != nil }, set: { if !$0 { asked = nil } }), titleVisibility: .visible, presenting: asked) { item in
            Button(String(localized: "Delete", comment: "Vault: removes an item"), role: .destructive) { Task { problem = await remove(item) } }
        } message: { item in
            Text(vaultDeleteWords(item))
        }
        .confirmationDialog(
            askedKey.map(deleteKeyTitle) ?? "",
            isPresented: Binding(get: { askedKey != nil }, set: { if !$0 { askedKey = nil } }), titleVisibility: .visible, presenting: askedKey
        ) { key in
            Button(deleteKeyWords(), role: .destructive) { Task { problem = await remove(key) } }
        } message: { _ in
            Text(
                String(
                    localized: "Dot forgets it, also in the chats it gave it to. A program or an open terminal may still have it: if you no longer trust it, revoke it at the service.",
                    comment: "Vault: what deleting a kept key does"))
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func row(_ item: VaultItem) -> some View {
        #if DEBUG
            if VaultOpenMeter.enabled, item.kind == .login { VaultOpenMeter.shared.madeLogin(item.id) }
        #endif
        let words: (title: String, sub: String) = vaultRowWords(item)
        return Button { form = .edit(item) } label: {
            ListRow(systemImage: vaultKindSymbol(item.kind), title: words.title, description: words.sub.isEmpty ? nil : words.sub, accessory: .chevron)
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("vault.row")
        .contextMenu {
            Button { form = .edit(item) } label: { AppMenuLabel(String(localized: "Edit", comment: "Vault: opens an item's form"), systemImage: "pencil") }
            Button(role: .destructive) { asked = item } label: { AppMenuLabel(String(localized: "Delete", comment: "Vault: removes an item"), systemImage: "trash") }
        }
    }

    private func keysSection(_ keys: [SavedKey]) -> some View {
        GroupedSection(
            header: String(localized: "Keys", comment: "Web search section: the search APIs' keys"),
            footer: String(localized: "Kept from a card. A chat gets one where you allow it, and never reads it out.", comment: "Vault: what the kept keys are")
        ) {
            ForEach(keys) { key in keyRow(key) }
        }
    }

    private func keyRow(_ key: SavedKey) -> some View {
        Button {
            if !swipedJustNow(swiped, now: Date()) { askedKey = key }
        } label: {
            ListRow(systemImage: "key", title: key.label, description: savedKeyWords(key, locale: locale), accessory: .none)
        }
        .buttonStyle(RowPressStyle())
        .swipeToHide(deleteKeyWords(), systemImage: "trash", moved: { swiped = Date() }, act: { askedKey = key })
        .accessibilityIdentifier("vault.key")
        .contextMenu {
            Button(role: .destructive) { askedKey = key } label: { AppMenuLabel(deleteKeyWords(), systemImage: "trash") }
        }
    }

    private func load() async {
        let mine: Int = reads.begin()
        #if DEBUG
            if VaultOpenMeter.slowPage {
                do { try await Task.sleep(for: .milliseconds(3250)) } catch { return }
            }
        #endif
        let fresh: Loadable<VaultContents> = await model.read { api throws(DaemonRequestError) in
            VaultContents(listing: try await api.vaultItems(), keys: try await api.savedKeys())
        }
        guard reads.accepts(mine) else { return }
        state = fresh
    }

    /// Keeps what a form wrote; `nil` when the Mac kept it (the sheet closes), else why not.
    private func save(_ draft: VaultDraft, form: VaultForm) async -> SettingsFailure? {
        let result: Result<VaultItem, SettingsFailureBox> =
            switch form {
            case .new: await model.write { api throws(DaemonRequestError) in try await api.addVaultItem(draft) }
            case .edit(let item): await model.write { api throws(DaemonRequestError) in try await api.changeVaultItem(item.id, draft) }
            }
        switch result {
        case .success(let item):
            problem = nil
            notice = vaultSavedWords(item.kind, made: form == .new(item.kind))
            await load()
            return nil
        case .failure(let box): return box.failure
        }
    }

    /// Removes an item; `nil` when the Mac removed it, else why not.
    private func remove(_ item: VaultItem) async -> SettingsFailure? {
        let id: String = item.id
        switch await model.write({ api throws(DaemonRequestError) in try await api.removeVaultItem(id) }) {
        case .success:
            problem = nil
            notice = String(localized: "Deleted.", comment: "Vault: an item was removed")
            await load()
            return nil
        case .failure(let box): return box.failure
        }
    }

    /// Deletes a kept key; `nil` when the Mac deleted it, else why not.
    private func remove(_ key: SavedKey) async -> SettingsFailure? {
        let id: String = key.id
        switch await model.write({ api throws(DaemonRequestError) in try await api.removeSavedKey(id) }) {
        case .success:
            problem = nil
            notice = String(localized: "Deleted.", comment: "Vault: an item was removed")
            await load()
            return nil
        case .failure(let box): return box.failure
        }
    }
}

/// What the page reads: the vault's items and the kept keys (item 4079).
private struct VaultContents: Sendable {
    let listing: VaultListing
    let keys: [SavedKey]
}

/// The line under a kept key's label: the name a command reads it as, and when a chat was last given it.
func savedKeyWords(_ key: SavedKey, locale: Locale) -> String {
    let when: String = Date(timeIntervalSince1970: key.lastUsedAt).formatted(.relative(presentation: .named).locale(locale))
    return String(localized: "\(key.name) · last given \(when)", comment: "Vault: under a kept key's name; the arguments are the variable's name and a time such as \"2 hours ago\"")
}

/// The question before a kept key is deleted.
private func deleteKeyTitle(_ key: SavedKey) -> String {
    String(localized: "Delete the key “\(key.label)”?", comment: "Vault: confirm deleting a kept key; the argument is its label")
}

/// The words of a kept key's delete, on its swipe, its menu and its confirmation.
private func deleteKeyWords() -> String {
    String(localized: "Delete key", comment: "Vault: deletes a kept key")
}

/// What the page says once an item is kept (the web's toasts).
func vaultSavedWords(_ kind: VaultKind, made: Bool) -> String {
    switch (kind, made) {
    case (.login, true): String(localized: "Login saved.", comment: "Vault: a new login was kept")
    case (.login, false): String(localized: "Login changed.", comment: "Vault: a login was changed")
    case (.card, true): String(localized: "Card saved.", comment: "Vault: a new card was kept")
    case (.card, false): String(localized: "Card changed.", comment: "Vault: a card was changed")
    case (.contact, true): String(localized: "Contact saved.", comment: "Vault: a new contact was kept")
    case (.contact, false): String(localized: "Contact changed.", comment: "Vault: a contact was changed")
    }
}

/// The question before an item is deleted.
func vaultDeleteTitle(_ kind: VaultKind) -> String {
    switch kind {
    case .login: String(localized: "Delete this login?", comment: "Vault: confirm deleting a login")
    case .card: String(localized: "Delete this card?", comment: "Vault: confirm deleting a card")
    case .contact: String(localized: "Delete this contact?", comment: "Vault: confirm deleting a contact")
    }
}

/// What deleting an item does (the web's `titleRemovedAndKeychain` and `titleIsRemovedFromThe`).
func vaultDeleteWords(_ item: VaultItem) -> String {
    let title: String = vaultRowWords(item).title
    return switch item.kind {
    case .login:
        String(
            localized: "\(title) is removed from the vault and from the Keychain. Dot can no longer sign in with it.",
            comment: "Vault: what deleting a login does; the argument is its site")
    case .card: String(localized: "\(title) is removed from the vault and from the Keychain.", comment: "Vault: what deleting a card does; the argument is its name")
    case .contact: String(localized: "\(title) is removed from the vault.", comment: "Vault: what deleting a contact does; the argument is its label")
    }
}

// MARK: The forms

/// A field of a vault form: its label over the box, and what is wrong with it under the box.
private struct VaultField<Box: View>: View {
    let label: String
    let trailing: String?
    let problem: String?
    @ViewBuilder let box: () -> Box

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            HStack(alignment: .firstTextBaseline, spacing: Space.s) {
                Text(label).textRole(.footnote).foregroundStyle(Tone.secondary)
                Spacer(minLength: 0)
                if let trailing { Text(trailing).textRole(.footnote).foregroundStyle(Tone.secondary) }
            }
            .accessibilityHidden(true)
            // The trailing word (a card's brand) is drawn in the hidden row above: the field says it after its name.
            box().textRole(.body).accessibilityLabel(trailing.map { "\(label), \($0)" } ?? label)
            if let problem {
                Text(problem).textRole(.footnote).foregroundStyle(Tone.failure).fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
        .frame(minHeight: Metric.rowWithDescription)
    }
}

/// A number-pad field whose text is shaped as it is typed (a card number's groups, an expiry's slash), in the body role
/// with digits of one width. It is UIKit's own field because the shaping must land before the next key does: a SwiftUI
/// field takes a text changed in `onChange` a frame later and writes it over whatever was typed meanwhile (measured: 14
/// of 16 digits of a card number kept, and no digit after an expiry's slash), and a binding that shapes in its setter is
/// never shown.
private struct ShapedDigitsField: UIViewRepresentable {
    @Binding var text: String
    let placeholder: String
    /// The text to keep for what the field holds; the flag says a character was just deleted.
    let shape: (_ typed: String, _ deleting: Bool) -> String

    func makeUIView(context: Context) -> UITextField {
        let field: UITextField = UITextField()
        field.keyboardType = .numberPad
        field.textColor = UIColor.dynamic(\.text)
        field.addTarget(context.coordinator, action: #selector(Coordinator.typed(_:)), for: .editingChanged)
        // As wide as its row gives it, whatever it holds.
        field.setContentHuggingPriority(.defaultLow, for: .horizontal)
        field.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        return field
    }

    func updateUIView(_ field: UITextField, context: Context) {
        context.coordinator.field = self
        let traits: UITraitCollection = UITraitCollection(preferredContentSizeCategory: UIContentSizeCategory(context.environment.dynamicTypeSize))
        let size: CGFloat = UIFontMetrics(forTextStyle: TypeRole.body.uiTextStyle).scaledValue(for: TypeRole.body.points.size, compatibleWith: traits)
        field.font = UIFont.monospacedDigitSystemFont(ofSize: size, weight: .regular)
        field.placeholder = placeholder
        if field.text != text { field.text = text }
    }

    func makeCoordinator() -> Coordinator { Coordinator(field: self) }

    @MainActor
    final class Coordinator: NSObject {
        var field: ShapedDigitsField

        init(field: ShapedDigitsField) { self.field = field }

        /// A key landed: the field takes its shaped text at once, and the form is told.
        @objc func typed(_ box: UITextField) {
            let typed: String = box.text ?? ""
            let shaped: String = field.shape(typed, typed.count < field.text.count)
            if shaped != typed { box.text = shaped }
            if field.text != shaped { field.text = shaped }
        }
    }
}

/// The sheet of a vault form: the login, card or contact form of a new item or a saved one.
struct VaultFormSheet: View {
    let form: VaultForm
    let save: (VaultDraft) async -> SettingsFailure?
    let remove: (VaultItem) async -> SettingsFailure?

    var body: some View {
        switch form {
        case .new(.login): VaultLoginSheet(existing: nil, save: save, remove: remove)
        case .new(.card): VaultCardSheet(existing: nil, save: save, remove: remove)
        case .new(.contact): VaultContactSheet(existing: nil, save: save, remove: remove)
        case .edit(let item) where item.kind == .login: VaultLoginSheet(existing: item, save: save, remove: remove)
        case .edit(let item) where item.kind == .card: VaultCardSheet(existing: item, save: save, remove: remove)
        case .edit(let item): VaultContactSheet(existing: item, save: save, remove: remove)
        }
    }
}

/// What every vault form has around its fields: Cancel (which asks before it drops what was typed) and Save in the
/// bar, the failure the Mac answered, and for a saved item its Delete, after a confirmation.
private struct VaultFormFrame<Fields: View>: View {
    let title: String
    let existing: VaultItem?
    let dirty: Bool
    let complete: Bool
    let commit: () async -> SettingsFailure?
    let remove: (VaultItem) async -> SettingsFailure?
    @ViewBuilder let fields: () -> Fields
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var working: Bool = false
    @State private var problem: SettingsFailure?
    @State private var discardAsked: Bool = false
    @State private var deleteAsked: Bool = false

    var body: some View {
        NavigationStack {
            SettingsScroll(title: title) {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                fields()
                if let existing {
                    GroupedSection(header: nil, footer: nil) {
                        Button { deleteAsked = true } label: {
                            Text(vaultDeleteLabel(existing.kind)).textRole(.body).foregroundStyle(Tone.failure)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row).contentShape(Rectangle())
                        }
                        .buttonStyle(RowPressStyle())
                        .accessibilityIdentifier("vaultForm.delete")
                    }
                    .disabled(working)
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { if dirty { discardAsked = true } else { dismiss() } } label: { AppLabel(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), systemImage: "xmark", textStyle: .body) }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button { Task { await run(commit) } } label: { AppLabel(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"), systemImage: "checkmark", textStyle: .body) }
                        .disabled(working || !complete || (existing != nil && !dirty))
                        .accessibilityIdentifier("vaultForm.save")
                }
            }
            .confirmationDialog(String(localized: "Discard your changes?", comment: "Edit sheet: cancel with unsaved changes"), isPresented: $discardAsked, titleVisibility: .visible) {
                Button(String(localized: "Discard", comment: "Edit sheet: throws the changes away"), role: .destructive) { dismiss() }
            }
            .confirmationDialog(existing.map { vaultDeleteTitle($0.kind) } ?? "", isPresented: $deleteAsked, titleVisibility: .visible) {
                if let existing {
                    Button(String(localized: "Delete", comment: "Vault: removes an item"), role: .destructive) { Task { await run { await remove(existing) } } }
                }
            } message: {
                if let existing { Text(vaultDeleteWords(existing)) }
            }
        }
        .presentationDetents([.large])
        .interactiveDismissDisabled(dirty || working)
    }

    private func run(_ call: () async -> SettingsFailure?) async {
        working = true
        problem = await call()
        working = false
        if problem == nil { dismiss() }
    }
}

/// The delete row of a saved item's form.
func vaultDeleteLabel(_ kind: VaultKind) -> String {
    switch kind {
    case .login: String(localized: "Delete login", comment: "Vault form: removes the login")
    case .card: String(localized: "Delete card", comment: "Vault form: removes the card")
    case .contact: String(localized: "Delete contact", comment: "Vault form: removes the contact")
    }
}

/// The placeholder of a secret box of a saved item: left empty, what is saved stays.
private var keptPlaceholder: String { String(localized: "Saved: write to change it", comment: "Vault form: a saved secret's empty box keeps it") }

/// A login: its website, its username, its password (written, never shown back) and its notes.
private struct VaultLoginSheet: View {
    let existing: VaultItem?
    let save: (VaultDraft) async -> SettingsFailure?
    let remove: (VaultItem) async -> SettingsFailure?
    @State private var website: String = ""
    @State private var username: String = ""
    @State private var password: String = ""
    @State private var notes: String = ""

    private var dirty: Bool {
        website != (existing?.website ?? "") || username != (existing?.username ?? "") || !password.isEmpty || !notes.isEmpty
    }

    var body: some View {
        VaultFormFrame(
            title: existing == nil ? String(localized: "New login", comment: "Vault: the new login form's title") : String(localized: "Edit login", comment: "Vault: the login form's title"),
            existing: existing, dirty: dirty, complete: vaultWebsiteHolds(website) && (existing != nil || !password.isEmpty), commit: commit, remove: remove
        ) {
            GroupedSection(
                header: nil,
                footer: String(localized: "A site and the account you sign in with. Dot types it for you where you ask, on that site, a page under it, or where that site signs you in.", comment: "Vault: what a login is")
            ) {
                VaultField(label: String(localized: "Website", comment: "Vault form: a login's site"), trailing: nil, problem: nil) {
                    TextField(String("example.com"), text: $website).keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                        .accessibilityIdentifier("vaultForm.website")
                }
                VaultField(label: String(localized: "Username or email (optional)", comment: "Vault form: a login's username"), trailing: nil, problem: nil) {
                    TextField(String(), text: $username).textContentType(.username).textInputAutocapitalization(.never).autocorrectionDisabled()
                        .accessibilityIdentifier("vaultForm.username")
                }
                VaultField(label: String(localized: "Password", comment: "Vault form: a login's password"), trailing: nil, problem: nil) {
                    SecureField(existing == nil ? String() : keptPlaceholder, text: $password).textContentType(.password).textInputAutocapitalization(.never).autocorrectionDisabled()
                        .accessibilityIdentifier("vaultForm.password")
                }
            }
            GroupedSection(header: nil, footer: existing == nil ? nil : String(localized: "Saved notes stay as they are unless you write new ones.", comment: "Vault form: a saved login's notes are kept")) {
                VaultField(label: String(localized: "Notes (optional)", comment: "Vault form: a login's notes"), trailing: nil, problem: nil) {
                    SecureField(existing == nil ? String() : keptPlaceholder, text: $notes).textInputAutocapitalization(.never).autocorrectionDisabled()
                        .accessibilityIdentifier("vaultForm.notes")
                }
            }
        }
        .onAppear {
            website = existing?.website ?? ""
            username = existing?.username ?? ""
        }
        .onDisappear {
            password = ""
            notes = ""
        }
    }

    private func commit() async -> SettingsFailure? {
        await save(
            .login(
                VaultLoginDraft(
                    website: website.trimmingCharacters(in: .whitespacesAndNewlines), username: username.trimmingCharacters(in: .whitespacesAndNewlines),
                    password: password.isEmpty ? nil : password, notes: notes.isEmpty ? nil : notes)))
    }
}

/// A card: its number (checked as it is typed), expiry, security code and name, written and never shown back; its
/// nickname; and a billing address if it has one.
private struct VaultCardSheet: View {
    let existing: VaultItem?
    let save: (VaultDraft) async -> SettingsFailure?
    let remove: (VaultItem) async -> SettingsFailure?
    @State private var number: String = ""
    @State private var expiry: String = ""
    @State private var code: String = ""
    @State private var name: String = ""
    @State private var nickname: String = ""
    @State private var billed: Bool = false
    @State private var billing: [String: String] = [:]

    private var today: CardExpiry {
        let now: DateComponents = Calendar.current.dateComponents([.year, .month], from: .now)
        return CardExpiry(month: now.month ?? 1, year: now.year ?? 2026)
    }

    private var numberProblem: CardNumberProblem? { number.isEmpty ? nil : cardNumberProblem(number, finished: false) }
    private var expiryWrong: ExpiryProblem? { expiry.isEmpty ? nil : expiryProblem(expiry, today: today, finished: false) }

    private var complete: Bool {
        let numberFine: Bool = number.isEmpty ? existing != nil : cardNumberProblem(number, finished: true) == nil
        let expiryFine: Bool = expiry.isEmpty ? existing != nil : expiryProblem(expiry, today: today, finished: true) == nil
        return numberFine && expiryFine && securityCodeHolds(code)
    }

    private var dirty: Bool {
        !number.isEmpty || !expiry.isEmpty || !code.isEmpty || !name.isEmpty || nickname != (existing?.nickname ?? "") || billed != !(existing?.fields.isEmpty ?? true)
            || (billed && billing != (existing?.fields ?? [:]))
    }

    var body: some View {
        VaultFormFrame(
            title: existing == nil ? String(localized: "New card", comment: "Vault: the new card form's title") : String(localized: "Edit card", comment: "Vault: the card form's title"),
            existing: existing, dirty: dirty, complete: complete, commit: commit, remove: remove
        ) {
            GroupedSection(header: nil, footer: String(localized: "A card kept in your Mac's Keychain. Dot never sees its number, expiry or code.", comment: "Vault: what a card is")) {
                VaultField(
                    label: String(localized: "Card number", comment: "Vault form: a card's number"),
                    trailing: number.isEmpty || cardBrand(cardDigits(number) ?? "") == "other" ? nil : vaultBrandName(cardBrand(cardDigits(number) ?? "")),
                    problem: numberProblem.map(cardNumberWords)
                ) {
                    ShapedDigitsField(
                        text: $number,
                        placeholder: existing.map { String(localized: "Saved: •••• \($0.last4 ?? "")", comment: "Vault form: a saved card number's empty box; the argument is its last four digits") } ?? String("1234 5678 9012 3456"),
                        shape: { typed, _ in cardNumberTyping(typed) }
                    )
                    .privacySensitive()
                    .accessibilityIdentifier("vaultForm.number")
                }
                VaultField(label: String(localized: "Expiry (MM / YY)", comment: "Vault form: a card's expiry"), trailing: nil, problem: expiryWrong.map(expiryWords)) {
                    ShapedDigitsField(
                        text: $expiry,
                        placeholder: existing == nil ? String(localized: "MM/YY", comment: "Vault form: the expiry's placeholder") : keptPlaceholder,
                        shape: { typed, deleting in expiryTyping(typed, deleting: deleting) }
                    )
                    .accessibilityIdentifier("vaultForm.expiry")
                }
                VaultField(
                    label: String(localized: "Security code (optional)", comment: "Vault form: a card's security code"), trailing: nil,
                    problem: securityCodeHolds(code) ? nil : String(localized: "A security code has 3 or 4 digits.", comment: "Vault form: a wrong security code")
                ) {
                    SecureField(existing == nil ? String() : keptPlaceholder, text: $code).keyboardType(.numberPad)
                        .accessibilityIdentifier("vaultForm.code")
                }
                VaultField(label: String(localized: "Name on the card (optional)", comment: "Vault form: the name printed on a card"), trailing: nil, problem: nil) {
                    TextField(existing == nil ? String() : keptPlaceholder, text: $name).textContentType(.name).autocorrectionDisabled().privacySensitive()
                        .accessibilityIdentifier("vaultForm.name")
                }
            }
            GroupedSection(header: nil, footer: String(localized: "Like Travel or Work: how the card is named in lists.", comment: "Vault form: what a card's nickname is")) {
                VaultField(label: String(localized: "Nickname (optional)", comment: "Vault form: a card's nickname"), trailing: nil, problem: nil) {
                    TextField(String(localized: "Travel", comment: "Vault form: a card nickname's placeholder"), text: $nickname)
                        .accessibilityIdentifier("vaultForm.nickname")
                }
            }
            GroupedSection(header: nil, footer: nil) {
                ToggleRow(systemImage: nil, title: String(localized: "Billing address", comment: "Vault form: whether a card has a billing address"), description: nil, isOn: $billed, footnote: nil)
                if billed {
                    ForEach(vaultBillingFields, id: \.self) { field in detailField(field) }
                }
            }
        }
        .onAppear {
            nickname = existing?.nickname ?? ""
            billing = existing?.fields ?? [:]
            billed = !(existing?.fields.isEmpty ?? true)
        }
        .onDisappear {
            number = ""
            expiry = ""
            code = ""
            name = ""
        }
    }

    private func detailField(_ field: String) -> some View {
        VaultField(label: vaultDetailLabel(field), trailing: nil, problem: nil) {
            TextField(String(), text: Binding(get: { billing[field] ?? "" }, set: { billing[field] = $0 })).autocorrectionDisabled()
        }
    }

    private func commit() async -> SettingsFailure? {
        let written: [String: String] = Dictionary(uniqueKeysWithValues: vaultBillingFields.map { ($0, (billing[$0] ?? "").trimmingCharacters(in: .whitespaces)) })
        let address: [String: String]? = billed ? written : (existing == nil ? nil : [:])
        return await save(
            .card(
                VaultCardDraft(
                    number: number.isEmpty ? nil : number, expiry: expiry.isEmpty ? nil : expiry, code: code.isEmpty ? nil : code,
                    name: name.trimmingCharacters(in: .whitespaces).isEmpty ? nil : name.trimmingCharacters(in: .whitespaces),
                    nickname: nickname.trimmingCharacters(in: .whitespaces), billing: address)))
    }
}

/// A contact: a label and the details Dot may type into forms (none of them a secret).
private struct VaultContactSheet: View {
    let existing: VaultItem?
    let save: (VaultDraft) async -> SettingsFailure?
    let remove: (VaultItem) async -> SettingsFailure?
    @State private var label: String = ""
    @State private var details: [String: String] = [:]

    private var trimmed: [String: String] {
        Dictionary(uniqueKeysWithValues: vaultContactFields.map { ($0, (details[$0] ?? "").trimmingCharacters(in: .whitespaces)) })
    }

    private var dirty: Bool {
        label != (existing?.label ?? "") || trimmed.filter { !$0.value.isEmpty } != (existing?.fields ?? [:]).filter { !$0.value.isEmpty }
    }

    private var complete: Bool {
        !label.trimmingCharacters(in: .whitespaces).isEmpty && trimmed.values.contains { !$0.isEmpty } && vaultEmailHolds(details["email"] ?? "")
    }

    var body: some View {
        VaultFormFrame(
            title: existing == nil ? String(localized: "New contact", comment: "Vault: the new contact form's title") : String(localized: "Edit contact", comment: "Vault: the contact form's title"),
            existing: existing, dirty: dirty, complete: complete, commit: commit, remove: remove
        ) {
            GroupedSection(header: nil, footer: String(localized: "Details Dot may type into forms for you: a name, an address, a phone number, an email.", comment: "Vault: what a contact is")) {
                VaultField(label: String(localized: "Label", comment: "Vault form: a contact's label"), trailing: nil, problem: nil) {
                    TextField(String(localized: "Home", comment: "Vault form: a contact label's placeholder"), text: $label)
                        .accessibilityIdentifier("vaultForm.label")
                }
            }
            GroupedSection(header: nil, footer: nil) {
                ForEach(vaultContactFields.filter { $0 != "phone" && $0 != "email" }, id: \.self) { field in detailField(field) }
            }
            GroupedSection(header: nil, footer: nil) {
                detailField("phone")
                detailField("email")
            }
        }
        .onAppear {
            label = existing?.label ?? ""
            details = existing?.fields ?? [:]
        }
    }

    private func detailField(_ field: String) -> some View {
        VaultField(
            label: vaultDetailLabel(field), trailing: nil,
            problem: field == "email" && !vaultEmailHolds(details["email"] ?? "") ? String(localized: "The email address does not look right.", comment: "Vault form: a wrong email") : nil
        ) {
            TextField(String(), text: Binding(get: { details[field] ?? "" }, set: { details[field] = $0 }))
                .keyboardType(field == "email" ? .emailAddress : field == "phone" ? .phonePad : .default)
                .textInputAutocapitalization(field == "email" ? .never : .words).autocorrectionDisabled()
                .accessibilityIdentifier("vaultForm.\(field)")
        }
    }

    private func commit() async -> SettingsFailure? {
        await save(.contact(VaultContactDraft(label: label.trimmingCharacters(in: .whitespaces), fields: trimmed)))
    }
}

/// The label of a detail of a contact or a billing address.
func vaultDetailLabel(_ field: String) -> String {
    switch field {
    case "name": String(localized: "Full name", comment: "Vault form: a contact's name")
    case "address": String(localized: "Address", comment: "Vault form: a street address")
    case "address2": String(localized: "Address line 2", comment: "Vault form: the second line of an address")
    case "city": String(localized: "City", comment: "Vault form: an address's city")
    case "region": String(localized: "State or region", comment: "Vault form: an address's state or region")
    case "postal_code": String(localized: "Postal code", comment: "Vault form: an address's postal code")
    case "country": String(localized: "Country", comment: "Vault form: an address's country")
    case "phone": String(localized: "Phone", comment: "Vault form: a phone number")
    case "email": String(localized: "Email", comment: "Vault form: an email address")
    default: field
    }
}

/// What is wrong with a card number, in words.
func cardNumberWords(_ problem: CardNumberProblem) -> String {
    switch problem {
    case .notDigits: String(localized: "A card number is made of digits.", comment: "Vault form: a card number with letters")
    case .length: String(localized: "A card number has 12 to 19 digits.", comment: "Vault form: a card number of the wrong length")
    case .checkDigit: String(localized: "This number does not look right: check its digits.", comment: "Vault form: a card number whose check digit fails")
    }
}

/// What is wrong with an expiry, in words.
func expiryWords(_ problem: ExpiryProblem) -> String {
    switch problem {
    case .unreadable: String(localized: "Write the expiry as month and year, like 08/29.", comment: "Vault form: an unreadable expiry")
    case .expired: String(localized: "This card has expired.", comment: "Vault form: an expiry that has passed")
    case .tooFar: String(localized: "This expiry is too far ahead for a card.", comment: "Vault form: an expiry too many years ahead")
    }
}
