import DotEngine
import SwiftUI

// Today on Home (item 3604, slice 2), behind Settings › Chat › Show Today on Home, off until turned on: the
// Today | Chats switch, the pinned bots' faces under it, and the sections the thread rows Home already holds
// feed — waits on you, Dot at work now, recent chats — with no read of their own, so an answered wait is gone
// and its count lower on return. Chats is today's full list moved whole; off, Home is exactly today's Home.

/// One chat of a Today section: the chat, the bot or group chat it opens under, and that owner's name where the row wears it.
struct TodayChat: Identifiable, Equatable {
    let owner: String
    let row: ThreadRow
    let ownerName: String?
    var id: String { row.summary.id }
}

/// Today's sections from the thread rows (pure, item 3604): waits on you from the one live source
/// (`waitingChats`, the `needsOwner` rule), Dot at work now from the row state (working or waiting on helpers,
/// as the Working filter reads it), and recent chats newest first, capped at three, hidden chats aside. A chat
/// stands once in each section, by id, however many owners hold it; a chat that waits also stands among the
/// recent ones and is counted once, in the waits alone. A bot's recent chats are its conversations
/// (`isConversation`); a group's are as they stand, under the group and wearing its name.
struct TodayDay: Equatable {
    let waiting: [TodayChat]
    let working: [TodayChat]
    let recent: [TodayChat]
    /// How many chats wait on the owner, each once, however many sections it stands in.
    var waitingCount: Int { waiting.count }
}

func todayDay(bots: [Bot], groups: [GroupChat]) -> TodayDay {
    func named(_ chat: UnreadChat, nameBot: Bool) -> TodayChat {
        let name: String? = groups.first { $0.id == chat.owner }?.team.record.name
            ?? (nameBot ? bots.first { $0.id == chat.owner && !$0.isDot }?.record.name : nil)
        return TodayChat(owner: chat.owner, row: chat.row, ownerName: name)
    }
    func once(_ chats: [TodayChat]) -> [TodayChat] {
        var seen: Set<String> = []
        return chats.filter { seen.insert($0.id).inserted }
            .sorted { ($0.row.summary.updatedAt, $0.id) > ($1.row.summary.updatedAt, $1.id) }
    }
    let waiting: [TodayChat] = once(waitingChats(bots: bots, groups: groups).map { named($0, nameBot: false) })
    let atWork: [UnreadChat] = bots.flatMap { bot in bot.chats.map { UnreadChat(owner: bot.id, row: $0) } }
        + groups.flatMap { group in group.chats.map { UnreadChat(owner: group.id, row: $0) } }
    let working: [TodayChat] = once(atWork.filter {
        $0.row.summary.hiddenAt == nil && rowState($0.row).isLive
    }.map { named($0, nameBot: true) })
    // A group's chats first, so a chat two owners hold stands recent under its group.
    let conversations: [UnreadChat] = groups.flatMap { group in group.chats.map { UnreadChat(owner: group.id, row: $0) } }
        + bots.flatMap { bot in bot.chats.filter { isConversation($0.summary) }.map { UnreadChat(owner: bot.id, row: $0) } }
    let recent: [TodayChat] = Array(once(conversations.filter { $0.row.summary.hiddenAt == nil }
        .map { named($0, nameBot: false) }).prefix(3))
    return TodayDay(waiting: waiting, working: working, recent: recent)
}

/// The pinned bots whose faces stand on Today (pure, item 3604), in the pinned order Home already holds; a
/// pinned group chat or a bot that is gone wears no face here and keeps its place in Chats.
func todayFaces(pinned: [String], bots: [Bot]) -> [Bot] {
    pinned.compactMap { id in bots.first { $0.id == id } }
}

/// Today itself: the pinned faces, then waits on you, Dot at work now and recent chats, each day section capped
/// at two rows behind "Show N more" as the new chat's strip caps its own (item 3553). An empty section shows no
/// heading. A row opens its chat under its owner, where the owner answers or approves; no inline answer here.
struct TodayView: View {
    let bots: [Bot]
    let groups: [GroupChat]
    let pinned: [String]
    let open: (BotRoute) -> Void
    @State private var expanded: Set<String> = []

