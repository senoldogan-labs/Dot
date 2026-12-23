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
    public let allowTailscale: String
    public let allowTailscaleWhy: String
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
    /// `%@` is the time Dot confirmed, so the receipt says when, not that the stop still stands.
    public let stopConfirmed: String
    public let stopUnconfirmed: String
    public let oneMissingGrant: String
    public let missingGrants: String
    public let grant: String
    public let close: String
    public let failed: String
    public let setup: SetupWords
    public let apps: AppWords
    public let passwords: PasswordWords
    public let faces: FaceWords
}

/// The words of "Set up on this Mac" (item 3859).
public struct SetupWords: Equatable, Sendable {
    public let title: String
    public let back: String
    public let signedIn: String
    public let needsYou: String
    public let off: String
    public let reading: String
    public let mail: String
    public let mailWhy: String
    public let signIn: String
    public let signInAnother: String
    public let signInAgain: String
    public let ranOut: String
    public let allowDrafts: String
    public let draftsAllowed: String
    /// `%@` is the provider's name.
    public let sayYes: String
    /// `%1$@` is the provider's name, `%2$@` the names its client is saved under.
    public let notConfigured: String
    public let vault: String
    public let vaultWhy: String
    public let vaultInstall: String
    public let vaultNoApp: String
    public let vaultConnect: String
    public let vaultWaiting: String
    public let vaultKey: String
    public let vaultUseKey: String
    public let vaultOrKey: String
    /// `%1$@` is the vaults' names, `%2$@` how many logins they hold.
    public let vaultReads: String
    public let vaultReadsNothing: String
    public let on: String
    public let messages: String
    public let messagesWhy: String
    public let messagesSwitch: String
    public let numbers: String
    public let ownOnly: String
    public let handlePlaceholder: String
    public let sendCode: String
    /// `%@` is the number or address.
    public let codeSent: String
    public let codeField: String
    public let confirmCode: String
    public let removeHandleAsk: String
    public let grants: String
    public let fullDisk: String
    public let granted: String
    public let missing: String
    public let noDatabase: String
    public let noDatabaseWhy: String
    /// `%@` is the program macOS holds responsible for Dot.
    public let fullDiskWhy: String
    public let automation: String
    public let allowed: String
    public let notAsked: String
    public let refused: String
    public let notOpen: String
    public let unknown: String
    /// `%@` is the program macOS holds responsible for Dot.
    public let automationWhy: String
    public let theProgram: String
    public let openSettings: String
    public let askMacOS: String
    public let answerMacOS: String
    public let talk: String
    public let experimental: String
    public let talkWhy: String
    public let talkUnavailable: String
    public let talkMissingKey: String
    public let talkUnsafe: String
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
    allowTailscale: "Turn on HTTPS",
    allowTailscaleWhy: "Tailscale needs HTTPS turned on first. Turn it on on Tailscale's page, then press Set up again.",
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
    stopConfirmed: "Dot confirmed the stop at %@.",
    stopUnconfirmed: "Dot did not confirm the stop",
    oneMissingGrant: "1 permission needed",
    missingGrants: "%d permissions needed",
    grant: "Allow",
    close: "Close",
    failed: "Dot did not answer",
    setup: SetupWords(
        title: "Set up on this Mac",
        back: "Back",
        signedIn: "Signed in",
        needsYou: "Needs you",
        off: "Off",
        reading: "Checking…",
        mail: "Mail",
        mailWhy: "Dot only reads your mail until you let an account write drafts and send.",
        signIn: "Sign in",
        signInAnother: "Add another account",
        signInAgain: "Sign in again",
        ranOut: "If an account's sign-in ran out, sign it in again.",
        allowDrafts: "Allow drafts and sending",
        draftsAllowed: "Drafts and sending allowed",
        sayYes: "Say yes on the %@ page in your browser. This page follows.",
        notConfigured: "Not set up yet: first make your own sign-in app with %1$@ (docs/extending.md). Names it is saved under: %2$@",
        vault: "1Password",
        vaultWhy: "Connect makes a vault “Shared with Dot” and an account that only reads it. The 1Password app asks you first.",
        vaultInstall: "1Password's command line tool is not on this Mac. Run this in Terminal:",
        vaultNoApp: "1Password's app is not on this Mac. Paste a service account key instead.",
        vaultConnect: "Connect 1Password",
        vaultWaiting: "Waiting for 1Password…",
        vaultKey: "Service account key",
        vaultUseKey: "Use this key",
        vaultOrKey: "Or paste a key you made at 1password.com (it starts with ops_):",
        vaultReads: "Reads %1$@ · %2$@ logins",
        vaultReadsNothing: "Dot holds a key, but it reads no vault. Connect again.",
        on: "On",
        messages: "iMessage",
        messagesWhy: "Message yourself from your iPhone: Dot reads that conversation in Messages and answers there.",
        messagesSwitch: "Reach Dot from iMessage",
        numbers: "Your number or Apple ID",
        ownOnly: "Connect only your own: what it writes to this Mac runs as your command.",
        handlePlaceholder: "+1 555 123 4567 or email",
        sendCode: "Send a code",
        codeSent: "A code went to %@. Type the code you read on your iPhone.",
        codeField: "Code",
        confirmCode: "Confirm",
        removeHandleAsk: "Dot will no longer read messages from it.",
        grants: "macOS permissions",
        fullDisk: "Full Disk Access",
        granted: "Granted",
        missing: "Missing",
        noDatabase: "No messages yet",
        noDatabaseWhy: "Open Messages on this Mac and sign in with your Apple ID.",
        fullDiskWhy: "To read your messages. Switch %@ on in System Settings, then restart Dot.",
        automation: "Automation for Messages",
        allowed: "Allowed",
        notAsked: "Not asked yet",
        refused: "Refused",
        notOpen: "Messages is closed",
        unknown: "Not known",
        automationWhy: "To send Dot's answers. It lets %@ control Messages.",
        theProgram: "the app that runs Dot",
        openSettings: "Open Settings",
        askMacOS: "Ask macOS",
        answerMacOS: "Answer macOS's question on this Mac…",
        talk: "Talk to Dot",
        experimental: "Experimental",
        talkWhy: "While you talk, what the microphone hears goes to Google's Gemini Live; on the free tier Google may use it to improve its products. Dot's short status lines and answers go there as text, to be spoken. It uses your Google AI Studio key.",
        talkUnavailable: "Talk to Dot needs a Mac with Apple silicon.",
        talkMissingKey: "Add your Google AI Studio key: on the iPhone, Settings › AI services.",
        talkUnsafe: "Dot was started with CADENCE_SMART_TURN, a voice model it cannot check. Remove it and restart Dot."
    ),
    apps: englishAppWords,
    passwords: englishPasswordWords,
    faces: englishFaceWords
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
    allowTailscale: "HTTPS'i aç",
    allowTailscaleWhy: "Tailscale önce HTTPS'in açılmasını istiyor. Tailscale'in sayfasında aç, sonra yeniden Kur'a bas.",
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
    stopConfirmed: "Dot durdurmayı %@ saatinde onayladı.",
    stopUnconfirmed: "Dot durdurmayı onaylamadı",
    oneMissingGrant: "1 izin gerekiyor",
    missingGrants: "%d izin gerekiyor",
    grant: "İzin ver",
    close: "Kapat",
    failed: "Dot cevap vermedi",
    setup: SetupWords(
        title: "Bu Mac'te ayarla",
        back: "Geri",
        signedIn: "Oturum açık",
        needsYou: "Seni bekliyor",
        off: "Kapalı",
        reading: "Bakılıyor…",
        mail: "E-posta",
        mailWhy: "Bir hesaba taslak yazma ve gönderme izni vermedikçe Dot e-postanı yalnızca okur.",
        signIn: "Oturum aç",
        signInAnother: "Başka hesap ekle",
        signInAgain: "Yeniden oturum aç",
        ranOut: "Bir hesabın oturum süresi dolduysa yeniden oturum aç.",
        allowDrafts: "Taslak ve göndermeye izin ver",
        draftsAllowed: "Taslak ve gönderme açık",
        sayYes: "Tarayıcındaki %@ sayfasında onay ver. Burası kendiliğinden yenilenir.",
        notConfigured: "Henüz kurulmadı: önce %1$@ tarafında kendi giriş uygulamanı oluştur (docs/extending.md). Kaydedileceği adlar: %2$@",
        vault: "1Password",
        vaultWhy: "Bağlan, “Shared with Dot” adlı bir kasa ve onu yalnızca okuyabilen bir hesap oluşturur. Önce 1Password uygulaması sana sorar.",
        vaultInstall: "1Password'ün komut satırı aracı bu Mac'te yok. Terminal'de şunu çalıştır:",
        vaultNoApp: "1Password uygulaması bu Mac'te yok. Onun yerine bir hizmet hesabı anahtarı yapıştır.",
        vaultConnect: "1Password'e bağlan",
        vaultWaiting: "1Password bekleniyor…",
        vaultKey: "Hizmet hesabı anahtarı",
        vaultUseKey: "Bu anahtarı kullan",
        vaultOrKey: "Ya da 1password.com'da oluşturduğun bir anahtarı yapıştır (ops_ ile başlar):",
        vaultReads: "Okuduğu: %1$@ · %2$@ giriş bilgisi",
        vaultReadsNothing: "Dot'ta bir anahtar var ama hiçbir kasayı okumuyor. Yeniden bağlan.",
        on: "Açık",
        messages: "iMessage",
        messagesWhy: "iPhone'undan kendine mesaj at: Dot, Mesajlar'daki o sohbeti okur ve orada yanıtlar.",
        messagesSwitch: "Dot'a iMessage'tan yaz",
        numbers: "Numaran ya da Apple Kimliğin",
        ownOnly: "Yalnızca kendininkini bağla: oradan bu Mac'e yazılan, senin komutun olarak çalışır.",
        handlePlaceholder: "+90 5xx xxx xx xx ya da e-posta",
        sendCode: "Kod gönder",
        codeSent: "%@ için kod gönderildi. iPhone'unda okuduğun kodu yaz.",
        codeField: "Kod",
        confirmCode: "Onayla",
        removeHandleAsk: "Dot oradan gelen mesajları artık okumaz.",
        grants: "macOS izinleri",
        fullDisk: "Tam Disk Erişimi",
        granted: "Verildi",
        missing: "Yok",
        noDatabase: "Henüz mesaj yok",
        noDatabaseWhy: "Bu Mac'te Mesajlar'ı aç ve Apple Kimliğinle giriş yap.",
        fullDiskWhy: "Mesajlarını okumak için. Sistem Ayarları'nda %@ için aç, sonra Dot'u yeniden başlat.",
        automation: "Mesajlar için Otomasyon",
        allowed: "İzinli",
        notAsked: "Henüz sorulmadı",
        refused: "Reddedildi",
        notOpen: "Mesajlar kapalı",
        unknown: "Bilinmiyor",
        automationWhy: "Dot'un yanıtlarını göndermek için. %@ uygulamasının Mesajlar'ı yönetmesine izin verir.",
        theProgram: "Dot'u çalıştıran uygulama",
        openSettings: "Ayarlar'ı aç",
        askMacOS: "macOS'a sor",
        answerMacOS: "macOS'un sorusunu bu Mac'te yanıtla…",
        talk: "Dot ile konuş",
        experimental: "Deneysel",
        talkWhy: "Konuşurken mikrofonun duyduğu Google'ın Gemini Live'ına gider; ücretsiz katmanda Google bunu ürünlerini geliştirmek için kullanabilir. Dot'un kısa durum cümleleri ve cevapları da seslendirilmek üzere metin olarak oraya gider. Google AI Studio anahtarın kullanılır.",
        talkUnavailable: "Dot ile konuşmak için Apple çipli bir Mac gerekir.",
        talkMissingKey: "Google AI Studio anahtarını ekle: iPhone'da Ayarlar › Yapay zekâ hizmetleri.",
        talkUnsafe: "Dot, denetleyemediği bir ses modeli olan CADENCE_SMART_TURN ile başlatılmış. Onu kaldırıp Dot'u yeniden başlat."
    ),
    apps: turkishAppWords,
    passwords: turkishPasswordWords,
    faces: turkishFaceWords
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
