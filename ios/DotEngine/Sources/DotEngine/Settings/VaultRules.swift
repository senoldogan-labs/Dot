import Foundation

// What Settings › Access › Passwords checks while the owner types, and how its list is found and grouped: the same rules as the web's
// `vaultcard.js` and `vaultitems.js`, which follow the daemon's `vault/cards.py` (the authority, which checks again when
// an item is kept). Pure.

private let fewestCardDigits: Int = 12
private let mostCardDigits: Int = 19
private let mostYearsAhead: Int = 25

/// The digits of a card number written with spaces, hyphens or points between its groups; `nil` when anything else is
/// in it.
public func cardDigits(_ text: String) -> String? {
    let between: Set<Character> = [" ", "\u{00A0}", "\u{202F}", "-", "."]
    let squeezed: String = String(text.filter { !between.contains($0) })
    return squeezed.allSatisfy { $0.isASCII && $0.isNumber } ? squeezed : nil
}

/// Whether the last digit of `digits` is the check digit of the others (Luhn's sum).
public func luhnHolds(_ digits: String) -> Bool {
    var total: Int = 0
    for (position, char) in digits.reversed().enumerated() {
        guard var value: Int = char.wholeNumberValue else { return false }
        if position % 2 == 1 {
            value *= 2
            if value > 9 { value -= 9 }
        }
        total += value
    }
    return total % 10 == 0
}

/// The brands the first digits of a number name, the first that fits winning (the web's `BRAND_PREFIXES`).
private let brandPrefixes: [(brand: String, ranges: [ClosedRange<Int>], length: Int)] = [
    ("mir", [2200...2204], 4),
    ("mastercard", [51...55], 2),
    ("mastercard", [2221...2720], 4),
    ("amex", [34...34, 37...37], 2),
    ("diners", [300...305, 309...309], 3),
    ("diners", [36...36, 38...39], 2),
    ("jcb", [3528...3589], 4),
    ("discover", [622126...622925], 6),
    ("discover", [6011...6011], 4),
    ("discover", [644...649], 3),
    ("discover", [65...65], 2),
    ("unionpay", [62...62], 2),
    ("troy", [9792...9792], 4),
    ("maestro", [6304...6304, 6759...6759, 6761...6763], 4),
    ("maestro", [50...50, 56...58], 2),
    ("visa", [4...4], 1),
]

/// The brand the first digits of `digits` name; `other` when they name none.
public func cardBrand(_ digits: String) -> String {
    for prefix in brandPrefixes where digits.count >= prefix.length {
        guard let head: Int = Int(digits.prefix(prefix.length)) else { continue }
        if prefix.ranges.contains(where: { $0.contains(head) }) { return prefix.brand }
    }
    return "other"
}

/// The number as a card prints it: American Express in 4-6-5, every other in groups of four.
public func groupedCardNumber(_ digits: String) -> String {
    let chars: [Character] = Array(digits.prefix(mostCardDigits))
    let sizes: [Int] = cardBrand(digits) == "amex" ? [4, 6, 9] : Array(repeating: 4, count: 5)
    var groups: [String] = []
    var start: Int = 0
    for size in sizes where start < chars.count {
        let end: Int = min(start + size, chars.count)
        groups.append(String(chars[start..<end]))
        start = end
    }
    return groups.joined(separator: " ")
}

/// The text of a number box after the owner typed in it: its digits grouped as a card prints them (whatever else was
/// typed dropped).
public func cardNumberTyping(_ text: String) -> String {
    groupedCardNumber(String(text.filter { $0.isASCII && $0.isNumber }))
}

/// What is wrong with a card number.
public enum CardNumberProblem: Sendable, Equatable {
    /// Something other than digits and the spaces between their groups.
    case notDigits
    /// Fewer than 12 or more than 19 digits.
    case length
    /// The check digit does not hold.
    case checkDigit
}

/// What is wrong with a card number as typed; `nil` when it can be a card's. A number still being typed says nothing
/// yet; `finished` asks for the verdict on a short one too.
public func cardNumberProblem(_ text: String, finished: Bool) -> CardNumberProblem? {
    guard let digits: String = cardDigits(text) else { return .notDigits }
    if digits.count < fewestCardDigits { return finished ? .length : nil }
    if digits.count > mostCardDigits { return .length }
    return luhnHolds(digits) ? nil : .checkDigit
}

/// A card's expiry: its month (1-12) and its year in four digits.
public struct CardExpiry: Sendable, Equatable {
    public let month: Int
    public let year: Int

    public init(month: Int, year: Int) {
        self.month = month
        self.year = year
    }
}

