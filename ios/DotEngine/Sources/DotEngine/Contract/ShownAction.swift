import Foundation

/// An action card a run showed in the conversation (`show_cards`, kind `action`, item 2941 on the web, 2942 here): a step
/// only the owner can take in Dot's own screens, with one button. The card carries the action and the app's or setting's
/// id and nothing else, as the daemon's `Action` model checked (`src/dotagent/tools/cards.py`): the name, line and mark
/// are read from the phone's own lists, so a run writes no label and no address.
public struct ShownAction: Sendable, Equatable {
    public enum Kind: String, Sendable, Equatable {
        /// Connect an app of the Connect apps sheet.
        case connectConnector = "connect_connector"
        /// Choose what a connected app may reach: the app's own page in that sheet.
        case chooseScope = "choose_scope"
        /// Open one of `settings`.
        case openSetting = "open_setting"
        /// Turn on something Dot offers once (item 4349): Exa's search without a key, `freeSearch`.
        case turnOn = "turn_on"
    }

    public let kind: Kind
    /// An app's id of the Connectors list, or one of `settings`.
    public let target: String

    /// The settings a card may open, by the id of the web's page (the daemon's `SETTING_IDS`).
    public static let settings: [String] = ["access", "browser", "connectors", "keys", "schedules"]

    /// What a `turnOn` card turns on.
    public static let freeSearch: String = "exa_free"

    public init?(card: JSONValue) {
        guard card["kind"]?.string == "action", let word: String = card["action"]?.string, let kind: Kind = Kind(rawValue: word),
            let target: String = card["target"]?.string, !target.isEmpty,
            kind != .openSetting || Self.settings.contains(target), kind != .turnOn || target == Self.freeSearch
        else { return nil }
        self.kind = kind
        self.target = target
    }

    public init(kind: Kind, target: String) {
        self.kind = kind
        self.target = target
    }

    /// The action cards of a `cards_shown` event, in their order; every other card is left out.
    public static func cards(of event: EventRecord) -> [ShownAction] {
        guard event.kind == "cards_shown", let cards: [JSONValue] = event.data["cards"]?.array else { return [] }
        return cards.compactMap { ShownAction(card: $0) }
    }
}

/// What an action card's one button says, or that it is connected (pure).
public enum ActionCardStanding: Sendable, Equatable {
    /// The app is connected: the card says so, and a follow-up card chooses what it may reach.
    case connected
    /// Connect it (the Connect apps sheet's own step).
    case connect
    /// Its sign-in ran out: sign in again.
    case authorize
    /// Dot tries it now, or macOS asks on the Mac.
    case connecting
    /// A connected app's own page, to choose what it may reach (`choose_scope`).
    case choose
    /// A setting's page (`open_setting`).
    case open
    /// Nothing to press: the app is not on the list, or none of its ways has a step.
    case nothing
}

/// Where the card of `card` stands, by the app it names (`nil` when the list does not hold it, or is not read yet): a
/// connected app says Connected (or, for `choose_scope`, offers Choose), one Dot tries says Connecting, any other offers
/// the step the Connect apps sheet takes for it (pure).
public func actionCardStanding(_ card: ShownAction, app: ConnectApp?) -> ActionCardStanding {
    if card.kind == .openSetting { return .open }
    guard let app else { return .nothing }
    switch app.action {
    case .connected: return card.kind == .chooseScope ? .choose : .connected
    case .waiting: return .connecting
    case .authorizeHere: return .authorize
    case .stepOnMac, .signInHere, .keyHere, .onMacOnly: return .connect
    case .nothing: return .nothing
    }
}
