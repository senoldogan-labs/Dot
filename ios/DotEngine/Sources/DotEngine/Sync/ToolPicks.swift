import Foundation

// The actions a bot may use, picked on the phone (item 3628), pure so that they are tested without a screen. They
// follow the web's own checkboxes (`toolPicks` in `agents.js`, item 512): a bot with every action (its saved list
// empty) opens with every box ticked, and every box ticked saves as every action, unless the boxes are the actions
// the bot names, unchanged, and All actions was not ticked — those stay named, so a save that changed nothing never
// lifts its bounds, and ticking All actions always does. One step past the web: a saved name the Mac no longer
// offers stays as a ticked row of its own (shown as no longer offered), so a save never drops it unasked; the owner
// unticks it to let it go, and unticking it leaves an All actions tick standing. The All actions switch reads
// `widens`, not whether every box stands ticked: a named set that covers every offered action opens with it off, so
// one tap widens the bot to every action. A grant of one action (`memory_save`) and a renamed tool are kept by the daemon as they
// are; a name that no longer exists there is refused until it is unticked.

/// What saving the picks says (`AgentRequest.tools`): every action, named as `nil` so that actions added later are
/// the bot's too; the named actions, in row order; or nothing picked, which the page refuses as the web does — an
/// empty list would keep the saved actions instead of naming none, so it is never sent.
public enum ToolPicksSave: Equatable, Sendable {
    case everyTool
    case named([String])
    case nonePicked
}

/// The ticked actions of one bot: the actions the Mac offers (`GET /api/tools`, in its order), the ones the bot
/// names (empty: every action), and which rows stand ticked.
public struct ToolPicks: Equatable, Sendable {
    /// One row of the page: an action's name, and whether the Mac still offers it. A name it no longer offers is a
    /// saved one kept so that the owner can untick it.
    public struct Row: Equatable, Sendable, Identifiable {
        public let name: String
        public let offered: Bool

        public var id: String { name }

        public init(name: String, offered: Bool) {
            self.name = name
            self.offered = offered
        }
    }

    /// The actions the Mac offers, in its order.
    public let offered: [String]
    /// The actions the bot names; empty is every action.
    public let saved: [String]
    /// The ticked rows' names.
    public private(set) var ticked: Set<String>
    /// Whether the owner ticked All actions since a row was last unticked: every action, whatever the bot named
    /// (the web's `allTicked`).
    public private(set) var allTicked: Bool = false

    /// The picks as the page opens: every offered action ticked for a bot with every action, else the named ones,
    /// a name no longer offered among them.
    public init(offered: [String], saved: [String]) {
        self.offered = offered
        self.saved = saved
        ticked = saved.isEmpty ? Set(offered) : Set(saved)
    }

    /// The rows in order: the offered actions, then the saved names the Mac no longer offers, in saved order.
    public var rows: [Row] {
        offered.map { Row(name: $0, offered: true) }
            + saved.filter { !offered.contains($0) }.map { Row(name: $0, offered: false) }
    }

    /// Whether every offered action stands ticked.
    public var allOfferedTicked: Bool {
        offered.allSatisfy { ticked.contains($0) }
    }

    /// Whether some but not every offered action stands ticked.
    public var someOfferedTicked: Bool {
        offered.contains { ticked.contains($0) } && !allOfferedTicked
    }

    /// The ticked rows in row order, a name no longer offered kept among them while it stands ticked.
    public var picked: [String] {
        rows.map(\.name).filter { ticked.contains($0) }
    }

    /// Whether the picks widen the bot to every action (the web's `widens`): every offered action ticked, and the
    /// bot already had every action, or All actions was ticked, or a ticked action is one the bot did not name. A
    /// saved list that already covers every offered action — a superset of them, a name no longer offered beside
    /// them — stays named unchanged, never widened by a save that changed nothing. The All actions switch reads
    /// this, so it stands on exactly when a save gives every action.
    public var widens: Bool {
        allOfferedTicked && (saved.isEmpty || allTicked || offered.contains { !saved.contains($0) })
    }

    /// What saving says: every action when the picks widen the bot, the named actions otherwise, and nothing
    /// picked when no row stands ticked.
    public var save: ToolPicksSave {
        if widens { return .everyTool }
        return picked.isEmpty ? .nonePicked : .named(picked)
    }

    /// Ticks or unticks one row. Unticking an offered row lets go of an All actions tick, as on the web; unticking
    /// a name no longer offered does not, as every action never names it.
    public mutating func setTicked(_ name: String, _ on: Bool) {
        if on {
            ticked.insert(name)
        } else {
            ticked.remove(name)
            if offered.contains(name) { allTicked = false }
        }
    }

    /// The All actions row: ticked, every offered action stands ticked and the save widens the bot; unticked, no
    /// offered action does. A saved name no longer offered is not All actions' to drop: it stands as it stood.
    public mutating func setAll(_ on: Bool) {
        if on {
            ticked.formUnion(offered)
        } else {
            ticked.subtract(offered)
        }
        allTicked = on
    }
}
