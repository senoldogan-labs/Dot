/// The words of "Saved passwords" (item 3881). The engine's reasons for a row left out stay in its own words.
public struct PasswordWords: Equatable, Sendable {
    public let title: String
    public let importWhy: String
    public let importFile: String
    public let importing: String
    /// `%1$@` is how many logins were taken, `%2$@` the kind of export.
    public let taken: String
    /// `%1$@` is how many passwords changed, `%2$@` which.
    public let updated: String
    /// `%1$@` of `%2$@` rows were left out, `%3$@` says why.
    public let leftOut: String
    public let notesLeftOut: String
    public let stopped: String
    public let stillPlain: String
    public let moveToTrash: String
    public let inTrash: String
    public let notRead: String
    public let search: String
    public let none: String
    public let show: String
    public let hide: String
    /// Another window came in front while macOS asked.
    public let notInFront: String
    public let copied: String
    public let hiddenAgain: String
    /// What macOS says Dot Pair is trying to do, after its name.
    public let unlockReason: String
}

public let englishPasswordWords: PasswordWords = PasswordWords(
    title: "Saved passwords",
    importWhy: "Take the logins of a CSV file exported from Chrome, Safari, Firefox, 1Password or Bitwarden.",
    importFile: "Choose a CSV file…",
    importing: "Importing…",
    taken: "Taken: %1$@ (%2$@)",
    updated: "Passwords updated: %1$@ (%2$@)",
    leftOut: "Left out: %1$@ of %2$@ rows. %3$@",
    notesLeftOut: "Saved without their notes, which were too long: %@",
    stopped: "The import stopped: %@",
    stillPlain: "The file still holds your passwords in plain text.",
    moveToTrash: "Move the file to the Trash",
    inTrash: "The file is in the Trash. Empty the Trash to delete it.",
    notRead: "The file could not be read",
    search: "Search by site",
    none: "No passwords saved yet",
    show: "Show",
    hide: "Hide",
    notInFront: "Another window was in front, so the password was not shown. Press Show again.",
    copied: "Copied. It leaves the clipboard in 60 seconds.",
    hiddenAgain: "A password hides after 30 seconds, or when you leave this window.",
    unlockReason: "show a saved password"
)

public let turkishPasswordWords: PasswordWords = PasswordWords(
    title: "Kayıtlı parolalar",
    importWhy: "Chrome, Safari, Firefox, 1Password ya da Bitwarden'dan dışa aktarılmış bir CSV dosyasındaki girişleri al.",
    importFile: "CSV dosyası seç…",
    importing: "İçe aktarılıyor…",
    taken: "Alınan: %1$@ (%2$@)",
    updated: "Güncellenen parola: %1$@ (%2$@)",
    leftOut: "%2$@ satırdan %1$@ tanesi alınmadı. %3$@",
    notesLeftOut: "Notu çok uzun olduğu için notsuz kaydedilen: %@",
    stopped: "İçe aktarma durdu: %@",
    stillPlain: "Dosyada parolaların hâlâ açık yazıyor.",
    moveToTrash: "Dosyayı Çöp Sepeti'ne taşı",
    inTrash: "Dosya Çöp Sepeti'nde. Silmek için Çöp Sepeti'ni boşalt.",
    notRead: "Dosya okunamadı",
    search: "Siteye göre ara",
    none: "Henüz kayıtlı parola yok",
    show: "Göster",
    hide: "Gizle",
    notInFront: "Önde başka bir pencere vardı, bu yüzden parola gösterilmedi. Göster'e yeniden bas.",
    copied: "Kopyalandı. 60 saniye sonra panodan silinir.",
    hiddenAgain: "Parola 30 saniye sonra ya da bu pencereden ayrılınca gizlenir.",
    unlockReason: "kayıtlı bir parolayı göstermek"
)