/// The expiry written `12/27`, `12 / 2027`, `1227` or `12-27`; `nil` for anything else.
public func cardExpiry(_ text: String) -> CardExpiry? {
    let trimmed: String = text.trimmingCharacters(in: .whitespaces)
    guard let match = trimmed.wholeMatch(of: /(0?[1-9]|1[0-2])\s*[\/\-.]?\s*([0-9]{2}|[0-9]{4})/),
        let month: Int = Int(match.output.1), let year: Int = Int(match.output.2)
    else { return nil }
    return CardExpiry(month: month, year: year >= 2000 ? year : 2000 + year)
}

/// What is wrong with an expiry.
public enum ExpiryProblem: Sendable, Equatable {
    /// Not a month and a year.
    case unreadable
    /// It has passed (a card is good to the end of its month).
    case expired
    /// More years ahead than any card is made for.
    case tooFar
}

/// What is wrong with an expiry as typed in the month `today`; `nil` when it is good. One still being typed (fewer
/// than four digits) says nothing yet unless `finished`.
public func expiryProblem(_ text: String, today: CardExpiry, finished: Bool) -> ExpiryProblem? {
    guard let expiry: CardExpiry = cardExpiry(text) else {
        let digits: Int = text.filter(\.isNumber).count
        let typing: Bool = text.allSatisfy { $0.isNumber || " /.-".contains($0) }
        return !finished && digits < 4 && typing ? nil : .unreadable
    }
    if expiry.year * 12 + expiry.month < today.year * 12 + today.month { return .expired }
    if expiry.year > today.year + mostYearsAhead { return .tooFar }
    return nil
}

/// The expiry as it should stand in its box while the owner types: digits only, `MM/YY`, a first digit of 2 to 9 made
/// `0` and that digit. `deleting` is true when the owner is taking characters away: the slash is not put back then.
public func expiryTyping(_ text: String, deleting: Bool) -> String {
    var digits: String = String(text.filter { $0.isASCII && $0.isNumber })
    if digits.count > 4, text.trimmingCharacters(in: .whitespaces).wholeMatch(of: /\d{2}\D*\d{4}/) != nil {
        digits = String(digits.prefix(2) + digits.dropFirst(4))
    }
    digits = String(digits.prefix(4))
    if let first: Character = digits.first, first > "1" { digits = String(("0" + digits).prefix(4)) }
    if digits.count < 2 || (digits.count == 2 && deleting) { return digits }
    return "\(digits.prefix(2))/\(digits.dropFirst(2))"
}

/// Whether a security code is good: empty (it is optional) or three or four digits.
public func securityCodeHolds(_ text: String) -> Bool {
    text.isEmpty || ((3...4).contains(text.count) && text.allSatisfy { $0.isASCII && $0.isNumber })
}

/// Whether an email address looks like one, or is left empty (the daemon's `_EMAIL`).
public func vaultEmailHolds(_ text: String) -> Bool {
    let trimmed: String = text.trimmingCharacters(in: .whitespaces)
    return trimmed.isEmpty || trimmed.wholeMatch(of: /[^@\s]+@[^@\s]+\.[^@\s]+/) != nil
}

/// Whether a login's website can be kept: written, with no space in it.
public func vaultWebsiteHolds(_ text: String) -> Bool {
    let trimmed: String = text.trimmingCharacters(in: .whitespacesAndNewlines)
    return !trimmed.isEmpty && !trimmed.contains(where: \.isWhitespace)
}

/// Whether `item` holds every word of `query` among what its row says (`shown`) and what the daemon keeps of it, each
/// word anywhere in them (the web's `itemMatches`).
public func vaultItemMatches(_ item: VaultItem, query: String, shown: [String]) -> Bool {
    let wanted: [String] = searchWords(query)
    guard !wanted.isEmpty else { return true }
    let own: [String?] = [item.label, item.website, item.username, item.nickname, item.last4, item.brand]
    let haystack: String = searchWords((own.compactMap { $0 } + shown + Array(item.fields.values)).joined(separator: " ")).joined(separator: " ")
    return wanted.allSatisfy { haystack.contains($0) }
}

/// Whether a kept key holds every word of `query` in its label or its name.
public func savedKeyMatches(_ key: SavedKey, query: String) -> Bool {
    let haystack: String = searchWords([key.label, key.name].joined(separator: " ")).joined(separator: " ")
    return searchWords(query).allSatisfy { haystack.contains($0) }
}

/// The items of one kind, in the order the daemon listed them.
public struct VaultGroup: Sendable, Equatable, Identifiable {
    public let kind: VaultKind
    public let items: [VaultItem]

    public var id: VaultKind { kind }
}

/// The items grouped by kind (logins, cards, contacts), each group in the daemon's order, empty ones left out.
public func vaultGroups(_ items: [VaultItem]) -> [VaultGroup] {
    VaultKind.allCases.compactMap { kind in
        let mine: [VaultItem] = items.filter { $0.kind == kind }
        return mine.isEmpty ? nil : VaultGroup(kind: kind, items: mine)
    }
}
