import Foundation

/// An answer's words as a Turkish voice that learned from books can say them (item 4311): numbers, times, money, signs
/// and foreign names spelled out. The iPhone's own voices do this themselves; Dot's own (`OwnVoice`) stumble over digits.
/// Pure.
enum TurkishWords {
    /// `text` ready to be said.
    static func ready(_ text: String) -> String { sounded(spoken(text)) }

    private static let months = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
    private static let ones = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
    private static let tens = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]

    /// 1984 is "bin dokuz yüz seksen dört".
    static func words(_ number: Int) -> String {
        if number < 0 { return "eksi " + words(-number) }
        if number == 0 { return "sıfır" }
        var left = number
        var parts: [String] = []
        for (size, name) in [(1_000_000_000, "milyar"), (1_000_000, "milyon"), (1_000, "bin")] where left >= size {
            let count = left / size
            parts += count == 1 && size == 1_000 ? [name] : [words(count), name]
            left %= size
        }
        if left >= 100 {
            parts += left / 100 == 1 ? ["yüz"] : [ones[left / 100], "yüz"]
            left %= 100
        }
        parts += [tens[left / 10], ones[left % 10]]
        return parts.filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// A text as it is to be read out: numbers, times, money and signs in words. Voices that learned from books stumble over
    /// digits.
    static func spoken(_ text: String) -> String {
        var text = text
        for (short, long) in abbreviations { text = text.replacing(short, with: long) }
        // addresses: ali@example.com, www.hsl.fi
        text = text.replacing(/(?:https?:\/\/|www\.)/, with: "")
        text = text.replacing(/[\w.\-]+@[\w\-]+(?:\.[\w\-]+)+|\b[a-z][\w\-]*(?:\.[a-z][\w\-]*)*\.(?:com|net|org|gov|edu|tr|fi|de|io|app)\b/) {
            $0.0.replacing("@", with: " et ").replacing(".", with: " nokta ")
        }
        // a code means nothing as a number
        text = text.replacing(/((?:[Kk]od|[Şş]ifre|PIN|[Pp]in)\p{L}*:?\s)(\d{4,8})(?!\d)/) { "\($0.1)\(digits(String($0.2)))" }
        // a telephone number in the groups people say it in
        text = text.replacing(/\b0(\d{3})\s?(\d{3})\s?(\d{2})\s?(\d{2})\b/.wordBoundaryKind(.simple)) { "sıfır \($0.1), \($0.2), \($0.3), \($0.4)" }
        // a date: 29.12.2026
        text = text.replacing(/\b(0?[1-9]|[12]\d|3[01])\.(0?[1-9]|1[0-2])\.((?:19|20)\d\d)\b/.wordBoundaryKind(.simple)) { "\(Int($0.1) ?? 0) \(months[(Int($0.2) ?? 1) - 1]) \($0.3)" }
        // the points of 1.250.000 are only there for the eye
        text = text.replacing(/(^|[^\d.,])(\d{1,3}(?:\.\d{3})+)(?!\d)/) { "\($0.1)\($0.2.replacing(".", with: ""))" }
        // $97,250.50: dollars and pounds are often written the English way round
        text = text.replacing(/([$£]\s?)(\d{1,3}(?:,\d{3})+)(?!\d)/) { "\($0.1)\($0.2.replacing(",", with: ""))" }
        text = text.replacing(/([₺€$£])\s?(\d+(?:[.,]\d+)?)/) { "\($0.2) \($0.1)" }
        text = text.replacing(/(\d+)[.,](\d\d)\s?(₺|TL|€|\$|£)/) { match in
            let (whole, part) = coins[String(match.3)] ?? ("", "")
            return "\(match.1) \(whole) \(Int(match.2) ?? 0) \(part)"
        }
        text = text.replacing(/(\d)\s?(₺|TL|€|\$|£|km\/s|km|m²|cm|mm|m|kg|gr|g|dk|sn|sa|GB|MB|TB|kWh)(?![\p{L}\d])/) { "\($0.1) \(units[String($0.2)] ?? String($0.2))" }
        text = text.replacing(/(\d)G(?![\p{L}\d])/) { "\($0.1) ge" }
        text = text.replacing(/%\s?(\d+)/) { "yüzde \($0.1)" }
        text = text.replacing(/(\d+)\s?%/) { "yüzde \($0.1)" }
        // "9-10 arası" is a span, "3-1" a score, "-2" a temperature
        text = text.replacing(/(\d)\s?[-–]\s?(\d[\d.:]*)(?=\s+aras)/) { "\($0.1) ile \($0.2)" }
        text = text.replacing(/(\d)[-–](\d)/) { "\($0.1) \($0.2)" }
        text = text.replacing(/(^|\s)[-−–](\d)/) { "\($0.1)eksi \($0.2)" }
        text = text.replacing(/(\d+)\s?°C?/) { "\($0.1) derece" }
        // a time: 07.00, 15:30, with the ending of its case
        text = text.replacing(/(^|[^\d.,])([01]?\d|2[0-3])[.:]([0-5]\d)(['’]\p{L}+)?(?![.:]?\d)/) { match in
            guard let hour = Int(match.2), let minute = Int(match.3) else { return String(match.0) }
            return match.1 + clock(hour, minute, ending: match.4.map { String($0.dropFirst()) } ?? "")
        }
        text = text.replacing(/(\d+),(\d+)/) { "\(number($0.1)) virgül \($0.2.hasPrefix("0") ? digits(String($0.2)) : number($0.2))" }
        // a version: 27.2
        text = text.replacing(/(\d+)\.(\d+)(?!\d)/) { "\(number($0.1)) nokta \(number($0.2))" }
        // "3. sırada", but not "Saat 3. Sonra"
        text = text.replacing(/\b(\d+)\.(?=\s\p{Ll})/.wordBoundaryKind(.simple)) { ordinal(Int($0.1) ?? 0) }
        text = text.replacing(/(\d+)['’](\p{L}+)/) { "\(number($0.1))\($0.2)" }
        return text.replacing(/\d+/) { number($0.0) }
    }

    private static let abbreviations = [
        "Dr. ": "doktor ", "Prof. ": "profesör ", "Doç. ": "doçent ", "Av. ": "avukat ", "Sn. ": "sayın ", "vb.": "ve benzeri", "vs.": "vesaire",
        "örn.": "örneğin", "bkz.": "bakınız", "Cad.": "Caddesi", "Sok.": "Sokağı", "Mah.": "Mahallesi", "No:": "numara ", "Tel:": "telefon ",
    ]
    private static let coins = ["₺": ("lira", "kuruş"), "TL": ("lira", "kuruş"), "€": ("avro", "sent"), "$": ("dolar", "sent"), "£": ("sterlin", "peni")]
    private static let units = [
        "₺": "lira", "TL": "lira", "€": "avro", "$": "dolar", "£": "sterlin", "km/s": "kilometre saatte", "km": "kilometre", "m²": "metrekare", "m": "metre",
        "cm": "santimetre", "mm": "milimetre", "kg": "kilo", "gr": "gram", "g": "gram", "sa": "saat", "dk": "dakika", "sn": "saniye", "GB": "gigabayt",
        "MB": "megabayt", "TB": "terabayt", "kWh": "kilovat saat",
    ]

    /// "yedi buçukta", "on dört otuzda", "on üç sıfır beş"
    private static func clock(_ hour: Int, _ minute: Int, ending: String) -> String {
        if minute == 0 { return words(hour) + ending }
        if minute == 30, (1...12).contains(hour) {
            // "otuzda" becomes "buçukta"
            return words(hour) + " buçuk" + (["da": "ta", "dan": "tan"][ending] ?? ending)
        }
        return words(hour) + (minute < 10 ? " sıfır " : " ") + words(minute) + ending
    }

    /// A number in words, or its digits one by one where it is too long or begins with a nought.
    private static func number(_ text: Substring) -> String {
        guard text.count <= 9, !text.hasPrefix("0") || text.count == 1, let number = Int(text) else { return digits(String(text)) }
        return words(number)
    }

    private static func digits(_ text: String) -> String {
        let spoken: [String] = text.compactMap(\.wholeNumberValue).map { words($0) }
        // six of them are easier to follow in two halves
        guard spoken.count == 6 else { return spoken.joined(separator: " ") }
        return spoken[..<3].joined(separator: " ") + ", " + spoken[3...].joined(separator: " ")
    }

    /// 23 is "yirmi üçüncü".
    static func ordinal(_ number: Int) -> String {
        var parts = words(number).split(separator: " ").map(String.init)
        let last = parts.removeLast()
        let endings = ["bir": "birinci", "iki": "ikinci", "üç": "üçüncü", "dört": "dördüncü", "beş": "beşinci", "altı": "altıncı", "yedi": "yedinci", "sekiz": "sekizinci",
                       "dokuz": "dokuzuncu", "on": "onuncu", "yirmi": "yirminci", "otuz": "otuzuncu", "kırk": "kırkıncı", "elli": "ellinci", "altmış": "altmışıncı",
                       "yetmiş": "yetmişinci", "seksen": "sekseninci", "doksan": "doksanıncı", "yüz": "yüzüncü", "bin": "bininci", "sıfır": "sıfırıncı"]
        return (parts + [endings[last] ?? last + "ıncı"]).joined(separator: " ")
    }

    /// Foreign names spelled the way a Turk says them, for a voice that has only ever read Turkish.
    static func sounded(_ text: String) -> String {
        let text = names.reduce(text) { text, name in text.replacing(name.0) { "\($0.1)\(name.1)" } }
        // TBMM and THY cannot be read as words
        return text.replacing(/(^|[^\p{L}])([BCÇDFGHJKLMNPRSŞTVYZ]{2,6})(?!\p{L})/) { "\($0.1)\($0.2.map { letters[$0] ?? String($0) }.joined(separator: " "))" }
    }

    private static let letters: [Character: String] = [
        "B": "be", "C": "ce", "Ç": "çe", "D": "de", "F": "fe", "G": "ge", "H": "he", "J": "je", "K": "ka", "L": "le", "M": "me", "N": "ne", "P": "pe",
        "R": "re", "S": "se", "Ş": "şe", "T": "te", "V": "ve", "Y": "ye", "Z": "ze",
    ]

    /// Found by letting the voices say each spelling and choosing one that dictation wrote down as the name. What suits one of
    /// the two networks suits the other.
    private nonisolated(unsafe) static let names: [(Regex<(Substring, Substring)>, String)] = [
        ("WhatsApp", "vatsap"), ("App Store", "ep stor"), ("Apple", "epıl"), ("iPhone", "ayfon"), ("iPad", "aypet"), ("iCloud", "ayklaud"),
        ("iOS", "ayoes"), ("MacBook", "mekbuk"), ("Mac", "mek"), ("AirPods", "eyrpods"), ("FaceTime", "feystaym"), ("Face ID", "feys aydi"),
        ("YouTube", "yutub"), ("Spotify", "spotifay"), ("Netflix", "netfliks"), ("Google", "gugıl"), ("Gmail", "cimeyl"), ("Chrome", "krom"),
        ("Facebook", "feysbuk"), ("Twitter", "tvitır"), ("LinkedIn", "linkdin"), ("Discord", "diskord"), ("Microsoft", "maykrosoft"),
        ("Zoom", "zuum"), ("Bluetooth", "blutuut"), ("Wi-?Fi", "vayfay"), ("ChatGPT", "çet ci pi ti"), ("Claude", "klod"), 
        ("euro", "avro"), ("PDF", "pe de fe"), ("SMS", "es em es"), ("GPS", "ci pi es"), ("Touch ID", "taç ay di"), ("CarPlay", "kar pley"),
        ("Outlook", "aut luk"), ("Teams", "tiims"), ("OneDrive", "van drayv"), ("Word", "vörd"), ("Skype", "skayp"), ("Viber", "vaybır"),
        ("Reddit", "redit"), ("Tinder", "tindır"), ("SoundCloud", "saund klaud"), ("Steam", "stiim"), ("Xbox", "eks boks"),
        ("Airbnb", "eyr bi en bi"), ("Samsung", "samsunk"), ("IKEA", "ikeya"), ("Nike", "nayki"), ("McDonald['’]?s", "mekdonılds"),
        ("Coca[- ]Cola", "koka kola"),
    ].compactMap { name, sound in (try? Regex("(^|[^\\p{L}])\(name)(?!\\p{L})", as: (Substring, Substring).self).ignoresCase()).map { ($0, sound) } }
}