    var body: some View {
        let day: TodayDay = todayDay(bots: bots, groups: groups)
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            faces
            if !day.waiting.isEmpty {
                section(
                    "waiting", header: String(
                        localized: "\(day.waitingCount) waiting for you",
                        comment: "Today: the waits-on-you heading; the argument is how many chats wait on the owner"),
                    chats: day.waiting) { chat in (waitingWords(chat.row), true) }
            }
            if !day.working.isEmpty {
                section(
                    "working", header: String(localized: "Dot is working now", comment: "Today: the heading over the chats at work now"),
                    chats: day.working) { chat in (line(chat, words: rowStateWords(rowState(chat.row))), false) }
            }
            if !day.recent.isEmpty {
                GroupedSection(header: String(localized: "Recent chats", comment: "Today: the heading over the newest chats"), footer: nil) {
                    ForEach(day.recent) { chat in row(chat, line: line(chat, words: rowStateWords(rowState(chat.row)) ?? chat.row.summary.lastMessage), warn: false) }
                }
            }
        }
        .padding(.horizontal, Space.gutter).padding(.vertical, Space.s)
        .accessibilityElement(children: .contain).accessibilityIdentifier("home.today")
    }

    /// The pinned bots' faces, one tap into that bot's main chat; the face itself is decorative, the name the label.
    @ViewBuilder private var faces: some View {
        let pinnedBots: [Bot] = todayFaces(pinned: pinned, bots: bots)
        if !pinnedBots.isEmpty {
            ScrollView(.horizontal) {
                HStack(spacing: Space.m) {
                    ForEach(pinnedBots) { bot in
                        Button { open(BotRoute(bot: bot.id, thread: bot.opens?.summary.id, find: nil)) } label: {
                            VStack(spacing: Space.xxs) {
                                LivingBotFace(id: bot.id, look: bot.record.look, size: 44, alive: botState(bot).isLive)
                                    .accessibilityHidden(true)
                                Text(bot.record.name).textRole(.footnote).foregroundStyle(Tone.text).lineLimit(1)
                            }
                            .frame(minWidth: Metric.hit, minHeight: Metric.hit).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain).accessibilityLabel(bot.record.name)
                        .accessibilityIdentifier("home.today.face.\(bot.id)")
                    }
                }
            }
            .scrollIndicators(.hidden).accessibilityIdentifier("home.today.faces")
        }
    }

    /// One capped day section: two rows, the rest behind "Show N more".
    private func section(
        _ key: String, header: String, chats: [TodayChat], line: @escaping (TodayChat) -> (String, Bool)
    ) -> some View {
        let open: Bool = expanded.contains(key)
        return GroupedSection(header: header, footer: nil) {
            ForEach(open ? chats : Array(chats.prefix(homeDayRowsShown))) { chat in
                let words: (String, Bool) = line(chat)
                row(chat, line: words.0, warn: words.1)
            }
            if chats.count > homeDayRowsShown, !open {
                Button(String(localized: "Show \(chats.count - homeDayRowsShown) more", comment: "Today: shows the rest of a section")) {
                    expanded.insert(key)
                }
                .buttonStyle(SecondaryButtonStyle())
                .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
                .accessibilityIdentifier("home.today.more.\(key)")
            }
        }
    }

    /// A row's second line with its owner's name before it, where the row wears one.
    private func line(_ chat: TodayChat, words: String?) -> String {
        [chat.ownerName, words].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// One chat row: its title, its line and its time as one VoiceOver element, opening the chat under its owner.
    /// A waiting row's line is `Tone.warn` on `Tone.attentionFill`, and nothing else on Today wears either.
    private func row(_ chat: TodayChat, line: String, warn: Bool) -> some View {
        let time: String = rowTime(chat.row.summary.updatedAt, now: .now)
        return Button { open(BotRoute(bot: chat.owner, thread: chat.id, find: nil)) } label: {
            HStack(alignment: .firstTextBaseline, spacing: Space.s) {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(chat.row.summary.title).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text).lineLimit(2)
                    if !line.isEmpty {
                        Text(line).textRole(.footnote).foregroundStyle(warn ? Tone.warn : Tone.secondary).lineLimit(2)
                    }
                }
                Spacer(minLength: Space.xs)
                RowTrailing(time: time)
            }
            .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
            .frame(minHeight: Metric.hit).contentShape(Rectangle())
            .background(warn ? Tone.attentionFill : Color.clear, in: rounded(Radius.inner))
        }
        .buttonStyle(RowPressStyle()).accessibilityElement(children: .ignore)
        .accessibilityLabel([chat.row.summary.title, line, time].filter { !$0.isEmpty }.joined(separator: ", "))
        .accessibilityIdentifier("home.today.chat.\(chat.id)")
    }
}
