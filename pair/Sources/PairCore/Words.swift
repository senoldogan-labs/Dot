import Foundation

/// Every word Dot Pair shows, in one language.
public struct Words: Equatable, Sendable {
    public let running: String
    public let onePhone: String
    public let manyPhones: String
    public let engineDown: String
    public let engineFailing: String
    public let checking: String
    public let startEngine: String
    public let restartEngine: String
    public let restartNeeded: String
    public let installTailscale: String
    public let installTailscaleWhy: String
    public let signInTailscale: String
    public let signInTailscaleWhy: String
    public let setUp: String
    public let setUpWhy: String
    public let scanWithCamera: String
    public let newCode: String
    public let copyLink: String
    public let copied: String
    public let paired: String
    public let phones: String
    public let noPhones: String
    public let remove: String
    public let removeAsk: String
    public let cancel: String
    public let stopAll: String
    public let stopAsk: String
    public let stopping: String
    public let stopConfirmed: String
    public let stopUnconfirmed: String
    public let oneMissingGrant: String
    public let missingGrants: String
    public let grant: String
    public let close: String
    public let failed: String
}

public let englishWords: Words = Words(
    running: "Running",
    onePhone: "1 phone",
    manyPhones: "%d phones",
    engineDown: "Dot is not running",
    engineFailing: "Dot is not answering as it should",
    checking: "Checking…",
    startEngine: "Start Dot",
    restartEngine: "Restart Dot",
    restartNeeded: "Dot takes up the new address when it starts again",
    installTailscale: "Install Tailscale",
    installTailscaleWhy: "Your phone reaches this Mac through Tailscale",
    signInTailscale: "Open Tailscale",
    signInTailscaleWhy: "Sign in to Tailscale on this Mac",
    setUp: "Set up",
    setUpWhy: "Let Dot answer your phone through Tailscale",
    scanWithCamera: "Scan with the iPhone camera",
    newCode: "New code",
    copyLink: "Copy link",
    copied: "Copied",
    paired: "Paired",
    phones: "Phones",
    noPhones: "No phone is paired yet",
    remove: "Remove",
    removeAsk: "This phone will no longer reach Dot.",
    cancel: "Cancel",
    stopAll: "Stop all",
    stopAsk: "Stop every running task and pause schedules and desktop control until the stop is released?",
    stopping: "Stopping…",
    stopConfirmed: "Dot confirmed the stop.",
    stopUnconfirmed: "Dot did not confirm the stop",
    oneMissingGrant: "1 permission needed",
    missingGrants: "%d permissions needed",
    grant: "Allow",
    close: "Close",
    failed: "Dot did not answer"
)

public let turkishWords: Words = Words(
    running: "Çalışıyor",
    onePhone: "1 telefon",
    manyPhones: "%d telefon",
    engineDown: "Dot çalışmıyor",
    engineFailing: "Dot düzgün cevap vermiyor",
    checking: "Bakılıyor…",
    startEngine: "Dot'u başlat",
    restartEngine: "Dot'u yeniden başlat",
    restartNeeded: "Dot yeni adresi yeniden başlayınca kullanır",
    installTailscale: "Tailscale'i kur",
    installTailscaleWhy: "Telefonun bu Mac'e Tailscale ile ulaşır",
    signInTailscale: "Tailscale'i aç",
    signInTailscaleWhy: "Bu Mac'te Tailscale'e giriş yap",
    setUp: "Kur",
    setUpWhy: "Dot telefonuna Tailscale üzerinden cevap versin",
    scanWithCamera: "iPhone kamerasıyla okut",
    newCode: "Yeni kod",
    copyLink: "Linki kopyala",
    copied: "Kopyalandı",
    paired: "Eşleşti",
    phones: "Telefonlar",
    noPhones: "Henüz eşleşen telefon yok",
    remove: "Kaldır",
    removeAsk: "Bu telefon artık Dot'a ulaşamaz.",
    cancel: "Vazgeç",
    stopAll: "Tümünü durdur",
    stopAsk: "Çalışan tüm görevler durdurulsun mu? Durdurmayı kaldırana kadar zamanlanmış görevler ve masaüstü denetimi bekler.",
    stopping: "Durduruluyor…",
    stopConfirmed: "Dot durdurmayı onayladı.",
    stopUnconfirmed: "Dot durdurmayı onaylamadı",
    oneMissingGrant: "1 izin gerekiyor",
    missingGrants: "%d izin gerekiyor",
    grant: "İzin ver",
    close: "Kapat",
    failed: "Dot cevap vermedi"
)

/// The words for the first of `languages` (`Locale.preferredLanguages`) Dot Pair speaks; English otherwise.
public func words(languages: [String]) -> Words {
    for language: String in languages {
        let code: String = language.lowercased()
        if code.hasPrefix("tr") { return turkishWords }
        if code.hasPrefix("en") { return englishWords }
    }
    return englishWords
}

/// `Running · 2 phones`: the header's line while the engine answers.
public func runningLine(words: Words, phones: Int) -> String {
    switch phones {
    case 0: words.running
    case 1: "\(words.running) · \(words.onePhone)"
    default: "\(words.running) · " + words.manyPhones.replacingOccurrences(of: "%d", with: String(phones))
    }
}
